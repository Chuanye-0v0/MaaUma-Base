"""Transitions for the L'Arc race route."""

from pathlib import Path
from core.auto_trainer.race_route import RaceRouteSession, larc_exchange_entry_released
from core.auto_trainer.transition_wait import transient_observation
from .tactics import _file_sha256


def _post_result_unreadable_recheck(result, previous):
    """Unreadable result fade eligible for a bounded read-only settling window."""
    if (not isinstance(previous, dict) or previous.get('performed') is not True
            or previous.get('reason') != 'race_result_continue'
            or result.get('reason') != 'resource_prompt_unreadable'
            or result.get('decision', {}).get('action') != 'stop'
            or result.get('decision', {}).get('tap')):
        return False
    frame = result.get('frame_safety', {})
    text = str(frame.get('visible_text', ''))
    # The observed failure contained only a backslash while the next event
    # faded in. Readable labels or amounts belong to the ordinary prompt route.
    if any(char.isalnum() for char in text) or frame.get('resource_terms'):
        return False
    return transient_observation(result, reason='common_career_page_unrecognized')


def _clock_retry_unavailable_recheck(result, policy, *, unresolved):
    """Only an allowed post-entry, zero-input diagnostic may acquire a new frame."""
    decision = result.get('decision', {})
    return bool(result.get('performed') is False
        and result.get('reason') == 'clock_retry_unavailable'
        and decision.get('action') == 'stop' and decision.get('reason') == 'clock_retry_unavailable'
        and not decision.get('tap') and not decision.get('gesture')
        and policy.post_entry_only is True and policy.allow_clock_retry is True
        and not policy.clock_retry_unresolved and not unresolved
        and (policy.clock_retry_remaining is None or policy.clock_retry_remaining > 0)
        and not any(result.get(key) for key in ('tap_performed', 'input_may_have_occurred', 'input_receipts'))
        and all(result.get(key) is None for key in ('tap_outcome', 'input_outcome', 'outcome')))


def _race_text_transition(result, *, result_transition_pending=False):
    """Unreadable post-entry animation: reobserve only, never authorize a tap."""
    if result.get('reason') == 'clock_retry_outcome_pending':
        decision=result.get('decision',{})
        return decision.get('action')=='wait' and not decision.get('tap')
    if result.get("reason") == "unsupported_screen:loading":
        # The generic reader can still see loading after a race-specific visual
        # template stops matching a fading frame. Callers retain the confirmed
        # race owner and bounded wait budget; this grants no retry of an input.
        decision = result.get("decision", {})
        return (result.get("performed") is False and decision.get("action") == "stop"
            and not decision.get("tap")
            and transient_observation(result, reason="common_career_page_unrecognized"))
    if result.get("reason") == "modal_confirm:unsupported":
        # A fading loading/trivia layer over the race introduction resembles
        # a modal. This does NOT grant a confirm tap: the caller only waits
        # after an already-confirmed entry, with the normal bounded budget.
        return transient_observation(result, reason="common_career_page_unrecognized")
    if result.get("reason") == "race_preview:unknown_action_layout":
        # A fading loading/trivia layer over green racecourse turf can trip the
        # HSV preview-action check before race_participant_list renders. Only
        # re-observe read-only when zero race-preview controls are visible; this
        # never taps or bypasses real preview/WBC guards.
        decision = result.get("decision", {})
        visible = str(result.get("frame_safety", {}).get("visible_text", ""))
        if any(term in visible for term in ("查看结果", "前往赛事", "基础能力", "更改战术")):
            return False
        return (result.get("performed") is False and decision.get("action") == "stop"
            and not decision.get("tap")
            and transient_observation(result, reason="common_career_page_unrecognized"))
    if result.get('reason') in {'race_day:enter_not_allowed', 'race_list:enter_not_allowed', 'wbc_hub:enter_not_allowed'}:
        # Confirmation may briefly uncover the old race-day background.
        # Callers require a confirmed entry before accepting this as a wait.
        return (result.get('performed') is False and not result.get('decision',{}).get('tap')
            and not any(result.get(k) for k in ('tap_performed','input_may_have_occurred','input_receipts'))
            and result.get('tap_outcome') not in {'failed','unknown','pending'})
    if result.get("reason") == "unsupported_screen:training_menu" and not result_transition_pending:
        return False
    return transient_observation(result)


