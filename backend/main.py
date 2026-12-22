from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import logging
import sys
import threading
import time

from dotenv import load_dotenv
from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pymongo.errors import ConnectionFailure, PyMongoError
from app.observability import setup_observability, install_observability  # noqa: E402  # observability
from app.observability.middleware import printable  # noqa: E402

# .env must be loaded before settings are read
load_dotenv()

from app.config import ConfigError, get_settings  # noqa: E402
from app.db import MongoDB, get_players_collection  # noqa: E402
from app.logging_config import configure_logging  # noqa: E402
from app.ratelimit import client_ip  # noqa: E402
from app.security import BodyLimitMiddleware, RateLimitMiddleware, SecurityHeadersMiddleware  # noqa: E402
from app.routes import game, players  # noqa: E402
from app.services import espn, DataNotReadyError, InvalidInputError, game_today  # noqa: E402
from app.testclock import TestGameDateMiddleware  # noqa: E402
from app.analytics import daily_stats  # noqa: E402

try:
    settings = get_settings()
except ConfigError as exc:
    # Fail fast with a readable message instead of a traceback, so a
    # misconfigured deploy is obvious in the platform's logs.
    print(f"Configuration error: {exc}", file=sys.stderr)
    raise SystemExit(1)

configure_logging(settings.log_level, settings.log_format)
setup_observability()  # observability: after logging config, before Mongo connects
logger = logging.getLogger("wheredid")

VERSION = "0.1.0"


def _background_startup(stop: threading.Event) -> None:
    """Create indexes, then (if AUTO_SYNC) keep the ESPN data fresh.

    Runs in a thread so the API is available immediately, even when Mongo is
    slow or down at boot. Index creation is retried on every pass until it
    succeeds; the sync loop checks staleness at start and then every
    SYNC_CHECK_INTERVAL_HOURS, so an always-on container picks up the
    weekly roster refresh without a restart.
    """
    espn.sync_loop(stop, timedelta(hours=settings.sync_check_interval_hours), sync=settings.auto_sync)


@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info(
        "Starting WhereDid API",
        extra={
            "app_env": settings.app_env,
            "game_tz": settings.game_tz,
            "auto_sync": settings.auto_sync,
            "cors_origins": list(settings.cors_origins),
        },
    )
    MongoDB.connect_db()
    stop = threading.Event()
    threading.Thread(target=_background_startup, args=(stop,), daemon=True, name="startup-sync").start()
    try:
        yield
    finally:
        stop.set()
        MongoDB.close_db()


# The interactive docs and schema are for local development. In production
# they'd only hand a map of the API to scanners, so they're switched off.
_docs = {} if not settings.is_production else {"docs_url": None, "redoc_url": None, "openapi_url": None}

app = FastAPI(
    title="WhereDid API",
    description="NBA & NFL Player Guessing Game API",
    version=VERSION,
    lifespan=lifespan,
    **_docs,
)

# Middleware runs outermost-last-added. Inside CORS (so even a 429 or 413
# carries CORS headers and the browser can read it): the per-client rate
# limit first, then the body-size cap. See app/security.py.
app.add_middleware(BodyLimitMiddleware)
app.add_middleware(RateLimitMiddleware)

if settings.allow_test_game_date:
    # End-to-end tests only (app/testclock.py); load_settings() refuses it in
    # production. Inside CORS, so its 400 for a bad date carries CORS headers.
    logger.warning("ALLOW_TEST_GAME_DATE is on: requests may set the game date with X-Test-Game-Date")
    app.add_middleware(TestGameDateMiddleware)

if settings.test_daily_stats_cache_seconds is not None:
    # End-to-end tests only; load_settings() refuses it in production.
    logger.warning(
        "TEST_DAILY_STATS_CACHE_SECONDS is on: /game/daily-stats caches each date for %s s",
        settings.test_daily_stats_cache_seconds,
    )
    daily_stats.cache.set_test_ttl(settings.test_daily_stats_cache_seconds)
    daily_stats.buckets_cache.set_test_ttl(settings.test_daily_stats_cache_seconds)

# CORS origins come from CORS_ORIGINS / FRONTEND_URL (see app/config.py).
# No cookies are used, so credentials are not allowed. Authorization is
# only sent by the admin page.
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["Content-Type", "Authorization", "X-Client-ID", "X-Request-ID"],
)

_QUIET_PATHS = {"/health", "/ready"}


