"""Adaptation for the L'Arc race route."""

import json
import re
from pathlib import Path
from core.auto_trainer.config import load_goal_config
from core.auto_trainer.larc_adaptation import LarcAdaptationSession
from core.auto_trainer.race_route import RaceRoutePlanner, RaceRouteSession
from scripts.larc_autonomy_adaptation import _verified_ready_reason
from .tactics import _file_sha256
from .transitions import _is_niel_warning_context


def _niel_hazard_count_from_ready(text, session, reason):
    """Use verified returned levels. Readable contradictory details still veto."""
    from core.auto_trainer.larc_adaptation import phase_required_levels
    from core.auto_trainer.larc_language_deferral import unresolved_hazards_within

    names = ("不习惯的草地", "未知赛道", "时差疲劳", "海外饮食", "语言不通")
    if reason == "larc_adaptation_already_ready":
        # The existing return verifier compares the full observed level list
        # to the plan targets when the zero-cost plan changed no levels.
        levels = session.plan["targets"]
        if levels != session.plan["baseline_levels"]:
            return None
    else:
        levels = session.receipt["levels"]
    if len(levels) < len(names) or any(type(level) is not int for level in levels[:len(names)]):
        return None
    required = phase_required_levels(session.phase)
    unresolved = {name for slot, name in enumerate(names) if levels[slot] < 2}
    if any(names[slot] in unresolved for slot in required):
        return None
    count = len(names) - len(unresolved)
    headers = re.findall(r"已攻克的难关(\d+)/(\d+)", "".join(text.split()))
    if any((int(cleared), int(total)) != (count, len(names)) for cleared, total in headers):
        return None
    for line in text.splitlines():
        line = "".join(line.split())
        named = [name for name in names if name in line]
        if len(named) == 1 and ("未克服" in line) != ("已克服" in line):
            if ("未克服" in line) != (named[0] in unresolved):
                return None
    if (unresolved_hazards_within(text, names)
            and not unresolved_hazards_within(text, unresolved)):
        return None
    return count


