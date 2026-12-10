# Project Plan

この文書は旧仮称`ai-product-studio`時点の企画書を、現リポジトリ名`idea-foundry`の参照資料として保持したものです。旧名が本文に出る箇所は履歴上の名称であり、現在の正本名称は`idea-foundry`です。

# AI Product Studio 企画書  
## Idea Orchestrator と自律コーディング基盤を接続した「自動企画・開発システム」

- **文書種別**: 企画書 / 初期アーキテクチャ方針
- **作成日**: 2026-07-27
- **想定オーナー**: Koki Yamada
- **対象プロジェクト**: `ai-product-studio`（仮称）
- **連携先**: 既存の自律コーディングシステム（OpenClaw + Codex CLI + GitHub + Telegram）
- **ステータス**: 構想整理済み / PoC着手前

---

## 1. エグゼクティブサマリー

本企画は、AIに単発で「アイデアを20個出して」と依頼する従来型の使い方から脱却し、複数の独立した企画エージェントが発散・批評・再構成・MVP化を行うことで、**既視感の少ないプロダクト案を自律的に生成する仕組み**を構築するものである。

中核となるのは、以下のIdea Orchestrator構成である。

```text
Idea Orchestrator
├── Heretic Agent
├── Cross-domain Agent
├── Human Behavior Agent
├── Device Capability Agent
├── Cliché Detector
├── Productizer
└── Build Handoff Agent
```

本システムは、初期段階では企画案の生成と選別に特化する。採用された企画のみを、GitHub Issueを接続点として既存の自律コーディングシステムへ渡す。

```text
テーマ投入
  ↓
複数Agentによる独立発案
  ↓
最初の30案を採用禁止・部品抽出
  ↓
再結合・変異生成
  ↓
凡案排除
  ↓
MVP化
  ↓
人間が上位3案から1案選択
  ↓
Build Handoff
  ↓
GitHub Issue
  ↓
OpenClaw
  ↓
Codexによる実装・テスト・commit・PR
  ↓
人間による最終レビュー・merge
```

重要な設計思想は以下の3点である。

1. **発案する役、壊す役、現実化する役を分離する**
2. **最初に出た良さそうな案を即採用しない**
3. **企画システムと実装システムをGitHub Issueで疎結合する**

これにより、既存の自律コーディング基盤を壊さずに、「企画部門」を前段へ追加できる。

---

## 2. 背景と課題

### 2.1 現状の課題

一般的な生成AIに対し、次のような依頼を行うとする。

```text
斬新なiPhoneアプリ案を20個出して
```

この場合、生成される案は以下のような頻出パターンへ収束しやすい。

- AI日記
- 習慣化アプリ
- 位置情報HABIT
- 写真整理
- マッチングサービス
- 既存サービスのゲーム化
- 「AIが自動で○○する」形式
- 既存アプリにHABIT要素を追加したもの

これらは実現可能性や説明容易性は高い一方で、既視感が強く、初見で人に話したくなるような新規性に欠ける。

また、一つ良さそうな案が出ると、その案をすぐ深掘りしてしまうため、探索空間の大部分を確認しないまま企画を確定しやすい。

### 2.2 本企画が解決する問題

本企画では、以下を解決対象とする。

- AIが頻出アイデアから順番に出す問題
- 早期に一案へ固執する問題
- 発案者自身が自案を甘く評価する問題
- 奇抜さと実現可能性を同時に評価して凡案へ戻る問題
- 企画書と実装指示書の粒度が異なる問題
- 人間がAI間の成果物を手動でコピーする問題
- 企画から実装までの追跡性が弱い問題

---

## 3. 目的

### 3.1 最上位目的

**既存アプリの単純な延長ではないプロダクト案を、少ない人間介入で継続的に生成し、実装可能なMVPへ接続する。**

### 3.2 具体的な達成目標

1回の企画ランにおいて、以下を自動実行する。

- 初期案48件前後の生成
- 類似案の統合
- 最初の30案の採用禁止
- 不採用案からの再利用部品抽出
- 第2世代案20〜30件の生成
- 凡案・既視感の強い案の排除
- 上位6〜10案のMVP化
- 最終3案の提示
- 採用案から実装Issueを生成
- 既存自律コーディング基盤へ引き渡す

### 3.3 人間の関与目標

人間の主要操作は原則2回に限定する。

1. 企画テーマ・制約を投入する
2. 最終3案から1案を選択する

実装後は、既存自律コーディングシステムと同様に最終PRレビューを行う。

---

## 4. 非目標

初期バージョンでは、以下は対象外とする。

- AIが人間承認なしで新規プロダクトを量産すること
- 自動的な課金開始や外部サービス契約
- App Storeへの自動公開
- ユーザー調査を装った無許可の外部接触
- 新規GitHubリポジトリの無制限自動作成
- プロダクトの法務・規制適合性を完全自動で保証すること
- 市場規模や需要を高精度に予測すること
- 完全無人での本番運用判断
- Agent同士の自由討論による企画会議

---

## 5. 基本コンセプト

### 5.1 「複数人格」ではなく「複数の探索アルゴリズム」

