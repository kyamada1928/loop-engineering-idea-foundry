# Architecture

This document is the canonical HOW / system-boundary description. Current status belongs in `docs/WBS.md`; M3 evidence belongs in `docs/POC_EVALUATION.md`; commands belong in `docs/OPERATIONS.md`.

## Logical Architecture

```text
idea-foundry
  → product discovery / evolution
  → human decision
  → Common Handoff
  → GitHub Issue + agent:ready
  → koki-agent-kit
  → Codex execution / verification
  → PR
  → human approval / merge
```

Product Intelligence tracks inside idea-foundry:

```text
Product Intelligence
├── New Product Discovery
│   ├── Heretic
│   ├── Cross-domain
│   ├── Human Behavior
│   ├── Device Capability
│   ├── Cliche Detector
│   └── Productizer
│
└── Existing Product Evolution
    ├── Evolution Orchestrator
    ├── Product State Analyst
    ├── Improvement Scout
    ├── Prioritizer
    └── Development Handoff
```

idea-foundry does not write application code into target product repositories. Implementation write authority belongs to koki-agent-kit.

For `new-project` handoffs, Project Bootstrapper adds a gated pre-Issue path. The intended and now proven path on `kyamada1928/return-deadline-theater` is:

```text
canonical New Product evidence
→ human candidate review packet
→ recovered source-backed context packet
→ separate human product-definition record when historical evidence is insufficient
→ explicit human candidate selection
→ Common Handoff (`request_type = new-project`)
→ deterministic bootstrap dry-run
→ human repository-creation approval
→ repository creation
→ trusted Fleet-ready scaffold
→ Fleet discovery / onboarding
→ koki-agent-kit Fleet ACTIVE
→ initial implementation Issue eligibility
→ human-confirmed Issue + first agent:ready
→ koki-agent-kit managed lifecycle
→ Telegram write approval
→ Codex implementation / verification / Quality Gate
→ PR
→ human merge
→ agent:done
→ completion feedback (M9)
→ next product slice proposal
→ Telegram Product / Improvement Decision
```

Human-authored Product Proposal is a second canonical New Product ingress. It does not replace M3 discovery:

```text
Human-authored Product Proposal JSON
→ human proposal ingress
→ canonical New Product Candidate (`source_track = human-authored-product-proposal`)
→ existing human candidate selection
→ existing human product definition
→ existing Common Handoff / bootstrap / Issue Ready path
```

Ingress allocates a non-colliding `IDEA-YYYY-NNN` and records provenance. It does not select the product, approve repository creation, mark bootstrap eligibility, create Issues, or allow `agent:ready`.

Repository existence does not grant Fleet authorization. Only trusted Fleet `ACTIVE` grants managed execution eligibility. Fleet `ACTIVE` does not grant implementation authorization; the initial Issue still requires explicit human confirmation and first `agent:ready`.

## Ownership Boundaries

idea-foundry owns:

- product intelligence
- human product selection
- Common Handoff
- approved new-repository bootstrap
- trusted consumer-side Fleet-ready initial scaffold

koki-agent-kit owns:

- Fleet Registry
- Fleet onboarding
- lifecycle labels
- `ACTIVE` authorization
- managed Issue lifecycle
- Codex execution
- verification
- Quality Gate
- Telegram approval bridge
- PR lifecycle

Human gates remain explicit for:

- product selection
- repository creation approval
- initial implementation Issue confirmation / first `agent:ready`
- required Telegram write approval
- final PR review / merge

## Module Responsibilities

| Module | Responsibility |
|---|---|
| `agents/` | Agent definitions: role, input, allowed context, forbidden context, output contract, failure behavior. |
| `schemas/` | Machine contracts for ideas, evaluation records, productized ideas, build requests, existing-product handoffs, and the normalized common handoff. |
| `templates/` | Human-readable output templates and promoted artifact formats. |
| `tests/` | Contract tests, fixtures, deterministic runner tests, and evaluation validation tests. |
| `runs/` | Local raw run evidence; not a general source-controlled output bucket. |
| `state/` | Placeholder for local lock files; not used for Production V1 runtime state. |
| `docs/` | Planning, architecture, operations, WBS, and evaluation contracts. |

## New Product Discovery Boundary

The New Product pipeline accepts a theme and produces candidate product concepts. Ideation Agents run independently; downstream stages only receive structured outputs and provenance.

