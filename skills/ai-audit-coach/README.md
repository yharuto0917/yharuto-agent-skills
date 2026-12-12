# ai-audit-coach

AI が生成したコードに潜む AI Slop・設計破綻・セキュリティ脆弱性・嘘のテストを人間が自力で見抜くための、**「インプット先行 × 段階的足場外し」**ハイブリッド実践トレーニングスキルです。

全20種類のアンチパターン図鑑（`atlas/patterns.json`）、標準ライブラリのみで動作する Python 監査コーチ CLI（`scripts/coach.py`）、およびローカル D1 SQLite 付きの Void TS 学習ワークベンチ（`workbench/`）を組み合わせ、実装前の JIT マイクロ講義（Worked Example 付き）から、実タスク差分の自動トリアージ・段階ヒント付き監査・予測ロック型 Sabotage Dojo・見落とし履歴からの `REVIEW.md` / Linter ルール還元までを一気通貫で運用します。

## 機械的保証の範囲とセキュリティ境界

本スキルは「未習得の概念をヒントなしで探索させない」教育鉄則と、ローカル学習環境としての安全性を CLI とワークベンチ API の双方で機械的に強制します。

| 領域 | 機械的保証・セキュリティ境界 | 実装箇所 |
| :--- | :--- | :--- |
| 鉄則モードゲート | 未学習（`learnCompleted == 0`）または `guidedClears < 2` のパターンに対する Dojo / Sabotage 生成・取込を拒否（CLI は終了コード `2`、API は HTTP `422`）。`bundle` も未定着パターンが混ざれば安全側（`learn` / `guided`）へ自動降格 | `scripts/mode_gate.py`, `workbench/db/domain.ts`, `workbench/routes/api/dojo/generate.ts`, `workbench/routes/api/sessions/index.ts` |
| ロック前の解答秘匿 | 未完了の `dojo` / `guided` セッションではサーバー側で `groundTruth`・`fixPreview`・未解放 `guidedHints` を秘匿し、active `dojo` では `primaryPatternIds` と `files[].highlightRange` を除去、セッション ID も不透明化（`sess-dojo-<timestamp>-<hex>`）して事前ネタバレを遮断 | `workbench/db/domain.ts`, `scripts/coach.py` |
| 二重提出・競合防止 | 完了済み `guided` / `dojo` セッションの再提出を HTTP `409` で拒否し、状態遷移には条件付き原子 `UPDATE ... WHERE status = 'active' RETURNING id` を用いて `guidedClears` 二重計上や TOCTOU を防止 | `workbench/db/repository.ts`, `workbench/routes/api/sessions/[id]/hint.ts` |
| ローカル限定通信・SSRF 防止 | ミドルウェアが変更系リクエストの `Origin` を `localhost` / `127.0.0.1` / `::1` に限定（違反時は HTTP `403`）。CLI の `--workbench-url` / `--push` も `http://` のループバック限定かつ HTTP リダイレクトを遮断し、`git diff` は `shell=False` と `--range` 検証で安全実行 | `workbench/middleware/01.security.ts`, `scripts/coach.py` |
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
├── atlas/
│   ├── patterns.json                    # 4レンズ × 全20パターン図鑑（対比コード・一次資料・Worked Example）
│   └── references/
│       ├── level1-ai-slop.md            # Level 1: AI Slop 判定基準と免除境界・関数型変換禁止5例外
│       ├── level2-architecture.md       # Level 2: 層分離・SSoT・循環依存・例外境界ガイド
│       ├── level3-security.md           # Level 3: 認可・SSRF・パストラバーサル・インジェクション・競合対策
│       └── level4-testing.md            # Level 4: 境界値・トートロジーテスト・テスト改ざん・網羅性ガイド
├── schemas/
│   └── contract.json                    # PatternCard / SessionBundle / MasteryRecord の JSON Schema (Draft 2020-12)
├── samples/
│   └── sessions.json                    # 初期シード用ドッグフーディング教材（Learn 2 / Guided 2 / Dojo 2）
├── scripts/
│   ├── __init__.py                      # Python CLI パッケージ初期化
│   ├── coach.py                         # 統合 CLI（validate-atlas / brief / bundle / sabotage / export-rules）
│   ├── diff_triage.py                   # unified diff 解析・critical/boilerplate 分類・Mermaid データフロー生成
│   ├── smell_detector.py                # L1〜L4 決定論的スメル検出（免除境界対応）
│   ├── mode_gate.py                     # 鉄則モードゲート・間隔反復（1→3→7→14→30日）状態遷移
│   └── rule_exporter.py                 # 見落とし・ヒント統計からの REVIEW.md / oxlint / eslint / ruff 生成
├── tests/
│   ├── test_atlas_and_contract.py       # 図鑑・サンプル契約検証・brief・ルール還元テスト
│   ├── test_diff_triage_and_smells.py   # 差分トリアージ・スメル検出・免除条件テスト
│   └── test_mode_gate_and_sabotage.py   # 鉄則ゲート・SSRF遮断・Sabotage全20件・ネタバレ防止テスト
└── workbench/
    ├── package.json                     # Void TS (void@1.14.0) + React + Vitest スクリプト定義
    ├── void.config.ts                   # Void TS 設定
    ├── vite.config.ts                   # Vite + @void/react プラグイン設定
    ├── tsconfig.json                    # strict TypeScript 設定
    ├── shared/
    │   └── types.ts                     # Zod スキーマと共有型（SSoT）
    ├── db/                              # D1 SQLite スキーマ・マイグレーション・純粋ドメイン・シード・リポジトリ
    ├── middleware/
    │   └── 01.security.ts               # セキュリティヘッダー・Origin 検証・サニタイズ済みエラー捕捉
    ├── routes/
    │   └── api/                         # health / patterns / mastery / sessions / hint / submit / dojo / rules API
    ├── pages/                           # 2ペイン学習ワークベンチ (/)・図鑑 (/atlas)・習熟度/還元 (/mastery)
    ├── public/
    │   └── favicon.svg                  # ファビコン
    └── tests/
        └── api-and-gate.test.ts         # 秘匿・鉄則ゲート・二重提出・間隔反復の Vitest スイート
