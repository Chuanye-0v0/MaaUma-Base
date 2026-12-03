"""Handoff for the L'Arc race route."""

import json
from pathlib import Path
from core.auto_trainer.route_handoff import is_route_handoff
from core.auto_trainer.route_transition_session import RouteTransitionSession
from core.frame_io import io_path
from scripts.ug_parent_supervised_run import _canonical_sha256
from .tactics import _file_sha256
from .transitions import _fixed_race_entry_confirmed


def _goal_achievement_terminal_text(visible_text: str) -> bool:
    compact = "".join(str(visible_text).split())
    if "目标达成" in compact:
        return True
    # RapidOCR occasionally misreads stylized gold '目标达成' as '自标达成' / '日标达成'.
    return ("标达成" in compact or "目标达" in compact) and any(
        anchor in compact for anchor in ("继续", "协助者积分", "粉丝")
    )


def _completed_live_result_handoff(run_root, saved):
    """A cold result can finish without its earlier race entry in this log."""
    stop_reason = saved.get('stop_reason')
    if (saved.get('status') != 'handed_off'
            or stop_reason not in HANDOFF_STOPS
            or saved.get('current_input_receipts')
            or any(value for key, value in saved.get('session', {}).items()
                   if (key.startswith('pending_') or key.endswith('_pending'))
                   and key != 'result_transition_pending')):
        return None
    result_pending = bool(saved.get('session', {}).get('result_transition_pending'))
    rows = saved.get('steps') or []
    if not rows:
        return None
    confirmed_result = False
    for row in rows:
        result = row.get('result', {}); decision = result.get('decision', {}); receipts = result.get('input_receipts') or []
        if (result.get('tap_outcome') in {'failed', 'unknown', 'pending'}
                or result.get('frame_safety', {}).get('dangerous')
                or result.get('frame_safety', {}).get('resource_terms')):
            return None
        if decision.get('action') == 'tap':
            tap = decision.get('tap', {}); sha = result.get('frame_safety', {}).get('source_image_sha256')
            expected = {
                'race_result_continue': 'race_result.continue',
                'larc_explanation_continue': 'safe_advance.larc_explanation_continue',
                'close_story_record_modal': 'safe_advance.announcement_close',
                'race_scene_start_or_continue': 'race_scene.start_or_continue',
                'skip_or_advance_race_scene': 'race_scene.skip_or_advance',
            }.get(decision.get('reason'))
            if (not expected or tap.get('coordinate_name') != expected or not sha
                    or result.get('performed') is not True or result.get('tap_performed') is not True
                    or not receipts or any(receipt.get('outcome') != 'confirmed'
                        or receipt.get('source_sha256') != sha
                        or receipt.get('source_path') != decision.get('evidence', {}).get('image')
                        or any(receipt.get(key) != tap.get(key) for key in ('x', 'y', 'scaled'))
                        for receipt in receipts)):
                return None
            confirmed_result |= decision['reason'] == 'race_result_continue'
        elif (decision.get('action') not in {'wait', 'stop', 'handoff'}
                or any(result.get(key) for key in ('tap_performed', 'input_may_have_occurred', 'input_receipts'))):
            return None
    try:
        last = rows[-1]['result']; source = Path(last['decision']['evidence']['image']).resolve(strict=True)
        is_goal_stop = stop_reason in {'goal_achievement_loading', 'goal_achievement_result'}
        last_decision = last.get('decision', {})
        terminal_ok = (
            last_decision.get('action') == 'stop'
            and _goal_achievement_terminal_text(last.get('frame_safety', {}).get('visible_text', ''))
            if is_goal_stop
            else (last_decision.get('action') == 'stop' or is_route_handoff(last_decision, reason=stop_reason))
        )
        if (not source.is_relative_to(run_root)
                or last.get('performed') is not False or last.get('reason') != stop_reason
                or not terminal_ok):
            return None
        report = json.loads(io_path(source.parent / 'report.json').read_text(encoding='utf-8'))
        handoff = json.loads(io_path(source.parent / 'owner_handoff.json').read_text(encoding='utf-8'))
        live_src = report.get('live_source') or {}
        live_overlay_proof = (
            live_src.get('owner') == 'race'
            and live_src.get('state') == 'race_result'
            and live_src.get('entered') is True
            and live_src.get('race_reason') == 'race_result_continue'
            and (live_src.get('current_result_proof') or {}).get('kind') == 'larc_rank_points_overlay'
        )
        live_scene_proof = (
            live_src.get('owner') == 'race'
            and live_src.get('state') == 'race_scene'
            and live_src.get('entered') is True
            and live_src.get('race_reason') in {
                'race_scene_start_or_continue',
                'skip_or_advance_race_scene',
                'race_scene_running',
            }
            and confirmed_result
            and not result_pending
        )
        if not live_overlay_proof and not live_scene_proof:
            if not is_goal_stop or not confirmed_result or result_pending:
                return None
        if (report.get('is_valid') is not True or report.get('live_takeover') is not True
                or live_src.get('entered') is not True
                or any(report.get(key) != saved.get(key) for key in ('run_session_id', 'device', 'turn_index', 'stop_reason'))
                or report.get('step_reports') != rows or handoff.get('before') != saved.get('owner_before')
                or handoff.get('report_sha256') != _canonical_sha256(report)
                or handoff.get('terminal_source_sha256') != last.get('frame_safety', {}).get('source_image_sha256')):
            return None
        return {
            'basis': 'completed_live_overlay_result' if live_overlay_proof else 'completed_scene_first_result',
            'report_path': str(source.parent / 'report.json'),
            'owner_handoff_path': str(source.parent / 'owner_handoff.json'),
        }
    except (OSError, ValueError, KeyError, TypeError, IndexError):
        return None


