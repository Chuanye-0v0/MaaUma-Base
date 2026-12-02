"""Turn identity, consumption receipts and persisted-action recovery.

Functions with a hooks argument resolve dependencies through the calling
runner, preserving its patchable public and private attributes.
"""
from __future__ import annotations


def _menu_identity(state):
    return {key: state.get(key) for key in ("current_stats", "remaining_turns", "target_text", "vitality")} | {
        "period": state.get("scenario_state", {}).get("larc_period", {}).get("value")}


def _fan_race_receipt(hooks, ctx, value, turn):
    receipt = value.get("fan_race_receipt")
    if receipt is None:
        return None
    if (receipt.get("schema_version") != "larc_fan_race_receipt.v1"
            or receipt.get("run_session_id") != ctx.run_id
            or receipt.get("device") != ctx.progress["device"] or receipt.get("turn_index") != turn
            or receipt.get("performed") is not True or receipt.get("reason") != "fan_shortfall_entry_consumed"
            or not hooks.re.fullmatch(r"[0-9a-f]{64}", str(receipt.get("source_sha256", "")))
            or receipt.get("input_receipt", {}).get("outcome") != "confirmed"
            or receipt["input_receipt"].get("source_sha256") != receipt["source_sha256"]):
        raise ValueError("fan_race_receipt_unverified")
    return receipt


def _valid_ss_receipt(hooks, receipt, ctx, turn):
    return (receipt.get("run_session_id") == ctx.run_id and receipt.get("turn_index") == turn
            and receipt.get("action_id") == "safe_advance.larc_ss_confirm"
            and receipt.get("tap_performed") is True
            and hooks.re.fullmatch(r"[0-9a-f]{64}", str(receipt.get("source_sha256", ""))) is not None)


def _valid_outing_receipt(receipt, ctx, turn):
    from core.auto_trainer.larc_friend_outing import verified_source
    return (receipt.get("run_session_id") == ctx.run_id and receipt.get("turn_index") == turn
            and receipt.get("tap_performed") is True and type(receipt.get("stage")) is int
            and 1 <= receipt["stage"] <= 5
            and receipt.get("action_id") == f"outing.satake_mei.{receipt['stage']}"
            and verified_source(receipt.get("source"), run_id=ctx.run_id, turn=turn))


def _new_persisted_outing(hooks, ctx, turn, previous):
    path = ctx.root / "session/larc_friend_outing.json"
    if not path.is_file():
        return None
    from core.auto_trainer.larc_outing_session import MeiOutingSession
    session = MeiOutingSession.load(path, ctx.run_id)
    receipts = [receipt for receipt in session.data["receipts"] if receipt not in previous]
    if not receipts:
        return None
    if len(receipts) != 1 or not hooks._valid_outing_receipt(receipts[0], ctx, turn):
        raise ValueError("mei_outing_recovery_receipt_unverified")
    receipt = receipts[0]
    if session.data["pending"] != {key: value for key, value in receipt.items() if key != "run_session_id"}:
        raise ValueError("mei_outing_recovery_pending_mismatch")
    return {"performed": True, "tap_performed": True, "is_valid": False,
            "reason": "executed_mei_outing", "outing_receipt": receipt,
            "recovered_from_persisted_receipt": True}


def _persisted_ss_freeze_budget_exhausted(step):
    status=(step.get('post_wait_freeze') or {}).get('status')
    reason=step.get('reason','')
    return (step.get("performed") is False and step.get("tap_performed") is True
            and status in {'insufficient_budget','timeout','poll_limit','frame_unavailable','capture_error'}
            and (reason=='post_wait_freeze_'+status or status=='capture_error' and reason.startswith('post_wait_freeze_capture:'))
            and step.get("larc_ss_execution_receipt", {}).get("status") == "persisted")


