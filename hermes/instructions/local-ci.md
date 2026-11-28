# Hermes: Local CI Runner

Owner: Hermes. Reviewed via agent-dna PR gate before activation.

## Purpose

Run the agent-dna quality gate and repository test suite locally against an
exact PR head/base commit pair **before** the GitHub Actions run, so regressions
are caught on the VPS without saturating remote CI.

## Constraints

- 1 GB VPS RAM: sequential execution only, no parallel workers.
- Never merges a PR automatically.
- Uses git worktrees to keep the main clone untouched.
- Reuses `.github/scripts/gate.py` and `tests/test_gate.py` unchanged.
- Emits a machine-readable JSON report (stdout) and a human-readable summary
  (stderr) on every run.

## Invocation

```
python3 .github/scripts/local_ci.py --pr <NUMBER>
python3 .github/scripts/local_ci.py --base <SHA> --head <SHA>
```

Output: JSON on stdout; non-zero exit on new regressions.

## Regression model

1. Run gate + tests on **base** commit → collect baseline failures.
2. Run gate + tests on **head** commit → collect head failures.
3. New regressions = head_failures \ baseline_failures.
4. Exit 0 only when new_regressions is empty.
5. Pre-existing failures are reported but do not block.

## Report schema

```json
{
  "schema": "local-ci/v1",
  "pr": null,
  "base_sha": "…",
  "head_sha": "…",
  "gate": {
    "base": {"exit_code": 0, "findings": []},
    "head": {"exit_code": 0, "findings": []},
    "new_regressions": [],
    "preexisting": []
  },
  "tests": {
    "base": {"exit_code": 0, "output": ""},
    "head": {"exit_code": 0, "output": ""},
    "new_failures": [],
    "preexisting": []
  },
  "verdict": "pass",
  "elapsed_seconds": 0.0
}
```

`verdict`: `"pass"` | `"fail"` | `"error"`.

## Safety

- Worktrees are created under `/tmp/local-ci-<sha>/` and deleted after the run.
- The script never commits, pushes, or merges.
- If a worktree directory already exists it is removed and recreated.
