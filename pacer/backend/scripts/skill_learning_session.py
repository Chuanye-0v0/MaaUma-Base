"""Shared Pacer terminal skill session. Never start, finish or reroll a career."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import time
from typing import Any

from core.skill_acquisition_parser import resolve_tesseract_runtime
from scripts.ug_parent_one_turn_pipeline import _atomic_write_json
from scripts.larc_d1_prerace_skill_worker import skill_ocr_environment, valid_endpoint
from core.auto_trainer.controlled_process import run_controlled_process
from scripts.larc_d1_skill_worker import (
    _merge_prior_finish_identity, confirmed_return_state, readonly_prepare_failure_state,
)

# Scanning a long list and selecting 25+ rows can exceed six minutes on Android 9.
# Keep the startup watchdog and the separate final-receipt grace period.
TERMINAL_BATCH_TIMEOUT = 900.0


def freeze_terminal_stage(root, *, scenario, endpoint, turn, skill_list, target=None, rules=None, spend_down=False):
    """Create one skill-only run directory. Never overwrite a pending run or its policy."""
    from core.shared_skill_list import normalize_skill_list
    from core.auto_trainer.larc_target_skills import list_only_policy, policy_from_timing
    root = Path(root).resolve()
    if (not isinstance(scenario, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", scenario)
            or not valid_endpoint(endpoint) or type(turn) is not int or turn < 0):
        raise ValueError('invalid_terminal_stage_binding')
    timing = {"arc_policy": {"enabled": bool(skill_list), "mode": "tiered_ladder",
                             "final_target": target or {}, "ladder": rules or {}}}
    if spend_down and skill_list:
        timing["arc_policy"]["spend_down"]=True
    if skill_list is not None:
        timing["shared_skill_lists"] = {"terminal": normalize_skill_list(skill_list)}
    stage = list_only_policy(policy_from_timing(timing), terminal=True)
    progress = dict(run_session_id=root.name, scenario_id=scenario, device=endpoint, next_turn=turn)
    goal = dict(skill_timing=timing)
    root.mkdir(parents=True, exist_ok=True)
    files = ((root/"progress.json",progress),(root/"goal.json",goal))
    if any(p.exists() for p,_ in files):
        if not all(p.is_file() and json.loads(p.read_text(encoding="utf-8-sig"))==data
                   for p,data in files):
            raise ValueError('terminal_stage_binding_changed')
    else:
        if any(root.iterdir()):
            raise ValueError('terminal_stage_not_empty')
        (root/"session").mkdir()
        for path,data in files:
            _atomic_write_json(path,data)
    return stage


def run_listed_terminal(root, *, scenario, endpoint, turn, skill_list, adb_path, target=None, rules=None,
                        observed_identity=None, on_batch=None, retry_unconfirmed=False, spend_down=False,
                        resume_from_skills=False, on_retry=None):
    """Use the same D1 scan, planner, purchase checks and receipts as ordinary Pacer.

    The caller owns the controller lock. Only a verified pending scan may
    resume from the skills page instead of the terminal HUD.
    This function never chooses an evolution branch, spends TP or ends a career.
    """
    root = Path(root).resolve()
    if resume_from_skills and not (root / "goal.json").is_file():
        return {"stop_reason": "terminal_skill_readonly_resume_unverified"}, 2
    freeze_terminal_stage(root, scenario=scenario, endpoint=endpoint, turn=turn,
                          skill_list=skill_list, target=target, rules=rules, spend_down=spend_down)
    backend = Path(__file__).resolve().parents[1]
    return run_terminal_skills(run_root=root, output_dir=root/"skills",
                               d1_root=backend/"bridges/skills/backend",
                               external_skill_db_path=backend/"data/skill_database.json",
                               adb_port=int(endpoint.rsplit(":",1)[1]), adb_path=adb_path,
                               scenario=scenario, observed_identity=observed_identity, on_batch=on_batch, on_retry=on_retry,
                               resume_from_skills=resume_from_skills,
                               retry_unconfirmed=retry_unconfirmed)


def _unconfirmed_retry(saved, original, root, state, identity):
    """Explicit retry after a cleared cart. Recheck the balance before any input."""
    worker_path = Path(saved.get("final_worker_report_path", "")).resolve(strict=True)
    if (saved.get("unconfirmed_recoveries") or not identity or saved.get("finish_identity")!=identity
            or saved.get("ready_reason")!="degraded_terminal_skill_selection_skipped"
            or saved.get("diagnostics") or saved.get("ready_to_finish") is not True
            or saved.get("batches",[])[-1:]!=[str(worker_path)]
            or state.get("worker_report_path")!=str(worker_path)
            or worker_path.parent.parent!=original.parent or worker_path.name!="worker_report.json"
            or not worker_path.is_relative_to(root) or (worker_path.parent/"transaction"/"confirmation").exists()):
        raise ValueError("unconfirmed_retry_missing_return")
    worker = json.loads(worker_path.read_bytes())
    left = saved.get("remaining_skill_points")
    turn = saved["turn_index"]
    if (worker.get("ok") is not False or worker.get("stage")!="learning_pending"
            or worker.get("turn_id")!=f"{root.name}_turn{turn}_terminal_{worker_path.parent.name}"
            or worker.get("run_root")!=str(root) or worker.get("output_dir")!=str(worker_path.parent)
            or worker.get("run_session_id")!=root.name or worker.get("turn_index")!=turn
            or worker.get("endpoint")!=saved["device"] or worker.get("finish_identity")!=identity
            or worker.get("reason")!=saved.get("degraded_reason")
            or "race_skill_confirmation_not_opened:" not in str(worker.get("reason"))
            or worker.get("purchase_executed") is not False or worker.get("confirmation_opened") is not False
            or worker.get("returned_after_unconfirmed_selection") is not True
            or type(left) is not int or left<=0 or type(worker.get("after_return_points")) is not int
            or type(worker.get("before",{}).get("current_skill_points")) is not int
            or worker.get("after_return_points")!=left
            or worker.get("before",{}).get("current_skill_points")!=left):
        raise ValueError("unconfirmed_retry_unverified")
    return left


def _cleared_cart_points(saved, original, root, state, identity):
    """A UI hint is never authorization. Validate the worker again on resume."""
    if saved.get("ready_reason") != "degraded_terminal_skill_selection_skipped":
        return None
    try:
        return _unconfirmed_retry(saved, original, root, state, identity)
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return None


def _untouched_identity_probe(worker_path, worker, root, report, turn_id, identity):
    """Allow a new scan only if a pre-input identity check is the entire prior batch."""
    folder = worker_path.parent
    if (not identity or worker_path.name != "worker_report.json" or not folder.is_relative_to(root)
            or not re.fullmatch(r"batch_\d{3,}", folder.name)
            or worker.get("stage") != "loading" or worker.get("ok") is not False
            or worker.get("input_may_have_occurred") is not False
            or worker.get("reason") != "ValueError:terminal_identity_unverified"
            or worker.get("schema_version") != "larc_d1_skill_batch.v1"
            or worker.get("run_session_id") != root.name or worker.get("run_root") != str(root)
            or worker.get("endpoint") != report["device"] or worker.get("turn_id") != turn_id
            or worker.get("turn_index") != report["turn_index"] or worker.get("output_dir") != str(folder)
            or any(k in worker for k in ("purchase_executed", "confirmation_opened", "transaction", "before"))
            or {p.name for p in folder.iterdir()} != {"capture", "worker_report.json"}):
        return False
    capture = folder / "capture"
    if capture.resolve() != capture or not capture.is_dir():
        return False
    records = sorted(capture.glob("*.json"))
    if not records or set(capture.iterdir()) != set(records) | {p.with_suffix(".png") for p in records}:
        return False
    balances = set()
    for record in records:
        frame = record.with_suffix(".png")
        if record.resolve() != record or frame.resolve() != frame:
            return False
        obs = json.loads(record.read_bytes())
        if (obs.get("endpoint") != report["device"] or obs.get("screenshot_path") != str(frame)
                or hashlib.sha256(frame.read_bytes()).hexdigest() != obs.get("frame_sha256")
                or type(obs.get("current_skill_points")) is not int
                or _merge_prior_finish_identity(obs, identity) != identity):
            return False
        balances.add(obs["current_skill_points"])
    return len(balances) == 1


def _selection_retry_exclusions(report: dict[str, Any]) -> list[str]:
    """Restore only exclusions already recorded by this run's retry ledger."""
    return list(dict.fromkeys(
        entry["excluded_skill_id"]
        for entry in report.get("selection_retry_batches", [])
        if isinstance(entry, dict) and isinstance(entry.get("excluded_skill_id"), str)
        and entry["excluded_skill_id"]
    ))


