# M2 Closeout

## Objective

Reconcile the M2 completion boundary so M2 covers deterministic New Product Discovery pipeline correctness, while live-agent product-quality evaluation moves to M3.

## Boundary Decision

M2 validates pipeline correctness. M3 validates live-agent product quality.

M2 responsibilities:

- deterministic pipeline implementation
- `FakeAgentAdapter` E2E
- `CodexCliAgentAdapter` boundary
- prompt/context isolation
- First 30 leakage prevention
- schema validation
- retry behavior
- Productizer flow
- Final 3 selection
- JSON source of truth and Markdown projections

Moved to M3 live-agent evaluation:

- live Heretic execution
- live Cross-domain execution
- live Human Behavior execution
- live Device Capability execution
- live Cliche Detector
- live Productizer
- agent diversity evaluation
- schema validation of live outputs
- three themes
- normal-prompt baseline
- novelty comparison
- surprise comparison
- build-interest comparison
- Go / No-Go

## M1B Reconciliation

M1B is treated as complete for agent contracts and templates:

- Agent definitions DONE
- templates DONE
- fixtures DONE
- static contract review DONE
- adapter-level smoke support DONE

Live independent Agent evaluation moved to M3.

## Runs Handling

M2 does not require committing real-agent artifacts under source-controlled `runs/**`. Runtime generated data remains protected. M3 must define live execution artifact location and retention policy.

## Trusted Production Evidence (2026-08-02)

Issue #28 managed worktree:

- path suffix: `write/issue-28/2026-08-02T05-17-49-695Z-85871-e5f94c67`
- worktree creation: `2026-08-02T14:17:54+09:00`
- Scanner source commit: `7f15bf7`
- canonical Scanner main: `7f15bf7`
- PR #74 included; commit `0e8fb68` is an ancestor of Scanner main

Verification environment:

- `.agent-kit.yml` `verificationEnvironment` read
- `python.type=venv` recognized
- tracked `requirements-dev.txt` used
- worktree-local `.venv` created
- `.venv/bin/python` exists
- pip / pytest installed
- `.venv` provisioning timestamp observed: `2026-08-02T14:19:43+0900`
- verification bootstrap invoked and succeeded
- `repairState=not-needed`
- `repairAttemptCount=0`
- initial trusted verification: PASS

Observed outcomes:

- `PLATFORM_BLOCKER = RESOLVED`
- trusted worktree-local Python venv provisioning = PASS
- `requirements-dev.txt` installation = PASS
- trusted verification (`./verify.sh`) = PASS
- system Python fallback was not observed in the completed attempt

Test count: not claimed; a numeric count is not present in the trusted production evidence package used for this reconciliation.

## Superseded Historical Diagnosis

The following earlier statements are historical and superseded by the production evidence above:

- active `PLATFORM_BLOCKER`
- `.venv/bin/python` absent
- pytest unavailable / Python dev dependencies missing
- `./verify.sh` fell back to system Python
- platform bootstrap repair as the next action
- `M2 = NOT DONE because verification environment`

PR #29 recorded that superseded diagnosis against Issue #28 and must not be treated as the current M2 closeout status.

## Result

`PLATFORM_BLOCKER = RESOLVED`

M1B = DONE.

M2 = DONE.

M3 = NEXT.
