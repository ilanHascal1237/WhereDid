"""Tests for app.observability: ring buffers, percentile math, metrics,
the tracer, the log handler and the request middleware. No Mongo needed."""
import logging

import pytest
from fastapi import FastAPI, HTTPException

from app.observability import logs as logs_mod
from app.observability import metrics as metrics_mod
from app.observability import tracing
from app.observability.context import current_request_id
from app.observability.metrics import MetricsRegistry, percentile
from app.observability.middleware import ObservabilityMiddleware, registry
from app.observability.ringbuffer import RingBuffer
from tests.obs_helpers import call


# ---------------------------------------------------------------------------
# RingBuffer
# ---------------------------------------------------------------------------

class TestRingBuffer:
    def test_never_exceeds_capacity_and_keeps_newest(self):
        buf = RingBuffer(5)
        for i in range(50):
            buf.append({"i": i})
        assert len(buf) == 5
        assert [it["i"] for it in buf.snapshot()] == [45, 46, 47, 48, 49]
        assert buf.last_seq == 50

    def test_query_newest_first_with_limit_and_predicate(self):
        buf = RingBuffer(100)
        for i in range(20):
            buf.append({"i": i})
        out = buf.query(lambda it: it["i"] % 2 == 0, limit=3)
        assert [it["i"] for it in out] == [18, 16, 14]

    def test_after_returns_oldest_first_for_tailing(self):
        buf = RingBuffer(100)
        for i in range(10):
            buf.append({"i": i})
        out = buf.query(after=7, limit=10)
        assert [it["seq"] for it in out] == [8, 9, 10]

    def test_before_pages_backwards(self):
        buf = RingBuffer(100)
        for i in range(10):
            buf.append({"i": i})
        assert [it["seq"] for it in buf.query(before=5, limit=2)] == [4, 3]

    def test_rejects_non_positive_capacity(self):
        with pytest.raises(ValueError):
            RingBuffer(0)


# ---------------------------------------------------------------------------
# Percentiles + metrics
# ---------------------------------------------------------------------------

class TestPercentile:
    def test_empty_is_none(self):
        assert percentile([], 95) is None

    def test_single_value(self):
        assert percentile([42], 50) == 42
        assert percentile([42], 99) == 42

    def test_linear_interpolation_matches_numpy_default(self):
        values = [1, 2, 3, 4]
        assert percentile(values, 50) == 2.5
        assert percentile(values, 0) == 1
        assert percentile(values, 100) == 4
        # numpy.percentile([1,2,3,4], 95) == 3.85
        assert percentile(values, 95) == pytest.approx(3.85)

    def test_order_does_not_matter(self):
        assert percentile([10, 1, 7, 3, 5], 50) == 5

    def test_one_to_hundred(self):
        values = list(range(1, 101))
        assert percentile(values, 50) == pytest.approx(50.5)
        assert percentile(values, 95) == pytest.approx(95.05)
        assert percentile(values, 99) == pytest.approx(99.01)

    def test_out_of_range_p(self):
        with pytest.raises(ValueError):
            percentile([1, 2], 101)


class TestMetricsRegistry:
    def test_per_route_counts_and_error_rate(self):
        reg = MetricsRegistry()
        now = 1_000_000.0
        for i in range(10):
            reg.record("GET /a", 200, float(i + 1), now=now)
        reg.record("GET /a", 500, 100.0, now=now)
        reg.record("GET /a", 404, 1.0, now=now)
        row = next(r for r in reg.routes("5m", now=now) if r["route"] == "GET /a")
        assert row["requests"] == 12
        assert row["errors"] == 1
        assert row["client_errors"] == 1
        assert row["error_rate"] == round(1 / 12, 4)
        assert row["latency_ms"]["max"] == 100.0

    def test_rolling_window_excludes_old_samples(self):
        reg = MetricsRegistry()
        now = 1_000_000.0
        reg.record("GET /a", 200, 500.0, now=now - 1000)  # outside 5m, inside 1h
        reg.record("GET /a", 200, 10.0, now=now)
        five = reg.routes("5m", now=now)[0]
        hour = reg.routes("1h", now=now)[0]
        assert five["requests"] == 1 and five["latency_ms"]["p95"] == 10.0
        assert hour["requests"] == 2
        assert five["total_requests"] == 2

    def test_samples_per_route_are_bounded(self):
        reg = MetricsRegistry()
        for i in range(metrics_mod.SAMPLES_PER_ROUTE * 3):
            reg.record("GET /a", 200, 1.0, now=1000.0 + i * 0.001)
        assert len(reg._routes["GET /a"].samples) == metrics_mod.SAMPLES_PER_ROUTE
        assert reg._routes["GET /a"].count == metrics_mod.SAMPLES_PER_ROUTE * 3

    def test_route_count_is_bounded(self, monkeypatch):
        monkeypatch.setattr(metrics_mod, "MAX_ROUTES", 3)
        reg = MetricsRegistry()
        for i in range(10):
            reg.record(f"GET /r{i}", 200, 1.0)
        assert len(reg._routes) == 4  # 3 real + overflow bucket
        assert metrics_mod.OVERFLOW_ROUTE in reg._routes

    def test_timeseries_buckets_and_fills_gaps(self):
        reg = MetricsRegistry()
        now = 60 * 1000.0
        reg.record("GET /a", 200, 10.0, now=now - 120)
        reg.record("GET /a", 500, 30.0, now=now)
        reg.record("GET /a", 200, 20.0, now=now)
        series = reg.timeseries(minutes=5, now=now)
        assert len(series) == 5
        assert series[-1]["requests"] == 2 and series[-1]["errors"] == 1 and series[-1]["avg_ms"] == 25.0
        assert series[-2]["requests"] == 0 and series[-2]["avg_ms"] is None
        assert series[-3]["requests"] == 1

    def test_timeseries_bounded_to_24h(self):
        reg = MetricsRegistry()
        for m in range(metrics_mod.TIMESERIES_MINUTES + 100):
            reg.record("GET /a", 200, 1.0, now=m * 60.0)
        assert len(reg._series) == metrics_mod.TIMESERIES_MINUTES


