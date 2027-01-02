"""One isolated D1 skill batch; never finishes training or resumes a transaction."""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import time
from contextlib import ExitStack
from functools import cache
from pathlib import Path
from types import SimpleNamespace


ENDPOINT = "127.0.0.1:16448"
def valid_endpoint(endpoint):
    return _prerace_helper().valid_endpoint(endpoint)

SKILL_STEPS = frozenset({
    "open_skills", "return_harvest_skills", "scroll_skill_list",
    "scroll_skill_reveal_bottom", "scroll_skill_overlap", "scroll_skill_up",
})


def readonly_prepare_failure_state(worker_path, *, run_root, endpoint, turn_id):
    """Admit only a failed preparation/scroll with no selection/purchase stage."""
    root=Path(run_root).resolve();path=Path(worker_path).resolve()
    if not path.is_relative_to(root) or not path.is_file():return None
    data=json.loads(path.read_text(encoding='utf-8'))
    learning=data.get('learning_result') or {}
    output=path.parent
    if (data.get('run_session_id')!=root.name or data.get('endpoint')!=endpoint
            or data.get('turn_id')!=turn_id or data.get('output_dir')!=str(output)
            or data.get('ok') is not False or data.get('stage')!='learning_pending'
            or any((output/'transaction'/name).exists() for name in ('selection','confirmation','return'))):return None
    prepare=output/'transaction/prepare/skill_prepare.report.json'
    # Re-planning uses the same scan. Treat either pass as evidence of input
    # if its result isn't explicitly read-only, including on pre-0.8.46 runs.
    preference=output/'transaction/race_preference/skill_prepare.report.json'
    if preference.is_file():
        revised=json.loads(preference.read_text(encoding='utf-8'))
        if (revised.get('purchase_executed') is not False or revised.get('tap_count')!=0
                or any(data.get(key) for key in ('selected_skills','selected_action_ids',
                    'selection_result','child_plan_path','return_proof_path'))):return None
    if learning:
        if (learning.get('reason')!='skill_prepare_not_ready'
                or learning.get('child_plan_path') is not None
                or learning.get('device_action_count_complete') is not True
                or not prepare.is_file()):return None
        prepared=json.loads(prepare.read_text(encoding='utf-8'))
        if (prepared.get('purchase_executed') is not False or prepared.get('tap_count')!=0
                or prepared.get('status')!='blocked' or prepared.get('reason')!='skill_planner_failed'):return None
    else:
        if (data.get('purchase_executed') is True
                or data.get('confirmation_opened') is True):return None
        if prepare.is_file():
            prepared=json.loads(prepare.read_text(encoding='utf-8'))
            if prepared.get('purchase_executed') is not False or prepared.get('tap_count')!=0:return None
    points=(data.get('before') or {}).get('current_skill_points')
    receipts=list((output/'capture').glob('*-receipt.json'))
    if type(points) is not int or points<0 or not receipts:return None
    for receipt_path in receipts:
        receipt=json.loads(receipt_path.read_text(encoding='utf-8'))
        ok_status=(receipt.get('performed') is True) or (not learning and receipt.get('performed') is None)
        if (receipt.get('endpoint')!=endpoint or not ok_status
                or receipt.get('action_id') not in {'open_skills','scroll_skill_overlap',
                    'scroll_skill_list','scroll_skill_reveal_bottom','scroll_skill_up'}):return None
    return data


def _load_d1(root: Path, *, endpoint=None):
    """Only call inside a dedicated process, before importing any project code."""
    if not (root / "core/autonomous_training/takeover.py").is_file():
        raise ValueError("d1_module_root_invalid")
    if any(name.split(".")[0] in {"core", "scripts", "desktop"} for name in sys.modules):
        raise RuntimeError("project_modules_already_loaded_requires_isolated_process")
    if endpoint is not None and not valid_endpoint(endpoint):
        raise ValueError("skill_worker_endpoint_not_authorized")
    if (root / "desktop/umaa_public_context.py").is_file():
        selected = endpoint or os.environ.get("UMA_PUBLIC_ENDPOINT")
        if not valid_endpoint(selected):
            raise ValueError("packaged_skill_endpoint_required")
        os.environ["UMA_PUBLIC_ENDPOINT"] = selected
    sys.dont_write_bytecode = True
    u1 = Path(__file__).resolve().parents[1]
    sys.path[:] = [str(root)] + [p for p in sys.path
        if p and Path(p).resolve() not in {u1, u1 / "scripts", root}]
    compatibility = _prerace_helper()
    os.environ.update(compatibility.skill_ocr_environment(os.environ))
    compatibility.install_d1_skill_points_consensus()
    from core.autonomous_training.takeover import SkillTakeoverDevice
    from core.autonomous_training.finish import canonical_finish_evidence
    compatibility.install_d1_skill_compatibility()
    from core.skill_ocr_performance import harvest_skill_ocr
    spec = importlib.util.spec_from_file_location("u1_skill_completion_frames",
        Path(__file__).with_name("larc_skill_completion_frames.py"))
    frames = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(frames)
    return SimpleNamespace(Device=frames.completion_device_class(SkillTakeoverDevice),
        canonical_finish_evidence=canonical_finish_evidence,
        ocr_session=harvest_skill_ocr,
        bind_transport=_prerace_helper().bind_startup_transport)


def _prerace_helper():
    # The helper is stdlib-only; vendor transport changes stay in this isolated
    # worker and occur only after progress.device has matched the requested run.
    spec = importlib.util.spec_from_file_location("isolated_prerace_worker",
        Path(__file__).with_name("larc_d1_prerace_skill_worker.py"))
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


