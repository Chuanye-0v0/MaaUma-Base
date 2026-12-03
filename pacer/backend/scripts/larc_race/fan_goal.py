"""Fan goal for the L'Arc race route."""

from pathlib import Path
from core.auto_trainer.race_route import RaceRoutePlanner, RaceRoutePolicy
from core.auto_trainer.route_handoff import is_route_handoff
from core.auto_trainer.route_transition_session import RouteTransitionSession
from scripts.ug_parent_supervised_run import _canonical_sha256, _load_race_owner_session
from .tactics import _file_sha256
from .transitions import _fixed_race_entry_confirmed


def _record_fan_list_home_observation(args, report, before, run_root):
    """The player may already have left an old denied list before updating."""
    last = report["step_reports"][-1]["result"]
    decision, packet, verdict = (last.get(k, {}) for k in ("decision", "frame_safety", "safety_verdict"))
    source = Path(str(decision.get("evidence", {}).get("image", ""))).resolve(strict=True)
    sha = _file_sha256(source)
    if (report.get("performed_steps") != 0 or report.get("stop_reason") != "ready_main_menu"
            or not source.is_relative_to(run_root) or last.get("performed") is not False
            or not is_route_handoff(decision, reason="ready_main_menu")
            or decision.get("tap") or any(last.get(k) for k in ("tap_performed", "input_may_have_occurred", "input_receipts"))
            or packet.get("source_image_sha256") != sha or packet.get("dangerous") is True
            or verdict.get("allowed") is not True or verdict.get("reason") != "non_executing_decision"
            or verdict.get("action_id") is not None or verdict.get("source_image_sha256") != sha
            or _load_race_owner_session(args).to_dict() != before.to_dict()):
        raise ValueError("fan_list_home_observation_invalid")
    from copy import deepcopy
    after = deepcopy(before)
    after.observe("main_menu", source_sha256=sha, resync=True)
    path = run_root / "session/transition_session.json"
    after.save(path)
    persisted = RouteTransitionSession.load(path, expected_run_session_id=run_root.name)
    return {"before": before.to_dict(), "after": persisted.to_dict(),
        "report_sha256": _canonical_sha256(report), "terminal_source_sha256": sha,
        "observation_handoff": {"kind": "unsubmitted_fan_list_already_returned", "new_tap": False}}


def _catalog_read_error_resume(saved, last):
    """This exact planner read error precedes input; finish the entered race."""
    if (saved.get("status") != "blocked" or saved.get("stop_reason") != "race_executor_error"
            or last.get("reason") != "race_executor_error" or last.get("performed") is not False
            or last.get("error") != "CareerGoalPerceptionError:goal_catalog_invalid"
            or saved.get("current_input_receipts") or last.get("decision", {}).get("tap")
            or any(last.get(k) for k in ("tap_performed", "input_may_have_occurred", "input_receipts"))
            or not _fixed_race_entry_confirmed(saved.get("steps", []))):
        return False
    # A catalog repair is not proof that any uncertain earlier input committed.
    return all(row.get("result", {}).get("tap_outcome") not in {"failed", "unknown", "pending"}
               and all(receipt.get("outcome") == "confirmed"
                       for receipt in row.get("result", {}).get("input_receipts", []))
               for row in saved.get("steps", []))


