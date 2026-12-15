"""Regression tests for the findings in docs/security.md.

Each class names the finding it guards. No Mongo or network is needed:
apps are driven through the raw ASGI helper in tests/obs_helpers.py or
FastAPI's TestClient.
"""
import asyncio
import json
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app import config
from app.analytics import store
from app.analytics.ratelimit import RateLimiter as TokenBucket
from app.observability.middleware import ObservabilityMiddleware, printable
from app.ratelimit import RateLimiter, rate_limit_key
from app.routes import admin
from app.routes import events as events_route
from app.security import (
    API_CSP, BodyLimitMiddleware, RateLimitMiddleware, SecurityHeadersMiddleware,
)
from tests.obs_helpers import FakeCollection, call

BACKEND = Path(__file__).resolve().parents[1]
LONG_TOKEN = "t" * 40


def _echo_app():
    app = FastAPI()

    @app.post("/game/guess")
    async def guess(payload: dict):
        return {"n": len(json.dumps(payload))}

    @app.get("/game/endless/next")
    def endless():
        return {"ok": True}

    @app.get("/players/{pid}")
    def player(pid: str):
        return {"id": pid}

    @app.get("/health")
    def health():
        return {"ok": True}

    return app


# ---------------------------------------------------------------------------
# HIGH: no request body limit (one 200 MB POST took the process past 600 MB)
# ---------------------------------------------------------------------------

class TestBodyLimit:
    def _app(self, **kw):
        app = _echo_app()
        app.add_middleware(BodyLimitMiddleware, max_bytes=1024, **kw)
        return app

    def test_small_body_passes_through(self):
        status, _, body = call(self._app(), "POST", "/game/guess",
                               headers={"content-type": "application/json"}, body=b'{"a": "b"}')
        assert status == 200 and body == {"n": 10}

    def test_declared_oversize_is_rejected_before_reading(self):
        status, _, body = call(self._app(), "POST", "/game/guess",
                               headers={"content-type": "application/json", "content-length": "200000000"})
        assert status == 413 and body["detail"] == "Request body too large"

    def test_undeclared_oversize_is_rejected(self):
        # chunked / no Content-Length: counted as it arrives
        status, _, _ = call(self._app(), "POST", "/game/guess",
                            headers={"content-type": "application/json"}, body=b"x" * 5000)
        assert status == 413

    def test_bad_content_length(self):
        assert call(self._app(), "POST", "/game/guess", headers={"content-length": "abc"})[0] == 400

    def test_slow_body_times_out(self):
        app = self._app(timeout=0.2)
        messages = []

        async def receive():
            await asyncio.sleep(5)  # never sends the body

        async def send(m):
            messages.append(m)

        scope = {"type": "http", "method": "POST", "path": "/game/guess", "headers": [],
                 "query_string": b"", "client": ("1.1.1.1", 1), "server": ("t", 80),
                 "scheme": "http", "root_path": "", "http_version": "1.1"}
        asyncio.run(app(scope, receive, send))
        assert messages[0]["status"] == 408

    def test_main_app_has_the_limit(self):
        import main
        client = TestClient(main.app)
        resp = client.post("/game/guess", content=b"{" + b" " * 100_000 + b"}",
                           headers={"content-type": "application/json"})
        assert resp.status_code == 413


# ---------------------------------------------------------------------------
# MEDIUM: missing API security headers, `server: uvicorn`, cacheable tokens
# ---------------------------------------------------------------------------

class TestSecurityHeaders:
    def _call(self, path):
        app = _echo_app()
        app.add_middleware(SecurityHeadersMiddleware)
        return call(app, "GET", path)

    def test_json_api_headers(self):
        status, headers, _ = self._call("/players/abc")
        assert status == 200
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["content-security-policy"] == API_CSP
        assert headers["referrer-policy"] == "no-referrer"
        assert headers["x-frame-options"] == "DENY"
        assert "cache-control" not in headers

    def test_round_token_and_admin_responses_are_no_store(self):
        _, headers, _ = self._call("/game/endless/next")
        assert headers["cache-control"] == "no-store"

    def test_main_app_sends_them_and_no_server_header(self):
        import main
        resp = TestClient(main.app).get("/health")
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert "server" not in resp.headers
        assert "no-store" in TestClient(main.app).get("/admin/overview").headers.get("cache-control", "")


