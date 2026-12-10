> SUPERSEDED DRAFT (revision 2026-07-29). Not canonical current-state documentation.
>
> Canonical documents: `docs/WBS.md`, `docs/PROJECT_PLAN.md`, `docs/ARCHITECTURE.md`, `docs/IMPLEMENTATION_SUMMARY.md`.
> Historical numbering in this file is obsolete: M8 = Telegram, M9 = Project Bootstrapper, M10 = Feedback.
> Current canonical numbering: M7 = Project Bootstrapper (DONE / FINAL GO), M8 = Telegram Product Decisions (TODO), M9 = Feedback Loop / Portfolio Learning (TODO).
> Keep this file as a historical draft. Do not treat its TODO table as current status.

# idea-foundry WBS

- **Project**: `idea-foundry`
- **Repository Path**: `/Users/example/workplaces/idea-foundry`
- **Documentation Path**: `/Users/example/workplaces/idea-foundry/docs`
- **Revision**: 2026-07-29
- **Status**: M0 / M1A complete, architecture expanded
- **Primary Goal**: New Product Discovery と Existing Product Evolution の2系統から実装可能なIssueを生成し、`koki-agent-kit` へ疎結合で引き渡す
- **Implementation Policy**:
  - Codex CLIを実装担当とする
  - Cursorは通常フローでは使用しない
  - OpenAI API / `OPENAI_API_KEY` は使用しない
  - mainへの直接pushは禁止
  - idea-foundryから対象プロダクトコードを直接変更しない
  - agent-kitとはGitHub Issueを境界に接続する
  - Issue本文はuntrusted task contextであり、agent-kit制御命令には使わない

---

# 0. 全体方針

## 0.1 論理アーキテクチャ

```text
Product Intelligence
├── New Product Discovery
│   ├── Heretic
│   ├── Cross-domain
│   ├── Human Behavior
│   ├── Device Capability
│   ├── Cliché Detector
│   └── Productizer
│
└── Existing Product Evolution
    ├── Product State Analyst
    ├── Improvement Scout
    ├── Prioritizer
    └── Development Handoff

             ↓ 共通化

       Handoff Contract
       ├ new-project
       └ existing-project
             ↓
        GitHub Issue
        + agent:ready
             ↓
        koki-agent-kit
```

## 0.2 物理配置

当面は同一 `idea-foundry` repository内で論理分離する。

```text
idea-foundry/
├── new-product/
├── product-evolution/
├── handoff/
├── shared/
├── agents/      # 既存M1A資産
├── schemas/     # 既存M1A資産
├── knowledge/
├── templates/
├── runs/
├── state/
├── tests/
└── docs/
```

既存資産を即時に破壊的移動しない。論理境界を先に作る。

## 0.3 Handoff種別

```text
new-project
existing-project
```

`request_type` はtracing用途。agent-kitのsandbox / verification / merge policyを変更する入力にはしない。

## 0.4 agent-kit依存

- agent-kit M-1〜M-18 coding pipelineは既存完成基盤として利用
- 今後、agent-kit側でFleet onboardingを実装する
- Fleet完成前はallowlist済みrepoのみE2E対象
- New Project BootstrapperはFleet onboardingと接続する

---

# 1. Repository Foundation

## 1.1 Git repository

- [x] `1.1.1` Git初期化
- [x] `1.1.2` default branch=`main`
- [x] `1.1.3` `.gitignore`
- [x] `1.1.4` 初期commit
- [ ] `1.1.5` GitHub repository作成
- [ ] `1.1.6` remote origin設定
- [x] `1.1.7` main direct push禁止方針
- [ ] `1.1.8` GitHub branch protection設定

## 1.2 Directory foundation

- [x] `agents/`
- [x] `schemas/`
- [x] `knowledge/`
- [x] `templates/`
- [x] `runs/`
- [x] `state/`
- [x] `scripts/`
- [x] `tests/`
- [x] `docs/`

## 1.3 Documentation

- [x] README
- [x] ARCHITECTURE
- [x] OPERATIONS
- [x] SECURITY
- [x] DECISIONS
- [x] WBS
- [x] PROJECT_PLAN
- [x] GLOSSARY
- [ ] `1.3.9` Product Intelligence二系統アーキテクチャを関連docsへ反映
- [ ] `1.3.10` agent-kit M-18 / Fleet前提へ接続記述を更新

---

