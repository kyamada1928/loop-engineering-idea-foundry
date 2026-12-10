# M1B Agent Smoke Assets and Templates

## Objective

Prepare reproducible M1B New Product smoke-test inputs and generated-artifact templates without implementing new product features or running protected-path artifact generation.

## Repository State Before Implementation

- M0 repository foundation and M1A schemas / static agent definitions were already present.
- M1B smoke execution had no committed run artifacts.
- `runs/**` was protected by repository instructions.

## Implemented

- Added a reproducible fixed smoke brief fixture at `tests/fixtures/new-product-smoke/brief.json`.
- Added New Product output templates for brief, raw ideas, idea graveyard, reusable parts, cliche review, productized ideas, and final report.
- Added tests that verify the templates and fixed smoke brief fixture.
- Added `docs/M1B_SMOKE_EVALUATION.md` documenting that independent agent smoke execution was not run.

## Files Changed

- `templates/brief.md`
- `templates/raw-ideas.md`
- `templates/idea-graveyard.md`
- `templates/reusable-parts.md`
- `templates/cliche-review.md`
- `templates/productized-ideas.md`
- `templates/final-report.md`
- `tests/fixtures/new-product-smoke/README.md`
- `tests/fixtures/new-product-smoke/brief.json`
- `tests/test_new_product_smoke_assets.py`
- `docs/M1B_SMOKE_EVALUATION.md`
- `docs/WBS.md`

## Design Decisions

- JSON remains the machine-readable source of truth; Markdown templates are human-facing renderings.
- The smoke fixture fixes agent independence rules and forbidden generic patterns.
- Actual smoke artifacts were not created because `runs/**` is protected.

## Tests

- `tests/test_new_product_smoke_assets.py` checks template existence, template parameterization, JSON source-of-truth wording, and smoke brief constraints.
- Existing schema and validation CLI tests remained the M1A verification baseline.

## Verification

- Schema validation support exists through `scripts/validate_json.py`.
- M1B independent agent JSON output validation was not executed because no agent outputs were generated.
- M2 End-to-End PoC verification was not executed and no M2 artifacts were found.

## Problems Encountered

- The intended smoke output location under `runs/` is protected.
- No repository-local runner exists for independent Codex agent smoke sessions.

## Deviations From Planned Issue

- M1B produced smoke inputs/templates and a smoke evaluation status document, not completed smoke results.
- Build Handoff remained a static contract review and was not smoke-tested.
- M2 was not implemented.

## Known Limitations

- Agent output quality, diversity, Cliche Detector behavior, and Productizer novelty preservation remain unverified.
- No Final 3 artifact exists.
- No E2E product discovery run has been performed.

## WBS Changes

- M1B templates and fixed smoke fixture can be marked DONE.
- M1B smoke tests remain TODO.
- M2 New Product Semi-Automatic PoC remains TODO.

## Branch

- Detached worktree; branch name unavailable from `HEAD`.

## Commit

- Latest relevant commit visible from worktree `HEAD`: `fa7188b6a1e2c6c72b3aef02142ea1958697e49a`.
- Recent commit history was not inspected because this task forbids git commands.

## PR

- Unconfirmed. This task forbids creating, updating, or commenting on PRs.

