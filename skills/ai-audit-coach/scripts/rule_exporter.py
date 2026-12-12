"""Generate REVIEW.md guidelines and oxlint / eslint / ruff snippets from mastery stats."""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Literal, Mapping, Sequence

try:
    from .mode_gate import MasteryRecord
except ImportError:
    from mode_gate import MasteryRecord  # type: ignore[no-redef]

ExportSourceMode = Literal["personalized", "baseline_fallback"]

DEFAULT_FALLBACK_PATTERN_IDS: tuple[str, ...] = (
    "L3-01",
    "L3-03",
    "L3-04",
    "L1-01",
    "L1-05",
    "L4-02",
)

LENS_PRIORITY: Mapping[str, int] = {
    "security": 0,
    "slop": 1,
    "testing": 2,
    "architecture": 3,
}

# Pattern-specific linter mappings
PATTERN_OXLINT_RULES: Mapping[str, Mapping[str, Any]] = {
    "L1-01": {
        "eslint/no-empty": "error",
        "typescript/no-explicit-any": "error",
        "typescript/ban-ts-comment": "error",
    },
    "L1-04": {
        "eslint/no-useless-return": "warn",
    },
    "L1-05": {
        "eslint/max-depth": ["warn", 3],
        "unicorn/no-array-for-each": "warn",
    },
    "L2-05": {
        "eslint/preserve-caught-error": "error",
    },
    "L3-04": {
        "eslint/no-eval": "error",
        "eslint/no-implied-eval": "error",
        "react/no-danger": "error",
    },
    "L3-06": {
        "eslint/no-console": "warn",
    },
    "L4-01": {
        "typescript/prefer-nullish-coalescing": "error",
    },
    "L4-03": {
        "vitest/no-disabled-tests": "error",
        "vitest/expect-expect": "error",
    },
}

PATTERN_RUFF_SELECT: Mapping[str, tuple[str, ...]] = {
    "L1-01": ("E722", "BLE001", "S110"),
    "L1-05": ("C901", "SIM"),
    "L2-05": ("B904",),
    "L3-02": ("S310",),
    "L3-03": ("PTH",),
    "L3-04": ("S602", "S603", "S608"),
    "L3-06": ("S105", "S106"),
    "L4-03": ("PT",),
}


@dataclass(frozen=True)
class PrioritizedPatternRule:
    pattern_id: str
    title: str
    lens: str
    level: int
    dojo_misses: int
    total_hints_used: int
    priority_score: int
    reason: str
    review_rule: str
    signal_question: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "patternId": self.pattern_id,
            "title": self.title,
            "lens": self.lens,
            "level": self.level,
            "dojoMisses": self.dojo_misses,
            "totalHintsUsed": self.total_hints_used,
            "priorityScore": self.priority_score,
            "reason": self.reason,
            "reviewRule": self.review_rule,
            "signalQuestion": self.signal_question,
        }


@dataclass(frozen=True)
class RuleExportResult:
    source_mode: ExportSourceMode
    source_notice: str
    prioritized_patterns: tuple[PrioritizedPatternRule, ...]
    review_md: str
    oxlint_config: dict[str, Any]
    eslint_config: str
    ruff_config: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "sourceMode": self.source_mode,
            "sourceNotice": self.source_notice,
            "prioritizedPatterns": [p.to_dict() for p in self.prioritized_patterns],
            "reviewMd": self.review_md,
            "oxlintConfig": self.oxlint_config,
            "eslintConfig": self.eslint_config,
            "ruffConfig": self.ruff_config,
        }

    def to_markdown(self) -> str:
        oxlint_json = json.dumps(self.oxlint_config, ensure_ascii=False, indent=2)
        sections = [
            "# AI Audit Coach — ルール還元エクスポート",
            "",
            f"> **抽出モード**: `{self.source_mode}` — {self.source_notice}",
            "",
            "## 1. `REVIEW.md` 追記用ルール",
            "",
            self.review_md.strip(),
            "",
            "## 2. `oxlint` 設定スニペット（`.oxlintrc.json`）",
            "",
            "```json",
            oxlint_json,
            "```",
            "",
            "## 3. `eslint` 設定スニペット（`eslint.config.js`）",
            "",
            "```javascript",
            self.eslint_config.strip(),
            "```",
            "",
            "## 4. `ruff` 設定スニペット（`pyproject.toml`）",
            "",
            "```toml",
            self.ruff_config.strip(),
            "```",
            "",
        ]
        return "\n".join(sections)


