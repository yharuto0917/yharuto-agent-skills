#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
build_html_briefing.py - Human-First PR 対話型 2 ペイン HTML Artifact 生成 CLI。

Python 3.9+ 標準ライブラリのみで動作し、外部 CDN を一切使わずに自己完結した
左右独立スクロール HTML ブリーフィングを生成・検証・破棄する。

サブコマンド:
  show    --diff <path|-> --triage <triage.json> [--include-skip]
  render  --diff <path|-> --triage <triage.json> --briefing <briefing.json>
          [-o <html_path>] [--cleanup-inputs] [--sweep-hours 24] [--json]
  cleanup <path> [--json]
"""

from __future__ import annotations

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import base64
import html
import json
import os
import posixpath
import re
import shutil
import tempfile
import time
import traceback
import unicodedata
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any, Dict, List, NoReturn, Optional, Sequence, Set, Tuple

__version__ = "1.0.0"
SCHEMA_VERSION = 1
TEMP_PREFIX = "hfpr-html-"
GIANT_SKIP_LINE_LIMIT = 300
MAX_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MiB

STANDARD_CARD_KINDS: Set[str] = {
    "change",
    "design",
    "flow",
    "caution",
    "boilerplate",
}
EXTEND_ONLY_CARD_KINDS: Set[str] = {
    "why_written",
    "lang_idiom",
    "design_tradeoff",
    "security",
    "analogy",
    "review",
}
ALL_CARD_KINDS: Set[str] = STANDARD_CARD_KINDS | EXTEND_ONLY_CARD_KINDS

CARD_KIND_LABELS: Dict[str, str] = {
    "change": "変更要点",
    "design": "設計",
    "flow": "処理フロー",
    "caution": "注意",
    "boilerplate": "定型コード",
    "why_written": "実装の意図",
    "lang_idiom": "言語・FWイディオム",
    "design_tradeoff": "設計・選定基準",
    "security": "セキュリティ・安全性",
    "analogy": "既知技術との類推",
    "review": "復習",
}

CARD_KIND_FILTER_MAP: Dict[str, str] = {
    "change": "core",
    "flow": "core",
    "caution": "core",
    "boilerplate": "core",
    "why_written": "core",
    "lang_idiom": "lang",
    "analogy": "lang",
    "design": "design",
    "design_tradeoff": "design",
    "security": "security",
    "review": "review",
}

ORIGIN_LABELS: Dict[str, str] = {
    "language": "[言語仕様]",
    "lang": "[言語仕様]",
    "言語仕様": "[言語仕様]",
    "[言語仕様]": "[言語仕様]",
    "framework": "[FW規約]",
    "fw": "[FW規約]",
    "FW規約": "[FW規約]",
    "[FW規約]": "[FW規約]",
    "project": "[プロジェクト独自規約]",
    "プロジェクト独自規約": "[プロジェクト独自規約]",
    "[プロジェクト独自規約]": "[プロジェクト独自規約]",
}

ALLOWED_IMAGE_MIMES: Dict[str, str] = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
    ".gif": "image/gif",
    ".svg": "image/svg+xml",
}

ALLOWED_SVG_TAGS: Set[str] = {
    "svg",
    "g",
    "defs",
    "title",
    "desc",
    "rect",
    "circle",
    "ellipse",
    "line",
    "polyline",
    "polygon",
    "path",
    "text",
    "tspan",
    "marker",
    "lineargradient",
    "radialgradient",
    "stop",
    "clippath",
    "pattern",
    "symbol",
    "use",
    "style",
}

DANGEROUS_SVG_TAGS: Set[str] = {
    "script",
    "foreignobject",
    "iframe",
    "object",
    "embed",
    "applet",
    "audio",
    "video",
    "canvas",
    "link",
    "meta",
    "base",
    "form",
    "input",
    "button",
    "textarea",
    "select",
    "a",
    "animate",
    "set",
    "animatetransform",
    "animatemotion",
}

SVG_URL_ATTRS: Set[str] = {"href", "src", "action", "formaction", "data", "poster"}
LOCAL_FRAGMENT_RE = re.compile(r"^#[A-Za-z_][A-Za-z0-9_.:-]*$")
HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")
DIFF_GIT_QUOTED_RE = re.compile(r'^diff --git ("(?:\\.|[^"\\])*"|\S+) ("(?:\\.|[^"\\])*"|\S+)$')
DIFF_GIT_UNQUOTED_RE = re.compile(r"^diff --git a/(.+) b/(.+)$")

LAYER_LABELS: Dict[str, str] = {
    "data_db": "Data / DB",
    "domain_core": "Domain / Core",
    "api": "API / Routes",
    "ui": "UI / Frontend",
    "infra_ci": "Infra / CI",
    "tests": "Tests",
    "config": "Config",
    "docs": "Docs",
}


class BriefingError(Exception):
    """CLI 引数・入力ファイル・検証・クリーンアップ時のエラー（終了コード 2）。"""


def _use_utf8(stream: object, **options: str) -> None:
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8", newline="\n", **options)


def _error(message: str) -> None:
    stream = sys.stderr
    if stream is None:
        return
    try:
        _use_utf8(stream, errors="backslashreplace")
        print(message, file=stream)
    except (OSError, ValueError):
        pass


class _ArgumentParser(argparse.ArgumentParser):
    def error(self, message: str) -> NoReturn:
        stream = sys.stderr
        if stream is None:
            self.exit(2)
        _use_utf8(stream, errors="backslashreplace")
        self.print_usage(stream)
        stream.write(f"{self.prog}: error: {message}\n")
        self.exit(2)


# ============================================================
# 1. Unified Diff Parser (C-quoted paths + exact old/new lines)
# ============================================================


def unescape_git_path(token: str) -> str:
    """Git の C 形式クォートパス（8進 UTF-8 エスケープ含む）を安全に復元する。"""
    s = token.strip()
    if len(s) >= 2 and s[0] == '"' and s[-1] == '"':
        inner = s[1:-1]
        out = bytearray()
        i = 0
        n = len(inner)
        esc_map = {
            "a": 7,
            "b": 8,
            "f": 12,
            "n": 10,
            "r": 13,
            "t": 9,
            "v": 11,
            "\\": ord("\\"),
            '"': ord('"'),
        }
        while i < n:
            ch = inner[i]
            if ch == "\\" and i + 1 < n:
                nxt = inner[i + 1]
                if nxt in "01234567" and i + 3 < n and all(c in "01234567" for c in inner[i + 1 : i + 4]):
                    out.append(int(inner[i + 1 : i + 4], 8))
                    i += 4
                    continue
                if nxt in esc_map:
                    out.append(esc_map[nxt])
                    i += 2
                    continue
                out.extend(nxt.encode("utf-8"))
                i += 2
                continue
            out.extend(ch.encode("utf-8"))
            i += 1
        return out.decode("utf-8", errors="replace")
    return s


def _strip_diff_prefix(raw_path: str) -> Optional[str]:
    p = unescape_git_path(raw_path)
    # Strip optional trailing timestamp separated by tab in plain unified diff headers
    if "\t" in p:
        p = p.split("\t", 1)[0]
    if p == "/dev/null":
        return None
    if p.startswith(("a/", "b/")):
        p = p[2:]
    norm = posixpath.normpath(p)
    return "" if norm == "." else norm


def _parse_header_path(line: str, prefix: str) -> Optional[str]:
    rest = line[len(prefix) :].strip()
    if not rest:
        return None
    if rest.startswith('"'):
        # Extract quoted token cleanly even if timestamp follows
        m = re.match(r'^("(?:\\.|[^"\\])*")', rest)
        if m:
            return _strip_diff_prefix(m.group(1))
    return _strip_diff_prefix(rest)


def parse_unified_diff(diff_text: str) -> List[Dict[str, Any]]:
    """unified diff を厳密パースし、ファイル別の data-n 連番と実 old/new 行番号を付与する。"""
    normalized = diff_text.replace("\r\n", "\n").replace("\r", "\n")
    raw_lines = normalized.split("\n")
    if raw_lines and raw_lines[-1] == "":
        raw_lines.pop()

    files: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    in_hunk = False
    old_rem = 0
    new_rem = 0
    old_cur = 1
    new_cur = 1
    folio = 0

    def new_file_record(
        old_p: Optional[str] = None,
        new_p: Optional[str] = None,
    ) -> Dict[str, Any]:
        return {
            "old_path": old_p,
            "new_path": new_p,
            "minus_path": None,
            "plus_path": None,
            "type": None,
            "is_binary": False,
            "added": 0,
            "deleted": 0,
            "lines": [],
        }

    def flush_current() -> None:
        nonlocal cur, in_hunk, folio
        if cur is None:
            return
        in_hunk = False
        ftype = cur["type"]
        if ftype is None:
            if cur["is_binary"]:
                ftype = "binary"
            elif cur["minus_path"] is None and cur["plus_path"] is not None:
                ftype = "new"
            elif cur["plus_path"] is None and cur["minus_path"] is not None:
                ftype = "deleted"
            else:
                ftype = "modified"

        if ftype == "new":
            final_path = cur["new_path"] or cur["plus_path"] or cur["old_path"] or ""
            eff_old = None
        elif ftype == "deleted":
            final_path = cur["old_path"] or cur["minus_path"] or cur["new_path"] or ""
            eff_old = None
        elif ftype == "renamed":
            final_path = cur["new_path"] or cur["plus_path"] or ""
            eff_old = cur["old_path"] or cur["minus_path"]
        else:
            final_path = cur["new_path"] or cur["plus_path"] or cur["old_path"] or cur["minus_path"] or ""
            eff_old = cur["old_path"] if (cur["old_path"] and cur["old_path"] != final_path) else None

        if final_path:
            files.append(
                {
                    "path": final_path,
                    "old_path": eff_old,
                    "type": "binary" if cur["is_binary"] else ftype,
                    "is_binary": cur["is_binary"],
                    "added": 0 if cur["is_binary"] else cur["added"],
                    "deleted": 0 if cur["is_binary"] else cur["deleted"],
                    "lines": cur["lines"],
                }
            )
        cur = None
        folio = 0

    idx = 0
    total = len(raw_lines)
    while idx < total:
        line = raw_lines[idx]

        # ハンク内は old_rem / new_rem に従って厳密に処理し、本文中の diff --git 等で誤分割しない
        if in_hunk and cur is not None:
            if old_rem <= 0 and new_rem <= 0:
                in_hunk = False
                # fall through to header handling for the same line
            else:
                if line.startswith("\\"):
                    folio += 1
                    cur["lines"].append(
                        {
                            "n": folio,
                            "cls": "diff-context",
                            "old_line": None,
                            "new_line": None,
                            "text": line,
                        }
                    )
                    idx += 1
                    continue
                if line.startswith("+") and new_rem > 0:
                    folio += 1
                    cur["added"] += 1
                    cur["lines"].append(
                        {
                            "n": folio,
                            "cls": "diff-add",
                            "old_line": None,
                            "new_line": new_cur,
                            "text": line,
                        }
                    )
                    new_cur += 1
                    new_rem -= 1
                    idx += 1
                    continue
                if line.startswith("-") and old_rem > 0:
                    folio += 1
                    cur["deleted"] += 1
                    cur["lines"].append(
                        {
                            "n": folio,
                            "cls": "diff-remove",
                            "old_line": old_cur,
                            "new_line": None,
                            "text": line,
                        }
                    )
                    old_cur += 1
                    old_rem -= 1
                    idx += 1
                    continue
                if (line.startswith(" ") or line == "") and (old_rem > 0 or new_rem > 0):
                    folio += 1
                    cur["lines"].append(
                        {
                            "n": folio,
                            "cls": "diff-context",
                            "old_line": old_cur if old_rem > 0 else None,
                            "new_line": new_cur if new_rem > 0 else None,
                            "text": line if line.startswith(" ") else " ",
                        }
                    )
                    if old_rem > 0:
                        old_cur += 1
                        old_rem -= 1
                    if new_rem > 0:
                        new_cur += 1
                        new_rem -= 1
                    idx += 1
                    continue
                # Unexpected header inside incomplete hunk: exit hunk and re-evaluate line
                in_hunk = False

        # Header handling (quoted or unquoted paths including spaces)
        if line.startswith("diff --git "):
            m_git = DIFF_GIT_QUOTED_RE.match(line)
            if m_git:
                flush_current()
                old_p = _strip_diff_prefix(m_git.group(1))
                new_p = _strip_diff_prefix(m_git.group(2))
                cur = new_file_record(old_p=old_p, new_p=new_p)
                idx += 1
                continue
            m_unq = DIFF_GIT_UNQUOTED_RE.match(line)
            if m_unq:
                flush_current()
                old_p = _strip_diff_prefix("a/" + m_unq.group(1))
                new_p = _strip_diff_prefix("b/" + m_unq.group(2))
                cur = new_file_record(old_p=old_p, new_p=new_p)
                idx += 1
                continue

        # Plain unified diff starting with "--- " followed by "+++ "
        if line.startswith("--- ") and idx + 1 < total and raw_lines[idx + 1].startswith("+++ "):
            if cur is None or cur["lines"] or cur["plus_path"] is not None:
                flush_current()
                cur = new_file_record()
            cur["minus_path"] = _parse_header_path(line, "--- ")
            if cur["old_path"] is None:
                cur["old_path"] = cur["minus_path"]
            idx += 1
            continue

        if cur is None:
            idx += 1
            continue

        if line.startswith("+++ "):
            cur["plus_path"] = _parse_header_path(line, "+++ ")
            if cur["new_path"] is None:
                cur["new_path"] = cur["plus_path"]
            idx += 1
            continue

        if line.startswith("new file mode"):
            cur["type"] = "new"
            idx += 1
            continue
        if line.startswith("deleted file mode"):
            cur["type"] = "deleted"
            idx += 1
            continue
        if line.startswith("rename from "):
            cur["type"] = "renamed"
            cur["old_path"] = unescape_git_path(line[len("rename from ") :])
            idx += 1
            continue
        if line.startswith("rename to "):
            cur["type"] = "renamed"
            cur["new_path"] = unescape_git_path(line[len("rename to ") :])
            idx += 1
            continue
        if line.startswith("copy from "):
            cur["type"] = "renamed"
            cur["old_path"] = unescape_git_path(line[len("copy from ") :])
            idx += 1
            continue
        if line.startswith("copy to "):
            cur["type"] = "renamed"
            cur["new_path"] = unescape_git_path(line[len("copy to ") :])
            idx += 1
            continue
        if line.startswith("Binary files ") or line == "GIT binary patch":
            cur["is_binary"] = True
            cur["type"] = "binary"
            idx += 1
            continue

        m_hunk = HUNK_HEADER_RE.match(line)
        if m_hunk:
            old_start = int(m_hunk.group(1))
            old_count = int(m_hunk.group(2)) if m_hunk.group(2) is not None else 1
            new_start = int(m_hunk.group(3))
            new_count = int(m_hunk.group(4)) if m_hunk.group(4) is not None else 1
            old_cur = old_start
            new_cur = new_start
            old_rem = old_count
            new_rem = new_count
            in_hunk = True
            folio += 1
            cur["lines"].append(
                {
                    "n": folio,
                    "cls": "diff-hunk",
                    "old_line": None,
                    "new_line": None,
                    "text": line,
                }
            )
            idx += 1
            continue

        idx += 1

    flush_current()
    return files


# ============================================================
# 2. Line Spec Parsing & Formatting
# ============================================================


def parse_line_spec_strict(spec: Any) -> Tuple[Set[int], List[str]]:
    """data-n 指定文字列（例: "3,7-12"）を厳格に解析する。不正トークンがあればエラーを返す。"""
    nums: Set[int] = set()
    errs: List[str] = []
    if spec is None:
        return nums, errs
    if isinstance(spec, int) and not isinstance(spec, bool):
        if spec <= 0:
            return nums, [f"行番号は 1 以上である必要があります: {spec}"]
        return {spec}, []
    if not isinstance(spec, str):
        return nums, [f"行指定は文字列である必要があります: {spec!r}"]
    stripped = spec.strip()
    if not stripped:
        return nums, []
    for raw_part in stripped.split(","):
        part = raw_part.strip()
        if not part:
            errs.append(f"空の行指定トークンが含まれています: {spec!r}")
            continue
        if "-" in part:
            pieces = part.split("-")
            if len(pieces) != 2 or not pieces[0].strip().isdigit() or not pieces[1].strip().isdigit():
                errs.append(f"不正な行レンジ指定です: {part!r}")
                continue
            lo = int(pieces[0].strip())
            hi = int(pieces[1].strip())
            if lo <= 0 or hi <= 0:
                errs.append(f"行番号は 1 以上である必要があります: {part!r}")
                continue
            if lo > hi:
                lo, hi = hi, lo
            nums.update(range(lo, hi + 1))
        else:
            if not part.isdigit():
                errs.append(f"不正な行番号指定です: {part!r}")
                continue
            val = int(part)
            if val <= 0:
                errs.append(f"行番号は 1 以上である必要があります: {part!r}")
                continue
            nums.add(val)
    return nums, errs


def _compress_runs(nums: Sequence[int]) -> str:
    ordered = sorted(set(nums))
    if not ordered:
        return ""
    runs: List[Tuple[int, int]] = []
    start = prev = ordered[0]
    for n in ordered[1:]:
        if n == prev + 1:
            prev = n
            continue
        runs.append((start, prev))
        start = prev = n
    runs.append((start, prev))
    return ", ".join(str(lo) if lo == hi else f"{lo}–{hi}" for lo, hi in runs)


def format_source_range_label(data_ns: Set[int], diff_file: Optional[Dict[str, Any]]) -> str:
    """data-n 集合から人間可読なソース行レンジ（L24–60 等）を優先生成し、削除専用行は diff 連番で示す。"""
    if not data_ns:
        return ""
    if diff_file is None:
        return f"#{_compress_runs(sorted(data_ns))}"
    by_n = {ln["n"]: ln for ln in diff_file["lines"]}
    new_lines: List[int] = []
    old_lines: List[int] = []
    for n in sorted(data_ns):
        ln = by_n.get(n)
        if not ln:
            continue
        if ln["new_line"] is not None:
            new_lines.append(ln["new_line"])
        elif ln["old_line"] is not None:
            old_lines.append(ln["old_line"])
    if new_lines:
        return f"L{_compress_runs(new_lines)}"
    if old_lines:
        return f"旧L{_compress_runs(old_lines)}"
    return f"diff #{_compress_runs(sorted(data_ns))}"


# ============================================================
# 3. Safe Inline Markdown & Inline SVG Sanitizer
# ============================================================


def render_inline_markdown(text: str) -> str:
    """生 HTML を必ずエスケープした上で軽量 Markdown（`code` / **bold** / 箇条書き / 段落）を安全に HTML 化する。"""
    if not text:
        return ""

    def format_inline(line: str) -> str:
        escaped = html.escape(line, quote=False)
        code_tokens: List[str] = []

        def _stash_code(m: re.Match[str]) -> str:
            idx = len(code_tokens)
            code_tokens.append(f"<code>{m.group(1)}</code>")
            return f"\x00CODE{idx}\x00"

        escaped = re.sub(r"`([^`]+)`", _stash_code, escaped)
        escaped = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", escaped)
        for idx, tok in enumerate(code_tokens):
            escaped = escaped.replace(f"\x00CODE{idx}\x00", tok)
        return escaped

    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    blocks: List[str] = []
    para_buf: List[str] = []
    list_buf: List[str] = []

    def flush_para() -> None:
        if para_buf:
            joined = "<br>".join(format_inline(ln) for ln in para_buf)
            blocks.append(f"<p>{joined}</p>")
            para_buf.clear()

    def flush_list() -> None:
        if list_buf:
            items = "".join(f"<li>{format_inline(item)}</li>" for item in list_buf)
            blocks.append(f"<ul>{items}</ul>")
            list_buf.clear()

    for raw in lines:
        stripped = raw.strip()
        if not stripped:
            flush_para()
            flush_list()
            continue
        m_li = re.match(r"^[-*]\s+(.+)$", stripped)
        if m_li:
            flush_para()
            list_buf.append(m_li.group(1))
        else:
            flush_list()
            para_buf.append(stripped)

    flush_para()
    flush_list()
    return "\n".join(blocks)


def _local_tag_name(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _sanitize_css_text(css_text: str) -> str:
    """SVG 内 style 文字列から外部通信・スクリプト実行を完全に除去する。"""
    cleaned = re.sub(r"@import\b[^;]*;?", "", css_text, flags=re.IGNORECASE)
    cleaned = re.sub(r"expression\s*\([^)]*\)", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(?:javascript|vbscript|data)\s*:", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(?:-moz-binding|behavior)\s*:[^;]*;?", "", cleaned, flags=re.IGNORECASE)

    def _safe_url(m: re.Match[str]) -> str:
        val = m.group(1).strip().strip("\"'")
        if LOCAL_FRAGMENT_RE.match(val):
            return f"url({val})"
        return ""

    cleaned = re.sub(r"url\s*\(([^)]*)\)", _safe_url, cleaned, flags=re.IGNORECASE)
    return cleaned


def sanitize_svg(raw_svg: str) -> str:
    """インライン SVG を厳格サニタイズする（危険タグ/on*/外部URL除去、data-file/data-lines 保持）。"""
    if not isinstance(raw_svg, str) or not raw_svg.strip():
        raise BriefingError("SVG コンテンツが空です。")
    if re.search(r"<!(?:DOCTYPE|ENTITY)\b", raw_svg, re.IGNORECASE):
        raise BriefingError("安全上の理由により DOCTYPE / ENTITY を含む SVG は拒否されました。")

    try:
        root = ET.fromstring(raw_svg.strip())
    except ET.ParseError as exc:
        raise BriefingError(f"インライン SVG の XML 構文エラーです: {exc}") from exc

    if _local_tag_name(root.tag).lower() != "svg":
        raise BriefingError("インライン SVG のルート要素は <svg> である必要があります。")

    ET.register_namespace("", "http://www.w3.org/2000/svg")

    def clean_element(el: ET.Element) -> Optional[ET.Element]:
        lname = _local_tag_name(el.tag).lower()
        if lname in DANGEROUS_SVG_TAGS or lname not in ALLOWED_SVG_TAGS:
            return None

        # Normalize tag to clean SVG namespace-free name for predictable HTML5 inline SVG
        new_el = ET.Element(lname)
        new_el.text = _sanitize_css_text(el.text) if (lname == "style" and el.text) else el.text
        new_el.tail = el.tail

        has_click_link = False
        for attr_key, attr_val in el.attrib.items():
            attr_local = _local_tag_name(attr_key)
            attr_lower = attr_local.lower()

            # Block all event handlers (onclick, onload, onerror, ...)
            if attr_lower.startswith("on"):
                continue

            # Block external or unsafe URLs in href / xlink:href / src / ...
            if attr_lower in SVG_URL_ATTRS:
                val_strip = attr_val.strip()
                if not LOCAL_FRAGMENT_RE.match(val_strip):
                    continue
                new_el.set("href" if attr_lower == "href" else attr_local, val_strip)
                continue

            # Sanitize inline style
            if attr_lower == "style":
                safe_style = _sanitize_css_text(attr_val)
                if safe_style.strip():
                    new_el.set("style", safe_style)
                continue

            # Block any attribute value containing javascript:/vbscript:/data: or external http(s)://
            val_lower = attr_val.strip().lower()
            if re.search(r"(?:javascript|vbscript|data)\s*:", val_lower):
                continue
            if attr_lower not in ("xmlns",) and re.search(r"https?://", val_lower):
                continue
            if re.search(r"url\s*\(", val_lower):
                attr_val = _sanitize_css_text(attr_val)

            if attr_lower in ("data-file", "data-lines"):
                has_click_link = True

            # Skip redundant xmlns declarations except root
            if attr_lower == "xmlns":
                continue
            new_el.set(attr_local, attr_val)

        if has_click_link:
            existing_cls = new_el.get("class", "")
            cls_tokens = existing_cls.split()
            if "svg-clickable" not in cls_tokens:
                cls_tokens.append("svg-clickable")
            new_el.set("class", " ".join(cls_tokens))
            if not new_el.get("role"):
                new_el.set("role", "button")
            if not new_el.get("tabindex"):
                new_el.set("tabindex", "0")

        for child in list(el):
            cleaned_child = clean_element(child)
            if cleaned_child is not None:
                new_el.append(cleaned_child)

        return new_el

    cleaned_root = clean_element(root)
    if cleaned_root is None:
        raise BriefingError("サニタイズ後に有効な <svg> 要素が残りませんでした。")
    cleaned_root.set("xmlns", "http://www.w3.org/2000/svg")
    return ET.tostring(cleaned_root, encoding="unicode", method="xml")


# ============================================================
# 4. Local Image Base64 Embedding
# ============================================================


def embed_local_image(image_path: str, search_dirs: Sequence[Optional[Path]]) -> str:
    """ローカル画像を解決して Base64 Data URI へ変換する（SVG はサニタイズ後にエンコード）。"""
    raw_p = Path(image_path)
    resolved: Optional[Path] = None
    if raw_p.is_absolute():
        if raw_p.is_file():
            resolved = raw_p
    else:
        for base in search_dirs:
            if base is None:
                continue
            cand = base / raw_p
            if cand.is_file():
                resolved = cand
                break

    if resolved is None:
        raise BriefingError(f"指定された画像ファイルが見つかりません: {image_path}")

    ext = resolved.suffix.lower()
    mime = ALLOWED_IMAGE_MIMES.get(ext)
    if mime is None:
        raise BriefingError(
            f"未対応の画像形式です ({ext}): {image_path}（対応: {', '.join(sorted(ALLOWED_IMAGE_MIMES))}）"
        )

    size = resolved.stat().st_size
    if size > MAX_IMAGE_BYTES:
        raise BriefingError(f"画像サイズが上限（10MB）を超えています: {image_path} ({size} bytes)")

    raw_bytes = resolved.read_bytes()
    if ext == ".svg":
        safe_svg = sanitize_svg(raw_bytes.decode("utf-8", errors="replace"))
        b64 = base64.b64encode(safe_svg.encode("utf-8")).decode("ascii")
    else:
        b64 = base64.b64encode(raw_bytes).decode("ascii")
    return f"data:{mime};base64,{b64}"


# ============================================================
# 5. CJK-Aware Deterministic Python SVG Renderers
# ============================================================


def _estimate_text_px(text: str, font_size: float = 13.0) -> float:
    width = 0.0
    for ch in text:
        eaw = unicodedata.east_asian_width(ch)
        if eaw in ("W", "F"):
            width += font_size * 1.02
        elif ch == " ":
            width += font_size * 0.34
        else:
            width += font_size * 0.60
    return width


def _is_wide_char(ch: str) -> bool:
    return unicodedata.east_asian_width(ch) in ("W", "F")


def _find_natural_break(seg: str, fit_end: int) -> int:
    """区切り文字・CamelCase 境界・和欧境界を優先して自然な折り返し位置を返す。"""
    min_break = max(2, int(fit_end * 0.4))

    # Tier 1: whitespace or delimiter characters (break after delimiter or before opening paren)
    for i in range(fit_end, min_break - 1, -1):
        prev_ch = seg[i - 1]
        cur_ch = seg[i] if i < len(seg) else ""
        if prev_ch in (" ", "\u3000", "/", ":", "：", "・", "、", "-", "_", "."):
            return i
        if cur_ch in ("(", "（"):
            return i

    # Tier 2: CamelCase / acronym word boundary (e.g. calculate|Invoice, HTTP|Server)
    for i in range(fit_end, min_break - 1, -1):
        if i >= len(seg):
            continue
        prev_ch = seg[i - 1]
        cur_ch = seg[i]
        nxt_ch = seg[i + 1] if i + 1 < len(seg) else ""
        if prev_ch.islower() and cur_ch.isupper():
            return i
        if prev_ch.isupper() and cur_ch.isupper() and nxt_ch.islower():
            return i

    # Tier 3: CJK <-> ASCII alphanumeric boundary
    for i in range(fit_end, min_break - 1, -1):
        if i >= len(seg):
            continue
        if _is_wide_char(seg[i - 1]) != _is_wide_char(seg[i]):
            return i

    # Fallback: avoid leaving a 1-2 char stub when splitting a longer word
    rem = len(seg) - fit_end
    if 1 <= rem <= 2 and fit_end - 2 >= min_break:
        return fit_end - 2
    return fit_end


def _wrap_label_lines(text: str, max_px: float, font_size: float = 13.0, max_lines: int = 3) -> List[str]:
    if not text:
        return [""]
    out: List[str] = []
    for raw_seg in text.splitlines():
        rem = raw_seg.strip()
        if not rem:
            continue
        while rem and len(out) < max_lines:
            if _estimate_text_px(rem, font_size) <= max_px:
                out.append(rem)
                rem = ""
                break
            # Find largest prefix index that fits within max_px
            fit_end = 1
            for i in range(1, len(rem) + 1):
                if _estimate_text_px(rem[:i], font_size) <= max_px:
                    fit_end = i
                else:
                    break
            # Final allowed line: keep what fits with ellipsis if still overflowing
            if len(out) == max_lines - 1:
                ell_px = _estimate_text_px("…", font_size)
                cut = fit_end
                while cut > 1 and _estimate_text_px(rem[:cut], font_size) + ell_px > max_px:
                    cut -= 1
                out.append(rem[:cut].rstrip() + "…")
                rem = ""
                break
            brk = _find_natural_break(rem, fit_end)
            head = rem[:brk].rstrip()
            tail = rem[brk:].lstrip()
            if not head:
                head = rem[:fit_end]
                tail = rem[fit_end:].lstrip()
            out.append(head)
            rem = tail
        if len(out) >= max_lines:
            break
    return out or [""]


def _tone_style(tone: str) -> Tuple[str, str, str]:
    """(fill, stroke, glyph_prefix) for No-Hue-Only semantic diagram nodes."""
    mapping = {
        "added": ("var(--svg-added-fill)", "var(--svg-added-stroke)", "+ "),
        "modified": ("var(--svg-mod-fill)", "var(--svg-mod-stroke)", "~ "),
        "risk": ("var(--svg-risk-fill)", "var(--svg-risk-stroke)", "! "),
        "accent": ("var(--svg-accent-fill)", "var(--svg-accent-stroke)", ""),
        "base": ("var(--svg-base-fill)", "var(--svg-base-stroke)", ""),
    }
    return mapping.get(tone, mapping["base"])


def render_flow_spec_svg(spec: Dict[str, Any], uid: str) -> str:
    """構造化 flow_spec（Before/After グループまたはフラットフロー）から重なりゼロの SVG を生成する。"""
    groups = spec.get("groups")
    if isinstance(groups, list) and groups:
        return _render_grouped_flow_svg(groups, uid)

    nodes = spec.get("nodes") or []
    edges = spec.get("edges") or []
    direction = str(spec.get("direction", "LR")).upper()
    if not nodes:
        raise BriefingError("flow_spec に nodes または groups が必要です。")
    return _render_single_flow_svg(nodes, edges, direction=direction, uid=uid)


def _topo_layers(nodes: Sequence[Dict[str, Any]], edges: Sequence[Dict[str, Any]]) -> List[List[Dict[str, Any]]]:
    node_map = {str(n["id"]): n for n in nodes if "id" in n}
    order = [str(n["id"]) for n in nodes if "id" in n]
    indeg: Dict[str, int] = {nid: 0 for nid in order}
    adj: Dict[str, List[str]] = {nid: [] for nid in order}
    for e in edges:
        src = str(e.get("from", ""))
        dst = str(e.get("to", ""))
        if src in node_map and dst in node_map and src != dst:
            adj[src].append(dst)
            indeg[dst] += 1

    depth: Dict[str, int] = {nid: 0 for nid in order}
    queue = [nid for nid in order if indeg[nid] == 0]
    visited: Set[str] = set()
    while queue:
        u = queue.pop(0)
        visited.add(u)
        for v in adj[u]:
            depth[v] = max(depth[v], depth[u] + 1)
            indeg[v] -= 1
            if indeg[v] == 0:
                queue.append(v)

    # Fallback for cycles: preserve input order incrementally
    if len(visited) < len(order):
        max_d = max(depth.values(), default=0)
        for nid in order:
            if nid not in visited:
                max_d += 1
                depth[nid] = max_d

    max_layer = max(depth.values(), default=0)
    layers: List[List[Dict[str, Any]]] = [[] for _ in range(max_layer + 1)]
    for nid in order:
        layers[depth[nid]].append(node_map[nid])
    return [lyr for lyr in layers if lyr]


def _layout_flow_box(
    nodes: Sequence[Dict[str, Any]],
    edges: Sequence[Dict[str, Any]],
    direction: str,
    x_offset: float,
    y_offset: float,
    marker_id: str,
) -> Tuple[List[str], float, float]:
    layers = _topo_layers(nodes, edges)
    font_sz = 12.5
    sub_sz = 10.5
    max_text_px = 184.0
    base_pad_x = 15.0
    clickable_pad_x = 22.0
    base_pad_y = 10.0
    clickable_pad_y = 12.0

    # Measure each node (extra breathing room on clickable nodes to keep top-right dot clear of text)
    node_dims: Dict[str, Tuple[float, float, List[str], Optional[str], float]] = {}
    for n in nodes:
        nid = str(n["id"])
        tone = str(n.get("tone", "base"))
        _, _, glyph = _tone_style(tone)
        is_clickable = bool(str(n.get("file", "")).strip())
        pad_x = clickable_pad_x if is_clickable else base_pad_x
        pad_y = clickable_pad_y if is_clickable else base_pad_y
        label_lines = _wrap_label_lines(glyph + str(n.get("label", nid)), max_text_px, font_sz, max_lines=3)
        sub = str(n.get("sublabel", "")).strip() or None
        w = max((_estimate_text_px(ln, font_sz) for ln in label_lines), default=60.0)
        if sub:
            w = max(w, _estimate_text_px(sub, sub_sz))
        w = max(112.0, min(244.0, w + pad_x * 2))
        h = len(label_lines) * 17.5 + (15.5 if sub else 0.0) + pad_y * 2
        node_dims[nid] = (w, h, label_lines, sub, pad_y)

    positions: Dict[str, Tuple[float, float, float, float]] = {}  # nid -> (x, y, w, h)
    gap_main = 64.0
    gap_cross = 20.0

    # Compute edge-label-aware horizontal gap for LR
    if direction == "LR":
        edge_max_lbl = max((_estimate_text_px(str(e.get("label", "")), 10.5) for e in edges), default=0.0)
        gap_main = max(56.0, min(124.0, edge_max_lbl + 28.0))

        layer_widths = [max(node_dims[str(n["id"])][0] for n in lyr) for lyr in layers]
        layer_heights = [
            sum(node_dims[str(n["id"])][1] for n in lyr) + gap_cross * max(0, len(lyr) - 1) for lyr in layers
        ]
        total_h = max(layer_heights, default=60.0)
        cur_x = x_offset
        for lyr_idx, lyr in enumerate(layers):
            lw = layer_widths[lyr_idx]
            lh = layer_heights[lyr_idx]
            cur_y = y_offset + (total_h - lh) / 2.0
            for n in lyr:
                nid = str(n["id"])
                w, h, _, _, _ = node_dims[nid]
                nx = cur_x + (lw - w) / 2.0
                positions[nid] = (nx, cur_y, w, h)
                cur_y += h + gap_cross
            cur_x += lw + gap_main
        total_w = max(0.0, cur_x - gap_main - x_offset) if layers else 0.0
    else:
        gap_main = 46.0
        layer_heights = [max(node_dims[str(n["id"])][1] for n in lyr) for lyr in layers]
        layer_widths = [
            sum(node_dims[str(n["id"])][0] for n in lyr) + gap_cross * max(0, len(lyr) - 1) for lyr in layers
        ]
        total_w = max(layer_widths, default=140.0)
        cur_y = y_offset
        for lyr_idx, lyr in enumerate(layers):
            lh = layer_heights[lyr_idx]
            lw = layer_widths[lyr_idx]
            cur_x = x_offset + (total_w - lw) / 2.0
            for n in lyr:
                nid = str(n["id"])
                w, h, _, _, _ = node_dims[nid]
                ny = cur_y + (lh - h) / 2.0
                positions[nid] = (cur_x, ny, w, h)
                cur_x += w + gap_cross
            cur_y += lh + gap_main
        total_h = max(0.0, cur_y - gap_main - y_offset) if layers else 0.0

    svg_parts: List[str] = []

    # Render edges first (behind nodes)
    for e in edges:
        src = str(e.get("from", ""))
        dst = str(e.get("to", ""))
        if src not in positions or dst not in positions:
            continue
        sx, sy, sw, sh = positions[src]
        dx, dy, dw, dh = positions[dst]
        if direction == "LR":
            x1, y1 = sx + sw, sy + sh / 2.0
            x2, y2 = dx, dy + dh / 2.0
            cx = (x1 + x2) / 2.0
            path_d = f"M {x1:.1f} {y1:.1f} C {cx:.1f} {y1:.1f}, {cx:.1f} {y2:.1f}, {x2 - 4:.1f} {y2:.1f}"
            mx, my = cx, (y1 + y2) / 2.0
        else:
            x1, y1 = sx + sw / 2.0, sy + sh
            x2, y2 = dx + dw / 2.0, dy
            cy = (y1 + y2) / 2.0
            path_d = f"M {x1:.1f} {y1:.1f} C {x1:.1f} {cy:.1f}, {x2:.1f} {cy:.1f}, {x2:.1f} {y2 - 4:.1f}"
            mx, my = (x1 + x2) / 2.0, cy

        stroke_dash = ' stroke-dasharray="4 3"' if e.get("style") == "dashed" else ""
        svg_parts.append(
            f'<path d="{path_d}" fill="none" stroke="var(--hairline-strong)" '
            f'stroke-width="1.6"{stroke_dash} marker-end="url(#{marker_id})"/>'
        )
        lbl = str(e.get("label", "")).strip()
        if lbl:
            lw = _estimate_text_px(lbl, 10.5) + 10.0
            lh = 18.0
            svg_parts.append(
                f'<rect x="{mx - lw / 2:.1f}" y="{my - lh / 2:.1f}" width="{lw:.1f}" height="{lh:.1f}" '
                f'rx="4" fill="var(--svg-bg)" stroke="var(--hairline)" stroke-width="1"/>'
            )
            svg_parts.append(
                f'<text x="{mx:.1f}" y="{my + 3.8:.1f}" text-anchor="middle" font-size="10.5" '
                f'fill="var(--ink-2)">{html.escape(lbl, quote=False)}</text>'
            )

    # Render nodes
    for n in nodes:
        nid = str(n["id"])
        if nid not in positions:
            continue
        x, y, w, h = positions[nid]
        _, _, label_lines, sub, node_pad_y = node_dims[nid]
        tone = str(n.get("tone", "base"))
        fill, stroke, _ = _tone_style(tone)
        file_ref = str(n.get("file", "")).strip()
        lines_ref = str(n.get("lines", "")).strip()
        if file_ref:
            g_attrs = (
                f' class="svg-node svg-clickable" role="button" tabindex="0"'
                f' data-file="{html.escape(file_ref, quote=True)}"'
                f' data-lines="{html.escape(lines_ref, quote=True)}"'
                f' data-label="{html.escape(str(n.get("label", nid)), quote=True)}"'
            )
        else:
            g_attrs = ' class="svg-node"'

        node_svg = [
            f"<g{g_attrs}>",
            f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="6" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.8"/>',
        ]
        if file_ref:
            node_svg.append(
                f'<circle cx="{x + w - 8.5:.1f}" cy="{y + 8.5:.1f}" r="3.0" fill="var(--accent)"/>'
            )
        text_y = y + node_pad_y + 13.0
        for ln in label_lines:
            node_svg.append(
                f'<text x="{x + w / 2:.1f}" y="{text_y:.1f}" text-anchor="middle" '
                f'font-size="{font_sz}" font-weight="600" fill="var(--svg-node-ink)">'
                f"{html.escape(ln, quote=False)}</text>"
            )
            text_y += 17.5
        if sub:
            node_svg.append(
                f'<text x="{x + w / 2:.1f}" y="{text_y - 1:.1f}" text-anchor="middle" '
                f'font-size="{sub_sz}" fill="var(--muted)">{html.escape(sub, quote=False)}</text>'
            )
        node_svg.append("</g>")
        svg_parts.append("".join(node_svg))

    return svg_parts, total_w, total_h


def _render_single_flow_svg(
    nodes: Sequence[Dict[str, Any]],
    edges: Sequence[Dict[str, Any]],
    direction: str,
    uid: str,
) -> str:
    marker_id = f"arrow-{uid}"
    margin = 16.0
    parts, content_w, content_h = _layout_flow_box(nodes, edges, direction, margin, margin, marker_id)
    vb_w = max(240.0, content_w + margin * 2)
    vb_h = max(84.0, content_h + margin * 2)
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb_w:.0f} {vb_h:.0f}" '
        f'width="{vb_w:.0f}" role="img" aria-label="フロー図">'
        f"<defs>"
        f'<marker id="{marker_id}" viewBox="0 0 10 10" refX="8" refY="5" '
        f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="var(--hairline-strong)"/>'
        f"</marker>"
        f"</defs>"
        + "\n".join(parts)
        + "</svg>"
    )


def _render_grouped_flow_svg(groups: Sequence[Dict[str, Any]], uid: str) -> str:
    """Before / After などのグループを上下 2 段に整列した SVG を生成する（狭い左ペインでも潰れない）。"""
    marker_id = f"arrow-{uid}"
    outer_pad = 14.0
    group_pad_x = 16.0
    group_pad_top = 34.0
    group_pad_bottom = 16.0
    group_gap = 16.0

    rendered_groups: List[Tuple[Dict[str, Any], List[str], float, float, float]] = []
    max_w = 280.0
    cur_y = outer_pad

    for grp in groups:
        g_nodes = grp.get("nodes") or []
        g_edges = grp.get("edges") or []
        g_dir = str(grp.get("direction", "LR")).upper()
        parts, cw, ch = _layout_flow_box(
            g_nodes,
            g_edges,
            g_dir,
            outer_pad + group_pad_x,
            cur_y + group_pad_top,
            marker_id,
        )
        title = str(grp.get("title", "")).strip()
        title_w = _estimate_text_px(title, 12.0) + 24.0
        box_w = max(cw + group_pad_x * 2, title_w)
        box_h = ch + group_pad_top + group_pad_bottom
        max_w = max(max_w, box_w)
        rendered_groups.append((grp, parts, cur_y, box_w, box_h))
        cur_y += box_h + group_gap

    vb_w = max_w + outer_pad * 2
    vb_h = max(120.0, cur_y - group_gap + outer_pad)

    all_parts: List[str] = []
    for grp, parts, gy, _bw, bh in rendered_groups:
        tone = str(grp.get("tone", "base"))
        stroke = "var(--accent-border)" if tone == "accent" else "var(--hairline-strong)"
        dash = "" if tone == "accent" else ' stroke-dasharray="5 3"'
        title = str(grp.get("title", "")).strip()
        all_parts.append(
            f'<rect x="{outer_pad:.1f}" y="{gy:.1f}" width="{max_w:.1f}" height="{bh:.1f}" '
            f'rx="8" fill="var(--paper)" stroke="{stroke}" stroke-width="1.3"{dash}/>'
        )
        if title:
            all_parts.append(
                f'<text x="{outer_pad + 12:.1f}" y="{gy + 21:.1f}" font-size="12" font-weight="700" '
                f'fill="{"var(--accent-ink)" if tone == "accent" else "var(--ink-2)"}">'
                f"{html.escape(title, quote=False)}</text>"
            )
        all_parts.extend(parts)

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {vb_w:.0f} {vb_h:.0f}" '
        f'width="{vb_w:.0f}" role="img" aria-label="構造比較フロー図">'
        f"<defs>"
        f'<marker id="{marker_id}" viewBox="0 0 10 10" refX="8" refY="5" '
        f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="var(--hairline-strong)"/>'
        f"</marker>"
        f"</defs>"
        + "\n".join(all_parts)
        + "</svg>"
    )


def render_sequence_spec_svg(spec: Dict[str, Any], uid: str) -> str:
    """sequence_spec（participants + messages）から重なりゼロのシーケンス図 SVG を生成する。"""
    participants = spec.get("participants") or []
    messages = spec.get("messages") or []
    if not participants:
        raise BriefingError("sequence_spec には participants が必要です。")

    marker_id = f"seq-arrow-{uid}"
    pad_x = 18.0
    top_y = 14.0
    box_h = 34.0
    row_h = 46.0

    # Calculate per-participant box widths & horizontal spacing (extra room for clickable dot)
    p_widths: List[float] = []
    for p in participants:
        lbl = str(p.get("label", p.get("id", "")))
        extra = 38.0 if str(p.get("file", "")).strip() else 24.0
        p_widths.append(max(96.0, min(220.0, _estimate_text_px(lbl, 12.0) + extra)))

    # Ensure gaps between adjacent participants can hold message labels comfortably
    max_msg_px = max((_estimate_text_px(str(m.get("label", "")), 11.0) for m in messages), default=90.0)
    col_step = max(136.0, min(200.0, max_msg_px * 0.65 + 48.0))

    centers: Dict[str, float] = {}
    cur_x = pad_x + p_widths[0] / 2.0
    for i, p in enumerate(participants):
        pid = str(p["id"])
        if i > 0:
            min_sep = (p_widths[i - 1] + p_widths[i]) / 2.0 + 24.0
            cur_x += max(col_step, min_sep)
        centers[pid] = cur_x

    total_w = cur_x + p_widths[-1] / 2.0 + pad_x + 24.0
    lifeline_top = top_y + box_h
    lifeline_bottom = lifeline_top + max(1, len(messages)) * row_h + 24.0
    total_h = lifeline_bottom + 14.0

    parts: List[str] = []

    # Lifelines
    for p in participants:
        cx = centers[str(p["id"])]
        parts.append(
            f'<line x1="{cx:.1f}" y1="{lifeline_top:.1f}" x2="{cx:.1f}" y2="{lifeline_bottom:.1f}" '
            f'stroke="var(--hairline-strong)" stroke-width="1.2" stroke-dasharray="4 4"/>'
        )

    # Participant boxes
    for i, p in enumerate(participants):
        pid = str(p["id"])
        lbl = str(p.get("label", pid))
        cx = centers[pid]
        bw = p_widths[i]
        bx = cx - bw / 2.0
        file_ref = str(p.get("file", "")).strip()
        lines_ref = str(p.get("lines", "")).strip()
        if file_ref:
            g_attrs = (
                f' class="svg-node svg-clickable" role="button" tabindex="0"'
                f' data-file="{html.escape(file_ref, quote=True)}"'
                f' data-lines="{html.escape(lines_ref, quote=True)}"'
                f' data-label="{html.escape(lbl, quote=True)}"'
            )
        else:
            g_attrs = ' class="svg-node"'
        parts.append(
            f"<g{g_attrs}>"
            f'<rect x="{bx:.1f}" y="{top_y:.1f}" width="{bw:.1f}" height="{box_h:.1f}" rx="5" '
            f'fill="var(--svg-base-fill)" stroke="var(--svg-base-stroke)" stroke-width="1.5"/>'
            + (
                f'<circle cx="{bx + bw - 8:.1f}" cy="{top_y + 8:.1f}" r="3" fill="var(--accent)"/>'
                if file_ref
                else ""
            )
            + f'<text x="{cx:.1f}" y="{top_y + 21.5:.1f}" text-anchor="middle" font-size="12" '
            f'font-weight="650" fill="var(--svg-node-ink)">{html.escape(lbl, quote=False)}</text>'
            f"</g>"
        )

    # Messages
    for m_idx, msg in enumerate(messages):
        src = str(msg.get("from", ""))
        dst = str(msg.get("to", ""))
        if src not in centers or dst not in centers:
            continue
        y = lifeline_top + 28.0 + m_idx * row_h
        x1 = centers[src]
        x2 = centers[dst]
        tone = str(msg.get("tone", "base"))
        _, stroke_col, _ = _tone_style(tone)
        stroke = stroke_col if tone != "base" else "var(--ink-2)"
        dashed = ' stroke-dasharray="5 3"' if msg.get("style") == "dashed" else ""
        lbl = f"{m_idx + 1}. {str(msg.get('label', '')).strip()}"
        file_ref = str(msg.get("file", "")).strip()
        lines_ref = str(msg.get("lines", "")).strip()
        if file_ref:
            g_attrs = (
                f' class="svg-clickable" role="button" tabindex="0"'
                f' data-file="{html.escape(file_ref, quote=True)}"'
                f' data-lines="{html.escape(lines_ref, quote=True)}"'
                f' data-label="{html.escape(lbl, quote=True)}"'
            )
        else:
            g_attrs = ""

        if src == dst:
            loop_w = 42.0
            path_d = (
                f"M {x1:.1f} {y - 8:.1f} L {x1 + loop_w:.1f} {y - 8:.1f} "
                f"L {x1 + loop_w:.1f} {y + 10:.1f} L {x1 + 4:.1f} {y + 10:.1f}"
            )
            arrow_svg = (
                f'<path d="{path_d}" fill="none" stroke="{stroke}" stroke-width="1.6"{dashed} '
                f'marker-end="url(#{marker_id})"/>'
            )
            lx = x1 + loop_w + 8.0
            anchor = "start"
            pill_x = lx - 4.0
        else:
            end_x = x2 - 5.0 if x2 > x1 else x2 + 5.0
            arrow_svg = (
                f'<line x1="{x1:.1f}" y1="{y:.1f}" x2="{end_x:.1f}" y2="{y:.1f}" '
                f'stroke="{stroke}" stroke-width="1.6"{dashed} marker-end="url(#{marker_id})"/>'
            )
            lx = (x1 + x2) / 2.0
            anchor = "middle"
            lw = _estimate_text_px(lbl, 11.0) + 12.0
            pill_x = lx - lw / 2.0

        lw = _estimate_text_px(lbl, 11.0) + 12.0
        parts.append(
            f"<g{g_attrs}>"
            + arrow_svg
            + f'<rect x="{pill_x:.1f}" y="{y - 22:.1f}" width="{lw:.1f}" height="18" rx="4" '
            f'fill="var(--svg-bg)" stroke="{"var(--accent-border)" if file_ref else "var(--hairline)"}" stroke-width="1"/>'
            + f'<text x="{lx:.1f}" y="{y - 9.5:.1f}" text-anchor="{anchor}" font-size="11" '
            f'fill="var(--ink)">{html.escape(lbl, quote=False)}</text>'
            + "</g>"
        )

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {total_w:.0f} {total_h:.0f}" '
        f'width="{total_w:.0f}" role="img" aria-label="シーケンス図">'
        f"<defs>"
        f'<marker id="{marker_id}" viewBox="0 0 10 10" refX="8" refY="5" '
        f'markerWidth="7" markerHeight="7" orient="auto-start-reverse">'
        f'<path d="M 0 1.5 L 9 5 L 0 8.5 z" fill="var(--ink-2)"/>'
        f"</marker>"
        f"</defs>"
        + "\n".join(parts)
        + "</svg>"
    )


def render_triage_charts_html(triage: Dict[str, Any]) -> str:
    """triage.json から Layer 2 用の決定論的 SVG グラフ（構成比バー・レイヤー別変更量・ファイル別上位）を生成する。"""
    summary = triage.get("summary") or {}
    total_lines = max(1, int(summary.get("total_lines") or 0))
    must_lines = int(summary.get("must_read_lines") or 0)
    skim_lines = int(summary.get("skim_lines") or 0)
    skip_lines = int(summary.get("safe_to_skip_lines") or 0)
    must_files = int(summary.get("must_read_files") or 0)
    skim_files = int(summary.get("skim_files") or 0)
    skip_files = int(summary.get("safe_to_skip_files") or 0)

    blocks: List[str] = []

    # 1. Stacked horizontal proportion bar (Must-Read / Skim / Safe-to-Skip)
    bar_w = 460.0
    segments = [
        ("Must-Read", must_lines, must_files, "var(--accent)", "#0f766e"),
        ("Skim", skim_lines, skim_files, "var(--cat-design)", "#0369a1"),
        ("Safe-to-Skip", skip_lines, skip_files, "var(--hairline-strong)", "#9ca3af"),
    ]
    x = 0.0
    rects: List[str] = []
    for name, lines_cnt, _fcnt, fill, _fallback in segments:
        if lines_cnt <= 0:
            continue
        seg_w = max(3.0, (lines_cnt / total_lines) * bar_w)
        if x + seg_w > bar_w:
            seg_w = max(0.0, bar_w - x)
        rects.append(
            f'<rect x="{x:.1f}" y="0" width="{seg_w:.1f}" height="18" fill="{fill}">'
            f"<title>{name}: {lines_cnt}行</title></rect>"
        )
        x += seg_w

    legend_items: List[str] = []
    for name, lines_cnt, fcnt, fill, _ in segments:
        pct = round((lines_cnt / total_lines) * 100.0, 1) if summary.get("total_lines") else 0.0
        legend_items.append(
            f'<span style="display:inline-flex;align-items:center;gap:5px;margin-right:12px;font-size:0.76rem;color:var(--ink-2);">'
            f'<span style="width:9px;height:9px;border-radius:2px;background:{fill};display:inline-block;"></span>'
            f"{name}: {fcnt}件 / {lines_cnt:,}行 ({pct}%)</span>"
        )

    blocks.append(
        '<div><div class="sub-block-title">差分内訳（読む対象 vs 除外ノイズ）</div>'
        '<div class="visual-frame">'
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {bar_w:.0f} 20" width="100%" height="20" role="img" aria-label="差分構成比グラフ">'
        f'<clipPath id="triage-bar-clip"><rect x="0" y="0" width="{bar_w:.0f}" height="18" rx="4"/></clipPath>'
        f'<g clip-path="url(#triage-bar-clip)">{"".join(rects)}</g>'
        "</svg>"
        f'<div style="margin-top:8px;display:flex;flex-wrap:wrap;gap:4px;">{"".join(legend_items)}</div>'
        "</div></div>"
    )

    # 2. Layer distribution bar chart (effective files: must_read + skim)
    triage_files = triage.get("files") or {}
    eff_files = list(triage_files.get("must_read") or []) + list(triage_files.get("skim") or [])
    layer_totals: Dict[str, Tuple[int, int]] = {}
    for item in eff_files:
        lyr = str(item.get("layer") or "domain_core")
        a, d = layer_totals.get(lyr, (0, 0))
        layer_totals[lyr] = (a + int(item.get("added") or 0), d + int(item.get("deleted") or 0))

    if layer_totals:
        sorted_layers = sorted(layer_totals.items(), key=lambda kv: kv[1][0] + kv[1][1], reverse=True)
        max_lyr = max((a + d for _, (a, d) in sorted_layers), default=1) or 1
        row_h = 24.0
        svg_h = len(sorted_layers) * row_h + 8.0
        label_x = 112.0
        max_bar = 250.0
        rows_svg: List[str] = []
        for idx, (lyr, (add_c, del_c)) in enumerate(sorted_layers):
            y = 4.0 + idx * row_h
            tot = add_c + del_c
            add_w = (add_c / max_lyr) * max_bar
            del_w = (del_c / max_lyr) * max_bar
            lbl = LAYER_LABELS.get(lyr, lyr)
            rows_svg.append(
                f'<text x="{label_x - 8:.1f}" y="{y + 14:.1f}" text-anchor="end" font-size="11" '
                f'fill="var(--ink-2)">{html.escape(lbl, quote=False)}</text>'
                f'<rect x="{label_x:.1f}" y="{y + 3:.1f}" width="{add_w:.1f}" height="13" rx="2" fill="var(--svg-added-stroke)"/>'
                f'<rect x="{label_x + add_w:.1f}" y="{y + 3:.1f}" width="{del_w:.1f}" height="13" rx="2" fill="var(--svg-risk-stroke)"/>'
                f'<text x="{label_x + add_w + del_w + 6:.1f}" y="{y + 14:.1f}" font-size="10.5" '
                f'fill="var(--muted)">+{add_c}/-{del_c} ({tot})</text>'
            )
        blocks.append(
            '<div><div class="sub-block-title">レイヤー別変更量（実質差分）</div>'
            '<div class="visual-frame">'
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 470 {svg_h:.0f}" width="100%" role="img" aria-label="レイヤー別変更量グラフ">'
            + "".join(rows_svg)
            + "</svg></div></div>"
        )

    # 3. Top file-change SVG bar chart (clickable to jump to file in right pane)
    if eff_files:
        top_files = sorted(
            eff_files,
            key=lambda it: int(it.get("added") or 0) + int(it.get("deleted") or 0),
            reverse=True,
        )[:8]
        max_f = max(
            (int(it.get("added") or 0) + int(it.get("deleted") or 0) for it in top_files),
            default=1,
        ) or 1
        row_h = 24.0
        svg_h = len(top_files) * row_h + 8.0
        label_x = 148.0
        max_bar = 220.0
        file_rows_svg: List[str] = []
        for idx, it in enumerate(top_files):
            y = 4.0 + idx * row_h
            fpath = str(it.get("path", ""))
            short_name = posixpath.basename(fpath)
            if len(short_name) > 20:
                short_name = short_name[:18] + "…"
            add_c = int(it.get("added") or 0)
            del_c = int(it.get("deleted") or 0)
            add_w = (add_c / max_f) * max_bar
            del_w = (del_c / max_f) * max_bar
            file_rows_svg.append(
                f'<g class="svg-clickable" role="button" tabindex="0" '
                f'data-file="{html.escape(fpath, quote=True)}" data-lines="" '
                f'data-label="{html.escape(short_name, quote=True)}">'
                f'<rect x="0" y="{y:.1f}" width="470" height="{row_h - 2:.1f}" rx="3" fill="transparent"/>'
                f'<text x="{label_x - 8:.1f}" y="{y + 14:.1f}" text-anchor="end" font-size="11" '
                f'fill="var(--ink)">{html.escape(short_name, quote=False)}</text>'
                f'<rect x="{label_x:.1f}" y="{y + 3:.1f}" width="{add_w:.1f}" height="13" rx="2" fill="var(--svg-added-stroke)"/>'
                f'<rect x="{label_x + add_w:.1f}" y="{y + 3:.1f}" width="{del_w:.1f}" height="13" rx="2" fill="var(--svg-risk-stroke)"/>'
                f'<text x="{label_x + add_w + del_w + 6:.1f}" y="{y + 14:.1f}" font-size="10.5" '
                f'fill="var(--muted)">+{add_c}/-{del_c}</text>'
                f"</g>"
            )
        blocks.append(
            '<div><div class="sub-block-title">ファイル別変更量（上位・クリックで表示）</div>'
            '<div class="visual-frame">'
            f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 470 {svg_h:.0f}" width="100%" role="img" aria-label="ファイル別変更量グラフ">'
            + "".join(file_rows_svg)
            + "</svg></div></div>"
        )

    return "\n".join(blocks)


# ============================================================
# 6. Validation Engine (Briefing Schema + Cognitive Load Budget)
# ============================================================


def validate_briefing(
    briefing: Any,
    triage: Dict[str, Any],
    diff_map: Dict[str, Dict[str, Any]],
    search_dirs: Sequence[Optional[Path]],
) -> Tuple[List[str], List[str]]:
    """briefing.json を決定論的に検証し、(errors, warnings) を返す。"""
    errors: List[str] = []
    warnings: List[str] = []

    if not isinstance(briefing, dict):
        return ["briefing.json のルートは JSON オブジェクトである必要があります。"], warnings

    if briefing.get("schema_version") != SCHEMA_VERSION:
        errors.append(f"schema_version は {SCHEMA_VERSION} である必要があります（現在: {briefing.get('schema_version')!r}）。")

    mode = briefing.get("mode")
    if mode not in ("standard", "extend"):
        errors.append(f"mode は 'standard' または 'extend' を指定してください（現在: {mode!r}）。")

    badge_mode = briefing.get("badge_mode", "emoji")
    if badge_mode not in ("emoji", "text"):
        errors.append(f"badge_mode は 'emoji' または 'text' を指定してください（現在: {badge_mode!r}）。")

    title = briefing.get("title")
    if not isinstance(title, str) or not title.strip():
        errors.append("title は空でない文字列が必要です。")

    # Standard-mode personalization leak check
    personalization = briefing.get("personalization")
    if mode == "standard" and personalization:
        errors.append("standard モードでは personalization を含めることはできません（--extend 専用）。")

    # Overview checks
    overview = briefing.get("overview")
    if not isinstance(overview, dict):
        errors.append("overview オブジェクトが必要です。")
        overview = {}

    headline = overview.get("tldr_headline")
    if not isinstance(headline, str) or not headline.strip():
        errors.append("overview.tldr_headline は空でない文字列が必要です。")
    elif mode == "standard" and len(headline.strip()) > 60:
        warnings.append(
            f"[COGNITIVE_LOAD] overview.tldr_headline が 60 字を超えています（{len(headline.strip())} 字）。45 字前後へ圧縮してください。"
        )

    bullets = overview.get("tldr_bullets") or []
    if not isinstance(bullets, list):
        errors.append("overview.tldr_bullets は配列である必要があります。")
        bullets = []
    elif mode == "standard" and len(bullets) > 3:
        warnings.append(
            f"[COGNITIVE_LOAD] overview.tldr_bullets が 3 件を超えています（{len(bullets)} 件）。最大 3 点に絞ってください。"
        )

    # Dependencies rationale check
    brief_deps = overview.get("dependencies") or []
    explained_dep_names: Set[str] = set()
    if isinstance(brief_deps, list):
        for dep in brief_deps:
            if not isinstance(dep, dict):
                continue
            dname = str(dep.get("name", "")).strip()
            rationale = str(dep.get("rationale", "")).strip()
            if dname:
                explained_dep_names.add(dname.lower())
            if dname and not rationale:
                warnings.append(f"[DEPENDENCY] 依存パッケージ '{dname}' の導入・更新理由 (rationale) が空です。")

    for tdep in triage.get("dependencies") or []:
        for bucket in ("added", "updated"):
            for pkg in tdep.get(bucket) or []:
                pname = str(pkg.get("name", "")).strip()
                if pname and pname.lower() not in explained_dep_names:
                    warnings.append(
                        f"[DEPENDENCY] triage で検出された依存パッケージ '{pname}' ({bucket}) が overview.dependencies で説明されていません。"
                    )

    # Helper to validate (file, lines) reference against actual parsed diff data-n
    def check_file_lines(context_label: str, file_path: str, lines_spec: Any, require_lines: bool = False) -> None:
        if not file_path:
            if lines_spec:
                errors.append(f"{context_label}: lines を指定する場合は file パスが必要です。")
            return
        nums, parse_errs = parse_line_spec_strict(lines_spec)
        for pe in parse_errs:
            errors.append(f"{context_label} ({file_path}): {pe}")
        if require_lines and not nums and not parse_errs:
            return
        if not nums:
            return
        dfile = diff_map.get(file_path)
        if dfile is None:
            errors.append(f"{context_label}: 指定されたファイル '{file_path}' が Diff に存在しません。")
            return
        valid_ns = {ln["n"] for ln in dfile["lines"]}
        missing = sorted(nums - valid_ns)
        if missing:
            max_n = max(valid_ns) if valid_ns else 0
            errors.append(
                f"{context_label} ({file_path}): 存在しない data-n 行番号が参照されています: {missing}（有効範囲: 1..{max_n}）。"
            )

    # Visuals validation
    visuals = briefing.get("visuals") or []
    visual_ids: Set[str] = set()
    if not isinstance(visuals, list):
        errors.append("visuals は配列である必要があります。")
        visuals = []
    for v_idx, vis in enumerate(visuals):
        if not isinstance(vis, dict):
            errors.append(f"visuals[{v_idx}] はオブジェクトである必要があります。")
            continue
        vid = str(vis.get("id", f"vis-{v_idx}")).strip()
        visual_ids.add(vid)
        vfmt = str(vis.get("format", "")).strip()
        if vfmt not in ("flow_spec", "sequence_spec", "svg", "image_path"):
            errors.append(f"visuals[{v_idx}] ({vid}): 未対応の format です: {vfmt!r}")
            continue
        has_caption = any(
            isinstance(vis.get(k), str) and vis.get(k).strip()
            for k in ("caption", "lead_text", "follow_text")
        )
        if not has_caption:
            warnings.append(f"[VISUAL] visuals[{v_idx}] ({vid}) にキャプション (caption / lead_text / follow_text) がありません。")

        content = vis.get("content")
        if vfmt == "svg":
            try:
                sanitize_svg(content if isinstance(content, str) else "")
            except BriefingError as exc:
                errors.append(f"visuals[{v_idx}] ({vid}): {exc}")
        elif vfmt == "image_path":
            if not isinstance(content, str) or not content.strip():
                errors.append(f"visuals[{v_idx}] ({vid}): image_path 形式では画像パス文字列が必要です。")
            else:
                try:
                    embed_local_image(content.strip(), search_dirs)
                except BriefingError as exc:
                    errors.append(f"visuals[{v_idx}] ({vid}): {exc}")
        elif vfmt == "flow_spec":
            if not isinstance(content, dict):
                errors.append(f"visuals[{v_idx}] ({vid}): flow_spec の content はオブジェクトが必要です。")
            else:
                all_nodes: List[Dict[str, Any]] = []
                if isinstance(content.get("groups"), list):
                    for g in content["groups"]:
                        if isinstance(g, dict) and isinstance(g.get("nodes"), list):
                            all_nodes.extend(n for n in g["nodes"] if isinstance(n, dict))
                if isinstance(content.get("nodes"), list):
                    all_nodes.extend(n for n in content["nodes"] if isinstance(n, dict))
                if not all_nodes:
                    errors.append(f"visuals[{v_idx}] ({vid}): flow_spec に 1 つ以上のノードが必要です。")
                for n in all_nodes:
                    if n.get("file") or n.get("lines"):
                        check_file_lines(f"visuals[{v_idx}]({vid}).node({n.get('id', '?')})", str(n.get("file", "")), n.get("lines"))
        elif vfmt == "sequence_spec":
            if not isinstance(content, dict):
                errors.append(f"visuals[{v_idx}] ({vid}): sequence_spec の content はオブジェクトが必要です。")
            else:
                parts_list = content.get("participants") or []
                if not isinstance(parts_list, list) or not parts_list:
                    errors.append(f"visuals[{v_idx}] ({vid}): sequence_spec に 1 つ以上の participants が必要です。")
                for p in parts_list:
                    if isinstance(p, dict) and (p.get("file") or p.get("lines")):
                        check_file_lines(f"visuals[{v_idx}]({vid}).participant({p.get('id', '?')})", str(p.get("file", "")), p.get("lines"))
                for m_i, m in enumerate(content.get("messages") or []):
                    if isinstance(m, dict) and (m.get("file") or m.get("lines")):
                        check_file_lines(f"visuals[{v_idx}]({vid}).message[{m_i}]", str(m.get("file", "")), m.get("lines"))

        for r_idx, ref in enumerate(vis.get("refs") or []):
            if isinstance(ref, dict):
                check_file_lines(f"visuals[{v_idx}]({vid}).refs[{r_idx}]", str(ref.get("file", "")), ref.get("lines"))

    hero_id = overview.get("hero_visual_id")
    if isinstance(hero_id, str) and hero_id.strip() and hero_id.strip() not in visual_ids:
        warnings.append(f"[VISUAL] overview.hero_visual_id '{hero_id}' に一致する visual がありません。")

    # Cautions refs validation
    for c_idx, caut in enumerate(briefing.get("cautions") or []):
        if not isinstance(caut, dict):
            continue
        for r_idx, ref in enumerate(caut.get("refs") or []):
            if isinstance(ref, dict):
                check_file_lines(f"cautions[{c_idx}].refs[{r_idx}]", str(ref.get("file", "")), ref.get("lines"))

    # Files & cards validation
    brief_files = briefing.get("files") or []
    if not isinstance(brief_files, list):
        errors.append("files は配列である必要があります。")
        brief_files = []

    covered_paths: Set[str] = set()
    for f_idx, fentry in enumerate(brief_files):
        if not isinstance(fentry, dict):
            errors.append(f"files[{f_idx}] はオブジェクトである必要があります。")
            continue
        fpath = str(fentry.get("path", "")).strip()
        if not fpath:
            errors.append(f"files[{f_idx}].path が空です。")
            continue
        covered_paths.add(fpath)

        if fentry.get("boilerplate_lines"):
            check_file_lines(f"files[{f_idx}].boilerplate_lines", fpath, fentry.get("boilerplate_lines"))

        cards = fentry.get("cards") or []
        if not isinstance(cards, list):
            errors.append(f"files[{f_idx}].cards は配列である必要があります。")
            continue

        if mode == "standard" and len(cards) > 5:
            warnings.append(
                f"[COGNITIVE_LOAD] {fpath} のカード数が 5 件を超えています（{len(cards)} 件）。1〜3 件目安に絞ってください。"
            )

        for c_idx, card in enumerate(cards):
            if not isinstance(card, dict):
                errors.append(f"files[{f_idx}].cards[{c_idx}] はオブジェクトである必要があります。")
                continue
            ckind = str(card.get("kind", "change")).strip() or "change"
            if ckind not in ALL_CARD_KINDS:
                errors.append(f"files[{f_idx}].cards[{c_idx}]: 未知の card.kind です: {ckind!r}")

            if mode == "standard":
                if ckind in EXTEND_ONLY_CARD_KINDS:
                    errors.append(
                        f"standard モードに --extend 専用カード種別 '{ckind}' が混入しています ({fpath} cards[{c_idx}])。"
                    )
                ext_det = card.get("extend_details")
                if isinstance(ext_det, dict) and any(str(v).strip() for v in ext_det.values() if v is not None):
                    errors.append(
                        f"standard モードに extend_details が混入しています ({fpath} cards[{c_idx}])。"
                    )
                if card.get("origin"):
                    errors.append(
                        f"standard モードに --extend 専用 origin タグが混入しています ({fpath} cards[{c_idx}])。"
                    )
                if card.get("is_review") is True:
                    errors.append(
                        f"standard モードに --extend 専用 is_review フラグが混入しています ({fpath} cards[{c_idx}])。"
                    )

            body_text = str(card.get("body", "")).strip()
            if mode == "standard" and len(body_text) > 180:
                warnings.append(
                    f"[COGNITIVE_LOAD] {fpath} cards[{c_idx}] の本文が 180 字を超えています（{len(body_text)} 字）。1カード1メッセージで簡潔にしてください。"
                )

            if card.get("lines") is not None and str(card.get("lines")).strip() != "":
                check_file_lines(f"files[{f_idx}].cards[{c_idx}].lines", fpath, card.get("lines"), require_lines=True)

            for r_idx, xref in enumerate(card.get("extra_refs") or []):
                if isinstance(xref, dict):
                    check_file_lines(
                        f"files[{f_idx}].cards[{c_idx}].extra_refs[{r_idx}]",
                        str(xref.get("file", "")),
                        xref.get("lines"),
                    )

    # Check Must-Read coverage from triage.json
    triage_must = (triage.get("files") or {}).get("must_read") or []
    for item in triage_must:
        mpath = str(item.get("path", "")).strip()
        if mpath and mpath not in covered_paths:
            warnings.append(
                f"[COVERAGE] triage の Must-Read ファイル '{mpath}' が briefing.files に含まれていません（自動補完して描画します）。"
            )

    return errors, warnings


# ============================================================
# 7. HTML Assembly Helpers
# ============================================================


def _inline_md_span(text: str) -> str:
    rendered = render_inline_markdown(text)
    if rendered.startswith("<p>") and rendered.endswith("</p>") and rendered.count("<p>") == 1:
        return rendered[3:-4]
    return rendered


def _triage_info_map(triage: Dict[str, Any]) -> Dict[str, Tuple[str, Dict[str, Any]]]:
    mapping: Dict[str, Tuple[str, Dict[str, Any]]] = {}
    files_obj = triage.get("files") or {}
    for bucket in ("must_read", "skim", "safe_to_skip"):
        for item in files_obj.get(bucket) or []:
            p = str(item.get("path", "")).strip()
            if p:
                mapping[p] = (bucket, item)
    return mapping


def _render_visual_card(
    vis: Dict[str, Any],
    diff_map: Dict[str, Dict[str, Any]],
    search_dirs: Sequence[Optional[Path]],
    uid: str,
) -> str:
    vid = str(vis.get("id", uid))
    vtitle = str(vis.get("title", "")).strip()
    vfmt = str(vis.get("format", ""))
    content = vis.get("content")

    has_clickable = False
    if vfmt == "flow_spec":
        inner_html = render_flow_spec_svg(content, uid)
        has_clickable = "svg-clickable" in inner_html
    elif vfmt == "sequence_spec":
        inner_html = render_sequence_spec_svg(content, uid)
        has_clickable = "svg-clickable" in inner_html
    elif vfmt == "svg":
        inner_html = sanitize_svg(str(content))
        has_clickable = "svg-clickable" in inner_html
    elif vfmt == "image_path":
        data_uri = embed_local_image(str(content).strip(), search_dirs)
        alt_txt = html.escape(vtitle or "説明画像", quote=True)
        inner_html = f'<img src="{data_uri}" alt="{alt_txt}">'
    else:
        inner_html = ""

    caption_parts: List[str] = []
    for key in ("lead_text", "caption", "follow_text"):
        val = str(vis.get(key, "")).strip()
        if val and val not in caption_parts:
            caption_parts.append(val)
    caption_html = (
        f'<div class="visual-caption">{render_inline_markdown(" ".join(caption_parts))}</div>'
        if caption_parts
        else ""
    )

    refs_html = _render_ref_chips(vis.get("refs") or [], diff_map, wrapper_cls="visual-refs")

    header_html = ""
    if vtitle or has_clickable:
        hint = '<span class="visual-hint">ノードクリックでコードへ移動</span>' if has_clickable else ""
        header_html = (
            f'<div class="visual-header">'
            f'<span class="visual-title">{html.escape(vtitle, quote=False)}</span>'
            f"{hint}</div>"
        )

    return (
        f'<figure class="visual-card" id="visual-{html.escape(vid, quote=True)}">'
        f"{header_html}"
        f'<div class="visual-frame">{inner_html}</div>'
        f"{caption_html}"
        f"{refs_html}"
        f"</figure>"
    )


def _render_ref_chips(
    refs: Sequence[Dict[str, Any]],
    diff_map: Dict[str, Dict[str, Any]],
    wrapper_cls: str,
) -> str:
    chips: List[str] = []
    for ref in refs:
        if not isinstance(ref, dict):
            continue
        fpath = str(ref.get("file", "")).strip()
        lines_str = str(ref.get("lines", "")).strip()
        if not fpath:
            continue
        nums, _ = parse_line_spec_strict(lines_str)
        range_lbl = format_source_range_label(nums, diff_map.get(fpath))
        base = posixpath.basename(fpath)
        label = str(ref.get("label", "")).strip()
        if label:
            disp = f"{label} ({base} {range_lbl})" if range_lbl else f"{label} ({base})"
        else:
            disp = f"{base} {range_lbl}".strip()
        chips.append(
            f'<button type="button" class="ref-chip"'
            f' data-file="{html.escape(fpath, quote=True)}"'
            f' data-lines="{html.escape(lines_str, quote=True)}"'
            f' data-label="{html.escape(disp, quote=True)}">'
            f"↗ {html.escape(disp, quote=False)}</button>"
        )
    if not chips:
        return ""
    return f'<div class="{wrapper_cls}">{"".join(chips)}</div>'


def _render_card_html(
    card: Dict[str, Any],
    file_path: str,
    diff_file: Optional[Dict[str, Any]],
    diff_map: Dict[str, Dict[str, Any]],
    mode: str,
) -> str:
    title = str(card.get("title", "")).strip()
    kind = str(card.get("kind", "change")).strip() or "change"
    lines_str = str(card.get("lines", "")).strip()
    body = str(card.get("body", "")).strip()
    origin_raw = str(card.get("origin", "")).strip()
    is_review = bool(card.get("is_review")) or kind == "review"

    nums, _ = parse_line_spec_strict(lines_str)
    valid_ns = {ln["n"] for ln in diff_file["lines"]} if diff_file is not None else set()
    present = nums & valid_ns
    range_lbl = format_source_range_label(present, diff_file)

    interactive = ""
    if present:
        interactive = (
            f' role="button" tabindex="0" aria-pressed="false"'
            f' data-file="{html.escape(file_path, quote=True)}"'
            f' data-lines="{html.escape(lines_str, quote=True)}"'
        )

    # Filter categories for Extend mode filter pills
    filter_cats: Set[str] = {CARD_KIND_FILTER_MAP.get(kind, "core")}
    if is_review:
        filter_cats.add("review")
    filter_attr = f' data-filter-cats="{",".join(sorted(filter_cats))}"'

    badges: List[str] = []
    if mode == "extend" or kind != "change":
        kind_lbl = CARD_KIND_LABELS.get(kind, kind)
        badges.append(
            f'<span class="badge badge-kind-{html.escape(kind, quote=True)}">'
            f'<span class="badge-dot" aria-hidden="true"></span>'
            f"{html.escape(kind_lbl, quote=False)}</span>"
        )
    if mode == "extend" and origin_raw:
        origin_disp = ORIGIN_LABELS.get(origin_raw, f"[{origin_raw}]")
        badges.append(f'<span class="badge badge-origin">{html.escape(origin_disp, quote=False)}</span>')
    if mode == "extend" and is_review and kind != "review":
        badges.append('<span class="badge badge-review">[復習]</span>')

    badges_html = f'<div class="note-badges">{"".join(badges)}</div>' if badges else ""
    range_html = f'<span class="line-chip">{html.escape(range_lbl, quote=False)}</span>' if range_lbl else ""
    body_html = f'<div class="note-body">{render_inline_markdown(body)}</div>' if body else ""
    extra_refs_html = _render_ref_chips(card.get("extra_refs") or [], diff_map, wrapper_cls="note-extra-refs")

    # Structured extend_details (ONLY in extend mode)
    extend_html = ""
    if mode == "extend" and isinstance(card.get("extend_details"), dict):
        det = card["extend_details"]
        detail_defs = [
            ("pitfalls", "落とし穴・注意点"),
            ("pros_cons", "トレードオフ"),
            ("when_to_use", "採用場面・基準"),
            ("security", "セキュリティ理由・適用境界"),
            ("analogy", "既知技術との類推"),
        ]
        items: List[str] = []
        for dkey, dlbl in detail_defs:
            val = str(det.get(dkey, "")).strip()
            if val:
                items.append(
                    f'<div class="extend-item">'
                    f'<span class="extend-item-label">{dlbl}</span>'
                    f"{_inline_md_span(val)}"
                    f"</div>"
                )
        if items:
            extend_html = f'<div class="extend-grid">{"".join(items)}</div>'

    return (
        f'<article class="note"{interactive}{filter_attr}>'
        f'<div class="note-header">'
        f'<span class="note-title">{html.escape(title, quote=False)}</span>'
        f"{range_html}"
        f"</div>"
        f"{badges_html}"
        f"{body_html}"
        f"{extend_html}"
        f"{extra_refs_html}"
        f"</article>"
    )


def _render_diff_panel(
    file_path: str,
    triage_bucket: str,
    triage_item: Optional[Dict[str, Any]],
    diff_file: Optional[Dict[str, Any]],
    boilerplate_ns: Set[int],
    badge_mode: str,
) -> str:
    triage_labels = {
        "must_read": "🧠 Must-Read" if badge_mode == "emoji" else "[MUST]",
        "skim": "👀 Skim" if badge_mode == "emoji" else "[SKIM]",
        "safe_to_skip": "⏭️ Safe-to-Skip" if badge_mode == "emoji" else "[SKIP]",
    }
    triage_lbl = triage_labels.get(triage_bucket, triage_bucket)

    old_path = (diff_file or {}).get("old_path") or (triage_item or {}).get("old_path")
    if old_path:
        path_html = (
            f'{html.escape(old_path, quote=False)}'
            f'<span class="rename-arrow">&rarr;</span>'
            f'{html.escape(file_path, quote=False)}'
        )
    else:
        path_html = html.escape(file_path, quote=False)

    added = (diff_file or {}).get("added") if diff_file is not None else int((triage_item or {}).get("added") or 0)
    deleted = (diff_file or {}).get("deleted") if diff_file is not None else int((triage_item or {}).get("deleted") or 0)
    delta_pill = f"+{added}/-{deleted}"

    header = (
        f'<div class="diff-file-header">'
        f'<span class="diff-file-path">{path_html}</span>'
        f'<span class="diff-file-tags">'
        f'<span class="diff-triage-pill">{html.escape(triage_lbl, quote=False)}</span>'
        f'<span class="diff-triage-pill">{delta_pill}</span>'
        f"</span></div>"
    )

    if diff_file is None:
        return (
            f'<div class="diff-panel" data-file="{html.escape(file_path, quote=True)}">'
            f"{header}"
            f'<div class="diff-placeholder">このファイルの差分本文は含まれていません。</div>'
            f"</div>"
        )

    if diff_file["is_binary"]:
        return (
            f'<div class="diff-panel" data-file="{html.escape(file_path, quote=True)}">'
            f"{header}"
            f'<div class="diff-placeholder">バイナリファイルの変更です。</div>'
            f"</div>"
        )

    total_rendered = len(diff_file["lines"])
    # Giant Safe-to-Skip DOM bloat protection (>300 lines)
    if triage_bucket == "safe_to_skip" and total_rendered > GIANT_SKIP_LINE_LIMIT:
        reason = str((triage_item or {}).get("reason", "safe_to_skip"))
        return (
            f'<div class="diff-panel" data-file="{html.escape(file_path, quote=True)}">'
            f"{header}"
            f'<div class="diff-placeholder">'
            f"Safe-to-Skip（区分: {html.escape(reason, quote=False)} / 全 {total_rendered:,} 行、+{added}/-{deleted}）は "
            f"DOM 軽量化のため詳細差分を省略しています。"
            f"</div></div>"
        )

    if total_rendered == 0:
        return (
            f'<div class="diff-panel" data-file="{html.escape(file_path, quote=True)}">'
            f"{header}"
            f'<div class="diff-placeholder">変更行なし（ファイル名・モード変更のみ）。</div>'
            f"</div>"
        )

    def _line_span(ln: Dict[str, Any]) -> str:
        old_s = "" if ln["old_line"] is None else str(ln["old_line"])
        new_s = "" if ln["new_line"] is None else str(ln["new_line"])
        code = html.escape(ln["text"], quote=False) or " "
        return (
            f'<span class="diff-line {ln["cls"]}" data-n="{ln["n"]}">'
            f'<span class="dl-old" aria-hidden="true">{old_s}</span>'
            f'<span class="dl-new" aria-hidden="true">{new_s}</span>'
            f'<span class="dl-code">{code}</span>'
            f"</span>"
        )

    # Group contiguous boilerplate_lines into collapsible .bp-group wrappers
    chunks: List[str] = []
    bp_buf: List[Dict[str, Any]] = []

    def flush_bp() -> None:
        if not bp_buf:
            return
        cnt = len(bp_buf)
        inner = "\n".join(_line_span(x) for x in bp_buf)
        chunks.append(
            f'<div class="bp-group collapsed">'
            f'<button type="button" class="bp-toggle" aria-expanded="false" data-bp-count="{cnt}">'
            f"▸ 定型コード {cnt} 行を省略（クリックで展開）"
            f"</button>"
            f'<div class="bp-lines">\n{inner}\n</div>'
            f"</div>"
        )
        bp_buf.clear()

    for ln in diff_file["lines"]:
        if ln["n"] in boilerplate_ns and ln["cls"] != "diff-hunk":
            bp_buf.append(ln)
        else:
            flush_bp()
            chunks.append(_line_span(ln))
    flush_bp()

    return (
        f'<div class="diff-panel" data-file="{html.escape(file_path, quote=True)}">'
        f"{header}"
        f'<div class="diff-content"><pre>\n'
        + "\n".join(chunks)
        + "\n</pre></div></div>"
    )


def build_html_document(
    briefing: Dict[str, Any],
    triage: Dict[str, Any],
    diff_files: List[Dict[str, Any]],
    search_dirs: Sequence[Optional[Path]],
) -> Tuple[str, str]:
    """検証済みデータから完全自己完結 HTML 文字列と判定サイズを組み立てる。"""
    mode = str(briefing["mode"])
    badge_mode = str(briefing.get("badge_mode", "emoji"))
    title = str(briefing["title"]).strip()
    pr_meta = briefing.get("pr_meta") or {}
    summary = triage.get("summary") or {}
    size = str(pr_meta.get("size") or summary.get("provisional_size") or "M").upper()
    if size not in ("S", "M", "L", "XL"):
        size = "M"

    diff_map = {f["path"]: f for f in diff_files}
    triage_map = _triage_info_map(triage)

    # Merge file list in human reading order (briefing.files first, then missing triage/diff files)
    ordered_records: List[Dict[str, Any]] = []
    seen: Set[str] = set()
    for fentry in briefing.get("files") or []:
        p = str(fentry["path"]).strip()
        seen.add(p)
        t_bucket, t_item = triage_map.get(p, ("must_read", None))
        eff_bucket = str(fentry.get("triage") or t_bucket)
        bp_ns, _ = parse_line_spec_strict(fentry.get("boilerplate_lines"))
        ordered_records.append(
            {
                "path": p,
                "triage": eff_bucket,
                "triage_item": t_item,
                "diff_file": diff_map.get(p),
                "reading_note": str(fentry.get("reading_note", "")).strip(),
                "boilerplate_ns": bp_ns,
                "cards": fentry.get("cards") or [],
            }
        )

    for bucket in ("must_read", "skim", "safe_to_skip"):
        for t_item in (triage.get("files") or {}).get(bucket) or []:
            p = str(t_item.get("path", "")).strip()
            if p and p not in seen:
                seen.add(p)
                ordered_records.append(
                    {
                        "path": p,
                        "triage": bucket,
                        "triage_item": t_item,
                        "diff_file": diff_map.get(p),
                        "reading_note": str(t_item.get("reason", "")),
                        "boilerplate_ns": set(),
                        "cards": [],
                    }
                )

    for dfile in diff_files:
        p = dfile["path"]
        if p not in seen:
            seen.add(p)
            ordered_records.append(
                {
                    "path": p,
                    "triage": "skim",
                    "triage_item": None,
                    "diff_file": dfile,
                    "reading_note": "",
                    "boilerplate_ns": set(),
                    "cards": [],
                }
            )

    must_records = [r for r in ordered_records if r["triage"] == "must_read"]
    skim_records = [r for r in ordered_records if r["triage"] == "skim"]
    skip_records = [r for r in ordered_records if r["triage"] == "safe_to_skip"]

    # If a PR has only skim files (e.g. docs_or_config_only), promote them to primary steps
    primary_records = must_records if must_records else skim_records
    secondary_skim = skim_records if must_records else []

    # ---- Top Bar (48px slim header) ----
    pr_label = str(pr_meta.get("label", "")).strip()
    pr_url = str(pr_meta.get("url", "")).strip()
    pr_pill = ""
    if pr_label:
        if pr_url.startswith(("https://", "http://")):
            pr_pill = (
                f'<a class="top-pill" href="{html.escape(pr_url, quote=True)}" '
                f'target="_blank" rel="noopener noreferrer">{html.escape(pr_label, quote=False)}</a>'
            )
        else:
            pr_pill = f'<span class="top-pill">{html.escape(pr_label, quote=False)}</span>'

    extend_pill = '<span class="top-pill top-pill-extend">Extend</span>' if mode == "extend" else ""
    top_bar_html = (
        '<header class="top-bar">'
        '<div class="top-bar-left">'
        f'<h1 class="top-title" title="{html.escape(title, quote=True)}">{html.escape(title, quote=False)}</h1>'
        f"{pr_pill}"
        f'<span class="top-pill">Size {html.escape(size, quote=False)}</span>'
        "</div>"
        '<div class="top-bar-right">'
        f"{extend_pill}"
        '<button type="button" class="theme-btn" id="theme-toggle" aria-pressed="false">Dark</button>'
        "</div>"
        "</header>"
    )

    # ---- Layer 0: TL;DR + 1-line Quiet Status + Critical Alert (if any) ----
    overview = briefing["overview"]
    headline = str(overview["tldr_headline"]).strip()
    ba = overview.get("before_after")
    ba_html = ""
    if isinstance(ba, dict) and (str(ba.get("before", "")).strip() or str(ba.get("after", "")).strip()):
        b_txt = str(ba.get("before", "")).strip()
        a_txt = str(ba.get("after", "")).strip()
        rows_ba = []
        if b_txt:
            rows_ba.append(
                f'<span class="ba-label">従来</span>'
                f'<span class="ba-text">{_inline_md_span(b_txt)}</span>'
            )
        if a_txt:
            rows_ba.append(
                f'<span class="ba-label ba-label-after">変更後</span>'
                f'<span class="ba-text">{_inline_md_span(a_txt)}</span>'
            )
        ba_html = f'<div class="before-after">{"".join(rows_ba)}</div>'

    bullets = [str(b).strip() for b in (overview.get("tldr_bullets") or []) if str(b).strip()]
    bullets_html = ""
    if bullets:
        li_items = "".join(f"<li>{_inline_md_span(b)}</li>" for b in bullets)
        bullets_html = f'<ul class="tldr-bullets">{li_items}</ul>'

    # Quiet 1-line status
    est = summary.get("estimated_review_minutes") or {}
    est_str = ""
    if est.get("max"):
        lo_m, hi_m = int(est.get("min") or 1), int(est.get("max") or 2)
        est_str = f"（約{lo_m}〜{hi_m}分）" if lo_m != hi_m else f"（約{hi_m}分）"
    status_parts = [f"読む対象 {len(primary_records)}ファイル{est_str}"]
    if secondary_skim:
        status_parts.append(f"流し読み {len(secondary_skim)}件")
    if skip_records:
        status_parts.append(
            f'<button type="button" class="quiet-status-link" data-open-details="drawer-other">'
            f"自動生成など {len(skip_records)}件は非表示</button>"
        )
    quiet_status_html = (
        f'<div class="quiet-status">{" · ".join(status_parts)}</div>' if size != "S" else ""
    )

    # Critical 1-line banner ONLY if danger/warn cautions exist
    cautions = list(briefing.get("cautions") or [])
    # Auto-inject hard triage warnings not already mentioned
    triage_warnings = triage.get("warnings") or []
    existing_caution_text = " ".join(str(c.get("title", "")) + " " + str(c.get("body", "")) for c in cautions)
    for tw in triage_warnings:
        code = str(tw.get("code", ""))
        if code in ("SUSPECTED_MANUAL_GEN_EDIT", "TEST_SKIP_OR_ASSERTION_REMOVAL", "LOCKFILE_WITHOUT_MANIFEST"):
            if code not in existing_caution_text:
                cautions.append(
                    {
                        "severity": "danger" if code == "SUSPECTED_MANUAL_GEN_EDIT" else "warn",
                        "category": code.lower(),
                        "title": f"{code}: {tw.get('path', '')}".strip(": "),
                        "body": str(tw.get("message", "")),
                        "refs": [{"file": tw["path"]}] if tw.get("path") else [],
                    }
                )

    critical_cautions = [c for c in cautions if str(c.get("severity", "info")) in ("danger", "warn")]
    critical_banner_html = ""
    if critical_cautions:
        top_c = critical_cautions[0]
        sev = str(top_c.get("severity", "warn"))
        extra_cnt = f"（他 {len(critical_cautions) - 1} 件）" if len(critical_cautions) > 1 else ""
        tag_lbl = "要確認" if sev == "danger" else "注意"
        critical_banner_html = (
            f'<div class="critical-banner severity-{html.escape(sev, quote=True)}" role="alert">'
            f'<span class="critical-banner-tag">{tag_lbl}</span>'
            f'<span>{html.escape(str(top_c.get("title", "")), quote=False)}{extra_cnt}</span>'
            f"</div>"
        )

    # Personalization banner (Extend mode ONLY)
    memory_banner_html = ""
    if mode == "extend":
        pers = briefing.get("personalization") or {}
        prof = str(pers.get("reader_profile_summary", "")).strip()
        skipped_topics = [str(t).strip() for t in (pers.get("skipped_known_topics") or []) if str(t).strip()]
        if prof or skipped_topics or pers.get("memory_loaded"):
            prof_line = html.escape(prof or "PERSONAL_MEMORY.md を反映済み", quote=False)
            skip_line = (
                f'<div class="memory-skipped">既知のため省略: {html.escape(" / ".join(skipped_topics), quote=False)}</div>'
                if skipped_topics
                else ""
            )
            memory_banner_html = (
                '<div class="memory-banner">'
                '<span class="memory-banner-title">PERSONAL_MEMORY.md 反映中</span>'
                f"<div>{prof_line}</div>"
                f"{skip_line}"
                "</div>"
            )

    left_sections: List[str] = [
        '<section class="tldr-block">'
        f'<h2 class="tldr-headline">{html.escape(headline, quote=False)}</h2>'
        f"{ba_html}"
        f"{bullets_html}"
        f"{quiet_status_html}"
        f"{critical_banner_html}"
        f"{memory_banner_html}"
        "</section>"
    ]

    # ---- Layer 0 Element 2: 1 Hero Visual ONLY ----
    visuals = list(briefing.get("visuals") or [])
    hero_id = str(overview.get("hero_visual_id") or "").strip()
    hero_vis: Optional[Dict[str, Any]] = None
    secondary_visuals: List[Dict[str, Any]] = []
    for idx, vis in enumerate(visuals):
        vid = str(vis.get("id", f"vis-{idx}")).strip()
        if hero_vis is None and ((hero_id and vid == hero_id) or (not hero_id and idx == 0)):
            hero_vis = vis
        else:
            secondary_visuals.append(vis)

    if hero_vis is not None:
        left_sections.append(_render_visual_card(hero_vis, diff_map, search_dirs, uid="hero"))

    # ---- Layer 0 Element 3 -> Layer 1: Guided Must-Read Steps (or direct cards for Size S) ----
    # Category filter pills (Extend mode ONLY)
    cat_filter_html = ""
    if mode == "extend":
        cat_defs = [
            ("all", "すべて"),
            ("core", "PR要点"),
            ("lang", "言語・FW"),
            ("design", "設計"),
            ("security", "セキュリティ"),
            ("review", "復習"),
        ]
        pills = "".join(
            f'<button type="button" class="filter-pill cat-pill{" active" if cid == "all" else ""}" '
            f'data-cat="{cid}" aria-pressed="{"true" if cid == "all" else "false"}">{clbl}</button>'
            for cid, clbl in cat_defs
        )
        cat_filter_html = f'<div class="pill-bar" role="group" aria-label="解説カテゴリ絞り込み">{pills}</div>'

    # Size XL Chunk Switcher Pills
    reading_chunks = list(briefing.get("reading_chunks") or [])
    file_to_chunks: Dict[str, List[str]] = {}
    chunk_bar_html = ""
    if reading_chunks and size != "S":
        chunk_pills = [
            '<button type="button" class="filter-pill chunk-pill active" data-chunk="all" aria-pressed="true">全チャンク</button>'
        ]
        chunk_summaries: List[str] = []
        for c_idx, ch in enumerate(reading_chunks):
            cid = str(ch.get("id") or f"chunk-{c_idx + 1}")
            ctitle = str(ch.get("title") or f"Chunk {c_idx + 1}")
            cmin = ch.get("estimated_minutes")
            csum = str(ch.get("summary", "")).strip()
            lbl = f"{ctitle} ({cmin}分)" if cmin else ctitle
            chunk_pills.append(
                f'<button type="button" class="filter-pill chunk-pill" data-chunk="{html.escape(cid, quote=True)}" '
                f'aria-pressed="false">{html.escape(lbl, quote=False)}</button>'
            )
            if csum:
                chunk_summaries.append(
                    f'<div class="chunk-summary" data-chunk="{html.escape(cid, quote=True)}" style="display:none;">'
                    f"{html.escape(csum, quote=False)}</div>"
                )
            for cf in ch.get("files") or []:
                file_to_chunks.setdefault(str(cf), []).append(cid)
        chunk_bar_html = (
            f'<div class="pill-bar" role="group" aria-label="分割読解チャンク">{"".join(chunk_pills)}</div>'
            + "".join(chunk_summaries)
        )

    step_order_paths: List[str] = [r["path"] for r in primary_records]

    if size == "S":
        # Size S simplification: omit step accordion/charts, show cards directly
        direct_cards: List[str] = []
        for rec in primary_records:
            for card in rec["cards"]:
                direct_cards.append(_render_card_html(card, rec["path"], rec["diff_file"], diff_map, mode))
        if direct_cards or cat_filter_html:
            left_sections.append(
                "<section>"
                f"{cat_filter_html}"
                f'<div class="size-s-cards">{"".join(direct_cards)}</div>'
                "</section>"
            )
    else:
        step_items_html: List[str] = []
        for s_idx, rec in enumerate(primary_records, start=1):
            fpath = rec["path"]
            base = posixpath.basename(fpath)
            dfile = rec["diff_file"]
            add_c = dfile["added"] if dfile else int((rec["triage_item"] or {}).get("added") or 0)
            del_c = dfile["deleted"] if dfile else int((rec["triage_item"] or {}).get("deleted") or 0)
            role = rec["reading_note"] or (str((rec["triage_item"] or {}).get("reason", "")) if rec["triage_item"] else "")
            cards_rendered = [
                _render_card_html(card, fpath, dfile, diff_map, mode) for card in rec["cards"]
            ]
            if not cards_rendered:
                cards_rendered.append(
                    '<div class="note"><div class="note-body"><p>右ペインの差分を確認してください。</p></div></div>'
                )
            chunks_attr = ",".join(file_to_chunks.get(fpath, []))
            step_items_html.append(
                f'<div class="step-item" data-file="{html.escape(fpath, quote=True)}" '
                f'data-chunks="{html.escape(chunks_attr, quote=True)}">'
                f'<button type="button" class="step-trigger" aria-expanded="false">'
                f'<span class="step-num">{s_idx}</span>'
                f'<span class="step-meta">'
                f'<span class="step-file-row">'
                f'<span class="step-filename" title="{html.escape(fpath, quote=True)}">{html.escape(base, quote=False)}</span>'
                f'<span class="step-stats"><span class="stat-add">+{add_c}</span> / <span class="stat-del">-{del_c}</span></span>'
                f"</span>"
                + (f'<span class="step-role">{html.escape(role, quote=False)}</span>' if role else "")
                + "</span>"
                f'<span class="step-chevron" aria-hidden="true">▸</span>'
                f"</button>"
                f'<div class="step-cards">{"".join(cards_rendered)}</div>'
                f"</div>"
            )

        heading_prefix = "🎯 " if badge_mode == "emoji" else ""
        left_sections.append(
            "<section>"
            f'<div class="section-heading"><span>{heading_prefix}読む順番（Must-Read {len(primary_records)}件）</span>'
            '<span class="visual-hint">クリックで展開 · j/k 移動</span></div>'
            f"{chunk_bar_html}"
            f"{cat_filter_html}"
            f'<div class="step-list">{"".join(step_items_html)}</div>'
            "</section>"
        )

    # ---- Layer 2: Collapsible Details (Charts, Secondary Visuals, Deps, Tradeoffs, Cautions, Skim/Skip) ----
    layer2_parts: List[str] = []

    breakdown_blocks: List[str] = []
    if size != "S" and summary.get("total_files"):
        breakdown_blocks.append(render_triage_charts_html(triage))

    for s_idx, svis in enumerate(secondary_visuals):
        breakdown_blocks.append(_render_visual_card(svis, diff_map, search_dirs, uid=f"sec-{s_idx}"))

    deps = overview.get("dependencies") or []
    if deps:
        dep_lis = []
        for dep in deps:
            dname = html.escape(str(dep.get("name", "")), quote=False)
            dchg = html.escape(str(dep.get("change", "")), quote=False)
            dver = html.escape(str(dep.get("version", "")), quote=False)
            drat = _inline_md_span(str(dep.get("rationale", "")))
            meta_s = " ".join(x for x in (dchg, dver) if x)
            dep_lis.append(f"<li><code>{dname}</code>" + (f" ({meta_s})" if meta_s else "") + f": {drat}</li>")
        breakdown_blocks.append(
            '<div><div class="sub-block-title">依存パッケージの変更</div>'
            f'<ul class="dep-list">{"".join(dep_lis)}</ul></div>'
        )

    tradeoff = overview.get("tradeoff_table")
    if isinstance(tradeoff, dict) and tradeoff.get("headers") and tradeoff.get("rows"):
        tcap = str(tradeoff.get("caption", "設計比較")).strip()
        ths = "".join(f"<th>{html.escape(str(h), quote=False)}</th>" for h in tradeoff["headers"])
        trs = []
        for row in tradeoff["rows"]:
            tds = "".join(f"<td>{html.escape(str(cell), quote=False)}</td>" for cell in row)
            trs.append(f"<tr>{tds}</tr>")
        breakdown_blocks.append(
            f'<div><div class="sub-block-title">{html.escape(tcap, quote=False)}</div>'
            f'<div class="tradeoff-wrap"><table class="tradeoff-table">'
            f"<thead><tr>{ths}</tr></thead><tbody>{''.join(trs)}</tbody></table></div></div>"
        )

    if cautions:
        c_items = []
        for caut in cautions:
            sev = str(caut.get("severity", "info"))
            ctitle = html.escape(str(caut.get("title", "")), quote=False)
            cbody = render_inline_markdown(str(caut.get("body", "")))
            crefs = _render_ref_chips(caut.get("refs") or [], diff_map, wrapper_cls="note-extra-refs")
            c_items.append(
                f'<div class="caution-item severity-{html.escape(sev, quote=True)}">'
                f'<div class="caution-title">{ctitle}</div>'
                f"{cbody}{crefs}</div>"
            )
        breakdown_blocks.append(
            '<div><div class="sub-block-title">注意・確認ポイント</div>'
            f'<div class="caution-list">{"".join(c_items)}</div></div>'
        )

    if breakdown_blocks:
        layer2_parts.append(
            '<details class="layer2-details" id="drawer-breakdown">'
            "<summary>内訳グラフ・補足情報</summary>"
            f'<div class="layer2-body">{"".join(breakdown_blocks)}</div>'
            "</details>"
        )

    if secondary_skim or skip_records:
        other_blocks: List[str] = []
        if secondary_skim:
            skim_btns = []
            for rec in secondary_skim:
                p = rec["path"]
                dfile = rec["diff_file"]
                add_c = dfile["added"] if dfile else int((rec["triage_item"] or {}).get("added") or 0)
                del_c = dfile["deleted"] if dfile else int((rec["triage_item"] or {}).get("deleted") or 0)
                skim_btns.append(
                    f'<button type="button" class="other-file-btn" data-file="{html.escape(p, quote=True)}">'
                    f'<span class="other-file-path">{html.escape(p, quote=False)}</span>'
                    f'<span class="other-file-meta">+{add_c}/-{del_c}</span></button>'
                )
                for card in rec["cards"]:
                    skim_btns.append(_render_card_html(card, p, dfile, diff_map, mode))
            other_blocks.append(
                f'<div><div class="sub-block-title">流し読み (Skim: {len(secondary_skim)}件)</div>'
                f'<div class="other-file-list">{"".join(skim_btns)}</div></div>'
            )
        if skip_records:
            skip_btns = []
            for rec in skip_records:
                p = rec["path"]
                dfile = rec["diff_file"]
                add_c = dfile["added"] if dfile else int((rec["triage_item"] or {}).get("added") or 0)
                del_c = dfile["deleted"] if dfile else int((rec["triage_item"] or {}).get("deleted") or 0)
                reason = str((rec["triage_item"] or {}).get("reason", "skip"))
                skip_btns.append(
                    f'<button type="button" class="other-file-btn" data-file="{html.escape(p, quote=True)}">'
                    f'<span class="other-file-path">{html.escape(p, quote=False)}</span>'
                    f'<span class="other-file-meta">{html.escape(reason, quote=False)} · +{add_c}/-{del_c}</span></button>'
                )
            other_blocks.append(
                f'<div><div class="sub-block-title">読み飛ばし可 (Safe-to-Skip: {len(skip_records)}件)</div>'
                f'<div class="other-file-list">{"".join(skip_btns)}</div></div>'
            )

        summary_label = f"その他（流し読み {len(secondary_skim)}件 / 読み飛ばし可 {len(skip_records)}件）"
        layer2_parts.append(
            '<details class="layer2-details" id="drawer-other">'
            f"<summary>{summary_label}</summary>"
            f'<div class="layer2-body">{"".join(other_blocks)}</div>'
            "</details>"
        )

    if layer2_parts:
        left_sections.append(f'<div class="layer2-section">{"".join(layer2_parts)}</div>')

    # Extend mode quiz handoff card (ONLY in extend mode)
    if mode == "extend":
        left_sections.append(
            '<aside class="quiz-handoff">'
            "<strong>読了後はチャットへ戻ってください</strong>"
            "理解度チェッククイズ（2〜4問）に回答すると <code>PERSONAL_MEMORY.md</code> が更新され、"
            "この一時 HTML は自動で破棄されます。"
            "</aside>"
        )

    # ---- Left Bottom Linear Step Bar ----
    left_footer_html = ""
    if size != "S" and len(primary_records) > 1:
        next_name = posixpath.basename(primary_records[1]["path"])
        left_footer_html = (
            '<div class="step-footer">'
            '<button type="button" class="step-nav-btn" id="step-prev" disabled>← 前へ</button>'
            f'<span class="step-progress" id="step-progress">1 / {len(primary_records)}</span>'
            f'<button type="button" class="step-nav-btn" id="step-next">次へ: {html.escape(next_name, quote=False)} →</button>'
            "</div>"
        )

    # ---- Right Pane Toolbar & Diff Panels ----
    select_opts: List[str] = []
    bucket_prefix = {"must_read": "[MUST]", "skim": "[SKIM]", "safe_to_skip": "[SKIP]"}
    for rec in ordered_records:
        p = rec["path"]
        bp = bucket_prefix.get(rec["triage"], "[FILE]")
        select_opts.append(
            f'<option value="{html.escape(p, quote=True)}">{bp} {html.escape(p, quote=False)}</option>'
        )

    right_toolbar_html = (
        '<div class="right-toolbar">'
        '<div class="right-toolbar-left">'
        f'<select class="file-select" id="file-select" aria-label="表示ファイル選択">{"".join(select_opts)}</select>'
        '<span class="active-indicator" id="active-indicator">'
        '<span id="active-indicator-text"></span>'
        '<button type="button" class="active-clear-btn" id="active-clear-btn" aria-label="ハイライト解除">×</button>'
        "</span>"
        "</div>"
        '<div class="view-toggle" role="group" aria-label="コード表示モード">'
        '<button type="button" class="view-toggle-btn active" data-view="focused" aria-pressed="true">現在のファイル</button>'
        '<button type="button" class="view-toggle-btn" data-view="all" aria-pressed="false">全ファイル</button>'
        "</div>"
        "</div>"
    )

    right_panels = [
        _render_diff_panel(
            rec["path"],
            rec["triage"],
            rec["triage_item"],
            rec["diff_file"],
            rec["boilerplate_ns"],
            badge_mode,
        )
        for rec in ordered_records
    ]

    initial_file = primary_records[0]["path"] if primary_records else (ordered_records[0]["path"] if ordered_records else "")
    boot_payload = {
        "initialFile": initial_file,
        "mode": mode,
        "size": size,
        "stepOrder": step_order_paths,
    }
    boot_json = json.dumps(boot_payload, ensure_ascii=False).replace("</", "<\\/")

    template_path = Path(__file__).resolve().parent.parent / "assets" / "html_template.html"
    if not template_path.is_file():
        raise BriefingError(f"HTML テンプレートが見つかりません: {template_path}")
    template = template_path.read_text(encoding="utf-8")

    body_attrs = f'data-mode="{html.escape(mode, quote=True)}" data-size="{html.escape(size, quote=True)}"'
    rendered = (
        template.replace("{{HTML_LANG}}", "ja")
        .replace("{{PAGE_TITLE}}", html.escape(title, quote=False))
        .replace("{{BODY_ATTRS}}", body_attrs)
        .replace("{{TOP_BAR_HTML}}", top_bar_html)
        .replace("{{LEFT_PANE_HTML}}", "\n".join(left_sections))
        .replace("{{LEFT_FOOTER_HTML}}", left_footer_html)
        .replace("{{RIGHT_TOOLBAR_HTML}}", right_toolbar_html)
        .replace("{{RIGHT_PANE_HTML}}", "\n".join(right_panels))
        .replace("{{BOOT_JSON}}", boot_json)
    )
    return rendered, size


# ============================================================
# 8. Temp Directory Management, Auto-Sweep, and Safe Cleanup
# ============================================================


def _allowed_temp_bases() -> List[Path]:
    bases: List[Path] = []
    seen: Set[str] = set()
    candidates: List[str] = []
    if os.name == "posix" and os.path.isdir("/tmp"):
        candidates.append("/tmp")
    candidates.append(tempfile.gettempdir())
    for c in candidates:
        rp = os.path.realpath(c)
        if rp not in seen and os.path.isdir(rp):
            seen.add(rp)
            bases.append(Path(rp))
    return bases


def _primary_temp_base() -> Path:
    if os.name == "posix" and os.path.isdir("/tmp") and os.access("/tmp", os.W_OK | os.X_OK):
        return Path("/tmp")
    return Path(tempfile.gettempdir())


def sweep_expired_temp_dirs(sweep_hours: float) -> List[str]:
    """sweep_hours を超過した hfpr-html-* 一時ディレクトリを安全に削除する。"""
    if sweep_hours <= 0:
        return []
    cutoff = time.time() - (sweep_hours * 3600.0)
    swept: List[str] = []
    for base in _allowed_temp_bases():
        try:
            entries = list(base.iterdir())
        except OSError:
            continue
        for entry in entries:
            if not entry.name.startswith(TEMP_PREFIX):
                continue
            try:
                if entry.is_symlink() or not entry.is_dir():
                    continue
                mtime = entry.stat().st_mtime
                if mtime < cutoff:
                    shutil.rmtree(entry)
                    swept.append(str(entry))
            except OSError:
                continue
    return swept


def safe_cleanup_path(raw_path: str) -> Dict[str, Any]:
    """厳格なパス検証のもとで一時 HTML ディレクトリ／ファイルのみを削除する。"""
    if not raw_path or not raw_path.strip():
        raise BriefingError("削除対象パスを指定してください。")

    # Raw traversal check BEFORE resolution
    raw_obj = Path(raw_path)
    if ".." in raw_obj.parts:
        raise BriefingError(f"安全上の理由により '..' を含むパスは拒否されました: {raw_path}")

    # Refuse symlink targets directly
    if os.path.islink(raw_path):
        raise BriefingError(f"安全上の理由によりシンボリックリンクの削除は拒否されました: {raw_path}")

    resolved = Path(os.path.realpath(raw_path))
    allowed_bases = _allowed_temp_bases()

    matched_base: Optional[Path] = None
    for base in allowed_bases:
        if resolved == base:
            raise BriefingError(f"一時ディレクトリルート自体の削除は拒否されました: {raw_path}")
        try:
            if resolved.is_relative_to(base):
                matched_base = base
                break
        except ValueError:
            continue

    if matched_base is None:
        raise BriefingError(f"許可された一時領域外のパスは削除できません: {raw_path}")

    rel_parts = resolved.relative_to(matched_base).parts
    if not rel_parts or not rel_parts[0].startswith(TEMP_PREFIX):
        raise BriefingError(
            f"'{TEMP_PREFIX}*' 以外のパスは削除できません: {raw_path}"
        )

    if len(rel_parts) > 2:
        raise BriefingError(f"深すぎる階層パスは安全上拒否されました: {raw_path}")

    if not resolved.exists():
        return {"status": "ok", "removed": False, "path": str(resolved), "reason": "not_found"}

    if len(rel_parts) == 1:
        if resolved.is_dir():
            shutil.rmtree(resolved)
        else:
            resolved.unlink()
        return {"status": "ok", "removed": True, "path": str(resolved), "removed_dir": str(resolved)}

    # len(rel_parts) == 2 -> file inside <temp>/hfpr-html-xxx/
    parent_dir = resolved.parent
    if resolved.is_dir():
        shutil.rmtree(resolved)
    else:
        resolved.unlink()
    removed_parent = False
    try:
        if parent_dir.is_dir() and not any(parent_dir.iterdir()):
            parent_dir.rmdir()
            removed_parent = True
    except OSError:
        pass
    return {
        "status": "ok",
        "removed": True,
        "path": str(resolved),
        "removed_dir": str(parent_dir) if removed_parent else None,
    }


# ============================================================
# 9. CLI Subcommands (show / render / cleanup)
# ============================================================


def _read_text_source(path_str: str, label: str) -> str:
    if path_str == "-":
        stream = sys.stdin
        if stream is None:
            raise BriefingError(f"{label}: 標準入力が利用できません。")
        buf = getattr(stream, "buffer", None)
        if buf is not None:
            return buf.read().decode("utf-8", errors="replace")
        return stream.read()
    p = Path(path_str)
    if not p.is_file():
        raise BriefingError(f"{label} が見つかりません: {path_str}")
    try:
        return p.read_text(encoding="utf-8", errors="replace")
    except OSError as exc:
        raise BriefingError(f"{label} を読み込めません ({path_str}): {exc}") from exc


def _load_json_file(path_str: str, label: str) -> Dict[str, Any]:
    text = _read_text_source(path_str, label)
    try:
        data = json.loads(text)
    except ValueError as exc:
        raise BriefingError(f"{label} の JSON 解析に失敗しました ({path_str}): {exc}") from exc
    if not isinstance(data, dict):
        raise BriefingError(f"{label} のルートは JSON オブジェクトである必要があります ({path_str})。")
    return data


def cmd_show(args: argparse.Namespace) -> int:
    diff_text = _read_text_source(args.diff, "--diff")
    triage = _load_json_file(args.triage, "--triage")
    diff_files = parse_unified_diff(diff_text)
    diff_map = {f["path"]: f for f in diff_files}
    triage_map = _triage_info_map(triage)

    ordered_paths: List[Tuple[str, str, Optional[Dict[str, Any]]]] = []
    seen: Set[str] = set()
    for bucket in ("must_read", "skim", "safe_to_skip"):
        for item in (triage.get("files") or {}).get(bucket) or []:
            p = str(item.get("path", "")).strip()
            if p and p not in seen:
                seen.add(p)
                ordered_paths.append((bucket, p, item))
    for df in diff_files:
        if df["path"] not in seen:
            seen.add(df["path"])
            b, it = triage_map.get(df["path"], ("must_read", None))
            ordered_paths.append((b, df["path"], it))

    tag_map = {"must_read": "MUST", "skim": "SKIM", "safe_to_skip": "SKIP"}
    out: List[str] = [
        "# Format: data-n (old_line, new_line) | diff line  [Use data-n in briefing.json `lines`]"
    ]

    for bucket, fpath, t_item in ordered_paths:
        dfile = diff_map.get(fpath)
        tag = tag_map.get(bucket, "FILE")
        add_c = dfile["added"] if dfile else int((t_item or {}).get("added") or 0)
        del_c = dfile["deleted"] if dfile else int((t_item or {}).get("deleted") or 0)

        if bucket == "safe_to_skip" and not args.include_skip:
            reason = str((t_item or {}).get("reason", "safe_to_skip"))
            out.append(
                f"SKIPPED [{tag}] {fpath} (+{add_c}/-{del_c}, reason={reason}) — body omitted (use --include-skip to view)"
            )
            continue

        ftype = dfile["type"] if dfile else str((t_item or {}).get("status", "modified"))
        flags = list((t_item or {}).get("flags") or [])
        layer = str((t_item or {}).get("layer", ""))
        meta_parts = [ftype, f"+{add_c}/-{del_c}"]
        if layer:
            meta_parts.append(f"layer={layer}")
        if flags:
            meta_parts.append(f"flags={','.join(flags)}")
        out.append(f"FILE [{tag}] {fpath} ({', '.join(meta_parts)})")

        if dfile is None:
            out.append("  (not present in diff)")
        elif dfile["is_binary"]:
            out.append("  (binary file)")
        else:
            width = max((len(str(ln["n"])) for ln in dfile["lines"]), default=1)
            for ln in dfile["lines"]:
                old_s = f"{ln['old_line']:>4}" if ln["old_line"] is not None else "    "
                new_s = f"{ln['new_line']:>4}" if ln["new_line"] is not None else "    "
                out.append(f"  {ln['n']:>{width}} ({old_s},{new_s}) | {ln['text']}")
        out.append("")

    sys.stdout.write("\n".join(out).rstrip("\n") + "\n")
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    if args.sweep_hours < 0:
        raise BriefingError("--sweep-hours は 0 以上の数値を指定してください。")

    diff_text = _read_text_source(args.diff, "--diff")
    triage = _load_json_file(args.triage, "--triage")
    briefing = _load_json_file(args.briefing, "--briefing")
    diff_files = parse_unified_diff(diff_text)
    diff_map = {f["path"]: f for f in diff_files}

    repo_root_str = (triage.get("meta") or {}).get("repo_root")
    search_dirs: List[Optional[Path]] = [
        Path(args.briefing).resolve().parent if args.briefing != "-" else None,
        Path(repo_root_str) if isinstance(repo_root_str, str) and repo_root_str else None,
        Path.cwd(),
    ]

    errors, warnings = validate_briefing(briefing, triage, diff_map, search_dirs)
    if errors:
        if args.json:
            print(
                json.dumps(
                    {"status": "error", "errors": errors, "warnings": warnings},
                    ensure_ascii=False,
                    indent=2,
                )
            )
        else:
            for err in errors:
                _error(f"ERROR: {err}")
            for w in warnings:
                _error(f"WARN: {w}")
        return 2

    swept_dirs = sweep_expired_temp_dirs(args.sweep_hours)
    rendered_html, size = build_html_document(briefing, triage, diff_files, search_dirs)

    if args.output:
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_dir = output_path.parent
    else:
        tmp_base = _primary_temp_base()
        output_dir = Path(tempfile.mkdtemp(prefix=TEMP_PREFIX, dir=str(tmp_base)))
        output_path = output_dir / "pr-briefing.html"

    output_path.write_text(rendered_html, encoding="utf-8")

    cleaned_inputs: List[str] = []
    if args.cleanup_inputs:
        for inp in (args.diff, args.triage, args.briefing):
            if inp and inp != "-":
                p = Path(inp)
                try:
                    if p.exists():
                        p.unlink()
                        cleaned_inputs.append(str(p))
                except OSError:
                    pass

    if args.json:
        print(
            json.dumps(
                {
                    "status": "ok",
                    "html_path": str(output_path),
                    "output_dir": str(output_dir),
                    "mode": briefing["mode"],
                    "size": size,
                    "warnings": warnings,
                    "cleaned_inputs": cleaned_inputs,
                    "swept_dirs": swept_dirs,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        print(f"Wrote: {output_path}")
        print(f"Dir: {output_dir}")
        print(f"Mode: {briefing['mode']} | Size: {size} | Warnings: {len(warnings)}")
        for w in warnings:
            print(f"WARN: {w}")

    return 0


def cmd_cleanup(args: argparse.Namespace) -> int:
    result = safe_cleanup_path(args.path)
    if args.json:
        print(json.dumps(result, ensure_ascii=False, indent=2))
    else:
        if result["removed"]:
            print(f"Cleaned: {result['path']}")
        else:
            print(f"Already removed: {result['path']}")
    return 0


def _build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(
        prog="build_html_briefing.py",
        description="Human-First PR 対話型 2 ペイン HTML Artifact 生成・検証・破棄 CLI",
        allow_abbrev=False,
    )
    parser.add_argument("--version", action="store_true", help="バージョンを表示して終了する")
    sub = parser.add_subparsers(dest="cmd")

    p_show = sub.add_parser("show", help="data-n と実ソース行番号付き差分を出力する")
    p_show.add_argument("--diff", required=True, help="unified diff ファイルパス（'-' で標準入力）")
    p_show.add_argument("--triage", required=True, help="pr_diff_triage.py の JSON 出力パス")
    p_show.add_argument("--include-skip", action="store_true", help="Safe-to-Skip ファイル本文も表示する")

    p_render = sub.add_parser("render", help="briefing.json と diff/triage から自己完結 HTML を生成する")
    p_render.add_argument("--diff", required=True, help="unified diff ファイルパス（'-' で標準入力）")
    p_render.add_argument("--triage", required=True, help="pr_diff_triage.py の JSON 出力パス")
    p_render.add_argument("--briefing", required=True, help="briefing.json パス")
    p_render.add_argument("-o", "--output", default=None, help="出力 HTML パス（省略時は /tmp/hfpr-html-<rand>/pr-briefing.html）")
    p_render.add_argument("--cleanup-inputs", action="store_true", help="生成成功後に --diff / --triage / --briefing を削除する")
    p_render.add_argument("--sweep-hours", type=float, default=24.0, help="古い hfpr-html-* 一時ディレクトリの自動削除閾値時間（0 で無効、既定: 24）")
    p_render.add_argument("--json", action="store_true", help="結果を JSON で出力する")

    p_clean = sub.add_parser("cleanup", help="一時生成した hfpr-html-* ディレクトリ/ファイルを安全に破棄する")
    p_clean.add_argument("path", help="削除対象の一時 HTML パスまたはディレクトリ")
    p_clean.add_argument("--json", action="store_true", help="結果を JSON で出力する")

    return parser


def main(argv: Optional[List[str]] = None) -> int:
    try:
        _use_utf8(sys.stdout)
        parser = _build_parser()
        args = parser.parse_args(argv)
        if args.version:
            print(f"build_html_briefing.py {__version__} (schema {SCHEMA_VERSION})")
            return 0
        if not args.cmd:
            parser.print_usage(sys.stderr)
            _error("build_html_briefing.py: error: サブコマンド (show / render / cleanup) を指定してください。")
            return 2

        handlers = {"show": cmd_show, "render": cmd_render, "cleanup": cmd_cleanup}
        return handlers[args.cmd](args)
    except BriefingError as exc:
        _error(f"build_html_briefing.py: {exc}")
        return 2
    except Exception as exc:
        _error(f"build_html_briefing.py: 内部エラー: {type(exc).__name__}: {exc}")
        _error(traceback.format_exc().rstrip("\n"))
        return 3


if __name__ == "__main__":
    sys.exit(main())
