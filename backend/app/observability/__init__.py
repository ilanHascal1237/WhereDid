"""Owner-only observability: request metrics, in-memory logs and traces.

Wiring (two calls in main.py):

    setup_observability()        # before MongoDB.connect_db(): Mongo spans + log handler
    install_observability(app)   # after the other middleware: request middleware + routers

Everything is in-process and bounded (see the module docstrings for limits),
so it costs nothing to host. In-memory data resets when the process restarts.
"""
import logging
import os
import sys
import time

from . import otel, persist
from .context import ClientInfo, current_client, current_request_id
from .logs import JsonFormatter, RingBufferHandler, store as log_store
from .middleware import ObservabilityMiddleware, access_logger, registry as metrics_registry
from .tracing import current_trace_id, span, store as trace_store, traced

STARTED_AT = time.time()

__all__ = [
    "ClientInfo", "current_client", "current_request_id", "current_trace_id",
    "install_observability", "log_store", "metrics_registry", "persist", "setup_observability",
    "span", "trace_store", "traced", "STARTED_AT",
]

_setup_done = False


def setup_observability() -> None:
    """Idempotent. Registers the Mongo command listener (must happen before
    the MongoClient is created), attaches the ring-buffer log handler to the
    root logger, configures the JSON access log and optional OTel export."""
    global _setup_done
    if _setup_done:
        return
    _setup_done = True

    from .tracing import register_mongo_listener
    register_mongo_listener()

    root = logging.getLogger()
    if not any(isinstance(h, RingBufferHandler) for h in root.handlers):
        root.addHandler(RingBufferHandler(log_store))

    # The access logger writes its own JSON line to stdout and doesn't
    # propagate, so it never doubles up with the app's root handlers.
    access_logger.setLevel(logging.INFO)
    access_logger.propagate = False
    if not access_logger.handlers:
        if os.getenv("ACCESS_LOG_JSON", "false").lower() != "false":
            stream = logging.StreamHandler(sys.stdout)
            stream.setFormatter(JsonFormatter())
            access_logger.addHandler(stream)
        access_logger.addHandler(RingBufferHandler(log_store))

    otel.init(trace_store)
    if persist.writer.on_finish not in trace_store.on_finish:
        trace_store.on_finish.append(persist.writer.on_finish)


def install_observability(app) -> None:
    """Add the request middleware and mount the /admin and /events routers.
    Call after other ``add_middleware`` calls so this one is outermost and
    times everything."""
    setup_observability()
    from app.routes import admin, events  # local import: routes import this package

    app.add_middleware(ObservabilityMiddleware)
    app.include_router(admin.router)
    app.include_router(events.router)
