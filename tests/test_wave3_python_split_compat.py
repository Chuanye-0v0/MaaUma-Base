"""Public-only regression coverage for the Wave 3 Python module split."""
from __future__ import annotations

import importlib
import inspect
import json
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


REPO = Path(__file__).resolve().parents[1]
PACER = REPO / "pacer/backend"

# Freeze all pre-split module bindings, including private helpers and imports.
RUNNER_SYMBOLS = """
CONFIRM_TOKEN CareerGoalLedger CareerGoalLedgerStore Counter LarcAIPause LarcAdaptationSession
MeiOutingEventHandoff MeiOutingInspectionError MeiOutingMenuHandoff PHASE_SLOT_COUNTS
POST_ACTION_ROUTE_SUCCESSORS Path ROOT ReplanTurn ResumeFromCurrentPage RouteTransitionSession
RunSkipSession RunStopped SimpleNamespace TrainingParser TransitionBudget _PHASE_MIN_ORDINALS
_action_result _adaptation_resume_candidates _adopt_wait_stops _atomic_write_json
_attach_continuation_runtime _await_late_career_page _canonical_sha256
_career_transition_budget _catalog_read_error_resume
_clear_stale_adaptations_for_year1_takeover _confirmed_result_repeat_resume _context
_continuation_enabled _current_free_race_preview _current_owned_result_overlay _cut_screening
_detect_career_discontinuity _drain_passive_events _ensure_adaptation _fan_race_receipt
_fan_shortfall_list_resume _finish_terminal _fixed_race_entry_confirmed _handoff_ready_home
_is_larc_exchange_hub _load_prior_career_fingerprint _locked_hope_final_race_ready
_make_transition_probe _manual_home_checkpoint _manual_race_checkpoint _menu_identity
_new_persisted_outing _notify_career_outcome _notify_manual_handoff _observe_events
_partial_first_arc_race_ready _persisted_ss_freeze_budget_exhausted _phase_min_ordinal
_pre_action_reading_retry_reason _prepare_growth _read
_reconcile_live_takeover_career_continuity _record_career_fingerprint _record_career_outcome
_record_growth_failure _record_missed_sieve_checkpoints _record_outing_inspection_failure
_record_pipeline_growth_failure _record_race_executor_error _record_rest_route_receipt
_record_terminal_pipeline_failure _record_training_route_receipt _record_wait_stop
_recorded_ss_recovery _reobserved_turn_root _resumable_adaptation_selection
_resume_submitted_adaptation _return_unowned_adaptation_grid _route_to_menu _run _run_fan_race
_run_fixed_race _run_with_control _safe_recover_optional_growth _sanitize_error_message
_settle_finished_career _ss_sieve_before_debut _ss_sieve_config _ss_sieve_dispatch
_ss_sieve_from_capture _ss_sieve_return_home _ss_sieve_year1_home _stop
_terminal_finish_verified _training_growth _try_return_cold_start_skill_page
_valid_outing_receipt _valid_ss_receipt _valid_stats_snapshot _wait_stop_counts
accept_outing_replan advance advance_args annotations argparse bind
cached_growth_recommendation connecting_overlay_visible current datetime deepcopy event
event_args fan_goal_due growth_check_key hashlib inspect_growth_adaptation is_route_handoff
json load_goal_config load_profile main monotonic observe_event_report observe_mei_unlock
outing_replan_handoff parse_args pipeline_args pipeline_page_handoff plan_ss_before_fan_race
policy_branch policy_version prepare_arc_skills prepare_deck_inspection prepare_mei_outing
prepare_support_skills provide_main_menu_state re read_larc_fan_goal
read_larc_race_day_context read_larc_supporter_goal restore_training_menu
resume_arc_skill_learning resume_support_skill_completion return_from_growth_inspection run
run_larc_adaptation run_larc_race_route run_larc_terminal_settlement run_larc_terminal_skills
run_pipeline select_larc_adaptation_phase sleep sys technical_wait_stop time_ns timed_call
timezone transient_observation uuid
""".split()

