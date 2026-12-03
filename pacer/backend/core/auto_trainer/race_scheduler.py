"""Deterministic, opportunity-constrained career race scheduling."""

from __future__ import annotations

import hashlib
import json
import math
import re
from dataclasses import dataclass
from pathlib import Path
from types import MappingProxyType
from typing import Literal, Mapping

from core.auto_trainer.career_goal_ledger import (
    CareerGoal,
    CareerGoalLedger,
    CareerGoalLedgerError,
    CareerGoalLedgerStore,
)
from core.auto_trainer.race_calendar import (
    RaceCalendar,
    RaceCalendarEntry,
)
from core.auto_trainer.race_plan import RacePlan
from core.auto_trainer import race_scheduler_candidates as _candidates
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks


_hooks = _ModuleHooks(globals())
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")


class RaceSchedulerError(ValueError):
    """Raised when scheduler inputs cannot produce a safe packet."""


@dataclass(frozen=True)
class RaceEligibilityEvidence:
    race_id: str
    aptitude_ok: bool | None
    condition_ok: bool | None
    consecutive_race_ok: bool | None
    evidence_sha256: str

    def __post_init__(self) -> None:
        _require_text(self.race_id, "eligibility_race_id_invalid")
        for value in (
            self.aptitude_ok,
            self.condition_ok,
            self.consecutive_race_ok,
        ):
            if value is not None and type(value) is not bool:
                raise RaceSchedulerError("eligibility_flag_invalid")
        _require_sha(self.evidence_sha256, "eligibility_sha_invalid")

    @property
    def formally_eligible(self) -> bool:
        return (
            self.aptitude_ok is True
            and self.condition_ok is True
            and self.consecutive_race_ok is True
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "race_id": self.race_id,
            "aptitude_ok": self.aptitude_ok,
            "condition_ok": self.condition_ok,
            "consecutive_race_ok": self.consecutive_race_ok,
            "evidence_sha256": self.evidence_sha256,
        }


@dataclass(frozen=True)
class CountRaceEligibilityEvidence:
    """Source-bound four-part eligibility proof supplied by the UI producer."""

    run_session_id: str
    calendar_turn: int
    race_id: str
    source_path: str
    source_frame_sha256: str
    aptitude_ok: bool | None
    condition_ok: bool | None
    consecutive_race_ok: bool | None
    entry_conditions_met: bool | None
    evidence: Mapping[str, object]

    def __post_init__(self) -> None:
        _require_text(self.run_session_id, "eligibility_run_session_id_invalid")
        if type(self.calendar_turn) is not int or self.calendar_turn <= 0:
            raise RaceSchedulerError("eligibility_calendar_turn_invalid")
        _require_text(self.race_id, "eligibility_race_id_invalid")
        _require_text(self.source_path, "eligibility_source_path_invalid")
        _require_sha(self.source_frame_sha256, "eligibility_source_sha_invalid")
        for value in (
            self.aptitude_ok,
            self.condition_ok,
            self.consecutive_race_ok,
            self.entry_conditions_met,
        ):
            if value is not None and type(value) is not bool:
                raise RaceSchedulerError("eligibility_flag_invalid")
        if not isinstance(self.evidence, Mapping) or not self.evidence:
            raise RaceSchedulerError("eligibility_evidence_invalid")
        frozen = _freeze_json(self.evidence)
        if not isinstance(frozen, Mapping) or not frozen:
            raise RaceSchedulerError("eligibility_evidence_invalid")
        object.__setattr__(self, "evidence", frozen)

    @property
    def formally_eligible(self) -> bool:
        return all(
            value is True
            for value in (
                self.aptitude_ok,
                self.condition_ok,
                self.consecutive_race_ok,
                self.entry_conditions_met,
            )
        )

    def to_dict(self) -> dict[str, object]:
        return {
            "run_session_id": self.run_session_id,
            "calendar_turn": self.calendar_turn,
            "race_id": self.race_id,
            "source_path": self.source_path,
            "source_frame_sha256": self.source_frame_sha256,
            "aptitude_ok": self.aptitude_ok,
            "condition_ok": self.condition_ok,
            "consecutive_race_ok": self.consecutive_race_ok,
            "entry_conditions_met": self.entry_conditions_met,
            "evidence": _thaw_json(self.evidence),
        }


