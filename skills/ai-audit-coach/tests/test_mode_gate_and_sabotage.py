"""Behavioral tests for mode_gate.py, SSRF/git security, bundle, and sabotage CLI."""

from __future__ import annotations

from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import threading
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
SKILL_ROOT = Path(__file__).resolve().parent.parent
ATLAS_PATH = SKILL_ROOT / "atlas" / "patterns.json"
COACH_SCRIPT = SCRIPTS_DIR / "coach.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from coach import (  # noqa: E402
    EXPECTED_PATTERN_LEVEL_LENS,
    SABOTAGE_SPECS,
    SecurityValidationError,
    build_sabotage_bundle,
    build_session_bundle,
    fetch_mastery_from_workbench,
    load_atlas,
    push_session_to_workbench,
    validate_git_range,
    validate_local_workbench_url,
)
from diff_triage import parse_unified_diff  # noqa: E402
from mode_gate import (  # noqa: E402
    DOJO_GATE_EXIT_CODE,
    MasteryRecord,
    ModeGateError,
    assert_dojo_eligible,
    compute_next_mastery,
    default_mastery_record,
    parse_mastery_payload,
    select_bundle_mode,
    select_mode,
)


def _make_record(
    pattern_id: str,
    *,
    stage: str = "unseen",
    learn_completed: int = 0,
    guided_clears: int = 0,
    dojo_clears: int = 0,
    dojo_misses: int = 0,
    total_hints_used: int = 0,
    interval_days: int = 0,
    next_review_at: str | None = None,
) -> MasteryRecord:
    return MasteryRecord(
        pattern_id=pattern_id,
        stage=stage,  # type: ignore[arg-type]
        learn_completed=learn_completed,
        guided_clears=guided_clears,
        dojo_clears=dojo_clears,
        dojo_misses=dojo_misses,
        total_hints_used=total_hints_used,
        interval_days=interval_days,
        next_review_at=next_review_at,
        updated_at="2026-12-12T00:00:00Z",
    )


class TestModeGate(unittest.TestCase):
    def test_select_mode_and_bundle_mode_enforce_iron_rule(self) -> None:
        now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
        mastery = {
            "L1-01": _make_record(
                "L1-01",
                stage="guided_2",
                learn_completed=1,
                guided_clears=2,
                interval_days=1,
                next_review_at="2026-12-12T10:00:00Z",  # due
            ),
            "L1-02": _make_record(
                "L1-02",
                stage="guided_2",
                learn_completed=1,
                guided_clears=2,
                interval_days=7,
                next_review_at="2026-12-19T12:00:00Z",  # future (not due)
            ),
            "L1-03": _make_record(
                "L1-03",
                stage="guided_1",
                learn_completed=1,
                guided_clears=1,
            ),
            "L1-04": _make_record(
                "L1-04",
                stage="learned",
                learn_completed=1,
                guided_clears=0,
            ),
        }

        self.assertEqual(select_mode("L3-01", mastery, now=now), "learn")
        self.assertEqual(select_mode("L1-04", mastery, now=now), "guided")
        self.assertEqual(select_mode("L1-03", mastery, now=now), "guided")
        self.assertEqual(select_mode("L1-02", mastery, now=now), "guided")
        self.assertEqual(select_mode("L1-01", mastery, now=now), "dojo")

        # Multi-pattern bundles always pick the most protective mode
        self.assertEqual(select_bundle_mode(["L1-01", "L3-01"], mastery, now=now), "learn")
        self.assertEqual(select_bundle_mode(["L1-01", "L1-03"], mastery, now=now), "guided")
        self.assertEqual(select_bundle_mode(["L1-01"], mastery, now=now), "dojo")

    def test_assert_dojo_eligible_rejects_below_two_guided_clears(self) -> None:
        mastery = {
            "L1-01": _make_record("L1-01", stage="guided_1", learn_completed=1, guided_clears=1),
            "L1-02": _make_record("L1-02", stage="unseen", learn_completed=0, guided_clears=2),
            "L1-04": _make_record("L1-04", stage="guided_2", learn_completed=1, guided_clears=2),
        }
        for blocked_id in ("L3-01", "L1-01", "L1-02"):
            with self.assertRaises(ModeGateError) as ctx:
                assert_dojo_eligible(blocked_id, mastery)
            self.assertEqual(ctx.exception.exit_code, DOJO_GATE_EXIT_CODE)

        eligible = assert_dojo_eligible("L1-04", mastery)
        self.assertEqual(eligible.pattern_id, "L1-04")

    def test_spaced_repetition_progression_and_miss_reset(self) -> None:
        t0 = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
        rec = default_mastery_record("L1-01", now=t0)

        # Learn -> Guided 1 -> Guided 2
        rec = compute_next_mastery(rec, mode="learn", passed=True, now=t0)
        self.assertEqual((rec.stage, rec.learn_completed, rec.guided_clears), ("learned", 1, 0))

        rec = compute_next_mastery(rec, mode="guided", passed=True, hints_used=1, now=t0)
        self.assertEqual((rec.stage, rec.guided_clears, rec.total_hints_used), ("guided_1", 1, 1))

        # Dojo before 2nd guided clear MUST fail
        with self.assertRaises(ModeGateError):
            compute_next_mastery(rec, mode="dojo", passed=True, now=t0)

        rec = compute_next_mastery(rec, mode="guided", passed=True, hints_used=0, now=t0)
        self.assertEqual((rec.stage, rec.guided_clears, rec.interval_days), ("guided_2", 2, 1))

        # Dojo hits: 1 -> 3 -> 7 -> 14 -> 30 -> 30
        expected_intervals = [3, 7, 14, 30, 30]
        for expected_days in expected_intervals:
            rec = compute_next_mastery(rec, mode="dojo", passed=True, now=t0)
            self.assertEqual(rec.stage, "mastered")
            self.assertEqual(rec.interval_days, expected_days)

        # Dojo miss resets interval to 1 day and increments dojo_misses
        rec = compute_next_mastery(rec, mode="dojo", passed=False, now=t0)
        self.assertEqual(rec.stage, "guided_2")
        self.assertEqual(rec.interval_days, 1)
        self.assertEqual(rec.dojo_misses, 1)

    def test_parse_mastery_payload_supports_array_wrapper_and_map(self) -> None:
        raw_rec = _make_record("L1-01", stage="guided_2", learn_completed=1, guided_clears=2).to_dict()
        self.assertIn("L1-01", parse_mastery_payload([raw_rec]))
        self.assertIn("L1-01", parse_mastery_payload({"mastery": [raw_rec], "due": []}))
        self.assertIn("L1-01", parse_mastery_payload({"L1-01": raw_rec}))