def _date_change_safety_resume(run_root,saved,last):
    """Recover only the recorded exact date notice denied before any input."""
    if (saved.get('status')!='stopped' or saved.get('stop_reason')!='action_safety_gate'
            or last.get('reason')!='action_safety_gate' or last.get('performed') is not False
            or saved.get('current_input_receipts')
            or any(last.get(key) for key in ('tap_performed','input_may_have_occurred','input_receipts'))
            or not _fixed_race_entry_confirmed(saved.get('steps',[]))):return False
    packet=last.get('frame_safety',{});verdict=last.get('safety_verdict',{});decision=last.get('decision',{})
    text=str(packet.get('visible_text',''));source=decision.get('evidence',{}).get('image')
    if (''.join(text.split())!='日期变化日期发生了变化确定' or packet.get('text_status')!='ok'
            or packet.get('dangerous') or packet.get('resource_terms')
            or verdict.get('allowed') is not False or verdict.get('reason')!='generic_action_semantics_required'
            or decision.get('action')!='tap' or decision.get('reason')!='confirm_safe_modal'
            or decision.get('tap',{}).get('coordinate_name')!='safe_advance.safe_confirm'
            or verdict.get('action_id')!='safe_advance.safe_confirm' or not source):return False
    path=Path(source).resolve()
    if not path.is_relative_to(Path(run_root).resolve()) or not path.is_file():return False
    sha=_file_sha256(path)
    if packet.get('source_image_sha256')!=sha or verdict.get('source_image_sha256')!=sha:return False
    replay=RaceRoutePlanner().plan(path,policy=RaceRoutePolicy(scenario='larc',allow_confirm_race=True,visible_text=text))
    return (replay.get('reason')=='larc_date_change_confirm'
        and replay.get('tap',{}).get('coordinate_name')=='safe_advance.date_change_confirm')


class _FanReceiptPlanner(RaceRoutePlanner):
    """Keep the original planner decision for the input receipt, even on later errors."""
    def __init__(self, goal):
        super().__init__()
        self.goal, self.last_decision = goal, None

    def plan(self, *args, **kwargs):
        decision = super().plan(*args, **kwargs)
        evidence = decision.get("evidence", {})
        proof = (evidence.get("fan_goal_shortfall_candidate")
                 or evidence.get("fan_goal_shortfall_selected_verification"))
        if (decision.get("reason") == "enter_race_from_race_day"
                or isinstance(proof, dict) and proof.get("fan_shortfall") != self.goal["remaining_fans"]):
            decision = self._stop("fan_goal_current_candidate_mismatch", evidence=evidence)
        self.last_decision = decision
        return decision


def _fan_receipt_from_input(run_root, device, goal, step, decision, receipt):
    """Only an actual successful selected-fan-race confirmation consumes a turn."""
    try:
        proof = decision["evidence"]["fan_goal_shortfall_selected_verification"]
        tap = decision["tap"]
        path = Path(receipt["source_path"]).resolve(strict=True)
        sha = _file_sha256(path)
        if (receipt.get("outcome") != "confirmed" or not path.is_relative_to(run_root)
                or Path(decision["evidence"]["image"]).resolve() != path
                or receipt.get("source_sha256") != sha
                or decision.get("action") != "tap"
                or decision.get("reason") != "confirm_fan_goal_shortfall_selected_race"
                or decision.get("consume_fan_goal_shortfall_selected_verification") is not True
                or tap.get("coordinate_name") != "race_confirm.fan_goal_shortfall_selected"
                or any(receipt.get(k) != tap.get(k) for k in ("x", "y", "scaled"))
                or proof.get("source") != "race_list.fan_goal_shortfall_selected_card"
                or proof.get("action_id") != "race_list.fan_goal_shortfall_selected_entry"
                or proof.get("single_use") is not True
                or proof.get("confirmation_source") != "race_detail_confirm.foreground_positioned_ocr"
                or proof.get("grade") not in {"G1", "G2", "G3"}
                or proof.get("fan_shortfall") != goal["remaining_fans"]
                or type(proof.get("fan_reward")) is not int or proof["fan_reward"] < goal["remaining_fans"]
                or proof.get("gold_star_surface_distance_evidence") not in
                    [["草地", d] for d in ("短距离", "英里", "中距离", "长距离")]):
            return None
        return {"schema_version": "larc_fan_race_receipt.v1", "run_session_id": run_root.name,
                "device": device, "turn_index": goal["source"]["turn_index"], "performed": True,
                "reason": "fan_shortfall_entry_consumed", "source_path": str(path), "source_sha256": sha,
                "confirmation_step": step, "decision": decision, "input_receipt": dict(receipt)}
    except (OSError, ValueError, KeyError, TypeError):
        return None