@dataclass(frozen=True)
class RaceSchedulingState:
    current_turn: int
    observed_runner_turn: int
    fan_count: int | None
    eligibility_by_race_id: Mapping[str, RaceEligibilityEvidence]

    def __post_init__(self) -> None:
        if type(self.current_turn) is not int or self.current_turn <= 0:
            raise RaceSchedulerError("current_turn_invalid")
        if type(self.observed_runner_turn) is not int or self.observed_runner_turn <= 0:
            raise RaceSchedulerError("observed_runner_turn_invalid")
        if self.fan_count is not None and (
            type(self.fan_count) is not int or self.fan_count < 0
        ):
            raise RaceSchedulerError("fan_count_invalid")
        if not isinstance(self.eligibility_by_race_id, Mapping):
            raise RaceSchedulerError("eligibility_mapping_invalid")
        normalized: dict[str, RaceEligibilityEvidence] = {}
        for race_id, evidence in self.eligibility_by_race_id.items():
            if (
                type(race_id) is not str
                or not isinstance(evidence, RaceEligibilityEvidence)
                or evidence.race_id != race_id
                or race_id in normalized
            ):
                raise RaceSchedulerError("eligibility_mapping_invalid")
            normalized[race_id] = evidence
        object.__setattr__(
            self,
            "eligibility_by_race_id",
            MappingProxyType(normalized),
        )


@dataclass(frozen=True)
class CandidateAction:
    action_id: str
    action_kind: Literal["enter_race", "defer_to_local_policy", "stop"]
    race_id: str | None
    priority: Literal["hard", "must", "prefer", "none"]
    source_goal_ids: tuple[str, ...]
    reasons: tuple[str, ...]
    evidence_sha256: str


@dataclass(frozen=True)
class RaceScheduleDecision:
    candidates: tuple[CandidateAction, ...]
    required_remaining: Mapping[str, int]
    verified_opportunity_race_ids: Mapping[str, tuple[str, ...]]
    status: str
    packet_sha256: str


@dataclass(frozen=True)
class CountRaceReservationPlan:
    reservation: Mapping[str, object]
    decision: RaceScheduleDecision

    def __post_init__(self) -> None:
        if not isinstance(self.reservation, Mapping):
            raise RaceSchedulerError("count_reservation_invalid")
        object.__setattr__(self, "reservation", _freeze_json(self.reservation))

    def reservation_dict(self) -> dict[str, object]:
        value = _thaw_json(self.reservation)
        if type(value) is not dict:
            raise RaceSchedulerError("count_reservation_invalid")
        return value

    def to_dict(self) -> dict[str, object]:
        reservation = self.reservation_dict()
        return {
            "schema_version": "race_schedule_decision.v1",
            "run_session_id": reservation["run_session_id"],
            "turn_index": reservation["observed_runner_turn"],
            "source_frame_sha256": reservation["source_frame_sha256"],
            "ledger_revision": reservation["ledger_revision"],
            "ledger_view_sha256": reservation["ledger_view_sha256"],
            "decision": race_schedule_decision_to_dict(self.decision),
            "count_reservation": reservation,
        }


class OpportunityConstrainedRaceScheduler:
    def get_schedule_candidates(
        self,
        *,
        career_state: RaceSchedulingState,
        ledger: CareerGoalLedger,
        calendar: RaceCalendar,
        race_plan: RacePlan,
        scenario_mandatory: tuple[str, ...],
    ) -> RaceScheduleDecision:
        return _candidates.schedule_candidates(
            _hooks, career_state, ledger, calendar, race_plan, scenario_mandatory)


def build_count_race_reservation(
    *,
    ledger: CareerGoalLedger,
    calendar: RaceCalendar,
    main_anchor: Mapping[str, object],
    main_source_path: str | Path,
    observed_runner_turn: int,
    eligibility: CountRaceEligibilityEvidence,
) -> CountRaceReservationPlan:
    """Build one positive reservation; callers must re-observe after its race."""
    return _candidates.count_race_reservation(
        _hooks, ledger=ledger, calendar=calendar, main_anchor=main_anchor, main_source_path=main_source_path,
        observed_runner_turn=observed_runner_turn, eligibility=eligibility,
    )