PLANNER_SYMBOLS = """
ADVANCE_CONFIRM_TOKEN ActionTable Any Callable CareerGoalLedger CareerGoalLedgerError
CareerGoalLedgerStore CareerGoalPerceptionError CareerStartPerceptor CooperativeRunnerDriver
CoordinateConfig CoordinateScaler DIALOGUE_NEXT_POINT DialogueAndEventsHandlerMixin Enum
FormalActionSafetyGate FrameSafetyAnalyzer FreshFrameEvidence HIGH_CONFIDENCE
LARC_SYSTEM_GOAL_IDS LONG_SETTLE_REASONS LarcAdaptationSession LarcCareerHandlerMixin Mapping
ModalsAndMechanicsHandlerMixin POST_ACTION_ROUTE_SUCCESSORS
POST_WAIT_FREEZE_DIFF_HISTORY_LIMIT POST_WAIT_FREEZE_MAX_FRAME_DIFF
POST_WAIT_FREEZE_POLL_SECONDS POST_WAIT_FREEZE_STABLE_FRAMES POST_WAIT_FREEZE_TIMEOUT_SECONDS
POST_WAIT_TRAINING_HUD_REFERENCE_SIZE POST_WAIT_TRAINING_HUD_STABILITY_ROIS Path Perception
RECRUIT_HOME_NAV_REFERENCE_PATH RECRUIT_HOME_NAV_REFERENCE_SHA256 RaceRoutePlanner
RouteTransitionError RouteTransitionSession RouteTransitionStatus RunSkipSession
SPECIAL_PAGE_WAIT_DEFAULT_LIMIT SPECIAL_PAGE_WAIT_MAX_LIMIT SPECIAL_PAGE_WAIT_REASONS
START_TRAINING_SETTLE_SECONDS SUPPORTED_ADVANCE_SCREEN_SIZES SafeAdvanceClassifierMixin
SafeAdvanceExecutor SafeAdvancePlanner SafeAdvanceRoutePolicy SafeAdvanceTransitionMixin
ScreenGraph SettlementHandlerMixin SetupAndHomeHandlerMixin SkillAcquisitionHandoffSafetyError
SkillHandoffResumeAuthorization SkillHandoffSession SkipSessionError SkipSessionState
SpecialPageWaitBudget SpeedTogglePlanner TARGET_IDS TesseractTsvTokenReader
TrainingMenuPrecheckResult TrainingMenuPrechecker TransitionBudget
WISDOM_FRAGMENT_DIALOG_ANCHORS WISDOM_FRAGMENT_DIALOG_MANIFEST_PATH WISDOM_FRAGMENT_DIALOG_ROI
WISDOM_FRAGMENT_DIALOG_SOURCE_PATH WISDOM_FRAGMENT_DIALOG_SOURCE_SHA256
WISDOM_FRAGMENT_DIALOG_TEMPLATE_PATH WISDOM_FRAGMENT_DIALOG_TEMPLATE_SHA256
WisdomFragmentDialogResult WisdomFragmentDialogState _AdvancePlanState _CALENDAR_REGION_READER
_GLOBAL_HOME_PASSIVE_RESOURCE_TERMS _OPTIONAL_NAVIGATION_PAIRS
_UNBOUND_GOAL_SUMMARY_ACTION_IDS _UNBOUND_GOAL_SUMMARY_ACTION_PAIRS
_WisdomFragmentTemplateLoad _career_end_skill_points_from_visible_text _post_binding_valid
_unused_skill_points_from_visible_text action_allowed_from_state analyze_main_menu_state
analyze_screen_text annotate_larc_page annotations build_count_goal_completion_receipt
build_named_goal_completion_receipt career_comic_loading_visible
career_goal_observation_to_dict classify_landscape_race_screen connecting_overlay_visible
controlled_sleep copy cv2 dataclass detect_event_option_layout
detect_grand_masters_crystal_reward_overlay diagonal_goal_band evaluate_gentle_transition_wait
event_option_rows_ready exchange_history_continue_point expected_next_states_for_decision
fuse_perception_with_text global_home_portal_point handoff hashlib
home_connecting_loading_visible inspect inspect_skill_acquisition_page io_path
is_carrot_event_narrative is_global_home is_global_route_interrupt is_goal_achievement_title
is_larc_race_day is_route_handoff json match_main_menu_count_goal match_main_menu_named_goal
math np observed_route_state perceive_goal_page plan_larc_adaptation
plan_larc_adaptation_entry plan_larc_adaptation_return plan_larc_explanation
plan_larc_ss_entry plan_larc_ss_preview post_wait_navigation_reobserve rating_continue_point
re read_image_with_retry read_larc_race_day_context reobserving_step replace sa_attr
single_story_event_option_point tempfile time validate_resume_authorization
validate_resume_session
""".split()

