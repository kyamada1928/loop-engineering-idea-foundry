# idea-foundry WBS

- **Project**: idea-foundry
- **Repository Path**: `/Users/example/workplaces/idea-foundry`
- **Documentation Path**: `/Users/example/workplaces/idea-foundry/docs`
- **Document**: `docs/WBS.md`
- **Status**: Initial planning
- **Created**: 2026-07-27
- **Primary Goal**: 複数の企画Agentが独立発案・批評・再構成・MVP化を行い、採用案を既存の自律コーディング基盤へGitHub Issue経由で引き渡せる状態を作る
- **Implementation Policy**:
  - Codex CLIを実装担当とする
  - Cursorは通常フローでは使用しない
  - OpenAI API / `OPENAI_API_KEY` は使用しない
  - 既存のOpenClaw + Codex + GitHub基盤とは疎結合にする
  - mainへの直接pushは禁止
  - 最初は半自動PoCで企画品質を検証する
  - 自動化の完成度よりも、生成される企画品質を優先する

---

# 0. 全体方針

## 0.1 目標アーキテクチャ

```text
Idea Orchestrator
├── Heretic Agent
├── Cross-domain Agent
├── Human Behavior Agent
├── Device Capability Agent
├── Cliché Detector
├── Productizer
└── Build Handoff Agent
        ↓
Build Readiness Gate
        ↓
GitHub Issue
        ↓
Existing Autonomous Coding System
        ↓
OpenClaw
        ↓
Codex CLI
        ↓
Test / Commit / Push / PR
        ↓
Human Review
```

## 0.2 段階構成

| Phase | 目的 | 人間の関与 |
|---|---|---|
| Phase 1 | 半自動PoC | テーマ投入、最終案評価 |
| Phase 2 | Idea Orchestrator自動実行 | GitHub Issue作成、最終案選択 |
| Phase 3 | Build Handoff接続 | 最終案選択、PRレビュー |
| Phase 4 | Telegram連携 | A/B/C選択、PRレビュー |
| Phase 5 | 新規PJT自動生成 | リポジトリ作成承認、PRレビュー |

## 0.3 MVP完了定義

以下を満たした時点をidea-foundry V1完了とする。

- 4つの発案Agentが独立実行できる
- 初期案40件以上を生成できる
- 最初の30案を最終候補から除外できる
- 不採用案から再利用部品を抽出できる
- 第2世代案を15件以上生成できる
- Cliché Detectorが理由付きで候補を絞れる
- ProductizerがMVP企画へ変換できる
- 最終3案を異なる勝ち筋で提示できる
- 採用案から`BUILD_REQUEST.md`を生成できる
- Build Readiness Gateを通過できる
- 対象リポジトリへGitHub Issueを作成できる
- 既存自律コーディング基盤がそのIssueを処理できる
- 企画IDから実装PRまで追跡できる

---

# 1. Repository Foundation

## 1.1 Gitリポジトリ初期化

- [x] `1.1.1` `/Users/example/workplaces/idea-foundry`でGit初期化
- [x] `1.1.2` デフォルトブランチを`main`に設定
- [x] `1.1.3` `.gitignore`作成
- [x] `1.1.4` 初期commit作成
- [ ] `1.1.5` GitHubリポジトリ作成
- [ ] `1.1.6` remote origin設定
- [x] `1.1.7` main branch protection方針を文書化

### Deliverables

```text
.gitignore
README.md
docs/WBS.md
```

### Acceptance Criteria

- `git status`がclean
- `main`が存在する
- remoteへpushできる
- mainへの直接pushを通常運用で行わない方針が明記されている

### Estimated Effort

`0.25〜0.5人日`

---

## 1.2 ディレクトリ構成作成

- [x] `1.2.1` `agents/`作成
- [x] `1.2.2` `schemas/`作成
- [x] `1.2.3` `knowledge/`作成
- [x] `1.2.4` `templates/`作成
- [x] `1.2.5` `runs/`作成
- [x] `1.2.6` `state/`作成
- [x] `1.2.7` `scripts/`作成
- [x] `1.2.8` `tests/`作成
- [x] `1.2.9` `docs/`作成済み確認
- [x] `1.2.10` 各空ディレクトリへ`.gitkeep`または初期ファイル配置

### Target Structure

```text
idea-foundry/
├── agents/
├── docs/
├── knowledge/
├── runs/
├── schemas/
├── scripts/
├── state/
├── templates/
├── tests/
├── .gitignore
└── README.md
```

