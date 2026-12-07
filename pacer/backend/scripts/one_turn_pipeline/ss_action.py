"""Ss action for the one-turn UG parent pipeline."""
from __future__ import annotations

import json
import logging
from pathlib import Path

from core.auto_trainer.config import load_goal_config
from core.auto_trainer.larc_candidate_quality import (
    OCCLUSION_REASON, STAT_LABELS_ZH, assess_turn_primary_gain_occlusion, record_turn_primary_gain_occlusion,
)
from core.auto_trainer.pacer_storage import _io
from core.auto_trainer.parser_sidecar import build_training_options_sidecar
from core.auto_trainer.pipeline_timing import timed_call
from core.auto_trainer.training_page_observation import build_training_page_observation
from .artifacts import _atomic_write_json, _record_state_context_paths, _sha256_file
from .capture import (
    _can_refresh_candidate_capture,
    _capture_context_path,
    _refresh_candidate_capture,
    _restore_refreshed_context,
)
from .ss_comparison import (
    _latest_ss_observation,
    _record_larc_ss_execution,
    _record_standalone_deadline_action,
    _run_larc_ss_comparison,
)
from .turn_state import PipelineTurn


def _collect_joint_choice(turn: PipelineTurn):
    args = turn.args
    capture_report = turn.capture_report
    execution_root = turn.execution_root
    if turn.joint_collect:
        from dataclasses import replace
        from core.auto_trainer.capture_adapter import build_state_from_capture_artifacts
        state = turn.attribute_state or build_state_from_capture_artifacts(
            manifest_path=turn.manifest_path, execution_root=execution_root,
            actual_group_id=args.actual_group_id, training_options_path=turn.sidecar_path,
            training_page_observation_path=turn.training_page_observation_path, state_context=turn.state_context)
        turn.ss_report, ss_code = _run_larc_ss_comparison(
            args, turn.training_parser, capture_report, state, collect_only=True)
        context = dict(state.scenario_state)
        for stage in ("entry", "preview"):
            observation = _latest_ss_observation(turn.ss_report, stage, args)
            if observation is not None:
                context[f"larc_ss_{stage}"] = observation
        state = replace(state, scenario_state=context)
        safe_stop = turn.ss_report.get("stop_reason") in {
            "ready_larc_ss_preview", "ready_training_menu", "goal_deadline_unresolved"}
        consumed = any(step.get("result", {}).get("tap_performed") is True
            and step.get("result", {}).get("decision", {}).get("reason") == "larc_ss_confirm"
            for step in turn.ss_report.get("step_reports", []))
        accepted = ss_code == 0 and safe_stop and turn.ss_report.get("is_valid") is True and not consumed
        report = {"is_valid": accepted, "status": "joint_await_choice" if accepted else "joint_collection_stopped",
            "turn_consumed": consumed, "execution_authorized": False, "state": state.to_dict(),
            "stages": {"capture": capture_report, "sidecar": turn.sidecar_report,
                       "training_page_observation": turn.training_page_observation_report,
                       "state_context_provider": turn.provider_stage, "larc_ss": turn.ss_report}}
        _atomic_write_json(execution_root / "joint_collection.json", report)
        return report, 0 if report["is_valid"] else 2


