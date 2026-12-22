"""Self-reported stat buckets on ``daily_finish`` (current and longest
streak, win rate, games played) and their counts in ``GET /game/daily-stats``.
Mongo is replaced by tests.obs_helpers.FakeCollection."""
import json
from datetime import date

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import main
from app import config
from app.analytics import aggregations as agg
from app.analytics import daily_stats
from app.analytics import events
from app.analytics.events import EventValidationError, validate_client_event
from app.analytics.ratelimit import RateLimiter
from app.routes import events as events_route
from tests.obs_helpers import FakeCollection, call

client = TestClient(main.app)
DAY = "2026-01-05"
NOW = date(2026, 1, 5)

BUCKETS = {"streakBucket": 2, "longestStreakBucket": 4, "winRateBucket": 5, "playedBucket": 3}


def finish(**extra):
    return {"type": "daily_finish", "date": DAY, "won": True, "guesses": 2, "cid": "client-123", **extra}


def ev(c, n, cs=1, ls=1, wr=3, gp=2, **extra):
    """A stored daily_finish with buckets. `n` is the insert order (_id)."""
    return {"_id": n, "t": "daily_finish", "m": "daily", "d": DAY, "c": c, "w": True, "g": 2,
            "cs": cs, "ls": ls, "wr": wr, "gp": gp, **extra}


@pytest.fixture(autouse=True)
def _fresh_cache():
    daily_stats.cache.clear()
    daily_stats.buckets_cache.clear()
    yield
    daily_stats.cache.clear()
    daily_stats.buckets_cache.clear()


class TestBucketLists:
    @pytest.mark.parametrize("buckets, lo, hi", [
        (events.STREAK_BUCKETS, 0, None),
        (events.WIN_RATE_BUCKETS, 0, 100),
        (events.PLAYED_BUCKETS, 1, None),
    ])
    def test_buckets_are_contiguous_and_cover_the_range(self, buckets, lo, hi):
        assert buckets[0][0] == lo
        assert buckets[-1][1] == hi
        for (_, prev_hi), (next_lo, _) in zip(buckets, buckets[1:]):
            assert next_lo == prev_hi + 1

    def test_match_the_spec(self):
        assert events.STREAK_BUCKETS == ((0, 0), (1, 1), (2, 3), (4, 7), (8, 14), (15, 30), (31, 60), (61, None))
        assert events.WIN_RATE_BUCKETS == ((0, 19), (20, 39), (40, 59), (60, 79), (80, 89), (90, 100))
        assert events.PLAYED_BUCKETS == ((1, 1), (2, 4), (5, 9), (10, 29), (30, 99), (100, None))


