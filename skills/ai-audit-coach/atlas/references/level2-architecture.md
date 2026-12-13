# Level 2 リファレンス: Architecture 監査基準（層分離・React/DOM・DB/Migration・非同期/Runtime/Build）

本マニュアルは、Pattern Atlas（全100パターン）のうち **Level 2（`lens: "architecture"` / `L2-01`〜`L2-28` の全28パターン：必修 `Core` 11件 + 特化 `Specialized` 17件）** に関する詳細判定基準である。単一ファイル内の構文的な美しさではなく、「変更したときにどこまで壊れるか」「状態の信頼源が1つに定まっているか」「実ブラウザ・実DB・並行リクエスト・無停止デプロイ環境で破綻しないか」というモジュール境界と設計健全性（Code Health）を監査する。

| クラスタ | 対象領域 | 件数（Core / Spec） | 収録パターンID |
|---|---|---|---|
| **`2A`** | 層分離・依存方向・例外境界・補償対称性 | 7件（Core 7 / Spec 0） | `L2-01`, `L2-03`, `L2-04`, `L2-05`, `L2-06`, `L2-07`, `L2-08` |
| **`2B`** | React Hooks・SSR/RSC境界・実ブラウザDOM/CSS | 7件（Core 1 / Spec 6） | `L2-02`, `L2-09`, `L2-10`, `L2-11`, `L2-12`, `L2-13`, `L2-14` |
| **`2C`** | DBクエリ性能・無停止マイグレーション・金額/日時精度 | 7件（Core 2 / Spec 5） | `L2-15`, `L2-16`, `L2-17`, `L2-18`, `L2-19`, `L2-20`, `L2-21` |
| **`2D`** | 非同期競合・サーバー状態共有・Runtime寿命・差分ビルド境界 | 7件（Core 1 / Spec 6） | `L2-22`, `L2-23`, `L2-24`, `L2-25`, `L2-26`, `L2-27`, `L2-28` |

---

## 1. アーキテクチャ監査の4原則

1. **薄い境界・純粋なコア（Functional Core, Imperative Shell & ACL）**: HTTP ハンドラ・CLI・UI コンポーネントは「入力検証 → ドメイン呼び出し → 応答整形」に徹し、外部 API / DB の物理形状は境界アダプタで変換して内部の純粋ドメイン層へ漏らさない。
2. **単一信頼源と操作の対称性（SSoT & Symmetry）**: 既存状態から導出できる派生値を複製保持しない。また「在庫減算とキャンセル復元」「イベント登録と解除」「ロック/接続取得と解放」は正常系・異常系を通じて必ず対称に配置する。
3. **一方向依存と共有モジュールの純粋性（Acyclic Dependency Graph）**: 依存の向きは常に「境界層（Routes / Pages / CLI） → ドメイン層（Domain / Services） → 共有契約（Shared）」の一方向へ保ち、共有ユーティリティへ特定画面や特定テナント専用の分岐を継ぎ足さない。
4. **実環境リアリズム（Production & Concurrency Realism）**: JSDOM や単一リクエストの同期テスト通過だけで安全とみなさず、実ブラウザ CSS レイアウト、数百万行へのデータ成長、ローリングデプロイ中の新旧共存、同時リクエスト下のイベントループ・状態分離を基準に判定する。

---

## 2. クラスタ別判定チェックリストと免除境界（Waiver）

### 2.1 Cluster `2A`: 層分離・依存方向・例外境界・補償対称性（7件）

