# M1B Smoke Evaluation

> Historical smoke-evaluation snapshot. Current milestone status is in `docs/IMPLEMENTATION_SUMMARY.md` and `docs/implementation-history/M2_CLOSEOUT.md`: `PLATFORM_BLOCKER = RESOLVED`, `M2 = DONE`, `M3 = NEXT`. Environment notes below about system Python are superseded for trusted verification.

## Smoke Theme

20-30s professionals: make ordinary daily life slightly extraordinary and adventurous through an iPhone experience.

The reproducible input is `tests/fixtures/new-product-smoke/brief.json`.

## Execution Method

Independent real-Codex smoke execution was performed on 2026-07-31 through isolated sub-agent sessions. The sessions were read-only and did not write artifacts under `runs/**`, because that path is protected by `AGENTS.md` and `.agent-kit.yml`.

Execution controls:

1. Four independent Codex sessions were started.
2. Each session received only its agent definition, the fixed brief, its permitted knowledge, and the relevant schema.
3. Ideation sessions were not given other ideation-agent outputs, Cliche Detector output, Productizer output, or the First 30 exclusion rule.
4. Each session reported required schema fields present in its output.

## Agent Results

Executed independent sessions:

- Heretic: 12 ideas; representative titles: Unsaveable Tuesday, Wrong Turn Concierge, Borrowed Mood Camera.
- Cross-domain: 12 ideas; representative titles: 通勤巡礼スタンプ, 昼休み避難訓練, 帰路の航海日誌.
- Human Behavior: 12 ideas; representative titles: 通勤路の小さな異世界化, 昼休みのひとり冒険メニュー, 帰宅前の気分切替ポータル.
- Device Capability: 12 ideas; representative titles: 通勤余白レーダー, 沈黙の冒険ログ, バッテリー残量の約束地図.

## Schema Results

Prepared and smoke-checked at required-field level:

- Idea output contract: `schemas/idea.schema.json`.
- Evaluation output contract: `schemas/evaluation.schema.json`.
- Productized output contract: `schemas/productized-idea.schema.json`.

Machine validation with `jsonschema` remains blocked in the active Python environment because the dependency is unavailable. Full repository verification remains blocked by the no-git restriction.

## Diversity Analysis

Passed. The representative outputs show distinct exploration behavior across at least three agents: Heretic used inversion and anti-pattern framing, Cross-domain transferred structures from other domains, Human Behavior focused on emotional/routine moments, and Device Capability centered iPhone constraints.

## Cliche Detector Result

Passed at smoke level. Cliche Detector evaluated 12 representative candidates with PASS 5 / REVISE 4 / REJECT 3 and reported required evaluation schema fields present.

## Productizer Result

Passed at smoke level. Productizer processed two PASS ideas, Unsaveable Tuesday and バッテリー残量の約束地図, and reported required productized-idea fields present, including MVP scope, out-of-scope items, validation plan, success criteria, kill criteria, technical risks, and demand risks.

## Problems Found

- `runs/**` is protected, but the issue requests new artifacts under `runs/smoke-m1b-<run-id>/`.
- Build Handoff is limited to static contract review in the issue and should not be marked as smoke-test complete.
- `python3 -m pytest -q` is blocked because the active system Python has no `pytest` module.
- `./verify.sh` and `git diff --check` were not run because Issue 21 hard restrictions prohibit git commands.

## Prompt Changes Made

No agent prompt changes were made.

## Remaining Risks

- Future smoke artifacts must be created through an approved process that allows writing under `runs/**`.
- Full DONE status requires verification in an environment with dev dependencies installed and git commands allowed.

## M2 Go / No-Go

No-Go for formal M2 DONE in this restricted worktree.

Reason: independent smoke results and deterministic M2 pipeline smoke now exist, but the required repository verification commands have not passed in this environment.
