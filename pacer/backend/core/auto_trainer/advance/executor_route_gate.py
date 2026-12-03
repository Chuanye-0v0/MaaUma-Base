"""Route transition scope, formal safety checks and expected-action evidence."""
from __future__ import annotations


def _check_route_transition(hooks, self, ctx, plan):
    mode = ctx.mode
    scenario = ctx.scenario
    transition_session = ctx.transition_session
    transition_resync = ctx.transition_resync
    loading_wait_resume_report = ctx.loading_wait_resume_report
    loading_wait_resume_report_sha256 = ctx.loading_wait_resume_report_sha256
    goal_completion = ctx.goal_completion
    loading_resume_candidate = None
    if loading_wait_resume_report is not None:
        try:
            loading_resume_candidate, plan.loading_contract_amendment = self._loading_wait_wisdom_resume(
                loading_wait_resume_report, loading_wait_resume_report_sha256, transition_session,
                plan.decision, plan.packet.source_image_sha256)
            plan.route_policy = hooks.SafeAdvanceRoutePolicy.resolve(
                current_state=loading_resume_candidate.current_state,
                expected_next_states=loading_resume_candidate.expected_next_states, bootstrap_state=None,
                last_action_id=loading_resume_candidate.last_action_id,
                action_source_sha256=loading_resume_candidate.action_source_sha256)
        except (OSError, ValueError, KeyError, TypeError, AttributeError) as exc:
            return {"performed": False, "reason": f"loading_wait_resume:{exc}",
                "decision": plan.decision, "frame_safety": plan.packet.to_dict()}
    plan.larc_read_only_wait = (scenario == "larc" and plan.decision.get("action") == "wait"
        and not any(plan.decision.get(key) for key in ("tap", "gesture", "keyevent"))
        and (not plan.packet.dangerous or hooks.verified_home_connecting_wait(plan.decision, plan.packet)))
    plan.larc_current_page_handoff = (scenario == "larc" and not plan.packet.dangerous
        and ((hooks.is_route_handoff(plan.decision) and plan.decision.get("reason") in {"ready_main_menu", "ready_training_menu",
            "race_day_main_menu", "event_choice", "skill_acquisition_handoff", "career_end_confirmation",
            "terminal_rating_verified"}) or (plan.decision.get("action") == "stop"
            and plan.decision.get("reason") == "ready_larc_ss_preview")))
    if plan.route_policy is not None:
        observed_state = hooks.observed_route_state(plan.decision)
        plan.global_route_interrupt = hooks.is_global_route_interrupt(plan.decision)
        plan.route_policy_evidence = {
            "allowed_observed_states": list(plan.route_policy.allowed_observed_states),
            "source": plan.route_policy.source,
            "observed_state": observed_state,
            "source_image_sha256": plan.packet.source_image_sha256,
            "pending_action_id": plan.route_policy.pending_action_id,
            "action_source_sha256": plan.route_policy.action_source_sha256,
        }
        if not (
            plan.route_policy.allows_observed_state(observed_state)
            or plan.global_route_interrupt
            or plan.larc_read_only_wait or plan.larc_current_page_handoff
        ):
            return {
                "performed": False,
                "reason": "route_state_out_of_scope",
                "decision": plan.decision,
                "frame_safety": plan.packet.to_dict(),
                "route_policy": plan.route_policy_evidence,
            }
        if (
            plan.decision.get("action") in {"tap", "wait"}
            and not plan.global_route_interrupt
            and not plan.larc_read_only_wait
            and not hooks.action_allowed_from_state(observed_state, plan.decision)
        ):
            return {
                "performed": False,
                "reason": "route_action_out_of_scope",
                "decision": plan.decision,
                "frame_safety": plan.packet.to_dict(),
                "route_policy": plan.route_policy_evidence,
            }
    if transition_session is not None:
        plan.record_global_transition = (
            plan.global_route_interrupt
            and plan.decision.get("action") in {"tap", "wait"}
            and (
                plan.decision.get("action") == "tap"
                or transition_session.status == hooks.RouteTransitionStatus.BOOTSTRAP
            )
        )
        plan.staged_live_tap = (
            mode == "live"
            and plan.decision.get("action") == "tap"
            and (not plan.global_route_interrupt or plan.record_global_transition)
        )
        plan.transition_view = (
            hooks.copy.deepcopy(plan.capture_resume_candidate or loading_resume_candidate or transition_session)
            if mode == "dry-run" or plan.staged_live_tap or (goal_completion is not None and goal_completion["status"] == "preview")
            else transition_session
        )
        if (not plan.global_route_interrupt or plan.record_global_transition) and not plan.larc_read_only_wait:
            try:
                keep_ss_event_owner = (not transition_resync and plan.larc_current_page_handoff
                    and observed_state == "training_menu"
                    and plan.transition_view.last_action_id == "safe_advance.larc_ss_confirm"
                    and "event_choice" in plan.transition_view.expected_next_states)
                # The SS preview can linger after its confirmed input.
                # This read-only handoff is not completion of its delayed
                # event transition and cannot authorize another SS input.
                if not keep_ss_event_owner:
                    optional_skip_observation=(plan.transition_view.last_action_id=='safe_advance.bottom_skip_toggle'
                        and observed_state in plan.transition_view.expected_next_states)
                    plan.transition_view.observe(
                        observed_state,
                        source_sha256=plan.packet.source_image_sha256,
                        resync=bool(transition_resync or plan.record_global_transition or plan.larc_current_page_handoff
                            or optional_skip_observation),
                    )
            except hooks.RouteTransitionError as exc:
                return {
                    "performed": False,
                    "reason": str(exc),
                    "decision": plan.decision,
                    "frame_safety": plan.packet.to_dict(),
                    "route_transition": plan.transition_view.to_dict(),
                }
            plan.transition_expected_states = hooks.expected_next_states_for_decision(plan.decision)
            if plan.decision.get("action") in {"tap", "wait"} and not plan.transition_expected_states:
                return {
                    "performed": False,
                    "reason": "transition_contract_missing",
                    "decision": plan.decision,
                    "frame_safety": plan.packet.to_dict(),
                    "route_transition": plan.transition_view.to_dict(),
                }


