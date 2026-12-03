"""Wave 8-B facade contracts captured from 5602087, with offline behavior probes."""
from __future__ import annotations

import importlib
import inspect
from pathlib import Path
import re
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / "pacer/backend"


HANDLER_IMPORTS = {
    "__future__": "annotations",
    "core.auto_trainer.runtime_control": "reobserving_step controlled_sleep",
    "module": "hashlib inspect json math re copy tempfile time cv2 numpy=np",
    "dataclasses": "dataclass replace",
    "enum": "Enum",
    "pathlib": "Path",
    "typing": "Any Callable Mapping",
    "core.frame_io": "read_image_with_retry",
    "core.auto_trainer.action_table": "ActionTable",
    "core.auto_trainer.career_start_perception": "CareerStartPerceptor",
    "core.auto_trainer.global_home_layout": "is_global_home global_home_portal_point",
    "core.auto_trainer.career_goal_perception": (
        "CareerGoalPerceptionError career_goal_observation_to_dict is_goal_achievement_title "
        "match_main_menu_count_goal match_main_menu_named_goal "
    ),
    "core.auto_trainer.career_goal_ledger": (
        "CareerGoalLedger CareerGoalLedgerError CareerGoalLedgerStore "
        "build_count_goal_completion_receipt build_named_goal_completion_receipt "
    ),
    "core.auto_trainer.main_menu_state_provider": "TARGET_IDS _CALENDAR_REGION_READER",
    "core.auto_trainer.larc_pages": (
        "LARC_SYSTEM_GOAL_IDS annotate_larc_page plan_larc_explanation plan_larc_ss_entry "
        "plan_larc_ss_preview "
    ),
    "core.auto_trainer.larc_race_day_context": "read_larc_race_day_context",
    "core.auto_trainer.larc_adaptation": (
        "LarcAdaptationSession plan_larc_adaptation plan_larc_adaptation_entry "
        "plan_larc_adaptation_return "
    ),
    "core.auto_trainer.career_start_route": "_post_binding_valid",
    "core.auto_trainer.event_options": (
        "event_option_rows_ready single_story_event_option_point is_carrot_event_narrative "
    ),
    "core.auto_trainer.career_result_layouts": "diagonal_goal_band exchange_history_continue_point",
    "core.auto_trainer.dashboard_runner": "CooperativeRunnerDriver FreshFrameEvidence",
    "core.auto_trainer.frame_safety": "FormalActionSafetyGate",
    "core.auto_trainer.screen_graph": "ScreenGraph classify_landscape_race_screen",
    "core.auto_trainer.skip_session": "RunSkipSession SkipSessionError SkipSessionState",
    "core.auto_trainer.route_transition_session": (
        "POST_ACTION_ROUTE_SUCCESSORS RouteTransitionError RouteTransitionSession "
        "RouteTransitionStatus "
    ),
    "core.auto_trainer.route_handoff": "handoff is_route_handoff",
    "core.auto_trainer.safe_advance_transition": (
        "SafeAdvanceRoutePolicy action_allowed_from_state expected_next_states_for_decision "
        "is_global_route_interrupt observed_route_state "
    ),
    "core.auto_trainer.skill_handoff": (
        "SkillAcquisitionHandoffSafetyError SkillHandoffResumeAuthorization SkillHandoffSession "
        "validate_resume_authorization validate_resume_session "
    ),
    "core.coordinates": "CoordinateConfig CoordinateScaler",
    "core.grand_masters_overlay": "detect_grand_masters_crystal_reward_overlay",
    "core.main_menu_state": "HIGH_CONFIDENCE",
    "core.training_menu_precheck": "TrainingMenuPrecheckResult",
    "core.auto_trainer.advance._compat": (
        "FrameSafetyAnalyzer Perception RaceRoutePlanner SafeAdvanceExecutor SafeAdvancePlanner "
        "SpeedTogglePlanner TesseractTsvTokenReader TrainingMenuPrechecker "
        "analyze_main_menu_state analyze_screen_text detect_event_option_layout "
        "fuse_perception_with_text inspect_skill_acquisition_page is_larc_race_day "
        "perceive_goal_page rating_continue_point sa_attr "
    ),
    "core.auto_trainer.advance.constants": (
        "ADVANCE_CONFIRM_TOKEN DIALOGUE_NEXT_POINT LONG_SETTLE_REASONS "
        "POST_WAIT_FREEZE_DIFF_HISTORY_LIMIT POST_WAIT_FREEZE_MAX_FRAME_DIFF "
        "POST_WAIT_FREEZE_POLL_SECONDS POST_WAIT_FREEZE_STABLE_FRAMES "
        "POST_WAIT_FREEZE_TIMEOUT_SECONDS POST_WAIT_TRAINING_HUD_REFERENCE_SIZE "
        "POST_WAIT_TRAINING_HUD_STABILITY_ROIS RECRUIT_HOME_NAV_REFERENCE_PATH "
        "RECRUIT_HOME_NAV_REFERENCE_SHA256 SPECIAL_PAGE_WAIT_DEFAULT_LIMIT "
        "SPECIAL_PAGE_WAIT_MAX_LIMIT SPECIAL_PAGE_WAIT_REASONS START_TRAINING_SETTLE_SECONDS "
        "SUPPORTED_ADVANCE_SCREEN_SIZES WISDOM_FRAGMENT_DIALOG_ANCHORS "
        "WISDOM_FRAGMENT_DIALOG_MANIFEST_PATH WISDOM_FRAGMENT_DIALOG_ROI "
        "WISDOM_FRAGMENT_DIALOG_SOURCE_PATH WISDOM_FRAGMENT_DIALOG_SOURCE_SHA256 "
        "WISDOM_FRAGMENT_DIALOG_TEMPLATE_PATH WISDOM_FRAGMENT_DIALOG_TEMPLATE_SHA256 "
        "SpecialPageWaitBudget WisdomFragmentDialogResult WisdomFragmentDialogState "
        "_GLOBAL_HOME_PASSIVE_RESOURCE_TERMS _OPTIONAL_NAVIGATION_PAIRS "
        "_UNBOUND_GOAL_SUMMARY_ACTION_IDS _UNBOUND_GOAL_SUMMARY_ACTION_PAIRS "
        "_WisdomFragmentTemplateLoad _career_end_skill_points_from_visible_text "
        "_unused_skill_points_from_visible_text post_wait_navigation_reobserve "
    ),
}

