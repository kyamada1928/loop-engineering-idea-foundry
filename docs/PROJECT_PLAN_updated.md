> SUPERSEDED DRAFT (revision 2026-07-29). Not canonical current-state documentation.
>
> Canonical documents: `docs/PROJECT_PLAN.md`, `docs/WBS.md`, `docs/ARCHITECTURE.md`.
> Historical numbering in this file is obsolete where it treats Project Bootstrapper as a later M9 and Feedback as M10.
> Current canonical numbering: M7 = Project Bootstrapper (DONE / FINAL GO), M8 = Telegram Product Decisions (TODO), M9 = Feedback Loop / Portfolio Learning (TODO).
> Keep this file as a historical draft. Do not treat it as current status.

# idea-foundry Project Plan
## Product Intelligence と自律コーディング基盤を接続した「企画・継続改善・自動開発システム」

- **Repository**: `idea-foundry`
- **Revision**: 2026-07-29
- **Document Type**: 企画書 / アーキテクチャ方針
- **Status**: M0 / M1A 実装済み、PoC拡張設計
- **Implementation Partner**: `koki-agent-kit`
- **Core Principle**: 「何を作るか」は idea-foundry、「どう作るか」は agent-kit
- **Integration Boundary**: GitHub Issue
- **Execution Policy**:
  - Codex CLIを実装担当とする
  - OpenAI API / `OPENAI_API_KEY` は使用しない
  - mainへの直接pushは禁止
  - 企画系Agentから対象プロダクトのコードを直接変更しない
  - agent-kitの安全境界（allowlist / worktree / verification / Quality Gate / human merge）を維持する

---

# 1. エグゼクティブサマリー

`idea-foundry` は、単なる新規アイデア生成ツールではなく、**プロダクトに対して「次に何を作るべきか」を考える Product Intelligence 層**として設計する。

論理的には2つの独立した探索系を持つ。

```text
Product Intelligence
├── New Product Discovery
│   └── 新しいプロダクトそのものを発見する
│
└── Existing Product Evolution
    └── 既存プロダクトの次の改善を発見する
```

物理的には、当面どちらも同一の `idea-foundry` リポジトリ内に実装する。ただしモジュール境界を明確にし、将来 `product-evolution` を別リポジトリへ分離できる構造にする。

両系統は最終的に共通の Handoff Contract へ収束し、GitHub Issue を介して `koki-agent-kit` に引き渡す。

```text
New Product Discovery ──────┐
                            ├─→ Handoff Contract
Existing Product Evolution ─┘
                                   ↓
                             GitHub Issue
                             + agent:ready
                                   ↓
                             koki-agent-kit
                                   ↓
                       analysis / approval / coding
                                   ↓
                         verify / repair / PR
                                   ↓
                       human review / Telegram merge
                                   ↓
                              agent:done
```

`idea-foundry` と `koki-agent-kit` は疎結合とし、idea-foundry から Codex や write pipeline を直接呼び出さない。

---

# 2. 役割分担

## 2.1 idea-foundry

責務は「何を作るか」の決定支援。

- 新規プロダクト候補の探索
- 既存プロダクトの改善候補探索
- 批評・優先順位付け
- MVP / 変更スコープへの変換
- Build / Development Handoff
- 実装Issueの生成
- 企画ID / 改善IDからPRまでのトレーサビリティ
- agent-kit実装結果のフィードバック取り込み

## 2.2 koki-agent-kit

責務は「どう安全に作るか」。

- `agent:ready` Issue検知
- read-only analysis
- Telegram human approval
- isolated workspace-write
- trusted verification
- bounded repair
- Local Quality Gate
- branch / commit / push / draft PR
- human review後のTelegram human merge
- `agent:done`
- safe worktree cleanup
- recovery / reconciliation

## 2.3 GitHub Issue

両システムの唯一の実装接続契約。

Issue本文は **untrusted task context** として扱う。以下の制御はIssue本文から変更できない。

- sandbox
- model
- branch名
- commit形式
- verification command
- protected paths
- merge policy
- force push
- main push
- Quality Gate policy

これらはagent-kit側のtrusted configurationに従う。

---

# 3. 2種類のHandoff

idea-foundryから生成される実装要求は2種類に分ける。

## 3.1 `new-project`

新しいプロダクトを立ち上げる要求。

```text
Theme
↓
New Product Discovery
↓
Productize
↓
Human Selection
↓
New Project Handoff
↓
Build Readiness
↓
Project Bootstrapper
↓
GitHub repository / local project
↓
agent-kit Fleet onboarding
↓
ACTIVE
↓
Initial implementation Issue
↓
agent:ready
```