def _adaptation_reentry_evidence(run_root, saved, report_path, device, turn):
    """Bind an explicit new entry segment to the completed purchase, retaining history."""
    try:
        last = saved["steps"][-1]["result"]
        text = "".join(str(last.get("frame_safety", {}).get("visible_text", "")).split())
        idle_disconnect = (saved.get("stop_reason") == "connection_conflict"
            and saved.get("adaptation_reentry", {}).get("readiness_report_path") == str(Path(report_path).resolve())
            and len(saved["steps"]) == 2 and saved["steps"][0]["result"].get("reason") == "enter_race_from_race_day"
            and all(term in text for term in ("连接已断开", "长时间内未进行操作", "与服务器的连接发生中断", "返回标题页面"))
            and not any(term in text for term in ("账号", "其他设备", "别的设备", "其他终端")))
        if (saved.get("turn_index") != turn or saved.get("fan_goal") is not None
                or saved.get("status") != "stopped" or saved.get("current_input_receipts")
                or (saved.get("stop_reason") != "larc_adaptation_warning:confirmation_not_allowed" and not idle_disconnect)
                or last.get("reason") != saved["stop_reason"] or last.get("performed") is not False
                or last.get("decision", {}).get("action") != "stop"
                or any(last.get(k) for k in ("tap_performed", "input_may_have_occurred", "input_receipts"))
                or any(r.get("outcome") != "confirmed" for row in saved["steps"]
                       for r in row["result"].get("input_receipts", []))
                or any(row["result"].get("reason") not in {"enter_race_from_race_day", "confirm_race_entry",
                    "loading", "enter_locked_target_race_from_list", "enter_selected_target_race",
                    "larc_adaptation_warning:confirmation_not_allowed",
                    *( {"connection_conflict"} if idle_disconnect else set())} for row in saved["steps"])):
            return None
        path = Path(report_path).resolve(strict=True)
        if not path.is_relative_to(run_root):
            return None
        ready = json.loads(path.read_text(encoding="utf-8"))
        phase = ready.get("phase")
        if phase not in {"first_exchange", "first_expedition", "foy_prelude"}:
            return None
        session_path = run_root / "session" / f"larc_adaptation_{phase}.json"
        session = LarcAdaptationSession.load(session_path, run_root.name)
        child_path = Path(ready["safe_advance_report_path"]).resolve(strict=True)
        if (not child_path.is_relative_to(run_root) or ready.get("run_session_id") != run_root.name
                or ready.get("device") != device or ready.get("turn_index") != turn
                or ready.get("phase_session_path") != str(session_path) or ready.get("session") != session.to_dict()
                or ready.get("is_valid") is not True or ready.get("status") != "ready"
                or ready.get("phase_complete") is not True or ready.get("safe_advance_exit_code") != 0
                or session.inspect_only or not session.returned):
            return None
        child = json.loads(child_path.read_text(encoding="utf-8"))
        reason = _verified_ready_reason(session, child)
        if child.get("is_valid") is not True or not reason or reason != ready.get("stop_reason"):
            return None
        return {"readiness_report_path": str(path), "readiness_report_sha256": _file_sha256(path),
                "race_title": "福伊锦标" if phase == "foy_prelude" else "凯旋门代表交流赛",
                "reason": "adaptation_completed_returned_to_race_home"}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _revalidate_exchange_entry(run_root, saved, session):
    """Read-only exception for one confirmed exchange entry's rejected postcondition."""
    try:
        if len(saved["steps"]) != 1:
            return None
        result = saved["steps"][0]["result"]
        receipts = result.get("input_receipts", [])
        if (result.get("performed") is not False or result.get("tap_performed") is not True
                or result.get("reason") != "race_day_entry_postcondition_failed"
                or len(receipts) != 1 or receipts != saved.get("current_input_receipts")
                or receipts[0].get("outcome") != "confirmed"):
            return None
        decision, receipt = result["decision"], receipts[0]
        source = Path(decision["evidence"]["image"]).resolve()
        post = Path(result["post_tap_frame"]["path"]).resolve()
        if (not source.is_relative_to(run_root) or post.parent != source.parent
                or Path(receipt["source_path"]).resolve() != source):
            return None
        source_sha = _file_sha256(source)
        post_sha = _file_sha256(post)
        proof = decision["locked_target_verification"]
        verdict = result["safety_verdict"]
        if (source_sha != receipt["source_sha256"]
                or source_sha != result["frame_safety"]["source_image_sha256"]
                or source_sha != verdict.get("source_image_sha256")
                or verdict.get("allowed") is not True or verdict.get("action_id") != "race_day.practice"
                or post_sha != result["post_tap_frame"]["sha256"]
                or proof != session.pending_locked_target_race
                or proof.get("source_image_sha256") != source_sha
                or any(receipt.get(k) != decision["tap"].get(k) for k in ("x", "y", "scaled"))):
            return None
        old_checkpoint, old_report = source.parent / "checkpoint.json", source.parent / "report.json"
        if json.loads(old_checkpoint.read_text(encoding="utf-8")) != saved:
            return None
        report = json.loads(old_report.read_text(encoding="utf-8"))
        if (report.get("is_valid") is not False or report.get("step_reports") != saved["steps"]
                or any(report.get(k) != saved.get(k) for k in ("run_session_id", "device", "turn_index", "stop_reason"))):
            return None
        verified = RaceRoutePlanner().larc_exchange_entry_postcondition(
            post, entry_decision=decision, session=session)
        if verified is None:
            return None
        return {"checkpoint_path": str(old_checkpoint), "report_path": str(old_report),
                "entry_source_sha256": source_sha, "post_tap_path": str(post),
                "post_tap_sha256": post_sha, "decision": verified}
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _bound_detail_source(run_root, result, *, input_required=False):
    decision = result["decision"]
    path = Path(decision["evidence"]["image"]).resolve(strict=True)
    if not path.is_relative_to(run_root):
        raise ValueError("outside_run")
    sha = _file_sha256(path)
    if (result["frame_safety"]["source_image_sha256"] != sha
            or result["safety_verdict"].get("source_image_sha256") != sha
            or result["safety_verdict"].get("allowed") is not True):
        raise ValueError("source_unverified")
    if input_required:
        receipts = result.get("input_receipts", [])
        tap = decision["tap"]
        if (result.get("tap_performed") is not True or len(receipts) != 1
                or receipts[0].get("outcome") != "confirmed"
                or receipts[0].get("source_sha256") != sha
                or Path(receipts[0]["source_path"]).resolve() != path
                or result["safety_verdict"].get("action_id") != tap.get("coordinate_name")
                or any(receipts[0].get(k) != tap.get(k) for k in ("x", "y", "scaled"))):
            raise ValueError("input_unverified")
    return sha


