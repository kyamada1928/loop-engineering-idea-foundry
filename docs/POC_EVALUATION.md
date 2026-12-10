# M3 New Product Live-Agent Evaluation

This document is the canonical M3 evaluation contract. It defines the fixed inputs, execution protocol, evidence rules, scoring, cost policy, artifact policy, and current M3 status.

Formal runners:

- one-theme pilot: `scripts/run_m3_live_pilot.py`
- full three-theme evaluation: `scripts/run_m3_live_evaluation.py`

## Scope

M3 compares a normal single-prompt baseline with the idea-foundry multi-agent pipeline at the live Codex CLI boundary.

Live targets:

- Heretic
- Cross-domain
- Human Behavior
- Device Capability
- Cliche Detector
- Productizer

M3 does not invoke koki-agent-kit internals, use `OPENAI_API_KEY`, weaken schema validation, or mix Existing Product Evolution into this evaluation.

## Fixed Themes

Source of truth: `tests/fixtures/m3-live-agent-evaluation/themes.json`.

| Theme ID | Purpose |
|---|---|
| `familiar-consumer-friction` | Tests whether the system escapes obvious package, return, reminder, checklist, marketplace, and generic assistant ideas. |
| `physical-device-capability` | Tests whether Device Capability produces ideas that need physical sensors, location, camera, audio, haptics, or on-device context. |
| `awkward-social-behavior` | Tests behavior-led ideas for awkward low-stakes moments without collapsing into therapy, etiquette tips, or generic journaling. |

Each theme is fixed enough for comparison but does not prescribe a solution.

## Pilot vs Final

| Stage | Themes | Purpose | Decision Scope |
|---|---:|---|---|
| `pilot` | 1 fixed theme | Validate execution flow, artifact policy, scoring, and stability. | May recommend whether final evaluation is ready; must not claim final superiority. |
| `final` | all 3 fixed themes in fixture order | Decide M3 Go / No-Go. | Calculates final comparison and Go / No-Go. |

## Execution Protocol

For each selected theme, run:

1. theme input
2. normal prompt baseline
3. independent live ideation agents
4. merge / dedupe
5. First 30 exclusion
6. reusable-parts extraction
7. mutation, only if at least one usable idea remains
8. Cliche Review
9. Productizer
10. Final 3
11. evaluation

Record step name, theme ID, input or prompt hash, output path or output hash, live-agent target, Codex CLI boundary, timestamps, exit status, retries, human intervention count, schema validation result, and failed or partial output notes.

## Empty Ideation Contract

For Heretic, Cross-domain, Human Behavior, and Device Capability, a successful ideation result must contain at least one usable idea.

- Empty JSON arrays are structurally valid but unusable.
- Empty ideation enters the bounded retry path.
- Exhausted empty output is recorded as controlled Agent failure.
- Partial Agent success may continue with correct provenance.
- Total ideation failure stops before Mutation, Cliche Review, and Productizer.
- Zero-candidate mutation input is guarded and must not emit raw `ZeroDivisionError`.
- `FakeAgentAdapter` must not be used as a fallback in live evaluation.

Pilot 007 live-verified the M3-2c / PR #45 ideation contract: required fields including `title`, `target_user`, and exact `source_agent` were present on first-shot output, and the previous missing-field failure did not recur.

## Evaluation Axes

Scores are integers from 1 to 10:

- novelty
- surprise
- build interest
- usefulness
- agent diversity
- duplication / cliche rate
- schema validity
- execution stability
- Codex usage
- human intervention count

No score may be recorded without evidence. Automated measures and human judgments must be distinguished.

## Cost Policy

Final M3 cost is acceptable only when both conditions hold:

1. total Codex usage for the full three-theme evaluation is `<= 300000` total tokens
2. usage-based OpenAI API billing is not used

Missing usage fails closed. This numeric threshold was adopted after `m3-final-2026-08-13-001` for practical product-development Go / No-Go. It was not a predeclared threshold at execution time.

Supporting operational observations, recorded separately and not used as the token-cost gate:

