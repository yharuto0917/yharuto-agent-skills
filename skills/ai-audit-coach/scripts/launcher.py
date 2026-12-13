"""One-command launcher and global skill synchronizer for AI Audit Workbench (stdlib only).

Features:
- Automatically detects a compatible Node.js runtime (`^24.22.0 || >=26.12.0`)
  across PATH and common version managers (nvm, fnm, volta, mise, asdf, Homebrew).
- Syncs skill source files into `~/.agents/skills/ai-audit-coach` and maintains
  symlinks for installed agent skill directories while preserving local runtime
  state (`workbench/node_modules`, `workbench/.void`, D1 SQLite mastery data).
- Tracks `workbench/package-lock.json` SHA-256 so updated dependencies trigger
  automatic `npm install` + `npm run prepare`, while repeat runs stay fast.
- Restricts bind host strictly to `127.0.0.1` / `localhost` / `::1`.
- Launches Vite with `shell=False` in a dedicated process group and terminates
  all child processes cleanly on `SIGINT` / `SIGTERM`.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
from typing import Any, Literal, Mapping, Sequence
import urllib.error
import urllib.request
import webbrowser

SKILL_NAME: str = "ai-audit-coach"
ALLOWED_BIND_HOSTS: frozenset[str] = frozenset({"127.0.0.1", "localhost", "::1"})
DEFAULT_HOST: str = "127.0.0.1"
DEFAULT_PORT: int = 5173
WORKBENCH_SERVICE_ID: str = "ai-audit-coach-workbench"

LOCK_HASH_STAMP_REL: Path = Path("node_modules") / ".ai-audit-coach-lock.sha256"
SYNC_PROTECTED_WORKBENCH_ENTRIES: frozenset[str] = frozenset(
    {
        "node_modules",
        ".void",
        ".void-wrangler.jsonc",
        ".cloudflare",
        ".wrangler",
        "dist",
    }
)
SYNC_EXCLUDED_DIR_NAMES: frozenset[str] = frozenset({"__pycache__", ".git"})
SYNC_EXCLUDED_FILE_NAMES: frozenset[str] = frozenset({".DS_Store"})
SYNC_EXCLUDED_FILE_SUFFIXES: tuple[str, ...] = (".pyc", ".pyo", ".log")

NODE_VERSION_RE = re.compile(r"^[vV]?(\d+)\.(\d+)\.(\d+)(?:[-+].*)?$")
NODE_PROBE_TIMEOUT_SECONDS: float = 5.0
HEALTH_PROBE_TIMEOUT_SECONDS: float = 1.0
READY_WAIT_TIMEOUT_SECONDS: float = 60.0
READY_POLL_INTERVAL_SECONDS: float = 0.35
TERMINATE_GRACE_SECONDS: float = 5.0

SymlinkStatus = Literal[
    "created",
    "updated",
    "ok",
    "skipped_missing_parent",
    "warning_existing_path",
]


class LauncherSecurityError(ValueError):
    """Raised when bind host, global sync target, or URL violates security rules."""


class NodeNotFoundError(RuntimeError):
    """Raised when no Node.js runtime matching ^24.22.0 || >=26.12.0 is found."""


class _NoRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Reject HTTP redirects when probing local workbench health."""

    def redirect_request(  # type: ignore[override]
        self,
        req: urllib.request.Request,
        fp: Any,
        code: int,
        msg: str,
        headers: Any,
        newurl: str,
    ) -> None:
        raise LauncherSecurityError(
            f"ローカルヘルスチェックでリダイレクトを拒否しました (HTTP {code}): {newurl}"
        )


@dataclass(frozen=True)
class NodeRuntime:
    """Discovered compatible Node.js binary metadata."""

    node_path: Path
    bin_dir: Path
    version: str
    version_tuple: tuple[int, int, int]
    source: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "nodePath": str(self.node_path),
            "binDir": str(self.bin_dir),
            "version": self.version,
            "source": self.source,
        }


@dataclass(frozen=True)
class LaunchStep:
    """One deterministic shell-free command step in the launch plan."""

    name: str
    description: str
    command: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "description": self.description,
            "command": list(self.command),
        }


@dataclass(frozen=True)
class SymlinkAction:
    """Outcome or planned action for one agent skill symlink."""

    parent_dir: Path
    link_path: Path
    target_path: Path
    status: SymlinkStatus
    detail: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "parentDir": str(self.parent_dir),
            "linkPath": str(self.link_path),
            "targetPath": str(self.target_path),
            "status": self.status,
            "detail": self.detail,
        }


@dataclass(frozen=True)
class GlobalSyncResult:
    """Summary of syncing skill source files and agent symlinks to global storage."""

    source_root: Path
    global_root: Path
    dry_run: bool
    already_in_global: bool
    copied_count: int
    unchanged_count: int
    deleted_count: int
    symlink_actions: tuple[SymlinkAction, ...]
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "sourceRoot": str(self.source_root),
            "globalRoot": str(self.global_root),
            "dryRun": self.dry_run,
            "alreadyInGlobal": self.already_in_global,
            "copiedCount": self.copied_count,
            "unchangedCount": self.unchanged_count,
            "deletedCount": self.deleted_count,
            "symlinks": [action.to_dict() for action in self.symlink_actions],
            "warnings": list(self.warnings),
        }


