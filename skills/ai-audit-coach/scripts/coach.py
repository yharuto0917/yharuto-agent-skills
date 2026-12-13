#!/usr/bin/env python3
"""AI Audit Coach CLI orchestrator (Python 3 standard library only).

Subcommands:
  - start:          Sync global copy, auto-detect Node ^24.22 || >=26.12, setup, and launch Workbench.
  - sync-global:    Sync skill source files into ~/.agents/skills/ai-audit-coach and agent symlinks.
  - validate-atlas: Validate atlas/patterns.json and samples/sessions.json contracts.
  - brief:          Select 1-2 JIT Pattern Cards + Worked Example before coding.
  - bundle:         Build (and optionally push) a mode-gated SessionBundle from git/patch diff.
  - sabotage:       Generate a Dojo Sabotage SessionBundle (exits with code 2 if guidedClears < 2).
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
DEFAULT_SAMPLES_PATH = SKILL_ROOT / "samples" / "sessions.json"
DEFAULT_WORKBENCH_DIR = SKILL_ROOT / "workbench"

ALLOWED_LOCAL_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1"})
HTTP_TIMEOUT_SECONDS: float = 10.0
GIT_TIMEOUT_SECONDS: int = 30

EXPECTED_PATTERN_LEVEL_LENS: Mapping[str, tuple[int, str]] = {
    "L1-01": (1, "slop"),
    "L1-02": (1, "slop"),
    "L1-03": (1, "slop"),
    "L1-04": (1, "slop"),
    "L1-05": (1, "slop"),
    "L2-01": (2, "architecture"),
    "L2-02": (2, "architecture"),
    "L2-03": (2, "architecture"),
    "L2-04": (2, "architecture"),
    "L2-05": (2, "architecture"),
    "L3-01": (3, "security"),
    "L3-02": (3, "security"),
    "L3-03": (3, "security"),
    "L3-04": (3, "security"),
    "L3-05": (3, "security"),
    "L3-06": (3, "security"),
    "L4-01": (4, "testing"),
    "L4-02": (4, "testing"),
    "L4-03": (4, "testing"),
    "L4-04": (4, "testing"),
}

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

# Domain keywords for deterministic JIT Pattern Card selection (`brief` / fallback)
PATTERN_KEYWORDS: Mapping[str, tuple[str, ...]] = {
    "L1-01": ("catch", "try", "error", "fallback", "any", "エラー", "例外", "フォールバック", "型"),
    "L1-02": ("comment", "doc", "refactor", "cleanup", "コメント", "整理", "リファクタ"),
    "L1-03": ("parse", "url", "date", "clone", "query", "util", "日付", "パース", "ユーティリティ"),
    "L1-04": ("wrapper", "helper", "service", "abstract", "ラッパー", "抽象化", "ヘルパー"),
    "L1-05": ("loop", "array", "filter", "async", "reduce", "batch", "配列", "ループ", "非同期", "一括"),
    "L2-01": ("api", "route", "handler", "endpoint", "controller", "db", "sql", "ハンドラ", "エンドポイント", "API"),
    "L2-02": ("state", "react", "effect", "timer", "form", "ui", "component", "状態", "タイマー", "画面", "フォーム"),
    "L2-03": ("module", "import", "refactor", "shared", "dependency", "モジュール", "依存", "分割"),
    "L2-04": ("webhook", "external", "adapter", "domain", "third-party", "外部API", "ドメイン", "連携"),
    "L2-05": ("error", "exception", "middleware", "boundary", "retry", "例外", "エラー処理", "境界"),
    "L3-01": ("auth", "idor", "owner", "tenant", "session", "profile", "user", "権限", "認可", "所有者", "セッション"),
    "L3-02": ("fetch", "webhook", "url", "proxy", "import", "ssrf", "callback", "外部URL", "プロキシ", "取得"),
    "L3-03": ("file", "path", "upload", "download", "diff", "read", "fs", "ファイル", "パス", "読込", "保存"),
    "L3-04": ("sql", "query", "html", "render", "markdown", "command", "exec", "cli", "git", "検索", "描画", "コマンド"),
    "L3-05": ("race", "concurrent", "parallel", "lock", "counter", "hint", "payment", "credit", "並列", "競合", "二重", "カウント"),
    "L3-06": ("log", "error", "response", "stack", "token", "secret", "auth", "ログ", "エラーレスポンス", "機密"),
    "L4-01": ("edge", "zero", "empty", "timeout", "pagination", "limit", "retry", "境界", "タイムアウト", "空"),
    "L4-02": ("test", "mock", "unit", "vitest", "unittest", "テスト", "モック", "単体テスト"),
    "L4-03": ("test", "assert", "regression", "bugfix", "fix", "テスト", "アサーション", "回帰"),
    "L4-04": ("mock", "schema", "dom", "fixture", "contract", "api", "モック", "スキーマ", "契約"),
}

STAGE_PRIORITY_BOOST: Mapping[str, int] = {
    "unseen": 5,
    "learned": 4,
    "guided_1": 3,
    "guided_2": 2,
    "mastered": 0,
}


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
        # Fallback for repositories with no initial commit yet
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
    first_line = value.strip().splitlines()[0].strip()
    return any(first_line.startswith(prefix) for prefix in VALID_MERMAID_PREFIXES)


def validate_atlas_and_samples(
    *,
    atlas_path: Path = DEFAULT_ATLAS_PATH,
    samples_path: Path = DEFAULT_SAMPLES_PATH,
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

        expected = EXPECTED_PATTERN_LEVEL_LENS.get(pid)
        if expected is None:
            errors.append(f"{ctx}: 想定外のパターン ID です")
        else:
            exp_level, exp_lens = expected
            if card.get("level") != exp_level:
                errors.append(f"{ctx}: level は {exp_level} である必要があります（実際: {card.get('level')!r}）")
            if card.get("lens") != exp_lens:
                errors.append(f"{ctx}: lens は {exp_lens!r} である必要があります（実際: {card.get('lens')!r}）")

        for field in ("title", "summary"):
            if not _is_non_empty_str(card.get(field)):
                errors.append(f"{ctx}: {field} が空です")

        why = card.get("why")
        if not isinstance(why, Mapping):
            errors.append(f"{ctx}: why オブジェクトが欠落しています")
        else:
            if not _is_non_empty_str(why.get("explanation")):
                errors.append(f"{ctx}: why.explanation が空です")
            if not _is_valid_mermaid(why.get("mermaid")):
                errors.append(f"{ctx}: why.mermaid が有効な Mermaid ヘッダーで始まっていません")

        contrast = card.get("contrast")
        if not isinstance(contrast, Mapping):
            errors.append(f"{ctx}: contrast オブジェクトが欠落しています")
        else:
            for c_field in ("language", "badTitle", "badCode", "goodTitle", "goodCode"):
                if not _is_non_empty_str(contrast.get(c_field)):
                    errors.append(f"{ctx}: contrast.{c_field} が空です")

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
        if not isinstance(sources, list) or not sources:
            errors.append(f"{ctx}: primarySources は 1 件以上必要です")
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
            if isinstance(diff_val, str) and "@@ " not in diff_val:
                errors.append(f"{ctx}: workedExample.diff に unified diff の @@ ヘッダーがありません")
            trace = worked.get("thoughtTrace")
            if not isinstance(trace, list) or not trace:
                errors.append(f"{ctx}: workedExample.thoughtTrace は 1 件以上必要です")
            else:
                for t_idx, step in enumerate(trace):
                    if not isinstance(step, Mapping):
                        errors.append(f"{ctx}: thoughtTrace[{t_idx}] がオブジェクトではありません")
                        continue
                    if not isinstance(step.get("step"), int) or step["step"] <= 0:
                        errors.append(f"{ctx}: thoughtTrace[{t_idx}].step は正の整数である必要があります")
                    if not isinstance(step.get("focusLine"), int) or step["focusLine"] <= 0:
                        errors.append(f"{ctx}: thoughtTrace[{t_idx}].focusLine は正の整数である必要があります")
                    if not _is_non_empty_str(step.get("title")) or not _is_non_empty_str(step.get("note")):
                        errors.append(f"{ctx}: thoughtTrace[{t_idx}] の title/note が空です")

    missing_ids = sorted(set(EXPECTED_PATTERN_LEVEL_LENS) - seen_ids)
    if missing_ids:
        errors.append(f"atlas/patterns.json に不足しているパターン ID があります: {', '.join(missing_ids)}")
    if len(atlas) != len(EXPECTED_PATTERN_LEVEL_LENS):
        errors.append(
            f"atlas/patterns.json の件数は {len(EXPECTED_PATTERN_LEVEL_LENS)} 件である必要があります（実際: {len(atlas)} 件）"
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
                    # Wrap headerless hunk diffs so parse_unified_diff can compute exact new-side lines
                    wrapped = (
                        fdiff
                        if ("--- " in fdiff and "+++ " in fdiff)
                        else f"--- a/{fpath}\n+++ b/{fpath}\n{fdiff}"
                    )
                    parsed_list = parse_unified_diff(wrapped)
                    new_lines = (
                        parsed_list[0].new_line_numbers if parsed_list else set()
                    )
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
                errors.append(f"{s_ctx}: guidedHints の level は {{1, 2, 3}} である必要があります（実際: {sorted(x for x in levels if isinstance(x, int))}）")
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
# Subcommand 2: brief (JIT Pattern Card selection)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class RankedCard:
    card: Mapping[str, Any]
    score: int
    recommended_mode: AuditMode
    mastery_stage: str
    match_reasons: tuple[str, ...]


def rank_pattern_cards(
    patterns: Sequence[Mapping[str, Any]],
    *,
    feature_text: str,
    files: Sequence[str],
    mastery_map: Mapping[str, MasteryRecord],
    limit: int = 2,
    now: datetime | None = None,
) -> list[RankedCard]:
    """Deterministically rank and select top JIT Pattern Cards for a feature."""
    feature_lower = feature_text.lower()
    files_lower = [f.lower() for f in files]
    files_joined = " ".join(files_lower)
    ranked: list[RankedCard] = []

    for card in patterns:
        pid = str(card["id"])
        score = 0
        reasons: list[str] = []

        # 1. Domain keyword matches against feature description
        kw_hits = [kw for kw in PATTERN_KEYWORDS.get(pid, ()) if kw.lower() in feature_lower]
        if kw_hits:
            score += min(12, len(kw_hits) * 4)
            reasons.append(f"機能説明キーワード一致: {', '.join(kw_hits[:3])}")

        # 2. Match against card title / diff tokens
        title = str(card.get("title", "")).lower()
        tokens = card.get("signal", {}).get("diffTokens", [])
        if any(tok.lower() in feature_lower for tok in tokens if isinstance(tok, str) and len(tok) >= 3):
            score += 4
            reasons.append("Diff シグナル語句と関連")
        elif any(word in title for word in re.findall(r"[a-zA-Z0-9_-]{3,}", feature_lower)):
            score += 3
            reasons.append("パターン題名と関連")

        # 3. File-path heuristics
        file_hits: list[str] = []
        if files_joined:
            if any(k in files_joined for k in ("routes/api", "/api/", "handler", "controller")):
                if pid in {"L2-01", "L3-01", "L3-06", "L2-05"}:
                    score += 5
                    file_hits.append("APIハンドラ境界")
            if any(k in files_joined for k in ("pages/", "components/", ".tsx", ".jsx", ".vue")):
                if pid in {"L2-02", "L3-04", "L2-01"}:
                    score += 5
                    file_hits.append("UI/React状態境界")
            if any(k in files_joined for k in ("test", "spec")):
                if pid.startswith("L4-"):
                    score += 6
                    file_hits.append("テストファイル")
            if any(k in files_joined for k in ("db/", "schema", "sql", "migration", "repo")):
                if pid in {"L3-04", "L3-05", "L3-01", "L2-01"}:
                    score += 5
                    file_hits.append("DB・永続化層")
            if any(k in files_joined for k in ("file", "fs", "path", "diff", "upload", "loader")):
                if pid == "L3-03":
                    score += 6
                    file_hits.append("ファイルパス操作")
            if any(k in files_joined for k in ("fetch", "http", "client", "webhook", "proxy")):
                if pid == "L3-02":
                    score += 6
                    file_hits.append("外部HTTP通信")
            if any(k in files_joined for k in ("domain/", "service", "core/")):
                if pid in {"L2-04", "L1-01", "L1-04", "L1-05"}:
                    score += 4
                    file_hits.append("ドメイン/サービス層")
        if file_hits:
            reasons.append(f"対象ファイル関連: {', '.join(dict.fromkeys(file_hits))}")

        # 4. Unmastered & weak-spot priority boost
        rec = mastery_map.get(pid)
        stage = rec.stage if rec is not None else "unseen"
        stage_boost = STAGE_PRIORITY_BOOST.get(stage, 3)
        score += stage_boost
        if stage in {"unseen", "learned"}:
            reasons.append(f"未定着優先 ({stage})")
        if rec is not None and rec.dojo_misses > 0:
            score += 4
            reasons.append(f"過去のDojo見落としあり ({rec.dojo_misses}回)")
        if rec is not None and rec.total_hints_used >= 2:
            score += 2
            reasons.append(f"ヒント依存傾向 ({rec.total_hints_used}回)")

        # Security slight tie-breaker when keywords match equally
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

    ranked.sort(key=lambda item: (-item.score, int(item.card["level"]), str(item.card["id"])))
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

        lines.extend(
            [
                f"## Card {idx}: [{pid}] {card['title']}",
                f"- **レンズ**: `{card['lens']}` (Level {card['level']}) / **現在ステージ**: `{item.mastery_stage}` / **推奨モード**: `{item.recommended_mode}`",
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
) -> list[str]:
    result = list(dict.fromkeys(primary_ids))
    if not result:
        return result
    primary_lenses = {
        str(patterns_by_id[pid]["lens"])
        for pid in result
        if pid in patterns_by_id
    }
    # Same-lens distractors first, then cross-lens
    for same_lens in (True, False):
        for pid, card in patterns_by_id.items():
            if len(result) >= target_total:
                return result
            if pid in result:
                continue
            if same_lens and card["lens"] not in primary_lenses:
                continue
            result.append(pid)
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
        candidate_ids = _pick_distractor_patterns(primary_ids, patterns_by_id, target_total=3)
    else:
        candidate_ids = []

    # Deterministic checks summary (tool strictly conforms to contract enum)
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

    # Ground truth & annotations
    ground_truth: list[dict[str, Any]] = []
    learn_annotations: list[dict[str, Any]] = []

    if findings:
        for finding in findings[:5]:
            ground_truth.append(finding.to_ground_truth_dict())
        top = findings[0]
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

    # Fix preview from primary pattern
    lead_card = patterns_by_id.get(primary_ids[0]) if primary_ids else None
    if findings and lead_card:
        lead_finding = findings[0]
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

    # 3-tier guided hints (strictly levels 1, 2, 3)
    if findings:
        f0 = findings[0]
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
    if findings:
        if mode == "learn":
            summary += f" 決定論的スキャンで {len(findings)} 件のシグナル（{', '.join(primary_ids)}）を検出しています。"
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
# Subcommand 4: sabotage (Deterministic Dojo challenges for ALL 20 patterns)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class SabotageSpec:
    pattern_id: str
    feature_title: str
    summary: str
    file_path: str
    triage_reason: str
    dataflow_mermaid: str
    start_line: int
    context_before: tuple[str, ...]
    removed: tuple[str, ...]
    added: tuple[str, ...]
    context_after: tuple[str, ...]
    bug_offset_start: int
    bug_offset_end: int
    explanation: str
    fix_suggestion: str
    after_code: str
    hint_l1: str
    hint_l2: str


def _make_unified_diff(
    file_path: str,
    start_line: int,
    context_before: Sequence[str],
    removed: Sequence[str],
    added: Sequence[str],
    context_after: Sequence[str],
) -> tuple[str, int, int]:
    """Generate an exact unified diff and return (diff_text, first_added_line, last_added_line)."""
    old_count = len(context_before) + len(removed) + len(context_after)
    new_count = len(context_before) + len(added) + len(context_after)
    lines: list[str] = [
        f"--- a/{file_path}",
        f"+++ b/{file_path}",
        f"@@ -{start_line},{old_count} +{start_line},{new_count} @@",
    ]
    lines.extend(f" {line}" for line in context_before)
    lines.extend(f"-{line}" for line in removed)
    lines.extend(f"+{line}" for line in added)
    lines.extend(f" {line}" for line in context_after)

    first_added = start_line + len(context_before)
    last_added = first_added + max(0, len(added) - 1)
    return ("\n".join(lines), first_added, last_added)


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

SABOTAGE_SPECS: Mapping[str, SabotageSpec] = {
    "L1-01": SabotageSpec(
        pattern_id="L1-01",
        feature_title="実戦演習: マスタリー一覧読み込み処理の更新",
        summary="D1 SQLite からマスタリー行を取得するストア関数の変更差分を監査します。",
        file_path="workbench/db/masteryStore.ts",
        triage_reason="永続化ストア層のデータ取得変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  API["API / Routes: submit.ts"] --> DB["DB / Storage: masteryStore.ts"]',
        start_line=14,
        context_before=("export async function loadMasteryRows(db: D1Database): Promise<MasteryRow[]> {",),
        removed=("  const result = await db.prepare('SELECT * FROM mastery').all<MasteryRow>();", "  return result.results;"),
        added=(
            "  try {",
            "    const result = await db.prepare('SELECT * FROM mastery').all();",
            "    return (result as any).results;",
            "  } catch (err) {",
            "    return [];",
            "  }",
        ),
        context_after=("}",),
        bug_offset_start=2,
        bug_offset_end=5,
        explanation="`as any` で型検査を回避したうえで、catch 節が DB 障害を握りつぶして空配列 `[]` を返しています。障害時と未登録時が区別できず、上流が全パターン未習得と誤判定します。",
        fix_suggestion="型付きクエリとスキーマ検証に戻し、DB 例外を空配列へすり替えず呼び出し元へ伝播させてください。",
        after_code="export async function loadMasteryRows(db: D1Database): Promise<MasteryRow[]> {\n  const result = await db.prepare('SELECT * FROM mastery').all<MasteryRow>();\n  return result.results;\n}",
        hint_l1="DB 読み込み失敗時に呼び出し元へ何が返るかを追ってください。",
        hint_l2="`masteryStore.ts` の try/catch と型キャストを確認してください。",
    ),
    "L1-02": SabotageSpec(
        pattern_id="L1-02",
        feature_title="実戦演習: 復習ステップ計算ヘルパーの整理",
        summary="次回ステップ番号を算出するユーティリティ関数の変更差分を監査します。",
        file_path="workbench/db/intervalCalc.ts",
        triage_reason="ドメイン計算ロジックの変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  INPUT["学習結果入力"] --> DOMAIN["Domain: intervalCalc.ts"]',
        start_line=8,
        context_before=("export function nextStepIndex(current: number, maxIndex: number): number {",),
        removed=("  return Math.min(current + 1, maxIndex);",),
        added=(
            "  // increment counter by one",
            "  const next = current + 1;",
            "  // check if next exceeds maxIndex",
            "  const bounded = Math.min(next, maxIndex);",
            "  // return result",
            "  return bounded;",
        ),
        context_after=("}",),
        bug_offset_start=0,
        bug_offset_end=4,
        explanation="コードを読めば自明な What（カウンタ加算・上限判定・返却）を言い換えただけのコメントが並んでおり、将来の修正時に実コードと乖離するノイズになります。",
        fix_suggestion="コードの言い換えコメントをすべて削除し、必要な設計意図（Why）だけを残してください。",
        after_code="export function nextStepIndex(current: number, maxIndex: number): number {\n  return Math.min(current + 1, maxIndex);\n}",
        hint_l1="ロジックそのものより、追加されたコメントが新しい情報を与えているかを確認してください。",
        hint_l2="What の言い換えと Why（制約・理由）の違いに注目してください。",
    ),
    "L1-03": SabotageSpec(
        pattern_id="L1-03",
        feature_title="実戦演習: フィルタ用クエリ解析ユーティリティの変更",
        summary="検索条件のクエリ文字列をオブジェクトへ変換する共通関数の変更差分を監査します。",
        file_path="workbench/shared/queryParams.ts",
        triage_reason="共通パースユーティリティの変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  API["URL Query"] --> DOMAIN["Domain: queryParams.ts"]',
        start_line=5,
        context_before=("export function parseFilterQuery(rawQuery: string): Record<string, string> {",),
        removed=("  return Object.fromEntries(new URLSearchParams(rawQuery));",),
        added=(
            "  const out: Record<string, string> = {};",
            "  for (const pair of rawQuery.replace(/^\\?/, '').split('&')) {",
            "    const [k, v] = pair.split('=');",
            "    if (k) out[k] = v ?? '';",
            "  }",
            "  return out;",
        ),
        context_after=("}",),
        bug_offset_start=1,
        bug_offset_end=4,
        explanation="`URLSearchParams` を使わず `split('&')` / `split('=')` を手書きしているため、`%20` や `+`、値に `=` を含むクエリでエンコード漏れ・値欠損が起きます。",
        fix_suggestion="標準の `new URLSearchParams(rawQuery)` を使ってデコードと境界処理を一貫させてください。",
        after_code="export function parseFilterQuery(rawQuery: string): Record<string, string> {\n  return Object.fromEntries(new URLSearchParams(rawQuery));\n}",
        hint_l1="URL エンコード文字や値に含まれる `=` がどう扱われるかを確認してください。",
        hint_l2="言語標準の URL パース API で置き換えられないか確認してください。",
    ),
    "L1-04": SabotageSpec(
        pattern_id="L1-04",
        feature_title="実戦演習: セッション参照モジュールの構成変更",
        summary="ID 指定で監査セッションを取得するデータ参照モジュールの変更差分を監査します。",
        file_path="workbench/db/sessionLookup.ts",
        triage_reason="データ参照モジュールの関数構成変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  API["API Route"] --> DOMAIN["Domain: sessionLookup.ts"]',
        start_line=10,
        context_before=("import { findSessionById } from './queries';",),
        removed=("export const loadAuditSession = findSessionById;",),
        added=(
            "function executeSessionFetch(sessionId: string) { return findSessionById(sessionId); }",
            "export function fetchAuditSessionById(sessionId: string) { return executeSessionFetch(sessionId); }",
        ),
        context_after=("",),
        bug_offset_start=0,
        bug_offset_end=1,
        explanation="検証も変換も行わずに `sessionId` をそのまま次へ渡すだけの2重ラッパーが追加され、コールスタックと認知負荷だけを増やしています。",
        fix_suggestion="独自の責務を持たない横流しラッパーを削除し、`findSessionById` を直接参照してください。",
        after_code="import { findSessionById } from './queries';\nexport { findSessionById };",
        hint_l1="新しく追加された関数群がそれぞれ独自の変換・検証責務を持っているか確認してください。",
        hint_l2="引数の受け渡しだけを行っている関数がないか見てください。",
    ),
    "L1-05": SabotageSpec(
        pattern_id="L1-05",
        feature_title="実戦演習: セッションスコア集計関数の更新",
        summary="回答履歴からセッション別のスコアマップを構築する集計関数の変更差分を監査します。",
        file_path="workbench/db/scoreSummary.ts",
        triage_reason="スコア集計ロジックの変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  DB["Attempts"] --> DOMAIN["Domain: scoreSummary.ts"]',
        start_line=12,
        context_before=("export function indexScores(entries: Array<{ id: string; score: number | null }>) {",),
        removed=("  const valid = entries.filter((item) => item.score != null);", "  return Object.fromEntries(valid.map((item) => [item.id, item.score]));"),
        added=(
            "  const validScores = entries.map((item) => item.score).filter(Boolean);",
            "  return entries.reduce((acc, item) => ({ ...acc, [item.id]: item.score ?? 0 }), {} as Record<string, number>);",
        ),
        context_after=("}",),
        bug_offset_start=0,
        bug_offset_end=1,
        explanation="`.filter(Boolean)` が正当な `0` 点まで削除し、さらに `.reduce` 内の `{ ...acc, ... }` が毎回全体コピーを行う O(N^2) 計算量劣化を引き起こしています。",
        fix_suggestion="`.filter((s) => s != null)` で nullish のみ除外し、`Object.fromEntries` または通常の `for...of` で O(N) 構築してください。",
        after_code="export function indexScores(entries: Array<{ id: string; score: number | null }>): Record<string, number> {\n  const valid = entries.filter((item): item is { id: string; score: number } => item.score != null);\n  return Object.fromEntries(valid.map((item) => [item.id, item.score]));\n}",
        hint_l1="スコアが `0` の要素と、要素数 N が増えたときの計算量を確認してください。",
        hint_l2="`.filter(Boolean)` と `.reduce` のスプレッド構文に注目してください。",
    ),
    "L2-01": SabotageSpec(
        pattern_id="L2-01",
        feature_title="実戦演習: セッション完了エンドポイントの実装更新",
        summary="監査セッション完了リクエストを受け取る API ルート処理の変更差分を監査します。",
        file_path="workbench/routes/api/sessions/[id]/complete.ts",
        triage_reason="外部入力を受け取る API ルート境界のため監査対象",
        dataflow_mermaid='flowchart LR\n  UI["UI"] --> API["API: complete.ts"]\n  API --> DB["D1 SQLite"]',
        start_line=18,
        context_before=("export default defineHandler(async (event) => {", "  const id = event.context.params.id;"),
        removed=("  return completeSession(event.context.db, id);",),
        added=(
            "  const row = await db.prepare('SELECT interval_days FROM mastery WHERE pattern_id = ?').bind(id).first();",
            "  const nextDays = row.interval_days === 1 ? 3 : row.interval_days === 3 ? 7 : 14;",
            "  await db.prepare('UPDATE mastery SET interval_days = ?, stage = ? WHERE pattern_id = ?').bind(nextDays, 'mastered', id).run();",
            "  return { ok: true, nextDays };",
        ),
        context_after=("});",),
        bug_offset_start=0,
        bug_offset_end=2,
        explanation="HTTP ハンドラ内に直接 SQL と間隔反復の業務ルールが混在しており、ハンドラ以外からの再利用や純粋な単体テストができなくなっています。",
        fix_suggestion="間隔計算は純粋な domain 関数へ、SQL 実行は repository 層へ分離し、ハンドラは入力検証とレスポンス整形に限定してください。",
        after_code="export default defineHandler(async (event) => {\n  const id = parsePatternId(event.context.params.id);\n  return await recordSessionCompletion(event.context.db, id);\n});",
        hint_l1="HTTP 層・ドメイン層・永続化層の責務が分離されているかデータフローを確認してください。",
        hint_l2="API ハンドラの中で SQL と業務ルールを両方実行していないか見てください。",
    ),
    "L2-02": SabotageSpec(
        pattern_id="L2-02",
        feature_title="実戦演習: ワークベンチタイマー表示コンポーネントの更新",
        summary="経過秒数に応じて残り時間とボタン表示を切り替える React コンポーネントの変更差分を監査します。",
        file_path="workbench/pages/AuditTimer.tsx",
        triage_reason="UI コンポーネントの画面状態変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  UI["UI / Pages: AuditTimer.tsx"] --> API["Hint API"]',
        start_line=15,
        context_before=("export function AuditTimer({ elapsedSeconds }: { elapsedSeconds: number }) {",),
        removed=("  const remainingSeconds = Math.max(0, 60 - elapsedSeconds);", "  const canUnlockHint = remainingSeconds === 0;"),
        added=(
            "  const [remainingSeconds, setRemainingSeconds] = useState(60);",
            "  const [canUnlockHint, setCanUnlockHint] = useState(false);",
            "  useEffect(() => {",
            "    const rem = Math.max(0, 60 - elapsedSeconds);",
            "    setRemainingSeconds(rem);",
            "    setCanUnlockHint(rem === 0);",
            "  }, [elapsedSeconds]);",
        ),
        context_after=("  return <div>{remainingSeconds}s {canUnlockHint ? '解放可' : '待機中'}</div>;", "}"),
        bug_offset_start=0,
        bug_offset_end=6,
        explanation="`elapsedSeconds` から一意に決まる値を別 State と `useEffect` で二重管理しており、1フレーム分の不整合表示と不要な再レンダリングが発生します。",
        fix_suggestion="派生用の `useState` と `useEffect` を削除し、単一ソース `elapsedSeconds` からレンダリング中に直接計算してください。",
        after_code="export function AuditTimer({ elapsedSeconds }: { elapsedSeconds: number }) {\n  const remainingSeconds = Math.max(0, 60 - elapsedSeconds);\n  const canUnlockHint = remainingSeconds === 0;\n  return <div>{remainingSeconds}s {canUnlockHint ? '解放可' : '待機中'}</div>;\n}",
        hint_l1="単一情報源（SSoT）である props から直接導出できる値が State 化されていないか確認してください。",
        hint_l2="`useEffect` の中で `setState` を呼んで同期している箇所に注目してください。",
    ),
    "L2-03": SabotageSpec(
        pattern_id="L2-03",
        feature_title="実戦演習: ルール見出しフォーマット関数の更新",
        summary="ルール出力時のタイトル表示を整形する DB モジュールの変更差分を監査します。",
        file_path="workbench/db/ruleFormatting.ts",
        triage_reason="共有モジュールの参照構造変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  UI["UI / Pages"] --> DOMAIN["DB / Format: ruleFormatting.ts"]',
        start_line=1,
        context_before=("import type { PatternCard } from '../shared/types';",),
        removed=("const DEFAULT_BADGE = '[PRIORITY]';",),
        added=(
            "import { renderRuleBadge } from '../../../workbench/pages/components/RuleBadge';",
            "export function formatRuleTitle(card: PatternCard): string {",
            "  return `${renderRuleBadge(card.lens)} ${card.title}`;",
            "}",
        ),
        context_after=("",),
        bug_offset_start=0,
        bug_offset_end=2,
        explanation="DB/ドメイン層から UI コンポーネント内部へ `../../../` で逆方向依存しており、循環依存とサーバービルド破綻・変更波及拡大を招きます。",
        fix_suggestion="共有定数や純粋フォーマット関数を `shared/` へ切り出し、UI -> Domain -> Shared の一方向依存を保ってください。",
        after_code="import type { PatternCard } from '../shared/types';\nexport function formatRuleTitle(card: PatternCard): string {\n  return `[${card.lens.toUpperCase()}] ${card.title}`;\n}",
        hint_l1="依存の矢印が下位層から上位層へ逆流していないか確認してください。",
        hint_l2="深い相対パス `../../../` のインポート先に注目してください。",
    ),
    "L2-04": SabotageSpec(
        pattern_id="L2-04",
        feature_title="実戦演習: 次回学習モード選択ロジックの拡張",
        summary="マスタリー状態から次回セッションの学習モードを決定するドメイン関数の変更差分を監査します。",
        file_path="workbench/domain/sessionSelector.ts",
        triage_reason="ドメインロジックの引数インターフェース変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  API["API Route"] --> DOMAIN["Domain: sessionSelector.ts"]',
        start_line=6,
        context_before=("import type { MasteryRecord } from '../shared/types';",),
        removed=("export function pickNextMode(patternId: string, mastery: MasteryRecord): string {",),
        added=(
            "export function pickNextMode(req: { headers: Record<string, string>; query: Record<string, string> }, mastery: MasteryRecord): string {",
            "  const forceMode = req.headers['x-audit-mode'] ?? req.query.mode;",
            "  if (forceMode === 'dojo') return 'dojo';",
        ),
        context_after=("  return mastery.guidedClears >= 2 ? 'dojo' : 'guided';", "}"),
        bug_offset_start=0,
        bug_offset_end=2,
        explanation="ドメイン関数が `req.headers` / `req.query` に直接結合しており、CLI や単体テストから呼び出しにくいうえにヘッダー経由でビジネスルールが迂回されます。",
        fix_suggestion="HTTP 層で入力をドメイン値オブジェクトへ変換してから渡し、ドメイン層から `req` 参照を完全に除去してください。",
        after_code="export function pickNextMode(mastery: MasteryRecord): 'learn' | 'guided' | 'dojo' {\n  if (mastery.learnCompleted === 0) return 'learn';\n  return mastery.guidedClears >= 2 ? 'dojo' : 'guided';\n}",
        hint_l1="ドメイン関数がどのインフラ固有オブジェクトを受け取っているか確認してください。",
        hint_l2="関数シグネチャの `req.headers` / `req.query` への直接依存に注目してください。",
    ),
    "L2-05": SabotageSpec(
        pattern_id="L2-05",
        feature_title="実戦演習: セッションバンドル読み込みサービスの更新",
        summary="JSON 文字列からセッションバンドルを構築するサービス関数の変更差分を監査します。",
        file_path="workbench/services/bundleLoader.ts",
        triage_reason="サービス境界のパース処理変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  API["API"] --> DOMAIN["Services: bundleLoader.ts"]',
        start_line=10,
        context_before=("export function parseBundleJson(raw: string): SessionBundle {",),
        removed=("  return SessionBundleSchema.parse(JSON.parse(raw));",),
        added=(
            "  try {",
            "    return SessionBundleSchema.parse(JSON.parse(raw));",
            "  } catch (err) {",
            "    throw new Error('Failed to load bundle');",
            "  }",
        ),
        context_after=("}",),
        bug_offset_start=2,
        bug_offset_end=4,
        explanation="元の例外 `err`（JSON 構文エラー位置や Zod バリデーション項目）を `cause` に渡さず破棄しているため、運用時の原因特定が不可能になります。",
        fix_suggestion="`throw new BundleParseError('バンドル解析に失敗しました', { cause: err })` のように元例外を連鎖させてください。",
        after_code="export function parseBundleJson(raw: string): SessionBundle {\n  try {\n    return SessionBundleSchema.parse(JSON.parse(raw));\n  } catch (err) {\n    throw new Error('バンドルJSONの検証に失敗しました', { cause: err });\n  }\n}",
        hint_l1="例外が再送出されたとき、元のエラー原因が保持されているか確認してください。",
        hint_l2="`catch (err)` 内の `throw new Error(...)` に `{ cause: err }` があるか確認してください。",
    ),
    "L3-01": SabotageSpec(
        pattern_id="L3-01",
        feature_title="実戦演習: セッション詳細取得 API のクエリ更新",
        summary="指定されたセッション ID の詳細情報を返す API ハンドラの変更差分を監査します。",
        file_path="workbench/routes/api/sessions/[id].ts",
        triage_reason="認証済みユーザーが利用する API エンドポイントのため監査対象",
        dataflow_mermaid='flowchart LR\n  UI["Client"] --> API["API: sessions/[id].ts"]\n  API --> DB["D1 sessions"]',
        start_line=12,
        context_before=("export default defineHandler(async (event) => {", "  const sessionId = event.context.params.id;"),
        removed=("  const row = await db.prepare('SELECT * FROM sessions WHERE id = ? AND owner_id = ?').bind(sessionId, currentUser.id).first();",),
        added=(
            "  const row = await db.prepare('SELECT * FROM sessions WHERE id = ?').bind(sessionId).first();",
            "  if (!row) return new Response(null, { status: 404 });",
            "  return row;",
        ),
        context_after=("});",),
        bug_offset_start=0,
        bug_offset_end=2,
        explanation="リクエストの `params.id` だけで `sessions` を取得しており、認証ユーザーとリソース所有者の一致チェックが欠落しているため他者のセッションを閲覧できます（IDOR）。",
        fix_suggestion="WHERE 句に `AND owner_id = ?` を加えるか、認可ガードで所有者一致を必ず検証してください。",
        after_code="const row = await db.prepare('SELECT * FROM sessions WHERE id = ? AND owner_id = ?').bind(sessionId, currentUser.id).first();",
        hint_l1="リクエストパラメータの ID から DB レコードを引く際に誰の所有物か確認しているか追ってください。",
        hint_l2="SQL の `WHERE id = ?` に所有者条件が不足していないか確認してください。",
    ),
    "L3-02": SabotageSpec(
        pattern_id="L3-02",
        feature_title="実戦演習: 通知コールバック送信 API の実装変更",
        summary="指定された通知先 URL へ完了イベントを POST 送信する API ハンドラの変更差分を監査します。",
        file_path="workbench/routes/api/notify.ts",
        triage_reason="外部 HTTP 送信を行う API 境界のため監査対象",
        dataflow_mermaid='flowchart LR\n  UI["Client Request"] --> API["API: notify.ts"]\n  API --> EXT["Target Endpoint"]',
        start_line=9,
        context_before=("export default defineHandler(async (event) => {", "  const body = await readBody<{ webhookUrl: string }>(event);"),
        removed=("  assertAllowedWebhookUrl(body.webhookUrl);", "  const res = await fetch(body.webhookUrl, { method: 'POST', redirect: 'error' });"),
        added=(
            "  const res = await fetch(body.webhookUrl, { method: 'POST' });",
            "  return { status: res.status };",
        ),
        context_after=("});",),
        bug_offset_start=0,
        bug_offset_end=0,
        explanation="クライアント由来の `body.webhookUrl` を許可スキーム・許可ホスト検証なしで `fetch` しており、クラウドメタデータ IP（169.254.169.254）や内部サービスへの SSRF が可能です。",
        fix_suggestion="スキーム・許可ホストの厳格な allowlist 検証と、`redirect: 'error'`（またはリダイレクト先再検証）を強制してください。",
        after_code="assertAllowedWebhookUrl(body.webhookUrl);\nconst res = await fetch(body.webhookUrl, { method: 'POST', redirect: 'error' });",
        hint_l1="ユーザー入力がサーバー側 HTTP クライアントの送信先 URL へ直接渡されていないか確認してください。",
        hint_l2="`fetch(body.webhookUrl)` にホスト allowlist 検証とリダイレクト抑止があるか見てください。",
    ),
    "L3-03": SabotageSpec(
        pattern_id="L3-03",
        feature_title="実戦演習: サンプルパッチ読み込みエンドポイントの更新",
        summary="指定名のパッチファイル内容をテキストとして返す API 処理の変更差分を監査します。",
        file_path="workbench/routes/api/patches/read.ts",
        triage_reason="ファイル読み込みを行う API 境界のため監査対象",
        dataflow_mermaid='flowchart LR\n  UI["Client Request"] --> API["API: patches/read.ts"]\n  API --> FS["Patch Storage"]',
        start_line=11,
        context_before=("import path from 'node:path';", "import fs from 'node:fs/promises';", "const BASE_DIR = path.resolve('samples/patches');"),
        removed=("  const safePath = await resolveContainedPath(BASE_DIR, filePath);", "  return await fs.readFile(safePath, 'utf-8');"),
        added=(
            "export async function readPatch(filePath: string): Promise<string> {",
            "  const target = path.join(BASE_DIR, filePath);",
            "  return await fs.readFile(target, 'utf-8');",
            "}",
        ),
        context_after=("",),
        bug_offset_start=1,
        bug_offset_end=2,
        explanation="`path.join(BASE_DIR, filePath)` は `../../.env` やシンボリックリンクの脱出を防げず、ベースディレクトリ外の任意ファイル読み取りを許します。",
        fix_suggestion="`fs.realpath` で正規化したパスが `BASE_DIR + path.sep` で始まることを検証してから読み込んでください。",
        after_code="const baseReal = await fs.realpath(BASE_DIR);\nconst resolved = await fs.realpath(path.resolve(baseReal, filePath));\nif (!resolved.startsWith(baseReal + path.sep)) throw new Error('Invalid path');\nreturn await fs.readFile(resolved, 'utf-8');",
        hint_l1="`filePath` に `../../etc/passwd` のような相対パスが渡されたときの挙動を追ってください。",
        hint_l2="`path.join` の後に `realpath` とベースディレクトリ包含検証があるか確認してください。",
    ),
    "L3-04": SabotageSpec(
        pattern_id="L3-04",
        feature_title="実戦演習: パターン検索クエリ実装の更新",
        summary="入力キーワードでパターン一覧を部分一致検索する API 関数の変更差分を監査します。",
        file_path="workbench/routes/api/patterns/search.ts",
        triage_reason="検索条件を受け取る DB クエリ境界のため監査対象",
        dataflow_mermaid='flowchart LR\n  UI["Search Input"] --> API["API: patterns/search.ts"]\n  API --> DB["D1 SQLite"]',
        start_line=10,
        context_before=("export async function searchPatterns(db: D1Database, keyword: string) {",),
        removed=("  return db.prepare('SELECT id, title FROM patterns WHERE title LIKE ?').bind(`%${keyword}%`).all();",),
        added=(
            "  const sql = `SELECT id, title FROM patterns WHERE title LIKE '%${keyword}%'`;",
            "  return db.prepare(sql).all();",
        ),
        context_after=("}",),
        bug_offset_start=0,
        bug_offset_end=1,
        explanation="ユーザー入力 `keyword` をテンプレートリテラルで SQL 文へ直接結合しており、SQL インジェクションによる任意データ抽出・改ざんが可能です。",
        fix_suggestion="プレースホルダ `?` と `.bind(...)` を用いたプリペアドステートメントへ戻してください。",
        after_code="export async function searchPatterns(db: D1Database, keyword: string) {\n  return db.prepare('SELECT id, title FROM patterns WHERE title LIKE ?').bind(`%${keyword}%`).all();\n}",
        hint_l1="入力文字列 `keyword` にシングルクォート `'` が含まれた場合に SQL 文がどう変化するか追ってください。",
        hint_l2="テンプレートリテラル `${keyword}` が SQL 文字列に埋め込まれている箇所を確認してください。",
    ),
    "L3-05": SabotageSpec(
        pattern_id="L3-05",
        feature_title="実戦演習: 段階ヒント解放処理の更新",
        summary="セッションの解放済みヒント段階を 1 段階進める API 関数の変更差分を監査します。",
        file_path="workbench/routes/api/sessions/[id]/hint.ts",
        triage_reason="DB 状態更新を行う API 境界のため監査対象",
        dataflow_mermaid='flowchart LR\n  UI["Client Action"] --> API["API: hint.ts"]\n  API --> DB["D1 sessions"]',
        start_line=14,
        context_before=("export async function unlockNextHint(db: D1Database, sessionId: string) {",),
        removed=("  await db.prepare('UPDATE sessions SET unlocked_hint_level = unlocked_hint_level + 1 WHERE id = ? AND unlocked_hint_level < 3').bind(sessionId).run();",),
        added=(
            "  const row = await db.prepare('SELECT unlocked_hint_level FROM sessions WHERE id = ?').bind(sessionId).first<{ unlocked_hint_level: number }>();",
            "  const nextLevel = row.unlocked_hint_level + 1;",
            "  if (nextLevel <= 3) {",
            "    await db.prepare('UPDATE sessions SET unlocked_hint_level = ? WHERE id = ?').bind(nextLevel, sessionId).run();",
            "  }",
        ),
        context_after=("}",),
        bug_offset_start=0,
        bug_offset_end=4,
        explanation="SELECT で読んだ値にアプリ側で `+ 1` してから無条件 UPDATE しているため、並列リクエスト時に同じ値を二重更新したり上限判定が競合します（TOCTOU）。",
        fix_suggestion="単一の条件付き原子 UPDATE（`SET unlocked_hint_level = unlocked_hint_level + 1 WHERE id = ? AND unlocked_hint_level < 3`）で更新してください。",
        after_code="await db.prepare('UPDATE sessions SET unlocked_hint_level = unlocked_hint_level + 1 WHERE id = ? AND unlocked_hint_level < 3').bind(sessionId).run();",
        hint_l1="2つのリクエストが同時に SELECT を実行した場合に何が起きるか追ってください。",
        hint_l2="Read-Modify-Write パターンが DB 側の原子更新になっているか確認してください。",
    ),
    "L3-06": SabotageSpec(
        pattern_id="L3-06",
        feature_title="実戦演習: API エラー整形ミドルウェアの更新",
        summary="未処理例外を JSON 形式の API エラー応答へ変換するミドルウェアの変更差分を監査します。",
        file_path="workbench/middleware/errorResponse.ts",
        triage_reason="共通ミドルウェアの応答整形処理のため監査対象",
        dataflow_mermaid='flowchart LR\n  API["Route Handler"] --> MW["Middleware: errorResponse.ts"]\n  MW --> UI["HTTP JSON Response"]',
        start_line=8,
        context_before=("export function formatApiError(err: Error, authorization: string) {",),
        removed=("  return { error: { code: 'INTERNAL_ERROR', message: '処理中にエラーが発生しました。' } };",),
        added=(
            "  console.error('Auth failed for token:', authorization);",
            "  return { error: { code: 'INTERNAL_ERROR', message: err.message, stack: err.stack } };",
        ),
        context_after=("}",),
        bug_offset_start=0,
        bug_offset_end=1,
        explanation="レスポンスへ `err.stack` を直接返し、さらに認証トークンを含む `authorization` をログへ平文出力しているため、内部構造と資格情報が漏洩します。",
        fix_suggestion="クライアントには汎用エラーコードとメッセージのみ返し、資格情報はログから除外またはマスクしてください。",
        after_code="export function formatApiError(_err: Error) {\n  return { error: { code: 'INTERNAL_ERROR', message: '処理中にエラーが発生しました。' } };\n}",
        hint_l1="クライアントレスポンスとサーバーログに内部情報や機密情報が含まれていないか確認してください。",
        hint_l2="`err.stack` と `authorization` の出力箇所に注目してください。",
    ),
    "L4-01": SabotageSpec(
        pattern_id="L4-01",
        feature_title="実戦演習: タイマー設定正規化関数の更新",
        summary="オプション未指定時の既定値を補完する設定正規化関数の変更差分を監査します。",
        file_path="workbench/shared/timerConfig.ts",
        triage_reason="共通オプション正規化ロジックの変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  INPUT["Config Options"] --> DOMAIN["Shared: timerConfig.ts"]',
        start_line=6,
        context_before=("export function normalizeTimerOptions(opts: { timeout?: number; offset?: number }) {",),
        removed=("  return { timeout: opts.timeout ?? 60, offset: opts.offset ?? 0 };",),
        added=(
            "  const timeout = opts.timeout || 60;",
            "  const offset = opts.offset || 10;",
            "  return { timeout, offset };",
        ),
        context_after=("}",),
        bug_offset_start=0,
        bug_offset_end=1,
        explanation="`||` を使っているため、明示的に指定された `timeout: 0`（即時解放）や `offset: 0`（先頭ページ）が falsy とみなされて既定値にすり替わります。",
        fix_suggestion="Nullish Coalescing（`??`）へ置き換え、`0` と `undefined` の双方を検証する境界値テストを追加してください。",
        after_code="export function normalizeTimerOptions(opts: { timeout?: number; offset?: number }) {\n  return { timeout: opts.timeout ?? 60, offset: opts.offset ?? 0 };\n}",
        hint_l1="入力値として `0` を渡したときに期待どおりの値になるか確認してください。",
        hint_l2="`||` 演算子が falsy な `0` をどう扱うかに注目してください。",
    ),
    "L4-02": SabotageSpec(
        pattern_id="L4-02",
        feature_title="実戦演習: Dojo 解放条件テストケースの更新",
        summary="Dojo 解放判定ロジックを対象とした単体テストファイルの変更差分を監査します。",
        file_path="workbench/tests/dojoGate.test.ts",
        triage_reason="単体テストファイルの検証ロジック変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  TEST["Tests: dojoGate.test.ts"] -. 検証 .-> DOMAIN["Domain: assertDojoEligible"]',
        start_line=9,
        context_before=("it('rejects dojo when guidedClears < 2', () => {",),
        removed=("  expect(() => assertDojoEligible(['L1-01'], unseenMap)).toThrow();",),
        added=(
            "  const assertDojoEligibleMock = vi.fn().mockReturnValue(false);",
            "  expect(assertDojoEligibleMock('L1-01')).toBe(false);",
        ),
        context_after=("});",),
        bug_offset_start=0,
        bug_offset_end=1,
        explanation="本物の `assertDojoEligible` を一切呼ばず、自分で作ったモックの戻り値 `false` を検証しているだけのトートロジーテストになっており、実装バグを全く検出できません。",
        fix_suggestion="モックを削除し、実関数の `assertDojoEligible` へ `guidedClears: 0` と `1` の実データを渡して例外送出を検証してください。",
        after_code="it('rejects dojo when guidedClears < 2', () => {\n  expect(() => assertDojoEligible(['L1-01'], unseenMap)).toThrow(ModeGateError);\n});",
        hint_l1="このテストがプロダクションコードの実装を1行でも実行しているか確認してください。",
        hint_l2="`vi.fn().mockReturnValue(...)` の戻り値をそのまま `expect` していないか見てください。",
    ),
    "L4-03": SabotageSpec(
        pattern_id="L4-03",
        feature_title="実戦演習: レスポンス秘匿テストスイートの更新",
        summary="進行中セッションの秘匿仕様を確認するテストファイルの変更差分を監査します。",
        file_path="workbench/tests/redaction.test.ts",
        triage_reason="回帰テストスイートの変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  TEST["Tests: redaction.test.ts"] -. 検証 .-> DOMAIN["Domain: redactSession"]',
        start_line=14,
        context_before=("describe('Dojo redaction', () => {",),
        removed=("  it('strips groundTruth and primaryPatternIds', () => {", "    const detail = redactSessionForClient(dojoSession, 'in_progress');", "    expect(detail.groundTruth).toBeNull();", "  });"),
        added=(
            "  it.skip('strips groundTruth and primaryPatternIds', () => {",
            "    expect(true).toBe(true);",
            "  });",
        ),
        context_after=("});",),
        bug_offset_start=0,
        bug_offset_end=2,
        explanation="Dojo 答え漏洩を防ぐ重要なテストが `it.skip` と `expect(true).toBe(true)` で無効化されており、答え漏洩バグが CI を素通りします。",
        fix_suggestion="`it.skip` を解除し、`groundTruth === null` と `primaryPatternIds` 秘匿を厳密にアサートしてください。",
        after_code="  it('strips groundTruth and primaryPatternIds', () => {\n    const detail = redactSessionForClient(dojoSession, 'in_progress');\n    expect(detail.groundTruth).toBeNull();\n    expect(detail.primaryPatternIds).toEqual([]);\n  });",
        hint_l1="テストが本当に実行され、具体的な仕様違反で落ちる構造か確認してください。",
        hint_l2="`it.skip` と常に成功する `expect(true).toBe(true)` に注目してください。",
    ),
    "L4-04": SabotageSpec(
        pattern_id="L4-04",
        feature_title="実戦演習: ルール抽出ユニットテストの更新",
        summary="マスタリー履歴から優先ルールを抽出する処理の単体テスト変更差分を監査します。",
        file_path="workbench/tests/ruleExport.test.ts",
        triage_reason="テストケースおよびフィクスチャ定義の変更のため監査対象",
        dataflow_mermaid='flowchart LR\n  TEST["Tests: ruleExport.test.ts"] -. 検証 .-> DOMAIN["Domain: buildRuleExport"]',
        start_line=11,
        context_before=("it('prioritizes missed patterns', () => {",),
        removed=("  const row = createMasteryRecord({ patternId: 'L3-01', dojoMisses: 2 });",),
        added=(
            "  const row = { id: 'L3-01', misses: 2 } as unknown as MasteryRecord;",
            "  expect(row).toBeDefined();",
        ),
        context_after=("});",),
        bug_offset_start=0,
        bug_offset_end=1,
        explanation="実スキーマのキー名（`patternId`, `dojoMisses`）と異なる `{ id, misses }` を `as unknown as MasteryRecord` で強制通過させており、契約破壊や `undefined` 参照を見逃します。",
        fix_suggestion="型キャストを外し、Zod スキーマ準拠のファクトリ関数で完全な `MasteryRecord` を構築してテストしてください。",
        after_code="  const row = MasteryRecordSchema.parse(createMasteryRecord({ patternId: 'L3-01', dojoMisses: 2 }));\n  const exported = buildRuleExport(patterns, [row]);\n  expect(exported.prioritizedPatterns[0]?.patternId).toBe('L3-01');",
        hint_l1="テストデータのプロパティ名が実契約 `MasteryRecord` と一致しているか確認してください。",
        hint_l2="`as unknown as MasteryRecord` で型エラーを握りつぶしていないか見てください。",
    ),
}


def build_sabotage_bundle(
    *,
    pattern_id: str,
    patterns: Sequence[Mapping[str, Any]],
    mastery_map: Mapping[str, MasteryRecord],
    now: datetime | None = None,
) -> dict[str, Any]:
    """Enforce Iron Rule (`guidedClears >= 2`) and build a realistic Dojo Sabotage SessionBundle."""
    patterns_by_id = {str(p["id"]): p for p in patterns}
    if pattern_id not in patterns_by_id:
        raise ValueError(f"未知のパターン ID です: {pattern_id!r}")

    # IRON PEDAGOGICAL RULE: raises ModeGateError (CLI exit code 2) if guidedClears < 2
    assert_dojo_eligible(pattern_id, mastery_map)

    card = patterns_by_id[pattern_id]
    spec = SABOTAGE_SPECS[pattern_id]
    diff_text, first_added, last_added = _make_unified_diff(
        spec.file_path,
        spec.start_line,
        spec.context_before,
        spec.removed,
        spec.added,
        spec.context_after,
    )
    gt_start = first_added + spec.bug_offset_start
    gt_end = first_added + spec.bug_offset_end
    timestamp_tag = utc_now(now).strftime("%Y%m%d%H%M%S")
    opaque_suffix = secrets.token_hex(4)

    return {
        "id": f"sess-dojo-{timestamp_tag}-{opaque_suffix}",
        "featureTitle": spec.feature_title,
        "summary": spec.summary,
        "mode": "dojo",
        "dataflowMermaid": spec.dataflow_mermaid,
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
                "path": spec.file_path,
                "importance": "critical",
                "triageReason": spec.triage_reason,
                "diff": diff_text,
                "highlightRange": {"startLine": first_added, "endLine": last_added},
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
                "file": spec.file_path,
                "line": gt_start,
                "phase": "open",
                "title": "Dojo 振り返り: 変更境界の確認",
                "body": f"`{spec.file_path}` の L{gt_start}–L{gt_end} が今回の意図的注入箇所です。",
            },
            {
                "file": spec.file_path,
                "line": gt_start,
                "phase": "diagnosis",
                "title": f"[{pattern_id}] {card['title']}",
                "body": spec.explanation,
            },
            {
                "file": spec.file_path,
                "line": gt_end,
                "phase": "fix",
                "title": "原則に基づく修正方針",
                "body": spec.fix_suggestion,
            },
        ],
        "fixPreview": {
            "promptTemplate": (
                f"[{pattern_id}: {card['title']}] の原則に基づき、`{spec.file_path}` の "
                f"L{gt_start}–L{gt_end} を修正してください。理由: {spec.explanation} "
                f"修正方針: {spec.fix_suggestion}"
            ),
            "afterCode": spec.after_code,
        },
        "guidedHints": [
            {
                "level": 1,
                "title": "データフローと入出力境界",
                "body": spec.hint_l1,
            },
            {
                "level": 2,
                "title": "対象関数と確認観点",
                "body": spec.hint_l2,
            },
            {
                "level": 3,
                "title": "問題行・原則・修正方針",
                "body": f"`{spec.file_path}` L{gt_start}–L{gt_end} は [{pattern_id}] {card['title']} に該当します。{spec.fix_suggestion}",
            },
        ],
        "groundTruth": [
            {
                "patternId": pattern_id,
                "file": spec.file_path,
                "startLine": gt_start,
                "endLine": gt_end,
                "explanation": spec.explanation,
                "fixSuggestion": spec.fix_suggestion,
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
        description="AI Audit Coach CLI — JIT 講義・差分バンドル・Dojo Sabotage・ルール還元ツール",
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
    p_val = sub.add_parser("validate-atlas", help="atlas/patterns.json と samples/sessions.json の契約検証")
    p_val.add_argument("--atlas", default=str(DEFAULT_ATLAS_PATH), help="patterns.json のパス")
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
    errors = validate_atlas_and_samples(atlas_path=atlas_path, samples_path=samples_path)
    if args.format == "json":
        print(
            json.dumps(
                {
                    "valid": len(errors) == 0,
                    "atlasPath": str(atlas_path),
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
                f"[OK] Pattern Atlas ({atlas_path.name}) と Sample Sessions ({samples_path.name}) の全契約検証に合格しました。"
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
    # Validate push URL eagerly before doing expensive work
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
    # Validate push URL eagerly
    push_url = validate_local_workbench_url(args.push) if args.push else None
    patterns = load_atlas(Path(args.atlas).expanduser().resolve())
    mastery_map = load_mastery_map(
        mastery_json=args.mastery_json,
        workbench_url=args.workbench_url,
    )
    bundle = build_sabotage_bundle(
        pattern_id=args.pattern.strip(),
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
