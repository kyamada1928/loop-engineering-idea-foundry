# loop-engineering-idea-foundry

**「次に何を作るか」を AI と一緒に決めて、GitHub の Issue にする仕組み**です。できた Issue は [loop-engineering-agent-kit](https://github.com/kyamada1928/loop-engineering-agent-kit) が AI で実装します。実装の結果はこちらに戻り、次の企画に使われます。

自宅の Mac mini で常に動かしています。

## 何が起きるか（例）

1. 既存のアプリ（例：本棚アプリ）のコードと過去の結果を読み、改善案をいくつか出す
2. 案を評価して1つに絞り、小さく作れる形（最初の1歩）にする
3. スマホ（Discord / Telegram）に「この案で進めるか」のボタンが届く → 押す
4. 受け入れ条件などを決まった形式にまとめ、GitHub に Issue を作る
5. agent-kit が実装して merge する
6. merge された結果を記録し、終わった案や却下した案を次の候補から外す

新しいアプリを作るときも同じ流れです。人間がアプリの定義とリポジトリ作成を承認すると、リポジトリを作り、最初の Issue を作ります。

## 2つのリポジトリの関係

```mermaid
flowchart LR
    A["idea-foundry（ここ）<br/>何を作るか決める"] -->|Issue を作る| B["agent-kit<br/>作る"]
    B -->|結果を返す| A
    H(("人間<br/>スマホのボタン")) -.判断.-> A
    H -.判断.-> B
```

## なぜ作ったか

AI に企画を任せると、ありがちな案に寄ったり、最初の案に固執したりします。また、「考える」と「作る」を同じ AI がやると、どこまで任せたのかが曖昧になります。

そこで役割を分けました。このリポジトリは**企画だけ**を担当し、アプリのコードは一切書きません。コードを書けるのは agent-kit だけです。

## 工夫したところ

- **人間が決めたことだけが進む**：案の採用、Issue の作成、リポジトリの作成は、人間の判断の記録がなければ止まります。
- **受け渡しの形式を決めておく**：企画と実装の間で渡すデータは JSON Schema（51個）で定義し、毎回チェックします。
- **AI に任せる範囲を絞る**：AI が担当するのは案の中身だけです。どの案を選ぶか、状態をどう進めるかは、毎回同じ結果になるプログラムで決めます。
- **結果から学ぶ**：merge された結果を記録し、次の候補選びに使います。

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

## 文書

- [docs/SETUP.md](docs/SETUP.md)：セットアップと使い方
- [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md)：設計
- [docs/OPERATIONS.md](docs/OPERATIONS.md)：運用
- [docs/SECURITY.md](docs/SECURITY.md)：セキュリティ方針
- [docs/DECISIONS.md](docs/DECISIONS.md)：設計判断の記録
- [docs/GLOSSARY.md](docs/GLOSSARY.md)：用語集
- [docs/PROJECT_PLAN.md](docs/PROJECT_PLAN.md)、[docs/WBS.md](docs/WBS.md)：計画と作業分解

---

非公開で運用しているリポジトリのスナップショットです。運用上の ID やパス、一部のプロダクト名は架空のものに置き換えています。ライセンスはありません（閲覧用）。