PLANNER_METHODS = """
__init__ plan _plan_core _plan_stage_larc_and_common_career
_plan_stage_early_modals_and_safety_text _plan_stage_settlement_and_wisdom_checks
_plan_stage_atomic_home_and_gm_mechanics _plan_stage_screen_graph_setup_and_race_stops
_plan_stage_dialogues_transitions_and_fallbacks _configured_decision _tap_decision _stop
""".split()

RUNNER_MODULES = (
    "larc_run_checkpoints", "larc_run_reporting", "larc_run_adaptations",
    "larc_run_continuity", "larc_run_route_owners", "larc_run_navigation",
    "larc_run_route", "larc_run_receipts",
)
PLANNER_STAGES = {
    "plan_stage_career": "_plan_stage_larc_and_common_career",
    "plan_stage_modals": "_plan_stage_early_modals_and_safety_text",
    "plan_stage_settlement": "_plan_stage_settlement_and_wisdom_checks",
    "plan_stage_home": "_plan_stage_atomic_home_and_gm_mechanics",
    "plan_stage_screen_graph": "_plan_stage_screen_graph_setup_and_race_stops",
    "plan_stage_dialogues": "_plan_stage_dialogues_transitions_and_fallbacks",
}


@pytest.fixture(scope="module")
def modules():
    with backend_imports(PACER):
        from scripts import larc_autonomous_run as lar
        from core.auto_trainer.advance import planner
        yield lar, planner


def test_all_historical_module_bindings(modules):
    lar, planner = modules
    assert not set(RUNNER_SYMBOLS) - vars(lar).keys()
    assert not set(PLANNER_SYMBOLS) - vars(planner).keys()
    assert not set(PLANNER_METHODS) - vars(planner.SafeAdvancePlanner).keys()
    from core.auto_trainer.safe_advance import SafeAdvancePlanner
    from core.auto_trainer.advance import SafeAdvancePlanner as PackagePlanner
    assert SafeAdvancePlanner is PackagePlanner is planner.SafeAdvancePlanner
    assert planner._AdvancePlanState().training_check is None
    assert lar.CONFIRM_TOKEN == "LARC_AUTONOMY_TEST"


@pytest.mark.parametrize("name", RUNNER_MODULES)
def test_runner_extracted_helpers_keep_signatures_and_forward_current_hooks(modules, monkeypatch, name):
    lar, _ = modules
    extracted = importlib.import_module("scripts." + name)
    functions = [
        (symbol, target)
        for symbol, target in vars(extracted).items()
        if symbol in RUNNER_SYMBOLS and inspect.isfunction(target)
    ]
    assert functions
    for symbol, target in functions:
        original = getattr(lar, symbol)
        if original is target:
            continue  # Independent helpers are direct, identity-preserving re-exports.
        original_params = inspect.signature(original).parameters
        target_params = inspect.signature(target).parameters
        assert list(target_params) == ["hooks", *original_params]
        for param in original_params:
            # The historical sanitization wrapper owns the ROOT default.
            if symbol == "_sanitize_error_message" and param == "backend_root":
                continue
            assert original_params[param] == target_params[param]
        result = object()
        replacement = Mock(return_value=result)
        args, kwargs = _sample_call(original)
        with monkeypatch.context() as patch:
            patch.setattr(extracted, symbol, replacement)
            assert original(*args, **kwargs) is result
        actual_args, actual_kwargs = replacement.call_args
        assert actual_args[0] is lar._hooks
        expected = inspect.signature(original).bind(*args, **kwargs)
        expected.apply_defaults()
        actual = inspect.signature(target).bind(*actual_args, **actual_kwargs)
        actual.apply_defaults()
        assert {key: val for key, val in actual.arguments.items() if key != "hooks"} == expected.arguments


