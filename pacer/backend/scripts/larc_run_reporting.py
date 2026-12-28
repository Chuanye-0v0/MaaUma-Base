"""Career summary, diagnostics, wait-stop accounting, and outcome reporting.

Functions with a hooks argument resolve dependencies through the calling
runner, preserving its patchable public and private attributes.
"""
from __future__ import annotations
from pathlib import Path


def _notify_career_outcome(hooks, ctx, summary):
    """Report confirmed outcomes once; notifications never change game results."""
    if (summary.get('career_complete') is True and summary.get('status') == 'completed'
            and summary.get('completion_scope') == 'normal_settlement'):
        event = 'career_completed'
    elif summary.get('status') == 'stopped' and not summary.get('stopped_by_control'):
        event = 'career_stopped'
    else:
        return
    path = ctx.root/'session/larc_career_outcome_notifications.json'
    key = event + ':' + hooks.Path(summary['output']).name
    try:
        record = hooks._read(path) if path.is_file() else {'run_session_id': ctx.run_id, 'events': {}}
        if record.get('run_session_id') != ctx.run_id:
            raise ValueError('notification_run_mismatch')
        if key in record['events']:
            return
        record['events'][key] = {'status': 'attempted'}
        hooks._atomic_write_json(path, record)  # Mark before I/O, including unsuccessful attempts.
        from core.career_runtime.notices import send_outcome
        settlement = summary.get('terminal_settlement') or {}
        result = send_outcome(event,scenario='larc',dedupe_key=f'career:{ctx.run_id}:{key}',
            selection=settlement.get('factor_selection') if settlement.get('ok') is True else None)
        result = {field: result[field] for field in ('ok', 'status') if field in result}
        record['events'][key] = result
        hooks._atomic_write_json(path, record)
        summary.setdefault('notifications', {})[event] = result
    except Exception:
        summary.setdefault('notifications', {})[event] = {'ok': False, 'status': 'failed'}


def _stop(summary, reason):
    summary.update(status="stopped", stop_reason=reason)
    if reason.startswith('terminal_settlement_stopped:'):
        return  # A stopped closer is not a successful terminal handoff.
    if reason in {"race_day_main_menu", "race_list", "race_detail", "race_scene", "fan_goal_warning_handoff",
                  "fan_goal_race_requires_permission"}:
        summary.update(status="handoff", handoff="race")
    elif reason in {"skill_acquisition_handoff", "career_complete", "team_formation", "ready_career_end",
                    "career_end_confirmation", "terminal_rating_verified"}:
        summary.update(status="handoff", handoff="terminal")


def _sanitize_error_message(hooks, exc: BaseException, ctx, backend_root: Path) -> str:
    """Rewrite ctx.root / backend_root prefixes so redaction keeps relative filenames."""
    text = str(exc)
    replacements: list[tuple[str, str]] = []
    seen: set[str] = set()
    for base, label in ((getattr(ctx, "root", None), "[RUN]"), (backend_root, "[BACKEND]")):
        if not base:
            continue
        for cand in (hooks.Path(base), hooks.Path(base).absolute(), hooks.Path(base).resolve()):
            raw = str(cand).rstrip("\\/")
            if raw.startswith("\\\\?\\"):
                raw = raw[4:]
            norm = raw.casefold()
            if raw and norm not in seen:
                seen.add(norm)
                replacements.append((raw, label))
    # Replace longest / most-specific prefix first ([RUN] precedes [BACKEND]/runs/...).
    replacements.sort(key=lambda item: (-len(item[0]), 0 if item[1] == "[RUN]" else 1))
    for prefix, label in replacements:
        parts = [hooks.re.escape(part) for part in hooks.re.split(r"[\\/]+", prefix) if part]
        if not parts:
            continue
        pattern = hooks.re.compile(
            r"(?i)(?:\\\\\?\\)?" + r"[\\/]+".join(parts) + r"(?=(?:[\\/]|$|['\"\s,;:\]\)]))",
        )
        text = pattern.sub(label, text)
    for label in ("[RUN]", "[BACKEND]"):
        token = hooks.re.escape(label)
        text = hooks.re.sub(
            rf"{token}([\\/]+[^\r\n'\"<>|]*)",
            lambda m, tok=label: tok + hooks.re.sub(r"[\\/]+", "/", m.group(1)),
            text,
        )
    return text


