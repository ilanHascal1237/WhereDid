"""The test-only game-date override (app/testclock.py) and the guards that
keep it out of production."""
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import main
from app import config
from app.config import ConfigError, load_settings
from app.services import game_today, next_reset_at
from app.testclock import TestGameDateMiddleware

REPO = Path(__file__).resolve().parents[2]
PROD = {"APP_ENV": "production", "MONGODB_URL": "mongodb+srv://x", "ROUND_TOKEN_SECRET": "s" * 64,
        "FRONTEND_URL": "https://wheredid.example"}


class TestProductionGuard:
    def test_off_by_default(self):
        assert load_settings({}).allow_test_game_date is False
        assert load_settings(PROD).allow_test_game_date is False

    @pytest.mark.parametrize("app_env", ["development", "test"])
    def test_allowed_outside_production(self, app_env):
        assert load_settings({"APP_ENV": app_env, "ALLOW_TEST_GAME_DATE": "true"}).allow_test_game_date

    def test_refused_in_production(self):
        with pytest.raises(ConfigError, match="ALLOW_TEST_GAME_DATE"):
            load_settings({**PROD, "ALLOW_TEST_GAME_DATE": "true"})

    @pytest.mark.parametrize("platform", [{"RENDER": "true"}, {"RAILWAY_ENVIRONMENT": "production"}])
    def test_refused_on_a_hosting_platform_even_outside_production(self, platform):
        # APP_ENV set to development by mistake on Render must not open it up.
        with pytest.raises(ConfigError, match="ALLOW_TEST_GAME_DATE"):
            load_settings({**platform, "APP_ENV": "development", "ALLOW_TEST_GAME_DATE": "1"})

    def test_middleware_refuses_to_run_in_production(self, monkeypatch):
        for key, value in PROD.items():
            monkeypatch.setenv(key, value)
        config.reset_settings()
        with pytest.raises(RuntimeError, match="production"):
            TestGameDateMiddleware(FastAPI())

    @pytest.mark.parametrize("path", ["render.yaml", "backend/Dockerfile"])
    def test_deploy_config_never_sets_it(self, path):
        assert "ALLOW_TEST_GAME_DATE" not in (REPO / path).read_text()

    def test_main_app_ignores_the_header_when_off(self):
        assert not any(m.cls is TestGameDateMiddleware for m in main.app.user_middleware)
        with patch("main.MongoDB.ping", return_value=False):
            resp = TestClient(main.app).get("/ready", headers={"X-Test-Game-Date": "2031-01-02"})
        assert resp.json()["gameDate"] == game_today() != "2031-01-02"


def _app():
    app = FastAPI()
    app.add_middleware(TestGameDateMiddleware)

    @app.get("/today")
    def today():  # sync, so it runs in the thread pool like the real routes
        return {"today": game_today(), "nextResetAt": next_reset_at()}

    return TestClient(app)


class TestOverride:
    def test_header_sets_the_game_date_and_next_reset(self):
        body = _app().get("/today", headers={"X-Test-Game-Date": "2031-01-02"}).json()
        assert body["today"] == "2031-01-02"
        reset = datetime.fromisoformat(body["nextResetAt"])
        assert reset.date() == date(2031, 1, 3)
        assert (reset.hour, reset.minute, reset.utcoffset()) == (0, 0, timedelta(hours=-5))

    def test_without_the_header_it_is_the_real_date(self):
        client = _app()
        client.get("/today", headers={"X-Test-Game-Date": "2031-01-02"})
        # Nothing leaks into the next request.
        assert client.get("/today").json()["today"] == game_today() != "2031-01-02"

    @pytest.mark.parametrize("bad", ["tomorrow", "2031-02-30", "2031-1-2", "2031-01-02T00:00"])
    def test_bad_header_is_400(self, bad):
        resp = _app().get("/today", headers={"X-Test-Game-Date": bad})
        assert resp.status_code == 400
        assert "YYYY-MM-DD" in resp.json()["detail"]
