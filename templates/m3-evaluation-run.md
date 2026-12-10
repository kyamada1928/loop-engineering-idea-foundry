# M3 Live-Agent Evaluation Run

JSON source of truth: `schemas/m3-evaluation-run.schema.json`

## Run Identity

- Run ID: `{{run_id}}`
- Evaluation stage: `{{evaluation_stage}}`
- Operator: `{{operator}}`
- Date: `{{date}}`
- Theme fixture: `tests/fixtures/m3-live-agent-evaluation/themes.json`
- Raw artifact location: `{{local_raw_artifact_path}}`
- Committed summary location: `{{committed_summary_path}}`

## Execution Order

For `pilot`, select exactly one fixed theme from `tests/fixtures/m3-live-agent-evaluation/themes.json`. For `final`, use all three fixed themes in fixture order.

For each selected theme, run exactly this order:

1. theme input
2. normal prompt baseline
3. independent live ideation agents
4. merge / dedupe
5. First 30 exclusion
6. reusable-parts extraction
7. mutation
8. Cliche Review
9. Productizer
10. Final 3
11. evaluation

## Step Recording

Record these fields for every step:

- Step name
- Theme ID
- Source input path or prompt hash
- Output path or output hash
- Agent target, when applicable
- Codex CLI command boundary used
- Start and end timestamp
- Exit status
- Retry count
- Human intervention count
- Schema validation result, when applicable
- Notes for failed or partial output

## Live-Agent Execution Targets

- Heretic
- Cross-domain
- Human Behavior
- Device Capability
- Cliche Detector
- Productizer

## Baseline output record

```json
{
  "source_type": "baseline",
  "theme_id": "{{theme_id}}",
  "prompt_hash": "{{prompt_hash}}",
  "recording_path": "{{local_or_summary_path}}",
  "idea_count": 0,
  "schema_valid": true,
  "codex_usage": {
    "turns": 0,
    "elapsed_seconds": 0
  },
  "human_intervention_count": 0
}
```

## Multi-agent output record

```json
{
  "source_type": "multi_agent",
  "theme_id": "{{theme_id}}",
  "recording_path": "{{local_or_summary_path}}",
  "idea_count": 0,
  "step_outputs": {
    "independent_live_ideation_agents": "{{path_or_hash}}",
    "merge_dedupe": "{{path_or_hash}}",
    "first_30_exclusion": "{{path_or_hash}}",
    "reusable_parts": "{{path_or_hash}}",
    "mutation": "{{path_or_hash}}",
    "cliche_review": "{{path_or_hash}}",
    "productizer": "{{path_or_hash}}",
    "final_3": "{{path_or_hash}}"
  },
  "schema_valid": true,
  "codex_usage": {
    "turns": 0,
    "elapsed_seconds": 0
  },
  "human_intervention_count": 0
}
```

## Scoring comparison record

Score every axis from 1 to 10. Higher is better except `duplication_cliche_rate`, where lower is better before converting to the 1 to 10 comparison note. Every score must cite evidence. Do not make unsupported qualitative claims.

Pilot scoring records readiness for the full three-theme evaluation only. Do not use a one-theme pilot to claim overall multi-agent superiority.

Automated measures:

- duplication / cliche rate
- schema validity
- execution stability
- Codex usage
- human intervention count

Human judgment:

- novelty
- surprise
- build interest
- usefulness
- agent diversity

```json
{
  "theme_id": "{{theme_id}}",
  "scores": {
    "novelty": { "baseline": 1, "multi_agent": 1, "evidence": ["{{evidence}}"] },
    "surprise": { "baseline": 1, "multi_agent": 1, "evidence": ["{{evidence}}"] },
    "build_interest": { "baseline": 1, "multi_agent": 1, "evidence": ["{{evidence}}"] },
    "usefulness": { "baseline": 1, "multi_agent": 1, "evidence": ["{{evidence}}"] },
    "agent_diversity": { "baseline": 1, "multi_agent": 1, "evidence": ["{{evidence}}"] },
    "duplication_cliche_rate": { "baseline": 1, "multi_agent": 1, "evidence": ["{{evidence}}"] },
    "schema_validity": { "baseline": 1, "multi_agent": 1, "evidence": ["{{evidence}}"] },
    "execution_stability": { "baseline": 1, "multi_agent": 1, "evidence": ["{{evidence}}"] },
    "codex_usage": { "baseline": 1, "multi_agent": 1, "evidence": ["{{evidence}}"] },
    "human_intervention_count": { "baseline": 1, "multi_agent": 1, "evidence": ["{{evidence}}"] }
  },
  "winner": "{{baseline|multi_agent|tie}}",
  "prototype_candidate_ids": ["{{idea_id}}"],
  "human_judgment_notes": ["{{note}}"],
  "automated_measure_notes": ["{{note}}"]
}
```

## Go / No-Go report

```json
{
  "multi_agent_theme_wins": 0,
  "prototype_candidate_count": 0,
  "cost_acceptable": false,
  "stability_acceptable": false,
  "decision": "NO-GO",
  "reason": "{{evidence_based_reason}}"
}
```

`GO` requires all conditions:

- idea-foundry multi-agent output wins at least 2 of 3 themes.
- At least one produced idea is worth prototyping.
- Cost is acceptable when total Codex usage is `<= 300000` tokens and usage-based OpenAI API billing is not used. This numeric threshold was adopted after `m3-final-2026-08-13-001`.
- Stability is acceptable: no unrecovered live-agent target failure, and all committed summaries validate.

`NO-GO` is required if any condition fails.
