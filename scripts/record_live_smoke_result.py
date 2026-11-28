#!/usr/bin/env python3

import argparse
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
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


def main() -> int:
    """Record JUnit evidence and return a process-safe status."""
    parser = create_parser()
    args = parser.parse_args()

    try:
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
        return EXIT_SUCCESS
    except (OSError, ValueError, ElementTree.ParseError) as exc:
        print(f"Unable to record live workflow baseline: {exc}", file=sys.stderr)
        return EXIT_FAILURE


if __name__ == "__main__":
    sys.exit(main())
