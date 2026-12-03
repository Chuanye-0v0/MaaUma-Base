"""Compatibility contract captured from the Wave 7 base, 906b924."""
from __future__ import annotations

import importlib
import inspect
import sys
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / "pacer" / "backend"
PACKAGE = "core.auto_trainer.advance"


# Each entry records the owner modules and the source of their historical imports.
IMPORTS = [
    ('executor classifier handlers.settlement plan_stage_dialogues plan_stage_screen_graph plan_stage_modals', {
        "__future__": "annotations",
        "typing": "Any",
        "": "numpy=np",
        "core.auto_trainer.safe_advance_transition": "SafeAdvanceRoutePolicy",
    }),
    ('executor classifier handlers.settlement', {
        "core.auto_trainer.runtime_control": "reobserving_step controlled_sleep",
        "": "hashlib inspect json math re copy tempfile time cv2",
        "dataclasses": "dataclass replace",
        "enum": "Enum",
        "typing": "Callable Mapping",
        "core.frame_io": "read_image_with_retry",
        "core.auto_trainer.action_table": "ActionTable",
        "core.auto_trainer.career_start_perception": "CareerStartPerceptor",
        "core.auto_trainer.global_home_layout": "is_global_home global_home_portal_point",
        "core.auto_trainer.career_goal_perception": (
            "CareerGoalPerceptionError career_goal_observation_to_dict is_goal_achievement_title "
            "match_main_menu_count_goal match_main_menu_named_goal"
        ),
        "core.auto_trainer.career_goal_ledger": (
            "CareerGoalLedger CareerGoalLedgerError CareerGoalLedgerStore "
            "build_count_goal_completion_receipt build_named_goal_completion_receipt"
        ),
        "core.auto_trainer.main_menu_state_provider": "TARGET_IDS _CALENDAR_REGION_READER",
        "core.auto_trainer.larc_pages": (
            "LARC_SYSTEM_GOAL_IDS annotate_larc_page plan_larc_explanation plan_larc_ss_entry "
            "plan_larc_ss_preview"
        ),
        "core.auto_trainer.larc_race_day_context": "read_larc_race_day_context",
        "core.auto_trainer.larc_adaptation": (
            "LarcAdaptationSession plan_larc_adaptation plan_larc_adaptation_entry "
            "plan_larc_adaptation_return"
        ),
        "core.auto_trainer.career_start_route": "_post_binding_valid",
        "core.auto_trainer.event_options": (
            "event_option_rows_ready single_story_event_option_point is_carrot_event_narrative"
        ),
        "core.auto_trainer.career_result_layouts": "diagonal_goal_band exchange_history_continue_point",
        "core.auto_trainer.dashboard_runner": "CooperativeRunnerDriver FreshFrameEvidence",
        "core.auto_trainer.frame_safety": "FormalActionSafetyGate",
        "core.auto_trainer.screen_graph": "ScreenGraph classify_landscape_race_screen",
        "core.auto_trainer.skip_session": "RunSkipSession SkipSessionError SkipSessionState",
        "core.auto_trainer.route_transition_session": (
            "POST_ACTION_ROUTE_SUCCESSORS RouteTransitionError RouteTransitionSession "
            "RouteTransitionStatus"
        ),
        "core.auto_trainer.route_handoff": "handoff is_route_handoff",
        "core.auto_trainer.safe_advance_transition": (
            "action_allowed_from_state expected_next_states_for_decision is_global_route_interrupt "
            "observed_route_state"
        ),
        "core.auto_trainer.skill_handoff": (
            "SkillAcquisitionHandoffSafetyError SkillHandoffResumeAuthorization "
            "SkillHandoffSession validate_resume_authorization validate_resume_session"
        ),
        "core.coordinates": "CoordinateConfig CoordinateScaler",
        "core.grand_masters_overlay": "detect_grand_masters_crystal_reward_overlay",
        "core.main_menu_state": "HIGH_CONFIDENCE",
        "core.training_menu_precheck": "TrainingMenuPrecheckResult",
        "core.auto_trainer.advance._compat": (
            "FrameSafetyAnalyzer Perception SafeAdvancePlanner SpeedTogglePlanner "
            "TesseractTsvTokenReader TrainingMenuPrechecker analyze_main_menu_state "
            "analyze_screen_text detect_event_option_layout fuse_perception_with_text "
            "inspect_skill_acquisition_page is_larc_race_day perceive_goal_page "
            "rating_continue_point sa_attr"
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
            "_unused_skill_points_from_visible_text post_wait_navigation_reobserve"
        ),
    }),
    ('executor classifier handlers.settlement plan_stage_screen_graph plan_stage_modals', {
        "pathlib": "Path",
    }),
    ('executor', {
        "core.adb": "resolve_screen_size",
        "core.frame_io": "io_path read_image_compat",
        "types": "SimpleNamespace",
        "core.auto_trainer.transition_wait": "TransitionBudget verified_home_connecting_wait",
    }),
    ('classifier handlers.settlement', {
        "core.auto_trainer.advance._compat": "RaceRoutePlanner SafeAdvanceExecutor",
    }),
    ('plan_stage_dialogues plan_stage_screen_graph', {"typing": "TYPE_CHECKING"}),
    ('plan_stage_modals', {
        "core.auto_trainer.advance.plan_stage_checks": "_verified_continue_training_point",
    }),
]


