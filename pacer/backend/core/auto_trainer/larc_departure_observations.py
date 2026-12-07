"""Bind observed gains, past menus, SS offers and Mei outings to their source turn."""
from __future__ import annotations


def lower_bound(hooks, tab, gains, current_stats, numeric, unread_attributes, verified_zero=()):
    """Convert an already validated numeric verdict to a current-only vector."""
    if not unread_attributes or any(key not in hooks.TRAINING_TYPES for key in unread_attributes):
        return None
    if numeric.get("usable") is not True or numeric.get("failure_rate_verified") is not True:
        return None
    primary = numeric.get("primary_gain")
    if type(primary) is not int or primary < 0 or tab in unread_attributes:
        return None
    used = {key: value for key, value in gains.items() if key in hooks.STAT_KEYS}
    verified = numeric.get("verified_gains") or {}
    if set(used).intersection(unread_attributes) or any(
        type(value) is not int or value < 0 or verified.get(key) != value for key, value in used.items()
    ):
        return None
    pt = used.get("skill_pt")
    if type(pt) is not int or used.get(tab, 0) != primary:
        return None
    known = {key: used[key] for key in hooks.TRAINING_TYPES if key in used}
    for key in verified_zero:
        if key not in unread_attributes:
            known.setdefault(key, 0)
    known.setdefault(tab, primary)
    mask = {key: key not in known for key in hooks.TRAINING_TYPES}
    return (
        {key: hooks.raw_gain(current_stats[key], known.get(key, 0)) for key in hooks.TRAINING_TYPES},
        pt,
        {
            "basis": hooks.BASIS,
            "unknown_gain_mask": mask,
            "verified_display_gains": {**known, "skill_pt": pt},
            "unread_gain_attributes": sorted(set(unread_attributes)),
        },
    )


def complete_current_sample(hooks, state, sample):
    """Build a local copy for the H request. The historical sample stays strict."""
    from core.auto_trainer.larc_candidate_quality import _has_verified_zero_column, numeric_evidence
    from core.auto_trainer.larc_gain_evidence import gain_evidence

    raw, points, evidence = {}, {}, {}
    for candidate in state.training_options:
        tab = candidate.training_type
        if tab in sample["raw_gains"]:
            continue
        reading = gain_evidence(candidate)
        if reading["unverified_used_attributes"] or not reading["unresolved_rows"]:
            continue
        unread = [row["attribute"] for row in reading["unresolved_rows"]]
        data = candidate.raw_data.get("stats_gain_ocr") or {}
        columns = data.get("columns", [])
        zeros = [
            key
            for key in hooks.TRAINING_TYPES
            if key not in candidate.stats_gain and _has_verified_zero_column(data, columns, key)
        ]
        numeric = numeric_evidence(candidate, current_stats=getattr(state, 'current_stats', None))
        partial = hooks.lower_bound(tab, candidate.stats_gain, state.current_stats, numeric, unread, zeros)
        if partial is not None:
            raw[tab], points[tab], evidence[tab] = partial
    if not evidence:
        return sample, evidence
    return (
        {
            **sample,
            "raw_gains": {**sample["raw_gains"], **raw},
            "skill_points": {**sample["skill_points"], **points},
        },
        evidence,
    )


def _context(hooks, state):
    from core.auto_trainer.larc_tail263.production import _context as current_context

    cc = current_context(state)
    run = hooks.retained._source(state)
    growth = (state.scenario_state or {}).get("larc_growth_observation") or {}
    gs = growth.get("source") or {}
    main_hash = growth.get("source_frame_sha256")
    main_bound = (
        growth.get("status") == "accepted"
        and growth.get("turn_index") == state.turn
        and (growth.get("run_session_id") == run or (gs.get("run_session_id") == run and gs.get("turn_index") == state.turn))
        and isinstance(main_hash, str)
        and bool(main_hash)
        and (not gs or gs.get("sha256") == main_hash)
        and type(growth.get("adaptation_points")) is int
        and growth["adaptation_points"] >= 0
    )
    if main_bound and cc.get("status") == "accepted" and cc.get("run_session_id") == run and hooks.retained.levels(cc.get("levels")):
        cc.update(
            points=growth["adaptation_points"],
            balance_current=True,
            basis="same_turn_accepted_main_growth_AP_and_same_run_confirmed_owned_levels",
            balance_source={"run_session_id": run, "turn_index": state.turn, "sha256": main_hash},
        )
    if not (
        cc.get("status") == "accepted"
        and cc.get("run_session_id") == run
        and cc.get("through_turn") == state.turn
        and hooks.retained.levels(cc.get("levels"))
        and cc.get("balance_current") is True
        and hooks.number(cc.get("points"))
        and cc["points"] >= 0
    ):
        raise ValueError("accepted_current_owned_and_wallet_required")
    return cc


