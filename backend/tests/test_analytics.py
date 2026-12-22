"""Tests for game analytics: event validation, privacy hashing, the
non-blocking writer, POST /events, server-side hooks and aggregations.
Mongo is replaced by tests.obs_helpers.FakeCollection."""
import json
from datetime import date
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from bson.objectid import ObjectId
from fastapi import FastAPI

from app.analytics import aggregations as agg
from app.analytics import hooks, store
from app.analytics.events import (
    EventValidationError, clean_guess, daily_result_doc, guess_doc, validate_client_event,
)
from app.analytics.ratelimit import RateLimiter
from app.observability.middleware import ObservabilityMiddleware
from app.routes import events as events_route
from tests.obs_helpers import FakeCollection, call

TODAY = date(2026, 3, 10)


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

class TestValidateClientEvent:
    def test_daily_finish(self):
        doc, cid = validate_client_event(
            {"type": "daily_finish", "date": "2026-03-10", "won": True, "guesses": 3,
             "difficulty": "hard", "league": "NBA", "cid": "abcd-1234-efgh", "junk": "ignored"},
            now=TODAY,
        )
        assert doc == {"t": "daily_finish", "m": "daily", "d": "2026-03-10", "w": True, "g": 3,
                       "df": "hard", "lg": "NBA"}
        assert cid == "abcd-1234-efgh"

    def test_endless_end_uses_server_date(self):
        doc, _ = validate_client_event({"type": "endless_end", "score": 12, "date": "1999-01-01"}, now=TODAY)
        assert doc == {"t": "endless_end", "m": "endless", "d": "2026-03-10", "s": 12}

    @pytest.mark.parametrize("payload", [
        None,
        [],
        "daily_finish",
        {"type": "guess"},                               # server-only type
        {"type": "daily_result", "date": "2026-03-10", "won": True, "guesses": 1},  # server-only
        {"type": "drop_table"},                          # not whitelisted
        {"type": "daily_start"},                         # missing date
        {"type": "daily_start", "date": "2026-13-40"},   # not a real date
        {"type": "daily_start", "date": "2026-01-01"},   # too far from today
        {"type": "daily_finish", "date": "2026-03-10", "won": "yes", "guesses": 2},
        {"type": "daily_finish", "date": "2026-03-10", "won": True, "guesses": 0},
        {"type": "daily_finish", "date": "2026-03-10", "won": True, "guesses": True},
        {"type": "endless_end", "score": -1},
        {"type": "endless_end", "score": 10**9},
        {"type": "mascot_end", "score": 1.5},
        {"type": "mascot_end", "score": 1, "difficulty": "nightmare"},
        {"type": "endless_end", "score": 1, "league": "MLB"},
        {"type": "endless_end", "score": 1, "cid": "short"},
        {"type": "endless_end", "score": 1, "cid": "has spaces in it"},
    ])
    def test_rejects_bad_events(self, payload):
        with pytest.raises(EventValidationError):
            validate_client_event(payload, now=TODAY)

    def test_allows_small_clock_skew(self):
        validate_client_event({"type": "daily_start", "date": "2026-03-11"}, now=TODAY)
        validate_client_event({"type": "daily_start", "date": "2026-03-08"}, now=TODAY)


class TestGuessDoc:
    def test_wrong_guess_keeps_cleaned_text_and_daily_player(self):
        doc = guess_doc("daily", False, difficulty="easy", league="NFL", guess_text="  Ohio   STATE!!",
                        player_id="p1", tier="A", day="2026-03-10")
        assert doc == {"t": "guess", "m": "daily", "d": "2026-03-10", "ok": False, "df": "easy",
                       "lg": "NFL", "x": "ohio state", "p": "p1", "tr": "A"}

    def test_correct_guess_drops_text_and_endless_drops_player(self):
        doc = guess_doc("endless", True, guess_text="Duke", player_id="p1", day="2026-03-10")
        assert "x" not in doc and "p" not in doc

    def test_guess_text_strips_markup(self):
        assert clean_guess("<b>Duke</b>") == "bdukeb"

    def test_guess_text_is_capped(self):
        assert len(clean_guess("a" * 500)) == 48
        assert clean_guess("   ") is None
        assert clean_guess(123) is None


