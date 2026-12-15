"""A tiny in-process tracer.

A *trace* is one unit of work (an HTTP request, or a background job such as
the ESPN sync) made of nested *spans*. Usage::

    with span("espn.fetch_rosters", league="NBA"):
        ...

    @traced("espn.sync_players")      # starts a new trace if none is active
    def sync_players(): ...

Mongo commands become child spans automatically via a pymongo
``CommandListener`` (see ``MongoSpanListener``), so services need no edits.

Finished traces are serialized to plain dicts and kept in a bounded ring
buffer (``TraceStore``). Optional OpenTelemetry export hangs off
``TraceStore.on_finish``.
"""
import functools
import logging
import os
import threading
import time
from contextlib import contextmanager
from contextvars import ContextVar
from typing import Callable, Dict, List, Optional

from .context import current_request_id
from .ringbuffer import RingBuffer

logger = logging.getLogger(__name__)

MAX_SPANS_PER_TRACE = 100
MAX_ATTR_LEN = 200


def _new_id(nbytes: int) -> str:
    return os.urandom(nbytes).hex()


def _clean_attrs(attrs: dict) -> dict:
    out = {}
    for k, v in attrs.items():
        if v is None:
            continue
        if not isinstance(v, (int, float, bool)):
            v = str(v)[:MAX_ATTR_LEN]
        out[str(k)[:40]] = v
    return out


class Span:
    __slots__ = ("name", "span_id", "parent_id", "start", "end", "attrs", "error")

    def __init__(self, name: str, parent_id: Optional[str], attrs: Optional[dict] = None):
        self.name = name[:80]
        self.span_id = _new_id(8)
        self.parent_id = parent_id
        self.start = time.perf_counter()
        self.end: Optional[float] = None
        self.attrs = _clean_attrs(attrs or {})
        self.error: Optional[str] = None

    def set(self, **attrs) -> None:
        self.attrs.update(_clean_attrs(attrs))

    def finish(self, error: Optional[BaseException] = None) -> None:
        if self.end is None:
            self.end = time.perf_counter()
        if error is not None and self.error is None:
            self.error = f"{type(error).__name__}: {error}"[:300]


class _NoopSpan:
    """Returned when tracing is inactive so callers can always call .set()."""

    name = span_id = parent_id = None

    def set(self, **attrs) -> None:
        pass


NOOP_SPAN = _NoopSpan()


class Trace:
    def __init__(self, name: str, kind: str = "request", request_id: Optional[str] = None):
        self.trace_id = _new_id(16)
        self.name = name
        self.kind = kind
        self.request_id = request_id
        self.start_wall = time.time()
        self.root = Span(name, None)
        self.spans: List[Span] = [self.root]
        self.dropped = 0
        self.status: Optional[int] = None
        self.error: Optional[str] = None
        self.pending: Dict[int, Span] = {}  # in-flight Mongo commands
        self._lock = threading.Lock()

    def add_span(self, name: str, parent_id: Optional[str], attrs: Optional[dict] = None):
        with self._lock:
            if len(self.spans) >= MAX_SPANS_PER_TRACE:
                self.dropped += 1
                return None
            s = Span(name, parent_id or self.root.span_id, attrs)
            self.spans.append(s)
            return s

    def to_dict(self) -> dict:
        t0 = self.root.start
        end = self.root.end or time.perf_counter()
        spans = []
        for s in self.spans:
            s_end = s.end if s.end is not None else end
            spans.append({
                "span_id": s.span_id,
                "parent_id": s.parent_id,
                "name": s.name,
                "start_ms": round((s.start - t0) * 1000, 3),
                "duration_ms": round((s_end - s.start) * 1000, 3),
                "attrs": s.attrs,
                "error": s.error,
            })
        error_count = sum(1 for s in spans if s["error"])
        return {
            "trace_id": self.trace_id,
            "name": self.name,
            "kind": self.kind,
            "request_id": self.request_id,
            "start": self.start_wall,
            "duration_ms": round((end - t0) * 1000, 3),
            "status": self.status,
            "error": self.error or self.root.error,
            "span_count": len(spans),
            "dropped_spans": self.dropped,
            "error_spans": error_count,
            "attrs": self.root.attrs,
            "spans": spans,
        }


_trace_var: ContextVar[Optional[Trace]] = ContextVar("wheredid_trace", default=None)
_span_var: ContextVar[Optional[Span]] = ContextVar("wheredid_span", default=None)


def current_trace() -> Optional[Trace]:
    return _trace_var.get()


def current_trace_id() -> Optional[str]:
    t = _trace_var.get()
    return t.trace_id if t else None


