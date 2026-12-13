---
name: ai-audit-coach
description: >-
  AIが生成したコードの欠陥・AI Slop・設計破綻・セキュリティ脆弱性・形骸化テストを人間が自力で見抜くための実践トレーニング＆監査コーチスキル。
  100種類のパターン図鑑（L1〜L4 × 15サブクラスタ、必修 Core 40件 ＋ スタック別 Specialized 60件）と初見演習バンク（challenges.json）、
  ローカル Void TS Workbench・Python CLI を使い、実装前のスタック連動 JIT マイクロ講義（Worked Example 付き）、
  ローカル git diff の自動トリアージと SessionBundle 生成・投入、1分ルール段階ヒント付き Guided 監査、予測ロック型 Sabotage Dojo 演習、
  見落とし統計からの REVIEW.md / oxlint / eslint / ruff ルール還元までを一気通貫で案内する。
  「実装前に気をつける観点を教えて」「JIT講義して」「パターンカードを出して」「diffを監査ワークベンチに送って」「監査の訓練をしたい」
  「Dojo演習を出して」「サボタージュ問題で練習したい」「見落とし履歴からREVIEW.mdやlinterルールを作って」「ai-audit-coach」「/ai-audit-coach」
  と言及されたとき、またはAIコードレビュー力・設計判断力を実タスクの中で鍛えたいときに必ず使用する。
  PRの自動レビューレポート単体の発行は yharuto-code-review の領域とし、本スキルは学習者自身の監査眼を育てる対話・演習・ルール還元に専念する。
---

# ai-audit-coach

実務の実装タスクをそのまま教材に変え、AI が生み出しやすい **100 種類の欠陥パターン**（4レンズ × 15クラスタ：必修 `Core` 40件 ＋ スタック文脈で JIT 解放される `Specialized` 60件）を見抜く判断力を鍛える実践トレーニングスキルである（以下 `${SKILL_DIR}` は本ファイルがあるディレクトリを指す）。

- **Level 1 (`slop`, `L1-01`〜`L1-20` / 20件)**: 例外握りつぶし・型バイパス・指示書ドリフト（`1A`）、車輪の再発明・二重実装・過剰抽象化（`1B`）、深いネスト・`.filter(Boolean)`・`.forEach(async)`・`O(N^2)` ループ（`1C`）
- **Level 2 (`architecture`, `L2-01`〜`L2-28` / 28件)**: 層分離・循環依存・例外チェーン（`2A`）、React Hooks/Effect/SSR/実DOM境界（`2B`）、N+1・無停止DBマイグレーション・精度/日時（`2C`）、Stale応答・SSRセッション混線・非同期ランタイム・ビルド整合（`2D`）
- **Level 3 (`security`, `L3-01`〜`L3-32` / 32件)**: IDOR・Server Actions認可・RLS・CSRF/Origin（`3A`）、SQLi・OSコマンド注入・DOM XSS・SSRF・Path Traversal（`3B`）、秘密混入・Redaction・暗号乱数（`3C`）、TOCTOU・冪等キー・クライアント価格信頼・ReDoS（`3D`）、Slopsquatting・CI・プロンプト注入・IaC削除保護（`3E`）
- **Level 4 (`testing`, `L4-01`〜`L4-20` / 20件)**: 境界値切り捨て・トートロジーモック・Reward Hacking改ざん・異常系欠落（`4A`）、強制型キャスト契約ドリフト・実ブラウザ/実DB乖離・同根オラクル（`4B`）、時刻/非同期フレーク・並列競合・移植同値テスト（`4C`）

## 教育設計の鉄則（Iron Pedagogical Rule）

人間の作業記憶は、未習得の概念をヒントなしでいきなり探索させると過負荷を起こし、「推測ゲーム」になって判断軸が定着しない。そのため本スキルと CLI・Workbench は次の段階解放を機械的に強制する。

| モード | 解放条件 | 学習体験 |
|---|---|---|
| `Learn`（解説付き） | 未習得（`learnCompleted == 0`） | パターン図鑑カード・Bad/Good 対比・思考トレース（Worked Example）・行注釈付き差分を確認し、見るべき境界と原則名を獲得する |
| `Guided`（段階ヒント） | `learnCompleted >= 1` かつ `guidedClears < 2` | 同一クラスタ／レンズから選ばれた候補パターン（3〜4件）から実差分を監査する。**1分ルール**（まず1分間自力で読み、詰まったら Tier 1: データフロー → Tier 2: 対象関数と観点 → Tier 3: 問題行と修正方針 の順に段階解放）で思考を補助する |
| `Dojo`（無ヒント予測ロック） | **`guidedClears >= 2` 必須** | 候補もヒントも非公開の状態で、`workedExample` とは異なる初見シナリオ（`atlas/challenges.json`）から問題ファイル・行範囲・原則を予測ロックして提出する。正解で復習間隔が `1 → 3 → 7 → 14 → 30` 日へ伸長し、見落とし時は `1` 日へリセットされる |

