"""Runtime configuration, read once from environment variables.

Every setting has a local-development default except the ones listed in
REQUIRED_IN_PRODUCTION, which must be set explicitly when APP_ENV=production
so a misconfigured deploy fails at startup instead of quietly connecting to
localhost or rejecting every browser request with a CORS error.

See backend/.env.example for the full list with descriptions.
"""

import os
import re
from dataclasses import dataclass, field
from functools import lru_cache
from typing import Mapping, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

# Origins the Vite dev server and local API docs run on. Only allowed outside
# production so a deployed API doesn't accept requests from any localhost page.
DEV_ORIGINS = (
    "http://localhost",
    "http://localhost:5173",
    "http://127.0.0.1:5173",
    "http://localhost:8000",
)

REQUIRED_IN_PRODUCTION = ("MONGODB_URL", "ROUND_TOKEN_SECRET")

# Shortest ROUND_TOKEN_SECRET accepted (e.g. `openssl rand -hex 32` gives 64).
MIN_ROUND_TOKEN_SECRET_LENGTH = 32
# Shortest ADMIN_TOKEN accepted in production (`secrets.token_urlsafe(32)`
# gives 43). Long enough that guessing it online is hopeless even past the
# lockout in app/routes/admin.py.
MIN_ADMIN_TOKEN_LENGTH = 32
# Same rule for the push scheduler's token.
MIN_PUSH_CRON_TOKEN_LENGTH = 32

_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


class ConfigError(RuntimeError):
    """Raised when an environment variable is missing or malformed."""


@dataclass(frozen=True)
class Settings:
    app_env: str = "development"
    # Holds the Atlas password: kept out of repr so it never gets logged.
    mongodb_url: str = field(default="mongodb://localhost:27017", repr=False)
    database_name: str = "wheredid"
    mongo_timeout_ms: int = 5000
    cors_origins: tuple = DEV_ORIGINS
    auto_sync: bool = True
    sync_check_interval_hours: float = 6.0
    game_tz: str = "America/New_York"
    port: int = 8000
    log_level: str = "INFO"
    log_format: str = "text"
    trust_proxy_headers: bool = False
    client_ip_header: Optional[str] = None
    trusted_proxy_hops: int = 1
    guess_rate_limit_per_minute: int = 30
    espn_timeout_seconds: float = 10.0
    # Abuse limits applied to every request (app/security.py).
    max_body_bytes: int = 16 * 1024
    rate_limit_per_minute: int = 300
    heavy_rate_limit_per_minute: int = 60
    # HMAC key for round tokens (app/roundtoken.py). None outside production
    # means a random per-process key. Kept out of repr so it never gets logged.
    round_token_secret: Optional[str] = field(default=None, repr=False)
    # Test-only: honour the X-Test-Game-Date request header (app/testclock.py)
    # so end-to-end tests can play a real day rollover. Refused in production.
    allow_test_game_date: bool = False
    # Test-only: how long GET /game/daily-stats caches each date, in seconds,
    # instead of the usual minute (app/analytics/daily_stats.py), so an
    # end-to-end test can see the count go up. None keeps the default.
    # Refused in production.
    test_daily_stats_cache_seconds: Optional[float] = None
    # GET /game/daily-stats returns null counts below this many players, so
    # a near-empty day doesn't read as broken ("2 players today · 50%
    # solved") or as one person's result. End-to-end tests lower it.
    daily_stats_min_players: int = 10
    # Web Push for the daily reminder (app/push). Off unless both VAPID keys
    # are set. Generate a pair with scripts/generate_vapid_keys.py. The
    # private key and the cron token are kept out of repr so they never get
    # logged.
    vapid_public_key: Optional[str] = None
    vapid_private_key: Optional[str] = field(default=None, repr=False)
    # Contact for push services (RFC 8292 "sub"): mailto: or https: URL.
    vapid_subject: Optional[str] = None
    # Bearer token the scheduler sends to POST /push/send-due.
    push_cron_token: Optional[str] = field(default=None, repr=False)
    # POST /push/subscribe + /push/unsubscribe per client per minute, burst
    # of half that (0 = off; the e2e suite plays from one IP).
    push_write_rate_limit_per_minute: int = 20

    @property
    def push_enabled(self) -> bool:
        return bool(self.vapid_public_key and self.vapid_private_key and self.vapid_subject)

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.game_tz)

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


def _bool(env: Mapping, name: str, default: bool) -> bool:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    value = raw.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ConfigError(f"{name} must be true or false, got {raw!r}")


def _number(env: Mapping, name: str, default, cast=int, minimum=0):
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        value = cast(raw.strip())
    except ValueError:
        raise ConfigError(f"{name} must be a number, got {raw!r}") from None
    if value < minimum:
        raise ConfigError(f"{name} must be >= {minimum}, got {raw!r}")
    return value


def _str(env: Mapping, name: str, default: Optional[str]) -> Optional[str]:
    raw = env.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip()