```

## 学習フロー・3モード鉄則・4レンズ × 20パターン

### 実践学習フロー

```mermaid
flowchart LR
  S1["1. 実装前 JIT講義 (coach.py brief)"] --> S2["2. 機能実装と差分投入 (coach.py bundle)"]
  S2 --> L["3. Learn: 解説・思考トレース確認"]
  L --> G["4. Guided: 1分ルール + 3段階ヒント (2回クリア)"]
  G --> D["5. Dojo: 無ヒント予測ロック & Sabotage (coach.py sabotage)"]
  D -- "見落とし時は1日へリセット" --> D
  D --> R["6. ルール還元: REVIEW.md / oxlint / eslint / ruff (coach.py export-rules)"]
```

### 3モードと段階解放の鉄則

| モード | 解放条件 | 学習内容と足場外し |
| :--- | :--- | :--- |
| `Learn`（導入） | 未学習（`learnCompleted == 0`） | パターン図鑑カード・Bad/Good 対比・Worked Example・行注釈（`open → signal → diagnosis → fix`）と修正プロンプト例を確認し、判断軸を獲得します。 |
| `Guided`（練習） | `learnCompleted >= 1` かつ `guidedClears < 2` | 候補パターンと強調範囲を手がかりに実差分を監査します。**1分ルール**（まず1分間自力で考え、詰まったら Tier 1 → 2 → 3 の順にヒントを解放）で段階的に足場を外します。 |
| `Dojo`（実戦定着） | **`guidedClears >= 2` 必須** | 候補もヒントも事前非公開の状態で、問題ファイル・行番号・原則・修正指示を予測ロックして提出します。正解で復習間隔が `1 → 3 → 7 → 14 → 30` 日へ伸長し、見落とし時は `1` 日へリセットされます。 |

### 4レンズ × 20パターン概要

詳細な判定基準と免除境界は各リファレンス（[level1-ai-slop.md](./atlas/references/level1-ai-slop.md)・[level2-architecture.md](./atlas/references/level2-architecture.md)・[level3-security.md](./atlas/references/level3-security.md)・[level4-testing.md](./atlas/references/level4-testing.md)）と [patterns.json](./atlas/patterns.json) に収録しています。

| レベル・レンズ | ID 範囲 | 扱う代表的な監査観点 |
| :--- | :--- | :--- |
| Level 1: `slop`（AI Slop・可読性） | `L1-01`〜`L1-05` | 過剰防御・空 `catch`・`as any`、コード言い換えコメント、標準 API 無視の再実装、1箇所呼び出しの横流しラッパー、深いネストや `.filter(Boolean)`（関数型変換禁止5例外を含む） |
| Level 2: `architecture`（設計・責務境界） | `L2-01`〜`L2-05` | ハンドラ/UI への DB・業務ロジック漏出、派生 State の二重管理（SSoT 違反）、循環依存と過度な結合、インフラ型のドメイン浸食、`cause` 欠落などの例外境界不備 |
| Level 3: `security`（セキュリティ・信頼境界） | `L3-01`〜`L3-06` | オブジェクト単位の認可漏れ（IDOR）、外部 URL 送信の SSRF、パストラバーサル、SQL/OSコマンド/XSS インジェクション、TOCTOU 競合状態、スタックトレース・機密情報の露出 |
| Level 4: `testing`（仕様ドリフト・テスト品質） | `L4-01`〜`L4-04` | 境界値 `0`/`""` やタイムアウトの暗黙切り捨て、テスト対象自体をモック化したトートロジーテスト、バグに合わせたアサーション改ざん・スキップ、Happy Path 偏重の見せかけカバレッジ |

## 使い方

### 1. Void TS 学習ワークベンチの起動

`void@1.14.0` は **Node `^24.22.0` または `>=26.12.0`** が必要です（Node 22 系では起動できません）。対応バージョンの Node へ切り替えてから起動してください。

```bash
# 例: nvm で Node 26 系（または 24.22+）へ切り替える場合
nvm use 26
# または PATH を先頭へ通す場合
# export PATH="$HOME/.nvm/versions/node/<v24.22+ または v26.12+>/bin:$PATH"
node -v

