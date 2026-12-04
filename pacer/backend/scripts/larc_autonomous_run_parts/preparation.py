"""Prepare deck, skills, adaptations, and any configured custom race."""

from .state import TurnFlow


def prepare_home(career, turn_state):
    hooks = career.hooks
    ctx = career.ctx
    output = career.output
    summary = career.summary
    save_summary = career.save_summary
    turn = turn_state.index
    home_timing = turn_state.home_timing

    deck_started = hooks.monotonic()
    deck_report, career.source, turn_state.provider = hooks.prepare_deck_inspection(ctx, career.source, turn_state.provider,
        output / f"deck_inspect_{turn:03d}", cut_mode=(hooks._cut_screening(ctx) and not hooks._continuation_enabled(ctx)))
    if deck_report is not None:
        home_timing["deck_inspect_seconds"] = home_timing.get("deck_inspect_seconds", 0.) + (hooks.monotonic() - deck_started)
        summary.setdefault("deck_inspections", []).append({"turn_index": turn, **deck_report})
        save_summary()
        if career.source is None:
            career.source, career.reason = hooks._route_to_menu(ctx, output / f"deck_inspect_{turn:03d}_recover", summary, save_summary)
            return TurnFlow.REOBSERVE
        if deck_report.get("visited"):
            from core.auto_trainer.larc_expectation_history import guard_menu_expectation
            guard_menu_expectation(turn_state.provider, ctx.root / "session", ctx.run_id, turn)
            turn_state.state = turn_state.provider["state_context"]
            ctx.event_state = hooks.deepcopy(turn_state.state)
    startup, career.source, turn_state.provider = hooks.prepare_support_skills(ctx,career.source,turn_state.provider,
        output/f"support_skills_{turn:03d}",cut_mode=hooks._cut_screening(ctx))
    if startup is not None:
        summary.setdefault("support_skill_startup",[]).append({"turn_index":turn,**startup})
        save_summary()
        if startup.get("visited"):
            return TurnFlow.REOBSERVE # New skill Pt and actual training previews; no turn consumed.
    if ctx.allow_adaptations:
        if getattr(ctx, "live_takeover_year1_adapt_recheck", False):
            observed_period = turn_state.provider.get("larc_period") or {}
            observed_value = observed_period.get("value") or {}
            if observed_period.get("status") == "verified":
                if observed_value.get("year_index") == 1:
                    hooks._clear_stale_adaptations_for_year1_takeover(ctx, summary, save_summary)
                else:
                    ctx.live_takeover_year1_adapt_recheck = False
        phase = hooks.select_larc_adaptation_phase(turn_state.provider["larc_period"],
            goal=hooks.load_goal_config(ctx.root / "goal.json"))
        if phase:
            hooks._manual_home_checkpoint(ctx, turn_state.provider)
            ready, executed, career.reason = hooks._ensure_adaptation(
                ctx, phase, output / f"adaptation_{phase}", summary, save_summary)
            if not ready:
                return TurnFlow.STOP
            if executed:
                career.source, career.reason = hooks._route_to_menu(ctx, output / f"adaptation_{phase}_after", summary, save_summary)
                return TurnFlow.REOBSERVE  # The pre-upgrade provider state is no longer current.


def run_custom_race(career, turn_state):
    hooks = career.hooks
    ctx = career.ctx
    output = career.output
    summary = career.summary
    save_summary = career.save_summary
    turn = turn_state.index
    provider = turn_state.provider

    if ctx.allow_fixed_races and not hooks._cut_screening(ctx):
        from core.auto_trainer.larc_custom_race import due_custom_race, record_custom_race_outcome
        current_goal = hooks.load_goal_config(ctx.root / "goal.json")
        custom_spec = due_custom_race(ctx.root, current_goal, provider["larc_period"])
        if custom_spec is not None:
            hooks._manual_home_checkpoint(ctx, provider)
            custom_race_id = str(custom_spec.get("race_id") or custom_spec.get("id"))
            safe_race_tag = hooks.re.sub(r"[^A-Za-z0-9_.-]+", "_", custom_race_id)
            custom_idx = len(summary.setdefault("custom_race_attempts", []))
            custom_out = output / f"custom_race_{turn:03d}_{safe_race_tag}_{custom_idx}"
            race_report, race_code = hooks.run_larc_race_route(
                run_root=ctx.root, output_dir=custom_out, adb_port=ctx.port, max_steps=24,
                custom_race=custom_spec, safety_analyzer=getattr(ctx, "screen_reader", None))
            from scripts.larc_race_transport import race_timing_summary
            summary["race_reports"].append({
                "path": str(custom_out / "report.json"), "code": race_code,
                "reason": str(race_report.get("stop_reason", "custom_race_stopped")),
                "custom_race": custom_spec, "custom_race_outcome": race_report.get("custom_race_outcome"),
                "timing": race_timing_summary(race_report),
            })
            summary["custom_race_attempts"].append({
                "turn_index": turn, "race_id": custom_race_id,
                "larc_ordinal": custom_spec["larc_ordinal"],
                "outcome": race_report.get("custom_race_outcome"),
                "code": race_code,
            })
            hooks._record_race_executor_error(summary, race_report, race_code)
            save_summary()
            if race_code == 0 and race_report.get("custom_race_outcome") == "completed":
                record_custom_race_outcome(
                    ctx.root, ordinal=custom_spec["larc_ordinal"], race_id=custom_race_id,
                    status="completed", reason=str(race_report.get("stop_reason")), turn_index=turn,
                    extra={"report_path": str(custom_out / "report.json")})
                row = {
                    "turn_index": turn, "output": str(custom_out), "kind": "custom_race",
                    "custom_race": custom_spec, "policy_version": hooks.policy_version(current_goal),
                    "policy_branch": hooks.policy_branch(current_goal), "before": hooks._menu_identity(turn_state.state),
                    "turn_consumed": False,
                }
                summary["turns"].append(row)
                career.commit_consumption(row, {
                    "kind": "custom_race", "race_id": custom_race_id,
                    "larc_ordinal": custom_spec["larc_ordinal"],
                    "report_path": str(custom_out / "report.json"),
                })
                career.source, career.reason = hooks._route_to_menu(
                    ctx, output / f"custom_race_{turn:03d}_after", summary, save_summary, post_action=True)
                return TurnFlow.REOBSERVE
            if race_code == 0 and race_report.get("custom_race_outcome") == "skipped_unavailable":
                record_custom_race_outcome(
                    ctx.root, ordinal=custom_spec["larc_ordinal"], race_id=custom_race_id,
                    status="skipped_unavailable", reason="race_unavailable_or_locked_on_list", turn_index=turn,
                    extra={"report_path": str(custom_out / "report.json")})
                career.source, career.reason = hooks._route_to_menu(
                    ctx, output / f"custom_race_{turn:03d}_reobserve", summary, save_summary, observe_only=True)
                return TurnFlow.REOBSERVE
            career.reason = str(race_report.get("stop_reason", "custom_race_stopped"))
            hooks._stop(summary, career.reason)
            return TurnFlow.STOP