### Acceptance Criteria

- README記載のディレクトリ構成と実体が一致する
- 生成物と手書き設定ファイルの置き場所が明確に分離されている

### Estimated Effort

`0.25人日`

---

## 1.3 基本ドキュメント作成

- [x] `1.3.1` `README.md`
- [x] `1.3.2` `docs/ARCHITECTURE.md`
- [x] `1.3.3` `docs/OPERATIONS.md`
- [x] `1.3.4` `docs/SECURITY.md`
- [x] `1.3.5` `docs/DECISIONS.md`
- [x] `1.3.6` `docs/WBS.md`
- [x] `1.3.7` 既存企画書を`docs/PROJECT_PLAN.md`として格納
- [x] `1.3.8` 用語集`docs/GLOSSARY.md`作成

### Acceptance Criteria

- 新規参加者がREADMEから全体像を理解できる
- 既存自律コーディング基盤との境界が明記されている
- API課金を使用しない方針が明記されている

### Estimated Effort

`0.5人日`

---

# 2. Data Contract and Schemas

## 2.1 Idea Schema

- [x] `2.1.1` アイデアID形式定義
- [x] `2.1.2` 必須項目定義
- [x] `2.1.3` optional項目定義
- [x] `2.1.4` `schemas/idea.schema.json`作成
- [x] `2.1.5` 正常系サンプル作成
- [x] `2.1.6` 異常系サンプル作成
- [x] `2.1.7` schema validation test作成

### Required Fields

```text
id
title
one_line
source_agent
core_experience
target_user
target_moment
novel_element
required_capabilities
risks
final_candidate_allowed
```

### Acceptance Criteria

- 正常サンプルがvalidationを通る
- 必須項目欠落時に失敗する
- 不正なID形式を拒否する

### Estimated Effort

`0.5人日`

---

## 2.2 Evaluation Schema

- [x] `2.2.1` 評価軸定義
- [x] `2.2.2` スコア範囲定義
- [x] `2.2.3` decision値定義
- [x] `2.2.4` `schemas/evaluation.schema.json`作成
- [x] `2.2.5` 理由必須化
- [x] `2.2.6` validation test作成

### Evaluation Axes

```text
originality
experience_novelty
iphone_necessity
shareability
retention_potential
implementation_risk
cliche_risk
```

### Acceptance Criteria

- 点数のみで理由がない出力を拒否する
- `PASS`, `REVISE`, `REJECT`以外を拒否する

### Estimated Effort

`0.5人日`

---

## 2.3 Productized Idea Schema

- [x] `2.3.1` 一文コンセプト定義
- [x] `2.3.2` MVP範囲定義
- [x] `2.3.3` 非対象範囲定義
- [x] `2.3.4` 検証方法定義
- [x] `2.3.5` 撤退条件定義
- [x] `2.3.6` `schemas/productized-idea.schema.json`作成
- [x] `2.3.7` validation test作成

### Acceptance Criteria

- MVP範囲と非対象範囲の両方が必須
- 成功条件と撤退条件が必須
- 技術リスクと需要リスクが区別される

### Estimated Effort

`0.5人日`

---

## 2.4 Build Request Schema

- [x] `2.4.1` 対象リポジトリ定義
- [x] `2.4.2` implementation phase定義
- [x] `2.4.3` acceptance criteria定義
- [x] `2.4.4` protected scope定義
- [x] `2.4.5` verify command定義
- [x] `2.4.6` `schemas/build-request.schema.json`作成
- [x] `2.4.7` validation test作成

### Acceptance Criteria

- 対象リポジトリ不明の場合は失敗
- 受入条件が空の場合は失敗
- 実装範囲と非対象範囲が必須
- verify方法が定義されている

### Estimated Effort

`0.5〜1人日`

---

# 3. Agent Definition

## 3.1 Idea Orchestrator

- [x] `3.1.1` 責務定義
- [x] `3.1.2` 入力形式定義
- [x] `3.1.3` 出力形式定義
- [x] `3.1.4` Agent呼び出し順序定義
- [x] `3.1.5` 再試行ルール定義
- [x] `3.1.6` 停止条件定義
- [x] `3.1.7` `agents/orchestrator.md`作成
- [ ] `3.1.8` テスト用テーマで手動確認

### Acceptance Criteria

- 自らアイデアを過剰生成しない
- 各Agentへ必要最小限の情報のみ渡す
- 発案・批評・MVP化を混同しない

### Estimated Effort

`0.5人日`

---

