"""Observe SS offers, compare them with training, and record their outcomes."""
from __future__ import annotations

from pathlib import Path
from core.auto_trainer.config import load_goal_config
from core.auto_trainer.larc_supporter_goal import deadline_larc_supporter_goal
from core.auto_trainer.pipeline_timing import timed_call
from .artifacts import _atomic_write_json, _sha256_file


def _run_larc_ss_comparison_owned(args, training_parser, capture_report, state, *, collect_only,resources):
    from dataclasses import replace
    from core.auto_trainer.larc_ss_choice import choose_larc_ss
    from scripts.ug_parent_safe_advance import parse_args as ss_args, run as run_ss

    goal = load_goal_config(args.goal_config)
    from core.auto_trainer.larc_strategy_params import unified_larc_enabled
    from core.auto_trainer.larc_ss_deadline import deadline_status
    from core.auto_trainer.larc_ss_deadline_execution import execution_context,register_bound_preview,requires_ss_observation
    roster = (training_parser.get_larc_roster(args.run_session_id)
              if training_parser is not None and training_parser.larc_roster_path is not None else None)
    history = roster.to_dict()["ss_executions"] if roster is not None else None
    root = Path(capture_report["output_root"])
    strategy18 = unified_larc_enabled(goal)
    shared_context = state.scenario_state
    cached_comparison = cached_preview_facts = None
    def record_comparison(preview):
        nonlocal cached_comparison, cached_preview_facts
        preceding_deadline_history=state.scenario_state.get('larc_ss_deadline_history')or{}
        if strategy18:
            # The original safe-advance roster binder verified this exact image.
            # Normalize its existing source spelling; do not invent a hash.
            source=(preview.get('participants_observation')or{}).get('source')or{}
            if not preview.get('source') and source.get('run_session_id')==args.run_session_id and source.get('turn_index')==args.turn_index:
                preview={**preview,'source':{**source,'path':source.get('absolute_path'),
                    'sha256':source.get('source_sha256')}}
        if strategy18 and cached_comparison is not None:
            # The executor independently validates the fresh confirming frame.
            # Re-reading a preview cannot rerank or consume the held SS twice.
            register_bound_preview(preview)
            if _strategy18_preview_facts(preview) != cached_preview_facts:
                plan = shared_context.get('larc_strategy18_plan')
                if isinstance(plan, dict):
                    shared_context['larc_strategy18_plan'] = {
                        **plan, 'active': False, 'reason': 'confirming_ss_offer_changed_original_flow_kept'}
                return {**cached_comparison, 'selected': False,
                        'planning': {**(cached_comparison.get('planning') or {}),
                                     'departure18': shared_context.get('larc_strategy18_plan')},
                        'reason': 'confirming_ss_offer_changed_original_flow_kept'}
            return cached_comparison
        if strategy18 and getattr(args, 'transition_session_json', None):
            from core.auto_trainer.larc_action_history import record_ss_offer, ss_cycle_history,ss_deadline_history
            try:
                session = Path(args.transition_session_json).parent
                record_ss_offer(session, args.run_session_id, args.turn_index, state, preview)
                state.scenario_state['larc_ss_cycle_history'] = ss_cycle_history(
                    session, args.run_session_id, args.turn_index)
                if strategy18:
                    projected=ss_deadline_history(session,args.run_session_id,args.turn_index)
                    # Saving today's first offer is not proof that yesterday's
                    # absent main-action prefix suddenly became complete.
                    if preceding_deadline_history.get('status')!='accepted':
                        projected={**projected,'status':'unknown',
                            'reason':preceding_deadline_history.get('reason','preceding_main_history_unavailable')}
                    state.scenario_state['larc_ss_deadline_history']=projected
            except (OSError, ValueError, TypeError, KeyError) as error:
                state.scenario_state['larc_strategy_history_note'] = type(error).__name__
        register_bound_preview(preview)
        if strategy18:
            state.scenario_state['_larc_strategy18_ss_comparison_pending'] = True
        try:
            decision=timed_call('ss_local_comparison',choose_larc_ss,state,goal,preview,ss_executions=history)
        finally:
            state.scenario_state.pop('_larc_strategy18_ss_comparison_pending', None)
        if strategy18 and not decision.get('year1_b197'):
            if requires_ss_observation(decision.get('ss_deadline') or {}):
                # The ordinary SS owner below resolves this deadline from the
                # current preview. A training/outing quote cannot change it.
                state.scenario_state.pop('larc_strategy18_plan', None)
                shared_context.pop('larc_strategy18_plan', None)
            else:
                decision = _apply_strategy18_ss_comparison(state, goal, preview, decision)
        from core.auto_trainer.larc_ai_runtime import apply_ss_ai
        local_choice = (decision.get('selected'), decision.get('local_action'), decision.get('local_target'))
        decision=apply_ss_ai(state,goal,preview,decision,
            require_primary_gain=getattr(args,'require_selected_primary_gain_reliable',False))
        if strategy18:
            if local_choice != (decision.get('selected'), decision.get('local_action'), decision.get('local_target')):
                plan = state.scenario_state.get('larc_strategy18_plan')
                if isinstance(plan, dict):
                    state.scenario_state['larc_strategy18_plan'] = {
                        **plan, 'active': False, 'reason': 'explicit_ai_or_user_choice_priority'}
                    decision = {**decision, 'planning': {**(decision.get('planning') or {}),
                        'departure18': state.scenario_state['larc_strategy18_plan']}}
            if 'larc_strategy18_plan' in state.scenario_state:
                shared_context['larc_strategy18_plan'] = state.scenario_state['larc_strategy18_plan']
            cached_comparison = decision
            cached_preview_facts = _strategy18_preview_facts(preview)
        _atomic_write_json(root/'ss_comparison_snapshot.json',{
            'schema_version':'larc_ss_comparison_snapshot.v1','state':state.to_dict(),
            'preview':preview,'ss_executions':history,'goal':goal.to_dict(),
            'decision':decision,'tap_or_purchase_authorized':False})
        return decision
    kwargs = ({"larc_member_roster": roster, "larc_member_roster_path": training_parser.larc_roster_path,
               "larc_observed_turn": args.turn_index} if roster is not None else {})
    kwargs["larc_supporter_goal"] = state.scenario_state.get("larc_supporter_goal")
    kwargs["larc_ss_preview_decider"] = (
        (lambda preview: {"selected": False, "reason": "joint_waiting_for_choice"}) if collect_only
        else record_comparison)
    from core.auto_trainer.larc_policy import training_balance_v2_enabled
    full_group_only = not collect_only and training_balance_v2_enabled(goal)
    unavailable = _scanned_ss_unavailable(capture_report, kwargs["larc_supporter_goal"],
        run_id=args.run_session_id,turn=args.turn_index,full_group_only=full_group_only)
    if unavailable is not None:
        return _report_unavailable_scan(
            args, state, goal, root, unavailable, kwargs["larc_supporter_goal"],
            strategy18=strategy18, collect_only=collect_only, full_group_only=full_group_only,
        )
    baseline = (kwargs["larc_ss_preview_decider"]({}) if collect_only else
                choose_larc_ss(state, goal, {}, ss_executions=history, preflight_only=True))
    if (not collect_only and baseline.get("status") != "eligible"
            and baseline.get("local_action") not in {"train", "rest", "outing"}
            and baseline.get("deadline_ss_only") is not True):
        report = {"is_valid": True, "stop_reason": "local_training_gate_stopped", "step_reports": [],
                  "comparison": baseline}
        _atomic_write_json(root / "larc_ss" / "report.json", report)
        return report, 0

    from core.execution_frames import ExecutionFrames
    from core.native_capture_adb import adb_for_capture
    supplied_adb=getattr(args,'_capture_adb',None)
    shared_frames=ExecutionFrames(supplied_adb or adb_for_capture(args.adb_port))
    if supplied_adb is None:resources.callback(shared_frames.close)

    def run_phase(name, *, preview_only):
        # First entry can include two tutorial pages before the preview.
        # The preview-only phase still cannot confirm/consume an SS action.
        argv = ["--mode", "live", "--scenario", "larc", "--max-steps", "6" if preview_only else "3",
                "--screenshot-dir", str(root / name), "--adb-port", str(args.adb_port),
                "--run-session-id", args.run_session_id,
                "--transition-session-json", args.transition_session_json,
                "--skip-session-json", args.skip_session_json,
                "--execute", "--confirm-token", "UG_PARENT_SAFE_ADVANCE_SANDBOX"]
        if not preview_only:
            argv.append("--allow-larc-ss")
        phase_args = ss_args(argv)
        phase_args._capture_adb=shared_frames
        if getattr(args, "_safety_analyzer", None) is not None:
            phase_args._safety_analyzer = args._safety_analyzer
        phase_kwargs = dict(kwargs)
        if preview_only and not collect_only:
            # The capture phase cannot confirm SS. Wait for its entry/roster
            # observations before running the expensive comparison once below.
            phase_kwargs["larc_ss_preview_decider"] = lambda preview: {
                "selected": False, "reason": "comparison_deferred_until_capture_complete"}
        with execution_context(state,goal):
            report, code = run_ss(phase_args, larc_ss_preview_only=preview_only, **phase_kwargs)
        _atomic_write_json(root / name / "report.json", report)
        return report, code

    report, code = run_phase("larc_ss_probe", preview_only=True)
    if collect_only:
        # Return immediately: never run the second (confirming) phase, regardless
        # of any existing automatic comparison or primary-action preference.
        return report, code
    if _optional_ss_observation_failure(report):
        pending=deadline_status(state,goal)
        if requires_ss_observation(pending):
            return _blocked_ss_deadline_report(pending,report),0
        # No SS turn was consumed. Drop only this optional candidate; the
        # ordinary executor still reads its current target/failure-risk UI.
        report = {**report, "is_valid": True, "ss_optional_deferred": True,
            "probe_stop_reason": report.get("stop_reason"),
            "stop_reason": "ss_observation_deferred",
            "comparison": {"selected": False, "reason": "ss_observation_unavailable"}}
        _atomic_write_json(root / "larc_ss" / "report.json", report)
        return report, 0
    if code == 0 and report.get("is_valid") is True and report.get("stop_reason") == "ready_larc_ss_preview":
        entry = _latest_ss_observation(report, "entry", args)
        preview = _latest_ss_observation(report, "preview", args)
        if entry is not None or preview is not None:
            context = dict(state.scenario_state)
            if entry is not None:
                context["larc_ss_entry"] = entry
            if preview is not None:
                context["larc_ss_preview"] = preview
            state = replace(state, scenario_state=context)
        # Score only after this capture has supplied all available evidence.
        # The confirming phase still reads and scores its own current preview.
        for step in reversed(report.get("step_reports", [])):
            ss = step.get("result", {}).get("decision", {}).get("evidence", {}).get("larc_ss", {})
            if ss.get("status") == "accepted" and ss.get("stage") == "preview":
                ss["comparison"] = kwargs["larc_ss_preview_decider"](preview or ss)
                break
    comparison = _last_ss_comparison(report)
    if (code == 0 and report.get("is_valid") is True
            and report.get("stop_reason") == "ready_larc_ss_preview"
            and comparison is not None and comparison.get("selected") is True):
        probe = report
        report, code = run_phase("larc_ss", preview_only=False)
        report = {**report, "probe": probe,
                  "step_reports": probe.get("step_reports", []) + report.get("step_reports", [])}
        comparison = _last_ss_comparison(report)
    if comparison is not None:
        report["comparison"] = comparison
        pending=comparison.get('ss_deadline')or{}
        if requires_ss_observation(pending)and comparison.get('selected')is not True:
            return _blocked_ss_deadline_report(pending,report),0
    report["training_baseline"] = baseline
    if _optional_ss_observation_failure(report):
        pending=deadline_status(state,goal)
        if requires_ss_observation(pending):
            return _blocked_ss_deadline_report(pending,report),0
        # The second, fresh preview may abstain too. The same no-consuming-
        # input rule applies here; do not strand the normal training branch.
        report = {**report, "is_valid": True, "ss_optional_deferred": True,
            "probe_stop_reason": report.get("stop_reason"),
            "stop_reason": "ss_observation_deferred",
            "comparison": {"selected": False, "reason": "ss_observation_unavailable"}}
        code = 0
    _atomic_write_json(root / "larc_ss" / "report.json", report)
    return report, code


