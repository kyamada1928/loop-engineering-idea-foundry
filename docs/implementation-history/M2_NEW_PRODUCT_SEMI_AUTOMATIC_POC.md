# M2 New Product Semi-Automatic PoC

> Historical implementation snapshot. Current M2 closeout status is in `docs/implementation-history/M2_CLOSEOUT.md`: `PLATFORM_BLOCKER = RESOLVED`, `M2 = DONE`, `M3 = NEXT`.

## Objective

Implement a semi-automatic New Product Discovery PoC from theme input through Final 3 selection while keeping idea-foundry limited to Product Intelligence work.

## Pre-Implementation Reconciliation

- Reviewed `docs/WBS.md`, `docs/PROJECT_PLAN.md`, `docs/IMPLEMENTATION_SUMMARY.md`, `docs/implementation-history/`, `agents/`, `schemas/`, `templates/`, `knowledge/`, `tests/`, `scripts/`, and `verify.sh`.
- Found all 8 M1A agent definitions: orchestrator, heretic, cross-domain, human-behavior, device-capability, cliche-detector, productizer, and build-handoff.
- Found Idea, Evaluation, Productized Idea, and Build Request schemas with valid and invalid schema examples.
- Found M1B markdown templates and fixed smoke brief fixture.
- Found `docs/M1B_SMOKE_EVALUATION.md`.
- Found no prior `docs/IMPLEMENTATION_SUMMARY.md` and no prior `docs/implementation-history/` entries.
- Found `runs/**` protected by AGENTS.md and `.agent-kit.yml`, so repository run artifacts could not be generated during this implementation.

## Implementation

- Added `scripts/new_product_poc.py`.
- Added deterministic adapter-based M2 flow:
  - run initialization
  - brief generation
  - 4 ideation-agent invocations
  - structural validation and one retry
  - merge / dedupe / generation ordering
  - First 30 exclusion and Idea Graveyard
  - reusable-parts extraction
  - mutation with lineage
  - Cliche Review with all-reject one-time retry
  - Productizer output
  - category-specific Final 3 selection
  - JSON artifacts and Markdown projections
  - run summary
- Added `tests/test_new_product_poc.py` covering unit, integration, and fake-adapter E2E behavior.
- Added `docs/IMPLEMENTATION_SUMMARY.md`.
- Updated `docs/WBS.md`.

## Files Changed

- `scripts/new_product_poc.py`
- `tests/test_new_product_poc.py`
- `docs/WBS.md`
- `docs/IMPLEMENTATION_SUMMARY.md`
- `docs/implementation-history/M2_NEW_PRODUCT_SEMI_AUTOMATIC_POC.md`

## Design Decisions

- Kept the Agent execution boundary as a small adapter instead of adding a framework.
- Used deterministic fake agents for tests so unit and E2E checks do not depend on network or LLM execution.
- Kept generated Markdown as a projection of JSON payloads.
- Used conservative title-normalized dedupe for V1; semantic/LLM dedupe remains replaceable.
- Did not write to repository `runs/**` because it is protected.

## Tests

- Added tests for run ID generation, input validation, brief leakage boundary, merge/dedupe, generation ordering, First 30 exclusion, reusable-part structure, mutation lineage through E2E output, schema retry, one-agent failure retry, all-reject review retry, Productizer, and Final 3 category selection.

## Verification

- Passed: `PYTHONPYCACHEPREFIX=/private/tmp/idea-foundry-pycache python3 -m py_compile scripts/new_product_poc.py tests/test_new_product_poc.py`
- Passed deterministic smoke execution in `/private/tmp/idea-foundry-m2-runs`:
  - theme: `日常生活の中に小さな偶然を増やすiPhoneプロダクト`
  - initial ideas: 48
  - excluded: 30
  - reusable parts: 8
  - mutated: 18
  - shortlist: 10
  - final 3 categories: Most Original, Most Shareable, Fastest Validation
- Not run: `python3 -m pytest -q`, because system Python has no `pytest` module.
- Not run: `./verify.sh`, because it calls `git ls-files` and Issue 15 forbids all git commands.
- Not run: `git diff --check`, because Issue 15 forbids all git commands.

## Issues Encountered

- Local Python dependency environment is unavailable in this worktree.
- The trusted verifier currently depends on git, which conflicts with this issue's explicit execution restrictions.
- Repository `runs/**` is protected even though M2 asks for a committed run artifact structure.

## Deviations

- Real Codex CLI agent invocation was not executed; the adapter boundary and deterministic fake implementation are present.
- PoC run artifacts were written only to `/private/tmp`, not repository `runs/**`.

## WBS Changes

- Marked M2 implementation rows complete where code and deterministic smoke evidence exist.
- Added an explicit M2 verification note explaining why full DONE cannot be claimed in this isolated run.

## Branch

Not inspected or changed; git commands were prohibited.

## Commit

Not created; commits were prohibited.

## PR

Not created or updated; PR actions were prohibited.
