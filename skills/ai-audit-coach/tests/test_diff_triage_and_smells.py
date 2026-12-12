"""Behavioral tests for diff_triage.py and smell_detector.py (including edge cases and waivers)."""

from __future__ import annotations

from pathlib import Path
import sys
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from diff_triage import parse_unified_diff, triage_diff  # noqa: E402
from smell_detector import scan_diff_files  # noqa: E402


class TestDiffTriage(unittest.TestCase):
    def test_empty_diff_produces_valid_mermaid_and_empty_files(self) -> None:
        result = triage_diff("   \n\n  ")
        self.assertEqual(result.files, ())
        self.assertEqual(result.critical_files, [])
        self.assertEqual(result.boilerplate_files, [])
        self.assertTrue(result.dataflow_mermaid.startswith("flowchart LR"))

    def test_boilerplate_only_diff_classified_cleanly(self) -> None:
        diff_text = "\n".join(
            [
                "diff --git a/package-lock.json b/package-lock.json",
                "--- a/package-lock.json",
                "+++ b/package-lock.json",
                "@@ -1,3 +1,3 @@",
                ' {',
                '-  "version": "1.0.0"',
                '+  "version": "1.0.1"',
                ' }',
                "diff --git a/assets/logo.png b/assets/logo.png",
                "Binary files a/assets/logo.png and b/assets/logo.png differ",
                "diff --git a/dist/bundle.min.js b/dist/bundle.min.js",
                "--- a/dist/bundle.min.js",
                "+++ b/dist/bundle.min.js",
                "@@ -1,1 +1,1 @@",
                "-var a=1;",
                "+var a=2;",
                "diff --git a/src/formatOnly.ts b/src/formatOnly.ts",
                "--- a/src/formatOnly.ts",
                "+++ b/src/formatOnly.ts",
                "@@ -1,2 +1,2 @@",
                "-export const greeting = 'hello';",
                '+export const greeting = "hello"',
            ]
        )
        result = triage_diff(diff_text)
        self.assertEqual(len(result.files), 4)
        self.assertEqual(result.critical_files, [])
        self.assertEqual(len(result.boilerplate_files), 4)
        self.assertTrue(result.dataflow_mermaid.startswith("flowchart LR"))
        self.assertIn("ボイラープレートのみ", result.dataflow_mermaid)

    def test_mixed_diff_orders_critical_first_and_builds_layered_dataflow(self) -> None:
        diff_text = "\n".join(
            [
                "diff --git a/package-lock.json b/package-lock.json",
                "--- a/package-lock.json",
                "+++ b/package-lock.json",
                "@@ -1,2 +1,2 @@",
                '-  "lockfileVersion": 2',
                '+  "lockfileVersion": 3',
                "diff --git a/workbench/pages/AuditView.tsx b/workbench/pages/AuditView.tsx",
                "--- a/workbench/pages/AuditView.tsx",
                "+++ b/workbench/pages/AuditView.tsx",
                "@@ -10,2 +10,3 @@",
                " export function AuditView() {",
                "+  const title = 'Audit';",
                "   return <h1>{title}</h1>;",
                "diff --git a/workbench/routes/api/sessions.ts b/workbench/routes/api/sessions.ts",
                "--- a/workbench/routes/api/sessions.ts",
                "+++ b/workbench/routes/api/sessions.ts",
                "@@ -5,2 +5,3 @@",
                " export default async function handler() {",
                "+  return { ok: true };",
                " }",
                "diff --git a/workbench/db/schema.ts b/workbench/db/schema.ts",
                "--- a/workbench/db/schema.ts",
                "+++ b/workbench/db/schema.ts",
                "@@ -1,1 +1,2 @@",
                " export const sessions = {};",
                "+export const attempts = {};",
                "diff --git a/workbench/tests/sessions.test.ts b/workbench/tests/sessions.test.ts",
                "--- a/workbench/tests/sessions.test.ts",
                "+++ b/workbench/tests/sessions.test.ts",
                "@@ -1,1 +1,2 @@",
                " import { describe } from 'vitest';",
                "+describe('sessions', () => {});",
            ]
        )
        result = triage_diff(diff_text)
        self.assertEqual(len(result.critical_files), 4)
        self.assertEqual(len(result.boilerplate_files), 1)
        # Boilerplate is placed after critical files
        self.assertEqual(result.files[-1].path, "package-lock.json")
        self.assertEqual(result.files[-1].importance, "boilerplate")
        # Check exact added line highlightRange
        api_file = next(f for f in result.critical_files if f.path == "workbench/routes/api/sessions.ts")
        self.assertEqual(api_file.parsed.highlight_range, (6, 6))
        # Check Mermaid layers
        self.assertIn("UI --> API", result.dataflow_mermaid)
        self.assertIn("API --> DB", result.dataflow_mermaid)
        self.assertIn("TEST -. 検証 .->", result.dataflow_mermaid)


