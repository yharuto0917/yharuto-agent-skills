# Level 3 リファレンス: Security 監査基準（信頼境界・Negative Space・サプライチェーン・LLM/IaC 境界）

本マニュアルは、Pattern Atlas（全100パターン）のうち **Level 3（`lens: "security"` / 全32パターン：`L3-01`〜`L3-32`、Core 10件 + Specialized 22件）** に関する詳細判定基準である。セキュリティ欠陥は「誤った1行の記述」だけでなく、「本来あるべき検証の不在（**Negative Space**）」「同時実行・再送時の競合（**TOCTOU / 冪等性欠如**）」「外部依存・LLM・IaC の過剰権限」から生じる。`yharuto-code-review` の `security.md`・`dependencies.md`・`concurrency-data.md` と連携し、未信頼入力から危険シンクまでの到達経路と免除境界（Waiver）を必ず実コードで照合する。

```mermaid
flowchart TD
  L3["Level 3: Security (全32件: Core 10 / Specialized 22)"] --> C3A["3A: 認証認可・RLS・Origin (8件)"]
  L3 --> C3B["3B: Injection・Path・SSRF (7件)"]
  L3 --> C3C["3C: 秘密・情報露出・署名・暗号 (5件)"]
  L3 --> C3D["3D: 競合・冪等性・価格信頼・DoS (5件)"]
  L3 --> C3E["3E: SupplyChain・CI・LLM/RAG・IaC (7件)"]
```

---

## 1. 信頼境界と Negative Space 監査の5原則

1. **未信頼入力の定義**: HTTP パラメータ、リクエスト本文、ヘッダ、`Origin`、Cookie、URL クエリ、`postMessage`、ファイル名・アーカイブ内エントリ名、外部 API/Webhook 応答、DB 内のユーザー投稿値、外部フォーク PR のメタデータ・スクリプト、RAG 取得文書、および **LLM の生成出力そのもの** はすべて未信頼入力として扱う。
2. **認証・機能認可・オブジェクト認可の3段階分離**: 「ログインしているか（認証）」だけでは不十分であり、「その操作ロールを持つか（機能認可：`L3-07`）」「対象レコードやベクトルチャンクの所有者・所属テナントか（オブジェクト/テナント認可：`L3-01`, `L3-08`, `L3-32`）」を独立して確認する。
3. **同種実装との横並び比較（Negative Space）**: 新規 API ルートや `'use server'` 関数（Server Actions）、マイグレーションでは差分行だけを見ず、ハンドラ全体と同種の既存実装を比較して欠落している認可ガード・`ENABLE ROW LEVEL SECURITY`・`Origin` 検証・冪等キー・トランザクション条件を特定する。
4. **Fail-Closed（例外時拒否）の徹底**: 認証・認可・署名検証・ポリシー照会の例外時や未設定時は常に拒否（401/403/503 または起動停止）へ倒し、「可用性のため `catch` で通過させる」フェイルオープン（`L3-09`）を許さない。
5. **プロンプトではなくコードとインフラのハードガードで守る**: LLM への自然言語の禁止指示（「他テナントを見ないこと」「本番 DB を消さないこと」）はセキュリティ境界にならない。パラメータバインド、ツール権限剥奪、IAM 最小権限、IaC の `deletion_protection` / `prevent_destroy` で物理的に遮断する。

---

## 2. クラスタ別判定チェックリストと免除境界条件（Waiver）

### Cluster 3A: 認証認可・RLS・Origin 境界（8件：`L3-01`, `L3-07`〜`L3-13`）

