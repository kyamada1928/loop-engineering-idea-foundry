# idea-foundry WBS

- **Repository**: `/Users/example/workplaces/idea-foundry`
- **Revision**: 2026-08-23
- **Primary goal**: Generate implementation-ready product work from New Product Discovery and Existing Product Evolution, then hand it to `koki-agent-kit` through GitHub Issue + `agent:ready`.
- **Status source**: this document.

## Current Status

| Milestone | Status | Current Note |
|---|---|---|
| M0 | DONE | Repository and docs foundation are present. GitHub branch protection remains an infrastructure caveat, recorded separately. |
| M1A | DONE | Core schemas and New Product Agent definitions are present. Live Agent evaluation was moved out of M1A and completed in M3. |
| M1B | DONE | Agent contracts, templates, fixtures, static review, and adapter-level smoke support are complete. |
| M2 | DONE | Deterministic semi-automatic New Product PoC and trusted verification are complete. Original live-quality criteria were moved to M3 and later satisfied by M3 FINAL GO. |
| M3 | DONE / GO | Protocol, one-theme pilot `m3-pilot-2026-08-03-007`, and final three-theme evaluation `m3-final-2026-08-13-001` are complete. |
| M4 | DONE / FINAL GO | Existing Product Evolution PoC is COMPLETE. |
| M5 | DONE | M5-3 completed the BookShelf EVO-001 real lifecycle through GitHub Issue #25, koki-agent-kit, merged PR #26, and observed `agent:done`. |
| M6 | EXTERNAL DEPENDENCY DONE | koki-agent-kit Fleet / Horizontal Rollout is treated as completed external infrastructure. |
| M7 | DONE / FINAL GO | Real new-project E2E completed on `kyamada1928/return-deadline-theater`: bootstrap, Fleet-ready repair, Fleet `ACTIVE`, Issue #2, human `agent:ready`, managed lifecycle, merged PR #3 (`cb57630`), and terminal `agent:done`. |
| M8 | DONE / FINAL GO | Real Telegram product-decision trial completed for `handoff_confirmation` (`DEC-M8-LIVE-001` / `WORK-M8-LIVE-001`) through fixed OpenClaw Telegram transport, validated by the M8 adapter, logged with traceable evidence, and confirmed to grant no implementation authority. |
| M9 | DONE / FINAL GO | Real historical M5/M7/M8 evidence replayed into normalized outcomes, traceable BookShelf and return-deadline-theater lineages, derived portfolio knowledge, and read-only future discovery/evolution learning contexts. |

## Current Blocker

No M9 blocker remains. M9 = DONE / FINAL GO.

Production V1 / Controlled Operation is post-M0-M9 operational work, not M10. Current status: Production V1 = PASS. Autonomous Resume Phase 1 = PASS.

## Next Action

Production V1 Run #003 completed Autonomous Resume Phase 1 live validation for `kyamada1928/BookShelf` from product decision through Issue #31, PR #32, merge `91c3b0cdf24318cb4376f8cac06019e809a95c80`, terminal `agent:done`, and M9 feedback ingestion with 0 manual Codex resume / continue / reconcile actions required after initial start. Preserve the immutable closeout in `docs/production-v1-autonomous-resume-live-closeout.json`.

Human-authored Product Proposal ingress is available for canonical candidate identity only. Generic live-bootstrap operator preflight now validates arbitrary approved new-project identities; remaining follow-up is actual Live Bootstrap execution / Fleet / Issue Ready for each approved product.

## Canonical vs historical milestone numbering

Current canonical meaning:

- M7 = Project Bootstrapper / real new-project E2E
- M8 = Telegram Product Decisions
- M9 = Feedback Loop / Portfolio Learning

A 2026-07-29 superseded draft (`docs/WBS_updated.md`, `docs/PROJECT_PLAN_updated.md`) used obsolete numbering: M8 = Telegram, M9 = Project Bootstrapper, M10 = Feedback. `docs/old/` preserves still older OpenClaw-era numbering. Those files are historical; do not treat them as current status.

## Remaining infrastructure caveats and technical debt

These items do not reopen completed milestones:

