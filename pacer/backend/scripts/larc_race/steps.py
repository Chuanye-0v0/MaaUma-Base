"""Execute race steps, account for receipts, and bound transition retries."""

from copy import deepcopy
from dataclasses import replace
from time import monotonic
from core.auto_trainer.race_route import RACE_ROUTE_CONFIRM_TOKEN
from core.auto_trainer.transition_wait import TransitionBudget, technical_wait_stop
from scripts.ug_parent_race_route import MAX_CONSECUTIVE_IDENTICAL_TAPS
from scripts.ug_parent_supervised_run import _load_race_owner_session
from .adaptation import _prepared_race_optional_upgrade
from .run_state import RaceRun
from .tactics import _save_race_tactic_state
from .transitions import (
    _clock_retry_unavailable_recheck,
    _confirmed_race_warning_pending,
    _fixed_race_entry_confirmed,
    _is_niel_warning_context,
    _post_result_unreadable_recheck,
    _race_text_transition,
)


def _initialize_step_budget(race: RaceRun):
    race.reason, race.status = "max_steps_reached", "stopped"
    race.wait_budget = TransitionBudget(clock=lambda: monotonic())
    race.result_prompt_wait_started = None
    # Segment-local observation limit; loading never renews it and saved steps
    # cannot replay an old retry proof. Each follow-up still runs the executor.
    race.clock_retry_reobserve_count = 0
    race.clock_retry_reobserve_pending = False
    race.last_tap, race.repeated = None, 0
    for row in race.steps:
        tap = row["result"].get("decision", {}).get("tap")
        signature = (row["result"].get("reason"), tap) if tap else None
        race.repeated = race.repeated + 1 if signature and signature == race.last_tap else int(bool(signature))
        race.last_tap = signature
    race.initial_retries = race.session.clock_retries_used
    race.iteration = 0


