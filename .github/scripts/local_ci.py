#!/usr/bin/env python3
"""Local CI runner for agent-dna PRs.

Replicates the GitHub Actions gate job locally:
  1. Checks out base and head SHAs into isolated git worktrees.
  2. Runs gate.py (taken from the base commit, matching the CI behaviour).
  3. Runs `python3 -m unittest discover -s tests`.
  4. Diffs base vs head failures to surface only new regressions.
  5. Emits a machine-readable JSON report on stdout.
  6. Exits non-zero only when new regressions are found.

Constraints:
  - stdlib only.
  - Sequential execution (1 GB VPS RAM).
  - Never merges, never pushes.

Usage:
  python3 .github/scripts/local_ci.py --pr <NUMBER>
  python3 .github/scripts/local_ci.py --base <BASE_SHA> --head <HEAD_SHA>
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
GATE_SCRIPT = ".github/scripts/gate.py"
TEST_DIR = "tests"


# ---------------------------------------------------------------------------
# Git helpers
# ---------------------------------------------------------------------------

def git(*args: str, cwd: Path | None = None, check: bool = True) -> subprocess.CompletedProcess:
    return subprocess.run(
        ["git", *args],
        cwd=cwd or REPO_ROOT,
        capture_output=True,
        text=True,
        check=check,
    )


def resolve_sha(ref: str) -> str:
    """Expand a ref to a full 40-char SHA."""
    return git("rev-parse", ref).stdout.strip()


def pr_shas(pr_number: int) -> tuple[str, str]:
    """Return (base_sha, head_sha) by reading the FETCH_HEAD after fetching the PR."""
    git("fetch", "origin", f"pull/{pr_number}/head:refs/remotes/origin/pr/{pr_number}")
    head = resolve_sha(f"refs/remotes/origin/pr/{pr_number}")
    # Merge-base of origin/dev and the PR head is the base for regression comparison.
    base = git("merge-base", "origin/dev", head).stdout.strip()
    return base, head


def gate_script_for_base(base_sha: str, worktree: Path) -> Path:
    """Return path to gate.py from the base commit (mirrors CI behaviour)."""
    result = git("cat-file", "-e", f"{base_sha}:{GATE_SCRIPT}", check=False)
    dest = worktree / "_gate_from_base.py"
    if result.returncode == 0:
        content = git("show", f"{base_sha}:{GATE_SCRIPT}").stdout
        dest.write_text(content, encoding="utf-8")
    else:
        # Bootstrap: first PR, use the file from the working tree.
        src = REPO_ROOT / GATE_SCRIPT
        shutil.copy(src, dest)
    return dest


# ---------------------------------------------------------------------------
# Worktree management
# ---------------------------------------------------------------------------

def make_worktree(sha: str, base_dir: Path) -> Path:
    """Create an isolated worktree for *sha* under *base_dir*."""
    path = base_dir / sha[:12]
    if path.exists():
        git("worktree", "remove", "--force", str(path), check=False)
        shutil.rmtree(path, ignore_errors=True)
    git("worktree", "add", "--detach", str(path), sha)
    return path


def remove_worktree(path: Path) -> None:
    git("worktree", "remove", "--force", str(path), check=False)
    shutil.rmtree(path, ignore_errors=True)
    git("worktree", "prune", check=False)


# ---------------------------------------------------------------------------
# Running checks
# ---------------------------------------------------------------------------

def run_gate(gate_path: Path, worktree: Path, base_sha: str, head_sha: str) -> dict[str, Any]:
    """Run gate.py with the same env vars the CI workflow sets."""
    env = os.environ.copy()
    env["BASE_SHA"] = base_sha
    env["HEAD_SHA"] = head_sha
    result = subprocess.run(
        [sys.executable, str(gate_path)],
        cwd=str(worktree),
        capture_output=True,
        text=True,
        env=env,
    )
    findings = [
        line.lstrip("\u274c ").strip()
        for line in result.stdout.splitlines()
        if line.startswith("\u274c")
    ]
    return {
        "exit_code": result.returncode,
        "findings": findings,
        "stdout": result.stdout,
        "stderr": result.stderr,
    }


def run_tests(worktree: Path) -> dict[str, Any]:
    """Run unittest discover and parse failures."""
    result = subprocess.run(
        [sys.executable, "-m", "unittest", "discover", "-s", TEST_DIR, "-v"],
        cwd=str(worktree),
        capture_output=True,
        text=True,
    )
    combined = result.stdout + result.stderr
    # Parse lines like "FAIL: test_foo (tests.test_gate.TestBar)"
    failures = re.findall(r"(?:FAIL|ERROR): (\S+)", combined)
    return {
        "exit_code": result.returncode,
        "failures": failures,
        "output": combined,
    }


# ---------------------------------------------------------------------------
# Regression detection
# ---------------------------------------------------------------------------

def new_items(base_set: list[str], head_set: list[str]) -> list[str]:
    """Return items in head that were not in base (order-preserving)."""
    base_norm = set(s.strip() for s in base_set)
    return [s for s in head_set if s.strip() not in base_norm]


# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------

def main() -> int:
    parser = argparse.ArgumentParser(description="Local CI runner for agent-dna")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--pr", type=int, metavar="NUMBER", help="PR number to test")
    group.add_argument("--base", metavar="SHA", help="Base commit SHA")
    parser.add_argument("--head", metavar="SHA", help="Head commit SHA (required with --base)")
    args = parser.parse_args()

    if args.base and not args.head:
        parser.error("--head is required when --base is specified")

    start = time.monotonic()

    # --- Resolve SHAs ---
    if args.pr:
        print(f"[local-ci] fetching PR #{args.pr}…", file=sys.stderr)
        base_sha, head_sha = pr_shas(args.pr)
    else:
        base_sha = resolve_sha(args.base)
        head_sha = resolve_sha(args.head)

    print(f"[local-ci] base={base_sha[:12]} head={head_sha[:12]}", file=sys.stderr)

    report: dict[str, Any] = {
        "schema": "local-ci/v1",
        "pr": args.pr,
        "base_sha": base_sha,
        "head_sha": head_sha,
        "gate": {},
        "tests": {},
        "verdict": "error",
        "elapsed_seconds": 0.0,
    }

    tmp = Path(tempfile.mkdtemp(prefix="local-ci-"))
    base_wt = head_wt = None

    try:
        # --- Worktrees ---
        print("[local-ci] creating worktrees…", file=sys.stderr)
        base_wt = make_worktree(base_sha, tmp)
        head_wt = make_worktree(head_sha, tmp)

        # gate.py is always taken from the base commit (CI parity)
        gate_path = gate_script_for_base(base_sha, tmp)

        # --- Gate on base ---
        print("[local-ci] running gate on base…", file=sys.stderr)
        gate_base = run_gate(gate_path, base_wt, base_sha, base_sha)

        # --- Gate on head ---
        print("[local-ci] running gate on head…", file=sys.stderr)
        gate_head = run_gate(gate_path, head_wt, base_sha, head_sha)

        gate_new = new_items(gate_base["findings"], gate_head["findings"])
        gate_preexisting = [f for f in gate_head["findings"] if f not in gate_new]

        report["gate"] = {
            "base": {"exit_code": gate_base["exit_code"], "findings": gate_base["findings"]},
            "head": {"exit_code": gate_head["exit_code"], "findings": gate_head["findings"]},
            "new_regressions": gate_new,
            "preexisting": gate_preexisting,
        }

        # --- Tests on base ---
        print("[local-ci] running tests on base…", file=sys.stderr)
        tests_base = run_tests(base_wt)

        # --- Tests on head ---
        print("[local-ci] running tests on head…", file=sys.stderr)
        tests_head = run_tests(head_wt)

        tests_new = new_items(tests_base["failures"], tests_head["failures"])
        tests_preexisting = [f for f in tests_head["failures"] if f not in tests_new]

        report["tests"] = {
            "base": {"exit_code": tests_base["exit_code"], "failures": tests_base["failures"]},
            "head": {"exit_code": tests_head["exit_code"], "failures": tests_head["failures"]},
            "new_failures": tests_new,
            "preexisting": tests_preexisting,
        }

        # --- Verdict ---
        if gate_new or tests_new:
            report["verdict"] = "fail"
        else:
            report["verdict"] = "pass"

    except Exception as exc:  # noqa: BLE001
        report["verdict"] = "error"
        report["error"] = str(exc)
        print(f"[local-ci] ERROR: {exc}", file=sys.stderr)

    finally:
        for wt in (base_wt, head_wt):
            if wt:
                try:
                    remove_worktree(wt)
                except Exception:  # noqa: BLE001
                    pass
        shutil.rmtree(tmp, ignore_errors=True)

    report["elapsed_seconds"] = round(time.monotonic() - start, 2)

    # --- Output ---
    print(json.dumps(report, indent=2))

    # Human-readable summary on stderr
    v = report["verdict"]
    gn = len(report.get("gate", {}).get("new_regressions", []))
    tn = len(report.get("tests", {}).get("new_failures", []))
    print(
        f"[local-ci] verdict={v} gate_new={gn} test_new={tn} "
        f"elapsed={report['elapsed_seconds']}s",
        file=sys.stderr,
    )

    return 0 if report["verdict"] == "pass" else 1


if __name__ == "__main__":
    sys.exit(main())