| ID | Tier / Track | 脅威パターン（標準） | 差分で探す危険シグナル | 求める安全な構成 | 指摘しない安全境界条件（Waiver） |
|---|---|---|---|---|---|
| `L3-01` | `Core` | オブジェクト・テナント単位の認可漏れ（IDOR / CWE-639） | `WHERE id = ?`、`findUnique({ where: { id: params.id } })`、`body.userId` / `body.orgId` のみで検索・更新し、認証主体との所有権照合が不在 | 認証セッション由来の `user.id` / `tenantId` を `WHERE id = ? AND owner_id = ?` に組み込むか、取得直後に所有権一致を検証する | 全ユーザー共通の公開マスタ参照、または上流ミドルウェア／DB の RLS で対象リソース所有権が確実に強制済みの経路 |
| `L3-07` | `Core` | API・Server Actions (`"use server"`) 等公開RPCの認証・機能認可欠落（CWE-862 / CWE-306） | 管理画面用ファイル内の export された `'use server'` 関数や新規 API/Mutation 内部にセッション確認・ロール検証（`role === "admin"`）がない | 親 Layout のガードに依存せず、公開 RPC 関数・ハンドラ自身の先頭で未認証拒否と機能ロール検証を自己完結させる | 意図的に未認証公開されるヘルスチェック・公開記事取得 API、またはルーティング層で全配下に認可ミドルウェアが強制適用されている場合 |
| `L3-08` | `Spec` (`backend-db`) | BaaS / PostgreSQL の RLS 未有効化・`security_invoker` 欠落 View・`service_role` 露出（CWE-284） | PostgREST 公開 `public` スキーマでの `ENABLE ROW LEVEL SECURITY` / Policy 漏れ、`WITH (security_invoker = true)` のない `CREATE VIEW`、フロント側への `SERVICE_ROLE_KEY` 混入 | 公開スキーマ表で RLS と最小権限 Policy を有効化し、View に `security_invoker = true` を指定し、`service_role` 鍵はサーバー専用環境のみに隔離する | PostgREST 等の公開 API から到達不能な内部専用スキーマであり、バックエンドサーバーが閉域接続のみでアクセス制御している場合 |
| `L3-09` | `Core` | 例外・外部障害時のフェイルオープン認証・デフォルト許可（CWE-636 / OWASP A10:2025） | 認証・権限照会の `catch` 節で `return true` / `return next()` を返す、未知のロール・アクションを `switch` の `default` で許可する | 初期値と例外時は常に拒否（Fail-Closed / Default-Deny）とし、上流障害時は明示的に 401/403/503 で遮断する | 認可や課金制限に一切関わらない純粋な装飾用テレメトリ・UI ヒント取得の劣化フォールバック |
| `L3-10` | `Spec` (`backend-db`) | 未フィルタ入力の直接保存による権限属性改ざん（Mass Assignment / CWE-915） | `update({ data: body })`、`Object.assign(entity, payload)`、`{ ...req.body }` で未検証 JSON をそのまま ORM/DB 更新へ渡す | Zod 等のホワイトリストスキーマで一般ユーザーが編集可能な属性だけを明示抽出・マッピングしてから保存する | 上流バリデータで許可フィールドのみの厳密型（余剰キー除去済み）へ変換された DTO を渡している場合 |
| `L3-11` | `Spec` (`backend-db`) | 状態変更APIの CSRF 防御・`Origin` 検証欠落と部分一致バイパス（CWE-352 / CWE-346） | Cookie 認証やローカル Web API の状態変更で `Origin` / CSRF 検証がない、または `origin.includes("localhost")` / `endsWith(...)` の部分一致を使う | `new URL(origin)` で構文解析した `origin`（ローカル時は `hostname`）を固定許可セットと厳密一致照合し、CSRF トークン/`SameSite` を併用する | Cookie や暗黙認証を一切使わず、カスタム `Authorization: Bearer` ヘッダのみを必須とし CORS も厳格制限された API |
| `L3-12` | `Spec` (`frontend`) | `window.postMessage` の `origin` 厳密検証欠落と `targetOrigin: "*"` 機密送信（CWE-346） | `addEventListener("message", ...)` で `event.origin === EXPECTED` と `event.source` を確認しない、トークン送信の `postMessage` 第2引数が `"*"` | 受信先頭で許可オリジンとの厳密一致・`event.source`・データ型を検証し、送信時の `targetOrigin` に具体的な相手オリジンを明示する | 機密を一切含まない公開ステータス通知の送信、または受信側で厳密な `event.origin` 固定セット照合を実施している場合 |
| `L3-13` | `Spec` (`backend-db`) | JWT・セッション検証不備（署名未検証 `decode`・`alg` 混同・失効漏れ / CWE-347・RFC 8725） | `jwt.decode` や `verify_signature: False` を認証に使用、`algorithms` 未固定（`none` / 公開鍵 HMAC 混同）、権限剥奪・PW変更時の世代失効なし | `jwt.verify` 等で鍵・固定 `algorithms`・`iss`/`aud`/`exp` を強制検証し、権限変更時はセッション削除または `token_version` 照合で即時失効させる | 既に上流ゲートウェイや直前の `verify` で署名検証が完了した同一リクエスト内でクレーム表示のみを行う処理（ただし二重パース自体を避けるのが望ましい） |