- GitHub branch protection on `origin/main` could not be confirmed via API on 2026-08-23 (`403`, private repository on a plan without branch-protection API). Direct `main` push remains prohibited by policy. Observed `main` updates arrived through merged PRs.
- Fleet discovery `.worktrees` `PATH_DRIFT`: `/Users/example/workplaces/.worktrees/...` can be discovered before the canonical checkout for the same GitHub identity. Investigation confirmed it does not demote an existing `ACTIVE` repository and does not block sibling onboarding. It is technical debt, not an M7 blocker.
- `datetime.utcnow()` in `scripts/new_product_poc.py` and `scripts/existing_product_evolution.py` can emit Python 3.12 `DeprecationWarning`. This is not a verification failure.
- Many idea-foundry implementation GitHub Issues remain OPEN with `agent:done` after their PRs merged. This is process leftover, not unmerged implementation.

## Dependencies

- GitHub Issue + `agent:ready` remains the only implementation handoff boundary.
- `koki-agent-kit` owns Fleet authorization, analysis, write approval, implementation, verification, PR, merge, recovery, and cleanup.
- idea-foundry must not directly modify target product repositories.
- M3 final claims require the recorded three-theme evaluation; do not overwrite `m3-final-2026-08-13-001`.

## Production V1 / Controlled Operation

- [x] resumable operational state machine
- [x] support `new-project` and `existing-project`
- [x] preserve product, repository, Fleet, `agent:ready`, write-approval, and final-merge human gates
- [x] record human touchpoints and derived metrics
- [x] replay BookShelf `EVO-001` historical lifecycle to `COMPLETE`
- [x] replay return-deadline-theater / `IDEA-2026-003` historical lifecycle to `COMPLETE`
- [x] connect M9 feedback ingestion as terminal Product Intelligence step
- [x] approval-reduction analysis prepared without changing policy
- [x] complete Run #002 as a real controlled existing-project lifecycle with 4 actual human touchpoints
- [x] complete Run #003 as Autonomous Resume Phase 1 live validation with 0 manual Codex resume / continue / reconcile actions after initial start

Production V1 = PRODUCTION_V1_PASS. Run #003 (`production-v1-20260824-003`) completed with `PV1-EVO-007`, `PV1-003-BOOKSHELF-EVO-007`, Issue #31, PR #32, merge `91c3b0cdf24318cb4376f8cac06019e809a95c80`, terminal `agent:done`, and final state `COMPLETE`.

Autonomous Resume Phase 1 = PASS. `scripts/production_v1_supervisor.py` discovers non-terminal Production V1 state, consumes exact M8/M8.1 decision evidence, observes exact Issue + `agent:ready`, observes koki-agent-kit lifecycle/write approval, reconciles approved merged PRs through `agent:done` and M9 feedback, and remains blocked at unchanged human authority gates. The existing human authority gates remain unchanged and no authority reduction was introduced.

Production V1 Continuous Loop Phase 2 = READY_FOR_LIVE_LOOP, not PASS. `scripts/production_v1_continuous_loop.py` is integrated into the existing supervisor for the no-active-run / latest-complete-run case, prepares exactly one next existing-product candidate from M9-backed BookShelf context, persists run and callback binding before Telegram, and stops at `WAITING_PRODUCT_DECISION`. Evidence: `docs/production-v1-continuous-loop-preflight.json`.

## Human-authored Product Proposal Ingress

- [x] validate human-authored proposal JSON
- [x] allocate a non-colliding canonical `IDEA-YYYY-NNN`
- [x] emit a provenance-preserving candidate artifact with pending / false authority
- [x] hand the candidate to existing New Product candidate selection without changing M3 discovery
- [ ] generic new-product promotion (follow-up)
- [ ] generic live repository bootstrap (follow-up)
- [ ] generic new-project Issue Ready / Production V1 integration (follow-up)

## M0 Repository Foundation

- [x] Git repository initialized
- [x] default branch is `main`
- [x] `.gitignore`
- [x] initial commit
- [x] GitHub repository created
- [x] remote origin configured
- [x] main direct push prohibited by policy
- [x] GitHub branch protection recorded as infrastructure caveat (API confirmation unavailable; see Remaining infrastructure caveats)
- [x] directory foundation: `agents/`, `schemas/`, `knowledge/`, `templates/`, `runs/`, `state/`, `scripts/`, `tests/`, `docs/`
- [x] core documentation present

## M1A Schemas and New Product Agent Definitions

- [x] idea schema
- [x] evaluation schema
- [x] productized idea schema
- [x] build request schema
- [x] schema examples
- [x] schema validation tests
- [x] Idea Orchestrator definition
- [x] Heretic definition
- [x] Cross-domain definition
- [x] Human Behavior definition
- [x] Device Capability definition
- [x] Cliche Detector definition
- [x] Productizer definition
- [x] Build Handoff Agent definition
- [x] live Agent smoke / quality evaluation moved out of M1A and later completed in M1B adapter smoke + M3 live evaluation