# ---------------------------------------------------------------------------
# Tracer
# ---------------------------------------------------------------------------

class TestTracer:
    def test_span_is_noop_without_trace(self):
        before = len(tracing.store.buffer)
        with tracing.span("x") as s:
            s.set(a=1)
        assert len(tracing.store.buffer) == before

    def test_nested_spans_have_parent_links(self):
        trace, tokens = tracing.start_trace("GET /t")
        with tracing.span("outer"):
            with tracing.span("inner", k="v"):
                pass
        data = tracing.finish_trace(trace, tokens, status=200, record=False)
        by_name = {s["name"]: s for s in data["spans"]}
        assert by_name["outer"]["parent_id"] == by_name["GET /t"]["span_id"]
        assert by_name["inner"]["parent_id"] == by_name["outer"]["span_id"]
        assert by_name["inner"]["attrs"] == {"k": "v"}
        assert tracing.current_trace() is None

    def test_span_records_error_and_reraises(self):
        trace, tokens = tracing.start_trace("job")
        with pytest.raises(RuntimeError):
            with tracing.span("boom"):
                raise RuntimeError("bad")
        data = tracing.finish_trace(trace, tokens, record=False)
        assert data["error_spans"] == 1
        assert "RuntimeError: bad" in next(s for s in data["spans"] if s["name"] == "boom")["error"]

    def test_spans_per_trace_are_capped(self):
        trace, tokens = tracing.start_trace("big")
        for _ in range(tracing.MAX_SPANS_PER_TRACE + 25):
            with tracing.span("s"):
                pass
        data = tracing.finish_trace(trace, tokens, record=False)
        assert data["span_count"] == tracing.MAX_SPANS_PER_TRACE
        assert data["dropped_spans"] == 26  # root takes one slot

    def test_traced_decorator_starts_job_trace_and_pins_it(self):
        @tracing.traced("test.job")
        def job():
            with tracing.span("step"):
                return 7

        assert job() == 7
        pinned = tracing.store.jobs["test.job"]
        assert pinned["kind"] == "job"
        assert [s["name"] for s in pinned["spans"]] == ["test.job", "step"]

    def test_trace_store_is_bounded(self):
        store = tracing.TraceStore(capacity=3)
        for i in range(10):
            store.add({"trace_id": str(i), "name": "n", "kind": "request", "duration_ms": 1,
                       "status": 200, "error": None, "error_spans": 0, "spans": []})
        assert len(store.buffer) == 3
        assert store.get("0") is None and store.get("9") is not None
        assert all("spans" not in t for t in store.list())

    def test_mongo_listener_creates_child_spans(self):
        class Evt:
            command_name = "find"
            command = {"find": "players"}
            database_name = "wheredid"
            request_id = 99
            duration_micros = 1500

        listener = tracing.MongoSpanListener()
        trace, tokens = tracing.start_trace("GET /m")
        listener.started(Evt())
        listener.succeeded(Evt())
        data = tracing.finish_trace(trace, tokens, record=False)
        mongo = next(s for s in data["spans"] if s["name"] == "mongo.find")
        assert mongo["attrs"]["db.collection"] == "players"
        assert mongo["duration_ms"] == pytest.approx(1.5, abs=0.01)


