# Level 3 リファレンス: Security 監査基準（信頼境界・Negative Space・並行性・情報漏洩）

本マニュアルは、Pattern Atlas の **Level 3（`lens: "security"` / `L3-01`〜`L3-06`）** に関する詳細判定基準である。セキュリティ欠陥は「誤った1行」だけでなく「本来あるべき検証の不在（**Negative Space**）」と「同時実行時の競合（**TOCTOU**）」から生じる。`yharuto-code-review` の `security.md` および `concurrency-data.md` と連携し、外部入力から危険シンクまでの経路を必ず実コードで追跡する。

---

## 1. 信頼境界と Negative Space 監査の基本

1. **未信頼入力の定義**: HTTP パラメータ、リクエスト本文、ヘッダ、`Origin`、Cookie、URL クエリ、ファイル名、外部 API 応答、DB に保存されたユーザー投稿値、外部 PR のメタデータやコメントはすべて未信頼入力として扱う。
2. **認証と認可の分離**: 「ログインしているか（認証）」だけでは不十分であり、「その操作ロールを持つか（機能認可）」「その対象オブジェクトの所有者・所属テナントか（オブジェクト単位認可）」の3段階を必ず確認する。
3. **同種実装との比較（Negative Space）**: 新規・変更エンドポイントでは、差分行だけを見ずハンドラ全体と同種の既存ハンドラを横並びで比較し、欠落しているミドルウェア・所有権条件・`Origin` 検証・トランザクション制御を発見する。

---

## 2. パターン別判定チェックリストと安全境界条件

| ID | 脅威パターン | 差分で探す危険シグナル | 求める安全な構成 | 指摘しない安全境界条件（Waiver） |
|---|---|---|---|---|
| `L3-01` | オブジェクト単位の認可漏れ（IDOR） | `WHERE id = ?`、`findUnique({ where: { id: params.id } })`、`body.userId` をそのまま検索条件に使用し、認証主体（`user.id` / `orgId`）での絞り込みが不在 | 認証セッション上の主体 ID を `WHERE id = ? AND owner_id = ?` へ組み込むか、取得直後に厳密な所有権・テナント一致検証を強制する | 公開カタログ（全ユーザー共通の読み取り専用マスタ）や、上流認可ミドルウェア／Row Level Security で対象リソース所有権が確実に強制されている場合 |
| `L3-02` | 外部URLリクエスト機能における SSRF | サーバー側 `fetch(url)` / `urlopen(url)` / `requests.get(url)` へユーザー指定 URL を渡している、`startsWith("http")` のみの緩い検証、`redirect: "follow"` の自動追従 | `URL` パースでスキームを限定（ローカル連携専用なら `http:` + `localhost`/`127.0.0.1`/`::1` 許可リスト）、外部通信ではホスト許可リスト＋DNS 解決後のプライベート/ループバック/メタデータ IP（`169.254.169.254` 等）遮断＋リダイレクト再検証 | ハードコードされた固定ホストのベース URL に対して、厳密にバリデーション済みのパス断片だけを結合している場合 |
| `L3-03` | ファイル操作・読み込みにおけるパストラバーサル | `path.join(base, userInput)`、`base_dir / rel_path`、文字列の `startswith(str(base))` のみ（`resolve` 未実施、兄弟ディレクトリ誤認、シンボリックリンク未考慮） | ベースディレクトリと対象パスの双方を `fs.realpath` / `Path.resolve(strict=True)` で正規化し、`path.relative`（`..` 非開始かつ非絶対パス）または `Path.is_relative_to` で配下一致を検証する | 外部入力をファイルパスに使わず、サーバー側で生成した UUID／固定マッピングテーブルのキーのみから実ファイルパスを引く構成 |
| `L3-04` | インジェクション（SQL / OSコマンド / XSS） | SQL のテンプレートリテラル結合・動的列名埋め込み、`subprocess` の `shell=True` や `exec(\`...\`)`、`innerHTML` / `dangerouslySetInnerHTML` / 未検証 `href`（`javascript:`） | SQL はプレースホルダバインド（動的識別子は固定許可リスト）、OS コマンドは `shell=False` の引数配列渡し＋形式検証、HTML は自動エスケープまたは `http:`/`https:` 限定検証 | ユーザー入力が一切入らない定数文字列リテラル、または上流スキーマで厳密な列挙値（enum）に固定済みの値 |
| `L3-05` | 非同期・並列リクエストにおける競合状態（TOCTOU・二重実行） | `SELECT` で現在値を読み取り → アプリ側で上限/状態判定 → トランザクション・条件なしで `UPDATE`、ボタン連打や再送で二重実行される更新処理 | 単一の条件付き原子的 SQL（`UPDATE ... WHERE id = ? AND level = ? AND level < 3` ＋ `changes` 検証）、トランザクション内ロック／楽観ロック、冪等キー、フロントの `AbortController` | 完全に冪等な読み取り専用処理、または単一原子的クエリ／DB の `UNIQUE` 制約とトランザクションで競合安全が担保された更新 |
| `L3-06` | エラーレスポンスやログへの機密情報・スタックトレース露出 | HTTP 応答への `error.stack`・生 SQL エラー・内部パス出力、ログへの `Authorization` / Cookie / API キー / 接続文字列の平文出力、公開環境変数（`VITE_*` 等）への秘密鍵設定 | クライアントには固定コード＋汎用メッセージ＋相関 ID のみを返し、サーバーログでも秘密情報・認証ヘッダを必ず除外またはマスクする | ローカル開発専用 CLI の標準エラー出力において秘密情報を含まない診断メッセージを出す場合（ただし HTTP API 応答への `stack` 露出は常に不可） |

---

## 3. ローカル専用 Web ツール（Workbench 等）特有の境界チェック

ローカルホスト（`127.0.0.1` / `localhost`）で動作する開発者向け Web アプリでも、ブラウザ経由の **Cross-Site Request Forgery / DNS Rebinding** を防ぐため次を確認する。

1. **状態変更リクエストの `Origin` 検証**: `POST` / `PUT` / `PATCH` / `DELETE` で `Origin` ヘッダが存在する場合、`new URL(origin).hostname` が厳密に `localhost`・`127.0.0.1`・`[::1]` であることを確認し、外部サイトからのリクエストを `403` で拒否する（`includes` や `endsWith` の部分一致は攻撃者ドメインで突破されるため禁止）。
2. **セキュリティ応答ヘッダ**: `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer` をミドルウェアで一貫付与する。
3. **解答漏洩防止（Server-Side Redaction）**: 未完了の演習セッション（`guided` / `dojo`）の API 応答に `groundTruth` や未解放ヒント・解答パターン ID を含めない（UI で隠すだけでは DevTools の Network タブから漏洩する）。

---

## 4. Coding Agent への原則ベース修正プロンプト例

- **L3-01**: 「`L3-01`（IDOR）を修正してください。リソース取得・更新クエリの WHERE 句へ認証セッション由来の `owner_id` 条件を追加し、他ユーザーからのアクセスが拒否されるテストを追加してください。」
- **L3-03**: 「`L3-03`（パストラバーサル）を修正してください。ルートと対象パスをともに `realpath` / `resolve` で正規化し、`is_relative_to` / `path.relative` による厳密な包含チェックをファイル読込前に強制してください。」
- **L3-05**: 「`L3-05`（TOCTOU 競合状態）を修正してください。SELECT 後の無条件 UPDATE を、期待する現在状態と上限を WHERE 句に含めた条件付き原子的 UPDATE へ置き換え、更新件数 0 件時は競合エラーを返してください。」