IMPORTED_BINDINGS = {
    "numeric_ocr_shadow": {
        "__future__": "annotations",
        "module": "os re cv2 numpy=np",
        "collections": "Counter",
        "dataclasses": "dataclass",
        "time": "perf_counter",
        "typing": "Any Iterable",
    },
    "advance.handlers.setup_and_home": HANDLER_IMPORTS,
    "advance.handlers.modals_and_mechanics": HANDLER_IMPORTS,
    "racing.executor": {
        "__future__": "annotations",
        "module": "hashlib re tempfile time cv2 numpy=np",
        "dataclasses": "dataclass replace",
        "pathlib": "Path",
        "typing": "Any Callable",
        "core.adb": "resolve_screen_size",
        "core.frame_io": "read_image_with_retry",
        "core.auto_trainer.action_table": "ActionTable",
        "core.auto_trainer.career_goal_perception": "is_goal_achievement_title",
        "core.auto_trainer.larc_pages": (
            "LARC_SYSTEM_GOAL_IDS annotate_larc_race_page larc_race_transition_kind "
            "plan_larc_explanation "
        ),
        "core.auto_trainer.frame_safety": "FormalActionSafetyGate",
        "core.auto_trainer.runtime_control": "reobserving_step controlled_sleep",
        "core.auto_trainer.race_clock_retry": "_ordinary_result_blocked retry_prompt_visible",
        "core.auto_trainer.route_handoff": "handoff is_route_handoff",
        "types": "SimpleNamespace",
        "core.auto_trainer.transition_wait": "TransitionBudget",
        "core.auto_trainer.racing._compat": (
            "FrameSafetyAnalyzer LocalRapidOCRScreenTextReader Perception RaceRoutePlanner "
            "SafeAdvancePlanner TrainingMenuPrechecker _current_clock_retry analyze_screen_text "
            "classify_landscape_race_screen fuse_perception_with_text match_main_menu_named_goal "
            "rr_attr "
        ),
        "core.auto_trainer.racing.models": (
            "RACE_ENTRY_POST_OBSERVATION_RETRIES RACE_LIST_GRADE_REOBSERVATION_RETRIES "
            "RACE_READ_ONLY_REOBSERVATION_DELAY_SECONDS RACE_ROUTE_CONFIRM_TOKEN "
            "RACE_SCENE_WAIT_REASONS RESULT_TRANSITION_RECAPTURE_DELAY_SECONDS "
            "RESULT_TRANSITION_RECAPTURE_LIMIT SUPPORTED_RACE_ROUTE_SCREEN_SIZES RaceRoutePolicy "
            "RaceRouteSession _RACE_ACCOUNT_CONFLICT_TEXT is_race_scene_wait_result "
            "larc_exchange_entry_released "
        ),
    },
    "advance.plan_stage_home": {
        "__future__": "annotations",
        "pathlib": "Path",
        "typing": "Any TYPE_CHECKING",
        "module": "numpy=np",
        "core.auto_trainer.safe_advance_transition": "SafeAdvanceRoutePolicy",
        "core.auto_trainer.advance.plan_stage_checks": "_support_deck_start_decision",
    },
    "advance.plan_stage_settlement": {
        "__future__": "annotations",
        "pathlib": "Path",
        "typing": "Any TYPE_CHECKING",
        "module": "numpy=np",
        "core.auto_trainer.safe_advance_transition": "SafeAdvanceRoutePolicy",
        "core.auto_trainer.advance.plan_stage_checks": (
            "_support_deck_start_decision _verified_continue_training_point "
        ),
    },
}

