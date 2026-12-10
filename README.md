# loop idea-foundry — AI エージェント自律開発ループの企画層

「次に何を作るか」を決める層です。新しいプロダクトの候補出しと既存プロダクトの改善案づくりを行い、**人間の判断を経たものだけ**を GitHub Issue にして、実行層の [loop-engineering-agent-kit](https://github.com/kyamada1928/loop-engineering-agent-kit) に渡します。実装が終わると、その結果（merge された PR、満たした受け入れ条件）を学習データとして取り込み、次の候補選びに反映します。

> 自宅の Mac mini で常時動かしている非公開リポジトリのスナップショットです。運用上の ID やパス、一部のプロダクト名は架空のものに置き換えてあります。ライセンスは付けていません（閲覧用）。

## 全体像

```mermaid
flowchart LR
    D[候補の発見<br/>新規 / 既存改善] --> E[評価・批評<br/>MVP 化]
    E --> H{人間の判断<br/>Telegram / Discord}
    H -->|採用| HO[Common Handoff<br/>スキーマで検証]
    HO --> IS[GitHub Issue<br/>+ agent:ready]
    IS --> KIT[実行層<br/>agent-kit]
    KIT -->|merged PR / agent:done| FB[Feedback Loop<br/>結果の正規化・学習]
    FB --> D
    H -->|却下・保留| D
```

## 解決したかった問題

- AI に企画させると、よくあるアイデアに収束しやすい
- 早い段階で1案に固執して、探索が浅くなる
- 発案、批評、MVP 化、実装指示の責務が混ざる
- 企画するシステムと実装するシステムの境界があいまいになる

そこで、企画層は **対象プロダクトのコードを一切書かない**、書き込み権限は実行層だけが持つ、という境界を引いています。

## 設計のポイント

| ポイント | 実装 |
|---|---|
| データ契約で受け渡す | Handoff、候補、評価などを JSON Schema（51ファイル）で定義し、受け渡しのたびに検証する |
| 人間の判断を正本にする | プロダクト採用・Issue 化・リポジトリ作成は、人間の判断ログがないと進まない |
| 決定的な処理を優先する | 候補の選択や状態遷移は決定的なスクリプトで行い、LLM に任せるのは企画の中身だけ |
| ループを閉じる | 実装結果を正規化して学習コンテキストにし、完了済み・却下済みの案を次の候補から除く |
| 常駐と回復 | supervisor が定期的に状態を観測し、止まった Run を安全に再開・置き換えする |

## 実際に回った例

- **既存プロダクトの改善**：本棚アプリの改善案 → 人間が採用 → Issue 化 → 実行層が実装 → PR merge → `agent:done` → 学習に反映
- **新規プロダクト**：候補の選定 → 人間がプロダクト定義とリポジトリ作成を承認 → リポジトリを自動で立ち上げ → Fleet に登録 → 最初の実装 Issue → PR merge

## 技術

Python 3.12、pytest、JSON Schema、GitHub CLI、Codex CLI、OpenClaw（Telegram / Discord 連携）、macOS LaunchAgent

## 規模とテスト

| 項目 | 値 |
|---|---|
| コード | `scripts/` 約18,800行 |
| テスト | 108ファイル、933件（pytest） |
| スキーマ | 51ファイル |
| 開発 | 非公開リポジトリで PR 約115件 |

```bash
python3 -m venv .venv && . .venv/bin/activate
python -m pip install -r requirements-dev.txt
./verify.sh
```

既知の失敗が1件あります（`tests/test_production_v1_offpath_recovery.py::test_ambiguous_identity_does_not_pick_arbitrarily`）。

## 文書

- [docs/SETUP.md](docs/SETUP.md)：セットアップと使い方
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)：設計
- [docs/OPERATIONS.md](docs/OPERATIONS.md)：運用
- [docs/SECURITY.md](docs/SECURITY.md)：セキュリティ方針
- [docs/DECISIONS.md](docs/DECISIONS.md)：設計判断の記録
- [docs/GLOSSARY.md](docs/GLOSSARY.md)：用語集
- [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md)、[docs/WBS.md](docs/WBS.md)：計画と作業分解
