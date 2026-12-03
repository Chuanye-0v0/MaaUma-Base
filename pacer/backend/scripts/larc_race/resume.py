"""Resume for the L'Arc race route."""

import json
from pathlib import Path
from core.auto_trainer.race_route import RaceRoutePlanner, RaceRoutePolicy, RaceRouteSession
from scripts.ug_parent_supervised_run import _load_race_owner_session
from .adaptation import _adaptation_reentry_evidence, _revalidate_exchange_entry
from .fan_goal import (
    _catalog_read_error_resume,
    _date_change_safety_resume,
    _fan_receipt_from_input,
)
from .handoff import _completed_live_result_handoff, _dialogue_handoff_owner
from .run_state import RaceRun
from .tactics import _file_sha256
from .transitions import (
    _clock_usage,
    _confirmed_result_repeat_resume,
    _fan_shortfall_list_resume,
    _fixed_race_entry_confirmed,
    _race_text_transition,
    _restore_larc_exchange_pending,
    _stopped_exchange_confirmation_resume,
)


def _read_checkpoint(race: RaceRun):
    fan_goal = race.fan_goal
    live_source = race.live_source
    progress = race.progress
    report = race.report
    run_root = race.run_root
    turn = race.turn
    if live_source is not None:
        source_path = Path(live_source.get('source', '')).resolve(strict=True)
        if (live_source.get('owner') != 'race' or live_source.get('state') not in
                {'race_scene','race_detail','race_result','race_list','modal'}
                or not source_path.is_relative_to(run_root)
                or _file_sha256(source_path) != live_source.get('source_sha256')):
            return race.finish('live_race_source_invalid')
        report['live_takeover'] = True
        report['live_source'] = live_source
        if live_source.get('ordinary_clock_retry') is True:
            report['ordinary_clock_retry'] = True
    race.saved = (None if live_source is not None else
        json.loads(race.checkpoint.read_text(encoding="utf-8")) if race.checkpoint.exists() else None)
    if race.resume and race.saved:
        race.first_win_rescue = bool(race.saved.get("first_win_rescue"))
    if race.first_win_rescue:
        report["first_win_rescue"] = True
    if race.saved and (race.saved["run_session_id"] != race.run_id or race.saved["device"] != progress["device"]):
        return race.finish("race_checkpoint_context_mismatch")
    race.superseded = None
    if race.resume_after_adaptation is not None:
        evidence = (_adaptation_reentry_evidence(run_root, race.saved, race.resume_after_adaptation, progress["device"], turn)
                    if race.saved and not race.resume and fan_goal is None and race.incomplete_first_arc_turn is None else None)
        if evidence is None:
            return race.finish("race_adaptation_reentry_unverified")
        race.superseded, race.saved = race.saved, None
        report["adaptation_reentry"] = evidence
    if race.saved and race.saved["status"] == "handed_off" and race.saved["turn_index"] != turn:
        race.saved = None
    race.cold_result_handoff = (_completed_live_result_handoff(run_root, race.saved)
        if race.saved and not race.resume and race.saved.get('turn_index') == turn
        and not _fixed_race_entry_confirmed(race.saved.get('steps', [])) else None)
    if (race.saved and race.new_exchange_after_race and not race.resume and fan_goal is None
            and race.saved["status"] == "handed_off" and race.saved["turn_index"] == turn
            and (_fixed_race_entry_confirmed(race.saved.get("steps", [])) or race.cold_result_handoff)):
        race.superseded, race.saved = race.saved, None
        report["consecutive_exchange"] = {"prior_turn_index": turn}
        if race.cold_result_handoff:
            report['consecutive_exchange']['cold_result_handoff'] = race.cold_result_handoff
    elif (race.saved and not race.resume and race.saved["status"] == "handed_off" and race.saved["turn_index"] == turn
            and race.cold_result_handoff and race.cold_result_handoff.get("basis") == "completed_live_overlay_result"):
        race.superseded, race.saved = race.saved, None
        report["prior_live_result_handoff"] = {
            "prior_turn_index": turn,
            "cold_result_handoff": race.cold_result_handoff,
        }