def _select_prioritized_patterns(
    patterns: Sequence[Mapping[str, Any]],
    mastery_map: Mapping[str, MasteryRecord],
    *,
    max_items: int = 8,
) -> tuple[ExportSourceMode, str, list[PrioritizedPatternRule]]:
    by_id: dict[str, Mapping[str, Any]] = {
        str(p["id"]): p for p in patterns if isinstance(p.get("id"), str)
    }

    personalized_candidates: list[PrioritizedPatternRule] = []
    for pid, card in by_id.items():
        rec = mastery_map.get(pid)
        misses = rec.dojo_misses if rec is not None else 0
        hints = rec.total_hints_used if rec is not None else 0
        if misses > 0 or hints >= 2:
            score = misses * 3 + hints
            reason = f"Dojo見落とし {misses} 回 / Guidedヒント使用 {hints} 回"
            signal_q = str(card.get("signal", {}).get("question", "")).strip()
            summary = str(card.get("summary", "")).strip()
            personalized_candidates.append(
                PrioritizedPatternRule(
                    pattern_id=pid,
                    title=str(card.get("title", pid)),
                    lens=str(card.get("lens", "slop")),
                    level=int(card.get("level", 1)),
                    dojo_misses=misses,
                    total_hints_used=hints,
                    priority_score=score,
                    reason=reason,
                    review_rule=summary,
                    signal_question=signal_q,
                )
            )

    if personalized_candidates:
        personalized_candidates.sort(
            key=lambda item: (
                -item.priority_score,
                -item.dojo_misses,
                LENS_PRIORITY.get(item.lens, 9),
                item.pattern_id,
            )
        )
        return (
            "personalized",
            "Dojo見落とし（dojoMisses > 0）またはヒント多用（totalHintsUsed >= 2）の履歴から優先ルールを抽出しました。",
            personalized_candidates[:max_items],
        )

    fallback_items: list[PrioritizedPatternRule] = []
    for pid in DEFAULT_FALLBACK_PATTERN_IDS:
        card = by_id.get(pid)
        if card is None:
            continue
        signal_q = str(card.get("signal", {}).get("question", "")).strip()
        summary = str(card.get("summary", "")).strip()
        fallback_items.append(
            PrioritizedPatternRule(
                pattern_id=pid,
                title=str(card.get("title", pid)),
                lens=str(card.get("lens", "security")),
                level=int(card.get("level", 1)),
                dojo_misses=0,
                total_hints_used=0,
                priority_score=1,
                reason="学習統計が空のためセキュリティ・AIスロップ最優先ベースラインを適用",
                review_rule=summary,
                signal_question=signal_q,
            )
        )

    # If atlas has custom subset and none matched default IDs, take first up to max_items
    if not fallback_items:
        for pid, card in list(by_id.items())[:max_items]:
            fallback_items.append(
                PrioritizedPatternRule(
                    pattern_id=pid,
                    title=str(card.get("title", pid)),
                    lens=str(card.get("lens", "slop")),
                    level=int(card.get("level", 1)),
                    dojo_misses=0,
                    total_hints_used=0,
                    priority_score=1,
                    reason="学習統計が空のためベースラインルールを適用",
                    review_rule=str(card.get("summary", "")).strip(),
                    signal_question=str(card.get("signal", {}).get("question", "")).strip(),
                )
            )

    return (
        "baseline_fallback",
        "見落とし履歴・ヒント使用統計がまだ十分でないため、セキュリティ・AI Slop 最優先の初期ベースラインを出力しました。",
        fallback_items[:max_items],
    )


def _build_review_md(
    source_mode: ExportSourceMode,
    source_notice: str,
    rules: Sequence[PrioritizedPatternRule],
) -> str:
    lines: list[str] = [
        "## AI Audit Coach 還元レビュー規約",
        "",
        f"<!-- export-mode: {source_mode} -->",
        f"- 抽出根拠: {source_notice}",
        "",
    ]
    for item in rules:
        lines.append(f"### [{item.pattern_id}] {item.title}")
        lines.append(f"- 対象レンズ: `{item.lens}`（Level {item.level}） / 優先理由: {item.reason}")
        if item.review_rule:
            lines.append(f"- 規約: {item.review_rule}")
        if item.signal_question:
            lines.append(f"- Diff 確認質問: {item.signal_question}")
        lines.append("")
    return "\n".join(lines).strip() + "\n"