def _compare_ss_action(turn: PipelineTurn):
    args = turn.args
    capture_report = turn.capture_report
    execution_root = turn.execution_root
    manifest_path = turn.manifest_path
    state_context = turn.state_context
    state_context_paths = turn.state_context_paths
    training_parser = turn.training_parser
    if getattr(args, "prefer_larc_ss", False):
        from core.auto_trainer.capture_adapter import build_state_from_capture_artifacts
        state = turn.attribute_state or build_state_from_capture_artifacts(
            manifest_path=manifest_path, execution_root=execution_root,
            actual_group_id=args.actual_group_id, training_options_path=turn.sidecar_path,
            training_page_observation_path=turn.training_page_observation_path, state_context=state_context,
        )
        changed = False
        if turn.larc_pre_action is not None:
            preparation = timed_call('growth_adaptation',turn.larc_pre_action,state)
            if preparation is not None and (not preparation.get("ok") or preparation.get("requires_recollection")):
                return {"is_valid": preparation.get("ok") is True,
                        "status": "larc_growth_recollect" if preparation.get("ok") else "larc_growth_stopped",
                        "stop_reason": preparation.get("reason") if not preparation.get("ok") else None,
                        "turn_consumed": False, "growth_adaptation": preparation,
                        "stages": {"capture": capture_report}}, 0 if preparation.get("ok") else 2
            if preparation is not None:
                from core.auto_trainer.larc_joint_career.binding import attach_preparation
                if attach_preparation(state, state_context, preparation, load_goal_config(args.goal_config)):
                    changed = True
            if preparation is not None and turn.attribute_session is not None:
                # The existing grid check may have learned this turn's balance
                # after the state was built. Share it with SS and local actions.
                from core.auto_trainer.larc_expedition_forecast import load_expedition_context
                expedition = load_expedition_context(turn.attribute_session, args.run_session_id, args.turn_index)
                if expedition and expedition != state_context["scenario_state"].get("larc_expedition_context"):
                    state.scenario_state["larc_expedition_context"] = expedition
                    state_context["scenario_state"]["larc_expedition_context"] = expedition
                    changed = True
        from core.auto_trainer.larc_candidate_quality import enabled as quality_enabled
        if not turn.deadline_ss_only and _can_refresh_candidate_capture(args) and quality_enabled():
            from core.auto_trainer.larc_candidate_quality import refresh_requests, row_diagnostics
            from core.auto_trainer.larc_opening import LarcOpeningStrategy
            quality_goal = load_goal_config(args.goal_config)
            local = LarcOpeningStrategy(quality_goal).evaluate(state)
            purchase = state.scenario_state.get('larc_last_training_purchase') or {}
            purchased_tab = (purchase.get('training_type') if purchase.get('turn') == state.turn else None)
            requests = refresh_requests(state, quality_goal, local.scored_candidates,
                                        purchased_training=purchased_tab, limit=2)
            if requests:
                refresh = _refresh_candidate_capture(args, capture_report, requests)
                capture_report.update(refresh)
                if not refresh.get('is_valid'):
                    return {'is_valid': False, 'status': 'larc_candidate_refresh_failed',
                            'turn_consumed': False, 'stages': {'capture': capture_report}}, 2
                # The newly committed group owns a separate context snapshot.
                # Preserve this invocation's enhancements in that generation,
                # leaving the prior capture's complete recovery scene intact.
                turn.state_context_snapshot_path = _capture_context_path(capture_report, execution_root)
                state_context_paths["snapshot_path"] = str(turn.state_context_snapshot_path)
                capture_report["state_context_snapshot_path"] = str(turn.state_context_snapshot_path)
                _restore_refreshed_context(manifest_path, turn.state_context_snapshot_path,
                    state_context, state_context_paths, condition_context=turn.condition_context)
                turn.sidecar_report = timed_call('candidate_refresh_parse', build_training_options_sidecar,
                    manifest_path=manifest_path, execution_root=execution_root,
                    actual_group_id=args.actual_group_id, output_path=turn.sidecar_path,
                    parser=training_parser, state_context=state_context, overwrite=True, pretty=args.pretty)
                turn.observation_reads.clear()
                turn.training_page_observation_report = timed_call('candidate_refresh_observation', build_training_page_observation,
                    manifest_path=manifest_path, execution_root=execution_root,
                    actual_group_id=args.actual_group_id, output_path=turn.training_page_observation_path,
                    reader=turn.remember_stats, growth_reader=turn.growth_reader,
                    main_menu_context=state_context, overwrite=True, pretty=args.pretty)
                if (not turn.sidecar_report.get('is_valid')
                        or not turn.training_page_observation_report.get('is_valid')
                        or not turn.training_page_observation_report.get('consensus_complete')):
                    return {'is_valid': False, 'status': 'larc_candidate_refresh_failed',
                            'turn_consumed': False, 'stages': {'capture': capture_report,
                                'sidecar': turn.sidecar_report, 'training_page_observation': turn.training_page_observation_report}}, 2
                state = build_state_from_capture_artifacts(
                    manifest_path=manifest_path, execution_root=execution_root,
                    actual_group_id=args.actual_group_id, training_options_path=turn.sidecar_path,
                    training_page_observation_path=turn.training_page_observation_path, state_context=state_context)
                diagnostic = capture_report['candidate_quality_refresh']
                diagnostic['requests'] = requests
                diagnostic['after'] = [row_diagnostics(candidate, current_stats=getattr(state, 'current_stats', None))
                                       for candidate in state.training_options
                                       if candidate.training_type in {r['training_type'] for r in requests}]
                refreshed_decision = LarcOpeningStrategy(quality_goal).evaluate(state)
                diagnostic['recomputed_selection'] = {'action': refreshed_decision.action,
                                                     'target': refreshed_decision.target}
                from core.auto_trainer.candidate_failure_archive import archive_pipeline_refresh_failures
                diagnostic['failure_evidence'] = archive_pipeline_refresh_failures(args, execution_root, diagnostic)
                _atomic_write_json(execution_root / 'candidate_quality_refresh.json', diagnostic)
                turn.attribute_state = state
        assessment = assess_turn_primary_gain_occlusion(state)
        session_dir = turn.attribute_session
        if session_dir is None and args.transition_session_json:
            session_dir = Path(args.transition_session_json).parent
        tracker = record_turn_primary_gain_occlusion(session_dir, args.run_session_id, args.turn_index, assessment)
        stages = {"capture": capture_report, "sidecar": turn.sidecar_report,
                  "training_page_observation": turn.training_page_observation_report,
                  "state_context_provider": turn.provider_stage}
        if tracker['suspected_attributes']:
            capture_report['primary_gain_occlusion'] = tracker
            if tracker['should_stop']:
                return {"is_valid": False, "status": OCCLUSION_REASON, "stop_reason": OCCLUSION_REASON,
                        "turn_consumed": False, "primary_gain_occlusion": tracker,
                        "operator_alert": tracker['alert_message'], "stages": stages}, 2
            labels = '、'.join(STAT_LABELS_ZH[key] for key in tracker['suspected_attributes'])
            logging.getLogger(__name__).warning("第 %s 回合未读出【%s】训练主增益，疑似被模拟器按键提示浮层遮挡。",
                                                args.turn_index, labels)
        turn.ss_report, ss_code = timed_call('ss_compare_and_execute',_run_larc_ss_comparison,args, training_parser, capture_report, state)
        stages['larc_ss'] = turn.ss_report
        if turn.ss_report.get('strategy18_plan') is not None:
            state_context['scenario_state']['larc_strategy18_plan'] = turn.ss_report['strategy18_plan']
            changed = True
        entry = _latest_ss_observation(turn.ss_report, "entry", args)
        if entry is not None and entry.get('ready_count', 5) < 5:
            # Canonical input for ordinary training and B197. Keep the old
            # first-year alias for compatibility, not as a separate observation.
            from core.auto_trainer.larc_year1_engine import NONFULL_ENTRY
            state_context['scenario_state']['larc_ss_entry'] = entry
            state_context['scenario_state'][NONFULL_ENTRY] = entry
            changed = True
        ss_steps = [row["result"] for row in turn.ss_report.get("step_reports", [])]
        consumed = any(row.get("tap_performed") is True and
                       row.get("decision", {}).get("reason") == "larc_ss_confirm" for row in ss_steps)
        if any(row.get("larc_ss_execution_receipt", {}).get("status") == "persistence_failed" for row in ss_steps):
            return {"is_valid": False, "status": "larc_ss_receipt_persistence_failed",
                    "turn_consumed": consumed, "stages": stages}, 2
        if consumed:
            if training_parser is not None:
                _record_larc_ss_execution(args, training_parser, ss_steps)
            for step in ss_steps:
                stored=step.get('larc_ss_execution_receipt')or{}
                if stored.get('status')=='persisted':
                    _record_standalone_deadline_action(args,'ss',stored.get('receipt')or{})
            return {"is_valid": True, "status": "larc_ss_executed", "stages": stages}, 0
        if turn.ss_report.get('stop_reason')=='full_ss_deadline_unresolved':
            return {'is_valid':True,'status':'full_ss_deadline_unresolved','turn_consumed':False,
                'ss_deadline':turn.ss_report.get('ss_deadline'),'stages':stages},0
        if turn.ss_report.get("stop_reason") == "goal_deadline_unresolved":
            return {"is_valid": True, "status": "goal_deadline_unresolved", "turn_consumed": False,
                    "goal_deadline": {"reason": "no_executable_ss", "supporter_goal": turn.larc_supporter_goal},
                    "stages": stages}, 0
        ready = turn.ss_report.get("stop_reason")
        declined_preview = ready == "ready_larc_ss_preview" and turn.ss_report.get("comparison", {}).get("selected") is False
        optional_deferred = turn.ss_report.get("ss_optional_deferred") is True
        navigation = any(row.get("tap_performed") is True for row in ss_steps)
        if (ss_code != 0 or turn.ss_report.get("is_valid") is not True
                or not (optional_deferred or declined_preview or (ready == "ready_training_menu" and not navigation))):
            return {"is_valid": False, "status": "larc_ss_handoff", "stages": stages}, 2
        if turn.deadline_ss_only:
            return {"is_valid": True, "status": "goal_deadline_unresolved", "turn_consumed": False,
                    "goal_deadline": {"reason": "no_executable_ss", "supporter_goal": turn.larc_supporter_goal},
                    "stages": stages}, 0
        if turn.larc_fan_ss_only:
            return {"is_valid": True, "status": "larc_fan_ss_not_selected", "turn_consumed": False,
                    "stages": stages}, 0
        # The ordinary executor already switches from the SS tab through a fresh
        # precheck/target check. No new back navigation or five-page capture.
        for stage in ("entry", "preview") if declined_preview else ("entry",):
            observation = _latest_ss_observation(turn.ss_report, stage, args)
            if observation is not None:
                state_context["scenario_state"][f"larc_ss_{stage}"] = observation
                changed = True
        if changed:
            _atomic_write_json(turn.state_context_snapshot_path, state_context)
            state_context_paths["snapshot_sha256"] = _sha256_file(turn.state_context_snapshot_path)
            _record_state_context_paths(manifest_path, state_context_paths)
            if (isinstance(turn.training_page_observation_report, dict)
                    and turn.training_page_observation_report.get("is_valid") is True
                    and turn.training_page_observation_report.get("consensus_complete") is True
                    and state_context.get("turn") == turn.training_page_observation_report.get("turn_index")
                    and turn.training_page_observation_path is not None):
                turn.training_page_observation_report["source_manifest_sha256"] = _sha256_file(manifest_path)
                serialized_obs = json.dumps(
                    turn.training_page_observation_report,
                    ensure_ascii=False,
                    indent=2 if args.pretty else None,
                    sort_keys=True,
                    allow_nan=False,
                )
                _io(turn.training_page_observation_path).write_text(serialized_obs + "\n", encoding="utf-8")
            else:
                cached_reads = iter(turn.observation_reads)

                def reuse_stats(image):
                    observed_image, result = next(cached_reads)
                    if observed_image.shape != image.shape:
                        raise ValueError("training_observation_source_changed")
                    return result

                prior_growth = {tab: data.get("growth_effect_model", {}) for tab, data in
                                turn.training_page_observation_report.get("tabs", {}).items()}
                turn.training_page_observation_report = timed_call('displayed_stats_rebind',build_training_page_observation,
                    manifest_path=manifest_path, execution_root=execution_root,
                    actual_group_id=args.actual_group_id,
                    output_path=turn.training_page_observation_path, reader=reuse_stats,
                    growth_reader=(lambda image, tab: prior_growth.get(tab, {})) if prior_growth else None,
                    main_menu_context=state_context,
                    overwrite=True, pretty=args.pretty,
                )
            if (turn.training_page_observation_report.get("is_valid") is not True
                    or turn.training_page_observation_report.get("consensus_complete") is not True):
                return {"is_valid": False, "status": "training_page_observation_failed",
                        "stages": {**stages, "training_page_observation": turn.training_page_observation_report}}, 2