def race_schedule_decision_to_dict(
    decision: RaceScheduleDecision,
) -> dict[str, object]:
    if not isinstance(decision, RaceScheduleDecision):
        raise RaceSchedulerError("race_schedule_decision_required")
    return {
        "status": decision.status,
        "packet_sha256": decision.packet_sha256,
        "candidates": [
            {
                "action_id": candidate.action_id,
                "action_kind": candidate.action_kind,
                "race_id": candidate.race_id,
                "priority": candidate.priority,
                "source_goal_ids": list(candidate.source_goal_ids),
                "reasons": list(candidate.reasons),
                "evidence_sha256": candidate.evidence_sha256,
            }
            for candidate in decision.candidates
        ],
        "required_remaining": dict(decision.required_remaining),
        "verified_opportunity_race_ids": {
            key: list(value)
            for key, value in decision.verified_opportunity_race_ids.items()
        },
    }


def _entry_is_formally_eligible(
    entry: RaceCalendarEntry,
    state: RaceSchedulingState,
) -> bool:
    if entry.schedule_status != "verified" or entry.career_time is None:
        return False
    evidence = state.eligibility_by_race_id.get(entry.race_id)
    if evidence is None or not evidence.formally_eligible:
        return False
    required_fans = entry.entry_requirements.get("fan_count")
    return (
        type(required_fans) is int
        and state.fan_count is not None
        and state.fan_count >= required_fans
    )


def _goal_matches_race(
    goal: CareerGoal,
    entry: RaceCalendarEntry,
) -> bool:
    return (
        goal.goal_kind == "graded_race_rank_count"
        and goal.grade == entry.grade
    )


def _candidate(
    *,
    input_sha: str,
    action_kind: Literal["enter_race", "defer_to_local_policy", "stop"],
    race_id: str | None,
    priority: Literal["hard", "must", "prefer", "none"],
    source_goal_ids: tuple[str, ...],
    reasons: tuple[str, ...],
) -> CandidateAction:
    action_id = (
        f"enter_race:{race_id}"
        if action_kind == "enter_race"
        else (
            "defer_to_local_policy"
            if action_kind == "defer_to_local_policy"
            else "stop:career_goal_schedule_unfulfillable"
        )
    )
    evidence_sha = _canonical_sha(
        {
            "input_sha256": input_sha,
            "action_id": action_id,
            "action_kind": action_kind,
            "race_id": race_id,
            "priority": priority,
            "source_goal_ids": list(source_goal_ids),
            "reasons": list(reasons),
        }
    )
    return CandidateAction(
        action_id=action_id,
        action_kind=action_kind,
        race_id=race_id,
        priority=priority,
        source_goal_ids=source_goal_ids,
        reasons=reasons,
        evidence_sha256=evidence_sha,
    )


def _decision(
    *,
    candidates: tuple[CandidateAction, ...],
    required_remaining: Mapping[str, int],
    opportunities: Mapping[str, tuple[str, ...]],
    status: str,
    input_sha: str,
) -> RaceScheduleDecision:
    packet_sha = _canonical_sha(
        {
            "input_sha256": input_sha,
            "status": status,
            "candidates": [
                {
                    "action_id": item.action_id,
                    "action_kind": item.action_kind,
                    "race_id": item.race_id,
                    "priority": item.priority,
                    "source_goal_ids": list(item.source_goal_ids),
                    "reasons": list(item.reasons),
                    "evidence_sha256": item.evidence_sha256,
                }
                for item in candidates
            ],
            "required_remaining": dict(sorted(required_remaining.items())),
            "verified_opportunity_race_ids": {
                key: list(value)
                for key, value in sorted(opportunities.items())
            },
        }
    )
    return RaceScheduleDecision(
        candidates=candidates,
        required_remaining=MappingProxyType(
            dict(sorted(required_remaining.items()))
        ),
        verified_opportunity_race_ids=MappingProxyType(
            {
                key: tuple(value)
                for key, value in sorted(opportunities.items())
            }
        ),
        status=status,
        packet_sha256=packet_sha,
    )