def _past_records(hooks, state, run):
    from core.auto_trainer.larc_phase_memory_io import _planned

    context = state.scenario_state or {}
    history = context.get("larc_attribute_inputs") or {}
    domestic = []
    if history.get("run_session_id") == run:
        for sample in history.get("training_history", []):
            rec = hooks.deepcopy(sample)
            if rec.get("run_session_id") != run:
                continue
            turn = rec.get("turn_index")
            day = hooks.CAL.period_ordinal(rec.get("period") or {})
            if type(turn) is not int or turn >= state.turn or day is None or hooks.CAL.is_overseas(day) or _planned(rec):
                continue
            rec["calendar_ordinal"] = day
            domestic.append(rec)
    archive = context.get("larc_first_expedition_reference") or {}
    camp = []
    if archive.get("run_session_id") == run:
        for rec in archive.get("records", []):
            if (
                rec.get("run_session_id") == run
                and type(rec.get("turn_index")) is int
                and rec["turn_index"] < state.turn
                and rec.get("calendar_ordinal") in (36, 37, 38, 39, 41)
                and not _planned(rec)
            ):
                camp.append(hooks.deepcopy(rec))
    return domestic[-8:], camp


def _menus(hooks, records, state, owned, expectation, dest, capacity):
    """Formal gain/cost projection of complete strict-past joint layouts."""
    from core.auto_trainer.larc_training_forecast import project_gains

    run = hooks.retained._source(state)
    output, skipped = [], []
    for rec in records:
        try:
            old_owned = rec.get("known_owned_levels")
            if not hooks.retained.levels(old_owned):
                raise ValueError("past_owned_unknown")
            actions = []
            for tab in hooks.TABS:
                old = hooks.deepcopy((rec.get("forecast_metadata") or {}).get(tab) or {})
                energy = old.get("energy_observation") or {}
                es = energy.get("source") or {}
                risk = (rec.get("risk_observations") or {}).get(tab) or {}
                rs = risk.get("source") or {}
                if (
                    energy.get("status") != "accepted"
                    or energy.get("unit") != "points"
                    or not all(es.get(k) == rs.get(k) and es.get(k) is not None for k in ("run_session_id", "turn_index", "sha256"))
                    or es.get("run_session_id") != run
                    or es.get("turn_index") != rec["turn_index"]
                    or not hooks.number(risk.get("failure_rate"))
                    or not hooks.number(old.get("expectation"))
                ):
                    raise ValueError("past_energy_risk_expectation_source_unknown")
                request = energy.get("requested_delta_points")
                if request is None and energy.get("clipped") is False:
                    request = energy.get("applied_delta_points")
                before = energy.get("before_points")
                if (
                    not isinstance(request, (tuple, list))
                    or len(request) != 2
                    or not all(hooks.number(v) for v in request)
                    or not isinstance(before, (tuple, list))
                    or len(before) != 2
                    or not all(hooks.number(v) for v in before)
                ):
                    raise ValueError("past_HP_anchor_or_request_unknown")
                raw = rec["raw_gains"][tab]
                if set(raw) != set(hooks.TABS) or any(not hooks.number(raw[k]) for k in hooks.TABS):
                    raise ValueError("past_complete_five_gain_columns_required")
                gains = {k: hooks.display_gain(state.current_stats[k], raw[k]) for k in hooks.TABS}
                gains["skill_pt"] = rec["skill_points"][tab]
                old.update(period=rec["period"], levels=list(old_owned), purchase_v3=True)
                target = {**old, "period": hooks.CAL.period_at(dest), "levels": list(owned), "expectation": expectation}
                pg, report = project_gains(state.current_stats, gains, tab, old, target)
                hp = min(request)
                hp *= report["cost_factor"] if hp < 0 else 1
                level = risk.get("public_training_level")
                if level is None:
                    level = 6
                actions.append(
                    hooks._effect_packet(
                        {"run_session_id": run, "turn_index": rec["turn_index"]},
                        "future:" + tab,
                        "train",
                        [hooks.raw_gain(state.current_stats[k], pg[k]) for k in hooks.TABS],
                        pg["skill_pt"],
                        hp,
                        p_percent=risk["failure_rate"],
                        training_type=tab,
                        anchor_hp_points=sum(before) / 2,
                        training_level_prior=level,
                        assumptions=[
                            "strict_past_layout_not_future_page",
                            "formal_project_gains_estimate",
                            "conservative_HP_range_endpoint",
                            "JP_level6_prior_if_public_level_unknown",
                        ],
                    )
                )
            output.append(
                {
                    "source_id": "past-T" + str(rec["turn_index"]) + "-to-" + str(dest),
                    "source": {"run_session_id": run, "turn_index": rec["turn_index"]},
                    "source_calendar": rec["calendar_ordinal"],
                    "actions": actions,
                }
            )
        except (ValueError, TypeError, KeyError, IndexError) as exc:
            skipped.append({"turn": rec.get("turn_index"), "reason": str(exc)})
    return output[-5:], skipped


