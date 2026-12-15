"""POST /events: fire-and-forget analytics from the browser.

Only whitelisted client-side event types are accepted (daily_start,
daily_finish, endless_end, mascot_end); per-guess events are recorded
server-side. The body may be sent as text/plain so the browser doesn't need a
CORS preflight. Responses are empty; the client ignores them.
"""
import json
import logging

from fastapi import APIRouter, Request, Response
from fastapi.responses import JSONResponse

from app.analytics.events import MAX_BODY_BYTES, EventValidationError, validate_client_event
from app.analytics.ratelimit import RateLimiter
from app.analytics.store import writer
from app.observability import current_client
from app.ratelimit import rate_limit_key

logger = logging.getLogger(__name__)

router = APIRouter(tags=["analytics"])

# A real player sends a handful of events per game; this is generous.
limiter = RateLimiter(rate_per_min=30, burst=20)


def _error(status: int, detail: str) -> JSONResponse:
    return JSONResponse(status_code=status, content={"detail": detail})


async def _read_capped(request: Request, cap: int):
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > cap:
        return None
    body = b""
    async for chunk in request.stream():
        body += chunk
        if len(body) > cap:
            return None
    return body


@router.post("/events", status_code=204, include_in_schema=False)
async def ingest_event(request: Request):
    client = current_client()
    if not limiter.allow(rate_limit_key(client.ip or "unknown")):
        return _error(429, "Too many events")

    body = await _read_capped(request, MAX_BODY_BYTES)
    if body is None:
        return _error(413, "Event too large")
    try:
        payload = json.loads(body or b"null")
    except (ValueError, UnicodeDecodeError):
        return _error(400, "Body must be JSON")

    try:
        doc, client_id = validate_client_event(payload)
    except EventValidationError as exc:
        return _error(400, str(exc))

    writer.enqueue(doc, client_id=client_id or client.client_id, ip=client.ip, user_agent=client.user_agent)
    return Response(status_code=204)