Live ideation success requires at least one usable idea from an Agent. Empty arrays are unusable output and enter bounded retry. If all ideation Agents fail or return no usable ideas after retry, the pipeline stops before Mutation, Cliche Review, and Productizer.

Historical New Product evidence and human-added product definition are distinct records. A recovered-context packet may cite canonical M3 artifacts and mark unsupported fields as `unknown`; it must not invent objective, acceptance criteria, out-of-scope, risks, repository intent, or identity resolution. When historical evidence is insufficient, human product definition must be recorded separately before any `new-project` Common Handoff promotion.

Human-authored proposals enter through `scripts/human_proposal_ingress.py`. Markdown referenced by `source_document` is evidence only; the proposal JSON and the emitted candidate JSON are the machine source of truth. The resulting candidate uses `source_type` / `source_track` `human-authored-product-proposal` and must not be recorded as M3 discovery. Existing M3 packet construction and live evaluation are unchanged.

## Existing Product Evolution Boundary

Existing Product Evolution analyzes supplied product state and proposes scoped improvements. The Evolution Orchestrator sequences Product State Analyst, Improvement Scout, Prioritizer, human proposal selection, and Development Handoff. These Agents must not write to the target repository, create GitHub implementation Issues, add `agent:ready`, or invoke koki-agent-kit internals.

M4 Existing Product Evolution PoC evaluation has a separate human-review boundary. The `schemas/m4-evaluation.schema.json` contract records the review axes, fixed Go / No-Go rule, proposal review packet, handoff review questions, human scores, handoff readiness, final decision, and automated evidence from the managed trial. Automated trial evidence can show execution stability, schema validation, handoff validation, and mutation status, but it must not be treated as human quality scoring.

## Data Contracts

The stable contracts are:

- idea schema
- evaluation schema
- productized idea schema
- build request schema
- common handoff schema
- M3 evaluation run schema
- M4 evaluation schema
- human-authored product proposal schema
- human-authored new-product candidate schema (human ingress only; not M3 discovery candidates)
- handoff metadata for traceability

The common handoff contract is the normalized implementation package for both Product Intelligence tracks. `request_type = new-project` carries product/bootstrap intent without assuming a repository already exists; `request_type = existing-project` carries the existing repository identity and selected proposal id needed for later Issue creation. The GitHub Issue Adapter converts this package into deterministic draft Issue JSON and Markdown preview. Traceability metadata preserves source system, source run, work item, candidate or proposal id, product identity, and repository identity where applicable.

Schemas define structure, not authorization. Traceability metadata is informational only. Runtime authority, Fleet `ACTIVE` state, repository authorization, sandbox, model, verification, branch, commit, push, merge, and recovery policy come from koki-agent-kit trusted configuration after GitHub handoff.

## GitHub Issue Boundary

GitHub Issue + `agent:ready` is the only formal implementation boundary.

The Common Handoff to GitHub Issue Adapter emits a human-reviewable draft by default. Live Issue creation is an explicit operator-triggered mutation boundary: the target repository must come from validated Common Handoff, the mutation function is injected and mockable, returned Issue identity must include a number and URL, and duplicate creation fails closed when an Issue is already recorded. The Issue body remains untrusted task context, lifecycle labels are not injected automatically, and repository identity is routing and traceability data rather than proof of Fleet authorization.

Allowed:

- task objective
- acceptance criteria
- out-of-scope notes
- traceability metadata
- human-readable context

Not allowed:

- sandbox override
- model override
- branch or commit policy override
- verification override
- protected path override
- merge policy override
- force push or direct main push instruction
- koki-agent-kit state mutation instruction
- lifecycle label injection

## Telegram Product Decision Boundary

M8 adds Telegram as a human Product Decision interface for idea-foundry. The core decision model is transport-independent and lives in `scripts/product_decisions.py`; Telegram-specific normalization logic lives in the thin prompt/response adapter `scripts/telegram_product_decisions.py`. The live trial bridge in `scripts/m8_telegram_live_trial.py` uses fixed OpenClaw Telegram transport argv as an external operator boundary rather than koki-agent-kit lifecycle internals.

Supported M8 decision types are `new_product_candidate_selection`, `existing_product_improvement_selection`, `handoff_confirmation`, and `repository_creation_approval`. Decision evidence preserves decision id, type, target identity, result, human actor representation, source run, work item, candidate/proposal/product/repository identity where applicable, observed timestamp, provenance, and a canonical content hash for replay comparison.

