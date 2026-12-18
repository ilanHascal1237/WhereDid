"""Optional OpenTelemetry export (e.g. to Grafana Cloud's free OTLP endpoint).

Enabled only when ``OTEL_EXPORTER_OTLP_ENDPOINT`` is set. The OTel packages
(SDK + exporter) are imported lazily and are *not* in requirements.txt; install
them with ``pip install -r requirements-otel.txt``. If they're missing, a single warning
is logged and the app runs normally.

Our own tracer stays the source of truth: each finished trace is replayed into
OTel spans with the original timestamps, then the SDK's batch processor ships
them in a background thread. Standard OTel env vars apply, e.g.
``OTEL_EXPORTER_OTLP_HEADERS`` for auth and ``OTEL_SERVICE_NAME``.
"""
import logging
import os
import time

logger = logging.getLogger(__name__)

_tracer = None
_state = {"enabled": False, "error": None, "exported": 0}


def status() -> dict:
    return {"configured": bool(os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT")), **_state}


def init(trace_store) -> bool:
    global _tracer
    if not os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT") or _state["enabled"]:
        return _state["enabled"]
    try:
        from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
    except ImportError as exc:
        _state["error"] = f"OpenTelemetry packages not installed ({exc.name}); pip install -r requirements-otel.txt"
        logger.warning("OTEL_EXPORTER_OTLP_ENDPOINT is set but %s", _state["error"])
        return False

    resource = Resource.create({
        "service.name": os.getenv("OTEL_SERVICE_NAME", "wheredid-api"),
        "service.version": os.getenv("GIT_SHA") or os.getenv("RENDER_GIT_COMMIT")
        or os.getenv("RAILWAY_GIT_COMMIT_SHA") or "dev",
    })
    provider = TracerProvider(resource=resource)
    # Endpoint/headers come from the standard OTEL_EXPORTER_OTLP_* env vars
    provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(), max_queue_size=512))
    _tracer = provider.get_tracer("wheredid")
    trace_store.on_finish.append(export_trace)
    _state["enabled"] = True
    logger.info("OpenTelemetry export enabled")
    return True


def export_trace(trace: dict) -> None:
    if _tracer is None:
        return
    from opentelemetry import trace as ot_trace
    from opentelemetry.trace import Status, StatusCode

    start_ns = int(trace["start"] * 1e9)
    by_id = {}
    # spans are stored parent-before-child, so parents exist when children start
    for s in trace["spans"]:
        parent = by_id.get(s["parent_id"])
        ctx = ot_trace.set_span_in_context(parent) if parent is not None else None
        ot_span = _tracer.start_span(
            s["name"], context=ctx,
            start_time=start_ns + int(s["start_ms"] * 1e6),
            attributes={**s["attrs"], **({"request_id": trace["request_id"]} if parent is None and trace.get("request_id") else {})},
        )
        if s["error"]:
            ot_span.set_status(Status(StatusCode.ERROR, s["error"]))
        by_id[s["span_id"]] = ot_span
    for s in reversed(trace["spans"]):
        by_id[s["span_id"]].end(end_time=start_ns + int((s["start_ms"] + s["duration_ms"]) * 1e6))
    _state["exported"] += 1
    _state["last_export"] = time.time()
