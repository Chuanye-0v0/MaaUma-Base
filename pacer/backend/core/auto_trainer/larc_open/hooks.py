"""Built-in 2.4 ~ 2.9 strategy extension hooks extracted from MaaUma 0.5.59."""
from __future__ import annotations

import math
from dataclasses import replace
from typing import Any, Callable

from core.auto_trainer.larc_strategy_extension import StrategyExtensionProvider, get_registry
from core.auto_trainer.state import TRAINING_TYPES

from .presets import (
    BUILTIN_2_5_1_S3_STA_FORMULA,
    BUILTIN_2_6_1_S2W2_FORMULA,
    EXT_DEFAULTS,
    EXT_PRESETS,
    EXT_TUPLE_PAIR_FIELDS,
    c6_weak_train_enabled,
    ext_get,
    mei_comparison_enabled,
    resolve_auto_preset,
)

_CRITICAL_RISK_DAYS: frozenset[int] = frozenset({34, 35, 36, 40, 41, 42, 58, 59, 60, 64, 65, 66, 70, 71, 72})


def _num(value: Any) -> bool:
    return type(value) in (int, float) and math.isfinite(value)


def _read_stat_value(stats: Any, key: str) -> float | None:
    if stats is None:
        return None
    val = stats.get(key) if isinstance(stats, dict) else getattr(stats, key, None)
    return float(val) if _num(val) and float(val) >= 0.0 else None


def _is_rainbow_candidate(candidate: Any) -> bool:
    explicit = getattr(candidate, "friendship", None)
    if explicit is True:
        return True
    if explicit is False:
        return False
    from core.auto_trainer.larc_recovery_timing import _friendship_evidence

    return _friendship_evidence(candidate) == "eligible_partner_observed"


