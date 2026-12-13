# ai-audit-coach

AI が生成したコードに潜む AI Slop・設計破綻・セキュリティ脆弱性・嘘のテストを人間が自力で見抜くための、**「インプット先行 × 段階的足場外し」**ハイブリッド実践トレーニングスキルです。

全 **100 種類**のアンチパターン図鑑（`atlas/patterns.json`：4レンズ × 15サブクラスタ、必修 `Core` 40件 ＋ スタック別 `Specialized` 60件）、`workedExample` と完全分離された全 **100 問**の初見 Sabotage 演習バンク（`atlas/challenges.json`）、標準ライブラリのみで動作する Python 監査コーチ CLI（`scripts/coach.py`）、およびローカル D1 SQLite 付きの Void TS 学習ワークベンチ（`workbench/`）を組み合わせ、実装前のスタック連動 JIT マイクロ講義（Worked Example 付き）から、実タスク差分の自動トリアージ・段階ヒント付き監査・予測ロック型 Sabotage Dojo・見落とし履歴からの `REVIEW.md` / Linter ルール還元までを一気通貫で運用します。

## 機械的保証の範囲とセキュリティ境界

本スキルは「未習得の概念をヒントなしで探索させない」教育鉄則と、ローカル学習環境としての安全性を CLI とワークベンチ API の双方で機械的に強制します。

| 領域 | 機械的保証・セキュリティ境界 | 実装箇所 |
| :--- | :--- | :--- |
| 鉄則モードゲート | 未学習（`learnCompleted == 0`）または `guidedClears < 2` のパターンに対する Dojo / Sabotage 生成・取込を拒否（CLI は終了コード `2`、API は HTTP `422`）。`bundle` も未定着パターンが混ざれば安全側（`learn` / `guided`）へ自動降格 | `scripts/mode_gate.py`, `workbench/db/domain.ts`, `workbench/routes/api/dojo/generate.ts`, `workbench/routes/api/sessions/index.ts` |
| ロック前の解答秘匿 ＆ 初見問題分離 | 未完了の `dojo` / `guided` セッションではサーバー側で `groundTruth`・`fixPreview`・未解放 `guidedHints` を秘匿し、active `dojo` では `primaryPatternIds` と `files[].highlightRange` を除去、セッション ID も不透明化（`sess-dojo-<timestamp>-<hex>`）。さらに Sabotage 課題は `atlas/challenges.json` の独立シナリオを使用し `Learn` 例題の流用ネタバレを根絶 | `atlas/challenges.json`, `workbench/db/domain.ts`, `scripts/coach.py` |
| 二重提出・競合防止 | 完了済み `guided` / `dojo` セッションの再提出を HTTP `409` で拒否し、状態遷移には条件付き原子 `UPDATE ... WHERE status = 'active' RETURNING id` を用いて `guidedClears` 二重計上や TOCTOU を防止 | `workbench/db/repository.ts`, `workbench/routes/api/sessions/[id]/hint.ts` |
| ローカル限定通信・SSRF 防止 | ミドルウェアが変更系リクエストの `Origin` を `localhost` / `127.0.0.1` / `::1` に限定（違反時は HTTP `403`）。CLI の `--workbench-url` / `--push` / `start --host` もループバック限定かつリダイレクト遮断で SSRF を防止し、全サブプロセスは `shell=False` で安全実行 | `workbench/middleware/01.security.ts`, `scripts/coach.py`, `scripts/launcher.py` |
| XSS 回避・情報露出防止 | Mermaid フロー図は `dangerouslySetInnerHTML` / `innerHTML` を一切使わない純 React `<svg>` レンダラーで描画し、API エラー応答はスタックトレースを除いたサニタイズ済み JSON のみ返却 | `workbench/pages/_components/MermaidDiagram.tsx`, `workbench/middleware/01.security.ts` |

なお、学習者が記述する自然言語の修正指示の質や、実コードへの最終反映判断は学習者自身の主体的な確認に委ねられます。

## インストール方法

`npx skills` または GitHub CLI（`gh skill`）で導入できます。