def _sample_call(function, *, receiver=None):
    args, kwargs = [], {}
    for name, parameter in inspect.signature(function).parameters.items():
        if name == "self":
            args.append(receiver)
        elif parameter.kind is inspect.Parameter.VAR_KEYWORD:
            kwargs["compat_extra"] = object()
        elif parameter.kind is inspect.Parameter.VAR_POSITIONAL:
            args.append(object())
        elif parameter.default is inspect.Parameter.empty:
            if parameter.kind is inspect.Parameter.KEYWORD_ONLY:
                kwargs[name] = object()
            else:
                args.append(object())
    return args, kwargs


@pytest.mark.parametrize("module_name,method", PLANNER_STAGES.items())
def test_planner_stage_wrappers_keep_signature_and_dispatch(modules, monkeypatch, module_name, method):
    _, planner = modules
    stage = importlib.import_module("core.auto_trainer.advance." + module_name)
    original = getattr(planner.SafeAdvancePlanner, method)
    extracted = getattr(stage, method)
    parameters = inspect.signature(original).parameters
    assert list(inspect.signature(extracted).parameters) == ["hooks", *parameters]
    assert list(inspect.signature(extracted).parameters.values())[1:] == list(parameters.values())
    receiver = object()
    args, kwargs = _sample_call(original, receiver=receiver)
    decision = {"action": "stop", "reason": "test"}
    dispatch = Mock(return_value=decision)
    monkeypatch.setattr(stage, method, dispatch)
    assert original(*args, **kwargs) is decision
    actual_args, actual_kwargs = dispatch.call_args
    assert actual_args == (planner._hooks, receiver)
    assert actual_kwargs == {**kwargs, **{
        key: p.default for key, p in parameters.items()
        if p.default is not inspect.Parameter.empty
    }}