def _origins(env: Mapping, production: bool) -> tuple:
    """Allowed browser origins, deduplicated.

    Read from FRONTEND_URL, FRONTEND_URLS and CORS_ORIGINS; each may hold a
    comma-separated list, so the pages.dev URL and a custom domain can both
    be allowed (e.g. FRONTEND_URL=https://wheredid.pages.dev,https://wheredid.com).
    """
    configured = []
    raw_values = []
    for name in ("FRONTEND_URL", "FRONTEND_URLS", "CORS_ORIGINS"):
        raw_values += (env.get(name) or "").split(",")
    for raw in raw_values:
        origin = raw.strip().rstrip("/")
        if not origin:
            continue
        if origin != "*" and not origin.startswith(("http://", "https://")):
            raise ConfigError(f"CORS origin must start with http:// or https://, got {origin!r}")
        if origin not in configured:
            configured.append(origin)

    if production:
        if "*" in configured:
            raise ConfigError(
                "FRONTEND_URL/CORS_ORIGINS must not be '*' in production: list the deployed "
                "site's origin(s) instead, e.g. FRONTEND_URL=https://wheredid.pages.dev"
            )
        if not configured:
            raise ConfigError(
                "Set FRONTEND_URL to the deployed site's URL (comma-separate several), "
                "e.g. https://wheredid.pages.dev"
            )
        return tuple(configured)
    return tuple(dict.fromkeys(list(DEV_ORIGINS) + configured))


_HEADER_NAME_RE = re.compile(r"[A-Za-z0-9-]+")


def _header_name(env: Mapping, name: str) -> Optional[str]:
    value = _str(env, name, None)
    if value is not None and not _HEADER_NAME_RE.fullmatch(value):
        raise ConfigError(f"{name} must be an HTTP header name like CF-Connecting-IP, got {value!r}")
    return value.lower() if value else None


def _vapid(env: Mapping, cors_origins: tuple) -> tuple:
    """VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY / VAPID_SUBJECT, checked.

    Both keys or neither. A mismatched pair would make every browser's
    subscription useless, so it fails at startup. The subject defaults to
    the first https frontend origin (push services want a way to reach the
    sender; Apple rejects localhost).
    """
    public = _str(env, "VAPID_PUBLIC_KEY", None)
    private = _str(env, "VAPID_PRIVATE_KEY", None)
    if not public and not private:
        return None, None, None
    if not public or not private:
        raise ConfigError("Set both VAPID_PUBLIC_KEY and VAPID_PRIVATE_KEY (or neither to turn push off)")
    # Imported here: config is loaded before anything else and must stay cheap.
    from app.push.webpush import VapidKeys, WebPushError

    subject = _str(env, "VAPID_SUBJECT", None)
    if subject is None:
        subject = next((o for o in cors_origins if o.startswith("https://")), None)
    if subject is None:
        raise ConfigError("Set VAPID_SUBJECT to a mailto: address or https: URL for push services")
    if not subject.startswith(("mailto:", "https://")):
        raise ConfigError(f"VAPID_SUBJECT must start with mailto: or https://, got {subject!r}")
    try:
        VapidKeys(public, private, subject).validate()
    except WebPushError as exc:
        raise ConfigError(f"VAPID keys are invalid: {exc} (generate a pair with scripts/generate_vapid_keys.py)") from None
    return public, private, subject


