#!/usr/bin/env python3

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from xml.etree import ElementTree


EXIT_SUCCESS = 0
EXIT_FAILURE = 1
EXIT_ERROR = 2


def create_parser() -> argparse.ArgumentParser:
    """Create the live-smoke baseline parser."""
    parser = argparse.ArgumentParser(
        description="Record privacy-safe live workflow smoke evidence."
    )
    parser.add_argument("--junit", type=Path, required=True)
    parser.add_argument("--baseline", type=Path, required=True)
    parser.add_argument("--source", choices=("local", "ci"), required=True)
    parser.add_argument("--exit-code", type=int, required=True)
    parser.add_argument("--max-duration-increase-percent", type=float, default=20.0)
    parser.add_argument("--max-failure-rate-increase-percent", type=float, default=10.0)
    parser.add_argument("--trend-history-limit", type=int, default=5)
    return parser


def git_commit(repo_root: Path) -> str:
    """Return the short HEAD commit without command output on failure."""
    try:
        result = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=repo_root,
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout.strip()
    except (FileNotFoundError, subprocess.CalledProcessError):
        return "unknown"


def junit_counts(junit_path: Path) -> dict[str, int | float]:
    """Read aggregate counts and duration only from JUnit XML."""
    if not junit_path.is_file():
        raise ValueError(f"JUnit report not found: {junit_path}")

    root = ElementTree.parse(junit_path).getroot()
    suites = [root] if root.tag == "testsuite" else list(root.findall("testsuite"))

    tests = sum(int(suite.attrib.get("tests", "0")) for suite in suites)
    failures = sum(int(suite.attrib.get("failures", "0")) for suite in suites)
    errors = sum(int(suite.attrib.get("errors", "0")) for suite in suites)
    skipped = sum(int(suite.attrib.get("skipped", "0")) for suite in suites)
    duration_seconds = sum(
        float(suite.attrib.get("time", "0")) for suite in suites
    )

    return {
        "tests": tests,
        "passed": max(0, tests - failures - errors - skipped),
        "failures": failures,
        "errors": errors,
        "skipped": skipped,
        "duration_seconds": round(duration_seconds, 3),
    }


def record_baseline(
    junit_path: Path,
    baseline_path: Path,
    source: str,
    exit_code: int,
    repo_root: Path,
) -> dict[str, int | float | str | bool]:
    """Append one privacy-safe live workflow evidence record."""
    counts = junit_counts(junit_path)
    outcome = "passed" if exit_code == 0 and counts["failures"] == 0 and counts["errors"] == 0 else "failed"
    record: dict[str, int | float | str | bool] = {
        "timestamp_utc": datetime.now(timezone.utc).isoformat(),
        "commit": git_commit(repo_root),
        "source": source,
        "outcome": outcome,
        "smtp_sent": False,
        **counts,
    }

    baseline_path.parent.mkdir(parents=True, exist_ok=True)
    with baseline_path.open("a", encoding="utf-8") as stream:
        stream.write(json.dumps(record, separators=(",", ":")) + "\n")
    return record


def check_baseline_trends(
    baseline_path: Path,
    current_record: dict[str, int | float | str | bool],
    *,
    max_duration_increase_percent: float,
    max_failure_rate_increase_percent: float,
    history_limit: int,
) -> dict[str, int | float | bool]:
    """Compare a live-smoke run with prior records from the same source."""
    if not baseline_path.is_file():
        return {
            "previous_runs": 0,
            "duration_regression": False,
            "failure_rate_regression": False,
        }

    source = str(current_record["source"])
    previous: list[dict[str, int | float | str | bool]] = []
    with baseline_path.open("r", encoding="utf-8") as stream:
        for line in stream:
            if not line.strip():
                continue
            try:
                record = json.loads(line)
            except json.JSONDecodeError:
                continue
            if isinstance(record, dict) and record.get("source") == source:
                previous.append(record)

    previous = previous[-history_limit:]
    if not previous:
        return {
            "previous_runs": 0,
            "duration_regression": False,
            "failure_rate_regression": False,
        }

    passed_durations = [
        float(record["duration_seconds"])
        for record in previous
        if record.get("outcome") == "passed"
        and isinstance(record.get("duration_seconds"), (int, float))
    ]
    baseline_duration = median(passed_durations) if passed_durations else 0.0
    current_duration = float(current_record["duration_seconds"])
    duration_regression = (
        baseline_duration > 0
        and current_duration
        > baseline_duration * (1 + max_duration_increase_percent / 100)
    )

    previous_failed = sum(
        1
        for record in previous
        if record.get("outcome") != "passed"
        or int(record.get("failures", 0))
        or int(record.get("errors", 0))
    )
    previous_failure_rate = previous_failed / len(previous)
    current_failed = (
        current_record["outcome"] != "passed"
        or int(current_record["failures"])
        or int(current_record["errors"])
    )
    current_failure_rate = 1.0 if current_failed else 0.0
    failure_rate_regression = (
        (current_failure_rate - previous_failure_rate) * 100
        > max_failure_rate_increase_percent
    )

    return {
        "previous_runs": len(previous),
        "baseline_duration_seconds": round(baseline_duration, 3),
        "current_duration_seconds": round(current_duration, 3),
        "duration_regression": duration_regression,
        "previous_failure_rate_percent": round(previous_failure_rate * 100, 3),
        "current_failure_rate_percent": round(current_failure_rate * 100, 3),
        "failure_rate_regression": failure_rate_regression,
    }


def main() -> int:
    """Record JUnit evidence and return a process-safe status."""
    parser = create_parser()
    args = parser.parse_args()

    try:
        counts = junit_counts(args.junit)
        current_outcome = (
            "passed"
            if args.exit_code == 0
            and counts["failures"] == 0
            and counts["errors"] == 0
            else "failed"
        )
        current_record: dict[str, int | float | str | bool] = {
            "source": args.source,
            "outcome": current_outcome,
            "smtp_sent": False,
            **counts,
        }
        trends = check_baseline_trends(
            args.baseline,
            current_record,
            max_duration_increase_percent=args.max_duration_increase_percent,
            max_failure_rate_increase_percent=args.max_failure_rate_increase_percent,
            history_limit=args.trend_history_limit,
        )
        record = record_baseline(
            junit_path=args.junit,
            baseline_path=args.baseline,
            source=args.source,
            exit_code=args.exit_code,
            repo_root=Path(__file__).resolve().parent.parent,
        )
        print(
            "Recorded live workflow baseline:",
            json.dumps(record, separators=(",", ":")),
        )
        print(
            "Live workflow trend check:",
            json.dumps(trends, separators=(",", ":")),
        )
        if trends["duration_regression"] or trends["failure_rate_regression"]:
            return EXIT_FAILURE
        return EXIT_SUCCESS
    except (OSError, ValueError, ElementTree.ParseError) as exc:
        print(f"Unable to record live workflow baseline: {exc}", file=sys.stderr)
        return EXIT_FAILURE


if __name__ == "__main__":
    sys.exit(main())
