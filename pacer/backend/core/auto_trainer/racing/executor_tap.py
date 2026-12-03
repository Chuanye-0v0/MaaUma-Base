"""Stage verified race entries and handle the outcome of one tap."""
from __future__ import annotations

from .executor_postconditions import apply_session_updates, confirm_tap, finish_race_list_back


def execute_tap(hooks, self, ctx):
    session = ctx.session
    screenshot_path = ctx.screenshot_path
    transition_preflight = ctx.transition_preflight
    adb = ctx.adb
    base_policy = ctx.base_policy
    packet = ctx.packet
    decision = ctx.decision
    safety_evidence = ctx.safety_evidence
    observed_control = ctx.observed_control
    rank_points_overlay = ctx.rank_points_overlay
    failure = _stage_selected_entries(ctx)
    if failure is not None:
        return failure
    staged_wbc_session = None
    if decision.get("wbc_hub_verification") is not None:
        assert session is not None
        try:
            staged_wbc_session = hooks.replace(session)
            staged_wbc_session.stage_wbc_hub_race_entry(decision)
        except ValueError as exc:
            return {
                "performed": False,
                "reason": str(exc),
                "decision": decision,
                **safety_evidence,
            }
    if decision.get("gur_race_verification") is not None:
        assert session is not None
        try:
            session.stage_gur_race_entry(decision)
        except ValueError as exc:
            return {
                "performed": False,
                "reason": str(exc),
                "decision": decision,
                **safety_evidence,
            }
    if decision.get("larc_exchange_verification") is not None:
        staged_exchange = hooks.replace(session)
        if decision.get("consume_target_race_verification"):
            staged_exchange.consume_target_race_entry()
        try:
            staged_exchange.stage_larc_exchange_entry(decision)
        except ValueError as exc:
            return {"performed": False, "reason": str(exc), "decision": decision, **safety_evidence}
    tap = decision["tap"]
    if base_policy.count_reserved_only:
        staged = hooks.replace(session)
        try:
            if decision.get("target_race_verification") is not None:
                staged.stage_target_race_entry(decision)
            if decision.get("consume_target_race_verification"):
                staged.consume_target_race_entry()
            if transition_preflight is not None:
                transition_preflight({"action_id": tap["coordinate_name"],
                    "source_path": str(screenshot_path.resolve(strict=True)),
                    "source_sha256": packet.source_image_sha256, **safety_evidence})
        except (OSError, ValueError) as exc:
            return {"performed": False, "reason": f"count_race:preflight:{exc}", "decision": decision, **safety_evidence}
    strict_wbc_tap = bool(
        base_policy.wbc_only
        or decision.get("reason") in {"enter_race_from_wbc_hub", "confirm_wbc_hub_race"}
    )
    strict_final_list_tap = decision.get("reason") == "enter_grand_masters_final_from_list"
    strict_final_tap = bool(strict_final_list_tap or decision.get("scenario_final_verification")
                            or decision.get("consume_scenario_final_verification"))
    strict_compact_tap = (decision.get("evidence", {}).get("compact_brown_overlay_evidence") is not None
                          or rank_points_overlay.get("compact_award") is True)
    strict_reward_tap = decision.get("evidence", {}).get("larc_reward_footer") is not None
    strict_clock_tap = decision.get("reason") in {"retry_lost_race", "open_lost_race_retry", "cancel_clock_retry"}
    strict_local_tap = (strict_final_tap or strict_compact_tap or strict_clock_tap
                        or strict_reward_tap or observed_control is not None)
    strict_fan_shortfall_tap = (
        decision.get("consume_fan_goal_shortfall_selected_verification") is True
    )
    local_tap_prefix = ("clock_retry" if strict_clock_tap else "compact_result" if strict_compact_tap
                        else "race_reward" if strict_reward_tap else "observed_race_control"
                        if observed_control is not None else "scenario_final")
    try:
        tap_ok = adb.tap(tap["x"], tap["y"], scaled=bool(tap.get("scaled", False)))
    except Exception as exc:
        if (
            not strict_wbc_tap
            and not strict_local_tap
            and not strict_fan_shortfall_tap
            and not base_policy.count_reserved_only
        ):
            raise
        return {
            "performed": False, "reason": (f"{local_tap_prefix}_tap_outcome_unknown" if strict_local_tap else
                "fan_goal_shortfall_tap_outcome_unknown" if strict_fan_shortfall_tap else
                "count_race:tap_outcome_unknown" if base_policy.count_reserved_only else "wbc_tap_outcome_unknown"),
            "tap_outcome": "unknown", "error": f"{type(exc).__name__}: {exc}",
            "decision": decision, **safety_evidence,
        }
    if (
        strict_wbc_tap
        or strict_local_tap
        or strict_fan_shortfall_tap
        or base_policy.count_reserved_only
    ) and tap_ok is not True:
        outcome = "failed" if tap_ok is False else "unknown"
        return {
            "performed": False, "reason": (f"{local_tap_prefix}_tap_outcome_{outcome}" if strict_local_tap else
                f"fan_goal_shortfall_tap_outcome_{outcome}" if strict_fan_shortfall_tap else
                f"count_race:tap_outcome_{outcome}" if base_policy.count_reserved_only else f"wbc_tap_outcome_{outcome}"),
            "tap_outcome": outcome, "decision": decision, **safety_evidence,
        }
    if decision.get("larc_exchange_verification") is not None and tap_ok is not True:
        return {"performed": False, "reason": "larc_exchange_tap_outcome_unknown",
                "tap_outcome": "failed" if tap_ok is False else "unknown",
                "decision": decision, **safety_evidence}
    if decision.get('post_tap_confirmation')=='race_day_entry_race_list' and tap_ok is not True:
        outcome='failed' if tap_ok is False else 'unknown'
        return {'performed':False,'reason':'race_day_entry_tap_outcome_'+outcome,
            'tap_outcome':outcome,'input_may_have_occurred':outcome=='unknown',
            'decision':decision,**safety_evidence}
    if staged_wbc_session is not None:
        session.pending_wbc_hub_race = staged_wbc_session.pending_wbc_hub_race
    if strict_final_list_tap:
        session.pending_scenario_final_race = dict(decision["scenario_final_list_entry_verification"])
    back_receipt = finish_race_list_back(self, ctx, tap, tap_ok)
    if back_receipt is not None:
        return back_receipt
    apply_session_updates(ctx, tap)
    return confirm_tap(
        hooks, self, ctx, tap,
        strict_final_tap=strict_final_tap,
        require_tap_receipt=strict_wbc_tap or strict_local_tap or strict_fan_shortfall_tap,
    )


def _stage_selected_entries(ctx):
    session = ctx.session
    decision = ctx.decision
    safety_evidence = ctx.safety_evidence
    if (
        session is not None
        and session.fan_goal_shortfall_selected_verification() is not None
        and any(
            decision.get(key) is not None
            for key in (
                "target_race_verification",
                "locked_target_verification",
                "scenario_final_verification",
                "fan_goal_recommendation_verification",
                "wbc_hub_verification",
                "gur_race_verification",
            )
        )
    ):
        return {
            "performed": False,
            "reason": "ambiguous_race_verification",
            "decision": decision,
            **safety_evidence,
        }
    try:
        if decision.get("fan_goal_shortfall_selected_verification") is not None:
            assert session is not None
            session.stage_fan_goal_shortfall_selected_entry(decision)
        if decision.get("custom_scheduled_race_verification") is not None:
            assert session is not None
            session.stage_custom_scheduled_race_entry(decision)
        if decision.get("fan_goal_recommendation_verification") is not None:
            assert session is not None
            session.stage_fan_goal_recommendation_entry(decision)
    except ValueError as exc:
        return {"performed": False, "reason": str(exc), "decision": decision, **safety_evidence}
    return None
