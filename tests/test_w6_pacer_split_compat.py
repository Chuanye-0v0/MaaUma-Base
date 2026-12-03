"""Compatibility coverage for the W6 Pacer compiler and planner splits."""
from __future__ import annotations

import importlib
from pathlib import Path
import sys
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / "pacer/backend"

# Frozen from the three pre-split modules, including their incidental imports.

COMPILER_SYMBOLS = """
Path _ACCEL_CAP_KEYS _CLASSIC_KEYS _CLASSIC_MODES _COMBO_PROMO_KEYS _EVO_BRANCHES _EVO_KEYS
_GREEN_QUOTA_KEYS _GROUNDWORK_KEYS _LADDER_KEYS _MUTEX_GROUP_KEYS _SENIOR_KEYS _SENIOR_MODES
_STAGE_KEYS _STAMINA_BOOST_KEYS _TERMINAL_KEYS _TERMINAL_MODES _TIER_KEYS _UNLISTED_POLICIES
_WITHIN_ORDERS _cm _dedupe_str_list _effective_discount_percent _family_id
_is_direct_speed_skill _require_bool _require_int_range _resolve_ordered annotations
compile_tiered_skill_profile deepcopy importlib math normalize_evolution_policy
normalize_ladder_policy normalize_stage_policy re sys
""".split()

RACE_SYMBOLS = """
ActionTable Any Callable ClockRetryHandlerMixin EntryAndListHandlerMixin FormalActionSafetyGate
FrameSafetyAnalyzer LARC_SYSTEM_GOAL_IDS LarcExpeditionHandlerMixin
LocalRapidOCRScreenTextReader Path Perception RACE_ENTRY_POST_OBSERVATION_RETRIES
RACE_LIST_GRADE_REOBSERVATION_RETRIES RACE_READ_ONLY_REOBSERVATION_DELAY_SECONDS
RACE_ROUTE_CONFIRM_TOKEN RACE_SCENE_WAIT_REASONS RESULT_TRANSITION_RECAPTURE_DELAY_SECONDS
RESULT_TRANSITION_RECAPTURE_LIMIT RaceClassifierMixin RaceRoutePlanner RaceRoutePolicy
RaceRouteSession SUPPORTED_RACE_ROUTE_SCREEN_SIZES SafeAdvancePlanner SceneAndResultHandlerMixin
SpeedTogglePlanner TrainingMenuPrechecker TransitionBudget _LARC_OVERLAY_EXCLUDED_CAREER_TERMS
_RACE_ACCOUNT_CONFLICT_TEXT _RacePlanState _current_clock_retry _ordinary_result_blocked
analyze_screen_text annotate_larc_race_page annotations career_comic_loading_visible
classify_landscape_race_screen controlled_sleep cv2 dataclass evaluate_gentle_transition_wait
fuse_perception_with_text handoff hashlib home_connecting_loading_visible
is_goal_achievement_title is_race_scene_wait_result is_route_handoff
larc_exchange_entry_released larc_race_transition_kind match_main_menu_named_goal np
plan_larc_explanation re read_image_with_retry reobserving_step replace retry_prompt_visible
rr_attr tempfile time
""".split()

RACE_METHODS = """
__init__ plan _is_career_dialogue_result_bar_text _plan _plan_stage_larc_clock_and_expedition
_plan_stage_preview_home_and_detail_confirm _plan_stage_landscape_and_portrait_results
_plan_stage_race_list_and_modals _plan_stage_preview_scene_and_fallbacks
""".split()

DEPARTURE_SYMBOLS = """
AUTOMATIC_CULL_ENABLED BASELINE_ARITHMETIC_REVISION BASE_COMPUTATION_MAX_OPS BASIS CAL DAYS
DEFAULT_PARAMS DISPLAY_LABEL Effect K LATE_COMPUTATION_MAX_OPS Menu Node PLAN_KEY POLICY_VERSION
PRESET_ID PROXY_KEYS Planner SCHEMA SOURCE_CANDIDATE STATS STAT_KEYS STRATEGY_ID TABS
TRAINING_TYPES VERSION _context _effect_packet _first_entry_policy _host_identity _late _mei
_menus _parse_effect _past_records _rank_routes _same_current _source_binding _ss _stamp
annotations apply_ranking asdict augment_finance bind_plan binding bisect_right build_request
cached_plan combinations complete_current_sample dataclass deepcopy display_gain
enabled_for_goal enabled_for_revision evaluate evaluate_request evaluate_tail fsum
host_reserve_for_entry identity in_scope is_hard_rejected isfinite json lower_bound num number
params_for_goal perf_counter quote_late_baskets rank_routes raw_gain replace retained sha256
summary unified_larc_enabled
""".split()