class TraceStore:
    """Bounded store of finished traces plus the latest trace of each
    background job (so e.g. the last ESPN sync isn't evicted by traffic)."""

    def __init__(self, capacity: int = 500):
        self.buffer = RingBuffer(capacity)
        self.jobs: Dict[str, dict] = {}
        self.on_finish: List[Callable[[dict], None]] = []

    def add(self, trace_dict: dict) -> None:
        self.buffer.append(trace_dict)
        if trace_dict.get("kind") == "job":
            self.jobs[trace_dict["name"]] = trace_dict
        for cb in list(self.on_finish):
            try:
                cb(trace_dict)
            except Exception:  # an exporter must never break a request
                logger.debug("trace on_finish callback failed", exc_info=True)

    def get(self, trace_id: str) -> Optional[dict]:
        found = self.buffer.find(lambda t: t["trace_id"] == trace_id)
        if found:
            return found
        return next((t for t in self.jobs.values() if t["trace_id"] == trace_id), None)

    def list(self, limit: int = 50, before: Optional[int] = None, route: Optional[str] = None,
             min_ms: Optional[float] = None, errors_only: bool = False,
             request_id: Optional[str] = None) -> List[dict]:
        def pred(t: dict) -> bool:
            if route and route.lower() not in t["name"].lower():
                return False
            if min_ms is not None and t["duration_ms"] < min_ms:
                return False
            if errors_only and not ((t["status"] or 0) >= 500 or t["error"] or t["error_spans"]):
                return False
            if request_id and t.get("request_id") != request_id:
                return False
            return True

        rows = self.buffer.query(pred, before=before, limit=limit)
        return [{k: v for k, v in t.items() if k != "spans"} for t in rows]


store = TraceStore()


def start_trace(name: str, kind: str = "request", request_id: Optional[str] = None):
    """Begin a trace and make it current. Returns ``(trace, token)``; pass both
    to ``finish_trace``."""
    trace = Trace(name, kind=kind, request_id=request_id or current_request_id())
    tokens = (_trace_var.set(trace), _span_var.set(trace.root))
    return trace, tokens


def finish_trace(trace: Trace, tokens=None, status: Optional[int] = None,
                 error: Optional[BaseException] = None, record: bool = True) -> dict:
    trace.root.finish(error)
    trace.status = status
    if error is not None:
        trace.error = trace.root.error
    if tokens is not None:
        try:
            _span_var.reset(tokens[1])
            _trace_var.reset(tokens[0])
        except ValueError:  # reset from a different context; harmless
            pass
    data = trace.to_dict()
    if record:
        store.add(data)
    return data


@contextmanager
def span(name: str, root: bool = False, **attrs):
    """Time a block as a child span of the current span.

    With no active trace this is a no-op, unless ``root=True``, in which case
    it starts (and records) a new background-job trace.
    """
    trace = _trace_var.get()
    if trace is None:
        if not root:
            yield NOOP_SPAN
            return
        trace, tokens = start_trace(name, kind="job")
        trace.root.set(**attrs)
        try:
            yield trace.root
        except BaseException as exc:
            finish_trace(trace, tokens, error=exc)
            raise
        finish_trace(trace, tokens)
        return

    parent = _span_var.get()
    s = trace.add_span(name, parent.span_id if parent else None, attrs)
    if s is None:
        yield NOOP_SPAN
        return
    token = _span_var.set(s)
    try:
        yield s
    except BaseException as exc:
        s.finish(exc)
        raise
    finally:
        s.finish()
        _span_var.reset(token)


def traced(name: Optional[str] = None, root: bool = True):
    """Decorator form of ``span``. By default it starts a job trace when
    called outside a request (e.g. from a background thread)."""

    def decorator(fn):
        span_name = name or f"{fn.__module__.rsplit('.', 1)[-1]}.{fn.__name__}"

        @functools.wraps(fn)
        def wrapper(*args, **kwargs):
            with span(span_name, root=root):
                return fn(*args, **kwargs)

        return wrapper

    return decorator


try:  # pymongo is a hard dependency of the app, but keep this module importable without it
    from pymongo import monitoring as _monitoring

    _ListenerBase = _monitoring.CommandListener
except Exception:  # pragma: no cover
    _monitoring = None
    _ListenerBase = object


# Commands that are driver housekeeping rather than app queries
_IGNORED_COMMANDS = {"hello", "ismaster", "isMaster", "saslStart", "saslContinue", "endSessions", "getMore"}


class MongoSpanListener(_ListenerBase):
    """Turns each Mongo command issued inside a trace into a child span."""

    def started(self, event):
        trace = _trace_var.get()
        if trace is None or event.command_name in _IGNORED_COMMANDS:
            return
        collection = event.command.get(event.command_name)
        parent = _span_var.get()
        s = trace.add_span(
            f"mongo.{event.command_name}",
            parent.span_id if parent else None,
            {"db.collection": collection if isinstance(collection, str) else None,
             "db.name": event.database_name},
        )
        if s is not None:
            with trace._lock:
                if len(trace.pending) < 50:
                    trace.pending[event.request_id] = s

    def _end(self, event, error: Optional[str] = None):
        trace = _trace_var.get()
        if trace is None:
            return
        with trace._lock:
            s = trace.pending.pop(event.request_id, None)
        if s is None:
            return
        s.end = s.start + event.duration_micros / 1_000_000
        if error:
            s.error = error[:300]

    def succeeded(self, event):
        self._end(event)

    def failed(self, event):
        failure = getattr(event, "failure", None)
        msg = failure.get("errmsg") if isinstance(failure, dict) else str(failure)
        self._end(event, error=f"Mongo {event.command_name} failed: {msg}")


_listener_registered = False


def register_mongo_listener() -> None:
    """Register globally. Must run before the MongoClient is created."""
    global _listener_registered
    if _listener_registered or _monitoring is None:
        return
    _monitoring.register(MongoSpanListener())
    _listener_registered = True