class TestDocsDisabledInProduction:
    def test_production_app_has_no_docs_or_schema(self):
        env = {
            "PATH": os.environ.get("PATH", ""),
            "APP_ENV": "production",
            "MONGODB_URL": "mongodb://127.0.0.1:1",
            "FRONTEND_URL": "https://wheredid.example",
            "ROUND_TOKEN_SECRET": "s" * 40,
            "AUTO_SYNC": "false",
        }
        code = ("import main; a = main.app; "
                "print(a.docs_url, a.redoc_url, a.openapi_url)")
        out = subprocess.run([sys.executable, "-c", code], cwd=BACKEND, env=env,
                             capture_output=True, text=True, timeout=60)
        assert out.returncode == 0, out.stderr
        assert out.stdout.strip().splitlines()[-1] == "None None None"

    def test_development_keeps_docs(self):
        import main
        assert main.app.docs_url == "/docs"


# ---------------------------------------------------------------------------
# MEDIUM: no app-wide per-client limit; expensive routes unbounded
# ---------------------------------------------------------------------------

class TestRateLimitMiddleware:
    def _app(self, per_minute=1000, heavy=2):
        app = _echo_app()
        app.add_middleware(RateLimitMiddleware, per_minute=per_minute, heavy_per_minute=heavy)
        return app

    def test_heavy_route_limited_per_client(self):
        app = self._app(heavy=4)  # burst 2
        codes = [call(app, "GET", "/game/endless/next", client_ip="7.7.7.7")[0] for _ in range(3)]
        assert codes == [200, 200, 429]
        assert call(app, "GET", "/game/endless/next", client_ip="7.7.7.8")[0] == 200
        # cheap routes from the same client still work
        assert call(app, "GET", "/players/x", client_ip="7.7.7.7")[0] == 200

    def test_global_limit_and_health_exempt(self):
        app = self._app(per_minute=4, heavy=0)  # burst 2
        codes = [call(app, "GET", "/players/x", client_ip="8.8.8.8")[0] for _ in range(3)]
        assert codes == [200, 200, 429]
        assert call(app, "GET", "/health", client_ip="8.8.8.8")[0] == 200

    def test_429_has_retry_after(self):
        app = self._app(per_minute=2)
        call(app, "GET", "/players/x")
        status, headers, _ = call(app, "GET", "/players/x")
        assert status == 429 and int(headers["retry-after"]) >= 1

    def test_ipv6_rotation_within_a_64_shares_a_bucket(self, monkeypatch):
        monkeypatch.setenv("CLIENT_IP_HEADER", "CF-Connecting-IP")
        config.reset_settings()
        app = self._app(per_minute=2)  # burst 1
        first = call(app, "GET", "/players/x", headers={"CF-Connecting-IP": "2001:db8:1:2::1"})[0]
        second = call(app, "GET", "/players/x", headers={"CF-Connecting-IP": "2001:db8:1:2::abcd"})[0]
        assert (first, second) == (200, 429)


class TestRateLimitKey:
    def test_ipv4_is_the_address(self):
        assert rate_limit_key("203.0.113.9") == "203.0.113.9"

    def test_ipv6_is_the_64(self):
        assert rate_limit_key("2001:db8:aaaa:bbbb:1:2:3:4") == "2001:db8:aaaa:bbbb::/64"
        assert rate_limit_key("2001:db8:aaaa:bbbb::1") == rate_limit_key("2001:db8:aaaa:bbbb:ffff::9")

    def test_ipv4_mapped(self):
        assert rate_limit_key("::ffff:198.51.100.1") == "198.51.100.1"

    def test_garbage_passes_through(self):
        assert rate_limit_key("unknown") == "unknown"
        assert rate_limit_key("") == "unknown"