The M8 decision boundary is audit and product-selection authority only. It does not create GitHub Issues, add `agent:ready`, create repositories, mutate Fleet, call koki-agent-kit internals, approve Codex writes, run verification, bypass Quality Gate, push branches, merge PRs, or change sandbox/protected-path policy. Candidate selection does not imply repository creation approval. Handoff confirmation does not imply implementation write approval. Repository creation approval must explicitly identify the repository.

Decision logging is append-only at the effective-decision level: exact identical replay is recognized as replay, while conflicting duplicates fail closed.

M8.1 replaces normal typing with Telegram inline Approve / Reject buttons for product decisions. Button presentation uses the installed OpenClaw `--presentation` shape with a compact callback value such as `m8:v1:approve:<decision_id>`. Callback data is untrusted; the decision id is resolved against the pending decision context, and all trusted fields come from that context. Replayed identical callbacks are idempotent, while opposite second clicks fail closed. Text response parsing remains only as a fallback.

## Project Bootstrapper Boundary

Project Bootstrapper consumes the existing Common Handoff contract; it does not define a competing handoff model. Only `request_type = new-project` from `source_system = idea-foundry` is eligible. Repository creation must not be inferred from `existing-project` handoffs or from repository existence.

M7-3a adds a stable candidate-promotion boundary before Common Handoff creation. Candidate review packets must be derived from canonical New Product Discovery artifacts, validate those source artifacts under their existing schema, mark missing fields as `unknown`, and reject fixtures or non-New Product sources as live candidates. Human candidate selection is recorded separately from repository creation approval; selecting a product never implies permission to create a repository.

Promotion to a live `new-project` Common Handoff fails closed unless the selected candidate has source-backed product context for objective, acceptance criteria, out-of-scope items, risks, traceability, and repository intent. The M7-3a review packet identified real M3 final prototype-worthy candidates. M7-3a3 later recorded explicit human candidate selection and a separately authored product definition for `IDEA-2026-003`. No committed live Productizer build-request exists for that candidate; the M7 trial used the human product-definition record instead.

M7-3a3 adds the human product-definition gate result for `IDEA-2026-003`. Historical source evidence remains limited to the M3 prototype-worthy conclusion and observed title; the product concept, target user, problem, V1 objective, acceptance criteria, out-of-scope list, risks, and repository intent are human-authored product definition. Human candidate selection does not imply repository creation approval. The M7-3a3 recorded trial artifact stopped at `PENDING_HUMAN_REPOSITORY_APPROVAL`; later operator-only M7-3b mutation advanced the approved trial and must not be used to rewrite that historical artifact.

The M7-1 bootstrapper dry-run may validate and project:

- normalized repository name
- intended local path under `/Users/example/workplaces`
- minimal scaffold file list
- README preview
- trusted `.agent-kit.yml` policy defaults
- Fleet onboarding plan
- initial implementation Issue eligibility
- traceability
- mutation flags

M7-2 added the controlled live bootstrap boundary. A live trial artifact is resumable and may record `PREPARED`, `PENDING_HUMAN_REPOSITORY_APPROVAL`, `APPROVED`, `REPOSITORY_CREATED`, `LOCAL_SCAFFOLD_CREATED`, `FLEET_DISCOVERY_PENDING`, `FLEET_ONBOARDING_PENDING`, `WAITING_FOR_ACTIVE`, `ACTIVE`, `INITIAL_ISSUE_READY`, `INITIAL_ISSUE_CREATED_PENDING_HUMAN_CONFIRMATION`, `AGENT_READY`, and `BLOCKED`. Prepared artifacts from M7-2 originally stopped at `PENDING_HUMAN_REPOSITORY_APPROVAL`. Later M7-3b executed operator-only live mutation against the approved trial; that later execution does not rewrite the historical M7-2 prepared state.

Repository creation is an explicit mutation boundary. A valid handoff, valid repository name, existing GitHub authentication, or dry-run plan never implies approval. The mutation function is injectable and must only run from an approved trial state. It validates owner/name identity before invocation, validates the returned repository identity and URL, and fails closed if the repository already exists, a repository is already recorded, the same live work item is repeated, or returned identity differs from the approved plan.

