"""Bounded, guarded navigation and execution of one observed Mei outing."""
from __future__ import annotations

from dataclasses import asdict
import hashlib
import math
from pathlib import Path
import time

import cv2

from core.auto_trainer.executor import validate_training_execution_gate
from core.auto_trainer.frame_safety import FrameSafetyAnalyzer, FormalActionSafetyGate
from core.auto_trainer.larc_friend_outing import CHARACTER, domestic_period, verified_source
from core.auto_trainer.larc_outing_session import MeiOutingSession
from core.auto_trainer.main_menu_state_provider import provide_main_menu_state
from core.auto_trainer.route_transition_session import RouteTransitionSession, POST_ACTION_ROUTE_SUCCESSORS
from core.coordinates import CoordinateConfig
from core.larc_outing_reader import MeiOutingReader
from core.training_menu_precheck import TrainingMenuPrechecker
from core.execution_frames import ExecutionFrames

from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.larc_outing_route_parts.chooser import handle_chooser as _handle_chooser
from core.auto_trainer.larc_outing_route_parts.home import open_from_home as _open_from_home
from core.auto_trainer.larc_outing_route_parts.operation import OutingOperation as _OutingOperation

_hooks = _ModuleHooks(globals())

MEI_OUTING_LOADING_EXTRA_WAITS = 20
MEI_OUTING_LOADING_WAIT_SECONDS = 0.6


def menu_identity(state):
    return {key: state.get(key) for key in ("current_stats", "remaining_turns", "target_text", "vitality")} | {
        "period": state.get("scenario_state", {}).get("larc_period", {}).get("value"),
        "mood": state.get("scenario_state", {}).get("mood"),
        **{key: state[key] for key in ('run_session_id','device','character_id','trainee_id',
            'career_id','career_epoch','consumption_epoch') if state.get(key) is not None}}


def menu_identity_conflicts(expected, observed):
    """A stale optional quote cannot override a known career/device conflict."""
    return (isinstance(expected,dict) and isinstance(observed,dict) and any(
        expected.get(key) is not None and observed.get(key) is not None
        and expected[key] != observed[key] for key in ('run_session_id','device','character_id',
            'trainee_id','career_id','career_epoch','consumption_epoch')))


def menu_information_matches(expected, observed):
    """Keep known facts exact; tolerate one percentage point of vitality-bar jitter."""
    if expected is None:return True
    if isinstance(expected,dict):
        if not isinstance(observed,dict):return False
        for key,value in expected.items():
            actual=observed.get(key)
            if key=='vitality' and type(value) in {int,float}:
                if (type(actual) not in {int,float} or not 0<=value<=100
                        or not 0<=actual<=100 or abs(value-actual)>1.0):
                    return False
            elif not menu_information_matches(value,actual):
                return False
        return True
    return expected==observed


def same_career_position(expected, observed):
    """Cancel-only navigation must return to the observed original turn."""
    return (isinstance(expected,dict) and isinstance(observed,dict)
        and type(expected.get('remaining_turns')) is int
        and expected['remaining_turns']==observed.get('remaining_turns')
        and isinstance(expected.get('period'),dict) and bool(expected['period'])
        and expected['period']==observed.get('period'))


def friend_badge_available(hint):
    """The current red/pink friend marker proves chooser entry, not identity."""
    return (isinstance(hint,dict) and hint.get('status')=='accepted'
        and hint.get('available') is True)


def menu_information_diff(expected, observed):
    """Small game-state diagnostics; no raw target text, paths or user settings."""
    def groups(menu):
        menu = menu if isinstance(menu, dict) else {}
        stats = menu.get('current_stats') or {}
        stats = stats if isinstance(stats, dict) else {}
        return {'stats': {key: stats.get(key) for key in ('speed','stamina','power','guts','wisdom')},
            'skill_pt': stats.get('skill_pt'), **{key: menu.get(key) for key in
                ('remaining_turns','target_text','vitality','period','mood')}}
    def safe(value):
        if value is None or type(value) is bool or type(value) is int:
            return value
        if type(value) is float:
            return value if math.isfinite(value) else None
        if isinstance(value, dict):
            return {key: safe(value.get(key)) for key in (
                'speed','stamina','power','guts','wisdom','year_index','month','half','stage','pre_debut') if key in value}
        if isinstance(value,str) and value in {'first','second','junior','classic','senior','great','excellent','good','normal','bad','very_bad','poor','awful'}:
            return value
        if isinstance(value, str):
            return {'known': bool(value), 'length': len(value),
                'text_sha256': hashlib.sha256(value.encode('utf8')).hexdigest()[:16]}
        return {'status': 'invalid'}
    before, after = groups(expected), groups(observed)
    fields = {}
    for key, value in before.items():
        # Retain the same asymmetric unknown-value and vitality-jitter rules.
        matched = menu_information_matches({key:value}, {key:after[key]})
        def projected(item):
            if key == 'target_text' and isinstance(item,str):
                return {'known': bool(item), 'length': len(item),
                    'text_sha256': hashlib.sha256(item.encode('utf8')).hexdigest()[:16]}
            return safe(item)
        fields[key] = {'same': matched, 'expected': projected(value), 'observed': projected(after[key])}
    return {'changed_fields': [key for key, row in fields.items() if not row['same']], 'fields': fields}


