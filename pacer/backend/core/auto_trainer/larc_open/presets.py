"""Built-in L'Arc 2.4 ~ 2.9 strategy presets, extension parameter defaults, and auto-routers."""
from __future__ import annotations

from dataclasses import replace
from typing import Any

from core.auto_trainer.larc_strategy_params import (
    LarcStrategyParams,
    PRESET_2_2,
    with_ext,
)

EXT_DEFAULTS: dict[str, Any] = {
    # 7 tail switches (2.4)
    "arc2_courage_zero_stamina_deferral": False,
    "arc2_align_after_target_credit": False,
    "arc2_high_cash_monetization": False,
    # 8. Strategy 2.5 upgrades
    "thin_surplus_enabled": False,
    "thin_surplus_buffer": 30.0,
    "far_surplus_sharp_credit": 0.14,
    "year1_tuning_bridge_enabled": False,
    "year1_hp_scale": 1.0,
    "year1_charm_scale": 1.0,
    "year1_tuning_max_delta": 18.0,
    "dynamic_risk_enabled": False,
    "dynamic_risk_ahead_tighten_pct": 3.0,
    "dynamic_risk_behind_aversion_scale": 0.68,
    "dynamic_risk_ahead_mediocre_aversion_scale": 1.35,
    "ss_early_exception_4p_enabled": False,
    "arc2_step_vitality_pricing_enabled": False,
    "event_energy_tempo_enabled": False,
    "event_energy_tempo_floor_per_point": 3.10,
    "event_energy_low_hp_bonus_per_point": 0.35,
    "event_energy_near_cap_per_point": 2.00,
    "arc1_cn_race_ap_branch_enabled": False,
    # 9. Strategy 2.7 upgrades
    "v27_scarcity_taper_enabled": False,
    "v27_scarcity_full_deficit": 120.0,
    "v27_scarcity_min_deficit": 35.0,
    "v27_scarcity_min_factor": 0.60,
    "v27_stamina_quality_pricing_enabled": False,
    "v27_stamina_rainbow_bonus_cap": 9.0,
    "v27_stamina_rainbow_min_gain": 45.0,
    "v27_stamina_plain_gap_scale": 0.62,
    "v27_smooth_entry_floor_enabled": False,
    "v27_entry_floor_half_width": 5.0,
    "v27_arc2_unmodeled_reserve_enabled": False,
    "v27_arc2_reserve_spd_mid": 100.0,
    "v27_arc2_reserve_wis_mid": 60.0,
    "v27_arc2_target_buffer": 15.0,
    "v27_recovery_two_step_enabled": False,
    "v27_mei_over_rest_bonus": 4.0,
    "v27_mei_min_effective_heal_pct": 22.0,
    "v27_mei_rest_threshold_gap_pct": 5.0,
    "v27_weak_train_hp_band": (40.0, 65.0),
    "v27_weak_train_quantile_ratio": 0.46,
    "v27_weak_train_penalty_cap": 7.5,
    # 10. Strategy 2.8 upgrades
    "arc1_race_ap_prob_weighted": False,
    "v28_scarcity_effective_floor": None,
    "v28_scarcity_sta_start": 55.0,
    "v28_scarcity_sta_full": 95.0,
    "v28_mei_comparison_enabled": None,
    "v28_c6_weak_train_enabled": None,
    "v28_c6_short_window_support_enabled": False,
    "v28_c6_exempt_recoverable_wisdom": False,
    "v28_c6_exempt_net_charge_min": 0,
    "v28_rest_global_offers_enabled": False,
    "v28_race_language_recheck_enabled": False,
    # 11. Plan B experimental switches
    "arc1_race_a1_french_policy": False,
    "arc1_race_a2_buy_if_affordable": False,
    "arc1_race_a1_loss_shortfall_max": 20,
    "arc1_race_a1_dp_single_min": 0.08,
    "v28_w_entry_wisdom_700_enabled": False,
    "v28_w_entry_ap_min": 700.0,
    "v28_w_entry_ap_max": 749.0,
    "v28_w_wisdom_net_gain_min": 15,
    # 12. Strategy 2.9 wisdom reserve parameterization
    "v29_wisdom_reserve_scale": 1.0,
    "v29_wisdom_reserve_multi_wit_scale": 1.0,
    "v29_wisdom_reserve_vit_taper_start": 101.0,
    "v29_wisdom_reserve_vit_taper_end": 101.0,
    # 13. structural strategy options
    "v29c_scarcity_gate_fix": False,
    "v29c_scarcity_relative_urgency": False,
    "v29c_scarcity_relative_margin": 0.10,
    "v29c_stamina_structural_deficit": False,
    "v29c_stamina_structural_raw_gap": 300.0,
    "v29c_stamina_structural_shortfall": 150.0,
    "v29c_stamina_deficit_kappa": 0.35,
    "v29c_stamina_deficit_full": 250.0,
    "v29c_tail_exact_far_buffer": False,
    "v29c_tail_deficit_convexity": 0.0,
    "v29c_tail_pt_soft_cap": 0.0,
    "v29c_tail_pt_over_cap_factor": 1.0,
    "v29c_departure_soft_ss_due": False,
    "v29c_departure_omit_ineligible_unbound": False,
    "v29c_last_overseas_timing_scale": 1.0,
    "v29c_b198_outing_chain_credit": 0.0,
    "v29c_friendship_evidence_gates": False,
    "v29_purchase_bugfix_b": False,
    # 14. Strategy 2.9.2 native high-HP wisdom/stamina trade
    "v29_high_hp_wisdom_stamina_trade_enabled": False,
    "v29_high_hp_trade_min_year": 2,
    "v29_high_hp_trade_min_vitality": 55.0,
    "v29_high_hp_trade_max_failure_rate": 10.0,
    "v29_high_hp_mediocre_wisdom_min_vitality": 75.0,
    "v29_high_hp_mediocre_wisdom_max_gain": 60.0,
    "v29_high_hp_mediocre_wisdom_penalty": 6.6,
    "v29_high_hp_stamina_min_gain": 45.0,
    "v29_high_hp_stamina_min_gap": 250.0,
    "v29_high_hp_stamina_base_bonus": 9.9,
    "v29_high_hp_stamina_charge_bonus": 0.35,
    "v29_high_hp_stamina_charge_cap": 6.0,
    "v29_first_arc_non_rainbow_french_guard": False,
    # 15. LoH Switch D & Switch W (2.9.3 / 2.9.3_3s Kawasaki 2100m LoH)
    "loh_switch_d_enabled": False,
    "loh_d_min_day": 43,
    "loh_d_sta_shortfall_start": 60.0,
    "loh_d_sta_shortfall_full": 220.0,
    "loh_d_sta_kappa": 0.20,
    "loh_d_pow_shortfall_start": 70.0,
    "loh_d_pow_shortfall_full": 240.0,
    "loh_d_pow_kappa": 0.0,
    "loh_switch_w_enabled": False,
    "loh_w_min_day": 24,
    "loh_w_hp_start": 75.0,
    "loh_w_hp_full": 85.0,
    "loh_w_overflow_retention": 0.15,
    "loh_switch_g_enabled": False,
    "loh_g_supply_scale": 1.0,
    "loh_disable_legacy_static_trade": False,
    # 16. Strategy 2.9.4 structural upgrades (Senior full-SS release & Departure Mei stage credit)
    "v294_post_arc1_full_ss_scale": 0.0,
    "v294_departure_mei_stage_credit": 0.0,
    "v294_pre_arc1_subgood_mood_mei_bonus": 0.0,
    "v294_arc1_stamina_jackpot_bonus_cap": 0.0,
    "v294_pre_niel_low_hp_speed_prep_taper": False,
}