```bash
# npx skills を使用する場合
npx skills add yharuto0917/yharuto-agent-skills --skill ai-audit-coach

# GitHub CLI (gh skill) を使用する場合
gh skill install yharuto0917/yharuto-agent-skills ai-audit-coach
```

## ディレクトリ構成

```text
ai-audit-coach/
├── README.md                            # 本ドキュメント
├── SKILL.md                             # スキル本体（鉄則・5ステップ学習サイクル・JIT読込ガイド）
├── start.sh                             # 1コマンド起動ラッパー（Node自動検出・初回自動セットアップ付き）
├── assets/
│   ├── workbench-learn.png              # 画面イメージ: Learn モード 2 ペインワークベンチ
│   ├── workbench-guided.png             # 画面イメージ: Guided モード（1分ルールタイマー・3段階ヒント）
│   ├── workbench-dojo.png               # 画面イメージ: Dojo モード（予測先行ロック画面）
│   ├── pattern-atlas.png                # 画面イメージ: アンチパターン図鑑 (/atlas)
│   └── mastery-dashboard.png            # 画面イメージ: 習熟度・ルール還元ダッシュボード (/mastery)
├── atlas/
│   ├── patterns.json                    # 4レンズ × 全100パターン図鑑（Core 40 + Specialized 60・二重根拠・Worked Example）
│   ├── challenges.json                  # workedExample と分離された全100問の初見 Sabotage Dojo 演習バンク
│   └── references/
│       ├── level1-ai-slop.md            # Level 1 (20件): AI Slop 判定基準と免除境界・関数型変換禁止5例外
│       ├── level2-architecture.md       # Level 2 (28件): 層分離・React/SSR・DBマイグレーション・非同期ランタイム
│       ├── level3-security.md           # Level 3 (32件): 認可/RLS・注入・秘密漏洩・競合/価格信頼・SupplyChain/LLM/IaC
│       └── level4-testing.md            # Level 4 (20件): 境界値・Reward Hacking・契約ドリフト・フレーク・移植同値
├── schemas/
│   └── contract.json                    # PatternCard / SabotageChallenge / SessionBundle / MasteryRecord の JSON Schema
├── samples/
│   └── sessions.json                    # 初期シード用ドッグフーディング教材（Learn 2 / Guided 2 / Dojo 2）
├── scripts/
│   ├── __init__.py                      # Python CLI パッケージ初期化
│   ├── coach.py                         # 統合 CLI（start / sync-global / validate-atlas / brief / bundle / sabotage / export-rules）
│   ├── launcher.py                      # Node自動検出・グローバル同期・初回セットアップ・既起動検知・安全終了ランチャー
│   ├── diff_triage.py                   # unified diff 解析・critical/boilerplate 分類・Mermaid データフロー生成
│   ├── smell_detector.py                # 3層精度分離に基づく高精度 auto スメル検出（実コメント限定免除境界対応）
│   ├── mode_gate.py                     # 鉄則モードゲート・間隔反復（1→3→7→14→30日）状態遷移
│   └── rule_exporter.py                 # 見落とし・ヒント統計とカード別 linterRules からの REVIEW.md / oxlint / eslint / ruff 生成
├── tests/
│   ├── test_atlas_and_contract.py       # 100パターン図鑑・100課題・サンプル契約検証・brief・ルール還元テスト
│   ├── test_diff_triage_and_smells.py   # 差分トリアージ・3層精度スメル検出・免除条件テスト
│   ├── test_launcher.py                 # Node自動検出・起動プラン・ローカル限定検証・start.sh テスト
│   └── test_mode_gate_and_sabotage.py   # 鉄則ゲート・SSRF遮断・Sabotage全100件・ネタバレ防止テスト
└── workbench/
    ├── package.json                     # Void TS (void@1.14.0) + React + Vitest スクリプト定義
    ├── void.config.ts                   # Void TS 設定
    ├── vite.config.ts                   # Vite + @void/react プラグイン設定
    ├── tsconfig.json                    # strict TypeScript 設定
    ├── shared/
    │   └── types.ts                     # Zod スキーマと共有型（SSoT）
    ├── db/                              # D1 SQLite スキーマ・Upsert同期・純粋ドメイン・シード・リポジトリ
    ├── middleware/
    │   └── 01.security.ts               # セキュリティヘッダー・Origin 検証・サニタイズ済みエラー捕捉
    ├── routes/
    │   └── api/                         # health / patterns / mastery / sessions / hint / submit / dojo / rules API
    ├── pages/                           # 2ペイン学習ワークベンチ (/)・100件図鑑 (/atlas)・習熟度/還元 (/mastery)
    ├── public/
    │   └── favicon.svg                  # ファビコン
    └── tests/
        └── api-and-gate.test.ts         # 秘匿・鉄則ゲート・二重提出・間隔反復・100件契約の Vitest スイート
```

