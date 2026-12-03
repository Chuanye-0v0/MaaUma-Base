"""Validate a safe-advance request and open its adaptation session."""

def validate_request(hooks, args):
    if args.max_steps <= 0:
        raise ValueError("max_steps_must_be_positive")
    if type(args.special_page_wait_limit) is not int or not 1 <= args.special_page_wait_limit <= 3:
        raise ValueError("special_page_wait_limit")
    if args.input_image and args.mode != "dry-run":
        raise ValueError("input_image_requires_dry_run")
    if args.input_image and args.max_steps != 1:
        raise ValueError("input_image_requires_max_steps_1")
    if args.allow_unbound_goal_summary_continue:
        if args.max_steps != 1:
            raise ValueError("unbound_goal_summary_requires_max_steps_1")
        if args.expected_action_id not in {
            "safe_advance.goal_achievement_continue",
            "safe_advance.goal_remaining_continue",
        }:
            raise ValueError("unbound_goal_summary_expected_action_required")
        if not args.post_wait_freezes:
            raise ValueError("unbound_goal_summary_post_wait_freeze_required")
        if (
            args.run_session_id
            or args.skip_session_json
            or args.transition_session_json
            or args.transition_resync
            or args.career_goal_observed_turn is not None
            or args.career_goal_ledger_json
        ):
            raise ValueError("unbound_goal_summary_state_forbidden")
    if args.expected_career_end_skill_points is not None and (
        args.expected_career_end_skill_points < 0
        or not args.allow_career_end_finish_after_skill_handoff
        or args.expected_action_id != "safe_advance.career_end_finish"
        or args.max_steps != 1
    ):
        raise ValueError("career_end_skill_points_requires_single_exact_finish")
    if args.expected_unused_skill_points is not None and (
        args.expected_unused_skill_points <= 0
        or args.expected_action_id != "safe_advance.finish_training"
        or args.max_steps != 1
        or not args.run_session_id
        or not args.transition_session_json
        or args.transition_resync
        or args.route_bootstrap_state is not None
    ):
        raise ValueError("unused_skill_points_requires_pending_single_exact_finish")
    state_files_supplied = bool(
        args.skip_session_json
        or args.transition_session_json
        or args.career_goal_ledger_json
        or getattr(args, "larc_first_exchange_session_json", None)
        or getattr(args, "larc_first_expedition_session_json", None)
        or getattr(args, "larc_speed_expedition_session_json", None)
        or any(getattr(args, f"larc_{kind}_expedition_session_json", None) for kind in ("guts", "stamina", "power"))
        or getattr(args, "larc_french_three_session_json", None)
        or getattr(args, "larc_expedition_skill_pt_session_json", None)
        or getattr(args, "larc_willpower_three_session_json", None)
        or getattr(args, "larc_courage_three_session_json", None)
        or getattr(args, "larc_first_overseas_race_session_json", None)
        or getattr(args, "larc_first_arc_session_json", None)
        or getattr(args, "larc_final_arc_session_json", None)
        or getattr(args, "larc_champion_dream_two_session_json", None)
        or getattr(args, "larc_bundle_session_json", None)
        or getattr(args, "larc_inspect_adaptation_session_json", None)
    )
    if bool(args.run_session_id) != state_files_supplied:
        raise ValueError("run_session_arguments_must_be_supplied_together")
    if args.allow_larc_first_arc_skill_inspection and (
        args.scenario != "larc" or args.max_steps != 1
        or args.expected_action_id != "safe_advance.larc_first_arc_skill_open"
        or not args.transition_session_json or args.transition_resync
    ):
        raise ValueError("larc_first_arc_skill_inspection_requires_single_exact_action")
    if args.allow_larc_final_arc_skill_inspection and (
        args.scenario != "larc" or args.max_steps != 1
        or args.expected_action_id != "safe_advance.larc_final_arc_skill_open"
        or not args.transition_session_json or args.transition_resync
    ):
        raise ValueError("larc_final_arc_skill_inspection_requires_single_exact_action")
    if bool(args.career_goal_observed_turn) != bool(
        args.career_goal_ledger_json
    ):
        raise ValueError("career_goal_arguments_must_be_supplied_together")
    if args.transition_resync and not args.transition_session_json:
        raise ValueError("transition_resync_requires_transition_session")
    loading_resume = bool(args.loading_wait_resume_report or args.loading_wait_resume_report_sha256)
    capture_values = (args.capture_observation_report, args.capture_observation_report_sha256,
                      args.capture_observation_invocation, args.capture_observation_invocation_sha256)
    capture_resume = any(capture_values)
    if capture_resume and (not all(capture_values) or args.mode != "live" or not args.execute
        or args.max_steps != 1 or args.input_image or args.transition_resync or args.route_bootstrap_state
        or loading_resume or not args.allow_return_main_menu_from_training
        or args.expected_action_id != "safe_advance.training_menu_back"
        or not args.transition_session_json or not hooks.io_path(args.transition_session_json).is_file()
        or hooks.io_path(args.screenshot_dir).exists()):
        raise ValueError("capture_observation_handoff_requires_new_single_exact_back_no_resync")
    if loading_resume and (
        not args.loading_wait_resume_report or not args.loading_wait_resume_report_sha256
        or args.mode != "live" or args.max_steps != 1 or args.input_image
        or args.transition_resync or args.route_bootstrap_state
        or not args.transition_session_json or not hooks.io_path(args.transition_session_json).is_file()
    ):
        raise ValueError("loading_wait_resume_requires_single_existing_session_no_resync")
    hooks.SafeAdvanceExecutor.validate_post_wait_freeze_options(
        poll_seconds=args.post_wait_freeze_poll_seconds,
        timeout_seconds=args.post_wait_freeze_timeout_seconds,
        stable_frames=args.post_wait_freeze_stable_frames,
        max_frame_diff=args.post_wait_freeze_max_frame_diff,
    )
    return loading_resume, capture_resume