cd skills/ai-audit-coach/workbench
npm install
npm run prepare
npm run db:push
npm run db:seed
npm run dev
```

起動後、ブラウザで `http://127.0.0.1:5173`（またはコンソール表示のローカル URL）を開きます。

- `/` — **学習ワークベンチ**: `Learn` / `Guided` / `Dojo` セッション切替、File Triage、SVG データフロー図、インライン注釈・予測ロック採点、ヘッダーからの `SessionBundle` JSON 取込
- `/atlas` — **アンチパターン図鑑 (20)**: 4レンズ絞り込み・検索・習熟ステージ確認・Worked Example 閲覧
- `/mastery` — **習熟度・ルール還元**: 20パターン進捗マトリクス、解放済みパターンの Sabotage Dojo 生成、進捗リセット（`demo` / `zero`）、`REVIEW.md` / `oxlint` / `ruff` 出力

### 2. 監査コーチ CLI（`scripts/coach.py`）

Python 3 標準ライブラリのみで動作します（追加パッケージ不要）。

```bash
# 1. 実装前 JIT マイクロ講義（機能と変更予定ファイルから 1〜2 枚を自動選定）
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

# 3. 解放済みパターン（guidedClears >= 2）の Sabotage Dojo 課題を生成（未達時は終了コード 2 で拒否）
python3 skills/ai-audit-coach/scripts/coach.py sabotage \
  --pattern L1-01 \
  --workbench-url http://127.0.0.1:5173 \
  --push http://127.0.0.1:5173

# 4. 見落とし履歴・ヒント使用統計から REVIEW.md と oxlint / eslint / ruff 設定を出力
python3 skills/ai-audit-coach/scripts/coach.py export-rules \
  --workbench-url http://127.0.0.1:5173 \
  --format markdown

# 5. Pattern Atlas とサンプルセッションの契約整合を検証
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
