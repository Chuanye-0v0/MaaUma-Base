"""Career goal ledger binding, race scheduling, and fan progress."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import secrets
from dataclasses import dataclass
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from core.auto_trainer.career_goal_ledger import (
    CareerGoalLedger,
    CareerGoalLedgerError,
    CareerGoalLedgerStore,
    build_count_goal_main_menu_completion_receipt,
)
from core.auto_trainer.career_supervisor_event_identity_shadow import EventIdentityShadowReport
from core.auto_trainer.config import UGParentGoal
from core.auto_trainer.decision import numeric_blind_terminal_state_errors
from core.auto_trainer.main_menu_state_provider import provide_main_menu_state
from core.auto_trainer.orchestrator import UGParentAutonomousOrchestrator
from core.auto_trainer.race_calendar import RaceCalendar
from core.auto_trainer.race_plan import RacePlan
from core.auto_trainer.race_scheduler import (
    OpportunityConstrainedRaceScheduler,
    RaceScheduleDecision,
    RaceSchedulerError,
    race_schedule_decision_to_dict,
)
from core.auto_trainer.state import TrainingTurnState


@dataclass(frozen=True)
class _CareerRaceRuntime:
    run_dir: Path
    orchestrator: UGParentAutonomousOrchestrator
    ledger_path: Path


    def requires_main_menu_schedule(self, *, state: TrainingTurnState | None = None) -> bool:
        return self.orchestrator.requires_main_menu_schedule(career_state=state)

    def bind_pending_goal(
        self, *, schedule_state: tuple[TrainingTurnState, str | None] | None,
        provider_source: dict[str, Any] | None, turn_index: int,
        recover_from_main_menu: bool = False,
    ) -> str | None:
        store = self.orchestrator.goal_ledger_store
        ledger = store.load(self.ledger_path, expected_run_session_id=self.run_dir.name)
        count_goals = [goal for goal in ledger.active_goals()
                       if goal.goal_kind == "graded_race_rank_count" and goal.progress_basis == "verified_lower_bound"]
        pending = bool(ledger.pending_named_goals())
        if not count_goals and not pending and not recover_from_main_menu:
            return
        unbound_reason = "career_goal_count_calendar_unbound" if count_goals else "career_goal_occurrence_unbound"
        if schedule_state is None or provider_source is None:
            raise CareerGoalLedgerError(unbound_reason)
        state, source_sha = schedule_state
        if (state.turn != turn_index or source_sha is None
            or provider_source.get("sha256") != source_sha
            or state.scenario_state.get("source_frame_sha256") != source_sha):
            raise CareerGoalLedgerError(unbound_reason)
        anchor = state.scenario_state.get("career_calendar_anchor")
        marker = anchor.get("goal_achieved_marker") if isinstance(anchor, dict) else None
        if count_goals and isinstance(marker, dict) and marker.get("present") is True:
            receipt = build_count_goal_main_menu_completion_receipt(
                ledger=ledger,
                anchor=anchor,
                run_session_id=self.run_dir.name,
                observed_turn=turn_index,
                source_path=provider_source.get("path"),
                source_frame_sha256=source_sha,
            )
            merged = store.record_count_goal_main_menu_completion(ledger, receipt)
            if merged.status == "updated":
                store.write_atomic(self.ledger_path, merged.ledger)
            loaded = store.load(self.ledger_path, expected_run_session_id=self.run_dir.name)
            if loaded.current_view_sha256 != merged.ledger.current_view_sha256:
                raise CareerGoalLedgerError("count_goal_main_menu_completion_readback_failed")
            ledger = loaded
            count_goals = [goal for goal in ledger.active_goals()
                           if goal.goal_kind == "graded_race_rank_count"
                           and goal.progress_basis == "verified_lower_bound"]
            if not count_goals:
                return
        if count_goals:
            merged = store.bind_count_goal_deadline(ledger,
                anchor=anchor,
                observed_turn=turn_index, source_frame_sha256=source_sha,
                expected_run_session_id=self.run_dir.name)
            if merged.status == "updated":
                store.write_atomic(self.ledger_path, merged.ledger)
            loaded = store.load(self.ledger_path, expected_run_session_id=self.run_dir.name)
            if (loaded.pending_count_goals() or loaded.current_view_sha256 != merged.ledger.current_view_sha256):
                raise CareerGoalLedgerError("career_goal_binding_readback_failed")
            return "count_calendar_bound_reservation_pending"
        merge = store.bind_named_goal_occurrence if pending else store.recover_named_goal_from_main_menu
        merged = merge(
            ledger, anchor=state.scenario_state.get("career_calendar_anchor"),
            observed_turn=turn_index, source_frame_sha256=source_sha,
            expected_run_session_id=self.run_dir.name, race_calendar=self.orchestrator.race_calendar,
        )
        if merged.status == "updated":
            store.write_atomic(self.ledger_path, merged.ledger)
        loaded = store.load(self.ledger_path, expected_run_session_id=self.run_dir.name)
        if (loaded.pending_named_goals()
            or loaded.current_view_sha256 != merged.ledger.current_view_sha256):
            raise CareerGoalLedgerError("career_goal_binding_readback_failed")

    def plan_and_persist(
        self,
        *,
        state: TrainingTurnState,
        source_frame_sha256: str,
        turn_index: int,
    ) -> tuple[RaceScheduleDecision, Path]:
        store = self.orchestrator.goal_ledger_store
        if store is None:
            raise RaceSchedulerError("race_scheduler_dependencies_incomplete")
        ledger = store.load(
            self.ledger_path,
            expected_run_session_id=self.run_dir.name,
        )
        decision = self.orchestrator.plan_ready_main_menu(
            career_state=state,
            source_frame_sha256=source_frame_sha256,
        )
        destination = (
            self.run_dir
            / "race_schedule_decisions"
            / f"turn_{turn_index:03d}.json"
        )
        _write_canonical_json_atomic(
            destination,
            {
                "schema_version": "race_schedule_decision.v1",
                "run_session_id": self.run_dir.name,
                "turn_index": turn_index,
                "source_frame_sha256": source_frame_sha256,
                "ledger_path": str(self.ledger_path),
                "ledger_revision": ledger.revision,
                "ledger_view_sha256": ledger.current_view_sha256,
                "decision": race_schedule_decision_to_dict(decision),
            },
        )
        return decision, destination


@dataclass(frozen=True)
class EventIdentityShadowArtifact:
    """A same-turn artifact envelope for a non-executable event shadow report."""

    run_session_id: str
    generation: int
    global_action_turn: int
    source_frame_sha256: str
    event_page_sha256: str
    artifact_path: Path
    artifact_sha256: str
    shadow: EventIdentityShadowReport


def _career_goal_ledger_path(args: argparse.Namespace) -> Path:
    configured = getattr(args, "career_goal_ledger_json", None)
    if configured:
        return Path(configured)
    return Path(args.output_root) / args.run_session_id / "career_goal_ledger.json"


def _skip_session_path(args: argparse.Namespace) -> Path:
    configured = getattr(args, "skip_session_json", None)
    if configured:
        return Path(configured)
    return Path(args.output_root) / f"{args.run_session_id}.skip_session.json"


def _route_transition_path(args: argparse.Namespace) -> Path:
    configured = getattr(args, "route_transition_json", None)
    if configured:
        return Path(configured)
    return Path(args.output_root) / f"{args.run_session_id}.route_transition.json"


def _prepare_career_race_runtime(
    args: argparse.Namespace,
) -> _CareerRaceRuntime:
    calendar = RaceCalendar.load(args.race_calendar_json)
    race_plan = (
        RacePlan.load(args.race_plan_json)
        if args.race_plan_json
        else RacePlan.from_dict(
            {
                "schema_version": "race_plan.v1",
                "plan_id": "read_only_default",
                "reserve_opportunities": 1,
                "allow_goal_failure": False,
                "directives": [],
            }
        )
    )
    run_dir = Path(args.output_root) / args.run_session_id
    ledger_path = _career_goal_ledger_path(args)
    store = CareerGoalLedgerStore()
    if ledger_path.exists():
        store.load(
            ledger_path,
            expected_run_session_id=args.run_session_id,
        )
    else:
        store.write_atomic(
            ledger_path,
            CareerGoalLedger.empty(args.run_session_id),
        )
    _write_canonical_json_atomic(
        run_dir / "race_calendar_manifest.json",
        {
            "schema_version": "race_calendar_manifest.v1",
            "run_session_id": args.run_session_id,
            "calendar_id": calendar.calendar_id,
            "calendar_sha256": calendar.calendar_sha256,
            "apk_database_sha256": calendar.apk_database_sha256,
            "entry_count": len(calendar.entries),
        },
    )
    _write_canonical_json_atomic(
        run_dir / "race_plan_snapshot.json",
        {
            "schema_version": race_plan.schema_version,
            "run_session_id": args.run_session_id,
            "plan_id": race_plan.plan_id,
            "reserve_opportunities": race_plan.reserve_opportunities,
            "allow_goal_failure": race_plan.allow_goal_failure,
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
                for item in race_plan.directives
            ],
        },
    )
    orchestrator = UGParentAutonomousOrchestrator(
        goal=UGParentGoal.default(),
        run_dir=run_dir,
        routes=SimpleNamespace(),
        race_calendar=calendar,
        race_plan=race_plan,
        goal_ledger_store=store,
        race_scheduler=OpportunityConstrainedRaceScheduler(),
        career_goal_ledger_path=ledger_path,
    )
    return _CareerRaceRuntime(
        run_dir=run_dir,
        orchestrator=orchestrator,
        ledger_path=ledger_path,
    )


def _write_canonical_json_atomic(path: Path, payload: object) -> None:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    encoded = (
        json.dumps(
            payload,
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")
    if destination.exists():
        if destination.read_bytes() != encoded:
            raise OSError("career_race_artifact_conflict")
        return
    temporary = destination.with_name(
        f".{destination.name}.{secrets.token_hex(8)}.tmp"
    )
    try:
        temporary.write_bytes(encoded)
        os.replace(temporary, destination)
        if destination.read_bytes() != encoded:
            raise OSError("career_race_artifact_atomic_verify_failed")
    finally:
        temporary.unlink(missing_ok=True)


class _NumericBlindProviderRefresh(ValueError):
    pass


def _race_schedule_state_for_turn(
    *,
    turn_index: int,
    turn_root: Path,
    context_path: Path | None,
    provider_source: dict[str, Any] | None,
    race_calendar: RaceCalendar,
    allow_observation_refresh: bool = False,
) -> tuple[TrainingTurnState, str | None] | None:
    if provider_source is not None:
        source_path = provider_source.get("path")
        source_sha256 = provider_source.get("sha256")
        if (
            type(source_path) is not str
            or type(source_sha256) is not str
            or hashlib.sha256(Path(source_path).read_bytes()).hexdigest()
            != source_sha256
        ):
            raise ValueError("race_schedule_provider_source_invalid")
        provider_report = provide_main_menu_state(
            source_path,
            turn_root / "race_schedule_state_context.json",
            turn_index=turn_index,
            consensus_png_paths=provider_source.get("consensus_paths", ()),
            race_calendar=race_calendar,
        )
        raw_state = provider_report.get("state_context")
        if not isinstance(raw_state, dict):
            analyzer = provider_report.get("analyzer") or {}
            errors = analyzer.get("errors")
            if (allow_observation_refresh and provider_report.get("valid_for_training") is False
                    and isinstance(errors, list) and all(isinstance(error, str) for error in errors)
                    and not numeric_blind_terminal_state_errors(errors)):
                raise _NumericBlindProviderRefresh("race_schedule_provider_observation_unreadable")
            raise ValueError("race_schedule_provider_state_invalid")
    elif context_path is not None:
        payload = json.loads(context_path.read_text(encoding="utf-8-sig"))
        raw_state = payload.get("state_context") if isinstance(payload, dict) else None
        if not isinstance(raw_state, dict):
            raw_state = payload
        if not isinstance(raw_state, dict):
            raise ValueError("race_schedule_state_context_invalid")
        scenario = raw_state.get("scenario_state")
        source_sha256 = (
            scenario.get("source_frame_sha256")
            if isinstance(scenario, dict)
            else None
        )
        if (
            type(source_sha256) is not str
            or len(source_sha256) != 64
            or any(char not in "0123456789abcdef" for char in source_sha256)
        ):
            # Preserve the state for mandatory/count rejection; missing source
            # evidence must not erase scheduling demand and fall into training.
            source_sha256 = None
    else:
        return None
    normalized = dict(raw_state)
    normalized["screen"] = "ready_main_menu"
    scenario_state = normalized.get("scenario_state")
    scenario_state = (
        dict(scenario_state)
        if isinstance(scenario_state, dict)
        else {}
    )
    scenario_state["source_frame_sha256"] = source_sha256
    if provider_source is None:
        # Manual state context is not a fresh route capture, even if it copies
        # a previously verified header anchor.
        scenario_state.pop("career_calendar_anchor", None)
    normalized["scenario_state"] = scenario_state
    return TrainingTurnState.from_dict(normalized), source_sha256


def _race_schedule_before_training(
    args, *, turn_index, turn_root, context_path, provider_source, seen_sources,
    race_calendar, control_driver=None,
):
    """Refresh the bound main-menu observation before scheduling or collecting tabs."""
    from .provider import _capture_condition_resync_source

    state_kwargs = dict(turn_index=turn_index, turn_root=turn_root, context_path=context_path,
                        race_calendar=race_calendar)
    allow_refresh = args.mode == "live" and getattr(args, "numeric_blind_fallback", False)
    try:
        state = _race_schedule_state_for_turn(
            provider_source=provider_source, allow_observation_refresh=allow_refresh, **state_kwargs,
        )
    except _NumericBlindProviderRefresh:
        source = _capture_condition_resync_source(
            args, provider_source, turn_root / "numeric_blind_provider_refresh", control_driver=control_driver,
        )
        original = provider_source["path"], provider_source["sha256"]
        if any(path == source["path"] or sha == source["sha256"]
               for path, sha in seen_sources if (path, sha) != original):
            raise ValueError("numeric_blind_provider_refresh_source_reused")
        state = _race_schedule_state_for_turn(provider_source=source, **state_kwargs)
        seen_sources.add((source["path"], source["sha256"]))
        return state, source
    return state, provider_source


def _fan_shortfall_handoff_due(
    schedule_state: tuple[TrainingTurnState, str | None] | None,
) -> bool:
    if schedule_state is None:
        return False
    state, source_sha256 = schedule_state
    anchor = state.scenario_state.get("career_calendar_anchor")
    if (
        not isinstance(anchor, dict)
        or anchor.get("status") != "verified"
        or anchor.get("source_frame_sha256") != source_sha256
        or anchor.get("goal_kind") != "fan_count"
        or type(anchor.get("required_fans")) is not int
        or anchor["required_fans"] <= 0
        or type(anchor.get("remaining_turns")) is not int
        or not 1 <= anchor["remaining_turns"] <= 6
    ):
        return False
    marker = anchor.get("goal_achieved_marker")
    if not isinstance(marker, dict) or marker.get("source_frame_sha256") != source_sha256:
        return False
    if marker.get("verified") is True and marker.get("present") is True:
        return False
    if (
        marker.get("verified") is True
        and marker.get("present") is False
        and marker.get("reason") == "fan_shortfall_verified"
        and type(marker.get("remaining_fans")) is int
        and marker["remaining_fans"] > 0
    ):
        return True
    color = marker.get("color_evidence")
    return bool(
        marker.get("verified") is False
        and marker.get("present") is False
        and marker.get("reason") == "goal_marker_orange_unverified"
        and isinstance(color, dict)
        and type(color.get("orange_pixels")) is int
        and color["orange_pixels"] < 100
        and isinstance(color.get("orange_ratio"), (int, float))
        and not isinstance(color.get("orange_ratio"), bool)
        and float(color["orange_ratio"]) < 0.05
    )


def _fan_shortfall_entry_progress(
    race_report: dict[str, Any], *, allowed_grades: tuple[str, ...] = ("G2", "G3"),
) -> dict[str, Any]:
    progress = {
        "schema_version": "uma.fan_shortfall_race_progress.v1",
        "entry_consumed": False,
        "confirmation_step": None,
        "reason": "fan_shortfall_confirmation_missing",
    }
    steps = race_report.get("step_reports") if isinstance(race_report, dict) else None
    if not isinstance(steps, list):
        return progress
    valid: list[int] = []
    saw_candidate = False
    for row in steps:
        if not isinstance(row, dict) or not isinstance(row.get("result"), dict):
            continue
        step = row.get("step")
        result = row["result"]
        decision = result.get("decision")
        if not isinstance(decision, dict) or decision.get(
            "consume_fan_goal_shortfall_selected_verification"
        ) is not True:
            continue
        saw_candidate = True
        evidence = decision.get("evidence")
        proof = (
            evidence.get("fan_goal_shortfall_selected_verification")
            if isinstance(evidence, dict)
            else None
        )
        tap = decision.get("tap")
        safety = result.get("safety_verdict")
        stars = (
            proof.get("gold_star_surface_distance_evidence")
            if isinstance(proof, dict)
            else None
        )
        if (
            type(step) is int
            and step > 0
            and result.get("performed") is True
            and result.get("tap_performed") is True
            and result.get("reason") == "confirm_fan_goal_shortfall_selected_race"
            and decision.get("action") == "tap"
            and decision.get("reason") == result["reason"]
            and isinstance(tap, dict)
            and tap.get("coordinate_name")
            == "race_confirm.fan_goal_shortfall_selected"
            and isinstance(safety, dict)
            and safety.get("allowed") is True
            and safety.get("action_id")
            == "race_confirm.fan_goal_shortfall_selected"
            and isinstance(proof, dict)
            and proof.get("source") == "race_list.fan_goal_shortfall_selected_card"
            and proof.get("action_id")
            == "race_list.fan_goal_shortfall_selected_entry"
            and proof.get("single_use") is True
            and proof.get("confirmation_source")
            == "race_detail_confirm.foreground_positioned_ocr"
            and proof.get("grade") in allowed_grades
            and type(proof.get("fan_shortfall")) is int
            and proof["fan_shortfall"] > 0
            and type(proof.get("fan_reward")) is int
            and proof["fan_reward"] >= proof["fan_shortfall"]
            and isinstance(stars, list)
            and len(stars) == 2
            and stars[0] == "草地"
            and stars[1] in {"短距离", "英里", "中距离", "长距离"}
        ):
            valid.append(step)
    if len(valid) == 1:
        progress.update(
            entry_consumed=True,
            confirmation_step=valid[0],
            reason="fan_shortfall_entry_consumed",
        )
    elif len(valid) > 1:
        progress["reason"] = "fan_shortfall_confirmation_ambiguous"
    elif saw_candidate:
        progress["reason"] = "fan_shortfall_confirmation_unverified"
    return progress


def _fan_shortfall_route_authorized(args: argparse.Namespace) -> bool:
    return bool(
        args.race_route_between_turns
        and args.allow_enter_race
        and args.allow_enter_race_from_main_menu
        and args.allow_fan_goal_recommended_race
        and args.allow_confirm_race
    )