# 2. Data Contracts

## 2.1 Idea Schema

- [x] ID
- [x] required / optional fields
- [x] validation
- [x] tests

## 2.2 Evaluation Schema

- [x] evaluation axes
- [x] score range
- [x] decisions
- [x] reason required
- [x] tests

## 2.3 Productized Idea Schema

- [x] MVP scope
- [x] out-of-scope
- [x] validation
- [x] kill criteria
- [x] risks
- [x] tests

## 2.4 Build Request Schema

Existing M1A implementation:

- [x] target repository
- [x] implementation phase
- [x] acceptance criteria
- [x] protected scope
- [x] verification description
- [x] validation tests

Expansion:

- [ ] `2.4.8` `request_type = new-project | existing-project`
- [ ] `2.4.9` `source_system=idea-foundry`
- [ ] `2.4.10` `work_item_id`
- [ ] `2.4.11` `source_run`
- [ ] `2.4.12` existing-project用context fields
- [ ] `2.4.13` new-project bootstrap metadata
- [ ] `2.4.14` Issue制御命令を契約外と明記
- [ ] `2.4.15` backward compatibility test

## 2.5 Product State Schema

- [ ] `2.5.1` repository identity
- [ ] `2.5.2` product summary
- [ ] `2.5.3` implemented capabilities
- [ ] `2.5.4` open work / known gaps
- [ ] `2.5.5` recent changes
- [ ] `2.5.6` verification / test state
- [ ] `2.5.7` constraints
- [ ] `2.5.8` evidence references
- [ ] `2.5.9` schema validation tests

## 2.6 Improvement Proposal Schema

- [ ] `2.6.1` proposal ID (`EVOL-*`)
- [ ] `2.6.2` target repository
- [ ] `2.6.3` problem / opportunity
- [ ] `2.6.4` user / product value
- [ ] `2.6.5` scope
- [ ] `2.6.6` out-of-scope
- [ ] `2.6.7` acceptance criteria
- [ ] `2.6.8` cost / risk / impact
- [ ] `2.6.9` source evidence
- [ ] `2.6.10` tests

---

# 3. Agent Definitions — New Product Discovery

## 3.1 Idea Orchestrator

- [x] responsibilities
- [x] input
- [x] output
- [x] sequencing
- [x] retry
- [x] stop conditions
- [x] `agents/orchestrator.md`
- [ ] smoke test

## 3.2 Heretic

- [x] definition
- [ ] smoke test

## 3.3 Cross-domain

- [x] definition
- [ ] smoke test

## 3.4 Human Behavior

- [x] definition
- [ ] smoke test

## 3.5 Device Capability

- [x] definition
- [x] knowledge source
- [ ] smoke test

## 3.6 Cliché Detector

- [x] definition
- [x] rejected patterns
- [ ] smoke test

## 3.7 Productizer

- [x] definition
- [ ] smoke test

## 3.8 Build Handoff Agent

- [x] definition
- [ ] smoke test
- [ ] adapt to common Handoff Contract

---

# 4. Agent Definitions — Existing Product Evolution

## 4.1 Evolution Orchestrator

- [ ] `4.1.1` responsibilities
- [ ] `4.1.2` eligible target repository contract
- [ ] `4.1.3` state-analysis → proposals → prioritization flow
- [ ] `4.1.4` retry / stop rules
- [ ] `4.1.5` output contract
- [ ] `4.1.6` agent definition file
- [ ] `4.1.7` smoke test

## 4.2 Product State Analyst

- [ ] README / docs / WBS inspection
- [ ] current implementation summary
- [ ] open Issue inventory
- [ ] recent merged PR inventory
- [ ] test / `.agent-kit.yml` state
- [ ] known constraints
- [ ] evidence-backed `PRODUCT_STATE.md`
- [ ] no code mutation
- [ ] smoke test

## 4.3 Improvement Scout

- [ ] UX opportunities
- [ ] feature gaps
- [ ] accessibility
- [ ] quality / testing
- [ ] performance / maintainability
- [ ] platform opportunities
- [ ] user value linkage
- [ ] duplicate-existing-feature avoidance
- [ ] 5〜10 proposals
- [ ] smoke test

## 4.4 Prioritizer

- [ ] impact
- [ ] cost
- [ ] risk
- [ ] dependency
- [ ] product fit
- [ ] learning value
- [ ] pairwise / reason-based comparison
- [ ] top 3 proposals
- [ ] smoke test

