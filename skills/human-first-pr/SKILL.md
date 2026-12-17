---
name: human-first-pr
description: すでに出されている Pull Request（PR番号・URL・ローカルGit差分・unified diffパッチ）を、人間が最初の10秒で全体像と見るべき箇所を把握できる低認知負荷フォーマットで解説するスキル。既定（No-option）は Chat 上で「結論1〜2文・Before/After・1枚絵・Must-Read番号リスト・<details>段階開示」の簡潔解説のみを出力し、不要な一般技術解説やクイズは行わない。`--extend` 指定時は、言語・FW・設計・セキュリティに不慣れな読者向けに実装意図・イディオムと注意点・設計の採用基準・セキュリティ対策を `PERSONAL_MEMORY.md` でパーソナライズ（既知省略・未記載は予備知識ゼロ前提）して深掘り解説し、読後に Chat で理解度確認クイズと Memory 更新を行う。`--html` 指定時は左ペイン（解説・図解・グラフ・画像）と右ペイン（コード・クリック連動ハイライト）が独立スクロールする一時 HTML Artifact を生成し、読了後に破棄する（`--extend --html` 併用可）。「/human-first-pr」「human-first-pr」「human-first-pr --extend」「human-first-pr --html」「このPRをわかりやすく教えて」「PR #234 を図解で解説して」「巨大PRの読む順番を整理して」「HTMLでコードを見ながらPRを解説して」「初心者向けに構文や設計・セキュリティまで詳しく解説してクイズで確認して」などで起動する。新規PR作成（gh pr create）、既存PR説明文の書き換え（gh pr edit）、コード編集・スロップ削除（deslop）、バグ・脆弱性の厳格監査（yharuto-code-review）、PR作成前の理解度激詰め（gekidume-review）、汎用diff学習HTML単体（diff-explainer）、コミットメッセージ作成（commit-message）、一般文書の推敲（yomiyasu）には使用しない。
---

# Human-First PR — Low-Cognitive-Load PR Briefing Skill

すでに出されている Pull Request（またはブランチ差分・パッチ）を対象リポジトリ非破壊で解析し、**最初の 10 秒で「何が変わって、どこを見ればよいか」が掴める** 解説を届けるスキルです。用途に応じて既定（Chat 簡潔）・`--extend`（個人最適化深掘り＋理解度クイズ）・`--html`（一時 2 ペイン対話 HTML）を切り替えます。

---

## 1. 4 つの絶対原則

1. **対象リポジトリ 100% Read-Only（書き込み例外は 2 つだけ）**
   - 対象リポジトリのコード編集、スロップ削除リファクタ、`git commit` / `git push` / 作業ツリー変更を伴う `git checkout`、`gh pr create` / `gh pr edit`、およびリポジトリ内への一時ファイル作成は **全モードで全面禁止**（`git status --porcelain` を一切汚さない）。
   - 例外として許可される書き込みは **対象リポジトリ外** の以下 2 つと、処理完了後に消す OS 一時作業ファイル（`/tmp` / `mktemp`）のみ：
     1. `--extend` 時の個人メモリ更新: `${HUMAN_FIRST_PR_MEMORY_PATH:-${XDG_CONFIG_HOME:-$HOME/.config}/human-first-pr/PERSONAL_MEMORY.md}`
     2. `--html` 時の一時 HTML Artifact 生成（`/tmp/hfpr-html-*/pr-briefing.html`、読了後破棄）
2. **10 秒ファーストビュー ＋ 段階的開示（Progressive Disclosure）**
   - 最初から全情報を並べない。初期画面は「結論 1〜2 文・Before/After 2 行・1 枚絵・`Must-Read` 核心リスト・要注意（該当時のみ）」へ絞り、`Skim`・`Safe-to-Skip`・設計比較・補足図・XL チャンク詳細は `<details>`（HTML では折りたたみ/タブ）へ退避する。
3. **実 Diff 一次根拠主義（既存 PR 説明文は未検証参考情報）**
   - すべての技術説明は **実 Diff と読み取り専用で実行確認できた結果** のみを根拠とする。既存 PR タイトル・本文・チェックリストの主張と実コードに食い違いがあれば明示的に指摘し、未実行テストを「通過済み」と断定しない（`BR006`）。
4. **Visual-First & DRY（図で伝わることを文章で繰り返さない）**
   - 1 枚絵（Hero Mermaid 図・HTML の決定論 SVG・PR 内 UI スクショ等）で構造や処理の流れを直感的に伝え、文章は図では表せない背景（Why）・変化の要点・注意点へ極小化する。AI クリシェ（`BR005`）と機械的な行番号実況を排し、自然な敬体（「です・ます」調）で書く。