def _report_unavailable_scan(
    args, state, goal, root, unavailable, supporter_goal, *, strategy18, collect_only, full_group_only,
):
    from core.auto_trainer.larc_ss_deadline import deadline_status
    from core.auto_trainer.larc_ss_deadline_execution import requires_ss_observation

    # This existing scan is a fresh explicit nonfull/locked observation,
    # not an unknown preview. It cannot authorize a small SS or invent five.
    count=unavailable.get('count')or{}
    scanned_count=count.get('count',0)
    nonfull_entry = _bound_nonfull_ss_entry(unavailable, state, args)
    if nonfull_entry is not None:
        state.scenario_state['larc_ss_entry'] = nonfull_entry
    if strategy18 and not collect_only:
        # A fresh explicit nonfull/locked scan owns a real no-SS pool.
        # An absent or failed preview never creates such an observation.
        accepted_source = (unavailable.get('availability') or {}).get('source') or {}
        source_path = unavailable.get('source_path') or accepted_source.get('path', accepted_source.get('absolute_path'))
        entry = nonfull_entry or {'status': 'accepted', 'stage': 'entry', 'ready_count': scanned_count,
            'source': {'run_session_id': args.run_session_id, 'turn_index': args.turn_index,
                       'path': source_path, 'sha256': accepted_source.get('sha256', accepted_source.get('source_sha256'))}}
        if nonfull_entry is None and source_path and Path(source_path).is_file():
            entry['source']['sha256'] = _sha256_file(Path(source_path))
        state.scenario_state['larc_ss_entry'] = entry
        _apply_strategy18_ss_comparison(state, goal, entry, {'selected': False})
    pending=deadline_status(state,goal,{'status':'accepted','stage':'entry','ready_count':scanned_count,
        'source':{'run_session_id':args.run_session_id,'turn_index':args.turn_index}})
    if not collect_only and requires_ss_observation(pending):
        return _blocked_ss_deadline_report(pending),0
    # No SS candidate exists: the ordinary decision stage below scores the
    # five training pages and recovery choices once. Do not run that same
    # expensive policy here just to discard it with an unavailable preview.
    report = {"is_valid": True, "stop_reason": "ready_training_menu", "step_reports": [],
              "scan_reuse": unavailable, "baseline_deferred_to_decision": not collect_only}
    if nonfull_entry is not None:
        report['current_nonfull_entry'] = nonfull_entry
    if full_group_only:
        report["comparison"] = {"selected": False, "reason": "wait_for_full_ss_group"}
        if deadline_larc_supporter_goal(supporter_goal):
            report["comparison"]["deadline_resolution"] = {
                "status": "unreachable", "reason": "no_full_group",
                "ready_count": (unavailable.get("count") or {}).get("count", 0),
                "points_if_all_win": None}
    _atomic_write_json(root / "larc_ss" / "report.json", report)
    return report, 0