| ID | Tier / Track | パターン名 | 差分で探す検出シグナル | 求める修正方針 | 指摘しない免除境界（Waiver） |
|---|---|---|---|---|---|
| `L2-01` | `core` | HTTPハンドラ／UIコンポーネントへのビジネスロジック・SQL直書き漏出 | `routes/api/**` や `.tsx` 内に料金・間隔計算などの業務分岐と生 SQL（`UPDATE` / `INSERT`）が直書きされている | 純粋計算を `domain` モジュールへ、永続化をリポジトリ関数へ抽出し、ハンドラ／UIを薄い調停層に戻す | ビジネスルールを一切持たない最小 CRUD・ヘルスチェック（`/api/health` 等） |
| `L2-03` | `core` | モジュール間の循環依存と下位層から上位層への逆方向インポート | `domain/`・`db/`・`shared/` が `routes/` や `pages/` を import している、またはモジュール A と B が相互 import している | 共有定数・型・純粋関数を上流依存のない最下位モジュール（`shared/` 等）へ移し、依存グラフを DAG に戻す | ランタイム参照を伴わない `import type` のみで実質的結合が増えていない境界定義 |
| `L2-04` | `core` | 外部API・DB都合のデータ構造（生JSON列・`0/1`・外部キー名）のドメイン層浸食 | ドメイン関数や UI 内で `row.metadata_json` を直接 `JSON.parse` したり、DB の `0/1` フラグや `stripe_*` 等の物理名が露出している | DB / 外部 API 境界のアダプタ（Mapper + スキーマ検証）で1度だけ変換し、内部はドメイン型のみを流通させる | 境界アダプタ層そのもの（`db/mappers.ts`, `clients/*.ts`）および外部公開契約の互換シリアライザ |
| `L2-05` | `core` | 例外再送出時の原因チェーン断絶（`Error.cause` / `from exc` / `%w` 欠落） | `catch (err)` / `except` / `if err != nil` で元エラーを連結せず `throw new Error("failed")` や `%v` で新規エラーに握り替えている | `{ cause: err }`（JS/TS）、`raise ... from exc`（Python）、`fmt.Errorf("...: %w", err)`（Go）で原因連鎖を保持する | 外部利用者向け応答で内部詳細を意図的に秘匿しつつ、サーバーログ側へ元例外を記録済みの最上位境界 |
| `L2-06` | `core` | ドメイン層でのHTTP応答・CLI終了コード直接生成（例外変換レイヤー越境） | `domain/` や `services/` の関数が `Response.json(..., { status })`・`HTTPException` を返したり `process.exit(1)` / `sys.exit(1)` を直接呼んでいる | ドメイン層は判別共用体（Result型）または型付きドメインエラーを返し、HTTP ステータスや終了コード変換は最上位境界へ集約する | ルートハンドラ本体、エラー境界ミドルウェア、および CLI の最上位 `main()` エントリポイント |
| `L2-07` | `core` | 共有ユーティリティへの個別機能・特定テナント専用条件分岐の継ぎ足し | `shared/` や `lib/` の汎用フォーマッタ・文字列処理に `if (tenantId === "...")` や `if (page === "...")` の個別分岐が足されている | 共有関数から個別分岐を除去し、機能モジュール側のラッパーまたはディスパッチ表（設定マップ）へ分離する | ロケール規格や通貨コード（ISO 4217 等）など汎用ドメイン仕様そのものに基づく標準分岐 |
| `L2-08` | `core` | 状態増減・リソース確保に対する補償・解除処理の非対称性（キャンセル復元漏れ） | 在庫引当・ポイント/利用枠減算・一時ロック確保の後に外部決済等が失敗した際、元の数量へ戻す復元処理が存在しない | 後続失敗・タイムアウト・キャンセル経路すべてに対になる補償復元（Saga 補償）または `finally` / `with` 解放を実装する | 単一 DB トランザクション内で完結しており、例外発生時に RDB の自動 `ROLLBACK` で全変更が巻き戻る処理 |

### 2.2 Cluster `2B`: React・SSR/RSC境界・実ブラウザDOM/CSS（7件）