## 学習フロー・3モード鉄則・4レンズ × 100パターン

### 実践学習フロー

```mermaid
flowchart LR
  S1["1. 実装前 スタック連動JIT講義 (coach.py brief)"] --> S2["2. 機能実装と差分投入 (coach.py bundle)"]
  S2 --> L["3. Learn: 解説・思考トレース確認"]
  L --> G["4. Guided: 1分ルール + 3段階ヒント (2回クリア)"]
  G --> D["5. Dojo: 初見100問バンク & 無ヒント予測ロック (coach.py sabotage)"]
  D -- "見落とし時は1日へリセット" --> D
  D --> R["6. ルール還元: REVIEW.md / oxlint / eslint / ruff (coach.py export-rules)"]
```

### 3モードと段階解放の鉄則

| モード | 解放条件 | 学習内容と足場外し |
| :--- | :--- | :--- |
| `Learn`（導入） | 未学習（`learnCompleted == 0`） | パターン図鑑カード・Bad/Good 対比・Worked Example・行注釈（`open → signal → diagnosis → fix`）と修正プロンプト例を確認し、判断軸を獲得します。 |
| `Guided`（練習） | `learnCompleted >= 1` かつ `guidedClears < 2` | 同一クラスタ／レンズの候補パターンと強調範囲を手がかりに実差分を監査します。**1分ルール**（まず1分間自力で考え、詰まったら Tier 1 → 2 → 3 の順にヒントを解放）で段階的に足場を外します。 |
| `Dojo`（実戦定着） | **`guidedClears >= 2` 必須** | 候補もヒントも事前非公開の状態で、初見 Sabotage バンク（`atlas/challenges.json`）や実差分から問題ファイル・行番号・原則・修正指示を予測ロックして提出します。正解で復習間隔が `1 → 3 → 7 → 14 → 30` 日へ伸長し、見落とし時は `1` 日へリセットされます。 |

### 4レンズ × 100パターン概要（Core 40件 ＋ Specialized 60件）

全 100 パターンは **1カード＝1判断軸** で正規化され、実証研究・国際標準（CWE/OWASP/RFC/公式仕様）と実運用知見（`yharuto-code-review` / 一次検証済みインシデント）の **二重根拠（Dual-Anchor）** を備えています。詳細は各リファレンス（[level1-ai-slop.md](./atlas/references/level1-ai-slop.md)・[level2-architecture.md](./atlas/references/level2-architecture.md)・[level3-security.md](./atlas/references/level3-security.md)・[level4-testing.md](./atlas/references/level4-testing.md)）と [patterns.json](./atlas/patterns.json) に収録しています。

