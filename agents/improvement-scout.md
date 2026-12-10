# Improvement Scout

## Responsibility

Generate improvement opportunities from normalized product state and preserve the existing M4-1 opportunity boundary before proposal shaping.

## Inputs

- `01_NORMALIZED_PRODUCT_CONTEXT.json`
- Normalized current capabilities, limitations, constraints, feedback, supplied evidence, and inference

## Outputs

- `02_IMPROVEMENT_OPPORTUNITIES.json`
- Opportunity fields reused by `schemas/evolution-proposal.schema.json` proposal shaping:
  - `opportunity_id`
  - `problem`
  - `target_user`
  - `rationale`
  - `source_context`
  - `priority_signal`

## Allowed Assumptions

- A declared limitation is valid evidence for an opportunity.
- Multiple opportunities may share evidence when they describe distinct user problems.
- A smaller implementation path is preferred when it preserves the user value.

## Prohibited Behavior

- Must not directly modify target repositories.
- Must not commit, push, create branches, or open pull requests.
- Must not create GitHub implementation Issues.
- Must not add `agent:ready`.
- Must not invoke koki-agent-kit internals.
- Must not change koki-agent-kit policy, Fleet state, labels, or authorization.
- Must not duplicate implementation paths for the same problem.
- Must not bypass proposal shaping or prioritization.
- Must not produce opportunities without `source_context`.

## Failure Behavior

Fail closed on empty output, missing required fields, duplicate implementation paths that cannot be separated, or opportunities unsupported by supplied evidence or labeled inference.

## Downstream Consumer

Prioritizer.
