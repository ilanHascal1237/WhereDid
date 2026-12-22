"""GET /game/daily-stats: aggregation, caching, date validation and the
response shape. Mongo is replaced by tests.obs_helpers.FakeCollection."""
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

import main
from app import config, security
from app.config import ConfigError, load_settings
from app.analytics import aggregations as agg
from app.analytics import daily_stats
from tests.obs_helpers import FakeCollection

client = TestClient(main.app)
REPO = Path(__file__).resolve().parents[2]

DAY = "2026-03-10"


def ev(t, c, d=DAY, **extra):
    doc = {"t": t, "m": "daily", "d": d, **extra}
    if c is not None:
        doc["c"] = c
    return doc


def run_for(docs, day=DAY):
    return agg.run_daily_stats(day, FakeCollection(docs))


def stats_for(docs, day=DAY):
    """The player counts only (the solved-in-X results are tested on their own)."""
    stats = run_for(docs, day)
    stats.pop("results")
    return stats


def results_for(docs, day=DAY):
    return run_for(docs, day)["results"]


@pytest.fixture(autouse=True)
def _fresh_cache():
    daily_stats.cache.clear()
    daily_stats.buckets_cache.clear()
    yield
    daily_stats.cache.clear()
    daily_stats.buckets_cache.clear()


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
    def test_empty_day(self):
        assert stats_for([]) == {"players": 0, "finished": 0, "solved": 0}

    def test_duplicates_from_one_player_count_once(self):
        docs = [
            ev("daily_start", "a"), ev("daily_start", "a"),
            ev("daily_finish", "a", w=True, g=2), ev("daily_finish", "a", w=True, g=2),
        ]
        assert stats_for(docs) == {"players": 1, "finished": 1, "solved": 1}

    def test_several_difficulties_are_one_player(self):
        docs = [
            ev("daily_start", "a", df="easy"), ev("daily_finish", "a", df="easy", w=False, g=6),
            ev("daily_start", "a", df="hard"), ev("daily_finish", "a", df="hard", w=True, g=3),
            ev("daily_start", "b", df="medium"), ev("daily_finish", "b", df="medium", w=False, g=4),
        ]
        assert stats_for(docs) == {"players": 2, "finished": 2, "solved": 1}

    def test_loss_then_win_counts_as_one_solver(self):
        docs = [ev("daily_finish", "a", w=False, g=4), ev("daily_finish", "a", w=True, g=2)]
        assert stats_for(docs) == {"players": 1, "finished": 1, "solved": 1}

    def test_started_but_unfinished_counts_as_player_not_solver(self):
        docs = [ev("daily_start", "a"), ev("daily_start", "b"), ev("daily_finish", "b", w=True, g=1)]
        assert stats_for(docs) == {"players": 2, "finished": 1, "solved": 1}

    def test_finish_without_start_still_counts(self):
        assert stats_for([ev("daily_finish", "a", w=True, g=1)]) == {"players": 1, "finished": 1, "solved": 1}

    def test_ignores_other_days_modes_and_unhashed_events(self):
        docs = [
            ev("daily_start", "a", d="2026-03-09"),
            {"t": "endless_end", "m": "endless", "d": DAY, "c": "b", "s": 4},
            {"t": "guess", "m": "daily", "d": DAY, "c": "c", "ok": True},
            ev("daily_finish", None, w=True, g=1),
            ev("daily_start", "d"),
        ]
        assert stats_for(docs) == {"players": 1, "finished": 0, "solved": 0}

    def test_pipelines_match_on_the_indexed_date(self):
        for pipeline in (agg.pipeline_daily_players(DAY), agg.pipeline_daily_finishers(DAY),
                         agg.pipeline_daily_solvers(DAY)):
            assert pipeline[0]["$match"]["d"] == DAY

    def test_counts_stay_consistent(self):
        n = lambda v: [{"_id": None, "n": v}]  # noqa: E731
        assert agg.daily_stats(n(2), n(5), n(7)) == {"players": 2, "finished": 2, "solved": 2}
        assert agg.daily_stats(n(9), n(3), n(4)) == {"players": 9, "finished": 3, "solved": 3}