- 未習得・未定着（`guidedClears < 2`）のパターンに対して `coach.py sabotage` を実行すると、CLI は **終了コード `2`** で拒否し、先に `Learn` と `Guided` 2回クリアを促す。Workbench API（`POST /api/sessions` / `POST /api/dojo/generate`）も同様に HTTP `422` で拒否する。
- `coach.py bundle` は対象パターンの中に1つでも未習得があれば `learn`、`guidedClears < 2` が混ざれば `guided` へ自動で安全側に倒し、未習得概念を `dojo` へ流さない。

## 5ステップ実践学習サイクル

### Step 1: 実装前 JIT パターンカード選定（`brief`）

コードを書く前に、これから実装する機能と変更予定ファイルに関係する未定着パターンを 1〜2 枚だけ抽出する。2段階スタックゲーティングにより、普段は必修 `Core`（40件）を優先しつつ、変更ファイルや機能説明が `frontend` / `backend-db` / `runtime` / `supply-chain` に該当するときだけ対応する `Specialized`（60件）カードをノイズなく提示する。

```bash
python3 ${SKILL_DIR}/scripts/coach.py brief \
  --feature "セッション取得APIに認可チェックと差分読込を追加する" \
  --files "workbench/routes/api/sessions/[id].ts,workbench/db/loader.ts" \
  --workbench-url http://127.0.0.1:5173
```

Workbench 未起動時は `--workbench-url` を省略（全未習得扱い）または `--mastery-json <path>` を指定できる。構造化出力が必要な場合は `--format json` を使う。

### Step 2: Worked Example ウォームアップ

`brief` が出力した **Bad / Good 対比**・**Diff で見抜く 1 つの質問**・**Worked Example（思考トレース）** を 1〜2 分で確認する。学習者には以下の 3 点を意識して実装へ入ってもらう。

1. どのファイルが外部入力・永続化・状態管理・サプライチェーンの **Critical 境界** になるか。
2. Diff のどのトークン・構造（空 `catch`、`as any`、`path.join`、`.filter(Boolean)`、`useEffect` 内 `setState`、`"use server"` 等）または **Negative Space（書かれていない検証）** を見たら立ち止まるか。
3. 問題を見つけたら、どの **原則名** を指定してコーディングエージェントへ修正指示を出すか。

### Step 3: 機能実装 ＋ Session Bundle 生成・投入（`bundle`）

AI エージェントまたは手作業で機能を実装した後、ローカル差分またはコミット範囲から自動で `SessionBundle` を生成し、ローカル Workbench へ投入する。`bundle` はロックファイル・ビルド成果物・静的アセット・体裁整形のみの変更を `boilerplate` に自動分離し、データフロー Mermaid 図と高精度 `auto` スメル検出結果を付与する。

```bash
# 作業ツリーのローカル差分からバンドル生成＋Workbenchへ投入
python3 ${SKILL_DIR}/scripts/coach.py bundle \
  --repo <repo_dir> \
  --local \
  --feature "セッション認可と差分読込の実装" \
  --workbench-url http://127.0.0.1:5173 \
  --push http://127.0.0.1:5173
```

コミット範囲を対象にする場合は `--range main..HEAD`、パッチファイルを直接読み込む場合は `--diff-file <patch_path>` を使用する。ファイル保存のみ行う場合は `--out <bundle.json>` を指定する。

### Step 4: ローカル Void TS Workbench での監査実践

ブラウザでローカル Workbench（既定 `http://127.0.0.1:5173`）を開き、投入されたセッションを該当モードで監査する。

- **File Triage**: `boilerplate` を折りたたんだ状態で `critical` ファイルとデータフロー図から読み始める。
- **Learn**: 段階注釈（`open → signal → diagnosis → fix`）と修正プレビューを確認して完了記録する。
- **Guided**: まず 1 分間自力で原因箇所と原則を特定し、必要時のみ Tier 1 → 2 → 3 の順にヒントを解放して提出する。
- **Dojo**: 候補もヒントも隠された状態で予測をロックして提出し、採点結果と `groundTruth` 解説を照合する。

### Step 5: 原則名付きリファクタリング ＋ 間隔反復 Dojo ＆ ルール還元

1. **原則名付き修正プロンプト**: 監査完了後に提示される `fixPreview.promptTemplate`（原則名・対象行・修正方針・回帰テスト要件を含む）を使って、実コードをリファクタリングする。
2. **間隔反復 Sabotage Dojo（`sabotage`）**: `guidedClears >= 2` を満たしたパターンについて、`atlas/challenges.json` の全 100 問バンクから表面上は型検査・既存テストを通過する初見の欠陥差分（Sabotage 問題）を生成して復習する。

```bash
python3 ${SKILL_DIR}/scripts/coach.py sabotage \
  --pattern L1-01 \
  --workbench-url http://127.0.0.1:5173 \
  --push http://127.0.0.1:5173
```

3. **チーム規約・Linter へのルール還元（`export-rules`）**: Dojo で見落としたパターン（`dojoMisses > 0`）やヒントを多用したパターン（`totalHintsUsed >= 2`）を自動集計し、各カードの `linterRules` メタデータを統合して `REVIEW.md` 追記用ルールと `oxlint` / `eslint` / `ruff` 設定スニペットを出力する（統計が空の場合はセキュリティ・AI Slop 最優先の初期ベースラインを明示付きで出力する）。