def _execute_race_step(race: RaceRun):
    from core.auto_trainer.larc_strategy_versions import strategy_revision

    clock_budget = race.clock_budget
    fan_goal = race.fan_goal
    live_source = race.live_source
    report = race.report
    run_root = race.run_root
    steps = race.steps
    transport = race.transport
    # A confirmed clock starts another race attempt, not another career turn.
    # Give that attempt the same bounded route budget; mere waits add none.
    race.iteration += 1
    if _load_race_owner_session(race.owner_args).to_dict() != race.owner.to_dict():
        race.reason, race.status = "race_owner_session_changed", "blocked"
        return False
    race.receipts = []
    race.save("in_flight", "step_outcome_pending")
    optional_upgrade = _prepared_race_optional_upgrade(run_root, race.progress["device"], steps,
        readiness_report=(race.optional_upgrade_readiness_report or
            report.get("adaptation_reentry", {}).get("readiness_report_path"))) if fan_goal is None else None
    approved_first_arc = (race.incomplete_first_arc_turn is not None and any(
        _fixed_race_entry_confirmed([row]) and "凯旋门奖" in str(
            row["result"].get("frame_safety", {}).get("visible_text", "")) for row in steps))
    # Manual takeover may finish the player's current entered race. An
    # ordinary confirmed entry alone must NOT grant an adaptation bypass
    # to every later page/race; keep its readiness/first-Arc rules intact.
    continuing_entered = (fan_goal is None and live_source is not None
        and live_source.get('entered') is True and not any(
            row['result'].get('performed') is True
            and row['result'].get('decision', {}).get('reason') == 'confirm_larc_unupgraded_entry'
            for row in steps))
    # The preflight may have contained only a loading frame. Reclassify a
    # locked debut or scripted final when its own race title first appears.
    if (race.goal.race_retry or {}).get('rules') and not report.get('goal_catalog_read_error_resume'):
        from core.auto_trainer.race_retry_budget import larc_race_kind
        visible='\n'.join(str(x.get('result',{}).get('frame_safety',{}).get('visible_text','')) for x in steps)
        kind=larc_race_kind(visible, debut=report.get('retry_kind')=='debut',
            maiden=race.first_win_rescue or report.get('retry_kind')=='maiden',
            arc=report.get('retry_kind')=='finals', custom=race.custom_race, fan=fan_goal is not None)
        mode=clock_budget.for_race(kind)
        report.update(retry_kind=kind, retry_mode=mode)
        race.policy=replace(race.policy, allow_clock_retry=mode!='off',
            allow_debut_retry_entry=mode!='off' and kind=='debut', allow_result_retry_entry=mode!='off')
    race.step_policy = replace(race.policy, clock_retry_remaining=clock_budget.allowed_remaining,
        clock_retry_unresolved=clock_budget.retry_pending, allow_larc_unupgraded_entry=
        optional_upgrade is not None or approved_first_arc or continuing_entered
        or (fan_goal is None and _confirmed_race_warning_pending(steps, run_root)
            and (strategy_revision(race.goal) not in ("1.9.8", "1.9.9", "1.9.10", "1.9.11", "1.9.12", "2.0", "2.1", "2.2") or not _is_niel_warning_context(steps))))
    if report.get("fan_race_receipt"):
        race.step_policy = replace(race.step_policy, allow_enter_race=False, allow_enter_race_from_main_menu=False,
                              allow_confirm_race=False, allow_fan_goal_recommended_race=False,
                              allow_locked_race_entry=True, post_entry_only=True)
    elif report.get("custom_race_returned_to_home"):
        race.step_policy = replace(race.step_policy, allow_enter_race=False, allow_enter_race_from_main_menu=False,
                              allow_larc_custom_scheduled_race=False, allow_confirm_race=False)
    elif fan_goal is None and _fixed_race_entry_confirmed(steps):
        race.step_policy = replace(race.step_policy, allow_enter_race=False,
                              allow_enter_race_from_main_menu=False,
                              allow_larc_custom_scheduled_race=False, post_entry_only=True)
    step_started=monotonic()
    fast_frames=race.native_capture or race.managed_capture and getattr(transport,'supports_in_memory_capture',False) is True
    try:
        race.result = race.executor.run_once(mode="live", execute=True, confirm_token=RACE_ROUTE_CONFIRM_TOKEN,
            policy=race.step_policy, session=race.session, screenshot_path=race.output_dir / f"race_{len(steps)+1:03d}.png",
            allow_gentle_transition_wait=True,
            # Only the connected managed fast path has the outer bounded
            # wait_transition poll below; let its first observation start now.
            wait_seconds=0 if fast_frames and race.managed_capture and transport.connected else .15 if fast_frames else 1,
            settle_seconds=0 if race.managed_capture else 1.2)
    except Exception as exc:
        race.result = {"performed": False, "reason": "race_executor_error", "error": f"{type(exc).__name__}:{exc}"}
        race.status = "blocked"
    if race.clock_retry_reobserve_pending:
        race.clock_retry_reobserve_count += 1
        race.result['clock_retry_reobserve'] = race.clock_retry_reobserve_count
        report['clock_retry_reobserve_count'] = race.clock_retry_reobserve_count
        race.clock_retry_reobserve_pending = False
    clock_budget.observe_page(race.result.get('decision',{}),race.result.get('frame_safety',{}))
    timing=race.result.setdefault('timing',{})
    timing['total_seconds']=round(monotonic()-step_started,4)
    channel=getattr(transport,'capture_backend_name',None)
    timing['capture_backend']=channel if isinstance(channel,str) else None
    timing['connection_scope']='race' if race.managed_capture else 'step'
    if optional_upgrade:
        race.result["prepared_race_optional_upgrade"] = optional_upgrade
    if race.managed_capture and transport.last_wait is not None:
        race.result["native_settle"] = transport.last_wait
        transport.last_wait = None
    if race.receipts:
        race.result["input_receipts"] = list(race.receipts)
        race.result["tap_performed"] = any(r["outcome"] == "confirmed" for r in race.receipts)
        race.result["input_may_have_occurred"] = any(r["outcome"] in {"confirmed", "unknown", "pending"} for r in race.receipts)
    return True


