#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unit tests for skills/human-first-pr/scripts/pr_briefing_lint.py."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import pr_briefing_lint as linter  # noqa: E402


def _rules_by_sev(result: dict, sev: str) -> list[str]:
    return [f["rule_id"] for f in result["findings"] if f["severity"] == sev]


def _make_triage(
    *,
    size: str = "M",
    must_read: list[str] | None = None,
    skim: list[str] | None = None,
    skip_files: int = 0,
    effective_lines: int = 80,
    deps_added: list[str] | None = None,
) -> dict:
    return {
        "schema_version": 1,
        "summary": {
            "provisional_size": size,
            "safe_to_skip_files": skip_files,
            "effective_lines": effective_lines,
        },
        "dependencies": [
            {
                "manifest": "pyproject.toml",
                "added": [{"name": name, "version": ">=1.0"} for name in (deps_added or [])],
                "updated": [],
                "removed": [],
                "non_dependency_changes": False,
            }
        ]
        if deps_added
        else [],
        "files": {
            "must_read": [{"path": p} for p in (must_read or [])],
            "skim": [{"path": p} for p in (skim or [])],
            "safe_to_skip": [{"path": f"skip_{i}.lock"} for i in range(skip_files)],
        },
    }


class TestOverviewAndBudget(unittest.TestCase):
    def test_concise_10sec_overview_passes_with_flexible_heading(self) -> None:
        md = "\n".join([
            "## 全体像",
            "期限切れ JWT で再ログインへ無限リダイレクトしていた認証不具合を修正する PR です。",
            "- 従来: 期限切れエラーをすべて `302` へ流し、リフレッシュ失効後もループしていた",
            "- 変更後: サーバー側で 1 回だけ再取得を試み、失敗時は即 `401` でセッションを終了する",
        ])
        res = linter.lint_pr_briefing(text=md, size="S")
        self.assertEqual(res["status"], "PASS")
        self.assertEqual(res["mode"], "default")
        self.assertEqual(res["metrics"]["overview_lines"], 3)

    def test_overview_tightened_line_and_char_thresholds(self) -> None:
        # 6 non-empty lines -> WARN (>5, <=8)
        six_lines = "## 全体像\n" + "\n".join(f"- 要点 {i} の挙動を変更しています。" for i in range(1, 7))
        res_warn = linter.lint_pr_briefing(text=six_lines, size="S")
        self.assertIn("BR002_OVERVIEW_LENGTH", _rules_by_sev(res_warn, "warn"))
        self.assertNotIn("BR002_OVERVIEW_LENGTH", _rules_by_sev(res_warn, "fail"))

        # 9 non-empty lines -> FAIL (>8)
        nine_lines = "## 全体像\n" + "\n".join(f"- 要点 {i} の挙動を変更しています。" for i in range(1, 10))
        res_fail = linter.lint_pr_briefing(text=nine_lines, size="S")
        self.assertIn("BR002_OVERVIEW_LENGTH", _rules_by_sev(res_fail, "fail"))

        # <30 substance chars -> WARN
        too_short = "## 全体像\n少し直しました。\n"
        res_short = linter.lint_pr_briefing(text=too_short, size="S")
        self.assertIn("BR002_OVERVIEW_LENGTH", _rules_by_sev(res_short, "warn"))

        # >300 JP chars -> WARN, >500 JP chars -> FAIL
        char_warn = "## 全体像\n" + ("あ" * 320)
        res_cwarn = linter.lint_pr_briefing(text=char_warn, size="S")
        self.assertIn("BR002_OVERVIEW_LENGTH", _rules_by_sev(res_cwarn, "warn"))

        char_fail = "## 全体像\n" + ("あ" * 520)
        res_cfail = linter.lint_pr_briefing(text=char_fail, size="S")
        self.assertIn("BR002_OVERVIEW_LENGTH", _rules_by_sev(res_cfail, "fail"))

    def test_extend_mode_allows_1line_reader_calibration_without_penalizing_height(self) -> None:
        md = "\n".join([
            "## 全体像",
            "> 解説調整: PERSONAL_MEMORY.md 基準（既知スキップ・類推元: TypeScript｜詳細解説: Go 並行処理）",
            "認証トークン検証を定数時間比較へ切り替える PR です。",
            "- 従来: 通常の文字列比較でタイミング差が生じる実装でした",
            "- 変更後: `hmac.compare_digest` による定数時間比較へ改めています",
            "- 対象: `src/auth/token.py` と単体テスト 2 件のみです",
            "- 影響: 正常系・異常系の戻り値仕様は変わりません",
        ])
        # 5 actual overview lines + 1 calibration callout -> PASS in extend mode!
        res_extend = linter.lint_pr_briefing(text=md, size="S", mode="extend")
        self.assertEqual(res_extend["metrics"]["overview_lines"], 5)
        self.assertNotIn("BR002_OVERVIEW_LENGTH", _rules_by_sev(res_extend, "warn"))
        self.assertNotIn("BR002_OVERVIEW_LENGTH", _rules_by_sev(res_extend, "fail"))

        # In default mode, the same 6th line IS counted -> WARN (>5 lines)
        res_default = linter.lint_pr_briefing(text=md, size="S", mode="default")
        self.assertEqual(res_default["metrics"]["overview_lines"], 6)
        self.assertIn("BR002_OVERVIEW_LENGTH", _rules_by_sev(res_default, "warn"))

    def test_mermaid_inside_overview_stops_overview_extraction(self) -> None:
        md = "\n".join([
            "## 全体像",
            "注文確定時の処理を非同期キュー経由へ切り替える PR です。",
            "- 従来: 同期 HTTP 送信を行っていました",
            "- 変更後: Outbox テーブルへ書き込んでワーカーが配送します",
            "",
            "```mermaid",
            "flowchart LR",
            '  a["API"] --> b["Outbox"]',
            "```",
            "図のとおり API は DB 書き込みまでで応答を返します。",
            "",
            "### 最初に見る箇所（Must-Read）",
            "1. `src/order.py`: トランザクション書き込み",
        ])
        triage = _make_triage(size="M", must_read=["src/order.py"], skip_files=0, effective_lines=60)
        res = linter.lint_pr_briefing(text=md, size="M", triage_data=triage)
        self.assertEqual(res["metrics"]["overview_lines"], 3)
        self.assertEqual(res["status"], "PASS")