## 4.5 Development Handoff Agent

- [ ] selected proposal → Build Request
- [ ] current / desired behavior
- [ ] one Issue / one PR target
- [ ] scope / out-of-scope
- [ ] acceptance criteria
- [ ] source evidence
- [ ] smoke test

---

# 5. Templates and Knowledge

## 5.1 New Product templates

- [ ] brief
- [ ] raw ideas
- [ ] graveyard
- [ ] reusable parts
- [ ] cliche review
- [ ] productized ideas
- [ ] final report

## 5.2 Product Evolution templates

- [ ] product state
- [ ] improvement proposals
- [ ] prioritization report
- [ ] development handoff
- [ ] evolution run report

## 5.3 Common Handoff templates

- [ ] BUILD_REQUEST
- [ ] GitHub Issue
- [ ] source traceability
- [ ] result writeback

## 5.4 Knowledge Base

- [x] rejected patterns
- [x] device capabilities
- [ ] past products
- [ ] evaluation rubric
- [ ] platform constraints
- [ ] legal risk checklist
- [ ] update responsibility

---

# 6. New Product Semi-Automatic PoC

## 6.1 Run initialization

- [ ] run ID
- [ ] run directory
- [ ] input persistence
- [ ] brief
- [ ] state

## 6.2 Initial idea generation

- [ ] Heretic
- [ ] Cross-domain
- [ ] Human Behavior
- [ ] Device Capability
- [ ] schema validation
- [ ] retry
- [ ] 40+ ideas

## 6.3 Merge / dedupe

- [ ] merge
- [ ] source tracking
- [ ] duplicate reason

## 6.4 First 30 exclusion

- [ ] ordering
- [ ] 30 excluded
- [ ] reasons
- [ ] graveyard

## 6.5 Reusable parts

- [ ] psychology
- [ ] interaction
- [ ] time structure
- [ ] sensors
- [ ] worldview
- [ ] shareable artifact

## 6.6 Mutation

- [ ] 15〜30 ideas
- [ ] lineage
- [ ] validation

## 6.7 Cliché Review

- [ ] reject rules
- [ ] comparative evaluation
- [ ] 6〜10 shortlist
- [ ] one retry if all rejected

## 6.8 Productize

- [ ] concept
- [ ] target
- [ ] first experience
- [ ] retention
- [ ] MVP
- [ ] out-of-scope
- [ ] 2-week validation
- [ ] kill criteria

## 6.9 Final report

- [ ] Most Original
- [ ] Most Shareable
- [ ] Fastest Validation
- [ ] human selection support

---

# 7. New Product PoC Evaluation

- [ ] 3 themes
- [ ] baseline normal prompt
- [ ] novelty comparison
- [ ] surprise comparison
- [ ] build-interest comparison
- [ ] Codex usage
- [ ] intervention count
- [ ] Go / No-Go
- [ ] `docs/POC_EVALUATION.md`

Go condition:

- 3テーマ中2以上で通常生成を上回る
- 少なくとも1案を試作したい
- cost / stability acceptable

---

# 8. Existing Product Evolution PoC

## 8.1 Target selection

- [ ] agent-kit allowlist / Fleet ACTIVE repoのみ対象
- [ ] destructive operationsなし
- [ ] まず1 repoでPoC
- [ ] historical / current state区別

## 8.2 Product State Analysis

- [ ] repository read-only inspection
- [ ] `PRODUCT_STATE.md`
- [ ] evidence refs
- [ ] current capabilities
- [ ] current gaps
- [ ] recent change summary

## 8.3 Improvement generation

- [ ] 5〜10 candidates
- [ ] user value
- [ ] technical quality
- [ ] duplicate avoidance
- [ ] evidence

## 8.4 Prioritization

- [ ] top 3
- [ ] impact / cost / risk
- [ ] reason
- [ ] human selection

## 8.5 Development Handoff

- [ ] selected proposal → existing-project request
- [ ] one Issue / one PR size
- [ ] Build Readiness
- [ ] no code mutation

## 8.6 PoC evaluation

- [ ] at least 2 existing repos
- [ ] at least one useful proposal per repo
- [ ] no already-implemented duplicate recommendation
- [ ] human usefulness rating
- [ ] Go / No-Go

---

# 9. Common Orchestrator / State

## 9.1 Run types

