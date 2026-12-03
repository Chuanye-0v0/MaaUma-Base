"""Assemble production departure requests and their expedition schedules."""
from __future__ import annotations


def _bind_ss_deadline(hooks, ss, day, deadline):
    limit = deadline.get("max_deferred_main_actions")
    debt = 0 if ss["held_offer"] is None else deadline.get("deferred_main_actions")
    if deadline.get("force_current_ss"):
        limit, debt = 0, 0
    if limit is not None and (type(debt) is not int or debt < 0):
        raise ValueError("existing_SS_deadline_debt_unknown")
    ss["deadline_obligation"] = {
        "enforced": limit is not None,
        "max_deferrals": limit,
        "already_deferred": debt,
        "scope_days": list(hooks.CAL.free_action_days(day, 36 if day < 36 else 60)),
    }


def _first_camp_contracts(
    hooks, request, state, goal, day, owned, source, foreign_sources, expectation, capacity,
):
    from core.auto_trainer.larc_recovery_routes import terminal_energy_weight

    coefficient = terminal_energy_weight(
        state,
        goal,
        {
            "kind": "rolling_recovery",
            "steps": len(tuple(hooks.CAL.free_action_days(day, 42))) - 1,
            "action_calendar": [{"period": hooks.CAL.period_at(41)}],
        },
    )
    request["terminal_energy_contract"] = {
        "legacy_coefficient": coefficient,
        "basis": "existing_formal_rolling_continuation_after_first_camp41",
    }
    try:
        compare_menus = day in (34, 35)
        policy = hooks._first_entry_policy(state, owned, source, compare_menus=compare_menus, goal=goal)
        request["entry_investment_policy"] = policy
        request["menus_by_owned"] = [
            {
                "owned_levels": list(levels),
                "overseas": hooks._menus(foreign_sources, state, list(levels), expectation, 36, capacity)[0],
            }
            for levels in sorted({tuple(p["targets"]) for p in policy["alternatives"]})
        ]
    except (ValueError, TypeError, KeyError) as exc:
        return str(exc)
    return None


def _final_camp_schedule(hooks, request, assumed, owned, day, mei):
    terminal = assumed["terminal"]
    schedule = hooks.K.normal_schedule(final_level=owned[9], **terminal)
    request["scheduled_events"] = [
        {
            "calendar": e.calendar,
            "label": e.label,
            "condition": "condition_on_normal_settlement" if e.calendar == 66 else "condition_on_normal_progress",
            "stats_gain": list(e.stats_gain),
            "stats_unit": e.stats_unit,
            "Pt": e.pt,
            "HP_points": e.hp_points,
            "capacity_points": e.cap_points,
            "basis": e.basis + ";" + e.condition,
        }
        for e in schedule
        if e.calendar > day
    ]
    if mei["unlocked"] and mei["completed"] < 5:
        before = hooks.K.normal_schedule(final_level=owned[9], **{**terminal, "mei_unlocked": True, "mei_completed": False})
        after = hooks.K.normal_schedule(final_level=owned[9], **{**terminal, "mei_unlocked": True, "mei_completed": True})
        a = next(e for e in before if e.label.startswith("Mei_ending"))
        b = next(e for e in after if e.label.startswith("Mei_ending"))
        request["terminal_mei_completion_bonus"] = {
            "calendar": 66,
            "base_mei_completed": False,
            "condition": "condition_on_normal_settlement",
            "stats_unit": "raw",
            "stats_gain": [y - x for x, y in zip(a.stats_gain, b.stats_gain)],
            "Pt": b.pt - a.pt,
            "basis": "retained263_completed_minus_uncompleted_Mei_ending_delta",
        }


