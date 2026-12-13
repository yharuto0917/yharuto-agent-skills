# `--html` 専用：一時 2 ペイン HTML Artifact 生成・JSON 仕様・破棄ガイド

本ドキュメントは、`human-first-pr --html` および `human-first-pr --extend --html` で使用する `build_html_briefing.py` の実行手順、`briefing.json`（`schema_version: 1`）の執筆規約、低認知負荷バジェット、および一時 HTML の破棄手順を定める正本です。

> [!IMPORTANT]
> **Chat 専用モード（No-option / `--extend` 単体）では本ドキュメントを読み込みません。** また、一時ファイルおよび出力 HTML はすべて OS の一時領域（`/tmp` 等）へ出力し、対象リポジトリの作業ツリーには 1 ファイルも作成しません。

---

## 1. 実行ワークフロー（生成 → ブラウザ提示 → 読了後破棄）

`<skill-dir>` は本スキルが配置されている絶対パスを指します。各コマンドは別プロセスで実行されるため、一時パスは具体的なパス（または 1 コマンド内のシェル変数）で引き渡します。

### Step 1: トリアージと同一 Unified Diff の一時保存

```bash
WORK_ID="$$"
TMP_DIFF="/tmp/hfpr-work-${WORK_ID}.diff"
TMP_TRIAGE="/tmp/hfpr-work-${WORK_ID}.triage.json"
TMP_BRIEFING="/tmp/hfpr-work-${WORK_ID}.briefing.json"

# 例: GitHub PR の場合（ローカル Git / --patch-file でも同様に --save-diff を付与）
python3 <skill-dir>/scripts/pr_diff_triage.py \
  --pr <num|url> \
  --save-diff "$TMP_DIFF" \
  --pretty > "$TMP_TRIAGE"
```

### Step 2: `data-n` 索引と実ソース行番号の確認（`show`）

```bash
python3 <skill-dir>/scripts/build_html_briefing.py show \
  --diff "$TMP_DIFF" \
  --triage "$TMP_TRIAGE"
```

- 既定では `must_read` と `skim` のファイル差分のみ出力し、`safe_to_skip` ファイル本文は 1 行の省略注記に置き換えます（全件見たいときのみ `--include-skip` を追加）。
- 各行に **ファイル内連番 `data-n`（1 始まり）** と **実ソース行番号（`old`/`new`）** が表示されます。`briefing.json` の `lines`・`refs`・`boilerplate_lines` には必ずこの **`data-n`** を指定します（表示時の行番号チップはビルダーが実ソース行番号へ自動変換します）。

### Step 3: `briefing.json` の執筆

§2 のスキーマと §3 の低認知負荷バジェットに従って `$TMP_BRIEFING` を作成します。

### Step 4: 決定論バリデーション付き HTML 生成と入力一時ファイルの自動掃除（`render`）

```bash
python3 <skill-dir>/scripts/build_html_briefing.py render \
  --diff "$TMP_DIFF" \
  --triage "$TMP_TRIAGE" \
  --briefing "$TMP_BRIEFING" \
  --cleanup-inputs \
  --sweep-hours 24 \
  --json
```

- `-o` 省略時は `/tmp/hfpr-html-<random>/pr-briefing.html` を自動生成します（外部 CDN 依存ゼロの単一自己完結 HTML）。
- `--cleanup-inputs` により、生成成功後に `$TMP_DIFF` / `$TMP_TRIAGE` / `$TMP_BRIEFING` が自動削除されます。
- `--sweep-hours 24` により、24 時間以上経過した古い `/tmp/hfpr-html-*` ディレクトリが自動清掃されます。
- バリデーションエラーが出た場合は `briefing.json` を修正して再実行します（出力 JSON の `html_path` と `output_dir` を次のステップと破棄用に保持します）。

### Step 5: ブラウザ自動起動と Chat での簡潔な案内

```bash
# macOS
open "<html_path>"

# Linux
xdg-open "<html_path>"
```

Chat へは **2〜3 行の要点サマリー** と **クリック可能な `[pr-briefing.html](file://<html_path>)` リンク** だけを簡潔に出力します。

- **`--html` 単体**: 「ブラウザで一時 HTML を開きました。読み終わったら『読み終わった』と教えてください（一時 HTML を破棄します）」と案内する。**クイズや `PERSONAL_MEMORY.md` の話は出さない。**
- **`--extend --html`**: 読者調整メモ（既知スキップ・深掘り対象）を 1 行添えたうえで、**Reading Gate**（「読み終わったら『読み終わった』や『クイズ開始』と教えてください。全 N 問の理解度確認をチャットで行い、完了後に一時 HTML を破棄します」）で待機する。