def load_settings(env: Optional[Mapping] = None) -> Settings:
    """Build Settings from a mapping (os.environ by default).

    Raises ConfigError with a readable message on any bad value.
    """
    env = os.environ if env is None else env

    # On a hosting platform (Render sets RENDER=true; Railway sets
    # RAILWAY_ENVIRONMENT), default to production even if APP_ENV wasn't set
    on_platform = bool(
        env.get("RENDER") or env.get("RAILWAY_ENVIRONMENT") or env.get("RAILWAY_ENVIRONMENT_NAME")
    )
    app_env = _str(env, "APP_ENV", "production" if on_platform else "development").lower()
    if app_env not in ("development", "production", "test"):
        raise ConfigError(f"APP_ENV must be development, production or test, got {app_env!r}")
    production = app_env == "production"

    if production:
        missing = [name for name in REQUIRED_IN_PRODUCTION if not _str(env, name, None)]
        if missing:
            raise ConfigError(f"Missing required environment variable(s): {', '.join(missing)}")

    game_tz = _str(env, "GAME_TZ", "America/New_York")
    try:
        ZoneInfo(game_tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise ConfigError(f"GAME_TZ must be an IANA time zone like America/New_York, got {game_tz!r}") from None

    log_format = (_str(env, "LOG_FORMAT", "json" if production else "text")).lower()
    if log_format not in ("json", "text"):
        raise ConfigError(f"LOG_FORMAT must be json or text, got {log_format!r}")

    log_level = _str(env, "LOG_LEVEL", "INFO").upper()
    if log_level not in ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"):
        raise ConfigError(f"LOG_LEVEL must be DEBUG, INFO, WARNING or ERROR, got {log_level!r}")

    round_token_secret = _str(env, "ROUND_TOKEN_SECRET", None)
    if round_token_secret is not None and len(round_token_secret) < MIN_ROUND_TOKEN_SECRET_LENGTH:
        raise ConfigError(
            f"ROUND_TOKEN_SECRET must be at least {MIN_ROUND_TOKEN_SECRET_LENGTH} characters "
            "(generate one with `openssl rand -hex 32`)"
        )

    admin_token = _str(env, "ADMIN_TOKEN", None)
    if production and admin_token is not None and len(admin_token) < MIN_ADMIN_TOKEN_LENGTH:
        raise ConfigError(
            f"ADMIN_TOKEN must be at least {MIN_ADMIN_TOKEN_LENGTH} characters in production "
            "(generate one with `python -c \"import secrets; print(secrets.token_urlsafe(32))\"`), "
            "or leave it unset to disable the admin API"
        )

    allow_test_game_date = _bool(env, "ALLOW_TEST_GAME_DATE", False)
    if allow_test_game_date and (production or on_platform):
        # Anyone could send the header and play (or read) a future day's
        # Daily, so this must never be on where real players are.
        raise ConfigError(
            "ALLOW_TEST_GAME_DATE is for end-to-end tests only and can't be enabled in "
            "production or on a hosting platform"
        )

    test_daily_stats_cache_seconds = _number(
        env, "TEST_DAILY_STATS_CACHE_SECONDS", None, cast=float, minimum=0
    )
    if test_daily_stats_cache_seconds is not None and (production or on_platform):
        # A short cache would let anyone turn every page load into two Atlas
        # aggregations, so it must never be on where real players are.
        raise ConfigError(
            "TEST_DAILY_STATS_CACHE_SECONDS is for end-to-end tests only and can't be set in "
            "production or on a hosting platform"
        )

    cors_origins = _origins(env, production)
    vapid_public_key, vapid_private_key, vapid_subject = _vapid(env, cors_origins)
    push_cron_token = _str(env, "PUSH_CRON_TOKEN", None)
    if push_cron_token is not None and production and len(push_cron_token) < MIN_PUSH_CRON_TOKEN_LENGTH:
        raise ConfigError(
            f"PUSH_CRON_TOKEN must be at least {MIN_PUSH_CRON_TOKEN_LENGTH} characters in production "
            "(generate one with `python -c \"import secrets; print(secrets.token_urlsafe(32))\"`), "
            "or leave it unset to disable scheduled reminders"
        )

    return Settings(
        app_env=app_env,
        mongodb_url=_str(env, "MONGODB_URL", "mongodb://localhost:27017"),
        database_name=_str(env, "DATABASE_NAME", Settings.database_name),
        mongo_timeout_ms=_number(env, "MONGO_TIMEOUT_MS", Settings.mongo_timeout_ms, minimum=100),
        cors_origins=cors_origins,
        auto_sync=_bool(env, "AUTO_SYNC", True),
        sync_check_interval_hours=_number(
            env, "SYNC_CHECK_INTERVAL_HOURS", Settings.sync_check_interval_hours, cast=float
        ),
        game_tz=game_tz,
        port=_number(env, "PORT", Settings.port, minimum=1),
        log_level=log_level,
        log_format=log_format,
        trust_proxy_headers=_bool(env, "TRUST_PROXY_HEADERS", False),
        client_ip_header=_header_name(env, "CLIENT_IP_HEADER"),
        trusted_proxy_hops=_number(env, "TRUSTED_PROXY_HOPS", Settings.trusted_proxy_hops, minimum=1),
        guess_rate_limit_per_minute=_number(
            env, "GUESS_RATE_LIMIT_PER_MINUTE", Settings.guess_rate_limit_per_minute
        ),
        espn_timeout_seconds=_number(
            env, "ESPN_TIMEOUT_SECONDS", Settings.espn_timeout_seconds, cast=float, minimum=1
        ),
        round_token_secret=round_token_secret,
        max_body_bytes=_number(env, "MAX_REQUEST_BODY_BYTES", Settings.max_body_bytes, minimum=1024),
        rate_limit_per_minute=_number(env, "RATE_LIMIT_PER_MINUTE", Settings.rate_limit_per_minute),
        heavy_rate_limit_per_minute=_number(
            env, "HEAVY_RATE_LIMIT_PER_MINUTE", Settings.heavy_rate_limit_per_minute
        ),
        allow_test_game_date=allow_test_game_date,
        test_daily_stats_cache_seconds=test_daily_stats_cache_seconds,
        daily_stats_min_players=_number(
            env, "DAILY_STATS_MIN_PLAYERS", Settings.daily_stats_min_players, minimum=1
        ),
        vapid_public_key=vapid_public_key,
        vapid_private_key=vapid_private_key,
        vapid_subject=vapid_subject,
        push_cron_token=push_cron_token,
        push_write_rate_limit_per_minute=_number(
            env, "PUSH_WRITE_RATE_LIMIT_PER_MINUTE", Settings.push_write_rate_limit_per_minute
        ),
    )


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings. Call reset_settings() in tests after patching env."""
    return load_settings()


def reset_settings() -> None:
    get_settings.cache_clear()