| レベル・レンズ | ID 範囲（件数 / Core:Spec） | サブクラスタと代表的な監査観点 |
| :--- | :--- | :--- |
| Level 1: `slop`（AI Slop・局所保守構造） | `L1-01`〜`L1-20`（20件 / Core 15 : Spec 5） | **`1A` 例外・型・指示ドリフト**: 空 `catch`、`as any`、モック都合の過剰判定、文字列化コード/eval、陳腐化 `CLAUDE.md`/Version Skew、デッドフォールバック<br>**`1B` 重複・過剰抽象**: Whatコメント、標準API再発明、既存純粋関数の二重実装、横流しラッパー、片側修正漏れ、推測的汎用化<br>**`1C` 制御・計算量・イディオム**: 4段ネスト、`.filter(Boolean)`、`.forEach(async)`、`reduce` スプレッド `O(N^2)`、副作用隠蔽命名、イテレータ枯渇、ミュータブル既定引数 |
| Level 2: `architecture`（設計・責務境界・ランタイム） | `L2-01`〜`L2-28`（28件 / Core 11 : Spec 17） | **`2A` 層分離・依存・例外**: ハンドラSQL漏出、循環依存、外部構造のドメイン浸食、`Error.cause` 断絶、補償非対称性<br>**`2B` React・SSR・実DOM**: 派生State二重管理、Rules of Hooks、Effect依存漏れ/クリーンアップ欠落、Hydration不一致、RSC境界、CSS切り抜き<br>**`2C` DB・Migration・精度**: N+1、無制限全件取得、インデックス無効化、破壊的マイグレーション、TX内外部HTTP、金額float誤差、naive日時<br>**`2D` 非同期・Runtime・Build**: Stale応答、複数タブStorage競合、SSRシングルトン混線、async内同期I/O、キャンセル断絶、ロック跨ぎawait、ビルドハッシュ漏れ |
| Level 3: `security`（セキュリティ・信頼境界・LLM/IaC） | `L3-01`〜`L3-32`（32件 / Core 10 : Spec 22） | **`3A` 認証認可・RLS・Origin**: IDOR、Server Actions認可欠落、PostgreSQL/Supabase RLS & `security_invoker` 漏れ、フェイルオープン、Mass Assignment、CSRF、`postMessage`、JWT検証不備<br>**`3B` Injection・Path・SSRF**: SSRF、パストラバーサル、SQLi、OSコマンド注入、DOM XSS、Prototype Pollution、Open Redirect/Zip Slip<br>**`3C` 秘密・設定漏洩・暗号**: スタックトレース露出、ソース/`.claude/settings*.json` シークレット混入、`NEXT_PUBLIC_*` 露出、Webhook署名、脆弱乱数<br>**`3D` 競合・価格信頼・DoS**: TOCTOU、冪等キー欠如、クライアント送信価格/負数数量信頼、ReDoS、タイムアウト欠落<br>**`3E` SupplyChain・LLM・IaC**: Slopsquatting、ロックファイル不整合、`postinstall`/Actions実行、間接プロンプト注入、LLM出力直結、IaC `deletion_protection`/最小権限違反、RAGテナント分離 |
| Level 4: `testing`（テスト品質・仕様ドリフト防止） | `L4-01`〜`L4-20`（20件 / Core 4 : Spec 16） | **`4A` 改ざん・モック・境界値**: Falsy `\|\|` 境界値消失、トートロジーモック、Reward Hacking（テスト削除・`.skip`・戻り値捏造）、Happy Path偏重、`toHaveBeenCalled` のみ、素の `toThrow()`<br>**`4B` 実環境・オラクル乖離**: 強制型キャスト（`as unknown as`）契約ドリフト、JSDOM過信、インメモリDB制約素通り、認可バイパス直呼び、実装複製オラクル、本番 `NODE_ENV==='test'` 分岐、バッチ部分失敗未検証<br>**`4C` 決定性・並行・移植同値**: 実時計/TZ依存フレーク、`await` 漏れ/固定 `sleep`、グローバル状態汚染、直列のみの競合テスト、マイグレーション互換未検証、公開契約テスト欠落、Fail-First/言語移植同値テスト欠落 |

## 使い方

### 1. クイックスタート（30秒で試す）

1コマンドを実行するだけで、適合する Node.js（`^24.22.0` または `>=26.12.0`）を自動検出し、初回のみ依存導入（`npm ci`）・`npm run prepare` を済ませて `http://127.0.0.1:5173` を自動で開きます（2回目以降は即起動し、既存の学習データは保持されたまま全100パターン定義が最新へ自動同期されます）。

```bash
# グローバル導入済みの場合（どのプロジェクトからでも起動可能）
~/.agents/skills/ai-audit-coach/start.sh

# 本リポジトリ内から起動する場合（起動前にグローバル側も自動同期）
./skills/ai-audit-coach/start.sh
```

