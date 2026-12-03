"""Skill-handoff authorization and optional planner inputs."""
from __future__ import annotations


def _configure_skill_handoff(hooks, ctx, review):
    skill_handoff_authorization = ctx.skill_handoff_authorization
    skill_handoff_session = ctx.skill_handoff_session
    packet = ctx.packet
    planner_kwargs = ctx.planner_kwargs
    review.resume_requested = (
        skill_handoff_authorization is not None or skill_handoff_session is not None
    )
    if review.resume_requested:
        if (
            skill_handoff_authorization is None
            or skill_handoff_session is None
        ):
            return {
                "performed": False,
                "reason": "skill_handoff_resume_authorization:incomplete",
                "decision": {},
                "frame_safety": packet.to_dict(),
            }
        try:
            resume_report = hooks.validate_resume_authorization(
                skill_handoff_authorization
            )
        except hooks.SkillAcquisitionHandoffSafetyError as exc:
            return {
                "performed": False,
                "reason": f"skill_handoff_resume_authorization:{exc}",
                "decision": {},
                "frame_safety": packet.to_dict(),
            }
        try:
            hooks.validate_resume_session(
                skill_handoff_session,
                skill_handoff_authorization,
                resume_report,
            )
        except hooks.SkillAcquisitionHandoffSafetyError as exc:
            reason = str(exc)
            return {
                "performed": False,
                "reason": (
                    "skill_handoff_resume_already_consumed"
                    if reason == "already_consumed"
                    else f"skill_handoff_resume_session:{reason}"
                ),
                "decision": {},
                "frame_safety": packet.to_dict(),
            }
        planner_kwargs["allow_resume_after_skill_handoff"] = True


def _configure_planner_options(hooks, ctx):
    mode = ctx.mode
    screenshot_path = ctx.screenshot_path
    allow_return_main_menu_from_training = ctx.allow_return_main_menu_from_training
    allow_larc_ss = ctx.allow_larc_ss
    allow_larc_first_arc_skill_inspection = ctx.allow_larc_first_arc_skill_inspection
    allow_larc_final_arc_skill_inspection = ctx.allow_larc_final_arc_skill_inspection
    larc_ss_preview_only = ctx.larc_ss_preview_only
    larc_ss_preview_decider = ctx.larc_ss_preview_decider
    larc_supporter_goal = ctx.larc_supporter_goal
    larc_adaptation_session = ctx.larc_adaptation_session
    larc_member_roster = ctx.larc_member_roster
    larc_observed_turn = ctx.larc_observed_turn
    allow_enter_training_from_global_home = ctx.allow_enter_training_from_global_home
    allow_career_end_finish_after_skill_handoff = ctx.allow_career_end_finish_after_skill_handoff
    expected_unused_skill_points = ctx.expected_unused_skill_points
    allow_finish_training_with_unused_skill_points = ctx.allow_finish_training_with_unused_skill_points
    expected_action_id = ctx.expected_action_id
    transition_session = ctx.transition_session
    packet = ctx.packet
    planner_kwargs = ctx.planner_kwargs
    if allow_return_main_menu_from_training:
        planner_kwargs["allow_return_main_menu_from_training"] = True
    if allow_larc_ss:
        planner_kwargs["allow_larc_ss"] = True
    if allow_larc_first_arc_skill_inspection:
        planner_kwargs["allow_larc_first_arc_skill_inspection"] = True
    if allow_larc_final_arc_skill_inspection:
        planner_kwargs["allow_larc_final_arc_skill_inspection"] = True
    if larc_ss_preview_only:
        planner_kwargs["larc_ss_preview_only"] = True
    if larc_ss_preview_decider is not None:
        def decide_bound_ss_preview(preview):
            if larc_member_roster is None:
                return larc_ss_preview_decider(preview)
            try:
                # The packet already carries run-local member bindings.
                # Compare the same representation, without mutating the
                # live roster before the original safety/save boundary.
                roster_view = hooks.copy.deepcopy(larc_member_roster)
                bound = dict(preview, participants_observation=roster_view.observe_ss_preview(
                    hooks.read_image_compat(screenshot_path), preview["participants_observation"],
                    source={"run_session_id": roster_view.run_session_id,
                            "turn_index": larc_observed_turn,
                            "absolute_path": str(screenshot_path.resolve()),
                            "source_sha256": packet.source_image_sha256},
                ))
            except (ValueError, OSError, KeyError) as exc:
                return {"selected": False, "reason": f"larc_ss_observation:{exc}"}
            return larc_ss_preview_decider(bound)

        planner_kwargs["larc_ss_preview_decider"] = decide_bound_ss_preview
    if larc_supporter_goal is not None:
        planner_kwargs["larc_supporter_goal"] = larc_supporter_goal
    if larc_adaptation_session is not None:
        planner_kwargs["larc_adaptation_session"] = (
            hooks.copy.deepcopy(larc_adaptation_session) if mode == "dry-run" else larc_adaptation_session
        )
        adaptation_view = planner_kwargs["larc_adaptation_session"]
        if (adaptation_view.stage == "selecting" and adaptation_view.plan
                and transition_session is not None
                and transition_session.run_session_id == adaptation_view.run_session_id
                and transition_session.current_state in {"modal", "loading"}
                and transition_session.last_action_id == "safe_advance.larc_adaptation_review"):
            # Older sessions lack selection_ready. Their recorded review
            # already followed this plan's fixed-slot/selected-cost check.
            adaptation_view.selection_ready = True
    if allow_enter_training_from_global_home:
        planner_kwargs["allow_enter_training_from_global_home"] = True
    if allow_career_end_finish_after_skill_handoff:
        planner_kwargs["allow_career_end_finish_after_skill_handoff"] = True
    if expected_unused_skill_points is not None or allow_finish_training_with_unused_skill_points:
        planner_kwargs["allow_finish_training_with_unused_skill_points"] = True
    if expected_action_id == "safe_advance.recruit_return_home":
        planner_kwargs["allow_recruit_return_home"] = True
    if expected_action_id == "safe_advance.knowledge_hold_close":
        planner_kwargs["prefer_scenario_hold"] = True