# Class entries include constructor defaults. Static and instance descriptors are distinct.
SIGNATURES = {
    "numeric_ocr_shadow": """
class GainRowEvidence(row_index: 'int', occupancy: 'str', status: 'str', raw_text: 'str' = '', value: 'int | None' = None, reason: 'str' = '') -> None
method GainRowEvidence.__init__(self, row_index: 'int', occupancy: 'str', status: 'str', raw_text: 'str' = '', value: 'int | None' = None, reason: 'str' = '') -> None
class NumericCandidate(engine: 'str', raw_text: 'str', value: 'int | None', upper_bound: 'int | None', reason: 'str' = '', alternatives: 'tuple[int, ...]' = (), rows: 'tuple[GainRowEvidence, ...]' = ()) -> None
method NumericCandidate.__init__(self, engine: 'str', raw_text: 'str', value: 'int | None', upper_bound: 'int | None', reason: 'str' = '', alternatives: 'tuple[int, ...]' = (), rows: 'tuple[GainRowEvidence, ...]' = ()) -> None
class NumericReconciliation(status: 'str', value: 'int | None', upper_bound: 'int | None', reason: 'str') -> None
method NumericReconciliation.__init__(self, status: 'str', value: 'int | None', upper_bound: 'int | None', reason: 'str') -> None
class _GainBatchItem(batch_index: 'int', field: 'str', row_index: 'int', variant: 'str', crop: 'np.ndarray') -> None
method _GainBatchItem.__init__(self, batch_index: 'int', field: 'str', row_index: 'int', variant: 'str', crop: 'np.ndarray') -> None
function _normalize_batch_prediction(result: 'Any') -> 'str | None'
function _predict_batch(engine: 'Any', items: 'list[_GainBatchItem]') -> 'dict[int, str]'
function _gain_mask_crop(crop: 'np.ndarray') -> 'np.ndarray'
function _skill_gain_needs_review(candidate: 'NumericCandidate') -> 'bool'
class PpOcrV5NumericReader(engine: 'Any | None' = None, gain_engine: 'Any | None' = None, *, cpu_threads: 'int | None' = None) -> 'None'
method PpOcrV5NumericReader.__init__(self, engine: 'Any | None' = None, gain_engine: 'Any | None' = None, *, cpu_threads: 'int | None' = None) -> 'None'
static PpOcrV5NumericReader._build_engine() -> 'Any'
static PpOcrV5NumericReader._build_gain_engine(*, cpu_threads: 'int | None' = None) -> 'Any'
method PpOcrV5NumericReader.read_fields(self, image: 'Any') -> 'dict[str, NumericCandidate]'
method PpOcrV5NumericReader.warm_up(self) -> 'bool'
method PpOcrV5NumericReader.read_gains(self, image: 'Any', *, strategy: 'str' = 'fixed') -> 'dict[str, NumericCandidate]'
method PpOcrV5NumericReader.read_gains_with_metrics(self, image: 'Any', *, strategy: 'str' = 'dynamic', include_batch_signature: 'bool' = True) -> 'tuple[dict[str, NumericCandidate], dict[str, Any]]'
method PpOcrV5NumericReader._attach_model_metrics(self, metrics: 'dict[str, Any]') -> 'None'
method PpOcrV5NumericReader._unavailable_gain_candidates(self) -> 'dict[str, NumericCandidate]'
method PpOcrV5NumericReader._read_gains_execution(self, image: 'Any', *, strategy: 'str', include_batch_signature: 'bool' = False) -> 'tuple[dict[str, NumericCandidate], dict[str, Any]]'
static PpOcrV5NumericReader._predict_dynamic_variants(engine: 'Any', rows: 'list[dict[str, Any]]', variants: 'tuple[str, ...]', *, extra_items: 'Iterable[tuple[dict[str, Any], str]]' = (), metrics: 'dict[str, Any] | None' = None) -> 'None'
static PpOcrV5NumericReader._predict_dynamic_variant(engine: 'Any', rows: 'list[dict[str, Any]]', variant: 'str', *, metrics: 'dict[str, Any] | None' = None) -> 'None'
method PpOcrV5NumericReader._read_dynamic_gains_batch(self, array: 'np.ndarray', rois: 'dict[str, tuple[int, int, int, int]]', *, metrics: 'dict[str, Any] | None' = None) -> 'dict[str, NumericCandidate]'
static PpOcrV5NumericReader._stat_mask_output_independent(primary: 'NumericCandidate', gray: 'NumericCandidate', *, visual_plus: 'bool') -> 'bool'
static PpOcrV5NumericReader._resolve_dynamic_stat_row(row: 'dict[str, Any]') -> 'str'
static PpOcrV5NumericReader._resolve_dynamic_skill_row(row: 'dict[str, Any]') -> 'tuple[str, NumericCandidate]'
method PpOcrV5NumericReader._read_gains_from_rois(self, array: 'np.ndarray', rois: 'dict[str, tuple[int, int, int, int]]', *, strategy: 'str', metrics: 'dict[str, Any] | None' = None) -> 'dict[str, NumericCandidate]'
method PpOcrV5NumericReader._recognize_skill_gain_row(self, crop: 'np.ndarray') -> 'tuple[str, NumericCandidate]'
method PpOcrV5NumericReader._recognize_gain_row(self, crop: 'np.ndarray', *, field: 'str', engine: 'Any', strict_crosscheck: 'bool' = False, foreground_gate: 'bool' = False, allow_visual_plus_recovery: 'bool' = False) -> 'str'
method PpOcrV5NumericReader._recognize(self, crop: 'np.ndarray', *, engine: 'Any | None' = None) -> 'str'
function _trim_gain_row_left_to_right(crop: 'np.ndarray') -> 'np.ndarray'
function _parse_bare_gain_text(text: 'str') -> 'int | None'
function _has_red_orange_foreground(crop: 'np.ndarray') -> 'bool'
function _has_visual_gain_plus(crop: 'np.ndarray') -> 'bool'
function _has_gain_token_foreground(crop: 'np.ndarray') -> 'bool'
function _has_blue_visual_gain_token(top_row: 'np.ndarray', *, field_x1: 'int', field_x2: 'int') -> 'bool'
function _visual_plus_gain_consensus(texts: 'Iterable[str]', *, field: 'str') -> 'int | None'
function _tight_red_gain_crop(crop: 'np.ndarray') -> 'np.ndarray | None'
function build_numeric_shadow_report(image: 'Any', primary_fields: 'dict[str, Any]', *, reader: 'Any' = None) -> 'dict[str, Any]'
function build_gain_shadow_report(image: 'Any', primary_fields: 'dict[str, Any]', *, reader: 'Any' = None) -> 'dict[str, Any]'
function _clean(text: 'str') -> 'str'
function _remove_glued_suffix(value: 'int', upper_bound: 'int') -> 'tuple[int, bool]'
function parse_numeric_text(text: 'str', *, field: 'str', expected_upper: 'int | None') -> 'NumericCandidate'
function parse_gain_text(text: 'str', *, field: 'str') -> 'NumericCandidate'
function parse_skill_gain_text(text: 'str') -> 'NumericCandidate'
function reconcile_numeric_candidates(candidates: 'Iterable[NumericCandidate]') -> 'NumericReconciliation'
function build_numeric_preprocess_variants(image: 'Any') -> 'tuple[str, ...]'
function preprocess_numeric_image(image: 'Any', variant: 'str') -> 'np.ndarray'
""",
    "advance.handlers.setup_and_home": """
function is_account_login_conflict_text(text: 'str | None') -> 'bool'
class SetupAndHomeHandlerMixin()
static SetupAndHomeHandlerMixin._is_account_login_conflict_text(text: 'str | None') -> 'bool'
static SetupAndHomeHandlerMixin.is_post_career_global_home(img: 'np.ndarray | None') -> 'bool'
static SetupAndHomeHandlerMixin._recruit_return_home_point(image_path: 'Path', img: 'np.ndarray', screen_text: 'dict[str, Any]') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._frozen_recruit_home_nav_matches(img: 'np.ndarray') -> 'bool'
static SetupAndHomeHandlerMixin._trainee_select_continue_button(perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._inheritance_select_continue_button(perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._looks_like_partial_inheritance_select_page(img: 'np.ndarray') -> 'bool'
static SetupAndHomeHandlerMixin._inheritance_auto_select_button(img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._empty_inheritance_slot_score(region: 'np.ndarray') -> 'float'
static SetupAndHomeHandlerMixin._friend_support_first_card_button(img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._support_deck_empty_friend_slot_button(img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._support_deck_start_confirm_button(perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._looks_like_support_deck_page(img: 'np.ndarray') -> 'bool'
static SetupAndHomeHandlerMixin._looks_like_scenario_select_page(img: 'np.ndarray') -> 'bool'
static SetupAndHomeHandlerMixin._title_start_point(img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._cn_title_start_point(img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._current_cn_title_start_point(img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._looks_like_startup_progress(img: 'np.ndarray') -> 'bool'
static SetupAndHomeHandlerMixin._has_received_login_reward_text(text: 'str') -> 'bool'
static SetupAndHomeHandlerMixin._received_login_reward_skip_point(img: 'np.ndarray', perception: 'dict[str, Any]', screen_text: 'dict[str, Any]') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._training_pass_reset_close_button(screen_text: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._pass_renewal_cancel_button(screen_text: 'dict[str, Any] | None', img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._login_walk_reward_continue_point(screen_text: 'dict[str, Any] | None', img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._startup_promo_skip_button(img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._menu_panel_close_button(img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._announcement_close_button(img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._trainee_detail_close_button(screen_text: 'dict[str, Any] | None', img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._connection_conflict_return_title_button(img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._game_home_training_button(perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._continue_training_modal_button(perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static SetupAndHomeHandlerMixin._continue_training_modal_text_verified(screen_text: 'dict[str, Any] | None') -> 'bool'
""",
    "advance.handlers.modals_and_mechanics": """
class ModalsAndMechanicsHandlerMixin()
static ModalsAndMechanicsHandlerMixin._looks_like_grand_masters_fragment_animation(img: 'np.ndarray') -> 'bool'
static ModalsAndMechanicsHandlerMixin._looks_like_grand_masters_wisdom_learn_animation(img: 'np.ndarray') -> 'bool'
static ModalsAndMechanicsHandlerMixin._looks_like_unreadable_resource_modal(img: 'np.ndarray') -> 'bool'
static ModalsAndMechanicsHandlerMixin._looks_like_gur_race_confirmation_text(screen_text: 'dict[str, Any] | None') -> 'bool'
static ModalsAndMechanicsHandlerMixin._looks_like_wbc_race_confirmation(screen_text: 'dict[str, Any] | None', img: 'np.ndarray') -> 'bool'
method ModalsAndMechanicsHandlerMixin._skill_evolution_action(self, img: 'np.ndarray', screen_text: 'dict[str, Any] | None') -> 'tuple[str, tuple[int, int]] | None'
method ModalsAndMechanicsHandlerMixin._grand_masters_tutorial_continue_button(self, perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._grand_masters_tutorial_topic_menu_evidence(img: 'np.ndarray') -> 'dict[str, Any]'
static ModalsAndMechanicsHandlerMixin._grand_masters_tutorial_offer_evidence(img: 'np.ndarray') -> 'dict[str, Any]'
static ModalsAndMechanicsHandlerMixin._grand_masters_tutorial_offer_text_confirmed(screen_text: 'dict[str, Any] | None') -> 'bool'
static ModalsAndMechanicsHandlerMixin._grand_masters_tutorial_topic_text_confirmed(screen_text: 'dict[str, Any] | None') -> 'bool'
static ModalsAndMechanicsHandlerMixin._grand_masters_tutorial_finish_button(img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._classify_wisdom_fragment_dialog(img: 'np.ndarray') -> 'WisdomFragmentDialogResult'
static ModalsAndMechanicsHandlerMixin._normalize_wisdom_fragment_frame(img: 'np.ndarray') -> 'np.ndarray | None'
static ModalsAndMechanicsHandlerMixin._load_wisdom_fragment_dialog_template() -> '_WisdomFragmentTemplateLoad'
static ModalsAndMechanicsHandlerMixin._looks_like_wisdom_fragment_candidate(img: 'np.ndarray') -> 'bool'
static ModalsAndMechanicsHandlerMixin._wisdom_fragment_anchor_matches(candidate: 'np.ndarray', template: 'np.ndarray', roi: 'tuple[int, int, int, int]', *, gray_threshold: 'float', edge_threshold: 'float', color_distance_threshold: 'float') -> 'bool'
static ModalsAndMechanicsHandlerMixin._looks_like_forbidden_spend_modal(img: 'np.ndarray') -> 'bool'
static ModalsAndMechanicsHandlerMixin._learn_wisdom_button(perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._knowledge_table_close_button(img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._available_knowledge_table_close_button(img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._grand_masters_effects_close_button(img: 'np.ndarray', screen_text: 'dict[str, Any] | None') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._race_reservation_list_close_button(img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._wisdom_learning_prompt_confirm_button(evidence: 'dict[str, Any]', perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._rest_outing_confirm_button(evidence: 'dict[str, Any]', perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._rest_confirm_button(evidence: 'dict[str, Any]', perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._goddess_wisdom_acquisition_confirm_button(evidence: 'dict[str, Any]', perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._goddess_wisdom_foreground_learn_button(perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._additional_data_download_confirm_button(evidence: 'dict[str, Any]', perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._safe_green_confirm_button(perception: 'dict[str, Any]', img: 'np.ndarray', *, allow_obscured_background: 'bool' = False) -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._fullscreen_continue_button(perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._race_recommendation_top_confirm_button(evidence: 'dict[str, Any]', perception: 'dict[str, Any]', img: 'np.ndarray', *, current_setting_only: 'bool' = False) -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._skill_acquisition_back_button(img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._skill_acquisition_back_control(img: 'np.ndarray') -> 'tuple[int, int] | None'
static ModalsAndMechanicsHandlerMixin._grand_masters_crystal_reward_decision(evidence: 'dict[str, Any]', img: 'np.ndarray') -> 'dict[str, Any]'
static ModalsAndMechanicsHandlerMixin._looks_like_healthy_game_advisory(screen_text: 'dict[str, Any] | None', img: 'np.ndarray') -> 'bool'
""",
    "racing.executor": """
class RaceRouteExecutor(*, adb_factory: 'Callable[[], Any] | None' = None, planner: 'RaceRoutePlanner | None' = None, safety_analyzer: 'FrameSafetyAnalyzer | None' = None, safety_gate: 'FormalActionSafetyGate | None' = None, sleep_fn: 'Callable[[float], None]' = <function controlled_sleep>) -> 'None'
method RaceRouteExecutor.__init__(self, *, adb_factory: 'Callable[[], Any] | None' = None, planner: 'RaceRoutePlanner | None' = None, safety_analyzer: 'FrameSafetyAnalyzer | None' = None, safety_gate: 'FormalActionSafetyGate | None' = None, sleep_fn: 'Callable[[float], None]' = <function controlled_sleep>) -> 'None'
method RaceRouteExecutor._observe_race_day_entry(self, adb, source_path, *, pre_sha256, decision, policy, session)
method RaceRouteExecutor.run_once(self, *, mode: 'str', execute: 'bool', confirm_token: 'str | None', policy: 'RaceRoutePolicy | None' = None, session: 'RaceRouteSession | None' = None, screenshot_path: 'str | Path | None' = None, wait_seconds: 'float' = 0.0, settle_seconds: 'float' = 0.0, transition_preflight: 'Callable[[dict[str, Any]], None] | None' = None, allow_gentle_transition_wait: 'bool' = False, gentle_transition_budget: 'TransitionBudget | None' = None) -> 'dict[str, Any]'
method RaceRouteExecutor._run_stage_capture(self, _ctx: 'SimpleNamespace') -> 'dict[str, Any] | None'
method RaceRouteExecutor._run_stage_read_and_plan(self, _ctx: 'SimpleNamespace') -> 'dict[str, Any] | None'
method RaceRouteExecutor._run_stage_safety_and_scope_checks(self, _ctx: 'SimpleNamespace') -> 'dict[str, Any] | None'
method RaceRouteExecutor._run_stage_execute_and_postconditions(self, _ctx: 'SimpleNamespace') -> 'dict[str, Any]'
static RaceRouteExecutor._count_scope_error(decision, session, policy, source_sha)
static RaceRouteExecutor._wbc_scope_error(decision: 'dict[str, Any]', session: 'RaceRouteSession | None', policy: 'RaceRoutePolicy', source_path: 'Path', visible_text: 'str | None') -> 'str | None'
static RaceRouteExecutor._default_adb_factory() -> 'Any'
""",
    "advance.plan_stage_home": """
function _plan_stage_atomic_home_and_gm_mechanics(hooks, self, *, state: '_AdvancePlanState', path: 'Path', img: 'np.ndarray', perception: 'dict[str, Any]', screen_text: 'dict[str, Any] | None', evidence: 'dict[str, Any]', route_policy: 'SafeAdvanceRoutePolicy | None', prefer_scenario_hold: 'bool', scenario: 'str | None' = None) -> 'dict[str, Any] | None'
""",
    "advance.plan_stage_settlement": """
function _plan_stage_settlement_and_wisdom_checks(hooks, self, *, state: '_AdvancePlanState', path: 'Path', img: 'np.ndarray', image_perception: 'dict[str, Any]', image_screen: 'str', perception: 'dict[str, Any]', screen_text: 'dict[str, Any] | None', evidence: 'dict[str, Any]', route_policy: 'SafeAdvanceRoutePolicy | None', allow_enter_training_from_global_home: 'bool', allow_career_end_finish_after_skill_handoff: 'bool') -> 'dict[str, Any] | None'
""",
}

