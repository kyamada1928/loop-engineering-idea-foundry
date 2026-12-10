# Startup Kit: New Product → Autonomous Loop

目的: **新しい Product / リポジトリを Production V1.1 ループに載せたあと、通常運用は Telegram 判断だけ**で回る状態にする。

この文書は Cursor / ChatGPT を毎回の中継にしないための onboard checklist です。  
Authority は常に **Telegram の human decision** です。Cursor の発言は authority ではありません。

関連詳細:

- idea-foundry 手順: `docs/OPERATIONS.md`
- Fleet ACTIVE: `koki-agent-kit/docs/FLEET_ONBOARDING.md`
- システム境界: `docs/ARCHITECTURE.md`

---

## 0. Target operating model（完成形）

```text
Product / opportunity intelligence
→ Telegram Product Decision
→ Issue Ready (Telegram)
→ live Issue + agent:ready
→ analysis
→ Telegram Write Approval
→ Codex / verification / PR
→ Telegram Merge Approval
→ merge → agent:done
→ completion feedback → next slice
→ Telegram Product Decision
```

失敗時:

```text
agent:blocked
→ Telegram Recovery Decision
→ reanalysis / stop
```

**人間の通常操作 = Telegram の APPROVE / REJECT / Recovery のみ。**

---

## 1. One-time host preflight（マシン共通・最初に1回）

新しい PJT ごとに繰り返さない。Mac mini / 運用ホストで常時 ON。

### 1.1 必須デーモン

| Component | Label / process | 役割 |
|---|---|---|
| OpenClaw gateway | `ai.openclaw.gateway` | Telegram 送受信・callback |
| idea-foundry supervisor | `com.koki.idea-foundry.production-v1-supervisor` | Product/Issue Ready 後の自動前進、Issue Ready 送信、完了観測 |
| Fleet scanner | `com.koki.agent-kit.fleet-scanner` | `agent:ready` 拾い上げ、analysis、Write/Merge Telegram、Codex dispatch |

確認:

```bash
launchctl list | rg 'openclaw.gateway|idea-foundry.production-v1|fleet-scanner'
```

### 1.2 idea-foundry supervisor のインストール

```bash
cd /Users/example/workplaces/idea-foundry

# KeepAlive=true のテンプレートを使う（false だと一度落ちたら自動前進が止まる）
cp ops/launchagents/com.koki.idea-foundry.production-v1-supervisor.plist \
  ~/Library/LaunchAgents/

launchctl bootout gui/$(id -u)/com.koki.idea-foundry.production-v1-supervisor 2>/dev/null || true
launchctl bootstrap gui/$(id -u) \
  ~/Library/LaunchAgents/com.koki.idea-foundry.production-v1-supervisor.plist
launchctl kickstart -k gui/$(id -u)/com.koki.idea-foundry.production-v1-supervisor

python3 scripts/production_v1_supervisor.py status
```

期待: `"supervisor": "running"`（active run が無くても可）。

ログ:

- `/tmp/idea-foundry-production-v1-supervisor.out.log`
- `/tmp/idea-foundry-production-v1-supervisor.err.log`

### 1.3 Fleet scanner

```bash
launchctl kickstart -k gui/$(id -u)/com.koki.agent-kit.fleet-scanner
launchctl print gui/$(id -u)/com.koki.agent-kit.fleet-scanner | rg 'state|last exit|pid'
```

### 1.4 Preflight が赤なら onboard しない

- OpenClaw gateway が死んでいる → Telegram ボタンが死ぬ
- supervisor が無い → **Telegram APPROVE しても Issue が作られない**（今回の最大の手間の原因）
- fleet-scanner が止まっている → `agent:ready` 後に analysis / Write Approval が来ない

---

## 2. New repository checklist（Product ごと）

### A. Consumer repo（実装対象）

最低限:

- [ ] GitHub repository が存在する（`owner/name`）
- [ ] ローカル canonical checkout がある
- [ ] `AGENTS.md` がある（空でない）
- [ ] `.agent-kit.yml` があり、`verificationCommands` が argv 配列
- [ ] `./verify.sh`（または kit が信頼する verification）が通る
- [ ] lifecycle labels が GitHub に存在する  
      (`agent:ready`, `agent:running`, `agent:blocked`, `agent:done`, …)
- [ ] Fleet onboarding で **ACTIVE**（`koki-agent-kit` Fleet Registry）

Fleet ACTIVE は idea-foundry が自己宣言してはいけない。kit の onboarding / Doctor / verification を通す。

参考: `koki-agent-kit/docs/FLEET_ONBOARDING.md`

### B. idea-foundry（Product Intelligence）

new-project 典型パス:

1. Human-authored Product Proposal → candidate (`IDEA-YYYY-NNN`)
2. Telegram Product Decision
3. Product Definition（必要な場合）
4. Repository Creation Approval（必要な場合）
5. Bootstrap / Fleet discovery observation
6. Initial Issue Approval → live Issue + `agent:ready`
7. 以降は §0 の loop

existing-project / next-slice パス:

1. completion feedback（`agent:done` + merged PR）  
   `python3 -m scripts.completion_feedback_bridge --repository <owner/name> --issue <n> --send-telegram`
2. Telegram Product / Improvement Decision
3. Issue Ready → live Issue + `agent:ready`
4. 以降は kit lifecycle

### C. Identity / callback 制約（必須）