# Group methods that share the same descriptor kind and full annotated signature.
CONTRACTS = {
    ('executor', 'SafeAdvanceExecutor'): [
        ("function",
            "(self, *, adb_factory: 'Callable[[], Any] | None' = None, planner: "
            "'SafeAdvancePlanner | None' = None, safety_analyzer: 'FrameSafetyAnalyzer | None' = "
            "None, safety_gate: 'FormalActionSafetyGate | None' = None, sleep_fn: "
            "'Callable[[float], None]' = 'controlled_sleep', monotonic_fn: 'Callable[[], float]' = "
            "'monotonic') -> 'None'",
            "__init__"),
        ("static",
            "(screenshot_path: 'Path', *, expected_action_id: 'str | None') -> 'dict[str, Any] | "
            "None'",
            "_expected_clinic_cancel_decision"),
        ("static",
            "(packet: 'Any', decision: 'dict[str, Any]', screenshot_path: 'Path', *, "
            "expected_action_id: 'str | None') -> 'Any'",
            "_scope_global_home_training_navigation_packet"),
        ("static",
            "(report_path: 'str | Path', report_sha256: 'str', session: 'RouteTransitionSession', "
            "decision: 'dict[str, Any]', fresh_sha256: 'str') -> 'tuple[RouteTransitionSession, "
            "dict[str, Any]]'",
            "_loading_wait_wisdom_resume"),
        ("function",
            "(self, path, packet, decision, planner_kwargs)",
            "_reread_unreadable_resource_prompt"),
        ("function",
            "(self, *, mode: 'str', execute: 'bool', confirm_token: 'str | None', scenario: 'str' "
            "= 'grand_masters', goal_completion_observe_only: 'bool' = False, screenshot_path: "
            "'str | Path | None' = None, initial_frame: 'Any | None' = None, wait_seconds: 'float' "
            "= 0.0, settle_seconds: 'float' = 0.0, post_wait_freezes: 'bool' = True, "
            "post_wait_freeze_poll_seconds: 'float' = 0.15, post_wait_freeze_timeout_seconds: "
            "'float' = 8.0, post_wait_freeze_stable_frames: 'int' = 2, "
            "post_wait_freeze_max_frame_diff: 'float' = 0.004, allow_team_formation_confirm: "
            "'bool' = False, allow_return_main_menu_from_training: 'bool' = False, allow_larc_ss: "
            "'bool' = False, allow_larc_first_arc_skill_inspection: 'bool' = False, "
            "allow_larc_final_arc_skill_inspection: 'bool' = False, larc_ss_preview_only: 'bool' = "
            "False, larc_ss_preview_decider: 'Callable[[dict[str, Any]], dict[str, Any]] | None' = "
            "None, larc_supporter_goal: 'dict[str, Any] | None' = None, larc_adaptation_session: "
            "'LarcAdaptationSession | None' = None, larc_member_roster: 'Any | None' = None, "
            "larc_member_roster_path: 'str | Path | None' = None, larc_observed_turn: 'int | None' "
            "= None, allow_enter_training_from_global_home: 'bool' = False, "
            "allow_career_end_finish_after_skill_handoff: 'bool' = False, "
            "expected_career_end_skill_points: 'int | None' = None, expected_unused_skill_points: "
            "'int | None' = None, allow_finish_training_with_unused_skill_points: 'bool' = False, "
            "allow_startup_promo_skip: 'bool' = False, visible_text: 'str | None' = None, "
            "expected_action_id: 'str | None' = None, skill_handoff_authorization: "
            "'SkillHandoffResumeAuthorization | None' = None, skill_handoff_session: "
            "'SkillHandoffSession | None' = None, skip_session: 'RunSkipSession | None' = None, "
            "transition_session: 'RouteTransitionSession | None' = None, route_bootstrap_state: "
            "'str | None' = None, transition_resync: 'bool' = False, loading_wait_resume_report: "
            "'str | Path | None' = None, loading_wait_resume_report_sha256: 'str | None' = None, "
            "loading_wait_resume_session_path: 'str | Path | None' = None, "
            "capture_observation_report: 'str | Path | None' = None, "
            "capture_observation_report_sha256: 'str | None' = None, "
            "capture_observation_invocation: 'str | Path | None' = None, "
            "capture_observation_invocation_sha256: 'str | None' = None, "
            "capture_observation_session_path: 'str | Path | None' = None, "
            "special_page_wait_budget: 'SpecialPageWaitBudget | None' = None, control_driver: "
            "'CooperativeRunnerDriver | None' = None, career_goal_observed_turn: 'int | None' = "
            "None, career_goal_ledger_path: 'str | Path | None' = None, "
            "career_goal_run_session_id: 'str | None' = None, career_goal_ledger_store: "
            "'CareerGoalLedgerStore | None' = None, allow_unbound_goal_summary_continue: 'bool' = "
            "False, allow_gentle_transition_wait: 'bool' = False, gentle_transition_budget: "
            "'TransitionBudget | None' = None) -> 'dict[str, Any]'",
            "run_once"),
        ("function",
            "(self, _ctx: 'SimpleNamespace') -> 'dict[str, Any] | None'",
            "_run_stage_validate_and_paths _run_stage_capture_and_safety_read "
            "_run_stage_goal_ledger_and_handoff_args _run_stage_plan_and_safety_gate"),
        ("function",
            "(self, _ctx: 'SimpleNamespace') -> 'dict[str, Any]'",
            "_run_stage_execute_and_post_freeze"),
        ("function",
            "(self, adb: 'Any', screenshot_path: 'Path', *, enabled: 'bool', poll_seconds: "
            "'float', timeout_seconds: 'float', required_stable_frames: 'int', max_frame_diff: "
            "'float', stop_on_home: 'bool' = False, ready_predicate: 'Callable[[np.ndarray], bool] "
            "| None' = None, semantic_pages: 'bool' = False) -> 'dict[str, Any]'",
            "_wait_for_post_tap_freeze"),
        ("static",
            "(frame)",
            "_post_tap_page_ready"),
        ("static",
            "(adb: 'Any', screenshot_path: 'Path', *, deadline: 'float', timeout_seconds: 'float') "
            "-> 'Any'",
            "_capture_screenshot"),
        ("static",
            "(image: 'np.ndarray') -> 'bool'",
            "_career_home_controls_ready"),
        ("function",
            "(self, adb, wait_seconds: 'float') -> 'dict[str, Any]'",
            "_wait_for_career_home"),
        ("static",
            "(previous_frame: 'np.ndarray', current_frame: 'np.ndarray') -> 'float'",
            "_normalized_frame_difference"),
        ("static",
            "(*, enabled: 'bool', status: 'str', poll_count: 'int', stable_frames: 'int', "
            "required_stable_frames: 'int', max_frame_diff: 'float', poll_interval_seconds: "
            "'float', timeout_seconds: 'float', elapsed_seconds: 'float', normalized_differences: "
            "'list[float]', difference_count: 'int', difference_min: 'float | None', "
            "difference_max: 'float | None', difference_last: 'float | None', capture_latencies: "
            "'list[float] | None' = None, readiness_basis: 'str | None' = None) -> 'dict[str, "
            "Any]'",
            "_post_wait_freeze_result"),
        ("static",
            "(*, poll_seconds: 'float', timeout_seconds: 'float', stable_frames: 'int', "
            "max_frame_diff: 'float') -> 'None'",
            "validate_post_wait_freeze_options"),
        ("static",
            "(decision: 'dict[str, Any]', screenshot_path: 'Path') -> 'dict[str, Any]'",
            "_team_formation_confirm_decision"),
        ("static",
            "(decision: 'dict[str, Any]', settle_seconds: 'float') -> 'float'",
            "_settle_seconds_for_decision"),
        ("static",
            "() -> 'Any'",
            "_default_adb_factory"),
    ],
    ('classifier', 'SafeAdvanceClassifierMixin'): [
        ("static",
            "(img: 'np.ndarray') -> 'bool'",
            "_looks_like_main_training_menu _looks_like_training_home_controls "
            "_looks_like_training_animation_controls _looks_like_race_list "
            "_looks_like_race_participant_list _looks_like_race_day_main_menu "
            "_looks_like_race_day_primary_action _looks_like_wbc_race_hub "
            "_looks_like_grand_masters_final_race_day_main_menu "
            "_looks_like_strong_portrait_race_detail _looks_like_gur_race_entry "
            "_looks_like_training_result_dialogue _looks_like_training_hud_dialogue_box "
            "_looks_like_training_story_dialogue _looks_like_race_day_badge "
            "_looks_like_blocking_bottom_dialogue _looks_like_main_menu_short_dialogue "
            "_looks_like_hot_nameplate_bottom_dialogue _looks_like_green_nameplate_bottom_dialogue "
            "_looks_like_colored_nameplate_bottom_dialogue "
            "_looks_like_story_dialogue_with_record_controls "
            "_looks_like_friend_training_effect_frame "
            "_looks_like_landscape_racecourse_establishing_loading "
            "_looks_like_inheritance_performance_scene _looks_like_large_bottom_dialogue "
            "_looks_like_training_top_hud _looks_like_bottom_skip_off_pill "
            "_looks_like_dialogue_continue_arrow _looks_like_confirm_modal_panel "
            "_looks_like_training_success_result _looks_like_active_bottom_skip_button "
            "_looks_like_bottom_skip_toggle_off_control "
            "_looks_like_live_bottom_skip_toggle_off_control "
            "_looks_like_race_story_skip_toggle_off_control "
            "_looks_like_ready_wisdom_fragment_panel"),
        ("class",
            "(cls, img: 'np.ndarray') -> 'bool'",
            "_looks_like_wbc_entry_splash _looks_like_dimmed_training_narration "
            "_looks_like_race_day_story_dialogue"),
        ("static",
            "(perception: 'dict[str, Any]', img: 'np.ndarray') -> 'bool'",
            "_looks_like_race_detail_action_page _looks_like_race_scene_controls"),
        ("class",
            "(cls, evidence: 'dict[str, Any]', img: 'np.ndarray') -> 'dict[str, Any] | None'",
            "_race_day_story_dialogue_action"),
        ("static",
            "(screen_text: 'dict[str, Any] | None', img: 'np.ndarray') -> 'tuple[int, int] | None'",
            "_global_home_greeting_dialogue_button"),
        ("static",
            "(img: 'np.ndarray', *, allow_white_flash: 'bool' = False) -> 'bool'",
            "_looks_like_friendship_training_trigger_animation"),
        ("class",
            "(cls, img: 'np.ndarray', *, route_policy: 'SafeAdvanceRoutePolicy | None', "
            "training_check: 'TrainingMenuPrecheckResult', perception: 'dict[str, Any]', scenario: "
            "'str' = 'grand_masters') -> 'bool'",
            "_looks_like_training_action_animation"),
        ("class",
            "(cls, img: 'np.ndarray', *, route_policy: 'SafeAdvanceRoutePolicy | None', "
            "training_check: 'TrainingMenuPrecheckResult') -> 'bool'",
            "_looks_like_route_bound_wisdom_acquisition_transition"),
        ("class",
            "(cls, img: 'np.ndarray', *, route_policy: 'SafeAdvanceRoutePolicy | None', "
            "training_check: 'TrainingMenuPrecheckResult', perception: 'dict[str, Any]') -> 'bool'",
            "_looks_like_route_bound_training_cut_in"),
        ("class",
            "(cls, screen_text: 'dict[str, Any] | None', img: 'np.ndarray') -> 'bool'",
            "_looks_like_support_card_event_dialogue"),
        ("static",
            "(perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'",
            "_bottom_center_primary_green_button"),
    ],
    ('handlers.settlement', 'SettlementHandlerMixin'): [
        ("static",
            "(screen_text: 'dict[str, Any] | None', img: 'np.ndarray') -> 'tuple[int, int] | None'",
            "_career_end_skill_acquisition_button _career_end_finish_button "
            "_inheritance_factor_result_confirm_button _activity_story_unlock_close_button"),
        ("static",
            "(img: 'np.ndarray', *, named_scene=False) -> 'tuple[int, int] | None'",
            "_inheritance_factor_confirm_button"),
        ("static",
            "(perception: 'dict[str, Any]', img: 'np.ndarray', *, goal_layout_only: 'bool' = "
            "False) -> 'bool'",
            "_looks_like_goal_achievement_animation"),
        ("static",
            "(perception: 'dict[str, Any]', img: 'np.ndarray', *, goal_layout_only: 'bool' = "
            "False) -> 'tuple[int, int] | None'",
            "_goal_achieved_continue_button"),
        ("static",
            "(perception: 'dict[str, Any]', img: 'np.ndarray') -> 'tuple[int, int] | None'",
            "_goal_remaining_result_skip_button _honor_title_confirm_button "
            "_finish_training_confirm_button"),
        ("static",
            "(perception: 'dict[str, Any]', img: 'np.ndarray', *, scenario: 'str | None' = None) "
            "-> 'tuple[int, int] | None'",
            "_goal_progress_list_continue_button"),
        ("static",
            "(img: 'np.ndarray') -> 'bool'",
            "_looks_like_team_formation_page _looks_like_event_reward_overlay "
            "_looks_like_factor_research_slot_upgrade"),
        ("static",
            "(img: 'np.ndarray', perception: 'dict[str, Any]', screen_text: 'dict[str, Any] | "
            "None', route_policy: 'SafeAdvanceRoutePolicy | None') -> 'tuple[int, int] | None'",
            "_final_loss_result_next_button"),
        ("static",
            "(img: 'np.ndarray', screen_text: 'dict[str, Any] | None', evidence: 'dict[str, Any]') "
            "-> 'dict[str, Any] | None'",
            "_clock_retry_cancel_decision"),
        ("static",
            "(img: 'np.ndarray', evidence: 'dict[str, Any]') -> 'dict[str, Any] | None'",
            "_final_loss_recovery_decision"),
        ("static",
            "(img: 'np.ndarray', screen_text: 'dict[str, Any] | None') -> 'tuple[int, int] | None'",
            "_race_result_summary_continue_button"),
        ("static",
            "(img: 'np.ndarray') -> 'tuple[int, int] | None'",
            "_trophy_reward_close_button _record_modal_close_button "
            "_goal_achieved_animation_overlay_point _team_formation_page_close_button "
            "_final_settlement_bottom_green_button"),
        ("static",
            "(screen_text: 'dict[str, Any] | None', img: 'np.ndarray', *, unused_points: 'int | "
            "None' = None) -> 'tuple[int, int] | None'",
            "_finish_training_cancel_for_unused_points"),
        ("function",
            "(self, finish_button: 'tuple[int, int]', screen_text: 'dict[str, Any] | None', img: "
            "'np.ndarray', evidence: 'dict[str, Any]', *, "
            "allow_finish_training_with_unused_skill_points: 'bool', visual_fallback: 'bool' = "
            "False) -> 'dict[str, Any]'",
            "_plan_finish_training_confirmation"),
        ("static",
            "(perception: 'dict[str, Any]', screen_text: 'dict[str, Any] | None', img: "
            "'np.ndarray') -> 'tuple[int, int] | None'",
            "_finish_training_unused_points_confirm_button"),
        ("static",
            "(evidence: 'dict[str, Any]', perception: 'dict[str, Any]', img: 'np.ndarray') -> "
            "'tuple[int, int] | None'",
            "_goal_remaining_text_continue_button _training_result_summary_continue_button "
            "_swbc_skill_shortage_result_continue_button _swbc_ranked_reward_continue_button "
            "_swbc_growth_summary_continue_button"),
        ("class",
            "(cls, evidence: 'dict[str, Any]', perception: 'dict[str, Any]', img: 'np.ndarray', *, "
            "route_policy: 'SafeAdvanceRoutePolicy | None') -> 'bool'",
            "_looks_like_pending_training_result_log"),
        ("static",
            "(screen_text: 'dict[str, Any] | None', img: 'np.ndarray', *, rating_layout_only: "
            "'bool' = False) -> 'bool'",
            "_looks_like_final_training_rating"),
        ("static",
            "(screen_text: 'dict[str, Any] | None') -> 'bool'",
            "_inheritance_factor_second_confirmation_text_verified _looks_like_event_point_reward"),
        ("function",
            "(self, img: 'np.ndarray', screen_text: 'dict[str, Any] | None') -> 'tuple[int, int] | "
            "None'",
            "_post_career_participation_prompt_action"),
        ("function",
            "(self, screen_text: 'dict[str, Any] | None', img: 'np.ndarray') -> 'tuple[int, int] | "
            "None'",
            "_team_formation_completion_prompt_close_button"),
        ("static",
            "(screen_text: 'dict[str, Any] | None', img: 'np.ndarray') -> 'bool'",
            "_looks_like_final_career_summary _looks_like_final_career_reward "
            "_looks_like_final_support_reward"),
        ("class",
            "(cls, screen_text: 'dict[str, Any] | None', perception: 'dict[str, Any]', img: "
            "'np.ndarray') -> 'tuple[int, int] | None'",
            "_goal_failure_summary_continue_button"),
    ],
    ('plan_stage_dialogues', None): [
        ("function",
            "(self, perception, img, evidence)",
            "_safe_confirm_decision"),
        ("function",
            "(hooks, self, img, evidence)",
            "_reward_skip_decision"),
        ("function",
            "(self, go_to_race, screen_text, evidence)",
            "_go_to_race_decision"),
        ("function",
            "(self, img, evidence)",
            "_team_formation_decision"),
        ("function",
            "(hooks, self, *, state: '_AdvancePlanState', img: 'np.ndarray', image_screen: 'str', "
            "perception: 'dict[str, Any]', screen_text: 'dict[str, Any] | None', screen: 'str', "
            "evidence: 'dict[str, Any]', route_policy: 'SafeAdvanceRoutePolicy | None', "
            "allow_resume_after_skill_handoff: 'bool', "
            "allow_finish_training_with_unused_skill_points: 'bool') -> 'dict[str, Any]'",
            "_plan_stage_dialogues_transitions_and_fallbacks"),
    ],
    ('plan_stage_screen_graph', None): [
        ("function",
            "(self, perception, img, evidence)",
            "_goal_progress_continue_decision"),
        ("function",
            "(hooks, self, *, state: '_AdvancePlanState', path: 'Path', img: 'np.ndarray', "
            "perception: 'dict[str, Any]', screen_text: 'dict[str, Any] | None', screen: 'str', "
            "evidence: 'dict[str, Any]', route_policy: 'SafeAdvanceRoutePolicy | None', "
            "allow_return_main_menu_from_training: 'bool', allow_resume_after_skill_handoff: "
            "'bool') -> 'dict[str, Any] | None'",
            "_plan_stage_screen_graph_setup_and_race_stops"),
    ],
    ('plan_stage_modals', None): [
        ("function",
            "(hooks, self, *, path: 'Path', img: 'np.ndarray', image_perception: 'dict[str, Any]', "
            "perception: 'dict[str, Any]', screen_text: 'dict[str, Any] | None', evidence: "
            "'dict[str, Any]', visible_text: 'str | None', scenario: 'str | None', route_policy: "
            "'SafeAdvanceRoutePolicy | None', allow_enter_training_from_global_home: 'bool', "
            "allow_recruit_return_home: 'bool', allow_resume_after_skill_handoff: 'bool', "
            "allow_return_main_menu_from_training: 'bool', authenticated_scenario_select: 'bool', "
            "career_goal_observed_turn: 'int | None', career_goal_text_order_verified: 'bool', "
            "persisted_career_goal_observation_sha256: 'str | None', "
            "persisted_career_goal_ledger_revision: 'int | None') -> 'dict[str, Any] | None'",
            "_plan_stage_early_modals_and_safety_text"),
    ],
}


