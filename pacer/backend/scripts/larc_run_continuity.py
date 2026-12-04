"""Career fingerprints and stale takeover-ledger reconciliation.

Functions with a hooks argument resolve dependencies through the calling
runner, preserving its patchable public and private attributes.
"""
from __future__ import annotations

import logging


_PHASE_MIN_ORDINALS = {
    "first_exchange": 22,
    "first_expedition": 35,
    "first_overseas_race": 36,
    "first_overseas_race_defer_language": 36,
    "first_overseas_race_defer_power": 36,
    "first_overseas_race_defer_power_language": 36,
    "speed_expedition": 36,
    "power_expedition": 36,
    "stamina_expedition": 36,
    "guts_expedition": 36,
    "french_three": 36,
    "expedition_skill_pt": 36,
    "courage_three": 36,
    "willpower_three": 36,
    "first_arc": 42,
    "first_arc_defer_language": 42,
    "foy_prelude": 59,
    "final_arc": 60,
    "champion_dream_two": 60,
}


def _phase_min_ordinal(hooks, phase: str) -> int:
    return max((hooks._PHASE_MIN_ORDINALS.get(part, 0) for part in str(phase).split("+")), default=0)


def _valid_stats_snapshot(stats) -> dict[str, int] | None:
    if not isinstance(stats, dict):
        return None
    keys = ("speed", "stamina", "power", "guts", "wisdom")
    out = {}
    for key in keys:
        val = stats.get(key)
        if type(val) is not int or val < 0:
            return None
        out[key] = val
    return out


def _clear_stale_adaptations_for_year1_takeover(hooks, ctx, summary, save_summary, *, phases=None):
    """Invalidate stale cached adaptation completions once after a live takeover."""
    session_dir = ctx.root / "session"
    index_path = session_dir / "larc_adaptation_ready.json"
    index = {}
    if index_path.is_file():
        try:
            loaded = hooks._read(index_path)
            if isinstance(loaded, dict):
                index = loaded
        except (OSError, ValueError, TypeError):
            index = {}
    index_valid = (
        isinstance(index, dict)
        and index.get("run_session_id") == ctx.run_id
        and index.get("device") == ctx.progress["device"]
    )
    if phases is None:
        extra = (
            list((index.get("phases") or {}).keys()) + list((index.get("partial_phases") or {}).keys())
            if isinstance(index, dict)
            else []
        )
        target_phases = tuple(dict.fromkeys([*hooks.PHASE_SLOT_COUNTS, *extra]))
    else:
        target_phases = tuple(phases)
    index_changed = False
    cleared = []
    archived_files = False
    archive_dir = session_dir / "live_takeover_history" / f"year1_recheck_{hooks.time_ns()}"
    ready_cache = getattr(ctx, "ready_adaptations", None)
    for phase in target_phases:
        session_path = session_dir / f"larc_adaptation_{phase}.json"
        if session_path.is_file():
            try:
                loaded_session = hooks.LarcAdaptationSession.load(session_path, ctx.run_id)
                if loaded_session.stage in {"submission_pending", "awaiting_result"}:
                    continue
            except (OSError, ValueError, KeyError, TypeError):
                logging.getLogger(__name__).warning("Archiving unreadable adaptation session %s", phase, exc_info=True)
            archive_dir.mkdir(parents=True, exist_ok=True)
            session_path.replace(archive_dir / session_path.name)
            archived_files = True
            cleared.append(phase)
        if isinstance(ready_cache, dict) and phase in ready_cache:
            ready_cache.pop(phase, None)
            cleared.append(phase)
        if index_valid:
            phases_map = index.get("phases")
            if isinstance(phases_map, dict) and phase in phases_map:
                phases_map.pop(phase, None)
                index_changed = True
                cleared.append(phase)
            partial_map = index.get("partial_phases")
            if isinstance(partial_map, dict) and phase in partial_map:
                partial_map.pop(phase, None)
                index_changed = True
                cleared.append(phase)
    if index_valid and index_changed:
        hooks._atomic_write_json(index_path, index)
    ctx.live_takeover_year1_adapt_recheck = False
    unique_cleared = sorted(set(cleared))
    if unique_cleared:
        summary["live_takeover_year1_adaptation_recheck"] = {
            "cleared_phases": unique_cleared,
            "archive": str(archive_dir) if archived_files else None,
        }
        save_summary()
    return unique_cleared