Repository names fail closed on empty values, traversal, path separators, control characters, shell metacharacters, unsafe GitHub-compatible characters, and materially invalid names. Local path handling fails closed on `..` traversal, absolute overrides, home or shell expansion, shell metacharacters, and any path that can be determined to escape the trusted project root.

The local scaffold write boundary is isolated and injectable. The destination must remain under the approved trusted project root and match the approved plan; existing directories are preserved for human inspection, and the bootstrapper must not delete, rename, overwrite, reset, clean, or reuse them automatically.

The initial scaffold policy is owned by the bootstrap implementation, not by product text. New-project handoff content may provide product identity, objective, implementation phase, and traceability, but it cannot override model, sandbox, verification, protected paths, branch policy, commit policy, push policy, merge policy, credentials, direct-main policy, force-push policy, Fleet state, or agent-kit internal state.

Project Bootstrapper produces the trusted consumer-side Fleet-ready bootstrap contract. A newly bootstrapped repository includes `README.md`, `.gitignore`, `.agent-kit.yml`, `AGENTS.md`, and `verify.sh`. The generated `.agent-kit.yml` is compatible with the koki-agent-kit YAML parser and doctor schema: glob scalars such as `"**/*.pem"` are quoted, `project.packageManager` is present, `permissions.writablePaths` and `limits` exist, and `verificationCommands` remain argv arrays. idea-foundry does not import koki-agent-kit; compatibility is the canonical expected shape of those consumer files. The brand-new repository bootstrap path also sets local `refs/remotes/origin/HEAD` to `origin/main`. This does not weaken managed-repository branch policy.

Fleet onboarding owns Fleet Registry, lifecycle labels, and ACTIVE authorization. idea-foundry bootstrap does not create GitHub lifecycle labels, mutate Fleet state, or treat repository existence as ACTIVE.

M7-3b separates agent preparation from operator-approved external bootstrap mutation. Restricted agent worktrees may prepare and validate artifacts, but the live repository creation, trusted local scaffold, initial git commit/push, and Fleet discovery handoff are performed only through the explicit operator command `scripts/run_live_project_bootstrap.py` against an approved trial artifact. The Live Bootstrap operator path is generic for an explicitly approved new-project identity: candidate, repository, local path, Common Handoff work item, and approval evidence are validated from the trial itself. The historical Return Deadline Theater trial remains evidence of the completed M7 path, not a runtime identity policy that locks later products.

M7-3d is a separate operator-only mutation boundary for already-created trial repositories. Existing bootstrapped repositories can only be upgraded through this explicit trusted operator repair boundary; `scripts/run_fleet_ready_repair.py` may upgrade only `AGENTS.md`, `.agent-kit.yml`, `verify.sh`, and the local `origin/HEAD` reference after fail-closed preflight. Dry-run (`--dry-run`) performs preflight and prints planned mutations with zero consumer, git, GitHub, or Fleet mutation. Live execution must not run automatically, must not push or merge `main`, and must not create lifecycle labels, mutate Fleet registry, mark `ACTIVE`, create an implementation Issue, or add `agent:ready`. Repair does not grant Fleet `ACTIVE`. Historical repair-plan and operator artifacts remain unexecuted records; the M7 trial later used this operator path, after which Fleet `ACTIVE` still required a separate koki-agent-kit onboarding.

Fleet `ACTIVE` remains external authorization owned by koki-agent-kit. Repository existence, repository creation, and local scaffold presence are not authorization. An initial implementation Issue is ineligible until koki-agent-kit trusted Fleet state reports `ACTIVE`; after that, the existing Common Handoff / GitHub Issue boundary and human confirmation rules apply. Creating that Issue must not add `agent:ready` automatically.

New Product bootstrap lifecycle observes canonical koki-agent-kit Fleet state read-only. `scripts/new_product_fleet_observation.py` reuses the shared Fleet registry reader and may run only while the bootstrap trial `current_state` is `FLEET_DISCOVERY_PENDING`. It advances that trial to `INITIAL_ISSUE_READY` only after one matching registry entry has the same repository identity, the same `local.path`, and Fleet state `ACTIVE`. The recorded `observed_fleet_status` is `ACTIVE`. The bridge then prepares an initial implementation Issue draft for the smallest useful foundation slice and stops at human gate `WAITING_HUMAN_ISSUE_APPROVAL`. It does not write the Fleet registry, create a GitHub Issue, add `agent:ready`, or open a separate Production V1 run. Fleet ownership stays with koki-agent-kit.