## M1B Agent Contracts and Templates

- [x] fixed smoke brief fixture
- [x] generated artifact templates
- [x] M1B smoke evaluation status document
- [x] static contract review
- [x] adapter-level smoke support

M1B = DONE.

## M2 Deterministic New Product PoC

- [x] run initialization
- [x] deterministic adapter boundary
- [x] initial idea generation
- [x] merge / dedupe
- [x] First 30 exclusion
- [x] reusable-parts extraction
- [x] mutation
- [x] Cliche Review
- [x] Productizer path
- [x] Final 3 selection
- [x] JSON source of truth and Markdown projections
- [x] retry behavior
- [x] trusted verification through worktree-local `.venv`

M2 = DONE. Live-agent product-quality evaluation moved to M3.

## M3 New Product PoC Evaluation

### M3-1 Protocol

- [x] fixed three-theme input fixture
- [x] baseline / multi-agent comparison template
- [x] scoring axes
- [x] Go / No-Go schema
- [x] pilot vs final distinction
- [x] artifact policy
- [x] formal runner contract

M3-1 = DONE.

### M3-2 One-Theme Live Pilot

- [x] historical run 001 preserved
- [x] historical run 002 preserved
- [x] historical run 003 preserved
- [x] historical run 004 preserved as partial evidence
- [x] historical run 005 preserved as controlled failure
- [x] empty ideation arrays treated as unusable output
- [x] bounded retry applies to empty ideation output
- [x] exhausted empty output becomes controlled Agent failure
- [x] partial Agent success can continue
- [x] total ideation failure stops before Mutation / Cliche Review / Productizer
- [x] zero-candidate mutation is guarded
- [x] no raw `ZeroDivisionError`
- [x] live ideation prompt inlines required fields and source_agent
- [x] retry feedback requests a complete replacement JSON array
- [x] sanitized invalid-output evidence on validation failure
- [x] historical run 006 preserved as runtime failure
- [x] run `m3-pilot-2026-08-03-007`
- [x] pilot summary validates
- [x] pilot comparison validates
- [x] one-theme live pilot passes after the PR #45 ideation contract fix

M3-2 = DONE.

### M3-3 Full Three-Theme Evaluation

- [x] dedicated final runner for all three fixed themes in fixture order
- [x] run all three fixed themes in fixture order
- [x] score baseline and multi-agent outputs
- [x] validate final comparison JSON
- [x] publish sanitized final summary
- [x] calculate Go / No-Go from the live three-theme record

M3-3 = DONE. M3 FINAL = GO. New Product Discovery evaluation = COMPLETE.

## M4 Existing Product Evolution PoC

- [x] M4-1 Existing Product input schema
- [x] M4-1 Evolution Proposal schema
- [x] M4-1 deterministic vertical slice entrypoint
- [x] M4-1 context normalization
- [x] M4-1 Improvement Scout boundary
- [x] M4-1 proposal shaping and prioritization
- [x] M4-2 selected-proposal handoff schema
- [x] M4-2 handoff boundary validation
- [x] M4-2 traceability metadata preservation
- [x] Evolution Orchestrator agent definition
- [x] Product State Analyst agent definition
- [x] Improvement Scout agent definition
- [x] Prioritizer agent definition
- [x] Development Handoff Agent definition
- [x] product state template
- [x] improvement proposal template
- [x] prioritization report template
- [x] one managed repository trial
- [x] M4-5 evaluation prepared
- [x] M4-5 human decision
- [x] PoC evaluation complete

M4-4 = DONE. BookShelf was used as one read-only managed repository trial and classified `M4_MANAGED_TRIAL_PASS`; sanitized artifacts live in `docs/m4-managed-trial/`. M4-5 human review selected `EVO-001`, recorded completed scores and handoff readiness, and closed M4 as GO. Existing Product Evolution PoC = COMPLETE. M4 FINAL = GO.

## M5 Common Handoff Integration

