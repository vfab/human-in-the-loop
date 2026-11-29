"""Tests for privacy-safe live workflow baseline records."""

from pathlib import Path
from xml.sax.saxutils import escape

from scripts.record_live_smoke_result import (
    check_baseline_trends,
    junit_counts,
    record_baseline,
)


def test_live_smoke_report_appends_privacy_safe_junit_evidence(
    tmp_path: Path,
) -> None:
    junit_path = tmp_path / "live.xml"
    baseline_path = tmp_path / "baseline.jsonl"
    secret = "do-not-record-this-secret"
    junit_path.write_text(
        "<testsuites tests=\"3\" failures=\"1\" errors=\"0\" skipped=\"1\" time=\"12.5\">"
        "<testsuite name=\"live\" tests=\"3\" failures=\"1\" errors=\"0\" skipped=\"1\" time=\"12.5\">"
        f"<testcase name=\"{escape(secret)}\" time=\"12.5\"/>"
        "</testsuite></testsuites>",
        encoding="utf-8",
    )

    record = record_baseline(
        junit_path=junit_path,
        baseline_path=baseline_path,
        source="local",
        exit_code=1,
        repo_root=tmp_path,
    )

    assert record["tests"] == 3
    assert record["passed"] == 1
    assert record["failures"] == 1
    assert record["skipped"] == 1
    assert record["duration_seconds"] == 12.5
    assert record["outcome"] == "failed"
    assert record["smtp_sent"] is False

    line = baseline_path.read_text(encoding="utf-8")
    assert secret not in line
    assert "failure" not in line or "failures" in line
    assert junit_counts(junit_path)["tests"] == 3


def test_live_smoke_trend_check_detects_duration_and_failure_regression(
    tmp_path: Path,
) -> None:
    baseline_path = tmp_path / "baseline.jsonl"
    records = [
        {
            "timestamp_utc": "2026-11-28T00:00:00+00:00",
            "source": "local",
            "outcome": "passed",
            "duration_seconds": 100,
            "failures": 0,
            "errors": 0,
        },
        {
            "timestamp_utc": "2026-11-28T01:00:00+00:00",
            "source": "ci",
            "outcome": "passed",
            "duration_seconds": 10,
            "failures": 0,
            "errors": 0,
        },
    ]
    baseline_path.write_text(
        "".join(
            '{"timestamp_utc":"' + record["timestamp_utc"] + '","source":"' +
            record["source"] + '","outcome":"' + record["outcome"] +
            '","duration_seconds":' + str(record["duration_seconds"]) +
            ',"failures":' + str(record["failures"]) +
            ',"errors":' + str(record["errors"]) + "}\n"
            for record in records
        ),
        encoding="utf-8",
    )

    result = check_baseline_trends(
        baseline_path,
        {
            "source": "local",
            "outcome": "failed",
            "duration_seconds": 125,
            "failures": 1,
            "errors": 0,
        },
        max_duration_increase_percent=20,
        max_failure_rate_increase_percent=10,
        history_limit=5,
    )

    assert result["duration_regression"] is True
    assert result["failure_rate_regression"] is True
    assert result["previous_runs"] == 1


def test_live_smoke_trend_check_has_no_previous_source_history(
    tmp_path: Path,
) -> None:
    baseline_path = tmp_path / "baseline.jsonl"
    baseline_path.write_text(
        '{"source":"ci","outcome":"passed","duration_seconds":10,"failures":0,"errors":0}\n',
        encoding="utf-8",
    )

    result = check_baseline_trends(
        baseline_path,
        {
            "source": "local",
            "outcome": "passed",
            "duration_seconds": 12,
            "failures": 0,
            "errors": 0,
        },
        max_duration_increase_percent=20,
        max_failure_rate_increase_percent=10,
        history_limit=5,
    )

    assert result["previous_runs"] == 0
    assert result["duration_regression"] is False
    assert result["failure_rate_regression"] is False


def test_live_smoke_workflow_has_weekly_schedule_and_persistent_trends() -> None:
    repo_root = Path(__file__).resolve().parent.parent
    workflow = (
        repo_root / ".github" / "workflows" / "live-workflow-smoke.yml"
    ).read_text(encoding="utf-8")

    assert 'workflow_dispatch:' in workflow
    assert 'cron: "0 6 * * 0"' in workflow
    assert 'live-workflow-ci-cache.jsonl' in workflow
    assert 'actions/cache@v4' in workflow
    assert ': > test-artifacts/live-workflow-ci-cache.jsonl' in workflow
    assert 'cp test-artifacts/live-workflow-baseline.jsonl' not in workflow
    assert 'SMTP_' not in workflow