| ID | Tier / Track | パターン名 | 差分で探す検出シグナル | 求める修正方針 | 指摘しない免除境界（Waiver） |
|---|---|---|---|---|---|
| `L2-02` | `core` | 状態の二重管理（Single Source of Truth 違反・派生Stateの `useEffect` 同期） | props や既存 state から同期計算できるフィルタ結果・件数・残り時間を別 `useState` に持ち `useEffect` で `setState` している | 派生用の `useState` と同期 `useEffect` を削除し、レンダー中に直接導出する（高コスト計算のみ `useMemo`） | 初期値のみ props から受け取り以降はユーザーが独立編集するフォーム下書き state（`key` リセット管理時） |
| `L2-09` | `specialized` (`frontend`) | React Rules of Hooks 違反（Hook呼び出しより前の条件付き早期 `return`） | `if (!data) return null;` などの条件付き早期 `return` の後ろに `useMemo` / `useEffect` / `useState` が配置されている | すべての Hook 呼び出しをコンポーネント先頭で無条件に実行し、早期 `return` は全 Hook の直後に置く | Hook を1つも持たない純粋プレゼンテーショナルコンポーネント、または全 Hook 完了直後のガード節 |
| `L2-10` | `specialized` (`frontend`) | `useEffect` の依存配列漏れ（Stale Closure）と毎レンダー新規参照による無限ループ | 参照中の props/state を省いた `[]` 固定（古い値の永久参照）、または毎レンダー新規生成される `{ opts }` を依存に入れ中で `setState` している | オブジェクト構築を Effect 内に移してプリミティブ依存へ分解するか、関数型更新 `setState((prev) => ...)` を用いる | マウント時に1度だけ実行すべき処理で、最新コールバックを `useEffectEvent` 等で安全に分離している場合 |
| `L2-11` | `specialized` (`frontend`) | `useEffect` クリーンアップ欠落と Strict Mode 再マウント時の二重登録 | `addEventListener`・`setInterval`・`Observer`・`BroadcastChannel` を登録する `useEffect` に解除 return がない、または別無名関数を渡して解除失敗している | 同一ハンドラ参照または `AbortController`（`{ signal }`）を用いてアンマウント・依存変更時に確実に解除する | React の JSX イベント属性（`onClick` 等）や、フレームワーク標準フックが内部で自動解除を保証している購読 |
| `L2-12` | `specialized` (`frontend`) | 初回SSRとCSRで値が変わる処理（`Date.now()` / `window` 分岐）の直接描画（Hydration不一致） | SSR 対象の初回 JSX 出力経路に `typeof window`・`localStorage`・`Date.now()`・`new Date()`・`Math.random()` が直結している | ランダム ID は `useId()` を使い、時刻やブラウザ保存値はサーバー Props/Cookie で揃えるかマウント後 `useEffect` / `useSyncExternalStore` へ分離する | SSR を行わない完全 CSR 専用バンドル（`ssr: false` 明示分離済みのクライアント専用ウィジェット） |
| `L2-13` | `specialized` (`frontend`) | Server / Client Components 境界違反（非シリアライズ値渡し・Clientからのサーバー専用資産参照） | Server Component から `'use client'` へ通常関数・クラスインスタンス等を渡している、または `'use client'` から DB / サーバー秘密設定を import している | 境界 Props は直列化可能な DTO（または `'use server'` Action）に限定し、サーバー専用モジュールを `'server-only'` で保護する | `'use client'` ツリー内部同士（Client → Client）での通常のコールバック関数 Props 受け渡し |
| `L2-14` | `specialized` (`frontend`) | 実ブラウザCSS切り抜き（`overflow: hidden` / 包含ブロック）とビューポート占有APIの対象階層ズレ | 内側要素のみを `requestFullscreen()` して外側の兄弟操作バーが隠れる、または `overflow: hidden` / `transform` 親要素内に `fixed` / メニューを描画している | 全画面対象は操作系・通知を含む外枠要素に指定し、フローティング UI は Portal（`document.body`）または `popover` / `<dialog>` Top Layer へ出す | 意図的にスクロール枠内でクリップさせるインライン要素であり、メニューや操作到達性を損なわない装飾 |

### 2.3 Cluster `2C`: DBクエリ性能・無停止マイグレーション・数値/日時精度（7件）