class TestSizeSRules(unittest.TestCase):
    def test_size_s_default_allows_details_but_forbids_mermaid_table_scope(self) -> None:
        md_ok = "\n".join([
            "## 全体像",
            "日付フォーマット関数で `None` 入力時に例外が出ていた不具合を修正する PR です。",
            "",
            "## 主な変更と確認ポイント",
            "- `src/date_format.py`: `None` の場合は既定値を返す分岐を追加しています",
            "",
            "<details>",
            "<summary>検証コマンド詳細</summary>",
            "",
            "- `python3 -m unittest discover -s tests` 通過を確認しています",
            "</details>",
        ])
        res_ok = linter.lint_pr_briefing(text=md_ok, size="S", mode="default")
        self.assertEqual(res_ok["status"], "PASS")

        md_bad = "\n".join([
            "## 全体像",
            "日付フォーマット関数で `None` 入力時に例外が出ていた不具合を修正する PR です。",
            "",
            "> 🎯 Scope: 2ファイル (14行)",
            "",
            "| A | B |",
            "|---|---|",
            "| 1 | 2 |",
            "",
            "```mermaid",
            "flowchart LR",
            '  a["A"] --> b["B"]',
            "```",
        ])
        res_bad = linter.lint_pr_briefing(text=md_bad, size="S", mode="default")
        br003 = [f for f in res_bad["findings"] if f["rule_id"] == "BR003_SIZE_S_OVERKILL"]
        self.assertGreaterEqual(len(br003), 3)

    def test_size_s_extend_allows_deep_dive_sections_tables_and_valid_mermaid(self) -> None:
        md = "\n".join([
            "## 全体像",
            "> 解説調整: PERSONAL_MEMORY.md 基準（既知: Python基礎｜詳細: セキュリティ比較）",
            "トークン照合を定数時間比較 `hmac.compare_digest` へ変更する PR です。",
            "",
            "## 詳細解説: 設計判断・トレードオフと採用基準",
            "文字列の `==` 比較は先頭不一致で早期終了するため、処理時間の差から署名を推測される恐れがあります。",
            "",
            "| 方式 | タイミング攻撃耐性 | 実装コスト |",
            "|---|---|---|",
            "| `hmac.compare_digest` | ◎ 一定時間で比較 | ◎ 標準ライブラリ 1 行 |",
            "| 通常の `==` 比較 | × 早期終了で漏洩リスク | ◎ 既存のまま |",
            "",
            "```mermaid",
            "flowchart LR",
            '  req["署名検証要求"] --> cmp["定数時間比較"]',
            "```",
            "すべてのバイトを比較し終えてから真偽を返します。",
            "",
            "<details>",
            "<summary>補足: 適用すべき他箇所</summary>",
            "",
            "Webhook 署名や API キー照合にも同じ手法を使います。",
            "</details>",
        ])
        res = linter.lint_pr_briefing(text=md, size="S", mode="extend")
        self.assertEqual(res["status"], "PASS", msg=res["findings"])

        # Size S extend STILL enforces BR007 node limit (>8 -> FAIL).
        too_many_nodes = "\n".join([
            "## 全体像",
            "小規模 PR に対する拡張解説ですが図のノードが多すぎるケースです。",
            "",
            "```mermaid",
            "flowchart LR",
            '  n1["N1"] --> n2["N2"] --> n3["N3"] --> n4["N4"] --> n5["N5"]',
            '  n5 --> n6["N6"] --> n7["N7"] --> n8["N8"] --> n9["N9"]',
            "```",
        ])
        res_nodes = linter.lint_pr_briefing(text=too_many_nodes, size="S", mode="extend")
        self.assertIn("BR007_MERMAID_NODE_LIMIT", _rules_by_sev(res_nodes, "fail"))


