# Implementation-to-documentation audit

- **Date**: 2026-08-23
- **Repository**: `/Users/example/workplaces/idea-foundry`
- **Inspected HEAD**: `ca652e3` (`Merge pull request #88 from kyamada1928/chore/m7-final-closeout`)
- **Working branch**: `chore/docs-implementation-sync-20260823` (created from that HEAD; this audit's documentation edits are on this branch)
- **Scope**: documentation synchronization only. No M8/M9 implementation, no Fleet/GitHub/Telegram mutation, no historical evidence rewrite.

## Branches / PRs inspected

### Git state

- `git status`: on `chore/docs-implementation-sync-20260823`, later dirty with documentation files only.
- `git branch -vv`, `git branch -a`, `git branch -r --merged origin/main`, `git branch -r --no-merged origin/main`
- `git branch --merged origin/main`, `git branch --no-merged origin/main`
- `git log --graph --decorate --oneline --all`
- `gh pr list --state merged --limit 100`
- `gh pr list --state open --limit 100`
- `gh issue list --state all --limit 100`
- `gh api repos/kyamada1928/idea-foundry/branches/main/protection` → HTTP 403 (`Upgrade to GitHub Pro or make this repository public to enable this feature.`)
- `gh api repos/kyamada1928/idea-foundry/rulesets` → HTTP 403
- default branch: `main`; visibility: private

### Merged GitHub PRs (all)

No open PRs. Merged PRs observed:

| PR | Title / branch | Merged |
|---|---|---|
| 1 | docs: update product intelligence plan (`docs/product-intelligence-update`) | 2026-07-30 |
| 2 | chore: add agent-kit fleet onboarding config (`agent/fleet-onboarding`) | 2026-07-30 |
| 3 | fix: align Fleet onboarding contract (`agent/fleet-onboarding-config-fix`) | 2026-07-30 |
| 5 | chore: declare reproducible verification environment | 2026-07-30 |
| 6 | Agent implementation for issue #4 | 2026-07-30 |
| 8 | Agent implementation for issue #7 | 2026-07-30 |
| 10 | Agent implementation for issue #9 | 2026-07-31 |
| 12 | Agent implementation for issue #11 | 2026-07-31 |
| 14 | Agent implementation for issue #13 | 2026-07-31 |
| 16 | Agent implementation for issue #15 | 2026-07-31 |
| 18 | Agent implementation for issue #17 | 2026-07-31 |
| 20 | Agent implementation for issue #19 | 2026-07-31 |
| 22 | Agent implementation for issue #21 | 2026-07-31 |
| 24 | Agent implementation for issue #23 | 2026-07-31 |
| 26 | Agent implementation for issue #25 | 2026-07-31 |
| 29 | Agent implementation for issue #28 | 2026-08-02 |
| 30 | docs: reconcile Issue #28 M2 closeout | 2026-08-02 |
| 32 | Agent implementation for issue #31 (M3-1) | 2026-08-02 |
| 34 | Agent implementation for issue #33 (M3-2) | 2026-08-02 |
| 35 | docs: update project status from latest resources | 2026-08-02 |
| 37 | Agent implementation for issue #36 (M3-2) | 2026-08-02 |
| 39 | Agent implementation for issue #38 (M3-2a) | 2026-08-03 |
| 41 | Agent implementation for issue #40 (M3-2b) | 2026-08-05 |
| 43 | Agent implementation for issue #42 (M3-2c) | 2026-08-07 |
| 44 | docs: compress project documentation | 2026-08-07 |
| 45 | M3: align live ideation output with idea contract | 2026-08-08 |
| 46 | M3: prepare full three-theme live evaluation | 2026-08-13 |
| 47 | M3: finalize three-theme evaluation as GO | 2026-08-13 |
| 49 | Agent implementation for issue #48 (M4-1) | 2026-08-13 |
| 51 | Agent implementation for issue #50 (M4-2) | 2026-08-15 |
| 53 | Agent implementation for issue #52 (M4-3) | 2026-08-16 |
| 55 | Agent implementation for issue #54 (M4-4) | 2026-08-16 |
| 57 | Agent implementation for issue #56 (M4-5) | 2026-08-16 |
| 59 | Agent implementation for issue #58 (M4-6) | 2026-08-16 |
| 61 | Agent implementation for issue #60 (M5-1) | 2026-08-16 |
| 63 | Agent implementation for issue #62 (M5-2) | 2026-08-16 |
| 65 | Agent implementation for issue #64 (M5-3) | 2026-08-16 |
| 67 | Agent implementation for issue #66 (M5-3a) | 2026-08-17 |
| 68 | fix: clarify M5-3 agent:ready human confirmation wording | 2026-08-18 |
| 69 | fix: restore M5-3 source_work_item_id | 2026-08-18 |
| 71 | Agent implementation for issue #70 (M5-4) | 2026-08-18 |
| 73 | Agent implementation for issue #72 (M7-1) | 2026-08-20 |
| 75 | Agent implementation for issue #74 (M7-2) | 2026-08-20 |
| 77 | Agent implementation for issue #76 (M7-3a) | 2026-08-20 |
| 79 | Agent implementation for issue #78 (M7-3a2) | 2026-08-21 |
| 81 | Agent implementation for issue #80 (M7-3a3) | 2026-08-21 |
| 83 | Agent implementation for issue #82 (M7-3b) | 2026-08-21 |
| 85 | Agent implementation for issue #84 (M7-3b2) | 2026-08-21 |
| 86 | fix: read M7 operator Common Handoff from bootstrap plan | 2026-08-21 |
| 87 | feat: add operator-only Fleet-ready repair boundary (M7-3d; includes M7-3c scaffold contract) | 2026-08-23 |
| 88 | M7: final closeout for return-deadline-theater | 2026-08-23 |

PRs 4, 7, 9, 11, 13, 15, 17, 19, 21, 23, 25, 27, 28, 31, 33, 36, 38, 40, 42, 48, 50, 52, 54, 56, 58, 60, 62, 64, 66, 70, 72, 74, 76, 78, 80, 82, 84 were not present as open or merged PRs in `gh pr list --state all --limit 100`. Corresponding work landed under the even-numbered agent implementation PRs above.

### Unmerged branch findings

- `git branch -r --no-merged origin/main`: empty
- `git branch --no-merged origin/main`: empty
- All inspected local and remote topic branches are ancestors of `origin/main`.
- Local-only branches `chore/m0-repository-foundation`, `feature/m1a-data-contracts-agent-definitions`, and `feat/m7-3c-fleet-ready-scaffold` are merged ancestors, not unmerged work.
- Local `feat/m7-3d-fleet-ready-repair-operator` is one commit ahead of `origin/feat/m7-3d-fleet-ready-repair-operator` because it points at merge commit `5d9455b`, which is already on `origin/main`. No unique unmerged implementation.

No unmerged implementation of M8, M9, Telegram product decisions, or feedback-loop code was found.

## Implementation evidence used

Source / tests / scripts inspected:

- `scripts/new_product_poc.py`, `scripts/existing_product_evolution.py`
- `scripts/common_handoff.py`, `scripts/github_issue_adapter.py`, `scripts/m5_e2e_trial.py`
- `scripts/m7_candidate_promotion.py`, `scripts/project_bootstrapper.py`, `scripts/run_live_project_bootstrap.py`
- `scripts/fleet_ready_repair.py`, `scripts/run_fleet_ready_repair.py`
- `scripts/run_m3_live_pilot.py`, `scripts/run_m3_live_evaluation.py`, `scripts/m3_live_common.py`
- `scripts/validate_json.py`, `verify.sh`
- tests under `tests/` including bootstrap, Fleet-ready scaffold/repair, handoff, M3, M4, M5, M7 candidate promotion
- `agents/`, `schemas/`, `templates/`
- M7 closeout JSON `docs/m7-final-closeout-return-deadline-theater.json` (read only; not rewritten)
- M3/M4/M5/M7-3a/M7-3a3/bootstrap/repair artifacts listed in that closeout (read only; not rewritten)

Observed implementation facts:

- New Product Discovery, M3 live evaluation, Existing Product Evolution, Common Handoff, GitHub Issue draft adapter, Project Bootstrapper, candidate promotion, live bootstrap mutation, and Fleet-ready repair are present in source and tests.
- `scripts/github_issue_adapter.py` CLI always calls `create_github_issue(..., dry_run=True)`. Live Issue creation exists only as an injected mutation function.
- No Telegram product-decision module, no feedback-loop module, no M8/M9 runner.
- `datetime.utcnow()` is used in `scripts/new_product_poc.py` and `scripts/existing_product_evolution.py`.
- `new_product_poc.py`, `common_handoff.py`, `m7_candidate_promotion.py`, and `fleet_ready_repair.py` have no operator CLI.

M7 closeout JSON observed facts used as current evidence, not rewritten: real repository `kyamada1928/return-deadline-theater`, Fleet `ACTIVE`, Issue #2 human `agent:ready`, terminal `agent:done`, PR #3 merged as `cb57630`, Telegram audit comments, consumer `./verify.sh` PASS / 3 tests PASS in the target repo, `.worktrees` `PATH_DRIFT` as technical debt.

## Documentation inconsistencies found

Canonical documents before this sync:

1. **README.md** claimed the current phase was M4 in progress / next M4-4; architecture still showed OpenClaw; directories were described as future; non-goals listed Telegram連携 and GitHub Issue自動作成 without distinguishing koki-agent-kit Telegram write approval from unimplemented M8, or draft-only CLI from injected live Issue mutation.
2. **docs/ARCHITECTURE.md** still said M7-3a had no human-selected candidate, and that M7-2 prohibited real mutation in this milestone. The first architecture diagram omitted human decision, Codex, PR, and merge.
3. **docs/IMPLEMENTATION_SUMMARY.md** was an M7 closeout chronology rather than a current-state snapshot. It omitted M0, M1A, M6, and what M8/M9 will add.
4. **docs/OPERATIONS.md** documented several real commands but lacked a dry-run / mutation / human / Fleet / repair / verification inventory. It did not record that the GitHub Issue CLI always dry-runs, that `existing_product_evolution.py` is an implemented dry-run command, or that M7 live bootstrap for return-deadline-theater is a completed trial.
5. **docs/PROJECT_PLAN.md** omitted M0 / M1A / M6 from the current summary and did not record obsolete vs canonical M8/M9 numbering.
6. **docs/WBS.md** already had M3–M9 close to observed state, but M0/M1A were still “DONE except …” and open checkboxes for branch protection / remaining smoke-test expansion. Remaining smoke-test expansion was out of original M1A scope (`docs/M1_AGENT_DEFINITION_REVIEW.md`) and was later covered by M1B/M3.
7. **docs/POC_EVALUATION.md** still said next milestone was M4.
8. **docs/SECURITY.md** still used M0-era “将来” language despite implemented human-approved bootstrap and `gh`-based operator mutation.
9. **docs/GLOSSARY.md** still defined the implementation system as OpenClaw and Agent Runner as a future component.
10. **docs/WBS_updated.md** and **docs/PROJECT_PLAN_updated.md** (2026-07-29) used obsolete numbering M8 Telegram / M9 Bootstrapper / M10 Feedback and TODO tables that contradict current main.

Left unchanged on purpose:

- Historical evidence JSON / evaluation / trial / bootstrap / repair artifacts.
- `docs/old/**`, `docs/implementation-history/**`, `docs/AI_PRODUCT_STUDIO_PROJECT_PLAN.md` (historical meaning preserved).
- `docs/M1B_SMOKE_EVALUATION.md` already labels itself historical.

## Documents updated

- `README.md`
- `docs/WBS.md`
- `docs/ARCHITECTURE.md`
- `docs/OPERATIONS.md`
- `docs/IMPLEMENTATION_SUMMARY.md`
- `docs/PROJECT_PLAN.md`
- `docs/SECURITY.md`
- `docs/GLOSSARY.md`
- `docs/DECISIONS.md` (added D-017 canonical numbering)
- `docs/POC_EVALUATION.md` (current-status pointer only; M3 evidence tables untouched)
- `docs/WBS_updated.md` (superseded-draft banner only)
- `docs/PROJECT_PLAN_updated.md` (superseded-draft banner only)
- `docs/implementation-documentation-audit-20260823.md` (this file)

## Milestone reconciliations

| Milestone | Before canonical status | After / evidence |
|---|---|---|
| M0 | DONE except branch protection confirmation | DONE. Branch protection is an infrastructure caveat: API 403 on this private plan; policy still forbids direct `main` push; observed `main` updates are merged PRs. |
| M1A | DONE except remaining smoke-test expansion | DONE. Schemas and agent definitions are present. Live Agent evaluation was out of M1A and completed later in M1B/M3. |
| M1B | DONE | Unchanged. |
| M2 | DONE | Unchanged. Original live-quality acceptance moved to M3 and is satisfied by M3 FINAL GO. |
| M3 | DONE / GO | Unchanged. Evidence: `m3-final-2026-08-13-001`. |
| M4 | DONE / FINAL GO | Unchanged. |
| M5 | DONE | Unchanged. BookShelf Issue #25 / PR #26 / `agent:done`. |
| M6 | EXTERNAL DEPENDENCY DONE | Unchanged. |
| M7 | DONE / FINAL GO | Unchanged. Closeout JSON + PR #88. |
| M8 | TODO | Unchanged. No implementation in source/tests. |
| M9 | TODO | Unchanged. No implementation in source/tests. |

V1 remains COMPLETE according to canonical WBS criteria.

Obsolete numbering (M9 = Bootstrapper, M10 = Feedback) is labeled historical. Current canonical meaning is M8 = Telegram Product Decisions, M9 = Feedback Loop / Portfolio Learning.

## Remaining known inconsistencies

- `verify.sh` success banner still says `repository foundation and M1A data contract checks completed`. The script actually compiles `scripts`/`tests` and runs pytest. Left unchanged (tooling string, not a docs-only edit).
- idea-foundry GitHub Issues for merged agent implementations remain OPEN with `agent:done` (except Issue #27 CLOSED). This is process leftover, not unmerged code.
- `docs/PRODUCTION_AUTOMATION_ACCEPTANCE_1.md` and `_3.md` still contain unchecked historical Telegram-notification boxes. They are not canonical current-state docs.
- `scripts/github_issue_adapter.py` accepts `--dry-run` but the CLI path always dry-runs.
- Historical M7-3c/M7-3d JSON artifacts remain `PREPARED_NOT_EXECUTED` / `OPERATOR_READY_NOT_EXECUTED` while later live repair did execute. Canonical docs now say those artifacts are historical and must not be rewritten.

## Unmerged implementation discovered

None.

## Technical debt

Retained:

- Fleet discovery `.worktrees` `PATH_DRIFT`. Did not invalidate M7 FINAL GO.
- `datetime.utcnow()` DeprecationWarning in two runners. Not a verification failure.

Newly recorded from evidence, not invented cleanup:

- GitHub branch protection API unavailable on this private plan.
- Open GitHub Issues after merged implementation PRs.
- Stale `verify.sh` success banner wording.

## Final verification results

Commands run on 2026-08-23 after documentation edits, from `/Users/example/workplaces/idea-foundry` on `chore/docs-implementation-sync-20260823`.

### `git diff --check`

First run reported `docs/DECISIONS.md:78: new blank line at EOF.` (exit 2). The extra trailing blank line was removed. Subsequent `git diff --check` is recorded after that fix.

### `./verify.sh`

First sandboxed run failed: 16 failed, 277 passed, 102 warnings. Failures were `tests/test_fleet_ready_repair.py` and `tests/test_fleet_ready_scaffold.py::test_live_bootstrap_git_sets_canonical_origin_head`. Captured cause: `git init` returned non-zero because `.git/hooks/: Operation not permitted` in the sandbox.

Second run outside the sandbox:

```
293 passed, 102 warnings in 7.21s
verify passed: repository foundation and M1A data contract checks completed
```

Exit 0. The 102 warnings are `datetime.utcnow()` DeprecationWarnings from `scripts/new_product_poc.py` and `scripts/existing_product_evolution.py`. They are not failures.

This observed pytest count is 293. It is the result of this run, not a reused historical claim.

### Documentation-specific checks already in `verify.sh`

README links to `docs/ARCHITECTURE.md`, `docs/OPERATIONS.md`, `docs/SECURITY.md`, `docs/GLOSSARY.md`, `docs/DECISIONS.md`, `docs/WBS.md`, and `docs/PROJECT_PLAN.md` were present and accepted by `verify.sh`.
