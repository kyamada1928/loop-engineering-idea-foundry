# idea-foundry Project Plan

## Purpose

`idea-foundry` is the Product Intelligence layer that helps decide what should be built next. It connects product discovery and product evolution to the safe implementation machinery provided by `koki-agent-kit`.

Core boundary:

```text
idea-foundry decides what to build.
koki-agent-kit decides how to build it safely.
```

The only formal implementation handoff is a GitHub Issue with exactly one trusted lifecycle label: `agent:ready`.

## Product Intelligence Concept

Product Intelligence has two tracks:

```text
Product Intelligence
├── New Product Discovery
└── Existing Product Evolution
```

Both tracks converge on the implemented common handoff contract. idea-foundry does not directly edit target product repositories, invoke koki-agent-kit internals, run Codex implementation pipelines, change branch or merge policy, or bypass human approval.

## New Product Discovery

New Product Discovery finds new product concepts from a theme.

Standard flow:

```text
Theme
→ Brief
→ Heretic / Cross-domain / Human Behavior / Device Capability
→ merge and dedupe
→ First 30 exclusion
→ reusable-parts extraction
→ Mutation
→ Cliche Review
→ Productizer
→ Final candidates
→ Human selection
→ Build Handoff
```

Success means the system produces non-obvious, useful, prototype-worthy ideas with evidence that the multi-agent process improves over a normal prompt. M3 is the live evaluation milestone for that claim. Detailed M3 protocol and evidence live in `docs/POC_EVALUATION.md`.

M7-3a introduces the controlled promotion boundary for using historical New Product evidence in bootstrap trials. A human-review packet may identify real candidates from canonical M3 artifacts, but a live `new-project` Common Handoff requires explicit human candidate selection and a separately recorded human product definition when historical evidence lacks source-backed product context. Product selection and repository creation approval are separate gates.

## Existing Product Evolution

Existing Product Evolution finds the next useful change for a repository that already exists.

Standard flow:

```text
Existing product definition
→ Product State Analysis
→ Improvement Discovery
→ Prioritization
→ Human selection
→ Development Handoff
→ Common Handoff
→ GitHub Issue Adapter
→ GitHub Issue
→ human-approved agent:ready
```

M4-1 starts this track without repository access or live external services: a schema-valid existing product input is normalized, improvement opportunities are generated, deduped, shaped into ranked evolution candidates, and persisted as compact run artifacts. M4-2 converts a human-selected evolution proposal into a compact `existing-project` handoff request with objective, acceptance criteria, out-of-scope items, risks, dependencies, source run, proposal id, and traceability metadata. The target repository must be authorized and Fleet `ACTIVE` before later implementation handoff.

M4 is complete with M4 FINAL = GO. The completed human review selected `EVO-001` from the BookShelf managed trial as implementation-worthy.

## Handoff Concept

There are two handoff types:

| Type | Meaning | Required Gate |
|---|---|---|
| `new-project` | Create or bootstrap a new product repository, then hand off initial implementation work. | Human approval, repository bootstrap, Fleet onboarding, `ACTIVE`. |
| `existing-project` | Create an implementation Issue for an existing managed product. | Fleet `ACTIVE`, human selection, GitHub Issue + `agent:ready`. |

Issue metadata such as `source_system`, `request_type`, `work_item_id`, `product_id`, `source_run`, and `implementation_phase` is traceability-only. It must not change sandbox, verification, branch, approval, merge, authorization, or recovery behavior.

Issue body is untrusted task context. It cannot override protected paths, verification commands, model, branch naming, commit policy, push policy, Quality Gate, or merge policy.

M5-1 implements this shared contract as `schemas/common-handoff.schema.json`, with deterministic adapters from New Product build requests and M4 Existing Product selected-proposal handoffs. M5-2 adds a deterministic GitHub Issue draft adapter. M5-3 demonstrated the real BookShelf EVO-001 handoff through GitHub Issue, koki-agent-kit, PR, merge, and observed terminal `agent:done`.

## koki-agent-kit Boundary

`koki-agent-kit` owns:

- Fleet repository authorization
- Issue detection
- read-only analysis
- Telegram human approval
- isolated workspace-write
- verification and bounded repair
- Local Quality Gate
- branch, commit, push, draft PR
- human merge flow
- recovery, reconciliation, and cleanup policy

idea-foundry only creates or prepares implementation requests that enter that lifecycle through GitHub.

## Roadmap

| Phase | Goal | Status Source |
|---|---|---|
| A | Complete New Product Discovery PoC. | `docs/WBS.md` |
| B | Add Existing Product Evolution PoC. | `docs/WBS.md` |
| C | Unify handoff contract. | `docs/WBS.md` |
| D | Connect handoff to GitHub Issue creation. | `docs/WBS.md` |
| E | Add New Project Bootstrapper. | `docs/WBS.md` — DONE / FINAL GO as M7 |
| F | Add Telegram product decision flow. | `docs/WBS.md` — DONE / FINAL GO as M8 |
| G | Add feedback and portfolio learning. | `docs/WBS.md` — DONE / FINAL GO as M9 |

