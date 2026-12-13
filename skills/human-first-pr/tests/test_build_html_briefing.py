#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unit tests for skills/human-first-pr/scripts/build_html_briefing.py."""

from __future__ import annotations

import base64
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from typing import Any, Dict, List

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

import build_html_briefing as bhb  # noqa: E402

SCRIPT_PATH = SCRIPTS_DIR / "build_html_briefing.py"

# Minimal valid 1x1 transparent PNG
TINY_PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg=="
)


def make_sample_diff(giant_skip_lines: int = 0) -> str:
    parts = [
        """diff --git a/src/auth.py b/src/auth.py
index 1111111..2222222 100644
--- a/src/auth.py
+++ b/src/auth.py
@@ -10,6 +10,12 @@ def verify(req):
     token = req.get("token")
-    if not token:
-        return redirect("/login")
+    if req is None:
+        return None
+    if not isinstance(token, str):
+        return None
+    if is_expired(token):
+        return refresh_once(req)
     return allow(token)
diff --git a/tests/test_auth.py b/tests/test_auth.py
index 3333333..4444444 100644
--- a/tests/test_auth.py
+++ b/tests/test_auth.py
@@ -1,3 +1,6 @@
 def test_valid():
     assert True
+
+def test_expired_returns_401():
+    assert verify({"token": "old"}) == 401
"""
    ]
    if giant_skip_lines > 0:
        skip_body = "\n".join(f"+pkg-{i}=1.0.{i}" for i in range(giant_skip_lines))
        parts.append(
            f"""diff --git a/uv.lock b/uv.lock
index 5555555..6666666 100644
--- a/uv.lock
+++ b/uv.lock
@@ -1,1 +1,{giant_skip_lines + 1} @@
 version = 1
{skip_body}
"""
        )
    else:
        parts.append(
            """diff --git a/uv.lock b/uv.lock
index 5555555..6666666 100644
--- a/uv.lock
+++ b/uv.lock
@@ -1,2 +1,4 @@
 version = 1
+pydantic = "2.9.0"
+annotated-types = "0.7.0"
"""
        )
    return "".join(parts)


def make_sample_triage(giant_skip_lines: int = 0) -> Dict[str, Any]:
    skip_added = giant_skip_lines if giant_skip_lines > 0 else 2
    return {
        "schema_version": 1,
        "meta": {"source_type": "git", "repo_root": None},
        "summary": {
            "total_files": 3,
            "total_added": 9 + skip_added,
            "total_deleted": 2,
            "total_lines": 11 + skip_added,
            "effective_files": 2,
            "effective_lines": 11,
            "must_read_files": 1,
            "must_read_lines": 8,
            "skim_files": 1,
            "skim_lines": 3,
            "safe_to_skip_files": 1,
            "safe_to_skip_lines": skip_added,
            "noise_ratio_pct": round((skip_added / (11 + skip_added)) * 100, 1),
            "provisional_size": "M",
            "estimated_review_minutes": {"min": 3, "max": 5},
        },
        "warnings": [],
        "dependencies": [
            {
                "manifest": "pyproject.toml",
                "added": [{"name": "pydantic", "version": "^2.9.0"}],
                "updated": [],
                "removed": [],
                "non_dependency_changes": [],
            }
        ],
        "files": {
            "must_read": [
                {
                    "path": "src/auth.py",
                    "status": "M",
                    "added": 6,
                    "deleted": 2,
                    "is_binary": False,
                    "layer": "api",
                    "reason": "risk_path",
                    "is_risk_path": True,
                    "flags": ["boilerplate_heavy"],
                }
            ],
            "skim": [
                {
                    "path": "tests/test_auth.py",
                    "status": "M",
                    "added": 3,
                    "deleted": 0,
                    "is_binary": False,
                    "layer": "tests",
                    "reason": "test_file",
                    "is_risk_path": False,
                    "flags": [],
                }
            ],
            "safe_to_skip": [
                {
                    "path": "uv.lock",
                    "status": "M",
                    "added": skip_added,
                    "deleted": 0,
                    "is_binary": False,
                    "layer": "config",
                    "reason": "lockfile",
                    "is_risk_path": False,
                    "flags": [],
                }
            ],
        },
    }