def _load_prior_career_fingerprint(hooks, ctx):
    from core.auto_trainer.larc_calendar import period_ordinal

    fp_path = ctx.root / "session/larc_career_fingerprint.json"
    if fp_path.is_file():
        try:
            loaded = hooks._read(fp_path)
            if isinstance(loaded, dict) and loaded.get("run_session_id") == ctx.run_id:
                return loaded
        except (OSError, ValueError, TypeError):
            logging.getLogger(__name__).debug("Could not read prior career fingerprint", exc_info=True)

    current_segment = getattr(ctx, "segment_root", None)
    max_ordinal = None
    last_ordinal = None
    last_period = None
    last_stats = None
    last_turn = None
    try:
        candidates = sorted(ctx.root.glob("autonomous_*/summary.json"), key=lambda p: p.parent.name)
    except OSError:
        candidates = []
    for summary_path in candidates:
        if current_segment is not None and summary_path.parent == current_segment:
            continue
        try:
            doc = hooks._read(summary_path)
        except (OSError, ValueError, TypeError):
            continue
        if not isinstance(doc, dict) or doc.get("run_session_id") != ctx.run_id:
            continue
        for row in doc.get("turns") or []:
            if not isinstance(row, dict):
                continue
            before = row.get("before") or {}
            per = before.get("period")
            ord_val = period_ordinal(per) if isinstance(per, dict) else None
            stats = hooks._valid_stats_snapshot(before.get("current_stats"))
            if ord_val is not None:
                max_ordinal = ord_val if max_ordinal is None else max(max_ordinal, ord_val)
                last_ordinal = ord_val
                last_period = hooks.deepcopy(per)
            if stats is not None:
                last_stats = stats
            if type(row.get("turn_index")) is int:
                last_turn = row["turn_index"]
    if max_ordinal is None and last_stats is None:
        return None
    return {
        "schema_version": "larc_career_fingerprint.v1",
        "run_session_id": ctx.run_id,
        "max_ordinal": max_ordinal,
        "last_ordinal": last_ordinal,
        "last_period": last_period,
        "last_stats": last_stats,
        "last_turn": last_turn,
    }


def _record_career_fingerprint(hooks, ctx, provider):
    from core.auto_trainer.larc_calendar import period_ordinal

    period_wrap = provider.get("larc_period") or {}
    if period_wrap.get("status") != "verified":
        return
    obs_period = period_wrap.get("value") or {}
    obs_ord = period_ordinal(obs_period)
    obs_stats = hooks._valid_stats_snapshot((provider.get("state_context") or {}).get("current_stats"))
    fp_path = ctx.root / "session/larc_career_fingerprint.json"
    existing_max = None
    if fp_path.is_file():
        try:
            prev = hooks._read(fp_path)
            if isinstance(prev, dict) and prev.get("run_session_id") == ctx.run_id:
                existing_max = prev.get("max_ordinal")
        except (OSError, ValueError, TypeError):
            existing_max = None
    if obs_ord is not None and type(existing_max) is int:
        max_ordinal = max(existing_max, obs_ord)
    elif obs_ord is not None:
        max_ordinal = obs_ord
    else:
        max_ordinal = existing_max
    payload = {
        "schema_version": "larc_career_fingerprint.v1",
        "run_session_id": ctx.run_id,
        "device": ctx.progress["device"],
        "max_ordinal": max_ordinal,
        "last_ordinal": obs_ord,
        "last_period": hooks.deepcopy(obs_period),
        "last_stats": obs_stats,
        "last_turn": ctx.progress.get("next_turn"),
    }
    hooks._atomic_write_json(fp_path, payload)