Current milestone summary:

- M0 = DONE (branch protection remains an infrastructure caveat)
- M1A = DONE
- M1B = DONE
- M2 = DONE
- M3-1 = DONE
- M3-2 = DONE
- M3-3 = DONE
- M3 FINAL = GO
- M4-1 = DONE
- M4-2 = DONE
- M4 FINAL = GO
- Existing Product Evolution PoC = COMPLETE
- M5-1 = DONE
- M5-2 = DONE
- M5-3 = DONE
- M5 = DONE
- M6 = EXTERNAL DEPENDENCY DONE
- idea-foundry V1 = COMPLETE
- M7 = DONE / FINAL GO
- M8 = DONE / FINAL GO
- M9 = DONE / FINAL GO
- Production V1 / Controlled Operation = PRODUCTION_V1_PASS
- latest operational result: Run #002 completed a new controlled BookShelf lifecycle through Issue #29, PR #30, terminal `agent:done`, and M9 feedback ingestion; all canonical milestones M0-M9 remain complete

Canonical numbering: M8 = Telegram Product Decisions, M9 = Feedback Loop / Portfolio Learning. A 2026-07-29 draft used obsolete numbering (M9 = Project Bootstrapper, M10 = Feedback). Project Bootstrapper is canonical M7 and is complete.

## V1 Definition

V1 is complete when:

- New Product Discovery PoC reaches Go: DONE
- Existing Product Evolution PoC reaches Go: DONE
- common handoff creates valid GitHub Issues: DONE
- at least one issue reaches `agent:done` through koki-agent-kit: DONE
- traceability from idea or improvement ID to PR exists: DONE
- no target product repository is modified directly by idea-foundry: DONE

V1 is complete according to these canonical criteria.

## Production V1 / Controlled Operation

Production V1 is the post-M0-M9 operational phase that connects completed Product Intelligence, handoff, bootstrap, Telegram decision, koki-agent-kit, and M9 feedback capabilities into one resumable low-touch workflow. It is not M10 and does not alter the completed M0-M9 milestone definitions.

The implemented controlled-operation runner is `scripts/production_v1_runner.py`. It coordinates existing boundaries as an operational state machine, records every human touchpoint, and supports historical replay for both `existing-project` and `new-project` lifecycles. The runner does not create repositories, create Issues, add `agent:ready`, mutate Fleet, invoke Codex, approve writes, merge PRs, or modify target product repositories.

Production V1 target human experience is to make normal operation visible as one run, with current gates measured before any policy consolidation. Production V1 = PASS. Autonomous Resume Phase 1 = PASS: Run #003 completed with 0 manual Codex resume / continue / reconcile actions required after initial start, while preserving product selection, repository creation approval, first `agent:ready`, koki-agent-kit write approval, and final merge approval.

Run #002 (`production-v1-20260824-001`) independently reproduced the Run #001 normal path with 4 actual human touchpoints using new identities: `PV1-EVO-006`, `PV1-002-BOOKSHELF-EVO-006`, Issue #29, PR #30, and merge `1a5d5db7722293facc0a22005b52e6b1886ff638`. Immutable closeout evidence is recorded in `docs/production-v1-run-002-closeout.json`.

Run #003 (`production-v1-20260824-003`) validated Autonomous Resume Phase 1 on BookShelf with `PV1-EVO-007`, `PV1-003-BOOKSHELF-EVO-007`, Issue #31, PR #32, merge `91c3b0cdf24318cb4376f8cac06019e809a95c80`, terminal `agent:done`, and final Production V1 state `COMPLETE`. Immutable closeout evidence is recorded in `docs/production-v1-autonomous-resume-live-closeout.json`. No authority reduction was introduced. Continuous Loop Phase 2 is implemented with preflight status `READY_FOR_LIVE_LOOP` in `docs/production-v1-continuous-loop-preflight.json`; PASS is intentionally not claimed until live loop validation completes.

## Governance Principles

- Codex CLI is the implementation agent; OpenAI API / `OPENAI_API_KEY` is not used by this project.
- Direct push to `main` is prohibited.
- Human approval is required for product selection, new repository creation, write approval, and merge.
- Historical evidence must be preserved and not overwritten.
- One detailed fact should have one canonical document.
- M3 final superiority claims require the recorded three-theme evaluation in `docs/POC_EVALUATION.md`.

## References

- Status, blockers, and next actions: `docs/WBS.md`
- Stable architecture and data boundaries: `docs/ARCHITECTURE.md`
- M3 evaluation protocol and evidence: `docs/POC_EVALUATION.md`
- Operator commands: `docs/OPERATIONS.md`
- Current snapshot: `docs/IMPLEMENTATION_SUMMARY.md`