- 初回起動時はサンプル教材（`Learn` 2件・`Guided` 2件・`Dojo` 2件）とデモ習熟状態（`L1-01` / `L1-04` が Dojo 解放済み、`L2-02` / `L3-03` が Learn 済み）が事前投入されており、すぐに全3モードを体験できます。
- 全100パターンを未学習から始めたい場合は、ブラウザの `/mastery` で未学習初期化（`zero`）を実行するか、デモ状態へ戻したいときに `start.sh --reset-db` を実行してください。

### 2. コーディングエージェントからの使い方（会話プロンプト例）

Claude Code・Gemini CLI・Antigravity・Cursor などのエージェント上で、日常の実装タスクに合わせて自然言語または `/ai-audit-coach` で呼び出せます。

| ステップ・場面 | エージェントへの依頼例 | 裏で実行される処理・確認ポイント |
| :--- | :--- | :--- |
| ① 実装前の 5 分インプット | `/ai-audit-coach セッション取得APIとファイル読込を実装する前に、気をつける観点を教えて` | `coach.py brief` が2段階スタックゲーティングにより機能・予定ファイルに関連する未定着パターンを 1〜2 枚抽出し、Bad/Good 対比・Diff シグナル質問・Worked Example を提示します。 |
| ② 実装 ＋ 差分投入 | `今のローカル変更を監査ワークベンチへ送って` | `coach.py bundle --repo . --local --push http://127.0.0.1:5173` がロックファイル等を自動除外し、習熟度に応じた安全モード（`learn` / `guided` / `dojo`）でセッションを登録します。 |
| ③ Web ワークベンチで監査 | ブラウザ（`http://127.0.0.1:5173`）で投入済みセッションを開く | File Triage とデータフロー図から重要変更を読み、各モードの手順（後述）で自力監査・採点を行います。 |
| ④ 原則名付きで修正依頼 | 完了画面の修正プロンプトをコピーし、`この原則と方針に沿って該当箇所を修正し、境界値テストも追加して` と指示 | 曖昧な「きれいにして」ではなく、原則名（例: `L3-01` / `L2-02`）と修正方針を明示して AI へリファクタリングを指示します。 |
| ⑤ Dojo 定着 ＆ ルール還元 | `L1-01 の Dojo 演習を出して` / `見落とし履歴から REVIEW.md と linter ルールを作って` | `coach.py sabotage`（`guidedClears >= 2` 必須）で初見 100 問バンクから無ヒント演習を生成し、`coach.py export-rules` で `REVIEW.md`・`oxlint`・`eslint`・`ruff` 設定へ還元します。 |

### 3. Web ワークベンチ（`http://127.0.0.1:5173`）の画面別操作ガイド

上部ナビゲーションから 3 画面を切り替えられ、右上の **「JSON バンドル取込」** から `coach.py bundle --out` で保存した JSON を手動インポートすることもできます。

#### `/` — 学習ワークベンチ（メイン 2 ペイン画面）

上部のセッション帯で教材を選び、右ペインの **変更ファイルトリアージ**（ボイラープレートを畳んで重要ファイルを先読み）と **「変更データフロー図」** を確認しながら進めます。各画像内の番号（`①`〜`④`）と矢印の順に沿って操作します。

##### `Learn` モード（導入） — 流れ: `① → ② → ③ → ④`

![Learn モード: ①パターンカード → ②ファイル仕分け・Diff → ③インライン注釈 → ④セッション切替・モード進行](./assets/workbench-learn.png)

- **① パターンカード（Why / SVG / 対比）**: 左ペインで原理・SVG 図解・Bad/Good 対比を先にインプットします。
- **② ファイル仕分け ＆ 対象 Diff**: 右ペインの変更ファイルトリアージでボイラープレートを畳み、重要監査対象ファイルと **「変更データフロー図」** を確認します。
- **③ Diff 行のインライン注釈（観察・兆候）**: 該当行に紐づくシニアの思考トレース（`open → signal → diagnosis → fix`）と修正プレビューを確認し、必要に応じて **「プロンプトをコピー」** を活用します。
- **④ セッション切替・モード進行**: **「お手本を確認して Learn 完了」** で学習済みへ進めた後、上部セッション帯から次の `Guided` / `Dojo` セッションへ切り替えます。

##### `Guided` モード（練習・1分ルール） — 流れ: `① → ② → ③ → ④`