def _signature(function):
    signature = inspect.signature(function)
    parameters = [
        p.replace(default=p.default.__qualname__) if inspect.isroutine(p.default) else p
        for p in signature.parameters.values()
    ]
    return str(signature.replace(parameters=parameters))


@pytest.fixture(scope="module")
def advance():
    with backend_imports(PACER):
        yield importlib.import_module(PACKAGE)


def test_historical_import_bindings(advance):
    for modules, providers in IMPORTS:
        for module in modules.split():
            facade = importlib.import_module(f"{PACKAGE}.{module}")
            for provider, symbols in providers.items():
                for spec in symbols.split():
                    original, _, alias = spec.partition("=")
                    expected = (getattr(importlib.import_module(provider), original) if provider
                                else importlib.import_module(original))
                    assert getattr(facade, alias or original) is expected, (module, spec)


@pytest.mark.parametrize("module, class_name", CONTRACTS)
def test_historical_signatures_and_descriptors(advance, module, class_name):
    facade = importlib.import_module(f"{PACKAGE}.{module}")
    owner = getattr(facade, class_name) if class_name else facade
    for kind, signature, names in CONTRACTS[module, class_name]:
        for name in names.split():
            binding = vars(owner)[name]
            if kind in {"static", "class"}:
                assert isinstance(binding, staticmethod if kind == "static" else classmethod)
                binding = binding.__func__
            else:
                assert inspect.isfunction(binding)
            assert _signature(binding) == signature, name


