# loop-engineering-idea-foundry

**「次に何を作るか」を AI と一緒に決めて、GitHub の Issue にする仕組み**です。できた Issue は [loop-engineering-agent-kit](https://github.com/kyamada1928/loop-engineering-agent-kit) が AI で実装します。実装の結果はidea-foundryに戻ってきてネクストアクションの生成に使われます。

## 何が起きるか（例）

1. 既存アプリのコードと過去の改修過程を読み改善案をいくつか出す
2. 案を評価して1つに絞り小さく作れる形にする
3. スマホ（Discord）に「この案で進めるか」のボタンが届く → 押す
4. 受け入れ条件などを決まった形式にまとめ、GitHub に Issue を作る
5. agent-kit が実装して merge する
6. merge された結果を記録し完了となった案や却下した案を次の候補から外す

新しいアプリを作るときも同じ流れで実装が可能。
人間がアプリの仕様とリポジトリ作成を承認すると、リポジトリを作り最初の Issue を作ります。

## 2つのリポジトリの関係

```mermaid
flowchart LR
    A["idea-foundry<br/>要件定義・設計を担当"] -->|Issue作成| B["agent-kit<br/>実装を担当"]
    B -->|実装結果を返す| A
    H(("人間<br/>（外部入力）")) -.レビュー.-> A
    H -.レビュー.-> B
```

- idea-foundry：https://github.com/kyamada1928/loop-engineering-idea-foundry
- agent-kit：https://github.com/kyamada1928/loop-engineering-agent-kit

## なぜ作ったか

LoopEngineeringの思想に基づきAIを自律的に動かすことができる仕組みを作りたいと考えました。アプリのアイデアとなる情報は閉じたループ内からは発生せず外部からの入力を受け付ける必要があると考え、「考えること」と「作ること」とにそれぞれ分割しました。このリポジトリは**企画だけ**を担当し、アプリの実装は担当しません。コードを書けるのは agent-kit だけです。

## 工夫したところ

- **人間が決めたことだけが進む**：案の採用、Issue の作成、リポジトリの作成は人間の判断の記録がなければ止まります。
- **受け渡しの形式を決めておく**：企画と実装の間で渡すデータはJSONで定義し毎回チェックします。
- **AI に任せる範囲を絞る**：AI が担当するのは案の中身だけです。どの案を選ぶか、状態をどう進めるかは毎回同じ結果になるプログラムで決めます。
- **結果から学ぶ（Loop）**：mergeされた結果を記録し次の候補選びに使います。

## 規模

- Python、約18,800行
- テスト 933件（pytest）
- 非公開リポジトリで Pull Request 約115件

## テストの実行

```bash
python3 -m venv .venv && . .venv/bin/activate
python -m pip install -r requirements-dev.txt
./verify.sh
```

既知の失敗が1件あります（`test_ambiguous_identity_does_not_pick_arbitrarily`）。

## ドキュメント

- [docs/SETUP.md](docs/SETUP.md)：セットアップと使い方
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)：設計
- [docs/OPERATIONS.md](docs/OPERATIONS.md)：運用
- [docs/SECURITY.md](docs/SECURITY.md)：セキュリティ方針
- [docs/DECISIONS.md](docs/DECISIONS.md)：設計判断の記録
- [docs/GLOSSARY.md](docs/GLOSSARY.md)：用語集
- [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md)、[docs/WBS.md](docs/WBS.md)：計画と作業分解

---