def _bind_larc_strategy18_growth(args, state_context, provider_stage):
    """Bind the existing current-main AP producer; its frame differs from tabs."""
    from core.auto_trainer.larc_strategy_params import unified_larc_enabled
    if not unified_larc_enabled(load_goal_config(args.goal_config)):
        return False
    context = state_context.get('scenario_state') or {}
    growth = context.get('larc_growth_observation') or {}
    if (not isinstance(provider_stage, dict) or provider_stage.get('is_valid') is not True
            or state_context.get('turn') != args.turn_index
            or context.get('scenario') != 'larc' or growth.get('status') != 'accepted'
            or growth.get('turn_index') != args.turn_index
            or not growth.get('source_frame_sha256')
            or growth['source_frame_sha256'] != provider_stage.get('source_screenshot_sha256')):
        return False
    context['larc_growth_observation'] = {**growth, 'run_session_id': args.run_session_id,
        'source': {'run_session_id': args.run_session_id, 'turn_index': args.turn_index,
                   'sha256': growth['source_frame_sha256'],
                   'path': provider_stage.get('source_screenshot_path'),
                   'source_kind': 'accepted_main_menu_state_provider'}}
    return True


def _strategy18_preview_facts(preview):
    """Compare current offer contents independently of recapture image paths."""
    def participant_facts(row):
        result = {k: row.get(k) for k in ('slot', 'current_reward', 'win_guaranteed', 'member_ref')}
        identity = result['member_ref']
        if isinstance(identity, dict):
            # Re-observing the same member changes association diagnostics
            # (new/matched reason, confidence), not the offer's identity. Keep
            # the actual binding and acceptance fields in this projection.
            result['member_ref'] = {k: identity.get(k) for k in (
                'status', 'run_session_id', 'member_id', 'identity_scope')}
        return result
    def facts(value):
        if isinstance(value, dict):
            return {k: facts(v) for k, v in value.items()
                    if k not in {'source','comparison','planning','absolute_path','path','sha256','source_sha256'}}
        if isinstance(value, (list, tuple)):
            return [facts(v) for v in value]
        return value
    observation = preview.get('participants_observation') or {}
    return facts({k: preview.get(k) for k in ('status', 'stage', 'kind', 'ready_count', 'stats_gain')} | {
        'participants': [participant_facts(row) for row in observation.get('participants', [])],
        'win_rates': observation.get('win_rates'), 'win_rates_status': observation.get('win_rates_status')})