def load_adaptation(hooks, args):
    adaptation_path = getattr(args, "larc_first_exchange_session_json", None)
    expedition_path = getattr(args, "larc_first_expedition_session_json", None)
    speed_expedition_path = getattr(args, "larc_speed_expedition_session_json", None)
    additional_training = [(f"{kind}_expedition", getattr(args, f"larc_{kind}_expedition_session_json", None))
                           for kind in ("guts", "stamina", "power")]
    additional_paths = [path for phase_name, path in additional_training if path]
    french_path = getattr(args, "larc_french_three_session_json", None)
    expedition_skill_path = getattr(args, "larc_expedition_skill_pt_session_json", None)
    willpower_path = getattr(args, "larc_willpower_three_session_json", None)
    courage_path = getattr(args, "larc_courage_three_session_json", None)
    overseas_race_path = getattr(args, "larc_first_overseas_race_session_json", None)
    arc_path = getattr(args, "larc_first_arc_session_json", None)
    foy_path = getattr(args, "larc_foy_prelude_session_json", None)
    final_arc_path = getattr(args, "larc_final_arc_session_json", None)
    champion_dream_path = getattr(args, "larc_champion_dream_two_session_json", None)
    bundle_path = getattr(args, "larc_bundle_session_json", None)
    inspection_path = getattr(args, "larc_inspect_adaptation_session_json", None)
    if sum(bool(path) for path in (adaptation_path, expedition_path, speed_expedition_path, french_path, expedition_skill_path,
                                  willpower_path, courage_path, foy_path,
                                  overseas_race_path, arc_path, final_arc_path, champion_dream_path, bundle_path, inspection_path)) + len(additional_paths) > 1:
        raise ValueError("larc_adaptation_modes_exclusive")
    phase = "courage_three" if courage_path else ("willpower_three" if willpower_path else ("first_arc" if arc_path else ("first_overseas_race" if overseas_race_path else
        ("expedition_skill_pt" if expedition_skill_path else ("french_three" if french_path else ("speed_expedition" if speed_expedition_path else
        ("first_expedition" if expedition_path else "first_exchange")))))))
    if final_arc_path:
        phase = "final_arc"
    if foy_path:
        phase = "foy_prelude"
    if champion_dream_path:
        phase = "champion_dream_two"
    if additional_paths:
        phase = next(name for name, path in additional_training if path)
    if bundle_path:
        from core.auto_trainer.larc_adaptation import BUNDLE_PHASES, LANGUAGE_DEFERRED_PHASES, POWER_DEFERRED_PHASES
        phase = hooks.LarcAdaptationSession.load(hooks.Path(bundle_path), args.run_session_id).phase
        if phase not in BUNDLE_PHASES and phase not in LANGUAGE_DEFERRED_PHASES and phase not in POWER_DEFERRED_PHASES:
            raise ValueError("larc_adaptation_bundle_required")
    adaptation_path = (adaptation_path or expedition_path or speed_expedition_path or french_path or expedition_skill_path or
                       willpower_path or courage_path or foy_path or
                       overseas_race_path or arc_path or final_arc_path or champion_dream_path or bundle_path or inspection_path
                       or (additional_paths[0] if additional_paths else None))
    adaptation_session = None
    if adaptation_path:
        if (args.scenario != "larc" or not args.run_session_id or args.transition_resync
                or (args.mode == "live" and not args.transition_session_json)):
            raise ValueError("larc_adaptation_context_invalid")
        path = hooks.Path(adaptation_path)
        adaptation_session = (hooks.LarcAdaptationSession.load(path, args.run_session_id) if hooks.io_path(path).exists()
                              else hooks.LarcAdaptationSession(args.run_session_id, path=path,
                                                        inspect_only=bool(inspection_path), phase=phase))
        if adaptation_session.inspect_only != bool(inspection_path) or adaptation_session.phase != phase:
            raise ValueError("larc_adaptation_mode_mismatch")
    return adaptation_session
