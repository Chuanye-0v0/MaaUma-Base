"""Apply confirmed race transitions, observe the successor and build the receipt."""
from __future__ import annotations


def finish_race_list_back(self, ctx, tap, tap_ok):
    decision = ctx.decision
    if not (
        decision.get("action") == "tap"
        and decision.get("reason") in {
            "leave_selected_non_g1_race_list",
            "leave_unverified_g1_race_list",
            "leave_fan_goal_shortfall_race_list",
            "leave_unavailable_custom_scheduled_race_list",
        }
        and decision.get("route_state") == "race_list"
        and tap.get("coordinate_name") == "race_list.back"
    ):
        return None
    session = ctx.session
    settle_seconds = ctx.settle_seconds
    screenshot_path = ctx.screenshot_path
    packet = ctx.packet
    safety_evidence = ctx.safety_evidence
    if tap_ok is not True:
        return {
            "performed": False, "reason": "race_list_back_tap_outcome_unknown",
            "decision": decision, **safety_evidence,
        }
    if session is not None:
        # Opening a fixed-race list only stages its target; a confirmed
        # Back cancels that unsubmitted intent, never a race receipt.
        session.pending_locked_target_race = None
        session.pending_custom_scheduled_race = None
    if settle_seconds > 0:
        self.sleep_fn(max(0.0, float(settle_seconds)))
    return {
        "performed": True, "tap_performed": True,
        "reason": str(decision["reason"]), "decision": decision,
        "route_action_receipt_source": {
            "action_id": "race_list.back", "action_state": "race_list",
            "coordinate_name": "race_list.back",
            "source_path": str(screenshot_path.resolve(strict=True)),
            "source_sha256": packet.source_image_sha256,
        },
        **safety_evidence,
    }


def apply_session_updates(ctx, tap):
    session = ctx.session
    base_policy = ctx.base_policy
    decision = ctx.decision
    if decision.get("target_race_verification") is not None:
        assert session is not None
        session.stage_target_race_entry(decision)
    if decision.get("locked_target_verification") is not None:
        assert session is not None
        session.stage_locked_target_race_entry(decision)
    if decision.get("scenario_final_verification") is not None:
        assert session is not None
        session.stage_scenario_final_race_entry(decision)
    if decision.get("consume_target_race_verification"):
        assert session is not None
        session.consume_target_race_entry()
    if decision.get("larc_exchange_verification") is not None:
        assert session is not None
        session.stage_larc_exchange_entry(decision)
    if session is not None and decision.get("reason") in {
        "view_race_result", "go_to_race_from_detail", "race_scene_start_or_continue",
        "skip_or_advance_race_scene", "confirm_race_playback", "race_result_continue",
        "cancel_unverified_race_confirm", "leave_race_detail",
    }:
        session.pending_larc_exchange = None
    if decision.get("consume_scenario_final_verification"):
        assert session is not None
        session.consume_scenario_final_race_entry()
    if decision.get("consume_fan_goal_recommendation_verification"):
        assert session is not None
        session.consume_fan_goal_recommendation_entry()
    if decision.get("consume_fan_goal_shortfall_selected_verification"):
        assert session is not None
        session.consume_fan_goal_shortfall_selected_entry()
    if decision.get("consume_custom_scheduled_race_verification"):
        assert session is not None
        session.consume_custom_scheduled_race_entry()
    if decision.get("consume_wbc_hub_verification"):
        assert session is not None
        session.consume_wbc_hub_race_entry()
        session.wbc_entry_confirmed = True
    if decision.get("consume_gur_race_verification"):
        assert session is not None
        session.consume_gur_race_entry()
    if session is not None and decision.get("reason") == "view_race_result":
        session.result_transition_pending = True
    elif session is not None and decision.get("reason") == "race_result_continue":
        session.result_transition_pending = False
    elif session is not None and decision.get("reason") == "retry_lost_race":
        session.clock_retries_used += 1
        session.last_clock_retry_remaining = decision["evidence"]["clock_retry"]["remaining"]
        session.clock_retry_entry_pending = False
        session.clock_retry_declined = False
        session.result_transition_pending = False
    elif session is not None and decision.get('reason') == 'cancel_clock_retry':
        session.clock_retry_entry_pending = False
        session.clock_retry_declined = True
        session.result_transition_pending = True
    elif session is not None and decision.get('reason')=='open_lost_race_retry':
        session.clock_retry_entry_pending = True
    elif session is not None and decision.get("reason") in {"race_tactic_open", "race_tactic_confirm", "race_tactic_cancel"}:
        tactic_ev = (decision.get("evidence") or {}).get("race_tactic") if isinstance(decision.get("evidence"), dict) else None
        if decision.get("reason") == "race_tactic_open" and isinstance(tactic_ev, dict):
            session.pending_tactic_target = tactic_ev.get("target_style")
            session.pending_tactic_solo_fallback = bool(tactic_ev.get("solo_leader_fallback"))
            session.tactic_modal_closing = False
        elif decision.get("reason") == "race_tactic_confirm":
            session.pending_tactic_target = None
            session.pending_tactic_solo_fallback = False
            session.tactic_modal_closing = True
        elif decision.get("reason") == "race_tactic_cancel":
            session.pending_tactic_target = None
            session.pending_tactic_solo_fallback = False
            session.tactic_modal_closing = True
            if isinstance(tactic_ev, dict) and tactic_ev.get("reason") == "solo_leader_front_aptitude_blocked":
                session.solo_leader_front_aptitude_rejected = True
    elif session is not None and session.tactic_modal_closing and decision.get("reason") != "race_tactic_select":
        session.tactic_modal_closing = False
    if base_policy.count_reserved_only:
        session.count_phase = {"main_menu.race": "opened", "race_list.primary_entry": "entered",
                               "race_confirm.primary": "confirmed"}.get(tap["coordinate_name"], session.count_phase)
        session.count_resume_preview_title = None