Telegram Initial Issue Approval is the next human gate. `scripts/initial_issue_approval.py` reuses the M8 decision type `initial_issue_approval`, the `m8:v1` button contract, and `github_issue_adapter`. A request is eligible only when the bootstrap trial is `INITIAL_ISSUE_READY`, the human gate is `WAITING_HUMAN_ISSUE_APPROVAL`, the canonical foundation draft validates, repository identity exists, and Fleet is `ACTIVE`. The decision binds candidate, repository, draft identity, draft fingerprint, and lifecycle state. The authority source is the Telegram decision artifact. Cursor chat, other chat, GitHub comments, and hand-edited JSON are not approval. APPROVE persists that evidence, creates one live Issue from the bound draft, records its identity, and only then adds `agent:ready`. REJECT records rejection and a revision next action, and does not create an Issue, add `agent:ready`, start Codex, or change the consumer repository. A failed Issue creation does not add `agent:ready`; a later call reconciles the same decision. This gate does not grant implementation write approval. After `agent:ready`, koki-agent-kit keeps its existing claim and analysis behavior. The next human gate remains Telegram write approval, then later Telegram merge approval.

## koki-agent-kit Boundary

koki-agent-kit owns execution safety:

- Fleet `ACTIVE` authorization
- trusted repo map identity
- read-only analysis claim lifecycle
- Telegram approval
- workspace-write isolation
- verification and bounded repair
- Local Quality Gate
- branch / commit / push / PR lifecycle
- human merge and terminal state
- recovery and cleanup policy

idea-foundry must treat koki-agent-kit as an external implementation system and must not call internal runners directly as a product handoff shortcut.

M5-3 traceability artifacts may record source proposal, Common Handoff work item, GitHub Issue identity, koki-agent-kit claim/run evidence, PR identity, merge SHA, and observed terminal `agent:done`. This evidence is informational and resumable only; it must not become runtime authority or bypass human gates.

## Feedback / Portfolio Learning Boundary

M9 is a Product Intelligence feedback layer. It learns from source-backed implementation and decision outcomes after they have occurred; it does not control implementation. The normalized model in `scripts/portfolio_feedback.py` ingests local immutable evidence, records signal types separately, derives portfolio knowledge, and emits read-only learning contexts for future New Product Discovery and Existing Product Evolution.

Supported source-backed signals include `product_candidate_selected`, `repository_creation_approved`, `improvement_selected`, `improvement_not_selected`, `handoff_confirmation_accepted`, `pull_request_merged`, and `implementation_terminal_agent_done`. Explicit rejection is recorded only when source evidence explicitly supports rejection; historical M4 BookShelf proposals `EVO-002`, `EVO-003`, and `EVO-004` are classified as not selected, not rejected. These signals are intentionally not collapsed: implementation PR merge and terminal `agent:done` are technical completion evidence, not business success, retention, revenue, or user satisfaction.

M9 output cannot add `agent:ready`, mutate Fleet, approve writes, create repositories or Issues, invoke Codex, merge PRs, alter protected paths, override sandbox / verification / branch / merge policy, or modify target product repositories. Learning context is advisory product memory only.

## Production V1 / Controlled Operation Boundary

Production V1 is an operational state machine, not a new milestone or a second implementation system. `scripts/production_v1_runner.py` coordinates existing Product Intelligence, M8/M8.1 product decisions, Common Handoff, Project Bootstrapper, Fleet readiness observation, GitHub Issue handoff, koki-agent-kit lifecycle observation, PR/merge observation, `agent:done`, and M9 feedback ingestion. `scripts/production_v1_supervisor.py` is a Phase 1 continuation supervisor around the runner, not a second lifecycle authority.

The runner state is persisted as JSON in the runtime state root outside git and can be resumed after interruption. It automatically advances only non-authority steps such as local state validation, deterministic handoff readiness, Issue draft readiness, and feedback derivation after source evidence is present. It stops at explicit gates for product selection, missing product definition, repository creation approval, Fleet `ACTIVE`, first `agent:ready`, koki-agent-kit write approval, and final merge.

Production V1 observes external state through thin read-only adapter boundaries. Core state-machine logic is testable with injected observations for repository existence, Fleet status, GitHub Issue identity, PR identity/state, merge SHA, and terminal `agent:done`. The runner must not call koki-agent-kit private internals, create GitHub Issues, add `agent:ready`, mutate Fleet, invoke Codex, approve writes, merge PRs, or modify target repositories.