def _fixed_race_entry_confirmed(steps):
    """Reuse successful executor receipts; entering a race ends candidate selection."""
    for row in steps:
        result = row.get("result", {})
        decision = result.get("decision", {})
        tap = decision.get("tap", {})
        receipts = result.get("input_receipts", [])
        if (result.get("performed") is not True or result.get("tap_performed") is not True
                or decision.get("action") != "tap"
                or decision.get("reason") not in {"confirm_race_entry", "confirm_larc_unupgraded_entry", "confirm_custom_scheduled_race"}
                or tap.get("coordinate_name") != "race_confirm.primary" or len(receipts) != 1):
            continue
        receipt = receipts[0]
        sha = result.get("frame_safety", {}).get("source_image_sha256")
        if (sha and receipt.get("outcome") == "confirmed" and receipt.get("source_sha256") == sha
                and receipt.get("source_path") == decision.get("evidence", {}).get("image")
                and all(receipt.get(k) == tap.get(k) for k in ("x", "y", "scaled"))):
            return True
    return False


def _confirmed_race_warning_pending(steps, run_root):
    """Continue this entry's warning, never an earlier race or uncertain input.

    The executor already confirmed this input. Read-only loading and the same
    denied warning may follow it, including when resuming that checkpoint.
    A later action/page ends this narrow confirmation scope. Expired working
    pixels are not required again; an existing changed source is rejected.
    """
    root = Path(run_root).resolve()
    for row in reversed(steps):
        result = row.get("result", {})
        decision = result.get("decision", {})
        if result.get("tap_outcome") in {"failed", "unknown", "pending"}:
            return False
        if _fixed_race_entry_confirmed([row]):
            if decision.get("reason") != "confirm_race_entry":
                return False  # This warning was already confirmed.
            try:
                source = Path(decision["evidence"]["image"]).resolve()
                sha = result["frame_safety"]["source_image_sha256"]
                if (not source.is_relative_to(root) or source == root
                        or not isinstance(sha, str) or len(sha) != 64
                        or any(c not in "0123456789abcdefABCDEF" for c in sha)):
                    return False
                return not source.exists() or (source.is_file()
                    and _file_sha256(source) == sha.lower())
            except (OSError, ValueError, KeyError, TypeError):
                return False
        if any(result.get(key) for key in ("tap_performed", "input_may_have_occurred", "input_receipts")):
            return False
        loading = (decision.get("action") == "wait"
                   and decision.get("route_state") in {"loading", "race_detail_loading"}
                   and transient_observation(result))
        warning = (result.get("performed") is False and decision.get("action") == "stop"
                   and result.get("reason") == "larc_adaptation_warning:confirmation_not_allowed"
                   and decision.get("evidence", {}).get("larc_adaptation_warning", {}).get("verified") is True)
        if not (loading or warning):
            return False
    return False


def _is_niel_warning_context(steps, *, require_named=False):
    """Recognize this race from its confirmed detail or preceding race-day entry."""
    detail_seen = False
    for row in reversed(steps):
        result = row.get("result", {})
        decision = result.get("decision", {})
        reason = decision.get("reason")
        if not detail_seen:
            if reason != "confirm_race_entry":
                continue
            detail_seen = True
        elif reason != "enter_race_from_race_day":
            continue
        visible = result.get("frame_safety", {}).get("visible_text", "")
        normalized = decision.get("evidence", {}).get("screen_text", {}).get("normalized_text", "")
        text = "".join(f"{visible} {normalized}".split())
        if "尼尔锦标" in text or "尼埃尔锦标" in text:
            return True
        if require_named or reason == "enter_race_from_race_day":
            return False
        if any(f"已攻克的难关{n}/5" in text for n in (3, 4, 5)):
            return True
    return False


def _restore_larc_exchange_pending(session, steps, run_root):
    """Recover an old stopped exchange's owner from its confirmed detail input."""
    for row in reversed(steps):
        result = row.get("result", {})
        decision = result.get("decision", {})
        if (larc_exchange_entry_released(decision)
                or decision.get("reason") in {"cancel_unverified_race_confirm", "leave_race_detail"}):
            session.pending_larc_exchange = None
            return None
        if result.get("input_may_have_occurred") or result.get("tap_outcome") in {"unknown", "pending", "failed"}:
            return None
        if not _fixed_race_entry_confirmed([row]):
            if result.get("performed") is True and decision.get("action") == "tap":
                return None
            continue
        text = "".join(str(result.get("frame_safety", {}).get("visible_text", "")).split())
        if not all(label in text for label in ("赛事详情", "凯旋门代表交流赛", "取消", "参赛")):
            continue
        try:
            source = Path(decision["evidence"]["image"]).resolve()
            if not source.is_relative_to(Path(run_root).resolve()):
                return None
            # The confirmed input above already binds this saved frame SHA.
            # Screenshot retention may have expired; do not demand its pixels again.
            sha = result["frame_safety"]["source_image_sha256"]
            proof = {"source": "larc_exchange.current_detail", "race_kind": "larc_exchange",
                     "source_image_sha256": sha}
            session.consume_target_race_entry()
            session.pending_larc_exchange = proof
            return proof
        except (OSError, ValueError, KeyError, TypeError):
            return None
    return dict(session.pending_larc_exchange) if session.pending_larc_exchange is not None else None