@dataclass(frozen=True)
class LaunchPlan:
    """Full validated launch plan for dry-run inspection or execution."""

    workbench_dir: Path
    host: str
    port: int
    base_url: str
    health_url: str
    node_runtime: NodeRuntime
    setup_steps: tuple[LaunchStep, ...]
    server_step: LaunchStep
    open_browser: bool
    reset_db: bool
    global_sync: GlobalSyncResult | None = None

    def to_dict(self) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "workbenchDir": str(self.workbench_dir),
            "host": self.host,
            "port": self.port,
            "url": self.base_url,
            "healthUrl": self.health_url,
            "node": self.node_runtime.to_dict(),
            "setupSteps": [step.to_dict() for step in self.setup_steps],
            "serverStep": self.server_step.to_dict(),
            "openBrowser": self.open_browser,
            "resetDb": self.reset_db,
        }
        if self.global_sync is not None:
            payload["globalSync"] = self.global_sync.to_dict()
        return payload


# ---------------------------------------------------------------------------
# Global Skill Sync (L3-03 safe target validation & runtime data preservation)
# ---------------------------------------------------------------------------


def default_global_skill_root(home_dir: Path | None = None) -> Path:
    """Return `~/.agents/skills/ai-audit-coach` without hardcoding any username."""
    home = Path.home() if home_dir is None else home_dir.expanduser()
    return home / ".agents" / "skills" / SKILL_NAME


def default_agent_skill_dirs(home_dir: Path | None = None) -> tuple[Path, ...]:
    """Return standard global agent skill parent directories."""
    home = Path.home() if home_dir is None else home_dir.expanduser()
    return (
        home / ".gemini" / "config" / "skills",
        home / ".gemini" / "skills",
        home / ".gemini" / "antigravity-cli" / "skills",
        home / ".claude" / "skills",
    )


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _is_excluded_rel_path(rel: Path) -> bool:
    """Return True if a relative path is excluded from sync copy AND protected from deletion."""
    parts = rel.parts
    if not parts:
        return True
    if len(parts) >= 2 and parts[0] == "workbench" and parts[1] in SYNC_PROTECTED_WORKBENCH_ENTRIES:
        return True
    if any(part in SYNC_EXCLUDED_DIR_NAMES for part in parts):
        return True
    if rel.name in SYNC_EXCLUDED_FILE_NAMES:
        return True
    if rel.name.endswith(SYNC_EXCLUDED_FILE_SUFFIXES):
        return True
    return False


def validate_global_sync_target(
    source_root: Path,
    global_root: Path,
    *,
    home_dir: Path | None = None,
) -> tuple[Path, Path]:
    """Validate source and global sync target paths against traversal/overlap hazards."""
    src = source_root.expanduser().resolve()
    if not src.is_dir() or not (src / "SKILL.md").is_file():
        raise LauncherSecurityError(
            f"同期元ディレクトリに SKILL.md が存在しません: {src}"
        )

    raw_dst = global_root.expanduser()
    if raw_dst.is_symlink():
        raise LauncherSecurityError(
            f"同期先 {raw_dst} はシンボリックリンクです。実体ディレクトリへ配置するためリンクを解消してから実行してください。"
        )
    dst = raw_dst.resolve(strict=False)
    home = (Path.home() if home_dir is None else home_dir.expanduser()).resolve()

    if dst == Path(dst.anchor) or dst == home or dst in home.parents:
        raise LauncherSecurityError(
            f"セキュリティ制約によりシステムルートまたはホームディレクトリ自体 ({dst}) は同期先に指定できません。"
        )

    if src != dst:
        if dst.is_relative_to(src):
            raise LauncherSecurityError(
                f"セキュリティ制約により同期元ディレクトリ配下 ({dst}) は同期先に指定できません。"
            )
        if src.is_relative_to(dst):
            raise LauncherSecurityError(
                f"セキュリティ制約により同期元を内包する親ディレクトリ ({dst}) は同期先に指定できません。"
            )

    return (src, dst)


def _collect_sync_source_files(source_root: Path) -> tuple[dict[Path, Path], list[str]]:
    """Collect regular non-excluded source files relative to source_root."""
    files: dict[Path, Path] = {}
    warnings: list[str] = []

    for dirpath, dirnames, filenames in os.walk(source_root, followlinks=False):
        current_dir = Path(dirpath)
        rel_dir = current_dir.relative_to(source_root)

        # Prune excluded / protected directories in-place
        kept_dirs: list[str] = []
        for dirname in sorted(dirnames):
            cand_rel = rel_dir / dirname if rel_dir != Path(".") else Path(dirname)
            cand_abs = current_dir / dirname
            if cand_abs.is_symlink():
                warnings.append(f"同期元のシンボリックリンクディレクトリをスキップしました: {cand_rel}")
                continue
            if not _is_excluded_rel_path(cand_rel):
                kept_dirs.append(dirname)
        dirnames[:] = kept_dirs

        for filename in sorted(filenames):
            rel_file = rel_dir / filename if rel_dir != Path(".") else Path(filename)
            if _is_excluded_rel_path(rel_file):
                continue
            abs_file = current_dir / filename
            if abs_file.is_symlink():
                warnings.append(f"同期元のシンボリックリンクをスキップしました: {rel_file}")
                continue
            if abs_file.is_file():
                files[rel_file] = abs_file

    return (files, warnings)