_SAFE_SELECTION_CODES = frozenset({
    "current_skill_points_drift",
    "fresh_page_capture_failed",
    "frame_sha_replayed",
    "frame_sha_invalid",
    "fresh_page_required",
    "planned_row_identity_mismatch",
    "planned_row_price_mismatch",
    "planned_row_discount_mismatch",
    "planned_row_not_selectable",
    "selected_group_economics_mismatch",
    "selected_row_state_mismatch",
    "skill_page_mismatch",
    "page_swipe_failed",
    "planned_plus_tap_failed",
    "top_page_unverified",
    "bottom_page_unverified",
    "batch_plan_empty",
    "unknown",
})
_SAFE_SELECTION_STAGES = frozenset({
    "capture",
    "page_base_check",
    "pre_tap_row_check",
    "post_tap_verify",
    "post_tap_capture",
    "selection_unverified",
    "page_verified",
    "unknown",
})


def _safe_skill_label(raw: Any) -> str | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    name = raw.strip()
    if name.startswith("cn-db:"):
        return None
    if name.startswith("cn:"):
        name = name[3:]
    if any(ch in name for ch in ("\r", "\n", "\t", "/", "\\", ":")):
        return None
    name = name.strip()
    if not name or len(name) > 40 or re.search(r"[0-9]{5,}|127\.0\.0\.1", name):
        return None
    return name


def _pt_unchanged_safe(worker: dict[str, Any]) -> bool:
    """True only when returned cleanly with no confirmation, no purchase, and equal before/after Pt."""
    before_pt = (worker.get("before") or {}).get("current_skill_points")
    after_pt = worker.get("after_return_points")
    return (
        worker.get("returned_after_unconfirmed_selection") is True
        and worker.get("confirmation_opened") is False
        and worker.get("purchase_executed") is False
        and type(before_pt) is int
        and type(after_pt) is int
        and before_pt >= 0
        and before_pt == after_pt
    )