# ---------------------------------------------------------------------------
# Log handler
# ---------------------------------------------------------------------------

class TestLogHandler:
    def _logger(self, store):
        lg = logging.getLogger("test.obs.handler")
        lg.handlers = [logs_mod.RingBufferHandler(store)]
        lg.propagate = False
        lg.setLevel(logging.INFO)
        return lg

    def test_buffers_are_bounded_and_problems_survive(self):
        store = logs_mod.LogStore(capacity=10, problem_capacity=3)
        lg = self._logger(store)
        lg.error("first error")
        for i in range(50):
            lg.info("noise %d", i)
        assert len(store.recent) == 10
        assert all(e["level"] == "INFO" for e in store.recent.snapshot())
        res = store.query(level="ERROR")
        assert res["buffer"] == "problems"
        assert [e["msg"] for e in res["items"]] == ["first error"]

    def test_traceback_captured_and_truncated(self):
        store = logs_mod.LogStore()
        lg = self._logger(store)
        try:
            raise ValueError("x" * 10_000)
        except ValueError:
            lg.exception("it broke")
        entry = store.query(level="ERROR")["items"][0]
        assert "ValueError" in entry["exc"]
        assert len(entry["exc"]) <= logs_mod.MAX_TRACEBACK_LEN + 10

    def test_message_truncated(self):
        store = logs_mod.LogStore()
        self._logger(store).info("y" * 5000)
        assert len(store.recent.snapshot()[0]["msg"]) == logs_mod.MAX_MESSAGE_LEN

    def test_filters_search_and_request_id(self):
        store = logs_mod.LogStore()
        lg = self._logger(store)
        lg.info("hello world", extra={"request_id": "r1"})
        lg.info("goodbye", extra={"request_id": "r2"})
        assert [e["msg"] for e in store.query(q="WORLD")["items"]] == ["hello world"]
        assert [e["msg"] for e in store.query(request_id="r2")["items"]] == ["goodbye"]

    def test_json_formatter_outputs_one_json_object(self):
        import json
        rec = logging.LogRecord("x", logging.INFO, __file__, 1, "hi %s", ("there",), None)
        rec.status = 200
        out = json.loads(logs_mod.JsonFormatter().format(rec))
        assert out["msg"] == "hi there" and out["status"] == 200 and out["level"] == "INFO"


# ---------------------------------------------------------------------------
# Middleware
# ---------------------------------------------------------------------------

def _app():
    app = FastAPI()
    seen = {}

    @app.get("/items/{item_id}")
    def item(item_id: str):
        seen["rid"] = current_request_id()
        with tracing.span("work"):
            pass
        return {"id": item_id}

    @app.get("/fail")
    def fail():
        raise HTTPException(status_code=503, detail="nope")

    @app.get("/admin/thing")
    def admin_thing():
        return {}

    app.add_middleware(ObservabilityMiddleware)
    return app, seen


class TestMiddleware:
    def setup_method(self):
        registry.reset()

    def test_honours_incoming_request_id_and_records_route_template(self):
        app, seen = _app()
        status, headers, body = call(app, "GET", "/items/42", headers={"X-Request-ID": "abc-123"})
        assert status == 200 and body == {"id": "42"}
        assert headers["x-request-id"] == "abc-123"
        assert seen["rid"] == "abc-123"
        routes = {r["route"]: r for r in registry.routes("5m")}
        assert "GET /items/{item_id}" in routes
        trace = tracing.store.list(request_id="abc-123")[0]
        assert trace["name"] == "GET /items/{item_id}"
        detail = tracing.store.get(trace["trace_id"])
        assert [s["name"] for s in detail["spans"]] == ["GET /items/{item_id}", "work"]

    def test_generates_request_id_for_missing_or_bogus_header(self):
        app, _ = _app()
        _, headers, _ = call(app, "GET", "/items/1", headers={"X-Request-ID": "bad id with spaces!"})
        assert headers["x-request-id"] != "bad id with spaces!"
        assert len(headers["x-request-id"]) == 32

    def test_records_errors(self):
        app, _ = _app()
        status, _, _ = call(app, "GET", "/fail")
        assert status == 503
        row = next(r for r in registry.routes("5m") if r["route"] == "GET /fail")
        assert row["errors"] == 1 and row["error_rate"] == 1.0

    def test_admin_requests_are_not_tracked(self):
        app, _ = _app()
        call(app, "GET", "/admin/thing")
        assert not any(r["path"].startswith("/admin") for r in registry.routes("5m"))