EXT_TUPLE_PAIR_FIELDS = frozenset({"v27_weak_train_hp_band"})


def ext_get(params: LarcStrategyParams, name: str) -> Any:
    for k, v in params.ext:
        if k == name:
            return v
    if name in EXT_DEFAULTS:
        return EXT_DEFAULTS[name]
    raise AttributeError(name)


def mei_comparison_enabled(params: LarcStrategyParams) -> bool:
    """Resolve Satake Mei vs Rest 2-step & joint planner comparison toggle."""
    val = ext_get(params, "v28_mei_comparison_enabled")
    if val is not None:
        return bool(val)
    return bool(ext_get(params, "v27_recovery_two_step_enabled"))


def c6_weak_train_enabled(params: LarcStrategyParams) -> bool:
    """Resolve C6 weak filler training comparison penalty toggle (true off when False)."""
    val = ext_get(params, "v28_c6_weak_train_enabled")
    if val is not None:
        return bool(val)
    return bool(ext_get(params, "v27_recovery_two_step_enabled"))


PRESET_2_4 = with_ext(
    replace(
        PRESET_2_2,
        revision="2.4",
        preset_id="unified_v2_4",
        policy_version="larc_unified_v2_4_preview",
        default_failure_limit=25.0,
        protect_early_pt50_on_fallback=True,
    ),
    arc2_courage_zero_stamina_deferral=True,
    arc2_align_after_target_credit=True,
    arc2_high_cash_monetization=True,
)

PRESET_2_5 = with_ext(
    replace(
        PRESET_2_4,
        revision="2.5",
        preset_id="unified_v2_5",
        policy_version="larc_unified_v2_5_preview",
        default_failure_limit=28.0,
        default_after_target_credit=0.5,
        second_exp_mei_courage_band=(72.0, 88.0),
        second_exp_fallback_band=(82.0, 95.0),
        matched_stock_nearbest_fraction=0.12,
    ),
    thin_surplus_enabled=True,
    thin_surplus_buffer=30.0,
    far_surplus_sharp_credit=0.14,
    year1_tuning_bridge_enabled=True,
    dynamic_risk_enabled=True,
    ss_early_exception_4p_enabled=True,
    arc2_step_vitality_pricing_enabled=True,
)

PRESET_2_5_1 = with_ext(
    replace(
        PRESET_2_5,
        revision="2.5.1",
        preset_id="unified_v2_5_1",
        policy_version="larc_unified_v2_5_1_preview",
        default_failure_limit=28.0,
        default_after_target_credit=0.38,
        shortfall_premium_cap=1.0,
    ),
    dynamic_risk_ahead_tighten_pct=0.0,
    dynamic_risk_ahead_mediocre_aversion_scale=1.0,
    dynamic_risk_behind_aversion_scale=0.65,
    thin_surplus_buffer=48.0,
    far_surplus_sharp_credit=0.22,
)

PRESET_2_6_1 = replace(
    PRESET_2_5,
    revision="2.6.1",
    preset_id="unified_v2_6_1",
    policy_version="larc_unified_v2_6_1_preview",
    default_failure_limit=28.0,
    default_after_target_credit=0.5,
)

PRESET_2_6_2 = with_ext(
    replace(
        PRESET_2_5,
        revision="2.6.2",
        preset_id="unified_v2_6_2",
        policy_version="larc_unified_v2_6_2_preview",
        default_failure_limit=28.0,
        default_after_target_credit=0.32,
        shortfall_premium_cap=1.05,
        high_stat_scarcity=True,
    ),
    dynamic_risk_ahead_tighten_pct=0.0,
    dynamic_risk_ahead_mediocre_aversion_scale=1.0,
    dynamic_risk_behind_aversion_scale=0.65,
    thin_surplus_buffer=25.0,
    far_surplus_sharp_credit=0.12,
)