class TestSolvedRate:
    def test_is_solved_over_finished(self):
        assert agg.solved_rate(finished=1010, solved=626) == 62
        assert agg.solved_rate(finished=3, solved=2) == 67

    def test_rounds_half_up(self):
        assert agg.solved_rate(finished=8, solved=5) == 63  # 62.5
        assert agg.solved_rate(finished=40, solved=1) == 3  # 2.5

    def test_none_until_someone_finishes(self):
        assert agg.solved_rate(finished=0, solved=0) is None

    def test_never_rounds_a_solver_to_0_or_a_miss_to_100(self):
        assert agg.solved_rate(finished=1000, solved=1) == 1
        assert agg.solved_rate(finished=1000, solved=999) == 99
        assert agg.solved_rate(finished=4, solved=4) == 100
        assert agg.solved_rate(finished=4, solved=0) == 0


class TestCache:
    def test_reuses_result_within_ttl_then_recomputes(self):
        now = [0.0]
        calls = []

        def compute(day):
            calls.append(day)
            return {"players": len(calls), "solved": 0}

        cache = daily_stats.DailyStatsCache(compute, ttl=60, clock=lambda: now[0])
        assert cache.get(DAY)["players"] == 1
        now[0] = 59
        assert cache.get(DAY)["players"] == 1
        now[0] = 61
        assert cache.get(DAY)["players"] == 2
        assert calls == [DAY, DAY]

    def test_dates_are_cached_separately_and_bounded(self):
        calls = []
        cache = daily_stats.DailyStatsCache(lambda d: calls.append(d) or {"players": 0, "solved": 0},
                                            max_dates=2)
        for d in ("2026-03-01", "2026-03-02", "2026-03-03", "2026-03-03"):
            cache.get(d)
        assert calls == ["2026-03-01", "2026-03-02", "2026-03-03"]
        assert len(cache._entries) == 2
        cache.get("2026-03-01")  # evicted, so computed again
        assert calls[-1] == "2026-03-01"

    def test_returned_dict_is_a_copy(self):
        cache = daily_stats.DailyStatsCache(lambda d: {"players": 3, "solved": 1})
        cache.get(DAY)["players"] = 999
        assert cache.get(DAY)["players"] == 3


