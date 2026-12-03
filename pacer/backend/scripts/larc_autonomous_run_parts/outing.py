"""Bind the outing and fan plans to this turn and its observed home frame."""

from .state import TurnFlow


def prepare_turn(career, turn_state):
    hooks = career.hooks
    ctx = career.ctx
    summary = career.summary
    save_summary = career.save_summary
    page_retries = career.page_retries
    control_reobservations = career.control_reobservations
    home_preparation_pending = career.home_preparation_pending
    turn = turn_state.index
    home_timing = turn_state.home_timing
    home_preparation_started = turn_state.home_preparation_started
    home_preparation_carried = turn_state.home_preparation_carried

    turn_state.retry = ctx.growth_recollections.get(turn, 0)
    resume_suffix = f"_resume_{hooks.current().epoch}" if hooks.current() is not None and hooks.current().epoch else ""
    page_suffix = f"_page{page_retries[turn]}" if page_retries.get(turn) else ""
    turn_state.turn_root = career.output / (f"turn_{turn:03d}" + (f"_growth_{turn_state.retry}" if turn_state.retry else "") + resume_suffix + page_suffix)
    turn_state.turn_root = hooks._reobserved_turn_root(turn_state.turn_root, control_reobservations.get(turn, 0))
    observation = ctx.menu_observation
    observed = observation.get("result", {})
    source_sha = observed.get("frame_safety", {}).get("source_image_sha256")
    fan_goal = None
    turn_state.fan_ss_plan = None
    turn_state.menu_text = observed.get("decision", {}).get("evidence", {}).get("screen_text", {}).get("normalized_text", "")
    if (observation.get("screenshot_path") == career.source and source_sha
            and source_sha == turn_state.provider.get("source", {}).get("sha256")
            and turn_state.provider.get("source", {}).get("path") == career.source):
        fan_goal = hooks.read_larc_fan_goal(
            turn_state.menu_text,
            remaining_turns=turn_state.state.get("remaining_turns"), source_path=career.source,
            source_sha256=source_sha, run_session_id=ctx.run_id, turn_index=turn)
    if fan_goal is not None:
        turn_state.fan_ss_plan = hooks.plan_ss_before_fan_race(fan_goal, turn_state.menu_text, turn_state.provider["larc_period"],
            growth_observation=turn_state.state.get('scenario_state',{}).get('larc_growth_observation'))
    outing_started = hooks.monotonic()
    hooks._manual_home_checkpoint(ctx, turn_state.provider)
    try:
        turn_state.outing, career.source, turn_state.provider = hooks.prepare_mei_outing(ctx, career.source, turn_state.provider, turn_state.turn_root / "outing_inspection")
    except hooks.MeiOutingMenuHandoff as handoff:
        home_timing['outing_prepare_seconds']+=hooks.monotonic()-outing_started
        home_timing['total_seconds']=home_preparation_carried+hooks.monotonic()-home_preparation_started
        home_preparation_pending[turn]=home_timing
        summary.setdefault('outing_inspection_handoffs',[]).append({
            'turn_index':turn,'report_path':handoff.report_path,
            'execution_reason':handoff.report['execution_reason'],'screen':'main_menu'})
        save_summary()
        career.source,career.reason=hooks._route_to_menu(ctx,turn_state.turn_root/'outing_inspection_replan',summary,save_summary)
        control_reobservations[turn]=control_reobservations.get(turn,0)+1
        return TurnFlow.REOBSERVE
    except hooks.MeiOutingEventHandoff as handoff:
        home_timing["outing_prepare_seconds"] += hooks.monotonic() - outing_started
        home_timing["total_seconds"] = home_preparation_carried + hooks.monotonic() - home_preparation_started
        home_preparation_pending[turn] = home_timing
        summary.setdefault("outing_inspection_handoffs", []).append({
            "turn_index": turn, "report_path": handoff.report_path,
            "stage": handoff.report.get("handoff_stage"), "screen": "event_choice"})
        save_summary()
        # The ordinary route/event owner chooses the event. Re-enter
        # this same turn from its returned home, without reusing the
        # inspection directory or a pre-event training decision.
        career.source, career.reason = hooks._route_to_menu(ctx, turn_state.turn_root / "outing_event_after",
            summary, save_summary, post_action=True)
        control_reobservations[turn] = control_reobservations.get(turn, 0) + 1
        return TurnFlow.REOBSERVE
    home_timing["outing_prepare_seconds"] += hooks.monotonic() - outing_started
    turn_state.state = turn_state.provider["state_context"]
    # Outing inspection can return a new menu frame. Rebuild this
    # same-turn plan from that existing observation, without recapture.
    if turn_state.fan_ss_plan is not None and turn_state.fan_ss_plan["source"]["path"] != career.source:
        fresh = ctx.menu_observation.get("result", {})
        turn_state.menu_text = fresh.get("decision", {}).get("evidence", {}).get("screen_text", {}).get("normalized_text", "")
        fresh_sha = fresh.get("frame_safety", {}).get("source_image_sha256")
        fan_goal = (hooks.read_larc_fan_goal(turn_state.menu_text, remaining_turns=turn_state.state.get("remaining_turns"),
            source_path=career.source, source_sha256=fresh_sha, run_session_id=ctx.run_id, turn_index=turn)
            if ctx.menu_observation.get("screenshot_path") == career.source
            and fresh_sha == turn_state.provider.get("source", {}).get("sha256") else None)
        turn_state.fan_ss_plan = hooks.plan_ss_before_fan_race(fan_goal, turn_state.menu_text, turn_state.provider["larc_period"],
            growth_observation=turn_state.state.get('scenario_state',{}).get('larc_growth_observation'))
    turn_state.row = {"turn_index": turn, "output": str(turn_state.turn_root),
           "policy_version": hooks.policy_version(hooks.load_goal_config(ctx.root / "goal.json")),
           "policy_branch": hooks.policy_branch(hooks.load_goal_config(ctx.root / "goal.json")), "before": hooks._menu_identity(turn_state.state),
           "turn_consumed": False}
    turn_state.row["home_preparation"] = {
        **{key: round(value, 4) for key, value in home_timing.items()},
        "total_seconds": round(home_preparation_carried + hooks.monotonic() - home_preparation_started, 4),
        "scope": "after_home_handoff_before_training_pipeline; includes_retries_and_navigation",
    }
    if turn_state.fan_ss_plan is not None:
        turn_state.row.update(fan_goal=fan_goal, fan_ss_plan=turn_state.fan_ss_plan)
    observation = ctx.menu_observation
    result = observation.get("result", {})
    source_sha = result.get("frame_safety", {}).get("source_image_sha256")
    turn_state.supporter_goal = None
    if (observation.get("screenshot_path") == career.source and source_sha
            and source_sha == turn_state.provider.get("source", {}).get("sha256")):
        turn_state.supporter_goal = hooks.read_larc_supporter_goal(
            result.get("decision", {}).get("evidence", {}).get("screen_text", {}).get("normalized_text", ""),
            remaining_turns=turn_state.state.get("remaining_turns"), source_path=career.source,
            source_sha256=source_sha, run_session_id=ctx.run_id, turn_index=turn)
    if turn_state.supporter_goal is not None:
        turn_state.row["supporter_goal"] = turn_state.supporter_goal
    summary["turns"].append(turn_state.row)
