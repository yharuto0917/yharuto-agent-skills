# Personal Technical Memory (`human-first-pr --extend`)

<!-- schema_version: 1 -->
- Last Updated: 2026-12-12
- Preferred Analogy Anchors: TypeScript (L4), REST API (L3)
- Preferences: 日本語（です・ます調） / クイズ1問ずつ / Reading Gate あり

## 1. 言語・フレームワーク習熟度

| 技術 | カテゴリ | レベル | 既知・省略OKな領域（Skip Scope） | 苦手・要補足（Focus Gaps） | 最終確認 |
|---|---|---|---|---|---|
| TypeScript | Language | L4 | 型システム全般、Generics、async/await、Promise.all、AbortController | 高度な条件型・型レベル計算 | 2026-12-10 |
| Go | Language | L1 | 基本構文、struct、スライス、複数戻り値による error 返却 | goroutine/channel 並行制御、context キャンセル伝播、defer の実行タイミング、エラーラップ（%w） | 2026-12-12 |

## 2. 設計・技術選定・アーキテクチャ経験

| トピック / パターン | レベル | 判断基準・経験メモ | 最終確認 |
|---|---|---|---|
| REST API / JSON ハンドラ | L3 | HTTP メソッド・ステータスコード設計・JSON 入出力は実務経験あり（基本解説スキップ可） | 2026-12-10 |
| Repository パターン | L2 | データアクセス分離の意図は把握。Go でのインターフェース設計・エラーラップ規約は要確認 | 2026-12-11 |

## 3. セキュリティ・安全性知識

| 対策 / 脅威領域 | レベル | 理解メモ・省略可否 | 最終確認 |
|---|---|---|---|
| XSS / SQL Injection 基本対策 | L3 | パラメータ化クエリ・エスケープ基礎は省略可 | 2026-12-10 |
| Path Traversal | L0 | 未学習。パス正規化・ベースディレクトリ境界チェックの仕組みと落とし穴を基礎から要解説 | 2026-12-12 |

## 4. 明示的スキップ辞書（Known Topics — 解説不要）

> 以下のトピックはレベル表記に関わらず `--extend` でも一般解説を省略する（PR 固有の差分・逸脱のみ触れる）。

- Git 基本操作、HTTP ステータスコード・HTTP メソッド基礎、JSON/YAML エンコード・デコード、環境変数

## 5. 最近の学習・復習キュー（最大20件・卒業統合制）

| 日付 | トピック | 領域 | 状態 | 連続正解 | 次回確認ポイント |
|---|---|---|---|---|---|
| 2026-12-12 | Go `errgroup` とキャンセル伝播 | Lang/FW | review_due | 1 | 先行 goroutine のエラー時に他 goroutine へ context キャンセルがどう伝播するか |