class TestValidation:
    def test_stores_the_bucket_indexes(self):
        doc, _ = validate_client_event(finish(**BUCKETS), now=NOW)
        assert doc == {"t": "daily_finish", "m": "daily", "d": DAY, "w": True, "g": 2,
                       "cs": 2, "ls": 4, "wr": 5, "gp": 3}

    def test_optional_for_older_browsers(self):
        doc, _ = validate_client_event(finish(), now=NOW)
        assert not {"cs", "ls", "wr", "gp"} & set(doc)

    def test_nulls_count_as_absent(self):
        doc, _ = validate_client_event(finish(**{k: None for k in BUCKETS}), now=NOW)
        assert "ls" not in doc

    @pytest.mark.parametrize("missing", sorted(BUCKETS))
    def test_all_or_none(self, missing):
        partial = {k: v for k, v in BUCKETS.items() if k != missing}
        with pytest.raises(EventValidationError, match="all of"):
            validate_client_event(finish(**partial), now=NOW)

    @pytest.mark.parametrize("key, value", [
        ("streakBucket", 8), ("streakBucket", -1), ("longestStreakBucket", 8),
        ("winRateBucket", 6), ("playedBucket", 6), ("playedBucket", True),
        ("winRateBucket", 82), ("streakBucket", "2"), ("streakBucket", 1.0),
        ("playedBucket", {"$gt": 0}),
    ])
    def test_rejects_values_that_are_not_bucket_indexes(self, key, value):
        # an exact number (a win rate of 82) is out of range, so it can't slip in
        with pytest.raises(EventValidationError):
            validate_client_event(finish(**{**BUCKETS, key: value}), now=NOW)

    def test_longest_streak_cannot_be_below_current(self):
        with pytest.raises(EventValidationError, match="longestStreakBucket"):
            validate_client_event(finish(**{**BUCKETS, "streakBucket": 5, "longestStreakBucket": 4}), now=NOW)

    def test_equal_buckets_are_fine(self):
        doc, _ = validate_client_event(finish(**{**BUCKETS, "streakBucket": 4}), now=NOW)
        assert doc["cs"] == doc["ls"] == 4

    def test_only_read_on_daily_finish(self):
        doc, _ = validate_client_event({"type": "daily_start", "date": DAY, **BUCKETS}, now=NOW)
        assert not {"cs", "ls", "wr", "gp"} & set(doc)

    def test_through_post_events(self, monkeypatch):
        queued = []
        monkeypatch.setattr(events_route.writer, "enqueue", lambda doc, **kw: queued.append(doc) or True)
        monkeypatch.setattr(events_route, "limiter", RateLimiter(rate_per_min=60, burst=10))
        app = FastAPI()
        app.include_router(events_route.router)
        today = events.today().isoformat()
        ok = json.dumps(finish(date=today, **BUCKETS)).encode()
        assert call(app, "POST", "/events", headers={"Content-Type": "text/plain"}, body=ok)[0] == 204
        assert queued[0]["ls"] == 4
        bad = json.dumps(finish(date=today, **{**BUCKETS, "winRateBucket": 82})).encode()
        assert call(app, "POST", "/events", headers={"Content-Type": "text/plain"}, body=bad)[0] == 400
        assert len(queued) == 1


@pytest.fixture
def min_players(monkeypatch):
    """Set DAILY_STATS_MIN_PLAYERS for one test."""
    def set_to(n):
        monkeypatch.setenv("DAILY_STATS_MIN_PLAYERS", str(n))
        config.reset_settings()
    yield set_to
    monkeypatch.undo()
    config.reset_settings()


class TestAggregation:
    def run(self, docs):
        return agg.run_daily_buckets(DAY, FakeCollection(docs))

    def test_empty_day(self):
        assert self.run([]) == {"reported": 0, "currentStreak": [0] * 8, "longestStreak": [0] * 8,
                                "winRate": [0] * 6, "played": [0] * 6}

    def test_counts_each_bucket(self):
        result = self.run([ev("a", 1, cs=0, ls=3, wr=1, gp=0), ev("b", 2, cs=3, ls=3, wr=5, gp=5),
                           ev("c", 3, cs=3, ls=7, wr=5, gp=5)])
        assert result["reported"] == 3
        assert result["currentStreak"] == [1, 0, 0, 2, 0, 0, 0, 0]
        assert result["longestStreak"] == [0, 0, 0, 2, 0, 0, 0, 1]
        assert result["winRate"] == [0, 1, 0, 0, 0, 2]
        assert result["played"] == [1, 0, 0, 0, 0, 2]

    def test_one_entry_per_player_the_first_finish(self):
        # A replay in another tab or at another difficulty doesn't count twice,
        # and the first report wins.
        result = self.run([ev("a", 2, cs=1, ls=1), ev("a", 1, cs=5, ls=5), ev("a", 3, cs=7, ls=7)])
        assert result["reported"] == 1
        assert result["currentStreak"][5] == 1
        assert sum(result["currentStreak"]) == 1

    def test_ignores_finishes_without_buckets_other_days_and_unhashed_events(self):
        docs = [
            ev("a", 1),
            {"_id": 2, "t": "daily_finish", "m": "daily", "d": DAY, "c": "old-browser", "w": True, "g": 2},
            ev("b", 3, d="2026-01-04"),
            {k: v for k, v in ev("x", 4).items() if k != "c"},
            ev("d", 5, t="daily_start"),
        ]
        assert self.run(docs)["reported"] == 1

    def test_skips_out_of_range_rows(self):
        assert agg.daily_buckets([{"cs": 9, "ls": 9, "wr": 0, "gp": 0},
                                  {"cs": True, "ls": 1, "wr": 0, "gp": 0}])["reported"] == 0

    def test_pipeline_matches_on_the_indexed_date(self):
        first = agg.pipeline_daily_buckets(DAY)[0]["$match"]
        assert first["d"] == DAY
        assert first["t"] == "daily_finish"