def _load_race_api(api):
    helper = _prerace_helper()
    from core.autonomous_training.skills import prepare_skills, publish_skill_plan
    from core.autonomous_training.purchase import select_and_open_purchase_confirmation, SKILL_BATCH_PURCHASE_SAFETY_TOKEN
    from core.autonomous_training.harvest_skills import complete_harvest_selection
    from core.skill_batch_purchase import _canonical_plan_sha256, _primary_evidence, validate_skill_batch_plan
    from core.skill_planner.preferences import load_skill_preference_profile
    from scripts import plan_fresh_skill_acquisition as planner_api
    api.prepare = lambda device, output, context, **kwargs: helper.prepare_for_arc_preference(
        prepare_skills, planner_api, device, output, context, **kwargs)
    api.publish = publish_skill_plan
    api.select, api.token = select_and_open_purchase_confirmation, SKILL_BATCH_PURCHASE_SAFETY_TOKEN
    api.complete, api.validate = complete_harvest_selection, validate_skill_batch_plan
    api.primary_evidence = _primary_evidence
    api.canonical_plan_sha256 = _canonical_plan_sha256
    api.load_preference = load_skill_preference_profile
    api.replan = lambda **kwargs: helper.replan_with_startup_policy(planner_api, **kwargs)
    api.apply_race_preference = helper.apply_race_preference


def _safe_return_after_unconfirmed_selection(device, report_sink, expected_endpoint):
    """Safely clear any staged selections and exit skills page back to finish_ready."""
    try:
        cur = device.capture()
        if isinstance(report_sink, dict):
            report_sink["unconfirmed_last_page"] = cur.get("page")
            report_sink["unconfirmed_last_screenshot_path"] = cur.get("screenshot_path")
            report_sink["unconfirmed_last_actions"] = sorted((cur.get("actions") or {}).keys())
        if cur.get("page") == "finish_ready":
            if isinstance(report_sink, dict):
                report_sink["returned_after_unconfirmed_selection"] = True
                report_sink["after_return_points"] = cur.get("current_skill_points")
            return
        if cur.get("page") == "skills":
            actions = cur.get("actions") or {}
            reset_ctrl = actions.get("reset_skill_selection")
            if isinstance(reset_ctrl, dict) and reset_ctrl.get("point") and (
                "open_skill_confirmation" in actions or cur.get("skill_cart_disabled") is False
            ):
                rx, ry = reset_ctrl["point"]
                device.command("-s", expected_endpoint, "shell", "input", "tap", str(rx), str(ry))
                if isinstance(report_sink, dict):
                    report_sink["reset_before_unconfirmed_return"] = True
                time.sleep(0.6)
                cur = device.capture()
                actions = cur.get("actions") or {}
            back_ctrl = actions.get("return_harvest_skills")
            if cur.get("page") == "skills" and isinstance(back_ctrl, dict) and back_ctrl.get("point"):
                bx, by = back_ctrl["point"]
                device.command("-s", expected_endpoint, "shell", "input", "tap", str(bx), str(by))
                for _ in range(8):
                    time.sleep(0.4)
                    obs = device.capture()
                    if obs.get("page") == "finish_ready":
                        if isinstance(report_sink, dict):
                            report_sink["returned_after_unconfirmed_selection"] = True
                            report_sink["after_return_points"] = obs.get("current_skill_points")
                        return
    except Exception as ret_exc:
        if isinstance(report_sink, dict):
            report_sink["unconfirmed_return_error"] = f"{type(ret_exc).__name__}:{ret_exc}"