def confirm_tap(hooks, self, ctx, tap, *, strict_final_tap, require_tap_receipt):
    session = ctx.session
    screenshot_path = ctx.screenshot_path
    settle_seconds = ctx.settle_seconds
    adb = ctx.adb
    base_policy = ctx.base_policy
    packet = ctx.packet
    decision = ctx.decision
    safety_evidence = ctx.safety_evidence
    if settle_seconds > 0:
        self.sleep_fn(max(0.0, float(settle_seconds)))
    if decision.get("post_tap_confirmation") == "race_day_entry_race_list":
        post_frame,post_reads=self._observe_race_day_entry(adb,screenshot_path,
            pre_sha256=packet.source_image_sha256,decision=decision,policy=base_policy,session=session)
        if post_frame['screen'] == "unknown":
            return {
                "performed": False,
                "tap_performed": True,
                "reason": "race_day_entry_postcondition_failed",
                "decision": decision,
                "post_tap_frame": post_frame,
                "postcondition_observations": post_reads,
                **safety_evidence,
            }
        return {
            "performed": True,
            "reason": str(decision["reason"]),
            "decision": decision,
            "post_tap_frame": post_frame,
            "postcondition_observations": post_reads,
            **({"tap_performed": True} if strict_final_tap else {}),
            **safety_evidence,
        }
    post_tap_confirmation = decision.get("post_tap_confirmation")
    if post_tap_confirmation == "career_complete_global_home":
        adb.screenshot(str(screenshot_path))
        post_tap_image = hooks.cv2.imread(str(screenshot_path))
        reason = (
            "career_complete"
            if hooks.SafeAdvancePlanner.is_post_career_global_home(post_tap_image)
            else "terminal_confirmation_unknown"
        )
    else:
        reason = str(decision["reason"])
    return {
        "performed": True,
        "reason": reason,
        "decision": decision,
        **(
            {"tap_performed": True}
            if require_tap_receipt
            or base_policy.count_reserved_only
            or decision.get("larc_exchange_verification") is not None
            else {}
        ),
        **({"route_action_receipt_source": {"action_id": tap["coordinate_name"],
            "coordinate_name": tap["coordinate_name"], "action_state": decision.get("route_state"),
            "source_path": str(screenshot_path.resolve(strict=True)), "source_sha256": packet.source_image_sha256}}
           if base_policy.count_reserved_only else {}),
        **safety_evidence,
    }
