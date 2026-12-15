"""Logging integration: a standard ``logging.Handler`` that copies records into
in-memory ring buffers, plus a JSON formatter for the per-request access line.

Because it is just a handler on the root logger, it coexists with whatever
formatter/handlers the rest of the app configures (``basicConfig`` or a JSON
stdout handler); it never replaces them.

Two buffers:
  - ``recent``: the last 2,000 records of any level (live tail)
  - ``problems``: the last 300 WARNING+ records, so errors survive a burst of
    INFO traffic that would push them out of ``recent``
"""
import json
import logging
import time
import traceback
from typing import List, Optional

from .context import current_request_id
from .ringbuffer import RingBuffer

MAX_MESSAGE_LEN = 1000
MAX_TRACEBACK_LEN = 4000

LEVELS = {"DEBUG": 10, "INFO": 20, "WARNING": 30, "ERROR": 40, "CRITICAL": 50}

# Attributes every LogRecord has; anything else passed via ``extra=`` is
# treated as structured context and kept (small values only).
_STD_ATTRS = set(vars(logging.LogRecord("x", 0, "x", 0, "x", None, None))) | {"message", "asctime"}


def _trace_id() -> Optional[str]:
    from .tracing import current_trace_id  # local import avoids a cycle
    return current_trace_id()


def _extras(record: logging.LogRecord) -> dict:
    out = {}
    for k, v in record.__dict__.items():
        if k in _STD_ATTRS or k.startswith("_") or k in ("request_id", "trace_id"):
            continue
        if isinstance(v, (str, int, float, bool)) or v is None:
            out[k] = v if not isinstance(v, str) else v[:200]
        if len(out) >= 20:
            break
    return out


class LogStore:
    def __init__(self, capacity: int = 2000, problem_capacity: int = 300):
        self.recent = RingBuffer(capacity)
        self.problems = RingBuffer(problem_capacity)

    def add(self, entry: dict) -> None:
        self.recent.append(entry)
        if entry["levelno"] >= logging.WARNING:
            # separate copy: each buffer stamps its own seq
            self.problems.append(dict(entry))

    def query(self, level: Optional[str] = None, q: Optional[str] = None,
              request_id: Optional[str] = None, trace_id: Optional[str] = None,
              after: Optional[int] = None, before: Optional[int] = None,
              limit: int = 200) -> dict:
        min_level = LEVELS.get((level or "").upper(), 0)
        buf = self.problems if min_level >= logging.WARNING else self.recent
        needle = (q or "").lower()

        def pred(e: dict) -> bool:
            if e["levelno"] < min_level:
                return False
            if request_id and e.get("request_id") != request_id:
                return False
            if trace_id and e.get("trace_id") != trace_id:
                return False
            if needle and needle not in e["msg"].lower() and needle not in e["logger"].lower() \
                    and needle not in (e.get("exc") or "").lower():
                return False
            return True

        items = buf.query(pred, after=after, before=before, limit=limit)
        return {"buffer": "problems" if buf is self.problems else "recent",
                "last_seq": buf.last_seq, "capacity": buf.capacity, "items": items}

    def clear(self) -> None:
        self.recent.clear()
        self.problems.clear()


store = LogStore()


def entry_from_record(record: logging.LogRecord) -> dict:
    try:
        msg = record.getMessage()
    except Exception:
        msg = str(record.msg)
    exc = None
    if record.exc_info and record.exc_info[0] is not None:
        exc = "".join(traceback.format_exception(*record.exc_info))
        if len(exc) > MAX_TRACEBACK_LEN:
            # keep the start (where it was raised) and the end (the exception)
            head = MAX_TRACEBACK_LEN // 3
            exc = exc[:head] + "\n...\n" + exc[-(MAX_TRACEBACK_LEN - head):]
    elif record.stack_info:
        exc = record.stack_info[-MAX_TRACEBACK_LEN:]
    return {
        "ts": record.created,
        "level": record.levelname,
        "levelno": record.levelno,
        "logger": record.name,
        "msg": msg[:MAX_MESSAGE_LEN],
        "request_id": getattr(record, "request_id", None) or current_request_id(),
        "trace_id": getattr(record, "trace_id", None) or _trace_id(),
        "exc": exc,
        "extra": _extras(record),
    }


class RingBufferHandler(logging.Handler):
    """Copies every record it sees into a ``LogStore``."""

    def __init__(self, log_store: LogStore = store, level: int = logging.INFO):
        super().__init__(level)
        self.log_store = log_store

    def emit(self, record: logging.LogRecord) -> None:
        if getattr(record, "_untracked", False):  # e.g. admin polling requests
            return
        try:
            self.log_store.add(entry_from_record(record))
        except Exception:  # never let logging break the app
            self.handleError(record)


class JsonFormatter(logging.Formatter):
    """One JSON object per line; includes request/trace ids and ``extra`` fields."""

    def format(self, record: logging.LogRecord) -> str:
        entry = entry_from_record(record)
        out = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime(entry["ts"])) + f".{int(entry['ts'] % 1 * 1000):03d}Z",
            "level": entry["level"],
            "logger": entry["logger"],
            "msg": entry["msg"],
        }
        if entry["request_id"]:
            out["request_id"] = entry["request_id"]
        if entry["trace_id"]:
            out["trace_id"] = entry["trace_id"]
        out.update(entry["extra"])
        if entry["exc"]:
            out["exc"] = entry["exc"]
        return json.dumps(out, default=str)


def attached_handlers(logger: logging.Logger) -> List[logging.Handler]:
    return [h for h in logger.handlers if isinstance(h, RingBufferHandler)]