def _observe_step_result(race: RaceRun):
    executor = race.executor
    report = race.report
    result = race.result
    run_id = race.run_id
    run_root = race.run_root
    session = race.session
    steps = race.steps
    transport = race.transport
    turn = race.turn
    previous_result = None
    for previous_step in reversed(steps):
        previous_result = previous_step['result']
        # Connecting/loading observations do not end the result-page
        # transition. Keep its last input across those read-only frames.
        if ((previous_result.get('decision',{}).get('action')=='wait'
                or previous_result.get('result_prompt_reobserve') is True
                or previous_result.get('clock_retry_reobserve_next') is not None)
                and not previous_result.get('decision',{}).get('tap')
                and not any(previous_result.get(key) for key in
                    ('tap_performed','input_may_have_occurred','input_receipts'))):
            previous_result = None
            continue
        break
    steps.append({"step": len(steps)+1, "result": result})
    if result.get("performed") is True and result.get("reason") == "leave_fan_goal_shortfall_race_list":
        report["fan_shortfall_returned_to_home"] = {"entry_submitted": False, "step": len(steps)}
    if result.get("performed") is True and result.get("reason") == "leave_unavailable_custom_scheduled_race_list":
        report["custom_race_returned_to_home"] = {"entry_submitted": False, "step": len(steps)}
    if (
        race.live_source is not None
        and result.get("performed") is True
        and result.get("reason") in {"leave_selected_non_g1_race_list", "leave_unverified_g1_race_list"}
    ):
        report["live_race_list_returned_to_home"] = {"entry_submitted": False, "step": len(steps)}
    clock_retry_wait = (session.clock_retries_used < 5 and _clock_retry_unavailable_recheck(result, race.step_policy,
        unresolved=race.clock_budget.unresolved) and race.clock_retry_reobserve_count < 2)
    if clock_retry_wait:
        result['clock_retry_reobserve_next'] = race.clock_retry_reobserve_count + 1
    elif result.get('reason') == 'clock_retry_unavailable' and race.clock_retry_reobserve_count >= 2:
        result['clock_retry_reobserve_exhausted'] = True
    result_prompt_wait = _post_result_unreadable_recheck(result, previous_result)
    if result_prompt_wait:
        now = monotonic()
        if race.result_prompt_wait_started is None:
            race.result_prompt_wait_started = now
        result['result_prompt_wait_seconds'] = round(now-race.result_prompt_wait_started,3)
        result_prompt_wait = now-race.result_prompt_wait_started < 5.
        if result_prompt_wait:
            result['result_prompt_reobserve'] = True
    transition = (clock_retry_wait
        or _race_text_transition(result, result_transition_pending=session.result_transition_pending)
        or result_prompt_wait)
    if transition and (_fixed_race_entry_confirmed(steps) or race.step_policy.post_entry_only
                       or result.get("decision", {}).get("action") == "wait"):
        result["transition_reobserve"] = True
        race.wait_budget.observe(image=getattr(transport, "last_frame", None),
            key=result.get("decision", {}).get("route_state"),
            progress_token=result.get("acknowledged_inputs"))
        if race.wait_budget.expired:
            race.reason = ('clock_retry_unavailable' if clock_retry_wait
                      else "clock_retry_entry_unverified" if result.get('reason') == 'clock_retry_entry_unverified'
                      else "race_transition_no_progress_timeout")
            race.status = "stopped"
            report.setdefault("technical_wait_stops", []).append(technical_wait_stop(
                race.wait_budget, reason=race.reason, owner="race",
                surface=result.get("decision", {}).get("route_state") or result.get("reason"),
                run_session_id=run_id, turn_index=turn))
            race.save(race.status, race.reason)
            return False
        race.save("stopped", result.get("reason", "loading"))
        if result_prompt_wait or result.get("reason") in {
            "race_tactic_preview_loading",
            "race_tactic_counts_loading",
            "race_tactic_control_loading",
            "race_tactic_selection_loading",
            "race_tactic_aptitude_loading",
            "race_tactic_modal_closing",
            "race_result_controls_loading",
            "larc_exchange_rank_table_loading",
            "larc_race_day_controls_loading",
        }:
            # Outer controls already match on sub-element fade-in; pace
            # re-observation instead of spinning full OCR at 16ms intervals.
            executor.sleep_fn(.25)
        if race.managed_capture and transport.connected and (race.native_capture or getattr(transport,'supports_in_memory_capture',False) is True):
            result["transition_poll"] = transport.wait_transition()
            race.wait_budget.observe(image=transport.last_frame,
                key=result["transition_poll"].get("controls"))
            if result["transition_poll"].get("error"):
                executor.sleep_fn(.15)
        else:
            executor.sleep_fn(.15)
        if clock_retry_wait:
            race.clock_retry_reobserve_pending = True
        race.iteration -= 1  # Observations do not use up the action-step budget.
        return True  # Fresh screenshot; no repeat of the previous input.
    if not transition:
        if result.get("tap_performed") or (result.get("performed") is True
                and result.get("decision", {}).get("action") == "tap"):
            race.wait_budget.reset()
            race.result_prompt_wait_started = None
    if result.get("performed") is not True:
        race.reason = result.get("reason", "race_step_unverified")
        if race.reason == "no_progress_timeout":
            race.reason = "race_transition_no_progress_timeout"
            decision = result.get("decision") or executor.planner.last_decision or {}
            binding = dict(reason=race.reason, owner="race", run_session_id=run_id, turn_index=turn)
            inner_stop = decision.get("technical_wait_stop")
            if inner_stop is not None:
                stop = {**deepcopy(inner_stop), **binding}
            else:
                gentle_budget = getattr(executor.planner, "_default_gentle_budget", None)
                stop_budget = gentle_budget if getattr(gentle_budget, "expired", False) else race.wait_budget
                stop = technical_wait_stop(stop_budget, surface=decision.get("route_state") or result.get("screen"),
                                           **binding)
            stop["source_report_path"] = str(race.output_dir / "report.json")
            report.setdefault("technical_wait_stops", []).append(stop)
        if result.get("tap_outcome") in {"failed", "unknown"} or result.get("tap_performed") is True:
            race.status = "blocked"
        race.save(race.status, race.reason)
        return False
    tap = result.get("decision", {}).get("tap")
    signature = (result.get("reason"), tap) if tap else None
    race.repeated = race.repeated + 1 if signature and signature == race.last_tap else int(bool(signature))
    race.last_tap = signature
    if race.repeated >= MAX_CONSECUTIVE_IDENTICAL_TAPS:
        race.reason, race.status = "repeated_tap_limit_reached", "blocked"
        race.save(race.status, race.reason)
        return False
    if result.get("performed") is True:
        dec = result.get("decision") or {}
        tactic_ev = (dec.get("evidence") or {}).get("race_tactic") if isinstance(dec.get("evidence"), dict) else None
        if dec.get("reason") == "race_tactic_confirm" and isinstance(tactic_ev, dict):
            if tactic_ev.get("solo_leader_fallback") is True and tactic_ev.get("target_style") == "front":
                race.tactic_state["solo_leader_restore_style"] = "leader"
                _save_race_tactic_state(run_root, race.tactic_state)
                race.policy = replace(race.policy, solo_leader_restore_style="leader")
            elif tactic_ev.get("target_style") == "leader" and race.tactic_state.get("solo_leader_restore_style") is not None:
                race.tactic_state["solo_leader_restore_style"] = None
                _save_race_tactic_state(run_root, race.tactic_state)
                race.policy = replace(race.policy, solo_leader_restore_style=None)
        elif (dec.get("reason") == "race_tactic_cancel" and isinstance(tactic_ev, dict)
                and tactic_ev.get("reason") == "solo_leader_front_aptitude_blocked"):
            race.tactic_state["front_aptitude_rejected"] = True
            race.tactic_state["observed_front_aptitude"] = tactic_ev.get("front_aptitude")
            _save_race_tactic_state(run_root, race.tactic_state)
            race.policy = replace(race.policy, solo_leader_front_aptitude_rejected=True)
    race.save("stopped", race.reason)
    return True
