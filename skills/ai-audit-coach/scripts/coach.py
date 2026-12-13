#!/usr/bin/env python3
"""AI Audit Coach CLI orchestrator (Python 3 standard library only).

Subcommands:
  - start:          Sync global copy, auto-detect Node ^24.22 || >=26.12, setup, and launch Workbench.
  - sync-global:    Sync skill source files into ~/.agents/skills/ai-audit-coach and agent symlinks.
  - validate-atlas: Validate atlas/patterns.json, atlas/challenges.json, and samples/sessions.json contracts.
  - brief:          Select 1-2 stack-gated JIT Pattern Cards + Worked Example before coding.
  - bundle:         Build (and optionally push) a mode-gated SessionBundle from git/patch diff.
  - sabotage:       Generate an unseen Dojo Sabotage SessionBundle from atlas/challenges.json (exits 2 if guidedClears < 2).
  - export-rules:   Emit REVIEW.md + oxlint/eslint/ruff snippets from mastery stats.
"""

from __future__ import annotations

import argparse
from dataclasses import dataclass
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
from typing import Any, Mapping, Sequence
import urllib.error
import urllib.parse
import urllib.request

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from diff_triage import (  # noqa: E402
    TriageResult,
    TriagedFile,
    parse_unified_diff,
    triage_diff,
)
from launcher import (  # noqa: E402
    DEFAULT_HOST as LAUNCHER_DEFAULT_HOST,
    DEFAULT_PORT as LAUNCHER_DEFAULT_PORT,
    LauncherSecurityError,
    execute_launch,
    format_global_sync_text,
    sync_global_skill,
)
from mode_gate import (  # noqa: E402
    DOJO_GATE_EXIT_CODE,
    AuditMode,
    MasteryRecord,
    ModeGateError,
    assert_dojo_eligible,
    parse_mastery_payload,
    select_bundle_mode,
    select_mode,
    utc_now,
)
from rule_exporter import build_rule_export  # noqa: E402
from smell_detector import SmellFinding, scan_diff_files  # noqa: E402

SKILL_ROOT = _SCRIPTS_DIR.parent
DEFAULT_ATLAS_PATH = SKILL_ROOT / "atlas" / "patterns.json"
DEFAULT_CHALLENGES_PATH = SKILL_ROOT / "atlas" / "challenges.json"
DEFAULT_SAMPLES_PATH = SKILL_ROOT / "samples" / "sessions.json"
DEFAULT_WORKBENCH_DIR = SKILL_ROOT / "workbench"

ALLOWED_LOCAL_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})
HTTP_TIMEOUT_SECONDS: float = 10.0
GIT_TIMEOUT_SECONDS: int = 30

LEVEL_TO_LENS: Mapping[int, str] = {
    1: "slop",
    2: "architecture",
    3: "security",
    4: "testing",
}
EXPECTED_LEVEL_COUNTS: Mapping[int, int] = {
    1: 20,
    2: 28,
    3: 32,
    4: 20,
}
PATTERN_ID_RE = re.compile(r"^L([1-4])-(0[1-9]|[1-9][0-9])$")

EXPECTED_PATTERN_LEVEL_LENS: Mapping[str, tuple[int, str]] = {
    f"L{lvl}-{num:02d}": (lvl, LEVEL_TO_LENS[lvl])
    for lvl, count in EXPECTED_LEVEL_COUNTS.items()
    for num in range(1, count + 1)
}

VALID_CLUSTERS_BY_LEVEL: Mapping[int, frozenset[str]] = {
    1: frozenset({"1A", "1B", "1C"}),
    2: frozenset({"2A", "2B", "2C", "2D"}),
    3: frozenset({"3A", "3B", "3C", "3D", "3E"}),
    4: frozenset({"4A", "4B", "4C"}),
}
VALID_TIERS: frozenset[str] = frozenset({"core", "specialized"})
VALID_TRACKS: frozenset[str] = frozenset(
    {"core", "frontend", "backend-db", "runtime", "supply-chain"}
)
VALID_APPLICABLE_LAYERS: frozenset[str] = frozenset(
    {"api", "ui", "domain", "db", "test", "deps", "ci"}
)
VALID_DETECTION_STRATEGIES: frozenset[str] = frozenset(
    {"auto", "heuristic", "semantic"}
)
VALID_CONTRAST_LANGUAGES: frozenset[str] = frozenset(
    {"typescript", "tsx", "python", "go", "rust", "sql", "json", "yaml", "bash", "hcl"}
)

VALID_MERMAID_PREFIXES: tuple[str, ...] = (
    "flowchart ",
    "graph ",
    "sequenceDiagram",
    "stateDiagram",
    "classDiagram",
    "erDiagram",
)

VALID_CHECK_TOOLS: frozenset[str] = frozenset({"typecheck", "linter", "test", "smell-scan"})
VALID_CHECK_STATUSES: frozenset[str] = frozenset({"passed", "failed", "warning"})
VALID_ANNOTATION_PHASES: frozenset[str] = frozenset({"open", "signal", "diagnosis", "fix"})
SAFE_GIT_RANGE_RE = re.compile(r"^[A-Za-z0-9_./~^@:-]+$")
_HTML_TAG_IN_MERMAID_RE = re.compile(r"<\s*/?\s*(?:br|div|span|p|b|i|code)\b", re.IGNORECASE)

SPOILER_TOKENS: tuple[str, ...] = (
    "握りつぶし",
    "言い換えコメント",
    "手動パーサー",
    "横流しラッパー",
    ".filter(boolean)",
    "o(n^2)",
    "ロジック漏出",
    "二重管理",
    "循環",
    "浸食",
    "idor",
    "認可漏れ",
    "ssrf",
    "パストラバーサル",
    "インジェクション",
    "toctou",
    "競合状態",
    "スタックトレース",
    "トートロジー",
    "形骸化",
    "強制型キャスト",
    "乖離",
    "slopsquatting",
    "reward hacking",
    "フェイルオープン",
    "プロンプトインジェクション",
)

# Core baseline keyword augments merged with data-driven `card["keywords"]`
CORE_KEYWORD_AUGMENTS: Mapping[str, tuple[str, ...]] = {
    "L1-01": ("catch", "try", "error", "fallback", "エラー", "例外", "フォールバック"),
    "L1-02": ("comment", "doc", "refactor", "cleanup", "コメント", "整理"),
    "L1-03": ("parse", "url", "date", "clone", "query", "util", "日付", "パース", "ユーティリティ"),
    "L1-04": ("wrapper", "helper", "abstract", "ラッパー", "抽象化", "ヘルパー"),
    "L1-05": ("nested", "ternary", "depth", "guard", "ネスト", "三項演算子", "分岐"),
    "L1-06": ("any", "ts-ignore", "type: ignore", "narrowing", "型検査", "型キャスト"),
    "L1-07": ("classlist", "typeof", "mock", "モック", "過剰防御"),
    "L1-08": ("eval", "new function", "tostring", "文字列化", "動的コード"),
    "L1-15": ("filter", "boolean", "falsy", "nullish", "配列"),
    "L1-16": ("foreach", "async", "promise", "await", "非同期", "並列"),
    "L1-17": ("reduce", "spread", "quadratic", "集計", "ループ"),
    "L2-01": ("api", "route", "handler", "endpoint", "controller", "sql", "ハンドラ", "エンドポイント"),
    "L2-02": ("state", "react", "useeffect", "timer", "form", "component", "状態", "タイマー", "画面", "フォーム"),
    "L2-03": ("module", "import", "circular", "dependency", "モジュール", "依存", "分割"),
    "L2-04": ("webhook", "external", "adapter", "domain", "外部api", "ドメイン", "連携"),
    "L2-05": ("error", "exception", "cause", "middleware", "boundary", "例外", "エラー処理", "境界"),
    "L3-01": ("auth", "idor", "owner", "tenant", "session", "profile", "user", "権限", "認可", "所有者", "セッション"),
    "L3-02": ("fetch", "webhook", "url", "proxy", "ssrf", "callback", "外部url", "プロキシ", "取得"),
    "L3-03": ("file", "path", "upload", "download", "diff", "patch", "read", "fs", "ファイル", "パス", "パッチ", "読込", "保存"),
    "L3-04": ("sql", "query", "order by", "select", "検索", "クエリ"),
    "L3-05": ("race", "concurrent", "parallel", "lock", "counter", "hint", "payment", "credit", "並列", "競合", "二重", "カウント"),
    "L3-06": ("log", "error", "response", "stack", "token", "secret", "ログ", "エラーレスポンス", "機密"),
    "L3-14": ("command", "exec", "shell", "subprocess", "cli", "git", "コマンド", "実行"),
    "L3-15": ("html", "xss", "render", "markdown", "innerhtml", "描画"),
    "L4-01": ("edge", "zero", "empty", "falsy", "nullish", "offset", "limit", "境界", "空"),
    "L4-02": ("test", "mock", "unit", "vitest", "unittest", "テスト", "モック", "単体テスト"),
    "L4-03": ("test", "assert", "skip", "regression", "bugfix", "テスト", "アサーション", "回帰"),
    "L4-04": ("happy path", "coverage", "error case", "400", "403", "異常系", "境界テスト", "カバレッジ"),
    "L4-07": ("fixture", "as unknown as", "schema", "contract", "フィクスチャ", "スキーマ", "契約"),
}

STAGE_PRIORITY_BOOST: Mapping[str, int] = {
    "unseen": 5,
    "learned": 4,
    "guided_1": 3,
    "guided_2": 2,
    "mastered": 0,
}

_BOILERPLATE_LOCK_DIFF = "\n".join(
    [
        "--- a/workbench/package-lock.json",
        "+++ b/workbench/package-lock.json",
        "@@ -10,4 +10,4 @@",
        '   "packages": {',
        '     "": {',
        '-      "version": "1.0.0"',
        '+      "version": "1.0.1"',
        "     }",
    ]
)


class SecurityValidationError(ValueError):
    """Raised when a URL, path, or git argument violates security boundaries."""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block HTTP redirects to prevent localhost -> external SSRF pivots."""

    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        raise SecurityValidationError(
            f"SSRF保護のためローカルワークベンチへのリダイレクトを拒否しました (HTTP {code}): {newurl}"
        )


def validate_local_workbench_url(url: str) -> str:
    """Strictly allow ONLY http://localhost, http://127.0.0.1, or http://[::1] URLs."""
    raw = url.strip()
    if not raw or any(ch in raw for ch in ("\r", "\n", "\x00", " ")):
        raise SecurityValidationError(f"不正なワークベンチ URL です: {url!r}")

    parsed = urllib.parse.urlparse(raw)
    if parsed.scheme != "http":
        raise SecurityValidationError(
            f"セキュリティ制約（SSRF対策）により http スキームのみ許可されます: {url!r}"
        )
    if parsed.username is not None or parsed.password is not None:
        raise SecurityValidationError(
            f"セキュリティ制約により認証情報付き URL は許可されません: {url!r}"
        )
    hostname = (parsed.hostname or "").lower()
    if hostname not in ALLOWED_LOCAL_HOSTS:
        raise SecurityValidationError(
            "セキュリティ制約（SSRF対策）により --workbench-url / --push は "
            f"localhost / 127.0.0.1 / ::1 のみ許可されます（指定ホスト: {hostname or '<empty>'}）"
        )
    try:
        port = parsed.port
    except ValueError as exc:
        raise SecurityValidationError(f"ポート番号が不正です: {url!r}") from exc
    if port is not None and not (1 <= port <= 65535):
        raise SecurityValidationError(f"ポート番号が範囲外です: {port}")

    return raw.rstrip("/")


