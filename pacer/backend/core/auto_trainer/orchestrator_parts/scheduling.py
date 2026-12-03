"""Resolve race eligibility and schedule opportunities from the current turn."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from ..orchestrator import RaceEligibilityEvidence, RaceScheduleDecision, TrainingTurnState


def _scenario_mandatory_race_ids(hooks, scenario_state: dict[str, Any]) -> tuple[str, ...]:
    mandatory = scenario_state.get("scenario_mandatory_race_ids", ())
    if type(mandatory) is list:
        mandatory = tuple(mandatory)
    if (
        type(mandatory) is not tuple
        or any(type(item) is not str or not item for item in mandatory)
        or len(set(mandatory)) != len(mandatory)
    ):
        raise hooks.RaceSchedulerError("scenario_mandatory_invalid")
    return mandatory


def _fan_count_from_state(hooks, scenario_state: dict[str, Any]) -> int | None:
    value = scenario_state.get("fan_count")
    if value is None:
        return None
    if type(value) is not int or value < 0:
        raise hooks.RaceSchedulerError("fan_count_invalid")
    return value


def _race_eligibility_from_state(
    hooks,
    scenario_state: dict[str, Any],
) -> dict[str, RaceEligibilityEvidence]:
    raw = scenario_state.get("race_eligibility", {})
    if type(raw) is not dict:
        raise hooks.RaceSchedulerError("eligibility_mapping_invalid")
    result: dict[str, RaceEligibilityEvidence] = {}
    expected_keys = {
        "aptitude_ok",
        "condition_ok",
        "consecutive_race_ok",
        "evidence_sha256",
    }
    for race_id, row in raw.items():
        if (
            type(race_id) is not str
            or type(row) is not dict
            or set(row) != expected_keys
        ):
            raise hooks.RaceSchedulerError("eligibility_mapping_invalid")
        result[race_id] = hooks.RaceEligibilityEvidence(
            race_id=race_id,
            aptitude_ok=row["aptitude_ok"],
            condition_ok=row["condition_ok"],
            consecutive_race_ok=row["consecutive_race_ok"],
            evidence_sha256=row["evidence_sha256"],
        )
    return result


def race_scheduling_enabled(hooks, self) -> bool:
    configured = (
        self.race_calendar,
        self.race_plan,
        self.goal_ledger_store,
        self.race_scheduler,
    )
    if all(item is None for item in configured):
        return False
    if any(item is None for item in configured):
        raise hooks.RaceSchedulerError("race_scheduler_dependencies_incomplete")
    return True


def requires_main_menu_schedule(hooks, self, *, career_state: TrainingTurnState | None = None) -> bool:
    if not self.race_scheduling_enabled:
        return False
    mandatory = hooks._scenario_mandatory_race_ids(
        career_state.scenario_state if career_state is not None else {}
    )
    ledger_path = self.career_goal_ledger_path
    ledger = (
        self.goal_ledger_store.load(ledger_path, expected_run_session_id=self.run_dir.name)
        if ledger_path.exists() else hooks.CareerGoalLedger.empty(self.run_dir.name)
    )
    return bool(
        any(goal.goal_kind == "graded_race_rank_count" for goal in ledger.active_goals())
        or any(item.executable for item in self.race_plan.directives)
        or mandatory
    )


def _calendar_turn_from_anchor(hooks, self, career_state: TrainingTurnState, source_sha: str) -> int:
    anchor = career_state.scenario_state.get("career_calendar_anchor")
    if not isinstance(anchor, dict) or anchor.get("status") != "verified" or anchor.get("basis") != "same_frame_main_menu_header":
        raise hooks.RaceSchedulerError("race_schedule_calendar_unbound")
    if anchor.get("source_frame_sha256") != source_sha:
        raise hooks.RaceSchedulerError("race_schedule_calendar_source_mismatch")
    time = anchor.get("career_time")
    if not isinstance(time, dict):
        raise hooks.RaceSchedulerError("race_schedule_calendar_unbound")
    try:
        turn = hooks.career_global_turn(
            stage=time.get("stage"), year_index=time.get("year_index"),
            month=time.get("month"), half=time.get("half"),
        )
    except (hooks.RaceCalendarError, TypeError) as exc:
        raise hooks.RaceSchedulerError("race_schedule_calendar_unbound") from exc
    remaining = anchor.get("remaining_turns")
    evidence = anchor.get("evidence")
    remaining_evidence = evidence.get("remaining_field_evidence") if isinstance(evidence, dict) else None
    race_id = anchor.get("target_race_id")
    entry = self.race_calendar.get(race_id) if type(race_id) is str else None
    if (
        type(time.get("global_turn")) is not int or time["global_turn"] != turn
        or type(remaining) is not int or not 0 <= remaining <= 99
        or not isinstance(remaining_evidence, dict)
        or type(remaining_evidence.get("value")) is not int
        or remaining_evidence["value"] != remaining
        or anchor.get("goal_kind") != "named_race_rank"
        or type(anchor.get("required_rank")) is not int or anchor["required_rank"] <= 0
        or entry is None or entry.schedule_status != "verified" or entry.career_time is None
        or entry.grade != anchor.get("grade")
        or type(anchor.get("target_calendar_turn")) is not int
        or anchor["target_calendar_turn"] != entry.career_time.global_turn
        or turn + remaining != entry.career_time.global_turn
    ):
        raise hooks.RaceSchedulerError("race_schedule_calendar_unbound")
    return turn


def plan_ready_main_menu(
    hooks,
    self,
    *,
    career_state: TrainingTurnState,
    source_frame_sha256: str,
) -> RaceScheduleDecision:
    if not self.race_scheduling_enabled:
        raise hooks.RaceSchedulerError("race_scheduler_not_configured")
    if not isinstance(career_state, hooks.TrainingTurnState):
        raise hooks.RaceSchedulerError("training_turn_state_required")
    if (
        type(source_frame_sha256) is not str
        or hooks._SHA256_RE.fullmatch(source_frame_sha256) is None
    ):
        raise hooks.RaceSchedulerError("race_schedule_source_sha_invalid")
    scenario_state = career_state.scenario_state
    if scenario_state.get("source_frame_sha256") != source_frame_sha256:
        raise hooks.RaceSchedulerError("race_schedule_source_sha_mismatch")
    if career_state.turn is None or career_state.turn <= 0:
        raise hooks.RaceSchedulerError("race_schedule_turn_unknown")
    eligibility = hooks._race_eligibility_from_state(scenario_state)
    mandatory = hooks._scenario_mandatory_race_ids(scenario_state)
    ledger_path = self.career_goal_ledger_path
    ledger = (
        self.goal_ledger_store.load(
            ledger_path,
            expected_run_session_id=self.run_dir.name,
        )
        if ledger_path.exists()
        else hooks.CareerGoalLedger.empty(self.run_dir.name)
    )
    count_goals = tuple(goal for goal in ledger.active_goals()
                        if goal.goal_kind == "graded_race_rank_count")
    if count_goals:
        if any(goal.progress_basis != "verified_lower_bound" or goal.deadline_turn is None
               for goal in count_goals):
            raise hooks.RaceSchedulerError("career_goal_calendar_unbound")
        anchor = scenario_state.get("career_calendar_anchor")
        validated = self.goal_ledger_store.bind_count_goal_deadline(
            ledger, anchor=anchor, observed_turn=career_state.turn,
            source_frame_sha256=source_frame_sha256,
            expected_run_session_id=self.run_dir.name,
        )
        if validated.status != "no_change":
            raise hooks.RaceSchedulerError("career_goal_calendar_unbound")
        calendar_turn = anchor["career_time"]["global_turn"]
    else:
        calendar_turn = self._calendar_turn_from_anchor(career_state, source_frame_sha256)
    return self.race_scheduler.get_schedule_candidates(
        career_state=hooks.RaceSchedulingState(
            current_turn=calendar_turn,
            observed_runner_turn=career_state.turn,
            fan_count=hooks._fan_count_from_state(scenario_state),
            eligibility_by_race_id=eligibility,
        ),
        ledger=ledger,
        calendar=self.race_calendar,
        race_plan=self.race_plan,
        scenario_mandatory=mandatory,
    )
