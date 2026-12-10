# Device Capabilities

この文書は発想用の最小Knowledge Baseです。最新OS仕様の完全な保証はしません。実装前にApple公式ドキュメント、権限仕様、App Review方針を確認してください。断定できない詳細は要確認として扱います。

## Location

- Capability: GPS、地域判定、訪問履歴に近い位置情報
- Typical use: 地図、チェックイン、近隣検索
- Possible reinterpretations: 距離を感情の余白として扱う、移動しない時間をイベント化する
- Permission / privacy considerations: 位置情報は高リスク。必要最小限、明示説明、ローカル処理を優先
- Platform uncertainty: バックグラウンド精度や常時取得は要確認

## Motion

- Capability: 加速度、ジャイロ、歩数、姿勢推定
- Typical use: フィットネス、移動検知
- Possible reinterpretations: 迷い、ためらい、勢いなどの身体的リズムを体験素材にする
- Permission / privacy considerations: 健康推定に見える表現は慎重に扱う
- Platform uncertainty: センサー取得頻度、バックグラウンド動作は要確認

## Camera / Photos

- Capability: カメラ、写真ライブラリ、画像メタデータ
- Typical use: 撮影、整理、共有
- Possible reinterpretations: 写真を成果物ではなく、見なかったものや撮影直前の状態を扱う
- Permission / privacy considerations: 写真は個人情報を含む。サンプルは合成データを使う
- Platform uncertainty: 写真ライブラリ権限の範囲は要確認

## Audio

- Capability: マイク、音量、音声入力
- Typical use: 録音、音声メモ、通話
- Possible reinterpretations: 音の欠落、沈黙の長さ、周囲のリズムを体験化する
- Permission / privacy considerations: マイク利用は高リスク。録音しない設計を優先
- Platform uncertainty: 常時音声取得やバックグラウンド録音は要確認

## Bluetooth / Nearby Interaction

- Capability: 近接検知、周辺デバイス検知
- Typical use: デバイス接続、近距離体験
- Possible reinterpretations: 近くにいるのに話さない、すれ違いの密度を体験化する
- Permission / privacy considerations: 周囲の人や端末を推定できるため説明が必要
- Platform uncertainty: 対応端末、精度、権限は要確認

## NFC

- Capability: NFCタグ読み取り
- Typical use: 決済、入退室、タグ起動
- Possible reinterpretations: 物理的な場所や物に企画の儀式を埋め込む
- Permission / privacy considerations: 決済や身分証と混同させない
- Platform uncertainty: 書き込み可否やバックグラウンド起動は要確認

## Notifications

- Capability: ローカル通知、リモート通知
- Typical use: リマインダー、更新通知
- Possible reinterpretations: 通知しないこと、遅れて届くこと、届く資格を体験にする
- Permission / privacy considerations: 過剰通知を避け、心理的圧力を作らない
- Platform uncertainty: 通知カテゴリやFocus連携は要確認

## Widgets / Live Activities

- Capability: ホーム画面表示、ロック画面表示、進行状態表示
- Typical use: 状態確認、スポーツや配達の進行
- Possible reinterpretations: 小さな社会的約束や余韻を常駐させる
- Permission / privacy considerations: ロック画面に私的情報を出さない
- Platform uncertainty: 更新頻度、利用条件は要確認

## Focus / Screen Time

- Capability: 集中モード、利用制限周辺の状態
- Typical use: 通知制御、利用時間管理
- Possible reinterpretations: 制限を罰ではなく贈り物、契約、儀式にする
- Permission / privacy considerations: 行動監視に見えない設計が必要
- Platform uncertainty: API公開範囲、取得できる状態は要確認

## Health-related capabilities

- Capability: HealthKit周辺データ、睡眠、活動量
- Typical use: 健康管理、運動記録
- Possible reinterpretations: 健康改善ではなく、生活リズムの社会的文脈を扱う
- Permission / privacy considerations: 高リスク。医療的判断や保証を避ける
- Platform uncertainty: 利用可能データ、審査、同意要件は要確認

## Device state

- Capability: バッテリー、接続状態、画面状態に近い情報
- Typical use: 省電力、診断
- Possible reinterpretations: 端末の弱さや待機状態を人間関係の合図にする
- Permission / privacy considerations: 監視や評価に見えない表現を優先
- Platform uncertainty: 取得できる状態の粒度は要確認

## Cross-device capabilities

- Capability: iCloud、Handoff、Apple Watch、Mac連携
- Typical use: 同期、継続作業、通知連携
- Possible reinterpretations: デバイス間の移動を体験の区切りや儀式にする
- Permission / privacy considerations: 複数端末に私的情報が出る可能性
- Platform uncertainty: 対応端末、同期遅延、権限は要確認