@app.middleware("http")
async def log_requests(request: Request, call_next):
    """One log line per request (replaces uvicorn's access log)."""
    started = time.perf_counter()
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        level = logging.DEBUG if request.url.path in _QUIET_PATHS and status < 400 else logging.INFO
        path = printable(request.url.path)
        logger.log(
            level,
            "%s %s %s",
            request.method,
            path,
            status,
            extra={
                "method": request.method,
                "path": path,
                "status": status,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                "client_ip": client_ip(request),
            },
        )


install_observability(app)  # observability: request metrics/traces + /admin and /events routes
# Outermost, so every response (including the ones above) gets the headers.
app.add_middleware(SecurityHeadersMiddleware)


@app.exception_handler(DataNotReadyError)
async def data_not_ready_handler(request: Request, exc: DataNotReadyError):
    """Data (players/colleges) hasn't finished syncing yet - this is a
    transient state, not a server bug, so it gets a 503 rather than a 500."""
    return JSONResponse(
        status_code=503,
        content={"detail": "Data is still syncing. Please try again shortly."},
    )


@app.exception_handler(InvalidInputError)
async def invalid_input_handler(request: Request, exc: InvalidInputError):
    return JSONResponse(status_code=400, content={"detail": str(exc)})


@app.exception_handler(ConnectionFailure)
async def database_unavailable_handler(request: Request, exc: ConnectionFailure):
    """Mongo unreachable (Atlas paused, network blip, ...): a transient 503
    the client can retry, rather than a generic 500."""
    logger.error("Database unavailable while processing %s %s: %s", request.method, request.url.path, exc)
    return JSONResponse(
        status_code=503,
        content={"detail": "Database temporarily unavailable. Please try again shortly."},
        headers={"Retry-After": "10"},
    )


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception):
    """Catch-all for anything a route didn't handle explicitly. Logs the real
    error server-side and returns a generic message so raw exception text
    (which may include Mongo/driver internals) never reaches the client.

    FastAPI's HTTPException is handled by its own default handler before
    this one ever runs, so explicit 404s etc. raised in routes are untouched.
    """
    logger.exception("Unhandled exception while processing %s %s", request.method, request.url.path)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


# HEAD too: uptime monitors (e.g. UptimeRobot HTTP checks) often send HEAD.
@app.api_route("/", methods=["GET", "HEAD"])
def read_root():
    return {
        "message": "Welcome to WhereDid API",
        "version": VERSION,
    }


@app.api_route("/health", methods=["GET", "HEAD"])
def health_check():
    """Liveness: the process is up and serving. Never touches the database,
    so a Mongo outage doesn't get the container restarted."""
    return {"status": "healthy"}


@app.get("/ready")
def readiness_check(response: Response):
    """Readiness: the database answers and player data has been synced.

    200 when the game can be played, 503 otherwise. Stale data (older than
    the weekly sync window) is reported but still counts as ready, since the
    game works fine on last week's rosters.
    """
    db_ok = MongoDB.ping()
    player_count = None
    last_sync = None
    if db_ok:
        try:
            player_count = get_players_collection().count_documents({"college": {"$ne": None}})
            last_sync = espn.last_synced_at()
        except PyMongoError:
            logger.exception("Readiness check query failed")
            db_ok = False

    ready = db_ok and bool(player_count)
    stale = None
    if db_ok:
        stale = last_sync is None or datetime.now(timezone.utc) - last_sync > espn.SYNC_MAX_AGE
    response.status_code = 200 if ready else 503
    return {
        "status": "ready" if ready else "not_ready",
        "database": "ok" if db_ok else "unreachable",
        "players": player_count,
        "lastSyncAt": last_sync.isoformat() if last_sync else None,
        "dataStale": stale,
        "syncRunning": espn.is_sync_running(),
        "lastSyncFailed": espn.sync_state["last_error"] is not None,
        "gameDate": game_today(),
        "gameTimeZone": settings.game_tz,
    }


# Include routes
app.include_router(game.router)
app.include_router(players.router)


if __name__ == "__main__":
    # Production entry point (see Dockerfile): exactly one worker, so there
    # is only one in-process sync loop and one rate-limit table.
    import uvicorn

    uvicorn.run(
        app,
        host="0.0.0.0",
        port=settings.port,
        workers=1,
        access_log=False,
        log_config=None,  # keep the logging set up by configure_logging
        server_header=False,  # don't advertise "server: uvicorn"
        timeout_graceful_shutdown=10,
    )
