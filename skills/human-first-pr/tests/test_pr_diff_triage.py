#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Unit tests for skills/human-first-pr/scripts/pr_diff_triage.py."""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPT_DIR = Path(__file__).resolve().parents[1] / "scripts"
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import pr_diff_triage as triage  # noqa: E402


def _git(repo: Path, *args: str) -> None:
    subprocess.run(
        ["git", "-C", str(repo), *args],
        check=True,
        capture_output=True,
    )


def _init_git_repo(repo: Path) -> None:
    _git(repo, "init", "-q")
    _git(repo, "checkout", "-b", "main", "-q")
    _git(repo, "config", "user.name", "Test User")
    _git(repo, "config", "user.email", "test@example.com")
    (repo / "README.md").write_text("# Demo\n", encoding="utf-8")
    _git(repo, "add", ".")
    _git(repo, "commit", "-q", "-m", "chore: init")


class TestSaveDiff(unittest.TestCase):
    def test_save_diff_local_git_committed_creates_parent_dir(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            _git(repo, "checkout", "-b", "feat/add-util", "-q")
            src = repo / "src"
            src.mkdir()
            (src / "calc.py").write_text("def add(a: int, b: int) -> int:\n    return a + b\n", encoding="utf-8")
            _git(repo, "add", ".")
            _git(repo, "commit", "-q", "-m", "feat: add calc")

            out_diff = Path(tmp) / "nested" / "dir" / "saved.diff"
            result = triage.analyze_repo(
                repo_path=str(repo),
                base="main",
                head="HEAD",
                mode="committed",
                save_diff=str(out_diff),
            )
            self.assertEqual(result["schema_version"], 1)
            self.assertTrue(out_diff.is_file())
            saved = out_diff.read_text(encoding="utf-8")
            self.assertIn("diff --git a/src/calc.py b/src/calc.py", saved)
            self.assertIn("+def add(a: int, b: int) -> int:", saved)

            # Re-parsing the saved diff yields matching stats.
            reparsed = triage.analyze_unified_diff(saved, source_type="patch_file")
            self.assertEqual(reparsed["summary"]["effective_files"], result["summary"]["effective_files"])
            self.assertEqual(reparsed["summary"]["effective_lines"], result["summary"]["effective_lines"])

    def test_save_diff_local_git_working_and_all_includes_untracked(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            repo.mkdir()
            _init_git_repo(repo)
            _git(repo, "checkout", "-b", "feat/work", "-q")
            (repo / "tracked.py").write_text("x = 1\n", encoding="utf-8")
            _git(repo, "add", "tracked.py")
            _git(repo, "commit", "-q", "-m", "feat: tracked")

            # Uncommitted edit to tracked file + untracked text, empty, and binary files.
            (repo / "tracked.py").write_text("x = 2\n", encoding="utf-8")
            (repo / "new_untracked.ts").write_text("export const v = 42;\nexport const w = 99;\n", encoding="utf-8")
            (repo / "empty_untracked.py").write_text("", encoding="utf-8")
            (repo / "img.bin").write_bytes(b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR")

            working_diff = Path(tmp) / "out" / "working.diff"
            res_working = triage.analyze_repo(
                repo_path=str(repo),
                base="main",
                mode="working",
                save_diff=str(working_diff),
            )
            saved_working = working_diff.read_text(encoding="utf-8")
            self.assertIn("diff --git a/tracked.py b/tracked.py", saved_working)
            self.assertIn("diff --git a/new_untracked.ts b/new_untracked.ts", saved_working)
            self.assertIn("@@ -0,0 +1,2 @@", saved_working)
            self.assertIn("+export const v = 42;", saved_working)
            self.assertIn("diff --git a/empty_untracked.py b/empty_untracked.py", saved_working)
            self.assertIn("Binary files /dev/null and b/img.bin differ", saved_working)

            # Synthetic diff should parse cleanly with _parse_unified_diff.
            parsed = triage._parse_unified_diff(saved_working)
            by_path = {entry["path"]: entry for entry in parsed}
            self.assertIn("new_untracked.ts", by_path)
            self.assertEqual(by_path["new_untracked.ts"]["status"], "A")
            self.assertEqual(by_path["new_untracked.ts"]["added"], 2)
            self.assertIn("img.bin", by_path)
            self.assertTrue(by_path["img.bin"]["is_binary"])
            self.assertEqual(res_working["summary"]["total_files"], 4)

            # Mode "all" also includes committed + working + untracked.
            all_diff = Path(tmp) / "out" / "all.diff"
            res_all = triage.analyze_repo(
                repo_path=str(repo),
                base="main",
                mode="all",
                save_diff=str(all_diff),
            )
            saved_all = all_diff.read_text(encoding="utf-8")
            self.assertIn("+x = 2", saved_all)
            self.assertIn("+export const v = 42;", saved_all)
            self.assertEqual(res_all["summary"]["total_files"], 4)

    def test_save_diff_patch_file_path(self) -> None:
        patch_text = (
            "diff --git a/app.py b/app.py\r\n"
            "index 1111111..2222222 100644\r\n"
            "--- a/app.py\r\n"
            "+++ b/app.py\r\n"
            "@@ -1,2 +1,3 @@\r\n"
            " def hello():\r\n"
            "-    return 'hi'\r\n"
            "+    return 'hello'\r\n"
            "+# end\r\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            in_patch = Path(tmp) / "in.patch"
            out_diff = Path(tmp) / "sub" / "out.diff"
            in_patch.write_bytes(patch_text.encode("utf-8"))

            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "pr_diff_triage.py"),
                    "--patch-file",
                    str(in_patch),
                    "--save-diff",
                    str(out_diff),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            data = json.loads(proc.stdout)
            self.assertEqual(data["summary"]["languages_detected"], ["python"])
            self.assertTrue(out_diff.is_file())
            saved = out_diff.read_bytes()
            self.assertNotIn(b"\r\n", saved)
            self.assertIn(b"+    return 'hello'\n", saved)

    def test_save_diff_pr_path_mocked_gh(self) -> None:
        view_json = json.dumps({
            "number": 42,
            "title": "feat: sample",
            "url": "https://github.com/org/repo/pull/42",
            "baseRefName": "main",
            "headRefName": "feat/sample",
            "additions": 3,
            "deletions": 1,
        }).encode("utf-8")
        pr_diff = (
            "diff --git a/src/service.go b/src/service.go\n"
            "new file mode 100644\n"
            "--- /dev/null\n"
            "+++ b/src/service.go\n"
            "@@ -0,0 +1,3 @@\n"
            "+package service\n"
            "+func Ping() string { return \"ok\" }\n"
            "+// done\n"
        ).encode("utf-8")

        def fake_run(cmd, **_kwargs):
            if cmd[:3] == ["gh", "pr", "view"]:
                return subprocess.CompletedProcess(cmd, 0, stdout=view_json, stderr=b"")
            if cmd[:3] == ["gh", "pr", "diff"]:
                return subprocess.CompletedProcess(cmd, 0, stdout=pr_diff, stderr=b"")
            raise AssertionError(f"Unexpected cmd: {cmd}")

        with tempfile.TemporaryDirectory() as tmp:
            out_diff = Path(tmp) / "pr_cache" / "pr42.diff"
            with mock.patch.object(triage.subprocess, "run", side_effect=fake_run):
                result = triage.analyze_pr(pr_ref="42", save_diff=str(out_diff))
            self.assertTrue(out_diff.is_file())
            self.assertEqual(out_diff.read_text(encoding="utf-8"), pr_diff.decode("utf-8"))
            self.assertEqual(result["meta"]["source_type"], "github_pr")
            self.assertEqual(result["summary"]["languages_detected"], ["go"])

    def test_save_diff_error_returns_exit_code_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            in_patch = Path(tmp) / "in.patch"
            in_patch.write_text(
                "diff --git a/a.py b/a.py\n--- /dev/null\n+++ b/a.py\n@@ -0,0 +1,1 @@\n+x = 1\n",
                encoding="utf-8",
            )
            # Passing an existing directory as --save-diff fails cleanly with exit code 2.
            proc = subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "pr_diff_triage.py"),
                    "--patch-file",
                    str(in_patch),
                    "--save-diff",
                    tmp,
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 2)
            self.assertIn("--save-diff", proc.stderr)


class TestLanguagesDetected(unittest.TestCase):
    def test_languages_sorted_by_significance_and_excludes_skip_files(self) -> None:
        diff_text = "\n".join([
            "diff --git a/src/app.py b/src/app.py",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/src/app.py",
            "@@ -0,0 +1,2 @@",
            "+def run():",
            "+    return 1",
            "diff --git a/tests/test_app.py b/tests/test_app.py",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/tests/test_app.py",
            "@@ -0,0 +1,2 @@",
            "+def test_run():",
            "+    assert True",
            "diff --git a/web/index.ts b/web/index.ts",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/web/index.ts",
            "@@ -0,0 +1,2 @@",
            "+export const x = 1;",
            "+export const y = 2;",
            "diff --git a/docs/guide.md b/docs/guide.md",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/docs/guide.md",
            "@@ -0,0 +1,3 @@",
            "+# Guide",
            "+line 1",
            "+line 2",
            "diff --git a/src/api/client.gen.rs b/src/api/client.gen.rs",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/src/api/client.gen.rs",
            "@@ -0,0 +1,2 @@",
            "+// DO NOT EDIT",
            "+pub fn gen() {}",
            "diff --git a/schema/api.proto b/schema/api.proto",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/schema/api.proto",
            "@@ -0,0 +1,1 @@",
            "+syntax = \"proto3\";",
            "diff --git a/uv.lock b/uv.lock",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/uv.lock",
            "@@ -0,0 +1,2 @@",
            "+version = 1",
            "+name = \"foo\"",
        ]) + "\n"

        res = triage.analyze_unified_diff(diff_text)
        langs = res["summary"]["languages_detected"]
        # python (1 must_read, 2 total) > typescript (1 must_read, 1 total, 2 lines)
        # > protobuf (1 must_read, 1 total, 1 line) > markdown (0 must_read, 1 total).
        # rust (safe_to_skip codegen) and lockfile must NOT appear.
        self.assertEqual(langs, ["python", "typescript", "protobuf", "markdown"])
        self.assertNotIn("rust", langs)

    def test_special_basenames_and_empty_diff(self) -> None:
        empty_res = triage.analyze_unified_diff("")
        self.assertEqual(empty_res["summary"]["languages_detected"], [])
        self.assertEqual(empty_res["summary"]["risk_notes"], [])

        diff_text = "\n".join([
            "diff --git a/Dockerfile.prod b/Dockerfile.prod",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/Dockerfile.prod",
            "@@ -0,0 +1,2 @@",
            "+FROM python:3.12",
            "+RUN echo ok",
            "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/.github/workflows/ci.yml",
            "@@ -0,0 +1,2 @@",
            "+name: CI",
            "+on: push",
        ]) + "\n"
        res = triage.analyze_unified_diff(diff_text)
        self.assertEqual(sorted(res["summary"]["languages_detected"]), ["dockerfile", "yaml"])


class TestLowCognitiveLoadSizeSEscalation(unittest.TestCase):
    def test_small_risk_path_stays_size_s_with_risk_note(self) -> None:
        diff_text = "\n".join([
            "diff --git a/src/auth/token.py b/src/auth/token.py",
            "index 111..222 100644",
            "--- a/src/auth/token.py",
            "+++ b/src/auth/token.py",
            "@@ -1,4 +1,6 @@",
            " import hmac",
            " def verify(a: str, b: str) -> bool:",
            "-    return a == b",
            "+    if not a or not b:",
            "+        return False",
            "+    return hmac.compare_digest(a, b)",
        ]) + "\n"
        res = triage.analyze_unified_diff(diff_text)
        self.assertEqual(res["summary"]["provisional_size"], "S")
        self.assertTrue(res["summary"]["risk_notes"])
        self.assertIn("src/auth/token.py", res["summary"]["risk_notes"][0])
        self.assertIn("size_s_risk_callout_needed", res["ai_override_guidance"]["must_verify"])

    def test_small_ci_workflow_stays_size_s_with_risk_note(self) -> None:
        diff_text = "\n".join([
            "diff --git a/.github/workflows/ci.yml b/.github/workflows/ci.yml",
            "index 111..222 100644",
            "--- a/.github/workflows/ci.yml",
            "+++ b/.github/workflows/ci.yml",
            "@@ -1,3 +1,5 @@",
            " name: CI",
            "+concurrency:",
            "+  cancel-in-progress: true",
        ]) + "\n"
        res = triage.analyze_unified_diff(diff_text)
        self.assertEqual(res["summary"]["provisional_size"], "S")
        self.assertTrue(res["summary"]["risk_notes"])
        self.assertIn(".github/workflows/ci.yml", res["summary"]["risk_notes"][0])

    def test_small_migration_file_hard_escalates_to_size_m(self) -> None:
        diff_text = "\n".join([
            "diff --git a/db/migrations/003_add_index.sql b/db/migrations/003_add_index.sql",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/db/migrations/003_add_index.sql",
            "@@ -0,0 +1,3 @@",
            "+CREATE INDEX idx_orders_status",
            "+  ON orders (status);",
            "+-- end",
        ]) + "\n"
        res = triage.analyze_unified_diff(diff_text)
        self.assertEqual(res["summary"]["provisional_size"], "M")
        warning_codes = {w["code"] for w in res["warnings"]}
        self.assertIn("MIGRATION_FILE", warning_codes)
        self.assertIn("migration_compatibility_check", res["ai_override_guidance"]["must_verify"])

    def test_small_test_skip_hard_escalates_to_size_m(self) -> None:
        diff_text = "\n".join([
            "diff --git a/tests/test_auth.py b/tests/test_auth.py",
            "index 111..222 100644",
            "--- a/tests/test_auth.py",
            "+++ b/tests/test_auth.py",
            "@@ -1,3 +1,5 @@",
            "+import pytest",
            "+@pytest.mark.skip(reason='flaky')",
            " def test_login():",
            "     assert True",
        ]) + "\n"
        res = triage.analyze_unified_diff(diff_text)
        self.assertEqual(res["summary"]["provisional_size"], "M")
        warning_codes = {w["code"] for w in res["warnings"]}
        self.assertIn("TEST_SKIP_OR_ASSERTION_REMOVAL", warning_codes)

    def test_small_manual_gen_edit_hard_escalates_to_size_m(self) -> None:
        diff_text = "\n".join([
            "diff --git a/src/api/client.gen.py b/src/api/client.gen.py",
            "index 111..222 100644",
            "--- a/src/api/client.gen.py",
            "+++ b/src/api/client.gen.py",
            "@@ -1,4 +1,5 @@",
            " # DO NOT EDIT",
            " class Client:",
            "-    timeout = 10",
            "+    # TODO: hotfix",
            "+    timeout = 25",
        ]) + "\n"
        res = triage.analyze_unified_diff(diff_text)
        self.assertEqual(res["summary"]["provisional_size"], "M")
        warning_codes = {w["code"] for w in res["warnings"]}
        self.assertIn("SUSPECTED_MANUAL_GEN_EDIT", warning_codes)

    def test_docs_under_migrations_dir_not_flagged_as_migration_file(self) -> None:
        diff_text = "\n".join([
            "diff --git a/docs/migrations/README.md b/docs/migrations/README.md",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/docs/migrations/README.md",
            "@@ -0,0 +1,3 @@",
            "+# Migration Guide",
            "+Run alembic upgrade head.",
            "+Done.",
        ]) + "\n"
        res = triage.analyze_unified_diff(diff_text)
        self.assertEqual(res["summary"]["provisional_size"], "S")
        warning_codes = {w["code"] for w in res["warnings"]}
        self.assertNotIn("MIGRATION_FILE", warning_codes)

    def test_larger_diff_or_multi_layer_still_escalates_to_size_m(self) -> None:
        diff_text = "\n".join([
            "diff --git a/src/auth/token.py b/src/auth/token.py",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/src/auth/token.py",
            "@@ -0,0 +1,2 @@",
            "+def verify():",
            "+    return True",
            "diff --git a/src/api/handler.py b/src/api/handler.py",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/src/api/handler.py",
            "@@ -0,0 +1,2 @@",
            "+def handle():",
            "+    return 200",
        ]) + "\n"
        res = triage.analyze_unified_diff(diff_text)
        # 2 distinct code layers (api + domain_core) -> Size M
        self.assertEqual(res["summary"]["provisional_size"], "M")

    def test_text_report_includes_languages_and_risk_notes(self) -> None:
        diff_text = "\n".join([
            "diff --git a/src/auth/token.py b/src/auth/token.py",
            "new file mode 100644",
            "--- /dev/null",
            "+++ b/src/auth/token.py",
            "@@ -0,0 +1,2 @@",
            "+def check() -> bool:",
            "+    return True",
        ]) + "\n"
        res = triage.analyze_unified_diff(diff_text)
        report = triage.render_text_report(res)
        self.assertIn("Languages: python", report)
        self.assertIn("Risk Notes:", report)
        self.assertIn("src/auth/token.py", report)


if __name__ == "__main__":
    unittest.main()
