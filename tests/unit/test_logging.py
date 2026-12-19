import json
import logging
import sys

from app.core.logging import JsonFormatter, configure_logging, request_id_var


def _record(msg: str = "event", **extra: object) -> logging.LogRecord:
    rec = logging.makeLogRecord({"name": "app.test", "levelname": "INFO", "msg": msg})
    rec.__dict__.update(extra)
    return rec


def test_formatter_emits_json_with_standard_fields() -> None:
    request_id_var.set("abc")
    out = json.loads(JsonFormatter().format(_record("resume.indexed")))
    assert out["msg"] == "resume.indexed"
    assert out["level"] == "INFO"
    assert out["logger"] == "app.test"
    assert out["request_id"] == "abc"
    assert out["ts"].endswith("+00:00")


def test_formatter_includes_extra_fields() -> None:
    out = json.loads(JsonFormatter().format(_record(resume_id="r1", latency_ms=12.5)))
    assert out["resume_id"] == "r1"
    assert out["latency_ms"] == 12.5


def test_formatter_drops_uvicorn_color_message() -> None:
    out = json.loads(JsonFormatter().format(_record(color_message="\x1b[36mx\x1b[0m")))
    assert "color_message" not in out


def test_formatter_includes_exception_text() -> None:
    try:
        raise ValueError("boom")
    except ValueError:
        rec = _record()
        rec.exc_info = sys.exc_info()
    out = json.loads(JsonFormatter().format(rec))
    assert "ValueError: boom" in out["exc"]


def test_formatter_handles_non_json_values() -> None:
    out = json.loads(JsonFormatter().format(_record(obj=object())))
    assert out["obj"].startswith("<object object")


def test_configure_logging_installs_single_json_handler() -> None:
    root = logging.getLogger()
    saved = root.handlers[:], root.level
    try:
        configure_logging("debug")
        assert len(root.handlers) == 1
        assert isinstance(root.handlers[0].formatter, JsonFormatter)
        assert root.level == logging.DEBUG
        assert logging.getLogger("uvicorn.access").disabled
        assert logging.getLogger("uvicorn.error").handlers == []
        assert logging.getLogger("uvicorn.error").propagate
    finally:
        root.handlers[:], level = saved
        root.setLevel(level)