def _resume_checkpoint(race: RaceRun):
    fan_goal = race.fan_goal
    owner_args = race.owner_args
    progress = race.progress
    report = race.report
    run_root = race.run_root
    saved = race.saved
    turn = race.turn
    if saved.get("consecutive_exchange"):
        report["consecutive_exchange"] = saved["consecutive_exchange"]
    if saved.get("adaptation_reentry"):
        report["adaptation_reentry"] = saved["adaptation_reentry"]
    if saved.get("prior_live_result_handoff"):
        report["prior_live_result_handoff"] = saved["prior_live_result_handoff"]
    if race.resume and saved.get("incomplete_first_arc_turn") != race.incomplete_first_arc_turn:
        # A first-Arc warning may be observed before the caller opts into
        # the single-turn exception. Bind that late choice to this exact
        # stopped race; never change an already recorded exception.
        late_first_arc = (saved.get("incomplete_first_arc_turn") is None
            and race.incomplete_first_arc_turn == turn
            and saved.get("status") == "stopped"
            and saved.get("stop_reason") == "larc_adaptation_warning:confirmation_not_allowed"
            and _fixed_race_entry_confirmed(saved.get("steps", []))
            and any(step.get("result", {}).get("decision", {}).get("reason") == "confirm_race_entry"
                    and "凯旋门奖" in str(step.get("result", {}).get("frame_safety", {}).get("visible_text", ""))
                    for step in saved.get("steps", [])))
        if not late_first_arc:
            return race.finish("first_arc_exception_resume_mismatch")
    if saved["turn_index"] != turn or saved.get("fan_goal") != fan_goal:
        return race.finish("race_checkpoint_context_mismatch")
    if saved.get("fan_race_receipt"):
        prior = saved["fan_race_receipt"]
        verified = _fan_receipt_from_input(run_root, progress["device"], fan_goal,
            prior.get("confirmation_step"), prior.get("decision"), prior.get("input_receipt"))
        if verified != prior:
            return race.finish("fan_race_receipt_unverified")
        report["fan_race_receipt"] = prior
    if progress["next_turn"] != turn and not report.get("fan_race_receipt"):
        return race.finish("race_checkpoint_context_mismatch")
    entry_recovery = (saved["status"] == "blocked"
                      and saved["stop_reason"] == "race_day_entry_postcondition_failed")
    last = saved["steps"][-1]["result"] if saved.get("steps") else {}
    loading_resource_stop = False
    last_text = str(last.get("frame_safety", {}).get("visible_text", ""))
    if (saved["status"] == "stopped" and saved["stop_reason"] == last.get("reason") == "resource_prompt"
            and "加载中" in last_text and last.get("performed") is False
            and last.get("decision", {}).get("action") == "stop"
            and (_fixed_race_entry_confirmed(saved.get("steps", [])) or report.get("fan_race_receipt"))
            and not any(last.get(key) for key in ("tap_performed", "input_may_have_occurred", "input_receipts"))
            and not saved.get("current_input_receipts")):
        old_frame = last.get("decision", {}).get("evidence", {}).get("image")
        if old_frame and Path(old_frame).is_file():
            replay = RaceRoutePlanner().plan(old_frame, policy=RaceRoutePolicy(
                scenario="larc", post_entry_only=True, visible_text=last_text))
            loading_resource_stop = replay.get("action") == "wait" and replay.get("reason") == "loading"
    trophy_reward_stop = (saved["stop_reason"] == "resource_prompt" and all(
        label in str(last.get("decision", {}).get("evidence", {}).get("screen_text", {}).get("normalized_text", ""))
        for label in ("奖杯陈列室", "关闭")))
    fan_route_resume = (fan_goal is not None
        and saved["stop_reason"] == last.get("reason")
        and ((not saved.get("fan_race_receipt") and saved["stop_reason"] == "fan_goal_shortfall:candidate_unverified")
             or (report.get("fan_race_receipt") and (
                 saved["stop_reason"] == "fan_goal_shortfall:entry_not_allowed"
                 or trophy_reward_stop
                 or (saved["stop_reason"] == "race_confirm:confirm_not_allowed"
                     and last.get("decision", {}).get("route_state") == "race_playback_confirm"))))
        and last.get("performed") is False and last.get("decision", {}).get("action") == "stop"
        and not any(last.get(key) for key in ("tap_performed", "input_may_have_occurred", "input_receipts"))
        and not saved.get("current_input_receipts"))
    fixed_route_resume = (fan_goal is None and _fixed_race_entry_confirmed(saved.get("steps", []))
        and saved["stop_reason"] == last.get("reason")
        and saved["stop_reason"] in {"race_list:selected_grade_not_g1", "race_list:enter_not_allowed",
                                     "goal_achievement_unverified"}
        and last.get("performed") is False and last.get("decision", {}).get("action") == "stop"
        and not any(last.get(key) for key in ("tap_performed", "input_may_have_occurred", "input_receipts"))
        and not saved.get("current_input_receipts"))
    text_transition_resume = (_fixed_race_entry_confirmed(saved.get("steps", []))
        and _race_text_transition(last,
            result_transition_pending=saved.get("session", {}).get("result_transition_pending") is True)
        and not saved.get("current_input_receipts"))
    date_change_resume=_date_change_safety_resume(run_root,saved,last)
    confirmed_result_resume = _confirmed_result_repeat_resume(saved)
    catalog_read_error_resume = _catalog_read_error_resume(saved, last)
    # A denied warning precedes input. A separate current receipt means an
    # unmerged input attempt, so retain that checkpoint for existing review
    # instead of clearing it and borrowing an older entry confirmation.
    normal_resume = (saved["status"] == "stopped" and (date_change_resume or text_transition_resume or fan_route_resume or fixed_route_resume or loading_resource_stop or saved["stop_reason"] in {
        "max_steps_reached", "race_transition_no_progress_timeout", "no_progress_timeout", "gur_race:enter_not_allowed"}
        or (saved["stop_reason"] == "larc_adaptation_warning:confirmation_not_allowed"
            and not saved.get("current_input_receipts"))
        or (saved["stop_reason"] in {"race_confirm:confirm_not_allowed", "race_confirm:target_verification_required"}
            and last.get("performed") is False
            and not any(last.get(key) for key in ("tap_performed", "input_may_have_occurred", "input_receipts"))
            and not saved.get("current_input_receipts"))))
    race.fan_list_resume = _fan_shortfall_list_resume(saved, last)
    exchange_confirmation_resume = _stopped_exchange_confirmation_resume(saved, run_root)
    normal_resume = normal_resume or confirmed_result_resume or catalog_read_error_resume or race.fan_list_resume or exchange_confirmation_resume
    dialogue_owner = _dialogue_handoff_owner(run_root, saved) if fan_goal is None else None
    if not race.resume or not (normal_resume or entry_recovery or dialogue_owner is not None):
        return race.finish("race_checkpoint_requires_review")
    if dialogue_owner is not None:
        owner_args.verified_race_dialogue_handoff_owner = dialogue_owner["owner"]
    elif normal_resume and _fixed_race_entry_confirmed(saved.get("steps", [])):
        # A resumed post-race segment may itself exhaust its step budget.
        # Keep its existing owner; the exact session comparison below still
        # rejects any intervening page ownership change.
        owner_args.verified_race_dialogue_handoff_owner = saved["owner_before"]
    race.owner = _load_race_owner_session(owner_args)
    if race.owner.to_dict() != (dialogue_owner["owner"] if dialogue_owner is not None else saved["owner_before"]):
        return race.finish("race_checkpoint_owner_changed")
    if dialogue_owner is not None:
        report["dialogue_handoff_resume"] = dialogue_owner
    if date_change_resume:report['date_change_safety_resume']=True
    if catalog_read_error_resume:report['goal_catalog_read_error_resume']=True
    state = dict(saved["session"])
    for field in ("planned_race_ids", "race_list_scan_viewports", "count_resume_preview_title", "count_resume_restart_title"):
        if state.get(field) is not None:
            state[field] = tuple(state[field])
    race.session = RaceRouteSession(**state)
    exchange_owner = _restore_larc_exchange_pending(race.session, saved.get("steps", []), run_root)
    if exchange_owner is not None:
        report["exchange_confirmation_resume"] = exchange_owner
    race.clock_usage_baseline = saved.get("clock_usage_baseline", _clock_usage([]))
    if entry_recovery:
        verified = _revalidate_exchange_entry(run_root, saved, race.session)
        if verified is None:
            return race.finish("race_entry_postcondition_revalidation_failed")
        report["entry_postcondition_revalidation"] = verified
    elif saved.get("entry_postcondition_revalidation"):
        report["entry_postcondition_revalidation"] = saved["entry_postcondition_revalidation"]
    report["step_reports"] = saved["steps"]