def make_standard_briefing() -> Dict[str, Any]:
    return {
        "schema_version": 1,
        "mode": "standard",
        "badge_mode": "emoji",
        "title": "認証ミドルウェアの無限リダイレクト修正",
        "pr_meta": {
            "label": "PR #234",
            "url": "https://github.com/example/repo/pull/234",
            "base_ref": "main",
            "head_ref": "fix/auth-loop",
            "size": "M",
        },
        "overview": {
            "tldr_headline": "期限切れトークンの再取得を1回上限にし無限ループを解消",
            "before_after": {
                "before": "期限切れ時に毎回 `302` へ流しループしていた",
                "after": "初回のみ再取得し失敗時は即 `401` で終了する",
            },
            "tldr_bullets": [
                "トークン再取得を `refresh_once` の1回のみへ制限",
                "失効・上限超過時はリダイレクトせず終了",
            ],
            "hero_visual_id": "vis-flow",
            "dependencies": [
                {
                    "name": "pydantic",
                    "change": "added",
                    "version": "^2.9.0",
                    "rationale": "入力境界の型検証を宣言的に行うため",
                }
            ],
            "tradeoff_table": {
                "caption": "ループ抑止方式の比較",
                "headers": ["方式", "確実性", "採用"],
                "rows": [
                    ["サーバー1回制限", "◎", "採用"],
                    ["クライアント再試行のみ", "△", "不採用"],
                ],
            },
        },
        "visuals": [
            {
                "id": "vis-flow",
                "section": "overview",
                "kind": "diagram",
                "title": "認証フローの比較",
                "caption": "期限切れ時に1回だけ再取得し、失敗時は401で止めます。",
                "format": "flow_spec",
                "content": {
                    "groups": [
                        {
                            "id": "before",
                            "title": "Before: 従来",
                            "tone": "muted",
                            "nodes": [
                                {"id": "b1", "label": "期限切れJWT", "tone": "base"},
                                {"id": "b2", "label": "302ループ", "tone": "risk"},
                            ],
                            "edges": [{"from": "b1", "to": "b2", "label": "毎回失敗"}],
                        },
                        {
                            "id": "after",
                            "title": "After: 変更後",
                            "tone": "accent",
                            "nodes": [
                                {
                                    "id": "a1",
                                    "label": "期限判定",
                                    "tone": "modified",
                                    "file": "src/auth.py",
                                    "lines": "9-10",
                                },
                                {
                                    "id": "a2",
                                    "label": "1回のみ再取得",
                                    "tone": "added",
                                    "file": "src/auth.py",
                                    "lines": "10",
                                },
                            ],
                            "edges": [{"from": "a1", "to": "a2", "label": "初回のみ"}],
                        },
                    ]
                },
                "refs": [{"label": "核となる分岐", "file": "src/auth.py", "lines": "9-10"}],
            },
            {
                "id": "vis-seq",
                "section": "overview",
                "kind": "diagram",
                "title": "時系列シーケンス",
                "caption": "トークン再取得の1往復シーケンスです。",
                "format": "sequence_spec",
                "content": {
                    "participants": [
                        {"id": "cli", "label": "Client"},
                        {"id": "auth", "label": "verify()", "file": "src/auth.py", "lines": "1-11"},
                    ],
                    "messages": [
                        {"from": "cli", "to": "auth", "label": "期限切れトークン送信", "style": "solid"},
                        {
                            "from": "auth",
                            "to": "auth",
                            "label": "refresh_once 実行",
                            "tone": "added",
                            "file": "src/auth.py",
                            "lines": "9-10",
                        },
                        {"from": "auth", "to": "cli", "label": "401 返却", "style": "dashed", "tone": "risk"},
                    ],
                },
            },
        ],
        "cautions": [
            {
                "severity": "warn",
                "category": "pr_gap",
                "title": "PR説明文の Redis TTL 短縮は未含",
                "body": "実差分に TTL 変更が含まれていないため作成者へ確認が必要です。",
                "refs": [{"file": "src/auth.py", "lines": "9-10"}],
            }
        ],
        "files": [
            {
                "path": "src/auth.py",
                "triage": "must_read",
                "reading_note": "L14-15 の期限判定と1回上限再取得が中核です。",
                "boilerplate_lines": "5-8",
                "cards": [
                    {
                        "title": "期限切れ時に1回だけ再取得へ分岐",
                        "kind": "change",
                        "lines": "9-10",
                        "body": "旧来の `/login` リダイレクトを止め、`refresh_once(req)` へ委譲します。<script>evil()</script>",
                        "extra_refs": [
                            {"label": "対応テスト", "file": "tests/test_auth.py", "lines": "5-6"}
                        ],
                    }
                ],
            },
            {
                "path": "tests/test_auth.py",
                "triage": "skim",
                "reading_note": "401 返却テストを追加。",
                "cards": [
                    {
                        "title": "期限切れトークンの回帰テスト",
                        "kind": "change",
                        "lines": "5-6",
                        "body": "期限切れ入力に対して `401` が返ることを検証します。",
                    }
                ],
            },
        ],
    }


