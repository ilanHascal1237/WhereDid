"""Tests for app.config.load_settings (env parsing and validation)."""
import pytest

from app.config import DEV_ORIGINS, ConfigError, load_settings

PROD = {
    "APP_ENV": "production",
    "MONGODB_URL": "mongodb+srv://u:p@cluster/x",
    "FRONTEND_URL": "https://wheredid.pages.dev",
    "ROUND_TOKEN_SECRET": "x" * 64,
}


class TestDefaults:
    def test_development_defaults(self):
        s = load_settings({})
        assert s.app_env == "development"
        assert s.mongodb_url == "mongodb://localhost:27017"
        assert s.database_name == "wheredid"
        assert s.game_tz == "America/New_York"
        assert s.auto_sync is True
        assert s.port == 8000
        assert s.log_format == "text"
        assert s.cors_origins == DEV_ORIGINS

    def test_production_defaults_to_json_logs(self):
        assert load_settings(PROD).log_format == "json"

    def test_railway_defaults_to_production(self):
        with pytest.raises(ConfigError, match="MONGODB_URL"):
            load_settings({"RAILWAY_ENVIRONMENT": "production"})

    def test_explicit_app_env_wins_over_railway(self):
        assert load_settings({"RAILWAY_ENVIRONMENT": "x", "APP_ENV": "development"}).app_env == "development"


class TestRequired:
    def test_production_requires_mongodb_url(self):
        env = {k: v for k, v in PROD.items() if k != "MONGODB_URL"}
        with pytest.raises(ConfigError, match="MONGODB_URL"):
            load_settings(env)

    def test_production_requires_an_origin(self):
        env = {k: v for k, v in PROD.items() if k != "FRONTEND_URL"}
        with pytest.raises(ConfigError, match="FRONTEND_URL"):
            load_settings(env)

    def test_production_requires_round_token_secret(self):
        env = {k: v for k, v in PROD.items() if k != "ROUND_TOKEN_SECRET"}
        with pytest.raises(ConfigError, match="ROUND_TOKEN_SECRET"):
            load_settings(env)

    def test_short_round_token_secret_rejected(self):
        with pytest.raises(ConfigError, match="at least 32"):
            load_settings({**PROD, "ROUND_TOKEN_SECRET": "short"})

    def test_round_token_secret_optional_in_development(self):
        assert load_settings({}).round_token_secret is None

    def test_round_token_secret_not_in_repr(self):
        assert "x" * 64 not in repr(load_settings(PROD))

    def test_unknown_app_env_rejected(self):
        with pytest.raises(ConfigError, match="APP_ENV"):
            load_settings({"APP_ENV": "staging"})


class TestCorsOrigins:
    def test_production_excludes_localhost(self):
        assert load_settings(PROD).cors_origins == ("https://wheredid.pages.dev",)

    def test_frontend_url_accepts_comma_list_and_strips_slash(self):
        env = {**PROD, "FRONTEND_URL": "https://wheredid.pages.dev/, https://wheredid.com"}
        assert load_settings(env).cors_origins == ("https://wheredid.pages.dev", "https://wheredid.com")

    def test_frontend_urls_and_cors_origins_are_merged_and_deduplicated(self):
        env = {
            **PROD,
            "FRONTEND_URLS": "https://wheredid.com",
            "CORS_ORIGINS": "https://wheredid.pages.dev,https://www.wheredid.com",
        }
        assert load_settings(env).cors_origins == (
            "https://wheredid.pages.dev", "https://wheredid.com", "https://www.wheredid.com",
        )

    def test_development_keeps_dev_origins_plus_configured(self):
        s = load_settings({"FRONTEND_URL": "https://preview.example"})
        assert "http://localhost:5173" in s.cors_origins
        assert "https://preview.example" in s.cors_origins

    def test_origin_without_scheme_rejected(self):
        with pytest.raises(ConfigError, match="http"):
            load_settings({**PROD, "FRONTEND_URL": "wheredid.pages.dev"})


class TestValueParsing:
    @pytest.mark.parametrize("raw,expected", [("true", True), ("FALSE", False), ("0", False), ("yes", True), ("", True)])
    def test_auto_sync_bool(self, raw, expected):
        assert load_settings({"AUTO_SYNC": raw}).auto_sync is expected

    def test_bad_bool_rejected(self):
        with pytest.raises(ConfigError, match="AUTO_SYNC"):
            load_settings({"AUTO_SYNC": "sometimes"})

    def test_port_parsed(self):
        assert load_settings({"PORT": "8080"}).port == 8080

    @pytest.mark.parametrize("raw", ["abc", "0", "-1"])
    def test_bad_port_rejected(self, raw):
        with pytest.raises(ConfigError, match="PORT"):
            load_settings({"PORT": raw})

    def test_game_tz_parsed(self):
        s = load_settings({"GAME_TZ": "America/Los_Angeles"})
        assert s.tz.key == "America/Los_Angeles"

    def test_bad_game_tz_rejected(self):
        with pytest.raises(ConfigError, match="GAME_TZ"):
            load_settings({"GAME_TZ": "Mars/Olympus_Mons"})

    def test_bad_log_format_rejected(self):
        with pytest.raises(ConfigError, match="LOG_FORMAT"):
            load_settings({"LOG_FORMAT": "xml"})

    def test_rate_limit_zero_allowed(self):
        assert load_settings({"GUESS_RATE_LIMIT_PER_MINUTE": "0"}).guess_rate_limit_per_minute == 0


class TestClientIpSettings:
    def test_defaults(self):
        s = load_settings({})
        assert s.client_ip_header is None and s.trusted_proxy_hops == 1

    def test_parsed(self):
        s = load_settings({"CLIENT_IP_HEADER": "CF-Connecting-IP", "TRUSTED_PROXY_HOPS": "3"})
        assert s.client_ip_header == "cf-connecting-ip" and s.trusted_proxy_hops == 3

    @pytest.mark.parametrize("raw", ["0", "-1", "x"])
    def test_bad_hops_rejected(self, raw):
        with pytest.raises(ConfigError, match="TRUSTED_PROXY_HOPS"):
            load_settings({"TRUSTED_PROXY_HOPS": raw})

    def test_bad_header_rejected(self):
        with pytest.raises(ConfigError, match="CLIENT_IP_HEADER"):
            load_settings({"CLIENT_IP_HEADER": "X Real: IP"})


class TestWildcardOrigin:
    @pytest.mark.parametrize("name", ["FRONTEND_URL", "CORS_ORIGINS", "FRONTEND_URLS"])
    def test_rejected_in_production(self, name):
        env = {**PROD, "FRONTEND_URL": ""}
        env[name] = "*" if name == "FRONTEND_URL" else "https://wheredid.pages.dev,*"
        with pytest.raises(ConfigError, match=r"must not be '\*' in production"):
            load_settings(env)

    def test_allowed_in_development(self):
        assert "*" in load_settings({"FRONTEND_URL": "*"}).cors_origins


def test_render_defaults_to_production():
    s = load_settings({"RENDER": "true", "MONGODB_URL": "mongodb+srv://x", "FRONTEND_URL": "https://a.dev",
                       "ROUND_TOKEN_SECRET": "x" * 64})
    assert s.is_production