Autonomous Resume Phase 1 removes manual Codex resume/reconcile instructions between existing gates. It persists trusted run state before pending decision context and before Telegram prompt send, discovers only non-terminal runs, binds Telegram callbacks by exact decision id/run id, binds Issues by exact work item evidence, binds PRs by exact identity, and reconciles forward only when trusted external evidence has already crossed the existing human gate. Run #003 validated this path with 0 manual Codex resume / continue / reconcile actions after initial start.

Production V1 Continuous Loop Phase 2 adds a bounded coordinator around the same supervisor/runner path for existing-product evolution. When no active run exists and the latest eligible existing-project run is `COMPLETE`, `scripts/production_v1_continuous_loop.py` consumes M9 BookShelf learning context, excludes implemented lineages, creates one unique next run/proposal/work-item/decision identity, persists run state and exact callback binding before Telegram send, and stops at `WAITING_PRODUCT_DECISION`. It does not create Issues, add `agent:ready`, approve koki-agent-kit writes, approve merge, mutate Fleet, invoke Codex against BookShelf, or create repositories.

Operator Pause / Maintenance Window is a durable continuous-loop capability (`PAUSE_REQUESTED` → `PAUSED`) that freezes pending Product Decision gates or accepts explicit Product/Issue Ready **DEFER**, suppresses new candidate generation and `_prepare_next_run`, and resumes to `IDLE` via `resume_token` without duplicating candidates, Telegram decisions, Issues, or stale approvals. It is transport-agnostic (not Discord-specific) and enables a safe maintenance window while Telegram remains sole Human Authority until a future cutover.

Generic completion feedback bridge (`scripts/completion_feedback_bridge.py`) closes the Production V1.1 manual gap after any product's `agent:done` + merged implementation PR. It observes koki-agent-kit write-claim/PR evidence, binds product/work-item/Issue/PR/merge identity, consumes each completion exactly once, ingests an M9 outcome, generates the next smallest remaining Common Handoff slice without promoting `UNVERIFIED_EXTERNAL_DEPENDENCY` entries, persists an existing-project Production V1 run at `WAITING_PRODUCT_DECISION`, and sends one Telegram `existing_product_improvement_selection` decision. It does not create Issues, add `agent:ready`, approve writes, merge PRs, or invoke Codex. Normal operator authority after completion is Telegram only.

Target operating model (human gates remain Telegram decisions):

```text
Product / opportunity intelligence
→ Telegram Product Decision
→ Issue Ready
→ agent:ready
→ analysis
→ Telegram Write Approval
→ Codex
→ success:
  verification → PR → Telegram Merge Approval → merge → agent:done
  → completion feedback → next slice → Telegram Product Decision
→ failure:
  agent:blocked → Telegram Recovery Decision → reanalysis / stop
```

Every human interaction is recorded as a touchpoint with run id, state, gate, interface, required action, decision/result, automation classification, reason for the human gate, and authority boundary. Derived metrics count total human touchpoints, Telegram button clicks, GitHub manual actions, terminal commands requiring human execution, manual copy/paste operations, exceptional interventions, and normal-path approvals.

## Artifact and Source-of-Truth Rules

