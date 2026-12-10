# Operations

This document is the canonical operator procedure. Project philosophy belongs in `docs/PROJECT_PLAN.md`; architecture belongs in `docs/ARCHITECTURE.md`; M3 evaluation policy belongs in `docs/POC_EVALUATION.md`.

**New Product / new repository onboard (Telegram-only autonomous loop):** start with
`docs/STARTUP_KIT_NEW_PRODUCT_LOOP.md`. That startup kit is the checklist for host
daemons, Fleet ACTIVE, first Issue, and the “do not ask Cursor each step” operating model.

## Environment Setup

Python policy is 3.12. Development dependencies are tracked in `requirements-dev.txt`.

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

Trusted verification follows `.agent-kit.yml` and uses the worktree-local `.venv` when available.

## Implemented operator surface

Commands below exist in this repository. Do not invent automatic `agent:ready` commands. M9 feedback support is deterministic local evidence replay only.

### Final verification

```bash
./verify.sh
```

`./verify.sh` does not shell out to git. Run `git diff --check` separately when git is allowed. `datetime.utcnow()` DeprecationWarnings from Python 3.12 are not verification failures.

### Deterministic dry-run

These commands validate or render artifacts. They must not create GitHub repositories, Issues, Fleet state, or `agent:ready`.

| Command | What it does |
|---|---|
| `python3 scripts/validate_json.py --schema ... --document ...` | Schema validation |
| `python3 scripts/human_proposal_ingress.py --proposal <proposal.json> --output <candidate.json>` | Validate a human-authored Product Proposal, allocate a non-colliding `IDEA-YYYY-NNN`, and write a canonical candidate JSON. Does not select the product, approve a repository, create GitHub/Fleet state, or add `agent:ready`. |
| `python3 scripts/github_issue_adapter.py <handoff.json> --dry-run` | Issue draft JSON / Markdown. The CLI always dry-runs, even without `--dry-run`. |
| `python3 scripts/project_bootstrapper.py <new-project-handoff.json>` | Bootstrap plan. All external mutation flags false. |
| `python3 scripts/existing_product_evolution.py --run-id <id> --runs-root runs --input <existing-product.json>` | Deterministic Existing Product vertical slice with `FakeAgentAdapter`. |
| `python3 scripts/m5_e2e_trial.py` | Prints the recorded BookShelf EVO-001 trial package. Do not treat this as a new live run. |
| `python3 scripts/run_fleet_ready_repair.py <repair-plan.json> --dry-run` | Repair preflight and planned mutations only |
| `python3 scripts/m8_telegram_live_trial.py ... --send-only` | Send one fixed M8 product-decision prompt with inline Approve / Reject buttons through configured OpenClaw Telegram transport. Does not read secrets, mutate GitHub/Fleet, create Issues/repos, or add lifecycle labels. |
| `python3 -c 'from scripts.portfolio_feedback import build_m9_artifacts; ...'` | Regenerate M9 normalized outcomes / portfolio knowledge from committed local evidence. Read-only with respect to source evidence and target repositories. |
| `python3 scripts/production_v1_runner.py start ...` | Start a resumable Production V1 controlled-operation state file and stop at the next required human gate. Does not mutate GitHub, Fleet, Telegram, koki-agent-kit, or target repositories. |
| `python3 scripts/production_v1_runner.py status --state-file <state.json>` | Print the current Production V1 state or pending gate from a local state file. |
| `python3 scripts/production_v1_runner.py resume --state-file <state.json>` | Resume safe automatic state progression from local evidence already recorded in the state file. Does not duplicate decisions, Issues, repositories, labels, PRs, or feedback outcomes. |

Libraries without a CLI: `scripts/common_handoff.py`, `scripts/m7_candidate_promotion.py`, `scripts/new_product_poc.py`, `scripts/fleet_ready_repair.py`, `scripts/product_decisions.py`, `scripts/telegram_product_decisions.py`, and `scripts/portfolio_feedback.py`. Tests and M3 live runners import them.

### Human-authored Product Proposal ingress

Use this when a human already has a product proposal and M3 discovery would invent a different product. Do not overwrite historical M3 or M7 artifacts. Do not treat Markdown as the machine source of truth.

Default identity reservation (D-021) scans `docs/**/*.json` and `schemas/examples/**/*.json`, plus the registry file. Re-running the same proposal against the same `--output` is an idempotent no-op. A different proposal at the same output path fails closed. Do not hand-write `candidate_id`.

```bash
python3 scripts/human_proposal_ingress.py \
  --proposal schemas/examples/human-authored-product-proposal.valid.json \
  --output /tmp/idea-foundry-human-proposal-candidate.json \
  --registry /tmp/idea-foundry-candidate-registry.json
```

Validate with `schemas/human-authored-product-proposal.schema.json` and `schemas/human-authored-new-product-candidate.schema.json`. The emitted candidate has `source_track = human-authored-product-proposal`, `bootstrap_eligible = false`, pending product selection, and no repository / `agent:ready` authority. Pass it to existing candidate selection through `build_human_authored_candidate_review_packet()`; product definition, Common Handoff, live bootstrap, and Issue Ready remain later gates.

### Controlled mutation

These commands can change GitHub, the local filesystem, or a trial repository. They fail closed. They must not run automatically.

| Command | Mutation |
|---|---|
| `python3 scripts/run_live_project_bootstrap.py <approved-trial.json>` | Creates the approved GitHub repository, local scaffold, initial commit/push, then Fleet discovery handoff. Used for the completed M7 trial; re-running that same trial must fail closed because the repository already exists. |
| `python3 scripts/run_fleet_ready_repair.py <repair-plan.json>` | Upgrades an already-created three-file scaffold. Live repair for `return-deadline-theater` already merged as PR #1; do not re-run unless a new approved repair is required. |

Live GitHub Issue creation is an injected function in `scripts/github_issue_adapter.py` (`explicit_live=True` + `create_issue`). There is no implemented CLI flag that creates an Issue.

### Human approval

Not commands. Required human gates:

- product selection / product definition
- repository creation approval
- Issue confirmation and first `agent:ready`
- koki-agent-kit Telegram write approval
- PR review / merge

M8 product-decision evidence can be captured through the library adapter, but the adapter must not mutate Telegram, GitHub, Fleet, target repositories, lifecycle labels, sandbox policy, verification policy, or Quality Gate policy. A candidate-selection decision is separate from repository approval, and handoff confirmation is separate from koki-agent-kit write approval.