# ---------------------------------------------------------------------------
# Privacy hashing + writer
# ---------------------------------------------------------------------------

class TestClientHash:
    def test_rotates_daily_and_hides_inputs(self):
        a = store.client_hash("2026-03-10", ip="1.2.3.4", user_agent="UA", salt="s")
        b = store.client_hash("2026-03-11", ip="1.2.3.4", user_agent="UA", salt="s")
        assert a != b and len(a) == 16
        assert "1.2.3.4" not in a

    def test_stable_within_a_day_and_salt_matters(self):
        assert store.client_hash("d", client_id="abc12345", salt="s") == store.client_hash("d", client_id="abc12345", salt="s")
        assert store.client_hash("d", client_id="abc12345", salt="s") != store.client_hash("d", client_id="abc12345", salt="t")


class TestEventWriter:
    def test_flush_hashes_identity_and_sets_ttl(self, monkeypatch):
        coll = FakeCollection()
        monkeypatch.setattr(store, "get_events_collection", lambda: coll)
        monkeypatch.setattr(store, "_salt", "fixed")
        w = store.EventWriter()
        monkeypatch.setattr(w, "_ensure_thread", lambda: None)
        assert w.enqueue({"t": "guess", "d": "2026-03-10", "ok": True}, ip="9.9.9.9", user_agent="UA")
        assert w.enqueue({"t": "endless_end", "d": "2026-03-10", "s": 3}, client_id="client-123")
        assert w.flush() == 2
        g, e = coll.docs
        assert "9.9.9.9" not in json.dumps(g, default=str) and len(g["c"]) == 16
        assert (g["exp"] - e["exp"]).days == -60  # guesses: 30d, others: 90d
        assert ({"keys": "exp", "ttl": 0} == {"keys": coll.indexes[0][0], "ttl": coll.indexes[0][1]["expireAfterSeconds"]})

    def test_queue_is_bounded_and_drops(self, monkeypatch):
        w = store.EventWriter(maxsize=2)
        monkeypatch.setattr(w, "_ensure_thread", lambda: None)
        results = [w.enqueue({"t": "guess"}) for _ in range(5)]
        assert results == [True, True, False, False, False]
        assert w.stats["dropped"] == 3

    def test_daily_cap(self, monkeypatch):
        monkeypatch.setenv("ANALYTICS_MAX_EVENTS_PER_DAY", "1")
        w = store.EventWriter()
        monkeypatch.setattr(w, "_ensure_thread", lambda: None)
        assert w.enqueue({"t": "guess"}) is True
        assert w.enqueue({"t": "guess"}) is False

    def test_disabled(self, monkeypatch):
        monkeypatch.setenv("ANALYTICS_ENABLED", "false")
        assert store.EventWriter().enqueue({"t": "guess"}) is False

    def test_mongo_failure_is_swallowed(self, monkeypatch):
        def boom():
            raise RuntimeError("mongo down")
        monkeypatch.setattr(store, "get_events_collection", boom)
        monkeypatch.setattr(store, "_salt", "fixed")
        w = store.EventWriter()
        monkeypatch.setattr(w, "_ensure_thread", lambda: None)
        w.enqueue({"t": "guess", "d": "2026-03-10"})
        assert w.flush() == 0
        assert w.stats["failed"] == 1


class TestRateLimiter:
    def test_burst_then_refill(self):
        rl = RateLimiter(rate_per_min=60, burst=2)
        assert [rl.allow("k", now=0), rl.allow("k", now=0), rl.allow("k", now=0)] == [True, True, False]
        assert rl.allow("k", now=1.0) is True  # 1 token/sec

    def test_keys_are_bounded(self):
        rl = RateLimiter(rate_per_min=60, burst=1, max_keys=3)
        for i in range(10):
            rl.allow(f"k{i}")
        assert len(rl) == 3


# ---------------------------------------------------------------------------
# POST /events
# ---------------------------------------------------------------------------

