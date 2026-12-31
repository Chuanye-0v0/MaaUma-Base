"""Tiered priority-ladder skill compiler for race & terminal LoH/CM builds.

Compiled output uses the standard `uma.skill_preference_profile.v1` +
`-arc-target-cm` suffix so D1's existing family-aware knapsack optimizer,
batch validator, and multi-batch purchase workers execute it unchanged.
"""
from __future__ import annotations

from copy import deepcopy
import importlib.util
import math
from pathlib import Path
import re
import sys


def _load_isolated_passes(name):
    # D1 loads this compiler by filename while a different backend owns "core".
    spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(name + ".py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


# A file loader can assign a dotted name under a different backend's package.
_package_paths = getattr(sys.modules.get(__package__), "__path__", ())
if any(Path(location) == Path(__file__).parent for location in _package_paths):
    from .tiered_candidates import CandidatePasses as _CandidatePasses
    from .tiered_promotions import PromotionPasses as _PromotionPasses
    from .tiered_selection import SelectionPasses as _SelectionPasses
else:
    _CandidatePasses = _load_isolated_passes("tiered_candidates").CandidatePasses
    _PromotionPasses = _load_isolated_passes("tiered_promotions").PromotionPasses
    _SelectionPasses = _load_isolated_passes("tiered_selection").SelectionPasses


_WITHIN_ORDERS = frozenset({"discount_cost_first", "strict_order"})
_UNLISTED_POLICIES = frozenset({"skip", "safe_cm_fallback"})
_CLASSIC_MODES = frozenset({"stat_rescue", "skip", "allowlist"})
_SENIOR_MODES = frozenset({"speed_only", "t0_only", "skip", "full"})
_TERMINAL_MODES = frozenset({"full_ladder", "skip"})
_EVO_BRANCHES = frozenset({"original", "scenario", "skip", "branch_1", "branch_2"})

_LADDER_KEYS = frozenset({
    "tiers", "avoid", "unlisted_policy", "within_tier_order", "allow_lower_fallback",
    "groundwork_gate", "stamina_gap_boost", "green_skill_quota", "accel_group_caps",
    "mutex_groups", "combo_promotions",
})
_TIER_KEYS = frozenset({"id", "label", "skills", "within_tier_order", "max_count"})
_GROUNDWORK_KEYS = frozenset({"enabled", "min_sources", "reliable_active_pair"})
_STAMINA_BOOST_KEYS = frozenset({"enabled", "min_stamina", "use_hp_gate", "promote_skills"})
_GREEN_QUOTA_KEYS = frozenset({"enabled", "min_count", "skills", "last_resort_skills", "spillover_enabled"})
_ACCEL_CAP_KEYS = frozenset({"group_id", "skills", "max_count", "overflow_tier_shift"})
_MUTEX_GROUP_KEYS = frozenset({"group_id", "skills", "max_count", "order"})
_COMBO_PROMO_KEYS = frozenset({"combo_id", "require_all", "promote_skills", "target_tier", "exclusive_recovery_trigger"})
_STAGE_KEYS = frozenset({"classic_arc", "senior_arc", "terminal"})
_CLASSIC_KEYS = frozenset({
    "mode", "speed_threshold", "stamina_threshold", "max_skills",
    "allowed_tiers", "min_discount_percent", "reserve_pt", "prefer_white", "allow_recovery",
})
_SENIOR_KEYS = frozenset({
    "mode", "allowed_tiers", "max_skills", "reserve_pt", "allow_recovery",
    "skill_allowlist", "max_spend_pt",
})
_TERMINAL_KEYS = frozenset({"mode"})
_EVO_KEYS = frozenset({"enabled", "default_branch", "overrides", "by_card"})


def _cm():
    cached = sys.modules.get("_pacer_cm_skill_compiler")
    if cached is not None:
        return cached
    path = Path(__file__).with_name("cm_skill_compiler.py")
    spec = importlib.util.spec_from_file_location("_pacer_cm_skill_compiler", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _dedupe_str_list(raw, err_prefix: str, *, max_items: int | None = 200) -> list[str]:
    if not isinstance(raw, list) or (max_items is not None and len(raw) > max_items):
        raise ValueError(f"{err_prefix}_invalid")
    seen = set()
    out = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            raise ValueError(f"{err_prefix}_entry_invalid")
        clean = item.strip()
        if clean not in seen:
            seen.add(clean)
            out.append(clean)
    return out


def _require_bool(val, err: str) -> bool:
    if type(val) is not bool:
        raise ValueError(err)
    return val


def _require_int_range(val, low: int, high: int, err: str) -> int:
    if type(val) is not int or not low <= val <= high:
        raise ValueError(err)
    return val


def normalize_ladder_policy(value=None) -> dict:
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - _LADDER_KEYS:
        raise ValueError("arc_policy_ladder_invalid")

    within_order = value.get("within_tier_order", "discount_cost_first")
    if within_order not in _WITHIN_ORDERS:
        raise ValueError("arc_policy_ladder_within_order_invalid")

    unlisted = value.get("unlisted_policy", "skip")
    if unlisted not in _UNLISTED_POLICIES:
        raise ValueError("arc_policy_ladder_unlisted_policy_invalid")

    allow_lower = _require_bool(
        value.get("allow_lower_fallback", True),
        "arc_policy_ladder_allow_lower_fallback_invalid",
    )

    raw_tiers = value.get("tiers", [])
    if not isinstance(raw_tiers, list) or len(raw_tiers) > 8:
        raise ValueError("arc_policy_ladder_tiers_invalid")
    tiers = []
    tier_ids = set()
    for row in raw_tiers:
        if not isinstance(row, dict) or set(row) - _TIER_KEYS:
            raise ValueError("arc_policy_ladder_tier_invalid")
        tid = row.get("id")
        if not isinstance(tid, str) or not tid.strip() or tid.strip() in tier_ids:
            raise ValueError("arc_policy_ladder_tier_id_invalid")
        tid = tid.strip()
        tier_ids.add(tid)
        label = row.get("label", tid)
        if not isinstance(label, str) or not label.strip():
            raise ValueError("arc_policy_ladder_tier_label_invalid")
        t_order = row.get("within_tier_order", within_order)
        if t_order is None:
            t_order = within_order
        if t_order not in _WITHIN_ORDERS:
            raise ValueError("arc_policy_ladder_tier_order_invalid")
        max_count = row.get("max_count")
        if max_count is not None:
            max_count = _require_int_range(max_count, 1, 48, "arc_policy_ladder_tier_max_count_invalid")
        # A shared tier (or the deny list) may contain the whole catalog.
        # The number of purchases is still limited independently at each stage.
        skills = _dedupe_str_list(row.get("skills", []), "arc_policy_ladder_tier_skills", max_items=None)
        tiers.append({
            "id": tid,
            "label": label.strip(),
            "skills": skills,
            "within_tier_order": t_order,
            "max_count": max_count,
        })

    avoid = _dedupe_str_list(value.get("avoid", []), "arc_policy_ladder_avoid", max_items=None)

    gw_raw = value.get("groundwork_gate") or {}
    if not isinstance(gw_raw, dict) or set(gw_raw) - _GROUNDWORK_KEYS:
        raise ValueError("arc_policy_groundwork_gate_invalid")
    groundwork_gate = {
        "enabled": _require_bool(gw_raw.get("enabled", False), "arc_policy_groundwork_enabled_invalid"),
        "min_sources": _require_int_range(
            gw_raw.get("min_sources", 3), 1, 6, "arc_policy_groundwork_min_sources_invalid"
        ),
        "reliable_active_pair": _require_bool(
            gw_raw.get("reliable_active_pair", False), "arc_policy_groundwork_reliable_active_pair_invalid"
        ),
    }

    sb_raw = value.get("stamina_gap_boost") or {}
    if not isinstance(sb_raw, dict) or set(sb_raw) - _STAMINA_BOOST_KEYS:
        raise ValueError("arc_policy_stamina_boost_invalid")
    min_sta = sb_raw.get("min_stamina")
    if min_sta is not None:
        min_sta = _require_int_range(min_sta, 0, 3000, "arc_policy_stamina_boost_min_stamina_invalid")
    stamina_gap_boost = {
        "enabled": _require_bool(sb_raw.get("enabled", False), "arc_policy_stamina_boost_enabled_invalid"),
        "min_stamina": min_sta,
        "use_hp_gate": _require_bool(sb_raw.get("use_hp_gate", True), "arc_policy_stamina_boost_hp_gate_invalid"),
        "promote_skills": _dedupe_str_list(
            sb_raw.get("promote_skills", []), "arc_policy_stamina_boost_promote_skills"
        ),
    }

    gq_raw = value.get("green_skill_quota") or {}
    if not isinstance(gq_raw, dict) or set(gq_raw) - _GREEN_QUOTA_KEYS:
        raise ValueError("arc_policy_green_quota_invalid")
    green_skill_quota = {
        "enabled": _require_bool(gq_raw.get("enabled", False), "arc_policy_green_quota_enabled_invalid"),
        "spillover_enabled": _require_bool(
            gq_raw.get("spillover_enabled", False), "arc_policy_green_quota_spillover_invalid"
        ),
        "min_count": _require_int_range(
            gq_raw.get("min_count", 3), 1, 12, "arc_policy_green_quota_min_count_invalid"
        ),
        "skills": _dedupe_str_list(gq_raw.get("skills", []), "arc_policy_green_quota_skills"),
        "last_resort_skills": _dedupe_str_list(
            gq_raw.get("last_resort_skills", []), "arc_policy_green_quota_last_resort"
        ),
    }

    raw_caps = value.get("accel_group_caps", [])
    if not isinstance(raw_caps, list) or len(raw_caps) > 16:
        raise ValueError("arc_policy_accel_caps_invalid")
    caps = []
    cap_ids = set()
    for row in raw_caps:
        if not isinstance(row, dict) or set(row) - _ACCEL_CAP_KEYS:
            raise ValueError("arc_policy_accel_cap_invalid")
        gid = row.get("group_id")
        if not isinstance(gid, str) or not gid.strip() or gid.strip() in cap_ids:
            raise ValueError("arc_policy_accel_cap_group_id_invalid")
        gid = gid.strip()
        cap_ids.add(gid)
        caps.append({
            "group_id": gid,
            "skills": _dedupe_str_list(row.get("skills", []), "arc_policy_accel_cap_skills"),
            "max_count": _require_int_range(row.get("max_count", 1), 1, 12, "arc_policy_accel_cap_max_count_invalid"),
            "overflow_tier_shift": _require_int_range(
                row.get("overflow_tier_shift", 1), 1, 8, "arc_policy_accel_cap_shift_invalid"
            ),
        })

    raw_combos = value.get("combo_promotions", [])
    if not isinstance(raw_combos, list) or len(raw_combos) > 16:
        raise ValueError("arc_policy_combo_promotions_invalid")
    combos = []
    combo_ids = set()
    for row in raw_combos:
        if not isinstance(row, dict) or set(row) - _COMBO_PROMO_KEYS:
            raise ValueError("arc_policy_combo_promotion_invalid")
        cid = row.get("combo_id")
        if not isinstance(cid, str) or not cid.strip() or cid.strip() in combo_ids:
            raise ValueError("arc_policy_combo_id_invalid")
        cid = cid.strip()
        combo_ids.add(cid)
        req_all = _dedupe_str_list(row.get("require_all", []), "arc_policy_combo_require_all")
        promo_skills = _dedupe_str_list(row.get("promote_skills", []), "arc_policy_combo_promote_skills")
        if not req_all or not promo_skills:
            raise ValueError("arc_policy_combo_empty_invalid")
        t_tier = row.get("target_tier", tiers[0]["id"] if tiers else "T0")
        if not isinstance(t_tier, str) or not t_tier.strip() or (tier_ids and t_tier.strip() not in tier_ids):
            raise ValueError("arc_policy_combo_target_tier_invalid")
        combos.append({
            "combo_id": cid,
            "require_all": req_all,
            "promote_skills": promo_skills,
            "target_tier": t_tier.strip(),
            "exclusive_recovery_trigger": _require_bool(
                row.get("exclusive_recovery_trigger", False),
                "arc_policy_combo_exclusive_recovery_invalid",
            ),
        })

    raw_mutex = value.get("mutex_groups", [])
    if not isinstance(raw_mutex, list) or len(raw_mutex) > 16:
        raise ValueError("arc_policy_mutex_groups_invalid")
    mutex_groups = []
    mutex_ids = set()
    for row in raw_mutex:
        if not isinstance(row, dict) or set(row) - _MUTEX_GROUP_KEYS:
            raise ValueError("arc_policy_mutex_group_invalid")
        gid = row.get("group_id")
        if not isinstance(gid, str) or not gid.strip() or gid.strip() in mutex_ids:
            raise ValueError("arc_policy_mutex_group_id_invalid")
        gid = gid.strip()
        mutex_ids.add(gid)
        m_skills = _dedupe_str_list(row.get("skills", []), "arc_policy_mutex_group_skills")
        if not m_skills:
            raise ValueError("arc_policy_mutex_group_empty_invalid")
        m_order = row.get("order", "strict_order")
        if m_order not in _WITHIN_ORDERS:
            raise ValueError("arc_policy_mutex_group_order_invalid")
        mutex_groups.append({
            "group_id": gid,
            "skills": m_skills,
            "max_count": _require_int_range(
                row.get("max_count", 1), 1, 12, "arc_policy_mutex_group_max_count_invalid"
            ),
            "order": m_order,
        })

    return {
        "tiers": tiers,
        "avoid": avoid,
        "unlisted_policy": unlisted,
        "within_tier_order": within_order,
        "allow_lower_fallback": allow_lower,
        "groundwork_gate": groundwork_gate,
        "stamina_gap_boost": stamina_gap_boost,
        "green_skill_quota": green_skill_quota,
        "accel_group_caps": caps,
        "mutex_groups": mutex_groups,
        "combo_promotions": combos,
    }


def normalize_stage_policy(value=None, *, mode: str = "auto_cm") -> dict:
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - _STAGE_KEYS:
        raise ValueError("arc_policy_stage_policy_invalid")

    default_classic = "stat_rescue" if mode == "tiered_ladder" else "allowlist"
    default_senior = "speed_only" if mode == "tiered_ladder" else "full"

    c_raw = value.get("classic_arc") or {}
    if not isinstance(c_raw, dict) or set(c_raw) - _CLASSIC_KEYS:
        raise ValueError("arc_policy_classic_stage_invalid")
    c_mode = c_raw.get("mode", default_classic)
    if c_mode not in _CLASSIC_MODES:
        raise ValueError("arc_policy_classic_stage_mode_invalid")
    classic_arc = {
        "mode": c_mode,
        "speed_threshold": _require_int_range(
            c_raw.get("speed_threshold", 900), 0, 3000, "arc_policy_classic_speed_threshold_invalid"
        ),
        "stamina_threshold": _require_int_range(
            c_raw.get("stamina_threshold", 600), 0, 3000, "arc_policy_classic_stamina_threshold_invalid"
        ),
        "max_skills": _require_int_range(
            c_raw.get("max_skills", 2), 1, 5, "arc_policy_classic_max_skills_invalid"
        ),
        "allowed_tiers": _dedupe_str_list(
            c_raw.get("allowed_tiers", ["T0", "T1"]), "arc_policy_classic_allowed_tiers", max_items=8
        ),
        "min_discount_percent": _require_int_range(
            c_raw.get("min_discount_percent", 20), 0, 60, "arc_policy_classic_min_discount_invalid"
        ),
        "reserve_pt": _require_int_range(
            c_raw.get("reserve_pt", 360), 0, 2000, "arc_policy_classic_reserve_pt_invalid"
        ),
        "prefer_white": _require_bool(
            c_raw.get("prefer_white", True), "arc_policy_classic_prefer_white_invalid"
        ),
        "allow_recovery": _require_bool(
            c_raw.get("allow_recovery", True), "arc_policy_classic_allow_recovery_invalid"
        ),
    }

    s_raw = value.get("senior_arc") or {}
    if not isinstance(s_raw, dict) or set(s_raw) - _SENIOR_KEYS:
        raise ValueError("arc_policy_senior_stage_invalid")
    s_mode = s_raw.get("mode", default_senior)
    if s_mode not in _SENIOR_MODES:
        raise ValueError("arc_policy_senior_stage_mode_invalid")
    speed_only = s_mode == "speed_only"
    if speed_only and mode != "tiered_ladder":
        raise ValueError("arc_policy_senior_speed_requires_tiered_ladder")
    senior_max_skills = s_raw.get("max_skills", 8 if speed_only else 5)
    senior_reserve = s_raw.get("reserve_pt", 400 if speed_only else 500)
    senior_max_spend = s_raw.get("max_spend_pt", 1200)
    # This mode has one common pre-race envelope. Explicitly more
    # conservative values are allowed; less conservative numeric settings
    # are clamped without creating a new configuration error.
    if speed_only:
        if type(senior_max_skills) is int:
            senior_max_skills = min(senior_max_skills, 8)
        if type(senior_max_spend) is int:
            senior_max_spend = min(senior_max_spend, 1200)
        if type(senior_reserve) is int:
            senior_reserve = max(senior_reserve, 400)
    senior_arc = {
        "mode": s_mode,
        "allowed_tiers": _dedupe_str_list(
            s_raw.get("allowed_tiers", ["T0", "T1", "T2", "T3"] if speed_only else ["T0"]),
            "arc_policy_senior_allowed_tiers", max_items=8
        ),
        "max_skills": _require_int_range(
            senior_max_skills, 1, 10, "arc_policy_senior_max_skills_invalid"
        ),
        "reserve_pt": _require_int_range(
            senior_reserve, 0, 2000, "arc_policy_senior_reserve_pt_invalid"
        ),
        "allow_recovery": _require_bool(
            s_raw.get("allow_recovery", not speed_only), "arc_policy_senior_allow_recovery_invalid"
        ) and not speed_only,
    }
    if {"skill_allowlist", "max_spend_pt"} & s_raw.keys() and (
        s_mode not in {"t0_only", "speed_only"} or mode != "tiered_ladder"
    ):
        raise ValueError("arc_policy_senior_scoped_buy_requires_tier_mode")
    if "skill_allowlist" in s_raw:
        senior_arc["skill_allowlist"] = _dedupe_str_list(
            s_raw["skill_allowlist"], "arc_policy_senior_skill_allowlist", max_items=48
        )
    if "max_spend_pt" in s_raw or speed_only:
        senior_arc["max_spend_pt"] = _require_int_range(
            senior_max_spend, 1, 2000, "arc_policy_senior_max_spend_pt_invalid"
        )

    t_raw = value.get("terminal") or {}
    if not isinstance(t_raw, dict) or set(t_raw) - _TERMINAL_KEYS:
        raise ValueError("arc_policy_terminal_stage_invalid")
    t_mode = t_raw.get("mode", "full_ladder")
    if t_mode not in _TERMINAL_MODES:
        raise ValueError("arc_policy_terminal_stage_mode_invalid")

    return {
        "classic_arc": classic_arc,
        "senior_arc": senior_arc,
        "terminal": {"mode": t_mode},
    }


def normalize_evolution_policy(value=None) -> dict:
    if value is None:
        value = {}
    if not isinstance(value, dict) or set(value) - _EVO_KEYS:
        raise ValueError("arc_policy_evolution_invalid")
    # Omitted policies retain the old automatic selection. Explicit False means skip.
    enabled = _require_bool(value.get("enabled", True), "arc_policy_evolution_enabled_invalid")
    branch = value.get("default_branch", "original")
    if branch not in _EVO_BRANCHES:
        raise ValueError("arc_policy_evolution_default_branch_invalid")
    raw_over = value.get("overrides") or {}
    if not isinstance(raw_over, dict) or len(raw_over) > 64:
        raise ValueError("arc_policy_evolution_overrides_invalid")
    overrides = {}
    for key, val in raw_over.items():
        if not isinstance(key, str) or not key.strip() or not isinstance(val, str):
            raise ValueError("arc_policy_evolution_override_entry_invalid")
        cleaned = val.strip()
        if cleaned not in _EVO_BRANCHES and not (1 <= len(cleaned) <= 40):
            raise ValueError("arc_policy_evolution_override_entry_invalid")
        overrides[key.strip()] = cleaned
    result = {"enabled": enabled, "default_branch": branch, "overrides": overrides}
    cards = value.get("by_card", {})
    if not isinstance(cards, dict):
        raise ValueError("arc_policy_evolution_by_card_invalid")
    for card, preferences in cards.items():
        if not isinstance(card, str) or not re.fullmatch(r"[0-9]{6}", card) or not isinstance(preferences, dict):
            raise ValueError("arc_policy_evolution_by_card_invalid")
        for base, target in preferences.items():
            if (not isinstance(base, str) or not base.isdecimal() or not isinstance(target, str)
                    or target not in {"default", "skip"} and not target.isdecimal()):
                raise ValueError("arc_policy_evolution_choice_invalid")
    if cards:
        result["by_card"] = deepcopy(cards)
    return result


def _resolve_ordered(entries, rows, masters, knowledge, cm):
    resolved_ids = []
    seen = set()
    resolution = []
    for entry in entries:
        try:
            identity = knowledge.get(entry)["skill_id"]
        except ValueError:
            identity = None
        if entry in rows and cm._is_learnable(rows[entry], masters[entry]):
            matches = [entry]
        else:
            matches = [
                sid
                for sid, row in rows.items()
                if cm._is_learnable(row, masters[sid])
                and (row.get("name_zh_cn") == entry or (masters[sid] or {}).get("skill_id") in {entry, identity})
            ]
        status = "resolved" if len(matches) == 1 else "ambiguous_or_missing"
        resolution.append({"entry": entry, "matches": matches, "status": status})
        if len(matches) == 1 and matches[0] not in seen:
            seen.add(matches[0])
            resolved_ids.append(matches[0])
    return resolved_ids, resolution


def _family_id(sid: str, rows: dict, masters: dict) -> str:
    master = masters.get(sid) or {}
    chain = master.get("cost", {}).get("chain", [])
    if chain:
        return str(chain[0])
    row = rows.get(sid) or {}
    lower = row.get("relations", {}).get("lower", [])
    return str(lower[0]) if lower else sid


def _effective_discount_percent(item: dict, base: int | None) -> float | None:
    obs = item.get("observed_discount_percent")
    if type(obs) in {int, float} and math.isfinite(obs):
        return float(obs)
    cost = item.get("display_cost")
    if type(cost) is int and cost > 0 and type(base) is int and base > 0:
        return max(0.0, 100.0 * (base - cost) / base)
    return None


def _is_direct_speed_skill(master: dict | None, cm) -> bool:
    """Use the skill's actual longitudinal self effects, not display category.

    A rough `type == speed` includes lateral movement and lane changes.
    Multi-effect, passive, unknown and non-self effects are not pure speed.
    Existing mastered activation branches carry the precise game effect kinds.
    """
    if not isinstance(master, dict):
        return False
    branches = master.get("activation_branches") or [master]
    if not isinstance(branches, list) or not branches:
        return False
    for branch in branches:
        if not isinstance(branch, dict):
            return False
        effects = branch.get("effects", master.get("effects"))
        if not isinstance(effects, list) or not effects:
            return False
        for effect in effects:
            if not isinstance(effect, dict):
                return False
            value = effect.get("value")
            if (
                effect.get("kind", effect.get("type")) not in cm._SPEED
                or effect.get("target_type", 1) != 1
                or type(value) not in {int, float}
                or not math.isfinite(value)
                or value <= 0
            ):
                return False
    return True


class _TieredCompilation(_CandidatePasses, _PromotionPasses, _SelectionPasses):
    """Candidate evidence and ranking state for one compilation."""

    def __init__(self, profile, inventory, *, policy, current_stats, year, terminal,
                 planner_policy, knowledge, cm_module):
        self.cm = cm_module or _cm()
        if knowledge is None:
            from core.skill_knowledge import SkillKnowledgeLibrary
            knowledge = SkillKnowledgeLibrary.load()
        if hasattr(knowledge, "arc_race_inputs"):
            race_inputs, evaluate = knowledge.arc_race_inputs, knowledge.arc_evaluate_condition
        else:
            from core.skill_knowledge import race_inputs
            from core.skill_conditions import evaluate_condition as evaluate

        self.knowledge = knowledge
        self.race_inputs = race_inputs
        self.evaluate = evaluate
        self.year = year
        self.current_stats = current_stats
        if terminal is None:
            terminal = year >= 3
        self.terminal = terminal
        self.classic = (year == 2 and not terminal)
        self.senior_pre = (year == 3 and not terminal)

        self.list_only = policy.get("list_only") is True
        self.spend_down = self.terminal and self.list_only and policy.get("spend_down") is True
        self.ladder = normalize_ladder_policy(policy.get("ladder"))
        if self.list_only:
            # A saved ladder may still carry older automatic purchase options.
            self.ladder["unlisted_policy"] = "safe_cm_fallback" if self.spend_down else "skip"
            self.ladder["allow_lower_fallback"] = False
        self.stage_policy = normalize_stage_policy(policy.get("stage_policy"), mode="tiered_ladder")
        self.target, self.geometry = self.cm.resolve_cm_target(policy.get("final_target") or {}, policy.get("preset_id"))
        self.inputs = self.cm._enrich_race_inputs(race_inputs(self.target), self.target, current_stats=current_stats)
        self.course = self.cm._course(self.target, self.geometry)

        self.result = deepcopy(profile)
        planner_policy = planner_policy or {}
        self.planner_policy = planner_policy
        self.result["base_profile"] = "race"
        self.result["max_batch_size"] = min(self.result["max_batch_size"], 24)
        self.batch_cap = min(self.result["max_batch_size"], planner_policy.get("max_purchase_count") or 48)

        if terminal:
            self.result["reserve_skill_pt"] = 0
            self.result["max_batch_size"] = min(max(self.result["max_batch_size"], 20), 24)
            self.batch_cap = min(self.result["max_batch_size"], planner_policy.get("max_purchase_count") or 48)
            self.result["filler_policy"] = (
                "spend_all_safe" if self.ladder["unlisted_policy"] == "safe_cm_fallback" else "safe_useful_only"
            )
        elif self.senior_pre:
            s_cfg = self.stage_policy["senior_arc"]
            if self.list_only or s_cfg["mode"] in {"t0_only", "speed_only"}:
                self.result["reserve_skill_pt"] = max(self.result["reserve_skill_pt"], s_cfg["reserve_pt"])
                self.result["max_batch_size"] = min(self.result["max_batch_size"], s_cfg["max_skills"])
                self.batch_cap = min(self.batch_cap, s_cfg["max_skills"])
            self.result["filler_policy"] = "safe_useful_only"
        else:
            c_cfg = self.stage_policy["classic_arc"]
            if self.list_only or c_cfg["mode"] == "stat_rescue":
                self.result["reserve_skill_pt"] = max(self.result["reserve_skill_pt"], c_cfg["reserve_pt"])
                self.result["max_batch_size"] = min(self.result["max_batch_size"], c_cfg["max_skills"])
                self.batch_cap = min(self.batch_cap, c_cfg["max_skills"])
            self.result["filler_policy"] = "safe_useful_only"

        points = inventory.get("current_skill_points", 0)
        if type(points) is not int or points < 0:
            points = 0
        if self.senior_pre and "max_spend_pt" in self.stage_policy["senior_arc"]:
            self.result["reserve_skill_pt"] = max(
                self.result["reserve_skill_pt"], points - self.stage_policy["senior_arc"]["max_spend_pt"]
            )
        reserve_floor = max(self.result["reserve_skill_pt"], planner_policy.get("reserve_skill_pt", 0))
        self.budget = max(0, points - reserve_floor)
        if type(planner_policy.get("trigger_budget")) is int:
            self.budget = min(self.budget, planner_policy["trigger_budget"])

    def observe_catalog(self, catalog, inventory, current_race_profile):
        self.rows = {row["skill_id"]: row for row in catalog.get("skills", [])}
        self.masters = {sid: self.cm._resolve_master(self.knowledge, row) for sid, row in self.rows.items()}

        self.owned = {}
        for sid in inventory.get("owned_skill_ids", []):
            try:
                row = self.masters.get(sid) or self.knowledge.get(sid)
                self.owned[row["skill_id"]] = row
            except ValueError:
                continue
        # Buying ○ replaces the row in-place with unacquired ◎; treat visible ◎ candidates as implicit ownership of ○.
        for cand in inventory.get("candidates", []):
            cand_id = cand.get("skill_id")
            cand_row = self.rows.get(cand_id, {})
            cand_name = cand_row.get("name_zh_cn") or str(cand_id or "")
            if not str(cand_name).endswith("◎"):
                continue
            for lower_id in cand_row.get("relations", {}).get("lower", []):
                try:
                    lower_row = self.masters.get(lower_id) or self.knowledge.get(lower_id)
                except ValueError:
                    lower_row = None
                if lower_row and str(lower_row.get("name_zh_cn") or "").endswith("○"):
                    self.owned.setdefault(lower_row["skill_id"], lower_row)

        self.gate = self.cm.stamina_recovery_gate(self.target, self.current_stats)
        self.owned_ratings = {
            mid: self.cm._rating(master, self.target, self.course, self.gate, self.inputs, self.evaluate)[0]
            for mid, master in self.owned.items()
        }
        self.superseded_masters = {
            lower for master in self.owned.values() for lower in master.get("relations", {}).get("supersedes", [])
        }
        self.owned_heal = math.fsum(
            r.recovery_rate for mid, r in self.owned_ratings.items() if mid not in self.superseded_masters
        )
        if self.gate["initial_hp"] is not None and self.owned_heal:
            self.gate = self.cm.stamina_recovery_gate(
                self.target, self.current_stats, owned_recovery_hp=self.owned_heal * self.gate["initial_hp"],
            )

        self.senior_speed_only = self.senior_pre and self.stage_policy["senior_arc"]["mode"] == "speed_only"
        self.current_target, current_geometry = (
            self.cm.resolve_cm_target(current_race_profile)
            if (self.classic or self.senior_speed_only) and current_race_profile else (None, None)
        )
        if self.current_target:
            self.current_inputs = self.cm._enrich_race_inputs(
                self.race_inputs(self.current_target), self.current_target, current_stats=self.current_stats,
            )
            self.current_course = self.cm._course(self.current_target, current_geometry)
            self.current_gate = self.cm.stamina_recovery_gate(self.current_target, self.current_stats)

    def resolve_skills(self, entries):
        return _resolve_ordered(entries, self.rows, self.masters, self.knowledge, self.cm)

    def family_id(self, sid):
        return _family_id(sid, self.rows, self.masters)

    def is_direct_speed(self, master):
        return _is_direct_speed_skill(master, self.cm)

    @staticmethod
    def discount_percent(item, base_pt):
        return _effective_discount_percent(item, base_pt)

    def _is_inherited_unique(self, sid: str) -> bool:
        return (
            re.fullmatch(r"cn-db:9\d{5}", str(sid or "")) is not None
            or self.rows.get(sid, {}).get("rarity") in {"inherited", "unique"}
            or (self.masters.get(sid) or {}).get("rarity") in {"inherited", "unique"}
        )


def compile_tiered_skill_profile(
    profile: dict,
    inventory: dict,
    catalog: dict,
    *,
    policy: dict,
    current_stats=None,
    year: int = 3,
    terminal=None,
    current_race_profile=None,
    planner_policy=None,
    knowledge=None,
    cm_module=None,
) -> tuple[dict, dict]:
    """Compile the ladder into a CM profile.

    Explicit tiers stay first. Only an enabled terminal spend-down can add fillers.
    Prerequisites reported per target apply to that combined purchase only.
    """
    compilation = _TieredCompilation(
        profile, inventory, policy=policy, current_stats=current_stats, year=year,
        terminal=terminal, planner_policy=planner_policy, knowledge=knowledge, cm_module=cm_module,
    )
    compilation.observe_catalog(catalog, inventory, current_race_profile)
    compilation.resolve_ladder()
    compilation.rate_candidates(inventory)
    compilation.assign_tiers()
    # Unlisted rows may fill leftover points, never displace a requested row
    # through a quota, bonus or promotion. Bans and prerequisite checks run
    # for both groups in rate_candidates.
    candidates = compilation.learnable_clickable
    if compilation.spend_down:
        compilation.learnable_clickable = {k:v for k,v in candidates.items() if k in compilation.explicit_assignment}
    compilation.apply_promotions()
    compilation.learnable_clickable = candidates
    compilation.add_unlisted_fallbacks()
    compilation.select_stage_skills()
    compilation.bundle_groundwork()
    compilation.apply_acceleration_caps()
    compilation.apply_mutex_groups()
    compilation.shortlist()
    return compilation.emit_profile()