M8.1 button callbacks use the compact `m8:v1:<action>:<decision_id>` contract. Treat callback data as untrusted and resolve it only against the pending decision context. Do not accept repository, work item, policy, Fleet, Issue, branch, merge, or implementation fields from callback content.

M9 feedback artifacts are advisory product memory. They must not mutate GitHub, Fleet, target repositories, lifecycle labels, sandbox policy, verification policy, branch/merge policy, protected paths, or Quality Gate policy.

Production V1 touchpoint records are measurement evidence. They do not grant product, repository, implementation, Fleet, write, or merge authority.

### Fleet authorization

Fleet discovery, onboarding, and `ACTIVE` are koki-agent-kit operations. idea-foundry must not self-declare `ACTIVE`. Repository existence is not authorization.

## Production V1 Controlled Operation

Production V1 uses `scripts/production_v1_runner.py` as the state-machine entrypoint. Autonomous Resume Phase 1 adds `scripts/production_v1_supervisor.py` as a bounded persistent continuation supervisor around that runner. Continuous Loop Phase 2 adds bounded next-candidate preparation to the same supervisor when no active run exists.

Example existing-project start:

```bash
python3 scripts/production_v1_runner.py start \
  --run-id production-v1-existing-example \
  --run-type existing-project \
  --work-item-id WORK-ID \
  --repository owner/repo \
  --proposal-id EVO-ID \
  --state-file /tmp/idea-foundry-production-v1-state.json
```

Example new-project start:

```bash
python3 scripts/production_v1_runner.py start \
  --run-id production-v1-new-example \
  --run-type new-project \
  --work-item-id WORK-ID \
  --repository owner/new-repo \
  --candidate-id IDEA-ID \
  --product-id IDEA-ID \
  --product-definition-required \
  --state-file /tmp/idea-foundry-production-v1-state.json
```

The runner will report the next required human action or external wait. It does not send Telegram messages by itself; product decisions should use the existing M8/M8.1 OpenClaw Telegram button boundary where a live decision is required. It does not create GitHub Issues or add `agent:ready`; those remain explicit human/operator boundaries. It does not call koki-agent-kit private internals; Fleet and implementation state are observed through external evidence.

Supervisor UX:

```bash
python3 scripts/production_v1_supervisor.py start
python3 scripts/production_v1_supervisor.py status
python3 scripts/production_v1_supervisor.py stop
```

Use `--run-id <run_id>` only for explicit debugging when more than one non-terminal Production V1 state exists; the persistent LaunchAgent does not pin a historical run id. `status` reports running/stopped, active run id, repository, current state, pending human gate, last trusted event, last transition, and Issue/PR identity where known. The supervisor has continuation authority only: it can consume exact persisted decision evidence, observe exact Issue + `agent:ready`, observe koki-agent-kit lifecycle/write approval, reconcile a merged approved PR through `agent:done` and M9 feedback, and prepare one next existing-product candidate after a completed run. It cannot choose a product, create `agent:ready`, approve writes, approve merge, mutate Fleet, or modify target repositories.

Handoff to koki-agent-kit is not implementation. After Issue Ready, the run waits in `AGENT_READY` (pending gate `agent_kit_pickup`) until there is kit-owned evidence. The evidence is an Issue label from the kit lifecycle (`agent:running`, `agent:analyzed`, `agent:write-approved`, `agent:implementing`, `agent:pr-open`, `agent:done`) or an open/merged PR. Only then does it move to `IMPLEMENTATION_RUNNING`. When the Issue is observed with labels, `agent:ready` alone never counts, even if an older kit write-claim observation said implementation was running. If kit stops the Issue with `agent:blocked` or `agent:failed` before a PR exists, the run moves from `AGENT_READY` or `IMPLEMENTATION_RUNNING` to the non-terminal `AGENT_BLOCKED` (pending gate `agent_kit_recovery`). Recovery stays in koki-agent-kit; idea-foundry never relabels the Issue. Once the stop label is gone (for example a human re-applies `agent:ready`), the run returns to `AGENT_READY`, and it moves on to `IMPLEMENTATION_RUNNING` on the next kit evidence. These rules apply to every Production V1 repository. Existing run files are not migrated; they follow the rules on their next supervisor tick.

Run ids are deterministic (completion feedback runs are `cfb-<product>-i<issue>`), so a run whose state file was lost can be recreated under the same id. Issue Ready decisions observed before the current run's `created_at` belong to the earlier instance and never authorize the recreated run. If such an earlier decision approved Issue creation and the recreated run has no GitHub Issue of its own, the supervisor blocks the run (`run id reused: …`) instead of creating a duplicate Issue. Product decisions are not filtered by time, because their `observed_at` can be inherited from the prompt context. Issue Ready never re-applies `agent:ready` to an Issue for the same work item that is already `agent:done`. Completion feedback treats a completion as already consumed when a decision is recorded against its run id in the Issue Ready or product decision log, even if `completion-feedback-consumptions.json` was lost; it backfills the consumption record instead of creating a new run or sending a new card. A failure while executing Issue Ready is reported as that run's supervision failure and does not stop the supervisor loop for other runs.

Continuous-loop durable state lives in `production-v1-continuous-loop-state.json` in the runtime state root (see "Runtime state root"). Operational states are `IDLE`, `PREPARING_NEXT_RUN`, `WAITING_PRODUCT_DECISION`, `ACTIVE_RUN`, `COOLDOWN`, `BLOCKED`, `PAUSE_REQUESTED`, and `PAUSED`. A pending decision suppresses candidate regeneration across restarts. Rejected candidates are recorded as `rejected`; M9 `not-selected` proposals remain eligible unless later rejected or implemented. Candidate attempts are bounded and enter `COOLDOWN` after the configured limit.

### Runtime state root

Rule: mutable Production V1 runtime state must never be stored inside the git working tree.

Runtime state lives in one directory outside git, resolved in this order:

1. `$IDEA_FOUNDRY_STATE_ROOT/production-v1`
2. `$XDG_STATE_HOME/idea-foundry/production-v1`
3. `~/.local/state/idea-foundry/production-v1` (the Mac mini default; matches `~/.local/state/koki-agent-kit`)