| ID | Tier / Track | パターン名 | 差分で探す検出シグナル | 求める修正方針 | 指摘しない免除境界（Waiver） |
|---|---|---|---|---|---|
| `L2-15` | `core` | ループ内での個別クエリ・API呼び出しによる N+1 問題 | `for` ループや `Promise.all(items.map(...))` 内で要素ごとに個別 `SELECT` や外部 API を発行している | ID 集合による `WHERE id IN (...)` 一括取得、`JOIN + GROUP BY`、またはバッチローダーで 1〜2 クエリへ集約する | 要素数が仕様上 2〜3 件の固定極小定数リストであり、結合化がかえって可読性を損なう場合 |
| `L2-16` | `specialized` (`backend-db`) | `LIMIT`・ページネーションを持たない大テーブル無制限全件取得 | ログ・履歴・注文等の増加テーブルに `LIMIT` なしで `SELECT *` / `findMany` し、メモリ上で `.filter().slice()` している | 絞り込み条件を SQL `WHERE` 句へ移し、上限クランプ済み `LIMIT` とカーソルページネーションおよび必要列選択を強制する | 都道府県マスタやシステムロール定義など、上限件数が数十件以下で固定された小規模マスタ表 |
| `L2-17` | `specialized` (`backend-db`) | 検索条件と複合インデックスの不整合および列への関数適用によるインデックス無効化 | `WHERE DATE(created_at) = ...` / `LOWER(col)` のように列側へ関数を掛けている、または複合インデックスの先頭列を欠いた条件で検索している | 日時は半開区間 `col >= start AND col < end` へ書き換え、実クエリの `WHERE` / `ORDER BY` と複合インデックス先頭列（または式インデックス）を一致させる | 該当式そのものに対する式インデックス（Expression Index）が既に定義・検証されているクエリ |
| `L2-18` | `specialized` (`backend-db`) | 無停止デプロイと切り戻しを壊す破壊的DBマイグレーション（即時 `NOT NULL`・稼働中列削除） | 稼働中テーブルでの即時 `DROP COLUMN` / `RENAME COLUMN`、`CONCURRENTLY` なしの `CREATE INDEX`、段階を踏まない `NOT NULL` 追加 | Expand-Contract（NULL許容追加＋`CREATE INDEX CONCURRENTLY`＋`NOT VALID` 制約 → バックフィル＋`VALIDATE` → 次リリース以降で旧列削除）へ分割する | 同一マイグレーション内で新規作成したばかりの空テーブル（既存行 0 件・旧コード未参照）への制約・索引定義 |
| `L2-19` | `specialized` (`backend-db`) | DBトランザクションを開いたままの外部HTTP通信・重いI/Oによる接続枯渇 | `db.transaction` / `session.begin()` / `FOR UPDATE` のスコープ内部で外部 HTTP `fetch`・メール送信・重い変換処理を待機している | ①短い Tx で状態予約（`processing`）→ ②Tx 外でタイムアウト付き外部通信 → ③短い Tx で確定または失敗復元の3段階へ分離する | 外部ネットワーク通信を含まない同一 DB 内のストアド処理、または専用ジョブ接続でロック競合を起こさない設計根拠が明示されたバッチ |
| `L2-20` | `core` | 金額・数量換算への浮動小数点（`float` / `Number`）使用による丸め誤差と単位混同 | 金額・税額・割引計算に `float` や小数 `Number` 演算を使っている、または最小単位（`cents`）と主単位（`dollars`）を混在させている | 最小通貨単位の整数（`cents` / `円`）または文字列起点の `decimal.Decimal` に統一し、`ROUND_HALF_UP` 等の丸め規則と単位名を型に明記する | チャート描画座標・機械学習スコア・統計近似値など、会計・在庫の厳密一致を要しない科学計算 |
| `L2-21` | `specialized` (`backend-db`) | タイムゾーンなし（naive）日時と UTC（aware）日時の混在による比較エラー・境界ズレ | `datetime.utcnow()` や `tz` なしの `datetime.now()` と、DB `TIMESTAMPTZ` 等の aware `datetime` が同一コード経路に混在している | サーバー内部を常に `datetime.now(timezone.utc)`（aware UTC）へ統一し、入力パース境界で `tzinfo` 未設定の naive 日時を拒否・正規化する | タイムゾーン概念を持たない純粋な暦日（`datetime.date`：誕生日・祝日マスタ等）の比較 |

### 2.4 Cluster `2D`: 非同期競合・サーバー状態共有・Runtime寿命・ビルド境界（7件）