---

## 2. 4 モード対応表とオプション解決ルール

| モード | 起動例 | 解説の深度 | 出力先 | `PERSONAL_MEMORY.md` | 理解度クイズ | 検証ゲート |
|---|---|---|---|---|---|---|
| **既定（No-option）** | `human-first-pr` | 開発者前提の超簡潔（一般技術・構文解説なし） | Chat | **触れない** | **なし** | `pr_briefing_lint.py --mode default` |
| **`--extend`** | `human-first-pr --extend` | 言語/FW/設計/セキュリティを個人最適で深掘り | Chat | 読込・初期化・クイズ後更新 | **あり（Chat）** | `pr_briefing_lint.py --mode extend` |
| **`--html`** | `human-first-pr --html` | 既定と同等の低認知負荷（一般技術解説なし） | 一時 2 ペイン HTML＋Chat 案内 | **触れない** | **なし** | `build_html_briefing.py render` |
| **`--extend --html`** | `human-first-pr --extend --html` | 個人最適深掘り（左ペインにカテゴリカード表示） | 一時 2 ペイン HTML＋Chat 案内 | 読込・初期化・クイズ後更新 | **あり（Chat）** | `build_html_briefing.py render` |

### オプション解決と No-option 境界の厳守

- **明示フラグ最優先**: `--extend` / `--html` / `--extend --html` の明示指定を最優先トリガーとする。
- **自然言語からの起動条件**: ユーザーが明確かつ曖昧さなく要求した場合のみ起動する（例: 「HTML の 2 ペインで見たい」→ `--html`、「この言語の初心者なので構文・設計・セキュリティも詳しく解説してクイズで確認して」→ `--extend`）。意図が曖昧な場合は、意図しないクイズや `PERSONAL_MEMORY.md` 更新を防ぐため **既定（No-option）で進めるか事前に一言確認** する。
- **No-option（既定）の厳守事項**:
  - `extend-guide.md` / `personal-memory.md` / `html-artifact-guide.md` を **読み込まない**。
  - `PERSONAL_MEMORY.md` を **読まない・作らない・更新しない**。
  - PR 理解に不要な一般言語・FW・設計パターン・セキュリティの教科書解説を入れない。クイズも出さない。

---

## 3. 隣接スキルとの境界

| ユーザーの依頼 | 本スキルの対象か | 役割の違い・委譲先 |
|---|---|---|
| 既存 PR や差分の全体像・読む順番を低認知負荷で理解したい（Chat / 一時 HTML） | **対象（既定 / `--html`）** | 本スキル（トリアージ・ノイズ隔離・PR 説明文ギャップ照合込み） |
| 不慣れな言語・設計・セキュリティの PR を基礎から理解し、クイズ＋Memory で定着させたい | **対象（`--extend` / `--extend --html`）** | 本スキル（教育的解説＋理解確認＋個人メモリ更新） |
| 単なるローカル `git diff` の学習用 HTML レポートだけ欲しい（PR トリアージ・クイズ不要） | 対象外 | `diff-explainer` スキル |
| バグ・競合状態・セキュリティ脆弱性を厳しく監査して修正指摘レポートが欲しい | 対象外 | `yharuto-code-review` スキル（本スキルのセキュリティ解説は教育的説明専用） |
| 自分の PR を出す前に実装理解をリードエンジニア視点で厳しく詰めてほしい | 対象外 | `gekidume-review` スキル（本スキルのクイズは伴走定着・Memory 更新目的） |
| PR 新規作成 / 既存 PR 本文更新 / スロップ削除 / コミット文 / 一般文章推敲 | 対象外 | `gh pr create` / `gh pr edit` / `deslop` / `commit-message` / `yomiyasu` |

---

## 4. リファレンスの段階的読み込み（Progressive Disclosure）

コンテキスト消費を抑えるため、**現在モードに必要なリファレンスだけ** を読み込みます。

