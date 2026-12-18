"""HTTP-level tests through FastAPI's TestClient.

The client is used without its context manager, so the app's lifespan (Mongo
client creation, index build, ESPN sync thread) never runs; each test patches
the specific service or DB call it exercises.
"""
from unittest.mock import MagicMock, patch

import pytest
from bson.objectid import ObjectId
from fastapi.testclient import TestClient
from pymongo.errors import ServerSelectionTimeoutError

import main
from app import ratelimit, roundtoken
from app.routes.game import MAX_EXCLUDE_IDS, _parse_exclude

client = TestClient(main.app)


class TestHealth:
    def test_health_is_200_without_touching_db(self):
        with patch("main.MongoDB.ping") as ping:
            resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json() == {"status": "healthy"}
        ping.assert_not_called()

    def test_root(self):
        assert client.get("/").json()["message"] == "Welcome to WhereDid API"

    # Uptime monitors often probe with HEAD; these used to answer 405.
    @pytest.mark.parametrize("path", ["/health", "/"])
    def test_head_is_200_with_no_body(self, path):
        with patch("main.MongoDB.ping") as ping:
            resp = client.head(path)
        assert resp.status_code == 200
        assert resp.content == b""
        assert resp.headers["content-type"].startswith("application/json")
        ping.assert_not_called()


class TestReady:
    def test_db_down_is_503(self):
        with patch("main.MongoDB.ping", return_value=False):
            resp = client.get("/ready")
        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "not_ready"
        assert body["database"] == "unreachable"
        assert body["players"] is None
        assert body["gameTimeZone"] == "America/New_York"

    def test_no_players_is_503(self):
        coll = MagicMock()
        coll.count_documents.return_value = 0
        with patch("main.MongoDB.ping", return_value=True), \
             patch("main.get_players_collection", return_value=coll), \
             patch("main.espn.last_synced_at", return_value=None):
            resp = client.get("/ready")
        assert resp.status_code == 503
        assert resp.json()["database"] == "ok"
        assert resp.json()["dataStale"] is True

    def test_synced_is_200(self):
        from datetime import datetime, timezone
        coll = MagicMock()
        coll.count_documents.return_value = 2600
        synced = datetime.now(timezone.utc)
        with patch("main.MongoDB.ping", return_value=True), \
             patch("main.get_players_collection", return_value=coll), \
             patch("main.espn.last_synced_at", return_value=synced):
            resp = client.get("/ready")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ready"
        assert body["players"] == 2600
        assert body["dataStale"] is False
        assert body["lastSyncAt"] == synced.isoformat()


class TestErrorMapping:
    def test_invalid_date_is_400(self):
        resp = client.get("/game/daily-challenge", params={"date": "2026-02-30"})
        assert resp.status_code == 400
        assert "calendar" in resp.json()["detail"]

    def test_db_unreachable_is_503(self):
        with patch("app.routes.game.GameService.get_daily_challenge",
                   side_effect=ServerSelectionTimeoutError("no servers")):
            resp = client.get("/game/daily-challenge")
        assert resp.status_code == 503
        assert resp.headers["retry-after"] == "10"
        assert "no servers" not in resp.text

    def test_daily_challenge_shape_unchanged(self):
        player = {"_id": ObjectId(), "name": "P", "league": "NBA", "image_url": "u", "college": "Duke"}
        with patch("app.routes.game.GameService.get_daily_challenge",
                   return_value={"date": "2026-01-01", "player": player}):
            resp = client.get("/game/daily-challenge", params={"difficulty": "hard"})
        assert resp.status_code == 200
        body = resp.json()
        assert {k: body[k] for k in ("date", "difficulty", "maxGuesses")} == {
            "date": "2026-01-01",
            "difficulty": "hard",
            "maxGuesses": 3,
        }
        # Original fields are unchanged; additive fame fields (team, tier...)
        # may appear, but the answer must never leak before reveal.
        expected = {"id": str(player["_id"]), "name": "P", "league": "NBA", "imageUrl": "u"}
        assert {k: body["player"].get(k) for k in expected} == expected
        assert "college" not in body["player"]
        assert "collegeLogo" not in body["player"]


class TestValidation:
    def test_oversized_guess_is_422(self):
        resp = client.post("/game/guess", json={
            "player_id": str(ObjectId()), "guessed_college": "x" * 101, "difficulty": "easy",
        })
        assert resp.status_code == 422

    def test_oversized_mascot_id_is_422(self):
        resp = client.post("/game/mascot/guess", json={
            "college_id": "1" * 65, "guessed_college": "Duke", "difficulty": "easy",
        })
        assert resp.status_code == 422

    def test_exclude_is_trimmed_and_capped(self):
        ids = [str(ObjectId()) for _ in range(600)]
        player = {"_id": ObjectId(), "name": "P", "league": "NBA", "image_url": ""}
        with patch("app.routes.game.GameService.get_random_player", return_value=player) as pick, \
             patch("app.routes.game.GameService.get_hints", return_value=[]):
            resp = client.get("/game/endless/next", params={"exclude": " , ".join(ids) + ",,"})
        assert resp.status_code == 200
        sent = pick.call_args.kwargs["exclude"]
        assert sent == ids[-500:]