def _apply_strategy18_ss_comparison(state, goal, preview, comparison):
    """One joint choice at the accepted preview boundary, before any SS input."""
    from core.auto_trainer.larc_strategy_params import unified_larc_enabled
    from core.auto_trainer.larc_strategy_versions import (
        policy_version_for_revision, strategy_revision)
    if not unified_larc_enabled(goal):
        return comparison
    from core.auto_trainer import larc_departure_planner as production
    from core.auto_trainer.larc_opening import LarcOpeningStrategy
    baseline = timed_call('ss_joint_baseline', LarcOpeningStrategy(goal).evaluate_baseline, state) if production.in_scope(state, goal) else None
    report = timed_call('ss_joint_planning', production.evaluate, state, goal, baseline=baseline, ss_preview=preview, ss_comparison=comparison)
    comparison = {**comparison, 'policy_version': policy_version_for_revision(strategy_revision(goal))}
    bound = production.bind_plan(state, report)
    if 'larc_strategy18_plan' in bound.scenario_state:
        state.scenario_state['larc_strategy18_plan'] = bound.scenario_state['larc_strategy18_plan']
    planning = {**(comparison.get('planning') or {}), 'departure18': report}
    if not report.get('active'):
        return {**comparison, 'planning': planning}
    advice = report.get('advice') or {}
    action_id = advice.get('action_id') if isinstance(advice, dict) else advice
    if action_id == 'ss.full':
        return {**comparison, 'selected': True, 'reason': 'strategy18_joint_route', 'planning': planning}
    if isinstance(action_id, str) and action_id.startswith('train:'):
        action, target = 'train', action_id.split(':', 1)[1]
    elif action_id == 'rest.normal':
        action, target = 'rest', None
    elif isinstance(action_id, str) and action_id.startswith('outing.satake_mei.'):
        action, target = 'outing', 'satake_mei:' + action_id.rsplit('.', 1)[1]
    else:
        return {**comparison, 'planning': planning}
    return {**comparison, 'selected': False, 'reason': 'strategy18_joint_route',
        'local_action': action, 'local_target': target, 'training_candidates': baseline.scored_candidates,
        'planning': planning}