DEPARTURE_METHODS = """
__init__ valid_levels install_entry_policy prepare_entry entry_paid_node pending_first_entry
first_entry_quotes first_entry_value phase tick _future_rest _with_future_risk physical
apply_event scheduled after_main terminal_value ss_effect available transitions
expected_immediate frontier_tick frontier_hp_credit entry_band_adjustment frontier_hp_effect
frontier_fixed_hp frontier_reward frontier_menus frontier_table frontier_value
frontier_training_value finance_training_share expected_with_frontier menus_for
pending_late_entry entry_action_value choice_value uncached_choice_value choose coupled_entry
representative_after_entry choose_entry rollout residual step_readout _forced_ss_entry_hp_delta
rank node_readout
""".split()


@pytest.fixture(scope="module")
def modules():
    prefixes = ("core", "desktop", "scripts", "config", "_pacer_tiered_skill_compiler", "_pacer_cm_skill_compiler")
    with backend_imports(PACER, prefixes=prefixes):
        from core.skill_planner import tiered_skill_compiler
        from core.auto_trainer.racing import planner
        from core.auto_trainer import larc_departure_planner
        yield tiered_skill_compiler, planner, larc_departure_planner


def test_pre_split_bindings_and_methods(modules):
    compiler, race, departure = modules
    for module, symbols in zip(modules, (COMPILER_SYMBOLS, RACE_SYMBOLS, DEPARTURE_SYMBOLS)):
        assert set(symbols) <= vars(module).keys()
    assert set(RACE_METHODS) <= vars(race.RaceRoutePlanner).keys()
    assert set(DEPARTURE_METHODS) <= vars(departure.Planner).keys()
    from core.auto_trainer import race_route
    assert race_route.RaceRoutePlanner is race.RaceRoutePlanner


def test_sibling_imports(modules):
    compiler, race, departure = modules
    for facade, helpers in (
        (compiler, "tiered_candidates tiered_promotions tiered_selection"),
        (race, "stage_expedition stage_preview stage_results stage_race_list stage_race_entry stage_scene stage_frame"),
        (departure, "larc_departure_entry larc_departure_frontier larc_departure_observations "
                    "larc_departure_request larc_departure_routes larc_departure_setup larc_departure_transitions"),
    ):
        for name in helpers.split():
            sibling = importlib.import_module("." + name, package=facade.__package__)
            assert Path(sibling.__file__).parent == Path(facade.__file__).parent


def test_compiler_loads_under_detached_dotted_filename_alias(modules):
    compiler, _, _ = modules
    spec = importlib.util.spec_from_file_location("_w6_worker.skills", compiler.__file__)
    isolated = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(isolated)
    assert set(COMPILER_SYMBOLS) <= vars(isolated).keys()
    assert isolated.normalize_ladder_policy() == compiler.normalize_ladder_policy()


def test_worker_and_package_compiler_preserve_rules(modules, tmp_path, monkeypatch):
    from test_phase_a_outer_loop_and_tiered_skills import (
        _base_profile, _build_fixture_catalog_and_knowledge, _inv_cand,
    )
    from core.auto_trainer import larc_target_skills

    compiler, _, _ = modules
    # Exercise the filename-based loader used while the worker owns the core namespace.
    with monkeypatch.context() as patch:
        for name in ("tiered_candidates", "tiered_promotions", "tiered_selection"):
            patch.setitem(sys.modules, "core.skill_planner." + name, None)
        patch.setitem(sys.modules, "core.skill_planner", None)
        worker_compiler = larc_target_skills._tiered_compiler()
    catalog, knowledge = _build_fixture_catalog_and_knowledge(tmp_path)
    inventory = {
        "current_skill_points": 425,
        "owned_skill_ids": [],
        "candidates": [_inv_cand("cn-db:1005", 75), _inv_cand("cn-db:1014", 100)],
    }
    policy = {
        "preset_id": "kawasaki_2100_dirt_loh", "final_target": {"style": "front"},
        "ladder": {"tiers": [{"id": "T0", "skills": ["cn-db:1005"]}], "avoid": ["cn-db:1014"]},
    }
    profile = _base_profile()
    for year, terminal, reserve, cap, priority, weight in (
        (2, False, 360, 2, 2530, 102985),
        (3, False, 400, 8, 2470, 102865),
        (3, True, 0, 20, 2470, 102865),
    ):
        kwargs = dict(policy=policy, knowledge=knowledge, year=year, terminal=terminal)
        result, diagnostic = compiler.compile_tiered_skill_profile(profile, inventory, catalog, **kwargs)
        assert worker_compiler.compile_tiered_skill_profile(profile, inventory, catalog, **kwargs) == (result, diagnostic)
        assert result["profile_id"] == "larc-race-arc-target-cm"
        assert (result["reserve_skill_pt"], result["max_batch_size"]) == (reserve, cap)
        assert diagnostic["eligible_skill_ids"] == ["cn-db:1005"]
        assert [
            (rule["mode"], rule["priority"], rule["weight"]) for rule in result["rules"]
            if rule["selector"]["value"] == "cn-db:1005"
        ] == [("must_buy_if_safe", priority, 0), ("prefer", 0, weight)]
        assert profile == _base_profile()

    # A patch on either facade must reach the extracted ladder-resolution pass
    # and must stay local to that compiler instance.
    for facade in (worker_compiler, compiler):
        with monkeypatch.context() as patch:
            resolve = Mock(side_effect=ValueError("patched ladder"))
            patch.setattr(facade, "_resolve_ordered", resolve)
            with pytest.raises(ValueError, match="patched ladder"):
                facade.compile_tiered_skill_profile(profile, inventory, catalog, **kwargs)
            assert resolve.call_args.args[0] == ["cn-db:1014"]