## 3.2 Heretic Agent

- [x] `3.2.1` 前提破壊ルール定義
- [x] `3.2.2` 禁止パターン定義
- [x] `3.2.3` 12案生成ルール定義
- [x] `3.2.4` schema準拠出力定義
- [x] `3.2.5` `agents/heretic.md`作成
- [ ] `3.2.6` 手動テスト

### Acceptance Criteria

- 実現可能性だけを理由に案を狭めない
- 既存アプリの単純拡張が中心にならない
- 10案以上がschema準拠で出力される

### Estimated Effort

`0.25〜0.5人日`

---

## 3.3 Cross-domain Agent

- [x] `3.3.1` 構造移植ルール定義
- [x] `3.3.2` 単なる機能追加禁止
- [x] `3.3.3` 組み合わせ距離ルール定義
- [x] `3.3.4` `agents/cross-domain.md`作成
- [ ] `3.3.5` 手動テスト

### Acceptance Criteria

- 各案に移植元構造と移植先が記載される
- 「○○版HABIT」中心にならない

### Estimated Effort

`0.25〜0.5人日`

---

## 3.4 Human Behavior Agent

- [x] `3.4.1` 観察対象定義
- [x] `3.4.2` 課題解決偏重の禁止
- [x] `3.4.3` 感情変化の記載必須化
- [x] `3.4.4` `agents/human-behavior.md`作成
- [ ] `3.4.5` 手動テスト

### Acceptance Criteria

- 各案に利用場面と感情変化がある
- 人間の行動観察から企画が導かれている

### Estimated Effort

`0.25〜0.5人日`

---

## 3.5 Device Capability Agent

- [x] `3.5.1` iPhone capability一覧作成
- [x] `3.5.2` 本来用途以外の解釈ルール定義
- [x] `3.5.3` OS権限リスク記載
- [x] `3.5.4` `agents/device-capability.md`作成
- [x] `3.5.5` `knowledge/device-capabilities.md`作成
- [ ] `3.5.6` 手動テスト

### Acceptance Criteria

- 各案に利用する端末機能がある
- 端末機能の単純利用だけで終わらない
- 必要権限が記載される

### Estimated Effort

`0.5人日`

---

## 3.6 Cliché Detector

- [x] `3.6.1` 既視感判定基準定義
- [x] `3.6.2` 即時失格ルール定義
- [x] `3.6.3` 評価schema準拠
- [x] `3.6.4` 比較評価ルール定義
- [x] `3.6.5` `agents/cliche-detector.md`作成
- [x] `3.6.6` `knowledge/rejected-patterns.md`作成
- [ ] `3.6.7` 手動テスト

### Acceptance Criteria

- 点数だけでなく理由を返す
- 「AIを付けただけ」を落とせる
- 全案を落とした場合の再変異条件が定義されている

### Estimated Effort

`0.5人日`

---

## 3.7 Productizer

- [x] `3.7.1` MVP化ルール定義
- [x] `3.7.2` コア体験保持ルール定義
- [x] `3.7.3` 2週間検証ルール定義
- [x] `3.7.4` 非対象範囲必須化
- [x] `3.7.5` 撤退条件必須化
- [x] `3.7.6` `agents/productizer.md`作成
- [ ] `3.7.7` 手動テスト

### Acceptance Criteria

- MVPが単なる機能一覧にならない
- 企画の新規性の核が明記される
- 2週間以内の検証方法がある

### Estimated Effort

`0.5人日`

---

## 3.8 Build Handoff Agent

- [x] `3.8.1` 企画から実装指示への変換ルール定義
- [x] `3.8.2` BUILD_REQUEST形式定義
- [x] `3.8.3` 受入条件変換ルール定義
- [x] `3.8.4` 非対象範囲維持ルール定義
- [x] `3.8.5` `agents/build-handoff.md`作成
- [ ] `3.8.6` 手動テスト

### Acceptance Criteria

- 実装側が追加解釈なしで着手可能
- 企画意図と実装範囲が分離されている
- 対象外項目が明確

### Estimated Effort

`0.5〜1人日`

---

# 4. Templates and Knowledge Base

## 4.1 Templates

- [ ] `4.1.1` `templates/brief.md`
- [ ] `4.1.2` `templates/raw-ideas.md`
- [ ] `4.1.3` `templates/idea-graveyard.md`
- [ ] `4.1.4` `templates/reusable-parts.md`
- [ ] `4.1.5` `templates/cliche-review.md`
- [ ] `4.1.6` `templates/productized-ideas.md`
- [ ] `4.1.7` `templates/final-report.md`
- [ ] `4.1.8` `templates/build-request.md`
- [ ] `4.1.9` `templates/github-issue.md`

