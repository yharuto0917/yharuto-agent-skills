# Level 2 リファレンス: Architecture 監査基準（責務分離・SSoT・依存方向・例外境界）

本マニュアルは、Pattern Atlas の **Level 2（`lens: "architecture"` / `L2-01`〜`L2-05`）** に関する詳細判定基準である。単一ファイル単位の美しさではなく、「変更したときにどこまで壊れるか」「単体テストを純粋に書けるか」「状態の信頼源が1つに定まっているか」というモジュール境界と設計健全性（Code Health）を監査する。

---

## 1. アーキテクチャ監査の3原則

1. **薄い境界・純粋なコア（Functional Core, Imperative Shell）**: HTTP ハンドラ・CLI 引数パーサ・UI コンポーネントは「入力検証 → ドメイン関数の呼び出し → 結果の整形」に徹し、計算・状態遷移・権限ルールは副作用のない純粋関数として切り出す。
2. **単一信頼源（Single Source of Truth）**: 同じ意味を持つ状態を2箇所に複製しない。既存の props・state・DB レコードから計算できる値は同期的に導出し、手動同期コード（`useEffect` での `setState` 等）を排除する。
3. **一方向依存（Acyclic Dependency Graph）**: 依存の矢印は常に「上位の境界層（Pages / Routes / CLI） → ドメイン層（Domain / Services） → 共有契約（Shared Types / Constants）」の一方向へ保ち、下位層から上位層への逆参照・循環依存を禁止する。

---

## 2. パターン別判定チェックリストと免除境界（Waiver）

| ID | パターン名 | 差分で探す検出シグナル | 求める修正方針 | 指摘しない免除境界（Waiver） |
|---|---|---|---|---|
| `L2-01` | HTTPハンドラ／UIコンポーネントへのビジネスロジック・DB操作の漏出 | `routes/api/**` や `.tsx` コンポーネント内に間隔計算・課金計算・複雑な条件分岐と生 SQL（`db.run("UPDATE ...")`）が直書きされている | 純粋計算を `domain` モジュールへ、永続化をリポジトリ関数へ抽出し、ハンドラ／コンポーネントを薄い調停層に戻す | 単純な1テーブルの参照だけでビジネスルールを持たない最小 CRUD エンドポイント（例: `/api/health` や単純な一覧取得） |
| `L2-02` | 状態の二重管理（Single Source of Truth 違反・派生Stateの重複保持） | props や他 state から計算できる値（フィルタ結果、合計件数、残り秒数、バリデーション結果）を別 `useState` に複製し `useEffect` で `setState` している | 重複した `useState` と同期用 `useEffect` を削除し、レンダー中に直接計算する（計算コストが高い場合のみ `useMemo`） | 外部システム（タイマー、WebSocket、DOM 計測、サーバー同期）との購読・同期を行う本来の `useEffect`、および「初期値だけ props から受け取り以降は独立編集するフォーム下書き」 |
| `L2-03` | モジュール間の循環依存と過度な結合 | `domain/` や `shared/` が `routes/` や `pages/` を import している、モジュール A と B が互いに import し合っている、共通モジュールへ個別機能専用の `if (feature === ...)` を継ぎ足している | 共有定数・型・純粋関数を依存のない最下位モジュール（`shared/` 等）へ移し、依存グラフを DAG（非巡回有向グラフ）へ戻す | TypeScript の `import type` のみでランタイム循環を起こさない相互型参照（ただし設計上の結合が過度なら型も `shared/` へ切り出す） |
| `L2-04` | 外部API・インフラ都合のデータ構造のドメイン層への浸食 | ドメイン関数や UI コンポーネント内で `row.metadata_json` を直接 `JSON.parse` している、DB の `0/1` フラグや外部ベンダー固有フィールド名（`stripe_*`, `snake_case`）がドメイン条件へ露出している | 外部 API／DB 境界にアダプタ（Mapper + スキーマ検証）を1箇所だけ置き、内部ではクリーンなドメイン型のみを流通させる | 境界アダプタ層そのもの（`db/mappers.ts`, `clients/*.ts`）や、外部公開契約として既存 JSON キー名を互換維持する必要があるシリアライザ |
| `L2-05` | エラーコンテキストの欠落または不適切なレイヤーでの例外処理 | 下位関数が元エラーを捨てて `throw new Error("failed")` へ握り替える、ドメイン関数が `Response.json(..., { status: 400 })` を直接返す、業務検証と I/O 障害を1つの広域 `try/catch` に混ぜる | 下位層は型付きドメインエラー＋ `{ cause: err }` で原因と種別を保持し、HTTP ステータス／CLI 終了コードへの変換は最上位の境界レイヤー1箇所へ集約する | 最上位のエラー境界ミドルウェア（`middleware/01.security.ts` 等）や CLI エントリポイント（`main()`）での統一的なエラー変換 |

---

## 3. React / フロントエンド設計の要注意境界

`yharuto-code-review/guidelines/stacks/typescript-react.md` に基づき、フロントエンド設計監査では次の3点を必ず併せて確認する。

- **Rules of Hooks との衝突防止**: `L1-05` の早期 return 平坦化を行う際、`useState` / `useEffect` / `useMemo` より前に条件付き `return` を置いてはならない。全 Hook 呼び出しの直後にガード節があるコードは正当である。
- **useEffect の対称性**: `addEventListener`・`setInterval`・`AbortController` を使う `useEffect` は、アンマウント時と依存変更時のクリーンアップが対になっているかを確認する（Strict Mode の二重マウントでも破綻しないこと）。
- **SSR / CSR 境界**: 初回 SSR とハイドレーションで値が変わる処理（`Date.now()`, `Math.random()`, `window` / `localStorage` 分岐）をマウント前に直接 JSX 描画していないか確認する。

---

## 4. 差分レビュー時の 30 秒アーキテクチャ診断フロー

```mermaid
flowchart TD
  A["変更ファイル一覧を役割別に分類"] --> B{"境界層（Routes/UI）に計算・SQLが直書き？"}
  B -->|"Yes"| C["L2-01 を確認"]
  B -->|"No"| D{"派生StateのuseEffect同期や二重保持？"}
  D -->|"Yes"| E["L2-02 を確認"]
  D -->|"No"| F{"下位から上位への逆import / 外部型露出 / cause欠落？"}
  F -->|"Yes"| G["L2-03 / L2-04 / L2-05 を確認"]
  F -->|"No"| H["アーキテクチャ境界は健全"]
```

---

## 5. Coding Agent への原則ベース修正プロンプト例

- **L2-01**: 「`L2-01`（ハンドラへのビジネスロジック・DB操作漏出）を解消してください。ルール計算を副作用のない純粋関数として `domain.ts` へ抽出し、DB 更新はリポジトリ関数へ移して、ハンドラは入力検証・委譲・応答整形のみにしてください。」
- **L2-02**: 「`L2-02`（Single Source of Truth 違反）を解消してください。既存 props/state から計算できる派生 `useState` と同期用 `useEffect` を削除し、レンダー中に直接計算してください。」
- **L2-05**: 「`L2-05`（エラーコンテキスト欠落）を修正してください。広域 `try/catch` での握り替えをやめ、ドメインエラーはそのまま上位へ通し、外部 I/O 失敗のみ `{ cause: err }` を付けて再送出し、HTTP ステータス変換は最上位ミドルウェアへ集約してください。」