特徴:

- 対象repoがまだ存在しない場合がある
- repository作成は当面human approval必須
- bootstrapとagent-kit onboardingが必要
- 初期MVPは巨大Issueにせず、1 Issue / 1 PR程度へ分解する

## 3.2 `existing-project`

既存プロダクトの継続改善要求。

```text
Existing managed repository
↓
Product State Analysis
↓
Improvement Discovery
↓
Prioritization
↓
Human Selection
↓
Development Handoff
↓
GitHub Issue
↓
agent:ready
```

特徴:

- 対象repoは既に存在する
- agent-kit Fleet上で `ACTIVE` であることが前提
- 基本は1改善候補 → 1 Issue → 1 PR
- 新規repo作成やbootstrapは不要

---

# 4. New Product Discovery

既存のIdea Orchestratorをこの系統に置く。

```text
New Product Discovery Orchestrator
├── Heretic Agent
├── Cross-domain Agent
├── Human Behavior Agent
├── Device Capability Agent
├── Mutation Process
├── Cliché Detector
└── Productizer
```

標準ラン:

```text
テーマ投入
↓
Brief
↓
4 Agent独立発案
↓
統合・重複除去
↓
最初の30案を最終候補から除外
↓
再利用部品抽出
↓
Mutation
↓
Cliché Review
↓
Productize
↓
Most Original / Most Shareable / Fastest Validation
↓
Human Selection
```

発案Agentには「最初の30案を採用禁止する」ルールを知らせない。

## 4.1 New Product Discoveryの成功条件

- 初期案40件以上
- IDEA_GRAVEYARD生成
- 再利用部品抽出
- 第2世代案15件以上
- Cliché Detectorが理由付きで選別
- ProductizerがMVP / out-of-scope / validation / kill criteriaを生成
- 3テーマ中2テーマ以上で通常生成より高評価
- 最終3案の少なくとも1案を「試作したい」と人間が判断

---

# 5. Existing Product Evolution

Existing Product Evolution は New Product Discovery と論理的に分離する。

新しいアプリを発想するのではなく、**既存プロダクトの現在地を理解し、次の価値ある変更を発見する**。

V1構成:

```text
Existing Product Evolution Orchestrator
├── Product State Analyst
├── Improvement Scout
├── Prioritizer
└── Development Handoff Agent
```

必要性が確認された後に以下を追加できる。

- UX Gap Scout
- Technical Debt Scout
- Growth / Feature Scout
- Platform Opportunity Scout
- Accessibility Reviewer
- Market / Feedback Scout

## 5.1 Product State Analyst

対象repoについて以下をread-onlyで整理する。

- README / docs / WBS
- current implementation
- `.agent-kit.yml`
- open Issues
- recent merged PRs
- tests / verification configuration
- known limitations
- historical decisions
- product roadmap
- 実装済み / 未実装境界

成果物例:

```text
PRODUCT_STATE.md
```

## 5.2 Improvement Scout

Product Stateを入力に改善候補を生成する。

探索カテゴリ:

- user value
- UX
- accessibility
- product completeness
- feature gap
- technical quality
- test gap
- performance
- platform opportunity
- maintainability

単なる「コード臭いからリファクタ」ではなく、ユーザー価値との接続を可能な限り示す。

## 5.3 Prioritizer

候補を以下で比較する。

- user impact
- product fit
- implementation cost
- risk
- dependency
- urgency
- learning value

点数だけでなく比較理由を必須とする。

Telegram表示イメージ:

```text
BookShelf 次の改善候補

A. 閲覧履歴から再訪導線
   Impact: High / Cost: Small

B. VoiceOver改善
   Impact: Medium / Cost: Small

C. Shelf検索改善
   Impact: High / Cost: Medium

[AをIssue化]
[BをIssue化]
[CをIssue化]
[今回は見送る]
```

## 5.4 Development Handoff

選択案を1 Issue / 1 PRを基本とする実装要求へ変換する。

必須:

- objective
- current behavior
- desired behavior
- implementation scope
- out of scope
- acceptance criteria
- known constraints
- source evidence

---

# 6. 共通Handoff Contract

New / Existingの両方を同じ契約へ収束させる。

推奨metadata:

```yaml
source_system: idea-foundry
request_type: new-project | existing-project
work_item_id: IDEA-2026-042 | EVOL-2026-018
product_id: IDEA-2026-042
target_repository: kyamada1928/BookShelf
source_run: 2026-07-29-...
implementation_phase: mvp-01
```

Issue本文:

```text
## Objective

## Context

## User / Product Value

## Implementation Scope

## Out of Scope

## Acceptance Criteria

## Known Constraints

## Source / Traceability
```

`request_type` はトレーサビリティのために使う。agent-kitの安全ポリシーを切り替える制御入力にはしない。

---

# 7. Fleet / Project Lifecycleとの接続

idea-foundryをagent-kitへ本格接続する前提として、agent-kit側にFleet管理層を追加する。

目標:

```text
/Users/example/workplaces/
├── BookShelf
├── PicTrail
├── MapAlbum
├── AirlineAtlas
├── idea-foundry
└── future-projects...
          ↓
      Fleet Discovery
          ↓
   eligible repo validation
          ↓
       onboarding
          ↓
         ACTIVE
          ↓
  M-1〜M-18 coding pipeline
```

Fleetは「すべてのフォルダ」を無条件で操作しない。

eligible条件の例:

- Git repository
- GitHub originあり
- GitHub access可能
- default branch解決可能
- agent-kit自身ではない
- managed worktreeではない
- security policyを満たす

既存PJTは一括onboardingし、今後新規作成されたeligible repoは自動発見する。

## 7.1 New Projectの場合

```text
idea-foundry
↓
new-project selected
↓
Project Bootstrapper
↓
repo作成
↓
workplacesへ配置
↓
Fleet Discovery
↓
onboarding
↓
doctor / readiness / baseline
↓
ACTIVE
↓
initial implementation Issue
```

## 7.2 Existing Projectの場合

```text
Fleet Registry
↓
ACTIVE repository
↓
Existing Product Evolution
↓
Development Handoff
↓
Issue + agent:ready
```

---

# 8. Physical Repository Structure

当面は1リポジトリ内で論理分離する。

将来分離可能な構造:

```text
idea-foundry/
├── new-product/
│   ├── orchestrator/
│   └── agents/
│
├── product-evolution/
│   ├── orchestrator/
│   └── agents/
│
├── handoff/
│   ├── schemas/
│   ├── readiness/
│   └── github/
│
├── shared/
│   ├── github/
│   ├── telegram/
│   ├── state/
│   ├── schemas/
│   └── llm/
│
├── agents/          # existing M1A assets; migration source
├── schemas/         # existing M1A assets; shared contract source
├── knowledge/
├── templates/
├── runs/
├── state/
├── tests/
└── docs/
```

既存M1A実装を破壊的に移動しない。まず論理境界をコード/APIで作り、必要になった時点で物理ディレクトリを段階的に整理する。

---

# 9. 人間の関与

## 9.1 New Product

初期運用:

1. テーマ・制約投入
2. A/B/Cから採用案選択
3. 新規repo作成が必要なら作成承認
4. agent-kit分析後に実装承認
5. GitHubでPRレビュー
6. Telegramでhuman merge

将来、十分な運用実績が得られた場合に承認回数削減を検討する。

## 9.2 Existing Product

初期運用:

1. 対象PJTまたはFleet巡回を指定
2. 改善候補A/B/Cから選択
3. agent-kit分析後に実装承認
4. GitHubでPRレビュー
5. Telegramでhuman merge

「企画としてGO」と「実repository分析後のwrite approval」は別の判断として維持する。

---

# 10. Feedback Loop

agent-kitの完了結果をidea-foundryへ戻す。

```text
Proposal
↓
Handoff
↓
Issue
↓
agent-kit
↓
PR / MERGED
↓
Implementation Result
↓
idea-foundry Product State
↓
next proposal
```

記録対象:

- Issue / PR
- implementation result
- verification / Quality Gate
- repair count
- merge result
- implementation difficulty
- predicted vs actual scope
- user / validation result（取得可能な場合）

Existing Product EvolutionはこのFeedback Loopを次回分析へ利用する。

---

# 11. Security and Governance

- OpenAI APIキーは使用しない
- GitHubへ認証情報を保存しない
- idea-foundry Agentは対象プロダクトのコードを書かない
- GitHub Issue本文をtrusted control inputとして扱わない
- main直接push禁止
- force push禁止
- automatic merge禁止
- repository allowlist / Fleet Registryによる対象制限
- protected pathsはagent-kit側のtrusted configを正本とする
- 新規repository作成は当面human approval必須
- 高リスク領域はhandoff前にhuman review
- agent-kit mergeはGitHub human review後のTelegram明示操作のみ