```bash
python3 ${SKILL_DIR}/scripts/coach.py export-rules \
  --workbench-url http://127.0.0.1:5173 \
  --format markdown
```

## ローカル Void TS Workbench 起動手順

`start.sh` または `coach.py start` の **1コマンド** で、リポジトリ側からの起動時はグローバル配置（`~/.agents/skills/ai-audit-coach` と導入済み各エージェントのシンボリックリンク）も D1 習熟データと `node_modules` を保護したまま自動同期したうえで、対応する Node.js（`^24.22.0` または `>=26.12.0`）の自動検出（`PATH` / `nvm` / `fnm` / `volta` / `mise` / `asdf` / Homebrew）、初回または `package-lock.json` 更新時の依存導入・`prepare`、全 100 パターン定義の自動 Upsert、既起動検知、起動完了後のブラウザ自動オープンまでをまとめて行う（既存の学習データは通常起動では消えず、`--reset-db` 指定時のみ初期化する）。

```bash
# 1コマンドで起動（推奨）
${SKILL_DIR}/start.sh

# または Python CLI からオプション付きで起動
python3 ${SKILL_DIR}/scripts/coach.py start [--port 5173] [--host 127.0.0.1] [--no-open] [--reset-db] [--no-sync-global] [--global-dir <path>] [--dry-run]

# 起動せずにグローバル側 (~/.agents/skills/ai-audit-coach と各エージェントリンク) のみ同期
python3 ${SKILL_DIR}/scripts/coach.py sync-global [--global-dir <path>] [--dry-run] [--format text|json]
```

手動で個別実行したい場合のみ、Node `^24.22.0` または `>=26.12.0`（例: `nvm use 26`）を有効にしたうえで `cd ${SKILL_DIR}/workbench && npm install && npm run prepare && npm run db:push && npm run db:seed && npm run dev` を実行する。

起動後、ブラウザで `http://127.0.0.1:5173`（または `--port` 指定先）へアクセスする。

## リファレンス読込ガイド（JIT）

コンテキスト消費を抑えるため、以下のファイルは該当する監査観点や検証が必要なタイミングでのみ読み込む。

| 対象ファイル | いつ読むか | 内容 |
|---|---|---|
| `${SKILL_DIR}/atlas/patterns.json` | 特定パターンのカード詳細・二重根拠（`evidence`）・一次資料・Worked Example を参照するとき | 全 100 パターン（`L1-01`〜`L1-20`、`L2-01`〜`L2-28`、`L3-01`〜`L3-32`、`L4-01`〜`L4-20`）の機械可読データ |
| `${SKILL_DIR}/atlas/challenges.json` | Sabotage Dojo 課題バンクの契約・ネタバレ分離を確認するとき | `workedExample` と完全分離された全 100 件の初見 Sabotage 演習データ |
| `${SKILL_DIR}/atlas/references/level1-ai-slop.md` | Level 1（`L1-01`〜`L1-20`：AI Slop・免除境界・関数型変換禁止 5 例外）を深掘りするとき | AI Slop 20パターン判定チェックリスト（`1A`〜`1C`） |
| `${SKILL_DIR}/atlas/references/level2-architecture.md` | Level 2（`L2-01`〜`L2-28`：層分離・React/SSR・DBマイグレーション・非同期ランタイム）を深掘りするとき | アーキテクチャ 28パターン監査ガイド（`2A`〜`2D`） |
| `${SKILL_DIR}/atlas/references/level3-security.md` | Level 3（`L3-01`〜`L3-32`：認可/RLS・注入・秘密漏洩・競合/価格信頼・SupplyChain/LLM/IaC）を深掘りするとき | セキュリティ 32パターン境界チェックリスト（`3A`〜`3E`） |
| `${SKILL_DIR}/atlas/references/level4-testing.md` | Level 4（`L4-01`〜`L4-20`：境界値・Reward Hacking・契約ドリフト・フレーク・移植同値）を深掘りするとき | テスト品質 20パターン検証ガイド（`4A`〜`4C`） |
| `${SKILL_DIR}/schemas/contract.json` | `PatternCard` / `SabotageChallenge` / `SessionBundle` / `MasteryRecord` の厳密な JSON 契約を確認するとき | Draft 2020-12 JSON Schema 定義 |

## セキュリティ・安全性ガイドライン

- **ローカル通信限定（SSRF 防止）**: `--workbench-url`・`--push`・`start --host` はループバック（`localhost` / `127.0.0.1` / `::1`）のみを許可し、外部ホスト・認証情報付き URL・リダイレクトは即座に拒否する。
- **安全なコマンド実行**: `coach.py` の `git diff` 実行はすべて `subprocess.run([...], shell=False)` と範囲文字列検証を経由し、`--range` の先頭 `-` によるオプション注入を遮断する。
- **データ整合性検証**: パターン図鑑・Sabotage 課題バンク・サンプルセッションを更新した後は必ず次を実行して契約違反ゼロを確認する。

```bash
python3 ${SKILL_DIR}/scripts/coach.py validate-atlas
```
