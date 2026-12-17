# Step 3: 低認知負荷 Chat PR 解説テンプレート & GFM Mermaid 安全規約

本ドキュメントは、`human-first-pr` の Chat 出力（Size M / L / XL、および Text-Only モード）における **「最初の 10 秒で全体像と見る箇所が掴める」2 層段階開示テンプレート** と、GFM / Chat レンダラ共通の Mermaid 安全規約を定める正本です。

> [!NOTE]
> - Size S（既定モード）の超簡潔テンプレートは `SKILL.md` を正本とし、Size S では本書を読み込まない（`BR003`）。
> - `--extend` モードで積み上げる深掘りセクション・クイズは [extend-guide.md](extend-guide.md) を参照。

## 目次

- [1. 低認知負荷 2 層テンプレート（10 秒トップ ＋ 折りたたみ）](#1-低認知負荷-2-層テンプレート10-秒トップ--折りたたみ)
- [2. Size M / L / XL 別の構成と Zero-Empty-Section 原則](#2-size-m--l--xl-別の構成と-zero-empty-section-原則)
- [3. Text-Only モード仕様（`--badge-mode text`）](#3-text-only-モード仕様--badge-mode-text)
- [4. Hero Mermaid 1 枚主義と GFM 安全規約](#4-hero-mermaid-1-枚主義と-gfm-安全規約)
- [5. 検証済み Chat 解説サンプル 3 例](#5-検証済み-chat-解説サンプル-3-例)

---

## 1. 低認知負荷 2 層テンプレート（10 秒トップ ＋ 折りたたみ）

従来の「5 セクション固定・Mermaid 3 図・ワイド 4 列表・同じ説明の反復」を廃止し、**「10 秒で掴める初期表示（Tier 1）」** と **「必要な人だけ開く詳細（Tier 2: `<details>`）」** の 2 層に分離します。

### 1.1 Tier 1: 初期表示（常時展開・最初の 1 画面に収める）

1. **`## 全体像`（結論 1〜2 文 ＋ Before / After 2 行）**
   - 推奨 5 非空行以内・300 字以内（上限 8 行・500 字、`BR001`/`BR002`）。
   - 長い背景散文の代わりに、太字なしの値ラベル `- 従来:` / `- 変更後:` で差分を一瞬で伝える。
   - `> 🎯 Scope:` バナーは **ノイズがある（`safe_to_skip_files > 0`）、Size L/XL、または実質 150 行以上のときのみ** 1 行で置く（ノイズのない小規模 Size M では無理に出さない、`BR004`）。依存追加があれば同じ行または直下に 1 行で添える（`BR013`）。
2. **Hero 図解 1 枚（Mermaid 1 図・6 ノード以下推奨／上限 8）＋ 1〜2 行キャプション**
   - **1 PR = 1 枚絵** を原則とする。図の前後で同じ流れを文章で反復せず、図の直下に **「図だけでは伝わらない変化の核心」を 1〜2 行** だけ添える（`BR010`）。
   - **PR 内に UI スクショや画像差分がある場合**: 該当画像（Markdown 画像リンクや画像ファイルパス）を参照して視覚理解に活かし、言葉での UI 実況を省く。
   - **`pie showData` は廃止**（`BR007` WARN）。ノイズ割合は 1 行の `Scope` バーで十分伝わるため、縦幅を奪う円グラフは出さない。
3. **`### 最初に見る箇所（Must-Read）`（番号付き 1 行リスト・ワイド表廃止）**
   - 折り返しが読みにくい 4 列 Markdown 表をやめ、`Must-Read` の核心ファイル（目安 1〜5 件）を理解順（型・スキーマ → コアロジック → API/UI 結線）の **番号付き 1 行リスト** で並べる（`BR012`）。
   - `boilerplate_heavy` ファイルは `（※L53–94 は定型ラッパーのため流し読み可）` のように 1 フレーズで読み飛ばしレンジを添える。
   - Size L/XL で `Must-Read` が多い場合、初期表示には核心の 3〜5 件（または XL チャンク目次）のみを出し、残りは `<details>` へ収める。
4. **`### 要注意`（該当がある場合のみ 1〜3 行・無ければセクションごと省略）**
   - PR 説明文とのギャップ、自動生成ファイルの手動改変疑い（`SUSPECTED_MANUAL_GEN_EDIT`）、テスト `.skip`・アサーション削除、DB ロック・破壊的変更だけを表に出す。問題がなければ見出しごと書かない。

### 1.2 Tier 2: 段階的開示（`<details>` 折りたたみ・最大 2〜3 ブロック）

初期視認量を圧迫する二次情報はすべて `<details>` に退避します。

- **`<details><summary>⏭️ Safe-to-Skip・その他ファイル（Skim N件 / Safe-to-Skip M件）</summary>`**（`safe_to_skip_files > 0` または `Skim` ファイルがあるとき配置、`BR011`）:
  - `👀 Skim`（テスト・単純結線・ドキュメント）、`⏭️ Safe-to-Skip`（lockfile・自動生成物）、検証コマンド実行結果・未確認事項をまとめる。
- **`<details><summary>設計判断の比較（該当時のみ）</summary>`**:
  - 複数の実装案・トレードオフがあるときのみ配置する。表を使う場合は 3〜4 列・短語句に抑える。
- **`<details><summary>補足図解（Size L/XL で 2 図目が有用なときのみ）</summary>`**:
  - 1 枚絵だけでは追えない重要な時系列・状態遷移がある場合のみ 2 図目を折りたたみ内に収める（`default` モードの Mermaid 総数は 1 図推奨・上限 2 図、`BR007`）。

---

## 2. Size M / L / XL 別の構成と Zero-Empty-Section 原則

**中身が薄い・該当事項がないセクションは見出しごと省略する（Zero-Empty-Section 原則）。**

| Size | 初期表示の目安 | Tier 1（常時展開） | Tier 2（`<details>`） | 出さないもの |
|---|---|---|---|---|
| **Size M** | 18〜30 行（30〜60 秒） | `## 全体像`（結論＋従来/変更後）＋必要時 Scope 1 行 ＋ Hero 図 1 枚＋1〜2 行補足 ＋ `### 最初に見る箇所（Must-Read）` 1 行リスト ＋ 該当時のみ `### 要注意` | Skim / Safe-to-Skip 一覧、必要時のみ設計比較 | `pie`・2 図目・4 列ファイル一覧表・空の注意セクション |
| **Size L** | 25〜40 行（1〜2 分） | Size M と同骨格 ＋ 設計の決め手 1 行（必要な場合） | Skim / Safe-to-Skip 一覧、設計比較表、必要時のみ補足 2 図目 | `pie`・4 列ファイル一覧表・初期展開の 2 図目 |
| **Size XL** | 25〜35 行（全体地図＋目次） | `## 全体像`（2 文）＋ Scope 1 行 ＋ **全体モジュール地図 1 枚（6〜8 ノード）** ＋ 該当時のみ `### 要注意` ＋ **分割読解目次（Chunk 1〜4、各 1 行）** | **Chunk 1〜4 を個別 `<details>` に格納** ＋ Safe-to-Skip 一覧 | 全ファイル一括羅列・巨大 1 枚図 |

### Size XL のチャンク別折りたたみ書式

```markdown
### 分割読解の順番（全 3 チャンク・目安 35 分）
1. Chunk 1: データ契約とマイグレーション（約 10 分）: テーブル定義と状態値を先に押さえる
2. Chunk 2: 請求計算と状態遷移コア（約 15 分）: 端数・税率計算とキャンセル再計算を確認
3. Chunk 3: API 結線と異常系テスト（約 10 分）: 認可漏れと境界値テストを確認

<details>
<summary>Chunk 1: データ契約とマイグレーション（2ファイル・約10分）</summary>

1. `db/migrations/008_invoice.sql`（L1–45）: `invoices` テーブル定義と一意制約
2. `src/types/invoice.ts`（L1–38）: 請求ステータス型定義

</details>
```

---

## 3. Text-Only モード仕様（`--badge-mode text`）

ユーザーが「絵文字なし」「テキスト表記で」と指定した場合、またはリポジトリの `CLAUDE.md` / `AGENTS.md` / `.yomiyasu-words/` に絵文字禁止がある場合は、`--badge-mode text` を適用し、**絵文字を 1 文字も出力しない**。同一解説内での絵文字バッジとテキストバッジの混在も禁止（`BR014` FAIL）。

| 出力位置 | Visual Badge Mode（既定） | Text-Only Mode（`--badge-mode text`） |
|---|---|---|
| Scope 1 行バー | `> 🎯 Scope: ...` | `> [SCOPE] ...`（または `> [Scope] ...`） |
| Must-Read 区分（表・詳細内） | `🧠 Must-Read` | `[MUST]` |
| Skim 区分（詳細内） | `👀 Skim` | `[SKIM]` |
| Safe-to-Skip `<summary>` | `<summary>⏭️ Safe-to-Skip・その他（...）</summary>` | `<summary>[SKIP] Safe-to-Skip・その他（...）</summary>` |

※ 行頭を `[MUST]: ...` と書くと Markdown の参照リンク定義と誤認されるため、凡例を書く場合は `区分: [MUST] 熟読 / [SKIM] 流し読み / [SKIP] 自動生成・ロックファイル` の形式にする。

---

## 4. Hero Mermaid 1 枚主義と GFM 安全規約

### 4.1 図種選定と枚数上限（`BR007`）

- **枚数上限**:
  - `default` モード: **1 図推奨**（2 図で WARN、3 図以上で FAIL）。2 図目が必要な Size L/XL でも原則 `<details>` 内に格納する。
  - `--extend` モード: 最大 **3 図まで許可**（4 図以上で FAIL）。
  - **`pie showData`**: 既定モードでは非推奨（`BR007` WARN）。
- **ノード・アクター数上限（`BR007`）**: 1 図あたり **6 個以下推奨**（7〜8 個で WARN、**9 個以上で FAIL**）。個別ファイル名ではなく責務・モジュール単位に集約する。

| Mermaid 図種 | 使う場面 | 制約 |
|---|---|---|
| `flowchart LR` | 変更前後の構造変化・データフロー・責務分離（最頻出） | 6〜8 ノード以内、規定 `classDef` 4 色（`color:#000`） |
| `sequenceDiagram` | API 呼び出し・非同期ジョブ・リトライ順序が核心のとき | `autonumber`＋`alt`/`else`、アクター上限 8 以下、`classDef` 禁止 |
| `stateDiagram-v2` | ステータス・ライフサイクル遷移の変化 | 状態 ID にハイフン `-` 禁止、`classDef` 禁止 |
| `erDiagram` | テーブル新設・外部キー変更 | 変更テーブル＋直接関連 1 ホップ、型内 `()` とエンティティ名ハイフン禁止、`classDef` 禁止 |

### 4.2 GFM / Chat Mermaid 安全規約（`BR008` / `BR009` / `BR010`）

1. **予約語裸 ID 禁止**: `end`, `class`, `subgraph`, `graph`, `flowchart`, `style`, `click`, `default` を裸ノード ID にしない（例: `n_end`）。
2. **`:::` 短縮記法禁止**: `A:::added` ではなく別行で `class A,B added` と指定する。
3. **特殊文字ラベルの `"..."` クォート必須**: `/`, `()`, `[]`, `{}`, `:`, `;`, `#`, `&`, `@`, 空白, 日本語を含むノード・矢印・`subgraph`・`participant` ラベルは必ず `"..."` で囲み、内側に `"` を入れない。
4. **生 `<>` 禁止**: 改行の `<br/>` のみ許可。ジェネリクス等は `List[str]` や `string_array` と表記する。
5. **`classDef` は `flowchart` 限定＆規定 4 色（`color:#000` 必須）**:

```mermaid
classDef added fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#000
classDef modified fill:#fef9c3,stroke:#ca8a04,stroke-width:2px,color:#000
classDef risk fill:#fee2e2,stroke:#dc2626,stroke-width:2px,color:#000
classDef base fill:#f3f4f6,stroke:#6b7280,stroke-width:1px,color:#000
```

6. **図種固有禁止**: `erDiagram` の型内 `()` / エンティティ名ハイフン禁止、`stateDiagram-v2` の状態 ID ハイフン禁止、`subgraph` 内 `direction`＋クロス接続禁止。
7. **簡潔キャプション添え（`BR010`）**: 図を含むセクション内に、変化の核心を伝える 1〜2 行の補足文を必ず添える（図を裸置きしない）。

---

## 5. 検証済み Chat 解説サンプル 3 例

以下はいずれも `pr_briefing_lint.py --mode default`（`BR001`〜`BR016`）を通過する低認知負荷サンプルです。

### 例 1: Size S（10 秒読了・軽微な `risk_path` 1 行注記つき）

````markdown
## 全体像
契約一覧の日付整形で `expiresAt` が `null` のときに `TypeError` が出ていた不具合を修正する PR です。

- `src/utils/date_format.ts`（`formatDisplayDate`）: `null` / `undefined` の場合は `Date` 変換せず `null` を返す分岐を追加しています
- `tests/test_date_format.ts`: `null`・`undefined`・うるう年境界の単体テスト 3 件を追加しています
- 確認ポイント: 呼び出し元 `ContractRow` が `null` 返却時に「無期限」を表示するか確認が必要です（手元テストは未実行）
````

### 例 2: Size M（10 秒トップ約 25 行 ＋ `<details>` 2 個・情報欠損ゼロ）

````markdown
## 全体像
期限切れ JWT で再ログイン画面へ無限リダイレクトしていた認証不具合を修正する PR です。
- 従来: 期限切れエラーをすべて `302` へ流し、リフレッシュ失効後もループしていた
- 変更後: サーバー側で 1 回だけ再取得を試み、失敗時は即 `401` でセッションを終了する

> 🎯 Scope: 見る箇所 3ファイル (140行・約5分) ｜ 除外 9ファイル (2,620行) ｜ 依存追加: `pydantic`（入力境界の型検証）

```mermaid
flowchart LR
    req["API要求 (期限切れJWT)"] --> auth["Bearer検証 (pydantic)"]
    auth -->|"初回のみ"| ref["1回再取得"]
    ref -->|"成功"| ok["200 OK 継続"]
    ref -->|"失敗 / 上限超過"| ng["401 終了 (旧: 302ループ)"]
    classDef added fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#000
    classDef modified fill:#fef9c3,stroke:#ca8a04,stroke-width:2px,color:#000
    classDef base fill:#f3f4f6,stroke:#6b7280,stroke-width:1px,color:#000
    class req,ok base
    class auth modified
    class ref,ng added
```
不正入力はストア照会前に `pydantic` が `400` で弾き、同一リクエスト内は `refresh_attempted` フラグで再試行を 1 回に制限します。

### 最初に見る箇所（Must-Read）
1. `src/types/auth_schema.py`（L10–28）: `RefreshRequest` の入力検証定義
2. `src/domain/token_verifier.py`（L18–52）: 1 回上限リフレッシュ制御（※L53–94 は定型ラッパーのため流し読み可）
3. `src/api/auth_middleware.py`（L24–60）: 失敗時 `401` 返却分岐（※冒頭 null チェック群は定型防御コード）

### 要注意
- PR 説明文には「Redis 上のリフレッシュトークン TTL も短縮」と記載されていますが、実差分に TTL 変更は含まれていません

<details>
<summary>⏭️ Safe-to-Skip・その他ファイル（Skim 2件 / Safe-to-Skip 7件 / 検証状況）</summary>

- `src/api/routes.py`（👀 Skim）: 新ミドルウェアの DI 結線のみ
- `tests/test_auth_refresh.py`（👀 Skim）: 期限切れ・上限超過・形式不正の単体テスト 14 件
- `pyproject.toml` / `uv.lock`（⏭️ Safe-to-Skip）: `pydantic` 追加とロック更新（2,100 行）
- `src/api/client.gen.py`（⏭️ Safe-to-Skip）: OpenAPI 再生成（420 行、手動改変なし）
- `tests/__snapshots__/auth.snap` ほか 3 件（⏭️ Safe-to-Skip）: `401` 応答に合わせたスナップショット更新（30 行）
- 検証状況: `pytest tests/test_auth_refresh.py` 14 件通過を確認済み、ステージング画面遷移は未確認

</details>

<details>
<summary>設計判断の比較（サーバー側 1 回制御 vs クライアント再試行）</summary>

| 方式 | ループ抑止 | クライアント互換 | 改修範囲 | 判断 |
|---|---|---|---|---|
| サーバー側 1 回再取得＋失敗時 401 | ◎ サーバーで強制 | ○ 既存ヘッダ維持 | ○ ミドルウェア局所 | 採用 |
| クライアント側バックオフのみ | △ 実装差で残存 | ◎ サーバー無変更 | × 全クライアント改修 | 不採用 |

</details>
````

### 例 3: Size XL ＋ Text-Only モード（`--badge-mode text`・絵文字 0 文字・チャンク折りたたみ）

````markdown
## 全体像
注文確定イベントを同一 DB トランザクション内の Outbox テーブルへ書き出し、非同期ワーカーから外部 Webhook へ配送する構成へ刷新する PR です。
- 従来: DB コミット前に Webhook を直接 HTTP 送信し、ロールバック時に誤通知が残っていた
- 変更後: `outbox_events` への登録を注文と同一トランザクションへ統合し、ワーカーが最大 5 回再送する

> [SCOPE] 見る箇所 14ファイル (680行・約25分) ｜ 除外 6ファイル (1,940行)

```mermaid
flowchart LR
    ord["OrderService"] -->|"同一TX書込"| db["outbox_events"]
    db -->|"ポーリング配送"| wrk["WebhookWorker"]
    wrk -->|"送信"| ext["外部Webhook先"]
    wrk -->|"5回超過"| dlq["failed 記録"]
    classDef added fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#000
    classDef modified fill:#fef9c3,stroke:#ca8a04,stroke-width:2px,color:#000
    classDef base fill:#f3f4f6,stroke:#6b7280,stroke-width:1px,color:#000
    class ext base
    class ord modified
    class db,wrk,dlq added
```
外部 Webhook 先の一時障害が注文確定トランザクションへ波及しない責務境界へ分離しています。

### 分割読解の順番（全 3 チャンク・目安 25 分）
1. Chunk 1（約 7 分）: スキーマと型契約（`db/migrations/002_outbox.sql` ほか 3 件）
2. Chunk 2（約 12 分）: トランザクション統合と配送ワーカー（`src/domain/order_service.py` ほか 5 件）
3. Chunk 3（約 6 分）: API 結線とロールバック検証テスト（`tests/test_outbox.py` ほか 4 件）

### 要注意
- 本番ワーカー環境へポーリング間隔の環境変数が設定済みかデプロイ前に確認が必要です

<details>
<summary>Chunk 1: スキーマと型契約（4ファイル・約7分）</summary>

1. `db/migrations/002_outbox.sql`（[MUST] L1–26）: `outbox_events` テーブル定義と未送信抽出インデックス
2. `src/types/outbox.ts`（[MUST] L1–42）: イベント状態（`pending` / `sent` / `failed`）の型契約

</details>

<details>
<summary>Chunk 2: トランザクション統合と配送ワーカー（6ファイル・約12分）</summary>

1. `src/domain/order_service.py`（[MUST] L32–68）: 同一 TX 登録の本質箇所（※L69 以降の DTO 詰め替えは流し読み可）
2. `src/workers/webhook_worker.py`（[MUST] L15–84）: ポーリング取得・上限 5 回リトライ制御

</details>

<details>
<summary>[SKIP] Safe-to-Skip・Chunk 3 テスト一覧（10ファイル）</summary>

- `tests/test_outbox.py`（[SKIM]）: ロールバック時にイベントが残らないことを検証するテスト 6 件
- `pnpm-lock.yaml`（[SKIP]）: 依存解決の自動更新（1,050 行）
- `src/db/types.gen.ts` ほか 4 件（[SKIP]）: SQL スキーマからの型再生成（890 行、手動改変なし）

</details>
````