class TestEndpoint:
    def _events(self, monkeypatch, docs):
        coll = FakeCollection(docs)
        monkeypatch.setattr(daily_stats, "get_events_collection", lambda: coll)
        return coll

    @staticmethod
    def _day(d, started=0, lost=0, won=0):
        """Docs for `started` players mid-round, `lost` who lost and `won` who won."""
        docs, n = [], 0
        for kind, count in (("start", started), ("lost", lost), ("won", won)):
            for _ in range(count):
                c = f"p{n}"
                n += 1
                docs.append(ev("daily_start", c, d=d))
                if kind != "start":
                    docs.append(ev("daily_finish", c, d=d, w=kind == "won", g=3))
        return docs

    def test_shape_for_today(self, monkeypatch):
        today = main.game_today()
        self._events(monkeypatch, self._day(today, started=4, lost=3, won=5))
        resp = client.get("/game/daily-stats")
        assert resp.status_code == 200
        # The rate is over the 8 who finished, not all 12 players.
        assert resp.json() == {"date": today, "players": 12, "finished": 8, "solved": 5, "solvedRate": 63,
                               "buckets": None, "results": None}

    def test_past_date(self, monkeypatch):
        self._events(monkeypatch, self._day("2026-01-05", lost=10))
        resp = client.get("/game/daily-stats", params={"date": "2026-01-05"})
        assert resp.status_code == 200
        assert resp.json() == {"date": "2026-01-05", "players": 10, "finished": 10, "solved": 0, "solvedRate": 0,
                               "buckets": None, "results": None}

    def test_rate_is_null_until_someone_finishes(self, monkeypatch):
        self._events(monkeypatch, self._day("2026-01-05", started=10))
        body = client.get("/game/daily-stats", params={"date": "2026-01-05"}).json()
        assert body["players"] == 10
        assert body["finished"] == 0
        assert body["solvedRate"] is None

    def test_below_the_minimum_only_the_rate_is_hidden(self, monkeypatch, min_players):
        min_players(10)
        self._events(monkeypatch, self._day("2026-01-05", started=2, won=7))
        resp = client.get("/game/daily-stats", params={"date": "2026-01-05"})
        assert resp.status_code == 200
        assert resp.json() == {"date": "2026-01-05", "players": 9, "finished": None, "solved": None,
                               "solvedRate": None, "buckets": None, "results": None}

    def test_one_player_is_enough_by_default(self, monkeypatch):
        self._events(monkeypatch, self._day("2026-01-05", won=1))
        body = client.get("/game/daily-stats", params={"date": "2026-01-05"}).json()
        assert body["players"] == 1
        assert body["solvedRate"] == 100

    def test_empty_day_is_zero(self, monkeypatch):
        self._events(monkeypatch, [])
        body = client.get("/game/daily-stats", params={"date": "2026-01-05"}).json()
        assert body["players"] == 0

    def test_minimum_is_configurable(self, monkeypatch, min_players):
        min_players(2)
        self._events(monkeypatch, self._day("2026-01-05", won=2))
        body = client.get("/game/daily-stats", params={"date": "2026-01-05"}).json()
        assert body["players"] == 2
        assert body["solvedRate"] == 100

    def test_no_per_player_data_in_response(self, monkeypatch):
        docs = self._day("2026-01-05", lost=10) + [ev("daily_start", "secret-hash", d="2026-01-05")]
        self._events(monkeypatch, docs)
        resp = client.get("/game/daily-stats", params={"date": "2026-01-05"})
        assert set(resp.json()) == {"date", "players", "finished", "solved", "solvedRate", "buckets", "results"}
        assert "secret-hash" not in resp.text

    def test_cached_between_requests(self, monkeypatch):
        coll = self._events(monkeypatch, self._day("2026-01-05", started=10))
        first = client.get("/game/daily-stats", params={"date": "2026-01-05"}).json()
        coll.docs.append(ev("daily_start", "late", d="2026-01-05"))
        second = client.get("/game/daily-stats", params={"date": "2026-01-05"}).json()
        assert first == second
        assert first["players"] == 10
        assert len(coll.pipelines) == 5  # players, finishers, solvers, results and buckets, once

    @pytest.mark.parametrize("value, message", [
        ("2026-02-30", "calendar"),
        ("03/10/2026", "YYYY-MM-DD"),
        ("2024-12-31", "on or after"),
        ("2999-01-01", "future"),
    ])
    def test_rejects_bad_dates(self, monkeypatch, value, message):
        coll = self._events(monkeypatch, [])
        resp = client.get("/game/daily-stats", params={"date": value})
        assert resp.status_code == 400
        assert message in resp.json()["detail"]
        assert coll.pipelines == []

    def test_db_unreachable_is_503(self, monkeypatch):
        def boom():
            raise ServerSelectionTimeoutError("no servers")
        monkeypatch.setattr(daily_stats, "get_events_collection", boom)
        resp = client.get("/game/daily-stats", params={"date": "2026-01-05"})
        assert resp.status_code == 503
        assert "no servers" not in resp.text

    def test_is_rate_limited_as_a_heavy_route(self):
        assert "/game/daily-stats".startswith(security.HEAVY_PATHS)


def result(c, df="medium", w=True, g=2, d=DAY):
    """A server-written daily_result event."""
    return ev("daily_result", c, d=d, df=df, w=w, g=g)