def _checkpoint_single_pending(worker_path: Path, worker: dict[str, Any] | None = None) -> tuple[str | None, str | None]:
    """Read only the active selection checkpoint (never stale selection/ after fallback)."""
    try:
        fallback = worker.get("selection_fallback_mode") if isinstance(worker, dict) else None
        subdir = {
            "forward_scroll": "selection_forward",
            "cart_reset_forward_scroll": "selection_forward_after_reset_run",
            "cart_reset_subset_forward": "selection_subset",
        }.get(fallback, "selection")
        if fallback is not None and fallback not in {
            "forward_scroll", "cart_reset_forward_scroll", "cart_reset_subset_forward"
        }:
            return None, None
        cp_path = worker_path.parent / "transaction" / subdir / "selection_checkpoint.json"
        if not cp_path.is_file() or cp_path.resolve() != cp_path:
            return None, None
        cp = json.loads(cp_path.read_bytes())
        if not isinstance(cp, dict):
            return None, None
        status = cp.get("status") if isinstance(cp.get("status"), str) else None
        pending = cp.get("pending_group_ids")
        if status == "selection_unverified" and isinstance(pending, list) and len(pending) == 1 and isinstance(pending[0], str):
            return status, pending[0]
        return status, None
    except (OSError, ValueError, TypeError):
        return None, None


def _worker_detail_code(worker):
    """Preserve a bounded diagnostic identifier, never the exception text.

    The desktop feedback boundary also checks it against the exact parent
    failure's vocabulary before showing it or including it in a submission.
    """
    step = worker.get("skill_step")
    reason = worker.get("reason")
    code = None
    if step in ("scan", "plan"):
        prepared = worker.get("prepare_result")
        origin = "race_skill_prepare_failed" if step == "scan" else "race_skill_preference_failed"
        if (isinstance(prepared, dict) and prepared.get("status") == "blocked"
                and prepared.get("reason") == "skill_planner_failed"
                and reason == f"ValueError:{origin}:skill_planner_failed"):
            code = prepared.get("error_code")
    elif step == "select":
        selection = worker.get("selection_result")
        if isinstance(selection, dict):
            data = selection.get("failure_diagnostics")
            stop = selection.get("stop_reason")
            if (isinstance(data, dict) and isinstance(stop, str)
                    and reason == "ValueError:race_skill_confirmation_not_opened:" + stop):
                code = data.get("error_detail")
    if isinstance(code, str) and re.fullmatch(r"[a-z][a-z_]{1,63}", code):
        return code
    return None


def build_safe_selection_diagnostics(
    report: dict[str, Any],
    worker: dict[str, Any],
    worker_path: Path,
    *,
    excluded_skill_ids: list[str],
) -> dict[str, Any]:
    """Whitelist-only diagnostic summary for sanitized stop reports (no paths/exceptions/IDs)."""
    sr = worker.get("selection_result") if isinstance(worker.get("selection_result"), dict) else {}
    raw_code = str(sr.get("stop_reason") or "").split(":", 1)[0].strip()
    if raw_code not in _SAFE_SELECTION_CODES:
        m = re.search(r"race_skill_confirmation_not_opened:([a-z_]+)", str(worker.get("reason") or ""))
        cand = m.group(1) if m else "unknown"
        raw_code = cand if cand in _SAFE_SELECTION_CODES else "unknown"
    cp_status, cp_pending = _checkpoint_single_pending(worker_path, worker)
    fd = sr.get("failure_diagnostics") if isinstance(sr.get("failure_diagnostics"), dict) else {}
    raw_stage = fd.get("stage") or cp_status or ("capture" if raw_code == "fresh_page_capture_failed" else "unknown")
    stage = raw_stage if raw_stage in _SAFE_SELECTION_STAGES else "unknown"
    batch_name = worker_path.parent.name if re.fullmatch(r"batch_\d{3,4}", worker_path.parent.name) else None
    raw_skill = cp_pending
    if not raw_skill:
        mm = re.search(r"(?:planned_row_identity_mismatch|planned_row_price_mismatch|planned_row_discount_mismatch|planned_row_not_selectable|selected_row_state_mismatch|planned_plus_tap_failed):([^\s]+)",
                       f"{worker.get('reason', '')} {sr.get('stop_reason', '')}")
        if mm:
            raw_skill = mm.group(1)
    expected_pt = fd.get("expected_pt") if type(fd.get("expected_pt")) is int and 0 <= fd["expected_pt"] <= 999999 else None
    observed_pt = fd.get("observed_pt") if type(fd.get("observed_pt")) is int and 0 <= fd["observed_pt"] <= 999999 else None
    retries = report.get("selection_retry_batches") or []
    undo_status = "undone_pt_unchanged" if _pt_unchanged_safe(worker) else "unverified"
    out: dict[str, Any] = {
        "code": raw_code,
        "stage": stage,
        "retry_count": len(retries) if isinstance(retries, list) else 0,
        "undo_status": undo_status,
        "excluded_count": len(excluded_skill_ids),
    }
    if batch_name:
        out["batch"] = batch_name
    label = _safe_skill_label(raw_skill)
    if label:
        out["skill_name"] = label
    if expected_pt is not None:
        out["expected_pt"] = expected_pt
    if observed_pt is not None:
        out["observed_pt"] = observed_pt
    raw_detail = fd.get("error_detail") or fd.get("capture_error") or fd.get("detail")
    if not raw_detail and isinstance(sr.get("stop_reason"), str) and ":" in sr["stop_reason"]:
        raw_detail = sr["stop_reason"].split(":", 1)[1].strip()
    if isinstance(raw_detail, str) and re.fullmatch(r"[a-zA-Z0-9_.:-]{1,64}", raw_detail.strip()):
        out["error_detail"] = raw_detail.strip()
    return out