![Guided モード: ①候補パターン3枚 → ②強調Diff監査 → ③1分ルールタイマー → ④ヒント段階解放・提出](./assets/workbench-guided.png)

- **① 候補パターン 3 枚を比較**: 左ペインに表示される同一クラスタ／レンズ中心の候補パターン（3 枚）を見比べ、今回の変更に該当する観点を絞ります。
- **② 強調範囲の Diff を監査**: 右ペインでハイライトされた変更行を中心に、入出力境界や状態の扱いを読み解きます。
- **③ 1 分ルールタイマー（60 秒）**: まず 60 秒カウントダウンの間は自力で原因仮説を立てます（一時停止・リセット可）。
- **④ ヒント 1→2→3 段階解放 ＆ 提出**: 1 分経っても手が止まれば **「ヒント1（データフロー・境界）」→「ヒント2（対象関数・観点）」→「ヒント3（問題行・原則・修正方針）」** を順に開き、該当パターンと修正方針を提出します（2 回クリアで Dojo 解放）。

##### `Dojo` モード（実戦定着・ヒントなし） — 流れ: `① → ② → ③ → ④`

![Dojo モード: ①既習候補のみ参照 → ②問題行クリック入力 → ③予測ロック入力 → ④予測ロック判定で解答開示](./assets/workbench-dojo.png)

- **① 既習パターン参照ピッカー（ネタバレなし）**: 事前に答えやヒントは表示されず、レンズ絞り込み・キーワード検索ピッカーで Dojo 解禁済みの既習パターンのみを偏りなく参照できます。
- **② 問題行をクリックして行番号入力**: 右ペインの Diff で怪しい行をクリックすると、対象ファイル名と行番号がフォームへ自動入力されます。
- **③ 予測先行ロック項目を入力**: 推測パターン（または欠陥なし `NONE`）と具体的な修正方針を入力します。
- **④ 予測ロック判定で解答開示**: **「予測をロックして判定する」** を押すと採点結果・Ground Truth 解説・次回の間隔反復日が開示されます。

#### `/atlas` — アンチパターン図鑑 (100パターン) — 流れ: `① → ② → ③`

![アンチパターン図鑑: ①多軸フィルタ・検索 → ②パターン一覧 → ③選択カード詳細](./assets/pattern-atlas.png)

- **① レンズ・Tier（Core/Specialized）・クラスタ・習熟ステージ絞り込み ＆ 検索**: Level 1〜4、必修/特化トラック、サブクラスタ、習熟状態、キーワードで全 100 パターンから瞬時に絞り込みます。
- **② スクロール可能な 100 パターン一覧（習熟バッジ）**: 現在の習熟ステージ（未学習〜定着済）とクラスタ・Tier バッジを確認しながらカードを選択します。
- **③ Sticky 選択カード詳細（Why / SVG / 対比 / 二重根拠 / 例）**: 原理図（SVG）・Bad/Good 対比・Diff 確認質問・二重根拠タグ・一次資料・Worked Example をスクロール位置を失わず参照できます。

#### `/mastery` — 習熟度・ルール還元ダッシュボード — 流れ: `① → ②（→ / へ遷移）→ ③ → ④`

![習熟度・ルール還元ダッシュボード: ①KPI・リセット → ②Dojoキュー（→ / へ遷移） → ③ルール還元 → ④100パターン習熟マトリクス](./assets/mastery-dashboard.png)

- **① 習熟 KPI ＆ 進捗リセット（demo / zero）**: 全 100 パターンの定着状況を確認し、デモ初期状態（`demo`）または全パターン未学習初期化（`zero`）へ切り替えられます。
- **② Dojo 間隔反復キュー（`isDue` 優先表示 ＋ 待機中アコーディオン）**: 復習期限到来（`isDue`）パターンを最優先表示し、**「Sabotage Dojo を生成して挑む」** で初見演習を作成して `/` へ遷移します。
- **③ REVIEW.md / oxlint / ruff ルール還元**: Dojo ミスやヒント多用パターンから自動生成された規約・Linter 設定をタブ切替で 1 クリックコピーできます。
- **④ 4 レンズ折りたたみ × 100 パターン習熟マトリクス**: レンズごとの進捗サマリと検索・折りたたみ対応テーブルで全 100 パターンのステージ・クリア数・ヒント数・ミス数・次回復習日を管理できます。

