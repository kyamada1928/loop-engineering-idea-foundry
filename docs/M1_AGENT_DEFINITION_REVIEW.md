# M1 Agent Definition Review

このレビューは静的な文書確認です。実際のCodexサブセッションを使ったAgent smoke testはM1Aのスコープ外です。

| Agent | Purpose singular | Inputs explicit | Allowed context | Forbidden context | Output schema | Responsibility boundary | Failure conditions | Anti-patterns | Quality checklist |
|---|---|---|---|---|---|---|---|---|---|
| orchestrator | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| heretic | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| cross-domain | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| human-behavior | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| device-capability | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| cliche-detector | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| productizer | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes |
| build-handoff | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes | Yes |

## Critical Constraints

- 発案Agentの文書にFirst 30 Ruleは記載していない。
- 発案AgentのAllowed Contextにpast-products参照は含めていない。
- Cliché Detectorは新規案生成を主責務にしていない。
- Productizerは新規性の核を`core_novelty`へ保持する。
- Build Handoff Agentにはコード変更、branch作成、commit、push、PR作成権限がない。

## Deferred

- `3.1.8`
- `3.2.6`
- `3.3.5`
- `3.4.5`
- `3.5.6`
- `3.6.7`
- `3.7.7`
- `3.8.6`