### Acceptance Criteria

- 全Agentの出力先がテンプレートと一致する
- run間で比較しやすい形式になっている

### Estimated Effort

`0.5人日`

---

## 4.2 Knowledge Base

- [x] `4.2.1` `knowledge/rejected-patterns.md`
- [ ] `4.2.2` `knowledge/past-products.md`
- [ ] `4.2.3` `knowledge/evaluation-rubric.md`
- [x] `4.2.4` `knowledge/device-capabilities.md`
- [ ] `4.2.5` `knowledge/platform-constraints.md`
- [ ] `4.2.6` `knowledge/legal-risk-checklist.md`
- [ ] `4.2.7` 更新責任と更新タイミング定義

### Important Rule

- 発案Agentには`past-products.md`を見せない
- Cliché DetectorとOrchestratorのみ重複確認で参照する
- 発案Agentには必要な制約だけ渡す

### Estimated Effort

`0.5〜1人日`

---

# 5. Semi-Automatic PoC Runner

## 5.1 Run Initialization

- [ ] `5.1.1` run ID生成
- [ ] `5.1.2` run directory作成
- [ ] `5.1.3` input保存
- [ ] `5.1.4` `00_BRIEF.md`生成
- [ ] `5.1.5` state初期化
- [ ] `5.1.6` `scripts/init_run.*`作成

### Run ID Example

```text
2026-07-27-daily-adventure
```

### Acceptance Criteria

- 同一run IDを重複作成しない
- 入力テーマと制約がrun内に保存される
- 途中再開に必要なstateが保存される

### Estimated Effort

`0.5人日`

---

## 5.2 Initial Idea Generation

- [ ] `5.2.1` Heretic Agent実行
- [ ] `5.2.2` Cross-domain Agent実行
- [ ] `5.2.3` Human Behavior Agent実行
- [ ] `5.2.4` Device Capability Agent実行
- [ ] `5.2.5` 各出力schema validation
- [ ] `5.2.6` 失敗時1回再試行
- [ ] `5.2.7` 4成果物保存

### Deliverables

```text
01_HERETIC_IDEAS.md
02_CROSS_DOMAIN_IDEAS.md
03_HUMAN_BEHAVIOR_IDEAS.md
04_DEVICE_IDEAS.md
```

### Acceptance Criteria

- 合計40案以上
- Agent間の直接参照なし
- schema違反出力が検知される
- 1Agent失敗でも残りで継続できる

### Estimated Effort

`1〜1.5人日`

---

## 5.3 Merge and Deduplication

- [ ] `5.3.1` アイデア統合
- [ ] `5.3.2` ID再付与
- [ ] `5.3.3` 類似案判定
- [ ] `5.3.4` 重複案統合
- [ ] `5.3.5` origin追跡
- [ ] `5.3.6` `05_RAW_IDEAS.md`生成

### Acceptance Criteria

- 各案の発生元Agentが追跡できる
- 重複統合理由が記録される
- アイデア本文が失われない

### Estimated Effort

`0.5〜1人日`

---

## 5.4 First 30 Exclusion

- [ ] `5.4.1` 生成順を統合後に確定
- [ ] `5.4.2` 最初の30案を採用禁止
- [ ] `5.4.3` `final_candidate_allowed=false`
- [ ] `5.4.4` 不採用理由生成
- [ ] `5.4.5` `06_IDEA_GRAVEYARD.md`生成

### Important Rule

発案Agentには「最初の30案を採用禁止する」ルールを知らせない。

### Acceptance Criteria

- 30案が最終候補へ進めない
- 30案すべてに不採用理由がある
- 削除ではなく履歴として保存される

### Estimated Effort

`0.5人日`

---

## 5.5 Reusable Parts Extraction

- [ ] `5.5.1` ユーザー心理抽出
- [ ] `5.5.2` 操作構造抽出
- [ ] `5.5.3` 時間構造抽出
- [ ] `5.5.4` センサー利用抽出
- [ ] `5.5.5` 世界観抽出
- [ ] `5.5.6` 共有成果物抽出
- [ ] `5.5.7` `07_REUSABLE_PARTS.md`生成

### Acceptance Criteria

- 各部品に出典idea IDがある
- 単語だけでなく再利用方法が記載される
- 同じ部品が過剰重複しない