| Artifact | Canonical Location | Policy |
|---|---|---|
| Product plan and governance | `docs/PROJECT_PLAN.md` | WHY / WHAT only. |
| Architecture | `docs/ARCHITECTURE.md` | Stable HOW / boundary facts only. |
| Status and next work | `docs/WBS.md` | Current milestone state, blocker, dependencies. |
| M3 evaluation contract | `docs/POC_EVALUATION.md` | Fixed themes, protocol, scoring, evidence. |
| M4 evaluation packet | `docs/m4-managed-trial/bookShelf-m4-5-evaluation.json` | Human-review contract and completed M4 Existing Product Evolution evaluation. |
| Operator procedure | `docs/OPERATIONS.md` | Commands and human execution steps. |
| Snapshot | `docs/IMPLEMENTATION_SUMMARY.md` | 30-second current state. |
| M7 final closeout | `docs/m7-final-closeout-return-deadline-theater.json` | Immutable observed facts for the real new-project E2E. Do not rewrite historical M7-3a / M7-3a3 / bootstrap / repair artifacts. |
| M9 normalized outcomes | `docs/m9-normalized-outcomes.json` | Derived replay output from immutable M4/M5/M7/M8 evidence. Regenerate from source artifacts; do not use as runtime authority. |
| M9 portfolio knowledge | `docs/m9-portfolio-knowledge.json` | Derived product memory for future discovery/evolution context. Advisory and read-only. |
| Production V1 preflight | `docs/production-v1-controlled-operation-preflight.json` | Operational readiness evidence for the controlled runner. Historical replay only; not live Production V1 PASS. |
| Production V1 autonomous resume preflight | `docs/production-v1-autonomous-resume-preflight.json` | Phase 1 supervisor readiness evidence before live validation. |
| Production V1 autonomous resume live closeout | `docs/production-v1-autonomous-resume-live-closeout.json` | Immutable Run #003 evidence: Autonomous Resume Phase 1 PASS, Run #003 COMPLETE, unchanged human authority gates, no authority reduction, and no continuous multi-run claim. |
| Raw run evidence | `runs/` | Preserve locally unless explicit policy allows commit. Sanitized invalid-output evidence may be written on ideation validation failure only. |
| Promoted M3 summaries | `docs/m3-evaluation/` | Commit only sanitized validated summary/comparison artifacts. |
| Human-authored candidate registry | `docs/new-product-candidate-registry.json` | Allocated `IDEA-YYYY-NNN` identities and provenance. Not product approval. |
| Production V1 runtime state | `~/.local/state/idea-foundry/production-v1` (`scripts/runtime_state.py`) | Mutable run state, pending gates, decision logs, ledgers and loop bookkeeping. Outside git; single atomic writer; `docs/` is a deprecated read alias migrated fail-closed. See `docs/OPERATIONS.md`, "Runtime state root". |

## Implemented Surface

- repository foundation
- schemas and examples
- New Product Agent definitions
- deterministic New Product runner
- adapter boundary for live Codex CLI evaluation
- M3 evaluation fixture, schema, template, one-theme pilot runner, and three-theme final runner
- M3-2c empty-ideation and zero-candidate guards
- live ideation prompt inlines required fields; validation failures write sanitized invalid-output evidence
- successful one-theme live pilot `m3-pilot-2026-08-03-007`
- completed three-theme evaluation `m3-final-2026-08-13-001` with M3 FINAL GO
- M4-1 Existing Product Evolution deterministic vertical slice and schemas
- M4-2 selected-proposal `existing-project` handoff contract
- M5-1 normalized common handoff contract with deterministic adapters for New Product and Existing Product sources
- M5-2 Common Handoff to GitHub Issue Adapter with deterministic draft rendering and no automatic lifecycle labels
- M5-3 explicit live Issue mutation boundary and compact resumable traceability state support
- completed real M5-3 BookShelf agent-kit E2E lifecycle through `agent:done`
- M7-1 Project Bootstrapper contract and deterministic dry-run plan with no external mutation
- M7-2 live bootstrap approval, mutation, collision, Fleet, and initial-Issue safety boundary
- human-authored Product Proposal ingress and canonical candidate identity allocation
- M7-3a New Product candidate review and fail-closed promotion boundary
- M7-3a2 recovered-context review preserving historical unknowns separately from human definition
- M7-3a3 human product-definition gate and approved repository bootstrap trial
- M7-3b operator-only live bootstrap entrypoint
- M7-3c Fleet-ready trusted bootstrap scaffold contract
- M7-3d operator-only Fleet-ready repair entrypoint for the existing trial repository
- completed real M7 new-project E2E on `kyamada1928/return-deadline-theater` through Fleet `ACTIVE`, Issue #2, merged PR #3, and `agent:done`
- M4-3 Existing Product Evolution Agent definitions and Markdown projection templates
- M4-4 BookShelf managed repository trial classified `M4_MANAGED_TRIAL_PASS`
- M4-5 completed human review with M4 FINAL GO

## Not Implemented Yet

- M9 future automation beyond local source-backed replay. M9 currently uses deterministic local artifacts, not live GitHub scraping or autonomous learning.
- Fleet discovery follow-up: developer/legacy `/Users/example/workplaces/.worktrees/...` can be selected before the canonical checkout for the same GitHub identity (`PATH_DRIFT`). This does not demote existing `ACTIVE` repositories and does not block sibling onboarding. It is technical debt, not an M7 blocker.
- `datetime.utcnow()` DeprecationWarning in New Product / Existing Product runners. This is not a verification failure.
