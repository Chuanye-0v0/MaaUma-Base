"""Select the Year-1 action and attach its evidence to menu rows."""
from __future__ import annotations


def choose(hooks, state, goal, rows, *, ss_preview=None, ss_executions=None):
    """Return selected original ID and scored pool, or None outside Year-1 scope."""
    hooks._FALLBACK.set(None)
    if not hooks.enabled(goal):
        return None
    period = (getattr(state, "scenario_state", {}) or {}).get("larc_period") or {}
    if (
        getattr(state, "screen", None) != "training_menu"
        or period.get("status") not in ("accepted", "verified")
        or (period.get("value") or {}).get("year_index") != 1
    ):
        return None
    from core.auto_trainer.larc_ss_choice import _bound_supporter_goal
    from core.auto_trainer.larc_supporter_goal import deadline_larc_supporter_goal
    from core.auto_trainer.rejection_policy import is_hard_rejected

    if deadline_larc_supporter_goal(_bound_supporter_goal(state)):
        return None
    from core.auto_trainer.larc_strategy_extension import active_provider

    params = hooks.params_for_goal(goal)
    clean = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        flags = set(row.get("risk_flags") or [])
        soft_recovery_only = (
            row.get("action") in {"rest", "outing"}
            and flags == {"no_effective_recovery_need"}
            and row.get("hard_rejected") is not True
        )
        if is_hard_rejected(row) and not soft_recovery_only:
            continue
        clean.append({**row, "rejected": False})
    ss_status = None
    if ss_preview is not None:
        from core.auto_trainer.larc_ss_deadline import _current_full, _history, _run_id
        from core.auto_trainer.larc_ss_visible import ss_victory_evidence

        run_id = _run_id(state, ss_preview)
        if _current_full(ss_preview, run_id, state.turn) is True:
            observation = ss_preview.get("participants_observation") or {}
            rates = observation.get("win_rates") or []
            known = (
                observation.get("win_rates_status") == "accepted"
                and len(rates) == 5
                and [p.get("slot") for p in rates] == list(range(5))
                and all(p.get("band") in {"blue", "green"} for p in rates)
            )
            valid = (
                ss_preview.get("status") == "accepted"
                and ss_preview.get("stage") == "preview"
                and ss_preview.get("kind") in {"SS", "SSS"}
                and ss_preview.get("ready_count") == 5
                and (ss_victory_evidence(ss_preview).get("guaranteed") or known)
            )
            if not valid:
                hooks._FALLBACK.set("full_ss_risk_evidence_unavailable")
                return None
            first, deferred = _history(state.scenario_state.get("larc_ss_deadline_history"), run_id, state.turn, True)
            ss_status = {"first_ready_turn": first, "confirmed_deferrals": deferred}
            if deferred is None or deferred >= 1:
                return {"action_id": "ss", "reason": "full_group_deadline", "values": {}, "ss": ss_status}
            clean.append({"action_id": "ss", "rejected": False})
        elif (
            active_provider().early_4p_ss_allowed(params)
            and ss_preview.get("status") == "accepted"
            and ss_preview.get("stage") == "preview"
            and ss_preview.get("kind") in {"SS", "SSS"}
            and ss_preview.get("ready_count") == 4
            and ss_victory_evidence(ss_preview).get("guaranteed") is True
        ):
            visible = (ss_preview.get("participants_observation") or {}).get("participants") or []
            has_unearned_charming = any(
                isinstance(p, dict)
                and isinstance(p.get("current_reward"), dict)
                and p["current_reward"].get("status") == "accepted"
                and p["current_reward"].get("kind") == "charming"
                and p["current_reward"].get("earned") is not True
                for p in visible
            )
            if has_unearned_charming:
                clean.append({"action_id": "ss", "rejected": False})
    try:
        menu = hooks.project(state, goal, clean, ss_preview=ss_preview)
    except (ValueError, TypeError, KeyError, ArithmeticError) as error:
        hooks._FALLBACK.set("projection_" + type(error).__name__)
        return None
    if not menu.get("actions"):
        hooks._FALLBACK.set("no_scorable_projection_actions")
        return None
    actions = [a for a in menu["actions"] if a.get("scorable") is True]
    if any(a.get("kind") == "mei_outing" for a in actions):
        actions = [a for a in actions if a.get("kind") not in ("rest", "outing")]
    if not actions:
        hooks._FALLBACK.set("no_scorable_eligible_actions")
        return None
    policy = getattr(goal, "larc_policy", None) or {}
    preferences = policy.get("decision_preferences") if isinstance(policy, dict) else None
    scores = {}
    evidence = {}
    for action in actions:
        try:
            result = hooks.score_action(menu["state"], action, preferences=preferences, params=params)
        except (ValueError, TypeError, KeyError, ArithmeticError) as error:
            hooks._FALLBACK.set("pricing_" + type(error).__name__)
            return None
        value = result.get("score")
        if type(value) not in (int, float) or not hooks.isfinite(value):
            hooks._FALLBACK.set("pricing_nonfinite")
            return None
        scores[action["action_id"]] = value
        evidence[action["action_id"]] = {
            **result,
            "projection_sources": action.get("sources"),
            "projection_unknown": action.get("unknown"),
        }

    base_scores = scores
    scores, combo = hooks._reprice_combo198(menu["state"], actions, base_scores, evidence, params=params)
    selected = combo["selected"]
    contact = close = None
    if selected.startswith("train:"):
        scores, contact = hooks._reprice_contact(menu["state"], actions, scores, evidence, combo=combo, params=params)
        scores, close = hooks._reprice_close(
            state, actions, scores, selected=selected, preferences=preferences, ss_preview=ss_preview, params=params
        )
        combo["local_trial"] = {
            "selected_before": selected,
            "selection_scope": "training_to_training",
            "contact": contact,
            "close": close,
        }
        selected = min((key for key in scores if key.startswith("train:")), key=lambda key: (-scores[key], key))
        combo["selected"] = selected
    for action_id, value in scores.items():
        detail = evidence[action_id]
        adjustment = combo["actions"][action_id]
        adjustment["final_q"] = value
        detail["b197_score"] = base_scores[action_id]
        detail["score"] = value
        detail["components"] = {
            **detail["components"],
            "combo198_hp_delta": adjustment["hp"]["hp_delta_q"],
            "combo198_cross80": adjustment["cross80"]["option_q"],
        }
        if "local_trial" in combo:
            contact_note = contact["actions"].get(action_id, {})
            close_note = close["actions"].get(action_id, {})
            detail["components"].update(
                local_solo_mei=contact_note.get("solo_mei_delta_q", 0.0),
                local_card_contact=contact_note.get("ordinary_contact_delta_q", 0.0),
                local_close_five=close_note.get("completion_q", 0.0),
            )
    from core.auto_trainer.larc_policy import training_balance_v2_enabled
    if training_balance_v2_enabled(goal):
        # B already prices immediate HP and numerical gains. Carry only the
        # parent's missing outing-chain and recovery-timing preferences.
        # The B eligible pool still owns Mei-first and the existing SS gates.
        recovery_credits = {}
        for row in clean:
            aid = row.get("action_id")
            if aid not in scores:
                continue
            if aid.startswith("outing.satake_mei."):
                keys = ("outing_chain_progress", "mei_recovery_preference", "recovery_timing_preference")
            elif aid == "rest.normal":
                keys = ("recovery_timing_preference",)
            else:
                continue
            parts = evidence[aid]["components"]
            carried = {}
            for key in keys:
                value = hooks.finite((row.get("components") or {}).get(key))
                if value is not None and value > 0 and key not in parts:
                    carried[key] = value
            if carried:
                parts.update(carried)
                scores[aid] += sum(carried.values())
                evidence[aid]["score"] = scores[aid]
                combo["actions"][aid]["final_q"] = scores[aid]
                recovery_credits[aid] = carried
        if recovery_credits:
            combo["recovery_preference_credit"] = recovery_credits
            if selected.startswith("train:") and any(scores[aid] > scores[selected] for aid in recovery_credits):
                selected = hooks._select(scores)
                combo["selected"] = selected
    from core.auto_trainer.larc_strategy_extension import active_provider

    scores, selected, tuning_applied = active_provider().year1_apply_tuning_bridge(
        params,
        state,
        goal,
        scores,
        evidence,
        combo,
        clean,
        ss_preview,
        hooks._select,
    )
    effective_revision = policy.get("revision") if isinstance(policy, dict) and policy.get("revision") else params.revision
    return {
        "action_id": selected,
        "reason": "year1_b197_unified",
        "values": scores,
        "evidence": evidence,
        "ss": ss_status,
        "state_sources": menu["state"].get("sources"),
        "projection_unknown": menu.get("unknown"),
        "legacy_score_tuning_workflow": "bounded_applied_to_b197_q" if tuning_applied else "not_applied_to_b197_q; explicit risk and user preferences retained",
        "score_basis": "year1_b198_combo",
        "effective_revision": effective_revision,
        "combo198": combo,
    }