def make_extend_briefing() -> Dict[str, Any]:
    data = make_standard_briefing()
    data["mode"] = "extend"
    data["personalization"] = {
        "memory_loaded": True,
        "reader_profile_summary": "TypeScript 熟練 (L4) / Python 初学 (L1)",
        "skipped_known_topics": ["HTTP 401 vs 302 の基本"],
    }
    data["files"][0]["cards"] = [
        {
            "title": "isinstance による実行時型ガード",
            "kind": "lang_idiom",
            "origin": "language",
            "is_review": True,
            "lines": "7-8",
            "body": "Python は実行時に型を強制しないため、`isinstance(token, str)` で明示的に型を絞ります。",
            "extend_details": {
                "pitfalls": "`bool` は `int` のサブクラスなので `isinstance(True, int)` が True になる罠に注意。",
                "pros_cons": "Pros: 境界で早期失敗できる / Cons: 内部関数まで書くとボイラープレート化しやすい",
                "when_to_use": "外部リクエストや JSON デシリアライズ直後の境界のみに限定して使う。",
                "analogy": "TypeScript の `typeof token === 'string'` 型ナローイングに相当します。",
                "security": "不正な型（配列や辞書）による意図しない真偽評価や例外露出を防ぎます。",
            },
        },
        {
            "title": "認証ループ遮断のセキュリティ設計",
            "kind": "security",
            "origin": "project",
            "lines": "9-10",
            "body": "再取得上限をサーバー側で強制し、失効セッションの無限リクエスト連鎖を止めています。",
            "extend_details": {
                "security": "クライアント任せだと古い端末や悪意あるクライアントが認証基盤を DoS 状態にできます。",
            },
        },
    ]
    return data


class TestDiffParser(unittest.TestCase):
    def test_parses_quoted_utf8_and_unquoted_spaces_and_renames_and_untracked(self) -> None:
        # "日本語.py" in UTF-8 octal: \346\227\245\346\234\254\350\252\236.py
        diff_text = (
            'diff --git "a/docs/\\346\\227\\245\\346\\234\\254\\350\\252\\236 file.py" '
            '"b/docs/\\346\\227\\245\\346\\234\\254\\350\\252\\236 file.py"\n'
            '--- "a/docs/\\346\\227\\245\\346\\234\\254\\350\\252\\236 file.py"\n'
            '+++ "b/docs/\\346\\227\\245\\346\\234\\254\\350\\252\\236 file.py"\n'
            "@@ -1,2 +1,3 @@\n"
            " a = 1\n"
            "+b = 2\n"
            " c = 3\n"
            "diff --git a/my dir/space name.py b/my dir/space name.py\n"
            "--- a/my dir/space name.py\n"
            "+++ b/my dir/space name.py\n"
            "@@ -5 +5,2 @@\n"
            " old_line\n"
            "+new_line\n"
            "diff --git a/old_name.py b/new_name.py\n"
            "similarity index 100%\n"
            "rename from old_name.py\n"
            "rename to new_name.py\n"
            "diff --git a/brand_new.py b/brand_new.py\n"
            "new file mode 100644\n"
            "--- /dev/null\n"
            "+++ b/brand_new.py\n"
            "@@ -0,0 +1,2 @@\n"
            "+line1\n"
            "+line2\n"
            "diff --git a/logo.png b/logo.png\n"
            "Binary files a/logo.png and b/logo.png differ\n"
        )
        files = bhb.parse_unified_diff(diff_text)
        by_path = {f["path"]: f for f in files}

        self.assertIn("docs/日本語 file.py", by_path)
        jp_lines = by_path["docs/日本語 file.py"]["lines"]
        self.assertEqual([ln["n"] for ln in jp_lines], [1, 2, 3, 4])
        self.assertEqual(jp_lines[1]["old_line"], 1)
        self.assertEqual(jp_lines[1]["new_line"], 1)
        self.assertIsNone(jp_lines[2]["old_line"])
        self.assertEqual(jp_lines[2]["new_line"], 2)
        self.assertEqual(jp_lines[3]["old_line"], 2)
        self.assertEqual(jp_lines[3]["new_line"], 3)

        self.assertIn("my dir/space name.py", by_path)
        sp_lines = by_path["my dir/space name.py"]["lines"]
        self.assertEqual(sp_lines[1]["old_line"], 5)
        self.assertEqual(sp_lines[2]["new_line"], 6)

        self.assertIn("new_name.py", by_path)
        self.assertEqual(by_path["new_name.py"]["type"], "renamed")
        self.assertEqual(by_path["new_name.py"]["old_path"], "old_name.py")

        self.assertIn("brand_new.py", by_path)
        self.assertEqual(by_path["brand_new.py"]["type"], "new")
        self.assertEqual(by_path["brand_new.py"]["added"], 2)
        self.assertEqual(by_path["brand_new.py"]["lines"][1]["new_line"], 1)
        self.assertEqual(by_path["brand_new.py"]["lines"][2]["new_line"], 2)

        self.assertIn("logo.png", by_path)
        self.assertTrue(by_path["logo.png"]["is_binary"])
        self.assertEqual(by_path["logo.png"]["type"], "binary")

    def test_hunk_content_with_fake_diff_header_does_not_split(self) -> None:
        diff_text = (
            "diff --git a/test_fixture.py b/test_fixture.py\n"
            "--- a/test_fixture.py\n"
            "+++ b/test_fixture.py\n"
            "@@ -1,2 +1,4 @@\n"
            ' x = "start"\n'
            '+diff --git a/fake.py b/fake.py\n'
            "+--- a/fake.py\n"
            ' y = "end"\n'
        )
        files = bhb.parse_unified_diff(diff_text)
        self.assertEqual(len(files), 1)
        self.assertEqual(files[0]["path"], "test_fixture.py")
        self.assertEqual(files[0]["added"], 2)
        self.assertEqual(len(files[0]["lines"]), 5)