def _verify_entry_chain(run_root, decision, steps, index):
    proof = decision["evidence"]["prior_target_race_verification"]
    entries = [r["result"] for r in steps[:index] if r["result"].get("decision", {}).get("action") != "wait"]
    entry = entries.pop() if entries else None
    if entry and entry["decision"].get("reason") == "enter_selected_target_race":
        if (entry.get("performed") is not True
                or entry["decision"].get("target_race_verification") != proof):
            return False
        _bound_detail_source(run_root, entry, input_required=True)
        proof = entry["decision"].get("evidence", {}).get("prior_locked_target_verification")
        entry = entries.pop() if entries else None
    if entry and entry["decision"].get("reason") == "enter_locked_target_race_from_list":
        if (entry.get("performed") is not True
                or entry["decision"].get("evidence", {}).get("prior_locked_target_verification") != proof):
            return False
        _bound_detail_source(run_root, entry, input_required=True)
        entry = entries.pop() if entries else None
    if (not entry or entry["decision"].get("reason") != "enter_race_from_race_day"
            or entry["decision"].get("locked_target_verification") != proof
            or proof.get("source_image_sha256") != _bound_detail_source(run_root, entry, input_required=True)):
        return False
    RaceRouteSession().stage_locked_target_race_entry(entry["decision"])
    return True