class TestSecurityValidation(unittest.TestCase):
    def test_workbench_url_allows_only_localhost_http(self) -> None:
        self.assertEqual(validate_local_workbench_url("http://localhost:5173/"), "http://localhost:5173")
        self.assertEqual(validate_local_workbench_url("http://127.0.0.1:5173"), "http://127.0.0.1:5173")
        self.assertEqual(validate_local_workbench_url("http://[::1]:5173"), "http://[::1]:5173")

        forbidden_urls = [
            "http://example.com:5173",
            "http://169.254.169.254/latest/meta-data",
            "http://127.0.0.2:5173",
            "http://0.0.0.0:5173",
            "http://localhost.evil.com:5173",
            "http://localhost@evil.com:5173",
            "https://localhost:5173",
            "file:///etc/passwd",
            "http://[::ffff:127.0.0.1]:5173",
            "",
        ]
        for bad_url in forbidden_urls:
            with self.assertRaises(SecurityValidationError, msg=f"拒否すべき URL が通過しました: {bad_url}"):
                validate_local_workbench_url(bad_url)

    def test_git_range_rejects_option_injection(self) -> None:
        self.assertEqual(validate_git_range("main..HEAD"), "main..HEAD")
        self.assertEqual(validate_git_range("HEAD~2..HEAD"), "HEAD~2..HEAD")
        for bad_range in ("--upload-pack=evil", "-p", "main..HEAD; rm -rf /", ""):
            with self.assertRaises(SecurityValidationError):
                validate_git_range(bad_range)

    def test_cli_rejects_external_push_and_workbench_urls(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            diff_file = Path(tmp) / "empty.patch"
            diff_file.write_text("", encoding="utf-8")

            proc_push = subprocess.run(
                [
                    sys.executable,
                    str(COACH_SCRIPT),
                    "bundle",
                    "--diff-file",
                    str(diff_file),
                    "--feature",
                    "SSRF test",
                    "--push",
                    "http://169.254.169.254",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc_push.returncode, 0)
            self.assertIn("SECURITY ERROR", proc_push.stderr)

            proc_wb = subprocess.run(
                [
                    sys.executable,
                    str(COACH_SCRIPT),
                    "sabotage",
                    "--pattern",
                    "L1-01",
                    "--workbench-url",
                    "http://evil.example.com",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertNotEqual(proc_wb.returncode, 0)
            self.assertIn("SECURITY ERROR", proc_wb.stderr)


class TestSabotageAndBundleCLI(unittest.TestCase):
    def test_sabotage_cli_exits_2_when_guided_clears_below_2_and_0_when_eligible(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            blocked_mastery = Path(tmp) / "blocked.json"
            eligible_mastery = Path(tmp) / "eligible.json"
            blocked_out = Path(tmp) / "should_not_exist.json"
            eligible_out = Path(tmp) / "dojo_bundle.json"

            blocked_mastery.write_text(
                json.dumps(
                    [_make_record("L1-01", stage="guided_1", learn_completed=1, guided_clears=1).to_dict()]
                ),
                encoding="utf-8",
            )
            eligible_mastery.write_text(
                json.dumps(
                    [_make_record("L1-01", stage="guided_2", learn_completed=1, guided_clears=2).to_dict()]
                ),
                encoding="utf-8",
            )

            # 1. guidedClears == 1 -> MUST exit code 2 and NOT create --out
            proc_blocked = subprocess.run(
                [
                    sys.executable,
                    str(COACH_SCRIPT),
                    "sabotage",
                    "--pattern",
                    "L1-01",
                    "--mastery-json",
                    str(blocked_mastery),
                    "--out",
                    str(blocked_out),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_blocked.returncode, 2, msg=proc_blocked.stderr)
            self.assertFalse(blocked_out.exists())

            # 2. unseen (no mastery file) -> MUST also exit code 2
            proc_unseen = subprocess.run(
                [sys.executable, str(COACH_SCRIPT), "sabotage", "--pattern", "L3-03"],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_unseen.returncode, 2)

            # 3. guidedClears == 2 -> MUST exit code 0 and emit valid Dojo SessionBundle
            proc_ok = subprocess.run(
                [
                    sys.executable,
                    str(COACH_SCRIPT),
                    "sabotage",
                    "--pattern",
                    "L1-01",
                    "--mastery-json",
                    str(eligible_mastery),
                    "--out",
                    str(eligible_out),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_ok.returncode, 0, msg=proc_ok.stderr)
            self.assertTrue(eligible_out.exists())
            bundle = json.loads(eligible_out.read_text(encoding="utf-8"))
            self.assertEqual(bundle["mode"], "dojo")
            self.assertEqual(bundle["primaryPatternIds"], ["L1-01"])
            self.assertEqual(bundle["candidatePatternIds"], [])
            self.assertEqual(len(bundle["guidedHints"]), 3)

    def test_all_20_sabotage_templates_have_consistent_diff_line_numbers(self) -> None:
        patterns = load_atlas(ATLAS_PATH)
        self.assertEqual(set(SABOTAGE_SPECS), set(EXPECTED_PATTERN_LEVEL_LENS))
        eligible_map = {
            pid: _make_record(pid, stage="guided_2", learn_completed=1, guided_clears=2)
            for pid in EXPECTED_PATTERN_LEVEL_LENS
        }
        generated_all = []
        for pid in sorted(EXPECTED_PATTERN_LEVEL_LENS):
            bundle = build_sabotage_bundle(
                pattern_id=pid,
                patterns=patterns,
                mastery_map=eligible_map,
            )
            generated_all.append(bundle)
            self.assertEqual(bundle["mode"], "dojo")
            self.assertTrue(bundle["dataflowMermaid"].startswith("flowchart LR"))
            critical_file = next(f for f in bundle["files"] if f["importance"] == "critical")
            parsed = parse_unified_diff(critical_file["diff"])[0]
            new_lines = parsed.new_line_numbers
            gt = bundle["groundTruth"][0]
            self.assertIn(gt["startLine"], new_lines, f"{pid} startLine out of diff range")
            self.assertIn(gt["endLine"], new_lines, f"{pid} endLine out of diff range")
            for ann in bundle["learnAnnotations"]:
                self.assertIn(ann["line"], new_lines, f"{pid} annotation line out of diff range")

        from coach import validate_atlas_and_samples

        with tempfile.TemporaryDirectory() as tmp:
            sabotage_samples = Path(tmp) / "sabotage_all.json"
            sabotage_samples.write_text(json.dumps(generated_all, ensure_ascii=False), encoding="utf-8")
            errors = validate_atlas_and_samples(atlas_path=ATLAS_PATH, samples_path=sabotage_samples)
            self.assertEqual(errors, [], msg="\n".join(errors))

    def test_bundle_never_emits_dojo_for_unseen_patterns_and_works_with_real_git_repo(self) -> None:
        patterns = load_atlas(ATLAS_PATH)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "demo_repo"
            repo.mkdir()
            subprocess.run(["git", "init", "-b", "main"], cwd=repo, check=True, capture_output=True)
            subprocess.run(["git", "config", "user.email", "test@example.com"], cwd=repo, check=True)
            subprocess.run(["git", "config", "user.name", "Test User"], cwd=repo, check=True)

            target = repo / "workbench" / "routes" / "api" / "loader.ts"
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text("export function readDiff() { return ''; }\n", encoding="utf-8")
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "init"], cwd=repo, check=True, capture_output=True)

            # Introduce path traversal + empty catch in local working tree
            target.write_text(
                "import path from 'node:path';\n"
                "export function readDiff(filePath: string) {\n"
                "  try {\n"
                "    return path.join('/base', filePath);\n"
                "  } catch (err) {}\n"
                "}\n",
                encoding="utf-8",
            )

            proc = subprocess.run(
                [
                    sys.executable,
                    str(COACH_SCRIPT),
                    "bundle",
                    "--repo",
                    str(repo),
                    "--local",
                    "--feature",
                    "差分ファイル読込の追加",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc.returncode, 0, msg=proc.stderr)
            bundle = json.loads(proc.stdout)
            # All patterns unseen -> MUST be "learn", never "dojo"
            self.assertEqual(bundle["mode"], "learn")
            self.assertIn("L3-03", bundle["primaryPatternIds"])
            self.assertIn("L1-01", bundle["primaryPatternIds"])

            # Even with direct build_session_bundle on empty diff, never crashes and stays "learn"
            empty_bundle = build_session_bundle(
                diff_text="",
                feature_title="空差分チェック",
                patterns=patterns,
                mastery_map={},
            )
            self.assertEqual(empty_bundle["mode"], "learn")
            self.assertEqual(empty_bundle["files"], [])

            # Validate the real git-diff bundle passes strict SessionBundle contract validation
            from coach import validate_atlas_and_samples

            bundle_samples_path = Path(tmp) / "generated_sessions.json"
            bundle_samples_path.write_text(json.dumps([bundle], ensure_ascii=False), encoding="utf-8")
            contract_errors = validate_atlas_and_samples(
                atlas_path=ATLAS_PATH,
                samples_path=bundle_samples_path,
            )
            self.assertEqual(contract_errors, [], msg="\n".join(contract_errors))

            # Also verify --range works safely on committed changes
            subprocess.run(["git", "add", "."], cwd=repo, check=True)
            subprocess.run(["git", "commit", "-m", "add loader"], cwd=repo, check=True, capture_output=True)
            proc_range = subprocess.run(
                [
                    sys.executable,
                    str(COACH_SCRIPT),
                    "bundle",
                    "--repo",
                    str(repo),
                    "--range",
                    "HEAD~1..HEAD",
                    "--feature",
                    "コミット範囲差分チェック",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            self.assertEqual(proc_range.returncode, 0, msg=proc_range.stderr)
            range_bundle = json.loads(proc_range.stdout)
            self.assertEqual(range_bundle["mode"], "learn")
            self.assertIn("L3-03", range_bundle["primaryPatternIds"])

    def test_sabotage_and_non_learn_bundles_never_leak_spoilers_before_lock(self) -> None:
        patterns = load_atlas(ATLAS_PATH)
        eligible_map = {
            pid: _make_record(
                pid,
                stage="guided_2",
                learn_completed=1,
                guided_clears=2,
                interval_days=1,
                next_review_at="2026-12-12T00:00:00Z",
            )
            for pid in EXPECTED_PATTERN_LEVEL_LENS
        }
        spoiler_tokens = (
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
        )

        # 1. All 20 sabotage bundles must use opaque IDs and neutral pre-lock metadata
        for pid in sorted(EXPECTED_PATTERN_LEVEL_LENS):
            bundle = build_sabotage_bundle(
                pattern_id=pid,
                patterns=patterns,
                mastery_map=eligible_map,
            )
            self.assertRegex(bundle["id"], r"^sess-dojo-\d{14}-[0-9a-f]{8}$")
            pre_lock_text = "\n".join(
                [
                    bundle["id"],
                    bundle["featureTitle"],
                    bundle["summary"],
                    bundle["dataflowMermaid"],
                    *(chk["summary"] for chk in bundle["deterministicChecks"]),
                    *(f["triageReason"] for f in bundle["files"]),
                ]
            ).lower()
            self.assertNotIn(
                pid.lower(),
                pre_lock_text,
                f"Sabotage bundle {pid} が事前表示フィールドへパターンIDを漏洩しています",
            )
            for token in spoiler_tokens:
                self.assertNotIn(
                    token,
                    pre_lock_text,
                    f"Sabotage bundle {pid} にネタバレ語句 {token!r} が含まれています",
                )

        # 2. build_session_bundle must hide primaryPatternIds from summary & checks in guided/dojo
        smelly_diff = "\n".join(
            [
                "diff --git a/workbench/routes/api/read.ts b/workbench/routes/api/read.ts",
                "--- a/workbench/routes/api/read.ts",
                "+++ b/workbench/routes/api/read.ts",
                "@@ -1,2 +1,5 @@",
                " import path from 'node:path';",
                " export function loadPatch(filePath: string) {",
                "+  try { return path.join('/base', filePath); } catch (e) {}",
                " }",
            ]
        )
        now = datetime(2026, 12, 12, 12, 0, tzinfo=timezone.utc)
        guided_map = {
            pid: _make_record(pid, stage="guided_1", learn_completed=1, guided_clears=1)
            for pid in EXPECTED_PATTERN_LEVEL_LENS
        }

        for expected_mode, m_map in (("guided", guided_map), ("dojo", eligible_map)):
            b = build_session_bundle(
                diff_text=smelly_diff,
                feature_title="パッチ取得APIの更新",
                patterns=patterns,
                mastery_map=m_map,
                now=now,
            )
            self.assertEqual(b["mode"], expected_mode)
            visible_summary = "\n".join(
                [b["id"], b["summary"], *(chk["summary"] for chk in b["deterministicChecks"])]
            )
            for pid in b["primaryPatternIds"]:
                self.assertNotIn(
                    pid,
                    visible_summary,
                    f"{expected_mode} バンドルの事前表示に {pid} が漏洩しています: {visible_summary}",
                )

        # Learn mode intentionally displays detected pattern IDs for guided onboarding
        learn_bundle = build_session_bundle(
            diff_text=smelly_diff,
            feature_title="パッチ取得APIの更新",
            patterns=patterns,
            mastery_map={},
            now=now,
        )
        self.assertEqual(learn_bundle["mode"], "learn")
        self.assertTrue(
            any(pid in learn_bundle["summary"] for pid in learn_bundle["primaryPatternIds"])
        )

    def test_localhost_http_roundtrip_and_redirect_ssrf_block(self) -> None:
        received_posts: list[dict[str, object]] = []

        class MockWorkbenchHandler(BaseHTTPRequestHandler):
            def log_message(self, format: str, *args: object) -> None:
                return

            def do_GET(self) -> None:
                if self.path == "/api/mastery":
                    body = json.dumps(
                        {
                            "mastery": [
                                _make_record(
                                    "L1-01",
                                    stage="guided_2",
                                    learn_completed=1,
                                    guided_clears=2,
                                    interval_days=1,
                                    next_review_at="2026-12-12T00:00:00Z",
                                ).to_dict()
                            ]
                        }
                    ).encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                elif self.path == "/redirect/api/mastery":
                    self.send_response(302)
                    self.send_header("Location", "http://169.254.169.254/latest/meta-data")
                    self.end_headers()
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self) -> None:
                if self.path == "/api/sessions":
                    length = int(self.headers.get("Content-Length", "0"))
                    raw = self.rfile.read(length).decode("utf-8")
                    received_posts.append(json.loads(raw))
                    resp = json.dumps({"ok": True}).encode("utf-8")
                    self.send_response(201)
                    self.send_header("Content-Type", "application/json")
                    self.send_header("Content-Length", str(len(resp)))
                    self.end_headers()
                    self.wfile.write(resp)
                else:
                    self.send_response(404)
                    self.end_headers()

        server = HTTPServer(("127.0.0.1", 0), MockWorkbenchHandler)
        port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            base_url = f"http://127.0.0.1:{port}"
            mastery_map = fetch_mastery_from_workbench(base_url)
            self.assertIn("L1-01", mastery_map)
            self.assertEqual(mastery_map["L1-01"].guided_clears, 2)

            patterns = load_atlas(ATLAS_PATH)
            dojo_bundle = build_sabotage_bundle(
                pattern_id="L1-01",
                patterns=patterns,
                mastery_map=mastery_map,
            )
            push_resp = push_session_to_workbench(base_url, dojo_bundle)
            self.assertTrue(push_resp["ok"])
            self.assertEqual(len(received_posts), 1)
            self.assertEqual(received_posts[0]["mode"], "dojo")

            # Verify 302 redirect to external/metadata host is strictly blocked
            with self.assertRaises(SecurityValidationError):
                fetch_mastery_from_workbench(f"{base_url}/redirect")
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