def _stopped_exchange_confirmation_resume(saved, run_root):
    last = (saved.get("steps") or [{}])[-1].get("result", {})
    if (saved.get("status") != "stopped" or saved.get("fan_goal") is not None
            or saved.get("current_input_receipts")
            or saved.get("stop_reason") != last.get("reason")
            or last.get("reason") not in {"race_confirm:target_verification_required",
                "larc_adaptation_warning:confirmation_not_allowed"}
            or last.get("performed") is not False or last.get("decision", {}).get("action") != "stop"
            or any(last.get(key) for key in ("tap_performed", "input_may_have_occurred", "input_receipts"))):
        return False
    return _restore_larc_exchange_pending(RaceRouteSession(), saved.get("steps", []), run_root) is not None


def _debut_retry_scope(rows):
    for row in rows:
        text=''.join(str(row.get('result',{}).get('frame_safety',{}).get('visible_text','')).split())
        if '初级新人战' in text and '出道前' in text:return True
    return False


def _clock_usage(steps):
    paid=free=0
    for row in steps:
        result=row.get('result',{});decision=result.get('decision',{})
        if result.get('performed') is not True or decision.get('reason')!='retry_lost_race':continue
        proof=decision.get('evidence',{}).get('clock_retry',{})
        if type(proof.get('before')) is int and type(proof.get('after')) is int:
            delta=proof['before']-proof['after']
            paid+=max(0,delta);free+=int(delta==0 and proof.get('free') is True)
    return {'clock_items_committed':paid,'clock_free_retries':free}


def _live_clock_session(source):
    state = source.get('clock_retry_state')
    if state is None:
        return RaceRouteSession(result_transition_pending=source.get('entered') is True), _clock_usage([])
    scope_cut = (source.get('cut_debut_race') is True and isinstance(state, dict)
        and state.get('cut_debut_race') is True)
    scope_ordinary = (source.get('ordinary_clock_retry') is True and isinstance(state, dict)
        and state.get('ordinary_clock_retry') is True)
    if source.get('entered') is not True or not (scope_cut or scope_ordinary):
        raise ValueError('live_debut_clock_state_unverified')
    paid, free = state.get('clock_items_committed'), state.get('clock_free_retries')
    retries = state.get('clock_retries_used')
    if (any(type(v) is not int or v < 0 for v in (paid, free, retries))
            or paid + free != retries):
        raise ValueError('live_debut_clock_usage_invalid')
    session = RaceRouteSession(result_transition_pending=True, clock_retries_used=retries,
        last_clock_retry_remaining=state.get('last_clock_retry_remaining'),
        clock_retry_entry_pending=state.get('clock_retry_entry_pending', False),
        clock_retry_declined=state.get('clock_retry_declined', False))
    return session, {'clock_items_committed': paid, 'clock_free_retries': free}


def _cumulative_clock_usage(steps, baseline):
    current = _clock_usage(steps)
    return {key: current[key] + baseline.get(key, 0) for key in current}


def _confirmed_result_repeat_resume(saved):
    rows = saved.get('steps', [])
    last = rows[-1].get('result', {}) if rows else {}
    receipts = saved.get('current_input_receipts', [])
    return bool(saved.get('status') == 'blocked'
        and saved.get('stop_reason') == 'repeated_tap_limit_reached'
        and _fixed_race_entry_confirmed(rows)
        and last.get('reason') == 'race_result_continue' and last.get('performed') is True
        and receipts and all(item.get('outcome') == 'confirmed' for item in receipts))


def _fan_shortfall_list_resume(saved, last):
    """Old closed-entry stops are safe to reobserve, never replay an input."""
    if (saved.get("status") != "stopped" or saved.get("fan_goal") is not None
            or saved.get("fan_race_receipt") or saved.get("current_input_receipts")
            or saved.get("stop_reason") != "fan_goal_shortfall:entry_not_allowed"
            or last.get("reason") != saved.get("stop_reason") or last.get("performed") is not False
            or last.get("decision", {}).get("action") != "stop"
            or last.get("decision", {}).get("tap")
            or any(last.get(k) for k in ("tap_performed", "input_may_have_occurred", "input_receipts"))):
        return False
    return all(row.get("result", {}).get("tap_outcome") not in {"failed", "unknown", "pending"}
        and (not row.get("result", {}).get("input_may_have_occurred")
             or bool(row.get("result", {}).get("input_receipts")))
        and all(r.get("outcome") == "confirmed" for r in row.get("result", {}).get("input_receipts", []))
        for row in saved.get("steps", []))
