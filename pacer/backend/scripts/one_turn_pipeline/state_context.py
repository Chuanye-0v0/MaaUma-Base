"""Read, bind, and archive the state used to decide a training turn."""
from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any
from core.auto_trainer.condition_context import (
    load_explicit_condition_context,
    merge_explicit_conditions,
)
from core.auto_trainer.config import load_goal_config
from core.auto_trainer.pacer_storage import _io
from .artifacts import (
    _atomic_write_json,
    _record_condition_context,
    _record_state_context_paths,
    _sha256_file,
)
from .capture import _capture_context_path, _inject_same_turn_purchase_marker
from .ss_comparison import _bind_larc_strategy18_growth
from .turn_state import PipelineTurn


def _validate_state_context_configuration(args: argparse.Namespace) -> None:
    if args.mode == "live" and args.state_context_provider != "main-menu-png":
        raise ValueError("live_requires_main_menu_state_provider")


def _advisor_source(args: argparse.Namespace) -> str:
    if getattr(args, "structured_advisor_mode", "off") != "off":
        return f"structured_{args.structured_advisor_mode}"
    if args.ai_review_command:
        return "command"
    if args.ai_review_json:
        return "static_dry_run"
    return "none"


def _read_state_context_snapshot(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(_io(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise ValueError(f"state_context_snapshot_missing:{path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"state_context_snapshot_invalid:{path}:{exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"state_context_snapshot_root_not_object:{path}")
    return data


def _load_condition_context(
    args: argparse.Namespace,
    *,
    required_turn_root: Path,
    formal_condition_binding_key: str | None,
    expected_turn_index: int,
) -> dict[str, Any] | None:
    if args.require_explicit_condition_probe and not args.condition_report_json:
        raise ValueError("explicit_condition_probe_report_required")
    if not args.condition_report_json:
        return None
    if args.require_explicit_condition_probe and formal_condition_binding_key is None:
        raise ValueError("condition_binding_key_missing")
    return load_explicit_condition_context(
        args.condition_report_json,
        required_turn_root=required_turn_root,
        formal_live=args.mode == "live" and args.require_explicit_condition_probe,
        formal_binding_key=formal_condition_binding_key,
        expected_turn_id=args.actual_group_id,
        expected_turn_index=expected_turn_index,
    )


def _merge_condition_context_into_state_context(
    state_context: dict[str, Any],
    condition_context: dict[str, Any] | None,
    *,
    mode: str,
) -> dict[str, Any]:
    scenario_state = state_context.get("scenario_state")
    has_preexisting_condition_context = isinstance(scenario_state, dict) and (
        "conditions" in scenario_state or "condition_context" in scenario_state
    )
    if mode == "live" and has_preexisting_condition_context:
        if condition_context is None:
            raise ValueError("untrusted_preexisting_condition_context_in_live")
        state_context = dict(state_context)
        sanitized_scenario_state = dict(scenario_state)
        sanitized_scenario_state.pop("conditions", None)
        sanitized_scenario_state.pop("condition_context", None)
        state_context["scenario_state"] = sanitized_scenario_state
    if condition_context is None:
        return state_context
    return merge_explicit_conditions(state_context, condition_context)


def _bind_turn_context(turn: PipelineTurn):
    args = turn.args
    capture_report = turn.capture_report
    condition_context = turn.condition_context
    provider_stage = turn.provider_stage
    training_parser = turn.training_parser
    turn.manifest_path = Path(str(capture_report["manifest_path"]))
    turn.execution_root = Path(str(capture_report["output_root"]))
    turn.state_context_source_path = Path(
        provider_stage["state_context_source_path"]
        if provider_stage is not None
        else args.state_context_json
    )
    turn.state_context_snapshot_path = _capture_context_path(capture_report, turn.execution_root)
    turn.state_context = _read_state_context_snapshot(turn.state_context_snapshot_path)
    growth_source_bound = _bind_larc_strategy18_growth(args, turn.state_context, provider_stage)
    purchase_marker_added = _inject_same_turn_purchase_marker(args, turn.state_context)
    if turn.larc_supporter_goal is not None:
        turn.state_context["scenario_state"] = {
            **turn.state_context.get("scenario_state", {}),
            "larc_supporter_goal": turn.larc_supporter_goal,
        }
    if turn.larc_fan_plan is not None:
        turn.state_context.setdefault("scenario_state", {})["larc_fan_plan"] = turn.larc_fan_plan
    if turn.larc_friend_outing is not None:
        turn.state_context["scenario_state"] = {
            **turn.state_context.get("scenario_state", {}), "larc_friend_outing": turn.larc_friend_outing,
        }
    turn.attribute_session = None
    if (turn.state_context.get("scenario_state", {}).get("scenario") == "larc"
            and args.transition_session_json and Path(args.transition_session_json).is_file()):
        from core.auto_trainer.larc_attribute_session import load_attribute_context
        from core.auto_trainer.larc_strategy_params import unified_larc_enabled
        turn.attribute_session = Path(args.transition_session_json).parent
        from core.auto_trainer.larc_trainee_growth import load_trainee_growth_context
        turn.state_context["scenario_state"].update(
            load_trainee_growth_context(turn.attribute_session, args.run_session_id))
        _unified_goal = unified_larc_enabled(load_goal_config(args.goal_config))
        turn.state_context["scenario_state"].update(
            load_attribute_context(turn.attribute_session, args.run_session_id, args.turn_index,
                first_expedition_memory=_unified_goal,
                departure18_memory=_unified_goal))
        from core.auto_trainer.larc_capacity import capacity_context
        turn.state_context["scenario_state"]["larc_capacity"] = capacity_context(
            turn.attribute_session, args.run_session_id, args.turn_index,
            roster_path=(args.larc_member_roster_json
                         or getattr(training_parser, "larc_roster_path", None)))
        from core.auto_trainer.run_support_profile import load_profile
        try:
            support_profile = load_profile(turn.attribute_session.parent, args.run_session_id)
        except (OSError, ValueError):
            support_profile = None
        if support_profile is not None:
            turn.state_context["scenario_state"]["support_card_profile"] = support_profile
            if isinstance(support_profile.get("deck_inspect"), dict):
                turn.state_context["scenario_state"]["larc_observed_deck"] = support_profile["deck_inspect"]
    # Match the SS comparator's run-local history, including parser-owned rosters.
    larc_roster = (training_parser.get_larc_roster(args.run_session_id)
                  if turn.state_context.get("scenario_state", {}).get("scenario") == "larc"
                  and training_parser is not None and training_parser.larc_roster_path is not None else None)
    if larc_roster is not None:
        turn.state_context["scenario_state"]["larc_ss_execution_count"] = len(larc_roster.to_dict()["ss_executions"])
        from core.auto_trainer.larc_strategy_params import unified_larc_enabled
        if unified_larc_enabled(load_goal_config(args.goal_config)):
            from core.auto_trainer.larc_action_history import ss_wins_context
            turn.state_context['scenario_state']['larc_ss_wins'] = ss_wins_context(
                args.run_session_id, args.turn_index,
                current=turn.state_context['scenario_state'].get('larc_ss_wins'), roster=larc_roster.to_dict())
    # Optional asset history is projected only from the original persisted
    # roster. A confirmation is not a result, and missing caps keep B on the
    # old scoring path without extra captures, writes, or game actions.
    from core.auto_trainer.larc_strategy_params import unified_larc_enabled
    strategy181_context_enabled = (turn.state_context.get('scenario_state', {}).get('scenario') == 'larc'
        and unified_larc_enabled(load_goal_config(args.goal_config)))
    if strategy181_context_enabled:
        from core.auto_trainer.larc_strategy181_observation import observation_context
        turn.state_context['scenario_state']['larc_strategy181_observation'] = observation_context(
            args.run_session_id, args.turn_index,
            roster=larc_roster.to_dict() if larc_roster is not None else None)
    turn.state_context = _merge_condition_context_into_state_context(
        turn.state_context,
        condition_context,
        mode=args.mode,
    )
    if (condition_context is not None or turn.larc_fan_plan is not None or turn.larc_supporter_goal is not None
            or turn.larc_friend_outing is not None or turn.attribute_session is not None or larc_roster is not None
            or purchase_marker_added or growth_source_bound or strategy181_context_enabled):
        _atomic_write_json(turn.state_context_snapshot_path, turn.state_context)
    turn.state_context_paths = {
        "source_path": str(turn.state_context_source_path),
        "source_sha256": _sha256_file(turn.state_context_source_path),
        "snapshot_path": str(turn.state_context_snapshot_path),
        "snapshot_sha256": _sha256_file(turn.state_context_snapshot_path),
    }
    if provider_stage is not None:
        turn.state_context_paths.update(
            {
                "provider_path": provider_stage["provider_path"],
                "source_screenshot_path": provider_stage["source_screenshot_path"],
                "source_screenshot_sha256": provider_stage["source_screenshot_sha256"],
            }
        )
    capture_report["state_context_source_path"] = turn.state_context_paths["source_path"]
    capture_report["state_context_snapshot_path"] = turn.state_context_paths["snapshot_path"]
    _record_state_context_paths(turn.manifest_path, turn.state_context_paths)
    if condition_context is not None:
        _record_condition_context(turn.manifest_path, condition_context["metadata"])