def _evaluate_safety_gate(self, ctx, plan):
    transition_session = ctx.transition_session
    reader_timings = ctx.reader_timings
    raw_packet = ctx.raw_packet
    career_start_destination = ctx.career_start_destination
    goal_completion = ctx.goal_completion
    goal_animation_pending = ctx.goal_animation_pending
    all_goals_confirmation = ctx.all_goals_confirmation
    goal_summary_exception = ctx.goal_summary_exception
    plan.safety_verdict = self.safety_gate.evaluate(plan.packet, plan.decision)
    plan.safety_evidence = {
        "frame_safety": plan.packet.to_dict(),
        "safety_verdict": plan.safety_verdict.to_dict(),
        "reader_timing":reader_timings,
    }
    if all_goals_confirmation is not None:
        plan.safety_evidence["career_all_goals_confirmation"] = all_goals_confirmation
    if goal_animation_pending is not None:
        plan.safety_evidence["career_goal_animation_pending"] = goal_animation_pending
    if goal_completion is not None:
        plan.safety_evidence["career_goal_completion"] = goal_completion
        if goal_completion["status"] == "preview":
            return {"performed": False,
                    "reason": "career_goal_completion_preview" if plan.safety_verdict.allowed else "action_safety_gate",
                    "decision": plan.decision, **plan.safety_evidence}
    if goal_summary_exception is not None:
        plan.safety_evidence["goal_summary_exception"] = goal_summary_exception
    if plan.special_page_wait is not None:
        plan.safety_evidence["special_page_wait"] = plan.special_page_wait
    if plan.route_policy_evidence is not None:
        plan.safety_evidence["route_policy"] = plan.route_policy_evidence
        if plan.larc_read_only_wait:
            plan.safety_evidence["route_policy"]["read_only_wait_keeps_previous_owner"] = True
        if plan.larc_current_page_handoff:
            plan.safety_evidence["route_policy"]["current_page_handoff_not_history_gate"] = True
    if plan.transition_view is not None:
        transition_evidence = (
            transition_session
            if plan.staged_live_tap and transition_session is not None
            else plan.transition_view
        )
        plan.safety_evidence["route_transition"] = transition_evidence.to_dict()
    if career_start_destination is not None:
        plan.safety_evidence["raw_frame_safety"] = raw_packet.to_dict()
        plan.safety_evidence["career_start_destination"] = (
            career_start_destination.to_dict()
        )
    if plan.home_training_navigation_scoped:
        plan.safety_evidence["raw_frame_safety"] = raw_packet.to_dict()
        plan.safety_evidence["home_training_navigation_scope"] = {
            "action_id": "safe_advance.home_training",
            "ignored_fixed_navigation_terms": sorted(
                set(raw_packet.resource_terms)
            ),
            "same_frame_sha256": plan.packet.source_image_sha256,
            "global_home_geometry_verified": True,
            "training_button_geometry_verified": True,
        }
    if not plan.safety_verdict.allowed:
        return {
            "performed": False,
            "reason": "action_safety_gate",
            "decision": plan.decision,
            **plan.safety_evidence,
        }