| ID | Tier / Track | パターン名 | 差分で探す検出シグナル | 求める修正方針 | 指摘しない免除境界（Waiver） |
|---|---|---|---|---|---|
| `L2-22` | `core` | 連続非同期通信における古い応答の後着上書き（Stale Response / `AbortController` 欠落） | 検索入力・タブ/フィルタ変更ごとの `fetch` に前回通信の中断（`AbortController`）やリクエスト世代チェックがなく到着順に `setState` している | `AbortController` の `signal` を `fetch` に渡し、次回発火・アンマウント時に `abort()` して古い応答の上書きを遮断する | 送信ボタンを通信完了まで `disabled` ロックする単発ミューテーション等、並列リクエストが構造上発生しない操作 |
| `L2-23` | `specialized` (`frontend`) | 複数タブ間の `localStorage` 読み書き上書き消失と `storage` イベント無限連鎖 | マウント時の古いメモリ塊で `localStorage` 全体を上書き保存している、または `storage` イベント受信時に毎回変化する値付きで再 `setItem` している | エンティティ単位にキーを分割（または直前最新値とマージ）し、外部 `storage` イベント反映時は同値判定・起源フラグで再書き込みを抑止する | 単一タブ完結が仕様で保証される `sessionStorage` 利用箇所 |
| `L2-24` | `specialized` (`backend-db`) | SSR/サーバー環境でのクライアント用SDK誤用・シングルトン状態共有によるリクエスト間混線と初期化競合 | SSR / API ルートのモジュール先頭シングルトンに対して `auth.setSession` 等でリクエスト別のユーザー状態を書き換えている、または Singleflight なしの遅延初期化がある | 認証・ユーザー文脈を持つクライアント（`@supabase/ssr` `createServerClient` 等）は必ずリクエスト単位に生成し、共有キャッシュ初期化は In-flight Promise を共有する | ユーザー文脈を一切持たない不変設定オブジェクトや、スレッド/リクエスト安全な DB コネクションプール本体 |
| `L2-25` | `specialized` (`runtime`) | 非同期関数（Python `async def` / Rust `async fn`）内での同期ブロッキングI/O直接実行 | `async def` / `async fn` 内で `requests.*`・`time.sleep`・`subprocess.run`・`std::thread::sleep`・同期ファイル/DB I/O を直接呼んでいる | 非同期ネイティブ API（`httpx.AsyncClient`, `asyncio.sleep`, `tokio::fs`）へ置換するか、`asyncio.to_thread` / `spawn_blocking` へオフロードする | CLI スクリプトや同期 WSGI ワーカーなど、非同期イベントループ外で動く通常の同期関数（`def` / `fn`） |
| `L2-26` | `specialized` (`runtime`) | 協調的キャンセル伝播の断絶（Go `context.Background()` 置換 / Python `CancelledError` 吸収）とタスクリーク | 引数 `ctx` があるのに `context.Background()` を下流へ渡す、`WithTimeout` の `defer cancel()` 漏れ、`except BaseException:` での `CancelledError` 吸収、未保持 `create_task` | 親 `ctx` から派生させて `defer cancel()` を徹底し、Python は `Exception` のみ捕捉して `CancelledError` を通し、`TaskGroup` 等でタスク寿命を管理する | リクエスト応答後に意図的に切り離す監査ジョブ等で、別途デッドライン付き専用 Context とワーカーキューで寿命上限が管理されている場合 |
| `L2-27` | `specialized` (`runtime`) | 同期ロック保持の `.await` 跨ぎデッドロック・ループ内 `defer Close()` 枯渇・本番 `.unwrap()`/整数キャストパニック | Rust で `std::sync::MutexGuard` を保持したまま `.await` する、外部入力に `.unwrap()` / `&s[..n]` / `i64 as usize` を使う、Go の `for` ループ内で `defer Close()` する | `.await` 前にブロックスコープでロックを drop し、本番境界は `?`・`.get()`・`usize::try_from` を使い、Go ループ内リソースは反復関数へ分けて即時 `defer Close()` する | テストコード内の `.unwrap()`、およびプロセス起動時の固定リテラル正規表現コンパイルなど不変条件が自明な `expect` |
| `L2-28` | `specialized` (`supply-chain`) | 新規資産・環境変数追加時の差分ビルドキャッシュハッシュ入力漏れと Edge への Node 専用 API 混入 | 新規テンプレート/設定ディレクトリや環境変数を追加したのに `turbo.json` 等の `inputs`/`env` が未更新、または `runtime: "edge"` / Workers に `node:fs` 等を混入している | 出力に影響する全資産パスと環境変数をビルドキャッシュハッシュ入力へ同期追加し、Edge 経路は Web 標準 API 互換モジュールのみに制限する | `runtime: "nodejs"` が明示されたサーバー専用 API ルートおよびビルド時専用の CLI スクリプトでの `node:fs` 利用 |