class TestScopeBannerConditional(unittest.TestCase):
    def test_noise_free_small_size_m_does_not_require_scope_banner(self) -> None:
        md = "\n".join([
            "## 全体像",
            "セッションの最大有効期限を 24 時間の上限で制限し、期限超過時は 401 を返す変更です。",
            "",
            "### 最初に見る箇所（Must-Read）",
            "1. `src/session/ttl_policy.py`: 有効期限の上限判定",
        ])
        triage = _make_triage(size="M", must_read=["src/session/ttl_policy.py"], skip_files=0, effective_lines=70)
        res = linter.lint_pr_briefing(text=md, size="M", triage_data=triage)
        self.assertEqual(res["status"], "PASS", msg=res["findings"])

    def test_size_m_with_skip_files_or_large_effective_lines_requires_scope(self) -> None:
        md_no_scope = "\n".join([
            "## 全体像",
            "入力検証パッケージの導入とロックファイル更新を含む変更の概要をわかりやすく説明します。",
            "",
            "### 最初に見る箇所（Must-Read）",
            "1. `src/core.py`: バリデーション処理",
            "",
            "<details><summary>Safe-to-Skip</summary>",
            "- `uv.lock`",
            "</details>",
        ])
        triage_skip = _make_triage(size="M", must_read=["src/core.py"], skip_files=2, effective_lines=60)
        res_skip = linter.lint_pr_briefing(text=md_no_scope, size="M", triage_data=triage_skip)
        self.assertIn("BR004_MISSING_SCOPE_SUMMARY", _rules_by_sev(res_skip, "fail"))

        triage_large_m = _make_triage(size="M", must_read=["src/core.py"], skip_files=0, effective_lines=160)
        res_large = linter.lint_pr_briefing(text=md_no_scope, size="M", triage_data=triage_large_m)
        self.assertIn("BR004_MISSING_SCOPE_SUMMARY", _rules_by_sev(res_large, "fail"))

        # Concise text-only `> [Scope] ...` format passes cleanly!
        md_text_scope = "\n".join([
            "## 全体像",
            "入力検証パッケージの導入とロックファイル更新を含む変更の概要をわかりやすく説明します。",
            "",
            "> [Scope] 見る箇所 1ファイル (60行・約3分) ｜ 除外 2ファイル (2,000行)",
            "",
            "### 最初に見る箇所（Must-Read）",
            "1. `src/core.py`: バリデーション処理",
            "",
            "<details><summary>[SKIP] Safe-to-Skip</summary>",
            "- `uv.lock`",
            "</details>",
        ])
        res_text_ok = linter.lint_pr_briefing(
            text=md_text_scope, size="M", triage_data=triage_skip, badge_mode="text"
        )
        self.assertEqual(res_text_ok["status"], "PASS", msg=res_text_ok["findings"])

    def test_size_l_always_requires_scope_banner(self) -> None:
        md = "\n".join([
            "## 全体像",
            "複数レイヤーにまたがる非同期ワーカー導入の概要です。",
            "",
            "### 最初に見る箇所（Must-Read）",
            "1. `src/worker.py`: 配送ワーカー本体",
        ])
        triage = _make_triage(size="L", must_read=["src/worker.py"], skip_files=0, effective_lines=350)
        res = linter.lint_pr_briefing(text=md, size="L", triage_data=triage)
        self.assertIn("BR004_MISSING_SCOPE_SUMMARY", _rules_by_sev(res, "fail"))


