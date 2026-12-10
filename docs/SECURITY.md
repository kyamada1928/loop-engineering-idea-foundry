# Security

## 認証と秘密情報

OpenAI APIキーは使用しません。`OPENAI_API_KEY`を必要とする処理も導入しません。Codex CLIはChatGPT認証を利用し、Codex認証情報をGitHubへ保存しません。

認証情報はローカルの安全な保存先を利用します。ライブ GitHub mutation（リポジトリ作成、Issue 作成）はオペレータ環境の `gh` 認証を使い、リポジトリ内へ GitHub token を保存しません。

## リポジトリ操作

対象リポジトリのauthorizationはFleet Registryとagent-kit trusted configurationを正本にします。Fleet Registryの`ACTIVE`状態とtrusted repo map identityからproduction authorizationを導出し、idea-foundry側のIssue本文やmetadataでは対象repoの安全制御を変更しません。

`main`への直接pushは禁止し、作業ブランチ、検証、レビューを経由します。auto mergeは禁止します。force pushは禁止します。mergeはGitHub human review後の明示的な承認を必要とします。GitHub branch protection API はこの private リポジトリ計画では確認できませんでしたが、方針と観察された PR merge 経路は変わりません。

新規リポジトリ作成は人間承認制です。Project Bootstrapper のライブ mutation は承認済み trial に対するオペレータ専用コマンドだけが実行できます。

## protected paths

`.agent-kit.yml` と `AGENTS.md` が protected paths を宣言します。典型例は `.env*`、`.venv/**`、`.pytest_cache/**`、`runs/**`、`state/**`、鍵ファイルです。AgentやHandoff処理がこれらを変更する場合は、人間承認を要求する方針です。sandbox / protected-path の実行時強制は koki-agent-kit 側です。

## 生成物の扱い

生成物へ秘密情報、個人情報、認証トークンが混入しないようにします。ログへ秘密情報を残しません。`runs/`と`state/`はPoC段階ではGit管理する可能性があるため、ディレクトリ全体はignoreしません。保存する内容は、再現に必要な企画成果物と状態に限定します。

## Agent権限制御

Agent定義は入力、許可Context、禁止Context、出力契約を文書化します。実行時の sandbox、verification、merge policy は koki-agent-kit trusted configuration が正本です。Build Handoff Agentにはコード変更権限を与えず、GitHub Issue用の依頼内容を作る役割に限定します。

GitHub Issue + `agent:ready`がidea-foundryとkoki-agent-kitの唯一の正式な実装境界です。Issue metadataはTRACE ONLYであり、source_system、request_type、work_item_id、source_runなどの追跡に限定します。Issue本文はuntrusted task contextとして扱います。

idea-foundryから以下を指定、上書き、省略しません。

- sandbox
- verify command
- branch policy
- merge policy
- approval
- Fleet authorization
- protected paths
- Quality Gate policy

## Telegram Product Decision Security

M8のTelegram連携はProduct Decision用の入力境界です。Telegram本文はuntrusted inputとして扱い、`scripts/telegram_product_decisions.py`で正規化したあと、`scripts/product_decisions.py`のtransport-independent modelで検証します。

M8は実装実行権限ではありません。候補選択はrepository creation approvalを意味せず、handoff confirmationはkoki-agent-kit write approvalを意味せず、repository creation approvalは明示的なrepository identityを必須にします。Telegram payloadからsandbox、verification、branch、merge、protected paths、Quality Gate、Fleet authorization、`agent:ready`を上書きしません。

New Product の Initial Issue Approval は Telegram decision `initial_issue_approval` だけを human authority とします。Cursor chat、他チャット、GitHub comment、手編集 JSON は承認源ではありません。APPROVE は bind された draft fingerprint から live Issue を1件作り、その成功後にだけ `agent:ready` を付けます。REJECT は Issue、`agent:ready`、Codex、consumer repository を変更しません。この決定は write approval と merge approval を付与しません。

## Feedback / Portfolio Learning Security

M9は実装結果から学習するProduct Intelligence層です。M9のnormalized outcomes、portfolio knowledge、learning contextはadvisory / read-onlyであり、GitHub Issue作成、`agent:ready`付与、Fleet変更、Codex実行、write approval、PR merge、target repository変更、sandbox / verification / protected paths / Quality Gate policyの上書きを行いません。

M9はsource-backed evidenceだけを正本にし、PR mergeや`agent:done`を実装完了の技術的証拠として扱います。Business success、retention、revenue、user satisfactionはsource evidenceがない限り推論しません。

## Production V1 Controlled Operation Security

Production V1 runnerは低タッチ運用のためのresumable coordinatorです。実装実行系ではありません。Runner state、touchpoint metrics、approval-reduction analysisは観測・測定用であり、GitHub Issue作成、`agent:ready`付与、Fleet変更、Codex実行、write approval、PR merge、target repository変更、sandbox / verification / protected paths / Quality Gate policyの上書きを行いません。

Production V1は外部状態をread-only observationとして扱います。Fleet `ACTIVE`、Issue identity、PR identity、merge、`agent:done`が不明・矛盾・曖昧な場合はfail closedします。人間タッチポイント削減分析はポリシー変更ではなく、将来の判断材料です。

Autonomous Resume Phase 1 supervisorはcontinuation authorityのみを持ちます。Exact decision_id/run_id、work_item_id、Issue/PR identity、merge evidence、`agent:done`を観測して既存runnerを再開できますが、product selection、`agent:ready`追加、write approval、merge approval、Fleet authorization、sandbox、verification、Quality Gate、target repository code、protected path、secretを変更できません。

## 高リスクGate

位置情報、写真、マイク、ヘルスケア、未成年、金融、法務、外部連絡を扱う企画は高リスクGateで止める方針です。現時点では文書化のみで、自動Gateは未実装です。