---

### Cluster 3B: インジェクション・パス・SSRF・デシリアライズ（7件：`L3-02`〜`L3-04`, `L3-14`〜`L3-17`）

| ID | Tier / Track | 脅威パターン（標準） | 差分で探す危険シグナル | 求める安全な構成 | 指摘しない安全境界条件（Waiver） |
|---|---|---|---|---|---|
| `L3-02` | `Spec` (`backend-db`) | 外部URLリクエストにおける SSRF（CWE-918） | 外部入力 URL の直接 `fetch` / `requests.get`、`startsWith("http")` のみの検証、`redirect: "follow"` による内部 IP への転送追従 | スキーム限定・ホスト許可リスト・DNS 解決後のプライベート/ループバック/メタデータ IP（`169.254.169.254` 等）遮断＋リダイレクト再検証または抑止 | ハードコードされた固定ベース URL に対して、英数字等に厳密検証されたパス識別子のみを結合している場合 |
| `L3-03` | `Core` | ファイル操作におけるパストラバーサル（CWE-22） | `path.join(base, input)`、`base / rel`、`resolve` 前の文字列 `startswith(str(base))`（`..` 残存・兄弟ディレクトリ誤認・シンボリックリンク脱出） | ベースと対象双方を `fs.realpath` / `Path.resolve(strict=True)` で正規化し、`is_relative_to` または `path.relative` で配下一致を強制する | 外部入力をパス結合に使わず、サーバー生成 UUID や固定辞書キーから実ファイルパスを引く構成 |
| `L3-04` | `Core` | SQL / クエリインジェクション（文字列結合・動的 `ORDER BY` / CWE-89） | テンプレートリテラルや f-string による SQL 値の直接結合、未検証の `ORDER BY ${sortBy}` や動的カラム/テーブル名の埋め込み | 値はすべてプレースホルダ（`?` / `$1`）へバインドし、プレースホルダ不可の動的列名・並び順はサーバー定義の固定許可マップから解決する | 外部入力が一切混入しない定数 SQL リテラル、または上流の enum バリデータで固定列挙値に制限済みの識別子 |
| `L3-14` | `Core` | OSコマンド・引数インジェクション（`shell=True`・先頭 `-` 注入 / CWE-78・CWE-88） | `subprocess(..., shell=True)`、`os.system`、`exec(\`...\`)`、および `git`/`tar` 等の引数配列へ先頭 `-` 未検証の外部文字列を渡す実装 | `shell=False` / `execFile` の引数配列渡しを徹底し、外部引数は先頭 `-` を拒否する厳格な許可文字正規表現と正しい `--` 区切りで保護する | 外部入力を一切含まない固定コマンド配列の実行 |
| `L3-15` | `Core` | DOM XSS と危険スキーム注入（`dangerouslySetInnerHTML` / `javascript:` / CWE-79） | 未浄化データの `dangerouslySetInnerHTML` / `innerHTML` 挿入、外部入力 URL をスキーム未検証で `<a href>` / `<iframe src>` へ渡す実装 | フレームワーク標準の自動エスケープ描画（HTML 必須時は DOMPurify 等で厳格浄化）を使い、外部 URL は `http:` / `https:` のみ許可する | ビルド時に確定する静的アセット定数、または厳格なサニタイザと `http:`/`https:` スキーム検証を通過済みの値 |
| `L3-16` | `Spec` (`backend-db`) | 安全でないデシリアライズと `__proto__` 再帰マージによる Prototype Pollution（CWE-502 / CWE-1321） | 未信頼データへの `pickle.loads`・`yaml.load(..., Loader=yaml.Loader)`、`__proto__`/`constructor`/`prototype` を拒否しない再帰 `deepMerge` | JSON＋スキーマ検証または `yaml.safe_load` を使用し、動的オブジェクト統合では `Object.keys`＋危険キー拒否または `Map` を使用する | 完全に信頼されたローカル同梱の固定設定ファイルに対する `yaml.safe_load`、またはフラットな既知キーのみの構造体変換 |
| `L3-17` | `Spec` (`backend-db`) | 未検証 URL への Open Redirect と危険なアップロード・Zip Slip（CWE-601 / CWE-434） | `returnTo.startsWith("/")` だけで `//evil.com` を通す `redirect()`、`zip.extractall` / `tar.extractall` の無検証展開、拡張子/サイズ未検証保存 | リダイレクトは単一 `/` 開始（`//`・`/\` 拒否）かつ同一オリジン一致を検証し、アーカイブ展開は全エントリの `resolve()` 配下確認・リンク拒否・サイズ上限を課す | 固定パス定数へのリダイレクト、および Python 3.12+ `tar.extractall(filter="data")` 相当＋展開サイズ制限＋配下検証が揃っている場合 |

---

### Cluster 3C: 秘密管理・情報露出・署名・暗号（5件：`L3-06`, `L3-18`〜`L3-21`）

| ID | Tier / Track | 脅威パターン（標準） | 差分で探す危険シグナル | 求める安全な構成 | 指摘しない安全境界条件（Waiver） |
|---|---|---|---|---|---|
| `L3-06` | `Core` | HTTPエラー応答へのスタックトレース露出とログへの認証情報平文出力（CWE-209 / CWE-532） | HTTP 応答 JSON への `err.stack`・生 DB 例外文の返却、ログへの `Authorization`・Cookie・API キー平文出力 | クライアントへは固定エラーコード・汎用メッセージ・`requestId` のみを返し、ログからは認証ヘッダと秘密値を除外・マスクする | ローカル開発専用 CLI の標準エラー出力における秘密情報を含まない診断表示（HTTP API 応答への `stack` 露出は常に不可） |
| `L3-18` | `Core` | ソース・テスト・AIエージェント設定（`.claude/settings*.json`等）へのシークレット混入（CWE-798） | コードやテスト内の実トークン・`process.env.KEY ?? "sk-..."` フォールバック、`.claude/settings.local.json` や `.mcp.json` への平文キー記録 | 秘密値は環境変数/Secret Manager のみから注入し未設定時は起動失敗させ、`*.local.json` 等は `.gitignore` と `.dockerignore` で確実に除外する（漏洩鍵は即ローテーション） | 明確にダミー形式（`test-dummy-key-not-real` 等）であり実サービス権限を一切持たない単体テスト専用の模擬文字列 |
| `L3-19` | `Spec` (`frontend`) | 公開環境変数（`NEXT_PUBLIC_*` / `VITE_*`）や API 応答への秘密・非公開属性漏洩（CWE-200） | `NEXT_PUBLIC_*` / `VITE_*` へのサーバー秘密鍵設定、API/SSR 応答での `SELECT *` 行丸ごと返却や未完了演習の `groundTruth` 露出 | サーバー秘密鍵は非公開環境変数＋`server-only` に隔離し、API/SSR 出力は公開許可 DTO / Redaction 関数で明示射影する | 公開設計された Publishable Key（決済フロント公開鍵等、RLS/ドメイン制約前提のもの）および公開プロフィール用の明示 DTO |
| `L3-20` | `Spec` (`backend-db`) | Webhook署名検証欠落・非定数時間比較（`===`）とリプレイ防止欠如（CWE-345 / CWE-208 / CWE-294） | Webhook の署名未検証、`JSON.stringify(req.json())` での誤計算、`sig === expected` 比較、タイムスタンプ許容窓とイベント ID 重複排除の欠落 | 生ボディ文字列＋タイムスタンプで HMAC を算出し、長さ確認付き `timingSafeEqual` / `hmac.compare_digest` と処理済みイベント ID 記録を強制する | 公式 SDK の検証ヘルパー（`stripe.webhooks.constructEvent` 等、内部で定数時間比較とタイムスタンプ検証を実施）を正しく使用しイベント ID 冪等処理がある場合 |
| `L3-21` | `Spec` (`backend-db`) | トークン・鍵生成への非暗号論的乱数（`Math.random()`）と脆弱ハッシュ使用（CWE-338 / CWE-327） | OTP・招待/リセットトークン・セッション ID への `Math.random()` / `random.*` 使用、パスワードや署名への MD5 / SHA-1 / ソルトなし高速ハッシュ使用 | トークン生成には CSPRNG（`crypto.randomBytes` / `randomInt` / Python `secrets`）を使い、パスワード保存には Argon2id / scrypt / bcrypt を使用する | セキュリティ境界に一切関係しない UI アニメーション乱数や非暗号用途のキャッシュバスター・テスト用シード固定乱数 |

---

### Cluster 3D: 競合状態・冪等性・ビジネスロジック・DoS 耐性（5件：`L3-05`, `L3-22`〜`L3-25`）

| ID | Tier / Track | 脅威パターン（標準） | 差分で探す危険シグナル | 求める安全な構成 | 指摘しない安全境界条件（Waiver） |
|---|---|---|---|---|---|
| `L3-05` | `Core` | トランザクション外 Read-Modify-Write 競合（TOCTOU / CWE-362・CWE-367） | `SELECT` で残高・利用数を読み取り → アプリ側 `if` で上限判定・加減算 → 条件なし `UPDATE` で書き戻す2段階処理 | 条件判定と加減算を単一の原子的 SQL（`UPDATE ... WHERE id = ? AND used < max_uses`＋更新件数確認）またはトランザクション内 `FOR UPDATE` / 楽観ロックで行う | 読み取り専用処理、または単一原子的 UPDATE と `changes` 判定・DB 制約で競合安全性が担保されている更新 |
| `L3-22` | `Spec` (`backend-db`) | 冪等キー欠如による Webhook 再送・ボタン連打での二重決済/二重付与（CWE-841） | 決済実行・残高加算・Webhook 反映 API に `Idempotency-Key` や `UNIQUE(event_id)` / 状態遷移条件がなく、再送回数分だけ加算・課金される | 一意な冪等キーまたはイベント ID を DB の `UNIQUE` 制約で同一トランザクション記録し、外部決済 SDK へも `idempotencyKey` を伝播させる | `SET flag = true WHERE id = ?` のように何度再実行しても結果と副作用が完全に同一となる自然な冪等操作 |
| `L3-23` | `Spec` (`backend-db`) | クライアント送信価格・割引の無検証信頼と負数数量（`-1`）による残高反転（CWE-602 / CWE-840） | リクエスト本文の `unitPrice`・`discount` をそのまま金額計算に使用、`quantity` / `amount` に `<= 0`（負数 `-1`）・小数・`NaN` を許容する実装 | 単価・割引条件は必ずサーバー側マスタから取得して再計算し、数量・金額には正の有限整数制約（`1 <= qty <= MAX`）と保有上限照合を強制する | 管理者が商品マスタ自体の単価を登録・変更する認可済み管理 API（それでも非負整数・上限バリデーションは必須） |
| `L3-24` | `Spec` (`backend-db`) | 壊滅的バックトラッキング正規表現（ReDoS）とサイズ上限なきペイロード展開（CWE-1333 / CWE-400） | `(...+)+` 等の入れ子量指定子を持つ正規表現への長さ無制限文字列の投入、最大バイト数制限のないボディ読込・圧縮解凍（Zip Bomb） | 正規表現の前に厳格な文字数上限を課して線形時間の表現または標準パーサへ置き換え、ペイロード読込・展開にも最大バイト数制限を設ける | 固定長の短い内部生成文字列のみに対する単純正規表現、または RE2 等の線形時間保証エンジン＋入力サイズ上限がある場合 |
| `L3-25` | `Spec` (`backend-db`) | 外部通信のタイムアウト・リトライ上限・レート制限欠落によるカスケード枯渇（CWE-400 / CWE-770） | `timeout` 未指定の `requests.*` / `fetch`、上限回数やバックオフのない `while True` リトライ、OTP・認証・推論公開 API のレート制限欠落 | すべての外部 I/O に明示的タイムアウトと最大試行回数＋指数バックオフを設定し、認証・高コスト API には主体/IP 単位のレート制限を適用する | 上流 API Gateway / Cloudflare WAF / 共通 HTTP クライアントラッパー側でタイムアウト・リトライ上限・レート制限が確実に強制されている場合 |

---

### Cluster 3E: サプライチェーン・CI/CD・LLM/RAG 境界・IaC ハードガード（7件：`L3-26`〜`L3-32`）

| ID | Tier / Track | 脅威パターン（標準） | 差分で探す危険シグナル | 求める安全な構成 | 指摘しない安全境界条件（Waiver） |
|---|---|---|---|---|---|
| `L3-26` | `Spec` (`supply-chain`) | AIのパッケージ幻覚（Slopsquatting）と保守停止・タイポスクワット依存の無検証導入（OWASP A03:2025 / LLM03） | AI が合成した実在不明なパッケージ名（複数単語の非公式ヘルパー名等）、有名ライブラリの綴り違い、数行で書ける処理への放置依存追加 | 公式レジストリでの実在・公式リポジトリ一致・保守状況を人間が裏取りし、標準 API で書ける処理には不要な外部依存を追加しない | 公式組織スコープ・活発な保守履歴・ロックファイルの正規ハッシュが確認済みの依存追加 |
| `L3-27` | `Spec` (`supply-chain`) | マニフェストとロックファイルの非同期更新・非公式レジストリ・`devDependencies` 不整合（CWE-829 / CWE-353） | マニフェスト変更時のロックファイル未更新、複数ロックファイル混在、非公式 HTTP URL や `file:`/`link:` パス残存、本番実行依存の `devDependencies` 配置 | 単一パッケージマネージャでロックファイルと `integrity` を同期更新し、公式 HTTPS レジストリと本番/開発依存の正確な区分を維持する | モノレポの workspace 内部参照プロトコル（`workspace:*`）など、プロジェクト標準として統一管理されている構成 |
| `L3-28` | `Spec` (`supply-chain`) | `postinstall`・ビルドスクリプト・GitHub Actions (`pull_request_target`) での未信頼コード実行（CWE-94） | `pull_request_target` での PR `head.sha` チェックアウト＋ビルド実行、`run:` 内への `${{ github.event.* }}` 直展開、`postinstall`/`Makefile` への外部通信追加 | フォーク PR 検証は最小権限の `pull_request` で実行し、未信頼コンテキストは `env:` 変数経由で参照し、不審な `postinstall` 追加を遮断する | PR コードを一切チェックアウトせずベースブランチの固定スクリプトのみでラベル操作を行い、入力もすべて `env:` 隔離されたワークフロー |
| `L3-29` | `Spec` (`supply-chain`) | 間接プロンプトインジェクション（外部文書・PR本文・RAGデータのシステム命令侵食 / OWASP LLM01:2025） | 未信頼の外部テキスト（PR本文・メール・Web・RAGチャンク）を `system` プロンプトへ直接連結し、同時に外部送信や更新ツールを無承認付与する構成 | 命令と未信頼データを明確に分離（タグ隔離＋構造化出力限定）し、未信頼データ処理パスから外部送信・破壊的副作用ツールをコード側で切り離す | 副作用ツールも機密コンテキストも一切持たない完全隔離された公開テキスト要約処理 |
| `L3-30` | `Spec` (`supply-chain`) | LLM出力の未検証下流実行（Improper Output Handling / OWASP LLM05:2025） | モデルが生成した生 SQL・シェル文・コード・HTML を検証なしに `execute()`・`subprocess`・`eval()`・`dangerouslySetInnerHTML` へ直結する実装 | LLM 出力は未信頼入力として扱い、厳格な JSON Schema（列挙値・パラメータ）のみを受け取ってコード側でプリペアドステートメント・サニタイズを実行する | 隔離された一時サンドボックス環境内で、明示的にユーザー自身の承認後に実行される開発支援コード実行基盤 |
| `L3-31` | `Spec` (`supply-chain`) | AIエージェント・IaC経路の最小権限違反と破壊的操作のハードガード・`deletion_protection` 欠落（OWASP LLM06:2025 / CWE-250） | 本番 DB/ストレージ IaC の `deletion_protection = false`・`prevent_destroy` 欠落・バックアップの同一寿命結合、エージェント/CI への `roles/owner` や `*` 削除権限付与 | 本番ステートフル資産に `deletion_protection = true`＋`prevent_destroy = true`＋独立寿命バックアップを設定し、自動化ロールから破壊的削除権限を剥奪する | 使い捨ての検証用エフェメラル環境（PR プレビュー用一時 DB 等）であることがリソース命名・環境変数で明確に分離されている場合 |
| `L3-32` | `Spec` (`supply-chain`) | RAG/ベクトル検索のテナント権限フィルタ欠落とLLM呼び出しの予算・ループ上限欠如（OWASP LLM08 & LLM10:2025） | 共有ベクトルインデックスへの `query` / `similaritySearch` で認証主体の `tenantId` フィルタがない、`maxSteps`・`maxOutputTokens`・タイムアウトなしの Agent ループ | ベクトル検索に認証セッション由来の `tenantId`/ACL メタデータフィルタを必須強制し、推論・Agent ループにステップ数・トークン・時間・予算上限を設定する | 全テナント共通の公開ドキュメント（公式ヘルプ記事のみ）専用インデックスであり、かつ推論呼び出しにトークン・反復・レート上限が設定済みの場合 |

---

## 3. ローカル専用 Web ツール（Workbench 等）特有の境界チェック

ローカルホスト（`127.0.0.1` / `localhost`）で動作する開発者向け Web アプリでも、ブラウザ経由の **Cross-Site Request Forgery (`L3-11`) / DNS Rebinding / ネットワーク解答漏洩 (`L3-19`)** を防ぐため次を必ず確認する。

1. **状態変更リクエストの厳密 `Origin` 検証（`L3-11`）**: `POST` / `PUT` / `PATCH` / `DELETE` で `Origin` ヘッダが存在する場合、`new URL(origin).hostname` が厳密に `localhost`・`127.0.0.1`・`[::1]` であることを確認し、外部サイトからのリクエストを `403` で拒否する（`includes` や `endsWith` の部分一致は攻撃者ドメインで突破されるため禁止）。
2. **ローカル CLI の送信先 SSRF 防御（`L3-02`）**: `--workbench-url` や `--push` は `http://localhost`・`http://127.0.0.1`・`http://[::1]` のみを許可し、リダイレクト自動追従を無効化して外部ホストやメタデータ IP への踏み台化を遮断する。
3. **セキュリティ応答ヘッダ**: `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer` をミドルウェアで一貫付与する。
4. **解答漏洩防止（Server-Side Redaction / `L3-19`）**: 未完了の演習セッション（`guided` / `dojo`）の API 応答に `groundTruth` や未解放ヒント・正解パターン ID を絶対に含めない（UI で非表示にするだけでは DevTools の Network タブから漏洩する）。