- [ ] `new-product`
- [ ] `product-evolution`

## 9.2 State management

- [ ] run state
- [ ] step checkpoints
- [ ] resume
- [ ] stale lock
- [ ] duplicate run
- [ ] history

## 9.3 Retry / quota

- [ ] agent retry
- [ ] schema retry
- [ ] timeout
- [ ] partial success
- [ ] Codex quota stop
- [ ] error report

---

# 10. Common Handoff Integration

## 10.1 Handoff package

- [ ] PRODUCT_BRIEF
- [ ] MVP_SCOPE / CHANGE_SCOPE
- [ ] USER_FLOWS / CURRENT_DESIRED_BEHAVIOR
- [ ] ACCEPTANCE_CRITERIA
- [ ] TECHNICAL_CONSTRAINTS
- [ ] BUILD_REQUEST

## 10.2 Build Readiness

Common:

- [ ] objective
- [ ] scope
- [ ] out-of-scope
- [ ] acceptance criteria
- [ ] target identification
- [ ] unresolved blockers
- [ ] security / legal
- [ ] automatic one-time revision

New-project:

- [ ] bootstrap requirements
- [ ] platform
- [ ] repository approval

Existing-project:

- [ ] target repo ACTIVE
- [ ] current state evidence
- [ ] proposed change not already implemented

## 10.3 GitHub Issue Adapter

- [ ] trusted target repo resolution
- [ ] Issue template
- [ ] `agent:ready`
- [ ] `source:idea-foundry`
- [ ] request_type tracing
- [ ] work_item_id tracing
- [ ] duplicate Issue prevention
- [ ] source run backlink
- [ ] no agent-kit control commands in body

---

# 11. agent-kit Fleet Dependency

This section is implemented primarily in `koki-agent-kit`, not `idea-foundry`.

## 11.1 Fleet Discovery

- [ ] scan `/Users/example/workplaces`
- [ ] detect eligible Git/GitHub repos
- [ ] reject non-repo / backup / worktree / agent-kit itself
- [ ] safe dry-run inventory

## 11.2 Fleet Registry

- [ ] trusted repo identity
- [ ] local path mapping
- [ ] ACTIVE / ONBOARDING / BLOCKED
- [ ] allowlist integration

## 11.3 Bulk onboarding

- [ ] all existing eligible repos
- [ ] AGENTS.md / `.agent-kit.yml` detection
- [ ] onboarding PR if config missing
- [ ] GitHub labels
- [ ] doctor / readiness / baseline
- [ ] ACTIVE only after pass

## 11.4 Future repo auto-discovery

- [ ] periodic discovery
- [ ] new GitHub repo detection
- [ ] onboarding
- [ ] ACTIVE gate
- [ ] no arbitrary folder adoption

## 11.5 Fleet scanner

- [ ] replace BookShelf-only operational assumption
- [ ] multi-repo queue
- [ ] global Codex concurrency protection
- [ ] one shared LaunchAgent preferred

---

# 12. Project Bootstrapper

Primarily for `new-project`.

## 12.1 Human gate

- [ ] explicit approval before repository creation

## 12.2 Repository / local project

- [ ] GitHub repository
- [ ] local project under workplaces
- [ ] project template
- [ ] README
- [ ] AGENTS.md
- [ ] `.agent-kit.yml`
- [ ] initial verify
- [ ] branch protection

## 12.3 Platform bootstrap

Initial target: iOS + web as needed.

- [ ] iOS project
- [ ] test target
- [ ] Secrets.example
- [ ] verify command
- [ ] web template support

## 12.4 Fleet activation

- [ ] discovery
- [ ] onboarding
- [ ] doctor
- [ ] readiness
- [ ] ACTIVE
- [ ] initial implementation Issue

---

# 13. Telegram Integration

## 13.1 New Product

- [ ] final 3 candidates
- [ ] A/B/C selection
- [ ] repository creation approval if needed
- [ ] selection writeback

## 13.2 Existing Product

- [ ] improvement top 3
- [ ] A/B/C Issue化
- [ ] skip
- [ ] selection writeback

## 13.3 agent-kit handoff status

- [ ] implementation Issue created
- [ ] PR / merged result backlink
- [ ] do not duplicate agent-kit approval UI

重要:

idea-foundryの「案を採用」はagent-kitの「write approval」と統合しない。初期運用では二段階の判断を維持する。