def _learn_race_skills(api, device, output, context, preference, initial_points,
                       *, expected_endpoint=ENDPOINT, report_sink=None, allow_cart_retry=True):
    """Use the race planner while retaining D1's existing purchase/return chain."""
    def phase(name):
        # Diagnostic only. Keep the transaction's stage and recovery gates intact.
        if isinstance(report_sink, dict):
            report_sink["skill_step"] = name

    phase("scan")
    if not hasattr(api, "prepare"):
        _load_race_api(api)
    if hasattr(api, "bind_transport"):
        api.bind_transport(expected_endpoint)
    prepared = api.prepare(device, output / "prepare", context, expected_endpoint=expected_endpoint)
    if prepared.get("status") != "ready":
        if isinstance(report_sink, dict):
            report_sink["prepare_result"] = prepared
            report_sink["purchase_executed"] = False
            report_sink["confirmation_opened"] = False
        if prepared.get("purchase_executed") is False and prepared.get("tap_count", 0) == 0:
            _safe_return_after_unconfirmed_selection(device, report_sink, expected_endpoint)
        raise ValueError("race_skill_prepare_failed:" + str(prepared.get("reason")))
    phase("plan")
    prepared = api.apply_race_preference(api, prepared, output / "race_preference", context, preference)
    # A ready initial inventory does not imply a ready preference plan. A
    # blocked publish has diagnostics but no inventory/plan paths. Never buy
    # from the unfiltered first pass or repeat the same expensive scan here.
    if not isinstance(prepared, dict):
        raise ValueError("race_skill_preference_failed:missing_report")
    if (prepared.get("status") != "ready" or not prepared.get("inventory_path")
            or not prepared.get("batch_plan_path")):
        if isinstance(report_sink, dict):
            report_sink["prepare_result"] = prepared
            if prepared.get("purchase_executed") is False and prepared.get("tap_count") == 0:
                report_sink.update(purchase_executed=False, confirmation_opened=False)
        reason = prepared.get("reason") if prepared.get("status") != "ready" else "missing_plan_paths"
        raise ValueError("race_skill_preference_failed:" + str(reason or "not_ready"))
    phase("validate")
    inventory = json.loads(Path(prepared["inventory_path"]).read_text(encoding="utf-8"))
    plan = json.loads(Path(prepared["batch_plan_path"]).read_text(encoding="utf-8"))
    valid, reason = api.validate(plan, inventory)
    if not valid:
        raise ValueError("race_skill_plan_invalid:" + str(reason))
    actions, remaining = plan.get("selected_action_ids"), plan.get("expected_remaining_skill_points")
    if (not isinstance(actions, list) or len(actions) > context["policy"]["max_purchase_count"]
            or plan.get("initial_skill_points") != initial_points or type(remaining) is not int
            or not 0 <= remaining <= initial_points
            or (not actions and remaining != initial_points) or (actions and remaining >= initial_points)):
        raise ValueError("race_skill_plan_points_or_count_invalid")
    if context.get("arc_policy", {}).get("enabled"):
        # A retry can narrow the captured inventory, never the list check.
        _prerace_helper()._target_policy().validate_target_plan(
            actions, prepared["target_diagnostic"], remaining_skill_points=remaining)
    if not actions:
        phase("return")
        # No cart was selected. This is free navigation, not the harvest-only
        # empty-plan transaction whose pending evidence a race planner lacks.
        proof = output / "race_no_purchase_return.json"
        navigation = {"preparation": prepared, "selected_action_ids": [],
                      "purchase_executed": False, "return_navigation": []}
        def save_return():
            proof.write_text(json.dumps(navigation, ensure_ascii=False, indent=2), encoding="utf-8")
        navigation["after"] = _settle_learning_return(device, remaining, navigation, save_return,
            expected_endpoint=expected_endpoint, empty_plan=True)
        save_return()
        return {"ok": True, "reason": "no_purchase_return_verified", "remaining_skill_points": remaining,
                "return_after_learning_report_path": str(proof),
                "executed_inventory_path": prepared["inventory_path"]}
    phase("select")
    selection_root = output / "selection"
    nonce = f"{context['turn_id']}-{time.time_ns()}"
    selected = api.select(device=device, inventory_path=prepared["inventory_path"],
        plan_path=prepared["batch_plan_path"], review_path=None, output_dir=selection_root,
        mode="live", execute=True, expected_inventory_sha256=inventory["packet_sha256"],
        expected_plan_sha256=plan["plan_sha256"], planner_report_path=prepared["planner_report_path"],
        capture_manifest_path=prepared["capture_manifest_path"],
        external_skill_db_path=context["external_skill_db_path"],
        session_id=f"race-terminal-{nonce}", capture_batch_id=f"race-terminal-capture-{nonce}",
        safety_token=api.token, expected_endpoint=expected_endpoint)
    helper = _prerace_helper()
    reverse = "reverse_scroll_shifts" in plan
    def uncommitted(result, folder):
        return (result.get("confirmation_opened") is False and not result.get("purchase_may_have_occurred")
                and not result.get("purchase_executed")
                and all(result.get(k) is None for k in (
                    "selection_ledger_path", "selection_ledger_state_path", "selection_ledger_frame_path"))
                and not (folder / "selection_ledger.json").exists())

    reset = (reverse and allow_cart_retry and uncommitted(selected, selection_root)
             and type(selected.get("tap_count")) is int and selected["tap_count"] > 0
             and helper._is_unconfirmed_row_identity_mismatch(selected))
    if reset:
        phase("reset")
        ok, reason, observed = helper._reset_unconfirmed_skill_cart(device, expected_endpoint, initial_points)
        verified = ok and helper._cart_is_empty(observed, expected_endpoint, initial_points)
        if isinstance(report_sink, dict):
            report_sink["selection_reverse_failed"] = dict(selected)
            report_sink["selection_cart_resets"] = [
                {"ok": verified, "reason": reason, "stop_reason": selected["stop_reason"]}]
        if not verified:
            raise ValueError("unconfirmed_cart_reset_failed:" + reason)
    if reset or (reverse and uncommitted(selected, selection_root) and helper._is_zero_input_selection_rejection(selected)):
        # The forward plan preserves the selected set and receipt chain. Only
        # the order of traversal changes. No new inventory scan is necessary.
        phase("select")
        mode = "cart_reset_forward_scroll" if reset else "forward_scroll"
        if isinstance(report_sink, dict):
            report_sink.update(selection_reverse_failed=dict(selected), selection_fallback_mode=mode)
        fwd_plan_path, fwd_report_path, fwd_plan = helper._write_forward_fallback_artifacts(
            inventory, plan, prepared["planner_report_path"],
            output / ("selection_forward_after_reset" if reset else "selection_forward_fallback"),
            canonical_plan_sha256=api.canonical_plan_sha256, validate=api.validate)
        fwd_selection_root = output / ("selection_forward_after_reset_run" if reset else "selection_forward")
        fwd_nonce = f"{context['turn_id']}-{time.time_ns()}"
        fwd_selected = api.select(device=device, inventory_path=prepared["inventory_path"],
            plan_path=fwd_plan_path, review_path=None, output_dir=fwd_selection_root,
            mode="live", execute=True, expected_inventory_sha256=inventory["packet_sha256"],
            expected_plan_sha256=fwd_plan["plan_sha256"], planner_report_path=fwd_report_path,
            capture_manifest_path=prepared["capture_manifest_path"],
            external_skill_db_path=context["external_skill_db_path"],
            session_id=f"race-terminal-{fwd_nonce}", capture_batch_id=f"race-terminal-capture-{fwd_nonce}",
            safety_token=api.token, expected_endpoint=expected_endpoint)
        selected = fwd_selected
        selection_root = fwd_selection_root
    if selected.get("confirmation_opened") is not True or selected.get("stop_reason") != "confirmation_opened":
        if isinstance(report_sink, dict):
            report_sink["selection_result"] = dict(selected)
            report_sink["confirmation_opened"] = bool(selected.get("confirmation_opened"))
            report_sink["purchase_executed"] = False if uncommitted(selected, selection_root) else None
        if uncommitted(selected, selection_root):
            _safe_return_after_unconfirmed_selection(device, report_sink, expected_endpoint)
        raise ValueError(f"race_skill_confirmation_not_opened:{selected.get('stop_reason')}")
    phase("confirm")
    learned = api.complete(device, output, selection_root, selected,
        {"ok": False, "device_action_count": 0, "device_action_count_complete": True,
         "device_action_count_scope": "confirmation_close_return"}, remaining, len(actions), None, expected_endpoint)
    owned_remaining = learned.get("remaining_skill_points")
    if learned.get("ok") is not True or type(owned_remaining) is not int or owned_remaining < 0:
        raise ValueError("race_skill_learning_failed:" + str(learned.get("reason")))
    return {**learned, "reason": "race_skill_learning_verified",
        "executed_inventory_path": prepared["inventory_path"],
        **({"skill_pt_reading_discrepancy":{"planned":remaining,"verified_owner":owned_remaining}}
            if owned_remaining != remaining else {})}