---

## 3. スタック横断の重要不変条件（誤指摘防止ガード）

- **Rules of Hooks とガード節平坦化の優先順位**: `L1-05`（深いネストの平坦化）を提案する際、React コンポーネント内の Hook 呼び出しより前へ早期 `return` を移動させてはならない（`L2-09` 違反になる）。全 Hook 呼び出し完了直後のガード節は常に正当である。
- **言語イディオムと順序制約の尊重**: Go の明示的な `if err != nil { return fmt.Errorf("...: %w", err) }` や `for ... range` ループに対して無理な関数型チェーン化を提案しない。またレート制限や順序保証のための直列 `for (const x of list) { await send(x); }` を無断で `Promise.all` / `asyncio.gather` 並列化してはならない（DB 一括取得が可能な `L2-15` N+1 とは明確に区別する）。
- **テストモックと実環境の横断照合**: JSDOM やインメモリ DB モックでのテスト通過を根拠に `L2-14`（CSS切り抜き・Fullscreen階層ズレ）、`L2-18`（無停止マイグレーション）、`L2-21`（`TIMESTAMPTZ` aware/naive混在）、`L2-28`（Edgeランタイム互換）を安全と判定しない。

---

## 4. 差分レビュー時の 60 秒アーキテクチャ診断フロー

```mermaid
flowchart TD
  A["変更ファイルを実行層・スタック別に分類"] --> B{"層境界・import方向・例外/補償の非対称性？"}
  B -->|"Yes"| C["Cluster 2A を点検（L2-01, L2-03..08）"]
  B -->|"No"| D{"React Hooks・SSR/RSC・CSS切り抜き変更？"}
  D -->|"Yes"| E["Cluster 2B を点検（L2-02, L2-09..14）"]
  D -->|"No"| F{"SQL・Migration・金額計算・日時比較を含む？"}
  F -->|"Yes"| G["Cluster 2C を点検（L2-15..21）"]
  F -->|"No"| H{"連続fetch・Storage・SSR SDK・async/Go/Rust・Build設定？"}
  H -->|"Yes"| I["Cluster 2D を点検（L2-22..28）"]
  H -->|"No"| J["Level 2 アーキテクチャ境界は健全"]
```

---

## 5. Coding Agent への原則ベース修正プロンプト例

- **L2-01 / L2-06（層責務分離）**: 「`L2-01` および `L2-06` を解消してください。業務ルール計算と失敗判定を `Response` や DB に依存しない純粋関数（Result 型返却）として `domain` モジュールへ抽出し、SQL 実行はリポジトリ層へ、HTTP ステータス変換は `routes` ハンドラ境界へ分離してください。」
- **L2-05（例外原因チェーン保持）**: 「`L2-05`（例外再送出時の原因チェーン断絶）を修正してください。業務エラーを巻き込む広域 `try/catch` を縮小し、I/O 例外を再送出する際は必ず `{ cause: err }`（Python は `from exc`、Go は `%w`）で元の例外を連結してください。」
- **L2-09 / L2-11（React Hooks 安全性）**: 「`L2-09` と `L2-11` を修正してください。早期 `return` をすべての Hook 呼び出しの直後へ移動して Hook 実行順序を固定し、`useEffect` のイベント購読は `AbortController` の `signal` を用いて Strict Mode 再マウント時も確実にクリーンアップしてください。」
- **L2-18 / L2-19（DB 運用安全性）**: 「`L2-18`・`L2-19` を解消してください。マイグレーションは Expand-Contract に従い NULL 許容列追加と `CREATE INDEX CONCURRENTLY` のみに分割して稼働中旧列の即時削除をやめ、外部 HTTP API 通信は `db.transaction` スコープの外へ出してコネクション枯渇を防いでください。」
- **L2-24 / L2-26（並行リクエスト・キャンセル境界）**: 「`L2-24`・`L2-26` を修正してください。サーバーモジュール先頭での認証状態付き SDK シングルトン共有をやめてリクエスト単位のサーバー用クライアント生成へ変更し、下流呼び出しには `context.Background()` ではなく上流の `ctx`（`defer cancel()` 付き）を伝播させてください。」
