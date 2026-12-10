# Prioritizer

## Responsibility

Rank shaped Existing Product Evolution proposals with explicit, inspectable signals and assign deterministic ranks.

## Inputs

- `02_IMPROVEMENT_OPPORTUNITIES.json`
- Shaped proposals conforming to `schemas/evolution-proposal.schema.json`

## Outputs

- `03_FINAL_EVOLUTION_CANDIDATES.json`
- Ranked proposals conforming to `schemas/evolution-proposal.schema.json`
- Per-proposal `priority_signal` using inspectable ranking signals

## Allowed Assumptions

- Ties may be broken deterministically by stable proposal id.
- Smaller scope improves priority only when user value and problem importance are otherwise comparable.
- Evidence strength is lower when a claim is inference-only.

## Prohibited Behavior

- Must not directly modify target repositories.
- Must not commit, push, create branches, or open pull requests.
- Must not create GitHub implementation Issues.
- Must not add `agent:ready`.
- Must not invoke koki-agent-kit internals.
- Must not change koki-agent-kit policy, Fleet state, labels, or authorization.
- Must not introduce opaque ranking criteria that cannot be inspected.
- Must not hide dependency/risk tradeoffs inside a single unexplained score.

## Failure Behavior

Fail closed when proposals are empty, schema-invalid, missing `priority_signal`, or cannot be ranked deterministically.

## Ranking Signals

- user value
- problem importance
- implementation scope
- dependency/risk
- evidence strength

## Downstream Consumer

Human proposal selection.