def _record_outing_inspection_failure(hooks, summary, error):
    """Keep this failed inspection's frame, never a previous pipeline image."""
    hooks._stop(summary, "execution_exception")
    summary["error"] = f"{type(error).__name__}:{error}"
    report = error.report
    summary["recognition_failure_source"] = {
        "kind": "mei_outing_inspection", "report_path": error.report_path,
        "source": hooks.deepcopy(report.get("failure_source") or report.get("last_source")),
        "reason": report.get("reason"), "stage": report.get("stage"),
        "has_pending_operation": report.get("has_pending_operation"),
        "pending_operation": hooks.deepcopy(report.get("pending_operation")),
        "chooser_observations": hooks.deepcopy(report.get("chooser_observations", [])),
    }


def _wait_stop_counts(hooks, records):
    """Count exhausted waits, not routine unknown probe frames or game losses."""
    stops = [row for row in records if isinstance(row, dict)
        and row.get('schema_version') == 'uma.technical_wait_stop.v1']
    phases = hooks.Counter(row.get('wait', {}).get('phase') or 'unclassified' for row in stops)
    unknown = phases.get('unknown', 0)
    return {'scope': 'recorded_wait_stops_only', 'total': len(stops),
        'by_phase': dict(phases), 'unknown_count': unknown,
        'unknown_fraction': unknown / len(stops) if stops else None,
        'by_owner': dict(hooks.Counter(row.get('owner') for row in stops)),
        'by_surface': dict(hooks.Counter(row.get('surface') or 'unavailable' for row in stops)),
        'by_reason': dict(hooks.Counter(row.get('reason') for row in stops)),
        'by_expired_limit': dict(hooks.Counter(limit for row in stops
            for limit in row.get('wait', {}).get('expired_by', []))),
        'by_recovery_status': dict(hooks.Counter(row.get('recovery', {}).get('status', 'not_attempted')
            for row in stops))}


def _adopt_wait_stops(hooks, summary, records, source_report):
    """A nested/resumed report retains the same source/index identity."""
    target = summary.setdefault('technical_wait_stops', [])
    known = {row.get('event_id') for row in target}
    for index, row in enumerate(records):
        if not isinstance(row, dict) or row.get('schema_version') != 'uma.technical_wait_stop.v1':
            continue
        value = hooks.deepcopy(row)
        value.setdefault('source_report_path', str(source_report))
        value.setdefault('event_id', f"{value['source_report_path']}#wait_stop_{index}")
        if value['event_id'] not in known:
            target.append(value)
            known.add(value['event_id'])
    summary['technical_wait_stop_counts'] = hooks._wait_stop_counts(target)


def _record_wait_stop(hooks, ctx, summary, budget, reason, source_report, *, surface=None, owner='career', **extra):
    row = hooks.technical_wait_stop(budget, reason=reason, owner=owner, surface=surface,
        run_session_id=ctx.run_id, turn_index=ctx.progress['next_turn'])
    row.update(extra)
    row['source_report_path'] = str(source_report)
    row['event_id'] = f"{source_report}#wait_stop_{len(summary.get('technical_wait_stops', []))}"
    hooks._adopt_wait_stops(summary, [row], source_report)
    return row


def _record_growth_failure(summary, result, turn, output, save_summary):
    value = {**result, "turn_index": turn, "path": str(output)}
    summary.setdefault("growth_adaptations", []).append(value)
    save_summary()
    return result


def _record_pipeline_growth_failure(hooks, summary, row, report, turn):
    if report.get("status") != "larc_growth_stopped":
        return
    preparation = report.get("growth_adaptation")
    code = preparation.get("reason") if isinstance(preparation, dict) else None
    if not isinstance(code, str) or hooks.re.fullmatch(r"[a-z][a-z0-9_]{0,119}", code) is None:
        return
    failure = {"reason": code, "wrapper_status": "larc_growth_stopped", "turn_index": turn}
    row["growth_failure"] = dict(failure)
    summary["growth_failure"] = dict(failure)
    summary["error_type"] = "GrowthPreparationError"
    summary["error"] = code