RUN_STAGES = (
    "_run_stage_validate_and_paths",
    "_run_stage_capture_and_safety_read",
    "_run_stage_goal_ledger_and_handoff_args",
    "_run_stage_plan_and_safety_gate",
    "_run_stage_execute_and_post_freeze",
)


@pytest.mark.parametrize("finish_at", range(len(RUN_STAGES)))
def test_executor_stops_at_first_stage_result(advance, monkeypatch, finish_at):
    executor = object.__new__(advance.SafeAdvanceExecutor)
    calls = []
    decision = {}  # A falsey result is still terminal.

    def stage(index):
        def run(context):
            calls.append((index, context))
            return decision if index == finish_at else None
        return run

    for index, name in enumerate(RUN_STAGES):
        monkeypatch.setattr(executor, name, stage(index))
    assert executor.run_once(mode="dry-run", execute=False, confirm_token=None) is decision
    context = calls[0][1]
    assert calls == [(i, context) for i in range(finish_at + 1)]
    assert context.mode == "dry-run"
    assert context.scenario == "grand_masters"


def test_classifier_uses_original_module_and_pixel_thresholds(advance, monkeypatch):
    classifier = advance.classifier
    detect = classifier.SafeAdvanceClassifierMixin._looks_like_training_result_dialogue
    image = classifier.np.full((200, 100, 3), 255, dtype="uint8")
    vision = Mock(wraps=classifier.cv2)
    vision.COLOR_BGR2HSV = classifier.cv2.COLOR_BGR2HSV
    monkeypatch.setattr(classifier, "cv2", vision)
    assert detect(image) is False
    image[140:152, 10:90] = (0, 0, 255)
    assert detect(image) is True
    assert detect(image.transpose(1, 0, 2)) is False
    assert vision.cvtColor.call_count == 2


