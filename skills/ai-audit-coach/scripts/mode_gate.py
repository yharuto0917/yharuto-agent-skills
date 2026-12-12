"""Iron Pedagogical Rule state machine and spaced-repetition mastery transitions.

Core invariant:
- Unseen concepts (`learnCompleted == 0`) ALWAYS start in `learn`.
- Learned concepts with fewer than 2 `guided` clears (`guidedClears < 2`) stay in `guided`.
- `dojo` (hint-free prediction-lock mode) is ONLY eligible when `learnCompleted >= 1`
  and `guidedClears >= 2`. Attempting to unlock/generate a Dojo challenge earlier
  raises `ModeGateError` (CLI exit code 2).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Literal, Mapping, Sequence

Stage = Literal["unseen", "learned", "guided_1", "guided_2", "mastered"]
AuditMode = Literal["learn", "guided", "dojo"]

VALID_STAGES: frozenset[str] = frozenset(
    {"unseen", "learned", "guided_1", "guided_2", "mastered"}
)
VALID_MODES: frozenset[str] = frozenset({"learn", "guided", "dojo"})

DOJO_MIN_GUIDED_CLEARS: int = 2
SPACED_REPETITION_INTERVALS: tuple[int, ...] = (1, 3, 7, 14, 30)
DOJO_GATE_EXIT_CODE: int = 2


class ModeGateError(Exception):
    """Raised when an operation violates the Iron Pedagogical Rule (exit code 2)."""

    def __init__(
        self,
        pattern_id: str,
        *,
        learn_completed: int,
        guided_clears: int,
        required_clears: int = DOJO_MIN_GUIDED_CLEARS,
        message: str | None = None,
    ) -> None:
        self.pattern_id = pattern_id
        self.learn_completed = learn_completed
        self.guided_clears = guided_clears
        self.required_clears = required_clears
        self.exit_code = DOJO_GATE_EXIT_CODE
        default_msg = (
            f"鉄則ゲート違反: パターン {pattern_id} はまだ Dojo（無ヒント予測ロック）の解放条件を"
            f"満たしていません（learnCompleted={learn_completed}, guidedClears={guided_clears}/"
            f"{required_clears}）。先に Learn で原則と解説例を完了し、Guided モードを "
            f"{required_clears} 回クリアしてください。"
        )
        super().__init__(message or default_msg)


def utc_now(now: datetime | None = None) -> datetime:
    """Return a timezone-aware UTC datetime."""
    if now is None:
        return datetime.now(timezone.utc)
    if now.tzinfo is None:
        return now.replace(tzinfo=timezone.utc)
    return now.astimezone(timezone.utc)


def format_iso_utc(dt: datetime) -> str:
    """Format a datetime as an ISO-8601 UTC string with trailing Z."""
    return utc_now(dt).isoformat().replace("+00:00", "Z")


def parse_iso_datetime(value: str | None) -> datetime | None:
    """Parse an ISO-8601 datetime string (accepting trailing Z) into aware UTC."""
    if value is None:
        return None
    stripped = value.strip()
    if not stripped:
        return None
    normalized = stripped[:-1] + "+00:00" if stripped.endswith("Z") else stripped
    parsed = datetime.fromisoformat(normalized)
    return utc_now(parsed)


def _as_non_negative_int(value: object, field_name: str) -> int:
    if isinstance(value, bool):
        return 1 if value else 0
    if isinstance(value, int):
        if value < 0:
            raise ValueError(f"{field_name} は 0 以上の整数である必要があります: {value}")
        return value
    raise ValueError(f"{field_name} は整数である必要があります: {value!r}")


@dataclass(frozen=True)
class MasteryRecord:
    """Immutable mastery state for one audit pattern."""

    pattern_id: str
    stage: Stage
    learn_completed: int
    guided_clears: int
    dojo_clears: int
    dojo_misses: int
    total_hints_used: int
    interval_days: int
    next_review_at: str | None
    updated_at: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "patternId": self.pattern_id,
            "stage": self.stage,
            "learnCompleted": self.learn_completed,
            "guidedClears": self.guided_clears,
            "dojoClears": self.dojo_clears,
            "dojoMisses": self.dojo_misses,
            "totalHintsUsed": self.total_hints_used,
            "intervalDays": self.interval_days,
            "nextReviewAt": self.next_review_at,
            "updatedAt": self.updated_at,
        }

    @classmethod
    def from_dict(cls, raw: Mapping[str, Any]) -> MasteryRecord:
        pattern_id = raw.get("patternId")
        if not isinstance(pattern_id, str) or not pattern_id.strip():
            raise ValueError("MasteryRecord に有効な patternId がありません")

        stage_raw = raw.get("stage", "unseen")
        if not isinstance(stage_raw, str) or stage_raw not in VALID_STAGES:
            raise ValueError(f"不正な stage 値です ({pattern_id}): {stage_raw!r}")

        learn_completed = min(
            1, _as_non_negative_int(raw.get("learnCompleted", 0), "learnCompleted")
        )
        guided_clears = _as_non_negative_int(raw.get("guidedClears", 0), "guidedClears")
        dojo_clears = _as_non_negative_int(raw.get("dojoClears", 0), "dojoClears")
        dojo_misses = _as_non_negative_int(raw.get("dojoMisses", 0), "dojoMisses")
        total_hints_used = _as_non_negative_int(
            raw.get("totalHintsUsed", 0), "totalHintsUsed"
        )
        interval_days = _as_non_negative_int(raw.get("intervalDays", 0), "intervalDays")

        next_review_raw = raw.get("nextReviewAt")
        if next_review_raw is not None and not isinstance(next_review_raw, str):
            raise ValueError(
                f"nextReviewAt は文字列または null である必要があります ({pattern_id})"
            )
        if isinstance(next_review_raw, str) and next_review_raw.strip():
            # Validate ISO format eagerly so corrupted timestamps never silently pass
            parse_iso_datetime(next_review_raw)
        else:
            next_review_raw = None

        updated_raw = raw.get("updatedAt")
        if not isinstance(updated_raw, str) or not updated_raw.strip():
            updated_at = format_iso_utc(utc_now())
        else:
            updated_at = updated_raw

        return cls(
            pattern_id=pattern_id.strip(),
            stage=stage_raw,  # type: ignore[arg-type]
            learn_completed=learn_completed,
            guided_clears=guided_clears,
            dojo_clears=dojo_clears,
            dojo_misses=dojo_misses,
            total_hints_used=total_hints_used,
            interval_days=interval_days,
            next_review_at=next_review_raw,
            updated_at=updated_at,
        )


def default_mastery_record(
    pattern_id: str, now: datetime | None = None
) -> MasteryRecord:
    """Create a fresh unseen mastery record."""
    return MasteryRecord(
        pattern_id=pattern_id,
        stage="unseen",
        learn_completed=0,
        guided_clears=0,
        dojo_clears=0,
        dojo_misses=0,
        total_hints_used=0,
        interval_days=0,
        next_review_at=None,
        updated_at=format_iso_utc(utc_now(now)),
    )


def parse_mastery_payload(payload: object) -> dict[str, MasteryRecord]:
    """Parse mastery records from list, wrapper object, or patternId-keyed mapping."""
    items: list[object]
    if isinstance(payload, list):
        items = payload
    elif isinstance(payload, Mapping):
        wrapper_found: list[object] | None = None
        for key in ("mastery", "records", "rows", "items"):
            candidate = payload.get(key)
            if isinstance(candidate, list):
                wrapper_found = candidate
                break
        if wrapper_found is not None:
            items = wrapper_found
        elif "patternId" in payload:
            items = [payload]
        else:
            items = []
            for key, value in payload.items():
                if not isinstance(value, Mapping):
                    raise ValueError(
                        f"マスタリーマップの要素 {key!r} がオブジェクトではありません"
                    )
                merged = dict(value)
                merged.setdefault("patternId", str(key))
                items.append(merged)
    else:
        raise ValueError(
            "マスタリーデータは配列またはオブジェクトである必要があります"
        )

    result: dict[str, MasteryRecord] = {}
    for entry in items:
        if not isinstance(entry, Mapping):
            raise ValueError("マスタリー配列の要素がオブジェクトではありません")
        record = MasteryRecord.from_dict(entry)
        result[record.pattern_id] = record
    return result


def is_review_due(record: MasteryRecord, now: datetime | None = None) -> bool:
    """Return True if a Dojo-eligible pattern is currently due for spaced repetition."""
    if record.learn_completed <= 0 or record.guided_clears < DOJO_MIN_GUIDED_CLEARS:
        return False
    due_at = parse_iso_datetime(record.next_review_at)
    if due_at is None:
        return True
    return due_at <= utc_now(now)


def select_mode(
    pattern_id: str,
    mastery_map: Mapping[str, MasteryRecord],
    now: datetime | None = None,
    *,
    check_spaced_repetition: bool = True,
) -> AuditMode:
    """Choose the safe pedagogical mode for a single pattern.

    - Unseen (`learnCompleted == 0` or `stage == "unseen"`) -> `"learn"`
    - `guidedClears < 2` -> `"guided"`
    - `guidedClears >= 2`:
        - `"dojo"` if `not check_spaced_repetition` or review is due (`nextReviewAt <= now`)
        - `"guided"` otherwise (not yet due for Dojo)
    """
    record = mastery_map.get(pattern_id)
    if record is None or record.learn_completed <= 0 or record.stage == "unseen":
        return "learn"
    if record.guided_clears < DOJO_MIN_GUIDED_CLEARS:
        return "guided"
    if check_spaced_repetition and not is_review_due(record, now):
        return "guided"
    return "dojo"


def select_bundle_mode(
    pattern_ids: Sequence[str],
    mastery_map: Mapping[str, MasteryRecord],
    now: datetime | None = None,
    *,
    check_spaced_repetition: bool = True,
) -> AuditMode:
    """Choose the most protective pedagogical mode across all patterns in a session.

    If ANY pattern is unseen, returns `"learn"`.
    If ANY pattern has `< 2` guided clears (or is not yet due), returns `"guided"`.
    Returns `"dojo"` ONLY when every target pattern qualifies for `"dojo"`.
    """
    if not pattern_ids:
        return "learn"

    modes = [
        select_mode(
            pid,
            mastery_map,
            now,
            check_spaced_repetition=check_spaced_repetition,
        )
        for pid in pattern_ids
    ]
    if "learn" in modes:
        return "learn"
    if "guided" in modes:
        return "guided"
    return "dojo"


def assert_dojo_eligible(
    pattern_id: str,
    mastery_map: Mapping[str, MasteryRecord],
) -> MasteryRecord:
    """Enforce the Iron Pedagogical Rule before creating/running any Dojo challenge."""
    record = mastery_map.get(pattern_id) or default_mastery_record(pattern_id)
    if record.learn_completed <= 0 or record.guided_clears < DOJO_MIN_GUIDED_CLEARS:
        raise ModeGateError(
            pattern_id,
            learn_completed=record.learn_completed,
            guided_clears=record.guided_clears,
        )
    return record


def assert_dojo_eligible_many(
    pattern_ids: Sequence[str],
    mastery_map: Mapping[str, MasteryRecord],
) -> list[MasteryRecord]:
    """Ensure every pattern in a Dojo bundle satisfies the Iron Pedagogical Rule."""
    if not pattern_ids:
        raise ModeGateError(
            "<empty>",
            learn_completed=0,
            guided_clears=0,
            message="鉄則ゲート違反: Dojo セッションには少なくとも 1 件のパターン ID が必要です。",
        )
    return [assert_dojo_eligible(pid, mastery_map) for pid in pattern_ids]


def next_interval_days(current_interval: int, *, hit: bool) -> int:
    """Compute the next spaced-repetition interval (`1 -> 3 -> 7 -> 14 -> 30`, miss -> `1`)."""
    if not hit:
        return SPACED_REPETITION_INTERVALS[0]
    if current_interval < SPACED_REPETITION_INTERVALS[0]:
        return SPACED_REPETITION_INTERVALS[0]
    for step in SPACED_REPETITION_INTERVALS:
        if step > current_interval:
            return step
    return SPACED_REPETITION_INTERVALS[-1]


def compute_next_mastery(
    record: MasteryRecord,
    *,
    mode: AuditMode,
    passed: bool,
    hints_used: int = 0,
    now: datetime | None = None,
) -> MasteryRecord:
    """Pure state transition for Learn, Guided, and Dojo outcomes."""
    if hints_used < 0:
        raise ValueError(f"hints_used は 0 以上である必要があります: {hints_used}")
    current_time = utc_now(now)
    now_iso = format_iso_utc(current_time)

    if mode == "learn":
        next_learn = 1 if passed else record.learn_completed
        next_stage: Stage = (
            "learned" if (passed and record.stage == "unseen") else record.stage
        )
        return MasteryRecord(
            pattern_id=record.pattern_id,
            stage=next_stage,
            learn_completed=next_learn,
            guided_clears=record.guided_clears,
            dojo_clears=record.dojo_clears,
            dojo_misses=record.dojo_misses,
            total_hints_used=record.total_hints_used + hints_used,
            interval_days=record.interval_days,
            next_review_at=record.next_review_at,
            updated_at=now_iso,
        )

    if mode == "guided":
        next_learn = max(record.learn_completed, 1)
        next_hints = record.total_hints_used + hints_used
        if not passed:
            next_stage = "learned" if record.stage == "unseen" else record.stage
            return MasteryRecord(
                pattern_id=record.pattern_id,
                stage=next_stage,
                learn_completed=next_learn,
                guided_clears=record.guided_clears,
                dojo_clears=record.dojo_clears,
                dojo_misses=record.dojo_misses,
                total_hints_used=next_hints,
                interval_days=record.interval_days,
                next_review_at=record.next_review_at,
                updated_at=now_iso,
            )

        next_guided = record.guided_clears + 1
        if record.stage == "mastered":
            next_stage = "mastered"
        elif next_guided >= DOJO_MIN_GUIDED_CLEARS:
            next_stage = "guided_2"
        else:
            next_stage = "guided_1"

        next_interval = record.interval_days
        next_review = record.next_review_at
        if next_guided >= DOJO_MIN_GUIDED_CLEARS and next_interval == 0:
            next_interval = SPACED_REPETITION_INTERVALS[0]
            next_review = format_iso_utc(current_time + timedelta(days=next_interval))

        return MasteryRecord(
            pattern_id=record.pattern_id,
            stage=next_stage,
            learn_completed=next_learn,
            guided_clears=next_guided,
            dojo_clears=record.dojo_clears,
            dojo_misses=record.dojo_misses,
            total_hints_used=next_hints,
            interval_days=next_interval,
            next_review_at=next_review,
            updated_at=now_iso,
        )

    if mode == "dojo":
        if record.learn_completed <= 0 or record.guided_clears < DOJO_MIN_GUIDED_CLEARS:
            raise ModeGateError(
                record.pattern_id,
                learn_completed=record.learn_completed,
                guided_clears=record.guided_clears,
            )

        if passed:
            next_interval = next_interval_days(record.interval_days, hit=True)
            next_review = format_iso_utc(current_time + timedelta(days=next_interval))
            return MasteryRecord(
                pattern_id=record.pattern_id,
                stage="mastered",
                learn_completed=1,
                guided_clears=record.guided_clears,
                dojo_clears=record.dojo_clears + 1,
                dojo_misses=record.dojo_misses,
                total_hints_used=record.total_hints_used,
                interval_days=next_interval,
                next_review_at=next_review,
                updated_at=now_iso,
            )

        reset_interval = next_interval_days(record.interval_days, hit=False)
        next_review = format_iso_utc(current_time + timedelta(days=reset_interval))
        return MasteryRecord(
            pattern_id=record.pattern_id,
            stage="guided_2",
            learn_completed=1,
            guided_clears=record.guided_clears,
            dojo_clears=record.dojo_clears,
            dojo_misses=record.dojo_misses + 1,
            total_hints_used=record.total_hints_used,
            interval_days=reset_interval,
            next_review_at=next_review,
            updated_at=now_iso,
        )

    raise ValueError(f"未対応のモードです: {mode!r}")