class TestGuessLimiterIsBounded:
    def test_table_is_capped_under_a_flood_of_keys(self):
        rl = RateLimiter(5, window=60, clock=lambda: 1000.0)
        rl.SWEEP_THRESHOLD = 10
        rl.MAX_KEYS = 100
        for i in range(5000):
            rl.hit(f"k{i}")
        assert len(rl._hits) <= 2 * rl.MAX_KEYS


# ---------------------------------------------------------------------------
# HIGH: admin lockout didn't lock (right token accepted during lockout),
#       IP rotation bypassed it, and a short ADMIN_TOKEN was accepted
# ---------------------------------------------------------------------------

@pytest.fixture
def admin_app(monkeypatch):
    monkeypatch.setenv("ADMIN_TOKEN", LONG_TOKEN)
    monkeypatch.setattr(admin, "_failed_auth", TokenBucket(rate_per_min=10, burst=10))
    monkeypatch.setattr(admin, "_failed_auth_global", TokenBucket(rate_per_min=30, burst=60, max_keys=1))
    a = FastAPI()
    a.include_router(admin.router)
    a.add_middleware(ObservabilityMiddleware)
    return a


GOOD = {"Authorization": f"Bearer {LONG_TOKEN}"}
BAD = {"Authorization": "Bearer nope"}


class TestAdminLockout:
    def test_correct_token_refused_while_locked_out(self, admin_app):
        for _ in range(10):
            assert call(admin_app, "GET", "/admin/metrics", headers=BAD, client_ip="9.9.9.9")[0] == 401
        assert call(admin_app, "GET", "/admin/metrics", headers=GOOD, client_ip="9.9.9.9")[0] == 429

    def test_successful_logins_dont_count(self, admin_app):
        for _ in range(30):
            assert call(admin_app, "GET", "/admin/metrics", headers=GOOD)[0] == 200

    def test_ipv6_addresses_in_one_64_share_the_lockout(self, admin_app, monkeypatch):
        monkeypatch.setenv("CLIENT_IP_HEADER", "CF-Connecting-IP")
        config.reset_settings()
        for i in range(10):
            hdrs = {**BAD, "CF-Connecting-IP": f"2001:db8:5:6::{i + 1:x}"}
            assert call(admin_app, "GET", "/admin/metrics", headers=hdrs)[0] == 401
        hdrs = {**GOOD, "CF-Connecting-IP": "2001:db8:5:6::ffff"}
        assert call(admin_app, "GET", "/admin/metrics", headers=hdrs)[0] == 429

    def test_global_cap_stops_ip_rotation(self, admin_app):
        codes = [call(admin_app, "GET", "/admin/metrics", headers=BAD, client_ip=f"10.1.{i // 250}.{i % 250}")[0]
                 for i in range(70)]
        assert codes.count(401) == 60 and codes[-1] == 429
        # while tripped, admin is closed to everyone (the game is unaffected)
        assert call(admin_app, "GET", "/admin/metrics", headers=GOOD, client_ip="10.9.9.9")[0] == 429

    def test_token_in_query_string_is_not_accepted(self, admin_app):
        assert call(admin_app, "GET", f"/admin/metrics?token={LONG_TOKEN}")[0] == 401
        assert call(admin_app, "GET", f"/admin/metrics?access_token={LONG_TOKEN}")[0] == 401


PROD = {"APP_ENV": "production", "MONGODB_URL": "mongodb+srv://user:hunter2@cluster/x",
        "FRONTEND_URL": "https://wheredid.pages.dev", "ROUND_TOKEN_SECRET": "r" * 40}


class TestAdminTokenStrength:
    def test_short_token_rejected_in_production(self):
        with pytest.raises(config.ConfigError, match="ADMIN_TOKEN must be at least 32"):
            config.load_settings({**PROD, "ADMIN_TOKEN": "short-admin"})

    def test_long_or_unset_token_ok_in_production(self):
        config.load_settings({**PROD, "ADMIN_TOKEN": "a" * 32})
        config.load_settings(PROD)

    def test_short_token_still_fine_in_development(self):
        config.load_settings({"ADMIN_TOKEN": "dev"})