class TestMermaidLimitsAndCaptions(unittest.TestCase):
    def _small_flow(self, n: int = 3) -> str:
        edges = " --> ".join(f'n{i}["Node{i}"]' for i in range(1, n + 1))
        return f"```mermaid\nflowchart LR\n  {edges}\n```"

    def test_br007_diagram_count_default_vs_extend(self) -> None:
        base = "## 全体像\n認証フローと状態遷移の制御境界を整理して更新する PR の解説です。\n\n"
        one_diag = base + self._small_flow(3) + "\n1文キャプションです。\n"
        two_diag = one_diag + "\n## 補足図\n2枚目のキャプションです。\n" + self._small_flow(3) + "\n"
        three_diag = two_diag + "\n## 追加図\n3枚目のキャプションです。\n" + self._small_flow(3) + "\n"
        four_diag = three_diag + "\n## さらに図\n4枚目のキャプションです。\n" + self._small_flow(3) + "\n"

        # Default: 1 PASS, 2 WARN, 3 FAIL
        self.assertEqual(linter.lint_pr_briefing(text=one_diag, size="M")["status"], "PASS")
        res_2_def = linter.lint_pr_briefing(text=two_diag, size="M", mode="default")
        self.assertIn("BR007_MERMAID_NODE_LIMIT", _rules_by_sev(res_2_def, "warn"))
        self.assertNotIn("BR007_MERMAID_NODE_LIMIT", _rules_by_sev(res_2_def, "fail"))
        res_3_def = linter.lint_pr_briefing(text=three_diag, size="M", mode="default")
        self.assertIn("BR007_MERMAID_NODE_LIMIT", _rules_by_sev(res_3_def, "fail"))

        # Extend: 3 PASS, 4 FAIL
        res_3_ext = linter.lint_pr_briefing(text=three_diag, size="M", mode="extend")
        self.assertEqual(res_3_ext["status"], "PASS", msg=res_3_ext["findings"])
        res_4_ext = linter.lint_pr_briefing(text=four_diag, size="M", mode="extend")
        self.assertIn("BR007_MERMAID_NODE_LIMIT", _rules_by_sev(res_4_ext, "fail"))

    def test_br007_pie_deprecated_and_node_limits(self) -> None:
        md_pie = "\n".join([
            "## 全体像",
            "差分内訳を円グラフで表示する旧スタイルの警告動作を確認するテストです。",
            "",
            "```mermaid",
            "pie showData",
            '  "Must-Read" : 100',
            '  "Safe-to-Skip" : 900',
            "```",
            "大部分がロックファイル差分です。",
        ])
        res_pie = linter.lint_pr_briefing(text=md_pie, size="M")
        self.assertIn("BR007_MERMAID_NODE_LIMIT", _rules_by_sev(res_pie, "warn"))

        md_6 = "## 全体像\n6ノード構成のフロー図が警告なしで通過するかを確認するテスト用サマリーです。\n\n" + self._small_flow(6) + "\nキャプション。\n"
        md_7 = "## 全体像\n7ノード構成のフロー図が警告になるかを確認するテスト用サマリーです。\n\n" + self._small_flow(7) + "\nキャプション。\n"
        md_9 = "## 全体像\n9ノード構成のフロー図がエラーになるかを確認するテスト用サマリーです。\n\n" + self._small_flow(9) + "\nキャプション。\n"

        self.assertEqual(linter.lint_pr_briefing(text=md_6, size="M")["status"], "PASS")
        self.assertIn("BR007_MERMAID_NODE_LIMIT", _rules_by_sev(linter.lint_pr_briefing(text=md_7, size="M"), "warn"))
        self.assertIn("BR007_MERMAID_NODE_LIMIT", _rules_by_sev(linter.lint_pr_briefing(text=md_9, size="M"), "fail"))

    def test_br010_single_caption_passes_including_inside_details(self) -> None:
        md_with_details_caption = "\n".join([
            "## 全体像",
            "注文確定イベントの非同期配送を追加する PR の要約です。",
            "",
            "## 補足",
            "<details>",
            "<summary>補足図解</summary>",
            "",
            "配送失敗時は指数バックオフで再試行します。",
            "",
            "```mermaid",
            "flowchart LR",
            '  a["Worker"] --> b["Retry"]',
            "```",
            "</details>",
        ])
        res_ok = linter.lint_pr_briefing(text=md_with_details_caption, size="M")
        self.assertNotIn("BR010_MERMAID_WITHOUT_PROSE", _rules_by_sev(res_ok, "warn"))

        md_bare_section = "\n".join([
            "## 全体像",
            "注文確定イベントの非同期配送を追加する PR の要約です。",
            "",
            "## 仕組み",
            "```mermaid",
            "flowchart LR",
            '  a["Worker"] --> b["Retry"]',
            "```",
        ])
        res_warn = linter.lint_pr_briefing(text=md_bare_section, size="M")
        self.assertIn("BR010_MERMAID_WITHOUT_PROSE", _rules_by_sev(res_warn, "warn"))