def test_settlement_clock_cancel_preserves_facade_lookup_and_evidence(advance, monkeypatch):
    settlement = advance.handlers.settlement
    decide = settlement.SettlementHandlerMixin._clock_retry_cancel_decision
    text = {"dangerous": True, "normalized_text": "是否使用闹钟进行重新挑战\n取消"}
    image, evidence = object(), {"source": "clock"}
    result = {"reason": "cancel_clock_retry", "evidence": evidence}
    planner = Mock()
    monkeypatch.setattr(settlement, "SafeAdvancePlanner", planner)
    planner._final_loss_recovery_decision.return_value = result
    assert decide(image, text, evidence) is result
    planner._final_loss_recovery_decision.assert_called_once_with(image, evidence)
    assert decide(image, {**text, "dangerous": False}, evidence) is None
    planner._final_loss_recovery_decision.return_value = {"reason": "resource_prompt"}
    assert decide(image, text, evidence) is None


def test_executor_settle_uses_patched_legacy_constant(advance, monkeypatch):
    executor = advance.executor
    monkeypatch.setattr(executor, "LONG_SETTLE_REASONS", {"test"})
    monkeypatch.setattr(executor, "START_TRAINING_SETTLE_SECONDS", 10.0)
    settle = executor.SafeAdvanceExecutor._settle_seconds_for_decision
    assert settle({"reason": "test"}, 2.0) == 10.0
    assert settle({"reason": "ordinary"}, 2.0) == 2.0