`python3 scripts/runtime_state.py where` prints the resolved directory. File names are unchanged from the old `docs/` layout, so every reader keeps using `<state dir>/<name>`. The directory holds:

| Runtime state | Files |
| --- | --- |
| Run state | `production-v1-run-*-state.json` |
| Pending gates | `production-v1-current-pending-*-context.json`, `*-pending-decision-context.json`, `*-product-decision-prompt.json`, `*-issue-ready-prompt.json`, callback outputs |
| Decision logs | `m8-telegram-product-decisions-log.json`, `production-v1-issue-ready-decisions-log.json`, invalidations, scope supersessions |
| Ledgers | notification ledger, off-path recovery ledger, `completion-feedback-consumptions.json` |
| Completion receipts | `completion-feedback-<product>-issue-<n>.json` (ref `state:<name>`) |
| Per-run Issue artifacts | `run-artifacts/<product>/<run_id>/{common-handoff.json,issue-draft.json,issue-preview.md}` (ref `state:run-artifacts/...`) |
| Loop bookkeeping | continuous-loop state, pre-implementation reviews, replenished opportunities |
| Migration audit | `migrations/legacy-docs-manifest.json`, `migrations/legacy-docs-migration-log.jsonl`, `state-layout.json` |

`scripts/runtime_state.py` owns the list (`RUNTIME_STATE_PATTERNS`). `docs/` keeps the tracked Product Goal, proposals, Product Definitions, historical Common Handoffs and Issue drafts, closeouts and other immutable design or audit artifacts. Run state refers to those artifacts as `docs/<name>`. The M9 learning files (`docs/m9-*.json`) stay in `docs/` as regenerable derived artifacts.

Generated per-run artifacts are runtime state, keyed by canonical product and run identity so that two runs with the same suffix never collide. Run state refers to them as `state:<path>`, resolved against the state root. This covers completion receipts and the Common Handoff, Issue draft and preview that the supervisor prepares at the Issue gates. A fresh clone plus the state root is enough to continue a slice chain (S2 → receipt → Completion Feedback → S3). An in-flight run whose `artifact_refs` still point at `docs/` is moved on the next supervisor tick: identical artifacts are written to the state root, the refs are rewritten, the superseded `docs/` refs are dropped from `source_artifact_refs`, and the run state and gate are left unchanged. A legacy `docs/completion-feedback-*-issue-*.json` ref resolves to the migrated state copy, so the docs copy is never read. Some runs have already passed the Issue gates but still read generated artifacts through `docs/production-v1-run-*-{common-handoff.json,issue-draft.json,issue-preview.md}` refs. For non-terminal runs, and for runs with recorded slice `lineage`, the startup migration copies those artifacts to `legacy-docs/<name>` with the same hash, reread, manifest and fail-closed rules. From then on the `legacy-docs/` copy wins over the docs file. Historical terminal runs keep reading their tracked docs files.

Durability and permissions:

- Every runtime write goes through `atomic_write_json`: a unique temp file in the same directory, `fsync`, `rename`, then a directory `fsync`. An interrupted write leaves the previous file intact.
- Files are `0600`. The state root and `production-v1/` are `0700`.
- No secrets are stored; the same redaction rules as the ledgers apply.
- The canonical root must be outside every git working tree; startup fails otherwise.
- If `XDG_STATE_HOME` would select a different root than an already-initialized `~/.local/state/idea-foundry`, startup fails. Set `IDEA_FOUNDRY_STATE_ROOT` explicitly in that case.

Single writer, deprecated `docs/` alias:

- `--state-dir docs` (or the absolute repository `docs/` path) is a deprecated alias for the canonical root. So are the `docs/...` file paths that koki-agent-kit passes to `m8_callback_ingress.py`, and older ledger or loop records that embed absolute `docs/` paths.
- The writer refuses to write a runtime-state file into the repository `docs/` directory (`LegacyStateWriteError`). There is no dual-write.

Migration from `docs/`:

- The supervisor, `m8_callback_ingress.py`, and the non-dry-run CLIs run the migration at startup, under a lock in the state root.
- Per legacy file:
  - validate it (JSON; run state needs `run_id` and `state`)
  - hash it and compare with the destination (missing / byte-identical / semantically equivalent JSON)
  - copy it atomically and re-read it to verify the hash
  - record it in the manifest and the migration log
- If any destination exists with different content, or a legacy file is invalid, nothing is copied and startup fails closed (`legacy runtime state migration blocked`). Destinations are never overwritten.
- Legacy files are copied, never moved or deleted. They remain as frozen evidence.
- After a file is migrated, the canonical copy is authoritative. A later change to the legacy copy (branch switch, `git checkout`, or a stale writer) is recorded as `legacy-diverged` and ignored. It is never read again and never overrides newer state.

```bash
python3 scripts/runtime_state.py migrate --dry-run   # plan only; writes nothing
python3 scripts/runtime_state.py migrate             # explicit migration (also runs at startup)
python3 scripts/runtime_state.py snapshot            # per-file sha256 + run semantics (no decision payloads)
```

Backup and recovery:

- Stop the supervisor before copying the state root: `launchctl bootout gui/$(id -u)/com.koki.idea-foundry.production-v1-supervisor`.
- Back up with `cp -Rp ~/.local/state/idea-foundry <backup>`.
- Compare `runtime_state.py snapshot` output before and after any maintenance.
- To restore, stop the supervisor, copy the backup back, then start the supervisor again.
- Never hand-edit run state JSON.

### Completion Feedback lineage

Rule: **Completion Feedback must resolve lineage from canonical IDs, not human-readable titles.**

Every Production V1 run carries its lineage explicitly: `run_id`, `product_id`, `proposal_id`, `work_item_id`, `repository`, the Common Handoff it created (`artifact_refs.common_handoff`), the handoffs it was derived from (`source_artifact_refs`), and the GitHub binding in `external_identities` (`github_issue_number`, `pull_request_number`). Downstream steps read these fields and never re-guess them.

`scripts/completion_feedback_bridge.py` (`resolve_completion_lineage`) resolves a completed Issue in this order:

1. Completed Issue (`repository` + Issue number, plus the Issue's Traceability block).
2. Run lineage: the run whose `external_identities` bind that repository and Issue number. If more than one run does, the result is `LINEAGE_AMBIGUOUS`.
3. Work item: the run's `work_item_id`, cross-checked against the Issue's `work_item_id`, `source_run`, `product_id` and `proposal_id`, and against the merged PR number. Any mismatch is `LINEAGE_CONFLICT`.
4. Handoff identity: the run's `artifact_refs.common_handoff`. A missing file is `LINEAGE_HANDOFF_MISSING`; the bridge never globs for a look-alike. When the slice has no remaining acceptance criteria, the next slice comes from the run's single parent handoff in `source_artifact_refs`.
5. Product / Proposal from the run and handoff.
6. Generate the feedback and next-slice Product Decision.

Handoff identity is `handoff_id` when the artifact has one. Otherwise it is `HO-` plus a hash of `product_id`, `proposal_id`, `work_item_id`, `source_run` and the repository-relative artifact path. A goal handoff and its slice handoffs share every other canonical id, so the path is part of the identity. The title is never used. `issue_scope` (acceptance-criteria count and sha256) records which slice the Issue implemented. A completion run records where it came from in `run.lineage` (`parent_run_id`, `parent_handoff_ref`, `parent_handoff_id`, `source_issue_number`, `source_pull_request_number`), and the receipt carries the same lineage summary.

Legacy completions with no bound run are reconciled from explicit evidence only, in this priority: run state, explicit external identities, explicit work item (`work_item_id` matches exactly one Common Handoff), explicit proposal (`proposal_id` matches exactly one). GitHub traceability alone is not enough. More than one match, or no match, is `LEGACY_LINEAGE_AMBIGUOUS` and stops. The legacy product-foundation fallback must also converge on exactly one handoff; there is no human-authored or acceptance-criteria-count tie-break.

Next-slice selection, after the completed Issue's own handoff has no remaining acceptance criteria:

- If the run's lineage references exactly one Product Goal (`artifact_kind: existing-project-product-goal`) with ordered `implementation_slices`, the next slice is the first slice ordered after the completed one. The completed slice is `run.lineage.slice.slice_id` for completion runs, or the goal's `issue_scope.slice_id` when the goal's `goal_id` equals the run's `proposal_id`. The proposal carries `slice` (`slice_id`, `order`, `name`, `goal_id`, `product_goal_ref`), and the completion run records it in `run.lineage.slice`, so the following completion continues from it. Later slices are listed as out of scope. When no slice follows, the result is `product_complete`, or `dependency_blocked` if unverified external dependencies remain.
- Several goals, repeated or missing `slice_id`/`order`, an unknown completed slice, or a slice without a summary is `NEXT_SLICE_SOURCE_AMBIGUOUS`. A missing `docs/*.json` artifact referenced by the run is `LINEAGE_HANDOFF_MISSING`; the bridge never falls back to a different source.
- Without a Product Goal, the next slice comes from the run's single parent handoff, as before.

Decision identity (`scripts/decision_identity.py`): decision ids never contain display text. Each acceptance criterion gets a canonical key: an explicit safe `criterion_id` if the artifact has one, the legacy `ACn Label:` prefix (kept so recorded ids such as `DEC-CFB-IDEA-2026-002-1-AC1-Discovery` do not change), or `C<ordinal>-<digest>` derived from the handoff identity, the ordinal and the normalized text. Product Goal slices use their `slice_id`. `build_decision_id` joins canonical components (`DEC-CFB-<product>-<issue>-<criterion key>`) and, if they are not machine-safe or exceed the callback budget, appends a digest of the canonical input. Plain English or Japanese sentences, punctuation, emoji and long criteria are all supported; the callback validator is unchanged.

A lineage failure is fail closed. Nothing is persisted, no run is created, no card is sent, and no Issue is ever created. The bridge CLI prints `{"result": "BLOCKED", "reason_code": ..., "evidence": ...}` and exits 2. The off-path watcher records one `completion_feedback_blocked` entry per Issue and reason code (`cfb-blocked:<repo>#<n>:<code>`), then retries resolution read-only on later ticks, so a block clears by itself once the evidence becomes unambiguous.

Completion Feedback hold: an operator can pause Completion Feedback without touching run state. While held, the watcher skips the bridge and the bridge refuses non-dry runs (`result: held`). Dry-run previews still work. The hold file is `production-v1-completion-feedback-hold.json` in the runtime state root, and an unreadable hold file counts as held.

```bash
python3 scripts/completion_feedback_hold.py hold --reason "maintenance"
python3 scripts/completion_feedback_hold.py status
python3 scripts/completion_feedback_hold.py release
python3 scripts/completion_feedback_bridge.py --repository <owner/repo> --issue <n> --dry-run   # lineage preview / BLOCKED evidence
```

### Operator Pause / Maintenance Window

Generic operator pause parks the continuous product loop without approving/rejecting work or mutating Fleet/Telegram authority.

```text
RUNNING
  → pause requested
  → PAUSE_REQUESTED (pending Product Decision frozen; no Approve/Reject auto-applied)
  → pending gate deferred (optional explicit DEFER) or cleared
  → PAUSED
  → maintenance (e.g. Discord Human Decision Transport migration)
  → resume (resume_token)
  → IDLE
  → next supervisor tick resumes normal candidate generation
```

While `PAUSE_REQUESTED` / `PAUSED`:

- no new candidate allocation
- no `_prepare_next_run`
- no automatic next run / Product or Issue Ready auto-send
- existing evidence, GitHub, Fleet, and Telegram authority are left intact
- reconciliation of already-recorded decisions remains possible
- Human Decision delivery maintenance continues: an already-delivered pending decision is kept actionable (Discord component-expiry redelivery, reissue after an authority transport change); it never creates, consumes, or wakes a decision

### Human Decision delivery lifecycle (Discord)

Discord buttons stop working when the OpenClaw component registry entry expires (`channels.discord.agentComponents.ttlMs`, default 30 minutes, max 24 hours). Component expiry is not decision expiry. Each supervisor tick (also while paused, never generating a product run):

- Product Decision: `maintain_pending_decision_delivery` checks the loop's pending decision
- Issue Ready: `maybe_send_issue_ready_prompt` checks each `WAITING_AGENT_READY_CONFIRMATION` run

When the active Discord card is within 10 minutes of its recorded `expires_at` (or past it), the same canonical decision (same callback payloads) is sent as a fresh card. Only after that send succeeds is the old ledger record closed as `superseded` or `expired`; a pending card that never became the bound delivery (crash between send and gate update) is closed as `abandoned`. Exactly one Discord card per decision is `active`; clicks on any other card return `stale-delivery` without mutation. Discord ledger records carry `delivery.attempt`, `state`, `created_at`, `expires_at`, `component_ttl_ms`, `fingerprint` (digest of the callback values) and `prompt_path`; no secrets. Recorded (answered, deferred, rejected) decisions are never redelivered. Telegram cards have no component expiry and are unaffected.

Authority transport changes reissue every pending decision on the new transport with the same canonical decision identity; the old card is closed as `superseded` (`replaced_transport_migration`) and is rejected by the authority gate:

- loop Product Decision and Issue Ready: as above
- completion-feedback Product Decisions: `reconcile_pending_product_decisions` (supervisor tick), only while the run is still `WAITING_PRODUCT_DECISION` for that decision id and no decision is recorded
- off-path recovery decisions: reissued by the recovery watcher while the incident is still observed (a resolved incident's card is not resent)

Without an authority change nothing is resent. The Telegram target (`IDEA_FOUNDRY_TELEGRAM_TARGET` or the single `channels.telegram.allowFrom` entry) is required only while Telegram is the authority; under Discord authority the idea-foundry Fleet route (`repoKey` `idea-foundry`, ACTIVE, unshared `discordChannelId`) and the authority file's guild/allowlist are required instead. idea-foundry sends no operational (non-decision) notifications through OpenClaw; supervisor status lines go to its log only.

#### Discord card language (ja-JP)

Discord decision cards are shown in Japanese by `scripts/discord_presentation.py`. It runs only inside `send_discord_decision_prompt`, right before the Discord send:

- **Buttons:** relabeled from their callback value, with the value, style and layout unchanged.
  - Product: `✅ 承認` / `❌ 却下` / `⏸ 保留`.
  - Issue Ready: `✅ Issue作成を承認` / `❌ 却下` / `♻️ 重複として記録` / `⏸ 保留`.
  - Recovery: `✅ 復旧を承認` / `❌ 中止`.
  - Completion feedback: `✅ 次へ進む` / `❌ 却下` / `⏸ 保留`.
- **Template text:** known template labels and sentences become Japanese.
- **Canonical values:** decision ids, run ids, enums, reason codes and repositories stay as they are, shown in code formatting.
- **Free text:** proposal titles, objectives, risks, acceptance criteria and out-of-scope items are shown verbatim and are never machine-translated. Lines under a section heading stay verbatim up to the next blank line, even if they look like `Label: value`.
- **Continuous-loop Product Decision:** also gets the proposal facts from its trusted `decision_context`. The facts only use the room the canonical text leaves within the 2000-character limit, so decision ids and safety lines are never truncated away.
- **Unchanged:** the canonical prompt, prompt artifacts, the delivery fingerprint (callback values only) and the Telegram rendering.
- **Fallback:** if rendering fails, the canonical English card is sent. Presentation never blocks, consumes or changes a decision.

Rule: new Discord human-facing text goes through this presenter, which mirrors koki-agent-kit `scripts/human-decision-transport/discord-presenter.mjs`. Do not hard-code Discord wording in producers.

Pause fields on loop state (`operator_pause`): `requested`, `requested_at`, `reason`, `paused_at`, `resume_token`, `paused_by`. Pause is durable across process restart.

Explicit **DEFER** is available on Product Decision and Issue Ready (not Write/Merge). Semantics:

| Result | Effect |
| --- | --- |
| APPROVE / selected / ready | start bounded work path |
| REJECT | candidate rejected; next bounded candidate may follow |
| DEFER | park without denying the candidate; no Issue; no `agent:ready`; no next candidate; loop enters `PAUSED` |

```bash
PYTHONPATH=. python3 -m scripts.production_v1_continuous_loop pause --reason discord-migration-window --paused-by operator
PYTHONPATH=. python3 -m scripts.production_v1_continuous_loop status
PYTHONPATH=. python3 -m scripts.production_v1_continuous_loop resume --resume-token <token>
```

Live Write Approval (kit) is out of scope for DEFER; if a live Write remains during pause it stays a cutover blocker until resolved separately.

Mac mini LaunchAgent template:

```bash
cp ops/launchagents/com.koki.idea-foundry.production-v1-supervisor.plist ~/Library/LaunchAgents/
launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.koki.idea-foundry.production-v1-supervisor.plist
launchctl print gui/$(id -u)/com.koki.idea-foundry.production-v1-supervisor
```

The template is checked in for operator review. It requires no root privileges, contains no secrets, and is not auto-installed by this repository. **`KeepAlive` must be `true`** so Product/Issue Ready decisions keep advancing without a Cursor session. See `docs/STARTUP_KIT_NEW_PRODUCT_LOOP.md` §1.

Preflight evidence is `docs/production-v1-controlled-operation-preflight.json`; Autonomous Resume Phase 1 preflight evidence is `docs/production-v1-autonomous-resume-preflight.json`. The immutable successful production record for the first new real controlled lifecycle is `docs/production-v1-run-002-closeout.json`: Run #002 independently reproduced the Run #001 normal path with 4 actual human touchpoints, terminal `agent:done`, and M9 feedback ingestion. The immutable Autonomous Resume Phase 1 live closeout is `docs/production-v1-autonomous-resume-live-closeout.json`: Run #003 completed through Issue #31, PR #32, merge `91c3b0cdf24318cb4376f8cac06019e809a95c80`, terminal `agent:done`, and final state `COMPLETE` with 0 manual Codex resume / continue / reconcile actions after initial start.

Phase 2 preflight evidence is `docs/production-v1-continuous-loop-preflight.json`. It may be `READY_FOR_LIVE_LOOP` or `BLOCKED`; do not mark PASS until a real new Production V1 run reaches `COMPLETE` and the system itself creates/presents the following candidate without manual Codex intervention.

### Off-path recovery watcher

`scripts/production_v1_offpath_recovery.py` runs inside each Production V1 supervisor tick. It observes daemon/scanner health, continuous-loop BLOCKED states, unconsumed completion feedback, and invalidated merge approvals. Auto-recoverable conditions perform one idempotent recovery (scanner restart, identity-block clear, completion-feedback re-kick, scanner kick for fresh Merge Approval). Human-required conditions send exactly one Telegram recovery decision (`continuous_loop_recovery`) with 再照合 / 停止 and then stop. Normal `WAITING_HUMAN_*` / delivered pending Telegram decisions are healthy no-ops.

```bash
PYTHONPATH=. python3 -m scripts.production_v1_offpath_recovery --dry-run
PYTHONPATH=. python3 -m scripts.production_v1_offpath_recovery --apply --send-telegram
```

BookShelf continuous-loop candidate generation remains BookShelf-scoped. Non-BookShelf COMPLETE runs are deferred to the generic completion-feedback path instead of BLOCKING the BookShelf loop with a misleading identity error.

### Recovery / repair

The only implemented idea-foundry repair command is `scripts/run_fleet_ready_repair.py` for the trusted bootstrap consumer files. Product-application recovery remains koki-agent-kit.

### Historical live evaluation runners

These exist and must not overwrite recorded M3 artifacts:

- `scripts/run_m3_live_pilot.py`
- `scripts/run_m3_live_evaluation.py`

M3 FINAL = GO (`m3-final-2026-08-13-001`). Any later evaluation needs a new `run_id`. See `docs/POC_EVALUATION.md`.

## Standard Verification

Run before claiming documentation, schema, or code changes are complete:

```bash
./verify.sh
```

For targeted schema validation:

```bash
python3 scripts/validate_json.py \
  --schema schemas/idea.schema.json \
  --document schemas/examples/idea.valid.json
```

Schema changes must update examples and tests in the same change.

## GitHub Issue Draft Preview

Render a validated Common Handoff package into a deterministic GitHub Issue draft without mutating GitHub:

```bash
python3 scripts/github_issue_adapter.py \
  schemas/examples/common-handoff.existing-project.valid.json \
  --dry-run \
  --output /tmp/idea-foundry-issue-draft.json \
  --markdown-preview /tmp/idea-foundry-issue-preview.md
```

This preview command must not create a target repository Issue and must not add `agent:ready` or other agent lifecycle labels. Omitting `--dry-run` does not enable mutation; `scripts/github_issue_adapter.py` CLI always calls the adapter with `dry_run=True`.

## Existing Product Evolution Dry Run

Run the deterministic vertical slice with the FakeAgentAdapter. This does not call Codex, mutate GitHub, or write the target product repository:

```bash
python3 scripts/existing_product_evolution.py \
  --run-id evo-dry-run-local \
  --runs-root runs \
  --input schemas/examples/existing-product.valid.json
```

## New Project Bootstrap Dry Run

Render a validated `new-project` Common Handoff into a deterministic bootstrap plan without creating a GitHub repository, local product directory, scaffold files, Fleet state, or implementation Issue:

```bash
python3 scripts/project_bootstrapper.py \
  schemas/examples/common-handoff.new-project.valid.json \
  --output /tmp/idea-foundry-bootstrap-plan.json
```

The dry-run plan uses `/Users/example/workplaces` as the trusted project root by default. The handoff content cannot override agent-kit model, sandbox, verification, branch, merge, protected-path, credential, or Fleet authorization policy.

Trusted new-project scaffold files are:

- `README.md`
- `.gitignore`
- `.agent-kit.yml`
- `AGENTS.md`
- `verify.sh`

`AGENTS.md`, `.agent-kit.yml`, and `verify.sh` are trusted policy files. Product or Common Handoff text cannot supply or replace them. The bootstrapper quotes glob scalars in `.agent-kit.yml` for the koki-agent-kit YAML parser and includes doctor-required `packageManager`, `writablePaths`, and `limits`. Brand-new repository bootstrap sets local `origin/HEAD` to `origin/main` after the initial push. Fleet onboarding still owns lifecycle labels, Fleet Registry, and ACTIVE authorization.

The existing M7 trial repository `kyamada1928/return-deadline-theater` was originally created from the earlier three-file scaffold. A prepared repair plan remains historically recorded at `docs/m7-3c-return-deadline-theater-fleet-ready-repair-plan.json` with status `PREPARED_NOT_EXECUTED`. Operator-boundary evidence remains `docs/m7-3d-return-deadline-theater-fleet-ready-repair-operator.json` with status `OPERATOR_READY_NOT_EXECUTED`. Those historical artifacts must not be rewritten. The live repair was later executed on `chore/fleet-ready-bootstrap-repair` (`a860ff4`) and merged via PR #1 as `70aa1e5`. Final closeout evidence is `docs/m7-final-closeout-return-deadline-theater.json`.

New-product bootstraps now generate the Fleet-ready scaffold directly. The repair command remains the operator-only upgrade path for an already-created three-file scaffold. This command must not run automatically. Preview first:

```bash
python3 scripts/run_fleet_ready_repair.py \
  docs/m7-3c-return-deadline-theater-fleet-ready-repair-plan.json \
  --dry-run
```

Dry-run runs fail-closed preflight and prints planned mutations only. It does not change consumer files, create a git branch, commit, push, mutate GitHub, or mutate Fleet registry.

Live mutation of an already-created three-file scaffold, when that repair is still required:

```bash
python3 scripts/run_fleet_ready_repair.py \
  docs/m7-3c-return-deadline-theater-fleet-ready-repair-plan.json
```

Before any live repair, the command fails closed unless all of the following are true:

1. Repository identity is exactly `kyamada1928/return-deadline-theater`.
2. Local path is exactly `/Users/example/workplaces/return-deadline-theater`.
3. `origin` matches the approved GitHub repository.
4. Current branch is `main`.
5. Bootstrap commit `f8d8438` is in current `HEAD` ancestry.
6. Working tree is clean.
7. Target files have not been unexpectedly modified.
8. The prepared repair plan still matches the current trusted Fleet-ready bootstrap contract.

If any condition is uncertain, the command blocks. It does not `git reset`, `git clean`, `git stash`, overwrite unknown user changes, or repair unexpected drift automatically.

Approved live repair behavior:

1. Confirm clean `main`.
2. Create dedicated repair branch `chore/fleet-ready-bootstrap-repair`. If that branch already exists, block; do not overwrite it.
3. Write only trusted bootstrapper templates for `AGENTS.md`, `.agent-kit.yml`, and executable `verify.sh`.
4. Canonicalize local `refs/remotes/origin/HEAD` to `origin/main` when unset.
5. Run the consumer `./verify.sh` before commit.
6. Commit only those approved files.
7. Push the repair branch. Do not push `main`, force-push, or merge automatically.

Human review and merge of the repair PR remain required. After merge, local `main` / `origin/HEAD` reconciliation is a separate safe operator step if needed. Product or Common Handoff text cannot override the trusted repair files. Repair does not grant Fleet `ACTIVE` and must not create the initial implementation Issue or add `agent:ready`.

## New Project Live Bootstrap Preparation

M7-2 prepared the live boundary. The bootstrapper can construct a resumable trial artifact from a validated dry-run plan, but any prepared artifact must stop at `PENDING_HUMAN_REPOSITORY_APPROVAL` until an operator approval is recorded. Do not use handoff prose, repository existence, repository name validity, or ambient GitHub authentication as approval evidence.

M7-3b added an explicit operator-only live mutation command. The completed M7 trial already used it for `kyamada1928/return-deadline-theater`. Do not re-run that same trial as if it were still pending. The command fails closed if the GitHub repository or local directory already exists.

This command must be run only by a human operator in a context that can access GitHub, write a new path under `/Users/example/workplaces`, and run git for a brand-new repository bootstrap exception:

```bash
python3 scripts/run_live_project_bootstrap.py \
  <approved-bootstrap-trial.json>
```

Historical M7 example (already executed; do not re-run as pending):

```bash
python3 scripts/run_live_project_bootstrap.py \
  docs/m7-3a3-return-deadline-theater-bootstrap-trial.json
```

The Live Bootstrap operator path is generic for an explicitly approved new-project identity. The historical RDT trial remains evidence, not runtime identity policy. The command reuses the approved trial artifact and fails closed immediately before mutation unless the artifact records an approved or blocked-retry trial state, explicit human repository approval for the exact owner/name and local path, matching candidate / repository / Common Handoff / local-path consistency across trial fields, no existing GitHub repository, no existing local target directory, and no already-recorded successful repository creation.

M7-3 controlled sequence:

1. Human approves repository creation and records explicit approval evidence.
2. Invoke the isolated GitHub repository creation boundary with the approved owner/name.
3. Validate the returned repository identity and URL against the approved plan.
4. Create the approved local directory beneath `/Users/example/workplaces`.
5. Write only the trusted Fleet-ready scaffold from the bootstrapper template (`README.md`, `.gitignore`, `.agent-kit.yml`, `AGENTS.md`, `verify.sh`).
6. Initialize git for the brand-new repository if required, establish `main`, create the initial commit, configure origin, push initial `main` under the bootstrap exception for a repository that did not previously exist, and set local `refs/remotes/origin/HEAD` to `origin/main`.
7. Begin Fleet discovery and onboarding only through koki-agent-kit supported authority.
8. Wait for trusted Fleet status to report `ACTIVE`.
9. Only after repository identity, local scaffold, source traceability, human repository approval, and Fleet `ACTIVE` are all present may the initial implementation Issue become eligible.

These are distinct authorizations:

- repository creation ≠ Fleet `ACTIVE`
- Fleet `ACTIVE` ≠ implementation authorization
- implementation Issue creation ≠ `agent:ready`

Do not direct-push to an already-managed product repository. Do not self-declare Fleet `ACTIVE`, mutate Fleet state from idea-foundry, create the initial implementation Issue before `ACTIVE`, or add `agent:ready` automatically.

## Proven New-Product Trial Path

The real M7 path completed on `kyamada1928/return-deadline-theater`. Use this sequence for future new-product trials. Closeout evidence is `docs/m7-final-closeout-return-deadline-theater.json`.

1. Complete human product definition when historical discovery evidence is insufficient.
2. Record explicit human candidate selection. Selection does not approve repository creation.
3. Record explicit human repository-creation approval for the exact owner/name and local path.
4. Run the operator-only live bootstrap command against the approved trial artifact.
5. Confirm the trusted Fleet-ready scaffold (`README.md`, `.gitignore`, `.agent-kit.yml`, `AGENTS.md`, `verify.sh`) and canonical `origin/HEAD`. If an already-created trial still has the historical three-file scaffold, use the operator-only repair path and human-merge the repair PR before onboarding.
6. Run Fleet discovery through koki-agent-kit. Repository existence is not authorization.
7. Run trusted Fleet onboarding through koki-agent-kit and wait for `ACTIVE`.
8. Create the initial implementation Issue only after trusted Fleet `ACTIVE`. Do not add `agent:ready` automatically.
9. After human confirmation of that Issue, add the first `agent:ready`.
10. Observe the normal koki-agent-kit lifecycle: analysis, Telegram write approval, Codex implementation, verification / Quality Gate, PR, human merge, terminal `agent:done`.

Do not create or activate an initial implementation Issue before trusted Fleet `ACTIVE`. Do not treat Fleet `ACTIVE` as permission to start Codex writes. The first `agent:ready` remains an explicit human gate.

Known follow-up, not an onboarding blocker: Fleet discovery can select `/Users/example/workplaces/.worktrees/...` before the canonical checkout for the same GitHub identity (`PATH_DRIFT`). This does not demote existing `ACTIVE` repositories and does not block sibling onboarding. Do not treat it as a reason to skip Fleet `ACTIVE` or to auto-add `agent:ready`.

## M5-3 BookShelf EVO-001 Operator Procedure

The completed traceability artifact is `docs/m5-e2e-trial-bookshelf-evo-001.json`. It is currently `AGENT_DONE` and records terminal evidence. Do not rerun the BookShelf EVO-001 lifecycle.

1. Generate or inspect the validated EVO-001 Common Handoff and Issue draft.

```bash
python3 scripts/m5_e2e_trial.py
```

2. Create the real `kyamada1928/BookShelf` GitHub Issue only through an explicit operator-triggered live mutation using the validated draft. The Issue must be created with no lifecycle labels.
3. Record the returned Issue number and URL in the compact M5-3 traceability artifact.
4. Inspect the created Issue content in GitHub. Treat the Issue body as untrusted task context.
5. Only after human confirmation, explicitly add `agent:ready` in GitHub.
6. Observe koki-agent-kit through the normal Fleet path. Do not invoke koki-agent-kit internal runners from idea-foundry.
7. Wait for Telegram write approval, implementation, verification, Local Quality Gate, PR creation, human PR review, and human merge.
8. Record PR identity, merge SHA, and observed terminal `agent:done` only when those facts are visible as evidence.

Do not auto-add `agent:ready`, auto-merge, directly edit BookShelf from idea-foundry, or infer terminal status before the full lifecycle is observed.

## New Product Discovery PoC Procedure

1. Choose a theme and constraints.
2. Create the brief.
3. Run Heretic, Cross-domain, Human Behavior, and Device Capability independently.
4. Merge and dedupe initial ideas.
5. Exclude the first 30 ideas from final selection.
6. Extract reusable parts.
7. Run Mutation only when at least one usable idea remains.
8. Run Cliche Review.
9. Run Productizer.
10. Produce Final 3.
11. Human selects a candidate.
12. Prepare Build Handoff.

## M3 Live-Agent Evaluation Procedure

M3 protocol details are canonical in `docs/POC_EVALUATION.md`.

The one-theme pilot (`m3-pilot-2026-08-03-007`) and the final three-theme evaluation (`m3-final-2026-08-13-001`) are complete. M3 FINAL = GO. Do not overwrite those historical run IDs. Any later evaluation must use a new `run_id` and is not part of M8. See `docs/POC_EVALUATION.md`.

## M3 Verification Checklist

After a final evaluation:

1. Confirm the run ID is distinct and not historical.
2. Confirm the three fixed themes ran in fixture order.
3. Confirm baseline and multi-agent outputs are recorded separately.
4. Confirm summary and comparison artifacts exist.
5. Validate comparison JSON against `schemas/m3-evaluation-run.schema.json`.
6. Record retries, failures, human intervention count, and schema status.
7. Keep raw transcripts and machine-specific paths local.
8. Do not overwrite `m3-final-2026-08-13-001` or claim a different final decision without a new `run_id`.

## Failure Handling

- If one ideation Agent fails or returns no usable ideas after bounded retry, continue only if other Agents produced usable ideas.
- If all ideation Agents fail or return no usable ideas, stop before Mutation, Cliche Review, and Productizer.
- Empty ideation arrays are unusable output.
- Do not fabricate ideas.
- Do not fall back to `FakeAgentAdapter` in live evaluation.
- Preserve failed or partial runs as evidence.
- Use a new run ID for reruns.

## Existing Product Handoff Flow

```text
idea-foundry
→ Development Handoff
→ Common Handoff
→ GitHub Issue draft preview
→ human-confirmed target repository Issue
→ human-approved agent:ready
→ Fleet Scanner
→ koki-agent-kit
→ analysis
→ Telegram write approval
→ implementation
→ verification
→ Local Quality Gate
→ draft PR
→ GitHub human review
→ Telegram human merge
→ agent:done
→ completion feedback bridge (M9 + next slice)
→ Telegram Product / Improvement Decision
```

Operator gates:

- Human selects the improvement.
- Target repository must be Fleet `ACTIVE`.
- Human confirms Issue content before `agent:ready`.
- koki-agent-kit handles write approval and implementation.
- After `agent:done` + merged PR, run `python3 -m scripts.completion_feedback_bridge --repository <owner/name> --issue <n> --send-telegram` once (or dry-run without `--send-telegram`). Do not create the next Issue until Telegram APPROVE.

## New Product Handoff Flow

```text
Productizer
→ Human selection
→ Build Handoff / human product definition when required
→ Common Handoff
→ human repository-creation approval
→ repository creation / Fleet-ready bootstrap
→ Fleet discovery
→ onboarding
→ Fleet ACTIVE
→ human-confirmed GitHub Issue
→ human-approved agent:ready
→ analysis
→ Telegram write approval
→ implementation
→ verification / Quality Gate
→ PR
→ human merge
→ agent:done
```

New repository creation requires human approval. Repository creation is not Fleet `ACTIVE`. Fleet `ACTIVE` is not implementation authorization. Do not create or activate an initial implementation Issue before the repository is Fleet `ACTIVE`. Do not turn Issue creation into automatic `agent:ready`.

After live bootstrap, the trial waits at `FLEET_DISCOVERY_PENDING`. Observation of canonical koki-agent-kit Fleet state is read-only:

```text
FLEET_DISCOVERY_PENDING
→ ACTIVE observed
→ Initial Issue Draft
→ Human Issue Gate
```

`scripts/new_product_fleet_observation.py` performs that observation for any bootstrapped new-product trial. It advances the bootstrap trial to `INITIAL_ISSUE_READY` only when repository identity, local path, and a single Fleet `ACTIVE` entry all match. The command writes only the trial and draft paths it is given. It does not mutate `~/.config/koki-agent-kit/fleet-registry.json`, create a live GitHub Issue, or add `agent:ready`. Human Issue approval remains required before any later Issue creation.

The target operating model is that a human's normal action is a Telegram decision:

```text
Product preparation
→ Telegram Product Approval
→ bootstrap / Fleet
→ Initial Issue Draft
→ Telegram Initial Issue Approval
→ live Issue + agent:ready
→ analysis
→ Telegram Write Approval
→ Codex / verification / PR
→ Telegram Merge Approval
→ feedback
```

`scripts/initial_issue_approval.py preview` only prints that Initial Issue decision. It does not send Telegram, create a GitHub Issue, or add `agent:ready`. A canonical Telegram APPROVE is the authority to create one Issue from the bound draft fingerprint and then add `agent:ready`. Telegram REJECT leaves the consumer repository unchanged. Write approval and merge approval stay later Telegram gates.

## Human Approval Points

- theme selection
- Final 3 candidate selection
- Build / Development Handoff confirmation
- new repository creation
- Telegram Initial Issue Approval, then live Issue creation / `agent:ready`
- koki-agent-kit Telegram write approval
- PR review and merge

## Operational Prohibitions

- Do not direct-push `main`.
- Do not overwrite historical M3 runs.
- Do not commit raw Codex transcripts or authentication state.
- Validation-failure evidence under `runs/<run-id>/*_ATTEMPT_*_INVALID_OUTPUT.txt` is local sanitized diagnosis only; do not commit secrets or auth state.
- Do not use `OPENAI_API_KEY` for this workflow.
- Do not modify target product repositories directly from idea-foundry.
- Do not run full three-theme evaluation except through `scripts/run_m3_live_evaluation.py`.
- Do not fabricate human scores or overwrite completed M3 evaluation artifacts.
