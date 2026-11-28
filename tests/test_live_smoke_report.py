"""Tests for privacy-safe live workflow baseline records."""

from pathlib import Path
from xml.sax.saxutils import escape

from scripts.record_live_smoke_result import junit_counts, record_baseline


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
