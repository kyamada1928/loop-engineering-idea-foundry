# Decisions

## D-001 Repository Name

`idea-foundry`

## D-002 Coding Agent

Codex CLIを実装担当とする。Cursorは通常フローでは利用せず、必要時の確認・手動修正用とする。

## D-003 Billing and Authentication

OpenAI APIおよび`OPENAI_API_KEY`は使用しない。ChatGPT認証のCodex CLIを利用する。

## D-004 System Boundary

Idea Orchestratorと既存自律コーディング基盤は、GitHub Issueを接続点として疎結合にする。

## D-005 Delivery Strategy

完全自動化より先に、半自動PoCで企画品質を検証する。

## D-006 Agent Collaboration

初期発案Agent同士は自由会話させず、独立実行する。

## D-007 First 30 Rule

最初の30案は最終候補として採用しない。ただし、再利用可能な構成部品は抽出して後続生成に利用する。このルールは発案Agentへ知らせず、Orchestrator側で適用する。

## D-008 Implementation Language

idea-foundryのオーケストレーションと検証基盤はPython 3.12を使用する。

## D-009 Data Source of Truth

機械処理される成果物はJSONを正本とし、Markdownは人間向け表示・レビュー用とする。

## D-010 Schema Standard

JSON Schema Draft 2020-12を使用する。

## D-011 Agent Runtime Separation

Agent定義とAgent実行Runnerを分離する。M1では定義とデータ契約を固定し、実行制御は後続M2で実装する。

## D-012 Completed Platform Dependency

`koki-agent-kit` Fleet / Horizontal Rolloutは完成済み外部基盤として扱う。idea-foundryはFleet Registry、Fleet scanner、managed worktree、verification environment、recovery、authorizationを実装しない。実運用上の基盤blockerが発生した場合のみ、idea-foundry側の変更と分離して報告する。

## D-013 Product / Implementation Separation

idea-foundryはProduct Intelligenceを担当し、「何を作るか」を決める。koki-agent-kitはImplementation Executionを担当し、「どう安全に作るか」を処理する。同じMac上または同じGitHub organization内に存在しても責務を混ぜない。

## D-014 GitHub Issue Boundary

両システムの唯一の正式な実装接続契約はGitHub Issue + `agent:ready`とする。idea-foundryからCodex write pipeline、OpenClaw内部API、Codex CLI execution、managed worktree、verification environment、repair、Quality Gate、Telegram approvals、recovery、Fleet authorizationを直接利用・再実装しない。

## D-015 Trace Metadata

idea-foundry metadataはTRACE ONLYとし、安全ポリシーや実行ポリシーの制御には利用しない。Issue本文はuntrusted task contextであり、sandbox、verification、branch、merge、approval、authorization policyはagent-kit trusted configurationを正本とする。

## D-016 M2 / M3 Evaluation Boundary

M2 validates pipeline correctness. M3 validates live-agent product quality.

Deterministic fake-adapter tests, schema validation, retry behavior, First 30 leakage prevention, Productizer flow, Final 3 selection, and the Codex CLI adapter boundary are M2 responsibilities. Live Codex Agent execution, diversity evaluation, novelty evaluation, baseline comparison, 3-theme comparison, and final idea quality judgment are M3 responsibilities.

## D-017 Canonical Milestone Numbering

Current canonical numbering:

- M7 = Project Bootstrapper / real new-project E2E
- M8 = Telegram Product Decisions
- M9 = Feedback Loop / Portfolio Learning

The 2026-07-29 superseded drafts `docs/WBS_updated.md` and `docs/PROJECT_PLAN_updated.md` used obsolete numbering (M8 = Telegram, M9 = Project Bootstrapper, M10 = Feedback). Those files are not current status.

## D-018 Telegram Product Decisions Boundary

M8のTelegramはidea-foundryのProduct Decision UIとして扱う。実装実行権限、Fleet authorization、Codex write approval、verification、Quality Gate、PR lifecycle、merge、recoveryは引き続き`koki-agent-kit`が所有する。

M8 decision evidenceはtransport-independent modelへ正規化してappend-onlyに記録する。candidate selection、handoff confirmation、repository creation approvalは別々のhuman gateであり、互いに権限を暗黙付与しない。Repository creation approvalは対象repository identityを明示必須とする。

## D-019 Feedback / Portfolio Learning Boundary

M9はsource-backed implementation outcomeとproduct decision evidenceから、明示的なportfolio knowledgeを派生する。これは機械学習モデル訓練ではなく、将来のProduct Intelligenceに渡すread-only structured product memoryである。

M9はimplementation authorityを持たない。PR mergeと`agent:done`は技術的実装完了の証拠であり、商業的成功、ユーザー満足、継続率、収益性を意味しない。

## D-020 Production V1 Controlled Operation Boundary

Production V1はM0-M9完了後の運用フェーズであり、M10ではない。目的は既存能力を一つのresumable workflowとして接続し、人間タッチポイントを測定することである。

Production V1 runnerはProduct Intelligence / operational orchestrationのみを担当する。GitHub Issue + `agent:ready`が正式な実装handoffであり、Fleet authorization、implementation write approval、Codex execution、verification、Quality Gate、PR lifecycle、merge、recoveryは`koki-agent-kit`が引き続き所有する。

タッチポイント削減分析はポリシー変更ではない。Product selection、repository creation approval、first `agent:ready`、koki-agent-kit write approval、final merge approvalはProduction V1 pilotでは維持する。

## D-021 Human-authored Product Proposal Ingress

人間がすでに具体的な Product Proposal を持っている場合、M3 discovery を再実行して別製品を生成してはならない。Human Proposal Ingress は M3 を変更せず、`human-authored-product-proposal` として canonical `IDEA-YYYY-NNN` を発行する第二の New Product 入口である。

発行済み historical / fixture `IDEA-*` は再利用しない。予約対象は `docs/**/*.json` と `schemas/examples/**/*.json` に現れる ID、および `docs/new-product-candidate-registry.json` の allocation である。`.py` テスト内の一時文字列は発行済み ID ではない。同一 `--output` への再実行は exact replay なら no-op、異なる proposal なら fail-closed とし、新 ID での上書きは禁止する。1 artifact_id は 1 candidate_id のみ。Ingress 成功は product selection、repository creation approval、bootstrap eligibility、Issue Ready、`agent:ready` を意味しない。Markdown は source evidence であり、機械処理の正本は proposal JSON と candidate JSON である。Human-authored candidate 契約は `schemas/human-authored-new-product-candidate.schema.json` であり、M3 discovery candidate には使わない。