def _enable_ss_deadline_comparison(args, *, joint_collect=False):
    from core.auto_trainer.larc_strategy_params import unified_larc_enabled
    authorized_main=(getattr(args,'mode',None)=='live' and getattr(args,'capture_live',False)
        and getattr(args,'capture_execute',False) and getattr(args,'execute_training_confirm',False))
    if not joint_collect and authorized_main and unified_larc_enabled(load_goal_config(args.goal_config)):
        args.prefer_larc_ss=True


def _record_standalone_deadline_action(args,kind,receipt):
    # Autonomy commits its original receipt itself. An independent one-turn
    # caller needs the same history producer, after actual consumption only.
    if getattr(args,'_larc_history_owner',None)=='autonomous':return
    from core.auto_trainer.larc_strategy_params import unified_larc_enabled
    if not unified_larc_enabled(load_goal_config(args.goal_config)):return
    if not getattr(args,'transition_session_json',None):return
    from core.auto_trainer.larc_action_history import record_confirmed_action
    path=Path(args.output_root)/'ss_deadline_action_receipt.json'
    _atomic_write_json(path,receipt)
    record_confirmed_action(Path(args.transition_session_json).parent,
        args.run_session_id,args.turn_index,kind,path)


def _record_standalone_deadline_execution(args,execution):
    if execution.get('performed')is not True:return
    kind={'executed':'train','executed_rest_confirmed':'rest',
        'executed_normal_outing':'outing','executed_mei_outing':'outing'}.get(execution.get('reason'))
    if kind:_record_standalone_deadline_action(args,kind,execution)