class V29StrategyExtensionProvider(StrategyExtensionProvider):
    """Implements all 2.4 ~ 2.9.4 presets, rules, gates, and valuation overrides."""

    supports_loh_switch_d = True
    supports_loh_switch_w = True
    supports_loh_switch_g = True

    def __init__(self, symbols: dict[str, Any]) -> None:
        self._symbols = symbols

    def get_param_attr(self, params: Any, name: str) -> Any:
        return ext_get(params, name)

    def coerce_override(self, key: str, value: Any) -> tuple[bool, Any]:
        if key not in EXT_DEFAULTS:
            return False, None
        if key in EXT_TUPLE_PAIR_FIELDS and isinstance(value, (list, tuple)) and len(value) == 2:
            return True, (float(value[0]), float(value[1]))
        return True, value

    def get_module_symbol(self, name: str) -> Any:
        if name in self._symbols:
            return self._symbols[name]
        exports = get_registry().exports
        if name in exports:
            return exports[name]
        raise AttributeError(name)

    def resolve_auto_preset(self, revision: str, deck_types: Any) -> Any:
        return resolve_auto_preset(revision, deck_types)

    def trajectory_risk_enabled(self, params: Any) -> bool:
        return bool(ext_get(params, "dynamic_risk_enabled"))

    def mei_comparison_enabled(self, params: Any) -> bool:
        return mei_comparison_enabled(params)

    def friendship_evidence_gates_enabled(self, params: Any) -> bool:
        return bool(ext_get(params, "v29c_friendship_evidence_gates"))

    def first_arc_race_ap_config(self, params: Any) -> tuple[bool, bool]:
        return (
            bool(ext_get(params, "arc1_cn_race_ap_branch_enabled")),
            bool(ext_get(params, "arc1_race_ap_prob_weighted")),
        )

    def rest_global_offers_enabled(self, params: Any) -> bool:
        return bool(ext_get(params, "v28_rest_global_offers_enabled"))

    def race_language_recheck_enabled(self, params: Any) -> bool:
        return bool(ext_get(params, "v28_race_language_recheck_enabled"))

    def purchase_bugfix_tie_enabled(self, params: Any) -> bool:
        return bool(ext_get(params, "v29_purchase_bugfix_b"))

    def last_overseas_timing_scale(self, params: Any) -> float:
        return float(ext_get(params, "v29c_last_overseas_timing_scale"))

    def early_4p_ss_allowed(self, params: Any) -> bool:
        return bool(ext_get(params, "ss_early_exception_4p_enabled"))

    def short_window_energy_support_enabled(self, params: Any) -> bool:
        return bool(ext_get(params, "v28_c6_short_window_support_enabled"))

    def departure_omit_ineligible_unbound(self, params: Any) -> bool:
        return bool(ext_get(params, "v29c_departure_omit_ineligible_unbound"))

    def year1_scales(self, params: Any) -> tuple[float, float]:
        return float(ext_get(params, "year1_hp_scale")), float(ext_get(params, "year1_charm_scale"))

    def late_surplus_options(
        self,
        params: Any,
        value: dict[str, Any],
        ord_now: int | None,
    ) -> dict[str, Any] | None:
        if ext_get(params, "thin_surplus_enabled"):
            base_credit = float(value.get("after_target_credit", params.default_after_target_credit))
            return {
                "far_surplus_credit": min(base_credit, float(ext_get(params, "far_surplus_sharp_credit"))),
                "far_surplus_buffer": float(ext_get(params, "thin_surplus_buffer")),
                "far_surplus_exact_buffer": True,
            }
        if (
            value.get("after_target_credit") == params.default_after_target_credit
            and ext_get(params, "arc2_align_after_target_credit")
            and ord_now is not None
            and 60 <= ord_now <= 65
        ):
            base_credit = float(value["after_target_credit"])
            credit = round(base_credit * (0.85 if ord_now <= 62 else 0.75), 4)
            return {
                "far_surplus_credit": max(params.late_far_surplus_credit, credit),
                "far_surplus_buffer": params.late_far_surplus_buffer,
            }
        return None

    def event_recovery_score(
        self,
        params: Any,
        state: Any,
        goal: Any,
        usable_points: float,
        max_points: float,
        base: float,
        conserve_energy: bool,
    ) -> float:
        if not conserve_energy or not ext_get(params, "event_energy_tempo_enabled"):
            return base
        from core.auto_trainer.larc_recovery import planning_context

        ctx = planning_context(state, include_held_ss=False)
        if ctx["final_training"]:
            return 0.0
        before = min(100.0, max(0.0, float(state.vitality)) + ctx["scheduled_recovery_percent"])
        after = min(100.0, before + usable_points * 100.0 / max_points)
        if after <= before:
            return 0.0
        urgency = ctx["pre_expedition_weight"]
        pts_per_pct = max_points / 100.0
        low_pct = max(0.0, min(after, 50.0) - before)
        mid_pct = max(0.0, min(after, 90.0) - max(before, 50.0))
        cap_pct = max(0.0, after - max(before, 90.0))
        mid_rate = float(ext_get(params, "event_energy_tempo_floor_per_point")) + 0.35 * urgency
        low_rate = mid_rate + float(ext_get(params, "event_energy_low_hp_bonus_per_point"))
        cap_rate = float(ext_get(params, "event_energy_near_cap_per_point")) + 0.20 * urgency
        tempo = (low_pct * low_rate + mid_pct * mid_rate + cap_pct * cap_rate) * pts_per_pct
        return round(max(base, tempo), 4)

    def first_arc_win_ap_expectation(
        self,
        state: Any,
        goal: Any = None,
        target_levels: list[int] | tuple[int, ...] | None = None,
    ) -> dict[str, Any]:
        from core.auto_trainer.larc_strategy_rules import resolve_clocks_remaining

        stats = (getattr(state, "current_stats", None) or {}) if state is not None else {}
        spd = _read_stat_value(stats, "speed") or 1100.0
        sta = _read_stat_value(stats, "stamina") or 460.0
        pow_ = _read_stat_value(stats, "power") or 750.0
        levels = list(target_levels or ())
        debuffs = sum(1 for i in range(min(5, len(levels))) if levels[i] == 1)
        lang_unclear = len(levels) > 4 and levels[4] == 1
        readiness = (
            (min(spd, 1300.0) / 1200.0) * 0.55
            + (min(sta, 700.0) / 500.0) * 0.25
            + (min(pow_, 1000.0) / 800.0) * 0.20
        )
        z = (readiness - 0.85) * 4.0 - 0.22 * debuffs - (0.20 if lang_unclear else 0.0) + 0.50
        p1 = min(0.92, max(0.35, 1.0 / (1.0 + math.exp(-z))))
        clocks, known = resolve_clocks_remaining(state)
        eff_clocks = min(clocks, 2) if known else 1
        p_win = round(1.0 - (1.0 - p1) ** (1 + eff_clocks), 4)
        exp_ap = round(50.0 + 30.0 * p_win, 2)
        return {
            "win_ap": 80,
            "loss_ap": 50,
            "p_single": round(p1, 4),
            "p_win": p_win,
            "effective_clocks": eff_clocks,
            "expected_ap": exp_ap,
            "credit_ap_for_reserve": 80 if p_win >= 0.72 else 50,
        }

    def first_arc_reserve_decision(
        self,
        params: Any,
        state: Any,
        goal: Any,
        levels: Any,
        points: Any,
        now: int,
        balance_resources: bool,
    ) -> tuple[bool, dict[str, Any] | None, float] | None:
        from core.auto_trainer.larc_purchase_v3 import _first_arc_french_budgets
        from core.auto_trainer.larc_strategy_rules import has_live_arc1_race_stats, resolve_clocks_remaining

        a1_policy = bool(ext_get(params, "arc1_race_a1_french_policy"))
        a2_policy = bool(ext_get(params, "arc1_race_a2_buy_if_affordable"))
        if now == 42 and balance_resources and (a1_policy or a2_policy):
            budgets = _first_arc_french_budgets(levels, points)
            live_stats_ok = has_live_arc1_race_stats(state)
            clocks_rem, clocks_known = resolve_clocks_remaining(state)
            without_fr = list(levels)
            without_fr[4] = 1
            with_fr = list(levels)
            with_fr[4] = 2
            eval_without = self.first_arc_win_ap_expectation(state, goal, without_fr)
            eval_with = self.first_arc_win_ap_expectation(state, goal, with_fr)
            dp_single = round(float(eval_with["p_single"]) - float(eval_without["p_single"]), 6)
            if a2_policy:
                deferred = not budgets["can_afford_french"]
                tier = "a2_buy_affordable" if not deferred else "a2_cannot_afford_french"
                mode = "a2"
            else:
                mode = "a1"
                if not budgets["can_afford_french"]:
                    deferred = True
                    tier = "cannot_afford_french"
                elif budgets["loss_cash"] >= budgets["perm_req"]:
                    deferred = False
                    tier = "loss_covers_friendship"
                elif budgets["win_cash"] < budgets["perm_req"]:
                    deferred = True
                    tier = "neither_covers_friendship"
                elif budgets["loss_shortfall"] > int(ext_get(params, "arc1_race_a1_loss_shortfall_max")):
                    deferred = True
                    tier = "win_only_loss_shortfall_exceeds_limit"
                elif not live_stats_ok:
                    deferred = True
                    tier = "win_only_missing_live_stats_cash_fallback"
                elif dp_single + 1e-12 < float(ext_get(params, "arc1_race_a1_dp_single_min")):
                    deferred = True
                    tier = "win_only_dp_single_below_threshold"
                else:
                    deferred = False
                    tier = "win_only_shortfall_le20_dp_single_ge8pp"
            arc1_branch = {
                **eval_with,
                "mode": mode,
                "tier": tier,
                "pre_arc_prep": budgets["pre_arc_prep"],
                "perm_req": budgets["perm_req"],
                "can_afford_french": budgets["can_afford_french"],
                "win_shortfall": budgets["win_shortfall"],
                "loss_shortfall": budgets["loss_shortfall"],
                "live_stats_ok": live_stats_ok,
                "clocks_remaining": clocks_rem,
                "clocks_known": clocks_known,
                "p_single_without_fr": float(eval_without["p_single"]),
                "p_single_with_fr": float(eval_with["p_single"]),
                "p_win_without_fr": float(eval_without["p_win"]),
                "p_win_with_fr": float(eval_with["p_win"]),
                "dp_single": dp_single,
                "deferred": deferred,
            }
            return deferred, arc1_branch, 0.0

        if ext_get(params, "arc1_cn_race_ap_branch_enabled"):
            cleared = list(levels)
            cleared[4] = 2
            arc1_branch = self.first_arc_win_ap_expectation(state, goal, cleared)
            if ext_get(params, "arc1_race_ap_prob_weighted"):
                arc1_credit = float(arc1_branch["expected_ap"])
            else:
                arc1_credit = float(arc1_branch["credit_ap_for_reserve"])
            from core.auto_trainer.larc_purchase_v3 import _language

            deferred = _language(levels, points, now, balance_resources=balance_resources, arc1_ap_credit=arc1_credit)
            return deferred, arc1_branch, arc1_credit
        return None

    def first_arc_entry_wisdom_check(
        self,
        *,
        params: Any,
        state: Any,
        goal: Any,
        levels: Any,
        targets: Any,
        points: Any,
        cost: Any,
        now: int | None,
        item: Any = None,
        projection: dict[str, Any] | None = None,
        failure: Any = None,
        after_funding: dict[str, Any] | None = None,
        pt_only_funding: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        from core.auto_trainer.larc_strategy_rules import active_first_arc_scope

        scope = active_first_arc_scope()
        if (
            not ext_get(params, "v28_w_entry_wisdom_700_enabled")
            or now != 36
            or scope is None
            or len(levels) <= 4
            or len(targets) <= 4
        ):
            return {"active": False, "in_band": False, "allowed": True, "reason": "w_not_applicable"}
        entry_ap = float(scope.get("entry_ap_estimate", -1.0))
        in_band = float(ext_get(params, "v28_w_entry_ap_min")) <= entry_ap <= float(ext_get(params, "v28_w_entry_ap_max"))
        if not in_band or not (targets[4] == 3 and levels[4] < 3):
            return {"active": False, "in_band": in_band, "allowed": True, "reason": "w_outside_band_or_no_wisdom_lv3"}
        if item is None or getattr(item, "training_type", None) != "wisdom":
            return {"active": True, "in_band": True, "allowed": False, "entry_ap": entry_ap, "reason": "w_not_wisdom_training"}
        from core.auto_trainer.larc_friendship_evidence import friendship_for_gate

        if friendship_for_gate(item, goal) is not True:
            return {"active": True, "in_band": True, "allowed": False, "entry_ap": entry_ap, "reason": "w_wisdom_rainbow_unconfirmed"}
        if failure is None:
            return {"active": True, "in_band": True, "allowed": False, "entry_ap": entry_ap, "reason": "w_wisdom_failure_unreadable"}
        before_wis = int(((getattr(item, "stats_gain", None) or {}).get("wisdom")) or 0)
        after_wis = int((projection or {}).get("wisdom") or before_wis)
        net_wis_gain = after_wis - before_wis
        if net_wis_gain < int(ext_get(params, "v28_w_wisdom_net_gain_min")):
            return {
                "active": True,
                "in_band": True,
                "allowed": False,
                "entry_ap": entry_ap,
                "net_wisdom_gain": net_wis_gain,
                "reason": "w_net_wisdom_gain_below_threshold",
            }
        if after_funding is None or pt_only_funding is None:
            return {
                "active": True,
                "in_band": True,
                "allowed": False,
                "entry_ap": entry_ap,
                "net_wisdom_gain": net_wis_gain,
                "reason": "w_funding_comparison_unavailable",
            }
        cash_after = float(points) - float(cost)
        other_prep = float(after_funding.get("other_preparation_remaining", 0.0))
        est_pool_loss50 = cash_after + float(after_funding.get("income_estimate_before_deadline", 0.0)) + 50.0
        if cash_after < 0 or est_pool_loss50 + 1e-6 < other_prep:
            return {
                "active": True,
                "in_band": True,
                "allowed": False,
                "entry_ap": entry_ap,
                "net_wisdom_gain": net_wis_gain,
                "reason": "w_pre_arc_prep_shortfall",
            }
        after_loss50_shortfall = max(0.0, float(after_funding.get("shortfall_estimate", 0.0)) - 50.0)
        pt_loss50_shortfall = max(0.0, float(pt_only_funding.get("shortfall_estimate", 0.0)) - 50.0)
        if after_loss50_shortfall > pt_loss50_shortfall + 1e-6:
            return {
                "active": True,
                "in_band": True,
                "allowed": False,
                "entry_ap": entry_ap,
                "net_wisdom_gain": net_wis_gain,
                "after_loss50_shortfall": round(after_loss50_shortfall, 2),
                "pt_loss50_shortfall": round(pt_loss50_shortfall, 2),
                "reason": "w_friendship_loss50_shortfall_increased",
            }
        return {
            "active": True,
            "in_band": True,
            "allowed": True,
            "entry_ap": entry_ap,
            "net_wisdom_gain": net_wis_gain,
            "after_loss50_shortfall": round(after_loss50_shortfall, 2),
            "pt_loss50_shortfall": round(pt_loss50_shortfall, 2),
            "reason": "w_wisdom_700_gate_passed",
        }

    def quote_wisdom_gate_prepare(
        self,
        *,
        params: Any,
        unified: bool,
        now: int,
        levels: list[int],
        grid: dict[str, Any],
        share: float,
        built: dict[str, Any],
        base: dict[str, Any],
        income: Any,
        m: Any,
        income_at: Any,
        race_completion_ap: dict[int, int],
    ) -> dict[str, Any] | None:
        w700_active = bool(unified and ext_get(params, "v28_w_entry_wisdom_700_enabled") and now == 36)
        non_rainbow_guard = bool(
            unified and ext_get(params, "v29_first_arc_non_rainbow_french_guard") and now in (36, 37, 38, 39)
        )
        if not (w700_active or non_rainbow_guard):
            return None
        future_cons = 0.0
        pt_funding: dict[str, Any] = {}
        if w700_active:
            future_cons = sum(income_at(d, "conservative", share) for d in (37, 38, 39, 41) if d > now) + race_completion_ap[40]
            pt_cost_only = (m._cost(5, levels[5]) or 0) if levels[5] < 3 else 0
            pt_targets = list(levels)
            if pt_targets[5] < 3:
                pt_targets[5] = 3
            pt_prep = sum(m.LEVEL_TWO_COSTS[s] for s in (0, 1, 2, 3, 6) if pt_targets[s] in (0, 1))
            pt_perm = sum((m._cost(s, pt_targets[s]) or (500 if s == 7 and pt_targets[s] == 0 else 0)) for s in (5, 7) if pt_targets[s] < 3)
            base_offer = next((o for o in built["offers"] if o.get("eligible") is True and not o["phases"] and o["action_id"] == base["action_id"]), None)
            base_inc = income(base_offer)["amount"] if base_offer is not None else 0
            pt_funding = {
                "other_preparation_remaining": pt_prep,
                "income_estimate_before_deadline": base_inc + future_cons,
                "shortfall_estimate": max(0.0, (pt_prep + pt_perm) - (grid["points"] - pt_cost_only + base_inc + future_cons)),
            }
        best_nobuy_score = max(
            (o["direct_score"] for o in built["offers"] if o.get("eligible") is True and not o["phases"] and o.get("direct_score") is not None),
            default=None,
        )
        all_four_spending_rejected = all(
            not any(o.get("eligible") is True for o in built["offers"] if o.get("action_id") == f"train:{tab}")
            for tab in ("speed", "stamina", "power", "guts")
        )
        return {
            "params": params,
            "w700_active": w700_active,
            "non_rainbow_guard": non_rainbow_guard,
            "best_nobuy_score": best_nobuy_score,
            "all_four_spending_rejected": all_four_spending_rejected,
            "future_cons": future_cons,
            "pt_funding": pt_funding,
            "blocked_offers": [],
            "passed_offers": [],
        }

    def quote_wisdom_gate_check(
        self,
        ctx: dict[str, Any],
        offer: dict[str, Any],
        income_q: dict[str, Any],
        *,
        levels: list[int],
        candidates: dict[str, Any],
        state: Any,
        goal: Any,
        grid: dict[str, Any],
        now: int,
        m: Any,
    ) -> dict[str, Any] | None:
        if not (offer["targets"][4] == 3 and levels[4] < 3):
            return None
        from core.auto_trainer.larc_strategy_rules import first_arc_entry_wisdom_check

        cand = candidates.get(offer["action_id"])
        if ctx.get("non_rainbow_guard"):
            if cand is None or getattr(cand, "training_type", None) != "wisdom":
                wg = {"active": True, "allowed": False, "reason": "v29_french_three_not_wisdom"}
                ctx["blocked_offers"].append({"offer_id": offer["offer_id"], "phase": offer["phase"], "gate": wg})
                return wg
            before_wis = int(((getattr(cand, "stats_gain", None) or {}).get("wisdom")) or 0)
            after_wis = int(((offer.get("gains") or {}).get("wisdom")) or before_wis)
            net_wis_gain = after_wis - before_wis
            vit = getattr(state, "vitality", None) if state is not None else None
            if (
                now in (36, 37)
                and ctx.get("all_four_spending_rejected")
                and not _is_rainbow_candidate(cand)
                and _num(vit)
                and float(vit) <= 38.0
            ):
                wg = {
                    "active": True,
                    "allowed": False,
                    "vitality": float(vit),
                    "net_wisdom_gain": net_wis_gain,
                    "reason": "v29_french_three_non_rainbow_low_vit_lock_blocked",
                }
                ctx["blocked_offers"].append({"offer_id": offer["offer_id"], "phase": offer["phase"], "gate": wg})
                return wg
            best_nobuy_score = ctx.get("best_nobuy_score")
            if getattr(cand, "friendship", None) is False and (
                (now == 36 and net_wis_gain < 15)
                or (
                    best_nobuy_score is not None
                    and offer.get("direct_score") is not None
                    and offer["direct_score"] < best_nobuy_score - 10.0
                )
            ):
                wg = {
                    "active": True,
                    "allowed": False,
                    "net_wisdom_gain": net_wis_gain,
                    "reason": "v29_french_three_non_rainbow_blocked",
                }
                ctx["blocked_offers"].append({"offer_id": offer["offer_id"], "phase": offer["phase"], "gate": wg})
                return wg
        if not ctx.get("w700_active"):
            return None
        cur_inc = income_q["amount"] * (1.0 - float(offer["current_risk"]) / 100.0)
        o_prep = sum(m.LEVEL_TWO_COSTS[s] for s in (0, 1, 2, 3, 6) if offer["targets"][s] in (0, 1))
        o_perm = sum((m._cost(s, offer["targets"][s]) or (500 if s == 7 and offer["targets"][s] == 0 else 0)) for s in (5, 7) if offer["targets"][s] < 3)
        after_funding = {
            "other_preparation_remaining": o_prep,
            "income_estimate_before_deadline": cur_inc + ctx["future_cons"],
            "shortfall_estimate": max(0.0, (o_prep + o_perm) - (grid["points"] - offer["cost"] + cur_inc + ctx["future_cons"])),
        }
        wg = first_arc_entry_wisdom_check(
            state,
            goal,
            levels,
            offer["targets"],
            grid["points"],
            offer["cost"],
            now,
            item=cand,
            projection=offer.get("gains"),
            failure=offer.get("current_risk"),
            after_funding=after_funding,
            pt_only_funding=ctx["pt_funding"],
        )
        if wg.get("active") and not wg.get("allowed"):
            ctx["blocked_offers"].append({"offer_id": offer["offer_id"], "phase": offer["phase"], "gate": wg})
        elif wg.get("active") and wg.get("allowed"):
            ctx["passed_offers"].append({"offer_id": offer["offer_id"], "phase": offer["phase"], "gate": wg})
        return wg

    def quote_wisdom_gate_finalize(
        self,
        ctx: dict[str, Any],
        *,
        result: dict[str, Any],
        built: dict[str, Any],
        only_no_buy: bool,
        income: Any,
        gate: Any,
        continuation_outcomes: Any,
        reference: Any,
        grid: dict[str, Any],
        roots: set[Any],
        route: Any,
        select: Any,
        now: int,
        preparation_gap: Any,
        apply_early_pt50_fn: Any,
    ) -> None:
        if not ctx.get("w700_active"):
            return
        from core.auto_trainer.larc_strategy_rules import active_first_arc_scope

        params = ctx["params"]
        sc = active_first_arc_scope() or {}
        entry_ap = float(sc.get("entry_ap_estimate", -1.0))
        in_band = float(ext_get(params, "v28_w_entry_ap_min")) <= entry_ap <= float(ext_get(params, "v28_w_entry_ap_max"))
        decision_changed = False
        pre_w_phase = result["selected"]["phase"]
        blocked = ctx["blocked_offers"]
        passed = ctx["passed_offers"]
        if in_band and blocked:
            unfiltered_roots = set()
            unfiltered_pool = []
            for offer in built["offers"]:
                if offer.get("eligible") is not True or (only_no_buy and offer["phases"]):
                    continue
                q = income(offer)
                if not gate(offer, q)["allowed"]:
                    continue
                unfiltered_pool.append(offer)
                for _s, _p, _ap in continuation_outcomes(offer, q, reference):
                    unfiltered_roots.add((tuple(offer["targets"]), grid["points"] - offer["cost"] + _ap))
            for _own, _csh in sorted(unfiltered_roots):
                if (_own, _csh) not in roots:
                    for _scn in ("conservative", "ordinary"):
                        route(_scn, _csh, _own)
            pre_res = select(
                unfiltered_pool,
                current_cash=grid["points"],
                current_levels=grid["levels"],
                now=now,
                route=route,
                income_quote=income,
                current_gate=gate,
                only_no_buy=only_no_buy,
                continuation_reference=reference,
                current_preparation_gap=preparation_gap,
            )
            apply_early_pt50_fn(pre_res)
            pre_w_phase = pre_res["selected"]["phase"]
            decision_changed = pre_w_phase != result["selected"]["phase"]
        result["w_entry_wisdom_700"] = {
            "active": True,
            "in_700_band": in_band,
            "entry_ap": entry_ap,
            "blocked_count": len(blocked),
            "blocked_reasons": sorted({x["gate"]["reason"] for x in blocked}),
            "passed_count": len(passed),
            "pre_w_phase": pre_w_phase,
            "after_w_phase": result["selected"]["phase"],
            "decision_changed": decision_changed,
        }

    def purchase_wisdom_gate_prepare(
        self,
        *,
        params: Any,
        now: int,
        levels: list[int],
        points: int,
        baseline_income: float,
        base_failure: Any,
        share: float,
        focused_first_cycle: bool,
        cost_fn: Any,
        stage_funding_fn: Any,
    ) -> dict[str, Any] | None:
        from core.auto_trainer.larc_strategy_rules import active_first_arc_scope

        scope = active_first_arc_scope() if (ext_get(params, "v28_w_entry_wisdom_700_enabled") and now == 36) else None
        if scope is None:
            return None
        pt_only_funding = None
        if len(levels) > 5:
            pt_levels = list(levels)
            pt_cost = cost_fn(5, pt_levels[5]) or 0 if pt_levels[5] < 3 else 0
            if pt_levels[5] < 3:
                pt_levels[5] = 3
            pt_only_funding = stage_funding_fn(
                now,
                points - pt_cost,
                pt_levels,
                baseline_income * (1 - (base_failure or 0) / 100.0),
                share,
                focused=focused_first_cycle,
            )
        return {"params": params, "scope": scope, "pt_only_funding": pt_only_funding}

    def purchase_wisdom_gate_check(self, ctx: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        from core.auto_trainer.larc_strategy_rules import first_arc_entry_wisdom_check

        return first_arc_entry_wisdom_check(
            kwargs["state"],
            kwargs["goal"],
            kwargs["levels"],
            kwargs["targets"],
            kwargs["points"],
            kwargs["cost"],
            kwargs["now"],
            item=kwargs.get("item"),
            projection=kwargs.get("projection"),
            failure=kwargs.get("failure"),
            after_funding=kwargs.get("after_funding"),
            pt_only_funding=ctx["pt_only_funding"],
        )

    def purchase_wisdom_gate_finalize(
        self,
        ctx: dict[str, Any],
        *,
        considered: list[dict[str, Any]],
        best: dict[str, Any] | None,
        plan: dict[str, Any],
        result: dict[str, Any],
        unified: bool,
        params: Any,
        now: int,
        levels: list[int],
        points: int,
        baseline_score: float,
        revised: bool,
        cost_fn: Any,
        purchase_beats_wait_fn: Any,
        early_pt_candidates_fn: Any,
        best_purchase_fn: Any,
    ) -> None:
        entry_ap = float(ctx["scope"].get("entry_ap_estimate", -1.0))
        in_band = float(ext_get(params, "v28_w_entry_ap_min")) <= entry_ap <= float(ext_get(params, "v28_w_entry_ap_max"))
        pre_w_funded = [
            row
            for row in considered
            if not row.get("w_pre_rejected")
            and not (
                row.get("current_training_purchase_coupling", {}).get("active")
                and not row.get("current_training_purchase_coupling", {}).get("allowed")
            )
        ]
        pre_w_eligible = [row for row in pre_w_funded if purchase_beats_wait_fn(row, baseline_score)]
        if 36 <= now <= 39 and levels[5] in (1, 2):
            route_priority = unified and not params.protect_early_pt50_on_fallback
            pre_pt = (
                pre_w_eligible
                if route_priority
                else early_pt_candidates_fn(pre_w_eligible)
                if revised
                else [r for r in pre_w_eligible if "expedition_skill_pt" in r["purchase_phases"]]
            )
            if pre_pt:
                pre_w_eligible = pre_pt
            elif points < cost_fn(5, levels[5]):
                pre_w_eligible = [r for r in pre_w_eligible if "expedition_skill_pt" in r["purchase_phases"]]
        pre_w_best = best_purchase_fn(pre_w_eligible) if pre_w_eligible else None
        pre_w_phase = pre_w_best["phase"] if pre_w_best is not None else None
        after_phase = best["phase"] if best is not None else None
        plan["w_entry_wisdom_700"] = {
            "active": True,
            "in_700_band": in_band,
            "entry_ap": entry_ap,
            "blocked_reasons": sorted({r["w_entry_wisdom_gate"]["reason"] for r in considered if r.get("w_blocked") and r.get("w_entry_wisdom_gate")}),
            "passed_count": sum(1 for r in considered if (r.get("w_entry_wisdom_gate") or {}).get("allowed") and (r.get("w_entry_wisdom_gate") or {}).get("active")),
            "pre_w_phase": pre_w_phase,
            "after_w_phase": after_phase,
            "decision_changed": bool(in_band and pre_w_phase != after_phase),
        }
        result["w_entry_wisdom_700"] = plan["w_entry_wisdom_700"]

    def purchase_high_cash_bonus(
        self,
        *,
        params: Any,
        now: int,
        currently_payable: bool,
        points: int,
        cost: int,
        levels: list[int],
        purchase_phases: list[str],
        training_phase_slots: Any,
        future: float,
        days_count: int,
    ) -> float:
        terminal_req = (200 if levels[8] == 1 else 0) + (150 if levels[9] == 1 else 0)
        if (
            ext_get(params, "arc2_high_cash_monetization")
            and 60 <= now <= 64
            and currently_payable
            and points - cost >= terminal_req
            and len(purchase_phases) == 1
            and purchase_phases[0] in training_phase_slots
            and future <= 0.0
        ):
            return round(min(days_count, 3) * 2.5, 4)
        return 0.0

    def purchase_courage_deferred(self, *, params: Any, now: int, purchase_phases: list[str], action: str) -> bool:
        return bool(
            ext_get(params, "arc2_courage_zero_stamina_deferral")
            and 60 <= now <= 64
            and "courage_three" in purchase_phases
            and (not action.startswith("train:") or action == "train:wisdom")
        )

    def apply_recovery_policy_bonus(
        self,
        params: Any,
        row: dict[str, Any],
        rest_after: float | None,
        base_bonus: float,
    ) -> float:
        if not mei_comparison_enabled(params):
            return base_bonus
        rec_pcts = row.get("recovery_percent") or []
        mei_heal = float(rec_pcts[0]) if rec_pcts else 0.0
        mei_after = (row.get("planning") or {}).get("energy_horizon", {}).get("after_vitality_percent")
        gap_ok = (
            rest_after is None
            or mei_after is None
            or float(mei_after) >= float(rest_after) - float(ext_get(params, "v27_mei_rest_threshold_gap_pct"))
            or float(mei_after) >= 74.0
        )
        if mei_heal >= float(ext_get(params, "v27_mei_min_effective_heal_pct")) and gap_ok:
            return float(ext_get(params, "v27_mei_over_rest_bonus"))
        if mei_heal < 18.0 and (mei_after is not None and float(mei_after) < 62.0) and (rest_after is not None and float(rest_after) >= 70.0):
            return 1.0
        return base_bonus

    def wisdom_reserve_scale(self, params: Any, state: Any, goal: Any, wisdom_cards: int) -> float:
        scale = max(0.0, float(ext_get(params, "v29_wisdom_reserve_scale")))
        if wisdom_cards >= 2:
            scale *= max(0.0, float(ext_get(params, "v29_wisdom_reserve_multi_wit_scale")))
        vit_raw = getattr(state, "vitality", None)
        t_start = float(ext_get(params, "v29_wisdom_reserve_vit_taper_start"))
        t_end = float(ext_get(params, "v29_wisdom_reserve_vit_taper_end"))
        if type(vit_raw) in (int, float) and math.isfinite(vit_raw) and t_start < 100.0 and t_end > t_start:
            vit = float(vit_raw)
            if vit >= t_end:
                scale = 0.0
            elif vit > t_start:
                scale *= (t_end - vit) / (t_end - t_start)
        return scale

    def year1_apply_tuning_bridge(
        self,
        params: Any,
        state: Any,
        goal: Any,
        scores: dict[str, float],
        evidence: dict[str, Any],
        combo: dict[str, Any],
        clean: list[dict[str, Any]],
        ss_preview: Any,
        select_fn: Callable[[dict[str, float]], str],
    ) -> tuple[dict[str, float], str, bool]:
        if not ext_get(params, "year1_tuning_bridge_enabled"):
            return scores, combo["selected"], False
        from core.auto_trainer.larc_score_tuning import evaluate_formula, settings as tuning_settings, variables as tuning_variables

        from core.auto_trainer.larc_timeline_workflow import enabled as workflow_enabled, apply as apply_workflow

        workflow_on = workflow_enabled(goal)
        tuning_cfg = tuning_settings(goal)
        if not workflow_on and tuning_cfg.get("mode") == "default":
            return scores, combo["selected"], False
        cap = abs(float(ext_get(params, "year1_tuning_max_delta")))
        orig_by_id = {r.get("action_id"): r for r in clean if isinstance(r, dict)}
        new_scores = dict(scores)
        synth_rows = []
        try:
            for action_id, base_q in scores.items():
                detail = evidence[action_id]
                comps = detail["components"]
                orig_row = orig_by_id.get(action_id) or {}
                orig_comps = orig_row.get("components") or {}
                hp_q = float(comps.get("hp", 0.0)) + float(comps.get("combo198_hp_delta", 0.0))
                synth_parts = {
                    "stats": float(comps.get("numeric", 0.0)),
                    "effective_bond": float(comps.get("bond", 0.0))
                    + float(comps.get("local_card_contact", 0.0))
                    + float(comps.get("combo198_cross80", 0.0)),
                    "net_charge": float(comps.get("charge", 0.0)),
                    ("vitality" if action_id.startswith("train:") else "recovery"): hp_q,
                    "failure_expected_loss": float(comps.get("training_failure", 0.0))
                    + float(comps.get("ss_some_member_failure", 0.0)),
                    "mei_initial_contact_preference": float(comps.get("mei_phase", 0.0))
                    + float(comps.get("local_solo_mei", 0.0)),
                    "ss_preparation": float(comps.get("local_close_five", 0.0)),
                    "first_charming_preference": float(comps.get("charm", 0.0)),
                    "skill_pt": float(comps.get("ap", 0.0)),
                }
                if "training_hint_bond" in orig_comps:
                    synth_parts["training_hint_bond"] = float(orig_comps["training_hint_bond"])
                # These terms are already included in B's Q; tuning changes
                # their coefficient, not the unscaled recovery reward.
                for key in ("outing_chain_progress", "mei_recovery_preference", "recovery_timing_preference"):
                    if key in comps:
                        synth_parts[key] = float(comps[key])
                synth_row = {
                    "action_id": action_id,
                    "action": orig_row.get("action") or ("ss" if action_id == "ss" else "train" if action_id.startswith("train:") else ""),
                    "training_type": orig_row.get("training_type"),
                    "score": float(base_q),
                    "components": synth_parts,
                    "features": orig_row.get("features") or {},
                    "rejected": False,
                }
                if workflow_on:
                    synth_rows.append(synth_row)
                    continue
                if tuning_cfg["mode"] == "detailed":
                    raw_delta = sum(
                        synth_parts.get(k, 0.0) * (float(factor) - 1.0)
                        for k, factor in (tuning_cfg.get("factors") or {}).items()
                    )
                else:
                    ctx = tuning_variables(state, synth_row, ss_preview if action_id == "ss" else None, goal=goal)
                    eval_q = evaluate_formula(tuning_cfg["formula"], ctx)
                    raw_delta = float(eval_q) - float(base_q)
                delta = round(max(-cap, min(cap, float(raw_delta))), 4)
                new_scores[action_id] = round(float(base_q) + delta, 4)
                combo["actions"][action_id]["final_q"] = new_scores[action_id]
                detail["score"] = new_scores[action_id]
                detail["components"]["year1_tuning_delta"] = delta
            if workflow_on:
                # The active timeline replaces legacy custom tuning. Apply its
                # action effects to B197 Q, after conditional attribute weights.
                trace = apply_workflow(state, goal, synth_rows)
                combo["year1_workflow"] = trace
                if not trace["changed"]:
                    return scores, combo["selected"], False
                for row in synth_rows:
                    action_id = row["action_id"]
                    value = row["score"]
                    new_scores[action_id] = value
                    combo["actions"][action_id]["final_q"] = value
                    evidence[action_id]["score"] = value
                    evidence[action_id]["components"]["year1_tuning_delta"] = round(value - scores[action_id], 4)
                # Preserve B197's SS-on-equal-score tie break within a priority tier.
                ranks = {row["action_id"]: (row.get("score_workflow") or {}).get("priority_rank", 0)
                         for row in synth_rows}
                rank = min(ranks.values())
                selected = select_fn({aid: value for aid, value in new_scores.items() if ranks[aid] == rank})
            else:
                selected = select_fn(new_scores)
            combo["selected"] = selected
            return new_scores, selected, True
        except ValueError as err:
            combo["year1_tuning_error"] = str(err)
            return scores, combo["selected"], False

    def tail_prepare_options(
        self,
        params: Any,
        state: Any,
        goal: Any,
        current: Any,
        terminal_options: dict[str, Any],
        zero_card_tabs: Any,
        attribute_plan_fn: Any,
    ) -> tuple[Any, dict[str, bool]]:
        tabs = ("speed", "stamina", "power", "guts", "wisdom")
        if ext_get(params, "v27_scarcity_taper_enabled"):
            sf_map = (attribute_plan_fn(state, goal) or {}).get("scarcity_factors") or {}
            if sf_map:
                current = replace(current, scarcity_factors=tuple(float(sf_map.get(k, 1.0)) for k in tabs))
        if ext_get(params, "v29c_tail_exact_far_buffer") and current.far_surplus_credit is not None:
            current = replace(current, far_surplus_exact_buffer=bool(terminal_options.get("far_surplus_exact_buffer", False)))
        loh_def = self._loh_deficit_goal_params(state, params)
        if loh_def is not None:
            current = self._with_loh_deficit(current, loh_def["kappas"], loh_def["starts"],
                                             loh_def["full"], loh_def["fulls"])
        convexity = ext_get(params, "v29c_tail_deficit_convexity")
        if convexity:
            current = replace(current, deficit_convexity=float(convexity))
        pt_cap = ext_get(params, "v29c_tail_pt_soft_cap")
        if pt_cap:
            current = replace(
                current,
                pt_soft_cap=float(pt_cap),
                pt_over_cap_factor=float(ext_get(params, "v29c_tail_pt_over_cap_factor")),
            )
        return current, {
            "defer_courage_zero_stamina": bool(ext_get(params, "arc2_courage_zero_stamina_deferral")),
            "high_cash_monetization": bool(ext_get(params, "arc2_high_cash_monetization")),
        }

    def planner_soft_ss_due(self, request: dict[str, Any]) -> bool:
        return request.get("soft_ss_due") is True or request.get("v29c_soft_ss_due") is True

    def planner_init_extras(self, planner: Any, request: dict[str, Any]) -> bool:
        goal_cfg = request.get("goal") or {}
        if goal_cfg.get("loh_deficit_kappas") is not None:
            planner.valuation = self._with_loh_deficit(
                planner.valuation, goal_cfg["loh_deficit_kappas"],
                goal_cfg.get("loh_deficit_starts") or (60.0,) * 5,
                goal_cfg.get("loh_deficit_full", 220.0), goal_cfg.get("loh_deficit_fulls"),
            )
        arc2_res = request.get("arc2_unmodeled_reserve")
        planner.arc2_reserve = arc2_res if isinstance(arc2_res, dict) and arc2_res.get("active") is True else None
        planner.v294_mei_stage_credit = float(request.get("v294_mei_stage_credit") or 0.0)
        planner.v294_pre_arc1_mood_mei_bonus = float(request.get("v294_pre_arc1_mood_mei_bonus") or 0.0)
        return planner.arc2_reserve is not None

    def planner_terminal_node_bonus(
        self,
        planner: Any,
        node: Any,
        after: int,
        initial_completed: Any,
        bonus: Any,
    ) -> float:
        total_bonus = 0.0
        credit = float(getattr(planner, "v294_mei_stage_credit", 0.0) or 0.0)
        if credit > 0.0 and type(initial_completed) is int and initial_completed < 5 and node.mei_index > 0:
            eff_steps = min(node.mei_index, 5 - initial_completed)
            if not (
                bonus is not None
                and initial_completed + node.mei_index >= 5
                and after < bonus["calendar"] <= planner.stop
            ):
                total_bonus += credit * eff_steps
        mood_bonus = float(getattr(planner, "v294_pre_arc1_mood_mei_bonus", 0.0) or 0.0)
        if mood_bonus > 0.0 and type(initial_completed) is int and initial_completed < 5 and node.mei_index > 0:
            total_bonus += mood_bonus
        return round(total_bonus, 4)

    def post_full_ss_preference(
        self,
        params: Any,
        preview: dict[str, Any],
        count: int,
        value: dict[str, Any],
    ) -> float:
        scale = float(ext_get(params, "v294_post_arc1_full_ss_scale"))
        if scale <= 0.0 or count != params.full_group_min_count:
            return 0.0
        base_pref = params.full_sss_base_preference if preview.get("kind") == "SSS" else params.full_ss_base_preference
        return round(base_pref * scale * float((value.get("weights") or {}).get("charge_preference", 1.0)), 4)

    def _arc2_strata_utility(self, arc2_reserve: dict[str, Any], valuation: Any, node_end: Any, base_last: Any, kernel_mod: Any) -> float:
        scales = arc2_reserve.get("strata_scales", [0.80, 1.20])
        buf = float(arc2_reserve.get("buffer", 15.0))
        spd_mid = float(arc2_reserve.get("spd_mid", 0.0))
        wis_mid = float(arc2_reserve.get("wis_mid", 0.0))
        total = 0.0
        for scale in scales:
            raw_list = list(node_end.physical.raw)
            for idx, mid_val in ((0, spd_mid), (4, wis_mid)):
                if mid_val <= 0.0:
                    continue
                modeled_gain = max(0.0, kernel_mod.display(raw_list[idx]) - kernel_mod.display(base_last.physical.raw[idx]))
                extra_disp = max(0.0, float(scale) * mid_val - buf - modeled_gain)
                if extra_disp > 0.0:
                    raw_add = kernel_mod.raw_for_display_gain(kernel_mod.display(raw_list[idx]), extra_disp)
                    new_raw = raw_list[idx] + raw_add
                    if node_end.physical.caps_raw is not None:
                        new_raw = min(node_end.physical.caps_raw[idx], new_raw)
                    raw_list[idx] = new_raw
            adj_phys = replace(node_end.physical, raw=tuple(raw_list))
            total += kernel_mod.utility(adj_phys, valuation)
        return total / max(1, len(scales))

    def planner_adjust_terminal_value(
        self,
        planner: Any,
        value: float,
        node_end: Any,
        base_last: Any,
        kernel_mod: Any,
    ) -> float:
        arc2_res = getattr(planner, "arc2_reserve", None)
        if arc2_res is None:
            return value
        return value - kernel_mod.utility(node_end.physical, planner.valuation) + self._arc2_strata_utility(
            arc2_res, planner.valuation, node_end, base_last, kernel_mod
        )

    def build_departure_request_extras(
        self,
        *,
        params: Any,
        request: dict[str, Any],
        state: Any,
        goal: Any,
        day: int,
        tabs: tuple[str, ...],
        period_at_day: Any,
    ) -> None:
        request["v29c_soft_ss_due"] = bool(ext_get(params, "v29c_departure_soft_ss_due"))
        request["v294_mei_stage_credit"] = float(ext_get(params, "v294_departure_mei_stage_credit"))
        mood_bonus_cfg = float(ext_get(params, "v294_pre_arc1_subgood_mood_mei_bonus"))
        if mood_bonus_cfg > 0.0 and day in (34, 35) and state is not None:
            sc_mood = ((getattr(state, "scenario_state", None) or {}).get("mood")) or getattr(state, "mood", None)
            if sc_mood in ("normal", "bad", "awful"):
                scale = 1.5 if sc_mood in ("bad", "awful") else 1.0
                request["v294_pre_arc1_mood_mei_bonus"] = round(mood_bonus_cfg * scale, 4)
        loh_def = self._loh_deficit_goal_params(state, params)
        if loh_def is not None:
            request["goal"]["loh_deficit_kappas"] = loh_def["kappas"]
            request["goal"]["loh_deficit_starts"] = loh_def["starts"]
            request["goal"]["loh_deficit_full"] = loh_def["full"]
            request["goal"]["loh_deficit_fulls"] = loh_def["fulls"]
        if ext_get(params, "v27_scarcity_taper_enabled"):
            from core.auto_trainer.larc_attribute_plan import attribute_plan

            sf_map = (attribute_plan(state, goal) or {}).get("scarcity_factors") or {}
            if sf_map:
                request["goal"]["scarcity_factors"] = [float(sf_map.get(k, 1.0)) for k in tabs]
        if ext_get(params, "v27_arc2_unmodeled_reserve_enabled"):
            from core.auto_trainer.larc_attribute_plan import late_surplus_options

            late_opts = late_surplus_options(
                {
                    "attribute_weights": dict(zip(tabs, request["goal"]["importance"])),
                    "after_target_credit": request["goal"]["after_target_credit"],
                },
                period_at_day(day),
                goal,
            )
            if "far_surplus_credit" in late_opts:
                request["goal"]["far_surplus_credit"] = late_opts["far_surplus_credit"]
                request["goal"]["far_surplus_buffer"] = late_opts["far_surplus_buffer"]
                if "far_surplus_exact_buffer" in late_opts:
                    request["goal"]["far_surplus_exact_buffer"] = late_opts["far_surplus_exact_buffer"]
            if day in (56, 57, 58):
                spd_mid, wis_mid = self._loh_g_reserve_mids(state, goal, params)
                request["arc2_unmodeled_reserve"] = {
                    "active": True,
                    "spd_mid": spd_mid,
                    "wis_mid": wis_mid,
                    "buffer": float(ext_get(params, "v27_arc2_target_buffer")),
                    "strata_scales": [0.80, 1.20],
                }

    def augment_pre_expedition_spec(
        self,
        params: Any,
        spec: dict[str, Any],
        day: int,
        mei_ok: bool,
        courage_ok: bool,
    ) -> dict[str, Any]:
        if day in (56, 57, 58) and ext_get(params, "arc2_step_vitality_pricing_enabled"):
            spec["two_lesson_floor"] = 56.0 if (mei_ok and courage_ok) else 66.0
            spec["two_lesson_step_bonus"] = 4.5
            spec["two_lesson_step_slope"] = 0.35
            if ext_get(params, "v27_smooth_entry_floor_enabled"):
                spec["smooth_half_width"] = float(ext_get(params, "v27_entry_floor_half_width"))
        return spec

    def augment_year3_shortfall_payload(
        self,
        params: Any,
        payload: dict[str, Any],
        *,
        now: int | None,
        rem_second_exp: int,
        zero_tabs: list[str],
        decked_tabs: list[str],
        state: Any = None,
        goal: Any = None,
    ) -> dict[str, Any]:
        if bool(ext_get(params, "loh_switch_g_enabled")) and state is not None:
            credits = self._loh_projected_credits(state, params, goal=goal)
        else:
            credits = dict(payload.get("shortfall_credits") or {})
            if ext_get(params, "v27_arc2_unmodeled_reserve_enabled") and rem_second_exp > 0 and now is not None and now < 60:
                buf = float(ext_get(params, "v27_arc2_target_buffer"))
                settlement_credit = float(params.year3_unlisted_settlement_stat_credit) if now <= 65 else 0.0
                for key, field in (("speed", "v27_arc2_reserve_spd_mid"), ("wisdom", "v27_arc2_reserve_wis_mid")):
                    if key in zero_tabs or not (not decked_tabs or key in decked_tabs):
                        continue
                    reserve_net = max(0.0, float(ext_get(params, field)) - buf)
                    overseas_old = max(0.0, float(credits.get(key, settlement_credit)) - settlement_credit)
                    overseas_new = max(overseas_old, reserve_net * (rem_second_exp / 5.0))
                    credits[key] = round(settlement_credit + overseas_new, 3)
        payload["shortfall_credits"] = credits
        payload.update(
            {
                "v27_scarcity_taper_enabled": bool(ext_get(params, "v27_scarcity_taper_enabled")),
                "v27_scarcity_full_deficit": float(ext_get(params, "v27_scarcity_full_deficit")),
                "v27_scarcity_min_deficit": float(ext_get(params, "v27_scarcity_min_deficit")),
                "v27_scarcity_min_factor": float(ext_get(params, "v27_scarcity_min_factor")),
                "v28_scarcity_effective_floor": ext_get(params, "v28_scarcity_effective_floor"),
                "v28_scarcity_sta_start": float(ext_get(params, "v28_scarcity_sta_start")),
                "v28_scarcity_sta_full": float(ext_get(params, "v28_scarcity_sta_full")),
                "v29c_scarcity_gate_fix": bool(ext_get(params, "v29c_scarcity_gate_fix")),
                "v29c_scarcity_relative_urgency": bool(ext_get(params, "v29c_scarcity_relative_urgency")),
                "v29c_scarcity_relative_margin": float(ext_get(params, "v29c_scarcity_relative_margin")),
            }
        )
        return payload

    def surplus_scarcity_factors(
        self,
        attributes: dict[str, dict[str, Any]],
        cfg: dict[str, Any],
        sta_eff_target: float,
        sta_residual: float,
    ) -> dict[str, float] | None:
        if not (cfg.get("v27_scarcity_taper_enabled") and cfg.get("year_index") == 3):
            return None
        sta_start = float(cfg.get("v28_scarcity_sta_start", 55.0))
        sta_full = float(cfg.get("v28_scarcity_sta_full", 95.0))
        if sta_residual < sta_start:
            return {}
        sta_blend = min(1.0, (sta_residual - sta_start) / max(1.0, sta_full - sta_start))
        full_def = float(cfg.get("v27_scarcity_full_deficit", 120.0))
        min_def = float(cfg.get("v27_scarcity_min_deficit", 35.0))
        min_fac = float(cfg.get("v27_scarcity_min_factor", 0.60))
        base_surplus = float(cfg.get("surplus_scarcity_factor", 0.50))
        explicit_floor = cfg.get("v28_scarcity_effective_floor")
        effective_floor = float(explicit_floor) if explicit_floor is not None else base_surplus * min_fac
        floor_cap = max(base_surplus, effective_floor) if explicit_floor is not None else base_surplus
        sta_trigger = float(cfg.get("stamina_shortfall_trigger", 110.0))
        gate_fix = bool(cfg.get("v29c_scarcity_gate_fix"))
        relative = bool(cfg.get("v29c_scarcity_relative_urgency"))
        rel_margin = float(cfg.get("v29c_scarcity_relative_margin", 0.10))
        sta_ratio = sta_residual / max(1.0, sta_eff_target)
        out: dict[str, float] = {}
        for key, row in attributes.items():
            if key == "stamina":
                continue
            target = float(row.get("target", 0.0))
            if target <= 0.0:
                continue
            cur = float(row.get("current", 0.0))
            min_cur = min(1300.0, target * 0.84) if key == "speed" else (min(1100.0, target * 0.86) if key == "wisdom" else min(1200.0, target * 0.85))
            if gate_fix:
                min_cur = min(min_cur, 1200.0)
            if cur < min_cur:
                continue
            proj = row.get("projected_final") or {}
            low_val = float(proj.get("low", cur))
            est_val = float(proj.get("estimate", cur))
            key_credit = float((cfg.get("shortfall_credits") or {}).get(key, 0.0))
            cons_est = 0.65 * low_val + 0.35 * est_val + 0.50 * key_credit
            deficit = max(0.0, target - cons_est)
            taper_t = min(1.0, max(0.0, (full_def - deficit) / max(1.0, full_def - min_def)))
            if taper_t > 0.0:
                val = 1.0 - sta_blend * taper_t * (1.0 - effective_floor)
                if est_val >= target and sta_residual >= sta_trigger:
                    val = min(val, floor_cap)
                out[key] = round(val, 4)
            if relative and cur >= 1200.0:
                ratio_k = deficit / target
                if sta_ratio > ratio_k + rel_margin:
                    rel_val = 1.0 - sta_blend * (1.0 - max(effective_floor, ratio_k / max(1e-9, sta_ratio)))
                    out[key] = round(min(out.get(key, 1.0), rel_val), 4)
        return out

    def trajectory_risk_posture(self, params: Any, state: Any, goal: Any) -> dict[str, Any] | None:
        if not ext_get(params, "dynamic_risk_enabled") or state is None:
            return None
        from core.auto_trainer.larc_calendar import period_ordinal
        from core.auto_trainer.larc_strategy_rules import resolve_clocks_remaining, zero_card_tabs

        neutral = {
            "active": False,
            "posture": "neutral",
            "limit_delta_pct": 0.0,
            "aversion_scale": 1.0,
            "mediocre_ahead_aversion_scale": 1.0,
            "pace_delta": 0.0,
            "speed_delta": 0.0,
            "clocks_remaining": 0,
            "clocks_remaining_known": False,
        }
        sc = getattr(state, "scenario_state", None)
        sc = sc if isinstance(sc, dict) else {}
        per = ((sc.get("larc_period") or {}).get("value")) if isinstance(sc.get("larc_period"), dict) else {}
        day = period_ordinal(per or {})
        if day is None:
            turn = getattr(state, "turn", None)
            day = int(turn) if isinstance(turn, int) and turn >= 1 else None

        clocks, clocks_known = resolve_clocks_remaining(state)
        if day is None or day < 18:
            return {**neutral, "active": True, "clocks_remaining": clocks, "clocks_remaining_known": clocks_known}

        stats = getattr(state, "current_stats", None)
        targets = (getattr(goal, "target_stats", None) or {}) if goal is not None else {}
        z_tabs = zero_card_tabs(state)
        expected_ratio = min(0.95, 0.04 + 0.0125 * float(day))

        total_w = 0.0
        weighted_ratio = 0.0
        for key in TRAINING_TYPES:
            if key in z_tabs:
                continue
            cur = _read_stat_value(stats, key)
            if cur is None:
                continue
            tgt = float(targets.get(key, 1200.0)) if _num(targets.get(key)) else 1200.0
            w = 1.6 if key == "speed" else (1.15 if key == "stamina" else 1.0)
            weighted_ratio += w * min(1.12, cur / max(800.0, tgt))
            total_w += w

        if total_w <= 0.0:
            return {**neutral, "active": True, "clocks_remaining": clocks, "clocks_remaining_known": clocks_known}

        mean_ratio = weighted_ratio / total_w
        pace_delta = mean_ratio - expected_ratio

        cur_spd = _read_stat_value(stats, "speed")
        spd_tgt = float(targets.get("speed", 1600.0)) if _num(targets.get("speed")) else 1600.0
        spd_delta = (cur_spd / max(1000.0, spd_tgt) - expected_ratio) if cur_spd is not None else pace_delta

        prev_posture = None
        prev_block = sc.get("larc_risk_posture_prev")
        if isinstance(prev_block, dict):
            prev_posture = prev_block.get("posture")

        ahead_enter = 0.065 if prev_posture == "ahead_protect" else 0.08
        ahead_exit = 0.045 if prev_posture == "ahead_protect" else 0.08
        behind_enter = -0.04 if prev_posture == "behind_push" else -0.065

        aptitudes = sc.get("aptitudes")
        distance_s = bool(sc.get("distance_s") is True or (isinstance(aptitudes, dict) and aptitudes.get("medium") == "S"))
        low_clock_late = clocks_known and clocks == 0 and day >= 65
        critical_window = day in _CRITICAL_RISK_DAYS

        posture = "neutral"
        limit_delta = 0.0
        aversion_scale = 1.0
        mediocre_scale = 1.0

        ahead_thresh = ahead_exit if prev_posture == "ahead_protect" else ahead_enter
        if (
            (pace_delta >= ahead_thresh and spd_delta >= -0.04)
            or (distance_s and day >= 50 and pace_delta >= 0.04 and spd_delta >= -0.03)
            or (low_clock_late and pace_delta >= 0.02 and spd_delta >= -0.04)
        ):
            posture = "ahead_protect"
            tighten = float(ext_get(params, "dynamic_risk_ahead_tighten_pct"))
            if critical_window and pace_delta >= 0.10:
                tighten += 2.0
            limit_delta = -max(0.0, tighten)
            aversion_scale = 1.15
            mediocre_scale = float(ext_get(params, "dynamic_risk_ahead_mediocre_aversion_scale"))
        elif pace_delta <= behind_enter or (day >= 36 and spd_delta <= -0.085):
            posture = "behind_push"
            limit_delta = 0.0
            aversion_scale = float(ext_get(params, "dynamic_risk_behind_aversion_scale"))
            mediocre_scale = 1.0

        return {
            "active": True,
            "posture": posture,
            "limit_delta_pct": round(limit_delta, 3),
            "aversion_scale": round(aversion_scale, 4),
            "mediocre_ahead_aversion_scale": round(mediocre_scale, 4),
            "pace_delta": round(pace_delta, 4),
            "speed_delta": round(spd_delta, 4),
            "clocks_remaining": clocks,
            "clocks_remaining_known": clocks_known,
            "distance_s": bool(distance_s),
        }

    def effective_failure_limit(self, params: Any, state: Any, goal: Any, base_limit: float) -> float:
        if state is not None and ext_get(params, "dynamic_risk_enabled"):
            from core.auto_trainer.larc_strategy_rules import trajectory_risk_posture

            delta = float(trajectory_risk_posture(state, goal).get("limit_delta_pct", 0.0))
            if delta < 0.0:
                floor = min(base_limit, 5.0)
                return round(max(floor, base_limit + delta), 4)
        return base_limit

    def dynamic_risk_score_adjustment(
        self,
        params: Any,
        state: Any,
        goal: Any,
        valuation: dict[str, Any] | None,
        candidate: Any,
    ) -> float:
        prep_taper_adj = 0.0
        if (
            bool(ext_get(params, "v294_pre_niel_low_hp_speed_prep_taper"))
            and state is not None
            and candidate is not None
            and isinstance(valuation, dict)
            and getattr(candidate, "training_type", None) != "wisdom"
        ):
            from core.auto_trainer.larc_calendar import period_ordinal

            per = (((getattr(state, "scenario_state", None) or {}).get("larc_period") or {}).get("value")) or {}
            if period_ordinal(per) == 39 and _num(getattr(state, "vitality", None)):
                comps = valuation.get("components") or {}
                speed_prep = float(comps.get("first_arc_speed_preparation") or 0.0)
                delta = (valuation.get("planning") or {}).get("training_vitality_percent")
                if speed_prep > 0.0 and _num(delta) and float(delta) < 0.0:
                    after = max(0.0, min(100.0, float(state.vitality) + float(delta)))
                    safe_hp = float(params.pre_niel_safe_vitality)
                    if after < safe_hp:
                        hp_deficit = safe_hp - after
                        gains = getattr(candidate, "stats_gain", None) or {}
                        total_stat_gain = sum(max(0, int(gains.get(k, 0) or 0)) for k in TRAINING_TYPES)
                        is_rainbow = _is_rainbow_candidate(candidate)
                        if not (is_rainbow and total_stat_gain >= 85):
                            if is_rainbow or total_stat_gain >= 78:
                                taper = min(0.55, max(0.0, (hp_deficit - 5.0) / 12.0))
                            else:
                                taper = min(1.0, hp_deficit / 10.0)
                            prep_taper_adj = -round(speed_prep * taper, 4)

        dyn_adj = 0.0
        if ext_get(params, "dynamic_risk_enabled") and state is not None and candidate is not None:
            rate = getattr(candidate, "failure_rate", None)
            if _num(rate) and float(rate) > 0.0:
                from core.auto_trainer.larc_strategy_rules import trajectory_risk_posture

                posture = trajectory_risk_posture(state, goal)
                mode = posture.get("posture")
                base_pref = 0.5 * float(rate)
                comps = (valuation or {}).get("components") or {}
                stats_score = float(comps.get("stats", 0.0)) if _num(comps.get("stats")) else 0.0
                if mode == "behind_push":
                    if stats_score >= 16.0 or (getattr(candidate, "training_type", None) == "speed" and float(posture.get("speed_delta", 0.0)) <= -0.07):
                        dyn_adj = round(base_pref * (1.0 - float(posture.get("aversion_scale", 1.0))), 4)
                elif mode == "ahead_protect":
                    scale = float(posture.get("mediocre_ahead_aversion_scale", 1.35)) if stats_score < 20.0 else float(posture.get("aversion_scale", 1.15))
                    dyn_adj = round(-base_pref * max(0.0, scale - 1.0), 4)
        return round(prep_taper_adj + dyn_adj, 4)

    def stamina_lesson_quality_adjustment(
        self,
        params: Any,
        state: Any,
        candidate: Any,
        goal: Any,
        gain_result: dict[str, Any],
        components: dict[str, Any],
        *,
        energy_percent: float | None = None,
    ) -> dict[str, Any]:
        empty = {"score": 0.0, "mode": "inactive"}
        if not ext_get(params, "v27_stamina_quality_pricing_enabled") or state is None or candidate is None:
            return empty
        if getattr(candidate, "training_type", None) != "stamina":
            return empty
        from core.auto_trainer.larc_calendar import period_ordinal
        from core.auto_trainer.larc_recovery import period_value
        from core.auto_trainer.larc_strategy_rules import year3_shortfall_payload

        per = period_value(state)
        year = per.get("year_index")
        day = period_ordinal(per)
        if year == 2 and day in (36, 37, 38):
            arc1_cap = float(ext_get(params, "v294_arc1_stamina_jackpot_bonus_cap"))
            if arc1_cap > 0.0:
                vit_raw = getattr(state, "vitality", None)
                fail_raw = getattr(candidate, "failure_rate", None)
                plan = (gain_result or {}).get("attribute_plan") or {}
                sta_row = (plan.get("attributes") or {}).get("stamina") or {}
                raw_gap = max(0.0, float(sta_row.get("target", 1200.0)) - float(sta_row.get("current", 0.0))) if sta_row else 0.0
                gains = getattr(candidate, "stats_gain", None) or {}
                sta_gain = max(0.0, float(gains.get("stamina", 0.0) or 0.0))
                guts_gain = max(0.0, float(gains.get("guts", 0.0) or 0.0))
                total_sta_guts = sta_gain + guts_gain
                if (
                    _num(vit_raw)
                    and 38.0 <= float(vit_raw) < 55.0
                    and _num(fail_raw)
                    and 0.0 <= float(fail_raw) <= 12.0
                    and getattr(candidate, "friendship", None) is not False
                    and raw_gap >= 550.0
                    and sta_gain >= 50.0
                    and total_sta_guts >= 75.0
                ):
                    gain_scale = min(1.0, (total_sta_guts - 70.0) / 16.0)
                    gap_scale = min(1.0, max(0.75, (raw_gap - 500.0) / 220.0))
                    bonus = round(arc1_cap * gain_scale * gap_scale, 4)
                    return {
                        "score": bonus,
                        "mode": "arc1_moderate_hp_stamina_jackpot_rescue",
                        "raw_gap": round(raw_gap, 1),
                        "sta_gain": sta_gain,
                        "guts_gain": guts_gain,
                    }
            return empty
        if year != 3 and not (year == 2 and day is not None and day >= 44):
            return empty

        plan = (gain_result or {}).get("attribute_plan") or {}
        attrs = plan.get("attributes") or {}
        sta_row = attrs.get("stamina") or {}
        if not sta_row:
            return empty
        target_disp = float(sta_row.get("target", 1250.0))
        cur_disp = float(sta_row.get("current", 0.0))
        raw_gap = max(0.0, target_disp - cur_disp)
        eff_tgt = float(sta_row.get("effective_target", target_disp))
        sta_proj_est = float((sta_row.get("projected_final") or {}).get("estimate", cur_disp))
        sf_cfg = year3_shortfall_payload(state, goal) or {}
        sta_credit = float((sf_cfg.get("shortfall_credits") or {}).get("stamina", 0.0))
        proj_shortfall = max(0.0, eff_tgt - (sta_proj_est + sta_credit))

        gains = getattr(candidate, "stats_gain", None) or {}
        sta_gain = max(0.0, float(gains.get("stamina", 0.0) or 0.0))
        guts_gain = max(0.0, float(gains.get("guts", 0.0) or 0.0))
        skill_pt = max(0.0, float(gains.get("skill_pt", 0.0) or 0.0))
        is_rainbow = _is_rainbow_candidate(candidate)

        if is_rainbow and raw_gap >= 300.0 and proj_shortfall >= 80.0 and sta_gain >= 40.0:
            gain_scale = min(1.0, (sta_gain - 38.0) / max(1.0, float(ext_get(params, "v27_stamina_rainbow_min_gain")) - 38.0 + 3.0))
            gap_pressure = min(1.0, max(0.45, (raw_gap - 250.0) / 200.0) * min(1.15, max(0.55, proj_shortfall / 130.0)))
            bonus = round(float(ext_get(params, "v27_stamina_rainbow_bonus_cap")) * gain_scale * gap_pressure, 4)
            return {
                "score": bonus,
                "mode": "effective_stamina_rainbow_bonus",
                "raw_gap": round(raw_gap, 1),
                "proj_shortfall": round(proj_shortfall, 1),
                "sta_gain": sta_gain,
            }

        rem_actions = int(plan.get("remaining_free_actions") or 12)
        late_last_chance = (day is not None and day >= 58) or rem_actions <= 6
        structural = (
            bool(ext_get(params, "v29c_stamina_structural_deficit"))
            and raw_gap >= float(ext_get(params, "v29c_stamina_structural_raw_gap"))
            and proj_shortfall >= float(ext_get(params, "v29c_stamina_structural_shortfall"))
        )
        if structural and not is_rainbow:
            return {
                "score": 0.0,
                "mode": "structural_deficit_plain_stamina_retained",
                "raw_gap": round(raw_gap, 1),
                "proj_shortfall": round(proj_shortfall, 1),
            }
        hp_cost = float(energy_percent) if _num(energy_percent) else -15.0
        if not is_rainbow and hp_cost <= -10.0 and (sta_gain + guts_gain) < 54.0 and skill_pt < 45.0 and not late_last_chance:
            utility = plan.get("utility") or {}
            rel_w = float((utility.get("attribute_weights") or {}).get("stamina", 1.0))
            stat_w = float(((gain_result.get("weights") or {}).get("stats", 1.0)))
            active_gap = float(sta_row.get("active_gap", 0.0))
            gap_prem = float(sta_row.get("gap_premium", 0.0))
            sta_gap_score = rel_w * stat_w * min(sta_gain, active_gap) * gap_prem
            scale = float(ext_get(params, "v27_stamina_plain_gap_scale"))
            adj = -round(sta_gap_score * max(0.0, 1.0 - scale), 4)
            return {
                "score": adj,
                "mode": "low_quality_plain_stamina_gap_scaled",
                "sta_gap_score": round(sta_gap_score, 3),
                "scale": scale,
            }
        return {"score": 0.0, "mode": "ordinary_stamina_retained"}

    def _trainee_growth_and_deck(self, state: Any, goal: Any) -> tuple[dict[str, float], dict[str, int]]:
        sc = (getattr(state, "scenario_state", None) or {}) if state is not None else {}
        raw_growth = sc.get("trainee_growth_rates") or {}
        gf = {k: 1.0 + max(-50.0, min(80.0, float(raw_growth.get(k, 0.0) or 0.0))) / 100.0 for k in TRAINING_TYPES}
        counts = dict.fromkeys(TRAINING_TYPES, 0)
        raw_counts = sc.get("support_deck_counts")
        if isinstance(raw_counts, dict) and sum(int(raw_counts.get(k, 0) or 0) for k in TRAINING_TYPES) > 0:
            for k in TRAINING_TYPES:
                counts[k] = int(raw_counts.get(k, 0) or 0)
            return gf, counts
        if state is not None:
            try:
                from core.auto_trainer.larc_adaptation_strategy import deck_training_coverage

                cov = deck_training_coverage(state)
                cdict = cov.get("counts") or {}
                if sum(cdict.values()) > 0:
                    for k in TRAINING_TYPES:
                        counts[k] = int(cdict.get(k, 0) or 0)
                    return gf, counts
            except Exception:
                pass
        for t in (getattr(goal, "_support_deck_types", None) or ()):
            name = str(t).strip().lower()
            if name in counts:
                counts[name] += 1
        return gf, counts

    def _loh_g_reserve_mids(self, state: Any, goal: Any, params: Any) -> tuple[float, float]:
        from core.auto_trainer.larc_strategy_rules import decked_tabs, zero_card_tabs

        z_tabs = zero_card_tabs(state) if state is not None else set()
        d_tabs = decked_tabs(state) if state is not None else set()
        if not bool(ext_get(params, "loh_switch_g_enabled")):
            spd_scale = 0.0 if "speed" in z_tabs else (1.0 if (not d_tabs or "speed" in d_tabs) else 0.5)
            wis_scale = 0.0 if "wisdom" in z_tabs else (1.0 if (not d_tabs or "wisdom" in d_tabs) else 0.5)
            return (
                round(float(ext_get(params, "v27_arc2_reserve_spd_mid")) * spd_scale, 3),
                round(float(ext_get(params, "v27_arc2_reserve_wis_mid")) * wis_scale, 3),
            )
        gf, counts = self._trainee_growth_and_deck(state, goal)
        s_scale = float(ext_get(params, "loh_g_supply_scale"))
        spd_n = counts.get("speed", 0)
        wis_n = counts.get("wisdom", 0)
        spd_factor = 0.0 if ("speed" in z_tabs or spd_n == 0) else min(1.55, max(0.60, gf["speed"] * (spd_n / 2.5) * s_scale))
        wis_factor = 0.0 if ("wisdom" in z_tabs or wis_n == 0) else min(1.60, max(0.50, gf["wisdom"] * (wis_n / 1.5) * s_scale))
        return (
            round(float(ext_get(params, "v27_arc2_reserve_spd_mid")) * spd_factor, 3),
            round(float(ext_get(params, "v27_arc2_reserve_wis_mid")) * wis_factor, 3),
        )

    def _loh_projected_credits(self, state: Any, params: Any, goal: Any = None) -> dict[str, float]:
        if state is None:
            return dict.fromkeys(TRAINING_TYPES, 0.0)
        from core.auto_trainer.larc_calendar import period_ordinal
        from core.auto_trainer.larc_recovery import period_value
        from core.auto_trainer.larc_strategy_rules import SECOND_ARC_FREE_DAYS, decked_tabs, zero_card_tabs

        per = period_value(state)
        now = period_ordinal(per)
        if now is None or now < 43:
            return dict.fromkeys(TRAINING_TYPES, 0.0)
        rem_second_exp = sum(1 for d in SECOND_ARC_FREE_DAYS if d >= now)
        settlement_credit = float(params.year3_unlisted_settlement_stat_credit) if now <= 65 else 0.0
        z_tabs = sorted(zero_card_tabs(state))
        d_tabs = sorted(decked_tabs(state))
        use_g = bool(ext_get(params, "loh_switch_g_enabled"))
        gf, counts = self._trainee_growth_and_deck(state, goal) if use_g else (dict.fromkeys(TRAINING_TYPES, 1.0), {})
        spd_mid, wis_mid = self._loh_g_reserve_mids(state, goal, params)
        s_scale = float(ext_get(params, "loh_g_supply_scale")) if use_g else 1.0
        spd_n = counts.get("speed", 0)
        unmodeled = bool(ext_get(params, "v27_arc2_unmodeled_reserve_enabled"))
        buf = float(ext_get(params, "v27_arc2_target_buffer"))
        credits: dict[str, float] = {}
        for key in TRAINING_TYPES:
            overseas_credit = 0.0
            if rem_second_exp > 0:
                if key not in z_tabs:
                    factor = 1.0 if (not d_tabs or key in d_tabs) else 0.5
                    overseas_credit = rem_second_exp * float(params.second_exp_overseas_stat_credit_per_turn) * factor * gf[key]
                if unmodeled and now < 60:
                    if key == "speed" and spd_mid > 0.0:
                        overseas_credit = max(overseas_credit, max(0.0, spd_mid - buf) * (rem_second_exp / 5.0))
                    elif key == "wisdom" and wis_mid > 0.0:
                        overseas_credit = max(overseas_credit, max(0.0, wis_mid - buf) * (rem_second_exp / 5.0))
                if use_g and key == "power" and key in z_tabs and spd_n > 0:
                    overseas_credit = rem_second_exp * 5.0 * gf["power"] * min(1.5, max(0.4, spd_n / 2.5)) * s_scale
            credits[key] = round(settlement_credit + overseas_credit, 3)
        return credits

    def _loh_deficit_goal_params(self, state: Any, params: Any) -> dict[str, Any] | None:
        if not bool(ext_get(params, "loh_switch_d_enabled")) or state is None:
            return None
        from core.auto_trainer.larc_calendar import period_ordinal
        from core.auto_trainer.larc_recovery import period_value

        day = period_ordinal(period_value(state))
        if day is None or day < int(ext_get(params, "loh_d_min_day")):
            return None
        kappas = [
            0.0,
            float(ext_get(params, "loh_d_sta_kappa")),
            float(ext_get(params, "loh_d_pow_kappa")),
            0.0,
            0.0,
        ]
        if not any(k > 0.0 for k in kappas):
            return None
        starts = [
            60.0,
            float(ext_get(params, "loh_d_sta_shortfall_start")),
            float(ext_get(params, "loh_d_pow_shortfall_start")),
            60.0,
            60.0,
        ]
        full = float(ext_get(params, "loh_d_sta_shortfall_full"))
        pow_full = float(ext_get(params, "loh_d_pow_shortfall_full"))
        return {"kappas": kappas, "starts": starts, "full": full,
                "fulls": [full, full, pow_full, full, full]}

    def _with_loh_deficit(self, current: Any, kappas: Any, starts: Any,
                          full: Any, fulls: Any = None) -> Any:
        """One projection shared by departure and tail, with legacy base support."""
        fields = getattr(type(current), "__dataclass_fields__", {})
        if "loh_deficit_kappas" not in fields:
            return current
        updates = {
            "loh_deficit_kappas": tuple(float(x) for x in kappas),
            "loh_deficit_starts": tuple(float(x) for x in starts),
            "loh_deficit_full": float(full),
        }
        if "loh_deficit_fulls" in fields and fulls is not None:
            updates["loh_deficit_fulls"] = tuple(float(x) for x in fulls)
        return replace(current, **updates)

    def stamina_deficit_scarcity(
        self,
        params: Any,
        state: Any,
        candidate: Any,
        goal: Any,
        gain_result: dict[str, Any],
    ) -> dict[str, Any]:
        empty = {"score": 0.0, "mode": "inactive"}
        if bool(ext_get(params, "loh_switch_d_enabled")) and state is not None and candidate is not None:
            from core.auto_trainer.larc_calendar import period_ordinal
            from core.auto_trainer.larc_recovery import period_value

            per = period_value(state)
            day = period_ordinal(per)
            if day is None or day < int(ext_get(params, "loh_d_min_day")):
                return empty
            plan = (gain_result or {}).get("attribute_plan") or {}
            attrs = plan.get("attributes") or {}
            if not attrs:
                return empty
            gains = getattr(candidate, "stats_gain", None) or {}
            utility = plan.get("utility") or {}
            weights_map = utility.get("attribute_weights") or {}
            stat_w = float(((gain_result or {}).get("weights") or {}).get("stats", 1.0))
            credits = self._loh_projected_credits(state, params, goal=goal)
            total_score = 0.0
            details: dict[str, Any] = {}
            specs = (
                ("stamina", float(ext_get(params, "loh_d_sta_kappa")), 12.0, 40.0,
                 float(ext_get(params, "loh_d_sta_shortfall_start")),
                 float(ext_get(params, "loh_d_sta_shortfall_full"))),
                ("power", float(ext_get(params, "loh_d_pow_kappa")), 18.0, 45.0,
                 float(ext_get(params, "loh_d_pow_shortfall_start")),
                 float(ext_get(params, "loh_d_pow_shortfall_full"))),
            )
            for stat_k, kappa, min_g, full_g, sf_start, sf_full in specs:
                if kappa <= 0.0:
                    continue
                g_val = max(0.0, float(gains.get(stat_k, 0.0) or 0.0))
                row = attrs.get(stat_k) or {}
                if g_val < min_g or not row:
                    continue
                eff_tgt = float(row.get("effective_target", row.get("target", 1250.0)))
                cur = float(row.get("current", 0.0))
                proj_est = float((row.get("projected_final") or {}).get("estimate", cur))
                proj_sf = max(0.0, eff_tgt - (proj_est + float(credits.get(stat_k, 0.0))))
                if proj_sf <= sf_start:
                    continue
                pressure = min(1.0, (proj_sf - sf_start) / max(1.0, sf_full - sf_start))
                gain_quality = min(1.0, g_val / full_g)
                usable = min(g_val, float(row.get("active_gap", g_val)))
                rel_w = float(weights_map.get(stat_k, 1.0))
                part = round(kappa * rel_w * stat_w * usable * pressure * gain_quality, 4)
                total_score += part
                details[stat_k] = {
                    "proj_shortfall": round(proj_sf, 1),
                    "pressure": round(pressure, 4),
                    "gain": g_val,
                    "gain_quality": round(gain_quality, 3),
                    "score": part,
                }
            if not total_score:
                return empty
            return {"score": round(total_score, 4), "mode": "loh_switch_d_deficit_pricing", "details": details}
        if not bool(ext_get(params, "v29c_stamina_structural_deficit")) or state is None or candidate is None:
            return empty
        from core.auto_trainer.larc_calendar import period_ordinal
        from core.auto_trainer.larc_recovery import period_value
        from core.auto_trainer.larc_strategy_rules import year3_shortfall_payload

        per = period_value(state)
        year = per.get("year_index")
        day = period_ordinal(per)
        if year != 3 and not (year == 2 and day is not None and day >= 44):
            return empty
        gains = getattr(candidate, "stats_gain", None) or {}
        sta_gain = max(0.0, float(gains.get("stamina", 0.0) or 0.0))
        if sta_gain <= 0.0:
            return empty
        plan = (gain_result or {}).get("attribute_plan") or {}
        sta_row = (plan.get("attributes") or {}).get("stamina") or {}
        if not sta_row:
            return empty
        target_disp = float(sta_row.get("target", 1250.0))
        cur_disp = float(sta_row.get("current", 0.0))
        raw_gap = max(0.0, target_disp - cur_disp)
        eff_tgt = float(sta_row.get("effective_target", target_disp))
        sta_proj_est = float((sta_row.get("projected_final") or {}).get("estimate", cur_disp))
        sf_cfg = year3_shortfall_payload(state, goal) or {}
        sta_credit = float((sf_cfg.get("shortfall_credits") or {}).get("stamina", 0.0))
        proj_shortfall = max(0.0, eff_tgt - (sta_proj_est + sta_credit))
        if raw_gap < float(ext_get(params, "v29c_stamina_structural_raw_gap")) or proj_shortfall < float(ext_get(params, "v29c_stamina_structural_shortfall")):
            return empty
        utility = plan.get("utility") or {}
        rel_w = float((utility.get("attribute_weights") or {}).get("stamina", 1.0))
        stat_w = float(((gain_result or {}).get("weights") or {}).get("stats", 1.0))
        usable = min(sta_gain, float(sta_row.get("active_gap", sta_gain)))
        pressure = min(1.0, proj_shortfall / max(1.0, float(ext_get(params, "v29c_stamina_deficit_full"))))
        score = round(float(ext_get(params, "v29c_stamina_deficit_kappa")) * rel_w * stat_w * usable * pressure, 4)
        return {
            "score": score,
            "mode": "structural_stamina_deficit_scarcity",
            "raw_gap": round(raw_gap, 1),
            "proj_shortfall": round(proj_shortfall, 1),
            "pressure": round(pressure, 4),
            "sta_gain": sta_gain,
        }

    def high_hp_wisdom_stamina_trade(
        self,
        params: Any,
        state: Any,
        candidate: Any,
        goal: Any,
        features: dict[str, Any] | None = None,
        *,
        gain_result: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        empty = {"score": 0.0, "mode": "inactive"}
        if state is None or candidate is None:
            return empty
        # Switch W replaces only the wisdom term; stamina retention is controlled independently below.
        if bool(ext_get(params, "loh_switch_w_enabled")) and getattr(candidate, "training_type", None) == "wisdom":
            from core.auto_trainer.larc_calendar import period_ordinal
            from core.auto_trainer.larc_recovery import period_value

            day = period_ordinal(period_value(state))
            if day is None or day < int(ext_get(params, "loh_w_min_day")):
                return empty
            vit_raw = getattr(state, "vitality", None)
            if not _num(vit_raw):
                return empty
            vit = float(vit_raw)
            hp_start = float(ext_get(params, "loh_w_hp_start"))
            hp_full = float(ext_get(params, "loh_w_hp_full"))
            if vit <= hp_start:
                return empty
            hp_scale = min(1.0, (vit - hp_start) / max(1.0, hp_full - hp_start))
            wis_gain = float((getattr(candidate, "stats_gain", None) or {}).get("wisdom", 0.0) or 0.0)
            if wis_gain <= 0.0:
                return empty
            plan = (gain_result or {}).get("attribute_plan") or {}
            wis_row = (plan.get("attributes") or {}).get("wisdom") or {}
            if not wis_row:
                return empty
            cur_wis = float(wis_row.get("current", 0.0))
            tgt_wis = float(wis_row.get("effective_target", wis_row.get("target", 1250.0)))
            proj_est = float((wis_row.get("projected_final") or {}).get("estimate", cur_wis))
            budget = max(1.0, float(plan.get("estimated_training_budget") or 1.0))
            future_without = max(0.0, proj_est - cur_wis) * max(0.0, budget - 1.0) / budget
            wis_credit = 0.5 * float(self._loh_projected_credits(state, params, goal=goal).get("wisdom", 0.0))
            proj_if_take = cur_wis + wis_gain + future_without + wis_credit
            overflow = max(0.0, min(wis_gain, proj_if_take - tgt_wis))
            if overflow <= 0.0:
                return empty
            utility = plan.get("utility") or {}
            rel_w = float((utility.get("attribute_weights") or {}).get("wisdom", 1.0))
            after_credit = float(utility.get("after_target_credit", 0.5))
            scarcity_scale = float((plan.get("scarcity_factors") or {}).get("wisdom", 1.0))
            restore = bool(utility.get("restore_high_stat_value", True))
            stat_w = float(((gain_result or {}).get("weights") or {}).get("stats", 1.0))
            active_gap = float(wis_row.get("active_gap", wis_gain))
            gap_prem = float(wis_row.get("gap_premium", 0.0))
            ov_start = cur_wis + wis_gain - overflow
            ov_end = cur_wis + wis_gain
            ov_below = max(0.0, min(ov_end, tgt_wis) - ov_start)
            ov_above = max(0.0, ov_end - max(ov_start, tgt_wis))
            ov_gap = max(0.0, min(ov_end, cur_wis + active_gap) - ov_start)
            ov_high = max(0.0, min(ov_end, tgt_wis) - max(ov_start, 1200.0)) if restore else 0.0
            attr_score_ov = rel_w * stat_w * (
                ov_below + ov_above * after_credit + ov_gap * gap_prem
                + scarcity_scale * (ov_high + min(ov_high, ov_gap) * gap_prem)
            )
            retention = min(1.0, max(0.0, float(ext_get(params, "loh_w_overflow_retention"))))
            penalty = round(-attr_score_ov * (1.0 - retention) * hp_scale, 4)
            return {
                "score": penalty,
                "mode": "loh_switch_w_projected_overflow_discount",
                "vitality": vit,
                "hp_scale": round(hp_scale, 3),
                "wis_gain": wis_gain,
                "projected_overflow": round(overflow, 1),
                "proj_if_take": round(proj_if_take, 1),
            }
        if bool(ext_get(params, "loh_disable_legacy_static_trade")):
            return empty
        if not bool(ext_get(params, "v29_high_hp_wisdom_stamina_trade_enabled")):
            return empty
        from core.auto_trainer.larc_recovery import period_value

        per = period_value(state)
        year = per.get("year_index")
        if type(year) is not int or year < int(ext_get(params, "v29_high_hp_trade_min_year")):
            return empty
        vit_raw = getattr(state, "vitality", None)
        if not _num(vit_raw):
            return empty
        vit = float(vit_raw)
        if vit < float(ext_get(params, "v29_high_hp_trade_min_vitality")):
            return empty

        tab = getattr(candidate, "training_type", None)
        fail_raw = getattr(candidate, "failure_rate", None)
        max_fail = float(ext_get(params, "v29_high_hp_trade_max_failure_rate"))
        if tab == "wisdom":
            fail = 0.0 if fail_raw is None else (float(fail_raw) if _num(fail_raw) else None)
        else:
            fail = float(fail_raw) if _num(fail_raw) else None
        if fail is None or fail > max_fail:
            return empty

        gains = getattr(candidate, "stats_gain", None) or {}
        if tab == "wisdom":
            wis_gain = gains.get("wisdom")
            if (
                _num(wis_gain)
                and vit >= float(ext_get(params, "v29_high_hp_mediocre_wisdom_min_vitality"))
                and 0.0 < float(wis_gain) < float(ext_get(params, "v29_high_hp_mediocre_wisdom_max_gain"))
            ):
                return {
                    "score": round(-abs(float(ext_get(params, "v29_high_hp_mediocre_wisdom_penalty"))), 4),
                    "mode": "high_hp_mediocre_wisdom_suppressed",
                    "vitality": vit,
                    "gain_wisdom": float(wis_gain),
                }
            return empty

        if tab == "stamina":
            sta_gain = gains.get("stamina")
            if not _num(sta_gain) or float(sta_gain) < float(ext_get(params, "v29_high_hp_stamina_min_gain")):
                return empty
            cur_stats = getattr(state, "current_stats", None) or {}
            cur_sta = cur_stats.get("stamina") if isinstance(cur_stats, dict) else getattr(cur_stats, "stamina", None)
            targets = (getattr(goal, "target_stats", None) or {}) if goal is not None else {}
            tgt_sta = targets.get("stamina") if isinstance(targets, dict) else getattr(targets, "stamina", None)
            if not _num(cur_sta) or not _num(tgt_sta):
                return empty
            gap_stamina = max(0.0, float(tgt_sta) - float(cur_sta))
            if gap_stamina < float(ext_get(params, "v29_high_hp_stamina_min_gap")):
                return empty
            feats = features if isinstance(features, dict) else {}
            raw_charge = (feats.get("net_charge") or {}).get("known_value")
            raw_full = (feats.get("newly_full") or {}).get("known_value")
            charge_cells = float(raw_charge) if _num(raw_charge) else 0.0
            newly_full = float(raw_full) if _num(raw_full) else 0.0
            charge_units = min(
                float(ext_get(params, "v29_high_hp_stamina_charge_cap")),
                max(0.0, charge_cells) + max(0.0, newly_full),
            )
            score = round(
                float(ext_get(params, "v29_high_hp_stamina_base_bonus"))
                + float(ext_get(params, "v29_high_hp_stamina_charge_bonus")) * charge_units,
                4,
            )
            return {
                "score": score,
                "mode": "high_hp_stamina_gap_boosted",
                "vitality": vit,
                "gain_stamina": float(sta_gain),
                "gap_stamina": gap_stamina,
                "charge_units": charge_units,
            }
        return empty

    def apply_weak_training_recovery_comparison(
        self,
        params: Any,
        state: Any,
        goal: Any,
        scored: list[dict[str, Any]],
        future_reference: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        if not c6_weak_train_enabled(params) or state is None or not isinstance(scored, list):
            return {"active": False, "adjusted": [], "diagnostics": {"active": False}}
        from core.auto_trainer.larc_calendar import is_overseas, period_ordinal
        from core.auto_trainer.larc_recovery import PLANNING_START_ENERGY, period_value
        from core.auto_trainer.rejection_policy import is_hard_rejected

        per = period_value(state)
        day = period_ordinal(per)
        if per.get("year_index") not in {2, 3} or (day is not None and is_overseas(day)):
            return {"active": False, "adjusted": [], "diagnostics": {"active": False}}
        lo_hp, hi_hp = ext_get(params, "v27_weak_train_hp_band")
        if not _num(state.vitality) or not (lo_hp <= float(state.vitality) <= hi_hp):
            return {"active": False, "adjusted": [], "diagnostics": {"active": False}}

        recovery_rows = [
            r
            for r in scored
            if r.get("action") in {"outing", "rest"}
            and not is_hard_rejected(r)
            and r.get("allowed") is not False
            and r.get("eligible") is not False
        ]
        if not recovery_rows:
            return {"active": False, "adjusted": [], "diagnostics": {"active": False}}
        best_rec = max(recovery_rows, key=lambda r: r.get("score", float("-inf")))
        rec_eh = (best_rec.get("planning") or {}).get("energy_horizon") or {}
        rec_supported = float(rec_eh.get("estimated_trainings_supported") or 2.0)
        trainable_hp = float(PLANNING_START_ENERGY.get(getattr(goal, "risk_tolerance", "low"), 45.0))

        by_tab = {getattr(c, "training_type", None): c for c in (getattr(state, "training_options", None) or ())}
        ref_med = float((future_reference or {}).get("training") or 0.0)
        use_quantile = ref_med > 20.0
        weak_bar = (ref_med * float(ext_get(params, "v27_weak_train_quantile_ratio"))) if use_quantile else 42.0
        adjusted = []
        diag = {
            "active": True,
            "entered": 0,
            "skipped_rainbow": 0,
            "skipped_ss_or_full": 0,
            "exempt_recoverable_wisdom": 0,
            "exempt_net_charge": 0,
            "skipped_above_bar": 0,
            "skipped_missing_support": 0,
            "used_quantile_bar": int(use_quantile),
            "used_fallback_42": int(not use_quantile),
            "skipped_support_gap_or_hp": 0,
            "penalized": 0,
        }
        exempt_charge_min = int(ext_get(params, "v28_c6_exempt_net_charge_min"))
        exempt_rec_wis = bool(ext_get(params, "v28_c6_exempt_recoverable_wisdom"))
        pen_cap = float(ext_get(params, "v27_weak_train_penalty_cap"))

        for row in scored:
            if row.get("action") != "train" and not str(row.get("action_id", "")).startswith("train:"):
                continue
            if is_hard_rejected(row):
                continue
            diag["entered"] += 1
            tab = row.get("training_type") or row.get("target")
            cand = by_tab.get(tab)
            if cand is None or _is_rainbow_candidate(cand):
                diag["skipped_rainbow"] += 1
                continue
            comps = row.get("components") or {}
            if float(comps.get("ss_preparation") or 0.0) > 0.0:
                diag["skipped_ss_or_full"] += 1
                continue
            feats = row.get("features") or {}
            newly_full = (feats.get("newly_full") or {}).get("known_value")
            if isinstance(newly_full, int) and newly_full > 0:
                diag["skipped_ss_or_full"] += 1
                continue
            net_charge = (feats.get("net_charge") or {}).get("known_value")
            if exempt_charge_min > 0 and isinstance(net_charge, int) and net_charge >= exempt_charge_min and float(comps.get("net_charge") or 0.0) > 0.0:
                diag["exempt_net_charge"] += 1
                continue
            eh = (row.get("planning") or {}).get("energy_horizon") or {}
            after_hp = eh.get("after_vitality_percent")
            if exempt_rec_wis and tab == "wisdom" and _num(after_hp) and float(state.vitality) < trainable_hp <= float(after_hp):
                diag["exempt_recoverable_wisdom"] += 1
                continue
            immediate_yield = sum(
                float(comps.get(k) or 0.0)
                for k in ("stats", "dynamic_attribute_gap", "high_stat_target_scarcity", "skill_pt", "effective_bond", "net_charge", "supporter_deadline_preference")
            )
            if immediate_yield >= weak_bar:
                diag["skipped_above_bar"] += 1
                continue
            weak_supported = eh.get("estimated_trainings_supported")
            if not _num(after_hp) or not _num(weak_supported):
                diag["skipped_missing_support"] += 1
                continue
            support_gap = rec_supported - float(weak_supported)
            if float(after_hp) < 68.0 and support_gap >= 0.45:
                pen = -round(min(pen_cap, support_gap * 6.5), 4)
                prev = float(comps.pop("weak_training_two_step_adjustment", 0.0))
                comps["weak_training_two_step_adjustment"] = pen
                row["components"] = comps
                row["score"] = round(float(row["score"]) + pen - prev, 4)
                diag["penalized"] += 1
                adjusted.append({"action_id": row.get("action_id"), "penalty": pen, "immediate_yield": round(immediate_yield, 2), "weak_bar": round(weak_bar, 2)})
            else:
                diag["skipped_support_gap_or_hp"] += 1
        for row in scored:
            if row.get("action") == "train" or str(row.get("action_id", "")).startswith("train:"):
                row.setdefault("planning", {})["c6_weak_train"] = dict(diag)
        return {"active": True, "adjusted": adjusted, "diagnostics": diag}

    def builtin_score_tuning(self, revision: str | None) -> dict[str, Any] | None:
        if revision in ("2.5.1", "2.7_eng", "2.7_a", "2.7_b", "2.7_c", "2.7"):
            return {"mode": "formula", "factors": {}, "formula": BUILTIN_2_5_1_S3_STA_FORMULA}
        if revision == "2.6.1":
            return {"mode": "formula", "factors": {}, "formula": BUILTIN_2_6_1_S2W2_FORMULA}
        return None

    def has_builtin_score_tuning(self, revision: str | None) -> bool:
        return revision in ("2.5.1", "2.6.1", "2.7_eng", "2.7_a", "2.7_b", "2.7_c", "2.7")