本企画のAgentは、口調やキャラクターを変えるための人格ではない。

各Agentに以下を明示的に分ける。

- 探索対象
- 発想方法
- 禁止事項
- 参照可能な情報
- 出力形式
- 評価責任

たとえば、Heretic AgentとProductizerは同じモデルを使用していても、役割は正反対である。

- Heretic Agent: 実現可能性を一旦無視して前提を壊す
- Productizer: 斬新さを残しながら現実的なMVPへ落とす

### 5.2 発散と収束の分離

企画ランは、以下の段階へ明確に分ける。

```text
発散
↓
統合
↓
破棄・部品抽出
↓
変異
↓
批評
↓
MVP化
↓
選択
```

発案中に実装難易度や収益性を評価しない。  
一方、Productizer以降では実装可能性を厳格に評価する。

### 5.3 最初の30案を「採用禁止」にする

「最初の30案を捨てる」とは、無条件に削除することではない。

正確には以下の運用とする。

- 最初の30案は最終候補へ昇格できない
- 面白い構成部品は回収する
- 不採用理由を保存する
- 後続案の材料として再利用する

これにより、早期の案への固執を防ぎつつ、探索成果を無駄にしない。

---

## 6. システム構成

### 6.1 全体アーキテクチャ

```text
┌──────────────────────────────────┐
│           Idea Studio            │
│                                  │
│ Idea Orchestrator                │
│ ├ Heretic Agent                  │
│ ├ Cross-domain Agent             │
│ ├ Human Behavior Agent           │
│ ├ Device Capability Agent        │
│ ├ Mutation Process               │
│ ├ Cliché Detector                │
│ └ Productizer                    │
└────────────────┬─────────────────┘
                 │
                 ▼
┌──────────────────────────────────┐
│        Build Handoff Layer       │
│                                  │
│ Build Handoff Agent              │
│ Build Readiness Gate             │
│ Project Bootstrapper（将来）     │
└────────────────┬─────────────────┘
                 │ GitHub Issue
                 ▼
┌──────────────────────────────────┐
│    Existing Autonomous Coding    │
│                                  │
│ OpenClaw                         │
│   ↓                              │
│ Codex CLI                        │
│   ↓                              │
│ Test / Commit / Push / PR        │
└────────────────┬─────────────────┘
                 │
                 ▼
            Human Review
```

### 6.2 疎結合を採用する理由

Idea OrchestratorからCodexへ直接実装を依頼しない。

GitHub Issueを境界にする理由は以下である。

- 既存自律コーディング基盤を変更しすぎない
- 企画側と実装側の障害を分離できる
- 企画内容と実装履歴をGitHub上で追跡できる
- 人間承認ポイントを明確にできる
- 実装Issueの再実行や差し戻しが容易
- 将来、実装基盤を変更しても企画側への影響を抑えられる

---

## 7. Agent構成と責務

## 7.1 Idea Orchestrator

### 役割

- 企画テーマと制約の整理
- 各Agentへの入力生成
- 並列・順次実行の制御
- 成果物の収集
- ID付与
- 重複統合
- 状態管理
- 再試行
- 最終レポート生成

### やってはいけないこと

- 自ら大量のアイデアを出して他Agentを誘導する
- 発案Agentへ過去案をすべて見せる
- 中間段階で人間へ細かい確認を求める
- 実装容易性だけで上位案を決める

---

## 7.2 Heretic Agent

### 役割

既存プロダクト、アプリ、UI、利用頻度などの前提を壊す。

### 発想例

- 画面操作をなくす
- アプリを一度しか使えないようにする
- 結果を即時に表示しない
- 成功ではなく失敗を蓄積する
- ユーザーの希望通りに動かない
- 毎日使う前提を捨てる
- 保存ではなく忘却を提供する

### 初期出力

12案程度。

---

## 7.3 Cross-domain Agent

### 役割

遠い分野の「構造」を別分野へ移植する。

### 良い組み合わせ

```text
オークションの価格形成
×
休日の予定決定
```

```text
生態系の遷移
×
友人関係
```

```text
葬儀の儀式構造
×
デジタルデータの削除
```

### 悪い組み合わせ

- 家計簿にゲーム要素を追加
- 写真アプリにHABITを追加
- AIを既存機能へ追加

単なる機能追加ではなく、ルール・時間構造・インセンティブ構造を移植する。

### 初期出力

12案程度。

---

## 7.4 Human Behavior Agent

### 役割

明確な課題ではなく、名前の付いていない欲望や奇妙な人間行動から企画する。

### 観察対象

- 帰宅前に遠回りしたくなる
- 旅行先で普段と違う選択をする
- 昔の写真を削除できない
- 予定のない休日に不安を感じる
- 他人の本棚や部屋を見たくなる
- 深夜に重要でない決断をしたくなる
- 達成したことを他人には言わず残したい

### 初期出力

12案程度。

---

## 7.5 Device Capability Agent

### 役割

iPhoneや周辺デバイスの能力を、本来とは異なる意味へ再解釈する。

### 対象候補