def _merge_prior_finish_identity(observed, prior_identity):
    """Reuse prior verified identity only on finish_ready with >=3 agreeing styles and no conflict."""
    if not isinstance(prior_identity, dict):
        return None
    name = prior_identity.get("name")
    prior_styles = prior_identity.get("run_styles")
    if not isinstance(name, str) or not name or not isinstance(prior_styles, dict):
        return None
    expected_styles = {"领跑", "跟前", "居中", "后追"}
    valid_grades = {"G", "F", "E", "D", "C", "B", "A", "S", "SS"}
    if set(prior_styles) != expected_styles or any(
        not isinstance(prior_styles.get(k), str) or prior_styles.get(k) not in valid_grades
        for k in expected_styles
    ):
        return None
    if observed.get("page") != "finish_ready":
        return None
    actions = observed.get("actions")
    control = actions.get("finish_training") if isinstance(actions, dict) else None
    point = control.get("point") if isinstance(control, dict) else None
    if not (
        isinstance(point, list) and len(point) == 2
        and all(type(item) is int for item in point)
        and (0 <= point[0] < 720) and (0 <= point[1] < 1280)
        and control.get("enabled") is not False
    ):
        return None
    summary = observed.get("finish_summary")
    if not isinstance(summary, dict) or summary.get("name") != name:
        return None
    obs_styles = summary.get("run_styles")
    if not isinstance(obs_styles, dict) or not (set(obs_styles) <= expected_styles):
        return None
    non_null = {k: v for k, v in obs_styles.items() if v is not None}
    if len(non_null) < 3:
        return None
    if any(v != prior_styles.get(k) for k, v in non_null.items()):
        return None
    return {"name": name, "run_styles": dict(prior_styles)}


def _terminal(device, api, *, expected_endpoint=ENDPOINT, prior_identity=None,
              max_attempts=6, retry_delay=0.35):
    observed = None
    for attempt in range(max_attempts):
        observed = device.capture()
        if observed.get("endpoint") != expected_endpoint:
            raise ValueError("fresh_terminal_not_verified")
        if (observed.get("page") != "finish_ready"
                or type(observed.get("current_skill_points")) is not int
                or observed["current_skill_points"] < 0):
            if (observed.get("page") in {"unknown", None}
                    and getattr(device, "last_capture_transport", None) == "mumu_ipc"
                    and callable(getattr(device, "disable_native_capture", None))):
                device.disable_native_capture("terminal_unknown_page")
            if attempt + 1 < max_attempts and observed.get("page") in {"finish_ready", "unknown", "loading", None}:
                time.sleep(retry_delay)
                continue
            raise ValueError("fresh_terminal_not_verified")
        captured = observed.get("captured_at_unix_ms")
        if type(captured) is not int or not 0 <= time.time()*1000-captured <= 10000:
            raise ValueError("terminal_capture_not_fresh")
        frame = Path(observed["screenshot_path"])
        if hashlib.sha256(frame.read_bytes()).hexdigest() != observed.get("frame_sha256"):
            raise ValueError("terminal_source_sha_mismatch")
        identity = api.canonical_finish_evidence(observed)
        if identity:
            before = {key: observed[key] for key in (
                "endpoint", "page", "current_skill_points", "screenshot_path", "frame_sha256",
                "captured_at_unix_ms")}
            if isinstance(observed.get("current_stats"), dict):
                before["current_stats"] = observed["current_stats"]
            if attempt > 0:
                before["terminal_capture_attempts"] = attempt + 1
            return before, identity
        if attempt + 1 < max_attempts:
            time.sleep(retry_delay)
            continue
        fallback = _merge_prior_finish_identity(observed, prior_identity)
        if fallback:
            synthetic = {**observed, "finish_summary": {**(observed.get("finish_summary") or {}), "run_styles": fallback["run_styles"]}}
            verified_fallback = api.canonical_finish_evidence(synthetic)
            if verified_fallback:
                before = {key: observed[key] for key in (
                    "endpoint", "page", "current_skill_points", "screenshot_path", "frame_sha256",
                    "captured_at_unix_ms")}
                if isinstance(observed.get("current_stats"), dict):
                    before["current_stats"] = observed["current_stats"]
                before["terminal_capture_attempts"] = attempt + 1
                before["identity_fallback"] = "prior_batch_verified_partial_match"
                return before, verified_fallback
    raise ValueError("terminal_identity_unverified")


def confirmed_return_state(worker_path: Path, *, run_root: Path, endpoint: str,
                           turn_id: str | None = None) -> dict | None:
    """An already successful purchase/return may resume navigation, never learn."""
    try:
        root, path = Path(run_root).resolve(), Path(worker_path).resolve()
        saved = json.loads(path.read_text(encoding="utf-8"))
        # A pre-fix retry wrote "loading" over the only discoverable receipt.
        # Accept its own sibling backup only when the interrupted retry still
        # identifies exactly that confirmed batch. Never search other runs.
        if saved.get("stage") == "loading" and path.name == "worker_report.json":
            recovery = saved.get("return_recovery") or {}
            backup = path.with_name("worker_report.before_return_recovery.json")
            if (not path.is_relative_to(root) or backup.resolve() != backup
                    or recovery.get("original_report") != str(backup)
                    or recovery.get("purchase_replayed") is not False):
                return None
            original = json.loads(backup.read_bytes())
            if any(saved.get(k) != original.get(k) for k in (
                    "run_session_id", "turn_id", "endpoint", "output_dir", "return_proof_path",
                    "return_proof_sha256", "learning_result")):
                return None
            saved = original
        learned = saved.get("learning_result", {})
        if (not path.is_relative_to(root) or saved.get("output_dir") != str(path.parent)
                or saved.get("run_session_id") != root.name or saved.get("endpoint") != endpoint
                or (turn_id is not None and saved.get("turn_id") != turn_id)
                or saved.get("stage") != "verify_terminal"
                or learned.get("ok") is not True or learned.get("reason") not in {
                    "harvest_skill_learning_verified", "race_skill_learning_verified"}
                or type(learned.get("remaining_skill_points")) is not int
                or learned["remaining_skill_points"] < 0):
            return None
        proof_path = Path(saved["return_proof_path"]).resolve()
        if not proof_path.is_relative_to(path.parent):
            return None
        proof_bytes = proof_path.read_bytes()
        if saved.get("return_proof_sha256") != hashlib.sha256(proof_bytes).hexdigest():
            return None
        returned = json.loads(proof_bytes)
        final_path = path.parent / "transaction/confirmation/final_confirmation_report.json"
        final_bytes = final_path.read_bytes()
        final = json.loads(final_bytes)
        if (returned.get("return_performed") is not True
                or returned.get("plan_id") != final.get("plan_id")
                or ("final_confirmation_report_sha256" in returned
                    and returned["final_confirmation_report_sha256"] != hashlib.sha256(final_bytes).hexdigest())
                or returned.get("device_endpoint") != endpoint
                or returned.get("verified_current_skill_points") != learned["remaining_skill_points"]
                or final.get("final_confirmation_performed") is not True
                or final.get("actions") != ["skill_purchase.final_confirm"]
                or final.get("mode") != "live" or final.get("execute") is not True):
            return None
        return saved
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        return None