def build_request(hooks, state, goal, baseline, *, ss_preview, ss_comparison=None):
    from core.auto_trainer.larc_attribute_plan import effective_attribute_options, history_sample
    from core.auto_trainer.larc_score_tuning import explicit_action_scoring
    from core.auto_trainer.larc_energy_observation import training_energy_observation
    from core.auto_trainer.larc_opening import LarcOpeningStrategy
    from core.auto_trainer.larc_phase import phase_weights
    from core.auto_trainer.larc_risk import risk_value
    from core.auto_trainer.larc_ss_deadline import deadline_status
    from core.auto_trainer.larc_strategy_rules import pre_expedition_energy_spec
    from core.auto_trainer.larc_tail263.production import _incomes, scenario

    if not hooks.in_scope(state, goal):
        raise ValueError("outside1.8_departure_scope")
    failure_limit = LarcOpeningStrategy.failure_limit(goal, state)
    if not hooks.number(failure_limit) or not 0 <= failure_limit <= 100:
        raise ValueError("configured_risk_limit_must_be_percent_0_to_100")
    context = state.scenario_state or {}
    if context.get("simulation") or "simulation_truth" in context:
        raise ValueError("real_semantic_state_required_no_model_truth")
    if baseline.action not in ("train", "rest", "outing"):
        raise ValueError("original_stop_or_handoff_preserved")
    rows = baseline.scored_candidates
    if explicit_action_scoring(goal, rows):
        raise ValueError("explicit_action_scoring_preserved")
    bind = hooks.binding(state, goal)
    run, turn = bind["run_session_id"], state.turn
    source = {"run_session_id": run, "turn_index": turn}
    day = hooks.CAL.period_ordinal(context["larc_period"]["value"])
    unreadable = hooks.retained.unreadable_failure_exclusions(state)
    if unreadable:
        return None, {"current_forecast_exclusions": unreadable}
    cc = hooks._context(state)
    owned = cc["levels"]
    assumed = scenario(state, goal)
    capacity = assumed["capacity_points"]
    current = history_sample(state)
    current_gain_evidence = {}
    if day < 36:
        current, current_gain_evidence = hooks.complete_current_sample(state, current)
    hooks.retained._accepted_current({"status": "accepted", "run_session_id": run, "sample": current}, run, turn, state)
    byid = {r.get("action_id"): r for r in rows}
    incomes = _incomes(state)
    actions = []
    from core.auto_trainer.larc_strategy_extension import active_provider

    provider = active_provider()
    omitted_unbound = set()
    omit_ineligible = provider.departure_omit_ineligible_unbound(hooks.params_for_goal(goal))
    for candidate in state.training_options:
        tab = candidate.training_type
        row = byid.get(candidate.action_id)
        if row is None or row.get("failure_rate") != candidate.failure_rate:
            raise ValueError("current_baseline_pool_mismatch:" + tab)
        if training_energy_observation(candidate, state).get("status") != "accepted":
            # Skip an unreadable candidate only when already ineligible under failure caps and enabled.
            if omit_ineligible and (
                hooks.is_hard_rejected(row)
                or (hooks.number(candidate.failure_rate) and candidate.failure_rate > failure_limit)
            ):
                omitted_unbound.add(candidate.action_id)
                continue
            raise ValueError("current_energy_capture_unbound:" + tab)
        feature = (row.get("features") or {}).get("newly_full") or {}
        newly = feature.get("known_value")
        newly = newly if type(newly) is int and 0 <= newly <= 15 else 0
        gain_basis = current_gain_evidence.get(tab)
        actions.append(
            hooks._effect_packet(
                source,
                candidate.action_id,
                "train",
                [current["raw_gains"][tab][k] for k in hooks.TABS],
                current["skill_points"][tab],
                hooks.retained._current_hp(candidate, run, turn, capacity),
                p_percent=candidate.failure_rate,
                allowed=not hooks.is_hard_rejected(row) and candidate.failure_rate <= failure_limit,
                training_type=tab,
                components=hooks.deepcopy(row.get("components") or {}),
                baseline_score=row.get("score"),
                newly_full_lower_bound=newly,
                newly_full_basis="same_current_visible_newly_full_feature_lower_bound",
                conditional_income_points=(incomes.get(candidate.action_id) or {}).get("conditional_amount"),
                **({"current_gain_evidence": gain_basis, "assumptions": [gain_basis["basis"]]} if gain_basis else {}),
            )
        )
    rest = byid.get("rest.normal")
    rest_effect = hooks._effect_packet(
        source,
        "rest.normal",
        "rest",
        [0] * 5,
        0,
        50,
        recovery_outcomes=[[0.25, 30, 0], [0.5, 50, 0], [0.25, 70, 0]],
        assumptions=["retained_formal_rest_planning_weights_not_game_probabilities"],
    )
    if rest:
        actions.append(
            {
                **rest_effect,
                "allowed": not hooks.is_hard_rejected(rest),
                "baseline_score": rest.get("score"),
                "components": hooks.deepcopy(rest.get("components") or {}),
            }
        )
    mei = hooks._mei(state, rows, source)
    if mei["next_stages"] and not mei.get("current_outing_unavailable"):
        actions.append(hooks.deepcopy(mei["next_stages"][0]))
    ss = hooks._ss(state, ss_preview, source, ss_comparison)
    if ss["held_offer"]:
        actions.append(hooks.deepcopy(ss["held_offer"]))
    supported = {a["action_id"] for a in actions} | omitted_unbound
    if any(not hooks.is_hard_rejected(r) and r.get("action_id") not in supported for r in rows):
        raise ValueError("eligible_action_unmodeled_original_pool_kept")
    _bind_ss_deadline(hooks, ss, day, deadline_status(state, goal, ss_preview))
    domestic, camp = hooks._past_records(state, run)
    growth = context.get("larc_growth_observation") or {}
    gs = growth.get("source") or {}
    expectation = (
        growth.get("expectation")
        if (
            growth.get("status") == "accepted"
            and growth.get("turn_index") == turn
            and (growth.get("run_session_id") == run or (gs.get("run_session_id") == run and gs.get("turn_index") == turn))
        )
        else None
    )
    if not hooks.number(expectation):
        raise ValueError("current_expectation_required_for_past_projection")
    foreign_sources = camp or domestic
    dom, domskip = hooks._menus(domestic, state, owned, expectation, day, capacity)
    foreign, foreignskip = hooks._menus(foreign_sources, state, owned, expectation, 60 if day >= 56 else 36, capacity)
    weights = phase_weights(state, goal)
    policy_dict = getattr(goal, "larc_policy", None) if isinstance(getattr(goal, "larc_policy", None), dict) else {}
    params = hooks.params_for_goal(goal)
    attr_opts = effective_attribute_options(state, goal)
    eff_weights = attr_opts.get("attribute_weights") or policy_dict.get("attribute_weights") or {}
    eff_credit = attr_opts.get("after_target_credit", policy_dict.get("after_target_credit", params.default_after_target_credit))
    request = {
        "schema_version": "larc.departure_route_request.v1",
        "run_session_id": run,
        "turn_index": turn,
        "calendar_ordinal": day,
        "period_status": "verified",
        "last_free_day": 65 if day >= 56 else 41,
        "settlement_through": 67 if day >= 56 else 41,
        "state": {
            "raw_equivalent": [hooks.K.inverse_display(state.current_stats[k]) for k in hooks.TABS],
            "HP_points": state.vitality * capacity / 100,
            "capacity_points": capacity,
            "Pt": state.current_stats["skill_pt"],
            "cash": cc["points"],
            "owned_levels": list(owned),
        },
        "goal": {
            "targets": [goal.target_stats[k] for k in hooks.TABS],
            "importance": [eff_weights.get(k, 1.0) for k in hooks.TABS],
            "pt_factor": weights["skill_pt"],
            "after_target_credit": eff_credit,
            "failure_limit": int(failure_limit) if failure_limit == int(failure_limit) else failure_limit,
            "risk_aversion_per_percent": risk_value(0.0, 1.0)["preference_cost"],
        },
        "current_actions": actions,
        "past_menus_by_phase": {"domestic": dom, "overseas": foreign},
        "ss": ss,
        "mei": mei,
        "remaining_energy_frontier": {"enabled": True, "grid_points": 5},
        "future_recovery": {
            "domestic": hooks.deepcopy(rest_effect),
            "overseas": hooks._effect_packet(
                source,
                "rest.normal",
                "rest",
                [0] * 5,
                0,
                50,
                assumptions=["retained263_foreign_rest50_conditional_not_CN_observed"],
            ),
            "allow_rest_with_Mei": bool(provider.mei_comparison_enabled(params)),
        },
        "scheduled_events": [],
        "terminal_energy_contract": {},
        "assumptions": [
            "raw_equivalent_not_observed_game_raw",
            "unknown_stat_caps_unbounded_valuation_scenario",
            "capacity_bounds_midpoint_scenario",
            "strict_past_formal_projection_not_future_layout",
            "retained263_conditional_schedule_CN_unverified",
            "no_unknown_income_filled_as_observed_zero",
        ],
    }
    provider.build_departure_request_extras(
        params=params,
        request=request,
        state=state,
        goal=goal,
        day=day,
        tabs=hooks.TABS,
        period_at_day=hooks.CAL.period_at,
    )
    if failure_limit != LarcOpeningStrategy.DEFAULT_FAILURE_LIMIT:
        request["risk_limit_contract"] = "configured_goal_risk_v1"
    energy_spec = pre_expedition_energy_spec(state, goal, owned_levels=owned, ap=cc["points"])
    if energy_spec is not None:
        request["expedition_entry_energy_contract"] = energy_spec
    first_policy_gap = None
    if day < 36:
        first_policy_gap = _first_camp_contracts(
            hooks, request, state, goal, day, owned, source, foreign_sources, expectation, capacity,
        )
    else:
        _final_camp_schedule(hooks, request, assumed, owned, day, mei)
    coverage = {
        "current_training_pages": 5,
        "past_domestic_menus": len(dom),
        "past_overseas_menus": len(foreign),
        "past_menu_skipped": domskip + foreignskip,
        "capacity_scenario": assumed,
        "cash_basis": cc.get("basis"),
        "finance": "host_original_reserve_no_unverified59_64_income",
        "first_entry_investment_coverage": first_policy_gap or ("conditional_host_rule_policy" if day < 36 else "not_first_entry"),
        "first_camp_fixed_race_rewards": "uncovered_no_C1_model_only_cash_injected" if day < 36 else None,
    }
    if current_gain_evidence:
        coverage["current_gain_lower_bounds"] = current_gain_evidence
    if request.get("risk_limit_contract"):
        coverage["configured_risk_limit"] = {
            "percent": failure_limit,
            "basis": "current_goal_for_current_and_forecast_training",
            "current_baseline_rejections_preserved": True,
        }
    return request, coverage