### Step 6: 読了後の一時 HTML 破棄（`cleanup`）

```bash
python3 <skill-dir>/scripts/build_html_briefing.py cleanup "<output_dir>"
```

- **`--extend --html`**: Chat 理解度クイズと `PERSONAL_MEMORY.md` 更新の完了時に自動実行する。
- **`--html` 単体**: ユーザーの読了合図を受けて実行する（合図がなくても 24 時間自動スイープが安全網として機能する）。
- `cleanup` は `/tmp` 配下の `hfpr-html-*` 以外のパスを一切削除しない厳格なパス検証を備えている。

---

## 2. `briefing.json` スキーマ仕様（`schema_version: 1`）

### 2.1 トップレベル構造

| キー | 必須 | 値・用途 |
|---|---|---|
| `schema_version` | 必須 | 整数 `1` 固定 |
| `mode` | 必須 | `"standard"`（`--html` 単体）または `"extend"`（`--extend --html`） |
| `badge_mode` | 任意 | `"emoji"`（既定）または `"text"`（絵文字禁止環境向け） |
| `title` | 必須 | PR タイトルまたは人間向けの簡潔な見出し |
| `pr_meta` | 任意 | `{ "label": "PR #234", "url": "...", "base_ref": "main", "head_ref": "...", "size": "M" }` |
| `personalization` | `extend` 時 | `{ "memory_loaded": true, "reader_profile_summary": "...", "skipped_known_topics": ["..."] }`（※`standard` では含めない） |
| `overview` | 必須 | 10 秒ファーストビューの要点・Before/After・Hero 図 ID・依存・設計比較表 |
| `visuals` | 任意 | Hero 図解、補足図、サニタイズ済みインライン SVG、ローカル画像パス |
| `reading_chunks` | Size XL 時 | チャンク切替ピル用配列 `[{ "id", "title", "estimated_minutes", "summary", "files": [...] }]` |
| `cautions` | 任意 | 警告・PR 説明文ギャップ・検証状況 `[{ "severity": "info\|warn\|danger", "category": "pr_gap\|manual_gen_edit\|test_skip\|migration\|verification", "title", "body", "refs": [...] }]` |
| `files` | 必須 | 理解順に並べたファイル配列（全 `must_read` ファイルを網羅すること） |

### 2.2 `overview`・`visuals`・`files[].cards[]` の詳細

- **`overview`**:
  - `tldr_headline`: 1 行結論（`standard` モードでは **60 字以内**）
  - `before_after`: `{ "before": "従来の挙動（1文）", "after": "変更後の挙動（1文）" }`
  - `tldr_bullets`: 重要ポイントの箇条書き（`standard` モードでは **最大 3 件**）
  - `hero_visual_id`: 初期表示の Hero 図として表示する `visuals[].id`
  - `dependencies`: `[{ "name": "pydantic", "change": "added", "version": "^2.9", "rationale": "入力境界の型検証" }]`
  - `tradeoff_table`（任意・Layer 2 折りたたみ表示）: `{ "caption": "...", "headers": ["方式", "利点", "欠点", "判断"], "rows": [[...]] }`