def _fresh_race_day_preflight(preflight, *, required_text=None):
    rows = preflight.get('step_reports') or []
    if not rows or any(any(row.get('result', {}).get(key) for key in
            ('tap_performed', 'input_may_have_occurred', 'input_receipts')) for row in rows):
        return False
    last = rows[-1].get('result', {}); decision = last.get('decision', {}); packet = last.get('frame_safety', {})
    visible = ''.join(packet.get('visible_text', '').split())
    return (last.get('performed') is False and last.get('reason') == 'race_day_main_menu'
        and is_route_handoff(decision, reason='race_day_main_menu')
        and decision.get('evidence', {}).get('larc_race_day', {}).get('verified') is True
        and packet.get('text_status') == 'ok' and not packet.get('dangerous') and not packet.get('resource_terms')
        and (required_text is None or required_text in visible))


def _fresh_exchange_preflight(preflight):
    return _fresh_race_day_preflight(preflight, required_text='凯旋门代表交流赛')


def _fresh_entry_preflight_safe(preflight, expected_stops):
    rows = preflight.get('step_reports') or []
    if not rows or any(any(row.get('result', {}).get(key) for key in
            ('tap_performed', 'input_may_have_occurred', 'input_receipts')) for row in rows):
        return False
    last = rows[-1].get('result', {}); packet = last.get('frame_safety', {})
    return (last.get('performed') is False and last.get('reason') in expected_stops
        and packet.get('text_status') == 'ok' and not packet.get('dangerous') and not packet.get('resource_terms'))


def _dialogue_handoff_owner(run_root, saved):
    """Resume the same entered race after its source-bound dialogue handoff."""
    if (saved.get("status") != "handed_off" or saved.get("stop_reason") != "post_race_dialogue"
            or not _fixed_race_entry_confirmed(saved.get("steps", []))):
        return None
    try:
        last = saved["steps"][-1]["result"]
        source = Path(last["decision"]["evidence"]["image"]).resolve(strict=True)
        if not source.is_relative_to(run_root):
            return None
        handoff = json.loads((source.parent / "owner_handoff.json").read_text(encoding="utf-8"))
        report = json.loads((source.parent / "report.json").read_text(encoding="utf-8"))
        if (report.get("run_session_id") != saved["run_session_id"]
                or report.get("device") != saved["device"]
                or report.get("turn_index") != saved["turn_index"]
                or report.get("stop_reason") != "post_race_dialogue"
                or report.get("step_reports") != saved["steps"]
                or handoff.get("before") != saved["owner_before"]
                or handoff.get("report_sha256") != _canonical_sha256(report)
                or handoff.get("terminal_source_sha256") != _file_sha256(source)
                or last.get("performed") is not False
                or any(last.get(k) for k in ("tap_performed", "input_may_have_occurred", "input_receipts"))
                or saved.get("current_input_receipts")):
            return None
        owner = handoff["after"]
        current = RouteTransitionSession.load(run_root / "session/transition_session.json",
            expected_run_session_id=saved["run_session_id"]).to_dict()
        story_actions = {"event_choice.top", "event_choice.second", "event_choice.third",
            "event_choice.fourth", "event_choice.bottom", "event_choice.dialogue_next",
            "safe_advance.dialogue_box", "safe_advance.dialogue_next",
            "wait:loading", "wait:bottom_skip_double_enabled"}
        # The common route legitimately advances the pre-race story after our
        # handoff. Resume that same entered race from its CURRENT owner, not the
        # frozen pre-story snapshot. No entry input or ledger resync is needed.
        progressed = (current != owner and current["status"] == "tracking"
            and current["mismatch_state"] is None
            and current["current_state"] in {"dialogue", "event_choice", "loading"}
            and current["last_action_id"] in story_actions
            and current["action_source_sha256"] is not None
            and current["transition_version"] > owner["transition_version"])
        return {"owner": current if progressed else owner,
                "story_progressed": progressed,
                "handoff_path": str(source.parent / "owner_handoff.json"),
                "report_path": str(source.parent / "report.json"), "report_sha256": handoff["report_sha256"]}
    except (OSError, ValueError, KeyError, TypeError):
        return None


HANDOFF_STOPS = {"post_race_dialogue", "event_choice", "ready_main_menu", "ready_training_menu",
                 "goal_achievement_loading", "goal_achievement_result"}