def _collect_stale_target_files(
    global_root: Path,
    source_rel_files: Mapping[Path, Path],
) -> list[Path]:
    """Find non-protected files in global_root that no longer exist in source_root."""
    if not global_root.is_dir():
        return []

    stale: list[Path] = []
    for dirpath, dirnames, filenames in os.walk(global_root, followlinks=False):
        current_dir = Path(dirpath)
        rel_dir = current_dir.relative_to(global_root)

        kept_dirs: list[str] = []
        for dirname in sorted(dirnames):
            cand_rel = rel_dir / dirname if rel_dir != Path(".") else Path(dirname)
            cand_abs = current_dir / dirname
            if cand_abs.is_symlink() or _is_excluded_rel_path(cand_rel):
                continue
            kept_dirs.append(dirname)
        dirnames[:] = kept_dirs

        for filename in sorted(filenames):
            rel_file = rel_dir / filename if rel_dir != Path(".") else Path(filename)
            if _is_excluded_rel_path(rel_file):
                continue
            if rel_file not in source_rel_files:
                stale.append(current_dir / filename)

    return stale


def _remove_empty_non_protected_dirs(global_root: Path) -> None:
    """Clean up empty non-protected directories bottom-up after deleting stale files."""
    if not global_root.is_dir():
        return
    for dirpath, _dirnames, _filenames in os.walk(global_root, topdown=False, followlinks=False):
        current = Path(dirpath)
        if current == global_root:
            continue
        rel = current.relative_to(global_root)
        if _is_excluded_rel_path(rel):
            continue
        try:
            if not any(current.iterdir()):
                current.rmdir()
        except OSError:
            continue


def _files_match(src_file: Path, dst_file: Path) -> bool:
    if not dst_file.is_file() or dst_file.is_symlink():
        return False
    src_stat = src_file.stat()
    dst_stat = dst_file.stat()
    if src_stat.st_size != dst_stat.st_size:
        return False
    if (src_stat.st_mode & 0o111) != (dst_stat.st_mode & 0o111):
        return False
    return _file_sha256(src_file) == _file_sha256(dst_file)


def _reconcile_agent_symlinks(
    global_root: Path,
    agent_skill_dirs: Sequence[Path],
    *,
    dry_run: bool,
) -> tuple[list[SymlinkAction], list[str]]:
    actions: list[SymlinkAction] = []
    warnings: list[str] = []

    for parent in agent_skill_dirs:
        parent_exp = parent.expanduser()
        link_path = parent_exp / SKILL_NAME
        if not parent_exp.is_dir():
            actions.append(
                SymlinkAction(
                    parent_dir=parent_exp,
                    link_path=link_path,
                    target_path=global_root,
                    status="skipped_missing_parent",
                    detail="親ディレクトリが存在しないためスキップ",
                )
            )
            continue

        if link_path.is_symlink():
            try:
                current_target = link_path.readlink()
            except OSError:
                current_target = Path("")
            if current_target == global_root:
                actions.append(
                    SymlinkAction(
                        parent_dir=parent_exp,
                        link_path=link_path,
                        target_path=global_root,
                        status="ok",
                        detail="シンボリックリンク設定済み",
                    )
                )
            else:
                if not dry_run:
                    link_path.unlink()
                    link_path.symlink_to(global_root)
                actions.append(
                    SymlinkAction(
                        parent_dir=parent_exp,
                        link_path=link_path,
                        target_path=global_root,
                        status="updated",
                        detail=f"リンク先を更新 ({current_target} -> {global_root})",
                    )
                )
            continue

        if link_path.exists():
            msg = (
                f"警告: {link_path} に既存の別ファイル/実体ディレクトリがあるため"
                "シンボリックリンクで上書きしませんでした。"
            )
            warnings.append(msg)
            actions.append(
                SymlinkAction(
                    parent_dir=parent_exp,
                    link_path=link_path,
                    target_path=global_root,
                    status="warning_existing_path",
                    detail="既存の実体パスを保護してスキップ",
                )
            )
            continue

        if not dry_run:
            link_path.symlink_to(global_root)
        actions.append(
            SymlinkAction(
                parent_dir=parent_exp,
                link_path=link_path,
                target_path=global_root,
                status="created",
                detail=f"シンボリックリンクを作成 -> {global_root}",
            )
        )

    return (actions, warnings)