class TestSolvedInDistribution:
    def test_counts_solves_by_guess_and_misses(self):
        docs = [result("a", g=1), result("b", g=2), result("c", g=2), result("d", g=4),
                result("e", w=False, g=4)]
        assert results_for(docs) == {"finished": 5, "solvedIn": [1, 2, 0, 1], "missed": 1}

    def test_pools_every_daily_player_whatever_the_difficulty(self):
        # Results recorded before the Daily became one mode still count together.
        docs = [result("a", df="easy", g=1), result("b", df="hard", g=3), result("c", g=2, df=None)]
        assert results_for(docs) == {"finished": 3, "solvedIn": [1, 1, 1], "missed": 0}

    def test_bars_cover_the_most_guesses_anyone_used(self):
        assert results_for([result("a", g=1), result("b", w=False, g=6)])["solvedIn"] == [1, 0, 0, 0, 0, 0]

    def test_none_without_results(self):
        assert results_for([ev("daily_start", "a")]) is None

    def test_keeps_only_the_first_result_per_player(self):
        # A replay in another tab adds nothing.
        docs = [result("a", w=False, g=4), result("a", g=1), result("a", df="easy", g=1)]
        assert results_for(docs) == {"finished": 1, "solvedIn": [0, 0, 0, 0], "missed": 1}

    def test_first_is_by_insertion_order_even_out_of_order_in_the_list(self):
        docs = [dict(result("a", g=3), _id=2), dict(result("a", g=1), _id=1)]
        assert results_for(docs)["solvedIn"] == [1]

    def test_ignores_client_events_other_days_and_unhashed(self):
        docs = [
            ev("daily_finish", "a", df="medium", w=True, g=1),  # client-sent: fakeable, not counted
            result("b", d="2026-03-09"),
            result(None),
            result("c", g=3),
        ]
        assert results_for(docs) == {"finished": 1, "solvedIn": [0, 0, 1], "missed": 0}

    def test_drops_rows_that_cannot_be_real_results(self):
        rows = [
            {"_id": {"w": True, "g": 11}, "n": 3},     # past the event's 10-guess limit
            {"_id": {"w": True, "g": 0}, "n": 1},
            {"_id": {"w": True, "g": True}, "n": 1},
            {"_id": {"w": None, "g": 2}, "n": 2},
            {"_id": {"w": False, "g": None}, "n": 2},
            {"_id": {"w": True, "g": 2}, "n": 0},
            {"_id": {"w": False, "g": 3}, "n": 2},
        ]
        assert agg.solved_in_distribution(rows) == {"finished": 2, "solvedIn": [0, 0, 0], "missed": 2}

    def test_guess_limit_matches_the_event_validation(self):
        from app.analytics.events import MAX_GUESSES
        assert agg.MAX_RESULT_GUESSES == MAX_GUESSES

    def test_pipeline_matches_on_the_indexed_date(self):
        assert agg.pipeline_daily_results_by_hash(DAY)[0]["$match"]["d"] == DAY

    def test_floor(self):
        results = {"finished": 10, "solvedIn": [1, 2, 3, 2], "missed": 2}
        assert agg.public_results(results, min_players=10) == results
        assert agg.public_results(results, min_players=11) is None
        assert agg.public_results(None, min_players=1) is None


class TestResultsEndpoint:
    def _events(self, monkeypatch, docs):
        coll = FakeCollection(docs)
        monkeypatch.setattr(daily_stats, "get_events_collection", lambda: coll)
        return coll

    @staticmethod
    def _players(n, d="2026-01-05"):
        return [ev("daily_start", f"p{i}", d=d) for i in range(n)]

    def test_distribution_over_the_floor(self, monkeypatch):
        d = "2026-01-05"
        results = ([result(f"m{i}", g=1 + i % 3, d=d) for i in range(9)]
                   + [result("mx", w=False, g=3, d=d)])
        self._events(monkeypatch, self._players(12, d) + results)
        body = client.get("/game/daily-stats", params={"date": d}).json()
        assert body["results"] == {"finished": 10, "solvedIn": [3, 3, 3], "missed": 1}

    def test_one_finisher_is_enough_by_default(self, monkeypatch):
        d = "2026-01-05"
        self._events(monkeypatch, [result("a", g=2, d=d)])
        body = client.get("/game/daily-stats", params={"date": d}).json()
        assert body["results"] == {"finished": 1, "solvedIn": [0, 1], "missed": 0}

    def test_null_below_the_floor(self, monkeypatch, min_players):
        min_players(10)
        d = "2026-01-05"
        self._events(monkeypatch, self._players(12, d) + [result(f"m{i}", d=d) for i in range(9)])
        assert client.get("/game/daily-stats", params={"date": d}).json()["results"] is None

    def test_has_its_own_floor_when_the_player_rate_is_null(self, monkeypatch, min_players):
        min_players(10)
        # daily_result is written by the server, so players who block the
        # browser's analytics are in it even when daily_start isn't.
        d = "2026-01-05"
        self._events(monkeypatch, self._players(2, d) + [result(f"m{i}", g=2, d=d) for i in range(10)])
        body = client.get("/game/daily-stats", params={"date": d}).json()
        assert body["players"] == 2
        assert body["solvedRate"] is None
        assert body["results"] == {"finished": 10, "solvedIn": [0, 10], "missed": 0}

    def test_holds_counts_only(self, monkeypatch):
        d = "2026-01-05"
        self._events(monkeypatch, self._players(10, d) + [result(f"secret-{i}", d=d) for i in range(10)])
        resp = client.get("/game/daily-stats", params={"date": d})
        assert "secret-" not in resp.text
        assert set(resp.json()["results"]) == {"finished", "solvedIn", "missed"}

    def test_cached_with_the_rest_of_the_response(self, monkeypatch):
        d = "2026-01-05"
        coll = self._events(monkeypatch, self._players(10, d) + [result(f"m{i}", d=d) for i in range(10)])
        first = client.get("/game/daily-stats", params={"date": d}).json()
        coll.docs.append(result("late", g=1, d=d))
        assert client.get("/game/daily-stats", params={"date": d}).json() == first
        daily_stats.cache.clear()
        assert client.get("/game/daily-stats", params={"date": d}).json()["results"]["finished"] == 11