PRESET_2_7_ENG = with_ext(
    replace(
        PRESET_2_5_1,
        revision="2.7_eng",
        preset_id="unified_v2_7_eng",
        policy_version="larc_unified_v2_7_eng_preview",
    ),
    event_energy_tempo_enabled=True,
    arc1_cn_race_ap_branch_enabled=True,
)

PRESET_2_7_A = with_ext(
    replace(
        PRESET_2_7_ENG,
        revision="2.7_a",
        preset_id="unified_v2_7_a",
        policy_version="larc_unified_v2_7_a_preview",
    ),
    v27_scarcity_taper_enabled=True,
    v27_stamina_quality_pricing_enabled=True,
)

PRESET_2_7_B = with_ext(
    replace(
        PRESET_2_7_A,
        revision="2.7_b",
        preset_id="unified_v2_7_b",
        policy_version="larc_unified_v2_7_b_preview",
    ),
    v27_smooth_entry_floor_enabled=True,
    v27_arc2_unmodeled_reserve_enabled=True,
)

PRESET_2_7_C = with_ext(
    replace(
        PRESET_2_7_B,
        revision="2.7_c",
        preset_id="unified_v2_7_c",
        policy_version="larc_unified_v2_7_c_preview",
    ),
    v27_recovery_two_step_enabled=True,
)

PRESET_2_7 = replace(
    PRESET_2_7_C,
    revision="2.7",
    preset_id="unified_v2_7",
    policy_version="larc_unified_v2_7_preview",
)

PRESET_2_8_BASE = with_ext(
    replace(
        PRESET_2_7_B,
        revision="2.8_base",
        preset_id="unified_v2_8_base",
        policy_version="larc_unified_v2_8_base_preview",
    ),
    arc1_race_ap_prob_weighted=True,
    v28_mei_comparison_enabled=False,
    v28_c6_weak_train_enabled=False,
    v28_c6_short_window_support_enabled=True,
    v28_rest_global_offers_enabled=True,
    v28_race_language_recheck_enabled=True,
)

PRESET_2_8_MEI = with_ext(
    replace(
        PRESET_2_8_BASE,
        revision="2.8_mei",
        preset_id="unified_v2_8_mei",
        policy_version="larc_unified_v2_8_mei_preview",
    ),
    v28_mei_comparison_enabled=True,
)

PRESET_2_8_MEI_F50 = with_ext(
    replace(
        PRESET_2_8_MEI,
        revision="2.8_mei_f50",
        preset_id="unified_v2_8_mei_f50",
        policy_version="larc_unified_v2_8_mei_f50_preview",
    ),
    v28_scarcity_effective_floor=0.50,
    v28_scarcity_sta_start=70.0,
    v28_scarcity_sta_full=110.0,
)

PRESET_2_8_MEI_F55 = with_ext(
    replace(
        PRESET_2_8_MEI_F50,
        revision="2.8_mei_f55",
        preset_id="unified_v2_8_mei_f55",
        policy_version="larc_unified_v2_8_mei_f55_preview",
    ),
    v28_scarcity_effective_floor=0.55,
)

PRESET_2_8_C6 = with_ext(
    replace(
        PRESET_2_8_MEI_F50,
        revision="2.8_c6",
        preset_id="unified_v2_8_c6",
        policy_version="larc_unified_v2_8_c6_preview",
    ),
    v28_c6_weak_train_enabled=True,
    v27_weak_train_quantile_ratio=0.33,
    v27_weak_train_penalty_cap=5.5,
    v28_c6_exempt_recoverable_wisdom=True,
    v28_c6_exempt_net_charge_min=3,
)

PRESET_2_8 = replace(
    PRESET_2_8_MEI,
    revision="2.8",
    preset_id="unified_v2_8",
    policy_version="larc_unified_v2_8_preview",
)

PRESET_2_8_A1 = with_ext(
    replace(
        PRESET_2_8_MEI,
        revision="2.8_a1",
        preset_id="unified_v2_8_a1",
        policy_version="larc_unified_v2_8_a1_preview",
    ),
    arc1_race_a1_french_policy=True,
)

PRESET_2_8_A2 = with_ext(
    replace(
        PRESET_2_8_MEI,
        revision="2.8_a2",
        preset_id="unified_v2_8_a2",
        policy_version="larc_unified_v2_8_a2_preview",
    ),
    arc1_race_a2_buy_if_affordable=True,
)

PRESET_2_8_W = with_ext(
    replace(
        PRESET_2_8_MEI,
        revision="2.8_w",
        preset_id="unified_v2_8_w",
        policy_version="larc_unified_v2_8_w_preview",
    ),
    v28_w_entry_wisdom_700_enabled=True,
)

PRESET_2_8_1 = with_ext(
    replace(
        PRESET_2_8,
        revision="2.8.1",
        preset_id="unified_v2_8_1",
        policy_version="larc_unified_v2_8_1_preview",
        combo198_cross80_price=7.5,
        default_attribute_weights=(
            ("speed", 1.18),
            ("stamina", 1.0),
            ("power", 1.12),
            ("guts", 0.78),
            ("wisdom", 0.90),
        ),
        default_after_target_credit=0.32,
    ),
    v28_race_language_recheck_enabled=False,
    v28_scarcity_effective_floor=0.50,
    v28_scarcity_sta_start=70.0,
    v28_scarcity_sta_full=110.0,
    thin_surplus_buffer=25.0,
    far_surplus_sharp_credit=0.12,
)