- **`visuals[]`**:
  - `id`, `kind`（`"diagram"` | `"chart"` | `"image"`）, `title`, `lead_text`（図前 1 行補足）, `follow_text`（図後 1〜2 行補足）, `format`, `content`, `refs`（`[{ "label", "file", "lines" }]`）, `section`（任意の分類メモ）
  - **配置ルール**: `overview.hero_visual_id`（未指定時は `visuals[0]`）に一致する 1 図が **Layer 0（初期表示の Hero 図）** に配置され、残りの `visuals[]` はすべて **Layer 2（`内訳グラフ・補足情報` の折りたたみ内）** へ自動で収められます。
  - `format` の 4 形式:
    - `"flow_spec"`: Python 決定論 SVG フロー図。フラット形式 `{ "direction": "LR"|"TD", "nodes": [...], "edges": [...] }`、または Before/After 上下比較用のグループ形式 `{ "groups": [{ "title", "tone"?: "base"|"accent", "direction"?: "LR"|"TD", "nodes", "edges" }] }` をサポートする。
      - `nodes[]`: `{ "id", "label", "sublabel"?, "tone"?: "base"|"added"|"modified"|"risk"|"accent", "file"?, "lines"? }`（`file` / `lines` 指定でクリック連動ハイライト有効）
      - `edges[]`: `{ "from", "to", "label"? }`
    - `"sequence_spec"`: Python 決定論 SVG シーケンス図（参加レーン＋矢印＋自己呼出＋クリック連動）。
      - `participants[]`（必須）: `[{ "id", "label", "file"?, "lines"? }]`
      - `messages[]`: `[{ "from", "to", "label", "tone"?: "base"|"added"|"modified"|"risk"|"accent", "style"?: "solid"|"dashed", "file"?, "lines"? }]`
    - `"svg"`: 安全サニタイズ済みインライン SVG 文字列（`<script>`, `<foreignObject>`, `<a>`, `on*`, 外部 URL 等は自動除去、`data-file` / `data-lines` は保持）
    - `"image_path"`: PR 内ローカル画像パス（PNG/JPEG/WebP/GIF/SVG を自動で Base64 Data URI 埋め込み）
  - ※ トリアージ内訳・レイヤー比率・ファイル別変更量グラフは `triage.json` から自動生成され Layer 2 折りたたみ内に配置されるため、`briefing.json` で円グラフを手書きする必要はない。
- **`files[]`**:
  - `path`, `triage`（`"must_read"` | `"skim"` | `"safe_to_skip"`）, `reading_note`（1 行の役割メモ）, `boilerplate_lines`（例: `"47-88"` — 右ペインで既定折りたたみ＋ワンクリック展開）, `cards`
- **`files[].cards[]`**:
  - `title`: カード見出し（短く明快に）
  - `kind`:
    - `standard` 許可種別: `"change"` | `"design"` | `"flow"` | `"caution"` | `"boilerplate"`
    - `extend` 追加種別（※`standard` に含めるとエラー）: `"why_written"` | `"lang_idiom"` | `"design_tradeoff"` | `"security"` | `"analogy"` | `"review"`
  - `lines`: `show` で取得した `data-n` 指定（例: `"12-30"` または `"5,12-18"`）
  - `body`: 軽量インライン Markdown（インラインコード・箇条書き等。生 HTML は自動エスケープ）
  - `extra_refs`（任意）: 別ファイルへのクロスジャンプ `[{ "label": "呼び出し元", "file": "src/routes.py", "lines": "8-14" }]`
  - **`extend` 専用フィールド**（※`standard` では絶対に含めない）:
    - `origin`: `"language"`（`[言語仕様]`） | `"framework"`（`[FW規約]`） | `"project"`（`[プロジェクト独自規約]`）
    - `is_review`: `true` で `[復習]` バッジ表示
    - `extend_details`: `{ "pitfalls": "...", "pros_cons": "...", "when_to_use": "...", "analogy": "...", "security": "..." }`（該当キーのみ記述可）

---

## 3. 低認知負荷バジェットと品質ゲート

`build_html_briefing.py render` は以下を決定論的に検証します。執筆段階から基準内に収めてください。

1. **1 カード = 1 メッセージ原則**: 1 つのカードに複数の論点を詰め込まない。
2. **`standard` モードの厳格バジェット**:
   - `overview.tldr_headline`: **60 字以内**
   - `overview.tldr_bullets`: **最大 3 件**
   - `card.body`: **180 字以内**
   - 1 ファイルあたり **最大 5 カード**
   - `personalization`・`extend_details`・`origin`・`is_review: true`、または extend 専用 `kind`（`why_written` / `lang_idiom` / `design_tradeoff` / `security` / `analogy` / `review`）を含めると **エラー終了**
3. **共通整合性チェック**:
   - すべての `must_read` ファイルが `files[]` に含まれること
   - すべての `lines` / `refs` / `extra_refs` が実在する `data-n` 範囲であること（壊れた行リンクを防止）
   - `triage.json` の追加・更新 `dependencies` に対する `rationale` が欠落していないこと
   - `visuals[]` に簡潔な補足（`lead_text` または `follow_text`）があること
4. **UI の 3 層段階開示と操作性（自動組み込み済み）**:
   - デスクトップ（`>=960px`）は左ペイン（解説）と右ペイン（コード）が完全独立スクロール（ドラッグ境界調整可）。カードクリック時は左ペインを動かさず右ペインのみが対象行へ滑らかにスクロールし、ティール強調＋非対象行の軽い減光で視線を誘導する。
   - 初期左ペインは「10 秒ファーストビュー（結論・Hero 図・Must-Read ステップ一覧）」のみ展開。ステップクリック・`j`/`k` キー・下部進行バーで 1 ファイルずつ Focused View で読み進め、`Esc` でハイライト解除、右上トグルでライト/ダーク切替が可能。

