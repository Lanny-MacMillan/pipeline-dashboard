from pipeline_dashboard import run
from pipeline_dashboard.checks import CheckResult, DataQualityError


def test_failed_check_is_recorded_and_keeps_previous_info(monkeypatch):
    def failing():
        raise DataQualityError([CheckResult("fresh", False, "too old")])

    monkeypatch.setitem(run.PIPELINES, "weather", failing)
    previous = {"last_success": "2026-01-01T00:00:00+00:00", "rows": 10, "covers": "x"}

    entry = run.run_one("weather", previous)

    assert entry["status"] == "failed"
    assert "fresh: too old" in entry["error"]
    assert entry["checks"] == [{"name": "fresh", "passed": False, "detail": "too old"}]
    assert entry["last_success"] == previous["last_success"] and entry["rows"] == 10


def test_unexpected_error_is_recorded(monkeypatch):
    def broken():
        raise ConnectionError("source down")

    monkeypatch.setitem(run.PIPELINES, "taxi", broken)
    entry = run.run_one("taxi", {})
    assert entry["status"] == "failed" and "ConnectionError: source down" in entry["error"]