class TestSmellDetector(unittest.TestCase):
    def test_detects_security_slop_architecture_and_testing_smells(self) -> None:
        diff_text = "\n".join(
            [
                "diff --git a/workbench/routes/api/import.ts b/workbench/routes/api/import.ts",
                "--- a/workbench/routes/api/import.ts",
                "+++ b/workbench/routes/api/import.ts",
                "@@ -1,2 +1,18 @@",
                " import path from 'node:path';",
                " export async function handle(req: any) {",
                "+  // increment counter",
                "+  const payload = req.body as any;",
                "+  const target = path.join(BASE_DIR, req.query.filePath);",
                "+  const res = await fetch(req.body.webhookUrl);",
                "+  const sql = `SELECT * FROM sessions WHERE id = '${req.params.id}'`;",
                "+  const nums = [0, 1, null].filter(Boolean);",
                "+  try {",
                "+    return { target, res, sql, nums };",
                "+  } catch (err) {",
                "+    return { stack: err.stack };",
                "+  }",
                "+  try { doWork(); } catch (e) {}",
                "+}",
                "diff --git a/workbench/pages/Timer.tsx b/workbench/pages/Timer.tsx",
                "--- a/workbench/pages/Timer.tsx",
                "+++ b/workbench/pages/Timer.tsx",
                "@@ -1,2 +1,8 @@",
                " import { useEffect, useState } from 'react';",
                " export function Timer({ elapsed }: { elapsed: number }) {",
                "+  const [rem, setRem] = useState(60);",
                "+  useEffect(() => {",
                "+    setRem(60 - elapsed);",
                "+  }, [elapsed]);",
                "+  return <div dangerouslySetInnerHTML={{ __html: String(rem) }} />;",
                " }",
                "diff --git a/workbench/tests/import.test.ts b/workbench/tests/import.test.ts",
                "--- a/workbench/tests/import.test.ts",
                "+++ b/workbench/tests/import.test.ts",
                "@@ -1,2 +1,7 @@",
                " import { expect, it, vi } from 'vitest';",
                " it('checks gate', () => {",
                "+  const gateMock = vi.fn().mockReturnValue(true);",
                "+  expect(gateMock()).toBe(true);",
                "+  const rec = { id: 'x' } as unknown as MasteryRecord;",
                "+  expect(true).toBe(true);",
                " });",
            ]
        )
        triage = triage_diff(diff_text)
        findings = scan_diff_files(triage.files, critical_only=True)
        detected_ids = {f.pattern_id for f in findings}

        for expected_id in ("L1-01", "L1-02", "L1-05", "L2-02", "L3-02", "L3-03", "L3-04", "L3-06", "L4-02", "L4-03", "L4-04"):
            self.assertIn(expected_id, detected_ids, f"{expected_id} が検出されませんでした: {detected_ids}")

    def test_detects_python_shell_true_and_silent_except(self) -> None:
        diff_text = "\n".join(
            [
                "diff --git a/scripts/runner.py b/scripts/runner.py",
                "--- a/scripts/runner.py",
                "+++ b/scripts/runner.py",
                "@@ -1,2 +1,7 @@",
                " import subprocess",
                " def run(cmd: str) -> None:",
                "+    try:",
                "+        subprocess.run(cmd, shell=True)",
                "+    except Exception:",
                "+        pass",
            ]
        )
        parsed = parse_unified_diff(diff_text)
        findings = scan_diff_files(parsed)
        detected = {f.pattern_id for f in findings}
        self.assertIn("L3-04", detected)
        self.assertIn("L1-01", detected)

    def test_waivers_avoid_false_positives_on_idiomatic_and_guarded_code(self) -> None:
        clean_diff = "\n".join(
            [
                "diff --git a/workbench/routes/api/safe.ts b/workbench/routes/api/safe.ts",
                "--- a/workbench/routes/api/safe.ts",
                "+++ b/workbench/routes/api/safe.ts",
                "@@ -1,2 +1,22 @@",
                " import path from 'node:path';",
                " export async function safeLoad(filePath: string, items: Array<number | null>) {",
                "+  // 理由: レート制限を回避するため直列で実行する",
                "+  for (const item of items) {",
                "+    await sendItem(item);",
                "+  }",
                "+  const valid = items.filter((x) => x != null);",
                "+  const baseReal = await fs.realpath(BASE_DIR);",
                "+  const resolved = await fs.realpath(path.join(baseReal, filePath));",
                "+  if (!resolved.startsWith(baseReal)) throw new Error('outside base');",
                "+  const ALLOWED_HOSTS = new Set(['localhost']);",
                "+  const urlObj = new URL(targetUrl);",
                "+  if (!ALLOWED_HOSTS.has(urlObj.hostname)) throw new Error('blocked');",
                "+  const res = await fetch(targetUrl);",
                "+  try {",
                "+    return { valid, res };",
                "+  } catch (err) {",
                "+    throw new Error('safeLoad failed', { cause: err });",
                "+  }",
                "+  // audit-waiver: telemetry fire-and-forget",
                "+  try { emitMetric(); } catch (e) {}",
                " }",
            ]
        )
        parsed = parse_unified_diff(clean_diff)
        findings = scan_diff_files(parsed)
        self.assertEqual(
            findings,
            [],
            f"免除・安全コードに対して誤検出が発生しました: {findings}",
        )


if __name__ == "__main__":
    unittest.main()