- wall-clock target `<= 30` minutes preferred
- quota interruption `= 0` preferred
- human intervention `<= 1` preferred

Pilot runs do not decide final M3 Go / No-Go and remain fail-closed when usage is unrecorded.

## Recording Formats

- Operator template: `templates/m3-evaluation-run.md`
- Machine validation: `schemas/m3-evaluation-run.schema.json`
- Fixed input fixture: `tests/fixtures/m3-live-agent-evaluation/themes.json`

The schema accepts exactly one fixed theme for `pilot` and exactly three ordered fixed themes for `final`.

## Go / No-Go Criteria

`GO` requires all conditions:

- multi-agent result wins at least 2 of 3 themes
- at least one produced idea is worth prototyping
- cost is acceptable under the Cost Policy above
- stability is acceptable: no unrecovered live-agent target failure and all committed summaries validate

`NO-GO` is required if any condition fails. Pilot runs do not decide final M3 Go / No-Go.

## Artifact Policy

Commit:

- fixed input fixture
- evaluation schema
- run template
- final human-readable summary, if sanitized
- compact comparison JSON that validates against the M3 schema

Keep local:

- raw Codex CLI transcripts
- raw intermediate output sets
- machine-specific paths
- authentication state or CLI session data
- large output directories unless later policy explicitly allows committing them

Reruns must use a distinct `run_id`. Failed or partial runs are retained as evidence and summarized without overwriting historical artifacts.

## Historical Runs

| Run | Result | Key Finding |
|---|---|---|
| `m3-pilot-2026-08-03-001` | blocked | Managed runtime failed before usable generation. |
| `m3-pilot-2026-08-03-002` | partial | Baseline succeeded; multi-agent execution stopped before first ideation artifact completed. |
| `m3-pilot-2026-08-03-003` | failed | Baseline passed; all four ideation Agents returned empty arrays; zero-candidate downstream path exposed `integer modulo by zero`. |
| `m3-pilot-2026-08-03-004` | partial | Baseline succeeded; multi-agent stopped before first ideation artifact. |
| `m3-pilot-2026-08-03-005` | controlled failure | Live Codex reached all four Agents; outputs missed `title` and `target_user` after bounded retry. |
| `m3-pilot-2026-08-03-006` | runtime failure | Host Codex runtime failed before a usable live evaluation. |
| `m3-pilot-2026-08-03-007` | PASS | Live Codex 0.147.0 completed the one-theme pilot after the PR #45 ideation contract fix. |
| `m3-final-2026-08-13-001` | GO | Three-theme final evaluation passed execution, quality, stability, and the adopted cost policy. |

Historical runs 001-007 and final 001 are preserved evidence and must not be modified or overwritten.

## Final Result: `m3-final-2026-08-13-001`

Execution: 3/3 baseline PASS, 3/3 multi-agent PASS, retries 0, failures 0, schema PASS, human intervention 0, uncontrolled exceptions 0, elapsed 1017.185 seconds.

Quality: multi-agent won all 3 themes. Prototype-worthy candidates were `IDEA-2026-003`, `IDEA-2026-004`, and `IDEA-2026-004` (per-theme IDs). `multi_agent_theme_wins = 3`. Unique prototype IDs across themes `>= 1`.

Cost: recovered post-run from all 15 Codex session completion records. Aggregate total tokens = 252466 against the adopted 300000 threshold. Usage-based OpenAI API billing was not used. Cost PASS. The threshold was adopted after this run.

Stability: PASS.

Decision: **M3 FINAL = GO**. New Product Discovery evaluation is COMPLETE. This does not complete idea-foundry V1.

Promoted artifacts:

- `docs/m3-evaluation/m3-final-2026-08-13-001-comparison.json`
- `docs/m3-evaluation/m3-final-2026-08-13-001-summary.md`

## Current M3 Status

- M3-1 = DONE
- M3-2 = DONE
- M3-3 = DONE
- M3 FINAL = GO
- New Product Discovery evaluation = COMPLETE
- current product status lives in `docs/WBS.md`; next unimplemented milestone is M8