def sync_global_skill(
    source_root: Path,
    global_root: Path | None = None,
    agent_skill_dirs: Sequence[Path] | None = None,
    *,
    dry_run: bool = False,
    home_dir: Path | None = None,
) -> GlobalSyncResult:
    """Sync skill source files to `~/.agents/skills/ai-audit-coach` and maintain agent symlinks."""
    resolved_global = (
        default_global_skill_root(home_dir)
        if global_root is None
        else global_root
    )
    src, dst = validate_global_sync_target(
        source_root,
        resolved_global,
        home_dir=home_dir,
    )
    target_agent_dirs = (
        default_agent_skill_dirs(home_dir)
        if agent_skill_dirs is None
        else tuple(agent_skill_dirs)
    )

    already_in_global = src == dst
    copied_count = 0
    unchanged_count = 0
    deleted_count = 0
    warnings: list[str] = []

    if not already_in_global:
        source_files, scan_warnings = _collect_sync_source_files(src)
        warnings.extend(scan_warnings)

        if not dry_run:
            dst.mkdir(parents=True, exist_ok=True)

        for rel_file, src_file in source_files.items():
            dst_file = dst / rel_file
            if _files_match(src_file, dst_file):
                unchanged_count += 1
                continue
            copied_count += 1
            if not dry_run:
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                if dst_file.is_symlink():
                    dst_file.unlink()
                shutil.copyfile(src_file, dst_file)
                shutil.copymode(src_file, dst_file)

        stale_files = _collect_stale_target_files(dst, source_files)
        deleted_count = len(stale_files)
        if not dry_run and stale_files:
            for stale in stale_files:
                stale.unlink()
            _remove_empty_non_protected_dirs(dst)

    symlink_actions, link_warnings = _reconcile_agent_symlinks(
        dst,
        target_agent_dirs,
        dry_run=dry_run,
    )
    warnings.extend(link_warnings)

    return GlobalSyncResult(
        source_root=src,
        global_root=dst,
        dry_run=dry_run,
        already_in_global=already_in_global,
        copied_count=copied_count,
        unchanged_count=unchanged_count,
        deleted_count=deleted_count,
        symlink_actions=tuple(symlink_actions),
        warnings=tuple(warnings),
    )


def format_global_sync_text(result: GlobalSyncResult) -> str:
    """Format a human-readable Japanese summary of a GlobalSyncResult."""
    mode_tag = " (--dry-run)" if result.dry_run else ""
    lines: list[str] = [
        f"=== グローバルスキル同期{mode_tag} ===",
        f"同期元: {result.source_root}",
        f"同期先: {result.global_root}",
    ]
    if result.already_in_global:
        lines.append("状態:   グローバル配置側から直接実行されたためファイルコピーを省略し、リンクのみ確認")
    else:
        lines.append(
            f"ファイル: 更新/追加 {result.copied_count} 件 / 変更なし {result.unchanged_count} 件 / 削除 {result.deleted_count} 件"
        )
        lines.append(
            "保護対象: workbench/node_modules, workbench/.void (D1学習データ), .cloudflare, .wrangler, dist"
        )

    lines.append("エージェントリンク:")
    for act in result.symlink_actions:
        lines.append(f"  - [{act.status}] {act.link_path} ({act.detail})")

    if result.warnings:
        lines.append("警告:")
        for warn in result.warnings:
            lines.append(f"  ! {warn}")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Node Version Parsing & Auto-Discovery
# ---------------------------------------------------------------------------


def parse_node_version(version_str: str) -> tuple[int, int, int] | None:
    """Parse a Node.js version string such as 'v26.12.1' into (major, minor, patch)."""
    cleaned = version_str.strip()
    if not cleaned:
        return None
    match = NODE_VERSION_RE.match(cleaned)
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def is_supported_node_version(version_str: str) -> bool:
    """Return True iff version satisfies `^24.22.0 || >=26.12.0`."""
    parsed = parse_node_version(version_str)
    if parsed is None:
        return False
    major, minor, _patch = parsed
    if major == 24:
        return minor >= 22
    if major == 26:
        return minor >= 12
    return major >= 27


def validate_bind_host(host: str) -> str:
    """Strictly allow only loopback hosts (`127.0.0.1`, `localhost`, `::1`)."""
    cleaned = host.strip().lower()
    if cleaned == "[::1]":
        cleaned = "::1"
    if cleaned not in ALLOWED_BIND_HOSTS:
        raise LauncherSecurityError(
            "セキュリティ制約により --host は 127.0.0.1 / localhost / ::1 のみ許可されます"
            f"（指定値: {host!r}）。"
        )
    return cleaned


def validate_port(port: int) -> int:
    """Ensure port is an integer within 1..65535."""
    if isinstance(port, bool) or not isinstance(port, int) or not (1 <= port <= 65535):
        raise ValueError(f"--port は 1〜65535 の整数を指定してください（指定値: {port!r}）。")
    return port


def format_base_url(host: str, port: int) -> str:
    """Format an HTTP base URL for a validated loopback host and port."""
    safe_host = validate_bind_host(host)
    safe_port = validate_port(port)
    if safe_host == "::1":
        return f"http://[::1]:{safe_port}"
    return f"http://{safe_host}:{safe_port}"