- GPS
- 加速度センサー
- ジャイロ
- 歩数
- Bluetooth
- NFC
- カメラ
- マイク
- 写真メタデータ
- 通知
- Live Activities
- ウィジェット
- Focus
- Screen Time
- ヘルスケア情報
- 天気
- 移動状態
- 充電状態
- 端末間連携

### 再解釈例

歩数を運動量ではなく、以下として扱う。

- 日常から外れた度合い
- 生活圏の硬直度
- 街との接触量
- 迷いの量
- 行動の予測不能性

### 初期出力

12案程度。

---

## 7.6 Cliché Detector

### 役割

新しい案を出さず、凡案を落とす。

### 評価項目

- 既視感
- 説明時の驚き
- 体験の新しさ
- iPhoneである必然性
- AIを付けただけではないか
- HABIT化しただけではないか
- ゲーム化しただけではないか
- 初回だけ面白い一発ネタではないか
- 類似サービスが容易に想起されないか
- ユーザー行動が本当に変わるか

### 即時失格候補

- 「AIが自動生成する」以外に価値がない
- 既存アプリ + HABIT
- 既存アプリ + ゲーム要素
- 習慣化アプリの変形
- 投稿者が集まるまで成立しない
- 技術だけが新しく体験は古い
- 一文説明で既存サービス名がそのまま出る

---

## 7.7 Productizer

### 役割

Cliché Detectorを通過した案をMVPへ落とす。

### 出力項目

- 一文コンセプト
- 対象ユーザー
- 利用場面
- 初回体験
- 継続理由
- 共有される成果物
- 類似サービスとの差
- MVP機能
- 非対象範囲
- 技術構成
- 2週間での検証方法
- 最大の技術リスク
- 最大の需要リスク
- 撤退条件

### 重要方針

実装しやすさのために、企画の核を普通のアプリへ変質させない。

---

## 7.8 Build Handoff Agent

### 役割

企画書を、既存自律コーディングシステムが読める実装指示書へ変換する。

### 生成物

```text
PRODUCT_BRIEF.md
MVP_SCOPE.md
USER_FLOWS.md
ACCEPTANCE_CRITERIA.md
TECHNICAL_CONSTRAINTS.md
BUILD_REQUEST.md
```

### 主な変換内容

- 企画上の価値 → 実装目的
- ユーザー体験 → ユーザーフロー
- MVP → 実装範囲
- 非対象範囲 → Codexが変更してはいけない領域
- 検証方法 → 受入条件
- 技術上の不確実性 → 事前調査タスク

---

## 8. 企画ランの標準運用

## STEP 1: テーマ投入

入力例:

```text
企画テーマ:
日常を少し冒険的にするiPhoneアプリ

対象:
20〜30代の社会人

制約:
- 1人でMVPを開発可能
- iPhone固有機能を使う
- 既存HABITのコピーは禁止
- AIチャットをメイン画面にしない
- 過去に検討した本棚、写真整理、散歩ルート案は除外

重視:
- 初見で人に話したくなる
- 結果を共有できる
- 2週間以内にコア体験を試作可能
```

## STEP 2: Brief作成

Idea Orchestratorが以下を整理する。

- 目的
- 対象ユーザー
- 制約
- 禁止事項
- 評価基準
- 今回の探索範囲
- 過去案との重複条件
- 不明点に対する仮定

成果物:

```text
00_BRIEF.md
```

## STEP 3: 初期発案

4つの発案Agentを独立実行する。

```text
01_HERETIC_IDEAS.md
02_CROSS_DOMAIN_IDEAS.md
03_HUMAN_BEHAVIOR_IDEAS.md
04_DEVICE_IDEAS.md
```

各12案、合計48案を目安とする。

他Agentの回答は見せない。

## STEP 4: 統合・重複除去

以下を実施する。

- ID付与
- 類似案の統合
- 表現だけ異なる案の集約
- 共通フォーマットへの変換

成果物:

```text
05_RAW_IDEAS.md
```

## STEP 5: 最初の30案を採用禁止

最初の30案から以下を抽出する。

- ユーザー心理
- 操作方法
- センサー利用
- 世界観
- 時間構造
- 共有成果物
- 継続構造
- 収益構造

成果物:

```text
06_IDEA_GRAVEYARD.md
07_REUSABLE_PARTS.md
```

## STEP 6: 第2世代案の生成

以下の変異を行う。

- もっと奇妙にする
- もっと人間的にする
- 回収部品を再結合する
- UIをなくす
- 報酬を遅延させる
- 一度きりにする
- 目的を逆転させる
- 未来の自分を相手にする
- 失敗を価値へ変える

成果物:

```text
08_MUTATED_IDEAS.md
```

20〜30案を目安とする。

## STEP 7: Cliché Review

20〜30案から6〜10案へ絞る。

成果物:

```text
09_CLICHE_REVIEW.md
10_SHORTLIST.md
```

## STEP 8: Productize

6〜10案をMVP企画へ変換する。

成果物:

```text
11_PRODUCTIZED_IDEAS.md
```

## STEP 9: 最終3案

異なる勝ち筋で3案を選ぶ。

- Most Original
- Most Shareable
- Fastest Validation

成果物:

```text
12_FINAL_REPORT.md
```

## STEP 10: 人間選択

人間がA/B/Cから1案を選択する。

```text
AをMVP検証へ
```

## STEP 11: Build Handoff

選択案を実装指示へ変換し、Build Readiness Gateを通す。

## STEP 12: 実装Issue作成

対象リポジトリへIssueを作成し、既存自律コーディング基盤へ引き渡す。

---

## 9. Agent同士の情報共有方針

### 9.1 原則

Agent同士は自由会話させない。

### 9.2 理由

自由討論では以下が起きやすい。

- 最初に出た案へ全員が引っ張られる
- 同じ言葉や構造へ収束する
- 声の強い役割へ合意する
- 無難な折衷案になる
- 会話量と実行コストが増える
- どのAgentの貢献か追跡できない

### 9.3 推奨方式

```text
独立発案
↓
ファイル保存
↓
Orchestratorが統合
↓
次工程Agentへ必要ファイルのみ渡す
```

情報交換は原則ファイル経由とする。

---

## 10. 出力フォーマット

### 10.1 アイデア共通形式

```yaml
id: H-04
title: 未来に預ける寄り道
one_line: 今日の寄り道を半年後の自分へ預ける
source_agent: human-behavior
core_experience: 現在の行動を未来の体験へ変換する
target_moment: 仕事帰り
novel_element: 即時報酬をなくす
required_capabilities:
  - location
  - photo
  - notification
shareable_output: 過去と現在の場所比較
risks:
  - 継続利用が弱い
  - 通知許可が必要
final_candidate_allowed: false
```

### 10.2 評価形式

```yaml
idea_id: M-12
originality: 8
experience_novelty: 9
iphone_necessity: 7
shareability: 8
retention_potential: 5
cliche_risk: 2
implementation_risk: 4
decision: PASS
reason: 記録アプリではなく未来の場所体験として成立している
```

### 10.3 企画ID

全工程で共通IDを利用する。

```text
IDEA-2026-007
```

以下へ同じIDを入れる。

- 企画Issue
- 実装Issue
- ディレクトリ
- ブランチ
- commit
- PR
- レポート
- Telegram通知

---

## 11. リポジトリ構成案

```text
ai-product-studio/
├── agents/
│   ├── orchestrator.md
│   ├── heretic.md
│   ├── cross-domain.md
│   ├── human-behavior.md
│   ├── device-capability.md
│   ├── cliche-detector.md
│   ├── productizer.md
│   └── build-handoff.md
│
├── schemas/
│   ├── idea.schema.json
│   ├── evaluation.schema.json
│   ├── productized-idea.schema.json
│   └── build-request.schema.json
│
├── knowledge/
│   ├── rejected-patterns.md
│   ├── past-products.md
│   ├── evaluation-rubric.md
│   ├── device-capabilities.md
│   ├── legal-risk-checklist.md
│   └── platform-constraints.md
│
├── templates/
│   ├── brief.md
│   ├── final-report.md
│   ├── build-request.md
│   └── github-issue.md
│
├── runs/
│   └── 2026-07-27-adventure-daily/
│       ├── 00_BRIEF.md
│       ├── 01_HERETIC_IDEAS.md
│       ├── 02_CROSS_DOMAIN_IDEAS.md
│       ├── 03_HUMAN_BEHAVIOR_IDEAS.md
│       ├── 04_DEVICE_IDEAS.md
│       ├── 05_RAW_IDEAS.md
│       ├── 06_IDEA_GRAVEYARD.md
│       ├── 07_REUSABLE_PARTS.md
│       ├── 08_MUTATED_IDEAS.md
│       ├── 09_CLICHE_REVIEW.md
│       ├── 10_SHORTLIST.md
│       ├── 11_PRODUCTIZED_IDEAS.md
│       ├── 12_FINAL_REPORT.md
│       └── handoff/
│           ├── PRODUCT_BRIEF.md
│           ├── MVP_SCOPE.md
│           ├── USER_FLOWS.md
│           ├── ACCEPTANCE_CRITERIA.md
│           ├── TECHNICAL_CONSTRAINTS.md
│           └── BUILD_REQUEST.md
│
└── state/
    ├── current-run.json
    ├── locks/
    └── run-history.jsonl
```

---

## 12. GitHub Issueによる接続仕様

### 12.1 接続先Issue例

```text
Title:
[MVP] 未来の寄り道 コア体験の実装

Labels:
agent:ready
type:feature
source:idea-orchestrator
phase:mvp
product:IDEA-2026-007
```

### 12.2 Issue本文

```yaml
product_id: IDEA-2026-007
source_run: 2026-07-27-adventure-daily
target_repository: koki/new-adventure-app
implementation_phase: mvp-01
priority: high
```

