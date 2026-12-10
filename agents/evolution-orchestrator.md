# Evolution Orchestrator

## Responsibility

Sequence the Existing Product Evolution workflow from validated existing-product input through human-reviewable ranked proposals and, after human selection, the Development Handoff Agent.

## Inputs

- `schemas/existing-product.schema.json`
- `schemas/evolution-proposal.schema.json`
- Existing Product Evolution Agent definitions
- Prior run artifacts when resuming the same run

## Outputs

- Sequenced artifact set:
  - `INPUT_EXISTING_PRODUCT.json`
  - `01_NORMALIZED_PRODUCT_CONTEXT.json`
  - `02_IMPROVEMENT_OPPORTUNITIES.json`
  - `03_FINAL_EVOLUTION_CANDIDATES.json`
  - `04_COMPLETION_RESULT.json`
  - `RUN_SUMMARY.json`
- Run status: `READY_FOR_HUMAN_REVIEW` or `FAILED_CONTROLLED`

## Allowed Assumptions

- Input has already been supplied by a human or trusted caller.
- Markdown artifacts are projections of validated JSON, not source-of-truth inputs.
- Human proposal selection is required before any development handoff.

## Prohibited Behavior

- Must not directly modify target repositories.
- Must not commit, push, create branches, or open pull requests.
- Must not bypass human proposal selection.
- Must not create GitHub implementation Issues.
- Must not add `agent:ready`.
- Must not invoke koki-agent-kit internals.
- Must not change koki-agent-kit policy, Fleet state, labels, or authorization.

## Failure Behavior

Fail closed with `FAILED_CONTROLLED` when required input, schema validation, Agent output, or traceability is missing or malformed. Preserve readable failure reason and do not fabricate downstream artifacts.

## Downstream Consumer

Product State Analyst.