class TestShowSubcommand(unittest.TestCase):
    def test_show_omits_skip_by_default_and_includes_with_flag(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            diff_p = Path(td) / "pr.diff"
            triage_p = Path(td) / "triage.json"
            diff_p.write_text(make_sample_diff(), encoding="utf-8")
            triage_p.write_text(json.dumps(make_sample_triage()), encoding="utf-8")

            proc = subprocess.run(
                [sys.executable, str(SCRIPT_PATH), "show", "--diff", str(diff_p), "--triage", str(triage_p)],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("FILE [MUST] src/auth.py", proc.stdout)
            self.assertIn("FILE [SKIM] tests/test_auth.py", proc.stdout)
            self.assertIn("SKIPPED [SKIP] uv.lock", proc.stdout)
            self.assertNotIn('+pydantic = "2.9.0"', proc.stdout)
            # Both data-n and source line numbers present
            self.assertRegex(proc.stdout, r"\b9\s+\(\s*,\s*15\)\s+\|\s+\+    if is_expired")

            proc_inc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_PATH),
                    "show",
                    "--diff",
                    str(diff_p),
                    "--triage",
                    str(triage_p),
                    "--include-skip",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_inc.returncode, 0, proc_inc.stderr)
            self.assertIn("FILE [SKIP] uv.lock", proc_inc.stdout)
            self.assertIn('+pydantic = "2.9.0"', proc_inc.stdout)