- [x] common handoff contract
- [x] handoff package format
- [x] `request_type = new-project | existing-project`
- [x] `source_system = idea-foundry`
- [x] `work_item_id`
- [x] `source_run`
- [x] acceptance criteria validation
- [x] out-of-scope validation
- [x] protected scope validation
- [x] traceability metadata
- [x] GitHub Issue adapter
- [x] agent-kit boundary tests
- [x] common handoff creates valid GitHub Issues
- [x] at least one issue reaches `agent:done`
- [x] traceability improvement to PR
- [x] no direct target source modification by idea-foundry evidenced through terminal trial

M5-1 = DONE. The normalized contract is `schemas/common-handoff.schema.json`, with deterministic adapters in `scripts/common_handoff.py` for New Product build requests and M4 Existing Product selected-proposal handoffs. M5-2 = DONE. `scripts/github_issue_adapter.py` renders validated Common Handoff JSON into deterministic GitHub Issue draft JSON and Markdown preview without mutating GitHub or adding lifecycle labels. M5-3 = DONE: `docs/m5-e2e-trial-bookshelf-evo-001.json` records promoted live EVO-001 Common Handoff `M5-3-BOOKSHELF-EVO-001`, real BookShelf Issue #25, koki-agent-kit lifecycle evidence, Quality Gate WARN resolved by required human review, merged PR #26, merge SHA, and observed terminal `agent:done`. The trial preserves `M4-4-DRY-RUN` source traceability and records no automatic `agent:ready`, no automatic merge, and no direct target source mutation by idea-foundry. M5 = DONE.

## M6 koki-agent-kit Fleet Dependency

- [x] Fleet Registry exists externally
- [x] repository state supports `ACTIVE` / `BLOCKED`
- [x] production authorization derives from Fleet `ACTIVE` and trusted repo map identity
- [x] idea-foundry is Fleet `ACTIVE`
- [x] BookShelf is Fleet `ACTIVE`
- [x] return-deadline-theater is Fleet `ACTIVE`
- [x] MapAlbum is Fleet `BLOCKED`

Boundary details live in `docs/ARCHITECTURE.md`.

## M7 Project Bootstrapper

- [x] human gate contract for new repository creation
- [x] repository name validation
- [x] local path validation
- [x] GitHub repository creation procedure contract / prepared boundary
- [x] live mutation boundary
- [x] duplicate / collision protection
- [x] resumable bootstrap trial state
- [x] minimal scaffold contract
- [x] Fleet-ready trusted scaffold contract (`README.md`, `.gitignore`, `.agent-kit.yml`, `AGENTS.md`, `verify.sh`)
- [x] initial README contract
- [x] initial `.agent-kit.yml` contract / trusted-template boundary
- [x] Fleet-ready `.agent-kit.yml` YAML / doctor-schema compatibility
- [x] trusted bootstrap `verify.sh` contract
- [x] brand-new bootstrap canonical `origin/HEAD`
- [x] deterministic dry-run bootstrap plan
- [x] Fleet ACTIVE not inferred from repository existence
- [x] initial implementation Issue blocked before Fleet `ACTIVE`
- [x] Fleet discovery / onboarding boundary prepared
- [x] real New Product candidate evidence located in canonical M3 artifacts
- [x] human-review packet prepared for candidate selection
- [x] candidate-selection boundary requires explicit human evidence
- [x] candidate selection does not imply repository approval
- [x] promotion fails closed when source-backed product context is insufficient
- [x] recovered-context packet preserves unknown fields and source provenance
- [x] IDEA-2026-004 identity ambiguity is recorded and promotion-ineligible
- [x] human product-definition gate for IDEA-2026-003
- [x] human candidate selection for M7 trial
- [x] live new-project Common Handoff prepared
- [x] bootstrap plan prepared
- [x] M7-3a3 human product definition and repository approval gate complete
- [x] human repository approval observed for `kyamada1928/return-deadline-theater`
- [x] fail-closed M7-3b blocked state recorded without external mutation
- [x] operator-only live bootstrap entrypoint implemented
- [x] real repository creation
- [x] initial bootstrap push
- [x] Fleet discovery
- [x] Fleet-ready scaffold contract repair
- [x] koki-agent-kit live onboarding runtime wiring
- [x] operator-only Fleet-ready repair entrypoint
- [x] existing trial Fleet-ready repair executed
- [x] Fleet onboarding
- [x] wait for `ACTIVE`
- [x] create initial implementation Issue after `ACTIVE`
- [x] human `agent:ready`
- [x] managed agent lifecycle E2E
- [x] implementation PR merge
- [x] terminal `agent:done`