def _blocked_ss_deadline_report(deadline,report=None):
    return {**(report or {}),'is_valid':True,'stop_reason':'full_ss_deadline_unresolved',
        'turn_consumed':False,'ss_optional_deferred':False,'ss_deadline':deadline,
        'comparison':{'selected':False,'reason':'user_full_group_ss_deadline_blocked',
            'local_action':'stop','local_target':None,'ss_deadline':deadline}}


def _scanned_ss_unavailable(capture_report, supporter_goal, *, run_id=None,turn=None,full_group_only=False):
    """Use this turn's last training frame; unknown evidence keeps the probe."""
    from core.auto_trainer.larc_ss_count import read_larc_ss_count
    from core.auto_trainer.larc_supporter_goal import deadline_larc_supporter_goal
    from core.training_menu_precheck import TrainingMenuPrechecker
    import cv2

    information=capture_report.get('larc_ss_information') or {}
    availability=information.get('ss_availability') or {}
    source=availability.get('source') or {}
    if (run_id is not None and turn is not None and information.get('status')=='completed'
            and information.get('reason')=='ss_not_unlocked' and information.get('returned_to_training') is True
            and information.get('turn_consumed') is False and availability.get('status')=='locked'
            and source.get('run_session_id')==run_id and source.get('turn_index')==turn):
        return {'source':'current_information_entry','availability':availability,'reason':'ss_not_unlocked'}

    raw_dir = capture_report.get("raw_720_dir")
    if not raw_dir or capture_report.get("is_valid") is not True:
        return None
    path = Path(raw_dir) / "wisdom.png"
    if not path.is_file():
        return None
    check = TrainingMenuPrechecker(scenario="larc").check(path)
    if not check.accepted or check.selected_tab != "wisdom":
        return None
    image = cv2.imread(str(path))
    count = read_larc_ss_count(image, stage="entry")
    # Balanced policies retain partial groups; the current count can avoid an
    # unnecessary preview. Historical and explicit trial policies keep theirs.
    minimum = 5 if full_group_only else 1 if deadline_larc_supporter_goal(supporter_goal) else 3
    if count["status"] == "accepted" and count["count"] < minimum:
        return {"source_path": str(path), "count": count, "preview_minimum": minimum}
    return None