def _settle_learning_return(device, points: int, report: dict, save,
                            *, expected_endpoint=ENDPOINT, empty_plan=False):
    """Follow the visible free Back control; do not reconcile learned effects."""
    back_submitted = False
    navigation = report.setdefault("return_navigation", [])
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline:
        observed = device.capture()
        if observed.get("endpoint") != expected_endpoint:
            raise ValueError("terminal_return_endpoint_mismatch")
        if observed.get("page") == "finish_ready":
            after = {key: observed.get(key) for key in (
                "endpoint", "page", "screenshot_path", "frame_sha256", "captured_at_unix_ms")}
            after.update(current_skill_points=points,
                points_basis="owned_learning_return_receipt",
                observed_current_skill_points=observed.get("current_skill_points"))
            return after
        point = observed.get("actions", {}).get("return_harvest_skills", {}).get("point")
        if (not back_submitted and observed.get("page") == "skills"
                and observed.get("skill_cart_disabled") is True
                and "open_skill_confirmation" not in observed.get("actions", {})
                and isinstance(point, (list, tuple)) and len(point) == 2):
            if empty_plan:
                if observed.get("current_skill_points") != points:
                    raise ValueError("empty_plan_return_points_changed")
                frame = Path(observed.get("screenshot_path", ""))
                if (not frame.is_file()
                        or hashlib.sha256(frame.read_bytes()).hexdigest() != observed.get("frame_sha256")
                        or type(observed.get("captured_at_unix_ms")) is not int
                        or not 0 <= time.time()*1000-observed["captured_at_unix_ms"] <= 10000):
                    raise ValueError("empty_plan_return_source_unverified")
            back_submitted = True
            receipt = {"action": "return_unselected_terminal_skills" if empty_plan else "return_confirmed_terminal_skills", "point": list(point),
                "source_frame": observed.get("screenshot_path"), "status": "pending"}
            navigation.append(receipt)
            save()
            # Only a currently visible, disabled-cart Back; the confirmed
            # learning chain is never reopened or submitted again.
            device.command("-s", expected_endpoint, "shell", "input", "tap",
                           str(point[0]), str(point[1]))
            receipt["status"] = "submitted"
            save()
        time.sleep(.15)
    raise ValueError("terminal_return_page_not_settled")