def _pre_action_reading_retry_reason(report, retries):
    status = report.get("status")
    if status in {"capture_failed", "sidecar_failed", "sidecar_quality_failed",
                  "training_page_observation_failed"} and retries < 2:
        return status
    if status == "live_loop_failed" and retries == 0:
        loop = (report.get("stages") or {}).get("live_loop") or {}
        if loop.get("status") == "pre_action_capture_artifact_missing":
            return loop["reason"]
    execution = ((report.get("stages") or {}).get("live_loop") or {}).get("execution") or {}
    if (execution.get("performed") is False and not execution.get("tap_plan")
            and not execution.get("tap_performed")
            and execution.get("reason") == "selected_primary_gain_unreliable"
            and retries < 2):
        return "selected_primary_gain_unreliable"
    return None


def _record_terminal_pipeline_failure(hooks, summary, row, report, code):
    """Keep short child-stage diagnostics when that pipeline really stops.

    Preserve the original stop/resume decision. Raw exception strings may
    contain paths or credentials, so only exception classes and code-like
    values are copied into the automatically submitted stop summary.
    """
    stage_name = {"live_loop_failed": "live_loop",
                  "larc_ss_information_failed": "larc_ss_information"}.get(report.get("status"))
    if stage_name is None:
        return
    stage = (report.get("stages") or {}).get(stage_name)
    if not isinstance(stage, dict):
        return
    detail = {"stage": stage_name, "pipeline_status": report["status"]}
    if type(code) is int:
        detail["pipeline_code"] = code
    def short_code(value):
        return value if isinstance(value, str) and hooks.re.fullmatch(r"[A-Za-z][A-Za-z0-9_.:-]{0,199}", value) else None
    for key in ("status", "reason", "error_type"):
        value = short_code(stage.get(key))
        if value:
            detail[key] = value
    error = stage.get("error")
    if isinstance(error, str):
        match = hooks.re.match(r"^([A-Za-z][A-Za-z0-9_]*(?:Error|Exception)):\s*(.*)$", error)
        if match:
            detail["error_type"] = match[1]
        detail["error_fingerprint"] = hooks.hashlib.sha256(error.encode("utf-8")).hexdigest()[:16]
    summary["pipeline_failure"] = dict(detail)
    row["pipeline_failure"] = dict(detail)
    summary.setdefault("error_type", detail.get("error_type", "PipelineStageFailure"))
    leaf = detail.get("reason") or detail.get("status") or report["status"]
    summary.setdefault("error", detail["error_type"] + ":" + leaf if detail.get("error_type") else leaf)


def _record_race_executor_error(summary, report, code):
    rows = report.get("step_reports") or []
    last = rows[-1].get("result", {}) if rows else {}
    error = last.get("error")
    if (report.get("stop_reason") == last.get("reason") == "race_executor_error"
            and type(error) is str and error):
        summary["race_reports"][-1]["error"] = error
        if code or report.get("is_valid") is not True:
            summary["error"] = error


def _record_career_outcome(hooks, ctx, report, report_path, summary):
    """Reuse existing page evidence for reporting; never authorizes an input."""
    path = ctx.root / "session/larc_game_outcome.json"
    outcome = hooks._read(path) if path.is_file() else {
        "run_session_id": ctx.run_id, "goal_failure_observed": False, "all_goals_verified": False}
    if outcome.get("run_session_id") != ctx.run_id:
        raise ValueError("career_outcome_run_mismatch")
    changed = False
    for row in report.get("step_reports", []):
        result = row.get("result", {})
        evidence = result.get("decision", {}).get("evidence", {})
        if evidence.get("career_outcome", {}).get("goal_failed") is True:
            outcome.update(goal_failure_observed=True, failure_report=str(report_path))
            changed = True
        confirmation = result.get("career_all_goals_confirmation") or result.get("all_goals_confirmation") or {}
        if confirmation.get("status") in {"verified", "builtin_verified", "game_ui_verified"}:
            outcome.update(all_goals_verified=True, all_goals_report=str(report_path))
            changed = True
    if changed:
        hooks._atomic_write_json(path, outcome)
    summary.update(goal_failure_observed=outcome["goal_failure_observed"],
        all_goals_verified=outcome["all_goals_verified"],
        career_success=outcome["all_goals_verified"] and not outcome["goal_failure_observed"])