class TestEndpoint:
    def _events(self, monkeypatch, docs):
        coll = FakeCollection(docs)
        monkeypatch.setattr(daily_stats, "get_events_collection", lambda: coll)
        return coll

    def test_bucket_counts_in_the_response(self, monkeypatch):
        docs = [ev(f"p{i}", i, cs=i % 3, ls=3, wr=4, gp=1) for i in range(10)]
        self._events(monkeypatch, docs)
        body = client.get("/game/daily-stats", params={"date": DAY}).json()
        assert body["players"] == 10
        assert body["buckets"] == {
            "reported": 10,
            "currentStreak": [4, 3, 3, 0, 0, 0, 0, 0],
            "longestStreak": [0, 0, 0, 10, 0, 0, 0, 0],
            "winRate": [0, 0, 0, 0, 10, 0],
            "played": [0, 10, 0, 0, 0, 0],
        }

    def test_one_reporter_is_enough_by_default(self, monkeypatch):
        self._events(monkeypatch, [ev("a", 1)])
        assert client.get("/game/daily-stats", params={"date": DAY}).json()["buckets"]["reported"] == 1

    def test_null_below_the_minimum_reporters(self, monkeypatch, min_players):
        min_players(10)
        # 12 players, but only 9 browsers sent buckets
        docs = [ev(f"p{i}", i) for i in range(9)]
        docs += [{"_id": 100 + i, "t": "daily_finish", "m": "daily", "d": DAY, "c": f"q{i}", "w": False, "g": 4}
                 for i in range(3)]
        self._events(monkeypatch, docs)
        body = client.get("/game/daily-stats", params={"date": DAY}).json()
        assert body["players"] == 12
        assert body["buckets"] is None

    def test_minimum_applies_to_reporters_and_is_configurable(self, monkeypatch, min_players):
        min_players(2)
        self._events(monkeypatch, [ev("a", 1), ev("b", 2)])
        body = client.get("/game/daily-stats", params={"date": DAY}).json()
        assert body["buckets"]["reported"] == 2

    def test_not_computed_below_the_player_minimum(self, monkeypatch, min_players):
        min_players(10)
        coll = self._events(monkeypatch, [ev("a", 1)])
        body = client.get("/game/daily-stats", params={"date": DAY}).json()
        assert body["buckets"] is None
        assert len(coll.pipelines) == 4  # players, finishers, solvers, results; the bucket aggregation never ran

    def test_cached_between_requests(self, monkeypatch):
        coll = self._events(monkeypatch, [ev(f"p{i}", i) for i in range(10)])
        first = client.get("/game/daily-stats", params={"date": DAY}).json()
        coll.docs.append(ev("late", 99))
        second = client.get("/game/daily-stats", params={"date": DAY}).json()
        assert first == second
        assert first["buckets"]["reported"] == 10

    def test_no_per_player_data_in_response(self, monkeypatch):
        self._events(monkeypatch, [ev(f"secret-hash-{i}", i) for i in range(10)])
        resp = client.get("/game/daily-stats", params={"date": DAY})
        assert "secret-hash" not in resp.text