@pytest.mark.parametrize("module, entry, patched", [
    ("plan_stage_modals", "_plan_stage_early_modals_and_safety_text", "_verified_continue_training_point"),
    ("plan_stage_screen_graph", "_plan_stage_screen_graph_setup_and_race_stops", "_goal_progress_continue_decision"),
    ("plan_stage_dialogues", "_plan_stage_dialogues_transitions_and_fallbacks", "_safe_confirm_decision"),
])
def test_stage_dispatch_sees_original_helper_patch(advance, monkeypatch, module, entry, patched):
    facade = importlib.import_module(f"{PACKAGE}.{module}")
    plan = getattr(facade, entry)
    planner = Mock()
    # Inert detectors let the original priority chain reach the patched helper.
    for name in dir(advance.SafeAdvancePlanner):
        if name.startswith("_") and not name.startswith("__"):
            getattr(planner, name).return_value = None
    planner.screen_graph.match.return_value = None
    decision = {"action": "tap", "reason": "patched"}
    probe = Mock(return_value=(20, 40) if module == "plan_stage_modals" else decision)
    monkeypatch.setattr(facade, patched, probe)
    planner._tap_decision.return_value = decision
    hooks = Mock()
    hooks.SpeedTogglePlanner._bottom_skip_state.return_value = "absent"
    hooks.detect_event_option_layout.return_value = {"points": {}, "option_count": 0}
    args = dict.fromkeys(list(inspect.signature(plan).parameters)[2:])
    args.update(img=object(), perception={}, evidence={"training_menu_precheck": {}})
    if "state" in args:
        args["state"] = SimpleNamespace(
            training_check=SimpleNamespace(accepted=False, failures=[]),
            atomic_ready_main_menu=False, atomic_main_menu_identified=False,
            main_menu_idle_hud_ready=False, crystal_reward={"present": False},
        )
    assert plan(hooks, planner, **args) is decision
    probe.assert_called_once()