| リファレンス | 読み込むタイミング | 読み込み禁止条件 |
|---|---|---|
| [references/triage-rules.md](references/triage-rules.md) | 全モードの Step 1〜2 でトリアージ・警告昇格・`boilerplate_heavy`・Size 判定を確認するとき | なし（必要箇所のみ参照） |
| [references/mermaid-and-templates.md](references/mermaid-and-templates.md) | Chat 出力（`default` / `--extend`）で **Size M / L / XL** の構成・Mermaid 規約を使うとき | **既定の Size S および `--html` 単体では読み込まない** |
| [references/japanese-pr-style.md](references/japanese-pr-style.md) | Step 3 で日本語スタイル・AI クリシェ辞書・`yomiyasu` 連携を確認するとき | なし |
| [references/extend-guide.md](references/extend-guide.md) | **`--extend` / `--extend --html` 起動時のみ**（4 観点解説・判定ツリー・クイズ規約） | **No-option・`--html` 単体では読込禁止** |
| [references/personal-memory.md](references/personal-memory.md) | **`--extend` / `--extend --html` 起動時のみ**（`PERSONAL_MEMORY.md` スキーマ・初期化・更新） | **No-option・`--html` 単体では読込禁止** |
| [references/html-artifact-guide.md](references/html-artifact-guide.md) | **`--html` / `--extend --html` 起動時のみ**（`build_html_briefing.py`・`briefing.json`・破棄手順） | **Chat 専用モードでは読込禁止** |

---

## 5. 実行パイプライン（モード連動）

`<skill-dir>` は本 `SKILL.md` があるディレクトリ（例: `~/.agents/skills/human-first-pr`）を指します。一時ファイルは必ず `/tmp` 等に置き、対象リポジトリには一切作成しません。

### Step 0: 個人メモリ読込・コールドスタート初期化（`--extend` / `--extend --html` のみ）

1. [references/personal-memory.md](references/personal-memory.md) と [references/extend-guide.md](references/extend-guide.md) を読み込む。
2. `MEMORY_PATH="${HUMAN_FIRST_PR_MEMORY_PATH:-${XDG_CONFIG_HOME:-$HOME/.config}/human-first-pr/PERSONAL_MEMORY.md}"` を確認する。
   - **存在する場合**: 内容を読み込み、`L3/L4` 類推アンカー、既知スキップ対象、`Focus Gaps`、`review_due` / `needs_retry` を把握する。
   - **未作成の場合**: リポジトリのスタックや `CLAUDE.md` から **絶対に推測せず**、軽量 3 問ミニヒアリング（スキップ可）で初期 `PERSONAL_MEMORY.md` を作成する。

### Step 1–2: PR コンテキスト取得・トリアージ（全モード共通）

1. 入力経路に応じて読み取り専用で `pr_diff_triage.py` を実行し、結果を `/tmp` の一時 JSON（`$TMP_TRIAGE`）へ保存する。`--html` 併用時は必ず `--save-diff "$TMP_DIFF"` を同時に渡す。
   - **GitHub PR 番号・URL**:
     ```bash
     gh pr view <num|url> --json number,title,body,baseRefName,headRefName,url
     python3 <skill-dir>/scripts/pr_diff_triage.py --pr <num|url> [--save-diff "$TMP_DIFF"] --pretty > "$TMP_TRIAGE"
     ```
   - **ローカル Git リポジトリ**（既定 `--mode committed`、未記録変更を含める依頼時のみ `working` / `all`）:
     ```bash
     python3 <skill-dir>/scripts/pr_diff_triage.py --repo <repo_path> [--base <ref>] [--head <ref>] --mode {committed,working,all} [--save-diff "$TMP_DIFF"] --pretty > "$TMP_TRIAGE"
     ```
   - **Unified Diff パッチファイル / 標準入力**:
     ```bash
     python3 <skill-dir>/scripts/pr_diff_triage.py --patch-file <path|-> [--save-diff "$TMP_DIFF"] --pretty > "$TMP_TRIAGE"
     ```
2. 実 Diff と `$TMP_TRIAGE`（`summary`, `summary.languages_detected`, `summary.risk_notes`, `warnings`, `dependencies`, `files`）を照合し、3 階層分類（`Must-Read` / `Skim` / `Safe-to-Skip`）、警告（`SUSPECTED_MANUAL_GEN_EDIT` 等）、`boilerplate_heavy` 読み飛ばし範囲、PR 説明文とのギャップ、および最終 Size（S / M / L / XL）を確定する（詳細: [references/triage-rules.md](references/triage-rules.md)）。
   - リポジトリの `CLAUDE.md` / `AGENTS.md` やユーザー指示に絵文字禁止がある場合は `--badge-mode text` を選ぶ。
   - 軽微な `risk_path` 変更（`effective_files <= 2` かつ `effective_lines < 30`、ハード昇格警告なし）は Size S のまま 1 行リスク注記で扱う。
   - `special_case`（`empty_diff` / `skip_only` / `docs_or_config_only` / `deletion_heavy`）は過剰に大袈裟な図表や Size XL 扱いにせず、`triage-rules.md` §6.2 に従って簡潔に扱う。テスト通過状況は実行確認済みの事実のみ記載し、未実行は「未確認」と明記する。
   - **`--extend` 時のみ追加**: `Must-Read` から言語/FW イディオム・設計判断・セキュリティ対策を抽出し、`PERSONAL_MEMORY.md` の 5 分岐判定ツリー（迷ったら解説、既知 `L3/L4`/`§4` はスキップ）で解説対象を決定する。