### 4. コマンドライン（`scripts/coach.py`）リファレンス

Python 3 標準ライブラリのみで動作します（追加パッケージ不要）。グローバル導入済みの環境では、以下の `skills/ai-audit-coach/scripts/coach.py` を `~/.agents/skills/ai-audit-coach/scripts/coach.py` に読み替えてどのプロジェクトからでも実行できます。

#### 起動・グローバル同期コマンド

```bash
# ワークベンチ起動（オプション付き）
python3 skills/ai-audit-coach/scripts/coach.py start \
  [--port 5173] [--host 127.0.0.1] [--no-open] [--reset-db] \
  [--no-sync-global] [--global-dir <path>] [--dry-run] [--format text|json]

# ワークベンチを起動せずグローバル側 (~/.agents/skills/ai-audit-coach と各エージェントリンク) のみ同期
python3 skills/ai-audit-coach/scripts/coach.py sync-global \
  [--global-dir <path>] [--dry-run] [--format text|json]
```

- `--host` は `127.0.0.1` / `localhost` / `::1` のみ許可されます。
- `--dry-run` は検出した Node・同期予定・実行ステップ・URL を表示するのみでファイル変更や起動を行いません。

<details>
<summary>手動ステップで起動する場合（補助手順）</summary>

```bash
# Node ^24.22.0 または >=26.12.0 へ切り替えてから実行
nvm use 26
cd skills/ai-audit-coach/workbench
npm ci && npm run prepare && npm run db:push && npm run db:seed && npm run dev
```

</details>

#### 学習・差分投入・ルール還元コマンド

```bash
# 1. 実装前 JIT マイクロ講義（2段階スタックゲーティングで 1〜2 枚を自動選定）
python3 skills/ai-audit-coach/scripts/coach.py brief \
  --feature "セッション取得APIに認可チェックと差分読込を追加する" \
  --files "workbench/routes/api/sessions/[id].ts,workbench/db/loader.ts" \
  --workbench-url http://127.0.0.1:5173

# 2. ローカル git diff から SessionBundle を生成し、ローカル Workbench へ投入
python3 skills/ai-audit-coach/scripts/coach.py bundle \
  --repo . \
  --local \
  --feature "セッション認可と差分読込の実装" \
  --workbench-url http://127.0.0.1:5173 \
  --push http://127.0.0.1:5173

# （コミット範囲は --range main..HEAD、パッチ読込は --diff-file <path>、保存は --out <path> を使用）

# 3. 解放済みパターン（guidedClears >= 2）の初見 Sabotage Dojo 課題を生成（未達時は終了コード 2 で拒否）
python3 skills/ai-audit-coach/scripts/coach.py sabotage \
  --pattern L1-01 \
  --workbench-url http://127.0.0.1:5173 \
  --push http://127.0.0.1:5173

# 4. 見落とし履歴・ヒント使用統計から REVIEW.md と oxlint / eslint / ruff 設定を出力
python3 skills/ai-audit-coach/scripts/coach.py export-rules \
  --workbench-url http://127.0.0.1:5173 \
  --format markdown

# 5. Pattern Atlas (100)・Sabotage Challenges (100)・サンプルセッションの契約整合を検証
python3 skills/ai-audit-coach/scripts/coach.py validate-atlas
```

Workbench 未起動時は `--workbench-url` の代わりに `--mastery-json <path>`（`export-rules` では `--stats-json <path>` も可）を指定するか、省略して実行できます。

## テスト・検証の実行方法

### Python CLI・契約テスト

```bash
python3 -B -m unittest discover -s skills/ai-audit-coach/tests -v
python3 -B skills/ai-audit-coach/scripts/coach.py validate-atlas
```

### Void TS ワークベンチ（型検査・単体テスト・本番ビルド）

Node `^24.22.0` または `>=26.12.0` を有効にした状態で実行します。

```bash
cd skills/ai-audit-coach/workbench
npm run prepare
npm run typecheck
npm test
npm run build
```