def menu_recollection_allowed(report, session, *, pending_at_start=False, friend_navigation=False):
    """Only confirmed non-consuming navigation before any selection/pending."""
    if (pending_at_start or session.data['pending'] is not None or any(report.get(key) for key in
            ('performed','tap_performed','turn_consumed','input_may_have_occurred','input_receipts',
             'outing_receipt','selection_reserved','input_attempted','has_pending_operation','pending_operation'))
            or report.get('tap_outcome') in {'failed','unknown','pending'}):
        return False
    turn=(report.get('returned_source') or report.get('last_source') or {}).get('turn_index')
    if type(turn) is int and any(isinstance(row,dict)
            and row.get('run_session_id')==session.data['run_session_id']
            and type(row.get('turn_index')) is int and row['turn_index']>=turn
            for row in session.data.get('receipts',[])):
        return False  # An already recorded current action belongs to its recovery owner.
    allowed = {'mei_outing.back_to_menu', 'mei_outing.close_ss_info'}
    if friend_navigation:
        if not friend_badge_available(report.get('friend_badge_observation')):
            return False
        allowed.update({'mei_outing.open','mei_outing.cancel'})
    for step in report.get('steps', []):
        if (any(step.get(key) for key in ('input_may_have_occurred','input_receipts'))
                or step.get('tap_outcome') in {'failed','unknown','pending'}):
            return False
        if step.get('input_attempted') or step.get('tap_performed'):
            if (step.get('input_attempted') is not True
                    or step.get('decision', {}).get('reason') not in allowed
                    or step.get('tap_performed') is not True):
                return False
    return True


class MeiOutingRoute:
    def __init__(self, *, adb, reader=None, safety=None, gate=None, menu_reader=None,
                 training_prechecker=None, sleep_fn=time.sleep, control_driver=None):
        self.adb = adb
        self.reader = reader or MeiOutingReader()
        self.safety = safety or FrameSafetyAnalyzer()
        self.gate = gate or FormalActionSafetyGate()
        self.menu_reader = menu_reader or provide_main_menu_state
        self.training = training_prechecker or TrainingMenuPrechecker(scenario="larc")
        self.sleep = sleep_fn
        self.control = control_driver

    def run(self, *, run_id, turn, session_path, transition_path, output_dir,
            mode, execute_training_confirm, confirm_token, max_turns,
            candidate=None, expected_menu=None):
        report = {"schema_version": "larc_outing_route.v1", "performed": False,
            "tap_performed": False, "turn_consumed": False, "is_valid": False,
            "reason": "outing_not_started", "target": None, "steps": [], "tap_plan": [],
            "stage": "preflight", "last_source": None, "has_pending_operation": False}
        allowed, why = validate_training_execution_gate(mode=mode,
            execute_training_confirm=execute_training_confirm, confirm_token=confirm_token, max_turns=max_turns)
        if not allowed or mode != "live":
            return dict(report, reason=why)
        session = MeiOutingSession.load(session_path, run_id)
        pending_at_start = session.data["pending"] is not None
        report["has_pending_operation"] = pending_at_start
        report["inspection_only"] = candidate is None
        if candidate is not None and not session.data["unlocked"]:
            return dict(report, reason="mei_outing_unlock_unknown")
        if candidate is not None:
            evidence=session.data.get('source') or session.data.get('unlock_source')
            if not (verified_source(evidence,run_id=run_id,turn=turn)
                    or session.verified_historical_source(evidence,
                        run_root=Path(session_path).resolve().parent.parent,current_turn=turn)):
                return dict(report, reason="mei_outing_unlock_source_unverified")
        if candidate is not None and (not verified_source(candidate.get("source"), run_id=run_id, turn=turn)
                or candidate.get("completed") != session.data["completed"] or session.data["pending"] is not None):
            return dict(report, reason="mei_outing_candidate_stale")
        root = Path(output_dir)
        root.mkdir(parents=True, exist_ok=False)
        route = RouteTransitionSession.load(transition_path, expected_run_session_id=run_id)
        op = _OutingOperation(
            hooks=_hooks, router=self, run_id=run_id, turn=turn, root=root, frames=ExecutionFrames(self.adb),
            route=route, transition_path=transition_path, candidate=candidate, report=report, session=session,
            session_path=session_path, pending_at_start=pending_at_start)
        try:
            result = _open_from_home(op, expected_menu)
            if result is not None:
                return result
            result = _handle_chooser(op)
            if result is not None:
                return result
        except Exception as exc:
            report["error"] = f"{type(exc).__name__}:{exc}"
            if str(exc) in {'mei_outing_identity_changed','mei_outing_main_menu_changed',
                    'mei_outing_progress_disagrees','mei_outing_input_unconfirmed',
                    'mei_outing_inspection_changed_turn','mei_outing_interrupted_selection_unverified',
                    'mei_outing_replan_input_unverified'}:
                report['execution_reason']=str(exc)
            if not report["performed"]:
                report["reason"] = str(exc)
            # A successful tap is still counted if later persistence/routing fails.
            report["is_valid"] = False
            report["failure_source"] = report["last_source"]
        finally:
            report["has_pending_operation"] = op.session.data["pending"] is not None
            if op.session.data["pending"] is not None:
                report["pending_operation"] = {key:op.session.data["pending"].get(key)
                    for key in ("action_id","stage","turn_index","tap_performed")}
        return report
