# M1B/M2 Closeout

> Historical snapshot. Superseded by `docs/implementation-history/M2_CLOSEOUT.md` and the 2026-08-02 Issue #28 trusted production evidence reconciliation: `PLATFORM_BLOCKER = RESOLVED`, `M2 = DONE`, `M3 = NEXT`.

## Objective

Close out M1B/M2 by reconciling implementation status, real-agent smoke requirements, adapter boundaries, verification status, and WBS documentation.

## State Reconciliation

- M1A schemas and New Product agent definitions exist.
- M1B templates and the fixed smoke fixture exist.
- M2 deterministic semi-automatic PoC exists in `scripts/new_product_poc.py`.
- Real Codex Agent smoke artifacts do not exist in `runs/**`.
- `runs/**` is protected in this managed worktree, so this change does not create run artifacts.

## Real Agent Execution Method

Implemented boundary: `CodexCliAgentAdapter`.

The adapter shells through an injected Codex command tuple, sends only an agent name, allowed brief context, schema reference, and output requirements, and parses stdout as a JSON array. It does not call koki-agent-kit internals, worktree management, write approval, Quality Gate, or product repository implementation pipelines.

Actual real Codex execution was not run in this workspace.

## Agent Results

Not available. Heretic, Cross-domain, Human Behavior, Device Capability, Cliche Detector, and Productizer still require real smoke execution.

## Diversity Findings

No diversity finding is claimed. The required comparison cannot be performed without real ideation outputs.

## Schema Results

Deterministic fake-agent E2E has structural checks and test coverage. Real-agent Idea, Evaluation, and Productized Idea schema validation is still NOT DONE.

## Productizer Result

Deterministic Productizer path exists. Real Productizer smoke with real `PASS` candidates is NOT DONE.

## Fixes Made

- Added `CodexCliAgentAdapter` to provide a real Codex CLI execution path separate from `FakeAgentAdapter`.
- Updated `verify.sh` to avoid invoking git so the trusted verifier is compatible with no-git managed execution.
- Added tests documenting the verifier no-git constraint and CLI adapter boundary.
- Updated WBS and implementation summary status.
- Added `docs/AGENT_SMOKE_REVIEW.md`.

## Verification

- Passed direct Python check: `verify.sh` no longer contains a git shell-out.
- Passed direct Python check: `CodexCliAgentAdapter` uses the configured command, isolated working directory, limited prompt context, and parses JSON array output with a stub runner.
- Not run: `python -m pytest -q`; system Python has no `pytest` module.
- Not claimed: `./verify.sh`; dev dependencies are unavailable in this workspace.
- Not run: `git diff --check`; the issue explicitly forbids all git commands.

## WBS Changes

- M1B remains PARTIAL because real-agent smoke execution is incomplete.
- M2 is marked PARTIAL, not DONE: deterministic PoC and CLI adapter boundary are present, but real-agent smoke and full trusted verification are incomplete.
- Recommended sequence now starts with real M1B/M2 smoke closeout before M3.

## Branch

Not inspected or changed; git commands were prohibited.

## Commit

Not created; commits were prohibited.

## PR

Not created or updated; PR actions were prohibited.

## Decision

M2 = NOT DONE.

Missing condition: real Agent smoke artifacts and trusted verification are incomplete.

Blocking reason: protected `runs/**` prevents required artifact creation in this workspace, and the active Python environment lacks dev dependencies.

Smallest next repair task: execute the six real Codex Agent smoke tests in an approved environment that can write `runs/**`, validate artifacts against schemas, then run `./verify.sh`, `python -m pytest -q`, and whitespace validation.
