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

# .env must be loaded before settings are read
load_dotenv()

from app.config import ConfigError, get_settings  # noqa: E402
from app.db import MongoDB, ensure_indexes, get_players_collection  # noqa: E402
from app.logging_config import configure_logging  # noqa: E402
from app.ratelimit import client_ip  # noqa: E402
from app.routes import game, players  # noqa: E402
from app.services import espn, DataNotReadyError, InvalidInputError, game_today  # noqa: E402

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
    slow or down at boot. The sync loop checks staleness at start and then
    every SYNC_CHECK_INTERVAL_HOURS, so an always-on container picks up the
    weekly roster refresh without a restart.
    """
    try:
        ensure_indexes()
    except PyMongoError:
        logger.exception("Could not create MongoDB indexes at startup (database unreachable?)")
    if settings.auto_sync:
        espn.sync_loop(stop, timedelta(hours=settings.sync_check_interval_hours))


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


app = FastAPI(
    title="WhereDid API",
    description="NBA & NFL Player Guessing Game API",
    version=VERSION,
    lifespan=lifespan,
)

# CORS origins come from CORS_ORIGINS / FRONTEND_URL (see app/config.py).
# The API uses no cookies or auth headers, so credentials are not allowed.
app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "OPTIONS"],
    allow_headers=["*"],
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
        logger.log(
            level,
            "%s %s %s",
            request.method,
            request.url.path,
            status,
            extra={
                "method": request.method,
                "path": request.url.path,
                "status": status,
                "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                "client_ip": client_ip(request),
            },
        )


install_observability(app)  # observability: request metrics/traces + /admin and /events routes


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


@app.get("/")
def read_root():
    return {
        "message": "Welcome to WhereDid API",
        "version": VERSION,
    }


@app.get("/health")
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
        timeout_graceful_shutdown=10,
    )