@pytest.fixture
def events_app(monkeypatch):
    queued = []
    monkeypatch.setattr(events_route.writer, "enqueue", lambda doc, **kw: queued.append((doc, kw)) or True)
    monkeypatch.setattr(events_route, "limiter", RateLimiter(rate_per_min=1, burst=3))
    app = FastAPI()
    app.include_router(events_route.router)
    app.add_middleware(ObservabilityMiddleware)
    return app, queued


class TestEventsEndpoint:
    def test_accepts_text_plain_json(self, events_app):
        app, queued = events_app
        body = json.dumps({"type": "mascot_end", "score": 4, "cid": "abcdefgh-1"}).encode()
        status, _, _ = call(app, "POST", "/events", headers={"Content-Type": "text/plain"}, body=body)
        assert status == 204
        doc, kw = queued[0]
        assert doc["t"] == "mascot_end" and doc["s"] == 4
        assert kw["client_id"] == "abcdefgh-1"

    def test_a_client_cannot_send_a_daily_result(self, events_app):
        app, queued = events_app
        body = json.dumps({"type": "daily_result", "date": TODAY.isoformat(), "won": True, "guesses": 1,
                           "difficulty": "hard"}).encode()
        status, _, resp = call(app, "POST", "/events", body=body)
        assert status == 400
        assert "type must be one of" in resp["detail"]
        assert queued == []

    def test_rejects_invalid_and_non_json(self, events_app):
        app, queued = events_app
        assert call(app, "POST", "/events", body=b'{"type":"guess"}')[0] == 400
        assert call(app, "POST", "/events", body=b"not json")[0] == 400
        assert queued == []

    def test_rejects_oversized_body(self, events_app):
        app, _ = events_app
        big = json.dumps({"type": "endless_end", "score": 1, "pad": "x" * 5000}).encode()
        assert call(app, "POST", "/events", body=big)[0] == 413

    def test_rate_limited_per_client(self, events_app):
        app, _ = events_app
        body = json.dumps({"type": "endless_end", "score": 1}).encode()
        codes = [call(app, "POST", "/events", body=body, client_ip="5.5.5.5")[0] for _ in range(4)]
        assert codes == [204, 204, 204, 429]
        assert call(app, "POST", "/events", body=body, client_ip="6.6.6.6")[0] == 204


# ---------------------------------------------------------------------------
# Server-side hooks
# ---------------------------------------------------------------------------