def _verify_expected_action(hooks, ctx, plan):
    mode = ctx.mode
    execute = ctx.execute
    confirm_token = ctx.confirm_token
    screenshot_path = ctx.screenshot_path
    larc_member_roster = ctx.larc_member_roster
    larc_member_roster_path = ctx.larc_member_roster_path
    larc_observed_turn = ctx.larc_observed_turn
    expected_career_end_skill_points = ctx.expected_career_end_skill_points
    expected_unused_skill_points = ctx.expected_unused_skill_points
    allow_startup_promo_skip = ctx.allow_startup_promo_skip
    expected_action_id = ctx.expected_action_id
    goal_summary_exception = ctx.goal_summary_exception
    ss_evidence = plan.decision.get("evidence", {}).get("larc_ss", {})
    if larc_member_roster is not None and "participants_observation" in ss_evidence:
        try:
            source = {
                "run_session_id": larc_member_roster.run_session_id,
                "turn_index": larc_observed_turn,
                "absolute_path": str(screenshot_path.resolve()),
                "source_sha256": plan.packet.source_image_sha256,
            }
            persist = mode == "live" and execute and confirm_token == hooks.ADVANCE_CONFIRM_TOKEN
            roster_view = larc_member_roster if persist else hooks.copy.deepcopy(larc_member_roster)
            ss_evidence["participants_observation"] = roster_view.observe_ss_preview(
                hooks.read_image_compat(screenshot_path), ss_evidence["participants_observation"], source=source,
            )
            if persist:
                roster_view.save(larc_member_roster_path)
        except (ValueError, OSError) as exc:
            return {"performed": False, "reason": f"larc_ss_observation:{exc}",
                    "decision": plan.decision, **plan.safety_evidence}
    if (
        mode == "live"
        and plan.decision.get("reason") == "skip_startup_promo"
        and not allow_startup_promo_skip
    ):
        return {
            "performed": False,
            "reason": "startup_promo_skip_requires_handoff",
            "decision": plan.decision,
            **plan.safety_evidence,
        }
    if goal_summary_exception is not None and (
        plan.decision.get("action") != "tap"
        or (
            plan.decision_action_id,
            goal_summary_exception["actual_reason"],
        )
        not in hooks._UNBOUND_GOAL_SUMMARY_ACTION_PAIRS
        or (
            plan.decision_action_id,
            goal_summary_exception["actual_reason"],
        )
        != (
            expected_action_id,
            goal_summary_exception["expected_reason"],
        )
    ):
        return {
            "performed": False,
            "reason": "unbound_goal_summary_action_pair_mismatch",
            "expected_action_id": expected_action_id,
            "actual_action_id": plan.decision_action_id,
            "decision": plan.decision,
            **plan.safety_evidence,
        }
    if expected_action_id is not None:
        tap = plan.decision.get("tap")
        actual_action_id = (
            tap.get("coordinate_name") if isinstance(tap, dict) else None
        )
        if plan.decision.get("action") != "tap" or actual_action_id != expected_action_id:
            return {
                "performed": False,
                "reason": "expected_action_mismatch",
                "expected_action_id": expected_action_id,
                "actual_action_id": actual_action_id,
                "decision": plan.decision,
                **plan.safety_evidence,
            }
    if expected_career_end_skill_points is not None:
        actual_skill_points = hooks._career_end_skill_points_from_visible_text(
            plan.packet.visible_text
        )
        if actual_skill_points is None:
            return {
                "performed": False,
                "reason": "career_end_skill_points_unverified",
                "decision": plan.decision,
                **plan.safety_evidence,
            }
        plan.safety_evidence["external_terminal_skill_points"] = {
            "expected": expected_career_end_skill_points,
            "actual": actual_skill_points,
            "source_frame_sha256": plan.packet.source_image_sha256,
        }
        if actual_skill_points != expected_career_end_skill_points:
            return {
                "performed": False,
                "reason": "career_end_skill_points_mismatch",
                "decision": plan.decision,
                **plan.safety_evidence,
            }
    if expected_unused_skill_points is not None:
        actual_unused_points = hooks._unused_skill_points_from_visible_text(
            plan.packet.visible_text
        )
        if actual_unused_points is None:
            return {
                "performed": False,
                "reason": "finish_training_unused_points_unverified",
                "decision": plan.decision,
                **plan.safety_evidence,
            }
        plan.safety_evidence["finish_training_unused_skill_points"] = {
            "expected": expected_unused_skill_points,
            "actual": actual_unused_points,
            "source_frame_sha256": plan.packet.source_image_sha256,
        }
        if actual_unused_points != expected_unused_skill_points:
            return {
                "performed": False,
                "reason": "finish_training_unused_points_mismatch",
                "decision": plan.decision,
                **plan.safety_evidence,
            }