# ---------------------------------------------------------------------------
# LOW: secrets in repr / logs
# ---------------------------------------------------------------------------

class TestSecretsStayOutOfLogs:
    def test_settings_repr_hides_mongo_url_and_round_secret(self):
        s = config.load_settings(PROD)
        text = repr(s)
        assert "hunter2" not in text and "r" * 40 not in text

    def test_reveal_query_token_not_logged(self, caplog):
        import main
        caplog.set_level(logging.DEBUG)
        TestClient(main.app).get("/game/reveal/abc?round_token=SECRET-TOKEN-VALUE")
        app_records = [r for r in caplog.records if not r.name.startswith("httpx")]  # the test client's own log
        assert app_records
        assert all("SECRET-TOKEN-VALUE" not in json.dumps(r.__dict__, default=str) for r in app_records)

    def test_authorization_header_not_logged(self, caplog, monkeypatch):
        import main
        monkeypatch.setenv("ADMIN_TOKEN", LONG_TOKEN)
        caplog.set_level(logging.DEBUG)
        TestClient(main.app).get("/admin/metrics", headers={"Authorization": "Bearer WRONG-SECRET-GUESS"})
        assert all("WRONG-SECRET-GUESS" not in json.dumps(r.__dict__, default=str) for r in caplog.records)


# ---------------------------------------------------------------------------
# LOW: log injection through the request path
# ---------------------------------------------------------------------------

class TestLogInjection:
    def test_control_characters_are_escaped(self):
        assert printable("/x\nERROR fake\x1b[31m") == "/x\\nERROR fake\\x1b[31m"
        assert printable("/normal/path") == "/normal/path"

    def test_access_log_line_has_no_raw_newline(self, caplog):
        app = _echo_app()
        app.add_middleware(ObservabilityMiddleware)
        caplog.set_level(logging.INFO, logger="wheredid.access")
        call(app, "GET", "/nope\nINFO forged line")
        assert caplog.records and all("\n" not in r.getMessage() for r in caplog.records)


# ---------------------------------------------------------------------------
# LOW: POST /events answered 500 for a non-string "type"
# ---------------------------------------------------------------------------

class TestEventsTypeConfusion:
    @pytest.fixture
    def app(self, monkeypatch):
        monkeypatch.setattr(events_route.writer, "enqueue", lambda doc, **kw: True)
        monkeypatch.setattr(events_route, "limiter", TokenBucket(rate_per_min=1000, burst=1000))
        a = FastAPI()
        a.include_router(events_route.router)
        a.add_middleware(ObservabilityMiddleware)
        return a

    @pytest.mark.parametrize("payload", [
        {"type": {"$in": ["daily_start"]}},
        {"type": ["daily_start"]},
        {"type": "endless_end", "score": 1, "difficulty": {"$ne": None}},
        {"type": "endless_end", "score": 1, "league": ["NBA"]},
    ])
    def test_objects_where_strings_expected_are_400(self, app, payload):
        assert call(app, "POST", "/events", body=json.dumps(payload).encode())[0] == 400


# ---------------------------------------------------------------------------
# MEDIUM: analytics could fill Atlas M0 (one client could write ~43K
#         90-day events a day through POST /events)
# ---------------------------------------------------------------------------

