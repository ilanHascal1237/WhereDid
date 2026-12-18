"""Saved traces: which finished traces go to Mongo, the writer's caps, and
the admin API's ``saved=true`` view. Uses the in-memory FakeCollection."""
import pytest
from fastapi import FastAPI

from app.observability import persist, tracing
from app.routes import admin

from .obs_helpers import FakeCollection, call

AUTH = {"Authorization": "Bearer s3cret-token"}


def _trace(name="GET /game/guess", status=200, ms=10.0, kind="request", error=None, error_spans=0, start=1000.0):
    return {"trace_id": f"{abs(hash(name)) % 10**8:08d}{int(start):08d}", "name": name, "kind": kind, "request_id": "r1",
            "start": start, "duration_ms": ms, "status": status, "error": error, "span_count": 2,
            "dropped_spans": 0, "error_spans": error_spans, "attrs": {"http.route": "/game/guess"},
            "seq": 7, "spans": [{"span_id": "a", "parent_id": None, "name": name, "start_ms": 0,
                                 "duration_ms": ms, "attrs": {}, "error": None}]}


@pytest.fixture
def coll(monkeypatch):
    c = FakeCollection()
    monkeypatch.setenv("TRACE_PERSIST_ENABLED", "true")
    monkeypatch.setattr(persist, "get_traces_collection", lambda: c)
    return c


@pytest.fixture
def w(monkeypatch):
    w = persist.TraceWriter()
    monkeypatch.setattr(w, "_ensure_thread", lambda: None)
    return w


class TestWhatGetsSaved:
    def test_reasons(self):
        assert persist.reason(_trace()) is None
        assert persist.reason(_trace(status=503)) == "error"
        assert persist.reason(_trace(error="boom")) == "error"
        assert persist.reason(_trace(error_spans=1)) == "error"
        assert persist.reason(_trace(status=404)) is None
        assert persist.reason(_trace(ms=500)) == "slow"
        assert persist.reason(_trace(kind="job", name="espn.sync_players")) == "job"

    def test_slow_threshold_is_configurable(self, monkeypatch):
        monkeypatch.setenv("TRACE_PERSIST_SLOW_MS", "50")
        assert persist.reason(_trace(ms=60)) == "slow"


class TestWriter:
    def test_saves_only_interesting_traces_with_ttl(self, coll, w):
        w.on_finish(_trace())
        w.on_finish(_trace(status=500, start=1001))
        w.on_finish(_trace(ms=900, start=1002))
        assert w.flush() == 2
        err, slow = coll.docs
        assert err["_id"] == err["trace_id"] and err["reason"] == "error" and err["is_error"] is True
        assert slow["reason"] == "slow" and slow["is_error"] is False
        assert "seq" not in err and err["spans"]
        assert coll.indexes[0] == ("exp", {"expireAfterSeconds": 0})
        assert (err["exp"] - persist.datetime.now(persist.timezone.utc)).days in (13, 14)

    def test_disabled(self, coll, w, monkeypatch):
        monkeypatch.setenv("TRACE_PERSIST_ENABLED", "false")
        w.on_finish(_trace(status=500))
        assert w.flush() == 0 and coll.docs == []

    def test_hourly_cap(self, coll, w, monkeypatch):
        monkeypatch.setenv("TRACE_PERSIST_MAX_PER_HOUR", "2")
        for i in range(5):
            w.on_finish(_trace(status=500, start=1000 + i))
        assert w.flush() == 2 and w.stats["dropped"] == 3

    def test_queue_is_bounded(self, coll, monkeypatch):
        w = persist.TraceWriter(maxsize=1)
        monkeypatch.setattr(w, "_ensure_thread", lambda: None)
        assert [w.enqueue(_trace(), "slow") for _ in range(3)] == [True, False, False]

    def test_storage_cap(self, coll, w, monkeypatch):
        monkeypatch.setenv("TRACE_PERSIST_MAX_STORED", "1")
        coll.docs.append({"_id": "old"})
        w.on_finish(_trace(status=500))
        assert w.flush() == 0 and w.stats["dropped"] == 1

    def test_mongo_failure_is_swallowed(self, w, monkeypatch):
        monkeypatch.setenv("TRACE_PERSIST_ENABLED", "true")

        def boom():
            raise RuntimeError("mongo down")
        monkeypatch.setattr(persist, "get_traces_collection", boom)
        w.on_finish(_trace(status=500))
        assert w.flush() == 0 and w.stats["failed"] == 1

    def test_hooked_into_the_trace_store(self):
        from app.observability import setup_observability, trace_store
        setup_observability()
        assert persist.writer.on_finish in trace_store.on_finish


