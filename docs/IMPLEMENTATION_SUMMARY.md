# Implementation Summary

Current-state snapshot. Status details belong in `docs/WBS.md`. Historical JSON / evaluation / trial artifacts are immutable evidence and are not restated here as current work.

## What idea-foundry can do today

- Run deterministic New Product Discovery (`scripts/new_product_poc.py`, FakeAgentAdapter in tests; live Codex adapters in M3 runners).
- Run deterministic Existing Product Evolution (`scripts/existing_product_evolution.py`).
- Validate and adapt New Product / Existing Product packages into Common Handoff (`scripts/common_handoff.py`).
- Render GitHub Issue drafts from Common Handoff without mutating GitHub (`scripts/github_issue_adapter.py` CLI is always dry-run).
- Create a live GitHub Issue only through an injected mutation function, not through the CLI.
- Promote a human-selected New Product candidate into a `new-project` Common Handoff and bootstrap trial (`scripts/m7_candidate_promotion.py`).
- Emit a deterministic bootstrap dry-run (`scripts/project_bootstrapper.py`).
- Execute operator-only live repository bootstrap (`scripts/run_live_project_bootstrap.py`) after explicit human repository approval.
- Repair an already-created three-file scaffold to the Fleet-ready contract (`scripts/run_fleet_ready_repair.py`).
- Validate and log M8 product decisions through a transport-independent model (`scripts/product_decisions.py`), render/normalize Telegram decision prompts (`scripts/telegram_product_decisions.py`), and perform one minimal live Telegram product-decision trial through `scripts/m8_telegram_live_trial.py`.
- Ingest completed implementation and product-decision outcomes into portfolio feedback (`scripts/portfolio_feedback.py`) and derive read-only learning contexts for future discovery/evolution.
- Coordinate a resumable Production V1 controlled-operation run (`scripts/production_v1_runner.py`) with explicit gates, read-only external observations, human touchpoint measurement, historical replay, and terminal M9 feedback ingestion.

idea-foundry does not write application code into target product repositories. Implementation write authority belongs to `koki-agent-kit`.

## Demonstrated E2E

| Track | Evidence | Result |
|---|---|---|
| New Product Discovery evaluation | `m3-final-2026-08-13-001` | M3 FINAL = GO |
| Existing Product Evolution PoC | BookShelf managed trial + M4-5 human review of `EVO-001` | M4 FINAL = GO |
| Existing-product handoff | BookShelf Issue #25, koki-agent-kit lifecycle, merged PR #26, observed `agent:done` | M5 DONE |
| New-product bootstrap + implementation | `kyamada1928/return-deadline-theater`, Fleet `ACTIVE`, Issue #2 with human `agent:ready`, Telegram approval, merged PR #3 (`cb57630`), observed `agent:done` | M7 DONE / FINAL GO |

M7 closeout artifact: `docs/m7-final-closeout-return-deadline-theater.json`. Do not rewrite historical M3 / M4 / M5 / M7-3a / M7-3a3 / bootstrap / repair artifacts.

## What remains external

Owned by `koki-agent-kit`, not by idea-foundry:

- Fleet Registry, discovery, onboarding, `ACTIVE` / `BLOCKED`
- Issue lifecycle labels
- Codex execution, sandbox, verification, Quality Gate
- Telegram write approval and Telegram-assisted merge
- PR lifecycle, recovery, cleanup

M6 = EXTERNAL DEPENDENCY DONE. idea-foundry, BookShelf, and return-deadline-theater were observed Fleet `ACTIVE`; MapAlbum was observed Fleet `BLOCKED`.

## What requires humans

- New Product candidate selection and, when historical evidence is insufficient, product definition
- Existing Product improvement selection
- New repository creation approval
- GitHub Issue confirmation and first `agent:ready`
- koki-agent-kit Telegram write approval
- PR review / merge

## Milestone status