CONSTANTS = {
    "numeric_ocr_shadow": {
        "_PAIR_RE": re.compile('(?P<value>\\d{1,6})\\D{0,12}/\\D{0,4}(?P<upper>\\d{1,6})'),
        "_OCR_BOUND_RE": re.compile('(?P<value>\\d{1,6})\\D{0,20}1(?P<upper>\\d{4})'),
        "_NUMBER_RE": re.compile('(?<!\\d)\\d{1,6}(?!\\d)'),
        "_PREPROCESS_VARIANTS": ('gray_up2', 'contrast_up2', 'binary_up2'),
        "_SINGLE_GAIN_REVIEW_THRESHOLD": 60,
        "_GAIN_CROSSCHECK_CONFLICT": '__gain_crosscheck_conflict__',
        "_FIELD_ROIS": {'speed': (74, 854, 134, 884), 'stamina': (188, 854, 248, 884), 'power': (300, 854, 360, 884), 'guts': (413, 854, 473, 884), 'wisdom': (526, 854, 586, 884), 'skill_pt': (586, 862, 694, 892)},
        "_FIELD_UPPER_BOUNDS": {'speed': 1200, 'stamina': 1200, 'power': 1200, 'guts': 1200, 'wisdom': 1200},
        "_GAIN_FIELD_ROIS": {'speed': (10, 745, 140, 840), 'stamina': (125, 745, 255, 840), 'power': (240, 745, 370, 840), 'guts': (350, 745, 485, 840), 'wisdom': (465, 745, 585, 840), 'skill_pt': (570, 745, 720, 840)},
        "_GAIN_ROW_Y": ((740, 800), (795, 827)),
        "_GAIN_PLUS_ROW_Y": ((740, 790), (790, 840)),
        "_SKILL_GAIN_X": (585, 705),
        "_GAIN_STRATEGIES": ('fixed', 'legacy', 'dynamic'),
        "__all__": ['GainRowEvidence', 'NumericCandidate', 'NumericReconciliation', 'PpOcrV5NumericReader', 'build_numeric_shadow_report', 'build_gain_shadow_report', 'build_numeric_preprocess_variants', 'preprocess_numeric_image', 'parse_numeric_text', 'parse_gain_text', 'parse_skill_gain_text', 'reconcile_numeric_candidates'],
    },
    "advance.handlers.setup_and_home": {
        "_ACCOUNT_LOGIN_CONFLICT_TERMS": ('连接冲突', '已在其他设备登录', '其他设备登录', '其他终端登录', '别的设备登录', '别处登录', '账号在其他', '账户在其他'),
    },
    "racing.executor": {
        "RACE_ENTRY_LOADING_EXTRA_RETRIES": 8,
        "RACE_ENTRY_LOADING_REOBSERVATION_DELAY_SECONDS": 0.6,
        "_RACE_ENTRY_LOADING_TEXT": ('连接中', '通信中', '加载中', '读取中', 'nowloading'),
        "_RACE_ENTRY_STILL_ON_HUB_TEXT": ('代表交流赛', '目标赛事', '凯旋门代表交流赛'),
    },
}


