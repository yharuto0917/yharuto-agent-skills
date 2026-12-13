"""Behavioral tests for scripts/launcher.py, global skill sync, coach.py start, and start.sh."""

from __future__ import annotations

from http.server import BaseHTTPRequestHandler, HTTPServer
import hashlib
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import threading
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
SKILL_ROOT = Path(__file__).resolve().parent.parent
COACH_SCRIPT = SCRIPTS_DIR / "coach.py"
START_SH = SKILL_ROOT / "start.sh"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from launcher import (  # noqa: E402
    LOCK_HASH_STAMP_REL,
    LauncherSecurityError,
    NodeNotFoundError,
    NodeRuntime,
    build_child_env,
    build_launch_plan,
    discover_node_bin,
    format_base_url,
    is_supported_node_version,
    probe_workbench_health,
    sync_global_skill,
    validate_bind_host,
    validate_port,
)


def _create_fake_node(path: Path, version_output: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"#!/bin/sh\necho '{version_output}'\n", encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


def _make_executable(path: Path) -> None:
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)


def _create_sample_skill_tree(root: Path) -> Path:
    root.mkdir(parents=True, exist_ok=True)
    (root / "SKILL.md").write_text("---\nname: ai-audit-coach\n---\n", encoding="utf-8")
    (root / "README.md").write_text("# ai-audit-coach\n", encoding="utf-8")
    start_sh = root / "start.sh"
    start_sh.write_text("#!/usr/bin/env bash\necho hi\n", encoding="utf-8")
    _make_executable(start_sh)

    (root / "scripts").mkdir()
    coach_py = root / "scripts" / "coach.py"
    coach_py.write_text("#!/usr/bin/env python3\nprint('ok')\n", encoding="utf-8")
    _make_executable(coach_py)
    (root / "scripts" / "__pycache__").mkdir()
    (root / "scripts" / "__pycache__" / "coach.cpython-314.pyc").write_bytes(b"pyc")
    (root / ".DS_Store").write_bytes(b"ds")

    (root / "workbench").mkdir()
    (root / "workbench" / "package.json").write_text('{"name":"wb"}\n', encoding="utf-8")
    (root / "workbench" / "package-lock.json").write_text('{"lockfileVersion":3}\n', encoding="utf-8")
    (root / "workbench" / "node_modules" / "dep").mkdir(parents=True)
    (root / "workbench" / "node_modules" / "dep" / "index.js").write_text("source-nm", encoding="utf-8")
    (root / "workbench" / ".void").mkdir()
    (root / "workbench" / ".void" / "source.sqlite").write_text("source-db", encoding="utf-8")
    (root / "workbench" / "dist").mkdir()
    (root / "workbench" / "dist" / "out.js").write_text("dist", encoding="utf-8")
    return root