def _propagate_verified_purchase(report, output):
    """Publish identities from the executed child and its settled return only.

    Missing or inconsistent artifacts leave the cache's unknown-purchase
    guard intact. The already verified terminal navigation remains complete.
    """
    for key in ("selected_skills", "selected_action_ids", "remaining_skill_points", "executed_inventory_path"):
        report.pop(key, None)

    def read(path):
        return json.loads(path.read_text(encoding="utf-8-sig"))

    def sha(path):
        return hashlib.sha256(path.read_bytes()).hexdigest()

    transaction = Path(output).resolve() / "transaction"
    try:
        learned = report["learning_result"]
        before, after = report["before"], report["after"]
        initial, remaining = before["current_skill_points"], learned["remaining_skill_points"]
        turn = report["turn_id"]
        endpoint = report["endpoint"]
        proof = Path(report["return_proof_path"]).resolve()
        if (learned.get("ok") is not True or type(initial) is not int or type(remaining) is not int
                or not 0 <= remaining <= initial or after.get("current_skill_points") != remaining
                or after.get("page") != "finish_ready" or after.get("endpoint") != endpoint
                or not isinstance(turn, str) or not turn
                or not proof.is_relative_to(transaction) or sha(proof) != report["return_proof_sha256"]
                or proof != Path(learned["return_after_learning_report_path"]).resolve()):
            return
        returned = read(proof)
        if learned.get("reason") == "no_purchase_return_verified":
            inventory_path = Path(learned["executed_inventory_path"]).resolve()
            if (initial == remaining and returned.get("purchase_executed") is False
                    and returned.get("selected_action_ids") == []
                    and Path(returned["preparation"]["inventory_path"]).resolve() == inventory_path
                    and inventory_path.is_relative_to(transaction)
                    and read(inventory_path)["capture_binding"]["turn_id"] == turn):
                report.update(selected_skills=[], selected_action_ids=[], remaining_skill_points=remaining,
                              executed_inventory_path=str(inventory_path))
            return
        if learned.get("reason") not in {"race_skill_learning_verified", "harvest_skill_learning_verified"}:
            return
        child_path = Path(learned["child_plan_path"]).resolve()
        selection_root = child_path.parent.parent
        if (selection_root not in {transaction / "selection", transaction / "selection_forward",
                                   transaction / "selection_forward_after_reset_run"}
                or child_path != selection_root / "issued/promotion_plan.final_child.json"):
            return
        child = read(child_path)
        child_sha = sha(child_path)
        final_path = transaction / "confirmation/final_confirmation_report.json"
        final = read(final_path)
        final_sha = sha(final_path)
        plan_id = child["plan_id"]
        if (not isinstance(plan_id, str) or not plan_id
                or final.get("promotion_plan_path") != str(child_path)
                or final.get("promotion_plan_sha256") != child_sha
                or returned.get("child_plan_sha256") != child_sha
                or returned.get("final_confirmation_report_sha256") != final_sha
                or returned.get("device_endpoint") != endpoint
                or returned.get("verified_current_skill_points") != remaining):
            return
        close_paths = [transaction / "success_close/success_close_report.json"]
        close_paths.extend(transaction.glob("close-return-retry-*/success_close/success_close_report.json"))
        close_path = next((path for path in close_paths if path.is_file()
            and sha(path) == returned.get("success_close_report_sha256")), None)
        if close_path is None:
            return
        close = read(close_path)
        if (close.get("child_plan_sha256") != child_sha
                or close.get("final_confirmation_report_sha256") != final_sha):
            return
        for receipt, flag, action, stop in (
                (final, "final_confirmation_performed", "final_confirm", "final_confirmation_probe_complete"),
                (close, "close_success_performed", "close_success", "close_success_probe_complete"),
                (returned, "return_performed", "return_after_purchase", "return_after_purchase_probe_complete")):
            if (receipt.get("mode") != "live" or receipt.get("execute") is not True
                    or receipt.get(flag) is not True or receipt.get("actions") != ["skill_purchase." + action]
                    or receipt.get("device_action_count") != 1 or receipt.get("plan_id") != plan_id
                    or receipt.get("stop_reason") not in {stop, "batch_" + stop}):
                return
        evidence_path = child_path.with_name("final_confirmation_evidence.json")
        ledger_path = selection_root / "selection_ledger.json"
        evidence, ledger = read(evidence_path), read(ledger_path)
        session_id = child["execution_promotion"]["session_id"]
        if (not isinstance(session_id, str) or not session_id
                or child["final_authorization"]["final_evidence_sha256"] != sha(evidence_path)
                or evidence["selection_ledger_sha256"] != sha(ledger_path)
                or evidence.get("session_id") != session_id or ledger.get("session_id") != session_id
                or evidence["capture_binding"]["turn_id"] != turn):
            return
        purchases = child["purchases"]
        actions = [row["item_id"] for row in purchases]
        costs = [row["observed_final_cost"] for row in purchases]
        spent = initial - remaining
        if (not actions or any(not isinstance(a, str) or not a for a in actions)
                or len(actions) != len(set(actions)) or any(type(cost) is not int or cost <= 0 for cost in costs)
                or sum(costs) != spent or child["input"]["current_skill_points"] != initial
                or child.get("spent_skill_points") != spent or child.get("expected_remaining_skill_points") != remaining
                or ledger.get("selected_action_ids") != actions or ledger.get("selected_total") != spent
                or ledger.get("remaining_skill_points") != remaining
                or ledger.get("rows") != [{"item_id": a, "observed_final_cost": c} for a, c in zip(actions, costs)]):
            return
        # The final child binds the promoted planner report, which contains the
        # precise inventory and batch plan passed to selection. The forward
        # retry rewrites that report, so its initial counterpart is insufficient.
        inventory_paths = [transaction / name / "skill_inventory.packet.json"
                           for name in ("race_preference", "prepare")]
        recorded_inventory = learned.get("executed_inventory_path")
        if recorded_inventory:
            recorded_path = Path(recorded_inventory).resolve()
            if recorded_path not in inventory_paths:
                return
            inventory_paths = [recorded_path]
        for inventory_path in inventory_paths:
            forward_dir = {"selection_forward": "selection_forward_fallback",
                           "selection_forward_after_reset_run": "selection_forward_after_reset"}.get(selection_root.name)
            planner_path = (transaction / forward_dir / "fresh_skill_dry_run.forward.report.json" if forward_dir
                            else inventory_path.parent / "planner/fresh_skill_dry_run.report.json")
            if (planner_path.is_file() and inventory_path.is_file()
                    and child["input"]["source_report_sha256"] == sha(planner_path)):
                planner, inventory = read(planner_path), read(inventory_path)
                if planner["inventory_packet"] == inventory:
                    break
        else:
            return
        plan = planner["batch_plan"]
        items = plan["items"]
        if (inventory["capture_binding"]["turn_id"] != turn
                or inventory["current_skill_points"] != initial or plan["selected_action_ids"] != actions
                or plan["initial_skill_points"] != initial or plan["spent_skill_points"] != spent
                or plan["expected_remaining_skill_points"] != remaining
                or [(row["action_id"], row["skill_id"], row["display_cost"]) for row in items]
                != [(a, a, c) for a, c in zip(actions, costs)]):
            return
        report.update(selected_skills=items, selected_action_ids=actions, remaining_skill_points=remaining,
                      executed_inventory_path=str(inventory_path))
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return


@cache
def _report_io():
    # The first receipt precedes _load_d1, and D1 subsequently owns "core".
    # Load just the stdlib-only helper without binding either project's package.
    source = Path(__file__).resolve().parents[1] / "core/auto_trainer/control_metadata_io.py"
    spec = importlib.util.spec_from_file_location("_pacer_worker_metadata_io", source)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _write_worker_report(path: Path, report: dict) -> None:
    """Use a sibling temp so a crash cannot truncate the last usable receipt."""
    temp = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".skill-", suffix=".tmp",
                                        mode="w", encoding="utf-8", delete=False) as stream:
            temp = Path(stream.name)
            json.dump(report, stream, ensure_ascii=False, indent=2)
        io = _report_io()
        io.permission_retry("replace", io.metadata_target(path), lambda: os.replace(temp, path))
    finally:
        if temp is not None:
            temp.unlink(missing_ok=True)