@pytest.fixture(scope="module")
def modules():
    with backend_imports(PACER):
        yield {name: importlib.import_module("core.auto_trainer." + name) for name in IMPORTED_BINDINGS}


@pytest.mark.parametrize("name", IMPORTED_BINDINGS)
def test_original_module_bindings_and_signatures(modules, name):
    module = modules[name]
    for source, symbols in IMPORTED_BINDINGS[name].items():
        for binding in symbols.split():
            original, _, alias = binding.partition("=")
            expected = (
                importlib.import_module(original) if source == "module"
                else getattr(importlib.import_module(source), original)
            )
            assert vars(module)[alias or original] is expected
    for symbol, expected in CONSTANTS.get(name, {}).items():
        assert vars(module)[symbol] == expected
    for entry in SIGNATURES[name].strip().splitlines():
        kind, _, contract = entry.partition(" ")
        symbol, _, parameters = contract.partition("(")
        owner_name, dot, member_name = symbol.partition(".")
        owner = vars(module)[owner_name]
        if dot:
            raw = vars(owner)[member_name]
            assert isinstance(raw, staticmethod) if kind == "static" else inspect.isfunction(raw)
            obj = getattr(owner, member_name)
        else:
            obj = owner
            assert inspect.isclass(obj) if kind == "class" else inspect.isfunction(obj)
        assert obj.__module__ == module.__name__
        actual = re.sub(r" at 0x[0-9a-fA-F]+>", ">", str(inspect.signature(obj)))
        assert actual == "(" + parameters, symbol