def test_package_and_facade_class_identity(advance):
    compat = importlib.import_module("core.auto_trainer.safe_advance")
    assert compat.SafeAdvanceExecutor is advance.SafeAdvanceExecutor is advance.executor.SafeAdvanceExecutor
    classifier = advance.classifier.SafeAdvanceClassifierMixin
    assert advance.SafeAdvanceClassifierMixin is classifier
    assert classifier in advance.SafeAdvancePlanner.__bases__
    settlement = advance.handlers.settlement.SettlementHandlerMixin
    assert advance.handlers.SettlementHandlerMixin is settlement
    assert settlement in advance.SafeAdvancePlanner.__bases__


def test_executor_frame_readiness_observes_rebound_detector(advance, monkeypatch):
    executor = advance.executor
    frame = object()
    monkeypatch.setattr(executor.SafeAdvanceExecutor, "_career_home_controls_ready", lambda img: False)
    check = Mock(side_effect=[True, True])
    monkeypatch.setattr(executor, "event_option_rows_ready", check)
    assert executor.SafeAdvanceExecutor._post_tap_page_ready(frame) == "event_choice_controls"
    # Existing class references still consult the patched module even when the
    # backend isolation fixture temporarily selects another module by that name.
    monkeypatch.setitem(sys.modules, executor.__name__, SimpleNamespace())
    assert executor.SafeAdvanceExecutor._post_tap_page_ready(frame) == "event_choice_controls"
    assert check.call_count == 2