| Milestone | Status | Note |
|---|---|---|
| M0 | DONE | Repository foundation present. GitHub branch protection is an infrastructure caveat, not an open M0 task. |
| M1A | DONE | Schemas and New Product Agent definitions present. Live Agent evaluation moved to M3. |
| M1B | DONE | Contracts, templates, fixtures, static review, adapter-level smoke. |
| M2 | DONE | Deterministic New Product pipeline. Original live-quality criteria were moved to M3 and later satisfied by M3 FINAL GO. |
| M3 | DONE / GO | Three-theme live evaluation `m3-final-2026-08-13-001`. |
| M4 | DONE / FINAL GO | Existing Product Evolution PoC complete; selected `EVO-001`. |
| M5 | DONE | Common Handoff + GitHub Issue + real BookShelf `agent:done`. |
| M6 | EXTERNAL DEPENDENCY DONE | koki-agent-kit Fleet / Horizontal Rollout treated as completed external infrastructure. |
| M7 | DONE / FINAL GO | Real new-project E2E on `kyamada1928/return-deadline-theater`. |
| M8 | DONE / FINAL GO | Real Telegram product-decision trial observed for `handoff_confirmation`; validated decision evidence recorded without implementation authority. |
| M9 | DONE / FINAL GO | Real M5/M7/M8 evidence replayed into normalized outcomes, portfolio knowledge, and future learning contexts. |

idea-foundry V1 is COMPLETE according to the canonical WBS criteria.

Production V1 / Controlled Operation is PRODUCTION_V1_PASS. Autonomous Resume Phase 1 is PASS. This is a post-M0-M9 operational phase, not M10. Run #003 completed live validation for BookShelf through Issue #31, PR #32, merge `91c3b0cdf24318cb4376f8cac06019e809a95c80`, terminal `agent:done`, M9 feedback ingestion, and final state `COMPLETE` with 0 manual Codex resume / continue / reconcile actions after initial start. Closeout evidence is `docs/production-v1-autonomous-resume-live-closeout.json`. The existing human authority gates remain unchanged and no authority reduction was introduced.

Production V1 Continuous Loop Phase 2 is implemented and preflighted as `READY_FOR_LIVE_LOOP`, not PASS. The supervisor now prepares one next M9-backed existing-product candidate after an eligible COMPLETE run, writes durable run/decision state before Telegram, and waits for the product decision without starting implementation or reducing approval policy.

## What remains TODO

No canonical M0-M9 milestone remains TODO. Existing Telegram mentions for koki-agent-kit write-approval / merge remain separate from idea-foundry M8.

## What M8 added

Telegram product decision flow inside idea-foundry:

- New Product candidate selection
- Existing Product improvement selection
- handoff approval text
- repository creation approval text
- traceable decision log

Implementation write approval remains owned by koki-agent-kit.

## What M9 added

Feedback loop / portfolio learning:

- ingest `agent:done` outcomes
- link PRs to source ideas or improvements
- capture accepted / not-selected / merged signals without strengthening not-selected into rejected
- update the knowledge base
- feed learning into future discovery

## Current blocker

None for M9. Production V1 has no implementation blocker and is ready for a controlled live run.

## Technical debt retained

- Fleet discovery `.worktrees` `PATH_DRIFT`: can select `/Users/example/workplaces/.worktrees/...` before the canonical checkout. Investigation confirmed it does not demote `ACTIVE` or block sibling onboarding. It did not invalidate M7 FINAL GO.
- `datetime.utcnow()` in `scripts/new_product_poc.py` and `scripts/existing_product_evolution.py` can emit Python 3.12 `DeprecationWarning`. This is not a verification failure.

## References

- Status and dependencies: `docs/WBS.md`
- System boundaries: `docs/ARCHITECTURE.md`
- Operator commands: `docs/OPERATIONS.md`
- M3 evaluation contract: `docs/POC_EVALUATION.md`
- M4-4 / M4-5: `docs/m4-managed-trial/`
- M5-3: `docs/m5-e2e-trial-bookshelf-evo-001.json`
- M7 final closeout: `docs/m7-final-closeout-return-deadline-theater.json`
- Documentation sync audit: `docs/implementation-documentation-audit-20260823.md`