def test_descriptor_aliases_and_defaults(modules):
    setup = modules["advance.handlers.setup_and_home"]
    assert setup.SetupAndHomeHandlerMixin._is_account_login_conflict_text is setup.is_account_login_conflict_text
    race = modules["racing.executor"]
    assert inspect.signature(race.RaceRouteExecutor).parameters["sleep_fn"].default is race.controlled_sleep
    assert modules["numeric_ocr_shadow"].PpOcrV5NumericReader.engine_name == "ppocrv5_mobile"


@pytest.mark.parametrize("malformed", [False, True])
def test_dynamic_gain_batch_keeps_row_identity_and_rejects_partial_results(modules, monkeypatch, malformed):
    ocr = modules["numeric_ocr_shadow"]
    engine = Mock()
    engine.predict.return_value = [
        {"rec_text": "+8"}, {"rec_text": "+8"}, {"rec_text": "+17"},
    ][:2 if malformed else 3]
    frame = np.zeros((1280, 720, 3), dtype=np.uint8)
    monkeypatch.setattr(ocr, "_GAIN_FIELD_ROIS", {
        key: ocr._GAIN_FIELD_ROIS[key] for key in ("speed", "skill_pt")
    })
    monkeypatch.setattr(ocr, "_has_visual_gain_plus", Mock(side_effect=[True, False, True, False]))
    monkeypatch.setattr(ocr, "_has_blue_visual_gain_token", Mock(return_value=False))
    values, metrics = ocr.PpOcrV5NumericReader(engine).read_gains_with_metrics(frame)
    assert metrics["batch_count"] == 1
    assert metrics["batch_item_count"] == 3
    assert metrics["batch_signature"] == [{
        "batch_index": 0,
        "expected_items": [["speed", 0, "primary"], ["speed", 0, "gray"], ["skill_pt", 0, "gray"]],
        "mapped_item_count": 0 if malformed else 3,
        "status": "mapping_failed" if malformed else "ok",
    }]
    for field, gain in (("speed", 8), ("skill_pt", 17)):
        candidate = values[field]
        assert candidate.value == (None if malformed else gain)
        assert candidate.reason == ("gain_rows_unresolved" if malformed else "gain_rows_verified")
        assert [(r.row_index, r.status) for r in candidate.rows] == [
            (0, "unresolved" if malformed else "accepted"), (1, "absent"),
        ]
    engine.predict.assert_called_once()


