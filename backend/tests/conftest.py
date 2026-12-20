"""Shared test setup.

Pins the environment before `main` (or anything calling get_settings) is
imported, so a developer's local .env can't change test behaviour, and
resets process-wide singletons between tests. No test needs a live MongoDB
or network access.
"""
import os

import pytest

os.environ["APP_ENV"] = "test"
os.environ["AUTO_SYNC"] = "false"
os.environ["TRUST_PROXY_HEADERS"] = "false"
os.environ["GAME_TZ"] = "America/New_York"
os.environ["GUESS_RATE_LIMIT_PER_MINUTE"] = "30"
os.environ["LOG_FORMAT"] = "text"
# The app-wide per-client limits (app/security.py) would trip over a whole
# test session sharing one client address; tests/test_security.py builds
# its own limited apps.
os.environ["RATE_LIMIT_PER_MINUTE"] = "0"
os.environ["HEAVY_RATE_LIMIT_PER_MINUTE"] = "0"
os.environ.pop("ADMIN_TOKEN", None)
os.environ.pop("CLIENT_IP_HEADER", None)
os.environ.pop("TRUSTED_PROXY_HOPS", None)
os.environ.pop("CORS_ORIGINS", None)
os.environ.pop("FRONTEND_URLS", None)
os.environ["FRONTEND_URL"] = "https://wheredid.example"
# Saved traces need Mongo; tests that cover them enable it themselves.
os.environ["TRACE_PERSIST_ENABLED"] = "false"

from app import config, ratelimit, services  # noqa: E402


@pytest.fixture(autouse=True)
def _no_known_colleges(monkeypatch):
    """With no colleges loaded every guess counts, so tests that don't set
    up a players collection never reach for MongoDB to check a guess."""
    monkeypatch.setattr(services, "_load_known_forms", lambda: set())


@pytest.fixture(autouse=True)
def _reset_singletons():
    config.reset_settings()
    ratelimit.reset_guess_limiter()
    services.invalidate_college_cache()
    yield
    config.reset_settings()
    ratelimit.reset_guess_limiter()
    services.invalidate_college_cache()
