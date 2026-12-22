"""Test helpers for the observability/analytics tests.

- ``call``: drive an ASGI app directly (httpx/TestClient isn't installed).
- ``FakeCollection``: an in-memory stand-in for a pymongo collection that
  supports just the operations the analytics code uses, including a tiny
  aggregation evaluator ($match / $group / $sort / $limit with the handful
  of operators our pipelines use). No live Mongo, no network.
"""
import asyncio
import json
import re
from typing import Any, List, Optional


def call(app, method: str, path: str, headers: Optional[dict] = None, body: bytes = b"",
         client_ip: str = "10.0.0.1"):
    """Returns (status, headers_dict, parsed_json_or_text)."""
    raw_path, _, query = path.partition("?")
    scope = {
        "type": "http", "asgi": {"version": "3.0"}, "http_version": "1.1",
        "method": method, "scheme": "http", "path": raw_path, "raw_path": raw_path.encode(),
        "query_string": query.encode(), "root_path": "",
        "headers": [(k.lower().encode(), v.encode()) for k, v in (headers or {}).items()],
        "client": (client_ip, 1234), "server": ("testserver", 80),
    }
    messages = []
    state = {"sent": False}

    async def receive():
        if not state["sent"]:
            state["sent"] = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.sleep(3600)

    async def send(message):
        messages.append(message)

    async def run():
        await app(scope, receive, send)

    asyncio.run(run())
    start = next(m for m in messages if m["type"] == "http.response.start")
    data = b"".join(m.get("body", b"") for m in messages if m["type"] == "http.response.body")
    hdrs = {k.decode(): v.decode() for k, v in start.get("headers", [])}
    try:
        parsed: Any = json.loads(data) if data else None
    except ValueError:
        parsed = data.decode()
    return start["status"], hdrs, parsed


# ---------------------------------------------------------------------------
# Fake Mongo collection
# ---------------------------------------------------------------------------

_MISSING = object()


def _get(doc: dict, path: str):
    cur: Any = doc
    for part in path.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return _MISSING
        cur = cur[part]
    return cur


def _matches(doc: dict, query: dict) -> bool:
    for key, cond in query.items():
        val = _get(doc, key)
        if isinstance(cond, dict) and any(k.startswith("$") for k in cond):
            for op, arg in cond.items():
                if op == "$exists":
                    if (val is not _MISSING) != bool(arg):
                        return False
                elif op == "$ne":
                    if val is not _MISSING and val == arg:
                        return False
                elif op == "$in":
                    if val is _MISSING or val not in arg:
                        return False
                elif op == "$nin":
                    if val is not _MISSING and val in arg:
                        return False
                elif op == "$gte":
                    if val is _MISSING or val < arg:
                        return False
                elif op == "$lt":
                    if val is _MISSING or val >= arg:
                        return False
                elif op == "$regex":
                    flags = re.I if "i" in cond.get("$options", "") else 0
                    if val is _MISSING or not re.search(arg, str(val), flags):
                        return False
                elif op == "$options":
                    pass
                elif op == "$lte":
                    if val is _MISSING or val > arg:
                        return False
                else:
                    raise NotImplementedError(op)
        elif val is _MISSING or val != cond:
            return False
    return True


def _expr(doc: dict, e):
    if isinstance(e, str) and e.startswith("$"):
        v = _get(doc, e[1:])
        return None if v is _MISSING else v
    if isinstance(e, dict):
        return {k: _expr(doc, v) for k, v in e.items()}
    return e


def _freeze(v):
    if isinstance(v, dict):
        return tuple(sorted((k, _freeze(x)) for k, x in v.items()))
    return v


def aggregate(docs: List[dict], pipeline: list) -> List[dict]:
    rows = [dict(d) for d in docs]
    for stage in pipeline:
        (op, arg), = stage.items()
        if op == "$match":
            rows = [r for r in rows if _matches(r, arg)]
        elif op == "$group":
            groups = {}
            for r in rows:
                key = _expr(r, arg["_id"])
                g = groups.setdefault(_freeze(key), {"_id": key})
                for field, acc in arg.items():
                    if field == "_id":
                        continue
                    (aop, aval), = acc.items()
                    if aop == "$sum":
                        g[field] = g.get(field, 0) + (_expr(r, aval) or 0)
                    elif aop == "$first":
                        if field not in g:
                            g[field] = _expr(r, aval)
                    else:
                        raise NotImplementedError(aop)
            rows = list(groups.values())
        elif op == "$sort":
            # Like Mongo, a missing field sorts first. Docs built in a test
            # often have no _id, so they keep their insertion order (the
            # sort is stable), as real ObjectIds would.
            for field, direction in reversed(list(arg.items())):
                rows.sort(key=lambda r: (_get(r, field) is not _MISSING,
                                         None if _get(r, field) is _MISSING else _get(r, field)),
                          reverse=direction < 0)
        elif op == "$limit":
            rows = rows[:arg]
        else:
            raise NotImplementedError(op)
    return rows


class _Cursor(list):
    def sort(self, key, direction=1):
        super().sort(key=lambda d: d.get(key), reverse=direction < 0)
        return self

    def limit(self, n):
        return _Cursor(self[:n])


class FakeCollection:
    def __init__(self, docs: Optional[List[dict]] = None):
        self.docs = list(docs or [])
        self.indexes = []
        self.pipelines = []

    def aggregate(self, pipeline, **kwargs):
        self.pipelines.append(pipeline)
        return iter(aggregate(self.docs, pipeline))

    def find(self, query=None, projection=None):
        return _Cursor(dict(d) for d in self.docs if _matches(d, query or {}))

    def find_one(self, query=None, projection=None, sort=None):
        found = self.find(query)
        return found[0] if found else None

    def insert_many(self, docs, ordered=True):
        self.docs.extend(dict(d) for d in docs)

    def estimated_document_count(self):
        return len(self.docs)

    def create_index(self, keys, **kwargs):
        self.indexes.append((keys, kwargs))