def _detect_career_discontinuity(hooks, ctx, provider, prior):
    from core.auto_trainer.larc_calendar import period_ordinal

    reasons = []
    period_wrap = provider.get("larc_period") or {}
    obs_period = (period_wrap.get("value") or {}) if period_wrap.get("status") == "verified" else {}
    obs_ord = period_ordinal(obs_period) if obs_period else None
    obs_stats = hooks._valid_stats_snapshot((provider.get("state_context") or {}).get("current_stats"))

    if isinstance(prior, dict):
        prior_max = prior.get("max_ordinal")
        prior_last_period = prior.get("last_period") or {}
        if (type(prior_max) is int and obs_ord is not None and obs_ord < prior_max) or (
            prior_last_period.get("pre_debut") is False and obs_period.get("pre_debut") is True
        ):
            reasons.append("date_regressed")
        prev_stats = hooks._valid_stats_snapshot(prior.get("last_stats"))
        if prev_stats is not None and obs_stats is not None:
            any_drop = any(obs_stats[k] <= prev_stats[k] - 60 for k in prev_stats)
            sum_drop = sum(obs_stats.values()) <= sum(prev_stats.values()) - 80
            same_day_jump = (
                type(prior.get("last_ordinal")) is int
                and obs_ord == prior["last_ordinal"]
                and (
                    abs(sum(obs_stats.values()) - sum(prev_stats.values())) >= 120
                    or any(abs(obs_stats[k] - prev_stats[k]) >= 80 for k in prev_stats)
                )
            )
            if any_drop or sum_drop or same_day_jump:
                reasons.append("stats_discontinuity")

    index_path = ctx.root / "session/larc_adaptation_ready.json"
    if obs_ord is not None and index_path.is_file():
        try:
            index = hooks._read(index_path)
            if (
                isinstance(index, dict)
                and index.get("run_session_id") == ctx.run_id
                and index.get("device") == ctx.progress["device"]
            ):
                cached_phases = list((index.get("phases") or {}).keys()) + list((index.get("partial_phases") or {}).keys())
                if any(hooks._phase_min_ordinal(phase) > obs_ord for phase in cached_phases):
                    reasons.append("cached_adaptation_ahead_of_date")
        except (OSError, ValueError, TypeError):
            logging.getLogger(__name__).debug("Could not check adaptation dates", exc_info=True)

    if obs_period.get("year_index") == 1 or obs_period.get("pre_debut") is True:
        reasons.append("year1_takeover")
    return reasons


def _reconcile_live_takeover_career_continuity(hooks, ctx, provider, summary, save_summary):
    """Invalidate stale adaptation and outing ledgers when live-takeover detects another career or Year-1 state."""
    prior = hooks._load_prior_career_fingerprint(ctx)
    reasons = hooks._detect_career_discontinuity(ctx, provider, prior)
    if not reasons:
        ctx.live_takeover_year1_adapt_recheck = False
        return None
    cross_career = any(
        r in {"date_regressed", "cached_adaptation_ahead_of_date", "stats_discontinuity"} for r in reasons
    )
    cleared_adaptations = hooks._clear_stale_adaptations_for_year1_takeover(ctx, summary, save_summary)
    growth_cache = getattr(ctx, "growth_checks", None)
    if isinstance(growth_cache, set):
        growth_cache.clear()
    ctx.incomplete_first_arc_accepted = False

    session_dir = ctx.root / "session"
    archive_dir = session_dir / "live_takeover_history" / f"career_reset_{hooks.time_ns()}"
    archived_other = []

    def archive_file(path: Path) -> bool:
        if not path.is_file():
            return False
        archive_dir.mkdir(parents=True, exist_ok=True)
        path.replace(archive_dir / path.name)
        archived_other.append(path.name)
        return True

    cleared_mei_outing = False
    outing_path = session_dir / "larc_friend_outing.json"
    if outing_path.is_file():
        should_reset_outing = cross_career
        if not should_reset_outing and "year1_takeover" in reasons:
            try:
                outing_doc = hooks._read(outing_path)
                should_reset_outing = bool(
                    isinstance(outing_doc, dict)
                    and ((outing_doc.get("completed") or 0) > 0 or outing_doc.get("unlocked") is True)
                )
            except (OSError, ValueError, TypeError):
                should_reset_outing = True
        if should_reset_outing:
            cleared_mei_outing = archive_file(outing_path)

    if cross_career:
        from core.auto_trainer.larc_expectation_history import EXPECTATION_FILE
        # An older installation may only have tab history. Mark the career
        # boundary even when there is no expectation checkpoint to archive.
        if (session_dir / "larc_attribute_history.json").is_file():
            archive_dir.mkdir(parents=True, exist_ok=True)
        archive_file(session_dir / EXPECTATION_FILE)
        archive_file(session_dir / "larc_action_history.json")
        archive_file(session_dir / "larc_career_fingerprint.json")
        support_path = session_dir / "larc_support_skill_startup.json"
        if support_path.is_file():
            try:
                sup_doc = hooks._read(support_path)
                if not isinstance(sup_doc, dict) or sup_doc.get("status") != "pending_purchase":
                    archive_file(support_path)
            except (OSError, ValueError, TypeError):
                archive_file(support_path)

    result = {
        "reasons": reasons,
        "cleared_adaptations": cleared_adaptations,
        "cleared_mei_outing": cleared_mei_outing,
        "archived_files": archived_other,
        "archive": str(archive_dir) if archived_other else None,
    }
    summary["live_takeover_career_reset"] = result
    save_summary()
    return result