def test_cli_entrypoint_and_parser(modules):
    lar, _ = modules
    args = lar.parse_args(["--run-root", "sample", "--adb-port", "1234", "--max-actions", "1"])
    assert (args.run_root, args.adb_port, args.max_actions, args.execute) == (Path("sample"), 1234, 1, False)
    result = subprocess.run(
        [sys.executable, str(PACER / "scripts/larc_autonomous_run.py"), "--help"],
        cwd=REPO, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    assert result.returncode == 0, result.stderr
    assert "--max-actions" in result.stdout
    assert "--confirm-token" in result.stdout


def test_wait_stop_counts_and_nested_runner_patch(modules, monkeypatch):
    lar, _ = modules
    from scripts import larc_run_reporting as reporting
    record = {
        "schema_version": "uma.technical_wait_stop.v1", "owner": "career",
        "surface": "home", "reason": "unknown_timeout",
        "wait": {"phase": "unknown", "expired_by": ["idle"]},
    }
    counts = reporting._wait_stop_counts(lar, [None, {}, record])
    assert counts["total"] == counts["unknown_count"] == 1
    assert counts["unknown_fraction"] == 1.0
    assert counts["by_owner"] == {"career": 1}
    assert counts["by_expired_limit"] == {"idle": 1}
    assert lar._wait_stop_counts([record]) == counts
    summary = {}
    replacement = Mock(return_value={"patched": True})
    monkeypatch.setattr(lar, "_wait_stop_counts", replacement)
    lar._adopt_wait_stops(summary, [record], "report.json")
    lar._adopt_wait_stops(summary, [record], "report.json")
    assert len(summary["technical_wait_stops"]) == 1
    assert summary["technical_wait_stops"][0]["event_id"] == "report.json#wait_stop_0"
    assert "event_id" not in record
    assert summary["technical_wait_stop_counts"] == {"patched": True}
    assert replacement.call_count == 2


def test_phase_and_action_receipt_compatibility(modules, monkeypatch):
    lar, _ = modules
    from scripts import larc_run_continuity as continuity, larc_run_receipts as receipts
    assert lar._PHASE_MIN_ORDINALS is continuity._PHASE_MIN_ORDINALS
    assert continuity._phase_min_ordinal(lar, "first_exchange+first_arc") == 42
    monkeypatch.setattr(lar, "_PHASE_MIN_ORDINALS", {"test": 99})
    assert lar._phase_min_ordinal("test+unknown") == 99
    ctx = SimpleNamespace(run_id="run")
    receipt = {
        "run_session_id": "run", "turn_index": 4,
        "action_id": "safe_advance.larc_ss_confirm",
        "tap_performed": True, "source_sha256": "a" * 64,
    }
    assert receipts._valid_ss_receipt(lar, receipt, ctx, 4)
    assert not receipts._valid_ss_receipt(lar, receipt, ctx, 5)
    step = {"tap_performed": True, "performed": False,
            "decision": {"reason": "larc_ss_confirm"},
            "frame_safety": {"source_image_sha256": "a" * 64},
            "larc_ss_execution_receipt": {"receipt": receipt, "status": "persisted"},
            "reason": "post_wait_freeze_timeout", "post_wait_freeze": {"status": "timeout"}}
    report = {"stages": {"larc_ss": {"step_reports": [{"result": step}]}}}
    assert lar._action_result(report, ctx, 4) == ("ss", receipt, None)
    monkeypatch.setattr(lar, "_valid_ss_receipt", lambda *args: False)
    with pytest.raises(ValueError, match="ss_execution_receipt_unverified"):
        lar._action_result(report, ctx, 4)


def test_detached_runner_and_planner_preserve_their_original_globals(modules, monkeypatch):
    lar, planner = modules
    original_counter = lar.Counter
    replacement = Mock(side_effect=original_counter)
    with monkeypatch.context() as patch:
        patch.delitem(sys.modules, lar.__name__)
        patch.setitem(sys.modules, planner.__name__, SimpleNamespace())
        patch.setattr(lar, "Counter", replacement)
        assert lar._wait_stop_counts([])["total"] == 0
        assert replacement.call_count >= 1
        stage = importlib.import_module("core.auto_trainer.advance.plan_stage_career")
        patch.setattr(stage, "_plan_stage_larc_and_common_career",
                      lambda hooks, self, **kwargs: hooks.HIGH_CONFIDENCE)
        receiver = object()
        args, kwargs = _sample_call(planner.SafeAdvancePlanner._plan_stage_larc_and_common_career,
                                    receiver=receiver)
        assert planner.SafeAdvancePlanner._plan_stage_larc_and_common_career(*args, **kwargs) == planner.HIGH_CONFIDENCE


def test_race_owner_handoff_verification(modules, tmp_path, monkeypatch):
    lar, _ = modules
    from scripts.larc_run_route_owners import _race_owner_handoff_verified
    path = tmp_path / "owner_handoff.json"
    report = {"owner_handoff_path": str(path)}
    ctx = SimpleNamespace(run_id="run", route=tmp_path / "route.json")
    after = {"state": "main_menu"}
    route = Mock()
    route.load.return_value.to_dict.return_value = after
    monkeypatch.setattr(lar, "RouteTransitionSession", route)
    monkeypatch.setattr(lar, "_canonical_sha256", lambda value: "digest")
    assert not _race_owner_handoff_verified(lar, ctx, report, tmp_path)
    record = {"before": {"run_session_id": "run"}, "report_sha256": "digest", "after": after}
    path.write_text(json.dumps(record), encoding="utf-8")
    assert _race_owner_handoff_verified(lar, ctx, report, tmp_path)
    route.load.assert_called_once_with(ctx.route, expected_run_session_id="run")
    for invalid in ({"before": {"run_session_id": "other"}}, {"report_sha256": "wrong"}, {"after": {}}):
        path.write_text(json.dumps(record | invalid), encoding="utf-8")
        assert not _race_owner_handoff_verified(lar, ctx, report, tmp_path)


def test_stage_direct_and_legacy_global_patch(modules, monkeypatch):
    _, planner = modules
    from core.auto_trainer.advance.plan_stage_career import _plan_stage_larc_and_common_career
    kwargs = dict(
        path=Path("source.png"), img=object(), image_perception={}, perception={},
        screen_text=None, evidence={}, scenario="larc", route_policy=None,
        allow_return_main_menu_from_training=False, allow_larc_ss=False,
        allow_larc_first_arc_skill_inspection=False, allow_larc_final_arc_skill_inspection=False,
        larc_ss_preview_only=False, larc_ss_preview_decider=None, larc_supporter_goal=None,
        larc_adaptation_session=None, allow_enter_training_from_global_home=False,
        allow_career_end_finish_after_skill_handoff=False,
        allow_finish_training_with_unused_skill_points=False,
    )
    loading_check = Mock(return_value=True)
    hooks = SimpleNamespace(home_connecting_loading_visible=loading_check)
    direct = _plan_stage_larc_and_common_career(hooks, object(), **kwargs)
    assert direct["action"] == "wait"
    assert direct["evidence"]["loading_source"] == "home_connecting_navigation"
    monkeypatch.setattr(planner, "home_connecting_loading_visible", loading_check)
    wrapped = planner.SafeAdvancePlanner._plan_stage_larc_and_common_career(object(), **kwargs)
    assert wrapped == direct
    assert loading_check.call_count == 2


def test_repeated_modal_helpers_direct(modules):
    _, planner = modules
    from core.auto_trainer.advance.plan_stage_checks import _verified_continue_training_point
    from core.auto_trainer.advance.plan_stage_dialogues import _safe_confirm_decision, _reward_skip_decision
    handler = Mock()
    img, perception, evidence = object(), {}, {"frame": "test"}
    handler._continue_training_modal_text_verified.return_value = False
    assert _verified_continue_training_point(handler, {}, perception, img) is None
    handler._continue_training_modal_button.assert_not_called()
    handler._continue_training_modal_text_verified.return_value = True
    handler._continue_training_modal_button.return_value = (1, 2)
    assert _verified_continue_training_point(handler, {}, perception, img) == (1, 2)
    handler._safe_green_confirm_button.return_value = (3, 4)
    assert _safe_confirm_decision(handler, perception, img, evidence) == planner.SafeAdvancePlanner._tap_decision(
        "confirm_safe_modal", "safe_advance.safe_confirm", (3, 4), evidence)
    handler._safe_green_confirm_button.return_value = None
    assert _safe_confirm_decision(handler, perception, img, evidence) is None
    handler._bottom_right_skip_button.return_value = (5, 6)
    handler._looks_like_blocking_bottom_dialogue.return_value = False
    handler._looks_like_bottom_skip_toggle_off_control.return_value = False
    handler._looks_like_bottom_skip_off_pill.return_value = False
    speed = Mock()
    speed._bottom_skip_state.return_value = "absent"
    hooks = SimpleNamespace(SpeedTogglePlanner=speed)
    assert _reward_skip_decision(hooks, handler, img, evidence) == planner.SafeAdvancePlanner._tap_decision(
        "skip_bottom_right_reward", "safe_advance.bottom_right_skip", (5, 6), evidence)
    speed._bottom_skip_state.return_value = "off"
    assert _reward_skip_decision(hooks, handler, img, evidence) is None


def test_public_strategy_pack_tracked_surface_unchanged():
    files = subprocess.check_output(["git", "ls-files", "pacer/strategy_pack"], cwd=REPO, text=True)
    assert files.splitlines() == ["pacer/strategy_pack/README.md"]
    changed = subprocess.check_output(["git", "diff", "HEAD", "--name-only", "--", "pacer/strategy_pack"],
                                      cwd=REPO, text=True)
    assert not changed.strip()