def _bound_nonfull_ss_entry(unavailable, state, args):
    """One already-read current count, without another screenshot or SS action."""
    count = unavailable.get("count") or {}
    value = count.get("count")
    path = unavailable.get("source_path")
    if (count.get("status") != "accepted" or type(value) is not int
            or not 0 <= value < 5 or not path):
        return None
    for option in state.training_options:
        capture = (option.raw_data or {}).get("capture") or {}
        if (capture.get("absolute_path") == str(path)
                and capture.get("run_session_id") == args.run_session_id
                and capture.get("turn_index") == args.turn_index
                and capture.get("sha256")):
            return {"status": "accepted", "stage": "entry", "ready_count": value,
                    "source": {"run_session_id": args.run_session_id,
                               "turn_index": args.turn_index, "path": str(path),
                               "sha256": capture["sha256"]}}
    return None


def _run_larc_ss_comparison(args, training_parser, capture_report, state, *, collect_only=False):
    from contextlib import ExitStack
    with ExitStack() as resources:
        report, code = _run_larc_ss_comparison_owned(args,training_parser,capture_report,state,
            collect_only=collect_only,resources=resources)
    plan = state.scenario_state.get('larc_strategy18_plan')
    if plan is not None:
        report['strategy18_plan'] = plan
    return report, code


def _optional_ss_observation_failure(report):
    """A failed optional read is not failure of the entire career."""
    reason = str(report.get("stop_reason", "")).lower()
    if reason in {"ready_larc_ss_preview", "ready_training_menu", "goal_deadline_unresolved"}:
        return False
    if not (reason.startswith(("larc_ss_", "career_goal_")) or reason in {
            "route_state_out_of_scope", "route_action_out_of_scope", "transition_contract_missing",
            "common_career_page_unrecognized", "bottom_skip_state_unconfirmed", "max_steps_reached"}):
        return False
    if any(word in reason for word in ("run_session", "run_mismatch", "device", "receipt", "source_sha")):
        return False
    for row in report.get("step_reports", []):
        result = row.get("result", {})
        decision = result.get("decision", {})
        tap = decision.get("tap") if isinstance(decision.get("tap"), dict) else {}
        if (result.get("input_may_have_occurred") or result.get("tap_outcome") in {"unknown", "failed", "pending"}
                or decision.get("reason") == "larc_ss_confirm"
                or tap.get("coordinate_name") == "safe_advance.larc_ss_confirm"
                or result.get("frame_safety", {}).get("dangerous")
                or decision.get("evidence", {}).get("screen_text", {}).get("dangerous")):
            return False
    return True


def _last_ss_comparison(report):
    for step in reversed(report.get("step_reports", [])):
        ss = step.get("result", {}).get("decision", {}).get("evidence", {}).get("larc_ss", {})
        if isinstance(ss.get("comparison"), dict):
            return ss["comparison"]
    return None


def _latest_ss_observation(report, stage, args):
    for step in reversed(report.get("step_reports", [])):
        result = step.get("result", {})
        observation = result.get("decision", {}).get("evidence", {}).get("larc_ss", {})
        if (observation.get("status") != "accepted" or observation.get("stage") != stage
                or type(observation.get("ready_count")) is not int
                or not 0 <= observation["ready_count"] <= 5):
            continue
        path = step.get("screenshot_path")
        sha = result.get("frame_safety", {}).get("source_image_sha256")
        if isinstance(path, str) and path and isinstance(sha, str) and sha:
            return {**observation, "source": {"run_session_id": args.run_session_id,
                    "turn_index": args.turn_index, "path": path, "sha256": sha}}
        break
    if stage == "entry":
        entry = report.get("current_nonfull_entry") or {}
        source = entry.get("source") or {}
        value = entry.get("ready_count")
        if (entry.get("status") == "accepted" and entry.get("stage") == "entry"
                and type(value) is int and 0 <= value < 5
                and source.get("run_session_id") == args.run_session_id
                and source.get("turn_index") == args.turn_index
                and source.get("path") and source.get("sha256")):
            return entry
    return None