PRESET_2_8_2 = with_ext(
    replace(
        PRESET_2_8,
        revision="2.8.2",
        preset_id="unified_v2_8_2",
        policy_version="larc_unified_v2_8_2_preview",
        default_attribute_weights=(
            ("speed", 0.982),
            ("stamina", 1.166),
            ("power", 0.97),
            ("guts", 0.938),
            ("wisdom", 1.053),
        ),
        default_after_target_credit=0.433,
        combo198_cross80_price=6.09,
    ),
    thin_surplus_buffer=26.1,
    far_surplus_sharp_credit=0.139,
    v27_scarcity_min_factor=0.646,
    v28_scarcity_effective_floor=0.574,
    v28_scarcity_sta_start=70.0,
    v28_scarcity_sta_full=110.0,
    v27_stamina_rainbow_bonus_cap=10.19,
    v27_stamina_plain_gap_scale=0.705,
    v27_arc2_reserve_spd_mid=85.3,
    v27_arc2_reserve_wis_mid=55.7,
    v27_mei_over_rest_bonus=3.86,
    v28_race_language_recheck_enabled=True,
)

PRESET_2_8_AUTO = replace(
    PRESET_2_8_2,
    revision="2.8.3",
    preset_id="unified_v2_8_3",
    policy_version="larc_unified_v2_8_3_preview",
)

PRESET_2_9_1 = with_ext(
    replace(
        PRESET_2_8_1,
        revision="2.9.1",
        preset_id="unified_v2_9_1",
        policy_version="larc_unified_v2_9_1_preview",
        default_attribute_weights=(
            ("speed", 1.06),
            ("stamina", 1.134),
            ("power", 1.12),
            ("guts", 0.78),
            ("wisdom", 0.806),
        ),
        default_after_target_credit=0.228,
    ),
    far_surplus_sharp_credit=0.099,
    v27_stamina_rainbow_bonus_cap=9.974,
    v27_stamina_plain_gap_scale=0.669,
    v27_arc2_reserve_spd_mid=93.979,
    v27_arc2_reserve_wis_mid=59.992,
    v27_mei_over_rest_bonus=4.653,
    v28_scarcity_effective_floor=0.513,
    v29_wisdom_reserve_scale=0.977,
    v29_wisdom_reserve_multi_wit_scale=0.992,
    v29_wisdom_reserve_vit_taper_start=92.5,
    v29_wisdom_reserve_vit_taper_end=101.0,
    v29_purchase_bugfix_b=True,
    v29c_scarcity_gate_fix=True,
    v29c_scarcity_relative_urgency=True,
    v29c_scarcity_relative_margin=0.10,
    v29c_stamina_structural_deficit=True,
    v29c_stamina_structural_raw_gap=300.0,
    v29c_stamina_structural_shortfall=150.0,
    v29c_stamina_deficit_kappa=0.20,
    v29c_stamina_deficit_full=250.0,
    v29c_tail_exact_far_buffer=True,
    v29c_tail_deficit_convexity=2.0,
    v29c_tail_pt_soft_cap=2600.0,
    v29c_tail_pt_over_cap_factor=0.5,
    v29c_departure_soft_ss_due=True,
    v29c_departure_omit_ineligible_unbound=True,
    v29c_last_overseas_timing_scale=0.4,
    v29c_friendship_evidence_gates=True,
    v29_high_hp_wisdom_stamina_trade_enabled=True,
    v29_high_hp_mediocre_wisdom_penalty=3.3,
    v29_high_hp_stamina_base_bonus=4.95,
    v29_high_hp_stamina_charge_bonus=0.175,
    v29_first_arc_non_rainbow_french_guard=True,
    v294_pre_arc1_subgood_mood_mei_bonus=10.0,
    v294_arc1_stamina_jackpot_bonus_cap=18.0,
    v294_pre_niel_low_hp_speed_prep_taper=True,
)

PRESET_2_9_2 = with_ext(
    replace(
        PRESET_2_8_2,
        revision="2.9.2",
        preset_id="unified_v2_9_2",
        policy_version="larc_unified_v2_9_2_preview",
        v292_preniel_fallback_only=True,
        v292_first_camp_entry_band_scale=0.5,
        v292_low_vit_cliff_guard=True,
    ),
    v29_purchase_bugfix_b=True,
    v29c_departure_soft_ss_due=True,
    v29c_departure_omit_ineligible_unbound=True,
    v29c_last_overseas_timing_scale=0.4,
    v29c_tail_exact_far_buffer=True,
    v29c_friendship_evidence_gates=True,
    v29_high_hp_wisdom_stamina_trade_enabled=True,
    v29_high_hp_mediocre_wisdom_penalty=8.25,
    v29_high_hp_stamina_base_bonus=12.375,
    v29_high_hp_stamina_charge_bonus=0.4375,
    v29_first_arc_non_rainbow_french_guard=True,
    v294_pre_arc1_subgood_mood_mei_bonus=10.0,
    v294_arc1_stamina_jackpot_bonus_cap=22.0,
    v294_pre_niel_low_hp_speed_prep_taper=True,
)

PRESET_2_9_AUTO = replace(
    PRESET_2_9_2,
    revision="2.9",
    preset_id="unified_v2_9",
    policy_version="larc_unified_v2_9_preview",
)

PRESET_2_9_LOH_A = with_ext(
    replace(
        PRESET_2_9_1,
        revision="2.9_loh_a",
        preset_id="unified_v2_9_loh_a",
        policy_version="larc_unified_v2_9_loh_a_preview",
        default_attribute_weights=(
            ("speed", 1.06),
            ("stamina", 1.134),
            ("power", 1.24),
            ("guts", 0.78),
            ("wisdom", 0.806),
        ),
    ),
    loh_switch_d_enabled=True,
    loh_d_sta_kappa=0.20,
    loh_d_pow_kappa=0.20,
)

