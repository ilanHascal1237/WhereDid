"""Tests for the JSON log formatter."""
import json
import logging

from app.logging_config import JsonFormatter


def _record(**extra):
    record = logging.LogRecord("wheredid", logging.INFO, __file__, 1, "GET %s", ("/health",), None)
    for k, v in extra.items():
        setattr(record, k, v)
    return record


def test_formats_one_json_object_with_extras():
    line = JsonFormatter().format(_record(status=200, duration_ms=1.5, color_message="x"))
    payload = json.loads(line)
    assert payload["level"] == "INFO"
    assert payload["logger"] == "wheredid"
    assert payload["message"] == "GET /health"
    assert payload["status"] == 200
    assert payload["duration_ms"] == 1.5
    assert "color_message" not in payload
    assert "\n" not in line


def test_includes_exception_text():
    try:
        raise ValueError("boom")
    except ValueError:
        import sys
        record = logging.LogRecord("x", logging.ERROR, __file__, 1, "failed", None, sys.exc_info())
    payload = json.loads(JsonFormatter().format(record))
    assert "ValueError: boom" in payload["exc_info"]