def _is_larc_overseas_expedition_period(args) -> bool:
    provider = getattr(args, "_main_menu_provider_report", None)
    if not isinstance(provider, dict):
        return False
    lp = provider.get("larc_period")
    if not isinstance(lp, dict):
        lp = ((provider.get("state_context") or {}).get("scenario_state") or {}).get("larc_period")
    if not isinstance(lp, dict):
        return False
    if "status" in lp and lp.get("status") != "verified":
        return False
    val = lp.get("value") if isinstance(lp.get("value"), dict) else lp
    year_index = val.get("year_index")
    month = val.get("month")
    return year_index in (2, 3) and month in (7, 8, 9)


def _collect_larc_ss_information(args, training_parser, capture_report):
    from core.native_capture_adb import adb_for_capture
    from core.auto_trainer.larc_ss_information_probe import LarcSSInformationProbe, PROBE_CONFIRM_TOKEN

    roster = training_parser.get_larc_roster(args.run_session_id)
    initialize_only = (getattr(args, "initialize_larc_reward_cycles", False)
                       and not args.collect_larc_ss_information)
    if initialize_only and roster.reward_cycles_initialized:
        return {"status": "cached", "reason": "reward_cycle_initialization_already_attempted"}
    if not roster.needs_ss_information:
        return {"status": "cached", "reason": "no_observed_ss_execution_since_scan"}
    if _is_larc_overseas_expedition_period(args):
        # Overseas expedition replaces the training-screen SS information button
        # with overseas adaptation points and disables SS matches. Defer cycle
        # initialization until back in Japan without failing mid-career takeover.
        return {
            "status": "optional_unavailable",
            "reason": "overseas_expedition_no_ss_information",
            "returned_to_training": True,
            "turn_consumed": False,
            "turn_consuming_action_executed": False,
        }
    result = LarcSSInformationProbe(adb=adb_for_capture(args.adb_port)).run(
        run_session_id=args.run_session_id, turn_index=args.turn_index,
        roster=roster, roster_path=training_parser.larc_roster_path,
        transition_session_path=args.transition_session_json,
        output_dir=Path(capture_report["output_root"]) / "ss_information",
        execute=True, confirm_token=PROBE_CONFIRM_TOKEN,
    )
    safely_returned = (result.get("returned_to_training") is True
                       and result.get("turn_consumed") is False
                       and result.get("turn_consuming_action_executed") is False)
    reason = result.get("reason")
    # A verified locked SS button completes the availability check only.
    if initialize_only and safely_returned and reason not in {
            "ss_not_unlocked", "information_open_deferred", "overseas_expedition_no_ss_information"}:
        if reason == "scroll_coverage_incomplete" and result.get("status") != "completed":
            result = {**result, **roster.record_cycle_initialization_incomplete()}
        else:
            roster.mark_cycle_initialization_attempted()
        roster.save(training_parser.larc_roster_path)
    if safely_returned and result["status"] != "completed":
        # Reward-cycle information improves ranking but is not needed to keep
        # playing. Retain the original scan result and unknown/stale rewards;
        # the ordinary training/SS preview still supplies actionable state.
        # A verified same-turn return permits continuation, not a fake scan.
        return {**result, "probe_status": result["status"], "status": "optional_unavailable"}
    return result


def _record_larc_ss_execution(args, training_parser, steps):
    for step in steps:
        decision = step.get("decision", {})
        if step.get("tap_performed") is True and decision.get("reason") == "larc_ss_confirm":
            training_parser.record_larc_ss_execution({
                "run_session_id": args.run_session_id, "turn_index": args.turn_index,
                "action_id": decision.get("tap", {}).get("coordinate_name"),
                "tap_performed": True,
                "source_sha256": step.get("frame_safety", {}).get("source_image_sha256"),
            })