```text
## 目的

今日行った寄り道を、一定期間後の自分へ預けられる
iPhoneアプリのコア体験を実装する。

## ユーザーフロー

1. ユーザーが寄り道を開始する
2. GPSで移動経路を記録する
3. 写真を1枚登録する
4. 開封日を設定する
5. 指定日まで内容を表示しない
6. 開封日に通知する

## 実装範囲

- 寄り道セッション開始・終了
- GPS経路記録
- 写真1枚の保存
- 開封日の指定
- ローカル通知
- 未開封記録一覧

## 非対象

- アカウント登録
- HABIT
- 課金
- AI生成
- バックエンド同期

## 受入条件

- 寄り道開始後に位置情報を記録できる
- 終了時に写真と開封日を保存できる
- 開封日前は写真を閲覧できない
- 開封日に通知される
- verifyが成功する
```

---

## 13. OpenClaw側のルーティング

```text
OpenClaw
├── idea-runner
│   └── type:idea-run
│
├── handoff-runner
│   └── type:build-handoff
│
└── coding-runner
    └── agent:ready
```

### 状態ラベル案

```text
idea:ready
idea:running
idea:shortlisted
idea:approved
handoff:building
handoff:ready
build:queued
build:running
pr:open
done
failed
blocked
```

---

## 14. Build Readiness Gate

実装Issue作成前に以下を確認する。

```text
□ 一文コンセプトがある
□ 対象ユーザーが明確
□ 利用場面が明確
□ 初回ユーザーフローがある
□ MVP範囲が明確
□ 非対象範囲が明確
□ 受入条件が検証可能
□ 使用するOS機能・権限が明確
□ 保存データが定義されている
□ 対象リポジトリが明確
□ 未解決事項が実装を妨げない
□ セキュリティ上の重大懸念がない
□ 法務・規制確認が必要か判断されている
```

不足時は人間へ即質問せず、まずProductizerへ自動差し戻しする。

---

## 15. 失敗時の運用

### 15.1 Agent失敗

```text
Agent失敗
↓
同じ入力で1回再試行
↓
再失敗
↓
残りAgentで続行可能か判定
```

1体の失敗ではラン全体を止めない。

### 15.2 停止条件

以下ではランを停止する。

- 入力テーマが空
- 全発案Agentが失敗
- 出力形式が統合不能
- Codex利用枠到達
- 禁止領域に該当
- GitHub認証・権限不足
- 同一runの二重実行を検知
- 状態ファイルの整合性が壊れている

### 15.3 Cliché Detectorが全案を落とした場合

不合格とせず、以下を実施する。

1. 上位の不合格案から3案を選ぶ
2. 不合格理由をMutation Agentへ渡す
3. 追加変異を1回実行する
4. 再審査する
5. それでも通過ゼロなら「企画ラン不成立」とする

### 15.4 Productizerで企画の核が消えた場合

Cliché Detectorが通過させた理由と比較し、以下を確認する。

- 新規性の核が残っているか
- 実装簡略化により普通のアプリへ戻っていないか
- MVPでも主要体験を検証できるか

不一致ならProductizerへ差し戻す。

---

## 16. セキュリティ・権限制御

### 16.1 原則

- OpenAI APIキーは使用しない
- ChatGPT認証のCodex CLIを利用する
- 認証情報はMac miniのKeychainまたはローカル設定に保持する
- GitHubへ秘密情報を保存しない
- mainへの直接pushを禁止する
- 対象リポジトリはallowlist制
- protected pathsを定義する
- 新規リポジトリ作成は初期段階では人間承認制

### 16.2 Idea Agentの書き込み権限

発案Agentは、原則として以下のみ書き込み可能とする。

```text
runs/<run-id>/
```

既存プロダクトリポジトリにはアクセスさせない。

### 16.3 Build Handoff Agentの権限

- 企画リポジトリへの成果物保存
- 対象リポジトリへのIssue作成
- コード変更権限は与えない

### 16.4 Coding Agentの権限

既存自律コーディング基盤のルールに従う。

- worktree
- branch
- test
- commit
- push
- PR
- main直接push禁止

---

## 17. コスト・利用枠に関する懸念

1回の企画ランでは、概ね以下のCodex実行が発生する。

```text
Brief作成                 1回
初期発案                  4回
統合・部品抽出            1回
変異生成                  2〜3回
Cliché Detector           1回
Productizer               1〜2回
最終集約                  1回
Build Handoff             1回
```

合計は12〜14回程度。

### 推奨運用

- 必要時のオンデマンド実行
- 1企画ランにつき1テーマ
- 同時実行数2〜4
- 枠が厳しい場合はMutation Agentを2体にする
- 途中成果物を保存し、失敗時に全工程を再実行しない
- Cliché Detector以降は必要案のみ渡す
- 長大な過去ログを全Agentへ渡さない

### 将来的な最適化

- 小さいモデルで重複排除
- 高性能モデルは変異・批評・Productizeへ集中
- スコアリングの一部をルールベース化
- 過去案検索を埋め込み検索へ移行
- Agentごとのトークン上限設定

---

## 18. 工数見積もり

## 18.1 既存自律コーディング基盤を含む全体

| 範囲 | 工数目安 |
|---|---:|
| 既存自律コーディング基盤の完成 | 5〜8人日 |
| Idea Orchestrator本体 | 5〜8人日 |
| Build Handoff接続 | 2〜3人日 |
| 結合テスト・運用調整 | 1〜3人日 |
| **合計** | **13〜20人日** |