PRESET_2_9_LOH_A_W124 = with_ext(
    replace(
        PRESET_2_9_1,
        revision="2.9_loh_a_w124",
        preset_id="unified_v2_9_loh_a_w124",
        policy_version="larc_unified_v2_9_loh_a_w124_preview",
        default_attribute_weights=(
            ("speed", 1.06),
            ("stamina", 1.134),
            ("power", 1.24),
            ("guts", 0.78),
            ("wisdom", 0.806),
        ),
    ),
    loh_switch_d_enabled=True,
    loh_d_sta_kappa=0.20,
    loh_d_pow_kappa=0.0,
)

PRESET_2_9_3 = replace(
    PRESET_2_9_LOH_A_W124,
    revision="2.9.3",
    preset_id="unified_v2_9_3",
    policy_version="larc_unified_v2_9_3_preview",
)

PRESET_2_9_3_3S = with_ext(
    replace(
        PRESET_2_9_2,
        revision="2.9.3_3s",
        preset_id="unified_v2_9_3_3s",
        policy_version="larc_unified_v2_9_3_3s_preview",
    ),
    loh_switch_d_enabled=True,
    loh_d_sta_kappa=0.28,
    loh_d_pow_kappa=0.16,
    loh_d_sta_shortfall_start=28.0,
    loh_d_sta_shortfall_full=185.0,
    loh_d_pow_shortfall_start=50.0,
    loh_switch_g_enabled=True,
    loh_g_supply_scale=1.0,
    loh_switch_w_enabled=True,
    loh_w_hp_start=65.0,
    loh_w_hp_full=80.0,
    loh_w_overflow_retention=0.12,
    loh_disable_legacy_static_trade=False,
    v29_wisdom_reserve_scale=0.70,
    v29_wisdom_reserve_vit_taper_start=70.0,
    v29_wisdom_reserve_vit_taper_end=90.0,
    v29c_scarcity_gate_fix=False,
    v29c_scarcity_relative_urgency=False,
    v294_post_arc1_full_ss_scale=1.50,
    v294_departure_mei_stage_credit=12.0,
    year1_hp_scale=0.92,
)

PRESET_2_9_4_RICKEY = with_ext(
    replace(
        PRESET_2_9_2,
        revision="2.9.4_rickey",
        preset_id="unified_v2_9_4_rickey",
        policy_version="larc_unified_v2_9_4_rickey_preview",
    ),
    loh_switch_d_enabled=True,
    loh_d_sta_kappa=0.28,
    loh_d_pow_kappa=0.08,
    loh_d_sta_shortfall_start=28.0,
    loh_d_sta_shortfall_full=185.0,
    loh_d_pow_shortfall_start=50.0,
    loh_switch_g_enabled=True,
    loh_g_supply_scale=1.0,
    loh_switch_w_enabled=True,
    loh_w_hp_start=65.0,
    loh_w_hp_full=80.0,
    loh_w_overflow_retention=0.12,
    loh_disable_legacy_static_trade=False,
    v29_wisdom_reserve_scale=0.70,
    v29_wisdom_reserve_vit_taper_start=70.0,
    v29_wisdom_reserve_vit_taper_end=90.0,
    v29c_scarcity_gate_fix=False,
    v29c_scarcity_relative_urgency=False,
    v294_post_arc1_full_ss_scale=1.25,
    v294_departure_mei_stage_credit=12.0,
    year1_hp_scale=0.92,
)

PRESET_2_9_4_OGURI = with_ext(
    replace(
        PRESET_2_9_2,
        revision="2.9.4_oguri",
        preset_id="unified_v2_9_4_oguri",
        policy_version="larc_unified_v2_9_4_oguri_preview",
        default_attribute_weights=(
            ("speed", 1.00),
            ("stamina", 0.96),
            ("power", 1.24),
            ("guts", 0.80),
            ("wisdom", 1.04),
        ),
        default_after_target_credit=0.24,
    ),
    loh_switch_d_enabled=True,
    loh_d_sta_kappa=0.10,
    loh_d_sta_shortfall_start=35.0,
    loh_d_sta_shortfall_full=180.0,
    loh_d_pow_kappa=0.18,
    loh_d_pow_shortfall_start=30.0,
    loh_d_pow_shortfall_full=210.0,
    loh_switch_g_enabled=True,
    loh_g_supply_scale=1.0,
    loh_switch_w_enabled=True,
    loh_w_hp_start=65.0,
    loh_w_hp_full=80.0,
    loh_w_overflow_retention=0.12,
    loh_disable_legacy_static_trade=False,
    v29_wisdom_reserve_scale=0.80,
    v29_wisdom_reserve_vit_taper_start=70.0,
    v29_wisdom_reserve_vit_taper_end=90.0,
    v29c_scarcity_gate_fix=False,
    v29c_scarcity_relative_urgency=False,
    thin_surplus_buffer=20.0,
    far_surplus_sharp_credit=0.10,
)

PRESET_2_9_4_OGURI_FESTA = with_ext(
    replace(
        PRESET_2_9_2,
        revision="2.9.4_oguri_festa",
        preset_id="unified_v2_9_4_oguri_festa",
        policy_version="larc_unified_v2_9_4_oguri_festa_preview",
        default_attribute_weights=(
            ("speed", 0.94),
            ("stamina", 0.95),
            ("power", 1.24),
            ("guts", 0.84),
            ("wisdom", 1.10),
        ),
        default_after_target_credit=0.28,
    ),
    loh_switch_d_enabled=True,
    loh_d_sta_kappa=0.10,
    loh_d_sta_shortfall_start=35.0,
    loh_d_sta_shortfall_full=180.0,
    loh_d_pow_kappa=0.20,
    loh_d_pow_shortfall_start=30.0,
    loh_d_pow_shortfall_full=210.0,
    loh_switch_g_enabled=True,
    loh_g_supply_scale=1.0,
    loh_switch_w_enabled=False,
    loh_w_hp_start=65.0,
    loh_w_hp_full=80.0,
    loh_w_overflow_retention=0.12,
    loh_disable_legacy_static_trade=False,
    v29_wisdom_reserve_scale=0.90,
    v29_wisdom_reserve_vit_taper_start=70.0,
    v29_wisdom_reserve_vit_taper_end=90.0,
    v29c_scarcity_gate_fix=False,
    v29c_scarcity_relative_urgency=False,
)

