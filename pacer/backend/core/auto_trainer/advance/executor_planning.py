"""Planning with route, resume and goal constraints."""
from __future__ import annotations

from dataclasses import dataclass
from types import SimpleNamespace
from typing import Any

from core.auto_trainer.frame_safety import ActionSafetyVerdict, FrameSafetyPacket
from core.auto_trainer.route_transition_session import RouteTransitionSession
from core.auto_trainer.safe_advance_transition import SafeAdvanceRoutePolicy

from .executor_route_gate import _check_route_transition, _evaluate_safety_gate, _verify_expected_action


@dataclass
class _AdvancePlan:
    """Stage-local evidence published to the execution context after the gate passes."""

    packet: FrameSafetyPacket
    route_policy: SafeAdvanceRoutePolicy | None = None
    capture_resume_candidate: RouteTransitionSession | None = None
    capture_handoff: dict | None = None
    decision: dict | None = None
    special_page_wait: dict | None = None
    decision_action_id: str | None = None
    home_training_navigation_scoped: bool = False
    loading_contract_amendment: dict | None = None
    global_route_interrupt: bool = False
    larc_read_only_wait: bool = False
    larc_current_page_handoff: bool = False
    route_policy_evidence: dict | None = None
    transition_view: RouteTransitionSession | None = None
    transition_expected_states: tuple[str, ...] = ()
    record_global_transition: bool = False
    staged_live_tap: bool = False
    safety_verdict: ActionSafetyVerdict | None = None
    safety_evidence: dict | None = None


def _run_stage_plan_and_safety_gate(hooks, self, ctx: SimpleNamespace) -> dict[str, Any] | None:
    plan = _AdvancePlan(packet=ctx.packet)
    result = _resolve_route_policy(hooks, ctx, plan)
    if result is not None:
        return result
    result = _plan_scoped_decision(hooks, self, ctx, plan)
    if result is not None:
        return result
    result = _check_route_transition(hooks, self, ctx, plan)
    if result is not None:
        return result
    result = _evaluate_safety_gate(self, ctx, plan)
    if result is not None:
        return result
    result = _verify_expected_action(hooks, ctx, plan)
    if result is not None:
        return result
    ctx.packet = plan.packet
    ctx.decision = plan.decision
    ctx.capture_handoff = plan.capture_handoff
    ctx.loading_contract_amendment = plan.loading_contract_amendment
    ctx.global_route_interrupt = plan.global_route_interrupt
    ctx.larc_read_only_wait = plan.larc_read_only_wait
    ctx.transition_view = plan.transition_view
    ctx.transition_expected_states = plan.transition_expected_states
    ctx.record_global_transition = plan.record_global_transition
    ctx.staged_live_tap = plan.staged_live_tap
    ctx.safety_verdict = plan.safety_verdict
    ctx.safety_evidence = plan.safety_evidence
    return None


