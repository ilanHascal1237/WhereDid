"""Tests for the admin API's auth and bounded endpoints, driven through a
small FastAPI app with the admin router mounted (no Mongo, no network)."""
from unittest.mock import patch

import pytest
from fastapi import FastAPI

from app.observability.middleware import ObservabilityMiddleware
from app.routes import admin
from tests.obs_helpers import FakeCollection, call


@pytest.fixture
def app():
    a = FastAPI(version="9.9.9")
    a.include_router(admin.router)
    a.add_middleware(ObservabilityMiddleware)
    return a


@pytest.fixture(autouse=True)
def fresh_limiter(monkeypatch):
    monkeypatch.setattr(admin, "_failed_auth", admin.RateLimiter(rate_per_min=10, burst=10))
    monkeypatch.setattr(admin, "_failed_auth_global", admin.RateLimiter(rate_per_min=30, burst=60, max_keys=1))


AUTH = {"Authorization": "Bearer s3cret-token"}


class TestAuth:
    def test_disabled_when_admin_token_unset(self, app, monkeypatch):
        monkeypatch.delenv("ADMIN_TOKEN", raising=False)
        status, _, _ = call(app, "GET", "/admin/metrics", headers=AUTH)
        assert status == 404

    def test_empty_admin_token_also_disables(self, app, monkeypatch):
        monkeypatch.setenv("ADMIN_TOKEN", "")
        assert call(app, "GET", "/admin/logs")[0] == 404

    def test_missing_token_is_401(self, app, monkeypatch):
        monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
        status, headers, _ = call(app, "GET", "/admin/metrics")
        assert status == 401
        assert headers.get("www-authenticate") == "Bearer"

    def test_wrong_token_is_401(self, app, monkeypatch):
        monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
        assert call(app, "GET", "/admin/metrics", headers={"Authorization": "Bearer nope"})[0] == 401
        # right token, wrong scheme
        assert call(app, "GET", "/admin/metrics", headers={"Authorization": "Basic s3cret-token"})[0] == 401

    def test_correct_token_is_200(self, app, monkeypatch):
        monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
        status, _, body = call(app, "GET", "/admin/metrics", headers=AUTH)
        assert status == 200
        assert {"totals", "routes", "series"} <= set(body)

    def test_repeated_failures_are_rate_limited(self, app, monkeypatch):
        monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
        codes = [call(app, "GET", "/admin/logs", headers={"Authorization": "Bearer x"})[0] for _ in range(12)]
        assert codes[:10] == [401] * 10
        assert codes[-1] == 429
        # Security: during the lockout even the right token is refused, so a
        # guesser can't just ignore the 429s and wait for a 200.
        assert call(app, "GET", "/admin/logs", headers=AUTH)[0] == 429
        # another client is unaffected
        assert call(app, "GET", "/admin/logs", headers=AUTH, client_ip="10.0.0.2")[0] == 200

    def test_uses_constant_time_compare(self, app, monkeypatch):
        monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
        with patch.object(admin.hmac, "compare_digest", wraps=admin.hmac.compare_digest) as spy:
            call(app, "GET", "/admin/logs", headers=AUTH)
        assert spy.called


class TestEndpoints:
    @pytest.fixture(autouse=True)
    def token(self, monkeypatch):
        monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")

    def test_logs_limit_is_bounded(self, app):
        assert call(app, "GET", "/admin/logs?limit=501", headers=AUTH)[0] == 422
        status, _, body = call(app, "GET", "/admin/logs?limit=5&level=warning", headers=AUTH)
        assert status == 200 and body["buffer"] == "problems"

    def test_traces_limit_is_bounded_and_missing_trace_404(self, app):
        assert call(app, "GET", "/admin/traces?limit=201", headers=AUTH)[0] == 422
        assert call(app, "GET", "/admin/traces?limit=10", headers=AUTH)[0] == 200
        assert call(app, "GET", "/admin/traces/doesnotexist", headers=AUTH)[0] == 404

    def test_overview_reports_version_commit_and_db_failure(self, app, monkeypatch):
        monkeypatch.setenv("RENDER_GIT_COMMIT", "abc1234")
        monkeypatch.delenv("GIT_SHA", raising=False)
        monkeypatch.delenv("RAILWAY_GIT_COMMIT_SHA", raising=False)
        monkeypatch.setattr(admin, "_db_status", lambda: {"ok": False, "error": "down"})
        status, _, body = call(app, "GET", "/admin/overview", headers=AUTH)
        assert status == 200
        assert body["version"] == "9.9.9" and body["commit"] == "abc1234"
        assert body["status"] == "degraded" and body["db"]["ok"] is False
        assert body["uptime_s"] >= 0

    def test_analytics_range_validation(self, app):
        assert call(app, "GET", "/admin/analytics?from=2026-01-01&to=2026-06-01", headers=AUTH)[0] == 400
        assert call(app, "GET", "/admin/analytics?from=2026-02-10&to=2026-02-01", headers=AUTH)[0] == 400
        assert call(app, "GET", "/admin/analytics?from=garbage", headers=AUTH)[0] == 400

    def test_analytics_runs_against_collections(self, app):
        events = FakeCollection([
            {"t": "daily_finish", "d": "2026-03-01", "m": "daily", "c": "a", "w": True, "g": 2},
        ])
        with patch.object(admin, "get_events_collection", return_value=events), \
                patch.object(admin, "get_players_collection", return_value=FakeCollection()), \
                patch.object(admin, "get_daily_challenges_collection", return_value=FakeCollection()):
            status, _, body = call(app, "GET", "/admin/analytics?from=2026-03-01&to=2026-03-02&min_plays=1",
                                   headers=AUTH)
        assert status == 200
        assert body["range"] == {"from": "2026-03-01", "to": "2026-03-02", "days": 2}
        assert body["days"][0]["daily_wins"] == 1