### Estimated Effort

`0.5人日`

---

## 5.6 Mutation Generation

- [ ] `5.6.1` 奇妙化mutation
- [ ] `5.6.2` 人間性強化mutation
- [ ] `5.6.3` 部品再結合mutation
- [ ] `5.6.4` 15〜30案生成
- [ ] `5.6.5` schema validation
- [ ] `5.6.6` `08_MUTATED_IDEAS.md`生成

### Acceptance Criteria

- 元案と変異内容が追跡できる
- 少なくとも15案生成される
- 初期案の単純言い換えに終わらない

### Estimated Effort

`0.5〜1人日`

---

## 5.7 Cliché Review

- [ ] `5.7.1` 即時失格判定
- [ ] `5.7.2` スコアリング
- [ ] `5.7.3` 比較評価
- [ ] `5.7.4` 6〜10案へ絞り込み
- [ ] `5.7.5` 全落ち時の再変異
- [ ] `5.7.6` `09_CLICHE_REVIEW.md`
- [ ] `5.7.7` `10_SHORTLIST.md`

### Acceptance Criteria

- 各案に判定理由がある
- 上位案が同じパターンに偏らない
- 全落ち時に1回だけ再変異する

### Estimated Effort

`0.5〜1人日`

---

## 5.8 Productization

- [ ] `5.8.1` 一文コンセプト
- [ ] `5.8.2` 対象ユーザー
- [ ] `5.8.3` 利用場面
- [ ] `5.8.4` 初回体験
- [ ] `5.8.5` 継続理由
- [ ] `5.8.6` MVP範囲
- [ ] `5.8.7` 非対象範囲
- [ ] `5.8.8` 技術構成
- [ ] `5.8.9` 2週間検証
- [ ] `5.8.10` 撤退条件
- [ ] `5.8.11` `11_PRODUCTIZED_IDEAS.md`

### Acceptance Criteria

- 全案がproductized schemaを通る
- コア体験が失われていない
- 2週間で核を検証可能
- MVPが1PRまたは少数Issueへ分割可能

### Estimated Effort

`0.5〜1人日`

---

## 5.9 Final Report

- [ ] `5.9.1` Most Original選出
- [ ] `5.9.2` Most Shareable選出
- [ ] `5.9.3` Fastest Validation選出
- [ ] `5.9.4` 推奨順位
- [ ] `5.9.5` 比較表作成
- [ ] `5.9.6` `12_FINAL_REPORT.md`生成

### Acceptance Criteria

- 3案が異なる勝ち筋である
- 総合点の単純上位3件ではない
- 人間が選択に必要な情報が1ファイルにまとまる

### Estimated Effort

`0.25〜0.5人日`

---

# 6. PoC Evaluation

## 6.1 Baseline Comparison

- [ ] `6.1.1` 通常プロンプトで20案生成
- [ ] `6.1.2` idea-foundryで同一テーマを実行
- [ ] `6.1.3` 既視感比較
- [ ] `6.1.4` 驚き比較
- [ ] `6.1.5` 実装意欲比較
- [ ] `6.1.6` 評価結果を保存

### Evaluation Scale

```text
1: 既存サービスそのもの
2: ほぼ既存
3: 一部新しい
4: 明確に新しい
5: 自分では思いつかなかった
```

### Acceptance Criteria

- 3テーマ中2テーマ以上で通常生成を上回る
- 少なくとも1案に試作意欲がある
- Agent追加によるコストに見合う差がある

### Estimated Effort

`0.5〜1人日`

---

## 6.2 Go / No-Go Gate

- [ ] `6.2.1` 企画品質評価
- [ ] `6.2.2` Codex利用量評価
- [ ] `6.2.3` 実行安定性評価
- [ ] `6.2.4` 人間介入回数評価
- [ ] `6.2.5` V1自動化Go/No-Go
- [ ] `6.2.6` `docs/POC_EVALUATION.md`作成

### Go Criteria

- 企画品質改善が確認できる
- 1ランの実行コストが許容範囲
- 中間成果物が再利用可能
- 手動運用で重大な破綻がない

---

# 7. Automated Orchestrator V1

## 7.1 GitHub Issue Trigger

- [ ] `7.1.1` `type:idea-run`ラベル定義
- [ ] `7.1.2` Issue本文入力形式定義
- [ ] `7.1.3` 対象Issue検知
- [ ] `7.1.4` 二重実行防止
- [ ] `7.1.5` 状態ラベル更新
- [ ] `7.1.6` 完了コメント
- [ ] `7.1.7` エラーコメント