def _resolve_route_policy(hooks, ctx, plan):
    mode = ctx.mode
    execute = ctx.execute
    screenshot_path = ctx.screenshot_path
    allow_return_main_menu_from_training = ctx.allow_return_main_menu_from_training
    expected_action_id = ctx.expected_action_id
    transition_session = ctx.transition_session
    route_bootstrap_state = ctx.route_bootstrap_state
    transition_resync = ctx.transition_resync
    loading_wait_resume_report = ctx.loading_wait_resume_report
    capture_observation_report = ctx.capture_observation_report
    capture_observation_report_sha256 = ctx.capture_observation_report_sha256
    capture_observation_invocation = ctx.capture_observation_invocation
    capture_observation_invocation_sha256 = ctx.capture_observation_invocation_sha256
    capture_observation_session_path = ctx.capture_observation_session_path
    planner_kwargs = ctx.planner_kwargs
    if capture_observation_report is not None:
        try:
            if (mode != "live" or execute is not True or transition_session is None
                or capture_observation_session_path is None or transition_resync or route_bootstrap_state
                or loading_wait_resume_report or not allow_return_main_menu_from_training
                or expected_action_id != "safe_advance.training_menu_back"):
                raise hooks.RouteTransitionError("capture_handoff_context_invalid")
            from core.auto_trainer.capture_observation_handoff import prepare_capture_observation_handoff
            plan.capture_resume_candidate, plan.capture_handoff = prepare_capture_observation_handoff(
                report_path=capture_observation_report, report_sha256=capture_observation_report_sha256,
                invocation_path=capture_observation_invocation, invocation_sha256=capture_observation_invocation_sha256,
                session=transition_session, image_path=screenshot_path, packet=plan.packet)
        except (OSError, ValueError, KeyError, TypeError, AttributeError, IndexError) as exc:
            return {"performed": False, "reason": f"capture_observation_handoff:{exc}",
                    "decision": {}, "frame_safety": plan.packet.to_dict()}
    state_constrained = (
        transition_session is not None or route_bootstrap_state is not None
    )
    if state_constrained:
        bootstrap_resync = bool(
            transition_resync and route_bootstrap_state is not None
        )
        plan.route_policy = hooks.SafeAdvanceRoutePolicy.resolve(
            current_state=(
                (plan.capture_resume_candidate or transition_session).current_state
                if transition_session is not None and not bootstrap_resync
                else None
            ),
            expected_next_states=(
                transition_session.expected_next_states
                if transition_session is not None and not bootstrap_resync
                else ()
            ),
            bootstrap_state=(route_bootstrap_state or None),
            last_action_id=(
                transition_session.last_action_id
                if transition_session is not None and not bootstrap_resync
                else None
            ),
            action_source_sha256=(
                transition_session.action_source_sha256
                if transition_session is not None and not bootstrap_resync
                else None
            ),
        )
        if not plan.route_policy.allowed_observed_states:
            return {
                "performed": False,
                "reason": "route_context_missing",
                "decision": {},
                "frame_safety": plan.packet.to_dict(),
                "route_policy": {
                    "allowed_observed_states": [],
                    "source": plan.route_policy.source,
                },
            }
        planner_kwargs["route_policy"] = plan.route_policy