class TestParseExclude:
    def test_missing_or_blank_is_empty(self):
        for raw in (None, "", " , ,"):
            assert _parse_exclude(raw) == []

    def test_strips_whitespace_and_drops_empty_entries(self):
        assert _parse_exclude(" a , b,,c ") == ["a", "b", "c"]

    def test_under_cap_keeps_every_id_in_order(self):
        ids = [str(ObjectId()) for _ in range(10)]
        assert _parse_exclude(",".join(ids)) == ids

    def test_over_cap_returns_exactly_cap_ids_from_input(self):
        ids = [str(ObjectId()) for _ in range(MAX_EXCLUDE_IDS + 100)]
        sent = _parse_exclude(",".join(ids))
        assert len(sent) == MAX_EXCLUDE_IDS
        assert len(set(sent)) == MAX_EXCLUDE_IDS
        assert set(sent) <= set(ids)


class TestRateLimit:
    @pytest.fixture
    def limit_two(self, monkeypatch):
        monkeypatch.setenv("GUESS_RATE_LIMIT_PER_MINUTE", "2")
        from app import config
        config.reset_settings()
        ratelimit.reset_guess_limiter()

    def _guess(self):
        player = {"_id": ObjectId(), "name": "P", "league": "NBA", "image_url": "", "college": "Duke"}
        token = roundtoken.issue(roundtoken.new_round(roundtoken.ENDLESS, str(player["_id"]), "easy", 1))
        with patch("app.routes.game.GameService.check_guess", return_value=(False, player)):
            return client.post("/game/guess", json={
                "player_id": str(player["_id"]), "guessed_college": "UNC", "difficulty": "easy",
                "round_token": token,
            })

    def test_429_after_limit(self, limit_two):
        assert self._guess().status_code == 200
        assert self._guess().status_code == 200
        resp = self._guess()
        assert resp.status_code == 429
        assert int(resp.headers["retry-after"]) > 0

    def test_mascot_guess_shares_limit(self, limit_two):
        self._guess()
        self._guess()
        resp = client.post("/game/mascot/guess", json={
            "college_id": "1", "guessed_college": "Duke", "difficulty": "easy",
        })
        assert resp.status_code == 429

    def test_read_endpoints_not_limited(self, limit_two):
        for _ in range(5):
            assert client.get("/health").status_code == 200


class TestCors:
    def test_configured_origin_allowed(self):
        resp = client.options("/game/guess", headers={
            "Origin": "https://wheredid.example",
            "Access-Control-Request-Method": "POST",
        })
        assert resp.status_code == 200
        assert resp.headers["access-control-allow-origin"] == "https://wheredid.example"

    def test_unknown_origin_rejected(self):
        resp = client.options("/game/guess", headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "POST",
        })
        assert "access-control-allow-origin" not in resp.headers


class TestPlayerSearch:
    def test_search_skips_inactive_players(self):
        coll = MagicMock()
        coll.find.return_value.limit.return_value = []
        with patch("app.routes.players.get_players_collection", return_value=coll):
            assert client.get("/players/search", params={"q": "jam"}).status_code == 200
        assert coll.find.call_args.args[0]["active"] == {"$ne": False}


class TestRequestLog:
    def test_request_log_includes_client_ip_from_configured_header(self, monkeypatch, caplog):
        from app import config
        monkeypatch.setenv("CLIENT_IP_HEADER", "CF-Connecting-IP")
        config.reset_settings()
        with caplog.at_level("INFO", logger="wheredid"):
            client.get("/", headers={"CF-Connecting-IP": "198.51.100.7"})
        records = [r for r in caplog.records if r.name == "wheredid" and getattr(r, "path", None) == "/"]
        assert records and records[-1].client_ip == "198.51.100.7"


class TestObservabilityClientIp:
    """The admin lockout and /events limiter must not trust a spoofed XFF."""

    def _scope(self, headers):
        return {
            "type": "http",
            "headers": [(k.lower().encode(), v.encode()) for k, v in headers.items()],
            "client": ("10.0.0.5", 1234),
        }

    def test_leftmost_forwarded_for_is_not_trusted(self, monkeypatch):
        from app import config
        from app.observability.middleware import _client_ip
        monkeypatch.delenv("CLIENT_IP_HEADER", raising=False)
        monkeypatch.setenv("TRUST_PROXY_HEADERS", "true")
        config.reset_settings()
        try:
            ip = _client_ip(self._scope({"X-Forwarded-For": "1.2.3.4, 198.51.100.7"}))
        finally:
            config.reset_settings()
        assert ip == "198.51.100.7"

    def test_configured_header_wins(self, monkeypatch):
        from app import config
        from app.observability.middleware import _client_ip
        monkeypatch.setenv("CLIENT_IP_HEADER", "CF-Connecting-IP")
        config.reset_settings()
        try:
            ip = _client_ip(self._scope({"CF-Connecting-IP": "203.0.113.9", "X-Forwarded-For": "1.2.3.4"}))
        finally:
            config.reset_settings()
        assert ip == "203.0.113.9"
