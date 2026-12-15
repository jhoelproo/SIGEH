"""Measure lines and branch exits introduced by a pull request."""

import json
import re
import subprocess
import sys
from pathlib import Path

CRITICAL = (
    "billing",
    "receipt",
    "update",
    "sigeh_update",
    "station",
    "database",
    "release",
    "service_area",
)


def changed_lines(diff: str) -> set[int]:
    lines: set[int] = set()
    for start, count in re.findall(
        r"^@@ -[\d,]+ \+(\d+)(?:,(\d+))? @@", diff, re.MULTILINE
    ):
        lines.update(range(int(start), int(start) + int(count or 1)))
    return lines


def calculate(data: dict, lines: set[int]) -> tuple[int, int, int, int]:
    hit = len(lines.intersection(data["executed_lines"]))
    missing = len(lines.intersection(data["missing_lines"]))
    covered = sum(src in lines for src, _ in data["executed_branches"])
    missed = sum(src in lines for src, _ in data["missing_branches"])
    return hit, hit + missing, covered, covered + missed


def passes(counts: tuple[int, int, int, int], critical: bool = False) -> bool:
    hit, total, taken, branches = counts
    return (
        100 * hit >= (95 if critical else 90) * total
        and 100 * taken >= (90 if critical else 85) * branches
    )


def git_diff(base: str, *args: str) -> str:
    return subprocess.check_output(
        ["git", "-c", "core.quotepath=false", "diff", base, *args], encoding="utf-8"
    )


def check(base: str, report: dict) -> bool:
    files = {Path(k).as_posix(): v for k, v in report["files"].items()}
    ok = True
    for name in git_diff(
        base, "--name-only", "--diff-filter=ACMR", "--", "*.py"
    ).splitlines():
        if name.startswith(("tests/", "qa/")):
            continue
        lines = changed_lines(git_diff(base, "-U0", "--", name))
        if not lines:
            continue
        if name not in files:
            print(f"FAIL {name} sin medición")
            ok = False
            continue
        counts = calculate(files[name], lines)
        passed = passes(counts, Path(name).stem.startswith(CRITICAL))
        print(
            "PASS" if passed else "FAIL",
            name,
            f"líneas {counts[0]}/{counts[1]}, ramas {counts[2]}/{counts[3]}",
        )
        ok &= passed
    return ok


if __name__ == "__main__":
    sys.exit(
        not check(
            sys.argv[1], json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
        )
    )