def test_title_and_wisdom_handlers_read_their_facade_bindings(modules, monkeypatch):
    setup = modules["advance.handlers.setup_and_home"]
    modals = modules["advance.handlers.modals_and_mechanics"]
    frame = np.zeros((200, 120, 3), dtype=np.uint8)
    hsv = np.full_like(frame, (100, 255, 255))
    hsv[160:180] = (0, 0, 255)
    converter = Mock()
    converter.cvtColor.return_value = hsv
    monkeypatch.setattr(setup, "cv2", converter)
    assert setup.SetupAndHomeHandlerMixin._title_start_point(frame) == (60, 170)
    converter.cvtColor.assert_called_once_with(frame, converter.COLOR_BGR2HSV)

    planner = Mock()
    planner._normalize_wisdom_fragment_frame.return_value = frame
    planner._load_wisdom_fragment_dialog_template.return_value = SimpleNamespace(
        error="manifest_missing", template=None,
    )
    monkeypatch.setattr(modals, "SafeAdvancePlanner", planner)
    result = modals.ModalsAndMechanicsHandlerMixin._classify_wisdom_fragment_dialog(frame)
    assert result.state is modals.WisdomFragmentDialogState.ASSET_ERROR
    assert result.asset_error == "manifest_missing"


class QuietPlanner:
    """A frame where every optional detector abstains unless a test supplies evidence."""

    def __getattr__(self, name):
        if name.startswith("_") or name == "is_post_career_global_home":
            return lambda *args, **kwargs: None
        raise AttributeError(name)


