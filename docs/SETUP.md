# idea-foundry

idea-foundry は Product Intelligence 層です。新規プロダクトの発見と既存プロダクトの改善提案を行い、人間の判断を経て Common Handoff を作り、GitHub Issue + `agent:ready` で `koki-agent-kit` へ引き渡します。対象プロダクトのアプリケーションコードは idea-foundry が直接書きません。実装・検証・PR は `koki-agent-kit` と Codex CLI の責務です。

## 解決する課題

- AIが頻出アイデアへ収束しやすい問題
- 早期に一案へ固執して探索が浅くなる問題
- 発案、批評、MVP化、実装指示の責務が混ざる問題
- 企画システムと実装システムの境界が曖昧になる問題

## 現在のシステム境界

```text
idea-foundry
  → product discovery / evolution
  → human decision
  → Common Handoff
  → GitHub Issue + agent:ready
  → koki-agent-kit
  → Codex execution / verification
  → PR
  → human approval / merge
```

新規プロダクトの場合:

```text
idea-foundry
  → candidate selection
  → human product definition（必要な場合）
  → explicit repository creation approval
  → Project Bootstrapper
  → Fleet onboarding / ACTIVE
  → initial implementation Issue
  → koki-agent-kit
```

Telegram の write approval / merge は `koki-agent-kit` 側の既存機能です。idea-foundry の M8（企画判断の Telegram 化）は未実装です。

## ディレクトリ

- `agents/`: New Product / Existing Product の Agent 定義
- `docs/`: 設計、運用、セキュリティ、WBS、評価証跡
- `knowledge/`: 企画に使う知識や参照資料
- `runs/`: ローカル run 成果物（原則ソース管理しない）
- `schemas/`: データ契約
- `scripts/`: 決定論的 runner、handoff、bootstrap、検証補助
- `state/`: 再開用状態
- `templates/`: 人間向け出力テンプレート
- `tests/`: 契約テストと決定論的 runner テスト

## 開発方針

実装担当は Codex CLI です。通常フローでは Cursor を使用しません。OpenAI API および `OPENAI_API_KEY` は使用せず、ChatGPT 認証の Codex CLI を利用します。`main` への直接 push は禁止し、作業ブランチで検証してからレビューします。

idea-foundry は対象プロダクトリポジトリへ直接コードを書きません。実装 write 権限は `koki-agent-kit` にあります。

## 現在のフェーズ

M3 = DONE / GO。M4 = DONE / FINAL GO。M5 = DONE。M6 = EXTERNAL DEPENDENCY DONE。M7 = DONE / FINAL GO。idea-foundry V1 の正本基準は満たしています。

次は M8 Telegram Product Decisions です。M9 Feedback Loop / Portfolio Learning は未着手です。

実 E2E 証跡:

- Existing Product: BookShelf EVO-001 → Issue #25 → merged PR #26 → `agent:done`
- New Product: `kyamada1928/return-deadline-theater` → Fleet `ACTIVE` → Issue #2 → human `agent:ready` → merged PR #3 (`cb57630`) → `agent:done`

詳細は [docs/WBS.md](docs/WBS.md) と [docs/IMPLEMENTATION_SUMMARY.md](docs/IMPLEMENTATION_SUMMARY.md) を正本にします。

## セットアップ

```bash
cd /Users/example/workplaces/idea-foundry
chmod +x verify.sh
./verify.sh
```

Python方針は3.12です。ローカルにPython 3.12がない場合でも既存環境は破壊せず、利用可能なPython 3.xで検証します。

開発依存関係:

```bash
python3 -m venv .venv
. .venv/bin/activate
python -m pip install -r requirements-dev.txt
```

## verify方法

```bash
./verify.sh
python3 -m pytest -q
# In normal development only, when git commands are allowed:
git diff --check
```

Schema validation CLI:

```bash
python3 scripts/validate_json.py \
  --schema schemas/idea.schema.json \
  --document schemas/examples/idea.valid.json
```

機械処理される成果物はJSONを正本とし、Markdownは人間向け表示とレビュー補助に限定します。

運用コマンドの分類（dry-run / 制御付き mutation / 人間承認）は [docs/OPERATIONS.md](docs/OPERATIONS.md) を正本にします。

## ドキュメント

- [ARCHITECTURE.md](docs/ARCHITECTURE.md)
- [OPERATIONS.md](docs/OPERATIONS.md)
- [SECURITY.md](docs/SECURITY.md)
- [GLOSSARY.md](docs/GLOSSARY.md)
- [DECISIONS.md](docs/DECISIONS.md)
- [WBS.md](docs/WBS.md)
- [IMPLEMENTATION_SUMMARY.md](docs/IMPLEMENTATION_SUMMARY.md)
- [PROJECT_PLAN.md](docs/PROJECT_PLAN.md)

2026-07-29 時点の拡張ドラフト `docs/WBS_updated.md` と `docs/PROJECT_PLAN_updated.md` は正本ではありません。そこでの M8 / M9 / M10 番号は旧番号です。

## 非目標

- 対象プロダクトリポジトリへの直接コード変更
- 人間確認なしの `agent:ready` 付与
- 人間承認なしの新規リポジトリ作成
- OpenAI API課金を使う処理
- App Store公開や外部サービス契約の自動化
- M8 の idea-foundry 側 Telegram 企画判断フロー（未実装）
- M9 の feedback loop / portfolio learning（未実装）

GitHub Issue の CLI は draft / dry-run のみです。ライブ Issue 作成は注入された mutation 境界であり、自動作成ではありません。

## agent-kit / Fleetとの境界

`koki-agent-kit` との接続は GitHub Issue + `agent:ready` を境界に行います。idea-foundry は企画、批評、MVP化、Common Handoff、承認済み新規リポジトリの Fleet-ready scaffold までを責務とし、コード変更、テスト、commit、push、PR、Fleet 認可は agent-kit 側の trusted configuration と Fleet 状態に従って処理します。

Handoff Issue に含める `source_system`、`request_type`、`work_item_id` などのメタデータは監査と追跡用です。sandbox、検証コマンド、merge policy、対象リポジトリの許可状態を切り替える制御入力として扱いません。