---

## 4. Coding Agent への原則ベース修正プロンプト例

- **`L3-01` (IDOR)**: 「`L3-01`（IDOR）を修正してください。リソース取得・更新クエリの WHERE 句へ認証セッション由来の `owner_id` / `tenant_id` 条件を追加し、別ユーザーからのアクセスが 404/403 で拒否されるテストを追加してください。」
- **`L3-07` (Server Actions 認可欠落)**: 「`L3-07`（Server Actions / 公開RPCの認可欠落）を修正してください。export された `'use server'` 関数の先頭でサーバーセッションと必要なロール権限を検証し、未認証・権限不足の直接 POST を拒否するテストを追加してください。」
- **`L3-08` (RLS / `security_invoker`)**: 「`L3-08`（PostgreSQL RLS / View 権限）を修正してください。`public` スキーマの新規テーブルで `ENABLE ROW LEVEL SECURITY` と所有者ポリシーを有効化し、`VIEW` に `WITH (security_invoker = true)` を指定してください。」
- **`L3-18` (エージェント設定シークレット混入)**: 「`L3-18`（シークレット混入）を修正してください。コードおよび `.claude/settings*.json` から平文キーを削除して `.gitignore` / `.dockerignore` に追加し、環境変数未設定時はフォールバックせず起動エラーにしてください（露出済みキーはローテーション必須）。」
- **`L3-23` (価格信頼・負数数量)**: 「`L3-23`（クライアント価格信頼と負数数量）を修正してください。単価はサーバー側マスタから取得し、`quantity` と適用ポイントに正の整数制約と上限チェックを強制してください。」
- **`L3-31` (IaC 削除保護・最小権限)**: 「`L3-31`（IaC 削除保護欠落・過剰権限）を修正してください。本番 DB リソースに `deletion_protection = true` と `lifecycle { prevent_destroy = true }` および独立バックアップを設定し、自動実行ロールから破壊的削除権限を剥奪してください。」