PRESET_2_9_5_FALCON = with_ext(
    replace(
        PRESET_2_9_2,
        revision="2.9.5_falcon",
        preset_id="unified_v2_9_5_falcon",
        policy_version="larc_unified_v2_9_5_falcon_preview",
    ),
    v294_post_arc1_full_ss_scale=1.0,
)

PRESET_2_9_5_FALCON_TARUMAE = with_ext(
    replace(
        PRESET_2_9_2,
        revision="2.9.5_falcon_tarumae",
        preset_id="unified_v2_9_5_falcon_tarumae",
        policy_version="larc_unified_v2_9_5_falcon_tarumae_preview",
        default_attribute_weights=(
            ("speed", 0.982),
            ("stamina", 1.28),
            ("power", 0.97),
            ("guts", 0.90),
            ("wisdom", 1.053),
        ),
        default_after_target_credit=0.433,
    ),
    loh_switch_d_enabled=True,
    loh_d_sta_kappa=0.24,
    loh_d_pow_kappa=0.0,
    loh_d_sta_shortfall_start=40.0,
    loh_d_sta_shortfall_full=200.0,
    v294_post_arc1_full_ss_scale=0.0,
)

EXT_PRESETS: dict[str, LarcStrategyParams] = {
    PRESET_2_4.revision: PRESET_2_4,
    PRESET_2_4.preset_id: PRESET_2_4,
    PRESET_2_5.revision: PRESET_2_5,
    PRESET_2_5.preset_id: PRESET_2_5,
    PRESET_2_5_1.revision: PRESET_2_5_1,
    PRESET_2_5_1.preset_id: PRESET_2_5_1,
    PRESET_2_6_1.revision: PRESET_2_6_1,
    PRESET_2_6_1.preset_id: PRESET_2_6_1,
    PRESET_2_6_2.revision: PRESET_2_6_2,
    PRESET_2_6_2.preset_id: PRESET_2_6_2,
    PRESET_2_7_ENG.revision: PRESET_2_7_ENG,
    PRESET_2_7_ENG.preset_id: PRESET_2_7_ENG,
    PRESET_2_7_A.revision: PRESET_2_7_A,
    PRESET_2_7_A.preset_id: PRESET_2_7_A,
    PRESET_2_7_B.revision: PRESET_2_7_B,
    PRESET_2_7_B.preset_id: PRESET_2_7_B,
    PRESET_2_7_C.revision: PRESET_2_7_C,
    PRESET_2_7_C.preset_id: PRESET_2_7_C,
    PRESET_2_7.revision: PRESET_2_7,
    PRESET_2_7.preset_id: PRESET_2_7,
    PRESET_2_8_BASE.revision: PRESET_2_8_BASE,
    PRESET_2_8_BASE.preset_id: PRESET_2_8_BASE,
    PRESET_2_8_MEI.revision: PRESET_2_8_MEI,
    PRESET_2_8_MEI.preset_id: PRESET_2_8_MEI,
    PRESET_2_8_MEI_F50.revision: PRESET_2_8_MEI_F50,
    PRESET_2_8_MEI_F50.preset_id: PRESET_2_8_MEI_F50,
    PRESET_2_8_MEI_F55.revision: PRESET_2_8_MEI_F55,
    PRESET_2_8_MEI_F55.preset_id: PRESET_2_8_MEI_F55,
    PRESET_2_8_C6.revision: PRESET_2_8_C6,
    PRESET_2_8_C6.preset_id: PRESET_2_8_C6,
    PRESET_2_8.revision: PRESET_2_8,
    PRESET_2_8.preset_id: PRESET_2_8,
    PRESET_2_8_A1.revision: PRESET_2_8_A1,
    PRESET_2_8_A1.preset_id: PRESET_2_8_A1,
    PRESET_2_8_A2.revision: PRESET_2_8_A2,
    PRESET_2_8_A2.preset_id: PRESET_2_8_A2,
    PRESET_2_8_W.revision: PRESET_2_8_W,
    PRESET_2_8_W.preset_id: PRESET_2_8_W,
    PRESET_2_8_1.revision: PRESET_2_8_1,
    PRESET_2_8_1.preset_id: PRESET_2_8_1,
    "2.8_s2w2": PRESET_2_8_1,
    "unified_v2_8_s2w2": PRESET_2_8_1,
    PRESET_2_8_2.revision: PRESET_2_8_2,
    PRESET_2_8_2.preset_id: PRESET_2_8_2,
    "2.8_3s": PRESET_2_8_2,
    "unified_v2_8_3s": PRESET_2_8_2,
    PRESET_2_8_AUTO.revision: PRESET_2_8_AUTO,
    PRESET_2_8_AUTO.preset_id: PRESET_2_8_AUTO,
    "2.8_auto": PRESET_2_8_AUTO,
    "unified_v2_8_auto": PRESET_2_8_AUTO,
    PRESET_2_9_1.revision: PRESET_2_9_1,
    PRESET_2_9_1.preset_id: PRESET_2_9_1,
    "2.9_s2w2": PRESET_2_9_1,
    "unified_v2_9_s2w2": PRESET_2_9_1,
    PRESET_2_9_2.revision: PRESET_2_9_2,
    PRESET_2_9_2.preset_id: PRESET_2_9_2,
    "2.9_3s": PRESET_2_9_2,
    "unified_v2_9_3s": PRESET_2_9_2,
    PRESET_2_9_AUTO.revision: PRESET_2_9_AUTO,
    PRESET_2_9_AUTO.preset_id: PRESET_2_9_AUTO,
    "2.9_auto": PRESET_2_9_AUTO,
    "unified_v2_9_auto": PRESET_2_9_AUTO,
    PRESET_2_9_LOH_A.revision: PRESET_2_9_LOH_A,
    PRESET_2_9_LOH_A.preset_id: PRESET_2_9_LOH_A,
    PRESET_2_9_LOH_A_W124.revision: PRESET_2_9_LOH_A_W124,
    PRESET_2_9_LOH_A_W124.preset_id: PRESET_2_9_LOH_A_W124,
    PRESET_2_9_3.revision: PRESET_2_9_3,
    PRESET_2_9_3.preset_id: PRESET_2_9_3,
    "2.9_s2w2_loh": PRESET_2_9_3,
    "unified_v2_9_s2w2_loh": PRESET_2_9_3,
    PRESET_2_9_3_3S.revision: PRESET_2_9_3_3S,
    PRESET_2_9_3_3S.preset_id: PRESET_2_9_3_3S,
    "2.9_3s_loh": PRESET_2_9_3_3S,
    "unified_v2_9_3s_loh": PRESET_2_9_3_3S,
    "2.9_loh_3s_dw": PRESET_2_9_3_3S,
    "unified_v2_9_loh_3s_dw": PRESET_2_9_3_3S,
    PRESET_2_9_4_RICKEY.revision: PRESET_2_9_4_RICKEY,
    PRESET_2_9_4_RICKEY.preset_id: PRESET_2_9_4_RICKEY,
    "2.9_rickey_loh": PRESET_2_9_4_RICKEY,
    "unified_v2_9_rickey_loh": PRESET_2_9_4_RICKEY,
    PRESET_2_9_4_OGURI.revision: PRESET_2_9_4_OGURI,
    PRESET_2_9_4_OGURI.preset_id: PRESET_2_9_4_OGURI,
    "2.9_oguri_creek_loh": PRESET_2_9_4_OGURI,
    "unified_v2_9_oguri_creek_loh": PRESET_2_9_4_OGURI,
    PRESET_2_9_4_OGURI_FESTA.revision: PRESET_2_9_4_OGURI_FESTA,
    PRESET_2_9_4_OGURI_FESTA.preset_id: PRESET_2_9_4_OGURI_FESTA,
    "2.9_oguri_festa_loh": PRESET_2_9_4_OGURI_FESTA,
    "unified_v2_9_oguri_festa_loh": PRESET_2_9_4_OGURI_FESTA,
    PRESET_2_9_5_FALCON.revision: PRESET_2_9_5_FALCON,
    PRESET_2_9_5_FALCON.preset_id: PRESET_2_9_5_FALCON,
    "2.9_falcon_wanlai": PRESET_2_9_5_FALCON,
    "unified_v2_9_falcon_wanlai": PRESET_2_9_5_FALCON,
    "292_ss10": PRESET_2_9_5_FALCON,
    "unified_292_ss10": PRESET_2_9_5_FALCON,
    PRESET_2_9_5_FALCON_TARUMAE.revision: PRESET_2_9_5_FALCON_TARUMAE,
    PRESET_2_9_5_FALCON_TARUMAE.preset_id: PRESET_2_9_5_FALCON_TARUMAE,
    "2.9_falcon_tarumae": PRESET_2_9_5_FALCON_TARUMAE,
    "unified_v2_9_falcon_tarumae": PRESET_2_9_5_FALCON_TARUMAE,
    "292_tarumae_t128": PRESET_2_9_5_FALCON_TARUMAE,
    "unified_292_tarumae_t128": PRESET_2_9_5_FALCON_TARUMAE,
}