def _input_packet(
    *,
    career_state: RaceSchedulingState,
    ledger: CareerGoalLedger,
    calendar: RaceCalendar,
    race_plan: RacePlan,
    scenario_mandatory: tuple[str, ...],
    required_remaining: Mapping[str, int],
    opportunities: Mapping[str, tuple[str, ...]],
) -> dict[str, object]:
    return {
        "schema_version": "race_schedule_input.v1",
        "current_turn": career_state.current_turn,
        "observed_runner_turn": career_state.observed_runner_turn,
        "fan_count": career_state.fan_count,
        "eligibility": {
            key: value.to_dict()
            for key, value in sorted(
                career_state.eligibility_by_race_id.items()
            )
        },
        "ledger": {
            "run_session_id": ledger.run_session_id,
            "revision": ledger.revision,
            "observed_turn": ledger.observed_turn,
            "current_view_sha256": ledger.current_view_sha256,
        },
        "calendar": _calendar_identity(calendar),
        "race_plan": _plan_identity(race_plan),
        "scenario_mandatory": sorted(scenario_mandatory),
        "required_remaining": dict(sorted(required_remaining.items())),
        "verified_opportunity_race_ids": {
            key: list(value)
            for key, value in sorted(opportunities.items())
        },
    }


def _calendar_identity(calendar: RaceCalendar) -> dict[str, object]:
    return {
        "calendar_id": calendar.calendar_id,
        "calendar_sha256": calendar.calendar_sha256,
        "apk_database_sha256": calendar.apk_database_sha256,
        "entries": [
            {
                "race_id": entry.race_id,
                "turn": (
                    entry.career_time.global_turn
                    if entry.career_time is not None
                    else None
                ),
                "grade": entry.grade,
                "schedule_status": entry.schedule_status,
                "fan_count": entry.entry_requirements.get("fan_count"),
                "apk_metadata_sha256": entry.apk_metadata_sha256,
            }
            for entry in calendar.entries
        ],
    }


def _plan_identity(plan: RacePlan) -> dict[str, object]:
    return {
        "plan_id": plan.plan_id,
        "reserve_opportunities": plan.reserve_opportunities,
        "allow_goal_failure": plan.allow_goal_failure,
        "directives": [
            {
                "race_id": item.race_id,
                "directive": item.directive,
                "priority": item.priority,
                "source": item.source,
                "enabled": item.enabled,
                "outcome_requirement": (
                    dict(item.outcome_requirement)
                    if item.outcome_requirement is not None
                    else None
                ),
            }
            for item in plan.directives
        ],
    }


def _verified_source_file(
    value: str | Path,
    expected_sha256: str,
    reason: str,
) -> Path:
    _require_sha(expected_sha256, reason)
    try:
        path = Path(value)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except (OSError, TypeError, ValueError) as exc:
        raise RaceSchedulerError(reason) from exc
    if digest != expected_sha256:
        raise RaceSchedulerError(reason)
    return path


def _freeze_json(value: object) -> object:
    if isinstance(value, Mapping):
        if any(type(key) is not str for key in value):
            raise RaceSchedulerError("eligibility_evidence_invalid")
        return MappingProxyType({key: _freeze_json(item) for key, item in value.items()})
    if type(value) in {list, tuple}:
        return tuple(_freeze_json(item) for item in value)
    if value is None or type(value) in {str, bool, int}:
        return value
    if type(value) is float and math.isfinite(value):
        return value
    raise RaceSchedulerError("eligibility_evidence_invalid")


def _thaw_json(value: object) -> object:
    if isinstance(value, Mapping):
        return {key: _thaw_json(item) for key, item in value.items()}
    if type(value) is tuple:
        return [_thaw_json(item) for item in value]
    return value


def _canonical_sha(value: object) -> str:
    return hashlib.sha256(
        json.dumps(
            value,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()


def _require_text(value: object, reason: str) -> None:
    if type(value) is not str or not value:
        raise RaceSchedulerError(reason)


def _require_sha(value: object, reason: str) -> None:
    if type(value) is not str or _SHA256_RE.fullmatch(value) is None:
        raise RaceSchedulerError(reason)