class TestReadingGuideCoverageAndBR015(unittest.TestCase):
    def test_br012_numbered_list_plus_details_progressive_disclosure(self) -> None:
        triage = _make_triage(
            size="M",
            must_read=["src/types.py", "src/core.py", "src/api.py", "src/extra.py"],
            skim=["tests/test_core.py"],
            skip_files=1,
            effective_lines=120,
        )
        # Top 2 must_read outside <details>, remaining 2 inside <details> -> PASS!
        md_ok = "\n".join([
            "## 全体像",
            "認証処理の入力検証境界を追加し、不正トークンを早期に弾く変更の全体像です。",
            "",
            "> 🎯 Scope: 見る箇所 4ファイル (120行・約5分) ｜ 除外 1ファイル (500行)",
            "",
            "### 最初に見る箇所（Must-Read）",
            "1. `src/types.py`（L1–20）: リクエスト型定義",
            "2. `src/core.py`（L10–45）: 検証ロジック本体",
            "",
            "<details>",
            "<summary>その他のファイル（Must-Read 残2件 / Skim 1件 / Safe-to-Skip 1件）</summary>",
            "",
            "- `src/api.py`: ハンドラ結線",
            "- `src/extra.py`: 補助設定",
            "- `tests/test_core.py`: 単体テスト",
            "- `uv.lock`: 自動更新",
            "</details>",
        ])
        res_ok = linter.lint_pr_briefing(text=md_ok, size="M", triage_data=triage)
        self.assertEqual(res_ok["status"], "PASS", msg=res_ok["findings"])

        # All must_read hidden inside <details> (nothing outside) -> FAIL!
        md_all_hidden = "\n".join([
            "## 全体像",
            "認証処理の入力検証境界を追加し、不正トークンを早期に弾く変更の全体像です。",
            "",
            "> 🎯 Scope: 見る箇所 4ファイル (120行・約5分) ｜ 除外 1ファイル (500行)",
            "",
            "<details>",
            "<summary>全ファイル一覧</summary>",
            "",
            "- `src/types.py`",
            "- `src/core.py`",
            "- `src/api.py`",
            "- `src/extra.py`",
            "</details>",
        ])
        res_hidden = linter.lint_pr_briefing(text=md_all_hidden, size="M", triage_data=triage)
        self.assertIn("BR012_READING_GUIDE_COVERAGE", _rules_by_sev(res_hidden, "fail"))

        # Missing one must_read completely -> FAIL!
        md_missing = md_ok.replace("- `src/extra.py`: 補助設定\n", "")
        res_missing = linter.lint_pr_briefing(text=md_missing, size="M", triage_data=triage)
        self.assertIn("BR012_READING_GUIDE_COVERAGE", _rules_by_sev(res_missing, "fail"))

    def test_br012_alphabetical_numbered_list_with_test_first_warns(self) -> None:
        triage = _make_triage(
            size="M",
            must_read=["src/b_core.py", "src/c_api.py", "src/d_routes.py"],
            skim=["a_tests/test_core.py"],
            skip_files=0,
            effective_lines=90,
        )
        md = "\n".join([
            "## 全体像",
            "テストファイルがコアロジックより前に並ぶアルファベット順リストの警告検証です。",
            "",
            "### 最初に見る箇所（Must-Read）",
            "1. `a_tests/test_core.py`: テスト",
            "2. `src/b_core.py`: コア",
            "3. `src/c_api.py`: API",
            "4. `src/d_routes.py`: ルート",
        ])
        res = linter.lint_pr_briefing(text=md, size="M", triage_data=triage)
        self.assertIn("BR012_READING_GUIDE_COVERAGE", _rules_by_sev(res, "warn"))

    def test_br014_scope_badge_mix_and_new_target_heading(self) -> None:
        md_ok = "\n".join([
            "## 全体像",
            "最初に見る箇所の見出しにターゲット絵文字を使う場合の通過テストです。",
            "",
            "### 🎯 最初に見る箇所（Must-Read）",
            "1. `src/core.py`: コアロジック",
        ])
        res_ok = linter.lint_pr_briefing(text=md_ok, size="M")
        self.assertEqual(res_ok["status"], "PASS", msg=res_ok["findings"])

        md_mix = "\n".join([
            "## 全体像",
            "テキスト形式の Scope と絵文字バッジを混在させたときのエラー検証です。",
            "",
            "> [Scope] 見る箇所 1ファイル (40行)",
            "",
            "- `src/core.py` 🧠 Must-Read",
        ])
        res_mix = linter.lint_pr_briefing(text=md_mix, size="M", badge_mode="auto")
        self.assertIn("BR014_EMOJI_HYGIENE", _rules_by_sev(res_mix, "fail"))

    def test_br012_xl_chunk_toc_outside_details_passes(self) -> None:
        triage = _make_triage(
            size="XL",
            must_read=["db/001.sql", "domain/order.py", "api/routes.py"],
            skip_files=0,
            effective_lines=700,
        )
        md_xl = "\n".join([
            "## 全体像",
            "注文処理全体を非同期 Outbox 構成へ刷新する大規模 PR です。",
            "",
            "> 🎯 Scope: 見る箇所 3領域 (700行・約30分)",
            "",
            "### チャンク目次",
            "1. Chunk 1: DB 契約とスキーマ（目安 10分）",
            "2. Chunk 2: ドメインと API 結線（目安 20分）",
            "",
            "<details>",
            "<summary>Chunk 1 詳細</summary>",
            "- `db/001.sql`: テーブル定義",
            "</details>",
            "<details>",
            "<summary>Chunk 2 詳細</summary>",
            "- `domain/order.py`: 注文発行",
            "- `api/routes.py`: ルート結線",
            "</details>",
        ])
        res = linter.lint_pr_briefing(text=md_xl, size="XL", triage_data=triage)
        self.assertEqual(res["status"], "PASS", msg=res["findings"])

    def test_br015_narrowed_to_generic_ai_classification_labels(self) -> None:
        md_allowed = "\n".join([
            "## 全体像",
            "非同期イベント配送とクイズ確認を含む詳細解説のテストです。",
            "",
            "- **Transactional Outbox**: 注文保存とイベント記録を同一 DB トランザクションへまとめ、外部送信の不整合を防ぎます。",
            "- **Q1**: リフレッシュ試行回数の上限を 1 回に制限しているのはなぜですか？",
            "- 従来: 同期的に HTTP 送信していた",
        ])
        res_ok = linter.lint_pr_briefing(text=md_allowed, size="S", mode="extend")
        self.assertNotIn("BR015_CLASSIFICATION_BOLD_LABEL", _rules_by_sev(res_ok, "fail"))

        for bad_label in ("変更点", "改善点", "メリット", "デメリット", "利点", "欠点", "注意点", "まとめ", "要約", "解説", "リスク"):
            md_bad = f"## 全体像\n概要文を十分に書きます。\n\n- **{bad_label}**: 説明文です。\n"
            res_bad = linter.lint_pr_briefing(text=md_bad, size="S", mode="extend")
            self.assertIn(
                "BR015_CLASSIFICATION_BOLD_LABEL",
                _rules_by_sev(res_bad, "fail"),
                msg=f"Expected BR015 fail for label: {bad_label}",
            )