class TestRenderAndValidation(unittest.TestCase):
    def _run_render(
        self,
        td: Path,
        diff_text: str,
        triage: Dict[str, Any],
        briefing: Dict[str, Any],
        extra_args: List[str] = (),
    ) -> subprocess.CompletedProcess[str]:
        diff_p = td / "pr.diff"
        triage_p = td / "triage.json"
        briefing_p = td / "briefing.json"
        diff_p.write_text(diff_text, encoding="utf-8")
        triage_p.write_text(json.dumps(triage, ensure_ascii=False), encoding="utf-8")
        briefing_p.write_text(json.dumps(briefing, ensure_ascii=False), encoding="utf-8")
        cmd = [
            sys.executable,
            str(SCRIPT_PATH),
            "render",
            "--diff",
            str(diff_p),
            "--triage",
            str(triage_p),
            "--briefing",
            str(briefing_p),
            "--sweep-hours",
            "0",
            "--json",
            *extra_args,
        ]
        return subprocess.run(cmd, capture_output=True, text=True, check=False)

    def test_standard_mode_html_layout_independence_and_no_extend_chrome(self) -> None:
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            out_html = td / "out.html"
            proc = self._run_render(
                td,
                make_sample_diff(giant_skip_lines=350),
                make_sample_triage(giant_skip_lines=350),
                make_standard_briefing(),
                extra_args=["-o", str(out_html)],
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            res = json.loads(proc.stdout)
            self.assertEqual(res["status"], "ok")
            self.assertEqual(res["warnings"], [])

            html_text = out_html.read_text(encoding="utf-8")
            # Zero external CDN scripts/stylesheets
            self.assertNotIn("cdn.jsdelivr.net", html_text)
            self.assertNotIn("unpkg.com", html_text)
            self.assertNotIn("gstatic.com", html_text)
            self.assertNotRegex(html_text, r'<script[^>]+src=')
            self.assertNotRegex(html_text, r'<link[^>]+href="http')

            # Independent scrolling contract: NEVER calls scrollIntoView(), uses rightPane.scrollTo()
            self.assertNotIn("scrollIntoView", html_text)
            self.assertIn("rightPane.scrollTo(", html_text)
            self.assertIn("overscroll-behavior: contain", html_text)
            self.assertIn('data-view-mode="focused"', html_text)

            # Boilerplate collapsed & giant skip truncated
            self.assertIn('class="bp-group collapsed"', html_text)
            self.assertIn("定型コード 4 行を省略", html_text)
            self.assertIn("DOM 軽量化のため詳細差分を省略しています", html_text)

            # Card body XSS escaped
            self.assertNotIn("<script>evil()</script>", html_text)
            self.assertIn("&lt;script&gt;evil()&lt;/script&gt;", html_text)

            # Deterministic SVG diagrams & Layer 2 triage/layer/file charts generated
            self.assertIn('aria-label="構造比較フロー図"', html_text)
            self.assertIn('aria-label="シーケンス図"', html_text)
            self.assertIn('aria-label="差分構成比グラフ"', html_text)
            self.assertIn('aria-label="レイヤー別変更量グラフ"', html_text)
            self.assertIn('aria-label="ファイル別変更量グラフ"', html_text)

            # Standard mode MUST NOT include extend chrome elements in body
            body_html = html_text.split("<body", 1)[1]
            self.assertNotIn('<div class="memory-banner">', body_html)
            self.assertNotIn('class="filter-pill cat-pill', body_html)
            self.assertNotIn('<aside class="quiz-handoff">', body_html)
            self.assertNotIn("top-pill-extend", body_html)

            # Sticky diff header, boilerplate sync helper, and contiguous highlight framing
            self.assertRegex(html_text, r"\.diff-panel\s*\{[^}]*overflow:\s*clip;")
            self.assertIn("setBpGroupCollapsed(bp, false)", html_text)
            self.assertIn(".diff-line.highlighted.hl-start", html_text)
            self.assertIn(".diff-line.highlighted.hl-end", html_text)

    def test_flow_spec_camel_case_wrapping_and_clickable_dot_padding(self) -> None:
        # Medium CamelCase identifiers stay unbroken on 1 line
        self.assertEqual(bhb._wrap_label_lines("~ handleInvoicePreview", 184.0, 12.5), ["~ handleInvoicePreview"])
        self.assertEqual(bhb._wrap_label_lines("! ResolveSafeExportPath", 184.0, 12.5), ["! ResolveSafeExportPath"])

        # Longer CamelCase identifier breaks cleanly at CamelCase word boundary (no 2-char tail stub)
        wrapped = bhb._wrap_label_lines("~ calculateInvoicePreviewWithDiscount", 184.0, 12.5)
        self.assertEqual(len(wrapped), 2)
        self.assertTrue(wrapped[1].startswith(("With", "Preview", "Discount")), wrapped)

        # Clickable node reserves extra width vs non-clickable node so dot clears text
        svg_click = bhb.render_flow_spec_svg(
            {"nodes": [{"id": "n1", "label": "ResolveSafeExportPath", "tone": "risk", "file": "a.go", "lines": "1"}], "edges": []},
            uid="c1",
        )
        svg_plain = bhb.render_flow_spec_svg(
            {"nodes": [{"id": "n1", "label": "ResolveSafeExportPath", "tone": "risk"}], "edges": []},
            uid="p1",
        )
        m_click = re.search(r'<rect[^>]*\swidth="([0-9.]+)"', svg_click)
        m_plain = re.search(r'<rect[^>]*\swidth="([0-9.]+)"', svg_plain)
        self.assertIsNotNone(m_click)
        self.assertIsNotNone(m_plain)
        self.assertGreater(float(m_click.group(1)), float(m_plain.group(1)))
        self.assertIn(">! ResolveSafeExportPath</text>", svg_click)

    def test_extend_mode_html_includes_personalization_filters_origin_and_quiz_handoff(self) -> None:
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            out_html = td / "extend.html"
            proc = self._run_render(
                td,
                make_sample_diff(),
                make_sample_triage(),
                make_extend_briefing(),
                extra_args=["-o", str(out_html)],
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            html_text = out_html.read_text(encoding="utf-8")

            self.assertIn('data-mode="extend"', html_text)
            self.assertIn("PERSONAL_MEMORY.md 反映中", html_text)
            self.assertIn("HTTP 401 vs 302 の基本", html_text)
            self.assertIn('data-cat="security"', html_text)
            self.assertIn("[言語仕様]", html_text)
            self.assertIn("[プロジェクト独自規約]", html_text)
            self.assertIn("[復習]", html_text)
            self.assertIn("落とし穴・注意点", html_text)
            self.assertIn("読了後はチャットへ戻ってください", html_text)

    def test_size_s_and_size_xl_chunk_rendering(self) -> None:
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            # Size S
            b_s = make_standard_briefing()
            b_s["pr_meta"]["size"] = "S"
            out_s = td / "size_s.html"
            proc_s = self._run_render(td, make_sample_diff(), make_sample_triage(), b_s, ["-o", str(out_s)])
            self.assertEqual(proc_s.returncode, 0, proc_s.stdout + proc_s.stderr)
            html_s = out_s.read_text(encoding="utf-8")
            self.assertIn('class="size-s-cards"', html_s)
            self.assertNotIn('class="step-list"', html_s)
            self.assertNotIn('aria-label="差分構成比グラフ"', html_s)

            # Size XL with reading_chunks
            b_xl = make_standard_briefing()
            b_xl["pr_meta"]["size"] = "XL"
            b_xl["reading_chunks"] = [
                {
                    "id": "chunk-1",
                    "title": "Chunk 1: 認証コア",
                    "estimated_minutes": 8,
                    "summary": "認証コアの分岐を先に確認します。",
                    "files": ["src/auth.py"],
                }
            ]
            out_xl = td / "size_xl.html"
            proc_xl = self._run_render(td, make_sample_diff(), make_sample_triage(), b_xl, ["-o", str(out_xl)])
            self.assertEqual(proc_xl.returncode, 0, proc_xl.stdout + proc_xl.stderr)
            html_xl = out_xl.read_text(encoding="utf-8")
            self.assertIn('data-chunk="chunk-1"', html_xl)
            self.assertIn("Chunk 1: 認証コア (8分)", html_xl)

    def test_invalid_data_n_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            b = make_standard_briefing()
            b["files"][0]["cards"][0]["lines"] = "999"  # Out of range!
            proc = self._run_render(td, make_sample_diff(), make_sample_triage(), b, ["-o", str(td / "x.html")])
            self.assertEqual(proc.returncode, 2)
            res = json.loads(proc.stdout)
            self.assertEqual(res["status"], "error")
            self.assertTrue(any("999" in e for e in res["errors"]))
            self.assertFalse((td / "x.html").exists())

    def test_standard_mode_rejects_extend_leaks(self) -> None:
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            b = make_standard_briefing()
            b["files"][0]["cards"][0]["kind"] = "lang_idiom"
            b["files"][0]["cards"][0]["extend_details"] = {"pitfalls": "leak"}
            b["personalization"] = {"memory_loaded": True}
            proc = self._run_render(td, make_sample_diff(), make_sample_triage(), b, ["-o", str(td / "x.html")])
            self.assertEqual(proc.returncode, 2)
            res = json.loads(proc.stdout)
            err_joined = "\n".join(res["errors"])
            self.assertIn("lang_idiom", err_joined)
            self.assertIn("extend_details", err_joined)
            self.assertIn("personalization", err_joined)

    def test_cognitive_load_and_coverage_warnings(self) -> None:
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            b = make_standard_briefing()
            b["overview"]["tldr_headline"] = "あ" * 65
            b["overview"]["tldr_bullets"] = ["1", "2", "3", "4"]
            b["overview"]["dependencies"] = []  # triggers unexplained dep warning
            b["files"][0]["cards"] = [
                {"title": f"カード{i}", "kind": "change", "lines": "9", "body": "い" * 190} for i in range(6)
            ]
            proc = self._run_render(td, make_sample_diff(), make_sample_triage(), b, ["-o", str(td / "w.html")])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            res = json.loads(proc.stdout)
            warns = "\n".join(res["warnings"])
            self.assertIn("tldr_headline", warns)
            self.assertIn("tldr_bullets", warns)
            self.assertIn("180 字", warns)
            self.assertIn("カード数が 5 件", warns)
            self.assertIn("pydantic", warns)

    def test_svg_xss_sanitization_and_click_link_preservation(self) -> None:
        dirty_svg = """
        <svg xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink" viewBox="0 0 300 120" onload="alert(1)">
          <style>@import url(https://evil.example/a.css); .ok { fill: red; background: url(https://evil.example/b.png); }</style>
          <script>alert('xss')</script>
          <foreignObject width="100" height="50"><div>bad</div></foreignObject>
          <iframe src="https://evil.example"></iframe>
          <a href="javascript:alert(2)"><rect width="10" height="10"/></a>
          <use xlink:href="https://evil.example/sprite.svg#x"/>
          <use href="#safe-def"/>
          <g data-file="src/auth.py" data-lines="9-10" onclick="alert(3)">
            <rect x="10" y="10" width="120" height="40" fill="#dcfce7" style="stroke: #16a34a; behavior: url(x.htc)"/>
            <text x="70" y="34">Safe Node</text>
          </g>
        </svg>
        """
        cleaned = bhb.sanitize_svg(dirty_svg)
        self.assertNotIn("<script", cleaned.lower())
        self.assertNotIn("foreignobject", cleaned.lower())
        self.assertNotIn("<iframe", cleaned.lower())
        self.assertNotIn("onload", cleaned.lower())
        self.assertNotIn("onclick", cleaned.lower())
        self.assertNotIn("javascript:", cleaned.lower())
        self.assertNotIn("evil.example", cleaned.lower())
        self.assertNotIn("@import", cleaned.lower())
        # Safe elements & click-to-highlight attributes preserved
        self.assertIn('href="#safe-def"', cleaned)
        self.assertIn('data-file="src/auth.py"', cleaned)
        self.assertIn('data-lines="9-10"', cleaned)
        self.assertIn("svg-clickable", cleaned)
        self.assertIn("Safe Node", cleaned)

        with self.assertRaises(bhb.BriefingError):
            bhb.sanitize_svg('<!DOCTYPE svg [<!ENTITY xxe SYSTEM "file:///etc/passwd">]><svg>&xxe;</svg>')

    def test_base64_image_embedding_png_and_svg(self) -> None:
        with tempfile.TemporaryDirectory() as td_str:
            td = Path(td_str)
            png_path = td / "shot.png"
            png_path.write_bytes(TINY_PNG_BYTES)
            svg_img_path = td / "diagram.svg"
            svg_img_path.write_text(
                '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 10 10"><script>bad()</script><rect width="10" height="10"/></svg>',
                encoding="utf-8",
            )

            b = make_standard_briefing()
            b["visuals"].append(
                {
                    "id": "vis-png",
                    "kind": "image",
                    "title": "UI スクショ",
                    "caption": "修正後の画面イメージです。",
                    "format": "image_path",
                    "content": "shot.png",
                }
            )
            b["visuals"].append(
                {
                    "id": "vis-svg-img",
                    "kind": "image",
                    "title": "SVG 画像",
                    "caption": "サニタイズ済み SVG 画像です。",
                    "format": "image_path",
                    "content": str(svg_img_path),
                }
            )
            out_html = td / "img.html"
            proc = self._run_render(td, make_sample_diff(), make_sample_triage(), b, ["-o", str(out_html)])
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            html_text = out_html.read_text(encoding="utf-8")
            self.assertIn("data:image/png;base64,", html_text)
            self.assertIn("data:image/svg+xml;base64,", html_text)
            # Decode embedded SVG data URI to confirm <script> was stripped before encoding
            m = re.search(r"data:image/svg\+xml;base64,([A-Za-z0-9+/=]+)", html_text)
            self.assertIsNotNone(m)
            decoded_svg = base64.b64decode(m.group(1)).decode("utf-8")
            self.assertNotIn("<script", decoded_svg.lower())

    def test_default_temp_output_cleanup_inputs_and_sweep_hours(self) -> None:
        # Create an expired temp dir + a fresh temp dir in primary temp base
        primary_tmp = bhb._primary_temp_base()
        expired_dir = Path(tempfile.mkdtemp(prefix=bhb.TEMP_PREFIX + "expired-", dir=str(primary_tmp)))
        fresh_dir = Path(tempfile.mkdtemp(prefix=bhb.TEMP_PREFIX + "fresh-", dir=str(primary_tmp)))
        unrelated_dir = Path(tempfile.mkdtemp(prefix="other-tool-keep-", dir=str(primary_tmp)))
        created_out_dir: Path | None = None
        try:
            old_ts = time.time() - 48 * 3600
            os.utime(expired_dir, (old_ts, old_ts))
            os.utime(unrelated_dir, (old_ts, old_ts))

            with tempfile.TemporaryDirectory() as work_td_str:
                work_td = Path(work_td_str)
                diff_p = work_td / "pr.diff"
                triage_p = work_td / "triage.json"
                briefing_p = work_td / "briefing.json"
                diff_p.write_text(make_sample_diff(), encoding="utf-8")
                triage_p.write_text(json.dumps(make_sample_triage()), encoding="utf-8")
                briefing_p.write_text(json.dumps(make_standard_briefing()), encoding="utf-8")

                proc = subprocess.run(
                    [
                        sys.executable,
                        str(SCRIPT_PATH),
                        "render",
                        "--diff",
                        str(diff_p),
                        "--triage",
                        str(triage_p),
                        "--briefing",
                        str(briefing_p),
                        "--cleanup-inputs",
                        "--sweep-hours",
                        "24",
                        "--json",
                    ],
                    capture_output=True,
                    text=True,
                    check=False,
                )
                self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
                res = json.loads(proc.stdout)
                created_out_dir = Path(res["output_dir"])
                html_path = Path(res["html_path"])

                self.assertTrue(html_path.is_file())
                self.assertTrue(created_out_dir.name.startswith(bhb.TEMP_PREFIX))
                # Input files removed by --cleanup-inputs
                self.assertFalse(diff_p.exists())
                self.assertFalse(triage_p.exists())
                self.assertFalse(briefing_p.exists())
                # Expired hfpr-html-* dir swept; fresh & unrelated dirs untouched
                self.assertFalse(expired_dir.exists())
                self.assertTrue(fresh_dir.exists())
                self.assertTrue(unrelated_dir.exists())
        finally:
            for d in (expired_dir, fresh_dir, unrelated_dir, created_out_dir):
                if d is not None and d.exists():
                    shutil.rmtree(d, ignore_errors=True)


class TestCleanupSecurity(unittest.TestCase):
    def _run_cleanup(self, target: str) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [sys.executable, str(SCRIPT_PATH), "cleanup", target, "--json"],
            capture_output=True,
            text=True,
            check=False,
        )

    def test_refuses_dangerous_paths(self) -> None:
        primary_tmp = bhb._primary_temp_base()
        # 1. Temp root itself
        self.assertEqual(self._run_cleanup(str(primary_tmp)).returncode, 2)
        self.assertEqual(self._run_cleanup(tempfile.gettempdir()).returncode, 2)

        # 2. Repo path (must NEVER delete)
        repo_path = str(SCRIPT_PATH)
        self.assertEqual(self._run_cleanup(repo_path).returncode, 2)
        self.assertTrue(SCRIPT_PATH.is_file())

        # 3. Path traversal with ..
        traversal = str(primary_tmp / "hfpr-html-fake" / ".." / "etc")
        self.assertEqual(self._run_cleanup(traversal).returncode, 2)

        # 4. Non-hfpr-html-* directory inside temp
        other_dir = Path(tempfile.mkdtemp(prefix="not-hfpr-", dir=str(primary_tmp)))
        try:
            self.assertEqual(self._run_cleanup(str(other_dir)).returncode, 2)
            self.assertTrue(other_dir.exists())
        finally:
            shutil.rmtree(other_dir, ignore_errors=True)

        # 5. Symlink named hfpr-html-* pointing outside/elsewhere
        victim_dir = Path(tempfile.mkdtemp(prefix="victim-dir-", dir=str(primary_tmp)))
        link_path = primary_tmp / f"{bhb.TEMP_PREFIX}symlink-test-{os.getpid()}"
        try:
            os.symlink(victim_dir, link_path)
            self.assertEqual(self._run_cleanup(str(link_path)).returncode, 2)
            self.assertTrue(victim_dir.exists())
            self.assertTrue(link_path.is_symlink())
        finally:
            if link_path.is_symlink():
                link_path.unlink()
            shutil.rmtree(victim_dir, ignore_errors=True)

    def test_accepts_and_removes_valid_hfpr_dir_and_html_file(self) -> None:
        primary_tmp = bhb._primary_temp_base()

        # Case A: Pass directory directly
        d1 = Path(tempfile.mkdtemp(prefix=bhb.TEMP_PREFIX, dir=str(primary_tmp)))
        (d1 / "pr-briefing.html").write_text("<html></html>", encoding="utf-8")
        proc1 = self._run_cleanup(str(d1))
        self.assertEqual(proc1.returncode, 0, proc1.stderr)
        self.assertFalse(d1.exists())

        # Case B: Pass pr-briefing.html file inside valid hfpr-html-* dir
        d2 = Path(tempfile.mkdtemp(prefix=bhb.TEMP_PREFIX, dir=str(primary_tmp)))
        f2 = d2 / "pr-briefing.html"
        f2.write_text("<html></html>", encoding="utf-8")
        proc2 = self._run_cleanup(str(f2))
        self.assertEqual(proc2.returncode, 0, proc2.stderr)
        self.assertFalse(f2.exists())
        self.assertFalse(d2.exists())  # empty parent dir also cleaned up


if __name__ == "__main__":
    unittest.main()