Telegram `callback_data` は **64 bytes**、文字種は **`[A-Za-z0-9_.-]` のみ**。

- decision_id / run_id に **スペースを入れない**
- 長い ID は sanitize / hash（`scripts/m8_telegram_live_trial.py` の helper を使う）
- 壊れたボタンは押さず、`--repair-telegram` 等で **新しい message** を出す

---

## 3. First live Issue までの最短手順

### 3.1 New Product（初回 foundation）

```text
Host preflight PASS (§1)
→ Product artifacts in idea-foundry docs/
→ Fleet ACTIVE
→ Telegram Initial Issue Approval
→ Issue created + agent:ready
→ STOP waiting for Write Approval on Telegram
```

Cursor でやってよいのは **host preflight と Fleet ACTIVE までの準備だけ**。  
Issue 作成と `agent:ready` は Telegram Initial Issue Approval の authority。

### 3.2 Existing Product（foundation 完了後の次 slice）

```bash
cd /Users/example/workplaces/idea-foundry

# dry-run まず
python3 -m scripts.completion_feedback_bridge \
  --repository <owner/name> \
  --issue <completed-issue> \
  --dry-run

# live（1回だけ）
python3 -m scripts.completion_feedback_bridge \
  --repository <owner/name> \
  --issue <completed-issue> \
  --send-telegram
```

その後は:

1. Telegram Product Decision → APPROVE
2. supervisor が Issue Ready を送る（常駐していれば自動）
3. Telegram Issue Ready → Create Issue + Ready
4. supervisor が Issue + `agent:ready` を実行
5. fleet-scanner が analysis → Write Approval Telegram

**supervisor が常駐していれば、2〜5 で Cursor は不要。**

---

## 4. Autonomous runbook（人間は Telegram だけ）

| 来た Telegram | 押すもの | その後（自動） |
|---|---|---|
| Product / Improvement Decision | APPROVE / REJECT | APPROVE → Issue Ready 準備・送信 |
| Issue Ready | Create Issue + Ready / Reject | Issue 作成 + `agent:ready` |
| Write Approval | 承認 / 却下 | Codex → verify → PR |
| Merge Approval | 承認 / 却下 | merge → `agent:done` → feedback → 次 Product Decision |
| Recovery | REANALYZE / STOP | reanalysis or stop |

REJECT / STOP したら次 Issue を勝手に作らない。それが正しい。

---

## 5. “Cursor に聞かない” ための健全性チェック

詰まっている感覚があるとき、まずこれだけ:

```bash
# 1) daemons
launchctl list | rg 'openclaw.gateway|idea-foundry.production-v1|fleet-scanner'

# 2) idea-foundry run
cd /Users/example/workplaces/idea-foundry
python3 scripts/production_v1_supervisor.py status

# 3) GitHub Issue labels
gh issue list --repo <owner/name> --limit 5

# 4) kit claim（agent:ready 後）
ls ~/.local/state/koki-agent-kit/claims/<owner>--<name>/
```

| 症状 | 最初に疑う場所 |
|---|---|
| ボタン → “no longer active” | decision_id が callback 非互換 / 古い message を押している |
| Product APPROVE 後に何も起きない | **supervisor 未常駐** |
| Issue Ready 後に Issue が無い | supervisor が decision を消費していない / 実行失敗 |
| `agent:ready` なのに Write Approval が来ない | **fleet-scanner 停止** / claim 詰まり |
| PR merge 後に次 slice が来ない | completion feedback 未実行 / supervisor 未常駐 |

---

## 6. Hard rules（壊したら onboard やり直し）

1. Cursor / ChatGPT / GitHub comment は **承認にならない**
2. Human Gate を削除・スキップしない
3. `UNVERIFIED_EXTERNAL_DEPENDENCY` を verified に昇格させない
4. idea-foundry から consumer repo へ直接実装しない
5. Fleet `ACTIVE` を idea-foundry が自己付与しない
6. 同じ completion / decision を二重 consume / 二重 Telegram しない
7. 古い Telegram ボタンを「まだ生きている」と思わない。新しい message だけが正

---

## 7. Definition of “自律開発が始まった”

次をすべて満たすこと:

- [ ] §1 host preflight PASS（supervisor + fleet-scanner + OpenClaw）
- [ ] 対象 repo が Fleet `ACTIVE`
- [ ] 少なくとも1つの live Issue が `agent:ready` まで到達した
- [ ] Write Approval が **Telegram に自動で届いた**
- [ ] 以降の前進に Cursor 手動 `supervise` / 手動 Issue 作成が不要

ここまで来たら、新しい PJT onboard の「手間取りフェーズ」は終了。  
あとは Telegram を待つ運用に切り替える。

---

## 8. 今回の実戦で判明した落とし穴（再発防止）

1. **supervisor LaunchAgent 未インストール**  
   → Telegram は通るが Run が進まない（最大の手動ブリッジ）
2. **KeepAlive=false**  
   → supervisor が落ちたまま気づかない
3. **decision_id にスペース**（例: `AC1 Discovery`）  
   → ボタン押下で “This request is no longer active”
4. **policy free-text が `model` を誤検知**  
   → Issue draft 生成で Issue Ready 前進失敗
5. **fleet-scanner が止まっている**  
   → `agent:ready` 後に analysis / Write Approval が来ない

新しい PJT を載せる前に §1 と §5 を先に通せば、これらで Cursor に戻る必要はほぼ消える。
