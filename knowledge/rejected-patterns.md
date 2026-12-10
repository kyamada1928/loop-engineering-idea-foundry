# Rejected Patterns

単純な禁止リストではなく、弱い理由、例外条件、変異方向を記録する。

## Existing app + AI

- Pattern: 既存アプリにAI要約、AI提案、AIチャットを足す
- Why it is weak: 体験新規性ではなく機能新規性に寄る
- Possible exception: AIが体験のルールそのものを変える
- How to mutate it: AIを消しても残る新しい行動構造を抽出する

## Existing app + HABIT

- Pattern: 既存カテゴリをフォロー、投稿、いいねでHABIT化する
- Why it is weak: ネットワーク効果頼みで初期体験が弱い
- Possible exception: 少人数でも成立する親密なプロトコルがある
- How to mutate it: 公開投稿ではなく、特定関係の一回性や制約へ変える

## Existing app + gamification

- Pattern: ポイント、バッジ、ランキングを足す
- Why it is weak: 報酬層だけの追加で体験が変わらない
- Possible exception: ルールがユーザーの行動意味を反転させる
- How to mutate it: 勝敗、失敗、制限時間の構造だけを移植する

## Generic habit tracker

- Pattern: 継続、記録、リマインドを中心にする
- Why it is weak: 既存カテゴリが強く差別化しづらい
- Possible exception: 記録しないことが価値になる
- How to mutate it: 継続ではなく、途切れ、休み、忘却を体験化する

## Generic journaling

- Pattern: 日記、感情記録、振り返り
- Why it is weak: 入力負荷が高く既視感が強い
- Possible exception: 書かない、見返さない、他者と非同期に扱う構造がある
- How to mutate it: 記録対象を感情ではなく、行動の余白や選ばなかったことへ移す

## Generic recommendation

- Pattern: AIや好みに基づくおすすめ
- Why it is weak: 出力だけが変わり、体験構造が変わらない
- Possible exception: 推薦を受け入れない選択が体験になる
- How to mutate it: おすすめではなく、選択の制約や拒否の儀式へ変える

## Marketplace requiring critical mass

- Pattern: 買い手と売り手、投稿者と閲覧者が大量に必要
- Why it is weak: 初期価値が成立しにくい
- Possible exception: 1対1または少人数で価値が完結する
- How to mutate it: 市場ではなく予約、約束、交換の小さな単位へ縮める

## Technology-new / experience-old

- Pattern: 新技術を使うが体験は既存と同じ
- Why it is weak: 技術デモで終わる
- Possible exception: 技術制約が新しい行動を強制する
- How to mutate it: 技術名を消し、ユーザーの行動差分だけで説明する

## One-shot novelty with no second use

- Pattern: 初回だけ驚き、二回目の理由がない
- Why it is weak: 継続や共有に弱い
- Possible exception: 一回性そのものが価値で、儀式や記念になる
- How to mutate it: 余韻、蓄積、関係性変化を組み込む

## Feature list without core experience

- Pattern: 機能が並ぶが最初の30秒の体験がない
- Why it is weak: MVP化しても価値検証できない
- Possible exception: ひとつの強い操作に集約できる
- How to mutate it: 最初の一操作とその直後の感情変化だけを書く

## Vague target user

- Pattern: 誰でも、忙しい人、若者など
- Why it is weak: 利用場面と需要検証が曖昧になる
- Possible exception: 明確な状況や関係性で絞れている
- How to mutate it: 属性ではなく瞬間、関係、心理状態で定義する

## No iPhone necessity

- Pattern: Webや紙でも成立し、端末能力が体験の核でない
- Why it is weak: iPhoneアプリとしての必然性が弱い
- Possible exception: iPhoneであることが共有、通知、常時携帯の意味を持つ
- How to mutate it: 端末能力を機能ではなく体験ルールへ組み込む

## Unverifiable MVP

- Pattern: 検証に大規模開発、外部契約、多数ユーザーが必要
- Why it is weak: Phase 1 PoCに合わない
- Possible exception: ConciergeやWizard of Ozで核だけ検証できる
- How to mutate it: 14日以内に観察できる行動証拠へ縮める

## Oversized MVP

- Pattern: 認証、課金、HABIT、管理画面、推薦などを初期から含む
- Why it is weak: 企画の核が実装量に埋もれる
- Possible exception: その機能が核体験そのもの
- How to mutate it: 最初の体験に不要なものをout of scopeへ移す