---

# 12. 現在の実装状態

既存ファイルから引き継ぐ実装済み項目:

## M0 Repository Foundation

- Git初期化 / main
- `.gitignore`
- README
- docs
- ディレクトリ基盤
- main direct push禁止方針
- `./verify.sh` PASS
- `git diff --check` PASS

残作業:

- GitHub repository作成
- remote origin
- GitHub branch protection

## M1A Data Contracts / Agent Definitions

実装済み:

- idea schema
- evaluation schema
- productized idea schema
- build request schema
- Idea Orchestrator
- Heretic
- Cross-domain
- Human Behavior
- Device Capability
- Cliché Detector
- Productizer
- Build Handoff Agent
- rejected patterns
- device capabilities
- schema tests

検証:

- `./verify.sh` PASS
- `python -m pytest -q` PASS / 26 tests

未実施:

- Agent smoke tests
- PoC Runner
- templates一式
- remaining knowledge base
- GitHub integration
- Telegram integration
- Existing Product Evolution
- Fleet / Bootstrap integration

---

# 13. 実装ロードマップ

## Phase A — New Product PoC完成

現在のM1Aを活かし、既存Idea Orchestratorの企画品質を検証する。

## Phase B — Existing Product Evolution PoC

既存repoをread-only分析し、3つ程度の改善候補を生成・優先順位付けできるようにする。

## Phase C — Common Handoff Contract

`new-project` / `existing-project` を共通Build Requestへ統合する。

## Phase D — agent-kit Fleet

既存全eligible repoへの一括onboardingと、将来repoの自動discoveryを実装する。

## Phase E — GitHub Issue Integration

選択案から実装Issue + `agent:ready` を作成し、agent-kitへ接続する。

## Phase F — Telegram Product Decisions

新規案A/B/C、既存改善A/B/Cの選択をTelegramから行う。

## Phase G — Project Bootstrapper

new-projectのrepo作成・初期設定・Fleet ACTIVE化をhuman approval付きで行う。

## Phase H — Feedback / Portfolio

実装結果・利用結果を次回のNew Product / Product Evolutionへ戻す。

---

# 14. 成功指標

## New Product

- 通常生成より既視感が低い
- 3案が異なる勝ち筋
- 少なくとも1案を試作したい
- MVPが実装可能な単位へ落ちる

## Existing Product

- repositoryの現在地を正しく要約できる
- 既実装機能の重複提案が少ない
- 改善案がユーザー価値または品質価値へ接続される
- 1 Issue / 1 PR程度へ分割できる
- 人間が「次にやりたい」と判断する候補が少なくとも1つある

## Integration

- handoff後に手動コピペ不要
- 二重Issue生成なし
- target repo誤選択なし
- agent-kitが通常Issueとして処理可能
- work_item_idからPR / mergeまで追跡可能

---

# 15. 重要な非目標

初期版では以下を行わない。

- idea-foundryからCodex write pipelineを直接起動
- AI判断だけで新規repoを大量作成
- AI判断だけで全改善候補を自動実装
- agent-kit安全ポリシーをIssue本文から変更
- App Store自動公開
- 外部ユーザーへの無許可接触
- 完全自動の撤退判断
- auto merge

---

# 16. 最終方針

全体像:

```text
                    Product Intelligence
                           │
             ┌─────────────┴─────────────┐
             │                           │
     New Product Discovery      Existing Product Evolution
             │                           │
     「新しく何を作る？」        「次に何を良くする？」
             │                           │
             └─────────────┬─────────────┘
                           ↓
                      Handoff Layer
                           ↓
           ┌───────────────┴────────────────┐
           │                                │
     existing project                 new project
           │                                │
           │                         Project Bootstrapper
           │                                │
           └──────────────┬─────────────────┘
                          ↓
                    agent-kit Fleet
                          ↓
                    GitHub Issue
                    + agent:ready
                          ↓
                     koki-agent-kit
                          ↓
                 Autonomous Coding
                          ↓
              Human Review / Merge
                          ↓
                    Feedback Loop
```

`idea-foundry` は企画部門、`koki-agent-kit` は開発部門、GitHub Issueは発注書として扱う。

当面は `New Product Discovery` と `Existing Product Evolution` を同一リポジトリ内の独立モジュールとして実装する。Product Evolutionが十分に大きくなった場合のみ、別repositoryへの分離を検討する。