PROD = {"APP_ENV": "production", "MONGODB_URL": "mongodb+srv://x", "ROUND_TOKEN_SECRET": "s" * 64,
        "FRONTEND_URL": "https://wheredid.example"}


class TestTestCacheOverride:
    """TEST_DAILY_STATS_CACHE_SECONDS: end-to-end tests only, never in production."""

    def test_unset_by_default(self):
        assert load_settings({}).test_daily_stats_cache_seconds is None
        assert load_settings(PROD).test_daily_stats_cache_seconds is None
        assert daily_stats.cache.ttl == daily_stats.CACHE_SECONDS

    @pytest.mark.parametrize("app_env", ["development", "test"])
    def test_allowed_outside_production(self, app_env):
        env = {"APP_ENV": app_env, "TEST_DAILY_STATS_CACHE_SECONDS": "0"}
        assert load_settings(env).test_daily_stats_cache_seconds == 0

    def test_refused_in_production(self):
        with pytest.raises(ConfigError, match="TEST_DAILY_STATS_CACHE_SECONDS"):
            load_settings({**PROD, "TEST_DAILY_STATS_CACHE_SECONDS": "0"})

    @pytest.mark.parametrize("platform", [{"RENDER": "true"}, {"RAILWAY_ENVIRONMENT": "production"}])
    def test_refused_on_a_hosting_platform_even_outside_production(self, platform):
        with pytest.raises(ConfigError, match="TEST_DAILY_STATS_CACHE_SECONDS"):
            load_settings({**platform, "APP_ENV": "development", "TEST_DAILY_STATS_CACHE_SECONDS": "1"})

    def test_rejects_negative(self):
        with pytest.raises(ConfigError, match="TEST_DAILY_STATS_CACHE_SECONDS"):
            load_settings({"TEST_DAILY_STATS_CACHE_SECONDS": "-1"})

    def test_set_test_ttl_refuses_to_run_in_production(self, monkeypatch):
        for key, value in PROD.items():
            monkeypatch.setenv(key, value)
        config.reset_settings()
        try:
            with pytest.raises(RuntimeError, match="production"):
                daily_stats.DailyStatsCache().set_test_ttl(0)
        finally:
            for key in PROD:
                monkeypatch.delenv(key)
            config.reset_settings()

    def test_zero_ttl_recomputes_every_time(self):
        calls = []
        cache = daily_stats.DailyStatsCache(compute=lambda d: calls.append(d) or {"players": len(calls), "solved": 0})
        cache.set_test_ttl(0)
        assert cache.get(DAY)["players"] == 1
        assert cache.get(DAY)["players"] == 2

    @pytest.mark.parametrize("path", ["render.yaml", "backend/Dockerfile"])
    def test_deploy_config_never_sets_it(self, path):
        assert "TEST_DAILY_STATS_CACHE_SECONDS" not in (REPO / path).read_text()


class TestMinPlayersSetting:
    def test_defaults_to_showing_from_the_first_player(self):
        assert load_settings({}).daily_stats_min_players == 1
        assert load_settings(PROD).daily_stats_min_players == 1

    def test_can_be_raised(self):
        assert load_settings({"DAILY_STATS_MIN_PLAYERS": "10"}).daily_stats_min_players == 10

    @pytest.mark.parametrize("value", ["0", "-3", "ten"])
    def test_rejects_bad_values(self, value):
        with pytest.raises(ConfigError, match="DAILY_STATS_MIN_PLAYERS"):
            load_settings({"DAILY_STATS_MIN_PLAYERS": value})