### Acceptance Criteria

- 同一Issueから複数runを同時起動しない
- run IDがIssueに書き戻される
- 完了時にFinal Reportへの参照が残る

### Estimated Effort

`1〜2人日`

---

## 7.2 State Management

- [ ] `7.2.1` run state定義
- [ ] `7.2.2` step単位状態保存
- [ ] `7.2.3` checkpoint作成
- [ ] `7.2.4` 途中再開
- [ ] `7.2.5` stale lock検知
- [ ] `7.2.6` `state/current-run.json`
- [ ] `7.2.7` `state/run-history.jsonl`

### States

```text
ready
briefing
generating
merging
excluding
mutating
reviewing
productizing
completed
failed
blocked
```

### Acceptance Criteria

- 任意step失敗後にそのstepから再開可能
- 完了済みAgentを再実行しない
- lock破損時に安全側で停止する

### Estimated Effort

`1〜1.5人日`

---

## 7.3 Retry and Failure Handling

- [ ] `7.3.1` Agent単位再試行
- [ ] `7.3.2` schema違反再試行
- [ ] `7.3.3` Codex利用枠到達処理
- [ ] `7.3.4` timeout処理
- [ ] `7.3.5` partial success処理
- [ ] `7.3.6` エラーレポート生成

### Acceptance Criteria

- 1Agent失敗で全体停止しない
- 同一失敗を無限再試行しない
- 利用枠到達時に新規runを開始しない

### Estimated Effort

`0.5〜1人日`

---

# 8. Build Handoff Integration

## 8.1 Handoff Package

- [ ] `8.1.1` `PRODUCT_BRIEF.md`
- [ ] `8.1.2` `MVP_SCOPE.md`
- [ ] `8.1.3` `USER_FLOWS.md`
- [ ] `8.1.4` `ACCEPTANCE_CRITERIA.md`
- [ ] `8.1.5` `TECHNICAL_CONSTRAINTS.md`
- [ ] `8.1.6` `BUILD_REQUEST.md`
- [ ] `8.1.7` handoff schema validation

### Acceptance Criteria

- 選択案のみhandoff対象
- 企画の核が明記される
- 実装対象と非対象が分離される
- 受入条件が検証可能

### Estimated Effort

`0.5〜1人日`

---

## 8.2 Build Readiness Gate

- [ ] `8.2.1` 必須項目確認
- [ ] `8.2.2` OS権限確認
- [ ] `8.2.3` 保存データ確認
- [ ] `8.2.4` 対象リポジトリ確認
- [ ] `8.2.5` 未決事項確認
- [ ] `8.2.6` セキュリティ確認
- [ ] `8.2.7` 法務リスク確認
- [ ] `8.2.8` Productizer自動差し戻し

### Acceptance Criteria

- 不備のあるIssueを実装側へ流さない
- 差し戻し理由が明確
- 人間質問前に自動修正を1回試行する

### Estimated Effort

`0.5〜1人日`

---

## 8.3 GitHub Issue Adapter

- [ ] `8.3.1` 実装Issueテンプレート
- [ ] `8.3.2` label付与
- [ ] `8.3.3` `product_id`付与
- [ ] `8.3.4` source runリンク
- [ ] `8.3.5` 対象リポジトリallowlist
- [ ] `8.3.6` 二重Issue防止
- [ ] `8.3.7` 元企画Issueへの書き戻し

### Labels

```text
agent:ready
type:feature
source:idea-foundry
phase:mvp
```

### Acceptance Criteria

- 同一product_id + phaseで二重Issueを作らない
- 既存自律コーディング基盤が通常Issueとして処理可能
- 元企画Issueから実装Issueへ遷移できる

### Estimated Effort

`0.5〜1人日`

---

## 8.4 Existing Coding System Integration Test

- [ ] `8.4.1` テスト用対象リポジトリ選定
- [ ] `8.4.2` 小規模BUILD_REQUEST生成
- [ ] `8.4.3` 実装Issue自動作成
- [ ] `8.4.4` OpenClaw検知
- [ ] `8.4.5` Codex実装
- [ ] `8.4.6` verify
- [ ] `8.4.7` commit / push / PR
- [ ] `8.4.8` 元企画へのPR書き戻し
- [ ] `8.4.9` end-to-end report

### Acceptance Criteria

- 企画IDからPRまで追跡可能
- 実装側に特別な手動変換が不要
- mainへ直接pushされない
- verify失敗時にPR作成を止められる