def test_atomic_home_fallthrough_publishes_state_after_all_checks(modules, tmp_path):
    stage = modules["advance.plan_stage_home"]
    planner = QuietPlanner()
    planner._grand_masters_tutorial_offer_evidence = lambda img: {"candidate": False}
    planner._grand_masters_tutorial_topic_menu_evidence = lambda img: {"candidate": False}
    path = tmp_path / "captured.png"
    path.write_bytes(b"captured frame")
    frame = np.zeros((10, 10, 3), dtype=np.uint8)
    check = SimpleNamespace(accepted=False, reason="no_tabs", selected_tab=None, failures=("tabs",))
    prechecker = Mock()
    prechecker.return_value.check.return_value = check
    reward = {"text_match": False, "present": False}
    hooks = SimpleNamespace(
        analyze_main_menu_state=Mock(return_value={}), io_path=Path, TrainingMenuPrechecker=prechecker,
        detect_grand_masters_crystal_reward_overlay=Mock(return_value=reward),
    )
    state, evidence = SimpleNamespace(training_check=None), {}
    result = stage._plan_stage_atomic_home_and_gm_mechanics(
        hooks, planner, state=state, path=path, img=frame, perception={}, screen_text={},
        evidence=evidence, route_policy=None, prefer_scenario_hold=False, scenario="larc",
    )
    assert result is None
    hooks.analyze_main_menu_state.assert_called_once_with(b"captured frame", scenario="larc")
    assert vars(state) == dict(
        training_check=check, atomic_main_menu_identified=False, atomic_ready_main_menu=False,
        main_menu_idle_hud_ready=False, crystal_reward=reward,
    )
    assert evidence["training_menu_precheck"] == {
        "accepted": False, "reason": "no_tabs", "selected_tab": None, "failures": ["tabs"],
    }
    assert evidence["grand_masters_crystal_reward"] is state.crystal_reward is reward
    assert planner._pending_skill_evolution_confirm is False


@pytest.mark.parametrize("matched", [False, True])
def test_settlement_commits_precheck_only_on_fallthrough(modules, monkeypatch, matched):
    stage = modules["advance.plan_stage_settlement"]
    planner = QuietPlanner()
    planner.is_post_career_global_home = lambda img: matched
    planner._stop = Mock(return_value=None)
    prechecker = Mock()
    check = prechecker.return_value.check.return_value
    check.accepted = False
    state = SimpleNamespace(training_check=None)
    continue_point = Mock(return_value=None)
    monkeypatch.setattr(stage, "_verified_continue_training_point", continue_point)
    frame = np.zeros((10, 10, 3), dtype=np.uint8)
    result = stage._plan_stage_settlement_and_wisdom_checks(
        SimpleNamespace(TrainingMenuPrechecker=prechecker), planner, state=state, path=Path("capture.png"),
        img=frame, image_perception={}, image_screen="unknown", perception={}, screen_text={},
        evidence={}, route_policy=None, allow_enter_training_from_global_home=False,
        allow_career_end_finish_after_skill_handoff=False,
    )
    assert result is None
    if matched:
        planner._stop.assert_called_once_with("global_home", evidence={})
        prechecker.assert_not_called()
        continue_point.assert_not_called()
        assert state.training_check is None
    else:
        prechecker.return_value.check.assert_called_once_with(Path("capture.png"))
        continue_point.assert_called_once_with(planner, {}, {}, frame)
        assert state.training_check is check


@pytest.mark.parametrize("tap_outcome,expected", [
    (False, "clock_retry_tap_outcome_failed"),
    (None, "clock_retry_tap_outcome_unknown"),
    (OSError("offline"), "clock_retry_tap_outcome_unknown"),
    (True, "retry_lost_race"),
])
def test_race_tap_receipt_and_session_commit(modules, monkeypatch, tmp_path, tap_outcome, expected):
    race = modules["racing.executor"]
    executor = object.__new__(race.RaceRouteExecutor)
    executor.sleep_fn = Mock()
    session = race.RaceRouteSession()
    path = tmp_path / "race.png"
    path.write_bytes(b"source frame")
    adb = Mock()
    if isinstance(tap_outcome, Exception):
        adb.tap.side_effect = tap_outcome
    else:
        adb.tap.return_value = tap_outcome
    decision = {
        "action": "tap", "reason": "retry_lost_race", "tap": {"x": 2, "y": 3, "coordinate_name": "retry"},
        "evidence": {"clock_retry": {"remaining": 1}},
    }
    monkeypatch.setattr(race, "RACE_ROUTE_CONFIRM_TOKEN", "test-token")
    ctx = SimpleNamespace(
        mode="live", execute=True, confirm_token="test-token", session=session, screenshot_path=path,
        wait_seconds=0, settle_seconds=0.25, transition_preflight=None, adb=adb, decision=decision,
        packet=SimpleNamespace(source_image_sha256=race.hashlib.sha256(path.read_bytes()).hexdigest()),
        base_policy=race.RaceRoutePolicy(), safety_evidence={"checked": True},
        observed_control=None, rank_points_overlay={},
    )
    if tap_outcome is True:
        # A callback can publish another context. This receipt belongs to the original session.
        def confirm_input(x, y, *, scaled):
            ctx.session = race.RaceRouteSession()
            return True

        adb.tap.side_effect = confirm_input
    result = executor._run_stage_execute_and_postconditions(ctx)
    adb.tap.assert_called_once_with(2, 3, scaled=False)
    assert result["decision"] is decision and result["checked"]
    assert result["reason"] == expected
    assert result["performed"] is (tap_outcome is True)
    if tap_outcome is True:
        assert result["tap_performed"] is True
        assert (session.clock_retries_used, session.last_clock_retry_remaining) == (1, 1)
        executor.sleep_fn.assert_called_once_with(0.25)
    else:
        assert session.clock_retries_used == 0
        assert result["tap_outcome"] == ("failed" if tap_outcome is False else "unknown")
        executor.sleep_fn.assert_not_called()