### Step 3A: Chat ブリーフィング出力＆セルフリント（`default` / `--extend`）

- **既定モードの Size S（本セクションが正本テンプレート）**:
  - Mermaid 図・Scope バナー・ワイド表は出さない（`BR003`）。6〜12 行で 10〜20 秒読了を目指す。
  ```markdown
  ## 全体像
  <何の課題・バグに対するPRかと、変更後の挙動変化を自然な日本語 1〜2 文で簡潔に説明する>

  - `<ファイルパス>`（`<関数・クラス名>`）: <意味単位の挙動変化（機械的な行番号実況はしない）>
  - 依存追加（該当する場合のみ）: `<パッケージ名>`（<導入理由 1 文>）
  - リスク注記 / 確認ポイント（該当する場合のみ）: <`risk_notes`・テスト確認状況・PR説明文とのズレ等>
  ```
- **Size M / L / XL（既定）**: [references/mermaid-and-templates.md](references/mermaid-and-templates.md) の 2 層段階開示テンプレート（10 秒トップ＋`<details>`）で作成する。
- **`--extend`（全 Size 対象・Size S でも深掘り可）**: Layer 1 の直下に [references/extend-guide.md](references/extend-guide.md) の読者調整メモと 3 深掘りセクションを積層する。
- **出力前セルフリント（必須）**: ドラフトを `$TMP_BRIEFING` へ保存し、モードに応じて実行する（`--extend` 時のクイズ文はドラフトに含めない）。
  ```bash
  python3 <skill-dir>/scripts/pr_briefing_lint.py "$TMP_BRIEFING" \
    --mode <default|extend> \
    --triage-json "$TMP_TRIAGE" \
    [--badge-mode {auto,emoji,text}] \
    --yomiyasu-lint \
    --json
  ```
  - `FAIL` が 1 件でもあれば修正して再実行し、終了コード `0`（`WARN` も原則解消）を確認後、一時ファイル（`$TMP_TRIAGE`, `$TMP_BRIEFING`）を削除してから Chat へ出力する。

### Step 3B: 一時 2 ペイン HTML Artifact 生成＆提示（`--html` / `--extend --html`）

[references/html-artifact-guide.md](references/html-artifact-guide.md) を読み込み、以下の決定論パイプラインで自己完結 HTML（外部 CDN ゼロ・左右独立スクロール・10 秒ファーストビュー）を生成する。

1. Diff の `data-n` 索引と実ソース行番号を確認する：
   ```bash
   python3 <skill-dir>/scripts/build_html_briefing.py show --diff "$TMP_DIFF" --triage "$TMP_TRIAGE"
   ```
2. `schema_version: 1` の `briefing.json`（`$TMP_BRIEFING_JSON`、`mode: "standard"` または `"extend"`）を作成する。
3. HTML を生成し、内蔵バリデーションと入力一時ファイル削除を同時実行する：
   ```bash
   python3 <skill-dir>/scripts/build_html_briefing.py render \
     --diff "$TMP_DIFF" \
     --triage "$TMP_TRIAGE" \
     --briefing "$TMP_BRIEFING_JSON" \
     --cleanup-inputs \
     --json
   ```
   - 出力 JSON の `html_path` と `output_dir`（`/tmp/hfpr-html-*`）を保持し、バリデーションエラーがあれば修正して再実行する。
4. ブラウザで開く（macOS: `open "$HTML_PATH"` / Linux: `xdg-open "$HTML_PATH"`）。
5. Chat には **超簡潔な 2〜3 行サマリー＋クリック可能な `[pr-briefing.html](file://<HTML_PATH>)` リンク** を出力する：
   - `--html` 単体: 「読み終わったら『読み終わった』と教えてください（一時 HTML を破棄します）」と案内する。
   - `--extend --html`: 読者調整メモを 1 行添え、**Reading Gate**（「読み終わったら『読み終わった』や『クイズ開始』と教えてください。全 N 問の理解度確認をチャットで行い、完了後に一時 HTML を破棄します」）で待機する。