## 18.2 Idea Orchestrator追加分

### 最小PoC

**3〜5人日**

- テーマを手動入力
- Agentを順次実行
- MD出力
- 人間が1案選択
- BUILD_REQUESTを手動で既存基盤へ渡す

### 推奨V1

**8〜12人日**

- GitHub Issue起点
- Agent独立実行
- 状態管理
- 再試行
- Build Readiness
- 実装Issue自動作成
- 元企画への書き戻し

### 完全版

**15〜25人日**

- TelegramでA/B/C承認
- 新規リポジトリ自動作成
- デザインAgent
- 市場調査Agent
- 検証結果フィードバック
- ダッシュボード
- 複数企画キュー
- 過去案DB
- 自動優先順位付け

---

## 19. 推奨導入ステップ

## Phase 0: 事前整理

- 既存自律コーディング基盤のIssue契約を確認
- `agent:ready`の入力仕様を確定
- GitHubラベル体系を整理
- `product_id`ルールを確定
- `ai-product-studio`リポジトリを作成

## Phase 1: 半自動PoC

目標: 斬新さが本当に向上するかを検証する。

実装範囲:

- 7Agentのプロンプト
- 固定ディレクトリ出力
- 手動起動
- 順次実行
- 最終3案
- IDEA_GRAVEYARD

検証:

- 異なるテーマで3回実行
- 通常の「20案生成」と比較
- 人間評価を記録
- 既視感の低下を確認

## Phase 2: Idea Orchestrator V1

目標: 企画ランをGitHub Issueから自動実行する。

実装範囲:

- run状態管理
- Agent独立実行
- 再試行
- 重複除去
- Mutation
- Cliché Review
- Productize
- Final Report
- GitHub PRまたはIssueコメント

## Phase 3: Build Handoff

目標: 採用企画を既存コーディング基盤へ渡す。

実装範囲:

- Build Handoff Agent
- Build Readiness Gate
- 実装Issue作成
- 元企画へのリンク
- PR結果の書き戻し

## Phase 4: Telegram連携

目標: 人間の操作をA/B/C選択に減らす。

実装範囲:

- 完了通知
- 企画候補要約
- 選択コマンド
- 承認結果のGitHub書き戻し

## Phase 5: Project Bootstrapper

目標: 新規プロダクトを安全に作成する。

実装範囲:

- 人間承認
- GitHubリポジトリ作成
- Xcodeプロジェクト生成
- Bundle Identifier仮設定
- README
- verify
- OpenClaw allowlist登録

---

## 20. 成功指標

### 20.1 企画品質

- 通常プロンプトとの比較で既視感が低い
- 最終3案のうち1案以上が「試作したい」と評価される
- 過去案との重複率が低い
- 説明時の驚きスコアが高い
- 一文で体験を説明できる

### 20.2 運用品質

- 人間の途中介入が0〜1回
- Agent失敗時に自動復旧できる
- 同一runの二重実行がない
- 中断後に途中から再開できる
- 全成果物が追跡可能
- 実装Issueの二重作成がない

### 20.3 実装接続品質

- Build Readiness通過後のIssueがCodexで理解可能
- 実装開始後の追加質問数が少ない
- MVP範囲外の実装が少ない
- 受入条件が自動テストまたは手動確認へ変換できる
- 企画IDからPRまで追跡できる

---

## 21. 主要な懸念と対策

## 21.1 Agentを増やしても案が似る

### 原因

- 同じコンテキスト
- 同じ評価基準
- 他Agentの案を参照
- 役割が口調の違いだけ

### 対策

- 発想アルゴリズムを明確に分ける
- 発案Agentを独立セッションにする
- 参照情報を制限する
- 出力の重複を後段で検出する
- Agentごとに禁止パターンを変える

---

## 21.2 「斬新」が「意味不明」になる

### 原因

- 奇妙な単語の組み合わせだけになる
- ユーザー行動が定義されていない
- 技術アイデアだけが先行する

### 対策

全案に以下を必須化する。

- 誰が使うか
- いつ使うか
- 何をするか
- 使った後どう感じるか
- 既存行動との違い
- 一文コンセプト

---

## 21.3 Productizerが普通のアプリへ戻す

### 原因

- 実装しやすさを優先しすぎる
- リスクをすべて削除する
- 継続率を重視して習慣化へ寄せる

### 対策

- 「企画の核」を明示する
- Cliché Detectorの通過理由をProductizerへ渡す
- MVPでも核を検証できることを必須化
- 核が消えた場合は自動差し戻し

---

## 21.4 過去案DBが逆に発想を拘束する

### 原因

全Agentへ過去案を見せると、避けようとして同じ領域へ引っ張られる。

### 対策

- 発案Agentには過去案を見せない
- Cliché Detectorのみ参照
- Orchestratorは重複確認時のみ利用
- 過去案から学ぶのは「禁止パターン」と「未使用部品」に限定

---

## 21.5 「最初の30案」が形式化する

### 原因

Agentがルールを理解し、最初の30案を意図的に雑に作る可能性がある。

### 対策