M7 = DONE / FINAL GO. M7-1 defines `scripts/project_bootstrapper.py`, which accepts validated `request_type = new-project` Common Handoff input and emits a deterministic dry-run bootstrap plan with all external mutation flags false. M7-2 adds the resumable live bootstrap trial artifact, explicit human repository approval contract, injectable GitHub repository and local scaffold mutation boundaries, duplicate/collision fail-closed checks, trusted scaffold policy, Fleet authority boundary, and initial-Issue eligibility guard. M7-3a adds `scripts/m7_candidate_promotion.py` and `docs/m7-3a-new-product-candidate-review.json`: real canonical New Product candidates `IDEA-2026-003` and `IDEA-2026-004` are available for human review. M7-3a2 adds `docs/m7-3a2-new-product-context-review.json`: `IDEA-2026-003` needs human product definition before Common Handoff promotion, and `IDEA-2026-004` is identity-ambiguous and ineligible. M7-3a3 is DONE: human product definition and repository approval are recorded for `IDEA-2026-003`. M7-3b identified the operator-context execution blocker and now provides `scripts/run_live_project_bootstrap.py` as the explicit live mutation entrypoint. The real `kyamada1928/return-deadline-theater` repository was created (bootstrap commit `f8d8438`) and discovered as Fleet ELIGIBLE. M7-3c closes the consumer-file gap: a newly bootstrapped repository must include Fleet-ready `AGENTS.md`, doctor-compatible `.agent-kit.yml`, and `verify.sh`, and the brand-new bootstrap path must set canonical `origin/HEAD`. M7-3d adds `scripts/run_fleet_ready_repair.py` as the operator-only repair boundary for the existing trial. Historical repair-plan and operator artifacts remain `PREPARED_NOT_EXECUTED` / `OPERATOR_READY_NOT_EXECUTED`; the live repair was later executed on `chore/fleet-ready-bootstrap-repair` (`a860ff4`), merged as PR #1 (`70aa1e5`), then the repository was onboarded to trusted Fleet `ACTIVE`. Initial implementation Issue #2 received explicit human `agent:ready`, completed the koki-agent-kit lifecycle through Telegram approval and human merge of PR #3 (`cb57630`), and reached terminal `agent:done`. Closeout evidence is `docs/m7-final-closeout-return-deadline-theater.json`. Intermediate BLOCKED/PENDING states in earlier M7 artifacts remain historically true and must not be rewritten.

Known follow-up, not an M7 blocker: Fleet discovery can select `/Users/example/workplaces/.worktrees/...` before the canonical checkout for the same GitHub identity (`idea-foundry action=existing-identity-drift state=ACTIVE reasonCode=PATH_DRIFT`). This does not demote existing `ACTIVE` repositories and does not block sibling onboarding. Likely future fix is to exclude the developer/legacy `.worktrees` root from Fleet discovery, as production managed worktrees already are. Do not implement that fix in this closeout.

New Product bootstrap lifecycle observes canonical koki-agent-kit Fleet state read-only. For a trial at `FLEET_DISCOVERY_PENDING`, `scripts/new_product_fleet_observation.py` checks one matching registry identity and `local.path`, and only an observed `ACTIVE` state advances the same bootstrap trial to `INITIAL_ISSUE_READY` with an initial Issue draft. The next stop is the Human Issue Gate. Fleet ownership remains koki-agent-kit. This bridge does not create a GitHub Issue or add `agent:ready`.

Telegram Initial Issue Approval reuses the M8 decision model as `initial_issue_approval`. The normal human action is the existing Telegram APPROVE / REJECT button. APPROVE is bound to the canonical draft fingerprint and is the authority for one live Issue plus `agent:ready`. REJECT does not mutate GitHub or the consumer repository. Write approval remains the next Telegram gate.

## M8 Telegram Product Decisions

- [x] New Product candidate selection flow
- [x] Existing Product improvement selection flow
- [x] handoff approval text
- [x] repository creation approval text
- [x] traceable decision log
- [x] real Telegram interaction observed

M8 = DONE / FINAL GO. `scripts/product_decisions.py` implements the transport-independent decision model and append-only/idempotent replay behavior. `scripts/telegram_product_decisions.py` renders deterministic Telegram-safe prompts and normalizes untrusted text into the validated model. `scripts/m8_telegram_live_trial.py` provides the minimal operator live-trial bridge using fixed OpenClaw Telegram transport argv. Closeout/trial evidence is `docs/m8-telegram-product-decisions-trial.json`, with the decision log in `docs/m8-telegram-product-decisions-log.json` and live closeout in `docs/m8-telegram-product-decisions-live-closeout.json`.