### Step 4: Chat 理解度確認クイズ（`--extend` / `--extend --html` のみ）

- [references/extend-guide.md](references/extend-guide.md) §5 に従い、実 Diff 箇所に紐づく理解度確認クイズを **常に Chat 上で** 実施する（Size S=2 問、M=3 問、L/XL=4 問・上限 5 問、既定は 1 問ずつ対話・`Q1/N:` 表記、誤答時は別角度で再解説し最大 1 回再確認）。回答方式は `PERSONAL_MEMORY.md` のレベル感に連動させる（`L0`〜`L1`［ほとんど知らない〜少し知っている］は選択式のみで理解優先、`L2`〜`L3`［知っている］は選択式と記述式の混合、`L4`［マスター］は記述式のみ）。
- Chat 単体の `--extend` では Step 3A 出力末尾に `---` で区切って即座に `Q1/N:` を提示する。`--extend --html` ではユーザーの読了合図後に `Q1/N:` を開始する。

### Step 5: 終了処理（Memory 更新 ＆ 一時 HTML 破棄）

1. **`PERSONAL_MEMORY.md` 更新（`--extend` / `--extend --html` のみ）**: クイズ完了後、[references/personal-memory.md](references/personal-memory.md) §5 のステートマシン（別セッション 2 回連続 `pass_clean` で `L2 → L3` 卒業、`L3` 誤答時は `Focus Gaps` へ外科的追記、§5 上限 20 行圧縮）に従って更新し、Chat に 3〜5 行の更新サマリーを表示する。
2. **一時 HTML 破棄（`--html` / `--extend --html` のみ）**: `--extend --html` はクイズ＋Memory 更新完了時に自動実行、`--html` 単体はユーザーの読了合図を受けて実行する（未実行でも次回 `render` 時の 24 時間自動スイープが安全網になる）。
   ```bash
   python3 <skill-dir>/scripts/build_html_briefing.py cleanup "<output_dir>"
   ```

---

## 6. Chat セルフリント検査ルール概要（`BR001`〜`BR016`）

| Rule ID | 対象 | 重大度 | 検査内容（刷新版） |
|---|---|---|---|
| `BR001` / `BR002` | ALL | WARN/FAIL | `## 全体像` 存在と簡潔性（既定: `>5行`/`>300字` WARN、`>8行`/`>500字` FAIL。`extend` の 1 行読者調整メモは除外） |
| `BR003` | S | FAIL | 既定 Size S で不要な Mermaid・ワイド表・Scope バナーを禁止（`<details>` 段階開示と `--mode extend` 深掘りは許可） |
| `BR004` | M/L/XL | FAIL | ノイズあり（`safe_to_skip > 0`）・Size L/XL・実質 150 行以上のときのみ 1 行 Scope 要約を必須化 |
| `BR005` / `BR006` | ALL | FAIL | 日英 AI クリシェ禁止、PR 作成者なりすまし未検証 `[x]`・削減量自慢・空テンプレコメント禁止 |
| `BR007` | M/L/XL | WARN/FAIL | Mermaid 低認知負荷制限（既定: 1 図推奨・2 図 WARN・`>2` FAIL、`pie` WARN、`extend`: 上限 3 図。全モード: ノード `7〜8` WARN・`>8` FAIL） |
| `BR008` / `BR009` | M/L/XL | WARN/FAIL | Mermaid GFM 安全規約（`"` クォート・予約語/`:::`/生 `<>` 禁止・`flowchart` 限定 `classDef`＋`color:#000`） |
| `BR010` | M/L/XL | WARN | 図を含むセクション内に 1 行以上の簡潔な補足キャプションがあるか |
| `BR011` | M/L/XL | FAIL | `safe_to_skip_files > 0` のときに `<details><summary>` 折りたたみがあるか |
| `BR012` | M/L/XL | WARN/FAIL | `must_read` 全パスが文書全体（`<details>` 内含む）で網羅され、核心（または XL 目次）が初期表示にあるか（1 行番号リスト対応） |
| `BR013` | ALL | FAIL | 追加・更新依存パッケージ名と理由が本文に記載されているか |
| `BR014` | ALL | WARN/FAIL | 許可 4 種（`🎯🧠👀⏭️`）以外の装飾絵文字禁止、絵文字／テキストバッジ混在禁止 |
| `BR015` / `BR016` | ALL | FAIL/WARN | 汎用分類太字ラベル箇条書き（`- **メリット**:` 等）禁止、補助動詞・形式名詞漢字のひらがな化 |
