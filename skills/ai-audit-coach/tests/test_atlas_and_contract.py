"""Contract tests for 100-pattern Atlas, 100 challenges, sample sessions, stack-gated brief, and rule export."""

from __future__ import annotations

import copy
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPTS_DIR = Path(__file__).resolve().parent.parent / "scripts"
SKILL_ROOT = Path(__file__).resolve().parent.parent
ATLAS_PATH = SKILL_ROOT / "atlas" / "patterns.json"
CHALLENGES_PATH = SKILL_ROOT / "atlas" / "challenges.json"
SAMPLES_PATH = SKILL_ROOT / "samples" / "sessions.json"
CONTRACT_SCHEMA_PATH = SKILL_ROOT / "schemas" / "contract.json"
COACH_SCRIPT = SCRIPTS_DIR / "coach.py"

if str(SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPTS_DIR))

from coach import (  # noqa: E402
    EXPECTED_LEVEL_COUNTS,
    EXPECTED_PATTERN_LEVEL_LENS,
    load_atlas,
    load_challenges,
    rank_pattern_cards,
    validate_atlas_and_samples,
)
from mode_gate import MasteryRecord  # noqa: E402
from rule_exporter import build_rule_export  # noqa: E402


class TestAtlasAndContract(unittest.TestCase):
    def test_real_100_atlas_challenges_and_samples_pass_contract_validation(self) -> None:
        self.assertTrue(ATLAS_PATH.exists(), f"atlas/patterns.json が見つかりません: {ATLAS_PATH}")
        self.assertTrue(CHALLENGES_PATH.exists(), f"atlas/challenges.json が見つかりません: {CHALLENGES_PATH}")
        self.assertTrue(SAMPLES_PATH.exists(), f"samples/sessions.json が見つかりません: {SAMPLES_PATH}")
        self.assertTrue(CONTRACT_SCHEMA_PATH.exists(), f"schemas/contract.json が見つかりません: {CONTRACT_SCHEMA_PATH}")

        contract = json.loads(CONTRACT_SCHEMA_PATH.read_text(encoding="utf-8"))
        self.assertEqual(contract["$defs"]["PatternAtlas"]["minItems"], 100)
        self.assertEqual(contract["$defs"]["ChallengeList"]["minItems"], 100)
        self.assertEqual(
            contract["$defs"]["PublicSessionDetail"]["properties"]["status"],
            {"$ref": "#/$defs/SessionStatus"},
        )

        errors = validate_atlas_and_samples(
            atlas_path=ATLAS_PATH,
            challenges_path=CHALLENGES_PATH,
            samples_path=SAMPLES_PATH,
        )
        self.assertEqual(errors, [], "契約違反が検出されました:\n" + "\n".join(errors))

        patterns = load_atlas(ATLAS_PATH)
        challenges = load_challenges(CHALLENGES_PATH)
        self.assertEqual(len(patterns), 100)
        self.assertEqual(len(challenges), 100)
        self.assertEqual({p["id"] for p in patterns}, set(EXPECTED_PATTERN_LEVEL_LENS))
        self.assertEqual(set(challenges.keys()), set(EXPECTED_PATTERN_LEVEL_LENS))

        # Verify level counts (20 / 28 / 32 / 20) and Core 40 / Specialized 60 split
        for lvl, exp_count in EXPECTED_LEVEL_COUNTS.items():
            lvl_cards = [p for p in patterns if p["level"] == lvl]
            self.assertEqual(len(lvl_cards), exp_count, f"Level {lvl} count mismatch")
        core_cards = [p for p in patterns if p["tier"] == "core"]
        spec_cards = [p for p in patterns if p["tier"] == "specialized"]
        self.assertEqual(len(core_cards), 40)
        self.assertEqual(len(spec_cards), 60)

        # Verify L4-04 vs L4-07 split is cleanly resolved
        by_id = {p["id"]: p for p in patterns}
        self.assertEqual(by_id["L4-04"]["detectionStrategy"], "semantic")
        self.assertEqual(by_id["L4-07"]["detectionStrategy"], "auto")

    def test_validate_atlas_cli_exits_zero_and_emits_valid_json(self) -> None:
        proc = subprocess.run(
            [sys.executable, str(COACH_SCRIPT), "validate-atlas", "--format", "json"],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        payload = json.loads(proc.stdout)
        self.assertTrue(payload["valid"], msg=json.dumps(payload["errors"], ensure_ascii=False))
        self.assertEqual(payload["errorCount"], 0)

    def test_validate_atlas_catches_invalid_url_mermaid_spoilers_and_hints(self) -> None:
        patterns = load_atlas(ATLAS_PATH)
        challenges = json.loads(CHALLENGES_PATH.read_text(encoding="utf-8"))
        samples = json.loads(SAMPLES_PATH.read_text(encoding="utf-8"))

        broken_patterns = copy.deepcopy(patterns)
        broken_patterns[0]["primarySources"][0]["url"] = "http://insecure.example.com/doc"
        broken_patterns[1]["why"]["mermaid"] = "not a mermaid header"
        broken_patterns.pop()  # missing L4-20

        broken_challenges = copy.deepcopy(challenges)
        broken_challenges[0]["summary"] = "IDOR と パストラバーサル のネタバレを含む要約"
        broken_challenges[1]["file"] = broken_patterns[1]["workedExample"]["file"]

        broken_samples = copy.deepcopy(samples)
        broken_samples[0]["guidedHints"] = broken_samples[0]["guidedHints"][:2]
        broken_samples[0]["primaryPatternIds"] = ["L9-99"]
        broken_samples[0]["groundTruth"][0]["startLine"] = 99999
        broken_samples[0]["groundTruth"][0]["endLine"] = 99999

        with tempfile.TemporaryDirectory() as tmp:
            p_atlas = Path(tmp) / "patterns.json"
            p_challenges = Path(tmp) / "challenges.json"
            p_samples = Path(tmp) / "sessions.json"
            p_atlas.write_text(json.dumps(broken_patterns, ensure_ascii=False), encoding="utf-8")
            p_challenges.write_text(json.dumps(broken_challenges, ensure_ascii=False), encoding="utf-8")
            p_samples.write_text(json.dumps(broken_samples, ensure_ascii=False), encoding="utf-8")

            errors = validate_atlas_and_samples(
                atlas_path=p_atlas,
                challenges_path=p_challenges,
                samples_path=p_samples,
            )
            joined = "\n".join(errors)
            self.assertIn("https://", joined)
            self.assertIn("Mermaid", joined)
            self.assertIn("不足しているパターン ID", joined)
            self.assertIn("ネタバレ語句", joined)
            self.assertIn("workedExample.file と同一", joined)
            self.assertIn("guidedHints", joined)
            self.assertIn("L9-99", joined)
            self.assertIn("99999", joined)

    def test_brief_ranks_relevant_unmastered_patterns_and_gates_off_stack_specialized_cards(self) -> None:
        patterns = load_atlas(ATLAS_PATH)
        mastery = {
            "L3-01": MasteryRecord(
                pattern_id="L3-01",
                stage="mastered",
                learn_completed=1,
                guided_clears=2,
                dojo_clears=2,
                dojo_misses=0,
                total_hints_used=0,
                interval_days=7,
                next_review_at="2099-01-01T00:00:00Z",
                updated_at="2026-12-12T00:00:00Z",
            )
        }
        selected = rank_pattern_cards(
            patterns,
            feature_text="ユーザー指定のファイルパスからパッチファイルを読み込むAPIを追加する",
            files=["workbench/routes/api/patches/loader.ts"],
            mastery_map=mastery,
            limit=2,
        )
        self.assertEqual(len(selected), 2)
        selected_ids = [item.card["id"] for item in selected]
        self.assertIn("L3-03", selected_ids)
        l3_03 = next(item for item in selected if item.card["id"] == "L3-03")
        self.assertEqual(l3_03.recommended_mode, "learn")

        # Specialized off-stack cards (e.g. Python/Rust/Terraform) must NOT win on generic TS feature
        generic_ts = rank_pattern_cards(
            patterns,
            feature_text="一覧データの整形処理を追加する",
            files=["src/domain/formatList.ts"],
            mastery_map={},
            limit=3,
        )
        for item in generic_ts:
            self.assertEqual(item.card["tier"], "core")

        # Verify CLI JSON brief
        proc = subprocess.run(
            [
                sys.executable,
                str(COACH_SCRIPT),
                "brief",
                "--feature",
                "ファイルパス読込APIを追加",
                "--files",
                "workbench/routes/api/patches/loader.ts",
                "--format",
                "json",
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        self.assertEqual(proc.returncode, 0, msg=proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(len(data["selectedCards"]), 2)
        self.assertIn("workedExample", data["selectedCards"][0]["pattern"])

    def test_rule_exporter_merges_card_linter_rules_in_fallback_and_personalized_modes(self) -> None:
        patterns = load_atlas(ATLAS_PATH)

        fallback = build_rule_export(patterns, {})
        self.assertEqual(fallback.source_mode, "baseline_fallback")
        self.assertIn("ベースライン", fallback.source_notice)
        self.assertIn("REVIEW.md", fallback.to_markdown())
        self.assertIn("rules", fallback.oxlint_config)
        self.assertIn("[tool.ruff.lint]", fallback.ruff_config)
        self.assertIn("no-restricted-syntax", fallback.eslint_config)

        mastery = {
            "L3-03": MasteryRecord(
                pattern_id="L3-03",
                stage="guided_2",
                learn_completed=1,
                guided_clears=2,
                dojo_clears=0,
                dojo_misses=3,
                total_hints_used=1,
                interval_days=1,
                next_review_at="2026-12-12T00:00:00Z",
                updated_at="2026-12-12T00:00:00Z",
            ),
            "L1-15": MasteryRecord(
                pattern_id="L1-15",
                stage="guided_1",
                learn_completed=1,
                guided_clears=1,
                dojo_clears=0,
                dojo_misses=0,
                total_hints_used=4,
                interval_days=0,
                next_review_at=None,
                updated_at="2026-12-12T00:00:00Z",
            ),
        }
        personalized = build_rule_export(patterns, mastery)
        self.assertEqual(personalized.source_mode, "personalized")
        self.assertEqual(
            [p.pattern_id for p in personalized.prioritized_patterns],
            ["L3-03", "L1-15"],
        )
        self.assertIn(".filter(Boolean)", personalized.eslint_config)
        self.assertIn("PTH", personalized.ruff_config)
        self.assertIn("L3-03", personalized.review_md)


if __name__ == "__main__":
    unittest.main()