def validate_repo_path(repo: str) -> Path:
    """Validate and resolve a local repository directory path."""
    if not repo or "\x00" in repo:
        raise SecurityValidationError(f"不正なリポジトリパスです: {repo!r}")
    resolved = Path(repo).expanduser().resolve()
    if not resolved.exists() or not resolved.is_dir():
        raise SecurityValidationError(
            f"リポジトリディレクトリが存在しません: {resolved}"
        )
    return resolved


def validate_git_range(git_range: str) -> str:
    """Validate a git diff revision range and reject option injection."""
    cleaned = git_range.strip()
    if not cleaned:
        raise SecurityValidationError("--range には空でないコミット範囲を指定してください")
    if cleaned.startswith("-"):
        raise SecurityValidationError(
            f"セキュリティ制約により '-' で始まる git 範囲指定は拒否されました: {cleaned!r}"
        )
    if not SAFE_GIT_RANGE_RE.match(cleaned):
        raise SecurityValidationError(
            f"git コミット範囲に許可されない文字が含まれています: {cleaned!r}"
        )
    return cleaned


def run_git_diff(
    repo_dir: Path,
    *,
    local: bool,
    git_range: str | None,
) -> str:
    """Run git diff safely using shell=False and validated arguments."""
    if local and git_range is not None:
        raise ValueError("--local と --range は同時に指定できません")

    def _exec_git(args: list[str]) -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            ["git", "-C", str(repo_dir), *args],
            shell=False,
            capture_output=True,
            text=True,
            timeout=GIT_TIMEOUT_SECONDS,
            check=False,
        )

    if local:
        has_head = _exec_git(["rev-parse", "--verify", "HEAD"])
        if has_head.returncode == 0:
            proc = _exec_git(["diff", "--unified=3", "HEAD", "--"])
            if proc.returncode != 0:
                raise RuntimeError(
                    f"git diff HEAD の実行に失敗しました: {proc.stderr.strip()}"
                )
            return proc.stdout
        staged = _exec_git(["diff", "--cached", "--unified=3", "--"])
        unstaged = _exec_git(["diff", "--unified=3", "--"])
        if staged.returncode != 0 or unstaged.returncode != 0:
            raise RuntimeError(
                f"git diff の実行に失敗しました: {(staged.stderr + unstaged.stderr).strip()}"
            )
        return "\n".join(part for part in (staged.stdout, unstaged.stdout) if part.strip())

    if git_range is None:
        raise ValueError("--local または --range のいずれかが必要です")

    safe_range = validate_git_range(git_range)
    proc = _exec_git(["diff", "--unified=3", safe_range, "--"])
    if proc.returncode != 0:
        raise RuntimeError(
            f"git diff {safe_range} の実行に失敗しました: {proc.stderr.strip()}"
        )
    return proc.stdout