def _action_result(hooks, report, ctx, turn):
    rows = report.get("stages", {}).get("larc_ss", {}).get("step_reports", [])
    ss = [row["result"] for row in rows if row.get("result", {}).get("tap_performed") is True
          and row["result"].get("decision", {}).get("reason") == "larc_ss_confirm"]
    if ss:
        if len(ss) != 1:
            raise ValueError("multiple_ss_execution_receipts")
        step = ss[0]
        stored = step.get("larc_ss_execution_receipt", {})
        receipt = stored.get("receipt", {})
        if (not hooks._valid_ss_receipt(receipt, ctx, turn)
                or receipt["source_sha256"] != step.get("frame_safety", {}).get("source_image_sha256")
                or stored.get("status") not in {"persisted", "persistence_failed"}):
            raise ValueError("ss_execution_receipt_unverified")
        failure = ("larc_ss_receipt_persistence_failed" if stored["status"] == "persistence_failed"
                   else "ss_post_action_failed" if step.get("performed") is False
                   and not hooks._persisted_ss_freeze_budget_exhausted(step) else None)
        return "ss", receipt, failure
    execution = report.get("stages", {}).get("live_loop", {}).get("execution", {})
    if execution.get("performed") is True:
        if execution.get("reason") == "executed":
            return "train", execution, None
        if execution.get("reason") == "executed_rest_confirmed":
            return "rest", execution, None
        if execution.get("reason") == "executed_normal_outing":
            return "normal_outing", execution, None
        if execution.get("reason") == "executed_mei_outing":
            receipt = execution.get("outing_receipt", {})
            if not hooks._valid_outing_receipt(receipt, ctx, turn):
                raise ValueError("mei_outing_execution_receipt_unverified")
            return "outing", execution, None if execution.get("is_valid") is True else "mei_outing_post_action_failed"
        raise ValueError("unrecognized_execution_receipt")
    if execution.get("tap_performed") is True:
        raise ValueError("partial_execution_requires_review")
    if execution.get("input_may_have_occurred") is True:
        raise ValueError("partial_execution_requires_review")
    return None, execution, None


def _recorded_ss_recovery(hooks, ctx):
    """Validate an already-accounted SS whose following observation was delayed."""
    pending = hooks._read(ctx.pending)
    turn = pending.get("turn_index")
    if (pending.get("run_session_id") != ctx.run_id or type(turn) is not int
            or turn != ctx.progress["next_turn"] - 1 or turn != ctx.progress["actions_completed"]):
        raise ValueError("recorded_ss_pending_progress_mismatch")
    old_output = hooks.Path(pending["output"]).resolve(strict=True)
    if old_output == ctx.root or not old_output.is_relative_to(ctx.root):
        raise ValueError("recorded_ss_output_outside_run")
    saved = hooks._read(old_output / "pipeline_report.json")
    report = saved.get("report", {})
    if (saved.get("code") != 0 or report.get("is_valid") is not True
            or report.get("status") != "larc_ss_executed"):
        raise ValueError("recorded_ss_pipeline_not_completed")
    rows = [row for row in report.get("stages", {}).get("larc_ss", {}).get("step_reports", [])
            if row.get("result", {}).get("decision", {}).get("reason") == "larc_ss_confirm"]
    if len(rows) != 1 or not hooks._persisted_ss_freeze_budget_exhausted(rows[0]["result"]):
        raise ValueError("recorded_ss_not_exact_freeze_interruption")
    kind, receipt, failure = hooks._action_result(report, ctx, turn)
    if kind != "ss" or failure or hooks._read(old_output / "action_receipt.json") != receipt:
        raise ValueError("recorded_ss_action_receipt_mismatch")
    frame = hooks.Path(rows[0]["screenshot_path"]).resolve(strict=True)
    if (not frame.is_relative_to(old_output)
            or hooks.hashlib.sha256(frame.read_bytes()).hexdigest() != receipt["source_sha256"]):
        raise ValueError("recorded_ss_frame_mismatch")
    roster = hooks._read(ctx.roster)
    matches = [entry for entry in roster.get("ss_execution_participants", [])
               if entry.get("source_sha256") == receipt["source_sha256"] and entry.get("receipt") == receipt]
    if len(matches) != 1 or receipt["source_sha256"] not in roster.get("ss_executions", []):
        raise ValueError("recorded_ss_roster_receipt_missing")
    return {"reason": "recorded_ss_post_wait_freeze_insufficient_budget", "pending": pending,
            "pipeline_report": saved, "progress": hooks.deepcopy(ctx.progress), "action_receipt": receipt}