class TestYomiyasuAndCliIntegration(unittest.TestCase):
    def test_standard_headings_registered_for_yomiyasu(self) -> None:
        for heading in (
            "## 全体像",
            "### 最初に見る箇所（Must-Read）",
            "### 要注意",
            "## 詳細解説: 実装の意図と言語・FWイディオム",
            "## 詳細解説: 設計判断・トレードオフと採用基準",
            "## 詳細解説: セキュリティ・安全性対策と適用場面",
            "## 理解度チェック",
        ):
            self.assertTrue(
                linter._is_standard_briefing_heading(heading),
                msg=f"Expected standard heading match for: {heading}",
            )

    def test_yomiyasu_integration_selects_reader_by_mode(self) -> None:
        captured_cmds: list[list[str]] = []

        def fake_run(cmd, **_kwargs):
            captured_cmds.append(list(cmd))
            payload = {
                "findings": [
                    {
                        "rule": "metaphor_label",
                        "severity": "info",
                        "line": 4,
                        "snippet": "## 詳細解説: 実装の意図と言語・FWイディオム",
                        "message": "heading check",
                    }
                ]
            }
            return subprocess.CompletedProcess(cmd, 0, stdout=json.dumps(payload), stderr="")

        md = "\n".join([
            "## 全体像",
            "認証トークン更新ロジックを刷新する PR の解説です。",
            "",
            "## 詳細解説: 実装の意図と言語・FWイディオム",
            "定数時間比較を使う理由を説明します。",
        ])
        with mock.patch.object(linter, "_find_yomiyasu_lint", return_value=Path("/fake/yomiyasu_lint.py")):
            with mock.patch.object(linter.subprocess, "run", side_effect=fake_run):
                res_def = linter.lint_pr_briefing(text=md, size="S", mode="default", use_yomiyasu=True)
                res_ext = linter.lint_pr_briefing(text=md, size="S", mode="extend", use_yomiyasu=True)

        self.assertEqual(res_def["yomiyasu_lint"]["reader"], "expert")
        self.assertEqual(res_ext["yomiyasu_lint"]["reader"], "informed")
        self.assertIn("expert", captured_cmds[0])
        self.assertIn("informed", captured_cmds[1])
        # Standard extend heading metaphor_label must be filtered out
        self.assertEqual(res_ext["yomiyasu_lint"]["filtered_count"], 1)
        self.assertEqual(res_ext["yomiyasu_lint"]["integrated_count"], 0)

    def test_cli_mode_flag_and_refreshed_sample_pass(self) -> None:
        sample = "\n".join([
            "## 全体像",
            "期限切れ JWT で再ログインへ無限リダイレクトしていた認証不具合を修正する PR です。",
            "- 従来: 期限切れエラーをすべて `302` へ流し、リフレッシュ失効後もループしていた",
            "- 変更後: サーバー側で 1 回だけ再取得を試み、失敗時は即 `401` でセッションを終了する",
            "",
            "> 🎯 Scope: 見る箇所 3ファイル (140行・約5分) ｜ 除外 9ファイル (2,620行) ｜ 依存追加: `pydantic`（入力検証）",
            "",
            "```mermaid",
            "flowchart LR",
            '  req["API要求 (期限切れJWT)"] --> auth["Bearer検証 (pydantic)"]',
            '  auth -->|"初回のみ"| ref["1回再取得"]',
            '  ref -->|"成功"| ok["200 OK 継続"]',
            '  ref -->|"失敗/上限超過"| ng["401 終了 (旧: 302ループ)"]',
            "  classDef added fill:#dcfce7,stroke:#16a34a,stroke-width:2px,color:#000",
            "  classDef modified fill:#fef9c3,stroke:#ca8a04,stroke-width:2px,color:#000",
            "  classDef base fill:#f3f4f6,stroke:#6b7280,stroke-width:1px,color:#000",
            "  class req,ok base",
            "  class auth modified",
            "  class ref,ng added",
            "```",
            "不正入力はストア照会前に `pydantic` が `400` で弾き、同一リクエスト内は `refresh_attempted` フラグで再試行を 1 回に制限します。",
            "",
            "### 最初に見る箇所（Must-Read）",
            "1. `src/types/auth_schema.py`（L10–28）: `RefreshRequest` の入力検証定義",
            "2. `src/domain/token_verifier.py`（L18–52）: 1 回上限リフレッシュ制御（※L53–94 は定型ラッパーのため流し読み可）",
            "3. `src/api/auth_middleware.py`（L24–60）: 失敗時 `401` 返却分岐",
            "",
            "### 要注意",
            "- PR 説明文には「Redis TTL 短縮」とあるが、実差分には未含（別 PR 切り出しか要確認）",
            "",
            "<details><summary>その他のファイル・検証状況（Skim 2件 / Safe-to-Skip 7件）</summary>",
            "",
            "- `uv.lock`: 自動更新",
            "</details>",
        ])
        triage = _make_triage(
            size="M",
            must_read=[
                "src/types/auth_schema.py",
                "src/domain/token_verifier.py",
                "src/api/auth_middleware.py",
            ],
            skim=["src/api/routes.py", "tests/test_auth_refresh.py"],
            skip_files=7,
            effective_lines=210,
            deps_added=["pydantic"],
        )
        with tempfile.TemporaryDirectory() as tmp:
            md_path = Path(tmp) / "briefing.md"
            triage_path = Path(tmp) / "triage.json"
            md_path.write_text(sample, encoding="utf-8")
            triage_path.write_text(json.dumps(triage), encoding="utf-8")

            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "pr_briefing_lint.py"),
                    str(md_path),
                    "--mode",
                    "default",
                    "--triage-json",
                    str(triage_path),
                    "--fail-on",
                    "warn",
                    "--json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stdout + proc.stderr)
            out = json.loads(proc.stdout)
            self.assertEqual(out["status"], "PASS")
            self.assertEqual(out["mode"], "default")
            self.assertEqual(out["counts"], {"fail": 0, "warn": 0, "info": 0})

            bad_mode = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "pr_briefing_lint.py"),
                    str(md_path),
                    "--size",
                    "M",
                    "--mode",
                    "invalid",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(bad_mode.returncode, 2)


if __name__ == "__main__":
    unittest.main()