class TestAdminSavedTraces:
    @pytest.fixture
    def app(self, monkeypatch, coll, w):
        monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
        for t in (_trace(status=500, start=1000), _trace(name="GET /game/endless/next", ms=800, start=2000),
                  _trace(kind="job", name="espn.sync_players", ms=40000, start=3000)):
            w.on_finish(t)
        w.flush()
        a = FastAPI()
        a.include_router(admin.router)
        return a

    def test_lists_newest_first_without_spans(self, app):
        status, _, body = call(app, "GET", "/admin/traces?saved=true", headers=AUTH)
        assert status == 200 and body["saved"] is True
        assert [t["start"] for t in body["items"]] == [3000, 2000, 1000]
        assert all("spans" not in t and "exp" not in t and t["saved"] for t in body["items"])

    def test_filters(self, app):
        def names(q):
            return [t["name"] for t in call(app, "GET", f"/admin/traces?saved=true&{q}", headers=AUTH)[2]["items"]]
        assert names("errors=true") == ["GET /game/guess"]
        assert names("route=ENDLESS") == ["GET /game/endless/next"]
        assert names("min_ms=1000") == ["espn.sync_players"]
        assert names("before=2500") == ["GET /game/endless/next", "GET /game/guess"]
        assert names("route=.*") == []  # the route filter is literal text, not a regex

    def test_detail_falls_back_to_saved(self, app):
        tid = _trace(status=500, start=1000)["trace_id"]
        assert tracing.store.get(tid) is None
        status, _, body = call(app, "GET", f"/admin/traces/{tid}", headers=AUTH)
        assert status == 200 and body["trace"]["saved"] is True and body["trace"]["spans"]

    def test_db_error_is_a_503(self, app, monkeypatch):
        def boom():
            raise RuntimeError("down")
        monkeypatch.setattr(persist, "get_traces_collection", boom)
        assert call(app, "GET", "/admin/traces?saved=true", headers=AUTH)[0] == 503
        assert call(app, "GET", "/admin/traces/nope", headers=AUTH)[0] == 404


class TestWriterStatus:
    def test_status_counts_and_defaults(self, coll, w):
        w.on_finish(_trace(status=500))
        assert w.flush() == 1
        st = w.status()
        assert st["queued"] == 1 and st["written"] == 1 and st["failed"] == 0 and st["dropped"] == 0
        assert st["pending"] == 0 and st["this_hour"] == 1 and st["storage_full"] is False
        assert st["enabled"] is True and st["ttl_days"] == 14 and st["slow_ms"] == 500
        assert st["last_write"] is not None and st["last_error"] is None

    def test_status_reports_configured_ttl_and_slow_threshold(self, coll, w, monkeypatch):
        monkeypatch.setenv("TRACE_PERSIST_TTL_DAYS", "3")
        monkeypatch.setenv("TRACE_PERSIST_SLOW_MS", "250")
        st = w.status()
        assert st["ttl_days"] == 3 and st["slow_ms"] == 250

    def test_invalid_env_values_fall_back_to_defaults(self, monkeypatch):
        monkeypatch.setenv("TRACE_PERSIST_SLOW_MS", "not-a-number")
        assert persist.reason(_trace(ms=499)) is None
        assert persist.reason(_trace(ms=500)) == "slow"

    def test_failed_write_records_last_error(self, w, monkeypatch):
        monkeypatch.setenv("TRACE_PERSIST_ENABLED", "true")

        def boom():
            raise RuntimeError("mongo down")
        monkeypatch.setattr(persist, "get_traces_collection", boom)
        w.on_finish(_trace(status=500))
        w.flush()
        assert w.status()["last_error"] == "RuntimeError: mongo down"
        assert w.status()["written"] == 0

    def test_flush_writes_in_batches(self, coll, monkeypatch):
        w = persist.TraceWriter(batch_size=2)
        monkeypatch.setattr(w, "_ensure_thread", lambda: None)
        for i in range(5):
            w.on_finish(_trace(status=500, start=1000 + i))
        assert w.flush() == 5 and len(coll.docs) == 5