class TestNodeVersionAndDiscovery(unittest.TestCase):
    def test_is_supported_node_version_boundaries(self) -> None:
        cases = [
            ("v22.23.4", False),
            ("v24.21.9", False),
            ("v24.22.0", True),
            ("24.22.1", True),
            ("v25.1.0", False),
            ("v26.11.9", False),
            ("v26.12.0", True),
            ("v26.12.1", True),
            ("v27.0.0", True),
            ("v27.1.0-nightly.1", True),
            ("", False),
            ("invalid", False),
            ("v24.22", False),
            ("node-26", False),
        ]
        for raw, expected in cases:
            with self.subTest(version=raw):
                self.assertEqual(is_supported_node_version(raw), expected)

    def test_discover_node_bin_selects_highest_compatible_from_nvm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_path_bin = root / "path_bin"
            _create_fake_node(fake_path_bin / "node", "v22.23.4")

            fake_home = root / "home"
            nvm_versions = fake_home / ".nvm" / "versions" / "node"
            _create_fake_node(nvm_versions / "v24.21.9" / "bin" / "node", "v24.21.9")
            _create_fake_node(nvm_versions / "v24.22.0" / "bin" / "node", "v24.22.0")
            _create_fake_node(nvm_versions / "v25.1.0" / "bin" / "node", "v25.1.0")
            expected_node = _create_fake_node(
                nvm_versions / "v26.12.1" / "bin" / "node", "v26.12.1"
            )

            env = {"PATH": str(fake_path_bin)}
            runtime = discover_node_bin(
                env=env,
                home_dir=fake_home,
                include_system_paths=False,
            )
            self.assertEqual(runtime.version, "v26.12.1")
            self.assertEqual(runtime.source, "nvm")
            self.assertEqual(runtime.node_path.resolve(), expected_node.resolve())

            child_env = build_child_env(runtime, env)
            self.assertTrue(child_env["PATH"].startswith(str(runtime.bin_dir) + os.pathsep))

    def test_discover_node_bin_prefers_compatible_path_and_errors_when_missing(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            ok_bin = root / "ok_bin"
            ok_node = _create_fake_node(ok_bin / "node", "v24.22.0")

            runtime = discover_node_bin(
                env={"PATH": str(ok_bin)},
                home_dir=root / "empty_home",
                include_system_paths=False,
            )
            self.assertEqual(runtime.source, "PATH")
            self.assertEqual(runtime.version, "v24.22.0")
            self.assertEqual(runtime.node_path.resolve(), ok_node.resolve())

            bad_bin = root / "bad_bin"
            _create_fake_node(bad_bin / "node", "v22.23.4")
            fake_home = root / "no_compat_home"
            _create_fake_node(
                fake_home / ".nvm" / "versions" / "node" / "v25.1.0" / "bin" / "node",
                "v25.1.0",
            )
            with self.assertRaises(NodeNotFoundError) as ctx:
                discover_node_bin(
                    env={"PATH": str(bad_bin)},
                    home_dir=fake_home,
                    include_system_paths=False,
                )
            self.assertIn("nvm install 26", str(ctx.exception))
            self.assertIn("v22.23.4", str(ctx.exception))


class TestLaunchPlanAndHealth(unittest.TestCase):
    def _dummy_runtime(self) -> NodeRuntime:
        return NodeRuntime(
            node_path=Path("/opt/dummy/bin/node"),
            bin_dir=Path("/opt/dummy/bin"),
            version="v26.12.1",
            version_tuple=(26, 12, 1),
            source="nvm",
        )

    def test_host_and_port_validation(self) -> None:
        self.assertEqual(validate_bind_host("127.0.0.1"), "127.0.0.1")
        self.assertEqual(validate_bind_host("localhost"), "localhost")
        self.assertEqual(validate_bind_host("::1"), "::1")
        self.assertEqual(validate_bind_host("[::1]"), "::1")
        self.assertEqual(format_base_url("::1", 5173), "http://[::1]:5173")

        for bad_host in ("0.0.0.0", "example.com", "192.168.1.1", "127.0.0.2", ""):
            with self.assertRaises(LauncherSecurityError):
                validate_bind_host(bad_host)

        for bad_port in (0, -1, 65536, True):
            with self.assertRaises(ValueError):
                validate_port(bad_port)  # type: ignore[arg-type]

    def test_build_launch_plan_first_run_repeat_run_lockfile_change_and_reset_db(self) -> None:
        rt = self._dummy_runtime()
        with tempfile.TemporaryDirectory() as tmp:
            wb = Path(tmp) / "workbench"
            wb.mkdir()
            (wb / "package.json").write_text('{"name": "wb"}', encoding="utf-8")
            lock_path = wb / "package-lock.json"
            lock_v1 = '{"lockfileVersion": 3, "v": 1}\n'
            lock_path.write_text(lock_v1, encoding="utf-8")

            # 1. First run with package-lock.json: uses `npm ci` so lockfile is never mutated
            first = build_launch_plan(workbench_dir=wb, node_runtime=rt, port=5173)
            self.assertEqual([s.name for s in first.setup_steps], ["install", "prepare"])
            self.assertEqual(first.setup_steps[0].command, ("npm", "ci"))
            self.assertEqual(
                first.server_step.command,
                ("npx", "vite", "--host", "127.0.0.1", "--port", "5173", "--strictPort", "--bypass-lock"),
            )

            # Without package-lock.json: falls back cleanly to `npm install`
            wb_no_lock = Path(tmp) / "workbench_no_lock"
            wb_no_lock.mkdir()
            (wb_no_lock / "package.json").write_text('{"name": "wb"}', encoding="utf-8")
            no_lock_plan = build_launch_plan(workbench_dir=wb_no_lock, node_runtime=rt, port=5173)
            self.assertEqual([s.name for s in no_lock_plan.setup_steps], ["install", "prepare"])
            self.assertEqual(no_lock_plan.setup_steps[0].command, ("npm", "install"))

            # Reject non-localhost host inside build_launch_plan
            with self.assertRaises(LauncherSecurityError):
                build_launch_plan(workbench_dir=wb, node_runtime=rt, host="0.0.0.0")

            # 2. Second run (already installed & prepared, matching lock stamp): skips setup
            bin_dir = wb / "node_modules" / ".bin"
            bin_dir.mkdir(parents=True)
            (bin_dir / "void").write_text("", encoding="utf-8")
            (bin_dir / "vite").write_text("", encoding="utf-8")
            void_dir = wb / ".void"
            void_dir.mkdir()
            (void_dir / "routes.d.ts").write_text("", encoding="utf-8")
            stamp_path = wb / LOCK_HASH_STAMP_REL
            stamp_path.write_text(
                hashlib.sha256(lock_v1.encode("utf-8")).hexdigest() + "\n",
                encoding="utf-8",
            )

            repeat = build_launch_plan(workbench_dir=wb, node_runtime=rt, port=5188)
            self.assertEqual(repeat.setup_steps, ())
            self.assertEqual(repeat.base_url, "http://127.0.0.1:5188")

            # 3. Lockfile changed after sync -> automatically re-plans `npm ci` + `prepare`!
            lock_path.write_text('{"lockfileVersion": 3, "v": 2}\n', encoding="utf-8")
            updated = build_launch_plan(workbench_dir=wb, node_runtime=rt, port=5188)
            self.assertEqual([s.name for s in updated.setup_steps], ["install", "prepare"])
            self.assertEqual(updated.setup_steps[0].command, ("npm", "ci"))

            # Restore matching hash and verify --reset-db runs db:push & db:seed
            lock_path.write_text(lock_v1, encoding="utf-8")
            reset = build_launch_plan(
                workbench_dir=wb, node_runtime=rt, port=5188, reset_db=True
            )
            self.assertEqual([s.name for s in reset.setup_steps], ["db:push", "db:seed"])

    def test_probe_workbench_health_validates_service_identity(self) -> None:
        responses: dict[str, tuple[int, dict[str, object]]] = {
            "mode": (200, {"ok": True, "service": "ai-audit-coach-workbench"}),
        }

        class HealthHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                if self.path != "/api/health":
                    self.send_response(404)
                    self.end_headers()
                    return
                code, payload = responses["mode"]
                body = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        server = HTTPServer(("127.0.0.1", 0), HealthHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{port}"
            self.assertTrue(probe_workbench_health(url))

            responses["mode"] = (200, {"ok": True, "service": "other-app"})
            self.assertFalse(probe_workbench_health(url))

            responses["mode"] = (500, {"ok": False})
            self.assertFalse(probe_workbench_health(url))
        finally:
            server.shutdown()
            server.server_close()


class TestGlobalSkillSync(unittest.TestCase):
    def test_sync_copies_sources_protects_runtime_state_deletes_stale_and_links_agents(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_home = root / "home"
            fake_home.mkdir()
            src = _create_sample_skill_tree(root / "repo" / "ai-audit-coach")
            dst = fake_home / ".agents" / "skills" / "ai-audit-coach"

            # Pre-populate protected runtime artifacts AND a stale source file in dst
            (dst / "workbench" / ".void").mkdir(parents=True)
            user_db = dst / "workbench" / ".void" / "local.sqlite"
            user_db.write_text("precious-mastery-data", encoding="utf-8")

            (dst / "workbench" / "node_modules" / "pkg").mkdir(parents=True)
            user_nm = dst / "workbench" / "node_modules" / "pkg" / "index.js"
            user_nm.write_text("installed-runtime-dep", encoding="utf-8")

            stale_file = dst / "obsolete" / "old.txt"
            stale_file.parent.mkdir(parents=True)
            stale_file.write_text("delete-me", encoding="utf-8")

            # Agent skill parents: 2 exist (1 empty, 1 with an existing real dir), 1 does not exist
            agent_ok = fake_home / ".gemini" / "config" / "skills"
            agent_ok.mkdir(parents=True)
            agent_conflict = fake_home / ".claude" / "skills"
            (agent_conflict / "ai-audit-coach").mkdir(parents=True)
            (agent_conflict / "ai-audit-coach" / "keep.txt").write_text("do-not-delete", encoding="utf-8")
            agent_missing = fake_home / ".gemini" / "skills"  # intentionally NOT created

            # 1. Dry-run must make zero changes
            dry = sync_global_skill(
                source_root=src,
                global_root=dst,
                agent_skill_dirs=(agent_ok, agent_conflict, agent_missing),
                dry_run=True,
                home_dir=fake_home,
            )
            self.assertTrue(dry.dry_run)
            self.assertGreater(dry.copied_count, 0)
            self.assertEqual(dry.deleted_count, 1)
            self.assertTrue(stale_file.exists())
            self.assertFalse((agent_ok / "ai-audit-coach").exists())
            self.assertFalse(agent_missing.exists())

            # 2. Real sync
            res = sync_global_skill(
                source_root=src,
                global_root=dst,
                agent_skill_dirs=(agent_ok, agent_conflict, agent_missing),
                dry_run=False,
                home_dir=fake_home,
            )
            self.assertFalse(res.already_in_global)
            self.assertEqual(res.deleted_count, 1)

            # Source files copied with executable bit preserved
            self.assertTrue((dst / "SKILL.md").is_file())
            self.assertTrue(os.access(dst / "start.sh", os.X_OK))
            self.assertTrue(os.access(dst / "scripts" / "coach.py", os.X_OK))

            # Excluded caches/build outputs NOT copied from source
            self.assertFalse((dst / "scripts" / "__pycache__").exists())
            self.assertFalse((dst / ".DS_Store").exists())
            self.assertFalse((dst / "workbench" / "dist").exists())
            self.assertFalse((dst / "workbench" / ".void" / "source.sqlite").exists())
            self.assertFalse((dst / "workbench" / "node_modules" / "dep").exists())

            # Protected runtime state in dst preserved intact
            self.assertEqual(user_db.read_text(encoding="utf-8"), "precious-mastery-data")
            self.assertEqual(user_nm.read_text(encoding="utf-8"), "installed-runtime-dep")

            # Stale source file and empty dir removed
            self.assertFalse(stale_file.exists())
            self.assertFalse(stale_file.parent.exists())

            # Symlinks: created ONLY where parent exists and has no conflicting real dir
            link_ok = agent_ok / "ai-audit-coach"
            self.assertTrue(link_ok.is_symlink())
            self.assertEqual(link_ok.readlink(), dst.resolve())
            self.assertFalse(agent_missing.exists())
            self.assertTrue((agent_conflict / "ai-audit-coach" / "keep.txt").is_file())
            self.assertTrue(any("上書きしませんでした" in w for w in res.warnings))

            # 3. Second sync with no changes -> 0 copied, 0 deleted, link status ok
            res2 = sync_global_skill(
                source_root=src,
                global_root=dst,
                agent_skill_dirs=(agent_ok, agent_missing),
                dry_run=False,
                home_dir=fake_home,
            )
            self.assertEqual(res2.copied_count, 0)
            self.assertEqual(res2.deleted_count, 0)
            self.assertEqual(res2.symlink_actions[0].status, "ok")

    def test_sync_self_noop_and_rejects_dangerous_targets(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            fake_home = root / "home"
            fake_home.mkdir()
            global_dir = _create_sample_skill_tree(fake_home / ".agents" / "skills" / "ai-audit-coach")
            agent_parent = fake_home / ".gemini" / "config" / "skills"
            agent_parent.mkdir(parents=True)

            # Running from global_dir itself skips copy/delete and still creates symlink
            self_res = sync_global_skill(
                source_root=global_dir,
                global_root=global_dir,
                agent_skill_dirs=(agent_parent,),
                home_dir=fake_home,
            )
            self.assertTrue(self_res.already_in_global)
            self.assertEqual(self_res.copied_count, 0)
            self.assertEqual(self_res.deleted_count, 0)
            self.assertTrue((agent_parent / "ai-audit-coach").is_symlink())

            # Dangerous targets must be rejected
            for bad_target in (
                Path("/"),
                fake_home,
                global_dir / "nested-copy",
                global_dir.parent,
            ):
                with self.assertRaises(LauncherSecurityError, msg=f"拒否すべき同期先: {bad_target}"):
                    sync_global_skill(
                        source_root=global_dir,
                        global_root=bad_target,
                        agent_skill_dirs=(),
                        home_dir=fake_home,
                    )

            # Symlink global_root must also be rejected
            symlink_target = root / "symlink-target"
            symlink_target.symlink_to(global_dir)
            with self.assertRaises(LauncherSecurityError):
                sync_global_skill(
                    source_root=global_dir,
                    global_root=symlink_target,
                    agent_skill_dirs=(),
                    home_dir=fake_home,
                )


class TestStartCliAndWrapper(unittest.TestCase):
    def test_coach_start_and_sync_global_cli_dry_run_isolated(self) -> None:
        self.assertTrue(START_SH.is_file())
        self.assertTrue(os.access(START_SH, os.X_OK), "start.sh に実行権限がありません")

        with tempfile.TemporaryDirectory() as tmp:
            isolated_global = Path(tmp) / "global-ai-audit-coach"

            # 1. coach.py sync-global --dry-run --global-dir <tmp> --format json
            proc_sync = subprocess.run(
                [
                    sys.executable,
                    str(COACH_SCRIPT),
                    "sync-global",
                    "--global-dir",
                    str(isolated_global),
                    "--dry-run",
                    "--format",
                    "json",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_sync.returncode, 0, msg=proc_sync.stderr)
            sync_data = json.loads(proc_sync.stdout)
            self.assertTrue(sync_data["dryRun"])
            self.assertGreater(sync_data["copiedCount"], 0)
            self.assertFalse(isolated_global.exists())

            # 2. coach.py start --dry-run --global-dir <tmp> --format json
            proc_json = subprocess.run(
                [
                    sys.executable,
                    str(COACH_SCRIPT),
                    "start",
                    "--dry-run",
                    "--format",
                    "json",
                    "--port",
                    "5199",
                    "--no-open",
                    "--global-dir",
                    str(isolated_global),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_json.returncode, 0, msg=proc_json.stderr)
            plan = json.loads(proc_json.stdout)
            self.assertEqual(plan["url"], "http://127.0.0.1:5199")
            self.assertTrue(is_supported_node_version(plan["node"]["version"]))
            self.assertFalse(plan["openBrowser"])
            self.assertIn("globalSync", plan)
            self.assertTrue(plan["globalSync"]["dryRun"])
            self.assertFalse(isolated_global.exists())
            self.assertEqual(
                plan["serverStep"]["command"],
                ["npx", "vite", "--host", "127.0.0.1", "--port", "5199", "--strictPort", "--bypass-lock"],
            )

            # 3. Invoke start.sh from an unrelated working directory with --no-sync-global
            proc_sh = subprocess.run(
                [str(START_SH), "--dry-run", "--no-sync-global", "--port", "5198"],
                cwd=tempfile.gettempdir(),
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_sh.returncode, 0, msg=proc_sh.stderr)
            self.assertIn("http://127.0.0.1:5198", proc_sh.stdout)
            self.assertIn("--no-sync-global", proc_sh.stdout)

            # 4. Verify non-localhost host rejected via wrapper
            proc_bad = subprocess.run(
                [str(START_SH), "--dry-run", "--no-sync-global", "--host", "0.0.0.0"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc_bad.returncode, 0)
            self.assertIn("SECURITY ERROR", proc_bad.stderr)


if __name__ == "__main__":
    unittest.main()
