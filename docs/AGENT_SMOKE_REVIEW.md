# Agent Smoke Review

> Historical Issue 19 smoke-review snapshot. Current milestone status is in `docs/IMPLEMENTATION_SUMMARY.md` and `docs/implementation-history/M2_CLOSEOUT.md`: `PLATFORM_BLOCKER = RESOLVED`, `M2 = DONE`, `M3 = NEXT`. Live-agent smoke remains M3 scope.

## Scope

This document records the M1B/M2 real-agent smoke review status for Issue 19.

## Execution Result

Real Codex Agent smoke execution was not completed in this workspace.

Blocking constraints:

- `runs/**` is protected by AGENTS.md and `.agent-kit.yml`, but the smoke specification requires run artifacts there.
- Network and external agent execution are not available through the repository-local test harness.
- The active Python environment does not have `pytest`, so trusted pytest verification cannot be completed here.

## Ideation Diversity Findings

No valid diversity finding can be claimed because the four real ideation agents were not independently executed.

Required future review:

- Compare Heretic, Cross-domain, Human Behavior, and Device Capability outputs without relying on agent names.
- Confirm the outputs are not superficial rewrites of the same product idea.
- Confirm no First 30 Rule or past-products context leaked into ideation prompts.
- Decide whether any agent definition needs prompt repair.

## Cliche Detector

Not run with real agent output.

Required future checks:

- Validate every evaluation against `schemas/evaluation.schema.json`.
- Confirm each result includes `PASS`, `REVISE`, or `REJECT` plus a concrete reason.
- Confirm generic AI chat, generic HABIT, and thin gamification are rejected.
- Confirm it does not become a new-idea generation agent.

## Productizer

Not run with real `PASS` candidates.

Required future checks:

- Validate output against `schemas/productized-idea.schema.json`.
- Confirm core novelty is preserved.
- Confirm MVP scope, out-of-scope, validation plan, success criteria, kill criteria, technical risks, and demand risks are present.

## Decision

M2 = NOT DONE.

Smallest next repair task: run the six real Codex Agent smoke invocations in an approved environment that can write `runs/**`, validate all JSON artifacts, then rerun trusted verification.