AUTO_28_REVISIONS = frozenset({"2.8.3", "2.8_auto"})
AUTO_29_REVISIONS = frozenset({"2.9", "2.9_auto"})
AUTO_ROUTED_REVISIONS = AUTO_28_REVISIONS | AUTO_29_REVISIONS

REVISION_POLICY_VERSIONS_EXT: dict[str, str] = {
    "2.4": "larc_unified_v2_4_preview",
    "2.5": "larc_unified_v2_5_preview",
    "2.5.1": "larc_unified_v2_5_1_preview",
    "2.6.1": "larc_unified_v2_6_1_preview",
    "2.6.2": "larc_unified_v2_6_2_preview",
    "2.7_eng": "larc_unified_v2_7_eng_preview",
    "2.7_a": "larc_unified_v2_7_a_preview",
    "2.7_b": "larc_unified_v2_7_b_preview",
    "2.7_c": "larc_unified_v2_7_c_preview",
    "2.7": "larc_unified_v2_7_preview",
    "2.8_base": "larc_unified_v2_8_base_preview",
    "2.8_mei": "larc_unified_v2_8_mei_preview",
    "2.8_mei_f50": "larc_unified_v2_8_mei_f50_preview",
    "2.8_mei_f55": "larc_unified_v2_8_mei_f55_preview",
    "2.8_c6": "larc_unified_v2_8_c6_preview",
    "2.8": "larc_unified_v2_8_preview",
    "2.8_a1": "larc_unified_v2_8_a1_preview",
    "2.8_a2": "larc_unified_v2_8_a2_preview",
    "2.8_w": "larc_unified_v2_8_w_preview",
    "2.8.1": "larc_unified_v2_8_1_preview",
    "2.8_s2w2": "larc_unified_v2_8_s2w2_preview",
    "2.8.2": "larc_unified_v2_8_2_preview",
    "2.8_3s": "larc_unified_v2_8_3s_preview",
    "2.8.3": "larc_unified_v2_8_3_preview",
    "2.8_auto": "larc_unified_v2_8_auto_preview",
    "2.9.1": "larc_unified_v2_9_1_preview",
    "2.9_s2w2": "larc_unified_v2_9_s2w2_preview",
    "2.9.2": "larc_unified_v2_9_2_preview",
    "2.9_3s": "larc_unified_v2_9_3s_preview",
    "2.9": "larc_unified_v2_9_preview",
    "2.9_auto": "larc_unified_v2_9_auto_preview",
    "2.9_loh_a": "larc_unified_v2_9_loh_a_preview",
    "2.9_loh_a_w124": "larc_unified_v2_9_loh_a_w124_preview",
    "2.9.3": "larc_unified_v2_9_3_preview",
    "2.9_s2w2_loh": "larc_unified_v2_9_3_preview",
    "2.9.3_3s": "larc_unified_v2_9_3_3s_preview",
    "2.9_3s_loh": "larc_unified_v2_9_3_3s_preview",
    "2.9_loh_3s_dw": "larc_unified_v2_9_3_3s_preview",
    "2.9.4_rickey": "larc_unified_v2_9_4_rickey_preview",
    "2.9_rickey_loh": "larc_unified_v2_9_4_rickey_preview",
    "2.9.4_oguri": "larc_unified_v2_9_4_oguri_preview",
    "2.9_oguri_creek_loh": "larc_unified_v2_9_4_oguri_preview",
    "2.9.4_oguri_festa": "larc_unified_v2_9_4_oguri_festa_preview",
    "2.9_oguri_festa_loh": "larc_unified_v2_9_4_oguri_festa_preview",
    "2.9.5_falcon": "larc_unified_v2_9_5_falcon_preview",
    "2.9_falcon_wanlai": "larc_unified_v2_9_5_falcon_preview",
    "292_ss10": "larc_unified_v2_9_5_falcon_preview",
    "2.9.5_falcon_tarumae": "larc_unified_v2_9_5_falcon_tarumae_preview",
    "2.9_falcon_tarumae": "larc_unified_v2_9_5_falcon_tarumae_preview",
    "292_tarumae_t128": "larc_unified_v2_9_5_falcon_tarumae_preview",
}