def run_skill_batch(*, d1_root: Path, run_root: Path, output_dir: Path, turn_id: str,
                    resolver_catalog: Path, planner_catalog: Path,
                    external_skill_db_path: Path, endpoint: str = ENDPOINT,
                    adb_path: str | None = None, execute: bool = False,
                    current_speed: int | None = None,
                    prior_identity: dict | None = None,
                    expected_unspent_points: int | None = None,
                    no_cart_retry: bool = False,
                    excluded_skill_ids: list[str] | tuple[str, ...] = (),
                    resume_confirmed_return: bool = False, resume_readonly_prepare: Path | None = None) -> dict:
    report = {"schema_version": "larc_d1_skill_batch.v1", "ok": False,
              "reason": "dry_run_no_device_actions", "endpoint": endpoint,
              "turn_id": turn_id, "input_may_have_occurred": False, "stage": "not_started"}
    if execute is not True:
        return report
    destination = None
    ocr_stack = ExitStack()
    ocr_metrics = None
    device = None

    def save():
        if destination is not None:
            complete = report.get("ok") is True and report.get("stage") == "complete"
            name = ("worker_report.return_recovery.json" if resume_confirmed_return and not complete
                    else "worker_report.json")
            _write_worker_report(destination / name, report)

    try:
        root, output, source = Path(run_root).resolve(), Path(output_dir).resolve(), Path(d1_root).resolve()
        if not valid_endpoint(endpoint):
            raise ValueError("skill_worker_endpoint_not_authorized")
        progress = json.loads((root / "progress.json").read_text(encoding="utf-8"))
        if progress.get("run_session_id") != root.name or progress.get("device") != endpoint:
            raise ValueError("run_device_binding_mismatch")
        if output == root or not output.is_relative_to(root) or output.is_relative_to(source):
            raise ValueError("output_must_be_new_u1_run_subdirectory")
        if not isinstance(turn_id, str) or not turn_id.strip():
            raise ValueError("turn_id_required")
        if not resume_confirmed_return:
            target_helper = _prerace_helper()._target_policy()
            arc_policy = target_helper.list_only_policy(target_helper.policy_from_run(root), terminal=True)
            if not arc_policy["enabled"] and resume_readonly_prepare is None:
                report.update(ok=True, stage="skipped", reason=arc_policy["skip_reason"],
                              purchase_executed=False)
                return report
        catalogs = {"resolver_catalog": resolver_catalog, "planner_catalog": planner_catalog,
                    "external_skill_db_path": external_skill_db_path}
        catalogs = {key: str(Path(value).resolve()) for key, value in catalogs.items()}
        if any(not Path(value).is_file() for value in catalogs.values()):
            raise ValueError("explicit_skill_data_missing")
        readonly_saved=None
        if resume_readonly_prepare is not None:
            prior_path=Path(resume_readonly_prepare).resolve()
            prior_turn=f"{root.name}_turn{progress['next_turn']}_terminal_{prior_path.parent.name}"
            readonly_saved=readonly_prepare_failure_state(prior_path,run_root=root,endpoint=endpoint,turn_id=prior_turn)
            if readonly_saved is None:raise ValueError('readonly_skill_prepare_recovery_unverified')
        saved_return = (confirmed_return_state(output / "worker_report.json", run_root=root,
            endpoint=endpoint, turn_id=turn_id) if resume_confirmed_return else None)
        if resume_confirmed_return and saved_return is None:
            raise ValueError("confirmed_terminal_return_missing")
        if saved_return is None:
            output.mkdir(parents=True, exist_ok=False)
        else:
            original = output / "worker_report.before_return_recovery.json"
            if not original.exists():
                _write_worker_report(original, saved_return)
            report = dict(saved_return)
            report.update(ok=False, return_recovery={"original_report": str(original),
                "original_reason": saved_return.get("reason"), "purchase_replayed": False})
        destination = output
        report.update(run_session_id=root.name, turn_index=progress.get("next_turn"), run_root=str(root), output_dir=str(output),
                      d1_root=str(source), stage="loading", reason="in_progress")
        save()
        api = _load_d1(source, endpoint=endpoint)
        if hasattr(api, "bind_transport"):
            api.bind_transport(endpoint)
        ocr_metrics = ocr_stack.enter_context(api.ocr_session())

        class SkillsOnlyDevice(api.Device):
            # The immutable terminal run, not the directory of the bundled
            # bridge, owns this worker's selection checkpoint.
            skill_run_root = root

            def step(self, action_id, stop_event=None):
                if action_id not in SKILL_STEPS:
                    raise RuntimeError("skill_worker_action_forbidden:" + str(action_id))
                return super().step(action_id, stop_event)

            def close_completed(self, *args, **kwargs):
                raise RuntimeError("skill_worker_action_forbidden:close_completed")

        device = SkillsOnlyDevice(endpoint, adb_path, output / "capture", expected_endpoint=endpoint)
        device.connect()
        if readonly_saved is not None:
            current=device.capture()
            points=readonly_saved['before']['current_skill_points']
            if current.get('current_skill_points')!=points:
                raise ValueError('readonly_prepare_points_changed')
            if current.get('page')=='skills':
                report['readonly_prepare_recovery']={'prior_worker':str(resume_readonly_prepare),
                    'purchase_replayed':False,'identity_return':device.inspect_finish_identity()}
                save()
            elif current.get('page')!='finish_ready':
                raise ValueError('readonly_prepare_current_page_unverified')
        if saved_return is not None:
            report.update(stage="verify_terminal", reason="confirmed_return_in_progress")
            save()
            points = report["learning_result"]["remaining_skill_points"]
            report["after"] = _settle_learning_return(device, points, report, save,
                expected_endpoint=endpoint)
            _propagate_verified_purchase(report, output)
            report.update(ok=True, stage="complete", reason=report["learning_result"]["reason"])
            return report
        before, identity = _terminal(
            device, api, expected_endpoint=endpoint, prior_identity=prior_identity,
        )
        report.update(before=before, finish_identity=identity)
        if readonly_saved is not None and (
                before["current_skill_points"] != readonly_saved["before"]["current_skill_points"]
                or (readonly_saved.get("finish_identity") and identity != readonly_saved["finish_identity"])):
            raise ValueError("readonly_prepare_terminal_changed")
        if expected_unspent_points is not None and (
                type(expected_unspent_points) is not int or expected_unspent_points<=0
                or before.get("current_skill_points")!=expected_unspent_points
                or not prior_identity or identity!=prior_identity):
            raise ValueError("unconfirmed_retry_terminal_changed")
        if not arc_policy["enabled"]:
            # A read-only prepare from an older build may have left the skills
            # page open. Its verified return is the whole recovery.
            proof = output / "readonly_prepare_return.json"
            _write_worker_report(proof, dict(after=before, purchase_executed=False,
                                             prior_worker=str(resume_readonly_prepare)))
            report.update(ok=True, stage="complete", reason="no_purchase_return_verified",
                          after=before, purchase_executed=False, skip_reason=arc_policy["skip_reason"],
                          return_proof_path=str(proof), return_proof_sha256=hashlib.sha256(proof.read_bytes()).hexdigest())
            return report
        # The user's list is the only source of terminal purchases. Old race
        # preference files and the daily harvest planner are not purchase lists.
        context = target_helper.target_context({
            "turn_id": turn_id, "finish_identity": identity, "larc_year": 3, "terminal_build": True,
            "policy": {"max_purchase_count": 20}, **catalogs,
        }, arc_policy)
        # A rank-only finish panel leaves values unknown. Saved race stats predate the rewards.
        context["current_stats"] = target_helper.read_current_stats(root, progress,
            {"speed": current_speed}, before.get("current_stats"), terminal=True)
        clean_excluded = list(dict.fromkeys(str(s) for s in (excluded_skill_ids or ()) if isinstance(s, str) and s))
        if clean_excluded:
            context["excluded_skill_ids"] = clean_excluded
        if (progress.get("scenario_id")=="uaf" and progress.get("next_turn")==77
                and root.name=="learn" and arc_policy.get("spend_down") is True):
            api.uaf_parent_ue_root=root
            try:
                frozen = json.loads((root.parent/"plan.json").read_bytes())
                context["uaf_regular"] = isinstance(frozen, dict) and frozen.get("mode") == "regular"
            except (OSError, ValueError):
                pass  # No inferred mode for legacy standalone sessions.
        if (progress.get("scenario_id")=="uaf" and progress.get("next_turn")==77
                and root.name=="learn" and not clean_excluded and expected_unspent_points is None
                and (output.name=="batch_001" or (readonly_saved is not None and output.name=="batch_002"))):
            api.first_uaf_cart_root=root
        report.update(context=context, preference_path=None)
        device.context.update(mode="harvest", harvest_active=True, harvest_summary=identity)
        report.update(stage="open_skills_pending", input_may_have_occurred=True)
        save()
        opened = device.step("open_skills")
        report["open_skills_receipt"] = opened
        if (opened.get("performed") is not True or opened.get("action_id") != "open_skills"
                or opened.get("observation", {}).get("page") != "skills"):
            raise ValueError("skill_entry_not_verified")
        report["stage"] = "learning_pending"
        save()
        returned = _learn_race_skills(api, device, output / "transaction", context, None,
                                      before["current_skill_points"], expected_endpoint=endpoint,
                                      report_sink=report, allow_cart_retry=not no_cart_retry)
        report["skill_step"] = "return"
        report["learning_result"] = returned
        if returned.get("ok") is not True or returned.get("reason") not in {
                "no_purchase_return_verified", "race_skill_learning_verified"}:
            raise ValueError("race_learning_failed:" + str(returned.get("reason")))
        proof = Path(returned["return_after_learning_report_path"]).resolve()
        if not proof.is_relative_to(output) or not proof.is_file():
            raise ValueError("return_proof_missing_or_outside_batch")
        report.update(return_proof_path=str(proof),
                      return_proof_sha256=hashlib.sha256(proof.read_bytes()).hexdigest(),
                      stage="verify_terminal")
        save()
        points = returned.get("remaining_skill_points")
        if type(points) is not int or points < 0:
            raise ValueError("learning_return_points_missing")
        after = _settle_learning_return(device, points, report, save, expected_endpoint=endpoint)
        report["after"] = after
        _propagate_verified_purchase(report, output)
        report.update(ok=True, stage="complete", reason=returned["reason"])
    except Exception as exc:
        report.update(ok=False, reason=f"{type(exc).__name__}:{exc}")
    finally:
        if isinstance(ocr_metrics, dict):
            report["ocr_metrics"] = {key: ocr_metrics.get(key, 0)
                for key in ("rapid_calls", "cache_hits", "tesseract_calls")}
        if device is not None:
            report["completion_frame_waits"] = getattr(device, "completion_frame_waits", [])
        ocr_stack.close()
        if report.get("ok") is True and report.get("stage") == "complete" and not report.get("skip_reason"):
            try:
                import importlib.util
                cache_path = Path(__file__).resolve().parents[1] / "core/auto_trainer/larc_policy.py"
                spec = importlib.util.spec_from_file_location("_larc_skill_opportunity_cache", cache_path)
                cache = importlib.util.module_from_spec(spec)
                spec.loader.exec_module(cache)
                report["opportunity_cache"] = cache.cache_worker_skill_opportunities(root, report)
            except Exception as exc:
                report["opportunity_cache"] = {"status": "unknown", "reason": type(exc).__name__}
        # Publish completion once, including optional cache diagnostics. An
        # exhausted replace must propagate, leaving the last checkpoint intact.
        save()
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("d1-root", "run-root", "output-dir", "resolver-catalog", "planner-catalog", "external-skill-db-path"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--turn-id", required=True)
    parser.add_argument("--endpoint", default=ENDPOINT)
    parser.add_argument("--adb-path")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--current-speed", type=int)
    parser.add_argument("--prior-identity-json")
    parser.add_argument("--expected-unspent-points",type=int)
    parser.add_argument("--no-cart-retry", action="store_true")
    parser.add_argument("--exclude-skill-id", action="append", dest="excluded_skill_ids", default=[])
    parser.add_argument("--resume-confirmed-return", action="store_true")
    parser.add_argument("--resume-readonly-prepare", type=Path)
    parsed = vars(parser.parse_args())
    prior_raw = parsed.pop("prior_identity_json", None)
    parsed["prior_identity"] = json.loads(prior_raw) if prior_raw else None
    report = run_skill_batch(**parsed)
    print(json.dumps(report, ensure_ascii=False))
    return 0 if report["ok"] or report["reason"] == "dry_run_no_device_actions" else 2


if __name__ == "__main__":
    raise SystemExit(main())
