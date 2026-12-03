"""Submit one step and persist the observed route and skip sessions."""

def execute_step(hooks, args, step, executor, screenshot_dir, initial_frame, *, training,
                 skip_session, transition_session, transition_session_path,
                 loading_resume, capture_resume, special_page_wait_budget, control_driver):
    screenshot_path = (
        hooks.Path(args.input_image)
        if args.input_image
        else screenshot_dir / f"advance_step_{step:03d}.png"
    )
    visible_text = hooks._visible_text_for_step(
        args.visible_text,
        mode=args.mode,
        input_image=bool(args.input_image),
    )
    return screenshot_path, executor.run_once(
        **({"initial_frame": initial_frame} if step == 1 and initial_frame is not None else {}),
        mode=args.mode,
        execute=args.execute,
        confirm_token=args.confirm_token,
        scenario=args.scenario,
        screenshot_path=screenshot_path,
        wait_seconds=args.wait_seconds,
        settle_seconds=args.settle_seconds,
        post_wait_freezes=args.post_wait_freezes,
        post_wait_freeze_poll_seconds=args.post_wait_freeze_poll_seconds,
        post_wait_freeze_timeout_seconds=args.post_wait_freeze_timeout_seconds,
        post_wait_freeze_stable_frames=args.post_wait_freeze_stable_frames,
        post_wait_freeze_max_frame_diff=args.post_wait_freeze_max_frame_diff,
        allow_team_formation_confirm=args.allow_team_formation_confirm,
        allow_return_main_menu_from_training=args.allow_return_main_menu_from_training,
        allow_larc_ss=args.allow_larc_ss,
        allow_larc_first_arc_skill_inspection=args.allow_larc_first_arc_skill_inspection,
        allow_larc_final_arc_skill_inspection=args.allow_larc_final_arc_skill_inspection,
        **training,
        allow_enter_training_from_global_home=(
            args.allow_enter_training_from_global_home
        ),
        allow_career_end_finish_after_skill_handoff=(
            args.allow_career_end_finish_after_skill_handoff
        ),
        expected_career_end_skill_points=(
            args.expected_career_end_skill_points
        ),
        expected_unused_skill_points=args.expected_unused_skill_points,
        allow_finish_training_with_unused_skill_points=args.allow_finish_training_with_unused_skill_points,
        allow_startup_promo_skip=args.allow_startup_promo_skip,
        visible_text=visible_text,
        expected_action_id=args.expected_action_id,
        skip_session=skip_session,
        transition_session=transition_session,
        transition_resync=bool(args.transition_resync and step == 1),
        loading_wait_resume_report=args.loading_wait_resume_report,
        loading_wait_resume_report_sha256=args.loading_wait_resume_report_sha256,
        loading_wait_resume_session_path=transition_session_path if loading_resume else None,
        capture_observation_report=args.capture_observation_report,
        capture_observation_report_sha256=args.capture_observation_report_sha256,
        capture_observation_invocation=args.capture_observation_invocation,
        capture_observation_invocation_sha256=args.capture_observation_invocation_sha256,
        capture_observation_session_path=transition_session_path if capture_resume else None,
        route_bootstrap_state=(
            args.route_bootstrap_state if step == 1 else None
        ),
        special_page_wait_budget=special_page_wait_budget,
        control_driver=control_driver,
        goal_completion_observe_only=args.scenario == "larc",
        career_goal_observed_turn=args.career_goal_observed_turn,
        career_goal_ledger_path=(
            hooks.Path(args.career_goal_ledger_json)
            if args.career_goal_ledger_json
            else None
        ),
        career_goal_run_session_id=(
            args.run_session_id if args.career_goal_ledger_json else None
        ),
        career_goal_ledger_store=(
            hooks.CareerGoalLedgerStore()
            if args.career_goal_ledger_json
            else None
        ),
        allow_unbound_goal_summary_continue=(
            args.allow_unbound_goal_summary_continue
        ),
    )


def persist_sessions(hooks, args, result, adaptation_session, skip_session, skip_session_path,
                     transition_session, transition_session_path, loading_resume, capture_resume):
    if skip_session is not None:
        result["skip_session"] = skip_session.to_dict()
        if args.mode == "live" and not (loading_resume or capture_resume):
            skip_session.save(skip_session_path)
    if adaptation_session is not None:
        result["larc_adaptation_session"] = adaptation_session.to_dict()
    if transition_session is not None:
        if args.mode == "live" and not (loading_resume or capture_resume):
            result["route_transition"] = transition_session.to_dict()
            transition_session.save(transition_session_path)
        else:
            result.setdefault("route_transition", transition_session.to_dict())
    recovery_key = "capture_observation_handoff" if capture_resume else "contract_amendment"
    if (loading_resume or capture_resume) and isinstance(result.get(recovery_key), dict):
        try:
            transition_session.save(transition_session_path)
            persisted = hooks.RouteTransitionSession.load(transition_session_path, expected_run_session_id=args.run_session_id)
            if persisted.to_dict() != transition_session.to_dict():
                raise ValueError("loading_wait_resume_readback_mismatch")
            if skip_session is not None:
                skip_session.save(skip_session_path)
            result[recovery_key]["persisted"] = True
        except Exception as exc:
            result[recovery_key]["persisted"] = False
            result[recovery_key]["persistence_status"] = "failed_or_unverified_disk_may_be_updated"
            result["performed"] = False
            result["reason"] = f"{recovery_key}_persistence:{exc}" if capture_resume else f"loading_wait_resume_persistence:{exc}"