class TestAnalyticsFloodGuards:
    def _writer(self, monkeypatch):
        w = store.EventWriter()
        monkeypatch.setattr(w, "_ensure_thread", lambda: None)
        return w

    def test_per_client_daily_cap(self, monkeypatch):
        monkeypatch.setenv("ANALYTICS_MAX_EVENTS_PER_CLIENT_PER_DAY", "3")
        w = self._writer(monkeypatch)
        assert [w.enqueue({"t": "guess"}, ip="5.5.5.5") for _ in range(4)] == [True, True, True, False]
        assert w.enqueue({"t": "guess"}, ip="5.5.5.6") is True
        # a rotating IPv6 address in the same /64 is the same client
        w2 = self._writer(monkeypatch)
        assert [w2.enqueue({"t": "guess"}, ip=f"2001:db8::{i + 1}") for i in range(4)] == [True, True, True, False]

    def test_client_id_alone_cant_dodge_the_ip_cap(self, monkeypatch):
        monkeypatch.setenv("ANALYTICS_MAX_EVENTS_PER_CLIENT_PER_DAY", "2")
        w = self._writer(monkeypatch)
        results = [w.enqueue({"t": "guess"}, ip="5.5.5.5", client_id=f"cid-{i:08d}") for i in range(3)]
        assert results == [True, True, False]

    def test_default_daily_cap_is_lower(self):
        assert store.DEFAULT_MAX_EVENTS_PER_DAY <= 50_000

    def test_storage_cap_stops_writes(self, monkeypatch):
        monkeypatch.setenv("ANALYTICS_MAX_STORED_EVENTS", "2")
        coll = FakeCollection([{"t": "guess"}, {"t": "guess"}])
        monkeypatch.setattr(store, "get_events_collection", lambda: coll)
        monkeypatch.setattr(store, "_salt", "fixed")
        w = self._writer(monkeypatch)
        w.enqueue({"t": "guess", "d": "2026-03-10"}, ip="1.2.3.4")
        assert w.flush() == 0
        assert len(coll.docs) == 2 and w.status()["storage_full"] is True


# ---------------------------------------------------------------------------
# CORS: explicit header allowlist (was "*")
# ---------------------------------------------------------------------------

class TestCors:
    def test_disallowed_origin_and_null_get_no_allow_origin(self):
        import main
        client = TestClient(main.app)
        for origin in ("https://evil.example", "null", "https://wheredid.example.evil.com"):
            resp = client.options("/game/guess", headers={"Origin": origin, "Access-Control-Request-Method": "POST"})
            assert "access-control-allow-origin" not in resp.headers
            assert resp.headers.get("access-control-allow-credentials") is None

    def test_unknown_request_header_not_allowed(self):
        import main
        resp = TestClient(main.app).options("/game/guess", headers={
            "Origin": "https://wheredid.example", "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "x-evil"})
        assert resp.status_code == 400

    def test_app_headers_allowed(self):
        import main
        resp = TestClient(main.app).options("/game/guess", headers={
            "Origin": "https://wheredid.example", "Access-Control-Request-Method": "POST",
            "Access-Control-Request-Headers": "content-type,x-client-id"})
        assert resp.status_code == 200


# ---------------------------------------------------------------------------
# MEDIUM (cost): /game/endless/next re-read the whole tier list every call
# ---------------------------------------------------------------------------

class TestEndlessCandidateCache:
    def test_candidates_are_cached_until_sync_invalidates(self):
        from app import services
        from app.services import popularity

        class Coll(FakeCollection):
            full_name = "wheredid.players"
            finds = 0

            def find(self, query=None, projection=None):
                Coll.finds += 1
                return super().find(query, projection)

        coll = Coll([{"_id": i, "name": f"p{i}", "tier": "star", "popularity": 50} for i in range(5)])
        for _ in range(5):
            assert popularity.sample_player(coll, {}, "easy") is not None
        # 1 candidate query, then one find_one (via find) per pick
        assert Coll.finds == 1 + 5
        services.invalidate_college_cache()  # what the ESPN sync calls
        popularity.sample_player(coll, {}, "easy")
        assert Coll.finds == 1 + 5 + 2


class TestMongoSpansCarryNoValues:
    def test_command_documents_are_not_recorded(self):
        from types import SimpleNamespace
        from app.observability import tracing

        trace, tokens = tracing.start_trace("t")
        listener = tracing.MongoSpanListener()
        cmd = {"find": "players", "filter": {"college": "SECRET-COLLEGE"}, "lsid": {"id": "x"}}
        listener.started(SimpleNamespace(command_name="find", command=cmd, database_name="wheredid", request_id=1))
        listener.succeeded(SimpleNamespace(request_id=1, duration_micros=10))
        data = tracing.finish_trace(trace, tokens, record=False)
        assert "SECRET-COLLEGE" not in json.dumps(data)
        assert any(s["attrs"].get("db.collection") == "players" for s in data["spans"])