Implementation write approval remains owned by koki-agent-kit. Candidate selection does not imply repository creation approval, handoff confirmation does not imply koki-agent-kit write approval, repository creation approval requires explicit repository identity, and the M8 adapter must not auto-add `agent:ready`.

### M8.1 Telegram Button Approval UX

- [x] inline Approve / Reject button rendering
- [x] compact callback contract (`m8:v1:<action>:<decision_id>`)
- [x] callback binding to pending decision context
- [x] replay and conflicting-click fail-closed behavior
- [x] text-response fallback retained
- [x] deterministic resolved-state message with no buttons
- [x] real button click observed

M8.1 LIVE BUTTON TRIAL PASS. A real Telegram inline approve click was observed for `DEC-M8-BUTTON-001`; local OpenClaw session evidence exposed raw callback value `m8:v1:approve:DEC-M8-BUTTON-001`. The callback was processed through `scripts/m8_telegram_live_trial.py`, resolved against pending decision context to `WORK-M8-BUTTON-001`, produced one effective approved `handoff_confirmation` decision, and appended to `docs/m8-telegram-product-decisions-log.json`. M8.1 is a UX hardening enhancement and does not reopen M8 FINAL GO. Callback data is untrusted and cannot supply target work item, repository identity, decision type, source run, implementation authority, sandbox, verification, Fleet state, branch/merge policy, protected paths, or Quality Gate policy.

## M9 Feedback Loop

- [x] ingest `agent:done` outcomes
- [x] link PRs to source ideas or improvements
- [x] capture accepted / not-selected / merged signals without strengthening not-selected into rejected
- [x] update knowledge base
- [x] feed learning into future discovery

M9 = DONE / FINAL GO. `scripts/portfolio_feedback.py` ingests local source-backed evidence from M5, M7, M4 human review, and M8 decision logs into normalized outcomes. It links BookShelf `EVO-001` to Issue #25, PR #26, merge SHA, and `agent:done`; links `IDEA-2026-003` / return-deadline-theater to Issue #2, PR #3, merge `cb57630`, and `agent:done`; preserves M8 handoff-decision signals; derives `docs/m9-portfolio-knowledge.json`; and emits read-only learning contexts for future New Product Discovery and Existing Product Evolution. M9 does not infer business success from implementation completion and does not grant implementation authority.

## Testing

- [x] schema validation tests
- [x] deterministic pipeline tests
- [x] adapter boundary tests
- [x] M3 schema validation tests
- [x] Existing Product Evolution tests
- [x] handoff adapter tests
- [x] bootstrapper tests
- [x] Fleet-ready repair operator tests
- [x] M8 product-decision tests
- [x] feedback-loop tests

## Security and Governance

- [x] direct main push prohibited by policy
- [x] OpenAI API / `OPENAI_API_KEY` not used by project workflow
- [x] Issue body is untrusted task context
- [x] Issue metadata is traceability-only
- [x] target product repositories are not modified directly
- [x] historical M3 evidence is preserved
- [x] GitHub branch protection recorded as infrastructure caveat (see Remaining infrastructure caveats)

## V1 Definition

- [x] New Product Discovery PoC reaches Go
- [x] Existing Product Evolution PoC reaches Go
- [x] common handoff creates valid GitHub Issues
- [x] at least one issue reaches `agent:done` through koki-agent-kit
- [x] traceability from idea or improvement ID to PR exists
- [x] no target product repository is modified directly by idea-foundry

idea-foundry V1 = COMPLETE according to the canonical criteria above.

## Historical numbering note for M8 / M9

Do not confuse current M8 / M9 with the 2026-07-29 draft where Project Bootstrapper was M9 and Feedback was M10. Project Bootstrapper is canonical M7 and is DONE / FINAL GO.

## References

- WHY / WHAT: `docs/PROJECT_PLAN.md`
- HOW / system boundary: `docs/ARCHITECTURE.md`
- M3 evaluation contract and history: `docs/POC_EVALUATION.md`
- operator commands: `docs/OPERATIONS.md`
- current snapshot: `docs/IMPLEMENTATION_SUMMARY.md`
- M7 final closeout: `docs/m7-final-closeout-return-deadline-theater.json`
- documentation sync audit: `docs/implementation-documentation-audit-20260823.md`