---

# 14. Feedback Loop

- [ ] work_item_id → Issue
- [ ] Issue → PR
- [ ] PR → merge
- [ ] verification / Quality Gate result
- [ ] repair count
- [ ] implementation difficulty
- [ ] predicted vs actual scope
- [ ] result into Product State
- [ ] rubric updates
- [ ] rejected-pattern updates

---

# 15. Testing

## 15.1 Unit

- [x] existing schema tests (M1A)
- [ ] product state schema
- [ ] improvement schema
- [ ] request_type
- [ ] duplicate detection
- [ ] state transitions
- [ ] exclusion logic
- [ ] Handoff payload

## 15.2 Integration

- [ ] 4-agent new product flow
- [ ] agent failure
- [ ] all reject
- [ ] product state analysis
- [ ] improvement flow
- [ ] duplicate improvement filtering
- [ ] new-project handoff
- [ ] existing-project handoff
- [ ] GitHub Issue creation
- [ ] duplicate Issue prevention

## 15.3 E2E

- [ ] theme → final 3
- [ ] selected new product → repo / ACTIVE / Issue
- [ ] existing repo → improvement → Issue
- [ ] Issue → agent-kit PR
- [ ] merge → idea-foundry feedback

---

# 16. Security / Governance

- [ ] no API key
- [ ] Codex auth non-commit
- [ ] target repo allowlist / Fleet ACTIVE
- [ ] idea-foundry no product code writes
- [ ] no arbitrary shell from Issue
- [ ] main direct push prohibition
- [ ] force push prohibition
- [ ] auto merge prohibition
- [ ] human approval for new repo
- [ ] high-risk domain gate
- [ ] archive / kill criteria
- [ ] generated content secret scan

---

# 17. Milestones

| Milestone | Scope | Completion |
|---|---|---|
| M0 | Repository Foundation | **DONE except GitHub manual setup** |
| M1A | Schemas + New Product Agent Definitions | **DONE except smoke tests** |
| M1B | New Product Agent Smoke / Templates | TODO |
| M2 | New Product Semi-Automatic PoC | TODO |
| M3 | New Product PoC Evaluation | TODO |
| M4 | Existing Product Evolution PoC | TODO |
| M5 | Common Handoff Contract | TODO |
| M6 | agent-kit Fleet / Bulk Onboarding | TODO |
| M7 | GitHub Issue E2E | TODO |
| M8 | Telegram Product Decisions | TODO |
| M9 | Project Bootstrapper | TODO |
| M10 | Feedback / Multi-Product Operations | TODO |

---

# 18. Recommended Sequence

```text
1. M0 manual GitHub setupを完了
2. M1B Agent smoke + templates
3. M2 New Product PoC 1テーマ
4. M3 3テーマ評価 / Go-No-Go
5. M4 Existing Product Evolution PoC
6. M5 Common Handoff Contract
7. parallel: agent-kit M6 Fleet
8. M7 existing-project Issue E2E
9. M7 new-project bootstrap→Issue E2E
10. M8 Telegram selection
11. M9 Project Bootstrapper hardening
12. M10 Feedback / Portfolio
```

ポイント:

- New Productの企画品質検証を捨てない
- Existing Product EvolutionをNew Product Agentへ混ぜない
- Fleetはidea-foundryへ埋め込まずagent-kitの責務にする
- Issueが両システムの境界
- 新規repo生成と既存repo改善を明示的に分ける

---

# 19. Current Implementation Results

## M0

- Repository foundation completed locally
- `./verify.sh` PASS
- `git diff --check` PASS
- GitHub repo / remote / branch protection remain manual

## M1A

- idea / evaluation / productized / build request schemas DONE
- New Product Agent definitions DONE
- 26 tests PASS
- smoke tests deferred
- GitHub / Telegram / runners remain TODO

---

# 20. V1 Definition

idea-foundry V1を以下で定義する。

- New Product Discovery PoCがGo
- Existing Product Evolution PoCがGo
- common Handoff Contract
- existing-project Issueを自動生成できる
- new-projectはhuman-approved bootstrap後にIssue生成できる
- target repoはagent-kit Fleet ACTIVE
- agent-kitがIssueをM-1〜M-18 pipelineで処理できる
- work_item_idからmerged PRまで追跡できる
- idea-foundryは対象repoコードを直接変更しない
- agent-kit安全境界を変更しない