---

## 4. `briefing.json` 最小サンプル

### 4.1 `standard` モード（`--html` 単体）

```json
{
  "schema_version": 1,
  "mode": "standard",
  "badge_mode": "emoji",
  "title": "期限切れ JWT の無限リダイレクト修正",
  "pr_meta": {
    "label": "PR #234",
    "base_ref": "main",
    "head_ref": "fix/jwt-refresh-loop",
    "size": "M"
  },
  "overview": {
    "tldr_headline": "JWT 期限切れ時の再取得を 1 回に制限し、失敗時は即 401 を返す修正です",
    "before_after": {
      "before": "期限切れエラーをすべて 302 へ流し、失効後も無限リダイレクトしていた",
      "after": "サーバー側で 1 回だけ再取得を試み、失敗時は 401 でセッションを終了する"
    },
    "tldr_bullets": [
      "`pydantic` で入力形式をストア照会前に検証し、不正時は 400 を返します",
      "`refresh_attempted` フラグで同一リクエスト内の多重再試行を防ぎます"
    ],
    "hero_visual_id": "vis-flow",
    "dependencies": [
      {
        "name": "pydantic",
        "change": "added",
        "version": "^2.9",
        "rationale": "RefreshRequest の入力境界検証とフィールド単位のエラー返却のため"
      }
    ]
  },
  "visuals": [
    {
      "id": "vis-flow",
      "section": "overview",
      "kind": "diagram",
      "title": "認証リフレッシュ処理の変化",
      "lead_text": "期限切れ JWT 受信時の分岐構造です。ノードをクリックすると該当コードへ移動します。",
      "follow_text": "失敗経路を 302 リダイレクトから 401 即時終了へ切り替えています。",
      "format": "flow_spec",
      "content": {
        "nodes": [
          { "id": "req", "label": "API要求 (期限切れJWT)", "tone": "base" },
          { "id": "auth", "label": "Bearer検証 (pydantic)", "tone": "modified", "file": "src/types/auth_schema.py", "lines": "2-14" },
          { "id": "ref", "label": "1回再取得", "tone": "added", "file": "src/domain/token_verifier.py", "lines": "4-18" },
          { "id": "ng", "label": "401 終了", "tone": "added", "file": "src/api/auth_middleware.py", "lines": "6-16" }
        ],
        "edges": [
          { "from": "req", "to": "auth", "label": "入力検証" },
          { "from": "auth", "to": "ref", "label": "初回のみ" },
          { "from": "ref", "to": "ng", "label": "失敗/上限超過" }
        ]
      }
    }
  ],
  "cautions": [
    {
      "severity": "warn",
      "category": "pr_gap",
      "title": "PR 説明文とのズレ: Redis TTL 変更なし",
      "body": "PR 説明文には Redis の TTL 短縮と記載がありますが、実差分には含まれていません。",
      "refs": []
    }
  ],
  "files": [
    {
      "path": "src/domain/token_verifier.py",
      "triage": "must_read",
      "reading_note": "1 回上限リフレッシュ制御の本質箇所",
      "boilerplate_lines": "25-48",
      "cards": [
        {
          "title": "1 回上限リフレッシュ制御",
          "kind": "change",
          "lines": "4-18",
          "body": "`refresh_attempted` をチェックし、2 回目の再取得要求は即座に `RefreshExpiredError` を送出します。"
        }
      ]
    }
  ]
}
```

### 4.2 `extend` モード（`--extend --html`）

`standard` の構造に、`personalization` と `cards[].origin` / `is_review` / `extend_details` を追加します（クイズ本体は入れず Chat で実施します）。