def _prepared_race_optional_upgrade(run_root, device, steps, *, readiness_report=None):
    """One-step permission after this race's confirmed, fully prepared detail."""
    try:
        index = len(steps) - 1
        while index >= 0:
            row = steps[index]["result"]
            decision = row["decision"]
            no_input = (not row.get("input_receipts") and row.get("tap_performed") is not True
                        and row.get("input_may_have_occurred") is not True)
            loading = (decision.get("action") == "wait" and decision.get("reason") == "loading"
                       and decision.get("route_state") in {"loading", "race_detail_loading"})
            warning = (row.get("performed") is False and decision.get("action") == "stop"
                       and row.get("reason") == "larc_adaptation_warning:confirmation_not_allowed"
                       and decision.get("evidence", {}).get("larc_adaptation_warning", {}).get("verified") is True)
            if not (no_input and (loading or warning)):
                break
            _bound_detail_source(run_root, row)
            index -= 1
        if index < 1:
            return None
        detail = steps[index]["result"]
        decision = detail["decision"]
        if (detail.get("performed") is not True or decision.get("reason") != "confirm_race_entry"
                or decision.get("consume_target_race_verification") is not True):
            return None
        sha = _bound_detail_source(run_root, detail, input_required=True)
        safety = detail["frame_safety"]
        visible_text = str(safety.get("visible_text", ""))
        text = "".join(visible_text.split())
        language_deferred = False
        verified_niel_deferral = False
        language_turn = None
        legacy_niel_phase = None
        niel_receipt_phase = None
        if _is_niel_warning_context(steps, require_named=True):
            from core.auto_trainer.larc_adaptation import POWER_DEFERRED_PHASES
            from core.auto_trainer.larc_language_deferral import (
                language_only_unresolved, selected_language_deferred_phase,
            )
            progress = json.loads((run_root / "progress.json").read_text(encoding="utf-8"))
            if (progress.get("run_session_id") != run_root.name or progress.get("device") != device
                    or type(progress.get("next_turn")) is not int):
                return None
            language_turn = progress["next_turn"]
            selected = selected_language_deferred_phase(
                run_root, "first_overseas_race", language_turn, load_goal_config(run_root / "goal.json"))
            if selected in POWER_DEFERRED_PHASES:
                niel_receipt_phase = selected
        if niel_receipt_phase:
            phase = niel_receipt_phase
            if (phase == "first_overseas_race_defer_power_language"
                    and "已攻克的难关4/5" in text and language_only_unresolved(visible_text)):
                legacy_niel_phase = "first_overseas_race_defer_language"
        elif "未克服" in text:
            from core.auto_trainer.larc_language_deferral import (
                selected_language_deferred_phase, language_only_unresolved, unresolved_hazards_within,
            )
            if any(f"已攻克的难关{n}/5" in text for n in (3, 4)) and _is_niel_warning_context(steps):
                base_phase, total_count = "first_overseas_race", 5
                count = 3 if "已攻克的难关3/5" in text else 4
                labels = ("未知赛道", "不习惯的草地", "时差疲劳", "海外饮食", "语言不通")
            elif "凯旋门奖" in text and "已攻克的难关7/9" in text:
                base_phase, count, total_count = "first_arc", 7, 9
                labels = ("凯旋门奖", "不习惯的草地", "未知赛道", "时差疲劳", "海外饮食", "长途旅行", "语言不通")
            else:
                return None
            progress = json.loads((run_root / "progress.json").read_text(encoding="utf-8"))
            if (progress.get("run_session_id") != run_root.name or progress.get("device") != device
                    or type(progress.get("next_turn")) is not int):
                return None
            language_turn = progress["next_turn"]
            phase = selected_language_deferred_phase(run_root, base_phase, language_turn,
                                                     load_goal_config(run_root / "goal.json"))
            allowed = {"first_overseas_race_defer_power": {"时差疲劳"},
                       "first_overseas_race_defer_power_language": {"时差疲劳", "语言不通"}}.get(phase)
            if allowed is not None:
                # The detail header counts every Niel hazard, including rows OCR can miss.
                if (text.count("未克服") != total_count - count
                        or not unresolved_hazards_within(safety.get("visible_text", ""), allowed)):
                    return None
                verified_niel_deferral = True
                if (phase == "first_overseas_race_defer_power_language" and count == 4
                        and language_only_unresolved(safety.get("visible_text", ""))):
                    legacy_niel_phase = "first_overseas_race_defer_language"
            elif (phase == base_phase or (base_phase == "first_overseas_race" and count != 4)
                    or not language_only_unresolved(safety.get("visible_text", ""))):
                return None
            language_deferred = True
        elif "凯旋门奖" in text and "已攻克的难关9/9" in text:
            phase, count = "final_arc", 9
            labels = ("凯旋门奖", "不习惯的草地", "未知赛道", "时差疲劳",
                      "海外饮食", "长途旅行", "语言不通")
        elif "凯旋门奖" in text and "已攻克的难关8/9" in text:
            # The existing first-Arc plan prepares eight adaptations. Require
            # that exact phase's completed receipt, not a final-Arc shortcut.
            phase, count = "first_arc", 8
            labels = ("凯旋门奖", "不习惯的草地", "未知赛道", "时差疲劳",
                      "海外饮食", "长途旅行", "语言不通")
        elif "福伊锦标" in text:
            phase, count = "foy_prelude", 8
            labels = ("福伊锦标", "不习惯的草地", "未知赛道", "时差疲劳",
                      "海外饮食", "长途旅行", "语言不通")
        elif "已攻克的难关5/5" in text and _is_niel_warning_context(steps):
            phase, count = "first_overseas_race", 5
            progress = json.loads((run_root / "progress.json").read_text(encoding="utf-8"))
            if (progress.get("run_session_id") != run_root.name or progress.get("device") != device
                    or type(progress.get("next_turn")) is not int):
                return None
            from core.auto_trainer.larc_strategy_versions import strategy_revision
            niel_goal = load_goal_config(run_root / "goal.json")
            if strategy_revision(niel_goal) in ("1.9.8", "1.9.9", "1.9.10", "1.9.11", "1.9.12", "2.0", "2.1", "2.2"):
                from core.auto_trainer.larc_language_deferral import selected_language_deferred_phase
                phase = selected_language_deferred_phase(run_root, phase, progress["next_turn"], niel_goal)
                language_turn = progress["next_turn"]
            labels = ("未知赛道", "不习惯的草地", "时差疲劳", "海外饮食", "语言不通")
        elif "已攻克的难关6/6" in text:
            phase, count = "second_exchange", 6
            labels = ("凯旋门代表交流赛", "未知赛道", "不习惯的草地", "时差疲劳",
                      "海外饮食", "语言不通", "长途旅行")
        elif "已攻克的难关3/3" in text:
            phase, count = "first_exchange", 3
            labels = ("凯旋门代表交流赛", "未知赛道", "不习惯的草地", "时差疲劳")
        else:
            phase, count = "first_exchange", 2
            labels = ("凯旋门代表交流赛", "未知赛道", "不习惯的草地")
        if safety.get("text_status") != "ok":
            return None
        if not niel_receipt_phase:
            visible_count = (5 if base_phase == "first_arc" else count) if language_deferred else (
                6 if phase in {"foy_prelude", "first_arc", "final_arc"} else count)
            if not language_deferred:
                total_count = 9 if phase == "first_arc" else count
            if (("未克服" in text and not language_deferred)
                    or f"已攻克的难关{count}/{total_count}" not in text):
                return None
            # The legacy count-only Niel identity still requires each
            # unresolved row. Missing already-cleared rows remain harmless.
            if not verified_niel_deferral and (
                    text.count("已克服") != visible_count or any(label not in text for label in labels)):
                return None
        if not _verify_entry_chain(run_root, decision, steps, index):
            return None
        if phase in {"second_exchange", "foy_prelude"}:
            return {"phase": phase, "detail_source_sha256": sha, "detail_step": steps[index]["step"],
                    "reason": f"{phase}_race_hazards_{count}_of_{count}_cleared"}
        if readiness_report is None:
            ready_index = json.loads((run_root / "session/larc_adaptation_ready.json").read_text(encoding="utf-8"))
            if ready_index.get("run_session_id") != run_root.name or ready_index.get("device") != device:
                return None
            phases = ready_index["phases"]
            reference = phases.get(phase) or (phases.get(legacy_niel_phase) if legacy_niel_phase else None)
            if not reference:
                return None
            report_path = Path(reference).resolve(strict=True)
        else:
            report_path = Path(readiness_report).resolve(strict=True)
        if not report_path.is_relative_to(run_root):
            return None
        ready = json.loads(report_path.read_text(encoding="utf-8"))
        ready_phase = ready.get("phase")
        if legacy_niel_phase and ready_phase == legacy_niel_phase:
            phase = legacy_niel_phase
        elif ready_phase != phase and not (readiness_report is not None
                and phase == "first_exchange" and ready_phase == "first_expedition"):
            return None
        session_path = run_root / "session" / f"larc_adaptation_{ready_phase}.json"
        session = LarcAdaptationSession.load(session_path, run_root.name)
        if (ready.get("run_session_id") != run_root.name or ready.get("device") != device
                or (niel_receipt_phase or language_deferred or "defer_power" in phase)
                and ready.get("turn_index") != language_turn
                or session.phase != ready_phase
                or ready.get("phase_session_path") != str(session_path) or ready.get("session") != session.to_dict()
                or ready.get("is_valid") is not True or ready.get("status") != "ready"
                or ready.get("phase_complete") is not True or not session.returned or session.inspect_only
                or ready.get("safe_advance_exit_code") != 0):
            return None
        child_path = Path(ready["safe_advance_report_path"]).resolve(strict=True)
        if not child_path.is_relative_to(run_root):
            return None
        child = json.loads(child_path.read_text(encoding="utf-8"))
        if (child.get("is_valid") is not True or any(
                not Path(r.get("screenshot_path", "")).resolve().is_relative_to(run_root)
                for r in child.get("step_reports", []))):
            return None
        reason = _verified_ready_reason(session, child)
        if reason is None or reason != ready.get("stop_reason"):
            return None
        if niel_receipt_phase:
            count = _niel_hazard_count_from_ready(visible_text, session, reason)
            if count is None:
                return None
            total_count = 5
            language_deferred = count < total_count
        return {"phase": phase, "ready_report_path": str(report_path),
                **({"language_debuff_deferred": True, "skipped_slots": [4]} if language_deferred and phase in {"first_overseas_race_defer_language", "first_arc_defer_language"} else {}),
                **({"allowed_unresolved_phase": phase} if language_deferred and "defer_power" in phase else {}),
                "detail_source_sha256": sha, "detail_step": steps[index]["step"],
                "reason": f"{phase}_required_adaptations_ready_and_race_hazards_{count}_of_{total_count}"}
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None
