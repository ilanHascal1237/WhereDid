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


def stats_for(docs, day=DAY):
    return agg.run_daily_stats(day, FakeCollection(docs))


@pytest.fixture(autouse=True)
def _fresh_cache():
    daily_stats.cache.clear()
    daily_stats.buckets_cache.clear()
    yield
    daily_stats.cache.clear()
    daily_stats.buckets_cache.clear()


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
                               "buckets": None}

    def test_past_date(self, monkeypatch):
        self._events(monkeypatch, self._day("2026-01-05", lost=10))
        resp = client.get("/game/daily-stats", params={"date": "2026-01-05"})
        assert resp.status_code == 200
        assert resp.json() == {"date": "2026-01-05", "players": 10, "finished": 10, "solved": 0, "solvedRate": 0,
                               "buckets": None}

    def test_rate_is_null_until_someone_finishes(self, monkeypatch):
        self._events(monkeypatch, self._day("2026-01-05", started=10))
        body = client.get("/game/daily-stats", params={"date": "2026-01-05"}).json()
        assert body["players"] == 10
        assert body["finished"] == 0
        assert body["solvedRate"] is None

    def test_below_the_minimum_only_the_rate_is_hidden(self, monkeypatch):
        self._events(monkeypatch, self._day("2026-01-05", started=2, won=7))
        resp = client.get("/game/daily-stats", params={"date": "2026-01-05"})
        assert resp.status_code == 200
        assert resp.json() == {"date": "2026-01-05", "players": 9, "finished": None, "solved": None,
                               "solvedRate": None, "buckets": None}

    def test_one_player_is_counted(self, monkeypatch):
        self._events(monkeypatch, self._day("2026-01-05", won=1))
        body = client.get("/game/daily-stats", params={"date": "2026-01-05"}).json()
        assert body["players"] == 1
        assert body["solvedRate"] is None

    def test_empty_day_is_zero(self, monkeypatch):
        self._events(monkeypatch, [])
        body = client.get("/game/daily-stats", params={"date": "2026-01-05"}).json()
        assert body["players"] == 0

    def test_minimum_is_configurable(self, monkeypatch):
        self._events(monkeypatch, self._day("2026-01-05", won=2))
        monkeypatch.setenv("DAILY_STATS_MIN_PLAYERS", "2")
        config.reset_settings()
        try:
            body = client.get("/game/daily-stats", params={"date": "2026-01-05"}).json()
        finally:
            monkeypatch.delenv("DAILY_STATS_MIN_PLAYERS")
            config.reset_settings()
        assert body["players"] == 2
        assert body["solvedRate"] == 100

    def test_no_per_player_data_in_response(self, monkeypatch):
        docs = self._day("2026-01-05", lost=10) + [ev("daily_start", "secret-hash", d="2026-01-05")]
        self._events(monkeypatch, docs)
        resp = client.get("/game/daily-stats", params={"date": "2026-01-05"})
        assert set(resp.json()) == {"date", "players", "finished", "solved", "solvedRate", "buckets"}
        assert "secret-hash" not in resp.text

    def test_cached_between_requests(self, monkeypatch):
        coll = self._events(monkeypatch, self._day("2026-01-05", started=10))
        first = client.get("/game/daily-stats", params={"date": "2026-01-05"}).json()
        coll.docs.append(ev("daily_start", "late", d="2026-01-05"))
        second = client.get("/game/daily-stats", params={"date": "2026-01-05"}).json()
        assert first == second
        assert first["players"] == 10
        assert len(coll.pipelines) == 4  # players, finishers, solvers and buckets, once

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
    def test_defaults_to_10(self):
        assert load_settings({}).daily_stats_min_players == 10
        assert load_settings(PROD).daily_stats_min_players == 10

    def test_can_be_lowered(self):
        assert load_settings({"DAILY_STATS_MIN_PLAYERS": "1"}).daily_stats_min_players == 1

    @pytest.mark.parametrize("value", ["0", "-3", "ten"])
    def test_rejects_bad_values(self, value):
        with pytest.raises(ConfigError, match="DAILY_STATS_MIN_PLAYERS"):
            load_settings({"DAILY_STATS_MIN_PLAYERS": value})