def _build_oxlint_config(rules: Sequence[PrioritizedPatternRule]) -> dict[str, Any]:
    merged_rules: dict[str, Any] = {
        "eslint/no-empty": "error",
        "typescript/no-explicit-any": "error",
    }
    for item in rules:
        for rule_name, severity in PATTERN_OXLINT_RULES.get(item.pattern_id, {}).items():
            merged_rules[rule_name] = severity

    return {
        "$schema": "./node_modules/oxlint/configuration_schema.json",
        "categories": {
            "correctness": "error",
            "suspicious": "warn",
        },
        "rules": dict(sorted(merged_rules.items())),
    }


def _build_eslint_config(rules: Sequence[PrioritizedPatternRule]) -> str:
    ids = {item.pattern_id for item in rules}
    restricted_syntax: list[str] = []

    if "L1-05" in ids or "L4-01" in ids:
        restricted_syntax.append(
            "        {\n"
            "          selector: \"CallExpression[callee.property.name='filter'][arguments.0.name='Boolean']\",\n"
            "          message: \"L1-05/L4-01: .filter(Boolean) は 0 や '' を誤削除します。.filter((x) => x != null) を使ってください。\",\n"
            "        },"
        )
    if "L3-04" in ids:
        restricted_syntax.append(
            "        {\n"
            "          selector: \"JSXAttribute[name.name='dangerouslySetInnerHTML']\",\n"
            "          message: \"L3-04: dangerouslySetInnerHTML は XSS リスクのため禁止です。\",\n"
            "        },"
        )
    if "L1-01" in ids:
        restricted_syntax.append(
            "        {\n"
            "          selector: \"CatchClause[body.body.length=0]\",\n"
            "          message: \"L1-01: 空の catch ブロックによる例外握りつぶしは禁止です。\",\n"
            "        },"
        )
    if not restricted_syntax:
        restricted_syntax.append(
            "        {\n"
            "          selector: \"CatchClause[body.body.length=0]\",\n"
            "          message: \"L1-01: 空の catch ブロックによる例外握りつぶしは禁止です。\",\n"
            "        },"
        )

    syntax_block = "\n".join(restricted_syntax)
    return (
        "// AI Audit Coach generated ESLint Flat Config excerpt\n"
        "export default [\n"
        "  {\n"
        "    rules: {\n"
        "      \"no-empty\": \"error\",\n"
        "      \"no-eval\": \"error\",\n"
        "      \"no-restricted-syntax\": [\n"
        "        \"error\",\n"
        f"{syntax_block}\n"
        "      ],\n"
        "    },\n"
        "  },\n"
        "];\n"
    )


def _build_ruff_config(rules: Sequence[PrioritizedPatternRule]) -> str:
    selected: set[str] = {"E722", "BLE001", "B904", "S602"}
    for item in rules:
        selected.update(PATTERN_RUFF_SELECT.get(item.pattern_id, ()))

    ordered = sorted(selected)
    select_list = ", ".join(f'"{code}"' for code in ordered)
    return (
        "# AI Audit Coach generated Ruff lint configuration\n"
        "[tool.ruff.lint]\n"
        f"select = [{select_list}]\n"
        "\n"
        "[tool.ruff.lint.per-file-ignores]\n"
        '"tests/**/*.py" = ["S101"]\n'
    )


def build_rule_export(
    patterns: Sequence[Mapping[str, Any]],
    mastery_map: Mapping[str, MasteryRecord],
    *,
    max_items: int = 8,
) -> RuleExportResult:
    """Build REVIEW.md and oxlint/eslint/ruff rule exports from pattern atlas and mastery stats."""
    source_mode, source_notice, prioritized = _select_prioritized_patterns(
        patterns, mastery_map, max_items=max_items
    )
    review_md = _build_review_md(source_mode, source_notice, prioritized)
    oxlint_config = _build_oxlint_config(prioritized)
    eslint_config = _build_eslint_config(prioritized)
    ruff_config = _build_ruff_config(prioritized)

    return RuleExportResult(
        source_mode=source_mode,
        source_notice=source_notice,
        prioritized_patterns=tuple(prioritized),
        review_md=review_md,
        oxlint_config=oxlint_config,
        eslint_config=eslint_config,
        ruff_config=ruff_config,
    )