def _plan_scoped_decision(hooks, self, ctx, plan):
    mode = ctx.mode
    execute = ctx.execute
    scenario = ctx.scenario
    screenshot_path = ctx.screenshot_path
    allow_team_formation_confirm = ctx.allow_team_formation_confirm
    expected_action_id = ctx.expected_action_id
    skip_session = ctx.skip_session
    special_page_wait_budget = ctx.special_page_wait_budget
    control_driver = ctx.control_driver
    reader_timings = ctx.reader_timings
    skip_level = ctx.skip_level
    career_start_destination = ctx.career_start_destination
    planner_kwargs = ctx.planner_kwargs
    goal_completion = ctx.goal_completion
    all_goals_confirmation = ctx.all_goals_confirmation
    optional_goal_tracking = ctx.optional_goal_tracking
    goal_summary_exception = ctx.goal_summary_exception
    resume_requested = ctx.resume_requested
    if control_driver is not None:
        control_driver.reach("before_decision")
    reader_started=hooks.time.monotonic()
    if not plan.packet.dangerous and not plan.packet.resource_terms and (ctx.allow_gentle_transition_wait or ctx.gentle_transition_budget is not None):
        planner_kwargs['allow_gentle_transition_wait'] = True
        planner_kwargs['gentle_transition_budget'] = (
            ctx.gentle_transition_budget
            if ctx.gentle_transition_budget is not None
            else self._default_gentle_budget
        )
    plan.decision = self.planner.plan(screenshot_path, **planner_kwargs)
    if (
        ctx.gentle_transition_budget is None
        and (
            plan.decision.get("action") in {"tap", "swipe", "handoff"}
            or plan.decision.get("handoff") is True
            or (
                plan.decision.get("action") == "stop"
                and plan.decision.get("reason")
                in {
                    "ready_main_menu",
                    "ready_training_menu",
                    "ready_larc_ss_preview",
                    "race_day_main_menu",
                    "global_home",
                    "race_inspection_complete",
                }
            )
        )
    ):
        self._default_gentle_budget.reset()
    if (mode == 'live' and scenario == 'larc' and plan.decision.get('action') == 'stop'
            and plan.decision.get('reason') == 'resource_prompt_unreadable'
            and not plan.packet.dangerous and not plan.packet.resource_terms):
        plan.decision, plan.packet = self._reread_unreadable_resource_prompt(
            screenshot_path, plan.packet, plan.decision, planner_kwargs)
    reader_timings['planning_seconds']=round(hooks.time.monotonic()-reader_started,4)
    if (skip_session is not None and (
            (plan.decision.get('tap') or {}).get('coordinate_name')=='safe_advance.bottom_skip_toggle'
            and not skip_session.may_toggle(str(skip_level or 'absent'))
            or plan.decision.get('reason')=='shorten_settings_skip_loading')):
        skip_session.defer(skip_session.deferred_reason or 'optional_control_unconfirmed')
        frame=hooks.read_image_compat(screenshot_path);evidence=plan.decision.get('evidence') or {}
        normal_settings=(self.planner._common_shorten_settings_decision(frame,evidence)
            if plan.decision.get('reason') in {'enable_shorten_settings_skip_toggle','shorten_settings_skip_loading'} else None)
        plan.decision=normal_settings or hooks.SafeAdvancePlanner._ordinary_skip_fallback(evidence,frame)
    clinic_cancel = self._expected_clinic_cancel_decision(
        screenshot_path,
        expected_action_id=expected_action_id,
    )
    if clinic_cancel is not None:
        plan.decision = clinic_cancel
    if plan.decision.get("action") == "tap" and plan.decision.get("reason") == "continue_goal_achievement_result":
        allowed_completion_statuses = (
            {"persisted", "already_persisted", "builtin_verified"}
            if mode == "live" and execute is True else {"preview"}
        )
        all_goals_allowed = (
            all_goals_confirmation is not None
            and plan.decision.get("tap", {}).get("coordinate_name") == "safe_advance.goal_achievement_continue"
        )
        if not optional_goal_tracking and not all_goals_allowed and (goal_completion is None or goal_completion.get("status") not in allowed_completion_statuses):
            return {
                "performed": False, "reason": "career_goal_completion_required",
                "decision": plan.decision, "frame_safety": plan.packet.to_dict(),
            }
    plan.special_page_wait = (
        special_page_wait_budget.observe(
            plan.decision,
            source_image_sha256=plan.packet.source_image_sha256,
        )
        if special_page_wait_budget is not None
        else None
    )
    if plan.special_page_wait is not None and special_page_wait_budget.exhausted:
        return {
            "performed": False,
            "reason": "special_page_recovery_exhausted",
            "decision": {
                "action": "stop",
                "reason": "special_page_recovery_exhausted",
                "route_state": "fail_closed",
            },
            "special_page_wait": plan.special_page_wait,
            "frame_safety": plan.packet.to_dict(),
        }
    decision_tap = plan.decision.get("tap")
    plan.decision_action_id = (
        decision_tap.get("coordinate_name")
        if isinstance(decision_tap, dict)
        else None
    )
    if goal_summary_exception is not None:
        goal_summary_exception["actual_action_id"] = plan.decision_action_id
        decision_reason = plan.decision.get("reason")
        goal_summary_exception["actual_reason"] = (
            decision_reason if isinstance(decision_reason, str) else None
        )
    scoped_home_training_packet = (
        self._scope_global_home_training_navigation_packet(
            plan.packet,
            plan.decision,
            screenshot_path,
            expected_action_id=expected_action_id,
        )
    )
    if scoped_home_training_packet is not plan.packet:
        plan.packet = scoped_home_training_packet
        plan.home_training_navigation_scoped = True
    if (
        plan.decision_action_id == "safe_advance.scenario_continue"
        and career_start_destination is None
    ):
        return {
            "performed": False,
            "reason": "scenario_scope_required",
            "decision": {
                "action": "stop",
                "reason": "scenario_scope_required",
            },
            "frame_safety": plan.packet.to_dict(),
        }
    if resume_requested and plan.decision.get("reason") != "resume_after_skill_acquisition_handoff":
        return {
            "performed": False,
            "reason": "skill_handoff_resume_page_mismatch",
            "decision": plan.decision,
            "frame_safety": plan.packet.to_dict(),
        }
    if allow_team_formation_confirm:
        plan.decision = self._team_formation_confirm_decision(plan.decision, screenshot_path)