@pytest.mark.parametrize("text, expected", [
    ("养成目标达成!\n已达成所有目标!\n继续", "career_goal_persistence_config_required"),
    ("ordinary", "skill_handoff_resume_authorization:incomplete"),
])
def test_goal_ledger_and_resume_precedence(advance, monkeypatch, text, expected):
    executor = advance.executor
    owner = object.__new__(executor.SafeAdvanceExecutor)
    packet = Mock(visible_text=text, source_image_sha256="a" * 64)
    packet.to_dict.return_value = {"frame": "goal"}
    # Use run_once to construct the same argument context as a real executor run.
    def captured(ctx):
        ctx.packet = packet
        ctx.planner_kwargs = {}
        ctx.goal_config_supplied = False
        ctx.goal_text_order_verified = False

    monkeypatch.setattr(owner, "_run_stage_validate_and_paths", lambda ctx: None)
    monkeypatch.setattr(owner, "_run_stage_capture_and_safety_read", captured)
    monkeypatch.setattr(executor, "read_image_compat", lambda path: None)
    monkeypatch.setattr(executor, "analyze_screen_text", lambda value: {"normalized_text": value})
    observe = Mock(return_value=SimpleNamespace(screen="unknown"))
    monkeypatch.setattr(executor, "perceive_goal_page", observe)
    plan = Mock()
    monkeypatch.setattr(owner, "_run_stage_plan_and_safety_gate", plan)
    result = owner.run_once(
        mode="dry-run", execute=False, confirm_token=None, screenshot_path=Path("goal.png"),
        skill_handoff_authorization=object(),
    )
    assert result == {"performed": False, "reason": expected, "decision": {}, "frame_safety": {"frame": "goal"}}
    assert observe.call_count == int(text == "ordinary")
    plan.assert_not_called()