class TestHooks:
    @staticmethod
    def _round(mode, difficulty="medium", day=None):
        return SimpleNamespace(mode=mode, difficulty=difficulty, date=day)

    def test_daily_guess_uses_the_round_date_and_difficulty(self, monkeypatch):
        pid = ObjectId()
        queued = []
        monkeypatch.setattr(hooks.writer, "enqueue", lambda doc, **kw: queued.append(doc))
        # The body's difficulty is client-controlled; the token's is what was judged.
        guess = SimpleNamespace(difficulty="easy", guessed_college="Kentucky")
        hooks.record_guess(guess, self._round("daily", "medium", "2026-03-10"), False,
                           {"_id": pid, "league": "NBA", "tier": "superstar"})
        assert queued == [{"t": "guess", "m": "daily", "d": "2026-03-10", "ok": False, "df": "medium",
                           "lg": "NBA", "x": "kentucky", "p": str(pid), "tr": "superstar"}]

    def test_endless_guess_on_a_daily_player_stays_endless(self, monkeypatch):
        queued = []
        monkeypatch.setattr(hooks.writer, "enqueue", lambda doc, **kw: queued.append(doc))
        hooks.record_guess(SimpleNamespace(difficulty="easy", guessed_college="Duke"),
                           self._round("endless", "hard"), True, {"_id": ObjectId(), "league": "NFL"})
        doc = queued[0]
        assert doc["m"] == "endless" and doc["ok"] is True and doc["df"] == "hard"
        assert "p" not in doc

    def test_mascot_guess_uses_the_round_difficulty(self, monkeypatch):
        queued = []
        monkeypatch.setattr(hooks.writer, "enqueue", lambda doc, **kw: queued.append(doc))
        hooks.record_mascot_guess(SimpleNamespace(difficulty="easy", guessed_college="x"),
                                  self._round("mascot", "hard"), True, {"_id": "1"})
        assert queued[0]["m"] == "mascot" and queued[0]["df"] == "hard"

    @staticmethod
    def _ended(mode="daily", outcome="won", guesses=2, difficulty="medium", day="2026-03-10"):
        return SimpleNamespace(mode=mode, difficulty=difficulty, date=day, outcome=outcome, guesses=guesses,
                               over=outcome != "playing")

    def test_daily_result_comes_from_the_round(self, monkeypatch):
        queued = []
        monkeypatch.setattr(hooks.writer, "enqueue", lambda doc, **kw: queued.append(doc))
        hooks.record_daily_result(self._ended(outcome="won", guesses=2), {"_id": ObjectId(), "league": "NFL"})
        hooks.record_daily_result(self._ended(outcome="lost", guesses=3, difficulty="hard"), None)
        assert queued == [
            {"t": "daily_result", "m": "daily", "d": "2026-03-10", "w": True, "g": 2, "df": "medium", "lg": "NFL"},
            {"t": "daily_result", "m": "daily", "d": "2026-03-10", "w": False, "g": 3, "df": "hard"},
        ]

    def test_no_daily_result_mid_round_or_outside_the_daily(self, monkeypatch):
        queued = []
        monkeypatch.setattr(hooks.writer, "enqueue", lambda doc, **kw: queued.append(doc))
        hooks.record_daily_result(self._ended(outcome="playing", guesses=1), None)
        hooks.record_daily_result(self._ended(mode="endless", outcome="won", day=None), None)
        hooks.record_daily_result(self._ended(day=None), None)
        assert queued == []

    def test_daily_result_doc_drops_unknown_choices(self):
        assert daily_result_doc("2026-03-10", "nightmare", True, 1, league="MLB") == {
            "t": "daily_result", "m": "daily", "d": "2026-03-10", "w": True, "g": 1}

    def test_hooks_never_raise(self, monkeypatch):
        def boom(*a, **k):
            raise RuntimeError("x")
        monkeypatch.setattr(hooks.writer, "enqueue", boom)
        hooks.record_mascot_guess(SimpleNamespace(difficulty="hard", guessed_college="x"),
                                  self._round("mascot"), False, {"_id": "1"})
        hooks.record_guess(None, None, False, None)
        hooks.record_daily_result(None, None)
        hooks.record_daily_result(self._ended(), {"_id": "1"})


# ---------------------------------------------------------------------------
# Aggregations
# ---------------------------------------------------------------------------

def _events():
    ev = []
    # 2026-03-01: 3 daily players (2 win), 1 endless-only player
    ev += [
        {"t": "daily_start", "d": "2026-03-01", "m": "daily", "c": "a"},
        {"t": "daily_finish", "d": "2026-03-01", "m": "daily", "c": "a", "w": True, "g": 1},
        {"t": "daily_finish", "d": "2026-03-01", "m": "daily", "c": "b", "w": True, "g": 3},
        {"t": "daily_finish", "d": "2026-03-01", "m": "daily", "c": "c", "w": False, "g": 4},
        {"t": "guess", "d": "2026-03-01", "m": "daily", "c": "c", "ok": False, "x": "duke"},
        {"t": "guess", "d": "2026-03-01", "m": "daily", "c": "b", "ok": False, "x": "duke"},
        {"t": "guess", "d": "2026-03-01", "m": "daily", "c": "b", "ok": True, "tr": "star"},
        {"t": "endless_end", "d": "2026-03-01", "m": "endless", "c": "a", "s": 5},
        {"t": "endless_end", "d": "2026-03-01", "m": "endless", "c": "d", "s": 2},
        {"t": "guess", "d": "2026-03-01", "m": "endless", "c": "d", "ok": False, "x": "ucla", "tr": "deep"},
    ]
    # 2026-03-02: a hard daily, everyone loses
    ev += [
        {"t": "daily_finish", "d": "2026-03-02", "m": "daily", "c": "e", "w": False, "g": 4},
        {"t": "daily_finish", "d": "2026-03-02", "m": "daily", "c": "f", "w": False, "g": 4},
        {"t": "daily_finish", "d": "2026-03-02", "m": "daily", "c": "g", "w": True, "g": 4},
        {"t": "mascot_end", "d": "2026-03-02", "m": "mascot", "c": "e", "s": 7},
        {"t": "guess", "d": "2026-03-02", "m": "mascot", "c": "e", "ok": False, "x": "georgia"},
    ]
    # outside the range
    ev.append({"t": "daily_finish", "d": "2026-02-01", "m": "daily", "c": "z", "w": False, "g": 4})
    return ev