HEAD_BONUSES_EXT: dict[str, dict[str, float]] = {
    "2.5.1": {"gold_ship_bonus": 0.18, "mei_bonus": 0.25},
    "2.6.1": {"gold_ship_bonus": 0.359, "mei_bonus": 0.468},
    "2.7_eng": {"gold_ship_bonus": 0.18, "mei_bonus": 0.25},
    "2.7_a": {"gold_ship_bonus": 0.18, "mei_bonus": 0.25},
    "2.7_b": {"gold_ship_bonus": 0.18, "mei_bonus": 0.25},
    "2.7_c": {"gold_ship_bonus": 0.18, "mei_bonus": 0.25},
    "2.7": {"gold_ship_bonus": 0.18, "mei_bonus": 0.25},
}

BUILTIN_2_5_1_S3_STA_FORMULA = (
    "base_score + (0.06*bond_score + 0.05*s_training_hint_bond if year <= 1 else "
    "(0.05*charge_score + 0.03*s_first_arc_speed_preparation if year == 2 else "
    "0.10*s_dynamic_attribute_gap - 0.06*bond_score)) + "
    "0.06*s_high_stat_target_scarcity + 0.05*s_full_group_preference + "
    "0.04*gain_power + 0.04*gain_stamina"
)
BUILTIN_2_6_1_S2W2_FORMULA = (
    "base_score + (0.023*numeric_score + 0.065*bond_score + 0.031*charge_score - "
    "0.014*energy_score - 0.029*risk_score - 0.004*s_training_hint_bond + "
    "0.022*s_mei_initial_contact_preference if year <= 1 else "
    "(0.035*numeric_score + 0.025*bond_score + 0.052*charge_score - 0.023*energy_score + "
    "0.052*s_first_arc_speed_preparation if year == 2 else "
    "0.034*numeric_score - 0.092*bond_score + 0.018*charge_score - 0.015*energy_score + "
    "0.027*s_dynamic_attribute_gap)) - 0.003*s_high_stat_target_scarcity + "
    "0.034*s_skill_pt + 0.059*s_full_group_preference + 0.027*s_ss_preparation - "
    "0.008*s_recovery_timing_preference - 0.038*s_outing_chain_progress - "
    "0.003*s_risk_aversion_preference"
)


def resolve_auto_28_preset(deck_types: Any) -> LarcStrategyParams:
    normalized = [str(t).strip().lower() for t in (deck_types or ()) if t]
    speed_count = sum(1 for t in normalized if t == "speed")
    wisdom_count = sum(1 for t in normalized if t == "wisdom")
    if speed_count >= 3:
        return PRESET_2_8_2
    if wisdom_count >= 2 and speed_count <= 2:
        return PRESET_2_8_1
    return PRESET_2_8_2


def resolve_auto_29_preset(deck_types: Any) -> LarcStrategyParams:
    normalized = [str(t).strip().lower() for t in (deck_types or ()) if t]
    speed_count = sum(1 for t in normalized if t == "speed")
    wisdom_count = sum(1 for t in normalized if t == "wisdom")
    if speed_count >= 3:
        return PRESET_2_9_2
    if wisdom_count >= 2 and speed_count <= 2:
        return PRESET_2_9_1
    return PRESET_2_9_2


def resolve_auto_preset(revision: str, deck_types: Any) -> LarcStrategyParams:
    if revision in AUTO_29_REVISIONS:
        return resolve_auto_29_preset(deck_types)
    return resolve_auto_28_preset(deck_types)