def _finish_degraded_terminal_skills(
    report: dict[str, Any],
    destination: Path,
    state_path: Path,
    state: dict[str, Any],
    root: Path,
    worker: dict[str, Any],
    worker_path: Path,
    *,
    ready_reason: str,
    identity: Any,
    excluded_skill_ids: list[str],
    summarize_run_skill_pt: Any,
) -> tuple[dict[str, Any], int]:
    degraded_pts = worker.get("after_return_points")
    if type(degraded_pts) is not int:
        degraded_pts = (worker.get("before") or {}).get("current_skill_points")
    if type(degraded_pts) is not int:
        degraded_pts = report.get("remaining_skill_points")
    report.update(
        ready_to_finish=True,
        stop_reason="terminal_skills_ready",
        ready_reason=ready_reason,
        degraded_reason=worker.get("reason"),
        excluded_skill_ids=list(excluded_skill_ids),
        remaining_skill_points=degraded_pts,
        finish_identity=worker.get("finish_identity") or identity,
        final_worker_report_path=str(worker_path),
    )
    if report.get("scenario") == "uaf":
        report["unconfirmed_retry_available"] = _cleared_cart_points(
            report, destination, root, state, report["finish_identity"]) is not None
    report["selection_diagnostics"] = build_safe_selection_diagnostics(
        report, worker, worker_path, excluded_skill_ids=excluded_skill_ids,
    )
    _atomic_write_json(destination, report)
    if type(degraded_pts) is int:
        report["skill_pt_ledger"] = summarize_run_skill_pt(root, current_pt=degraded_pts)
        _atomic_write_json(destination, report)
    _atomic_write_json(state_path, dict(state, status="ready"))
    return report, 0


def _mark_terminal_skip(report, reason):
    message = {
        "arc_skills_disabled": "未启用技能清单，终局不购买技能，继续结算。",
        "skipped_by_stage_policy": "已设置终局跳过学技，继续结算。",
        "skill_list_empty": "终局没有可购买的清单项，不再学技，继续结算。",
    }[reason]
    report.update(status="skipped", skip_reason=reason, ready_reason=reason,
                  message=message + "未用技能点会作废。", ready_to_finish=True, stop_reason="terminal_skills_ready")
    # Skipping before the D1 scan gives us no new reading of the balance.
    report.setdefault("remaining_skill_points", None)


def _terminal_confirmation_open(root, batch, turn_id, endpoint):
    """One read at the worker deadline. An open cart is not a purchase receipt."""
    def read(path):
        if not path.is_file() or path.resolve() != path:
            return {}
        value = json.loads(path.read_bytes())
        return value if isinstance(value, dict) else {}

    worker = read(batch / "worker_report.json")
    if (worker.get("run_root") != str(root) or worker.get("run_session_id") != root.name
            or worker.get("output_dir") != str(batch) or worker.get("turn_id") != turn_id
            or worker.get("endpoint") != endpoint
            or worker.get("stage") not in ("learning_pending", "verify_terminal", "complete")):
        return False
    for name in ("selection", "selection_forward", "selection_forward_after_reset_run"):
        cart = batch / "transaction" / name
        receipt = read(cart / "purchase_preflight.json")
        if (receipt.get("mode") == "live" and receipt.get("execute") is True
                and receipt.get("confirmation_opened") is True
                and receipt.get("stop_reason") == "confirmation_opened"):
            review = read(cart / "promotion_review.json")
            if (str(review.get("session_id")).startswith(f"race-terminal-{turn_id}-")
                    and receipt.get("plan_sha256") and receipt["plan_sha256"] == review.get("batch_plan_sha256")
                    and receipt.get("inventory_sha256")
                    and receipt["inventory_sha256"] == review.get("inventory_packet_sha256")):
                return True
    return False