class TestIndexesAndHook:
    def test_ensure_indexes_creates_ttl_and_start_indexes(self):
        c = FakeCollection()
        persist.ensure_indexes(c)
        assert ("exp", {"expireAfterSeconds": 0}) in c.indexes
        assert ([("start", -1)], {}) in c.indexes

    def test_enabled_defaults_to_on(self, monkeypatch):
        monkeypatch.delenv("TRACE_PERSIST_ENABLED", raising=False)
        assert persist.enabled() is True

    def test_hook_is_registered_once_across_setup_calls(self):
        from app.observability import setup_observability, trace_store
        setup_observability()
        setup_observability()
        assert sum(1 for f in trace_store.on_finish if f == persist.writer.on_finish) == 1


class TestSavedReads:
    def test_get_saved_strips_internal_fields(self, coll, w):
        t = _trace(status=500)
        w.on_finish(t)
        w.flush()
        doc = persist.get_saved(t["trace_id"])
        assert doc is not None
        assert doc["saved"] is True and doc["reason"] == "error"
        assert not ({"_id", "exp", "is_error"} & doc.keys())
        assert persist.get_saved("missing-id") is None

    def test_list_saved_filters_by_request_id(self, coll, w):
        a = _trace(status=500, start=1000)
        b = _trace(status=500, start=1001)
        a["request_id"], b["request_id"] = "req-a", "req-b"
        w.on_finish(a)
        w.on_finish(b)
        w.flush()
        got = persist.list_saved(request_id="req-a")
        assert [d["start"] for d in got] == [1000]

    def test_admin_saved_paging_uses_start_timestamps(self, monkeypatch, coll, w):
        monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
        for start in (1000, 2000, 3000):
            w.on_finish(_trace(status=500, start=start))
        w.flush()
        a = FastAPI()
        a.include_router(admin.router)
        status, _, page1 = call(a, "GET", "/admin/traces?saved=true&limit=1", headers=AUTH)
        assert status == 200 and [t["start"] for t in page1["items"]] == [3000]
        assert page1["next_before"] == 3000
        _, _, page2 = call(a, "GET", "/admin/traces?saved=true&limit=1&before=3000", headers=AUTH)
        assert [t["start"] for t in page2["items"]] == [2000]
        assert page2["next_before"] == 2000

    def test_in_memory_view_reports_saved_flag_and_persist_status(self, monkeypatch, coll):
        monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
        a = FastAPI()
        a.include_router(admin.router)
        status, _, body = call(a, "GET", "/admin/traces", headers=AUTH)
        assert status == 200 and body["saved"] is False
        assert body["persist"]["enabled"] is True and body["persist"]["ttl_days"] == 14

    def test_overview_includes_saved_trace_status(self, monkeypatch, coll):
        monkeypatch.setenv("ADMIN_TOKEN", "s3cret-token")
        monkeypatch.setattr(admin, "_db_status", lambda: {"ok": True, "latency_ms": 1.0})
        a = FastAPI()
        a.include_router(admin.router)
        status, _, body = call(a, "GET", "/admin/overview", headers=AUTH)
        assert status == 200
        assert body["saved_traces"]["enabled"] is True and "written" in body["saved_traces"]