### Estimated Effort

`1〜2人日`

---

# 9. Telegram Integration

## 9.1 Notification

- [ ] `9.1.1` 企画ラン開始通知
- [ ] `9.1.2` 企画ラン完了通知
- [ ] `9.1.3` 上位3案要約
- [ ] `9.1.4` 失敗通知
- [ ] `9.1.5` 実装Issue作成通知
- [ ] `9.1.6` PR完成通知

## 9.2 Approval

- [ ] `9.2.1` A/B/C選択受付
- [ ] `9.2.2` 不正入力処理
- [ ] `9.2.3` GitHubへの承認書き戻し
- [ ] `9.2.4` 重複承認防止
- [ ] `9.2.5` 承認取消方針

### Acceptance Criteria

- 人間はA/B/C選択だけでhandoffを開始できる
- 承認内容がGitHubへ正本化される
- Telegramだけに重要判断が残らない

### Estimated Effort

`1〜2人日`

---

# 10. Project Bootstrapper（Future）

## 10.1 New Repository Creation

- [ ] `10.1.1` 人間承認Gate
- [ ] `10.1.2` GitHubリポジトリ作成
- [ ] `10.1.3` template選択
- [ ] `10.1.4` README生成
- [ ] `10.1.5` branch protection
- [ ] `10.1.6` OpenClaw allowlist追加

## 10.2 iOS Bootstrap

- [ ] `10.2.1` Xcode project生成
- [ ] `10.2.2` Bundle Identifier仮設定
- [ ] `10.2.3` Swift Package構成
- [ ] `10.2.4` unit test target
- [ ] `10.2.5` Secrets.example
- [ ] `10.2.6` verify command
- [ ] `10.2.7` initial PR

### Important Rule

新規リポジトリ作成は当面人間承認必須。

---

# 11. Future Expansion

## 11.1 Validation Agent

- [ ] 検証仮説生成
- [ ] 最小検証設計
- [ ] 成功条件
- [ ] 失敗条件
- [ ] 撤退判断材料
- [ ] 検証結果の保存

## 11.2 Market Scout Agent

- [ ] 類似サービス調査
- [ ] App Storeレビュー分析
- [ ] 競合不満抽出
- [ ] 市場・規制動向
- [ ] 実装前の外部調査Gate

### Important Rule

発案前に市場調査を入れず、Shortlist後に行う。

## 11.3 Design Agent

- [ ] 情報設計
- [ ] 主要画面
- [ ] 初回体験
- [ ] 共有成果物
- [ ] アクセシビリティ
- [ ] プロトタイプ

## 11.4 Portfolio Manager

- [ ] 複数企画管理
- [ ] 重複企画統合
- [ ] 優先順位付け
- [ ] 継続 / 保留 / 撤退
- [ ] 共通資産抽出
- [ ] 既存PJTとの競合確認

## 11.5 Feedback Loop

- [ ] 企画時予測保存
- [ ] 実装結果保存
- [ ] 検証結果保存
- [ ] 利用者反応保存
- [ ] rubric更新
- [ ] rejected-patterns更新
- [ ] Agent精度レビュー

---

# 12. Quality and Test Strategy

## 12.1 Unit Tests

- [ ] schema validation
- [ ] run ID generation
- [ ] state transition
- [ ] lock
- [ ] duplicate detection
- [ ] first 30 exclusion
- [ ] GitHub Issue payload
- [ ] Build Readiness

## 12.2 Integration Tests

- [ ] 4Agent正常系
- [ ] 1Agent失敗
- [ ] schema違反
- [ ] 全案REJECT
- [ ] Productizer差し戻し
- [ ] 二重run
- [ ] 二重Issue
- [ ] 利用枠到達
- [ ] 中断再開

## 12.3 End-to-End Tests

- [ ] テーマ投入からFinal Report
- [ ] Final選択からBUILD_REQUEST
- [ ] BUILD_REQUESTから実装Issue
- [ ] 実装IssueからPR
- [ ] PRから元企画Issue書き戻し

---

# 13. Security and Governance

## 13.1 Security

- [ ] APIキー不使用確認
- [ ] Codex認証情報非commit
- [ ] GitHub token権限最小化
- [ ] repository allowlist
- [ ] protected paths
- [ ] main直接push禁止
- [ ] secrets scan
- [ ] generated contentの機密情報チェック

## 13.2 Governance

