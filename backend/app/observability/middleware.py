"""Pure-ASGI request middleware.

Per request it:
  - assigns a request id (honours a sane incoming ``X-Request-ID``) and
    returns it in the ``X-Request-ID`` response header
  - starts a trace, so Mongo calls etc. show up as child spans
  - times the request and records route template, method, status, duration
    into the metrics registry
  - emits one structured JSON log line (logger ``wheredid.access``)

Pure ASGI (rather than ``BaseHTTPMiddleware``) keeps streaming responses and
contextvars working and adds almost no overhead.
"""
import logging
import re
import time
import uuid

from .context import ClientInfo, client_var, request_id_var
from . import metrics as metrics_mod
from . import tracing

access_logger = logging.getLogger("wheredid.access")

_REQUEST_ID_RE = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")
_CLIENT_ID_RE = re.compile(r"^[A-Za-z0-9\-]{8,64}$")

# Admin polling would drown out real traffic, so it's never traced, counted or
# kept in the log buffers (it still gets a stdout access line).
UNTRACKED_PREFIXES = ("/admin",)
# Cheap health pings are counted in metrics but not traced.
UNTRACED_PATHS = ("/health", "/favicon.ico")

registry = metrics_mod.MetricsRegistry()


def _header(scope, name: bytes) -> str:
    for k, v in scope.get("headers") or []:
        if k == name:
            try:
                return v.decode("latin-1")
            except Exception:
                return ""
    return ""


def _client_ip(scope) -> str:
    # Same trust rules as rate limiting (CLIENT_IP_HEADER, then the
    # TRUSTED_PROXY_HOPS-th X-Forwarded-For entry from the right, then the
    # TCP peer). Never the leftmost XFF entry: clients control it, and this
    # IP keys the admin login lockout and the /events limiter. Used only in
    # memory (rate limiting, daily hash).
    from starlette.requests import Request
    from app.ratelimit import client_ip

    try:
        return client_ip(Request(scope))[:64]
    except Exception:
        client = scope.get("client")
        return client[0] if client else ""


def printable(text: str, limit: int = 200) -> str:
    """Escape control characters (newlines, ANSI escapes) so a crafted path
    can't forge extra lines in a log viewer or terminal."""
    text = text[:limit]
    if text.isprintable():
        return text
    return "".join(c if c.isprintable() else repr(c)[1:-1] for c in text)


def route_template(scope) -> str:
    route = scope.get("route")
    path = getattr(route, "path", None) or getattr(route, "path_format", None)
    return path or "<unmatched>"


class ObservabilityMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        incoming = _header(scope, b"x-request-id")
        request_id = incoming if _REQUEST_ID_RE.match(incoming) else uuid.uuid4().hex
        client_id = _header(scope, b"x-client-id")
        client = ClientInfo(
            ip=_client_ip(scope),
            user_agent=_header(scope, b"user-agent")[:200],
            client_id=client_id if _CLIENT_ID_RE.match(client_id) else "",
        )
        rid_token = request_id_var.set(request_id)
        client_token = client_var.set(client)

        method = scope.get("method", "GET")
        raw_path = scope.get("path", "")
        path = printable(raw_path, 400)
        tracked = not raw_path.startswith(UNTRACKED_PREFIXES)
        traced = tracked and method != "OPTIONS" and raw_path not in UNTRACED_PATHS

        trace = tokens = None
        if traced:
            trace, tokens = tracing.start_trace(f"{method} {path}", kind="request", request_id=request_id)

        status_holder = {"status": 500}
        start = time.perf_counter()

        async def send_wrapper(message):
            if message["type"] == "http.response.start":
                status_holder["status"] = message["status"]
                headers = list(message.get("headers") or [])
                headers.append((b"x-request-id", request_id.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        error = None
        try:
            await self.app(scope, receive, send_wrapper)
        except BaseException as exc:
            error = exc
            status_holder["status"] = 500
            raise
        finally:
            duration_ms = (time.perf_counter() - start) * 1000
            status = status_holder["status"]
            template = route_template(scope)
            route_key = f"{method} {template}"
            if trace is not None:
                # unmatched paths keep their raw path in the trace (metrics use one bucket)
                trace.name = route_key if template != "<unmatched>" else f"{method} {path[:120]}"
                trace.root.name = trace.name
                trace.root.set(**{"http.method": method, "http.route": template,
                                  "http.target": path, "http.status_code": status})
                tracing.finish_trace(trace, tokens, status=status, error=error)
            if tracked:
                registry.record(route_key, status, duration_ms)
            self._log(method, path, template, status, duration_ms, request_id,
                      trace.trace_id if trace else None, tracked)
            if error is None:
                # On an unhandled error leave them set so the app-level
                # exception handler (outside this middleware) still logs the
                # request id; each request runs in its own task context anyway.
                request_id_var.reset(rid_token)
                client_var.reset(client_token)

    @staticmethod
    def _log(method, path, template, status, duration_ms, request_id, trace_id, tracked):
        level = logging.ERROR if status >= 500 else logging.WARNING if status >= 400 and status != 404 else logging.INFO
        access_logger.log(
            level,
            "%s %s %s %.1fms", method, template if template != "<unmatched>" else path, status, duration_ms,
            extra={
                "request_id": request_id,
                "trace_id": trace_id,
                "http_method": method,
                "route": template,
                "path": path[:200],
                "status": status,
                "duration_ms": round(duration_ms, 2),
                # read by the ring-buffer handler filter
                "_untracked": not tracked,
            },
        )