def _probe_node_binary(node_path: Path) -> tuple[str, tuple[int, int, int]] | None:
    """Execute `<node_path> --version` safely and return (version_str, tuple) if executable."""
    if not node_path.is_file() or not os.access(node_path, os.X_OK):
        return None
    try:
        proc = subprocess.run(
            [str(node_path), "--version"],
            shell=False,
            capture_output=True,
            text=True,
            timeout=NODE_PROBE_TIMEOUT_SECONDS,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    first_line = proc.stdout.strip().splitlines()[0].strip() if proc.stdout.strip() else ""
    parsed = parse_node_version(first_line)
    if parsed is None:
        return None
    normalized = first_line if first_line.startswith("v") else f"v{parsed[0]}.{parsed[1]}.{parsed[2]}"
    return (normalized, parsed)


def _iter_manager_node_candidates(
    *,
    env: Mapping[str, str],
    home: Path,
    include_system_paths: bool,
) -> list[tuple[str, Path]]:
    """Collect candidate Node binaries from version managers and standard install locations."""
    nvm_root = Path(env["NVM_DIR"]).expanduser() if env.get("NVM_DIR") else (home / ".nvm")
    search_specs: list[tuple[str, Path, str]] = [
        ("nvm", nvm_root, "versions/node/*/bin/node"),
        ("fnm", home / ".fnm", "node-versions/*/installation/bin/node"),
        ("fnm", home / "Library" / "Application Support" / "fnm", "node-versions/*/installation/bin/node"),
        ("volta", home / ".volta", "tools/image/node/*/bin/node"),
        ("mise", home / ".local" / "share" / "mise", "installs/node/*/bin/node"),
        ("asdf", home / ".asdf", "installs/nodejs/*/bin/node"),
    ]
    if include_system_paths:
        search_specs.extend(
            [
                ("homebrew", Path("/opt/homebrew"), "opt/node*/bin/node"),
                ("homebrew", Path("/opt/homebrew"), "Cellar/node/*/bin/node"),
            ]
        )

    candidates: list[tuple[str, Path]] = []
    seen_resolved: set[Path] = set()

    for source, base_dir, pattern in search_specs:
        if not base_dir.is_dir():
            continue
        for candidate in base_dir.glob(pattern):
            try:
                resolved = candidate.resolve()
            except OSError:
                continue
            if resolved in seen_resolved:
                continue
            seen_resolved.add(resolved)
            candidates.append((source, candidate))

    if include_system_paths:
        usr_local = Path("/usr/local/bin/node")
        if usr_local.is_file():
            try:
                resolved_local = usr_local.resolve()
            except OSError:
                resolved_local = usr_local
            if resolved_local not in seen_resolved:
                candidates.append(("system", usr_local))

    return candidates


def discover_node_bin(
    *,
    env: Mapping[str, str] | None = None,
    home_dir: Path | None = None,
    include_system_paths: bool = True,
) -> NodeRuntime:
    """Find a Node.js binary matching `^24.22.0 || >=26.12.0` (PATH first, then managers)."""
    effective_env = dict(os.environ) if env is None else dict(env)
    home = Path.home() if home_dir is None else home_dir.expanduser()

    # 1. Check active PATH first
    detected_path_version: str | None = None
    which_node = shutil.which("node", path=effective_env.get("PATH", ""))
    if which_node:
        path_node = Path(which_node)
        probed = _probe_node_binary(path_node)
        if probed is not None:
            ver_str, ver_tuple = probed
            detected_path_version = ver_str
            if is_supported_node_version(ver_str):
                return NodeRuntime(
                    node_path=path_node,
                    bin_dir=path_node.parent,
                    version=ver_str,
                    version_tuple=ver_tuple,
                    source="PATH",
                )

    # 2. Scan common Node version managers and pick the newest compatible runtime
    compatible: list[NodeRuntime] = []
    for source, candidate in _iter_manager_node_candidates(
        env=effective_env,
        home=home,
        include_system_paths=include_system_paths,
    ):
        probed = _probe_node_binary(candidate)
        if probed is None:
            continue
        ver_str, ver_tuple = probed
        if is_supported_node_version(ver_str):
            compatible.append(
                NodeRuntime(
                    node_path=candidate,
                    bin_dir=candidate.parent,
                    version=ver_str,
                    version_tuple=ver_tuple,
                    source=source,
                )
            )

    if compatible:
        compatible.sort(key=lambda rt: (rt.version_tuple, str(rt.node_path)), reverse=True)
        return compatible[0]

    current_note = (
        f"（現在の PATH 上の node は {detected_path_version} です）"
        if detected_path_version
        else "（現在の PATH 上に node が見つかりません）"
    )
    raise NodeNotFoundError(
        "Void TS ワークベンチの起動に必要な Node.js (^24.22.0 または >=26.12.0) が見つかりませんでした"
        f"{current_note}。\n"
        "以下のいずれかで対応バージョンを導入してから再実行してください:\n"
        "  - nvm:      nvm install 26\n"
        "  - fnm:      fnm install 26\n"
        "  - mise:     mise install node@26\n"
        "  - Homebrew: brew install node"
    )


def build_child_env(
    node_runtime: NodeRuntime,
    base_env: Mapping[str, str] | None = None,
) -> dict[str, str]:
    """Build subprocess environment with the selected Node bin directory prepended to PATH."""
    env = dict(os.environ) if base_env is None else dict(base_env)
    bin_str = str(node_runtime.bin_dir)
    current_path = env.get("PATH", "")
    parts = [p for p in current_path.split(os.pathsep) if p]
    if not parts or parts[0] != bin_str:
        env["PATH"] = os.pathsep.join([bin_str, *parts]) if parts else bin_str
    return env


def _is_lockfile_changed(workbench_dir: Path) -> bool:
    """Return True if package-lock.json hash differs from the recorded install stamp."""
    lock_file = workbench_dir / "package-lock.json"
    stamp_file = workbench_dir / LOCK_HASH_STAMP_REL
    if not lock_file.is_file() or not stamp_file.is_file():
        return False
    try:
        recorded = stamp_file.read_text(encoding="utf-8").strip()
    except OSError:
        return True
    return recorded != _file_sha256(lock_file)


def _record_lockfile_stamp(workbench_dir: Path) -> None:
    """Write the current package-lock.json SHA-256 stamp inside node_modules."""
    lock_file = workbench_dir / "package-lock.json"
    node_modules = workbench_dir / "node_modules"
    if not lock_file.is_file() or not node_modules.is_dir():
        return
    stamp_file = workbench_dir / LOCK_HASH_STAMP_REL
    stamp_file.write_text(_file_sha256(lock_file) + "\n", encoding="utf-8")


def build_launch_plan(
    *,
    workbench_dir: Path,
    node_runtime: NodeRuntime,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    reset_db: bool = False,
    open_browser: bool = True,
    global_sync: GlobalSyncResult | None = None,
) -> LaunchPlan:
    """Create a validated, deterministic launch plan without mutating the filesystem."""
    safe_host = validate_bind_host(host)
    safe_port = validate_port(port)
    resolved_dir = workbench_dir.expanduser().resolve()
    if not resolved_dir.is_dir() or not (resolved_dir / "package.json").is_file():
        raise RuntimeError(
            f"ワークベンチディレクトリまたは package.json が見つかりません: {resolved_dir}"
        )

    setup_steps: list[LaunchStep] = []
    void_bin = resolved_dir / "node_modules" / ".bin" / "void"
    vite_bin = resolved_dir / "node_modules" / ".bin" / "vite"
    has_lockfile = (resolved_dir / "package-lock.json").is_file()
    install_cmd: tuple[str, ...] = ("npm", "ci") if has_lockfile else ("npm", "install")
    install_label = " ".join(install_cmd)
    bins_missing = not (void_bin.exists() and vite_bin.exists())
    lock_changed = (not bins_missing) and _is_lockfile_changed(resolved_dir)

    if bins_missing:
        setup_steps.append(
            LaunchStep(
                name="install",
                description=f"初回セットアップ: 依存パッケージをインストール ({install_label})",
                command=install_cmd,
            )
        )
    elif lock_changed:
        setup_steps.append(
            LaunchStep(
                name="install",
                description=f"依存更新検知: package-lock.json 変更のため再インストール ({install_label})",
                command=install_cmd,
            )
        )

    routes_dts = resolved_dir / ".void" / "routes.d.ts"
    if not routes_dts.is_file() or lock_changed:
        setup_steps.append(
            LaunchStep(
                name="prepare",
                description="セットアップ: Void ルート・DB 型定義を生成 (npm run prepare)",
                command=("npm", "run", "prepare"),
            )
        )

    if reset_db:
        setup_steps.append(
            LaunchStep(
                name="db:push",
                description="DB 初期化: D1 SQLite スキーマを適用 (npm run db:push)",
                command=("npm", "run", "db:push"),
            )
        )
        setup_steps.append(
            LaunchStep(
                name="db:seed",
                description="DB 初期化: デモ学習データを再シード (npm run db:seed)",
                command=("npm", "run", "db:seed"),
            )
        )

    base_url = format_base_url(safe_host, safe_port)
    server_cmd: tuple[str, ...] = (
        "npx",
        "vite",
        "--host",
        safe_host,
        "--port",
        str(safe_port),
        "--strictPort",
        "--bypass-lock",
    )
    server_step = LaunchStep(
        name="dev",
        description=f"Void TS 学習ワークベンチを起動 ({base_url})",
        command=server_cmd,
    )

    return LaunchPlan(
        workbench_dir=resolved_dir,
        host=safe_host,
        port=safe_port,
        base_url=base_url,
        health_url=f"{base_url}/api/health",
        node_runtime=node_runtime,
        setup_steps=tuple(setup_steps),
        server_step=server_step,
        open_browser=open_browser,
        reset_db=reset_db,
        global_sync=global_sync,
    )


def probe_workbench_health(
    base_url: str,
    *,
    timeout: float = HEALTH_PROBE_TIMEOUT_SECONDS,
) -> bool:
    """Return True iff the local AI Audit Workbench responds HTTP 200 on /api/health."""
    endpoint = f"{base_url.rstrip('/')}/api/health"
    req = urllib.request.Request(
        endpoint,
        method="GET",
        headers={"Accept": "application/json"},
    )
    opener = urllib.request.build_opener(_NoRedirectHandler())
    try:
        with opener.open(req, timeout=timeout) as resp:
            if resp.status != 200:
                return False
            raw = resp.read().decode("utf-8", errors="replace")
            payload = json.loads(raw)
            return (
                isinstance(payload, Mapping)
                and payload.get("ok") is True
                and payload.get("service") == WORKBENCH_SERVICE_ID
            )
    except urllib.error.HTTPError as exc:
        exc.close()
        return False
    except (
        urllib.error.URLError,
        OSError,
        ValueError,
        LauncherSecurityError,
    ):
        return False


def format_launch_plan_text(plan: LaunchPlan) -> str:
    """Format a human-readable Japanese dry-run summary for a LaunchPlan."""
    lines: list[str] = [
        "=== AI Audit Workbench 起動プラン (--dry-run) ===",
        f"URL:          {plan.base_url}",
        f"Health URL:   {plan.health_url}",
        f"Workbench:    {plan.workbench_dir}",
        f"Node.js:      {plan.node_runtime.version} ({plan.node_runtime.node_path}) [source: {plan.node_runtime.source}]",
        f"Browser Open: {'有効' if plan.open_browser else '無効 (--no-open)'}",
        f"DB Reset:     {'実行 (--reset-db)' if plan.reset_db else 'スキップ（既存データを保持）'}",
    ]
    if plan.global_sync is not None:
        gs = plan.global_sync
        if gs.already_in_global:
            lines.append(f"Global Sync:  グローバル側配置済み ({gs.global_root}) — リンク確認のみ")
        else:
            lines.append(
                f"Global Sync:  {gs.global_root} へ同期予定"
                f"（更新/追加 {gs.copied_count} 件 / 変更なし {gs.unchanged_count} 件 / 削除 {gs.deleted_count} 件）"
            )
    else:
        lines.append("Global Sync:  無効 (--no-sync-global)")

    lines.extend(["", "実行ステップ:"])
    step_no = 1
    if not plan.setup_steps:
        lines.append(f"  {step_no}. [skip] 初回セットアップ済みのため install / prepare を省略")
        step_no += 1
    else:
        for step in plan.setup_steps:
            lines.append(f"  {step_no}. [{step.name}] {step.description}")
            lines.append(f"     $ {' '.join(step.command)}")
            step_no += 1
    lines.append(f"  {step_no}. [{plan.server_step.name}] {plan.server_step.description}")
    lines.append(f"     $ {' '.join(plan.server_step.command)}")
    return "\n".join(lines)


def _open_browser_safely(base_url: str) -> None:
    """Open the local workbench URL in the default browser, printing fallback guidance on error."""
    try:
        opened = webbrowser.open(base_url)
    except webbrowser.Error as exc:
        print(
            f"[INFO] ブラウザの自動起動をスキップしました ({exc})。手動で {base_url} を開いてください。",
            flush=True,
        )
        return
    if not opened:
        print(
            f"[INFO] ブラウザを自動で開けませんでした。手動で {base_url} を開いてください。",
            flush=True,
        )


def _terminate_process_group(proc: subprocess.Popen[Any]) -> None:
    """Gracefully terminate a process group (SIGTERM -> SIGKILL fallback)."""
    if proc.poll() is not None:
        return
    try:
        pgid = os.getpgid(proc.pid)
    except ProcessLookupError:
        return
    except OSError:
        pgid = proc.pid

    try:
        os.killpg(pgid, signal.SIGTERM)
    except ProcessLookupError:
        return
    except OSError:
        proc.terminate()

    try:
        proc.wait(timeout=TERMINATE_GRACE_SECONDS)
        return
    except subprocess.TimeoutExpired:
        print(
            "[WARN] ワークベンチが猶予時間内に終了しなかったため強制停止 (SIGKILL) します。",
            file=sys.stderr,
            flush=True,
        )

    try:
        os.killpg(pgid, signal.SIGKILL)
    except ProcessLookupError:
        return
    except OSError:
        proc.kill()

    try:
        proc.wait(timeout=2.0)
    except subprocess.TimeoutExpired:
        print(
            f"[WARN] 子プロセス (PID {proc.pid}) の終了確認がタイムアウトしました。",
            file=sys.stderr,
            flush=True,
        )


def _wait_ready_and_open(
    *,
    base_url: str,
    proc: subprocess.Popen[Any],
    stop_event: threading.Event,
    open_browser: bool,
) -> None:
    """Poll /api/health until ready, then print banner and optionally open the browser."""
    deadline = time.monotonic() + READY_WAIT_TIMEOUT_SECONDS
    while not stop_event.is_set() and time.monotonic() < deadline:
        if proc.poll() is not None:
            return
        if probe_workbench_health(base_url, timeout=HEALTH_PROBE_TIMEOUT_SECONDS):
            print(f"\n[READY] AI Audit Workbench が起動しました: {base_url}", flush=True)
            print("        停止するには Ctrl+C を押してください。", flush=True)
            if open_browser:
                _open_browser_safely(base_url)
            return
        stop_event.wait(READY_POLL_INTERVAL_SECONDS)


def execute_launch(
    *,
    workbench_dir: Path,
    source_root: Path | None = None,
    host: str = DEFAULT_HOST,
    port: int = DEFAULT_PORT,
    open_browser: bool = True,
    reset_db: bool = False,
    sync_global: bool = True,
    global_root: Path | None = None,
    dry_run: bool = False,
    output_format: str = "text",
) -> int:
    """Validate, optionally sync global copy, resolve Node, setup, and launch Workbench."""
    safe_host = validate_bind_host(host)
    safe_port = validate_port(port)
    skill_root = workbench_dir.expanduser().resolve().parent if source_root is None else source_root

    sync_result: GlobalSyncResult | None = None
    if sync_global:
        sync_result = sync_global_skill(
            source_root=skill_root,
            global_root=global_root,
            dry_run=dry_run,
        )

    node_runtime = discover_node_bin()
    plan = build_launch_plan(
        workbench_dir=workbench_dir,
        node_runtime=node_runtime,
        host=safe_host,
        port=safe_port,
        reset_db=reset_db,
        open_browser=open_browser,
        global_sync=sync_result,
    )

    if dry_run:
        if output_format == "json":
            print(json.dumps(plan.to_dict(), ensure_ascii=False, indent=2))
        else:
            print(format_launch_plan_text(plan))
        return 0

    if sync_result is not None:
        if not sync_result.already_in_global:
            print(
                f"[SYNC] グローバル側 ({sync_result.global_root}) を同期しました "
                f"(更新/追加 {sync_result.copied_count} 件 / 削除 {sync_result.deleted_count} 件)",
                flush=True,
            )
        for warn in sync_result.warnings:
            print(f"[WARN] {warn}", file=sys.stderr, flush=True)

    already_running = probe_workbench_health(plan.base_url)
    if already_running and not reset_db:
        print(f"[INFO] AI Audit Workbench はすでに起動中です: {plan.base_url}", flush=True)
        if open_browser:
            _open_browser_safely(plan.base_url)
        return 0

    child_env = build_child_env(node_runtime)
    print(
        f"[START] Node {node_runtime.version} ({node_runtime.source}) を使用して起動します...",
        flush=True,
    )

    for step in plan.setup_steps:
        print(f"[SETUP] {step.description}", flush=True)
        proc_step = subprocess.run(
            list(step.command),
            cwd=str(plan.workbench_dir),
            env=child_env,
            shell=False,
            check=False,
        )
        if proc_step.returncode != 0:
            raise RuntimeError(
                f"セットアップステップ '{step.name}' が失敗しました (exit code {proc_step.returncode})。"
            )
        if step.name == "install":
            _record_lockfile_stamp(plan.workbench_dir)

    # Seed lockfile stamp on existing pre-stamp node_modules so future lockfile updates trigger reinstall
    if not (plan.workbench_dir / LOCK_HASH_STAMP_REL).is_file():
        _record_lockfile_stamp(plan.workbench_dir)

    if already_running:
        print(
            f"[INFO] DB リセットが完了しました。AI Audit Workbench はすでに起動中です: {plan.base_url}",
            flush=True,
        )
        if open_browser:
            _open_browser_safely(plan.base_url)
        return 0

    stop_event = threading.Event()
    received_signal: list[int] = []

    proc = subprocess.Popen(
        list(plan.server_step.command),
        cwd=str(plan.workbench_dir),
        env=child_env,
        shell=False,
        start_new_session=True,
    )

    def _handle_stop(signum: int, _frame: Any) -> None:
        # Never call proc.wait() inside a signal handler (avoids _waitpid_lock deadlock).
        received_signal.append(signum)
        stop_event.set()

    prev_sigint = signal.getsignal(signal.SIGINT)
    prev_sigterm = signal.getsignal(signal.SIGTERM)
    signal.signal(signal.SIGINT, _handle_stop)
    signal.signal(signal.SIGTERM, _handle_stop)

    watcher = threading.Thread(
        target=_wait_ready_and_open,
        kwargs={
            "base_url": plan.base_url,
            "proc": proc,
            "stop_event": stop_event,
            "open_browser": plan.open_browser,
        },
        daemon=True,
    )
    watcher.start()

    returncode = 0
    try:
        while not stop_event.is_set():
            polled = proc.poll()
            if polled is not None:
                returncode = polled
                break
            stop_event.wait(0.2)
    except KeyboardInterrupt:
        received_signal.append(signal.SIGINT)
        stop_event.set()
        returncode = 0
    finally:
        stop_event.set()
        _terminate_process_group(proc)
        watcher.join(timeout=1.5)
        signal.signal(signal.SIGINT, prev_sigint)
        signal.signal(signal.SIGTERM, prev_sigterm)

    if received_signal:
        print("\n[STOP] AI Audit Workbench を停止しました。", flush=True)
        return 0
    return returncode
