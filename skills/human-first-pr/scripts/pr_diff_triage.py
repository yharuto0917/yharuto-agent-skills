#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
pr_diff_triage.py - PR 差分トリアージ CLI（ローカル Git / GitHub PR / unified diff パッチ対応）。

ローカル Git 差分、`--pr <number|url>`（読み取り専用 `gh pr view` / `gh pr diff`）、
または `--patch-file <path|->` の unified diff を解析し、
Must-Read / Skim / Safe-to-Skip の初期分類、自動生成ファイルの手動改変疑い・
非依存マニフェスト改変・テストスキップ・ボイラープレート過多 (`boilerplate_heavy`) の検出、
依存パッケージ変更抽出、仮サイズ (S/M/L/XL) と推定レビュー時間を JSON/Text で出力する。
Python 3.9+ 標準ライブラリのみで動作する。
"""

from __future__ import annotations

import sys

if __name__ == "__main__":
    sys.dont_write_bytecode = True

import argparse
import errno
import json
import math
import os
import posixpath
import re
import subprocess
import traceback
from typing import Any, Dict, List, NoReturn, Optional, Sequence, Set, Tuple

try:
    import tomllib  # Python 3.11+
except ModuleNotFoundError:
    tomllib = None  # type: ignore[assignment]

__version__ = "2.1.0"
SCHEMA_VERSION = 1

BASE_CANDIDATES: Tuple[str, ...] = (
    "origin/main",
    "main",
    "origin/master",
    "master",
    "origin/develop",
    "develop",
    "origin/trunk",
    "trunk",
)

LOCKFILE_TO_MANIFESTS: Dict[str, Tuple[str, ...]] = {
    "package-lock.json": ("package.json",),
    "npm-shrinkwrap.json": ("package.json",),
    "pnpm-lock.yaml": ("package.json", "pnpm-workspace.yaml"),
    "yarn.lock": ("package.json",),
    "bun.lockb": ("package.json",),
    "bun.lock": ("package.json",),
    "Cargo.lock": ("Cargo.toml",),
    "poetry.lock": ("pyproject.toml",),
    "uv.lock": ("pyproject.toml",),
    "Pipfile.lock": ("Pipfile", "pyproject.toml"),
    "Gemfile.lock": ("Gemfile",),
    "composer.lock": ("composer.json",),
    "go.sum": ("go.mod",),
    "Podfile.lock": ("Podfile",),
    "flake.lock": ("flake.nix",),
    "mix.lock": ("mix.exs",),
}

MANIFEST_FILENAMES: Set[str] = {
    "package.json",
    "pyproject.toml",
    "Cargo.toml",
    "go.mod",
    "Gemfile",
    "composer.json",
    "pom.xml",
}

CODEGEN_DIR_NAMES: Set[str] = {"generated", "__generated__"}
BUILD_ARTIFACT_DIR_NAMES: Set[str] = {
    "dist",
    "build",
    "out",
    ".next",
    ".nuxt",
    "target",
    "vendor",
}
TEST_DIR_NAMES: Set[str] = {"tests", "__tests__", "e2e"}

LINTER_IDE_FILES: Set[str] = {
    ".editorconfig",
    ".gitignore",
    ".gitattributes",
    ".prettierignore",
    ".eslintignore",
    ".ruff.toml",
    "ruff.toml",
    ".flake8",
    ".pylintrc",
    "biome.json",
    "biome.jsonc",
    ".stylelintrc",
    ".markdownlint.json",
    ".markdownlint.yaml",
}

RISK_TOKENS: Set[str] = {
    "auth",
    "oauth",
    "jwt",
    "session",
    "permission",
    "permissions",
    "rbac",
    "crypto",
    "secret",
    "secrets",
    "billing",
    "payment",
    "payments",
    "stripe",
    "webhook",
    "webhooks",
    "openapi",
}
RISK_DIR_NAMES: Set[str] = {"migrations", "prisma", "routes", "controllers"}

LANGUAGE_BY_EXT: Dict[str, str] = {
    ".py": "python",
    ".pyi": "python",
    ".pyw": "python",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".mts": "typescript",
    ".cts": "typescript",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".go": "go",
    ".rs": "rust",
    ".java": "java",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".swift": "swift",
    ".rb": "ruby",
    ".php": "php",
    ".cs": "csharp",
    ".cpp": "cpp",
    ".cc": "cpp",
    ".cxx": "cpp",
    ".hpp": "cpp",
    ".hh": "cpp",
    ".hxx": "cpp",
    ".c": "c",
    ".h": "c",
    ".scala": "scala",
    ".sc": "scala",
    ".dart": "dart",
    ".ex": "elixir",
    ".exs": "elixir",
    ".zig": "zig",
    ".lua": "lua",
    ".r": "r",
    ".sql": "sql",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".fish": "shell",
    ".ps1": "powershell",
    ".html": "html",
    ".htm": "html",
    ".css": "css",
    ".scss": "scss",
    ".sass": "scss",
    ".less": "less",
    ".vue": "vue",
    ".svelte": "svelte",
    ".astro": "astro",
    ".graphql": "graphql",
    ".gql": "graphql",
    ".proto": "protobuf",
    ".tf": "terraform",
    ".tfvars": "terraform",
    ".hcl": "terraform",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".json": "json",
    ".jsonc": "json",
    ".toml": "toml",
    ".xml": "xml",
    ".md": "markdown",
    ".mdx": "markdown",
}

LANGUAGE_BY_BASENAME: Dict[str, str] = {
    "dockerfile": "dockerfile",
    "makefile": "makefile",
    "gnumakefile": "makefile",
    "cmakelists.txt": "cmake",
    "gemfile": "ruby",
    "rakefile": "ruby",
    "podfile": "ruby",
}

PROGRAMMING_LANGUAGES: Set[str] = {
    "python",
    "typescript",
    "javascript",
    "go",
    "rust",
    "java",
    "kotlin",
    "swift",
    "ruby",
    "php",
    "csharp",
    "cpp",
    "c",
    "scala",
    "dart",
    "elixir",
    "zig",
    "lua",
    "r",
    "sql",
    "shell",
    "powershell",
    "vue",
    "svelte",
    "astro",
    "graphql",
    "protobuf",
    "terraform",
}

HARD_ESCALATION_WARNING_CODES: Set[str] = {
    "SUSPECTED_MANUAL_GEN_EDIT",
    "TEST_SKIP_OR_ASSERTION_REMOVAL",
    "MIGRATION_FILE",
}

GEN_HEADER_RE = re.compile(
    r"(?:DO NOT EDIT|@generated|auto-?generated|Generated by|Code generated by)",
    re.IGNORECASE,
)
MANUAL_MARKER_RE = re.compile(
    r"\b(?:TODO|FIXME|HACK|manual|console\.log|debugger)\b",
    re.IGNORECASE,
)

TEST_SKIP_RE = re.compile(
    r"(?:"
    r"\b(?:it|test|describe|context|suite)\.skip\s*\("
    r"|\b(?:xdescribe|xit|xtest)\s*\("
    r"|@unittest\.skip(?:If|Unless)?\b"
    r"|@pytest\.mark\.skip(?:if)?\b"
    r"|\bpytest\.skip\s*\("
    r"|\bself\.skipTest\s*\("
    r"|\bt\.Skip(?:f)?\s*\("
    r"|#\[ignore\b"
    r")"
)
ASSERTION_RE = re.compile(
    r"(?:"
    r"\bassert(?:Equal|NotEqual|True|False|IsNone|IsNotNone|In|NotIn|Raises|AlmostEqual|CountEqual)?\b"
    r"|\bexpect\s*\("
    r"|\bshould\."
    r"|\b(?:ASSERT|EXPECT)_[A-Z0-9_]+\b"
    r"|\bt\.(?:Error|Errorf|Fatal|Fatalf)\b"
    r")"
)

IMPORT_LINE_PATTERNS: Tuple[re.Pattern[str], ...] = (
    re.compile(r"^(?:import|export)\b.*?\bfrom\s+['\"][^'\"]+['\"]\s*;?$"),
    re.compile(r"^\}?\s*from\s+['\"][^'\"]+['\"]\s*;?$"),
    re.compile(r"^import\s+(?:type\s+)?['\"][^'\"]+['\"]\s*;?$"),
    re.compile(r"^(?:const|let|var)\s+[^=;]+=\s*require\s*\(\s*['\"][^'\"]+['\"]\s*\)\s*;?$"),
    re.compile(r"^from\s+[A-Za-z0-9_.]+(?:\s+import\s+[A-Za-z0-9_.*,\s()]+)?$"),
    re.compile(r"^import\s+[A-Za-z0-9_.,\s]+(?:\s+as\s+[A-Za-z0-9_]+)?$"),
    re.compile(r"^(?:pub(?:\([^)]*\))?\s+)?use\s+[A-Za-z0-9_:*{}\s,]+;$"),
)

CODE_EXTENSIONS_FOR_IMPORT_ONLY: Set[str] = {
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".mjs",
    ".cjs",
    ".mts",
    ".cts",
    ".py",
    ".pyi",
    ".rs",
}

HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(.*)$")

BOILERPLATE_COMMENT_RE = re.compile(r"^(?://|#(?!\[|!)|/\*|\*(?:/|\s|$)|--\s)")
DEFENSIVE_GUARD_RE = re.compile(
    r"(?:"
    r"\bis\s+(?:not\s+)?None\b"
    r"|(?:===?|!==?)\s*(?:null|undefined)\b"
    r"|\b(?:isinstance|typeof)\s*\("
    r"|\btypeof\s+[A-Za-z_$][A-Za-z0-9_$.]*\s*[!=]==?"
    r"|^\s*if\s*\(\s*!?\s*[A-Za-z_$][A-Za-z0-9_$.]*\s*(?:\)\s*\{?|:\s*$)"
    r"|^\s*if\s+(?:not\s+)?[A-Za-z_][A-Za-z0-9_.]*\s*:\s*$"
    r"|^\s*if\s+(?:len|Array\.isArray)\([^)]+\)\s*(?:===\s*0|==\s*0|>\s*0)"
    r"|^\s*(?:try|finally)\s*[:{]"
    r"|^\s*(?:except\b.*:|catch\b.*\{)"
    r")"
)
EXCEPT_HEADER_RE = re.compile(r"^\s*except\b([^:]*):\s*(.*)$")
CATCH_HEADER_RE = re.compile(r"^\s*\}\s*catch\b|\bcatch\s*(?:\(([^)]*)\))?\s*\{(.*)$")

NON_DEP_PACKAGE_JSON_KEYS: Set[str] = {
    "name",
    "version",
    "description",
    "license",
    "type",
    "main",
    "module",
    "types",
    "typings",
    "packageManager",
    "private",
    "homepage",
    "author",
    "sideEffects",
}

VERSION_SPEC_RE = re.compile(
    r"^(?:\^|~|>=|<=|>|<|=|\*|workspace:|npm:|file:|git\+|https?://|v?\d+\.\d+|\d+\.x|latest$)",
    re.IGNORECASE,
)

BOILERPLATE_GUIDANCE_TEXT = "ボイラープレート箇所は流し読み対象として注記案内すること"


class GitError(Exception):
    """Git コマンド、gh CLI、パッチ入力、または引数状態のエラー（終了コード 2）。"""


def _use_utf8(stream: object, **options: str) -> None:
    """標準出力・標準エラーを UTF-8 / LF 固定に再構成する。"""
    reconfigure = getattr(stream, "reconfigure", None)
    if callable(reconfigure):
        reconfigure(encoding="utf-8", newline="\n", **options)


def _error(message: str) -> None:
    """標準エラーへ安全に 1 行出力する。"""
    stream = sys.stderr
    if stream is None:
        return
    try:
        _use_utf8(stream, errors="backslashreplace")
        print(message, file=stream)
    except (OSError, ValueError):
        pass


def _closed_output_on_windows(error: Exception) -> bool:
    """Windows 環境で閉じたパイプへ書き込んだときの OSError(EINVAL) を判定する。"""
    return (
        os.name == "nt"
        and type(error) is OSError
        and error.errno == errno.EINVAL
        and error.filename is None
        and error.filename2 is None
    )


def _silence_stdout() -> None:
    """BrokenPipeError 時に終了時フラッシュの再失敗を防ぐ。"""
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, sys.stdout.fileno())
    except (AttributeError, OSError, ValueError):
        pass


class _ArgumentParser(argparse.ArgumentParser):
    """UTF-8 対応エラー出力と終了コード 2 を保証する ArgumentParser。"""

    def error(self, message: str) -> NoReturn:
        stream = sys.stderr
        if stream is None:
            self.exit(2)
        _use_utf8(stream, errors="backslashreplace")
        self.print_usage(stream)
        stream.write(f"{self.prog}: error: {message}\n")
        self.exit(2)


def _build_parser() -> argparse.ArgumentParser:
    parser = _ArgumentParser(
        prog="pr_diff_triage.py",
        description="Git 差分・GitHub PR・unified diff パッチを解析し、Must-Read / Skim / Safe-to-Skip と規模仮判定を出力する。",
        allow_abbrev=False,
    )
    parser.add_argument("--base", default=None, help="比較ベースブランチまたはコミット参照")
    parser.add_argument("--head", default=None, help="比較対象 ref（既定: HEAD）")
    parser.add_argument(
        "--mode",
        choices=("committed", "working", "all"),
        default=None,
        help="解析対象モード（committed / working / all、既定: committed）",
    )
    parser.add_argument("--repo", default=None, help="対象 Git リポジトリパス（既定: .）")
    parser.add_argument("--pr", default=None, help="読み取り専用で解析する GitHub PR 番号または URL")
    parser.add_argument(
        "--patch-file",
        default=None,
        help="unified diff ファイルパス（'-' で標準入力、Git リポジトリ外でも実行可）",
    )
    parser.add_argument(
        "--format",
        choices=("json", "text"),
        default="json",
        help="出力形式（既定: json）",
    )
    parser.add_argument("--pretty", action="store_true", help="JSON をインデント整形する")
    parser.add_argument(
        "--save-diff",
        default=None,
        help="解析対象と同一の unified diff を指定パスへ UTF-8 で保存する（親ディレクトリは自動作成）",
    )
    parser.add_argument(
        "--max-patch-bytes",
        type=int,
        default=262144,
        help="パッチ・マニフェスト読込の上限バイト数（既定: 262144）",
    )
    parser.add_argument("--version", action="store_true", help="バージョンを表示して終了する")
    return parser


def _run_git_bytes(
    repo_root: str,
    args: Sequence[str],
    *,
    check: bool = True,
) -> subprocess.CompletedProcess[bytes]:
    """core.quotePath=false と diff.relative=false を付けて Git を実行する。"""
    cmd = ["git", "-C", repo_root, "-c", "core.quotePath=false", "-c", "diff.relative=false", *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, check=False)
    except OSError as exc:
        raise GitError(f"git の実行に失敗しました: {exc}") from exc
    if check and proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise GitError(f"git {' '.join(args)} が失敗しました: {err or proc.returncode}")
    return proc


def _resolve_repo_root(repo_path: str) -> str:
    if not os.path.exists(repo_path):
        raise GitError(f"リポジトリパスが存在しません: {repo_path}")
    try:
        proc = subprocess.run(
            ["git", "-C", repo_path, "rev-parse", "--show-toplevel"],
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise GitError(f"git の実行に失敗しました: {exc}") from exc
    if proc.returncode != 0:
        err = proc.stderr.decode("utf-8", errors="replace").strip()
        raise GitError(f"Git リポジトリではありません ({repo_path}): {err}")
    return proc.stdout.decode("utf-8", errors="surrogateescape").rstrip("\r\n")


def _try_resolve_repo_root(repo_path: Optional[str]) -> Optional[str]:
    if repo_path is None:
        return None
    if not os.path.isdir(repo_path):
        raise GitError(f"指定された --repo パスが存在しないかディレクトリではありません: {repo_path}")
    try:
        proc = subprocess.run(
            ["git", "-C", repo_path, "rev-parse", "--show-toplevel"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return os.path.abspath(repo_path)
    if proc.returncode == 0:
        return proc.stdout.decode("utf-8", errors="surrogateescape").rstrip("\r\n")
    return os.path.abspath(repo_path)


def _verify_commit(repo_root: str, ref: str) -> Optional[str]:
    proc = _run_git_bytes(repo_root, ["rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}"], check=False)
    if proc.returncode != 0:
        return None
    sha = proc.stdout.decode("utf-8", errors="replace").strip()
    return sha or None


def _current_branch(repo_root: str) -> str:
    proc = _run_git_bytes(repo_root, ["branch", "--show-current"], check=False)
    if proc.returncode != 0:
        return ""
    return proc.stdout.decode("utf-8", errors="replace").strip()


def _resolve_base_ref(
    repo_root: str,
    explicit_base: Optional[str],
    head_sha: str,
    mode: str,
) -> Tuple[str, Optional[str]]:
    """純ローカル Git のみでベースブランチを解決する（@{u} は使わない）。"""
    if explicit_base is not None:
        base_sha = _verify_commit(repo_root, explicit_base)
        if base_sha is None:
            raise GitError(f"指定された --base ref が見つかりません: {explicit_base}")
        return explicit_base, base_sha

    sym = _run_git_bytes(
        repo_root, ["symbolic-ref", "--quiet", "refs/remotes/origin/HEAD"], check=False
    )
    if sym.returncode == 0:
        ref_full = sym.stdout.decode("utf-8", errors="replace").strip()
        if ref_full.startswith("refs/remotes/"):
            cand = ref_full[len("refs/remotes/") :]
            cand_sha = _verify_commit(repo_root, cand)
            if cand_sha is not None:
                return cand, cand_sha

    current = _current_branch(repo_root)
    best: Optional[Tuple[int, int, str, str]] = None
    for idx, cand in enumerate(BASE_CANDIDATES):
        is_local = "/" not in cand
        if is_local and current and cand == current:
            continue
        cand_sha = _verify_commit(repo_root, cand)
        if cand_sha is None:
            continue
        mb_proc = _run_git_bytes(repo_root, ["merge-base", cand_sha, head_sha], check=False)
        if mb_proc.returncode != 0:
            continue
        mb_sha = mb_proc.stdout.decode("utf-8", errors="replace").strip()
        cnt_proc = _run_git_bytes(repo_root, ["rev-list", "--count", f"{mb_sha}..{head_sha}"], check=False)
        if cnt_proc.returncode != 0:
            continue
        try:
            distance = int(cnt_proc.stdout.decode("utf-8", errors="replace").strip())
        except ValueError:
            continue
        score = (distance, idx, cand, cand_sha)
        if best is None or score < best:
            best = score

    if best is not None:
        return best[2], best[3]

    if mode in ("working", "all"):
        return "HEAD", head_sha

    raise GitError(
        "ベースブランチを自動特定できませんでした（origin/HEAD や main/master/develop/trunk 候補が存在しません）。--base で明示指定してください。"
    )


def _decode_path(raw: bytes) -> str:
    return raw.decode("utf-8", errors="surrogateescape")


def _parse_numstat_z(data: bytes) -> Dict[str, Tuple[int, int, bool, Optional[str]]]:
    """`git diff --numstat -M -z` の出力を {path: (added, deleted, is_binary, old_path)} へ変換する。"""
    tokens = data.split(b"\x00")
    result: Dict[str, Tuple[int, int, bool, Optional[str]]] = {}
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if not tok:
            i += 1
            continue
        parts = tok.split(b"\t", 2)
        if len(parts) != 3:
            i += 1
            continue
        add_b, del_b, path_b = parts
        is_binary = add_b == b"-" and del_b == b"-"
        added = 0 if is_binary else int(add_b)
        deleted = 0 if is_binary else int(del_b)
        if path_b == b"":
            if i + 2 >= len(tokens):
                break
            old_path = _decode_path(tokens[i + 1])
            new_path = _decode_path(tokens[i + 2])
            result[new_path] = (added, deleted, is_binary, old_path)
            i += 3
        else:
            new_path = _decode_path(path_b)
            result[new_path] = (added, deleted, is_binary, None)
            i += 1
    return result


def _parse_name_status_z(data: bytes) -> List[Tuple[str, str, Optional[str]]]:
    """`git diff --name-status -M -z` の出力を [(status, path, old_path)] へ変換する。"""
    tokens = data.split(b"\x00")
    entries: List[Tuple[str, str, Optional[str]]] = []
    i = 0
    while i < len(tokens):
        tok = tokens[i]
        if not tok:
            i += 1
            continue
        raw_status = tok.decode("ascii", errors="replace")
        code = raw_status[0]
        if code in ("R", "C"):
            if i + 2 >= len(tokens):
                break
            old_path = _decode_path(tokens[i + 1])
            new_path = _decode_path(tokens[i + 2])
            entries.append((code, new_path, old_path))
            i += 3
        else:
            if i + 1 >= len(tokens):
                break
            path = _decode_path(tokens[i + 1])
            entries.append((code, path, None))
            i += 2
    return entries


def _count_untracked_file(abs_path: str) -> Tuple[int, bool]:
    """未追跡ファイルを NUL バイト検査しつつストリーミングで行数を数える。"""
    if os.path.islink(abs_path):
        return 1, False
    try:
        size = os.path.getsize(abs_path)
    except OSError:
        return 0, False
    if size == 0:
        return 0, False
    lines = 0
    last_byte = b""
    is_binary = False
    try:
        with open(abs_path, "rb") as handle:
            first = handle.read(8192)
            if b"\x00" in first:
                return 0, True
            lines += first.count(b"\n")
            last_byte = first[-1:]
            while True:
                chunk = handle.read(65536)
                if not chunk:
                    break
                lines += chunk.count(b"\n")
                last_byte = chunk[-1:]
    except OSError:
        return 0, False
    if last_byte and last_byte != b"\n":
        lines += 1
    return lines, is_binary


def _split_segments(path: str) -> List[str]:
    return [p for p in posixpath.normpath(path).split("/") if p and p != "."]


def _split_risk_tokens(path: str) -> Set[str]:
    """CamelCase や記号区切りを分解してトークン集合を得る（author 等の誤爆防止）。"""
    parts = re.split(r"[/._\-]+", path)
    tokens: Set[str] = set()
    for part in parts:
        if not part:
            continue
        tokens.add(part.lower())
        camel_parts = re.findall(r"[A-Z]+(?=[A-Z][a-z]|\d|$)|[A-Z]?[a-z]+|\d+", part)
        for cp in camel_parts:
            tokens.add(cp.lower())
    return tokens


def _is_lockfile(path: str) -> bool:
    return posixpath.basename(path) in LOCKFILE_TO_MANIFESTS


def _is_snapshot(path: str) -> bool:
    base = posixpath.basename(path)
    if base.endswith(".snap") or base.endswith(".snap.new"):
        return True
    return "__snapshots__" in _split_segments(path)[:-1]


def _is_orm_generated_metadata(path: str) -> bool:
    norm = posixpath.normpath(path)
    segs = _split_segments(norm)
    for idx in range(len(segs) - 1):
        if segs[idx] == "drizzle" and segs[idx + 1] == "meta":
            return True
        if segs[idx] == "generated" and segs[idx + 1] == "prisma":
            return True
    if norm.endswith("prisma/migrations/migration_lock.toml"):
        return True
    return False


def _is_codegen_path(path: str) -> bool:
    base = posixpath.basename(path)
    segs = _split_segments(path)[:-1]
    if any(seg in CODEGEN_DIR_NAMES for seg in segs):
        return True
    if ".gen." in base or ".generated." in base:
        return True
    return base.endswith((".g.dart", ".freezed.dart", ".pb.go", "_pb2.py", "_pb2_grpc.py"))


def _is_build_artifact(path: str) -> bool:
    base = posixpath.basename(path)
    segs = _split_segments(path)[:-1]
    if any(seg in BUILD_ARTIFACT_DIR_NAMES for seg in segs):
        return True
    return base.endswith((".tsbuildinfo", ".min.js", ".min.css", ".bundle.js", ".map"))


def _is_dependency_manifest(path: str) -> bool:
    base = posixpath.basename(path)
    if base in MANIFEST_FILENAMES:
        return True
    if base.startswith("requirements") and base.endswith(".txt"):
        return True
    if base.startswith("build.gradle"):
        return True
    return False


def _is_test_file(path: str) -> bool:
    base = posixpath.basename(path)
    segs = [s.lower() for s in _split_segments(path)[:-1]]
    if any(s in TEST_DIR_NAMES for s in segs):
        return True
    stem, _ = posixpath.splitext(base)
    if base.startswith("test_") or stem.endswith("_test"):
        return True
    return bool(re.search(r"\.(?:test|spec)\.[^.]+$", base, re.IGNORECASE))


def _is_docs_file(path: str) -> bool:
    base = posixpath.basename(path).lower()
    if base.endswith((".md", ".mdx")):
        return True
    return "docs" in [s.lower() for s in _split_segments(path)[:-1]]


def _is_schema_source(path: str) -> bool:
    base = posixpath.basename(path).lower()
    if base.endswith((".proto", ".graphql", ".gql")):
        return True
    if base == "schema.prisma":
        return True
    if base.startswith(("openapi.", "swagger.", "codegen.", "drizzle.config.")):
        return True
    if ".openapi." in base or ".swagger." in base:
        return True
    return False


def _is_risk_path(path: str) -> bool:
    norm = posixpath.normpath(path)
    lower = norm.lower()
    base = posixpath.basename(lower)
    segs = [s.lower() for s in _split_segments(norm)[:-1]]
    if lower.endswith(".sql") or base == "schema.prisma" or base.endswith(".tf"):
        return True
    if base == "dockerfile" or base.startswith("dockerfile."):
        return True
    if ".github" in segs:
        idx = segs.index(".github")
        if idx + 1 < len(segs) and segs[idx + 1] == "workflows":
            return True
    if any(s in RISK_DIR_NAMES for s in segs):
        return True
    if base.startswith(("openapi.", "swagger.")) or ".openapi." in base or ".swagger." in base:
        return True
    tokens = _split_risk_tokens(norm)
    return bool(tokens & RISK_TOKENS)


def _is_migration_file(path: str) -> bool:
    """DB マイグレーションやスキーマ定義（ハード昇格対象）か判定する。"""
    if _is_orm_generated_metadata(path) or _is_test_file(path) or _is_docs_file(path):
        return False
    norm = posixpath.normpath(path)
    lower = norm.lower()
    base = posixpath.basename(lower)
    segs = [s.lower() for s in _split_segments(norm)[:-1]]
    if lower.endswith(".sql") or base == "schema.prisma":
        return True
    if "migrations" in segs:
        return True
    if "alembic" in segs and "versions" in segs:
        return True
    return False


def _detect_language(path: str) -> Optional[str]:
    norm = posixpath.normpath(path)
    base = posixpath.basename(norm).lower()
    if base in LANGUAGE_BY_BASENAME:
        return LANGUAGE_BY_BASENAME[base]
    if base.startswith("dockerfile."):
        return "dockerfile"
    _, ext = posixpath.splitext(base)
    return LANGUAGE_BY_EXT.get(ext)


def _summarize_languages(effective_list: Sequence[Dict[str, Any]]) -> List[str]:
    """effective ファイルから言語一覧を決定論的に重要度・件数順で抽出する。"""
    stats: Dict[str, Dict[str, int]] = {}
    for entry in effective_list:
        if entry.get("is_binary"):
            continue
        lang = _detect_language(str(entry.get("path", "")))
        if not lang:
            continue
        bucket = stats.setdefault(lang, {"must_read": 0, "files": 0, "lines": 0})
        bucket["files"] += 1
        bucket["lines"] += int(entry.get("added", 0)) + int(entry.get("deleted", 0))
        if entry.get("_category") == "must_read":
            bucket["must_read"] += 1

    ordered = sorted(
        stats.items(),
        key=lambda kv: (
            -kv[1]["must_read"],
            -kv[1]["files"],
            -(1 if kv[0] in PROGRAMMING_LANGUAGES else 0),
            -kv[1]["lines"],
            kv[0],
        ),
    )
    return [lang for lang, _ in ordered]


def _describe_risk_kind(path: str) -> str:
    norm = posixpath.normpath(path)
    lower = norm.lower()
    base = posixpath.basename(lower)
    segs = [s.lower() for s in _split_segments(norm)[:-1]]
    tokens = _split_risk_tokens(norm)
    if _is_migration_file(norm):
        return "DBマイグレーション・スキーマ"
    if ".github" in segs and "workflows" in segs:
        return "CIワークフロー"
    if base == "dockerfile" or base.startswith("dockerfile.") or lower.endswith(".tf"):
        return "インフラ・デプロイ設定"
    if tokens & {"auth", "oauth", "jwt", "session", "permission", "permissions", "rbac", "crypto", "secret", "secrets"}:
        return "認証・認可・セキュリティ領域"
    if tokens & {"billing", "payment", "payments", "stripe", "webhook", "webhooks"}:
        return "決済・Webhook領域"
    if any(s in {"routes", "controllers"} for s in segs) or "openapi" in base or "swagger" in base:
        return "公開API境界"
    return "リスク領域"


def _build_risk_notes(effective_list: Sequence[Dict[str, Any]], provisional_size: str) -> List[str]:
    """リスク領域への変更がある場合に簡潔な 1 行リスク注記リストを生成する。"""
    risk_entries = [f for f in effective_list if f.get("is_risk_path")]
    if not risk_entries:
        return []
    notes: List[str] = []
    if provisional_size == "S":
        for entry in risk_entries:
            kind = _describe_risk_kind(entry["path"])
            notes.append(f"{kind}（`{entry['path']}`）の小規模変更です。影響範囲・権限・既存契約への影響を 1 行で確認してください。")
        return notes

    for entry in risk_entries[:5]:
        kind = _describe_risk_kind(entry["path"])
        notes.append(f"{kind}（`{entry['path']}`）に変更があります。")
    if len(risk_entries) > 5:
        notes.append(f"ほか {len(risk_entries) - 5} 件のリスク領域ファイルに変更があります。")
    return notes


def _quote_git_diff_path(prefix: str, path: str) -> str:
    """git diff ヘッダ用に特殊文字を含むパスのみ C クォートする。"""
    full = f"{prefix}{path}"
    needs_quote = any(ch in full for ch in ('"', "\\", "\n", "\r", "\t"))
    if not needs_quote:
        return full
    escaped = (
        full.replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\t", "\\t")
        .replace("\n", "\\n")
        .replace("\r", "\\r")
    )
    return f'"{escaped}"'


def _build_untracked_synthetic_diff(repo_root: str, path: str, is_binary: bool) -> str:
    """未追跡 (?) ファイル用の標準 unified diff ブロックを合成する。"""
    abs_path = os.path.join(repo_root, path)
    a_path = _quote_git_diff_path("a/", path)
    b_path = _quote_git_diff_path("b/", path)

    if os.path.islink(abs_path):
        try:
            target = os.readlink(abs_path)
        except OSError:
            target = ""
        return "\n".join([
            f"diff --git {a_path} {b_path}",
            "new file mode 120000",
            "--- /dev/null",
            f"+++ {b_path}",
            "@@ -0,0 +1,1 @@",
            f"+{target}",
            "\\ No newline at end of file",
            "",
        ])

    if is_binary:
        return "\n".join([
            f"diff --git {a_path} {b_path}",
            "new file mode 100644",
            f"Binary files /dev/null and {b_path} differ",
            "",
        ])

    try:
        with open(abs_path, "rb") as handle:
            raw = handle.read()
    except OSError:
        return ""

    if b"\x00" in raw[:8192]:
        return "\n".join([
            f"diff --git {a_path} {b_path}",
            "new file mode 100644",
            f"Binary files /dev/null and {b_path} differ",
            "",
        ])

    text = raw.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    lines = text.splitlines()
    header = [
        f"diff --git {a_path} {b_path}",
        "new file mode 100644",
        "--- /dev/null",
        f"+++ {b_path}",
    ]
    if not lines:
        return "\n".join(header) + "\n"

    body = [f"@@ -0,0 +1,{len(lines)} @@"] + [f"+{ln}" for ln in lines]
    if not text.endswith("\n"):
        body.append("\\ No newline at end of file")
    return "\n".join(header + body) + "\n"


def _collect_repo_unified_diff(
    repo_root: str,
    diff_target_args: Sequence[str],
    untracked_items: Sequence[Tuple[str, bool]],
) -> str:
    """ローカル Git の解析対象と同じ unified diff（未追跡ファイル含む）を収集する。"""
    proc = _run_git_bytes(repo_root, ["diff", "--no-ext-diff", "-M", *diff_target_args])
    chunks: List[str] = []
    tracked_diff = proc.stdout.decode("utf-8", errors="replace").replace("\r\n", "\n").replace("\r", "\n")
    if tracked_diff:
        if not tracked_diff.endswith("\n"):
            tracked_diff += "\n"
        chunks.append(tracked_diff)
    for path, is_binary in untracked_items:
        syn = _build_untracked_synthetic_diff(repo_root, path, is_binary)
        if syn:
            chunks.append(syn)
    return "".join(chunks)


def _write_saved_diff(save_path: str, diff_text: str) -> None:
    """unified diff を指定パスへ UTF-8 / LF で保存する（親ディレクトリは自動作成）。"""
    normalized = diff_text.replace("\r\n", "\n").replace("\r", "\n")
    abs_target = os.path.abspath(save_path)
    parent = os.path.dirname(abs_target)
    try:
        if parent:
            os.makedirs(parent, exist_ok=True)
        with open(abs_target, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(normalized)
    except OSError as exc:
        raise GitError(f"--save-diff の書き込みに失敗しました ({save_path}): {exc.strerror or exc}") from exc


def _is_linter_or_ide_config(path: str) -> bool:
    base = posixpath.basename(path)
    lower = base.lower()
    segs = [s.lower() for s in _split_segments(path)[:-1]]
    if any(s in {".vscode", ".idea"} for s in segs):
        return True
    if base in LINTER_IDE_FILES:
        return True
    if lower.startswith((".eslintrc", "eslint.config.", ".prettierrc", "prettier.config.", "tsconfig")):
        return True
    return False


def _is_stylesheet(path: str) -> bool:
    return posixpath.basename(path).lower().endswith((".css", ".scss", ".sass", ".less", ".styl"))


def _estimate_layer(path: str) -> str:
    norm = posixpath.normpath(path)
    lower = norm.lower()
    base = posixpath.basename(lower)
    segs = [s.lower() for s in _split_segments(norm)[:-1]]
    if _is_test_file(norm):
        return "tests"
    if _is_docs_file(norm) and not _is_risk_path(norm):
        return "docs"
    if (
        ".github" in segs
        or base == "dockerfile"
        or base.startswith("dockerfile.")
        or lower.endswith(".tf")
        or any(s in {"infra", "terraform", "k8s", "helm", "deploy"} for s in segs)
    ):
        return "infra_ci"
    if (
        lower.endswith(".sql")
        or base == "schema.prisma"
        or any(s in {"migrations", "prisma", "drizzle", "db", "repositories", "models"} for s in segs)
    ):
        return "data_db"
    if (
        any(s in {"routes", "controllers", "handlers", "endpoints", "api", "graphql", "grpc"} for s in segs)
        or "openapi" in base
        or "swagger" in base
        or lower.endswith(".proto")
    ):
        return "api"
    if (
        any(s in {"components", "pages", "views", "screens", "hooks", "styles"} for s in segs)
        or lower.endswith((".tsx", ".jsx", ".vue", ".svelte", ".css", ".scss", ".sass", ".less"))
    ):
        return "ui"
    if _is_linter_or_ide_config(norm) or _is_dependency_manifest(norm) or _is_lockfile(norm):
        return "config"
    return "domain_core"


def _read_git_blob_text(
    repo_root: str,
    rev: str,
    path: str,
    max_bytes: int,
) -> Optional[str]:
    proc = _run_git_bytes(repo_root, ["show", f"{rev}:{path}"], check=False)
    if proc.returncode != 0:
        return None
    raw = proc.stdout[:max_bytes]
    if b"\x00" in raw[:8192]:
        return None
    return raw.decode("utf-8", errors="replace")


def _read_working_text(repo_root: str, path: str, max_bytes: int) -> Optional[str]:
    abs_path = os.path.join(repo_root, path)
    if not os.path.isfile(abs_path):
        return None
    try:
        with open(abs_path, "rb") as handle:
            raw = handle.read(max_bytes)
    except OSError:
        return None
    if b"\x00" in raw[:8192]:
        return None
    return raw.decode("utf-8", errors="replace")


def _read_after_text(
    repo_root: str,
    mode: str,
    head_sha: str,
    path: str,
    status: str,
    max_bytes: int,
) -> Optional[str]:
    if status == "D":
        return None
    if mode in ("working", "all"):
        return _read_working_text(repo_root, path, max_bytes)
    return _read_git_blob_text(repo_root, head_sha, path, max_bytes)


def _read_before_text(
    repo_root: str,
    before_rev: str,
    path: str,
    old_path: Optional[str],
    status: str,
    max_bytes: int,
) -> Optional[str]:
    if status in ("A", "?"):
        return None
    target = old_path or path
    return _read_git_blob_text(repo_root, before_rev, target, max_bytes)


def _get_file_patch(
    repo_root: str,
    mode: str,
    diff_base_rev: str,
    head_sha: str,
    path: str,
    old_path: Optional[str],
    status: str,
    max_patch_bytes: int,
) -> Optional[str]:
    """対象ファイル1件の diff パッチを取得する（サイズ超過時は None）。"""
    if status == "?":
        text = _read_working_text(repo_root, path, max_patch_bytes)
        if text is None:
            return None
        lines = text.splitlines()
        return f"@@ -0,0 +1,{len(lines)} @@\n" + "\n".join("+" + line for line in lines)

    args = ["diff", "--no-ext-diff", "-M"]
    if mode == "committed":
        args.extend([diff_base_rev, head_sha])
    else:
        args.append(diff_base_rev)
    args.append("--")
    if old_path and old_path != path:
        args.append(old_path)
    args.append(path)

    proc = _run_git_bytes(repo_root, args, check=False)
    if proc.returncode != 0 or len(proc.stdout) > max_patch_bytes:
        return None
    return proc.stdout.decode("utf-8", errors="replace")


def _iter_patch_changes(patch: str) -> Tuple[List[str], List[str]]:
    """パッチ本文から (追加行リスト, 削除行リスト) をハンク行数ベースで正確に返す。"""
    added_lines: List[str] = []
    deleted_lines: List[str] = []
    in_hunk = False
    old_rem = 0
    new_rem = 0
    has_counts = False

    for line in patch.splitlines():
        hm = HUNK_HEADER_RE.match(line)
        if hm and (not in_hunk or (has_counts and old_rem <= 0 and new_rem <= 0)):
            in_hunk = True
            old_rem = int(hm.group(2)) if hm.group(2) is not None else 1
            new_rem = int(hm.group(4)) if hm.group(4) is not None else 1
            has_counts = True
            continue
        if line.startswith("diff --git ") and (not in_hunk or (has_counts and old_rem <= 0 and new_rem <= 0)):
            in_hunk = False
            continue
        if not in_hunk:
            continue
        if has_counts and old_rem <= 0 and new_rem <= 0:
            in_hunk = False
            continue
        if line.startswith("\\"):
            continue
        if line.startswith("+"):
            if not has_counts and line.startswith("+++ "):
                continue
            added_lines.append(line[1:])
            new_rem -= 1
        elif line.startswith("-"):
            if not has_counts and line.startswith("--- "):
                continue
            deleted_lines.append(line[1:])
            old_rem -= 1
        elif line.startswith(" ") or line == "":
            old_rem -= 1
            new_rem -= 1
        else:
            in_hunk = False
    return added_lines, deleted_lines


def _is_import_path_only_patch(path: str, patch: str) -> bool:
    _, ext = posixpath.splitext(path.lower())
    if ext not in CODE_EXTENSIONS_FOR_IMPORT_ONLY:
        return False
    added_lines, deleted_lines = _iter_patch_changes(patch)
    changed = [ln.strip() for ln in added_lines + deleted_lines if ln.strip()]
    if not changed:
        return False
    return all(any(pat.match(ln) for pat in IMPORT_LINE_PATTERNS) for ln in changed)


def _has_gen_header(text: Optional[str]) -> bool:
    if not text:
        return False
    head_lines = "\n".join(text.splitlines()[:30])
    return bool(GEN_HEADER_RE.search(head_lines))


def _check_manual_gen_edit(
    *,
    path: str,
    status: str,
    before_text: Optional[str],
    after_text: Optional[str],
    had_header_override: Optional[bool] = None,
    has_header_override: Optional[bool] = None,
    patch: Optional[str],
    any_schema_changed: bool,
) -> Optional[str]:
    """自動生成ファイルへの手動改変疑いがあれば理由を返す。"""
    if status == "D":
        return None
    is_gen_path = _is_codegen_path(path)
    had_header = _has_gen_header(before_text) if had_header_override is None else had_header_override
    has_header = _has_gen_header(after_text) if has_header_override is None else has_header_override

    exempt_from_gen_scan = (
        _is_lockfile(path)
        or _is_snapshot(path)
        or _is_dependency_manifest(path)
        or _is_docs_file(path)
        or _is_test_file(path)
        or _is_orm_generated_metadata(path)
    )
    if exempt_from_gen_scan and not is_gen_path:
        return None

    if not (is_gen_path or had_header or has_header):
        return None

    reasons: List[str] = []
    if had_header and not has_header:
        reasons.append("元からあった自動生成ヘッダ (DO NOT EDIT 等) が削除された")
    if not any_schema_changed:
        reasons.append("同一 PR 内にスキーマ定義元の変更がない")
    if patch:
        added_lines, _ = _iter_patch_changes(patch)
        for line in added_lines:
            m = MANUAL_MARKER_RE.search(line)
            if m:
                reasons.append(f"追加行に手動編集マーカー ({m.group(0)}) を検出")
                break
    if not reasons:
        return None
    return " / ".join(reasons)


def _detect_boilerplate_heavy(
    *,
    path: str,
    status: str,
    reason: str,
    is_binary: bool,
    flags: Sequence[str],
    added_lines: Sequence[str],
) -> bool:
    """AI 由来の冗長な防衛チェック・空 catch/except・過剰コメントの比率が高いか判定する。"""
    if is_binary or status == "D":
        return False
    if "whitespace_or_format_only" in flags:
        return False
    if reason in (
        "lockfile",
        "snapshot",
        "orm_generated_metadata",
        "dependency_manifest",
        "build_artifact",
        "codegen",
        "documentation",
        "linter_or_ide_config",
        "stylesheet",
        "import_path_only",
        "pure_rename",
        "deleted_non_risk",
        "binary_asset",
    ):
        return False
    if _is_docs_file(path):
        return False

    non_empty = [ln.strip() for ln in added_lines if ln.strip()]
    total = len(non_empty)
    if total < 6:
        return False

    comment_count = 0
    defensive_count = 0
    empty_catch_count = 0
    empty_catch_lines = 0
    rethrow_catch_count = 0
    rethrow_lines = 0

    in_c_block_comment = False
    for idx, s in enumerate(non_empty):
        if in_c_block_comment:
            comment_count += 1
            if "*/" in s:
                in_c_block_comment = False
            continue
        if s.startswith("/*"):
            comment_count += 1
            if "*/" not in s[2:]:
                in_c_block_comment = True
            continue
        if BOILERPLATE_COMMENT_RE.match(s):
            comment_count += 1
            continue

        if DEFENSIVE_GUARD_RE.search(s):
            defensive_count += 1

        # Python except の空握りつぶし / 単純再送出
        em = EXCEPT_HEADER_RE.match(s)
        if em:
            rest = em.group(2).strip()
            if rest in ("pass", "...", "return", "return None") or rest.startswith(("pass #", "... #")):
                empty_catch_count += 1
                empty_catch_lines += 1
            elif idx + 1 < total:
                nxt = non_empty[idx + 1]
                if re.match(r"^(?:pass|\.\.\.|return(?:\s+None)?)\s*(?:#.*)?$", nxt):
                    empty_catch_count += 1
                    empty_catch_lines += 2
                elif re.match(r"^raise(?:\s+[A-Za-z_][A-Za-z0-9_]*)?\s*(?:#.*)?$", nxt) and (
                    idx + 2 >= total or not non_empty[idx + 2].startswith(("raise", "return"))
                ):
                    if " as " in em.group(1) and nxt.strip() != "raise":
                        alias = em.group(1).split(" as ", 1)[1].strip()
                        if nxt.strip() == f"raise {alias}":
                            rethrow_catch_count += 1
                            rethrow_lines += 2

        # JS/TS/Java/C# catch の空握りつぶし / 単純再送出
        cm = CATCH_HEADER_RE.search(s)
        if cm:
            tail = (cm.group(2) or "").strip()
            if tail == "}" or re.match(r"^(?://.*)?\}$", tail):
                empty_catch_count += 1
                empty_catch_lines += 1
            elif idx + 1 < total:
                nxt = non_empty[idx + 1]
                if nxt == "}" or (nxt.startswith("//") and idx + 2 < total and non_empty[idx + 2] == "}"):
                    empty_catch_count += 1
                    empty_catch_lines += 2
                elif re.match(r"^return(?:\s+(?:null|undefined))?;?$", nxt) and idx + 2 < total and non_empty[idx + 2] == "}":
                    empty_catch_count += 1
                    empty_catch_lines += 2
                elif cm.group(1):
                    var_name = cm.group(1).strip().split()[0].rstrip(":")
                    if re.match(rf"^throw\s+{re.escape(var_name)}\s*;?$", nxt):
                        rethrow_catch_count += 1
                        rethrow_lines += 2

    comment_ratio = comment_count / total
    if comment_count >= 3 and comment_ratio > 0.40:
        return True
    if empty_catch_count >= 2:
        return True

    combined_lines = comment_count + defensive_count + empty_catch_lines + rethrow_lines
    combined_ratio = combined_lines / total
    if empty_catch_count >= 1 and combined_ratio >= 0.25:
        return True
    if combined_ratio >= 0.50 and (defensive_count >= 3 or rethrow_catch_count >= 1):
        return True
    return False


def _strip_toml_comment(line: str) -> str:
    in_sq = False
    in_dq = False
    escaped = False
    for idx, ch in enumerate(line):
        if escaped:
            escaped = False
            continue
        if ch == "\\" and in_dq:
            escaped = True
            continue
        if ch == '"' and not in_sq:
            in_dq = not in_dq
        elif ch == "'" and not in_dq:
            in_sq = not in_sq
        elif ch == "#" and not in_sq and not in_dq:
            return line[:idx]
    return line


def _parse_toml_simple(text: str) -> Dict[str, Any]:
    """Python 3.9/3.10 向け pyproject.toml / Cargo.toml 簡易パーサ（tomllib フォールバック）。"""
    root: Dict[str, Any] = {}
    current = root
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        line = _strip_toml_comment(lines[i]).strip()
        i += 1
        if not line:
            continue
        if line.startswith("[") and line.endswith("]"):
            is_array_table = line.startswith("[[") and line.endswith("]]")
            header = line[2:-2].strip() if is_array_table else line[1:-1].strip()
            parts = [p.strip().strip('"').strip("'") for p in header.split(".") if p.strip()]
            target: Any = root
            for part in parts[:-1]:
                target = target.setdefault(part, {})
                if isinstance(target, list):
                    target = target[-1]
            last = parts[-1] if parts else ""
            if is_array_table:
                arr = target.setdefault(last, [])
                new_tbl: Dict[str, Any] = {}
                arr.append(new_tbl)
                current = new_tbl
            else:
                current = target.setdefault(last, {})
            continue
        if "=" not in line:
            continue
        key, val_raw = line.split("=", 1)
        key = key.strip().strip('"').strip("'")
        val_str = val_raw.strip()
        while (val_str.count("[") > val_str.count("]") or val_str.count("{") > val_str.count("}")) and i < len(lines):
            val_str += " " + _strip_toml_comment(lines[i]).strip()
            i += 1
        current[key] = _parse_toml_value(val_str)
    return root


def _parse_toml_value(val_str: str) -> Any:
    val_str = val_str.strip()
    if val_str.startswith("[") and val_str.endswith("]"):
        inner = val_str[1:-1].strip()
        if not inner:
            return []
        items = re.findall(r'"([^"]*)"|\'([^\']*)\'', inner)
        return [a or b for a, b in items]
    if val_str.startswith("{") and val_str.endswith("}"):
        inner = val_str[1:-1].strip()
        obj: Dict[str, Any] = {}
        for part in inner.split(","):
            if "=" in part:
                k, v = part.split("=", 1)
                obj[k.strip().strip('"').strip("'")] = _parse_toml_value(v)
        return obj
    if (val_str.startswith('"') and val_str.endswith('"')) or (val_str.startswith("'") and val_str.endswith("'")):
        return val_str[1:-1]
    return val_str


def _load_toml(text: str, use_tomllib: bool = True) -> Dict[str, Any]:
    if not text.strip():
        return {}
    if use_tomllib and tomllib is not None:
        try:
            data = tomllib.loads(text)
            if isinstance(data, dict):
                return data
        except Exception:
            pass
    return _parse_toml_simple(text)


def _parse_pep508_item(spec: str) -> Tuple[str, str]:
    clean = spec.split(";", 1)[0].strip()
    m = re.match(r"^([A-Za-z0-9][A-Za-z0-9._-]*)(?:\[[^\]]*\])?\s*(.*)$", clean)
    if not m:
        return clean, ""
    return m.group(1), m.group(2).strip()


def _extract_pyproject_deps(data: Dict[str, Any]) -> Tuple[Dict[str, str], Dict[str, Any], Dict[str, Any]]:
    """pyproject.toml から (依存dict, 重要非依存キーdict, その他非依存キーdict) を抽出する。"""
    deps: Dict[str, str] = {}
    project = data.get("project") if isinstance(data.get("project"), dict) else {}
    for item in project.get("dependencies", []) if isinstance(project.get("dependencies"), list) else []:
        if isinstance(item, str):
            name, ver = _parse_pep508_item(item)
            if name:
                deps[name] = ver
    opt = project.get("optional-dependencies")
    if isinstance(opt, dict):
        for group_items in opt.values():
            if isinstance(group_items, list):
                for item in group_items:
                    if isinstance(item, str):
                        name, ver = _parse_pep508_item(item)
                        if name:
                            deps[name] = ver

    dep_groups = data.get("dependency-groups")
    if isinstance(dep_groups, dict):
        for group_items in dep_groups.values():
            if isinstance(group_items, list):
                for item in group_items:
                    if isinstance(item, str):
                        name, ver = _parse_pep508_item(item)
                        if name:
                            deps[name] = ver

    tool = data.get("tool") if isinstance(data.get("tool"), dict) else {}
    poetry = tool.get("poetry") if isinstance(tool.get("poetry"), dict) else {}
    for section_key in ("dependencies", "dev-dependencies"):
        sec = poetry.get(section_key)
        if isinstance(sec, dict):
            for pkg, val in sec.items():
                if pkg.lower() == "python":
                    continue
                ver = val.get("version", "") if isinstance(val, dict) else str(val)
                deps[pkg] = ver
    poetry_groups = poetry.get("group")
    if isinstance(poetry_groups, dict):
        for gval in poetry_groups.values():
            if isinstance(gval, dict) and isinstance(gval.get("dependencies"), dict):
                for pkg, val in gval["dependencies"].items():
                    ver = val.get("version", "") if isinstance(val, dict) else str(val)
                    deps[pkg] = ver

    critical_non_dep = {
        "build-system": data.get("build-system"),
        "project.scripts": project.get("scripts"),
        "project.gui-scripts": project.get("gui-scripts"),
        "project.entry-points": project.get("entry-points"),
        "tool.poetry.scripts": poetry.get("scripts"),
        "tool.poetry.plugins": poetry.get("plugins"),
    }
    other_project = {k: v for k, v in project.items() if k not in {"dependencies", "optional-dependencies", "scripts", "gui-scripts", "entry-points"}}
    other_tool = {k: v for k, v in tool.items() if k != "poetry"}
    other_non_dep = {
        "project_other": other_project,
        "tool_other": other_tool,
        "top_other": {k: v for k, v in data.items() if k not in {"project", "dependency-groups", "build-system", "tool"}},
    }
    return deps, critical_non_dep, other_non_dep


def _extract_json_deps(
    text: Optional[str],
    dep_keys: Sequence[str],
    critical_keys: Sequence[str],
) -> Tuple[Dict[str, str], Dict[str, Any], Dict[str, Any]]:
    if not text or not text.strip():
        return {}, {}, {}
    try:
        data = json.loads(text)
    except ValueError:
        return {}, {}, {}
    if not isinstance(data, dict):
        return {}, {}, {}
    deps: Dict[str, str] = {}
    for dk in dep_keys:
        sec = data.get(dk)
        if isinstance(sec, dict):
            for pkg, ver in sec.items():
                if isinstance(pkg, str):
                    deps[pkg] = str(ver)
    crit = {k: data.get(k) for k in critical_keys if k in data}
    other = {k: data.get(k) for k in data if k not in set(dep_keys) and k not in set(critical_keys)}
    return deps, crit, other


def _extract_requirements_deps(text: Optional[str]) -> Dict[str, str]:
    deps: Dict[str, str] = {}
    if not text:
        return deps
    for raw_line in text.splitlines():
        line = raw_line.split("#", 1)[0].strip()
        if not line or line.startswith(("-", "--")):
            continue
        name, ver = _parse_pep508_item(line)
        if name:
            deps[name] = ver
    return deps


def _extract_cargo_deps(data: Dict[str, Any]) -> Tuple[Dict[str, str], Dict[str, Any], Dict[str, Any]]:
    deps: Dict[str, str] = {}
    for key in ("dependencies", "dev-dependencies", "build-dependencies"):
        sec = data.get(key)
        if isinstance(sec, dict):
            for pkg, val in sec.items():
                ver = val.get("version", "") if isinstance(val, dict) else str(val)
                deps[pkg] = ver
    ws = data.get("workspace")
    if isinstance(ws, dict) and isinstance(ws.get("dependencies"), dict):
        for pkg, val in ws["dependencies"].items():
            ver = val.get("version", "") if isinstance(val, dict) else str(val)
            deps[pkg] = ver
    crit = {k: data.get(k) for k in ("bin", "lib", "features") if k in data}
    other = {k: v for k, v in data.items() if k not in {"dependencies", "dev-dependencies", "build-dependencies", "bin", "lib", "features"}}
    return deps, crit, other


def _extract_go_mod_deps(text: Optional[str]) -> Tuple[Dict[str, str], Dict[str, Any], Dict[str, Any]]:
    deps: Dict[str, str] = {}
    other_lines: List[str] = []
    if not text:
        return deps, {}, {}
    in_require = False
    for raw in text.splitlines():
        line = raw.split("//", 1)[0].strip()
        if not line:
            continue
        if line.startswith("require ("):
            in_require = True
            continue
        if in_require:
            if line == ")":
                in_require = False
                continue
            parts = line.split()
            if len(parts) >= 2:
                deps[parts[0]] = parts[1]
            continue
        if line.startswith("require "):
            parts = line[len("require ") :].split()
            if len(parts) >= 2:
                deps[parts[0]] = parts[1]
            continue
        other_lines.append(line)
    return deps, {}, {"directives": other_lines}


def _extract_generic_manifest_deps(base: str, text: Optional[str]) -> Dict[str, str]:
    deps: Dict[str, str] = {}
    if not text:
        return deps
    if base == "Gemfile":
        for m in re.finditer(r"""^\s*gem\s+['"]([^'"]+)['"](?:\s*,\s*['"]([^'"]+)['"])?""", text, re.MULTILINE):
            deps[m.group(1)] = m.group(2) or ""
    elif base == "pom.xml":
        for m in re.finditer(
            r"<dependency>\s*.*?<artifactId>([^<]+)</artifactId>(?:\s*.*?<version>([^<]+)</version>)?.*?</dependency>",
            text,
            re.DOTALL,
        ):
            deps[m.group(1).strip()] = (m.group(2) or "").strip()
    elif base.startswith("build.gradle"):
        for m in re.finditer(
            r"""(?:implementation|api|compileOnly|runtimeOnly|testImplementation)\s*\(?\s*['"]([^:'"]+:[^:'"]+)(?::([^'"]+))?['"]""",
            text,
        ):
            deps[m.group(1)] = m.group(2) or ""
    return deps


def _diff_dep_maps(
    before_deps: Dict[str, str],
    after_deps: Dict[str, str],
) -> Tuple[List[Dict[str, str]], List[Dict[str, str]], List[Dict[str, str]]]:
    added = [{"name": k, "version": after_deps[k]} for k in sorted(after_deps) if k not in before_deps]
    updated = [
        {"name": k, "from_version": before_deps[k], "to_version": after_deps[k]}
        for k in sorted(after_deps)
        if k in before_deps and before_deps[k] != after_deps[k]
    ]
    removed = [{"name": k, "version": before_deps[k]} for k in sorted(before_deps) if k not in after_deps]
    return added, updated, removed


def _analyze_manifest(
    path: str,
    before_text: Optional[str],
    after_text: Optional[str],
) -> Tuple[Dict[str, Any], str]:
    """マニフェストの変更を解析し (dependencyオブジェクト, 昇格レベル 'none'|'skim'|'must_read') を返す。"""
    base = posixpath.basename(path)
    before_crit: Dict[str, Any] = {}
    after_crit: Dict[str, Any] = {}
    before_other: Dict[str, Any] = {}
    after_other: Dict[str, Any] = {}

    if base == "package.json":
        dep_keys = (
            "dependencies",
            "devDependencies",
            "peerDependencies",
            "optionalDependencies",
            "bundledDependencies",
            "bundleDependencies",
            "overrides",
            "resolutions",
        )
        crit_keys = ("scripts", "exports", "bin", "imports", "workspaces")
        before_deps, before_crit, before_other = _extract_json_deps(before_text, dep_keys, crit_keys)
        after_deps, after_crit, after_other = _extract_json_deps(after_text, dep_keys, crit_keys)
    elif base == "composer.json":
        dep_keys = ("require", "require-dev")
        crit_keys = ("scripts", "bin", "autoload", "autoload-dev")
        before_deps, before_crit, before_other = _extract_json_deps(before_text, dep_keys, crit_keys)
        after_deps, after_crit, after_other = _extract_json_deps(after_text, dep_keys, crit_keys)
    elif base == "pyproject.toml":
        before_deps, before_crit, before_other = _extract_pyproject_deps(_load_toml(before_text or ""))
        after_deps, after_crit, after_other = _extract_pyproject_deps(_load_toml(after_text or ""))
    elif base == "Cargo.toml":
        before_deps, before_crit, before_other = _extract_cargo_deps(_load_toml(before_text or ""))
        after_deps, after_crit, after_other = _extract_cargo_deps(_load_toml(after_text or ""))
    elif base == "go.mod":
        before_deps, before_crit, before_other = _extract_go_mod_deps(before_text)
        after_deps, after_crit, after_other = _extract_go_mod_deps(after_text)
    elif base.startswith("requirements") and base.endswith(".txt"):
        before_deps = _extract_requirements_deps(before_text)
        after_deps = _extract_requirements_deps(after_text)
    else:
        before_deps = _extract_generic_manifest_deps(base, before_text)
        after_deps = _extract_generic_manifest_deps(base, after_text)

    added, updated, removed = _diff_dep_maps(before_deps, after_deps)
    crit_changed = before_crit != after_crit
    other_changed = before_other != after_other
    non_dep_changed = crit_changed or other_changed
    promotion = "must_read" if crit_changed else ("skim" if other_changed else "none")
    dep_obj = {
        "manifest": path,
        "added": added,
        "updated": updated,
        "removed": removed,
        "non_dependency_changes": non_dep_changed,
    }
    return dep_obj, promotion


def _try_reconstruct_texts_from_repo(
    repo_root: str,
    path: str,
    old_path: Optional[str],
    status: str,
    hunks: Sequence[Dict[str, Any]],
) -> Optional[Tuple[Optional[str], Optional[str]]]:
    """明示指定された --repo の実ファイルへ unified diff ハンクを適用して before/after 全文を復元する。"""
    if status == "A" or status == "D":
        return None
    local_text = _read_working_text(repo_root, path, 2 * 1024 * 1024)
    if local_text is None and old_path:
        local_text = _read_working_text(repo_root, old_path, 2 * 1024 * 1024)
    if local_text is None or not hunks:
        return None

    local_lines = local_text.splitlines()

    def apply_forward() -> Optional[str]:
        out: List[str] = []
        cursor = 0
        for h in hunks:
            start_idx = max(0, h["old_start"] - 1)
            if start_idx < cursor or start_idx > len(local_lines):
                return None
            out.extend(local_lines[cursor:start_idx])
            pos = start_idx
            for tag, text in h["lines"]:
                if tag in (" ", "-"):
                    if pos >= len(local_lines) or local_lines[pos] != text:
                        return None
                    if tag == " ":
                        out.append(text)
                    pos += 1
                elif tag == "+":
                    out.append(text)
            cursor = pos
        out.extend(local_lines[cursor:])
        return "\n".join(out)

    def apply_reverse() -> Optional[str]:
        out: List[str] = []
        cursor = 0
        for h in hunks:
            start_idx = max(0, h["new_start"] - 1)
            if start_idx < cursor or start_idx > len(local_lines):
                return None
            out.extend(local_lines[cursor:start_idx])
            pos = start_idx
            for tag, text in h["lines"]:
                if tag in (" ", "+"):
                    if pos >= len(local_lines) or local_lines[pos] != text:
                        return None
                    if tag == " ":
                        out.append(text)
                    pos += 1
                elif tag == "-":
                    out.append(text)
            cursor = pos
        out.extend(local_lines[cursor:])
        return "\n".join(out)

    after_reconstructed = apply_forward()
    if after_reconstructed is not None:
        return local_text, after_reconstructed
    before_reconstructed = apply_reverse()
    if before_reconstructed is not None:
        return before_reconstructed, local_text
    return None


def _analyze_json_manifest_from_hunks(
    hunks: Sequence[Dict[str, Any]],
    dep_keys: Sequence[str],
    crit_keys: Sequence[str],
) -> Tuple[Dict[str, str], Dict[str, str], bool, bool]:
    dep_key_set = set(dep_keys)
    crit_key_set = set(crit_keys)
    before_deps: Dict[str, str] = {}
    after_deps: Dict[str, str] = {}
    crit_changed = False
    other_changed = False

    kv_str_re = re.compile(r'^"([^"]+)"\s*:\s*"([^"]*)"\s*,?$')
    kv_open_re = re.compile(r'^"([^"]+)"\s*:\s*([\{\[])')
    kv_any_re = re.compile(r'^"([^"]+)"\s*:')

    def infer_initial_section(hunk: Dict[str, Any]) -> Optional[str]:
        ctx = hunk.get("header_ctx", "")
        m_sec = re.search(r'"([^"]+)"\s*:\s*\{', ctx)
        if m_sec:
            return m_sec.group(1)
        return None

    for hunk in hunks:
        # まずコンテキスト行にバージョン指定風の依存行が含まれるかを確認（セクションヘッダ欠落時用）
        sibling_looks_like_deps = False
        for tag, raw in hunk["lines"]:
            if tag == " ":
                ms = kv_str_re.match(raw.strip())
                if ms and ms.group(1) not in NON_DEP_PACKAGE_JSON_KEYS and VERSION_SPEC_RE.match(ms.group(2).strip()):
                    sibling_looks_like_deps = True
                    break

        for side in ("before", "after"):
            section = infer_initial_section(hunk)
            section_depth = 1 if section else 0
            target_deps = before_deps if side == "before" else after_deps
            active_tag = "-" if side == "before" else "+"

            for tag, raw in hunk["lines"]:
                if tag not in (" ", active_tag):
                    continue
                s = raw.strip()
                if not s:
                    continue

                is_changed = tag == active_tag
                open_m = kv_open_re.match(s)
                if open_m:
                    kname = open_m.group(1)
                    opener = open_m.group(2)
                    closer = "}" if opener == "{" else "]"
                    if opener in s and closer not in s[open_m.end() :]:
                        if section is None:
                            section = kname
                            section_depth = 1
                        else:
                            section_depth += 1
                    if is_changed:
                        if kname in crit_key_set or section in crit_key_set:
                            crit_changed = True
                        elif kname not in dep_key_set:
                            other_changed = True
                    continue

                if section is not None:
                    opens = s.count("{") + s.count("[")
                    closes = s.count("}") + s.count("]")
                    # 単一行エントリ処理後に深さ更新
                    kv_m = kv_str_re.match(s)
                    if is_changed:
                        if section in crit_key_set:
                            crit_changed = True
                        elif section in dep_key_set and kv_m:
                            target_deps[kv_m.group(1)] = kv_m.group(2)
                        elif section in dep_key_set:
                            # dep セクション内のカンマ調整のみの行は非依存変更とみなさない
                            if s not in ("{", "}", "},"):
                                pass
                        else:
                            other_changed = True
                    elif section in dep_key_set and kv_m:
                        target_deps[kv_m.group(1)] = kv_m.group(2)

                    section_depth += opens - closes
                    if section_depth <= 0:
                        section = None
                        section_depth = 0
                    continue

                # section 不明時のヒューリスティック
                if s in ("{", "}", "},", "[", "]", "],"):
                    continue
                kv_m = kv_str_re.match(s)
                if kv_m:
                    kname, kval = kv_m.group(1), kv_m.group(2)
                    if kname in crit_key_set:
                        if is_changed:
                            crit_changed = True
                    elif kname not in NON_DEP_PACKAGE_JSON_KEYS and (
                        sibling_looks_like_deps or (VERSION_SPEC_RE.match(kval.strip()) and raw.startswith("    "))
                    ):
                        target_deps[kname] = kval
                    elif is_changed:
                        other_changed = True
                elif is_changed:
                    ak = kv_any_re.match(s)
                    if ak and ak.group(1) in crit_key_set:
                        crit_changed = True
                    else:
                        other_changed = True

    return before_deps, after_deps, crit_changed, other_changed


def _analyze_toml_manifest_from_hunks(
    base: str,
    hunks: Sequence[Dict[str, Any]],
) -> Tuple[Dict[str, str], Dict[str, str], bool, bool]:
    before_deps: Dict[str, str] = {}
    after_deps: Dict[str, str] = {}
    crit_changed = False
    other_changed = False

    if base == "pyproject.toml":
        crit_sections = {
            "build-system",
            "project.scripts",
            "project.gui-scripts",
            "project.entry-points",
            "tool.poetry.scripts",
            "tool.poetry.plugins",
        }
        dep_sections = {
            "project.optional-dependencies",
            "dependency-groups",
            "tool.poetry.dependencies",
            "tool.poetry.dev-dependencies",
        }
    else:  # Cargo.toml
        crit_sections = {"bin", "lib", "features"}
        dep_sections = {"dependencies", "dev-dependencies", "build-dependencies", "workspace.dependencies"}

    for hunk in hunks:
        ctx = hunk.get("header_ctx", "")
        init_sec = ""
        m_ctx_sec = re.search(r"\[\[?([^\]]+)\]\]?", ctx)
        if m_ctx_sec:
            init_sec = m_ctx_sec.group(1).strip()
        elif base == "pyproject.toml" and "dependencies" in ctx:
            init_sec = "project"

        # 兄弟コンテキストが PEP508 依存文字列か判定
        sibling_pep508 = any(
            tag == " " and re.match(r'^"[A-Za-z0-9][A-Za-z0-9._-]*(?:\[[^\]]*\])?\s*(?:[><=!~]|")', raw.strip())
            for tag, raw in hunk["lines"]
        )

        for side in ("before", "after"):
            target_deps = before_deps if side == "before" else after_deps
            active_tag = "-" if side == "before" else "+"
            section = init_sec
            in_dep_array = base == "pyproject.toml" and "dependencies = [" in ctx

            for tag, raw in hunk["lines"]:
                if tag not in (" ", active_tag):
                    continue
                s = _strip_toml_comment(raw).strip()
                if not s:
                    continue
                is_changed = tag == active_tag

                if s.startswith("[") and s.endswith("]"):
                    sec_name = s.strip("[]").strip()
                    section = sec_name
                    in_dep_array = False
                    if is_changed:
                        if sec_name in crit_sections:
                            crit_changed = True
                        elif sec_name not in dep_sections and not (
                            base == "pyproject.toml" and sec_name.startswith("tool.poetry.group.") and sec_name.endswith(".dependencies")
                        ):
                            other_changed = True
                    continue

                if base == "pyproject.toml":
                    is_poetry_group_dep = section.startswith("tool.poetry.group.") and section.endswith(".dependencies")
                    if in_dep_array:
                        if s.startswith("]"):
                            in_dep_array = False
                            continue
                        for item in re.findall(r'"([^"]+)"|\'([^\']+)\'', s):
                            spec = item[0] or item[1]
                            name, ver = _parse_pep508_item(spec)
                            if name:
                                target_deps[name] = ver
                        continue

                    if "=" in s:
                        k_raw, v_raw = s.split("=", 1)
                        k = k_raw.strip().strip('"').strip("'")
                        v = v_raw.strip()
                        if section in ("project", "") and k == "dependencies":
                            if "[" in v and "]" not in v:
                                in_dep_array = True
                            else:
                                for item in re.findall(r'"([^"]+)"|\'([^\']+)\'', v):
                                    spec = item[0] or item[1]
                                    name, ver = _parse_pep508_item(spec)
                                    if name:
                                        target_deps[name] = ver
                            continue
                        if section == "project.optional-dependencies" or section == "dependency-groups":
                            if "[" in v and "]" not in v:
                                in_dep_array = True
                            for item in re.findall(r'"([^"]+)"|\'([^\']+)\'', v):
                                spec = item[0] or item[1]
                                name, ver = _parse_pep508_item(spec)
                                if name:
                                    target_deps[name] = ver
                            continue
                        if section in ("tool.poetry.dependencies", "tool.poetry.dev-dependencies") or is_poetry_group_dep:
                            if k.lower() != "python":
                                parsed_v = _parse_toml_value(v)
                                ver = parsed_v.get("version", "") if isinstance(parsed_v, dict) else str(parsed_v)
                                target_deps[k] = ver
                            continue
                        if section in crit_sections or (section == "project" and k in ("scripts", "gui-scripts", "entry-points")) or (
                            section == "tool.poetry" and k in ("scripts", "plugins")
                        ):
                            if is_changed:
                                crit_changed = True
                            continue
                        if is_changed:
                            other_changed = True
                        continue

                    if (section in ("project", "project.optional-dependencies", "dependency-groups") or sibling_pep508) and (
                        s.startswith(('"', "'"))
                    ):
                        for item in re.findall(r'"([^"]+)"|\'([^\']+)\'', s):
                            spec = item[0] or item[1]
                            name, ver = _parse_pep508_item(spec)
                            if name:
                                target_deps[name] = ver
                        continue
                    if is_changed and s not in ("[", "]"):
                        other_changed = True
                else:
                    # Cargo.toml
                    if section in dep_sections and "=" in s:
                        k_raw, v_raw = s.split("=", 1)
                        k = k_raw.strip().strip('"').strip("'")
                        parsed_v = _parse_toml_value(v_raw.strip())
                        ver = parsed_v.get("version", "") if isinstance(parsed_v, dict) else str(parsed_v)
                        target_deps[k] = ver
                    elif is_changed:
                        if section in crit_sections:
                            crit_changed = True
                        elif "=" in s:
                            k = s.split("=", 1)[0].strip().strip('"').strip("'")
                            if k in crit_sections:
                                crit_changed = True
                            else:
                                other_changed = True
                        elif s not in ("[", "]"):
                            other_changed = True

    return before_deps, after_deps, crit_changed, other_changed


def _analyze_manifest_from_patch(
    path: str,
    hunks: Sequence[Dict[str, Any]],
    added_lines: Sequence[str],
    deleted_lines: Sequence[str],
    explicit_repo_root: Optional[str],
    old_path: Optional[str],
    status: str,
) -> Tuple[Dict[str, Any], str]:
    """unified diff からマニフェスト変更を解析する（--repo 明示時は復元を優先試行）。"""
    if explicit_repo_root is not None:
        reconstructed = _try_reconstruct_texts_from_repo(explicit_repo_root, path, old_path, status, hunks)
        if reconstructed is not None:
            return _analyze_manifest(path, reconstructed[0], reconstructed[1])

    base = posixpath.basename(path)
    before_deps: Dict[str, str] = {}
    after_deps: Dict[str, str] = {}
    crit_changed = False
    other_changed = False

    if base == "package.json":
        before_deps, after_deps, crit_changed, other_changed = _analyze_json_manifest_from_hunks(
            hunks,
            (
                "dependencies",
                "devDependencies",
                "peerDependencies",
                "optionalDependencies",
                "bundledDependencies",
                "bundleDependencies",
                "overrides",
                "resolutions",
            ),
            ("scripts", "exports", "bin", "imports", "workspaces"),
        )
    elif base == "composer.json":
        before_deps, after_deps, crit_changed, other_changed = _analyze_json_manifest_from_hunks(
            hunks,
            ("require", "require-dev"),
            ("scripts", "bin", "autoload", "autoload-dev"),
        )
    elif base in ("pyproject.toml", "Cargo.toml"):
        before_deps, after_deps, crit_changed, other_changed = _analyze_toml_manifest_from_hunks(base, hunks)
    elif base.startswith("requirements") and base.endswith(".txt"):
        before_deps = _extract_requirements_deps("\n".join(deleted_lines))
        after_deps = _extract_requirements_deps("\n".join(added_lines))
    elif base == "go.mod":
        for hunk in hunks:
            ctx = hunk.get("header_ctx", "")
            for side in ("before", "after"):
                tdeps = before_deps if side == "before" else after_deps
                active_tag = "-" if side == "before" else "+"
                in_req = "require (" in ctx
                for tag, raw in hunk["lines"]:
                    if tag not in (" ", active_tag):
                        continue
                    s = raw.split("//", 1)[0].strip()
                    if not s:
                        continue
                    if s.startswith("require ("):
                        in_req = True
                        continue
                    if in_req and s == ")":
                        in_req = False
                        continue
                    if s.startswith("require "):
                        parts = s[len("require ") :].split()
                        if len(parts) >= 2:
                            tdeps[parts[0]] = parts[1]
                        continue
                    if in_req:
                        parts = s.split()
                        if len(parts) >= 2:
                            tdeps[parts[0]] = parts[1]
                        continue
                    # ハンク文脈に require ( が映らない場合でも module/version 形式を認識
                    m_mod = re.match(r"^([A-Za-z0-9._~/-]+\.[A-Za-z0-9._~/-]+)\s+(v\d+\.\d+\.\d+\S*)", s)
                    if m_mod and not s.startswith(("module ", "replace ", "exclude ", "retract ")):
                        tdeps[m_mod.group(1)] = m_mod.group(2)
                    elif tag == active_tag:
                        other_changed = True
    else:
        for hunk in hunks:
            b_chunk = "\n".join(raw for tag, raw in hunk["lines"] if tag in (" ", "-"))
            a_chunk = "\n".join(raw for tag, raw in hunk["lines"] if tag in (" ", "+"))
            before_deps.update(_extract_generic_manifest_deps(base, b_chunk))
            after_deps.update(_extract_generic_manifest_deps(base, a_chunk))
        if not hunks:
            before_deps = _extract_generic_manifest_deps(base, "\n".join(deleted_lines))
            after_deps = _extract_generic_manifest_deps(base, "\n".join(added_lines))

    added, updated, removed = _diff_dep_maps(before_deps, after_deps)
    non_dep_changed = crit_changed or other_changed
    promotion = "must_read" if crit_changed else ("skim" if other_changed else "none")
    dep_obj = {
        "manifest": path,
        "added": added,
        "updated": updated,
        "removed": removed,
        "non_dependency_changes": non_dep_changed,
    }
    return dep_obj, promotion


def _detect_test_skip_or_assertion_removal(patch: Optional[str]) -> bool:
    if not patch:
        return False
    added_lines, deleted_lines = _iter_patch_changes(patch)
    if any(TEST_SKIP_RE.search(ln) for ln in added_lines):
        return True
    removed_asserts = any(ASSERTION_RE.search(ln) for ln in deleted_lines)
    added_asserts = any(ASSERTION_RE.search(ln) for ln in added_lines)
    if removed_asserts and not added_asserts:
        return True
    return False


def _determine_provisional_size(
    *,
    effective_files: int,
    effective_lines: int,
    code_layers: List[str],
    special_case: Optional[str],
    has_manual_gen_edit: bool,
    has_test_skip: bool = False,
    has_migration_file: bool = False,
    has_risk_path: bool,
    est_max_minutes: int,
) -> Tuple[str, List[str]]:
    reasons: List[str] = []
    has_hard_escalation = has_manual_gen_edit or has_test_skip or has_migration_file

    if special_case == "empty_diff":
        return "S", ["empty_diff (変更ファイル 0件)"]

    if special_case == "skip_only" and not has_manual_gen_edit:
        return "S", ["skip_only (実質コード 0行 / lockfile・自動生成のみ)"]

    if (
        special_case == "docs_or_config_only"
        and effective_files <= 2
        and effective_lines < 50
        and not has_hard_escalation
        and not has_risk_path
    ):
        return "S", [
            f"docs_or_config_only (effective_files={effective_files} <= 2, effective_lines={effective_lines} < 50)"
        ]

    if (
        effective_files <= 2
        and effective_lines < 30
        and len(code_layers) <= 1
        and not has_hard_escalation
    ):
        s_reasons = [
            f"effective_files={effective_files} (<=2)",
            f"effective_lines={effective_lines} (<30)",
            f"code_layers={len(code_layers)} (<=1)",
        ]
        if has_risk_path:
            s_reasons.append("risk_path touched (ハード警告なしのため Size S 維持・1行リスク注記あり)")
        return "S", s_reasons

    if special_case == "docs_or_config_only" or (effective_files <= 10 and effective_lines <= 300):
        if special_case == "docs_or_config_only":
            reasons.append("docs_or_config_only (>=3 files or >=50 lines)")
        else:
            reasons.append(f"effective_files={effective_files} (<=10)")
            reasons.append(f"effective_lines={effective_lines} (<=300)")
            if has_manual_gen_edit and effective_files <= 2 and effective_lines < 30:
                reasons.append("SUSPECTED_MANUAL_GEN_EDIT (SからMへ昇格)")
            if has_test_skip and effective_files <= 2 and effective_lines < 30:
                reasons.append("TEST_SKIP_OR_ASSERTION_REMOVAL (SからMへ昇格)")
            if has_migration_file and effective_files <= 2 and effective_lines < 30:
                reasons.append("MIGRATION_FILE (SからMへ昇格)")
        return "M", reasons

    if special_case != "deletion_heavy":
        xl_reasons: List[str] = []
        if effective_lines > 600:
            xl_reasons.append(f"effective_lines={effective_lines} (>600)")
        if effective_files > 20:
            xl_reasons.append(f"effective_files={effective_files} (>20)")
        if est_max_minutes > 45:
            xl_reasons.append(f"estimated_review_minutes.max={est_max_minutes} (>45)")
        if len(code_layers) >= 4 and effective_lines > 400:
            xl_reasons.append(f"code_layers={len(code_layers)} (>=4) and effective_lines={effective_lines} (>400)")
        if xl_reasons:
            return "XL", xl_reasons

    if special_case == "deletion_heavy":
        reasons.append("deletion_heavy (削除主体PRのためXL分割強制を除外)")
    else:
        reasons.append(f"effective_files={effective_files} (<=20)")
        reasons.append(f"effective_lines={effective_lines} (<=600)")
    return "L", reasons


def _unquote_git_path(token: str) -> str:
    """Git の C エスケープ付きパス表記 ("...") を復元する。"""
    t = token.strip()
    if not (len(t) >= 2 and t.startswith('"') and t.endswith('"')):
        return t
    inner = t[1:-1]
    buf = bytearray()
    i = 0
    escapes = {
        "a": ord("\a"),
        "b": ord("\b"),
        "f": ord("\f"),
        "n": ord("\n"),
        "r": ord("\r"),
        "t": ord("\t"),
        "v": ord("\v"),
        "\\": ord("\\"),
        '"': ord('"'),
    }
    while i < len(inner):
        ch = inner[i]
        if ch == "\\" and i + 1 < len(inner):
            nxt = inner[i + 1]
            if nxt in escapes:
                buf.append(escapes[nxt])
                i += 2
                continue
            if i + 3 < len(inner) and all(c in "01234567" for c in inner[i + 1 : i + 4]):
                buf.append(int(inner[i + 1 : i + 4], 8))
                i += 4
                continue
        buf.extend(ch.encode("utf-8", errors="surrogateescape"))
        i += 1
    return bytes(buf).decode("utf-8", errors="surrogateescape")


def _strip_ab_prefix(path: str, prefix: str) -> str:
    if path.startswith(prefix):
        return path[len(prefix) :]
    return path


def _parse_diff_git_paths(line: str) -> Tuple[Optional[str], Optional[str]]:
    rest = line[len("diff --git ") :]
    if rest.startswith('"'):
        tokens: List[str] = []
        i = 0
        while i < len(rest) and len(tokens) < 2:
            while i < len(rest) and rest[i] == " ":
                i += 1
            if i >= len(rest):
                break
            if rest[i] == '"':
                j = i + 1
                while j < len(rest):
                    if rest[j] == "\\" and j + 1 < len(rest):
                        j += 2
                        continue
                    if rest[j] == '"':
                        break
                    j += 1
                tokens.append(_unquote_git_path(rest[i : j + 1]))
                i = j + 1
            else:
                j = rest.find(" ", i)
                if j == -1:
                    tokens.append(rest[i:])
                    i = len(rest)
                else:
                    tokens.append(rest[i:j])
                    i = j + 1
        if len(tokens) == 2:
            return _strip_ab_prefix(tokens[0], "a/"), _strip_ab_prefix(tokens[1], "b/")
        return None, None

    if rest.startswith("a/"):
        splits: List[int] = []
        pos = 2
        while True:
            idx = rest.find(" b/", pos)
            if idx == -1:
                break
            splits.append(idx)
            pos = idx + 1
        if len(splits) == 1:
            idx = splits[0]
            return rest[2:idx], rest[idx + 3 :]
        for idx in splits:
            if rest[2:idx] == rest[idx + 3 :]:
                return rest[2:idx], rest[idx + 3 :]
        if splits:
            idx = splits[0]
            return rest[2:idx], rest[idx + 3 :]
    parts = rest.split()
    if len(parts) >= 2:
        return _strip_ab_prefix(parts[0], "a/"), _strip_ab_prefix(parts[1], "b/")
    return None, None


def _parse_header_path(raw: str, prefix: str) -> Optional[str]:
    cleaned = raw.strip()
    if cleaned == "/dev/null":
        return None
    # unified diff によっては末尾に \ttimestamp が付くことがある
    if "\t" in cleaned and not cleaned.startswith('"'):
        cleaned = cleaned.split("\t", 1)[0].rstrip()
    unquoted = _unquote_git_path(cleaned)
    return _strip_ab_prefix(unquoted, prefix)


def _parse_unified_diff(diff_text: str) -> List[Dict[str, Any]]:
    """unified diff 文字列を解析し、ファイル別差分情報リストを返す。"""
    normalized = diff_text.replace("\r\n", "\n").replace("\r", "\n")
    lines = normalized.split("\n")
    if lines and lines[-1] == "":
        lines.pop()

    entries: List[Dict[str, Any]] = []
    cur: Optional[Dict[str, Any]] = None
    in_hunk = False
    old_rem = 0
    new_rem = 0
    old_cur = 1
    new_cur = 1
    current_hunk: Optional[Dict[str, Any]] = None

    def flush_current() -> None:
        nonlocal cur, current_hunk, in_hunk
        if cur is None:
            return
        if current_hunk is not None:
            cur["hunks"].append(current_hunk)
            current_hunk = None
        in_hunk = False
        # 最終パス・ステータス確定
        status = cur["status"]
        old_p = cur["old_path"]
        new_p = cur["new_path"]
        if status is None:
            if cur["minus_path"] is None and cur["plus_path"] is not None:
                status = "A"
            elif cur["plus_path"] is None and cur["minus_path"] is not None:
                status = "D"
            else:
                status = "M"
        if status == "A":
            final_path = new_p or cur["plus_path"] or cur["minus_path"] or ""
            eff_old = None
        elif status == "D":
            final_path = old_p or cur["minus_path"] or cur["plus_path"] or ""
            eff_old = None
        elif status in ("R", "C"):
            final_path = new_p or cur["plus_path"] or ""
            eff_old = old_p or cur["minus_path"]
        else:
            final_path = new_p or cur["plus_path"] or old_p or cur["minus_path"] or ""
            eff_old = old_p if (old_p and old_p != final_path) else None

        if not final_path:
            cur = None
            return

        patch_lines: List[str] = []
        for h in cur["hunks"]:
            patch_lines.append(h["header_line"])
            for tag, txt in h["lines"]:
                patch_lines.append(tag + txt)

        is_binary = cur["is_binary"]
        added = 0 if is_binary else cur["added"]
        deleted = 0 if is_binary else cur["deleted"]
        flags: List[str] = []
        if not is_binary and (added > 0 or deleted > 0):
            del_ws = "".join(re.sub(r"\s+", "", ln) for ln in cur["deleted_lines"])
            add_ws = "".join(re.sub(r"\s+", "", ln) for ln in cur["added_lines"])
            if del_ws == add_ws:
                flags.append("whitespace_or_format_only")

        entries.append({
            "path": final_path,
            "old_path": eff_old,
            "status": status,
            "added": added,
            "deleted": deleted,
            "is_binary": is_binary,
            "flags": flags,
            "hunks": cur["hunks"],
            "added_lines": cur["added_lines"],
            "deleted_lines": cur["deleted_lines"],
            "before_top_lines": cur["before_top_lines"],
            "after_top_lines": cur["after_top_lines"],
            "saw_before_top": cur["saw_before_top"],
            "saw_after_top": cur["saw_after_top"],
            "patch": "\n".join(patch_lines) if patch_lines else "",
        })
        cur = None

    def new_entry(old_p: Optional[str] = None, new_p: Optional[str] = None) -> Dict[str, Any]:
        return {
            "old_path": old_p,
            "new_path": new_p,
            "minus_path": old_p,
            "plus_path": new_p,
            "status": None,
            "added": 0,
            "deleted": 0,
            "is_binary": False,
            "hunks": [],
            "added_lines": [],
            "deleted_lines": [],
            "before_top_lines": [],
            "after_top_lines": [],
            "saw_before_top": False,
            "saw_after_top": False,
        }

    idx = 0
    n = len(lines)
    while idx < n:
        line = lines[idx]

        # ハンク内処理（old_rem / new_rem に基づきファイル内容とヘッダを厳密に区別）
        if in_hunk and cur is not None:
            if old_rem <= 0 and new_rem <= 0:
                if current_hunk is not None:
                    cur["hunks"].append(current_hunk)
                    current_hunk = None
                in_hunk = False
                # 同じ行をヘッダ判定へ回す
            else:
                if line.startswith("\\"):
                    idx += 1
                    continue
                if line.startswith("+") and new_rem > 0:
                    text = line[1:]
                    cur["added"] += 1
                    cur["added_lines"].append(text)
                    if new_cur <= 30:
                        cur["saw_after_top"] = True
                        cur["after_top_lines"].append(text)
                    assert current_hunk is not None
                    current_hunk["lines"].append(("+", text))
                    new_cur += 1
                    new_rem -= 1
                    idx += 1
                    continue
                if line.startswith("-") and old_rem > 0:
                    text = line[1:]
                    cur["deleted"] += 1
                    cur["deleted_lines"].append(text)
                    if old_cur <= 30:
                        cur["saw_before_top"] = True
                        cur["before_top_lines"].append(text)
                    assert current_hunk is not None
                    current_hunk["lines"].append(("-", text))
                    old_cur += 1
                    old_rem -= 1
                    idx += 1
                    continue
                if (line.startswith(" ") or line == "") and (old_rem > 0 or new_rem > 0):
                    text = line[1:] if line.startswith(" ") else ""
                    if old_cur <= 30:
                        cur["saw_before_top"] = True
                        cur["before_top_lines"].append(text)
                    if new_cur <= 30:
                        cur["saw_after_top"] = True
                        cur["after_top_lines"].append(text)
                    assert current_hunk is not None
                    current_hunk["lines"].append((" ", text))
                    old_cur += 1
                    new_cur += 1
                    old_rem -= 1
                    new_rem -= 1
                    idx += 1
                    continue
                # 想定外の行（例: 手書きパッチで行数ズレ）が出たらハンク終了してヘッダ処理へ
                if current_hunk is not None:
                    cur["hunks"].append(current_hunk)
                    current_hunk = None
                in_hunk = False

        if line.startswith("diff --git "):
            flush_current()
            op, np = _parse_diff_git_paths(line)
            cur = new_entry(op, np)
            idx += 1
            continue

        # diff --git なしの標準 unified diff (--- a/... / +++ b/...) 対応
        if cur is None and line.startswith("--- ") and idx + 1 < n and lines[idx + 1].startswith("+++ "):
            mp = _parse_header_path(line[4:], "a/")
            pp = _parse_header_path(lines[idx + 1][4:], "b/")
            cur = new_entry(mp, pp)
            cur["minus_path"] = mp
            cur["plus_path"] = pp
            idx += 2
            continue

        if cur is None:
            idx += 1
            continue

        hm = HUNK_HEADER_RE.match(line)
        if hm:
            if current_hunk is not None:
                cur["hunks"].append(current_hunk)
            old_start = int(hm.group(1))
            old_count = int(hm.group(2)) if hm.group(2) is not None else 1
            new_start = int(hm.group(3))
            new_count = int(hm.group(4)) if hm.group(4) is not None else 1
            old_cur = old_start
            new_cur = new_start
            old_rem = old_count
            new_rem = new_count
            current_hunk = {
                "old_start": old_start,
                "old_count": old_count,
                "new_start": new_start,
                "new_count": new_count,
                "header_ctx": hm.group(5).strip(),
                "header_line": line,
                "lines": [],
            }
            in_hunk = True
            idx += 1
            continue

        if line.startswith("new file mode "):
            cur["status"] = "A"
        elif line.startswith("deleted file mode "):
            cur["status"] = "D"
        elif line.startswith("rename from "):
            cur["status"] = "R"
            cur["old_path"] = _unquote_git_path(line[len("rename from ") :].strip())
        elif line.startswith("rename to "):
            cur["status"] = "R"
            cur["new_path"] = _unquote_git_path(line[len("rename to ") :].strip())
        elif line.startswith("copy from "):
            cur["status"] = "C"
            cur["old_path"] = _unquote_git_path(line[len("copy from ") :].strip())
        elif line.startswith("copy to "):
            cur["status"] = "C"
            cur["new_path"] = _unquote_git_path(line[len("copy to ") :].strip())
        elif line.startswith("GIT binary patch"):
            cur["is_binary"] = True
        elif line.startswith("Binary files ") and line.endswith(" differ"):
            cur["is_binary"] = True
            bm = re.match(r"^Binary files (.+) and (.+) differ$", line)
            if bm:
                left = _parse_header_path(bm.group(1), "a/")
                right = _parse_header_path(bm.group(2), "b/")
                cur["minus_path"] = left
                cur["plus_path"] = right
                if left is None and right is not None:
                    cur["status"] = "A"
                    cur["new_path"] = right
                elif right is None and left is not None:
                    cur["status"] = "D"
                    cur["old_path"] = left
        elif line.startswith("--- "):
            mp = _parse_header_path(line[4:], "a/")
            cur["minus_path"] = mp
            if mp is not None and cur["old_path"] is None:
                cur["old_path"] = mp
        elif line.startswith("+++ "):
            pp = _parse_header_path(line[4:], "b/")
            cur["plus_path"] = pp
            if pp is not None and cur["new_path"] is None:
                cur["new_path"] = pp

        idx += 1

    flush_current()
    return entries


def _triage_items(
    *,
    raw_items: List[Dict[str, Any]],
    meta: Dict[str, Any],
    initial_warnings: List[Dict[str, str]],
    get_patch: Any,
    get_added_lines: Any,
    analyze_manifest_item: Any,
    check_gen_headers: Any,
) -> Dict[str, Any]:
    """Git モードと unified diff モード共通の 3 階層仕分け・警告・規模集計エンジン。"""
    warnings: List[Dict[str, str]] = list(initial_warnings)
    changed_basenames = {posixpath.basename(it["path"]) for it in raw_items}
    any_schema_changed = any(_is_schema_source(it["path"]) for it in raw_items)

    must_read: List[Dict[str, Any]] = []
    skim: List[Dict[str, Any]] = []
    safe_to_skip: List[Dict[str, Any]] = []
    dependencies: List[Dict[str, Any]] = []

    for item in raw_items:
        path = item["path"]
        old_path = item["old_path"]
        status = item["status"]
        added = item["added"]
        deleted = item["deleted"]
        is_binary = item["is_binary"]
        flags = list(item["flags"])
        layer = _estimate_layer(path)
        risk_path = _is_risk_path(path)

        category = "must_read"
        reason = "production_code"
        patch_cache: Optional[str] = None
        patch_loaded = False

        def load_patch() -> Optional[str]:
            nonlocal patch_cache, patch_loaded
            if not patch_loaded:
                patch_loaded = True
                if not is_binary:
                    patch_cache = get_patch(item)
            return patch_cache

        if _is_lockfile(path):
            category = "safe_to_skip"
            reason = "lockfile"
            expected_manifests = LOCKFILE_TO_MANIFESTS.get(posixpath.basename(path), ())
            if expected_manifests and not (changed_basenames & set(expected_manifests)):
                warnings.append({
                    "code": "LOCKFILE_WITHOUT_MANIFEST",
                    "severity": "warn",
                    "path": path,
                    "message": f"対応するマニフェスト ({', '.join(expected_manifests)}) に変更がないまま lockfile が変更されています。",
                })
        elif _is_snapshot(path):
            category = "safe_to_skip"
            reason = "snapshot"
        elif _is_orm_generated_metadata(path):
            category = "safe_to_skip"
            reason = "orm_generated_metadata"
        elif _is_dependency_manifest(path):
            category = "safe_to_skip"
            reason = "dependency_manifest"
            dep_obj, promo = analyze_manifest_item(item)
            dependencies.append(dep_obj)
            if promo == "must_read":
                category = "must_read"
                reason = "manifest_non_dependency_critical"
                flags.append("non_dependency_manifest_change")
                warnings.append({
                    "code": "NON_DEPENDENCY_MANIFEST_CHANGE",
                    "severity": "warn",
                    "path": path,
                    "message": "マニフェストの scripts / exports / bin 等（非依存キー）が変更されたため must_read へ昇格しました。",
                })
            elif promo == "skim":
                category = "skim"
                reason = "manifest_non_dependency_other"
                flags.append("non_dependency_manifest_change")
                warnings.append({
                    "code": "NON_DEPENDENCY_MANIFEST_CHANGE",
                    "severity": "warn",
                    "path": path,
                    "message": "マニフェストの依存以外の設定キーが変更されたため skim へ昇格しました。",
                })
        elif _is_build_artifact(path):
            category = "safe_to_skip"
            reason = "build_artifact"
        elif _is_codegen_path(path):
            category = "safe_to_skip"
            reason = "codegen"
        elif _is_test_file(path):
            category = "skim"
            reason = "test_file"
            if status != "D" and _detect_test_skip_or_assertion_removal(load_patch()):
                category = "must_read"
                reason = "test_skip_or_assertion_removal"
                flags.append("test_skip_or_assertion_removal")
                warnings.append({
                    "code": "TEST_SKIP_OR_ASSERTION_REMOVAL",
                    "severity": "warn",
                    "path": path,
                    "message": "テストの skip 追加またはアサーション削除のみが検出されたため must_read へ昇格しました。",
                })
        elif status == "R" and added == 0 and deleted == 0:
            category = "skim"
            reason = "pure_rename"
        elif risk_path:
            if status == "D":
                category = "must_read"
                reason = "risk_path_deletion"
            else:
                category = "must_read"
                reason = "risk_path"
        elif _is_docs_file(path):
            category = "skim"
            reason = "documentation"
        elif _is_linter_or_ide_config(path):
            category = "skim"
            reason = "linter_or_ide_config"
        elif _is_stylesheet(path):
            category = "skim"
            reason = "stylesheet"
        elif status == "D":
            category = "skim"
            reason = "deleted_non_risk"
        elif is_binary:
            category = "skim"
            reason = "binary_asset"
        else:
            category = "must_read"
            reason = "production_code"

        if (
            category in ("must_read", "skim")
            and status == "M"
            and not is_binary
            and reason not in ("test_skip_or_assertion_removal", "manifest_non_dependency_critical")
        ):
            patch_txt = load_patch()
            if patch_txt and _is_import_path_only_patch(path, patch_txt):
                category = "safe_to_skip"
                reason = "import_path_only"
                flags.append("import_path_only")

        if reason not in (
            "lockfile",
            "snapshot",
            "orm_generated_metadata",
            "dependency_manifest",
            "documentation",
            "test_file",
            "test_skip_or_assertion_removal",
        ):
            before_t, after_t, had_ovr, has_ovr = check_gen_headers(item)
            need_patch = _is_codegen_path(path) or (
                _has_gen_header(before_t) if had_ovr is None else had_ovr
            ) or (
                _has_gen_header(after_t) if has_ovr is None else has_ovr
            )
            manual_reason = _check_manual_gen_edit(
                path=path,
                status=status,
                before_text=before_t,
                after_text=after_t,
                had_header_override=had_ovr,
                has_header_override=has_ovr,
                patch=load_patch() if need_patch else None,
                any_schema_changed=any_schema_changed,
            )
            if manual_reason:
                category = "must_read"
                reason = "suspected_manual_gen_edit"
                flags.append("suspected_manual_gen_edit")
                warnings.append({
                    "code": "SUSPECTED_MANUAL_GEN_EDIT",
                    "severity": "error",
                    "path": path,
                    "message": f"自動生成ファイルへの手動改変の疑い ({manual_reason}) のため must_read へ強制昇格しました。",
                })

        if category in ("must_read", "skim") and _is_migration_file(path):
            flags.append("migration_file")
            warnings.append({
                "code": "MIGRATION_FILE",
                "severity": "warn",
                "path": path,
                "message": "DB マイグレーション/スキーマ定義の変更を含むため、ロック影響・後方互換性の確認が必要です。",
            })

        if category in ("must_read", "skim") and not is_binary and status != "D":
            added_lines_for_bp = get_added_lines(item, load_patch)
            if _detect_boilerplate_heavy(
                path=path,
                status=status,
                reason=reason,
                is_binary=is_binary,
                flags=flags,
                added_lines=added_lines_for_bp,
            ):
                flags.append("boilerplate_heavy")

        entry: Dict[str, Any] = {
            "path": path,
            "status": status,
            "added": added,
            "deleted": deleted,
            "is_binary": is_binary,
            "layer": layer,
            "reason": reason,
            "is_risk_path": risk_path,
            "flags": flags,
        }
        if old_path:
            entry["old_path"] = old_path

        if category == "must_read":
            must_read.append(entry)
        elif category == "skim":
            skim.append(entry)
        else:
            safe_to_skip.append(entry)

    total_files = len(raw_items)
    total_added = sum(it["added"] for it in raw_items)
    total_deleted = sum(it["deleted"] for it in raw_items)
    total_lines = total_added + total_deleted

    must_read_files = len(must_read)
    must_read_lines = sum(f["added"] + f["deleted"] for f in must_read)
    skim_files = len(skim)
    skim_lines = sum(f["added"] + f["deleted"] for f in skim)
    safe_to_skip_files = len(safe_to_skip)
    safe_to_skip_lines = sum(f["added"] + f["deleted"] for f in safe_to_skip)

    effective_list = must_read + skim
    effective_tagged = [
        {**f, "_category": "must_read"} for f in must_read
    ] + [
        {**f, "_category": "skim"} for f in skim
    ]
    languages_detected = _summarize_languages(effective_tagged)
    effective_files = len(effective_list)
    effective_added = sum(f["added"] for f in effective_list)
    effective_deleted = sum(f["deleted"] for f in effective_list)
    effective_lines = effective_added + effective_deleted

    if total_lines > 0:
        noise_ratio_pct = round((safe_to_skip_lines / total_lines) * 100.0, 1)
    elif total_files > 0:
        noise_ratio_pct = round((safe_to_skip_files / total_files) * 100.0, 1)
    else:
        noise_ratio_pct = 0.0

    layers_touched = sorted({f["layer"] for f in effective_list})
    code_layers = [lyr for lyr in layers_touched if lyr not in ("tests", "docs")]

    special_case: Optional[str] = None
    if total_files == 0:
        special_case = "empty_diff"
    elif effective_files == 0:
        special_case = "skip_only"
    elif must_read_files == 0:
        special_case = "docs_or_config_only"
    elif effective_lines > 0 and (effective_deleted / effective_lines) >= 0.8 and effective_added <= 30:
        special_case = "deletion_heavy"

    has_dep_changes = any(d["added"] or d["updated"] or d["removed"] for d in dependencies)
    if total_files == 0:
        est_minutes = {"min": 0, "max": 0}
    else:
        must_weighted = sum((f["added"] + f["deleted"]) * (1.3 if f["is_risk_path"] else 1.0) for f in must_read)
        raw_min = (
            must_weighted / 18.0
            + 1.5 * must_read_files
            + skim_lines / 45.0
            + 0.5 * skim_files
            + (1.0 if has_dep_changes else 0.0)
        )
        est_minutes = {
            "min": max(1, math.floor(raw_min * 0.85)),
            "max": max(2, math.ceil(raw_min * 1.2)),
        }

    has_manual_gen_edit = any(w["code"] == "SUSPECTED_MANUAL_GEN_EDIT" for w in warnings)
    has_test_skip = any(w["code"] == "TEST_SKIP_OR_ASSERTION_REMOVAL" for w in warnings)
    has_migration_file = any(w["code"] == "MIGRATION_FILE" for w in warnings)
    has_risk_path = any(f["is_risk_path"] for f in effective_list)
    has_boilerplate_heavy = any("boilerplate_heavy" in f["flags"] for f in effective_list)

    provisional_size, size_reasons = _determine_provisional_size(
        effective_files=effective_files,
        effective_lines=effective_lines,
        code_layers=code_layers,
        special_case=special_case,
        has_manual_gen_edit=has_manual_gen_edit,
        has_test_skip=has_test_skip,
        has_migration_file=has_migration_file,
        has_risk_path=has_risk_path,
        est_max_minutes=est_minutes["max"],
    )
    risk_notes = _build_risk_notes(effective_list, provisional_size)

    must_verify: List[str] = []
    notes: List[str] = []
    if provisional_size == "S":
        must_verify.append("size_s_single_layer_check")
        if has_risk_path:
            must_verify.append("size_s_risk_callout_needed")
    if any(d["added"] or d["updated"] for d in dependencies):
        must_verify.append("dependency_rationale_needed")
    if has_manual_gen_edit:
        must_verify.append("suspected_manual_gen_edit_review")
    if has_test_skip:
        must_verify.append("test_skip_or_assertion_removal_review")
    if has_migration_file:
        must_verify.append("migration_compatibility_check")
    if provisional_size == "XL":
        must_verify.append("xl_split_proposal_check")
    if any(".github/workflows/" in f["path"] for f in effective_list) and effective_files <= 2 and effective_lines < 30:
        must_verify.append("minor_ci_override_to_size_s_if_non_risk")
    if has_boilerplate_heavy:
        must_verify.append("boilerplate_heavy_skim_note")
        notes.append(BOILERPLATE_GUIDANCE_TEXT)

    return {
        "schema_version": SCHEMA_VERSION,
        "meta": meta,
        "summary": {
            "total_files": total_files,
            "total_added": total_added,
            "total_deleted": total_deleted,
            "total_lines": total_lines,
            "effective_files": effective_files,
            "effective_lines": effective_lines,
            "must_read_files": must_read_files,
            "must_read_lines": must_read_lines,
            "skim_files": skim_files,
            "skim_lines": skim_lines,
            "safe_to_skip_files": safe_to_skip_files,
            "safe_to_skip_lines": safe_to_skip_lines,
            "noise_ratio_pct": noise_ratio_pct,
            "provisional_size": provisional_size,
            "size_reasons": size_reasons,
            "special_case": special_case,
            "layers_touched": layers_touched,
            "languages_detected": languages_detected,
            "risk_notes": risk_notes,
            "estimated_review_minutes": est_minutes,
        },
        "warnings": warnings,
        "dependencies": dependencies,
        "files": {
            "must_read": must_read,
            "skim": skim,
            "safe_to_skip": safe_to_skip,
        },
        "ai_override_guidance": {
            "must_verify": must_verify,
            "notes": notes,
        },
    }


def analyze_repo(
    *,
    repo_path: str = ".",
    base: Optional[str] = None,
    head: str = "HEAD",
    mode: str = "committed",
    max_patch_bytes: int = 262144,
    save_diff: Optional[str] = None,
) -> Dict[str, Any]:
    """ローカル Git リポジトリ差分を解析し、トリアージ結果辞書を返す。"""
    repo_root = _resolve_repo_root(repo_path)
    head_sha = _verify_commit(repo_root, head)
    if head_sha is None:
        raise GitError(f"指定された --head ref が見つかりません（またはコミット未作成）: {head}")

    base_ref, base_sha = _resolve_base_ref(repo_root, base, head_sha, mode)
    assert base_sha is not None

    warnings: List[Dict[str, str]] = []
    if mode == "working":
        merge_base_sha = head_sha
        diff_target_args = [head_sha]
    else:
        mb_proc = _run_git_bytes(repo_root, ["merge-base", base_sha, head_sha], check=False)
        if mb_proc.returncode == 0:
            merge_base_sha = mb_proc.stdout.decode("utf-8", errors="replace").strip()
        else:
            merge_base_sha = base_sha
            warnings.append({
                "code": "SHALLOW_OR_UNRELATED_HISTORY",
                "severity": "warn",
                "path": "",
                "message": "git merge-base を解決できないため 2点ドット差分で代替しました（shallow clone の可能性があります）。",
            })
        if mode == "committed":
            diff_target_args = [merge_base_sha, head_sha]
        else:
            diff_target_args = [merge_base_sha]

    numstat_raw = _run_git_bytes(repo_root, ["diff", "--numstat", "-M", "-z", *diff_target_args]).stdout
    status_raw = _run_git_bytes(repo_root, ["diff", "--name-status", "-M", "-z", *diff_target_args]).stdout
    w_numstat_raw = _run_git_bytes(repo_root, ["diff", "-w", "--numstat", "-M", "-z", *diff_target_args]).stdout

    numstat_map = _parse_numstat_z(numstat_raw)
    w_numstat_map = _parse_numstat_z(w_numstat_raw)
    status_entries = _parse_name_status_z(status_raw)

    raw_items: List[Dict[str, Any]] = []
    seen_paths: Set[str] = set()
    for status, path, old_path in status_entries:
        seen_paths.add(path)
        added, deleted, is_binary, ns_old = numstat_map.get(path, (0, 0, False, old_path))
        eff_old = old_path or ns_old
        w_added, w_deleted, _, _ = w_numstat_map.get(path, (0, 0, is_binary, eff_old))
        flags: List[str] = []
        if not is_binary and (added > 0 or deleted > 0) and w_added == 0 and w_deleted == 0:
            flags.append("whitespace_or_format_only")
        raw_items.append({
            "path": path,
            "old_path": eff_old,
            "status": status,
            "added": added,
            "deleted": deleted,
            "is_binary": is_binary,
            "flags": flags,
        })

    untracked_items: List[Tuple[str, bool]] = []
    if mode in ("working", "all"):
        untracked_raw = _run_git_bytes(repo_root, ["ls-files", "--others", "--exclude-standard", "-z"]).stdout
        for raw_p in untracked_raw.split(b"\x00"):
            if not raw_p:
                continue
            path = _decode_path(raw_p)
            if path in seen_paths:
                continue
            seen_paths.add(path)
            lines, is_binary = _count_untracked_file(os.path.join(repo_root, path))
            untracked_items.append((path, is_binary))
            raw_items.append({
                "path": path,
                "old_path": None,
                "status": "?",
                "added": lines,
                "deleted": 0,
                "is_binary": is_binary,
                "flags": ["untracked"],
            })

    if save_diff is not None:
        collected_diff = _collect_repo_unified_diff(repo_root, diff_target_args, untracked_items)
        _write_saved_diff(save_diff, collected_diff)

    def get_patch(item: Dict[str, Any]) -> Optional[str]:
        return _get_file_patch(
            repo_root, mode, merge_base_sha, head_sha, item["path"], item["old_path"], item["status"], max_patch_bytes
        )

    def get_added_lines(item: Dict[str, Any], load_patch_fn: Any) -> List[str]:
        if item["status"] == "?":
            txt = _read_working_text(repo_root, item["path"], max_patch_bytes)
            return txt.splitlines() if txt is not None else []
        p = load_patch_fn()
        if not p:
            return []
        added_l, _ = _iter_patch_changes(p)
        return added_l

    def analyze_manifest_item(item: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
        before_t = _read_before_text(
            repo_root, merge_base_sha, item["path"], item["old_path"], item["status"], max_patch_bytes
        )
        after_t = _read_after_text(repo_root, mode, head_sha, item["path"], item["status"], max_patch_bytes)
        return _analyze_manifest(item["path"], before_t, after_t)

    def check_gen_headers(item: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], Optional[bool], Optional[bool]]:
        limit = min(max_patch_bytes, 16384)
        before_t = _read_before_text(repo_root, merge_base_sha, item["path"], item["old_path"], item["status"], limit)
        after_t = _read_after_text(repo_root, mode, head_sha, item["path"], item["status"], limit)
        return before_t, after_t, None, None

    meta: Dict[str, Any] = {
        "source_type": "git",
        "repo_root": repo_root,
        "base_ref": base_ref,
        "merge_base_sha": merge_base_sha,
        "head_ref": head,
        "head_sha": head_sha,
        "mode": mode,
        "pr": None,
    }
    return _triage_items(
        raw_items=raw_items,
        meta=meta,
        initial_warnings=warnings,
        get_patch=get_patch,
        get_added_lines=get_added_lines,
        analyze_manifest_item=analyze_manifest_item,
        check_gen_headers=check_gen_headers,
    )


def analyze_unified_diff(
    diff_text: str,
    *,
    source_type: str = "patch_file",
    explicit_repo_root: Optional[str] = None,
    patch_file_label: Optional[str] = None,
    pr_meta: Optional[Dict[str, Any]] = None,
    max_patch_bytes: int = 262144,
    save_diff: Optional[str] = None,
) -> Dict[str, Any]:
    """unified diff 文字列を解析し、トリアージ結果辞書を返す。"""
    if save_diff is not None:
        _write_saved_diff(save_diff, diff_text)
    raw_items = _parse_unified_diff(diff_text)

    def get_patch(item: Dict[str, Any]) -> Optional[str]:
        p = item.get("patch") or ""
        if not p or len(p.encode("utf-8", errors="replace")) > max_patch_bytes:
            return None
        return p

    def get_added_lines(item: Dict[str, Any], _load_patch_fn: Any) -> List[str]:
        return list(item.get("added_lines", []))

    def analyze_manifest_item(item: Dict[str, Any]) -> Tuple[Dict[str, Any], str]:
        return _analyze_manifest_from_patch(
            item["path"],
            item["hunks"],
            item["added_lines"],
            item["deleted_lines"],
            explicit_repo_root,
            item["old_path"],
            item["status"],
        )

    def check_gen_headers(item: Dict[str, Any]) -> Tuple[Optional[str], Optional[str], Optional[bool], Optional[bool]]:
        had_ovr: Optional[bool] = None
        has_ovr: Optional[bool] = None
        if item["saw_before_top"]:
            had_ovr = bool(GEN_HEADER_RE.search("\n".join(item["before_top_lines"])))
        if item["saw_after_top"]:
            has_ovr = bool(GEN_HEADER_RE.search("\n".join(item["after_top_lines"])))

        if explicit_repo_root is not None and (had_ovr is None or has_ovr is None):
            local_txt = _read_working_text(explicit_repo_root, item["path"], 8192)
            if local_txt is None and item["old_path"]:
                local_txt = _read_working_text(explicit_repo_root, item["old_path"], 8192)
            if local_txt is not None:
                local_has = _has_gen_header(local_txt)
                if had_ovr is None and item["status"] != "A":
                    had_ovr = local_has
                if has_ovr is None and item["status"] != "D":
                    has_ovr = local_has

        if had_ovr is None:
            had_ovr = False
        if has_ovr is None:
            has_ovr = False
        return None, None, had_ovr, has_ovr

    meta: Dict[str, Any] = {
        "source_type": source_type,
        "repo_root": explicit_repo_root,
        "base_ref": pr_meta["base_ref"] if pr_meta else None,
        "merge_base_sha": None,
        "head_ref": pr_meta["head_ref"] if pr_meta else None,
        "head_sha": None,
        "mode": source_type,
        "pr": pr_meta,
    }
    if patch_file_label is not None:
        meta["patch_file"] = patch_file_label

    return _triage_items(
        raw_items=raw_items,
        meta=meta,
        initial_warnings=[],
        get_patch=get_patch,
        get_added_lines=get_added_lines,
        analyze_manifest_item=analyze_manifest_item,
        check_gen_headers=check_gen_headers,
    )


def analyze_pr(
    *,
    pr_ref: str,
    explicit_repo: Optional[str] = None,
    max_patch_bytes: int = 262144,
    save_diff: Optional[str] = None,
) -> Dict[str, Any]:
    """読み取り専用の `gh pr view` と `gh pr diff` を実行して既存 PR を解析する。"""
    explicit_repo_root = _try_resolve_repo_root(explicit_repo)
    run_cwd = explicit_repo_root if explicit_repo_root is not None else (os.getcwd() if os.path.isdir(os.getcwd()) else None)

    view_cmd = [
        "gh",
        "pr",
        "view",
        pr_ref,
        "--json",
        "number,title,url,baseRefName,headRefName,additions,deletions",
    ]
    try:
        view_proc = subprocess.run(view_cmd, cwd=run_cwd, capture_output=True, check=False)
    except OSError as exc:
        raise GitError(f"gh CLI の実行に失敗しました（GitHub CLI が導入されているか確認してください）: {exc}") from exc
    if view_proc.returncode != 0:
        err = view_proc.stderr.decode("utf-8", errors="replace").strip()
        raise GitError(f"`gh pr view {pr_ref}` が失敗しました: {err or f'exit {view_proc.returncode}'}")

    try:
        view_data = json.loads(view_proc.stdout.decode("utf-8", errors="replace"))
    except ValueError as exc:
        raise GitError(f"`gh pr view` の JSON 出力を解釈できませんでした: {exc}") from exc
    if not isinstance(view_data, dict):
        raise GitError("`gh pr view` の出力形式が不正です（JSON オブジェクトではありません）。")

    diff_cmd = ["gh", "pr", "diff", pr_ref]
    try:
        diff_proc = subprocess.run(diff_cmd, cwd=run_cwd, capture_output=True, check=False)
    except OSError as exc:
        raise GitError(f"`gh pr diff` の実行に失敗しました: {exc}") from exc
    if diff_proc.returncode != 0:
        err = diff_proc.stderr.decode("utf-8", errors="replace").strip()
        raise GitError(f"`gh pr diff {pr_ref}` が失敗しました: {err or f'exit {diff_proc.returncode}'}")

    diff_text = diff_proc.stdout.decode("utf-8", errors="replace")
    pr_meta: Dict[str, Any] = {
        "number": view_data.get("number"),
        "title": view_data.get("title"),
        "url": view_data.get("url"),
        "base_ref": view_data.get("baseRefName"),
        "head_ref": view_data.get("headRefName"),
        "additions": view_data.get("additions"),
        "deletions": view_data.get("deletions"),
    }
    return analyze_unified_diff(
        diff_text,
        source_type="github_pr",
        explicit_repo_root=explicit_repo_root,
        pr_meta=pr_meta,
        max_patch_bytes=max_patch_bytes,
        save_diff=save_diff,
    )


def _read_patch_source(patch_file: str) -> str:
    if patch_file == "-":
        stream = sys.stdin
        if stream is None:
            raise GitError("標準入力が利用できません。")
        try:
            buf = getattr(stream, "buffer", None)
            if buf is not None:
                return buf.read().decode("utf-8", errors="replace")
            return stream.read()
        except OSError as exc:
            raise GitError(f"標準入力からのパッチ読み込みに失敗しました: {exc.strerror or exc}") from exc

    if not os.path.isfile(patch_file):
        raise GitError(f"パッチファイルが見つかりません: {patch_file}")
    try:
        with open(patch_file, "rb") as handle:
            raw = handle.read()
    except OSError as exc:
        raise GitError(f"パッチファイルを開けません ({patch_file}): {exc.strerror or exc}") from exc
    return raw.decode("utf-8", errors="replace")


def render_text_report(result: Dict[str, Any]) -> str:
    meta = result["meta"]
    s = result["summary"]
    source_type = meta.get("source_type", "git")
    if source_type == "github_pr" and isinstance(meta.get("pr"), dict):
        pr_info = meta["pr"]
        header_line = (
            f"PR #{pr_info.get('number')}: {pr_info.get('title') or ''} "
            f"({pr_info.get('base_ref') or '?'} <- {pr_info.get('head_ref') or '?'}) [github_pr]"
        )
    elif source_type == "patch_file":
        header_line = f"Source: patch_file ({meta.get('patch_file', '-')})"
    else:
        mb = (meta.get("merge_base_sha") or "")[:8]
        header_line = f"Base: {meta['base_ref']} ({mb}) -> Head: {meta['head_ref']} [{meta['mode']}]"

    lines = [
        header_line,
        f"Provisional Size: {s['provisional_size']} (special_case={s['special_case']})",
        (
            f"Scope: total {s['total_files']} files (+{s['total_added']}/-{s['total_deleted']} = {s['total_lines']} lines) "
            f"-> effective {s['effective_files']} files ({s['effective_lines']} lines), "
            f"noise {s['noise_ratio_pct']}%, est {s['estimated_review_minutes']['min']}-{s['estimated_review_minutes']['max']} min"
        ),
        f"Layers: {', '.join(s['layers_touched']) or '(none)'}",
        f"Languages: {', '.join(s.get('languages_detected', [])) or '(none)'}",
        f"Reasons: {'; '.join(s['size_reasons'])}",
    ]
    if s.get("risk_notes"):
        lines.append("Risk Notes:")
        for rn in s["risk_notes"]:
            lines.append(f"  - {rn}")
    if result["warnings"]:
        lines.append("Warnings:")
        for w in result["warnings"]:
            lines.append(f"  - [{w['severity'].upper()}] {w['code']} {w['path']}: {w['message']}")
    if result["dependencies"]:
        lines.append("Dependencies:")
        for d in result["dependencies"]:
            added_names = [f"{a['name']}({a['version']})" for a in d["added"]]
            upd_names = [f"{u['name']}({u['from_version']}->{u['to_version']})" for u in d["updated"]]
            lines.append(f"  - {d['manifest']}: added={added_names}, updated={upd_names}, non_dep={d['non_dependency_changes']}")
    for bucket in ("must_read", "skim", "safe_to_skip"):
        items = result["files"][bucket]
        lines.append(f"{bucket} ({len(items)}):")
        for f in items:
            flag_suffix = f" ({', '.join(f['flags'])})" if f.get("flags") else ""
            lines.append(f"  - {f['status']} {f['path']} (+{f['added']}/-{f['deleted']}) [{f['reason']}]{flag_suffix}")
    return "\n".join(lines)


def _run(argv: Optional[List[str]]) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.version:
        print(f"pr_diff_triage.py {__version__} (schema {SCHEMA_VERSION})")
        return 0
    if args.max_patch_bytes <= 0:
        _error("--max-patch-bytes は正の整数を指定してください。")
        return 2

    if args.pr is not None and args.patch_file is not None:
        _error("pr_diff_triage.py: --pr と --patch-file は同時に指定できません。")
        return 2
    if (args.pr is not None or args.patch_file is not None) and (
        args.base is not None or args.head is not None or args.mode is not None
    ):
        _error("pr_diff_triage.py: --pr / --patch-file 指定時は --base / --head / --mode を併用できません。")
        return 2

    try:
        if args.pr is not None:
            result = analyze_pr(
                pr_ref=args.pr,
                explicit_repo=args.repo,
                max_patch_bytes=args.max_patch_bytes,
                save_diff=args.save_diff,
            )
        elif args.patch_file is not None:
            explicit_repo_root = _try_resolve_repo_root(args.repo)
            diff_text = _read_patch_source(args.patch_file)
            result = analyze_unified_diff(
                diff_text,
                source_type="patch_file",
                explicit_repo_root=explicit_repo_root,
                patch_file_label=args.patch_file,
                pr_meta=None,
                max_patch_bytes=args.max_patch_bytes,
                save_diff=args.save_diff,
            )
        else:
            result = analyze_repo(
                repo_path=args.repo if args.repo is not None else ".",
                base=args.base,
                head=args.head if args.head is not None else "HEAD",
                mode=args.mode if args.mode is not None else "committed",
                max_patch_bytes=args.max_patch_bytes,
                save_diff=args.save_diff,
            )
    except GitError as exc:
        _error(f"pr_diff_triage.py: {exc}")
        return 2

    if args.format == "json":
        if args.pretty:
            print(json.dumps(result, ensure_ascii=False, indent=2))
        else:
            print(json.dumps(result, ensure_ascii=False))
    else:
        print(render_text_report(result))

    if sys.stdout is not None:
        sys.stdout.flush()
    return 0


def main(argv: Optional[List[str]] = None) -> int:
    try:
        _use_utf8(sys.stdout)
        return _run(argv)
    except BrokenPipeError:
        _silence_stdout()
        _error("pr_diff_triage.py: 出力先が閉じられたため、結果を最後まで書けませんでした。")
        return 3
    except Exception as error:
        if _closed_output_on_windows(error):
            _silence_stdout()
            _error("pr_diff_triage.py: 出力先が閉じられたため、結果を最後まで書けませんでした。")
            return 3
        _error(f"pr_diff_triage.py: 内部エラー: {type(error).__name__}: {error}")
        _error(traceback.format_exc().rstrip("\n"))
        return 3


if __name__ == "__main__":
    sys.exit(main())
