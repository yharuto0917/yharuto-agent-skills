"""Unified diff parser, critical vs boilerplate file triage, and Mermaid dataflow builder."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath
import re
from typing import Any, Literal, Sequence

Importance = Literal["critical", "boilerplate"]
ArchLayer = Literal["UI", "API", "DOMAIN", "DB", "TEST", "OTHER"]

HUNK_HEADER_RE = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
DIFF_GIT_RE = re.compile(r"^diff --git a/(.+?) b/(.+?)$")

LOCKFILE_NAMES: frozenset[str] = frozenset(
    {
        "package-lock.json",
        "pnpm-lock.yaml",
        "yarn.lock",
        "bun.lock",
        "bun.lockb",
        "poetry.lock",
        "uv.lock",
        "Pipfile.lock",
        "Cargo.lock",
        "go.sum",
        "Gemfile.lock",
        "composer.lock",
        "Podfile.lock",
    }
)

BOILERPLATE_DIRS: frozenset[str] = frozenset(
    {
        "dist",
        "build",
        ".next",
        ".nuxt",
        ".void",
        ".wrangler",
        ".cloudflare",
        "coverage",
        "vendor",
        "node_modules",
        "generated",
        "__generated__",
        ".turbo",
    }
)

STATIC_ASSET_EXTS: frozenset[str] = frozenset(
    {
        ".svg",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".bmp",
        ".avif",
        ".woff",
        ".woff2",
        ".ttf",
        ".otf",
        ".eot",
        ".mp3",
        ".mp4",
        ".wav",
        ".pdf",
        ".zip",
        ".tar",
        ".gz",
    }
)

CONFIG_ONLY_NAMES: frozenset[str] = frozenset(
    {
        ".prettierrc",
        ".prettierrc.json",
        ".prettierrc.yaml",
        ".prettierrc.yml",
        ".prettierignore",
        ".editorconfig",
        ".gitignore",
        ".eslintignore",
        ".nvmrc",
        ".node-version",
        "tsconfig.tsbuildinfo",
    }
)

GENERATED_FILE_RE = re.compile(
    r"(?:\.min\.(?:js|css)$|\.bundle\.js$|\.map$|\.generated\.|\.gen\.|_pb2\.py$|\.pb\.go$)",
    re.IGNORECASE,
)

TEST_PATH_RE = re.compile(
    r"(?:^|/)(?:__tests__|__mocks__|tests?|specs?|fixtures?)/"
    r"|(?:\.(?:test|spec|mock)\.[A-Za-z0-9]+$)"
    r"|(?:^|/)(?:test_[^/]+\.py|[^/]+_test\.(?:py|go|rs))$",
    re.IGNORECASE,
)

API_PATH_RE = re.compile(
    r"(?:^|/)(?:routes/api|api|handlers?|controllers?|endpoints?|middleware|server)/",
    re.IGNORECASE,
)

AUTH_PATH_RE = re.compile(
    r"(?:auth|session|token|permission|rbac|acl|security|crypto|guard|gate)",
    re.IGNORECASE,
)

DB_PATH_RE = re.compile(
    r"(?:^|/)(?:db|database|migrations?|repositories?|models?|storage|store|prisma|drizzle)/"
    r"|\.(?:sql|prisma)$",
    re.IGNORECASE,
)

UI_PATH_RE = re.compile(
    r"(?:^|/)(?:pages|components|views|ui|layouts|styles)/"
    r"|\.(?:tsx|jsx|vue|svelte|astro|css|scss|html)$",
    re.IGNORECASE,
)

DOMAIN_PATH_RE = re.compile(
    r"(?:^|/)(?:domain|services?|usecases?|core|lib|utils?|shared|scripts|engine)/",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class DiffLine:
    """A single line from the new side of a unified diff hunk."""

    line_number: int
    kind: Literal["added", "context"]
    content: str


@dataclass(frozen=True)
class DiffHunk:
    """One @@ hunk inside a unified diff file."""

    old_start: int
    old_count: int
    new_start: int
    new_count: int
    new_lines: tuple[DiffLine, ...]
    removed_lines: tuple[str, ...]


@dataclass(frozen=True)
class ParsedDiffFile:
    """Structured representation of a single file in a unified diff."""

    path: str
    old_path: str | None
    diff: str
    hunks: tuple[DiffHunk, ...]
    is_binary: bool
    is_deleted: bool
    is_new: bool

    @property
    def added_lines(self) -> list[DiffLine]:
        return [
            line
            for hunk in self.hunks
            for line in hunk.new_lines
            if line.kind == "added"
        ]

    @property
    def new_line_numbers(self) -> set[int]:
        return {
            line.line_number for hunk in self.hunks for line in hunk.new_lines
        }

    @property
    def highlight_range(self) -> tuple[int, int] | None:
        added = self.added_lines
        if added:
            return (added[0].line_number, added[-1].line_number)
        if self.hunks:
            first_new = [
                line.line_number
                for hunk in self.hunks
                for line in hunk.new_lines
            ]
            if first_new:
                return (min(first_new), max(first_new))
        return None


@dataclass(frozen=True)
class TriagedFile:
    """File enriched with critical/boilerplate triage classification and layer."""

    parsed: ParsedDiffFile
    importance: Importance
    triage_reason: str
    layer: ArchLayer

    @property
    def path(self) -> str:
        return self.parsed.path

    def to_bundle_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "path": self.parsed.path,
            "importance": self.importance,
            "triageReason": self.triage_reason,
            "diff": self.parsed.diff,
        }
        hr = self.parsed.highlight_range
        if hr is not None:
            payload["highlightRange"] = {"startLine": hr[0], "endLine": hr[1]}
        return payload


@dataclass(frozen=True)
class TriageResult:
    """Aggregated diff triage output ready for SessionBundle generation."""

    files: tuple[TriagedFile, ...]
    dataflow_mermaid: str

    @property
    def critical_files(self) -> list[TriagedFile]:
        return [f for f in self.files if f.importance == "critical"]

    @property
    def boilerplate_files(self) -> list[TriagedFile]:
        return [f for f in self.files if f.importance == "boilerplate"]


def _clean_diff_path(raw: str) -> str:
    cleaned = raw.strip()
    if cleaned.startswith('"') and cleaned.endswith('"') and len(cleaned) >= 2:
        cleaned = cleaned[1:-1]
    if "\t" in cleaned:
        cleaned = cleaned.split("\t", 1)[0]
    if cleaned.startswith("a/") or cleaned.startswith("b/"):
        cleaned = cleaned[2:]
    return cleaned


def _split_diff_blocks(diff_text: str) -> list[list[str]]:
    """Split raw unified diff text into per-file blocks."""
    lines = diff_text.splitlines()
    if not lines:
        return []

    has_diff_git = any(line.startswith("diff --git ") for line in lines)
    blocks: list[list[str]] = []
    current: list[str] = []

    for line in lines:
        is_new_block = (
            line.startswith("diff --git ")
            if has_diff_git
            else (
                line.startswith("--- ")
                and bool(current)
                and any(c.startswith("+++ ") for c in current)
            )
        )
        if is_new_block and current:
            blocks.append(current)
            current = [line]
        else:
            current.append(line)

    if current:
        blocks.append(current)

    return [b for b in blocks if any(row.strip() for row in b)]


def _parse_single_block(block_lines: Sequence[str]) -> ParsedDiffFile | None:
    old_path: str | None = None
    new_path: str | None = None
    is_binary = False
    is_deleted = False
    is_new = False

    hunks: list[DiffHunk] = []
    in_hunk = False
    cur_old_start = 0
    cur_old_count = 0
    cur_new_start = 0
    cur_new_count = 0
    cur_new_line_no = 0
    cur_new_lines: list[DiffLine] = []
    cur_removed: list[str] = []

    def flush_hunk() -> None:
        nonlocal in_hunk, cur_new_lines, cur_removed
        if in_hunk:
            hunks.append(
                DiffHunk(
                    old_start=cur_old_start,
                    old_count=cur_old_count,
                    new_start=cur_new_start,
                    new_count=cur_new_count,
                    new_lines=tuple(cur_new_lines),
                    removed_lines=tuple(cur_removed),
                )
            )
            cur_new_lines = []
            cur_removed = []
            in_hunk = False

    for line in block_lines:
        if not in_hunk:
            m_git = DIFF_GIT_RE.match(line)
            if m_git:
                old_path = _clean_diff_path(m_git.group(1))
                new_path = _clean_diff_path(m_git.group(2))
                continue
            if line.startswith("new file mode"):
                is_new = True
                continue
            if line.startswith("deleted file mode"):
                is_deleted = True
                continue
            if line.startswith("rename from "):
                old_path = _clean_diff_path(line[len("rename from ") :])
                continue
            if line.startswith("rename to "):
                new_path = _clean_diff_path(line[len("rename to ") :])
                continue
            if line.startswith("Binary files ") or line.startswith("GIT binary patch"):
                is_binary = True
                continue
            if line.startswith("--- "):
                raw_old = line[4:].strip()
                if raw_old == "/dev/null":
                    is_new = True
                else:
                    old_path = _clean_diff_path(raw_old)
                continue
            if line.startswith("+++ "):
                raw_new = line[4:].strip()
                if raw_new == "/dev/null":
                    is_deleted = True
                else:
                    new_path = _clean_diff_path(raw_new)
                continue

        m_hunk = HUNK_HEADER_RE.match(line)
        if m_hunk:
            flush_hunk()
            cur_old_start = int(m_hunk.group(1))
            cur_old_count = int(m_hunk.group(2)) if m_hunk.group(2) is not None else 1
            cur_new_start = int(m_hunk.group(3))
            cur_new_count = int(m_hunk.group(4)) if m_hunk.group(4) is not None else 1
            cur_new_line_no = cur_new_start
            in_hunk = True
            continue

        if in_hunk:
            if line.startswith("+") and not line.startswith("+++"):
                cur_new_lines.append(
                    DiffLine(
                        line_number=cur_new_line_no,
                        kind="added",
                        content=line[1:],
                    )
                )
                cur_new_line_no += 1
            elif line.startswith("-") and not line.startswith("---"):
                cur_removed.append(line[1:])
            elif line.startswith(" "):
                cur_new_lines.append(
                    DiffLine(
                        line_number=cur_new_line_no,
                        kind="context",
                        content=line[1:],
                    )
                )
                cur_new_line_no += 1
            elif line.startswith("\\ No newline at end of file"):
                continue

    flush_hunk()

    resolved_path = new_path or old_path
    if not resolved_path:
        return None

    return ParsedDiffFile(
        path=resolved_path,
        old_path=old_path,
        diff="\n".join(block_lines).strip(),
        hunks=tuple(hunks),
        is_binary=is_binary,
        is_deleted=is_deleted,
        is_new=is_new,
    )


def parse_unified_diff(diff_text: str) -> list[ParsedDiffFile]:
    """Parse unified diff text into structured per-file objects."""
    if not diff_text.strip():
        return []
    parsed_files: list[ParsedDiffFile] = []
    for block in _split_diff_blocks(diff_text):
        parsed = _parse_single_block(block)
        if parsed is not None:
            parsed_files.append(parsed)
    return parsed_files


def _normalize_for_format_check(lines: Sequence[str]) -> str:
    joined = "".join(lines)
    # Strip whitespace, trailing commas, semicolons, and normalize quote styles
    normalized = re.sub(r"[\s;,]+", "", joined)
    return normalized.replace("'", '"')


def is_formatting_only_change(parsed: ParsedDiffFile) -> bool:
    """Return True when a hunk only changes whitespace, semicolons, quotes, or commas."""
    added = [line.content for line in parsed.added_lines]
    removed = [rem for hunk in parsed.hunks for rem in hunk.removed_lines]
    if not added or not removed:
        return False
    return _normalize_for_format_check(added) == _normalize_for_format_check(removed)


def infer_arch_layer(path: str) -> ArchLayer:
    """Infer architectural layer from a repository-relative file path."""
    if TEST_PATH_RE.search(path):
        return "TEST"
    if API_PATH_RE.search(path):
        return "API"
    if DB_PATH_RE.search(path):
        return "DB"
    if UI_PATH_RE.search(path):
        return "UI"
    if DOMAIN_PATH_RE.search(path):
        return "DOMAIN"
    ext = PurePosixPath(path).suffix.lower()
    if ext in {".ts", ".js", ".mjs", ".cjs", ".py", ".go", ".rs", ".java", ".kt", ".rb"}:
        return "DOMAIN"
    return "OTHER"


def classify_diff_file(parsed: ParsedDiffFile) -> tuple[Importance, str]:
    """Classify a parsed diff file into `critical` or `boilerplate` with a Japanese reason."""
    posix = PurePosixPath(parsed.path)
    name = posix.name
    suffix = posix.suffix.lower()
    parts_lower = {part.lower() for part in posix.parts[:-1]}

    if name in LOCKFILE_NAMES:
        return (
            "boilerplate",
            "依存関係ロックファイルの自動更新のためボイラープレート扱い（ロジック監査対象外）",
        )

    if parsed.is_binary:
        return (
            "boilerplate",
            "バイナリファイルのため行単位のロジック監査対象外",
        )

    if parts_lower & BOILERPLATE_DIRS or GENERATED_FILE_RE.search(parsed.path):
        return (
            "boilerplate",
            "ビルド成果物・自動生成コードのためボイラープレート扱い",
        )

    if suffix in STATIC_ASSET_EXTS:
        return (
            "boilerplate",
            "静的アセット・画像ファイルのためロジック監査対象外",
        )

    if name in CONFIG_ONLY_NAMES:
        return (
            "boilerplate",
            "フォーマッターや開発ツール設定のみの補助ファイルのためボイラープレート扱い",
        )

    if is_formatting_only_change(parsed):
        return (
            "boilerplate",
            "空白・引用符・セミコロン等の体裁整形のみの変更のためボイラープレート扱い",
        )

    if TEST_PATH_RE.search(parsed.path):
        return (
            "critical",
            "テストの妥当性・モック乖離・エッジケース網羅を検証するため監査対象",
        )

    if AUTH_PATH_RE.search(parsed.path):
        return (
            "critical",
            "認証・認可・セキュリティ境界に関わる変更のため最優先で監査対象",
        )

    if API_PATH_RE.search(parsed.path):
        return (
            "critical",
            "外部入力を受け取るAPI・ミドルウェア境界のため最優先で監査対象",
        )

    if DB_PATH_RE.search(parsed.path):
        return (
            "critical",
            "永続化・データスキーマ境界の変更のため優先監査対象",
        )

    if UI_PATH_RE.search(parsed.path):
        return (
            "critical",
            "UIコンポーネント・状態管理に関わる変更のため監査対象",
        )

    if DOMAIN_PATH_RE.search(parsed.path):
        return (
            "critical",
            "ドメインロジック・共通処理の変更のため監査対象",
        )

    return (
        "critical",
        "実行ロジックに影響するソースコード変更のため監査対象",
    )


def _sanitize_mermaid_label(text: str) -> str:
    cleaned = text.replace('"', "'").replace("\n", " ").replace("[", "(").replace("]", ")")
    return cleaned.strip()


def _format_layer_files(files: Sequence[TriagedFile]) -> str:
    names = [PurePosixPath(f.path).name for f in files]
    if len(names) <= 2:
        return ", ".join(names)
    return f"{names[0]}, {names[1]} ほか{len(names) - 2}件"


def build_dataflow_mermaid(triaged_files: Sequence[TriagedFile]) -> str:
    """Build a valid `flowchart LR` Mermaid diagram describing change dataflow across layers."""
    critical = [f for f in triaged_files if f.importance == "critical"]
    if not critical:
        if triaged_files:
            sample = _sanitize_mermaid_label(_format_layer_files(triaged_files))
            return (
                "flowchart LR\n"
                '  DIFF["変更差分"] --> BOILER["ボイラープレートのみ: '
                f'{sample}"]'
            )
        return (
            "flowchart LR\n"
            '  DIFF["変更差分"] --> EMPTY["変更ファイルなし"]'
        )

    grouped: dict[ArchLayer, list[TriagedFile]] = {
        "UI": [],
        "API": [],
        "DOMAIN": [],
        "DB": [],
        "TEST": [],
        "OTHER": [],
    }
    for item in critical:
        grouped[item.layer].append(item)

    layer_titles: dict[ArchLayer, str] = {
        "UI": "UI / Pages",
        "API": "API / Routes",
        "DOMAIN": "Domain / Services",
        "DB": "DB / Storage",
        "OTHER": "Config / Core",
        "TEST": "Tests",
    }

    main_order: tuple[ArchLayer, ...] = ("UI", "API", "DOMAIN", "DB", "OTHER")
    present_main = [layer for layer in main_order if grouped[layer]]

    lines: list[str] = ["flowchart LR"]
    for layer in present_main:
        summary = _sanitize_mermaid_label(_format_layer_files(grouped[layer]))
        lines.append(f'  {layer}["{layer_titles[layer]}: {summary}"]')

    if len(present_main) == 1:
        only = present_main[0]
        lines.insert(1, '  INPUT["外部入力 / 呼び出し元"]')
        lines.append(f"  INPUT --> {only}")
    else:
        for idx in range(len(present_main) - 1):
            lines.append(f"  {present_main[idx]} --> {present_main[idx + 1]}")

    if grouped["TEST"]:
        test_summary = _sanitize_mermaid_label(_format_layer_files(grouped["TEST"]))
        lines.append(f'  TEST["Tests: {test_summary}"]')
        if present_main:
            target = (
                "DOMAIN"
                if "DOMAIN" in present_main
                else ("API" if "API" in present_main else present_main[0])
            )
            lines.append(f"  TEST -. 検証 .-> {target}")
        else:
            lines.append('  SPEC["実仕様・契約"]')
            lines.append("  TEST -. 検証 .-> SPEC")

    return "\n".join(lines)


def triage_diff(diff_text: str) -> TriageResult:
    """Parse, classify, sort (`critical` first), and generate dataflow Mermaid for a diff."""
    parsed_files = parse_unified_diff(diff_text)
    critical_bucket: list[TriagedFile] = []
    boilerplate_bucket: list[TriagedFile] = []

    for parsed in parsed_files:
        importance, reason = classify_diff_file(parsed)
        layer = infer_arch_layer(parsed.path)
        triaged = TriagedFile(
            parsed=parsed,
            importance=importance,
            triage_reason=reason,
            layer=layer,
        )
        if importance == "critical":
            critical_bucket.append(triaged)
        else:
            boilerplate_bucket.append(triaged)

    ordered = tuple(critical_bucket + boilerplate_bucket)
    mermaid = build_dataflow_mermaid(ordered)
    return TriageResult(files=ordered, dataflow_mermaid=mermaid)
