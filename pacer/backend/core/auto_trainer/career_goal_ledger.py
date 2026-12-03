"""Run-bound, append-only persistence for structured career goals."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import tempfile
import unicodedata
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Any, Mapping

from core.auto_trainer.career_goal_perception import (
    CareerGoalObservation,
    career_goal_observation_to_dict,
    is_goal_achievement_title,
    match_main_menu_count_goal,
    match_main_menu_named_goal,
)
from core.auto_trainer.race_calendar import RaceCalendar, RaceCalendarError, career_global_turn
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.career_goal_ledger_parts import (
    receipts as _receipts,
    observations as _observations,
    results as _results,
    storage as _storage,
    revisions as _revisions,
    validation as _validation,
    codec as _codec,
)

# Each facade instance retains its own live patch points, including isolated imports.
_hooks = _ModuleHooks(globals())

SCHEMA_VERSION = "career_goal_ledger.v1"
_SHA256_RE = re.compile(r"[0-9a-f]{64}\Z")
_ZERO_SHA = "0" * 64
_TOP_LEVEL_KEYS = frozenset(
    {
        "schema_version",
        "run_session_id",
        "revision",
        "observed_turn",
        "goals",
        "race_results",
        "revisions",
        "current_view_sha256",
    }
)
_REVISION_KEYS = frozenset(
    {
        "revision",
        "previous_revision_sha256",
        "event_kind",
        "source_sha256",
        "view",
        "revision_sha256",
    }
)
_VIEW_KEYS = frozenset(
    {
        "run_session_id",
        "revision",
        "observed_turn",
        "goals",
        "race_results",
    }
)
_GOAL_KEYS = frozenset(
    {
        "goal_instance_id",
        "goal_kind",
        "grade",
        "required_rank",
        "required_count",
        "completed_count",
        "deadline_turn",
        "status",
        "source_packet_sha256",
        "evidence_refs",
    }
)
_RACE_RESULT_KEYS = frozenset(
    {
        "run_session_id",
        "observed_turn",
        "race_id",
        "grade",
        "rank",
        "source_frame_sha256",
        "schedule_packet_sha256",
        "race_route_session_id",
        "confidence",
        "abstain_reasons",
        "observation_sha256",
    }
)


class CareerGoalLedgerError(ValueError):
    """Raised when ledger evidence or persistence fails closed."""


@dataclass(frozen=True)
class CareerGoal:
    goal_instance_id: str
    goal_kind: str
    grade: str
    required_rank: int
    required_count: int
    completed_count: int
    deadline_turn: int | None
    status: str
    source_packet_sha256: str
    evidence_refs: tuple[str, ...]
    target_race_id: str | None = None
    remaining_turns: int | None = None
    candidate_race_ids: tuple[str, ...] = ()
    progress_basis: str | None = None

    def to_dict(self) -> dict[str, object]:
        payload = {
            "goal_instance_id": self.goal_instance_id,
            "goal_kind": self.goal_kind,
            "grade": self.grade,
            "required_rank": self.required_rank,
            "required_count": self.required_count,
            "completed_count": self.completed_count,
            "deadline_turn": self.deadline_turn,
            "status": self.status,
            "source_packet_sha256": self.source_packet_sha256,
            "evidence_refs": list(self.evidence_refs),
        }
        if self.goal_kind == "named_race_rank":
            payload["target_race_id"] = self.target_race_id
            payload["remaining_turns"] = self.remaining_turns
        if self.candidate_race_ids:
            payload["candidate_race_ids"] = list(self.candidate_race_ids)
        if self.progress_basis is not None:
            payload["progress_basis"] = self.progress_basis
            payload["remaining_turns"] = self.remaining_turns
        return payload


@dataclass(frozen=True)
class CareerGoalLedger:
    schema_version: str
    run_session_id: str
    revision: int
    observed_turn: int
    goals: tuple[CareerGoal, ...]
    race_results: tuple[Mapping[str, object], ...]
    revisions: tuple[Mapping[str, object], ...]
    current_view_sha256: str

    @classmethod
    def empty(cls, run_session_id: str) -> "CareerGoalLedger":
        _require_nonempty_string(run_session_id, "run_session_id_invalid")
        view = _view_dict(
            run_session_id=run_session_id,
            revision=0,
            observed_turn=0,
            goals=(),
            race_results=(),
        )
        return cls(
            schema_version=SCHEMA_VERSION,
            run_session_id=run_session_id,
            revision=0,
            observed_turn=0,
            goals=(),
            race_results=(),
            revisions=(),
            current_view_sha256=_view_head_sha(view, _ZERO_SHA),
        )

    def active_goals(self) -> tuple[CareerGoal, ...]:
        return tuple(goal for goal in self.goals if goal.status == "active")

    def pending_named_goals(self) -> tuple[CareerGoal, ...]:
        return tuple(goal for goal in self.active_goals()
                     if goal.goal_kind == "named_race_rank" and goal.target_race_id is None)

    def pending_count_goals(self) -> tuple[CareerGoal, ...]:
        return tuple(goal for goal in self.active_goals()
                     if goal.goal_kind == "graded_race_rank_count"
                     and goal.progress_basis == "verified_lower_bound"
                     and goal.deadline_turn is None)

    def required_remaining(self, goal_instance_id: str) -> int:
        for goal in self.goals:
            if goal.goal_instance_id == goal_instance_id:
                if goal.progress_basis == "verified_lower_bound":
                    raise CareerGoalLedgerError("count_goal_progress_lower_bound_only")
                return max(goal.required_count - goal.completed_count, 0)
        raise CareerGoalLedgerError("goal_instance_unknown")

    def to_dict(self) -> dict[str, object]:
        return {
            "schema_version": self.schema_version,
            "run_session_id": self.run_session_id,
            "revision": self.revision,
            "observed_turn": self.observed_turn,
            "goals": [goal.to_dict() for goal in self.goals],
            "race_results": [dict(result) for result in self.race_results],
            "revisions": [_json_copy(revision) for revision in self.revisions],
            "current_view_sha256": self.current_view_sha256,
        }


@dataclass(frozen=True)
class LedgerMergeResult:
    ledger: CareerGoalLedger
    status: str
    reason: str
    progressed_goal_ids: tuple[str, ...] = ()


@dataclass(frozen=True)
class NamedGoalCompletionReceipt:
    run_session_id: str
    observed_turn: int
    goal_instance_id: str
    target_race_id: str
    grade: str
    required_rank: int
    required_count: int
    candidate_race_ids: tuple[str, ...]
    source_path: str
    source_frame_sha256: str
    normalized_text: str
    normalized_text_sha256: str
    receipt_sha256: str

    def to_dict(self) -> dict[str, object]:
        payload = asdict(self)
        payload["candidate_race_ids"] = list(self.candidate_race_ids)
        return payload


def build_named_goal_completion_receipt(
    *, run_session_id: str, observed_turn: int, active_goal: CareerGoal,
    source_path: str | Path, source_frame_sha256: str, visible_text: str,
    allow_continue_variant: bool = False,
) -> NamedGoalCompletionReceipt:
    return _receipts.build_named_goal_completion_receipt(
        _hooks, run_session_id=run_session_id, observed_turn=observed_turn, active_goal=active_goal,
        source_path=source_path, source_frame_sha256=source_frame_sha256, visible_text=visible_text,
        allow_continue_variant=allow_continue_variant,
    )


def _validate_named_goal_completion_receipt(receipt: NamedGoalCompletionReceipt) -> None:
    return _receipts._validate_named_goal_completion_receipt(_hooks, receipt)


@dataclass(frozen=True)
class CountGoalCompletionReceipt:
    run_session_id: str
    observed_turn: int
    goal_instance_id: str
    grade: str
    required_rank: int
    required_count: int
    source_path: str
    source_frame_sha256: str
    normalized_text: str
    normalized_text_sha256: str
    receipt_sha256: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def build_count_goal_completion_receipt(
    *, run_session_id: str, observed_turn: int, active_goal: CareerGoal,
    source_path: str | Path, source_frame_sha256: str, visible_text: str,
    allow_continue_variant: bool = False,
) -> CountGoalCompletionReceipt:
    return _receipts.build_count_goal_completion_receipt(
        _hooks, run_session_id=run_session_id, observed_turn=observed_turn, active_goal=active_goal,
        source_path=source_path, source_frame_sha256=source_frame_sha256, visible_text=visible_text,
        allow_continue_variant=allow_continue_variant,
    )


def _validate_count_goal_completion_receipt(receipt: CountGoalCompletionReceipt) -> None:
    return _receipts._validate_count_goal_completion_receipt(_hooks, receipt)


@dataclass(frozen=True)
class CountGoalMainMenuCompletionReceipt:
    run_session_id: str
    observed_turn: int
    ledger_revision: int
    ledger_view_sha256: str
    goal_instance_id: str
    grade: str
    required_rank: int
    required_count: int
    deadline_turn: int
    anchor: dict[str, object]
    source_path: str
    source_frame_sha256: str
    receipt_sha256: str

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _validate_count_main_menu_predecessor(goal: Mapping[str, object], revision: Mapping[str, object],
                                        prior_view: Mapping[str, object]) -> None:
    return _receipts._validate_count_main_menu_predecessor(_hooks, goal, revision, prior_view)


def _count_main_menu_completion_goal(ledger: CareerGoalLedger) -> CareerGoal:
    return _receipts._count_main_menu_completion_goal(_hooks, ledger)


def build_count_goal_main_menu_completion_receipt(
    *, ledger: CareerGoalLedger, anchor: Mapping[str, object], run_session_id: str,
    observed_turn: int, source_path: str | Path, source_frame_sha256: str,
) -> CountGoalMainMenuCompletionReceipt:
    """Bind a main-menu achieved marker to the latest qualifying count result."""
    return _receipts.build_count_goal_main_menu_completion_receipt(
        _hooks, ledger=ledger, anchor=anchor, run_session_id=run_session_id,
        observed_turn=observed_turn, source_path=source_path, source_frame_sha256=source_frame_sha256,
    )


def _validate_count_goal_main_menu_completion_receipt(receipt: CountGoalMainMenuCompletionReceipt) -> None:
    return _receipts._validate_count_goal_main_menu_completion_receipt(_hooks, receipt)


class CareerGoalLedgerStore:
    def load(
        self,
        path: Path,
        *,
        expected_run_session_id: str,
    ) -> CareerGoalLedger:
        return _storage.load(_hooks, self, path, expected_run_session_id=expected_run_session_id)

    def merge_observation(
        self,
        ledger: CareerGoalLedger,
        observation: CareerGoalObservation,
    ) -> LedgerMergeResult:
        return _observations.merge_observation(_hooks, self, ledger, observation)

    def _validated_main_menu_occurrence(
        self, ledger: CareerGoalLedger, *, anchor: Mapping[str, object],
        observed_turn: int, source_frame_sha256: str,
        expected_run_session_id: str, race_calendar: RaceCalendar,
    ) -> tuple[Mapping[str, object], tuple[str, ...], str, int]:
        """Validate the existing same-frame header contract without mutation.

        The supervisor owns freshness: it calls the provider on the final source
        frame in this run, never on a manual state-context anchor.
        """
        return _observations._validated_main_menu_occurrence(
            _hooks, self, ledger, anchor=anchor, observed_turn=observed_turn,
            source_frame_sha256=source_frame_sha256, expected_run_session_id=expected_run_session_id,
            race_calendar=race_calendar,
        )

    def bind_count_goal_deadline(
        self, ledger: CareerGoalLedger, *, anchor: Mapping[str, object],
        observed_turn: int, source_frame_sha256: str,
        expected_run_session_id: str,
    ) -> LedgerMergeResult:
        """Bind only a persisted lower-bound count goal; never infer progress."""
        return _observations.bind_count_goal_deadline(
            _hooks, self, ledger, anchor=anchor, observed_turn=observed_turn,
            source_frame_sha256=source_frame_sha256, expected_run_session_id=expected_run_session_id,
        )

    def bind_named_goal_occurrence(
        self, ledger: CareerGoalLedger, *, anchor: Mapping[str, object],
        observed_turn: int, source_frame_sha256: str,
        expected_run_session_id: str, race_calendar: RaceCalendar,
    ) -> LedgerMergeResult:
        """Bind persisted summary content; this API cannot seed an empty ledger."""
        return _observations.bind_named_goal_occurrence(
            _hooks, self, ledger, anchor=anchor, observed_turn=observed_turn,
            source_frame_sha256=source_frame_sha256, expected_run_session_id=expected_run_session_id,
            race_calendar=race_calendar,
        )

    def recover_named_goal_from_main_menu(
        self, ledger: CareerGoalLedger, *, anchor: Mapping[str, object],
        observed_turn: int, source_frame_sha256: str,
        expected_run_session_id: str, race_calendar: RaceCalendar,
    ) -> LedgerMergeResult:
        """Explicit recovery from a fresh header, never a synthetic summary event."""
        return _observations.recover_named_goal_from_main_menu(
            _hooks, self, ledger, anchor=anchor, observed_turn=observed_turn,
            source_frame_sha256=source_frame_sha256, expected_run_session_id=expected_run_session_id,
            race_calendar=race_calendar,
        )

    def record_named_goal_completion(
        self, ledger: CareerGoalLedger, receipt: NamedGoalCompletionReceipt,
    ) -> LedgerMergeResult:
        return _results.record_named_goal_completion(_hooks, self, ledger, receipt)

    def record_count_goal_completion(
        self, ledger: CareerGoalLedger, receipt: CountGoalCompletionReceipt,
    ) -> LedgerMergeResult:
        return _results.record_count_goal_completion(_hooks, self, ledger, receipt)

    def record_count_goal_main_menu_completion(
        self, ledger: CareerGoalLedger, receipt: CountGoalMainMenuCompletionReceipt,
    ) -> LedgerMergeResult:
        return _results.record_count_goal_main_menu_completion(_hooks, self, ledger, receipt)

    def record_race_result(
        self,
        ledger: CareerGoalLedger,
        result: object,
    ) -> LedgerMergeResult:
        return _results.record_race_result(_hooks, self, ledger, result)

    def record_count_race_result(
        self, ledger: CareerGoalLedger, receipt: object, *, calendar: RaceCalendar,
    ) -> LedgerMergeResult:
        """Record one activation-bound result without claiming system completion."""
        return _results.record_count_race_result(_hooks, self, ledger, receipt, calendar=calendar)

    def write_atomic(self, path: Path, ledger: CareerGoalLedger) -> None:
        return _storage.write_atomic(_hooks, self, path, ledger)

    def verify_hash_chain(self, ledger: CareerGoalLedger) -> None:
        return _storage.verify_hash_chain(_hooks, self, ledger)


def _append_revision(
    ledger: CareerGoalLedger,
    *,
    observed_turn: int,
    goals: tuple[CareerGoal, ...],
    race_results: tuple[Mapping[str, object], ...],
    event_kind: str,
    source_sha256: str,
) -> CareerGoalLedger:
    return _revisions._append_revision(
        _hooks, ledger, observed_turn=observed_turn, goals=goals, race_results=race_results,
        event_kind=event_kind, source_sha256=source_sha256,
    )


def _count_goal_instance_id(
    run_session_id: str, *, grade: str, required_rank: int,
    required_count: int, activation_revision: int,
) -> str:
    return _revisions._count_goal_instance_id(
        _hooks, run_session_id, grade=grade, required_rank=required_rank,
        required_count=required_count, activation_revision=activation_revision,
    )


def _goal_instance_id(
    run_session_id: str,
    *,
    goal_kind: str,
    grade: str,
    deadline_turn: int | None,
    target_race_id: str | None = None,
    candidate_race_ids: tuple[str, ...] = (),
) -> str:
    return _revisions._goal_instance_id(
        _hooks, run_session_id, goal_kind=goal_kind, grade=grade, deadline_turn=deadline_turn,
        target_race_id=target_race_id, candidate_race_ids=candidate_race_ids,
    )


def _normalize_race_result(result: object) -> dict[str, object]:
    return _validation._normalize_race_result(_hooks, result)


def _validate_observation(observation: CareerGoalObservation) -> None:
    return _validation._validate_observation(_hooks, observation)


def _validate_candidate_ids(candidates: tuple[str, ...]) -> None:
    return _validation._validate_candidate_ids(_hooks, candidates)


def _validate_goal(goal: CareerGoal) -> None:
    return _validation._validate_goal(_hooks, goal)


def _validate_stored_race_result(result: Mapping[str, object]) -> None:
    return _validation._validate_stored_race_result(_hooks, result)


def _view_dict(
    *,
    run_session_id: str,
    revision: int,
    observed_turn: int,
    goals: tuple[CareerGoal, ...],
    race_results: tuple[Mapping[str, object], ...],
) -> dict[str, object]:
    return _codec._view_dict(
        run_session_id=run_session_id, revision=revision, observed_turn=observed_turn, goals=goals,
        race_results=race_results,
    )


def _validate_view(view: object) -> None:
    return _codec._validate_view(_hooks, view)


def _ledger_from_payload(payload: object) -> CareerGoalLedger:
    return _codec._ledger_from_payload(_hooks, payload)


def _goal_from_dict(value: object) -> CareerGoal:
    return _codec._goal_from_dict(_hooks, value)


def _encode_ledger(ledger: CareerGoalLedger) -> bytes:
    return _codec._encode_ledger(_hooks, ledger)


def _view_head_sha(view: Mapping[str, object], head_sha: str) -> str:
    return _codec._view_head_sha(_hooks, view, head_sha)


def _canonical_json(value: object) -> str:
    return _codec._canonical_json(_hooks, value)


def _canonical_sha(value: object) -> str:
    return _codec._canonical_sha(_hooks, value)


def _json_copy(value: object) -> Any:
    return _codec._json_copy(_hooks, value)


def _require_sha(value: object, reason: str) -> None:
    return _codec._require_sha(_hooks, value, reason)


def _require_nonempty_string(value: object, reason: str) -> None:
    return _codec._require_nonempty_string(_hooks, value, reason)


def _require_nonnegative_int(value: object, reason: str) -> None:
    return _codec._require_nonnegative_int(_hooks, value, reason)


def _require_positive_int(value: object, reason: str) -> None:
    return _codec._require_positive_int(_hooks, value, reason)


def _reject_duplicate_members(
    pairs: list[tuple[str, object]],
) -> dict[str, object]:
    return _codec._reject_duplicate_members(pairs)


def _reject_nonstandard_constant(value: str) -> None:
    return _codec._reject_nonstandard_constant(value)


def _fsync_parent_directory(parent: Path) -> None:
    return _codec._fsync_parent_directory(_hooks, parent)