- 発案Agentには「最初の30案を捨てる」ルールを教えない
- 採用禁止処理はOrchestrator側で行う
- 全案を同じ品質で出させる
- 生成順をAgent間で混ぜてから採用禁止対象を決める方法も検討する

---

## 21.6 スコアリングが見せかけになる

### 原因

LLMの8点と9点に客観的な差がない場合がある。

### 対策

- 点数だけで決定しない
- 理由を必須化
- 比較評価を使う
- 「どちらを残すか」をペアで判定する
- 人間評価を蓄積してrubricを更新する
- Most Originalなど異なる勝ち筋で選ぶ

---

## 21.7 実装Issueが巨大化する

### 原因

ProductizerがMVPに多くの機能を含める。

### 対策

- コア体験を1つに限定
- 2週間以内の検証可能性を必須化
- 非対象範囲を明記
- Issueを1PRで完了できるサイズへ分割
- 必要ならEpicと実装Issueを分ける

---

## 21.8 新規リポジトリの乱立

### 対策

- 新規リポジトリ作成は人間承認制
- PoC段階は共通sandboxリポジトリを使う
- 一定条件を満たした企画のみ独立リポジトリ化
- 撤退企画のarchiveルールを作る

---

## 21.9 実装可能だが需要がない

### 対策

実装前にFast Validationを設計する。

- Figmaまたは簡易画面
- ランディングページ
- 10人への説明テスト
- クリックモック
- 手動オペレーションによる疑似体験
- 継続利用ではなく初回反応を測る
- 撤退条件を事前定義する

将来的にはValidation Agentを追加する。

---

## 21.10 法務・プライバシー・OS制約

位置情報、写真、マイク、ヘルスケア、連絡先などを使う企画は、アイデアとして魅力的でも実装・公開制約が大きい。

### 対策

Productizerで以下を明示する。

- 必要権限
- 保存データ
- 端末内処理かサーバー処理か
- 第三者提供
- 削除方法
- 年齢制限
- App Store Review上の懸念
- 医療・金融・位置情報など高リスク領域か

高リスク企画は、実装前に人間レビューを必須化する。

---

## 21.11 自動化の作り込み過ぎ

### 原因

企画品質を検証する前に、キュー、UI、DB、通知などを作り込む。

### 対策

- まず3〜5人日の半自動PoC
- 企画ランを3回実施
- 通常生成との比較
- 品質向上が確認できてから自動接続
- ダッシュボードは最後

---

## 22. 今後の拡張性

## 22.1 Validation Agent

採用候補について、実装前の需要検証計画を作る。

出力:

- 仮説
- 最小検証
- 対象人数
- 成功条件
- 失敗条件
- 必要素材
- 検証期間

## 22.2 Market Scout Agent

公開情報から以下を調査する。

- 類似サービス
- 市場トレンド
- 競合の不満
- App Storeレビュー
- 技術・規制動向
- 収益モデル

ただし、発案前ではなくCliché Detector後に実施する。早期に市場情報を入れると発想が既存市場へ引っ張られるためである。

## 22.3 Design Agent

- 情報設計
- 主要画面
- 初回体験
- プロトタイプ
- シェア画像
- デザイン原則
- アクセシビリティ

実装Agentとは分離する。

## 22.4 Project Bootstrapper

新規アプリの初期構築を行う。

- GitHubリポジトリ
- Xcodeプロジェクト
- Bundle Identifier
- 基本CI
- README
- Secrets.example
- verify
- issue template

初期段階では人間承認を必須とする。

## 22.5 Feedback Loop

実装後の結果をIdea Studioへ戻す。

```text
企画時の予測
↓
実装結果
↓
検証結果
↓
利用者反応
↓
Agent評価基準の更新
```

学習対象:

- 実装しにくかった案
- 初見反応が良かった案
- 継続されなかった案
- HABITで共有された成果物
- App Store審査上の問題
- 想定外の人気機能

## 22.6 Portfolio Manager

複数企画を横断して管理する。

- 類似企画の統合
- プロダクト間の競合
- 開発リソース配分
- 継続・保留・撤退
- 既存資産の再利用
- 共通コンポーネント化

## 22.7 Domain Specialist

対象領域ごとに専門Agentを追加できる。

例:

- iOS Platform Specialist
- Robotics Idea Agent
- Physical AI Agent
- Consumer Social Agent
- Travel Experience Agent
- Healthcare Risk Reviewer
- Monetization Agent

ただし、発案Agentの数を無制限に増やさない。重複と実行コストが増えるため、成果が確認できた役割だけ追加する。

## 22.8 Automatic Kill Criteria

検証結果が基準を満たさなければ自動で保留・終了候補とする。

例:

- 説明テストで関心率20%未満
- 初回体験完了率30%未満
- 技術的主要リスクが解消不能
- App Store公開条件を満たせない
- 既存競合との差が消失
- MVP工数が当初想定の3倍超

最終撤退判断は人間が行う。

---

## 23. 推奨する初期意思決定

現時点の推奨方針は以下である。