def load_json_file(path: Path) -> Any:
    """Load and parse a UTF-8 JSON file with clear error context."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise RuntimeError(f"JSON ファイルの読み込みに失敗しました ({path}): {exc}") from exc
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise ValueError(f"JSON 構文エラー ({path}): {exc}") from exc


def load_atlas(atlas_path: Path = DEFAULT_ATLAS_PATH) -> list[dict[str, Any]]:
    """Load Pattern Atlas cards from JSON."""
    data = load_json_file(atlas_path)
    if not isinstance(data, list):
        raise ValueError(f"Pattern Atlas は JSON 配列である必要があります: {atlas_path}")
    return data


def load_challenges(
    challenges_path: Path = DEFAULT_CHALLENGES_PATH,
) -> dict[str, dict[str, Any]]:
    """Load unseen Sabotage challenges from atlas/challenges.json keyed by patternId."""
    data = load_json_file(challenges_path)
    if not isinstance(data, list):
        raise ValueError(f"Sabotage Challenges は JSON 配列である必要があります: {challenges_path}")
    by_id: dict[str, dict[str, Any]] = {}
    for idx, entry in enumerate(data):
        if not isinstance(entry, Mapping):
            raise ValueError(f"challenges[{idx}] がオブジェクトではありません: {challenges_path}")
        pid = entry.get("patternId")
        if not isinstance(pid, str) or not pid.strip():
            raise ValueError(f"challenges[{idx}] に patternId がありません: {challenges_path}")
        by_id[pid.strip()] = dict(entry)
    return by_id


def _build_local_opener() -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirectHandler())


def fetch_mastery_from_workbench(workbench_url: str) -> dict[str, MasteryRecord]:
    """Fetch MasteryRecord map from local Workbench GET /api/mastery."""
    base = validate_local_workbench_url(workbench_url)
    endpoint = f"{base}/api/mastery"
    req = urllib.request.Request(
        endpoint,
        method="GET",
        headers={"Accept": "application/json"},
    )
    opener = _build_local_opener()
    try:
        with opener.open(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
            body = resp.read().decode("utf-8")
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace").strip()
        raise RuntimeError(
            f"Workbench mastery 取得に失敗しました (HTTP {exc.code}): {detail}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Workbench ({endpoint}) へ接続できませんでした: {exc.reason}"
        ) from exc

    payload = json.loads(body)
    return parse_mastery_payload(payload)


def push_session_to_workbench(workbench_url: str, bundle: Mapping[str, Any]) -> dict[str, Any]:
    """Push a SessionBundle to local Workbench POST /api/sessions."""
    base = validate_local_workbench_url(workbench_url)
    endpoint = f"{base}/api/sessions"
    data = json.dumps(bundle, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        endpoint,
        data=data,
        method="POST",
        headers={
            "Content-Type": "application/json",
            "Accept": "application/json",
        },
    )
    opener = _build_local_opener()
    try:
        with opener.open(req, timeout=HTTP_TIMEOUT_SECONDS) as resp:
            raw = resp.read().decode("utf-8")
            return json.loads(raw) if raw.strip() else {"status": resp.status}
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", errors="replace").strip()
        if exc.code == 422:
            raise ModeGateError(
                ",".join(bundle.get("primaryPatternIds", [])),
                learn_completed=0,
                guided_clears=0,
                message=f"Workbench が鉄則ゲートにより Dojo セッションを拒否しました (HTTP 422): {detail}",
            ) from exc
        raise RuntimeError(
            f"Workbench へのセッション送信に失敗しました (HTTP {exc.code}): {detail}"
        ) from exc
    except urllib.error.URLError as exc:
        raise RuntimeError(
            f"Workbench ({endpoint}) へ接続できませんでした: {exc.reason}"
        ) from exc


def load_mastery_map(
    *,
    mastery_json: str | None = None,
    workbench_url: str | None = None,
) -> dict[str, MasteryRecord]:
    """Load mastery records from local JSON file or local Workbench API."""
    if mastery_json and workbench_url:
        raise ValueError("--mastery-json と --workbench-url は同時に指定できません")
    if mastery_json:
        payload = load_json_file(Path(mastery_json).expanduser().resolve())
        return parse_mastery_payload(payload)
    if workbench_url:
        return fetch_mastery_from_workbench(workbench_url)
    return {}


# ---------------------------------------------------------------------------
# Subcommand 1: validate-atlas
# ---------------------------------------------------------------------------


def _is_non_empty_str(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _is_valid_mermaid(value: object) -> bool:
    if not _is_non_empty_str(value):
        return False
    assert isinstance(value, str)
    if _HTML_TAG_IN_MERMAID_RE.search(value):
        return False
    first_line = value.strip().splitlines()[0].strip()
    return any(first_line.startswith(prefix) for prefix in VALID_MERMAID_PREFIXES)


def _parse_diff_new_lines(file_path: str, diff_text: str) -> set[int]:
    wrapped = (
        diff_text
        if ("--- " in diff_text and "+++ " in diff_text)
        else f"--- a/{file_path}\n+++ b/{file_path}\n{diff_text}"
    )
    parsed_list = parse_unified_diff(wrapped)
    return parsed_list[0].new_line_numbers if parsed_list else set()


def _validate_challenges_data(
    challenges_raw: object,
    *,
    challenges_path: Path,
    cards_by_id: Mapping[str, Mapping[str, Any]],
    seen_ids: set[str],
) -> list[str]:
    errors: list[str] = []
    if not isinstance(challenges_raw, list):
        return [f"atlas/challenges.json は配列である必要があります: {challenges_path}"]

    seen_challenge_ids: set[str] = set()
    for idx, ch in enumerate(challenges_raw):
        c_ctx = f"challenges[{idx}]"
        if not isinstance(ch, Mapping):
            errors.append(f"{c_ctx}: オブジェクトではありません")
            continue

        pid = ch.get("patternId")
        if not _is_non_empty_str(pid):
            errors.append(f"{c_ctx}: patternId が欠落しています")
            continue
        assert isinstance(pid, str)
        c_ctx = f"challenges[{pid}]"

        if pid in seen_challenge_ids:
            errors.append(f"{c_ctx}: patternId が重複しています")
        seen_challenge_ids.add(pid)

        if pid not in seen_ids:
            errors.append(f"{c_ctx}: atlas/patterns.json に未定義の patternId です: {pid!r}")

        for req_str_field in (
            "featureTitle",
            "summary",
            "file",
            "triageReason",
            "explanation",
            "fixSuggestion",
            "afterCode",
            "hintL1",
            "hintL2",
        ):
            if not _is_non_empty_str(ch.get(req_str_field)):
                errors.append(f"{c_ctx}: {req_str_field} が空です")

        if not _is_valid_mermaid(ch.get("dataflowMermaid")):
            errors.append(f"{c_ctx}: dataflowMermaid が有効な Mermaid ヘッダーで始まっていないか HTML タグを含んでいます")

        c_file = ch.get("file")
        c_diff = ch.get("diff")
        s_line = ch.get("startLine")
        e_line = ch.get("endLine")
        if not _is_non_empty_str(c_diff):
            errors.append(f"{c_ctx}: diff が空です")
        else:
            assert isinstance(c_diff, str)
            if "@@ " not in c_diff:
                errors.append(f"{c_ctx}: diff に unified diff の @@ ヘッダーがありません")
            else:
                new_lines = _parse_diff_new_lines(str(c_file or "file"), c_diff)
                if not new_lines:
                    errors.append(f"{c_ctx}: diff から新側行番号を解析できませんでした")
                elif (
                    not isinstance(s_line, int)
                    or not isinstance(e_line, int)
                    or s_line <= 0
                    or s_line > e_line
                ):
                    errors.append(f"{c_ctx}: startLine/endLine が不正です ({s_line}..{e_line})")
                elif s_line not in new_lines or e_line not in new_lines:
                    errors.append(
                        f"{c_ctx}: startLine..endLine ({s_line}..{e_line}) が diff 新行範囲 {sorted(new_lines)} に存在しません"
                    )

        card = cards_by_id.get(pid)
        if card is not None and isinstance(card.get("workedExample"), Mapping):
            worked = card["workedExample"]
            if isinstance(c_file, str) and c_file.strip() == str(worked.get("file", "")).strip():
                errors.append(
                    f"{c_ctx}: challenge.file ({c_file!r}) が workedExample.file と同一です（Dojo ネタバレ防止違反）"
                )
            if isinstance(c_diff, str) and c_diff.strip() == str(worked.get("diff", "")).strip():
                errors.append(
                    f"{c_ctx}: challenge.diff が workedExample.diff と同一です（Dojo ネタバレ防止違反）"
                )

        # Pre-lock fields MUST NOT leak patternId or spoiler tokens
        pre_lock_text = "\n".join(
            str(ch.get(k, ""))
            for k in ("featureTitle", "summary", "file", "triageReason", "dataflowMermaid")
        ).lower()
        if pid.lower() in pre_lock_text:
            errors.append(f"{c_ctx}: 事前表示フィールドに patternId ({pid}) が漏洩しています")
        for token in SPOILER_TOKENS:
            if token in pre_lock_text:
                errors.append(f"{c_ctx}: 事前表示フィールドにネタバレ語句 {token!r} が含まれています")

    missing_challenges = sorted(seen_ids - seen_challenge_ids)
    if missing_challenges:
        errors.append(
            f"atlas/challenges.json に不足しているパターン ID があります: {', '.join(missing_challenges)}"
        )

    return errors


def validate_atlas_and_samples(
    *,
    atlas_path: Path = DEFAULT_ATLAS_PATH,
    samples_path: Path = DEFAULT_SAMPLES_PATH,
    challenges_path: Path | None = None,
    require_full_catalog: bool = True,
) -> list[str]:
    """Return a list of validation error messages (empty list means valid)."""
    errors: list[str] = []

    if not atlas_path.exists():
        return [f"atlas ファイルが存在しません: {atlas_path}"]

    try:
        atlas = load_json_file(atlas_path)
    except (RuntimeError, ValueError) as exc:
        return [str(exc)]

    if not isinstance(atlas, list):
        return [f"atlas/patterns.json は配列である必要があります: {atlas_path}"]

    seen_ids: set[str] = set()
    seen_titles: dict[str, str] = {}
    cards_by_id: dict[str, Mapping[str, Any]] = {}

    for idx, card in enumerate(atlas):
        ctx = f"atlas[{idx}]"
        if not isinstance(card, Mapping):
            errors.append(f"{ctx}: オブジェクトではありません")
            continue

        pid = card.get("id")
        if not _is_non_empty_str(pid):
            errors.append(f"{ctx}: id が欠落しています")
            continue
        assert isinstance(pid, str)
        ctx = f"atlas[{pid}]"

        if pid in seen_ids:
            errors.append(f"{ctx}: id が重複しています")
        seen_ids.add(pid)
        cards_by_id[pid] = card

        m_pid = PATTERN_ID_RE.match(pid)
        if m_pid is None or (require_full_catalog and pid not in EXPECTED_PATTERN_LEVEL_LENS):
            errors.append(f"{ctx}: 想定外のパターン ID です")
            exp_level = None
        else:
            exp_level = int(m_pid.group(1))
            exp_lens = LEVEL_TO_LENS[exp_level]
            if card.get("level") != exp_level:
                errors.append(f"{ctx}: level は {exp_level} である必要があります（実際: {card.get('level')!r}）")
            if card.get("lens") != exp_lens:
                errors.append(f"{ctx}: lens は {exp_lens!r} である必要があります（実際: {card.get('lens')!r}）")

        for field in ("title", "summary"):
            if not _is_non_empty_str(card.get(field)):
                errors.append(f"{ctx}: {field} が空です")

        title_val = card.get("title")
        if isinstance(title_val, str) and title_val.strip():
            norm_title = title_val.strip()
            if norm_title in seen_titles:
                errors.append(
                    f"{ctx}: title が {seen_titles[norm_title]} と重複しています: {norm_title!r}"
                )
            else:
                seen_titles[norm_title] = pid

        # Validate 100-pattern taxonomy metadata
        has_extended_meta = require_full_catalog or any(
            k in card
            for k in (
                "cluster",
                "tier",
                "track",
                "applicableLayers",
                "keywords",
                "detectionStrategy",
                "evidence",
                "linterRules",
            )
        )
        if has_extended_meta:
            cluster = card.get("cluster")
            valid_clusters = (
                VALID_CLUSTERS_BY_LEVEL.get(exp_level, frozenset())
                if exp_level is not None
                else frozenset().union(*VALID_CLUSTERS_BY_LEVEL.values())
            )
            if not isinstance(cluster, str) or cluster not in valid_clusters:
                errors.append(
                    f"{ctx}: cluster は {sorted(valid_clusters)} のいずれかである必要があります（実際: {cluster!r}）"
                )

            tier = card.get("tier")
            track = card.get("track")
            if tier not in VALID_TIERS:
                errors.append(f"{ctx}: tier が不正です: {tier!r}")
            if track not in VALID_TRACKS:
                errors.append(f"{ctx}: track が不正です: {track!r}")
            if tier == "core" and track != "core":
                errors.append(f"{ctx}: tier='core' のとき track は 'core' である必要があります（実際: {track!r}）")
            if tier == "specialized" and track == "core":
                errors.append(f"{ctx}: tier='specialized' のとき track は専門トラックである必要があります（実際: {track!r}）")

            layers = card.get("applicableLayers")
            if (
                not isinstance(layers, list)
                or not layers
                or not all(isinstance(x, str) and x in VALID_APPLICABLE_LAYERS for x in layers)
                or len(set(layers)) != len(layers)
            ):
                errors.append(
                    f"{ctx}: applicableLayers は重複のない有効レイヤー配列である必要があります: {layers!r}"
                )

            kws = card.get("keywords")
            min_kw = 4 if require_full_catalog else 1
            if (
                not isinstance(kws, list)
                or len(kws) < min_kw
                or not all(_is_non_empty_str(k) for k in kws)
            ):
                errors.append(
                    f"{ctx}: keywords は {min_kw} 件以上の非空文字列配列である必要があります"
                )

            det = card.get("detectionStrategy")
            if det not in VALID_DETECTION_STRATEGIES:
                errors.append(f"{ctx}: detectionStrategy が不正です: {det!r}")

            evidence = card.get("evidence")
            if not isinstance(evidence, Mapping):
                errors.append(f"{ctx}: evidence オブジェクトが欠落しています")
            else:
                non_empty_buckets = 0
                for ev_key in ("standards", "empirical", "internalGuidelines"):
                    bucket = evidence.get(ev_key)
                    if not isinstance(bucket, list) or not all(_is_non_empty_str(x) for x in bucket):
                        errors.append(f"{ctx}: evidence.{ev_key} は文字列配列である必要があります")
                    elif bucket:
                        non_empty_buckets += 1
                if non_empty_buckets < 2:
                    errors.append(
                        f"{ctx}: Dual-Anchor Rule 違反 — evidence の3系統のうち少なくとも2系統に根拠が必要です"
                    )

            linter_rules = card.get("linterRules")
            if not isinstance(linter_rules, Mapping):
                errors.append(f"{ctx}: linterRules オブジェクトが欠落しています")
            else:
                unknown_lkeys = set(linter_rules.keys()) - {"oxlint", "eslint", "ruff"}
                if unknown_lkeys:
                    errors.append(f"{ctx}: linterRules に未知のキーがあります: {sorted(unknown_lkeys)}")
                if "oxlint" in linter_rules and not isinstance(linter_rules["oxlint"], Mapping):
                    errors.append(f"{ctx}: linterRules.oxlint はオブジェクトである必要があります")
                for arr_key in ("eslint", "ruff"):
                    if arr_key in linter_rules:
                        arr_val = linter_rules[arr_key]
                        if not isinstance(arr_val, list) or not all(_is_non_empty_str(x) for x in arr_val):
                            errors.append(f"{ctx}: linterRules.{arr_key} は非空文字列配列である必要があります")

        why = card.get("why")
        if not isinstance(why, Mapping):
            errors.append(f"{ctx}: why オブジェクトが欠落しています")
        else:
            if not _is_non_empty_str(why.get("explanation")):
                errors.append(f"{ctx}: why.explanation が空です")
            if not _is_valid_mermaid(why.get("mermaid")):
                errors.append(f"{ctx}: why.mermaid が有効な Mermaid ヘッダーで始まっていないか HTML タグを含んでいます")

        contrast = card.get("contrast")
        if not isinstance(contrast, Mapping):
            errors.append(f"{ctx}: contrast オブジェクトが欠落しています")
        else:
            for c_field in ("language", "badTitle", "badCode", "goodTitle", "goodCode"):
                if not _is_non_empty_str(contrast.get(c_field)):
                    errors.append(f"{ctx}: contrast.{c_field} が空です")
            lang_val = contrast.get("language")
            if isinstance(lang_val, str) and lang_val not in VALID_CONTRAST_LANGUAGES:
                errors.append(f"{ctx}: contrast.language が許可リスト外です: {lang_val!r}")

        signal = card.get("signal")
        if not isinstance(signal, Mapping):
            errors.append(f"{ctx}: signal オブジェクトが欠落しています")
        else:
            if not _is_non_empty_str(signal.get("question")):
                errors.append(f"{ctx}: signal.question が空です")
            tokens = signal.get("diffTokens")
            if not isinstance(tokens, list) or not tokens or not all(_is_non_empty_str(t) for t in tokens):
                errors.append(f"{ctx}: signal.diffTokens は 1 件以上の非空文字列配列である必要があります")

        sources = card.get("primarySources")
        min_sources = 2 if require_full_catalog else 1
        if not isinstance(sources, list) or len(sources) < min_sources:
            errors.append(f"{ctx}: primarySources は {min_sources} 件以上必要です")
        else:
            for s_idx, src in enumerate(sources):
                if not isinstance(src, Mapping):
                    errors.append(f"{ctx}: primarySources[{s_idx}] がオブジェクトではありません")
                    continue
                if not _is_non_empty_str(src.get("label")):
                    errors.append(f"{ctx}: primarySources[{s_idx}].label が空です")
                url = src.get("url")
                if not isinstance(url, str) or not url.startswith("https://"):
                    errors.append(
                        f"{ctx}: primarySources[{s_idx}].url は https:// で始まる必要があります: {url!r}"
                    )

        worked = card.get("workedExample")
        if not isinstance(worked, Mapping):
            errors.append(f"{ctx}: workedExample オブジェクトが欠落しています")
        else:
            for w_field in ("file", "diff", "fixPrompt"):
                if not _is_non_empty_str(worked.get(w_field)):
                    errors.append(f"{ctx}: workedExample.{w_field} が空です")
            diff_val = worked.get("diff")
            worked_new_lines: set[int] = set()
            if isinstance(diff_val, str):
                if "@@ " not in diff_val:
                    errors.append(f"{ctx}: workedExample.diff に unified diff の @@ ヘッダーがありません")
                else:
                    worked_new_lines = _parse_diff_new_lines(
                        str(worked.get("file", "file")), diff_val
                    )
                    if not worked_new_lines:
                        errors.append(f"{ctx}: workedExample.diff から新側行番号を解析できませんでした")
            trace = worked.get("thoughtTrace")
            if not isinstance(trace, list) or len(trace) < 2:
                errors.append(f"{ctx}: workedExample.thoughtTrace は 2 件以上必要です")
            else:
                for t_idx, step in enumerate(trace):
                    if not isinstance(step, Mapping):
                        errors.append(f"{ctx}: thoughtTrace[{t_idx}] がオブジェクトではありません")
                        continue
                    if not isinstance(step.get("step"), int) or step["step"] <= 0:
                        errors.append(f"{ctx}: thoughtTrace[{t_idx}].step は正の整数である必要があります")
                    focus_line = step.get("focusLine")
                    if not isinstance(focus_line, int) or focus_line <= 0:
                        errors.append(f"{ctx}: thoughtTrace[{t_idx}].focusLine は正の整数である必要があります")
                    elif worked_new_lines and focus_line not in worked_new_lines:
                        errors.append(
                            f"{ctx}: thoughtTrace[{t_idx}].focusLine={focus_line} が workedExample.diff の新行範囲 {sorted(worked_new_lines)} に存在しません"
                        )
                    if not _is_non_empty_str(step.get("title")) or not _is_non_empty_str(step.get("note")):
                        errors.append(f"{ctx}: thoughtTrace[{t_idx}] の title/note が空です")

    if require_full_catalog:
        missing_ids = sorted(set(EXPECTED_PATTERN_LEVEL_LENS) - seen_ids)
        if missing_ids:
            errors.append(
                f"atlas/patterns.json に不足しているパターン ID があります: {', '.join(missing_ids)}"
            )
        if len(atlas) != len(EXPECTED_PATTERN_LEVEL_LENS):
            errors.append(
                f"atlas/patterns.json の件数は {len(EXPECTED_PATTERN_LEVEL_LENS)} 件である必要があります（実際: {len(atlas)} 件）"
            )

    # Validate atlas/challenges.json when present or when validating the canonical atlas
    resolved_challenges_path: Path | None
    if challenges_path is not None:
        resolved_challenges_path = challenges_path
    else:
        sibling_challenges = atlas_path.parent / "challenges.json"
        if sibling_challenges.exists() or atlas_path.resolve() == DEFAULT_ATLAS_PATH.resolve():
            resolved_challenges_path = sibling_challenges
        else:
            resolved_challenges_path = None

    if resolved_challenges_path is not None:
        if not resolved_challenges_path.exists():
            errors.append(f"challenges ファイルが存在しません: {resolved_challenges_path}")
        else:
            try:
                challenges_raw = load_json_file(resolved_challenges_path)
            except (RuntimeError, ValueError) as exc:
                errors.append(str(exc))
            else:
                errors.extend(
                    _validate_challenges_data(
                        challenges_raw,
                        challenges_path=resolved_challenges_path,
                        cards_by_id=cards_by_id,
                        seen_ids=seen_ids,
                    )
                )

    # Validate samples/sessions.json
    if not samples_path.exists():
        errors.append(f"samples ファイルが存在しません: {samples_path}")
        return errors

    try:
        samples = load_json_file(samples_path)
    except (RuntimeError, ValueError) as exc:
        errors.append(str(exc))
        return errors

    if not isinstance(samples, list) or not samples:
        errors.append(f"samples/sessions.json は 1 件以上の配列である必要があります: {samples_path}")
        return errors

    seen_session_ids: set[str] = set()
    for s_idx, sess in enumerate(samples):
        s_ctx = f"samples[{s_idx}]"
        if not isinstance(sess, Mapping):
            errors.append(f"{s_ctx}: オブジェクトではありません")
            continue

        sid = sess.get("id")
        if not _is_non_empty_str(sid):
            errors.append(f"{s_ctx}: id が空です")
        else:
            assert isinstance(sid, str)
            s_ctx = f"samples[{sid}]"
            if sid in seen_session_ids:
                errors.append(f"{s_ctx}: セッション id が重複しています")
            seen_session_ids.add(sid)

        for field in ("featureTitle", "summary"):
            if not _is_non_empty_str(sess.get(field)):
                errors.append(f"{s_ctx}: {field} が空です")

        mode = sess.get("mode")
        if mode not in {"learn", "guided", "dojo"}:
            errors.append(f"{s_ctx}: mode が不正です: {mode!r}")

        if not _is_valid_mermaid(sess.get("dataflowMermaid")):
            errors.append(f"{s_ctx}: dataflowMermaid が有効な Mermaid ヘッダーで始まっていません")

        checks = sess.get("deterministicChecks")
        if not isinstance(checks, list):
            errors.append(f"{s_ctx}: deterministicChecks が配列ではありません")
        else:
            for c_idx, chk in enumerate(checks):
                if not isinstance(chk, Mapping):
                    errors.append(f"{s_ctx}: deterministicChecks[{c_idx}] がオブジェクトではありません")
                    continue
                if chk.get("tool") not in VALID_CHECK_TOOLS:
                    errors.append(f"{s_ctx}: deterministicChecks[{c_idx}].tool が不正です: {chk.get('tool')!r}")
                if chk.get("status") not in VALID_CHECK_STATUSES:
                    errors.append(f"{s_ctx}: deterministicChecks[{c_idx}].status が不正です: {chk.get('status')!r}")
                if not _is_non_empty_str(chk.get("summary")):
                    errors.append(f"{s_ctx}: deterministicChecks[{c_idx}].summary が空です")

        files = sess.get("files")
        file_new_lines: dict[str, set[int]] = {}
        if not isinstance(files, list) or not files:
            errors.append(f"{s_ctx}: files は 1 件以上必要です")
        else:
            for f_idx, fobj in enumerate(files):
                if not isinstance(fobj, Mapping):
                    errors.append(f"{s_ctx}: files[{f_idx}] がオブジェクトではありません")
                    continue
                fpath = fobj.get("path")
                if not _is_non_empty_str(fpath):
                    errors.append(f"{s_ctx}: files[{f_idx}].path が空です")
                    continue
                assert isinstance(fpath, str)
                if fobj.get("importance") not in {"critical", "boilerplate"}:
                    errors.append(f"{s_ctx}: files[{fpath}].importance が不正です: {fobj.get('importance')!r}")
                if not _is_non_empty_str(fobj.get("triageReason")):
                    errors.append(f"{s_ctx}: files[{fpath}].triageReason が空です")
                fdiff = fobj.get("diff")
                if not _is_non_empty_str(fdiff):
                    errors.append(f"{s_ctx}: files[{fpath}].diff が空です")
                else:
                    assert isinstance(fdiff, str)
                    new_lines = _parse_diff_new_lines(fpath, fdiff)
                    file_new_lines[fpath] = new_lines
                    hr = fobj.get("highlightRange")
                    if hr is not None:
                        if (
                            not isinstance(hr, Mapping)
                            or not isinstance(hr.get("startLine"), int)
                            or not isinstance(hr.get("endLine"), int)
                            or hr["startLine"] > hr["endLine"]
                        ):
                            errors.append(f"{s_ctx}: files[{fpath}].highlightRange が不正です")

        primary_ids = sess.get("primaryPatternIds")
        if not isinstance(primary_ids, list) or not primary_ids:
            errors.append(f"{s_ctx}: primaryPatternIds は 1 件以上必要です")
        else:
            for pid in primary_ids:
                if not isinstance(pid, str) or pid not in seen_ids:
                    errors.append(f"{s_ctx}: primaryPatternIds に未定義 ID があります: {pid!r}")

        cand_ids = sess.get("candidatePatternIds")
        if not isinstance(cand_ids, list):
            errors.append(f"{s_ctx}: candidatePatternIds が配列ではありません")
        else:
            for pid in cand_ids:
                if not isinstance(pid, str) or pid not in seen_ids:
                    errors.append(f"{s_ctx}: candidatePatternIds に未定義 ID があります: {pid!r}")

        hints = sess.get("guidedHints")
        if not isinstance(hints, list) or len(hints) != 3:
            errors.append(f"{s_ctx}: guidedHints は level 1, 2, 3 のちょうど 3 件である必要があります")
        else:
            levels = {h.get("level") for h in hints if isinstance(h, Mapping)}
            if levels != {1, 2, 3}:
                errors.append(
                    f"{s_ctx}: guidedHints の level は {{1, 2, 3}} である必要があります（実際: {sorted(x for x in levels if isinstance(x, int))}）"
                )
            for h_idx, h in enumerate(hints):
                if not isinstance(h, Mapping) or not _is_non_empty_str(h.get("title")) or not _is_non_empty_str(h.get("body")):
                    errors.append(f"{s_ctx}: guidedHints[{h_idx}] の title/body が空です")

        fix_preview = sess.get("fixPreview")
        if not isinstance(fix_preview, Mapping):
            errors.append(f"{s_ctx}: fixPreview が欠落しています")
        else:
            if not _is_non_empty_str(fix_preview.get("promptTemplate")) or not _is_non_empty_str(fix_preview.get("afterCode")):
                errors.append(f"{s_ctx}: fixPreview.promptTemplate / afterCode が空です")

        annotations = sess.get("learnAnnotations")
        if not isinstance(annotations, list):
            errors.append(f"{s_ctx}: learnAnnotations が配列ではありません")
        else:
            for a_idx, ann in enumerate(annotations):
                if not isinstance(ann, Mapping):
                    errors.append(f"{s_ctx}: learnAnnotations[{a_idx}] がオブジェクトではありません")
                    continue
                a_file = ann.get("file")
                a_line = ann.get("line")
                if not isinstance(a_file, str) or a_file not in file_new_lines:
                    errors.append(f"{s_ctx}: learnAnnotations[{a_idx}].file が files に存在しません: {a_file!r}")
                elif isinstance(a_line, int) and file_new_lines[a_file] and a_line not in file_new_lines[a_file]:
                    errors.append(
                        f"{s_ctx}: learnAnnotations[{a_idx}].line={a_line} が {a_file} の diff 新行範囲に存在しません"
                    )
                if ann.get("phase") not in VALID_ANNOTATION_PHASES:
                    errors.append(f"{s_ctx}: learnAnnotations[{a_idx}].phase が不正です: {ann.get('phase')!r}")
                if not _is_non_empty_str(ann.get("title")) or not _is_non_empty_str(ann.get("body")):
                    errors.append(f"{s_ctx}: learnAnnotations[{a_idx}] の title/body が空です")

        truths = sess.get("groundTruth")
        if not isinstance(truths, list) or not truths:
            errors.append(f"{s_ctx}: groundTruth は 1 件以上必要です")
        else:
            for g_idx, gt in enumerate(truths):
                if not isinstance(gt, Mapping):
                    errors.append(f"{s_ctx}: groundTruth[{g_idx}] がオブジェクトではありません")
                    continue
                gt_pid = gt.get("patternId")
                if not isinstance(gt_pid, str) or gt_pid not in seen_ids:
                    errors.append(f"{s_ctx}: groundTruth[{g_idx}].patternId が未定義です: {gt_pid!r}")
                gt_file = gt.get("file")
                s_line = gt.get("startLine")
                e_line = gt.get("endLine")
                if not isinstance(gt_file, str) or gt_file not in file_new_lines:
                    errors.append(f"{s_ctx}: groundTruth[{g_idx}].file が files に存在しません: {gt_file!r}")
                elif not isinstance(s_line, int) or not isinstance(e_line, int) or s_line <= 0 or s_line > e_line:
                    errors.append(f"{s_ctx}: groundTruth[{g_idx}] の startLine/endLine が不正です")
                elif file_new_lines[gt_file] and (
                    s_line not in file_new_lines[gt_file] or e_line not in file_new_lines[gt_file]
                ):
                    errors.append(
                        f"{s_ctx}: groundTruth[{g_idx}] の行範囲 {s_line}..{e_line} が {gt_file} の diff 新行に一致しません"
                    )
                if not _is_non_empty_str(gt.get("explanation")) or not _is_non_empty_str(gt.get("fixSuggestion")):
                    errors.append(f"{s_ctx}: groundTruth[{g_idx}] の explanation/fixSuggestion が空です")

    return errors


# ---------------------------------------------------------------------------
# Subcommand 2: brief (2-Stage Stack-Gated JIT Pattern Card selection)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RankedCard:
    card: Mapping[str, Any]
    score: int
    recommended_mode: AuditMode
    mastery_stage: str
    match_reasons: tuple[str, ...]


_PURE_ASCII_ALNUM_RE = re.compile(r"^[a-z0-9_+-]+$")


def _keyword_matches_text(keyword: str, text_lower: str) -> bool:
    kw_l = keyword.strip().lower()
    if not kw_l:
        return False
    if len(kw_l) <= 4 and _PURE_ASCII_ALNUM_RE.match(kw_l):
        return bool(re.search(rf"(?<![a-z0-9]){re.escape(kw_l)}(?![a-z0-9])", text_lower))
    return kw_l in text_lower


def _infer_context_from_files_and_feature(
    feature_lower: str,
    files_lower: Sequence[str],
) -> tuple[set[str], set[str], set[str]]:
    """Infer (applicable_layers, tracks, compatible_languages) from target files and feature description."""
    files_joined = " ".join(files_lower)
    combined = f"{feature_lower} {files_joined}"

    layers: set[str] = set()
    tracks: set[str] = set()
    compatible_langs: set[str] = set()

    for fpath in files_lower:
        if any(k in fpath for k in ("routes/api", "/api/", "handler", "controller", "middleware", "action", "rpc", "webhook")):
            layers.add("api")
        if any(k in fpath for k in ("pages/", "components/", ".tsx", ".jsx", ".vue", ".css", ".scss")):
            layers.add("ui")
        if any(k in fpath for k in ("db/", "schema", ".sql", "migration", "repo", "store", "prisma", "drizzle", "supabase")):
            layers.add("db")
        if any(k in fpath for k in ("domain/", "service", "core/", "shared/", "util", "model")):
            layers.add("domain")
        if any(k in fpath for k in ("test", "spec", "__tests__", "fixture", "mock")):
            layers.add("test")
        if any(k in fpath for k in ("package.json", "package-lock", "pnpm-lock", "yarn.lock", "pyproject.toml", "requirements", "cargo.toml", "go.mod", "claude.md", "agents.md", ".claude/")):
            layers.add("deps")
        if any(k in fpath for k in (".github/workflows", "dockerfile", ".tf", "terraform", "vite.config", "next.config", "wrangler", "deploy")):
            layers.add("ci")

        if fpath.endswith((".ts", ".tsx", ".js", ".jsx", ".mjs")):
            compatible_langs.update({"typescript", "tsx", "sql", "json"})
        elif fpath.endswith(".py"):
            compatible_langs.update({"python", "sql"})
        elif fpath.endswith(".go"):
            compatible_langs.update({"go", "sql"})
        elif fpath.endswith(".rs"):
            compatible_langs.update({"rust", "sql"})
        elif fpath.endswith(".sql"):
            compatible_langs.add("sql")
        elif fpath.endswith((".tf", ".hcl")):
            compatible_langs.update({"hcl", "yaml", "json"})
        elif fpath.endswith((".yml", ".yaml")):
            compatible_langs.update({"yaml", "bash", "json"})
        elif fpath.endswith(".sh"):
            compatible_langs.add("bash")
        elif fpath.endswith(".json"):
            compatible_langs.add("json")

    if "ui" in layers or any(
        _keyword_matches_text(k, combined)
        for k in ("react", "useeffect", "usestate", "tsx", "jsx", "css", "dom", "ssr", "hydration", "rsc", "localstorage", "postmessage", "画面", "コンポーネント", "ブラウザ", "フロントエンド")
    ):
        tracks.add("frontend")

    if {"api", "db"} & layers or any(
        _keyword_matches_text(k, combined)
        for k in ("api", "sql", "db", "postgres", "supabase", "rls", "migration", "transaction", "webhook", "jwt", "csrf", "エンドポイント", "マイグレーション", "クエリ", "トランザクション", "決済")
    ):
        tracks.add("backend-db")

    if any(f.endswith((".py", ".go", ".rs")) for f in files_lower) or any(
        _keyword_matches_text(k, combined)
        for k in ("python", "asyncio", "pydantic", "go", "golang", "goroutine", "rust", "tokio", "iterator", "generator", "イテレータ", "ジェネレータ", "デッドロック")
    ):
        tracks.add("runtime")

    if {"deps", "ci"} & layers or any(
        _keyword_matches_text(k, combined)
        for k in ("package", "dependency", "lockfile", "npm", "github actions", "workflow", "terraform", "iac", "llm", "rag", "prompt", "claude.md", "agents.md", "依存", "パッケージ", "プロンプト", "サプライチェーン")
    ):
        tracks.add("supply-chain")

    return (layers, tracks, compatible_langs)


def rank_pattern_cards(
    patterns: Sequence[Mapping[str, Any]],
    *,
    feature_text: str,
    files: Sequence[str],
    mastery_map: Mapping[str, MasteryRecord],
    limit: int = 2,
    now: datetime | None = None,
) -> list[RankedCard]:
    """Deterministically rank and select top JIT Pattern Cards with 2-stage stack gating."""
    feature_lower = feature_text.lower()
    files_lower = [f.lower() for f in files]
    files_joined = " ".join(files_lower)
    inferred_layers, inferred_tracks, compatible_langs = _infer_context_from_files_and_feature(
        feature_lower, files_lower
    )
    ranked: list[RankedCard] = []

    for card in patterns:
        pid = str(card["id"])
        tier = str(card.get("tier", "core"))
        track = str(card.get("track", "core"))
        card_layers = {
            str(x) for x in card.get("applicableLayers", []) if isinstance(x, str)
        }
        card_lang = str(card.get("contrast", {}).get("language", "typescript"))

        score = 0
        reasons: list[str] = []

        # 1. Data-driven card keywords + core augments against feature description
        raw_card_kws = [
            str(k) for k in card.get("keywords", []) if isinstance(k, str) and k.strip()
        ]
        combined_keywords = list(
            dict.fromkeys([*raw_card_kws, *CORE_KEYWORD_AUGMENTS.get(pid, ())])
        )
        kw_hits = [
            kw for kw in combined_keywords if _keyword_matches_text(kw, feature_lower)
        ]
        if kw_hits:
            score += min(12, len(kw_hits) * 4)
            reasons.append(f"機能説明キーワード一致: {', '.join(kw_hits[:3])}")

        # 2. Match against card title / diff tokens
        title = str(card.get("title", "")).lower()
        tokens = card.get("signal", {}).get("diffTokens", [])
        signal_or_title_hit = False
        if any(
            _keyword_matches_text(tok, feature_lower)
            for tok in tokens
            if isinstance(tok, str) and len(tok.strip()) >= 3
        ):
            score += 4
            signal_or_title_hit = True
            reasons.append("Diff シグナル語句と関連")
        elif any(word in title for word in re.findall(r"[a-zA-Z0-9_-]{3,}", feature_lower)):
            score += 3
            signal_or_title_hit = True
            reasons.append("パターン題名と関連")

        # 3. File-path & applicableLayers heuristics
        file_hits: list[str] = []
        specific_file_hit = False
        if files_joined:
            if any(k in files_joined for k in ("file", "fs", "path", "diff", "patch", "upload", "loader")):
                if pid in {"L3-03", "L3-17"}:
                    score += 6
                    specific_file_hit = True
                    file_hits.append("ファイルパス操作")
            if any(k in files_joined for k in ("fetch", "http", "client", "webhook", "proxy", "notify")):
                if pid in {"L3-02", "L3-20", "L3-25"}:
                    score += 6
                    specific_file_hit = True
                    file_hits.append("外部HTTP通信")
            if "test" in inferred_layers and pid.startswith("L4-"):
                score += 5
                specific_file_hit = True
                file_hits.append("テストファイル")

        matched_layers = sorted(card_layers & inferred_layers)
        if matched_layers:
            score += 3 if tier == "core" else 2
            file_hits.append(f"レイヤー一致({','.join(matched_layers)})")
        elif files_joined and not card_layers:
            # Legacy 20-card fallback when applicableLayers is absent
            if "api" in inferred_layers and pid in {"L2-01", "L3-01", "L3-06", "L2-05"}:
                score += 5
                file_hits.append("APIハンドラ境界")
            if "ui" in inferred_layers and pid in {"L2-02", "L3-04", "L3-15", "L2-01"}:
                score += 5
                file_hits.append("UI/React状態境界")
            if "db" in inferred_layers and pid in {"L3-04", "L3-05", "L3-01", "L2-01"}:
                score += 5
                file_hits.append("DB・永続化層")
            if "domain" in inferred_layers and pid in {"L2-04", "L1-01", "L1-04", "L1-05"}:
                score += 4
                file_hits.append("ドメイン/サービス層")

        if file_hits:
            reasons.append(f"対象ファイル関連: {', '.join(dict.fromkeys(file_hits))}")

        # 4. Two-stage stack gating for `specialized` cards vs mandatory `core` cards
        rec = mastery_map.get(pid)
        stage = rec.stage if rec is not None else "unseen"
        raw_stage_boost = STAGE_PRIORITY_BOOST.get(stage, 3)

        direct_hit = bool(kw_hits or signal_or_title_hit or specific_file_hit)
        track_matched = track != "core" and track in inferred_tracks
        lang_compatible = (
            not compatible_langs
            or card_lang in compatible_langs
            or direct_hit
        )

        if tier == "specialized":
            stack_gate_open = lang_compatible and (
                direct_hit or (track_matched and (bool(matched_layers) or not inferred_layers))
            )
            if stack_gate_open:
                if track_matched:
                    score += 2
                    reasons.append(f"専門トラック一致 ({track})")
                stage_boost = raw_stage_boost
            else:
                stage_boost = 0
        else:
            # Core cards always qualify, with slight preference for stack-compatible language when files are given
            stage_boost = (
                raw_stage_boost
                if lang_compatible
                else max(0, raw_stage_boost - 2)
            )

        score += stage_boost
        if stage_boost > 0 and stage in {"unseen", "learned"}:
            reasons.append(f"未定着優先 ({stage})")
        if rec is not None and rec.dojo_misses > 0:
            score += 4
            reasons.append(f"過去のDojo見落としあり ({rec.dojo_misses}回)")
        if rec is not None and rec.total_hints_used >= 2:
            score += 2
            reasons.append(f"ヒント依存傾向 ({rec.total_hints_used}回)")

        # Security slight tie-breaker when keywords or files match equally
        if card.get("lens") == "security" and (kw_hits or file_hits):
            score += 1

        rec_mode = select_mode(pid, mastery_map, now=now)
        ranked.append(
            RankedCard(
                card=card,
                score=score,
                recommended_mode=rec_mode,
                mastery_stage=stage,
                match_reasons=tuple(reasons) if reasons else ("汎用優先度に基づく選定",),
            )
        )

    ranked.sort(
        key=lambda item: (
            -item.score,
            0 if item.card.get("tier", "core") == "core" else 1,
            int(item.card["level"]),
            str(item.card["id"]),
        )
    )
    clamped = max(1, min(limit, len(ranked)))
    return ranked[:clamped]


def format_brief_markdown(
    *,
    feature_text: str,
    files: Sequence[str],
    selected: Sequence[RankedCard],
) -> str:
    lines: list[str] = [
        f"# 実装前 JIT マイクロ講義: {feature_text}",
        "",
    ]
    if files:
        lines.append(f"- 対象ファイル候補: {', '.join(f'`{f}`' for f in files)}")
    lines.append(
        "- 鉄則: 未習得パターンは必ず `Learn`（解説付き）から入り、`Guided` を2回クリアするまで `Dojo`（無ヒント）には進みません。"
    )
    lines.append("")

    for idx, item in enumerate(selected, start=1):
        card = item.card
        pid = card["id"]
        why = card["why"]
        contrast = card["contrast"]
        signal = card["signal"]
        worked = card["workedExample"]
        lang = contrast["language"]
        tier_meta = ""
        if "cluster" in card or "tier" in card:
            cluster_part = f"Cluster `{card['cluster']}` / " if "cluster" in card else ""
            tier_part = (
                f"Tier `{card.get('tier', 'core')}` ({card.get('track', 'core')}) / "
                if "tier" in card
                else ""
            )
            tier_meta = f"{cluster_part}{tier_part}"

        lines.extend(
            [
                f"## Card {idx}: [{pid}] {card['title']}",
                f"- **レンズ**: `{card['lens']}` (Level {card['level']}) / {tier_meta}**現在ステージ**: `{item.mastery_stage}` / **推奨モード**: `{item.recommended_mode}`",
                f"- **選定理由**: {' / '.join(item.match_reasons)}",
                f"- **要点**: {card['summary']}",
                "",
                "### なぜ起きるか（原理）",
                why["explanation"],
                "",
                "```mermaid",
                why["mermaid"],
                "```",
                "",
                f"### 対比: {contrast['badTitle']} vs {contrast['goodTitle']}",
                f"**{contrast['badTitle']}**",
                f"```{lang}",
                contrast["badCode"],
                "```",
                f"**{contrast['goodTitle']}**",
                f"```{lang}",
                contrast["goodCode"],
                "```",
                "",
                "### Diff で見抜く 1 つの質問",
                f"> {signal['question']}",
                f"- 注目トークン: {', '.join(f'`{t}`' for t in signal['diffTokens'])}",
                "",
                f"### Worked Example（思考トレース）: `{worked['file']}`",
                "```diff",
                worked["diff"],
                "```",
            ]
        )
        for step in worked["thoughtTrace"]:
            lines.append(
                f"{step['step']}. **L{step['focusLine']} — {step['title']}**: {step['note']}"
            )
        lines.extend(
            [
                "",
                "**原則名付き修正プロンプト例**:",
                f"> {worked['fixPrompt']}",
                "",
                "**一次資料**:",
            ]
        )
        for src in card["primarySources"]:
            lines.append(f"- [{src['label']}]({src['url']})")
        lines.append("")

    return "\n".join(lines).strip() + "\n"


# ---------------------------------------------------------------------------
# Subcommand 3: bundle (SessionBundle generation from diff)
# ---------------------------------------------------------------------------


def _slugify(text: str) -> str:
    ascii_part = re.sub(r"[^a-zA-Z0-9]+", "-", text).strip("-").lower()
    digest = hashlib.sha256(text.encode("utf-8")).hexdigest()[:8]
    if ascii_part:
        return f"{ascii_part[:24]}-{digest}"
    return digest


def _pick_distractor_patterns(
    primary_ids: Sequence[str],
    patterns_by_id: Mapping[str, Mapping[str, Any]],
    *,
    target_total: int = 3,
    seed_text: str = "",
) -> list[str]:
    """Select deterministic Guided distractors prioritizing same cluster -> same lens -> fallback."""
    result = list(dict.fromkeys(primary_ids))
    if not result or len(result) >= target_total:
        return result

    primary_clusters = {
        str(patterns_by_id[pid].get("cluster", ""))
        for pid in result
        if pid in patterns_by_id
    } - {""}
    primary_lenses = {
        str(patterns_by_id[pid].get("lens", ""))
        for pid in result
        if pid in patterns_by_id
    } - {""}

    seed_prefix = f"{','.join(result)}:{seed_text}"

    def _det_hash(pid: str) -> str:
        return hashlib.sha256(f"{seed_prefix}:{pid}".encode("utf-8")).hexdigest()

    same_cluster_pool = sorted(
        (
            pid
            for pid, card in patterns_by_id.items()
            if pid not in result and str(card.get("cluster", "")) in primary_clusters
        ),
        key=_det_hash,
    )
    same_lens_pool = sorted(
        (
            pid
            for pid, card in patterns_by_id.items()
            if pid not in result
            and pid not in same_cluster_pool
            and str(card.get("lens", "")) in primary_lenses
        ),
        key=_det_hash,
    )
    other_pool = sorted(
        (
            pid
            for pid in patterns_by_id
            if pid not in result
            and pid not in same_cluster_pool
            and pid not in same_lens_pool
        ),
        key=_det_hash,
    )

    for candidate_pid in (*same_cluster_pool, *same_lens_pool, *other_pool):
        if len(result) >= target_total:
            break
        result.append(candidate_pid)
    return result


def build_session_bundle(
    *,
    diff_text: str,
    feature_title: str,
    patterns: Sequence[Mapping[str, Any]],
    mastery_map: Mapping[str, MasteryRecord],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Build a complete, mode-gated SessionBundle JSON dict from unified diff text."""
    triage: TriageResult = triage_diff(diff_text)
    findings: list[SmellFinding] = scan_diff_files(triage.files, critical_only=True)
    patterns_by_id: dict[str, Mapping[str, Any]] = {str(p["id"]): p for p in patterns}

    critical_paths = [f.path for f in triage.critical_files]
    if findings:
        primary_ids = [
            pid
            for pid in dict.fromkeys(f.pattern_id for f in findings)
            if pid in patterns_by_id
        ][:3]
        if not primary_ids:
            primary_ids = list(dict.fromkeys(f.pattern_id for f in findings))[:3]
    else:
        ranked = rank_pattern_cards(
            patterns,
            feature_text=feature_title,
            files=critical_paths,
            mastery_map=mastery_map,
            limit=2,
            now=now,
        )
        primary_ids = [str(item.card["id"]) for item in ranked]

    # Iron Pedagogical Rule: NEVER emit dojo if ANY primary pattern is unseen or guidedClears < 2
    mode: AuditMode = select_bundle_mode(primary_ids, mastery_map, now=now)

    if mode == "learn":
        candidate_ids = list(primary_ids)
    elif mode == "guided":
        candidate_ids = _pick_distractor_patterns(
            primary_ids,
            patterns_by_id,
            target_total=3,
            seed_text=feature_title,
        )
    else:
        candidate_ids = []

    deterministic_checks: list[dict[str, str]] = []
    if not triage.files:
        deterministic_checks.append(
            {
                "tool": "smell-scan",
                "status": "warning",
                "summary": "差分が空のため変更ファイル・監査シグナルが検出されませんでした。",
            }
        )
    elif not triage.critical_files:
        deterministic_checks.append(
            {
                "tool": "smell-scan",
                "status": "passed",
                "summary": f"ボイラープレート変更のみ {len(triage.boilerplate_files)} 件。クリティカルなロジック変更・スメルはありません。",
            }
        )
    elif findings:
        if mode == "learn":
            check_summary = (
                f"Critical {len(triage.critical_files)} 件 / Boilerplate {len(triage.boilerplate_files)} 件へトリアージし、"
                f"{len(findings)} 件の監査シグナル（{', '.join(primary_ids)}）を検出しました。"
            )
        else:
            check_summary = (
                f"Critical {len(triage.critical_files)} 件 / Boilerplate {len(triage.boilerplate_files)} 件へトリアージ完了。"
                f"自動スキャンで要確認シグナル（{len(findings)} 件）を検知しました。"
            )
        deterministic_checks.append(
            {
                "tool": "smell-scan",
                "status": "warning",
                "summary": check_summary,
            }
        )
    else:
        deterministic_checks.append(
            {
                "tool": "smell-scan",
                "status": "passed",
                "summary": (
                    f"Critical {len(triage.critical_files)} 件 / Boilerplate {len(triage.boilerplate_files)} 件へトリアージ完了。"
                    "既知の機械検出スメルは 0 件でした。設計原則・境界条件を手動で監査してください。"
                ),
            }
        )

    ground_truth: list[dict[str, Any]] = []
    learn_annotations: list[dict[str, Any]] = []

    matched_findings = [f for f in findings if f.pattern_id in patterns_by_id] or findings
    if matched_findings:
        for finding in matched_findings[:5]:
            ground_truth.append(finding.to_ground_truth_dict())
        top = matched_findings[0]
        top_card = patterns_by_id.get(top.pattern_id)
        top_title = str(top_card["title"]) if top_card else top.pattern_id
        learn_annotations.extend(
            [
                {
                    "file": top.file,
                    "line": top.start_line,
                    "phase": "open",
                    "title": "変更の入出力境界を確認する",
                    "body": f"`{top.file}` の L{top.start_line} 周辺が外部入力・状態変更の境界です。ボイラープレートではなくこの箇所から読み始めます。",
                },
                {
                    "file": top.file,
                    "line": top.start_line,
                    "phase": "signal",
                    "title": f"シグナル検出: {top.signal_code}",
                    "body": f"着目コード: `{top.matched_text}`",
                },
                {
                    "file": top.file,
                    "line": top.end_line,
                    "phase": "diagnosis",
                    "title": f"[{top.pattern_id}] {top_title}",
                    "body": top.explanation,
                },
                {
                    "file": top.file,
                    "line": top.end_line,
                    "phase": "fix",
                    "title": "原則に基づく修正方針",
                    "body": top.fix_suggestion,
                },
            ]
        )
    elif triage.files:
        primary_file: TriagedFile = (
            triage.critical_files[0] if triage.critical_files else triage.files[0]
        )
        hr = primary_file.parsed.highlight_range
        start_line, end_line = hr if hr is not None else (1, 1)
        first_pid = primary_ids[0]
        first_card = patterns_by_id.get(first_pid)
        card_title = str(first_card["title"]) if first_card else first_pid
        card_q = (
            str(first_card["signal"]["question"])
            if first_card
            else "変更境界の異常系・契約違反がないか確認してください。"
        )
        if triage.critical_files:
            gt_explanation = (
                f"機械検出スメルは0件ですが、機能文脈から [{first_pid}] {card_title} の観点"
                f"（{card_q}）を重点確認してください。"
            )
        else:
            gt_explanation = (
                "ボイラープレート変更のみのためロジック欠陥シグナルはありません。"
                f"自動生成物や依存更新の意図しない混入がないか確認してください（参照原則: [{first_pid}] {card_title}）。"
            )
        ground_truth.append(
            {
                "patternId": first_pid,
                "file": primary_file.path,
                "startLine": start_line,
                "endLine": end_line,
                "explanation": gt_explanation,
                "fixSuggestion": (
                    str(first_card["workedExample"]["fixPrompt"])
                    if first_card
                    else "変更境界の前提条件と異常系テストを明示してください。"
                ),
            }
        )
        learn_annotations.append(
            {
                "file": primary_file.path,
                "line": start_line,
                "phase": "open",
                "title": f"[{first_pid}] 重点監査ポイント",
                "body": card_q,
            }
        )

    lead_card = patterns_by_id.get(primary_ids[0]) if primary_ids else None
    if matched_findings and lead_card:
        lead_finding = matched_findings[0]
        prompt_template = (
            f"[{lead_finding.pattern_id}: {lead_card['title']}] の原則に基づき、"
            f"`{lead_finding.file}` の L{lead_finding.start_line}–L{lead_finding.end_line} を修正してください。"
            f"理由: {lead_finding.explanation} "
            f"修正方針: {lead_finding.fix_suggestion} "
            "併せて境界値・異常系の回帰テストを追加してください。"
        )
        after_code = str(lead_card["contrast"]["goodCode"])
    elif lead_card:
        prompt_template = str(lead_card["workedExample"]["fixPrompt"])
        after_code = str(lead_card["contrast"]["goodCode"])
    else:
        prompt_template = "変更差分の入出力契約と異常系ハンドリングを明確にし、境界値テストを追加してください。"
        after_code = "// No critical code diff detected."

    if matched_findings:
        f0 = matched_findings[0]
        c0 = patterns_by_id.get(f0.pattern_id)
        c0_q = str(c0["signal"]["question"]) if c0 else "異常系と境界条件を確認してください。"
        c0_title = str(c0["title"]) if c0 else f0.pattern_id
        guided_hints = [
            {
                "level": 1,
                "title": "データフローと入出力境界",
                "body": f"まずは Critical ファイル `{f0.file}` の入出力境界とデータフロー図を確認し、外部入力や例外がどこへ流れるかを追ってください。",
            },
            {
                "level": 2,
                "title": "対象箇所と確認観点",
                "body": f"`{f0.file}` の L{f0.start_line} 周辺に注目してください。確認質問: {c0_q}",
            },
            {
                "level": 3,
                "title": "問題行・原則・修正方針",
                "body": f"`{f0.file}` L{f0.start_line}–L{f0.end_line} は [{f0.pattern_id}] {c0_title} に該当します。{f0.fix_suggestion}",
            },
        ]
    else:
        lead_title = str(lead_card["title"]) if lead_card else "設計・境界確認"
        lead_q = (
            str(lead_card["signal"]["question"])
            if lead_card
            else "変更された入出力契約とエッジケースを確認してください。"
        )
        target_label = critical_paths[0] if critical_paths else "変更ファイル"
        guided_hints = [
            {
                "level": 1,
                "title": "データフローと入出力境界",
                "body": f"データフロー図と Critical ファイル（`{target_label}`）の責務境界を確認してください。",
            },
            {
                "level": 2,
                "title": "対象箇所と確認観点",
                "body": f"確認質問: {lead_q}",
            },
            {
                "level": 3,
                "title": "問題行・原則・修正方針",
                "body": f"[{primary_ids[0] if primary_ids else 'L1-01'}] {lead_title} の観点で不要な複雑さや異常系漏れがないか最終確認してください。",
            },
        ]

    summary = (
        f"「{feature_title}」の差分（Critical {len(triage.critical_files)} 件 / "
        f"Boilerplate {len(triage.boilerplate_files)} 件）を {mode} モード用にバンドルしました。"
    )
    if matched_findings:
        if mode == "learn":
            summary += f" 決定論的スキャンで {len(matched_findings)} 件のシグナル（{', '.join(primary_ids)}）を検出しています。"
        else:
            summary += " 変更差分とデータフローを確認し、潜在的な問題点と修正方針を特定してください。"

    return {
        "id": f"sess-{mode}-{_slugify(feature_title)}",
        "featureTitle": feature_title,
        "summary": summary,
        "mode": mode,
        "dataflowMermaid": triage.dataflow_mermaid,
        "deterministicChecks": deterministic_checks,
        "files": [f.to_bundle_dict() for f in triage.files],
        "primaryPatternIds": primary_ids,
        "candidatePatternIds": candidate_ids,
        "learnAnnotations": learn_annotations,
        "fixPreview": {
            "promptTemplate": prompt_template,
            "afterCode": after_code,
        },
        "guidedHints": guided_hints,
        "groundTruth": ground_truth,
    }