```json
{
  "schema_version": 1,
  "mode": "extend",
  "badge_mode": "emoji",
  "title": "Go 並行取得とファイルパス境界検証の追加",
  "pr_meta": { "label": "PR #412", "base_ref": "main", "head_ref": "feat/export-worker", "size": "M" },
  "personalization": {
    "memory_loaded": true,
    "reader_profile_summary": "類推元: TypeScript (L4) ｜ 詳細解説: Go 並行処理・Path Traversal 対策",
    "skipped_known_topics": ["HTTP ステータスコード基礎", "JSON シリアライズ"]
  },
  "overview": {
    "tldr_headline": "エクスポート処理を並行化し、出力先パスへのディレクトリトラバーサルを防ぐ PR です",
    "tldr_bullets": [
      "複数ファイルの集計を `errgroup` で並行実行し、1 件失敗時に残り処理を即キャンセルします",
      "`filepath.Clean` とベースディレクトリ境界検証で基準外パスへの書込を遮断します"
    ],
    "hero_visual_id": "vis-export"
  },
  "visuals": [
    {
      "id": "vis-export",
      "section": "overview",
      "kind": "diagram",
      "title": "並行エクスポートとパス境界チェック",
      "lead_text": "外部入力のファイル名を境界検証してから並行書込へ渡します。",
      "follow_text": "1 件でもエラーが出ると `ctx` 経由で他の並行処理も停止します。",
      "format": "flow_spec",
      "content": {
        "direction": "LR",
        "nodes": [
          { "id": "in", "label": "出力パス入力", "tone": "base" },
          { "id": "guard", "label": "境界検証", "sublabel": "Path Guard", "tone": "risk", "file": "internal/export/path.go", "lines": "5-18" },
          { "id": "eg", "label": "errgroup 並行処理", "tone": "added", "file": "internal/export/worker.go", "lines": "8-26" }
        ],
        "edges": [
          { "from": "in", "to": "guard", "label": "Clean + Prefix検証" },
          { "from": "guard", "to": "eg", "label": "許可パスのみ" }
        ]
      }
    },
    {
      "id": "vis-seq",
      "kind": "diagram",
      "title": "失敗時のキャンセル伝播シーケンス（補足・Layer 2 配置）",
      "lead_text": "1 件失敗時に派生 context 経由で他 goroutine が停止する時系列です。",
      "format": "sequence_spec",
      "content": {
        "participants": [
          { "id": "caller", "label": "ExportService" },
          { "id": "g", "label": "errgroup", "file": "internal/export/worker.go", "lines": "8-26" },
          { "id": "w2", "label": "他 goroutine" }
        ],
        "messages": [
          { "from": "caller", "to": "g", "label": "WithContext(ctx) 起動", "tone": "added" },
          { "from": "g", "to": "w2", "label": "エラー検知 → gctx キャンセル", "tone": "risk", "style": "dashed", "file": "internal/export/worker.go", "lines": "16-24" },
          { "from": "g", "to": "caller", "label": "最初のエラーを返却", "style": "dashed" }
        ]
      }
    }
  ],
  "files": [
    {
      "path": "internal/export/worker.go",
      "triage": "must_read",
      "reading_note": "errgroup による並行実行とキャンセル伝播",
      "cards": [
        {
          "title": "errgroup による失敗時キャンセル伝播",
          "kind": "lang_idiom",
          "origin": "language",
          "is_review": true,
          "lines": "8-26",
          "body": "前回学んだ `errgroup.WithContext` の実戦適用です。1 つの goroutine がエラーを返すと共有 `ctx` がキャンセルされ、他の goroutine の無駄な処理を防ぎます。",
          "extend_details": {
            "analogy": "TypeScript の `Promise.all` に似ていますが、JS の Promise は他処理を自動中断しないのに対し、Go は派生 `ctx` を監視することで実行中の他処理まで止められる点が決定的に異なります。",
            "pitfalls": "goroutine 内で親の `ctx` ではなく `errgroup.WithContext` が返した派生 `gctx` を使わないとキャンセルが伝播しません。"
          }
        }
      ]
    },
    {
      "path": "internal/export/path.go",
      "triage": "must_read",
      "reading_note": "Path Traversal を防ぐ出力先パスの正規化と境界判定",
      "cards": [
        {
          "title": "ディレクトリ境界チェックに区切り文字を含める理由",
          "kind": "security",
          "origin": "project",
          "lines": "5-18",
          "body": "`filepath.Clean` で `../` を解決した後、`baseDir + string(os.PathSeparator)` で前方一致を検証しています。",
          "extend_details": {
            "security": "区切り文字を付けないと、`/app/export` 許可時に隣接ディレクトリ `/app/export-secret/a.txt` が前方一致を通過してしまう Path Traversal バイパスが起きます。",
            "when_to_use": "ユーザー入力からファイルパス・ZIP 展開先・静的配信パスを組み立てるすべての境界で必須です。"
          }
        }
      ]
    }
  ]
}
```
