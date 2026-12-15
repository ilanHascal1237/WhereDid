"""Per-request context shared by the middleware, tracer, log handler and
analytics hooks.

Everything lives in ``contextvars`` so it follows the request across
``await`` points and into Starlette's threadpool (sync routes), without any
route having to accept a ``Request`` argument.
"""
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Optional


@dataclass(frozen=True)
class ClientInfo:
    """Who made the request. ``ip`` is kept in memory only and is never
    written to Mongo, logs or traces; analytics hashes it with a daily salt."""

    ip: str = ""
    user_agent: str = ""
    client_id: str = ""  # anonymous id from the X-Client-ID header, if sent


request_id_var: ContextVar[Optional[str]] = ContextVar("wheredid_request_id", default=None)
client_var: ContextVar[Optional[ClientInfo]] = ContextVar("wheredid_client", default=None)


def current_request_id() -> Optional[str]:
    return request_id_var.get()


def current_client() -> ClientInfo:
    return client_var.get() or ClientInfo()