class TestAggregations:
    def test_full_run(self):
        pid = ObjectId()
        players = FakeCollection([{"_id": pid, "name": "Hard Guy", "league": "NFL", "college": "Rice", "tier": "deep"},
                                  {"_id": ObjectId(), "tier": "star"}])
        challenges = FakeCollection([{"kind": "daily", "date": "2026-03-02", "player_id": str(pid)}])
        res = agg.run("2026-03-01", "2026-03-03", FakeCollection(_events()), players, challenges, min_plays=3)

        d1, d2, d3 = res["days"]
        assert d1["active"] == 4                       # a, b, c, d
        assert d1["active_by_mode"] == {"daily": 3, "endless": 2, "mascot": 0}
        assert d1["plays"] == {"daily": 3, "endless": 2, "mascot": 0}
        assert d1["daily_starts"] == 1 and d1["guesses"] == 4
        assert d1["win_rate"] == pytest.approx(2 / 3, abs=1e-4)
        assert d2["win_rate"] == pytest.approx(1 / 3, abs=1e-4)
        assert d3["win_rate"] is None and d3["active"] == 0

        assert res["guess_distribution"] == {"1": 1, "3": 1, "4": 1, "X": 3}
        assert res["totals"]["daily_finishes"] == 6 and res["totals"]["daily_win_rate"] == 0.5

        hardest = res["hardest_dailies"]
        assert [h["date"] for h in hardest] == ["2026-03-02", "2026-03-01"]
        assert hardest[0]["player"]["name"] == "Hard Guy"
        assert hardest[1]["top_wrong"] == [{"guess": "duke", "n": 2}]

        wrong = res["wrong_guesses"]
        assert wrong["all"][0] == {"guess": "duke", "n": 2}
        assert wrong["mascot"] == [{"guess": "georgia", "n": 1}]

        assert res["scores"]["endless"] == {"games": 2, "mean": 3.5, "max": 5,
                                            "buckets": [{"score": 2, "n": 1}, {"score": 5, "n": 1}]}
        assert res["scores"]["mascot"]["games"] == 1

        tiers = res["tiers"]
        assert tiers["available"] is True
        assert {t["tier"]: t["accuracy"] for t in tiers["guesses"]} == {"deep": 0.0, "star": 1.0}
        assert {t["tier"]: t["players"] for t in tiers["players"]} == {"deep": 1, "star": 1}

    def test_hardest_respects_min_plays(self):
        rows = [{"_id": {"d": "2026-03-01", "w": False, "g": 4}, "n": 2}]
        assert agg.hardest_dailies(rows, min_plays=3) == []
        assert agg.hardest_dailies(rows, min_plays=2)[0]["win_rate"] == 0.0

    def test_every_pipeline_matches_on_indexed_date_range(self):
        for build in (agg.pipeline_plays, agg.pipeline_active, agg.pipeline_active_total,
                      agg.pipeline_daily_results, agg.pipeline_wrong_guesses, agg.pipeline_scores,
                      agg.pipeline_tiers, agg.pipeline_daily_wrong_guesses):
            first = build("2026-01-01", "2026-01-31")[0]
            assert first["$match"]["d"] == {"$gte": "2026-01-01", "$lte": "2026-01-31"}

    def test_no_tier_data(self):
        res = agg.run("2026-03-01", "2026-03-01", FakeCollection([]), FakeCollection([]), FakeCollection([]))
        assert res["tiers"] == {"available": False, "guesses": [], "players": []}
        assert res["guess_distribution"] == {}