1. Idea Orchestratorは既存自律コーディング基盤と別リポジトリで作る
2. 接続点はGitHub Issueとする
3. 最初はAgent同士を自由会話させない
4. 最初の30案の採用禁止ルールはOrchestratorだけが知る
5. 過去案は発案Agentへ見せない
6. PoCでは並列処理より企画品質検証を優先する
7. 半自動PoCを3回実行してから自動化範囲を広げる
8. 新規リポジトリ作成は当面人間承認制
9. Build Handoff Agentを企画側に置く
10. 実装側は既存のIssue処理契約を可能な限り変更しない
11. 最終案は総合点順ではなく異なる勝ち筋で3案出す
12. 実装前に撤退条件を定義する

---

## 24. 初期WBS案

### A. PoC準備

- [ ] A-01 `ai-product-studio`リポジトリ作成
- [ ] A-02 ディレクトリ構成作成
- [ ] A-03 アイデア共通schema作成
- [ ] A-04 評価schema作成
- [ ] A-05 run状態schema作成
- [ ] A-06 企画Briefテンプレート作成
- [ ] A-07 Final Reportテンプレート作成

### B. Agent定義

- [ ] B-01 Orchestrator定義
- [ ] B-02 Heretic Agent定義
- [ ] B-03 Cross-domain Agent定義
- [ ] B-04 Human Behavior Agent定義
- [ ] B-05 Device Capability Agent定義
- [ ] B-06 Cliché Detector定義
- [ ] B-07 Productizer定義
- [ ] B-08 Build Handoff Agent定義

### C. 半自動企画ラン

- [ ] C-01 Brief生成
- [ ] C-02 4発案Agent実行
- [ ] C-03 48案統合
- [ ] C-04 重複除去
- [ ] C-05 最初の30案を採用禁止
- [ ] C-06 再利用部品抽出
- [ ] C-07 Mutation実行
- [ ] C-08 Cliché Review
- [ ] C-09 Productize
- [ ] C-10 Final Report生成

### D. PoC評価

- [ ] D-01 テーマ1で実行
- [ ] D-02 テーマ2で実行
- [ ] D-03 テーマ3で実行
- [ ] D-04 通常20案生成と比較
- [ ] D-05 既視感評価
- [ ] D-06 実装したい案の有無を評価
- [ ] D-07 Agent構成・rubric修正
- [ ] D-08 Go / No-Go判定

### E. 自動運用

- [ ] E-01 GitHub Issue起点
- [ ] E-02 runロック
- [ ] E-03 状態管理
- [ ] E-04 Agent再試行
- [ ] E-05 途中再開
- [ ] E-06 完了コメント
- [ ] E-07 エラーレポート
- [ ] E-08 Codex枠到達処理

### F. Build Handoff接続

- [ ] F-01 PRODUCT_BRIEF生成
- [ ] F-02 MVP_SCOPE生成
- [ ] F-03 USER_FLOWS生成
- [ ] F-04 ACCEPTANCE_CRITERIA生成
- [ ] F-05 TECHNICAL_CONSTRAINTS生成
- [ ] F-06 BUILD_REQUEST生成
- [ ] F-07 Build Readiness Gate
- [ ] F-08 対象リポジトリIssue作成
- [ ] F-09 product_id追跡
- [ ] F-10 元企画へのPR結果書き戻し

### G. Telegram連携

- [ ] G-01 企画ラン完了通知
- [ ] G-02 A/B/C候補表示
- [ ] G-03 選択結果受信
- [ ] G-04 GitHubへの承認書き戻し
- [ ] G-05 実装開始通知
- [ ] G-06 PR完成通知

---

## 25. PoCの受入条件

PoC完了条件を以下とする。

- 4発案Agentが独立して案を生成できる
- 初期案40件以上を生成できる
- IDEA_GRAVEYARDが生成される
- 不採用案から再利用部品が抽出される
- 第2世代案が15件以上生成される
- Cliché Detectorが理由付きで絞り込める
- ProductizerがMVP範囲と非対象範囲を生成できる
- Final Reportに3つの異なる勝ち筋が提示される
- 3テーマ中2テーマ以上で、人間が「通常生成より良い」と評価する
- 少なくとも1案について「試作したい」と判断できる
- 全成果物がrun単位で保存される

---

## 26. 最終方針

本企画は、単純な「AIアイデア生成ツール」ではない。

目指すものは以下である。

```text
人間がテーマを与える
↓
AIが大量に探索する
↓
AIが自ら凡案を捨てる
↓
AIが面白い部品を再構成する
↓
AIが実装可能なMVPへ変換する
↓
人間は最終候補を選ぶ
↓
既存の自律コーディング基盤が実装する
```

企画と実装を同一のAgentへ任せるのではなく、役割を分離し、GitHub Issueで接続することが本設計の中核である。

最初から完全自動化を目指さず、まずは3〜5人日の半自動PoCで「本当に斬新さが向上するか」を確認する。

PoCで企画品質の改善が確認できた場合のみ、Build Handoff、GitHub Issue連携、Telegram承認、新規リポジトリ生成へ拡張する。

**推奨する直近アクションは、既存自律コーディング基盤のM-10〜M-12を完成させた後、Idea Orchestratorの半自動PoCを別リポジトリで開始することである。**