# ---------------------------------------------------------------------------
# Subcommand 4: sabotage (Data-driven unseen Dojo challenges from challenges.json)
# ---------------------------------------------------------------------------


def build_sabotage_bundle(
    *,
    pattern_id: str,
    patterns: Sequence[Mapping[str, Any]],
    mastery_map: Mapping[str, MasteryRecord],
    challenges: Mapping[str, Mapping[str, Any]] | None = None,
    challenges_path: Path = DEFAULT_CHALLENGES_PATH,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Enforce Iron Rule (`guidedClears >= 2`) and build an unseen Dojo Sabotage SessionBundle."""
    patterns_by_id = {str(p["id"]): p for p in patterns}
    if pattern_id not in patterns_by_id:
        raise ValueError(f"未知のパターン ID です: {pattern_id!r}")

    # IRON PEDAGOGICAL RULE: raises ModeGateError (CLI exit code 2) if guidedClears < 2
    assert_dojo_eligible(pattern_id, mastery_map)

    challenge_bank = (
        challenges if challenges is not None else load_challenges(challenges_path)
    )
    challenge = challenge_bank.get(pattern_id)
    if challenge is None:
        raise ValueError(
            f"パターン {pattern_id!r} の Sabotage 課題が {challenges_path} に定義されていません"
        )

    card = patterns_by_id[pattern_id]
    file_path = str(challenge["file"])
    diff_text = str(challenge["diff"])
    gt_start = int(challenge["startLine"])
    gt_end = int(challenge["endLine"])
    explanation = str(challenge["explanation"])
    fix_suggestion = str(challenge["fixSuggestion"])
    after_code = str(challenge["afterCode"])

    parsed_files = parse_unified_diff(
        diff_text
        if ("--- " in diff_text and "+++ " in diff_text)
        else f"--- a/{file_path}\n+++ b/{file_path}\n{diff_text}"
    )
    hr = parsed_files[0].highlight_range if parsed_files else None
    hl_start, hl_end = hr if hr is not None else (gt_start, gt_end)

    timestamp_tag = utc_now(now).strftime("%Y%m%d%H%M%S")
    opaque_suffix = secrets.token_hex(4)

    return {
        "id": f"sess-dojo-{timestamp_tag}-{opaque_suffix}",
        "featureTitle": str(challenge["featureTitle"]),
        "summary": str(challenge["summary"]),
        "mode": "dojo",
        "dataflowMermaid": str(challenge["dataflowMermaid"]),
        "deterministicChecks": [
            {
                "tool": "typecheck",
                "status": "passed",
                "summary": "型検査は正常に完了しました（0 errors）。",
            },
            {
                "tool": "test",
                "status": "passed",
                "summary": "既存テストスイートはすべて通過しました。変更差分を自力で監査し予測をロックしてください。",
            },
        ],
        "files": [
            {
                "path": file_path,
                "importance": "critical",
                "triageReason": str(challenge["triageReason"]),
                "diff": diff_text,
                "highlightRange": {"startLine": hl_start, "endLine": hl_end},
            },
            {
                "path": "workbench/package-lock.json",
                "importance": "boilerplate",
                "triageReason": "依存関係ロックファイルの自動更新のためボイラープレート扱い（ロジック監査対象外）",
                "diff": _BOILERPLATE_LOCK_DIFF,
                "highlightRange": {"startLine": 12, "endLine": 12},
            },
        ],
        "primaryPatternIds": [pattern_id],
        "candidatePatternIds": [],
        "learnAnnotations": [
            {
                "file": file_path,
                "line": gt_start,
                "phase": "open",
                "title": "Dojo 振り返り: 変更境界の確認",
                "body": f"`{file_path}` の L{gt_start}–L{gt_end} が今回の意図的注入箇所です。",
            },
            {
                "file": file_path,
                "line": gt_start,
                "phase": "diagnosis",
                "title": f"[{pattern_id}] {card['title']}",
                "body": explanation,
            },
            {
                "file": file_path,
                "line": gt_end,
                "phase": "fix",
                "title": "原則に基づく修正方針",
                "body": fix_suggestion,
            },
        ],
        "fixPreview": {
            "promptTemplate": (
                f"[{pattern_id}: {card['title']}] の原則に基づき、`{file_path}` の "
                f"L{gt_start}–L{gt_end} を修正してください。理由: {explanation} "
                f"修正方針: {fix_suggestion}"
            ),
            "afterCode": after_code,
        },
        "guidedHints": [
            {
                "level": 1,
                "title": "データフローと入出力境界",
                "body": str(challenge["hintL1"]),
            },
            {
                "level": 2,
                "title": "対象関数と確認観点",
                "body": str(challenge["hintL2"]),
            },
            {
                "level": 3,
                "title": "問題行・原則・修正方針",
                "body": f"`{file_path}` L{gt_start}–L{gt_end} は [{pattern_id}] {card['title']} に該当します。{fix_suggestion}",
            },
        ],
        "groundTruth": [
            {
                "patternId": pattern_id,
                "file": file_path,
                "startLine": gt_start,
                "endLine": gt_end,
                "explanation": explanation,
                "fixSuggestion": fix_suggestion,
            }
        ],
    }


# ---------------------------------------------------------------------------
# CLI Argument Parser & Entrypoint
# ---------------------------------------------------------------------------


def _write_output_file(out_path: str, content: str) -> Path:
    dest = Path(out_path).expanduser().resolve()
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(content, encoding="utf-8")
    return dest


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="coach.py",
        description="AI Audit Coach CLI — 100パターン JIT 講義・差分バンドル・Dojo Sabotage・ルール還元ツール",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # start
    p_start = sub.add_parser(
        "start",
        help="Node 自動検出・初回自動セットアップ付きでローカル学習ワークベンチを起動",
    )
    p_start.add_argument(
        "--port",
        type=int,
        default=LAUNCHER_DEFAULT_PORT,
        help=f"待受ポート番号 (既定: {LAUNCHER_DEFAULT_PORT})",
    )
    p_start.add_argument(
        "--host",
        default=LAUNCHER_DEFAULT_HOST,
        help=f"バインド先ホスト (127.0.0.1 / localhost / ::1 のみ許可, 既定: {LAUNCHER_DEFAULT_HOST})",
    )
    p_start.add_argument(
        "--no-open",
        action="store_true",
        help="起動後にブラウザを自動で開かない",
    )
    p_start.add_argument(
        "--reset-db",
        action="store_true",
        help="DB スキーマ適用とデモデータ再シードを実行してから起動",
    )
    p_start.add_argument(
        "--no-sync-global",
        action="store_true",
        help="起動前のグローバルスキル同期 (~/.agents/skills/ai-audit-coach) をスキップ",
    )
    p_start.add_argument(
        "--global-dir",
        default=None,
        help="グローバル同期先ディレクトリの上書きパス (既定: ~/.agents/skills/ai-audit-coach)",
    )
    p_start.add_argument(
        "--dry-run",
        action="store_true",
        help="検出した Node・実行ステップ・URL を表示するだけで起動しない",
    )
    p_start.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="--dry-run 時の出力形式",
    )

    # sync-global
    p_sync = sub.add_parser(
        "sync-global",
        help="スキル一式を ~/.agents/skills/ai-audit-coach へ同期し各エージェントのシンボリックリンクを更新",
    )
    p_sync.add_argument(
        "--global-dir",
        default=None,
        help="同期先ディレクトリ (既定: ~/.agents/skills/ai-audit-coach)",
    )
    p_sync.add_argument(
        "--dry-run",
        action="store_true",
        help="ファイル変更を行わず同期予定のみ表示",
    )
    p_sync.add_argument(
        "--format",
        choices=("text", "json"),
        default="text",
        help="出力形式",
    )

    # validate-atlas
    p_val = sub.add_parser(
        "validate-atlas",
        help="atlas/patterns.json・atlas/challenges.json・samples/sessions.json の契約検証",
    )
    p_val.add_argument("--atlas", default=str(DEFAULT_ATLAS_PATH), help="patterns.json のパス")
    p_val.add_argument("--challenges", default=None, help="challenges.json のパス")
    p_val.add_argument("--samples", default=str(DEFAULT_SAMPLES_PATH), help="sessions.json のパス")
    p_val.add_argument("--format", choices=("text", "json"), default="text", help="出力形式")

    # brief
    p_brief = sub.add_parser("brief", help="実装前に 1〜2 枚の JIT パターンカードと Worked Example を提示")
    p_brief.add_argument("--feature", required=True, help="これから実装する機能の説明")
    p_brief.add_argument("--files", default="", help="変更予定ファイル（カンマ区切り）")
    p_brief.add_argument("--mastery-json", default=None, help="ローカル Mastery JSON パス")
    p_brief.add_argument("--workbench-url", default=None, help="ローカル Workbench URL (localhost限定)")
    p_brief.add_argument("--limit", type=int, default=2, help="提示カード枚数 (1〜3)")
    p_brief.add_argument("--format", choices=("markdown", "json"), default="markdown", help="出力形式")
    p_brief.add_argument("--atlas", default=str(DEFAULT_ATLAS_PATH), help="patterns.json のパス")

    # bundle
    p_bundle = sub.add_parser("bundle", help="git diff または patch から SessionBundle JSON を生成")
    p_bundle.add_argument("--repo", default=None, help="対象 git リポジトリディレクトリ")
    src_group = p_bundle.add_mutually_exclusive_group(required=True)
    src_group.add_argument("--local", action="store_true", help="作業ツリーのローカル差分を使用")
    src_group.add_argument("--range", dest="git_range", default=None, help="git diff のコミット範囲 (例: main..HEAD)")
    src_group.add_argument("--diff-file", default=None, help="unified diff パッチファイルのパス")
    p_bundle.add_argument("--feature", required=True, help="機能タイトル")
    p_bundle.add_argument("--mastery-json", default=None, help="ローカル Mastery JSON パス")
    p_bundle.add_argument("--workbench-url", default=None, help="ローカル Workbench URL (localhost限定)")
    p_bundle.add_argument("--out", default=None, help="出力 JSON ファイルパス")
    p_bundle.add_argument("--push", default=None, help="送信先ローカル Workbench URL (localhost限定)")
    p_bundle.add_argument("--atlas", default=str(DEFAULT_ATLAS_PATH), help="patterns.json のパス")

    # sabotage
    p_sab = sub.add_parser("sabotage", help="Dojo 向け Sabotage SessionBundle を生成（未解放時は終了コード2）")
    p_sab.add_argument("--pattern", required=True, help="対象パターン ID (例: L1-01)")
    p_sab.add_argument("--mastery-json", default=None, help="ローカル Mastery JSON パス")
    p_sab.add_argument("--workbench-url", default=None, help="ローカル Workbench URL (localhost限定)")
    p_sab.add_argument("--out", default=None, help="出力 JSON ファイルパス")
    p_sab.add_argument("--push", default=None, help="送信先ローカル Workbench URL (localhost限定)")
    p_sab.add_argument("--atlas", default=str(DEFAULT_ATLAS_PATH), help="patterns.json のパス")
    p_sab.add_argument("--challenges", default=str(DEFAULT_CHALLENGES_PATH), help="challenges.json のパス")

    # export-rules
    p_exp = sub.add_parser("export-rules", help="学習統計から REVIEW.md と Linter 設定スニペットを出力")
    p_exp.add_argument("--stats-json", default=None, help="ローカル Mastery/統計 JSON パス")
    p_exp.add_argument("--mastery-json", default=None, help="--stats-json の別名")
    p_exp.add_argument("--workbench-url", default=None, help="ローカル Workbench URL (localhost限定)")
    p_exp.add_argument("--format", choices=("markdown", "json"), default="markdown", help="出力形式")
    p_exp.add_argument("--out", default=None, help="出力ファイルパス")
    p_exp.add_argument("--atlas", default=str(DEFAULT_ATLAS_PATH), help="patterns.json のパス")

    return parser


def _cmd_start(args: argparse.Namespace) -> int:
    global_dir = Path(args.global_dir) if args.global_dir else None
    return execute_launch(
        workbench_dir=DEFAULT_WORKBENCH_DIR,
        source_root=SKILL_ROOT,
        host=args.host,
        port=args.port,
        open_browser=not args.no_open,
        reset_db=args.reset_db,
        sync_global=not args.no_sync_global,
        global_root=global_dir,
        dry_run=args.dry_run,
        output_format=args.format,
    )


def _cmd_sync_global(args: argparse.Namespace) -> int:
    global_dir = Path(args.global_dir) if args.global_dir else None
    result = sync_global_skill(
        source_root=SKILL_ROOT,
        global_root=global_dir,
        dry_run=args.dry_run,
    )
    if args.format == "json":
        print(json.dumps(result.to_dict(), ensure_ascii=False, indent=2))
    else:
        print(format_global_sync_text(result))
    return 0


def _cmd_validate_atlas(args: argparse.Namespace) -> int:
    atlas_path = Path(args.atlas).expanduser().resolve()
    samples_path = Path(args.samples).expanduser().resolve()
    challenges_path = (
        Path(args.challenges).expanduser().resolve()
        if args.challenges
        else None
    )
    errors = validate_atlas_and_samples(
        atlas_path=atlas_path,
        samples_path=samples_path,
        challenges_path=challenges_path,
    )
    effective_challenges = challenges_path or (atlas_path.parent / "challenges.json")
    if args.format == "json":
        print(
            json.dumps(
                {
                    "valid": len(errors) == 0,
                    "atlasPath": str(atlas_path),
                    "challengesPath": str(effective_challenges),
                    "samplesPath": str(samples_path),
                    "errorCount": len(errors),
                    "errors": errors,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        if errors:
            print(f"[NG] 契約検証エラー ({len(errors)} 件):", file=sys.stderr)
            for err in errors:
                print(f"  - {err}", file=sys.stderr)
        else:
            print(
                f"[OK] Pattern Atlas ({atlas_path.name})・Sabotage Challenges ({effective_challenges.name})・Sample Sessions ({samples_path.name}) の全契約検証に合格しました。"
            )
    return 0 if not errors else 1


def _cmd_brief(args: argparse.Namespace) -> int:
    patterns = load_atlas(Path(args.atlas).expanduser().resolve())
    mastery_map = load_mastery_map(
        mastery_json=args.mastery_json,
        workbench_url=args.workbench_url,
    )
    file_list = [part.strip() for part in args.files.split(",") if part.strip()]
    selected = rank_pattern_cards(
        patterns,
        feature_text=args.feature,
        files=file_list,
        mastery_map=mastery_map,
        limit=args.limit,
    )

    if args.format == "json":
        payload = {
            "feature": args.feature,
            "files": file_list,
            "selectedCards": [
                {
                    "pattern": item.card,
                    "recommendedMode": item.recommended_mode,
                    "masteryStage": item.mastery_stage,
                    "relevanceScore": item.score,
                    "matchReasons": list(item.match_reasons),
                }
                for item in selected
            ],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
    else:
        print(
            format_brief_markdown(
                feature_text=args.feature,
                files=file_list,
                selected=selected,
            )
        )
    return 0


def _cmd_bundle(args: argparse.Namespace) -> int:
    push_url = validate_local_workbench_url(args.push) if args.push else None

    if args.diff_file:
        diff_path = Path(args.diff_file).expanduser().resolve()
        try:
            diff_text = diff_path.read_text(encoding="utf-8")
        except OSError as exc:
            raise RuntimeError(f"差分ファイルの読み込みに失敗しました ({diff_path}): {exc}") from exc
    else:
        if not args.repo:
            raise ValueError("--local または --range 指定時は --repo <dir> が必須です")
        repo_dir = validate_repo_path(args.repo)
        diff_text = run_git_diff(repo_dir, local=args.local, git_range=args.git_range)

    patterns = load_atlas(Path(args.atlas).expanduser().resolve())
    mastery_map = load_mastery_map(
        mastery_json=args.mastery_json,
        workbench_url=args.workbench_url,
    )
    bundle = build_session_bundle(
        diff_text=diff_text,
        feature_title=args.feature,
        patterns=patterns,
        mastery_map=mastery_map,
    )

    serialized = json.dumps(bundle, ensure_ascii=False, indent=2)
    if args.out:
        _write_output_file(args.out, serialized + "\n")
    if push_url:
        if not bundle["files"] or not bundle["groundTruth"]:
            raise ValueError(
                "差分が空のため Workbench へセッションを送信できません（変更差分を作成してから --push してください）。"
            )
        push_session_to_workbench(push_url, bundle)
    print(serialized)
    return 0


def _cmd_sabotage(args: argparse.Namespace) -> int:
    push_url = validate_local_workbench_url(args.push) if args.push else None
    patterns = load_atlas(Path(args.atlas).expanduser().resolve())
    challenges_path = Path(args.challenges).expanduser().resolve()
    mastery_map = load_mastery_map(
        mastery_json=args.mastery_json,
        workbench_url=args.workbench_url,
    )
    bundle = build_sabotage_bundle(
        pattern_id=args.pattern.strip(),
        patterns=patterns,
        mastery_map=mastery_map,
        challenges_path=challenges_path,
    )

    serialized = json.dumps(bundle, ensure_ascii=False, indent=2)
    if args.out:
        _write_output_file(args.out, serialized + "\n")
    if push_url:
        if not bundle["files"] or not bundle["groundTruth"]:
            raise ValueError(
                "差分が空のため Workbench へセッションを送信できません（変更差分を作成してから --push してください）。"
            )
        push_session_to_workbench(push_url, bundle)
    print(serialized)
    return 0


def _cmd_export_rules(args: argparse.Namespace) -> int:
    stats_path = args.stats_json or args.mastery_json
    patterns = load_atlas(Path(args.atlas).expanduser().resolve())
    mastery_map = load_mastery_map(
        mastery_json=stats_path,
        workbench_url=args.workbench_url,
    )
    exported = build_rule_export(patterns, mastery_map)
    output_text = (
        json.dumps(exported.to_dict(), ensure_ascii=False, indent=2)
        if args.format == "json"
        else exported.to_markdown()
    )
    if args.out:
        _write_output_file(args.out, output_text + ("\n" if not output_text.endswith("\n") else ""))
    print(output_text)
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(list(argv) if argv is not None else None)
    try:
        if args.command == "start":
            return _cmd_start(args)
        if args.command == "sync-global":
            return _cmd_sync_global(args)
        if args.command == "validate-atlas":
            return _cmd_validate_atlas(args)
        if args.command == "brief":
            return _cmd_brief(args)
        if args.command == "bundle":
            return _cmd_bundle(args)
        if args.command == "sabotage":
            return _cmd_sabotage(args)
        if args.command == "export-rules":
            return _cmd_export_rules(args)
        parser.error(f"未対応のサブコマンドです: {args.command}")
        return 2
    except ModeGateError as exc:
        print(f"[BLOCKED] {exc}", file=sys.stderr)
        return DOJO_GATE_EXIT_CODE
    except (SecurityValidationError, LauncherSecurityError) as exc:
        print(f"[SECURITY ERROR] {exc}", file=sys.stderr)
        return 1
    except (ValueError, RuntimeError, subprocess.TimeoutExpired) as exc:
        print(f"[ERROR] {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