- [ ] 企画承認者定義
- [ ] 新規リポジトリ承認者定義
- [ ] 高リスク領域Gate
- [ ] 撤退判断ルール
- [ ] 成果物保持期間
- [ ] 実験PJT archiveルール

---

# 14. Milestones

| Milestone | 内容 | 完了条件 | 目安 |
|---|---|---|---:|
| M0 | Repository Foundation | GitHub push、docs、構成完成 | 0.5〜1日 |
| M1 | Schema & Agent Definitions | 8Agent定義とschema完成 | 2〜3日 |
| M2 | Semi-Automatic PoC | 1テーマでFinal Report生成 | 2〜3日 |
| M3 | PoC Evaluation | 3テーマ比較、Go/No-Go | 1日 |
| M4 | Automated Orchestrator | GitHub Issue起点で自動run | 2〜4日 |
| M5 | Build Handoff | 実装Issue自動作成 | 1〜2日 |
| M6 | E2E Integration | 企画からPRまで接続 | 1〜2日 |
| M7 | Telegram Approval | A/B/C承認運用 | 1〜2日 |

---

# 15. Effort Summary

| Scope | Estimated Effort |
|---|---:|
| Repository Foundation | 0.5〜1人日 |
| Schemas | 2〜2.5人日 |
| Agent Definitions | 3〜4人日 |
| Semi-Automatic PoC Runner | 4〜6人日 |
| PoC Evaluation | 0.5〜1人日 |
| Automated Orchestrator | 2.5〜4.5人日 |
| Build Handoff Integration | 2.5〜5人日 |
| Telegram Integration | 1〜2人日 |
| **推奨V1合計** | **13〜20人日** |

既存自律コーディング基盤の残作業は別途管理する。  
idea-foundry側では、既存基盤のIssue入力契約を前提として接続する。

---

# 16. Recommended Immediate Sequence

次の順番で着手する。

```text
1. Repository Foundation
2. schemas
3. Agent定義
4. 半自動PoC Runner
5. 1テーマ実行
6. 出力レビュー
7. Agent / rubric修正
8. 合計3テーマ実行
9. Go / No-Go
10. GitHub Issue起点の自動化
11. Build Handoff
12. 既存自律コーディング基盤とのE2E接続
```

最初の実装単位は以下とする。

## First Implementation Task

```text
M0 Repository Foundation
├── Git初期化状態確認
├── ディレクトリ作成
├── README.md
├── docs/ARCHITECTURE.md
├── docs/SECURITY.md
├── docs/OPERATIONS.md
├── docs/WBS.md
└── 初期commit
```

## First PR

```text
Title:
chore: initialize idea-foundry project foundation
```

## First PR Acceptance Criteria

- リポジトリ構成がWBSと一致
- READMEから目的と構成が分かる
- docsにWBS、Architecture、Security、Operationsがある
- API課金を使用しない方針が明記される
- 既存自律コーディング基盤との境界が明記される
- テストまたは簡易verifyコマンドが定義される
- mainへ直接pushしていない

---

# M0 Implementation Result

- Completed items: `1.1.1`, `1.1.2`, `1.1.3`, `1.1.4`, `1.1.7`, all `1.2`, all `1.3`
- Remaining manual tasks: GitHubリポジトリ作成、remote origin設定、GitHub上のbranch protection設定
- Verification result: `./verify.sh` passed, `git diff --check` passed
- Branch: `chore/m0-repository-foundation`
- Commit: initial foundation commit on this branch

---

# M1A Implementation Result

- Completed schema items: all `2.1`, all `2.2`, all `2.3`, all `2.4`
- Completed agent definition items: `3.1.1`-`3.1.7`, `3.2.1`-`3.2.5`, `3.3.1`-`3.3.4`, `3.4.1`-`3.4.4`, `3.5.1`-`3.5.5`, `3.6.1`-`3.6.6`, `3.7.1`-`3.7.6`, `3.8.1`-`3.8.5`
- Deferred agent smoke tests: `3.1.8`, `3.2.6`, `3.3.5`, `3.4.5`, `3.5.6`, `3.6.7`, `3.7.7`, `3.8.6`
- Test result: `./verify.sh` passed; `python -m pytest -q` passed with 26 tests; valid CLI checks passed; invalid CLI check failed as expected
- Branch: `feature/m1a-data-contracts-agent-definitions`
- Commit: final M1A commit on `feature/m1a-data-contracts-agent-definitions`
- Remaining manual tasks: Agent smoke tests, Agent Runner, templates, GitHub integration, Telegram integration, remaining Knowledge Base files