def test_race_stage_keeps_original_globals_and_first_matching_decision(modules, monkeypatch):
    _, race, _ = modules
    img, perception = object(), {"screen": "portrait_ui"}
    screen_text = {"normalized_text": "loading"}
    evidence = {}
    probe = Mock(return_value=True)
    monkeypatch.setattr(race, "home_connecting_loading_visible", probe)
    monkeypatch.delitem(sys.modules, race.__name__)
    decision = race.RaceRoutePlanner._plan_stage_larc_clock_and_expedition(
        object(), path=Path("unused.png"), img=img, perception=perception,
        screen_text=screen_text, evidence=evidence,
        policy=race.RaceRoutePolicy(scenario="larc"), session=None,
        can_handoff_dialogue=False, observed_free_control=False,
    )
    probe.assert_called_once_with(img, screen_text, perception)
    assert evidence == {"screen_text": screen_text, "loading_source": "home_connecting_navigation"}
    assert decision == {"action": "wait", "reason": "loading", "route_state": "loading", "evidence": evidence}
    assert decision["evidence"] is evidence


def test_decided_scene_handoff_can_return_none(modules, monkeypatch):
    _, race, _ = modules
    receiver = Mock()
    receiver._looks_like_training_story_dialogue.return_value = True
    handoff = Mock(return_value=None)
    monkeypatch.setattr(race, "handoff", handoff)
    evidence = {}
    decision = race.RaceRoutePlanner._plan_stage_preview_scene_and_fallbacks(
        receiver, state=race._RacePlanState(), img=object(), perception={}, screen="portrait_ui",
        evidence=evidence, policy=race.RaceRoutePolicy(), session=None,
        can_handoff_dialogue=True, observed_free_control=False, result_owner=False,
    )
    assert decision is None
    handoff.assert_called_once_with("post_race_dialogue", evidence=evidence)
    receiver._stop.assert_not_called()


def test_departure_ranking_and_budget_fallback(modules, monkeypatch):
    from core.auto_trainer import larc_strategy_extension as extensions
    from test_larc_weight_propagation import _departure_request

    _, _, departure = modules
    provider = extensions.StrategyExtensionProvider()
    monkeypatch.setattr(extensions, "active_provider", lambda: provider)
    parse_effect = Mock(wraps=departure._parse_effect)
    monkeypatch.setattr(departure, "_parse_effect", parse_effect)
    request = _departure_request()
    request["current_actions"][0]["raw_gain"][0] = 20
    result = departure.evaluate_request(request, max_ops=100000)
    assert parse_effect.call_count == 10
    assert result["effective_impl"] == "departure_joint_H"
    assert result["free_action_days"] == (35, 36)
    assert result["selected_action_id"] == "train:speed"
    assert [(row["action_id"], row["score"]) for row in result["rankings"]] == [
        ("train:speed", 2.0), ("train:guts", 0.0), ("train:power", 0.0),
        ("train:stamina", 0.0), ("train:wisdom", 0.0),
    ]
    assert result["operations"] == 20
    fallback = departure.evaluate_request(request, max_ops=1)
    assert fallback["reason"] == "whole_pool_compute_budget_exceeded"
    assert fallback["selected_action_id"] is None
    assert fallback["execution_authorized"] is False