def run_terminal_skills(*, run_root, output_dir, d1_root, external_skill_db_path, adb_port,
                        adb_path=None, scenario, process_runner=None, resolve_runtime=None,
                        ocr_environment=None, observed_identity=None, on_batch=None, retry_unconfirmed=False,
                        resume_from_skills=False, on_retry=None):
    """Own the complete skill session, leaving career settlement to the caller.

    Both callers provide an immutable goal snapshot and real endpoint/turn in
    progress.json. The historical report/state names remain readable by old
    Pacer sessions. UAF and other scenarios use their own per-run identity.
    """
    if not isinstance(scenario, str) or not re.fullmatch(r"[a-z][a-z0-9_]{0,30}", scenario):
        raise ValueError("invalid_scenario")
    process_runner = process_runner or run_controlled_process
    resolve_runtime = resolve_runtime or resolve_tesseract_runtime
    ocr_environment = ocr_environment or skill_ocr_environment
    root, output = Path(run_root).resolve(), Path(output_dir).resolve()
    report = {"schema_version": "larc_terminal_skills.v1" if scenario=="larc" else "maauma.terminal-skills.v1",
              "scenario": scenario, "run_session_id": root.name,
              "device": f"127.0.0.1:{adb_port}", "ready_to_finish": False,
              "stop_reason": "terminal_skills_not_started", "batches": []}
    destination = None
    pending_return = None
    completed_worker = None
    readonly_recovery = None
    identity_retry = False
    retry_balance = None
    try:
        progress = json.loads((root / "progress.json").read_text(encoding="utf-8"))
        if (type(adb_port) is not int or not valid_endpoint(f"127.0.0.1:{adb_port}") or progress.get("run_session_id") != root.name
                or progress.get("device") != report["device"]):
            raise ValueError("terminal_skill_run_device_mismatch")
        if progress.get("scenario_id", "larc") != scenario:
            raise ValueError("terminal_skill_scenario_mismatch")
        report["turn_index"] = progress["next_turn"]
        state_path = root / "session" / ("larc_terminal_skills.json" if scenario=="larc" else "terminal_skills.json")
        if resume_from_skills and not state_path.is_file():
            raise ValueError("terminal_skill_readonly_resume_unverified")
        if state_path.exists():
            state = json.loads(state_path.read_text(encoding="utf-8"))
            if (state.get("run_session_id") != root.name or state.get("device") != report["device"]
                    or state.get("turn_index") != report["turn_index"]):
                raise ValueError("terminal_skill_session_mismatch")
            if state.get("status") != "ready":
                worker_path = Path(state.get("worker_report_path", "")).resolve()
                expected_turn_id = f"{root.name}_turn{report['turn_index']}_terminal_{worker_path.parent.name}"
                candidate = json.loads(worker_path.read_text(encoding="utf-8")) if worker_path.is_file() else {}
                if (candidate.get("ok") is True and candidate.get("stage") == "complete"
                        and worker_path.is_relative_to(root)
                        and candidate.get("run_session_id") == root.name
                        and candidate.get("endpoint") == report["device"]
                        and candidate.get("turn_id") == expected_turn_id
                        and candidate.get("output_dir") == str(worker_path.parent)):
                    completed_worker = candidate
                elif state.get("status") == "pending" and _untouched_identity_probe(
                        worker_path, candidate, root, report, expected_turn_id, observed_identity):
                    readonly_recovery = worker_path
                    identity_retry = True
                elif confirmed_return_state(worker_path, run_root=root, endpoint=report["device"],
                        turn_id=expected_turn_id) is None:
                    if readonly_prepare_failure_state(worker_path,run_root=root,endpoint=report['device'],
                            turn_id=expected_turn_id) is None:
                        report["stop_reason"] = "terminal_skill_pending_requires_review"
                        return report, 2
                    readonly_recovery=worker_path
                if readonly_recovery is not None and state.get("unconfirmed_retry"):
                    # A failed rescan cannot turn into a fresh inventory visit
                    # without its balance check. Completed receipts still win.
                    report["stop_reason"] = "terminal_skill_retry_requires_review"
                    return report, 2
                if readonly_recovery is None:pending_return = worker_path.parent
            original = Path(state["report_path"]).resolve(strict=True)
            if not original.is_relative_to(root):
                raise ValueError("terminal_skill_report_outside_run")
            saved = json.loads(original.read_text(encoding="utf-8"))
            if resume_from_skills:
                if (state.get("status") != "pending" or readonly_recovery is None or identity_retry
                        or readonly_recovery.name != "worker_report.json"
                        or saved.get("ready_to_finish") is not False
                        or saved.get("batches", [])[-1:] != [str(readonly_recovery)]
                        or original.parent != readonly_recovery.parent.parent
                        or saved.get("remaining_skill_points", candidate["before"]["current_skill_points"])
                            != candidate["before"]["current_skill_points"]):
                    raise ValueError("terminal_skill_readonly_resume_unverified")
            if ((pending_return is None and readonly_recovery is None and saved.get("ready_to_finish") is not True)
                    or saved.get("scenario", "larc") != scenario or saved.get("run_session_id") != root.name
                    or saved.get("device") != report["device"] or saved.get("turn_index") != report["turn_index"]):
                raise ValueError("terminal_skill_ready_report_mismatch")
            if state.get("status")=="ready" and saved.get("ready_reason")=="degraded_terminal_skill_selection_skipped":
                points = _cleared_cart_points(saved,original,root,state,observed_identity)
                saved["unconfirmed_retry_available"] = points is not None
                if retry_unconfirmed is True:
                    retry_balance = points
            if pending_return is None and readonly_recovery is None and retry_balance is None:
                return saved, 0
            report=saved
            if retry_balance is not None:
                output=root/f"s{len(report['batches'])+1}"
                report.setdefault('unconfirmed_recoveries',[]).append(dict(
                    report=str(original),worker=report.pop('final_worker_report_path'),
                    reason=report.pop('degraded_reason'),points=retry_balance))
                report.pop('ready_reason',None)
                report.pop('unconfirmed_retry_available',None)
                report.pop('skill_pt_ledger',None)
                report.update(ready_to_finish=False,stop_reason='rechecking_unspent_points')
            elif readonly_recovery is not None:
                output=root/f"s{len(report['batches'])+1}"
                if identity_retry and (report.get("batches", [])[-1:] != [str(readonly_recovery)]
                        or original.parent != readonly_recovery.parent.parent
                        or report.get("finish_identity", observed_identity) != observed_identity
                        or report.get("ready_to_finish") is not False):
                    raise ValueError("terminal_identity_retry_binding_mismatch")
                key = "identity_scan_recoveries" if identity_retry else "readonly_prepare_recoveries"
                report.setdefault(key,[]).append({
                    'prior_worker':str(readonly_recovery),'prior_report':str(original),'purchase_replayed':False})
            else:output=original.parent
        if (os.name=='nt' and len(str(output))>180 and pending_return is None
                and readonly_recovery is None and retry_balance is None):
            output=root/'s'
        d1 = Path(d1_root).resolve() if d1_root is not None else None
        if output == root or not output.is_relative_to(root) or (d1 is not None and output.is_relative_to(d1)):
            raise ValueError("terminal_skill_output_outside_run")
        from core.auto_trainer.larc_target_skills import list_only_policy, policy_from_run, summarize_run_skill_pt
        purchase_policy = list_only_policy(policy_from_run(root), terminal=True)
        # Existing receipts take precedence. A pending return must be reconciled
        # even when the corresponding legacy policy no longer permits purchases.
        if not purchase_policy["enabled"] and pending_return is None and readonly_recovery is None:
            output.mkdir(parents=True, exist_ok=False)
            destination = output / "report.json"
            report["report_path"] = str(destination)
            _mark_terminal_skip(report, purchase_policy["skip_reason"])
            _atomic_write_json(destination, report)
            _atomic_write_json(state_path, dict(run_session_id=root.name, device=report["device"],
                turn_index=report["turn_index"], status="ready", report_path=str(destination)))
            return report, 0
        if d1 is None:
            raise ValueError("terminal_skill_root_missing")
        from core.auto_trainer.larc_target_skills import scenario_skill_catalog
        catalogs = (scenario_skill_catalog(Path(__file__).resolve().parents[1], scenario)
                    if purchase_policy["enabled"] else d1 / "data/skills/cn-20260916")
        if scenario == "uaf" and catalogs.name == "cn_uaf_end":
            external_skill_db_path = catalogs / "skill_database.json"
        resolver, planner = (catalogs / name for name in (
            "cn_skill_resolver_catalog.json", "cn_skill_planner_catalog.json"))
        database = Path(external_skill_db_path).resolve(strict=True)
        if not all(path.is_file() for path in (resolver, planner, database)):
            raise ValueError("terminal_skill_catalog_missing")
        runtime = resolve_runtime()
        child_env = ocr_environment(os.environ, executable=runtime.executable)
        child_env["PYTHONDONTWRITEBYTECODE"] = "1"
        if pending_return is None:
            output.mkdir(parents=True, exist_ok=False)
        destination = output / "report.json"
        report["report_path"] = str(destination)
        previous_points = report.get("remaining_skill_points")
        identity = report.get("finish_identity") or observed_identity
        excluded_skill_ids = _selection_retry_exclusions(report)
        while True:
            batch = pending_return or output / f"batch_{len(report['batches']) + 1:03d}"
            report.pop("failed_step", None)
            report.pop("failed_detail_code", None)
            proc_payload = {}
            if on_batch:
                on_batch(batch.name, previous_points)
            turn_id = f"{root.name}_turn{report['turn_index']}_terminal_{batch.name}"
            state = {"run_session_id": root.name, "device": report["device"],
                     "turn_index": report["turn_index"], "status": "pending",
                     "report_path": str(destination), "worker_report_path": str(batch / "worker_report.json")}
            if retry_balance is not None:
                state["unconfirmed_retry"] = True
            _atomic_write_json(state_path, state)
            _atomic_write_json(destination, report)
            argv = [sys.executable, "-B", str(Path(__file__).with_name("larc_d1_skill_worker.py").resolve()),
                "--d1-root", str(d1), "--run-root", str(root), "--output-dir", str(batch),
                "--turn-id", turn_id, "--resolver-catalog", str(resolver), "--planner-catalog", str(planner),
                "--external-skill-db-path", str(database), "--endpoint", report["device"], "--execute"]
            if adb_path is not None:
                argv.extend(["--adb-path", str(adb_path)])
            for excluded_id in excluded_skill_ids:
                argv.extend(["--exclude-skill-id", excluded_id])
            if identity is not None:
                argv.extend(["--prior-identity-json", json.dumps(identity, ensure_ascii=False)])
            if retry_balance is not None:
                argv.extend(["--expected-unspent-points",str(retry_balance)])
            if retry_balance is not None or report.get("selection_retry_batches"):
                argv.append("--no-cart-retry")
            if pending_return is not None:
                argv.append("--resume-confirmed-return")
            if readonly_recovery is not None and not identity_retry:
                argv.extend(["--resume-readonly-prepare", str(readonly_recovery)])
            worker_path = batch / "worker_report.json"
            if completed_worker is not None:
                worker, child_code = completed_worker, 0
                completed_worker = None
                report["completed_pending_worker_reused"] = str(worker_path)
            else:
                process_path = output / f"{batch.name}_process.json"
                if pending_return is not None and process_path.is_file():
                    _atomic_write_json(output / f"{batch.name}_process.before_resume_{time.time_ns()}.json",
                        json.loads(process_path.read_text(encoding="utf-8")))
                child_kwargs = dict(
                    cwd=str(root),
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    env=child_env,
                    startup_timeout=35.0,
                    startup_probe=lambda: worker_path.is_file() or (batch.is_dir() and any(batch.iterdir())),
                    total_timeout=TERMINAL_BATCH_TIMEOUT,
                    diagnostics_dir=output,
                )
                if pending_return is None and not batch.exists() and process_runner is run_controlled_process:
                    child_kwargs["confirmation_probe"] = lambda: _terminal_confirmation_open(
                        root, batch, turn_id, report["device"])
                child = process_runner(argv, **child_kwargs)
                child_code = child.returncode
                proc_payload = {
                    "returncode": child.returncode,
                    "stdout": child.stdout,
                    "stderr": child.stderr,
                    "startup_stalled": bool(getattr(child, "startup_stalled", False)),
                    "timed_out": bool(getattr(child, "timed_out", False)),
                    "confirmation_grace": bool(getattr(child, "confirmation_grace", False)),
                    "diagnostics_path": getattr(child, "diagnostics_path", None),
                }
                _atomic_write_json(output / f"{batch.name}_process.json", proc_payload)
                if (retry_balance is None and not worker_path.is_file() and pending_return is None
                        and (not batch.exists() or not any(batch.iterdir()))):
                    _atomic_write_json(output / f"{batch.name}_process.attempt1.json", proc_payload)
                    child = process_runner(argv, **child_kwargs)
                    child_code = child.returncode
                    proc_payload = {
                        "returncode": child.returncode,
                        "stdout": child.stdout,
                        "stderr": child.stderr,
                        "startup_stalled": bool(getattr(child, "startup_stalled", False)),
                        "timed_out": bool(getattr(child, "timed_out", False)),
                        "confirmation_grace": bool(getattr(child, "confirmation_grace", False)),
                        "diagnostics_path": getattr(child, "diagnostics_path", None),
                    }
                    _atomic_write_json(output / f"{batch.name}_process.json", proc_payload)
                if not worker_path.is_file():
                    stalled = bool(getattr(child, "startup_stalled", False))
                    raise ValueError(f"terminal_skill_worker_missing_report:rc={child_code}:stalled={stalled}")
                worker = json.loads(worker_path.read_text(encoding="utf-8"))
                if child_code and pending_return is not None:
                    # A failed return attempt never replaces the confirmed transaction.
                    # Use its diagnostic only for display, never as purchase evidence.
                    diagnostic = batch / "worker_report.return_recovery.json"
                    if diagnostic.is_file():
                        try:
                            attempted = json.loads(diagnostic.read_bytes())
                            if (isinstance(attempted, dict) and attempted.get("turn_id") == turn_id
                                    and attempted.get("run_session_id") == root.name
                                    and attempted.get("endpoint") == report["device"]
                                    and attempted.get("ok") is False):
                                worker["reason"] = attempted.get("reason", worker.get("reason"))
                        except (OSError, ValueError):
                            pass  # The original receipt still owns the recovery decision.
            if str(worker_path) not in report["batches"]:
                report["batches"].append(str(worker_path))
            if (child_code or worker.get("ok") is not True or worker.get("stage") != "complete"):
                safe_unconfirmed = (
                    _pt_unchanged_safe(worker)
                    and "race_skill_confirmation_not_opened" in str(worker.get("reason", ""))
                )
                if safe_unconfirmed:
                    reason_text = f"{worker.get('reason', '')} {(worker.get('selection_result') or {}).get('stop_reason', '')}"
                    mismatch = re.search(r"planned_row_identity_mismatch:([^\s,;]+)", reason_text)
                    raw_mismatched = mismatch.group(1) if mismatch else None
                    if raw_mismatched:
                        parts = raw_mismatched.split(":")
                        mismatched_id = (
                            f"{parts[0]}:{parts[1]}"
                            if len(parts) >= 2 and parts[0] in ("cn", "cn-db")
                            else parts[0]
                        )
                    else:
                        mismatched_id = None
                    retries = report.setdefault("selection_retry_batches", [])
                    if worker.get("selection_fallback_mode") == "cart_reset_forward_scroll":
                        retries.append({"batch": str(worker_path), "retry_action": "cart_reset_forward_scroll",
                                        "selection_result": worker.get("selection_reverse_failed")})
                        _atomic_write_json(destination, report)
                    repeated_mismatch = mismatched_id is not None and any(
                        isinstance(entry, dict) and (
                            entry.get("mismatched_skill_id") == mismatched_id
                            or entry.get("excluded_skill_id") == mismatched_id
                        ) for entry in retries
                    )
                    can_exclude_retry = (
                        repeated_mismatch
                        and mismatched_id not in excluded_skill_ids
                        and len(excluded_skill_ids) < 2
                        and len(retries) < 3
                    )
                    if retry_balance is None and (len(retries) < 2 or can_exclude_retry):
                        # A missed live row does not mean the skill is absent.
                        # The worker has returned with no purchase confirmed;
                        # first allow one fresh inventory/plan using ADB. Only
                        # a repeat identity mismatch may exclude it; never
                        # exclude a target solely due to current_skill_points_drift.
                        excluded_id = mismatched_id if repeated_mismatch else None
                        if excluded_id and excluded_id not in excluded_skill_ids:
                            excluded_skill_ids.append(excluded_id)
                        retries.append({
                            "batch": str(worker_path),
                            "reason": worker.get("reason"),
                            "selection_result": worker.get("selection_result"),
                            "mismatched_skill_id": mismatched_id,
                            "excluded_skill_id": excluded_id,
                            "retry_action": ("exclude_after_repeat" if excluded_id else
                                             "rescan_same_skill" if mismatched_id else "rescan"),
                        })
                        _atomic_write_json(destination, report)
                        if on_retry:
                            diag = build_safe_selection_diagnostics(
                                report, worker, worker_path, excluded_skill_ids=excluded_skill_ids)
                            code = diag["code"]
                            if code == "fresh_page_capture_failed" and diag.get("error_detail") == "multi_review_target_missing":
                                code = "multi_review_target_missing"
                            on_retry(code, worker["after_return_points"], bool(excluded_id))
                        child_env["UMA_CUT_CAPTURE_BACKEND"] = "adb"
                        pending_return = None
                        readonly_recovery = None
                        continue
                    return _finish_degraded_terminal_skills(
                        report,
                        destination,
                        state_path,
                        state,
                        root,
                        worker,
                        worker_path,
                        ready_reason="degraded_terminal_skill_selection_skipped",
                        identity=identity,
                        excluded_skill_ids=excluded_skill_ids,
                        summarize_run_skill_pt=summarize_run_skill_pt,
                    )
                prepare_result = worker.get("prepare_result")
                safe_readonly_prepare = (
                    worker.get("purchase_executed") is False
                    and worker.get("confirmation_opened") is False
                    and worker.get("returned_after_unconfirmed_selection") is True
                    and "race_skill_prepare_failed" in str(worker.get("reason", ""))
                    and (
                        not isinstance(prepare_result, dict)
                        or (
                            prepare_result.get("purchase_executed") is False
                            and prepare_result.get("tap_count", 0) == 0
                        )
                    )
                )
                if safe_readonly_prepare:
                    prep_retries = report.setdefault("prepare_retry_batches", [])
                    if retry_balance is None and len(prep_retries) < 1:
                        prep_retries.append({
                            "batch": str(worker_path),
                            "reason": worker.get("reason"),
                        })
                        if on_retry:
                            on_retry("prepare_failed", None, False)
                        child_env["UMA_CUT_CAPTURE_BACKEND"] = "adb"
                        pending_return = None
                        readonly_recovery = None
                        continue
                    pts = worker.get("after_return_points")
                    if type(pts) is not int:
                        pts = (worker.get("before") or {}).get("current_skill_points")
                    if type(pts) is not int:
                        pts = previous_points
                    if previous_points is not None and type(pts) is int and pts < 100:
                        return _finish_degraded_terminal_skills(
                            report,
                            destination,
                            state_path,
                            state,
                            root,
                            worker,
                            worker_path,
                            ready_reason="degraded_terminal_skill_prepare_low_pt_skipped",
                            identity=identity,
                            excluded_skill_ids=excluded_skill_ids,
                            summarize_run_skill_pt=summarize_run_skill_pt,
                        )
                if (worker.get("endpoint") == report["device"] and worker.get("turn_id") == turn_id
                        and worker.get("run_session_id") == root.name and worker.get("output_dir") == str(batch)
                        and worker.get("ok") is False and worker.get("skill_step") in (
                            "scan", "plan", "validate", "select", "reset", "confirm", "return")):
                    report["failed_step"] = worker["skill_step"]
                    detail_code = _worker_detail_code(worker)
                    if detail_code:
                        report["failed_detail_code"] = detail_code
                if proc_payload.get("timed_out") and worker.get("reason") == "in_progress":
                    raise ValueError("terminal_skill_worker_timeout")
                raise ValueError("terminal_skill_worker_failed:" + str(worker.get("reason")))
            readonly_recovery=None
            proof = Path(worker.get("return_proof_path", "")).resolve()
            if (worker.get("run_session_id") != root.name or worker.get("endpoint") != report["device"]
                    or worker.get("turn_id") != turn_id or worker.get("output_dir") != str(batch)
                    or not proof.is_relative_to(batch) or not proof.is_file()):
                raise ValueError("terminal_skill_worker_context_mismatch")
            before = worker.get("before", {}).get("current_skill_points")
            after = worker.get("after", {}).get("current_skill_points")
            no_purchase = worker.get("reason") == "no_purchase_return_verified"
            if (type(before) is not int or type(after) is not int or after < 0
                    or not worker.get("finish_identity")
                    or worker.get("reason") not in {"no_purchase_return_verified",
                        "harvest_skill_learning_verified", "race_skill_learning_verified"}):
                raise ValueError("terminal_skill_points_or_identity_mismatch")
            diagnostics = {}
            if previous_points is not None and before != previous_points:
                diagnostics["previous_points_reading"] = {"previous":previous_points,"current":before}
            if identity is not None and worker["finish_identity"] != identity:
                diagnostics["finish_identity_reading_changed"] = True
            if (after != before if no_purchase else after >= before):
                diagnostics["points_reading_did_not_decrease"] = {"before":before,"after":after}
            if diagnostics:
                report.setdefault("diagnostics", []).append(diagnostics)
            report.update(remaining_skill_points=after, finish_identity=worker["finish_identity"],
                          final_worker_report_path=str(worker_path), after=worker["after"])
            pending_return = None
            small_remainder = after < 60
            if not purchase_policy["enabled"] or no_purchase or small_remainder or "points_reading_did_not_decrease" in diagnostics:
                report.update(ready_to_finish=True, stop_reason="terminal_skills_ready",
                              ready_reason=("no_purchase" if no_purchase else
                                  "zero_points" if after == 0 else "confirmed_learning_remainder_retained"
                                  if "points_reading_did_not_decrease" in diagnostics else "small_remainder_retained"))
                if not purchase_policy["enabled"]:
                    _mark_terminal_skip(report, purchase_policy["skip_reason"])
                _atomic_write_json(destination, report)
                report["skill_pt_ledger"] = summarize_run_skill_pt(root, current_pt=after)
                _atomic_write_json(destination, report)
                _atomic_write_json(state_path, dict(state, status="ready"))
                return report, 0
            previous_points, identity = after, worker["finish_identity"]
            retry_balance = None
    except Exception as exc:
        report["stop_reason"] = f"terminal_skill_stopped:{type(exc).__name__}:{exc}"
    if destination is not None:
        _atomic_write_json(destination, report)
    return report, 2