def _ss(hooks, state, preview, source, comparison=None):
    from core.auto_trainer.larc_recovery import ss_recovery
    from core.auto_trainer.larc_ss_visible import ss_adaptation_income_quote, ss_victory_evidence, visible_ss_participants

    if not isinstance(preview, dict) or preview.get("status") != "accepted":
        raise ValueError("SS_preview_pending_keep_original_comparison")
    ps = preview.get("source") or (preview.get("participants_observation") or {}).get("source") or {}
    if ps.get("run_session_id") != source["run_session_id"] or ps.get("turn_index") != state.turn or not ps.get("sha256"):
        raise ValueError("current_SS_preview_source_unbound")
    count = preview.get("ready_count")
    if type(count) is not int or not 0 <= count <= 5:
        raise ValueError("SS_ready_count_unknown")
    result = {"ready_count_lower_bound": count, "held_offer": None, "held_member_count": None}
    if count != 5:
        return result
    rows = visible_ss_participants(preview)
    gains = preview.get("stats_gain") or {}
    if (
        len(rows) != 5
        or not ss_victory_evidence(preview)["guaranteed"]
        or any(not hooks.number(gains.get(k)) or gains[k] < 0 for k in (*hooks.TABS, "skill_pt"))
        or any((r.get("current_reward") or {}).get("status") != "accepted" for r in rows)
    ):
        raise ValueError("full_SS_complete_guaranteed_preview_unavailable_keep_original")
    recovery = ss_recovery(preview)
    income_quote = ss_adaptation_income_quote(preview)
    income = income_quote["conditional_amount"] if income_quote is not None else None
    comparison = comparison or {}
    result.update(
        held_member_count=5,
        ss_income_quote=income_quote,
        held_offer=hooks._effect_packet(
            source,
            "ss.full",
            "ss",
            [hooks.raw_gain(state.current_stats[k], gains[k]) for k in hooks.TABS],
            gains["skill_pt"],
            recovery["points"],
            cap_delta_points=recovery["max_increase"],
            conditional_income_points=income,
            baseline_score=comparison.get("score"),
            components=hooks.deepcopy(comparison.get("components") or {}),
            assumptions=[
                "accepted_current_full5_only",
                "host_ss_recovery_rule_not_future_observed_reward",
                "conditional_SS_AP:" + (income_quote["basis"] if income_quote else "unknown"),
                "one_current_offer_token_no_generated_offer_without_past_receipt",
            ],
        ),
    )
    return result


def _mei(hooks, state, rows, source):
    from core.auto_trainer.larc_friend_outing import (
        bound_outing_inputs,
        bound_outing_packet,
        bound_outing_progress,
        outing_effects,
    )
    from core.auto_trainer.run_support_profile import outing_inputs

    packet = bound_outing_packet(state)
    progress_only = packet is None
    if progress_only:
        if any(not hooks.is_hard_rejected(r) and r.get("action_id", "").startswith("outing.satake_mei.") for r in rows):
            raise ValueError("eligible_Mei_packet_unavailable")
        packet = bound_outing_progress(state)
        if packet is None:
            return {"unlocked": False, "completed": None, "next_stages": []}
        bonuses = outing_inputs(packet["support_card_profile"], packet["run_session_id"], confirmed_outing=True) or {}
    else:
        bonuses = bound_outing_inputs(packet) or {}
    stages = []
    byid = {r.get("action_id"): r for r in rows}
    for stage in range(packet["completed"] + 1, 6):
        fx = outing_effects(stage, recovery_bonus=bonuses.get("recovery"), event_bonus=bonuses.get("event"))
        aid = "outing.satake_mei." + str(stage)
        row = byid.get(aid) or {}
        stages.append(
            hooks._effect_packet(
                source,
                aid,
                "mei_outing",
                [hooks.raw_gain(state.current_stats[k], fx["stats"].get(k, [0, 0])[0]) for k in hooks.TABS],
                0,
                fx["vitality_points"][0],
                mei_stage=stage,
                allowed=(progress_only or (aid in byid and not hooks.is_hard_rejected(row))) if stage == packet["completed"] + 1 else True,
                baseline_score=row.get("score"),
                components=hooks.deepcopy(row.get("components") or {}),
                support_effect_resolution=hooks.deepcopy(bonuses.get("resolution") or {}),
                assumptions=[
                    "continuous_confirmed_Mei_stage",
                    "resolved_support_effects_are_planning_inputs_not_observed_rewards",
                ],
            )
        )
    return {
        "status": "accepted",
        "source": source,
        "unlocked": True,
        "completed": packet["completed"],
        "next_stages": stages,
        **({"current_outing_unavailable": True} if progress_only else {}),
    }