def decorate_rows(hooks, rows, decision):
    """Keep parent score separately and expose the actual B comparable score."""
    scores = decision.get("values") or {}
    selected = decision.get("action_id")
    result = []
    for source in rows:
        row = hooks.deepcopy(source)
        aid = row.get("action_id")
        if aid in scores:
            row["parent_score"] = row.get("score")
            row["score"] = scores[aid]
            row["score_basis"] = decision.get("score_basis", "year1_b197_unified")
            row["rejected"] = False
            row["hard_rejected"] = False
            detail = (decision.get("evidence") or {}).get(aid) or {}
            row["b197_components"] = detail.get("components")
            row["b197_sources"] = {
                "state": decision.get("state_sources"),
                "action": detail.get("projection_sources"),
                "pricing": detail.get("sources"),
                "unknown": detail.get("unknown"),
            }
            if aid == selected:
                planning = {
                    "selected_action_id": selected,
                    "reason": decision.get("reason"),
                    "score_basis": row["score_basis"],
                    "state_sources": decision.get("state_sources"),
                    "ss": decision.get("ss"),
                }
                if "combo198" in decision:
                    planning.update(effective_revision=decision["effective_revision"], combo198=decision["combo198"])
                row.setdefault("planning", {})["year1_b197"] = planning
        result.append(row)
    return result
