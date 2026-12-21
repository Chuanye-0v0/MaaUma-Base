"""Contract snapshots and offline routing cases for the Wave 8-D L'Arc split."""
from __future__ import annotations

import importlib
import inspect
import os
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


REPO = Path(__file__).resolve().parents[1]
BACKEND = REPO / "pacer" / "backend"

# Captured from 5602087. This test works in a source archive without Git.
DEPENDENCIES = {
    "scripts.larc_autonomous_run": """
        CONFIRM_TOKEN CareerGoalLedger CareerGoalLedgerStore Counter LarcAIPause
        LarcAdaptationSession MeiOutingEventHandoff MeiOutingInspectionError MeiOutingMenuHandoff
        PHASE_SLOT_COUNTS POST_ACTION_ROUTE_SUCCESSORS Path ROOT ReplanTurn ResumeFromCurrentPage
        RouteTransitionSession RunSkipSession RunStopped SimpleNamespace TrainingParser
        TransitionBudget _ModuleHooks _PHASE_MIN_ORDINALS _atomic_write_json
        _attach_continuation_runtime _canonical_sha256 _catalog_read_error_resume
        _confirmed_result_repeat_resume _continuation_enabled _cut_screening
        _fan_shortfall_list_resume _fixed_race_entry_confirmed _hooks _is_larc_exchange_hub
        _larc_run_adaptations _larc_run_checkpoints _larc_run_continuity _larc_run_navigation
        _larc_run_receipts _larc_run_reporting _larc_run_route _larc_run_route_owners
        _locked_hope_final_race_ready _menu_identity _notify_manual_handoff
        _partial_first_arc_race_ready _persisted_ss_freeze_budget_exhausted
        _pre_action_reading_retry_reason _record_growth_failure _record_race_executor_error
        _record_rest_route_receipt _record_training_route_receipt _resumable_adaptation_selection
        _ss_sieve_config _ss_sieve_dispatch _stop _valid_outing_receipt _valid_stats_snapshot
        accept_outing_replan advance advance_args annotations argparse bind
        cached_growth_recommendation connecting_overlay_visible current datetime deepcopy event
        event_args fan_goal_due growth_check_key hashlib inspect_growth_adaptation is_route_handoff
        json load_goal_config load_profile monotonic observe_event_report observe_mei_unlock
        outing_replan_handoff pipeline_args pipeline_page_handoff plan_ss_before_fan_race
        policy_branch policy_version prepare_arc_skills prepare_deck_inspection prepare_mei_outing
        prepare_support_skills provide_main_menu_state re read_larc_fan_goal
        read_larc_race_day_context read_larc_supporter_goal restore_training_menu
        resume_arc_skill_learning resume_support_skill_completion return_from_growth_inspection
        run_larc_adaptation run_larc_race_route run_larc_terminal_settlement
        run_larc_terminal_skills run_pipeline select_larc_adaptation_phase sleep sys
        technical_wait_stop time_ns timed_call timezone transient_observation uuid
    """,
    "scripts.larc_run_route": """
        annotations
    """,
    "scripts.larc_d1_prerace_skill_worker": """
        ENDPOINT ExitStack Path SCROLL_ACTIONS STYLES SimpleNamespace _TESSERACT_HEALTH_CACHE
        annotations argparse hashlib importlib json os re shutil sys time
    """,
    "scripts.ug_parent_safe_advance": """
        Any CareerGoalLedgerStore CooperativeRunnerDriver LarcAdaptationSession
        POST_WAIT_FREEZE_MAX_FRAME_DIFF POST_WAIT_FREEZE_POLL_SECONDS
        POST_WAIT_FREEZE_STABLE_FRAMES POST_WAIT_FREEZE_TIMEOUT_SECONDS Path
        REPEAT_STALL_EXEMPT_REASONS ROOT RouteTransitionSession RunSkipSession SETUP_REASONS
        SafeAdvanceExecutor SpecialPageWaitBudget _NON_REOBSERVABLE_SPEND_OR_TERMINAL_TAPS
        annotations argparse io_path is_global_route_interrupt is_route_handoff_result json
        post_wait_navigation_reobserve sys
    """,
    "core.auto_trainer.larc_outing_route": """
        CHARACTER CoordinateConfig ExecutionFrames FormalActionSafetyGate FrameSafetyAnalyzer
        MEI_OUTING_LOADING_EXTRA_WAITS MEI_OUTING_LOADING_WAIT_SECONDS MeiOutingReader
        MeiOutingRoute MeiOutingSession POST_ACTION_ROUTE_SUCCESSORS Path RouteTransitionSession
        TrainingMenuPrechecker annotations asdict cv2 domestic_period hashlib math
        provide_main_menu_state time validate_training_execution_gate verified_source
    """,
    "core.auto_trainer.larc_recovery_routes": """
        FORCED_RACES FUTURE_DISCOUNT FUTURE_WISDOM_RECOVERY_CREDIT FUTURE_WISDOM_VALUE_CREDIT
        PLANNING_START_ENERGY REST_SCENARIOS critical_window free_action_days is_overseas lru_cache
        period_at period_ordinal period_value planning_context points_to_percent recover_points
        recovery_value ss_redemption
    """,
}
SIGNATURES = {
    "scripts.larc_autonomous_run": """
        parse_args (argv=None)
        _read (path)
        _context (args)
        _ss_sieve_before_debut (ctx, race_context, summary)
        _ss_sieve_year1_home (ctx, source, provider)
        _record_missed_sieve_checkpoints (ctx, source, provider, summary)
        _ss_sieve_from_capture (ctx, args, capture, config, evidence, summary)
        _ss_sieve_return_home (ctx, turn_root, old_evidence, summary, save_summary)
        _manual_home_checkpoint (ctx, provider)
        _manual_race_checkpoint (ctx, context, report)
        _notify_career_outcome (ctx, summary)
        _sanitize_error_message (exc: 'BaseException', ctx, backend_root: 'Path' = <backend>) -> 'str'
        _record_outing_inspection_failure (summary, error)
        _wait_stop_counts (records)
        _adopt_wait_stops (summary, records, source_report)
        _record_wait_stop (ctx, summary, budget, reason, source_report, *, surface=None, owner='career', **extra)
        _await_late_career_page (ctx, frame_path)
        _adaptation_resume_candidates (ctx)
        _return_unowned_adaptation_grid (ctx, output)
        _record_pipeline_growth_failure (summary, row, report, turn)
        _record_terminal_pipeline_failure (summary, row, report, code)
        _resume_submitted_adaptation (ctx, output, summary, save_summary)
        _phase_min_ordinal (phase: 'str') -> 'int'
        _clear_stale_adaptations_for_year1_takeover (ctx, summary, save_summary, *, phases=None)
        _load_prior_career_fingerprint (ctx)
        _record_career_fingerprint (ctx, provider)
        _detect_career_discontinuity (ctx, provider, prior)
        _reconcile_live_takeover_career_continuity (ctx, provider, summary, save_summary)
        _ensure_adaptation (ctx, phase, output, summary, save_summary)
        _safe_recover_optional_growth (ctx, result, output, turn, key, phase, race_day, from_training, summary, save_summary)
        _prepare_growth (ctx, period, text, output, summary, save_summary, *, preferred_training=None, race_day=False, from_training=False, state=None, goal=None)
        _training_growth (ctx, state, text, output, summary, save_summary)
        _terminal_finish_verified (ctx)
        _finish_terminal (ctx, output, summary, save_summary)
        _run_fixed_race (ctx, race_root, summary, save_summary, *, resume=False, new_exchange_after_race=False, first_win_rescue=False, live_source=None)
        _observe_events (ctx, report, path, summary, *, post_action)
        _make_transition_probe (ctx)
        _drain_passive_events (ctx, summary, *, settle_cut=False)
        _record_career_outcome (ctx, report, report_path, summary)
        _handoff_ready_home (ctx, frame, root)
        _settle_finished_career (ctx, output, summary, save_summary)
        _current_free_race_preview (ctx, scene)
        _current_owned_result_overlay (ctx, result)
        _career_transition_budget ()
        _try_return_cold_start_skill_page (ctx, report, output_dir, *, navigation_factory=None)
        _route_to_menu (ctx, output, summary, save_summary, *, observe_only=False, post_action=False)
        _fan_race_receipt (ctx, value, turn)
        _run_fan_race (ctx, pending, race_output, summary, save_summary, commit_consumption, *, resume=False)
        _valid_ss_receipt (receipt, ctx, turn)
        _new_persisted_outing (ctx, turn, previous)
        _action_result (report, ctx, turn)
        _recorded_ss_recovery (ctx)
        run (args)
        _run_with_control (args)
        _reobserved_turn_root (turn_root, observation_restart)
        _run (args)
        main (argv=None)
    """,
    "scripts.larc_run_route": """
        _route_to_menu (hooks, ctx, output, summary, save_summary, *, observe_only=False, post_action=False)
    """,
    "scripts.larc_d1_prerace_skill_worker": """
        valid_endpoint (endpoint)
        _tesseract_executable_healthy (path: 'Path') -> 'bool'
        skill_ocr_environment (base_env, *, executable=None)
        _load_d1 (root, *, endpoint=None)
        install_d1_skill_points_consensus ()
        install_d1_skill_compatibility ()
        prepare_for_arc_preference (prepare, planner_api, device, output, context, **kwargs)
        replan_with_startup_policy (planner_api, **kwargs)
        _read (path)
        _confirmation_base (count=0)
        _target_policy ()
        _selectable_target_inventory (inventory, primary_evidence)
        apply_race_preference (api, prepared, output, context, preference_path)
        _confirmed_purchase (source, root, progress, context, *, allow_fallback_selection=False)
        _startup_policy ()
        bind_startup_transport (endpoint, modules=None)
        apply_startup_preference (api, prepared, output, context, *, required, extra_owned=(), native_known=False, options=None, allowlist=None, mode='legacy_speed_startup')
        _is_zero_input_selection_rejection (selection)
        _write_forward_fallback_artifacts (inventory, plan, planner_report_path, fallback_dir, *, canonical_plan_sha256, validate)
        _is_unconfirmed_row_identity_mismatch (selection)
        _is_unconfirmed_capture_failure (selection)
        unconfirmed_capture_recovery_points (report, source)
        _mismatched_action_id (selection)
        _cart_is_empty (obs, endpoint, initial_points)
        _valid_native_point (point)
        _reset_unconfirmed_skill_cart (device, endpoint, initial_points)
        _skip_unconfirmed_capture_failure (report, device, endpoint, initial, actions)
        _write_subset_plan_artifacts (inventory, plan, planner_report_path, subset_dir, *, exclude_action_ids, build_plan, validate)
        _apply_senior_stage_budget (context)
        _within_senior_stage_budget (plan, budget, initial)
        run_skill_batch (*, d1_root, run_root, output_dir, run_style, year, resolver_catalog, planner_catalog, external_skill_db_path, endpoint='127.0.0.1:16448', adb_path=None, max_purchase_count=5, execute=False, resume_confirmed_from=None, current_speed=None, current_stamina=None, purpose='prerace', startup_required_count=5, startup_owned_json=None, resume_unconfirmed_from=None)
        main ()
    """,
    "scripts.ug_parent_safe_advance": """
        parse_args (argv: 'list[str] | None' = None) -> 'argparse.Namespace'
        main (argv: 'list[str] | None' = None) -> 'int'
        run (args: 'argparse.Namespace', *, control_driver: 'CooperativeRunnerDriver | None' = None, larc_member_roster: 'Any | None' = None, larc_member_roster_path: 'str | Path | None' = None, larc_observed_turn: 'int | None' = None, larc_supporter_goal: 'dict[str, Any] | None' = None, larc_ss_preview_only: 'bool' = False, larc_ss_preview_decider: 'Any | None' = None) -> 'tuple[dict[str, Any], int]'
        _visible_text_for_step (visible_text: 'str | None', *, mode: 'str', input_image: 'bool') -> 'str | None'
        _adb_factory (adb_port: 'int | None', *, native_capture: 'bool | None' = None)
        _safe_adb_tap_reobserve (result: 'dict[str, Any]', adaptation_session: 'Any | None' = None) -> 'bool'
        _result_reason (result: 'dict[str, Any]') -> 'str'
        _tap_signature (result: 'dict[str, Any]') -> 'tuple[Any, ...] | None'
        _unexpected_game_home_after_setup (recent_reasons: 'list[str]') -> 'bool'
        _print (data: 'dict[str, Any]', *, indent: 'int | None', code: 'int') -> 'int'
    """,
    "core.auto_trainer.larc_outing_route": """
        menu_identity (state)
        menu_identity_conflicts (expected, observed)
        menu_information_matches (expected, observed)
        same_career_position (expected, observed)
        friend_badge_available (hint)
        menu_information_diff (expected, observed)
        menu_recollection_allowed (report, session, *, pending_at_start=False, friend_navigation=False)
        MeiOutingRoute.__init__ (self, *, adb, reader=None, safety=None, gate=None, menu_reader=None, training_prechecker=None, sleep_fn=<built-in function sleep>, control_driver=None)
        MeiOutingRoute.run (self, *, run_id, turn, session_path, transition_path, output_dir, mode, execute_training_confirm, confirm_token, max_turns, candidate=None, expected_menu=None)
    """,
    "core.auto_trainer.larc_recovery_routes": """
        terminal_energy_weight (state, goal, window)
        recovery_window (state)
        effective_recovery_window (state, goal)
        route_continuation (state, goal, delta_percent, *, training_value, training_cost, wisdom_value, wisdom_recovery, outings=(), consumed_outing=False, include_held_ss=True, layouts=(), opportunity_layouts=(), expedition=None, held_numeric_value=0.0, consumed_held_ss=False, held_fan_values=(), held_numeric_value_after=None, consumed_gains=None, held_gains=None, stateful_context=None, historical_layout_count=0, consumed_training_type=None, ss_cycle_context=None)
    """,
}
CLI_FLAGS = {
    "larc_autonomous_run": """
        --adb-port --allow-adaptations --allow-fixed-races --allow-incomplete-first-arc-turn
        --confirm-token --d1-skill-root --d1-startup-only --no-terminal-skills --execute --expected-main-menu-state-json
        --external-skill-db-path --help --max-actions --ordinary-career-opening
        --resume-recorded-ss --run-root --same-account-reconnect --startup-skill-catalog-dir
        --stop-after-year --training-records
    """,
    "larc_run_route": """
        --help
    """,
    "larc_d1_prerace_skill_worker": """
        --adb-path --current-speed --current-stamina --d1-root --endpoint --execute
        --external-skill-db-path --help --max-purchase-count --output-dir --planner-catalog
        --purpose --resolver-catalog --resume-confirmed-from --resume-unconfirmed-from --run-root
        --run-style --startup-owned-json --startup-required-count --year
    """,
    "ug_parent_safe_advance": """
        --adb-port --allow-career-end-finish-after-skill-handoff
        --allow-enter-training-from-global-home --allow-finish-training-with-unused-skill-points
        --allow-larc-final-arc-skill-inspection --allow-larc-first-arc-skill-inspection
        --allow-larc-ss --allow-return-main-menu-from-training --allow-startup-promo-skip
        --allow-team-formation-confirm --allow-unbound-goal-summary-continue
        --capture-observation-invocation --capture-observation-invocation-sha256
        --capture-observation-report --capture-observation-report-sha256 --career-goal-ledger-json
        --career-goal-observed-turn --confirm-token --execute --expected-action-id
        --expected-career-end-skill-points --expected-unused-skill-points --help --input-image
        --larc-bundle-session-json --larc-champion-dream-two-session-json
        --larc-courage-three-session-json --larc-expedition-skill-pt-session-json
        --larc-final-arc-session-json --larc-first-arc-session-json
        --larc-first-exchange-session-json --larc-first-expedition-session-json
        --larc-first-overseas-race-session-json --larc-foy-prelude-session-json
        --larc-french-three-session-json --larc-guts-expedition-session-json
        --larc-inspect-adaptation-session-json --larc-power-expedition-session-json
        --larc-speed-expedition-session-json --larc-stamina-expedition-session-json
        --larc-willpower-three-session-json --loading-wait-resume-report
        --loading-wait-resume-report-sha256 --max-steps --mode --native-capture --no-native-capture
        --no-post-wait-freezes --post-wait-freeze-max-frame-diff --post-wait-freeze-poll-seconds
        --post-wait-freeze-stable-frames --post-wait-freeze-timeout-seconds --post-wait-freezes
        --pretty --route-bootstrap-state --run-session-id --scenario --screenshot-dir
        --settle-seconds --skip-session-json --special-page-wait-limit --transition-resync
        --transition-session-json --visible-text --wait-seconds
    """,
}


@pytest.fixture(scope="module")
def modules():
    with backend_imports(BACKEND):
        yield {name: importlib.import_module(name) for name in SIGNATURES}


@pytest.mark.parametrize("name", SIGNATURES)
def test_original_namespace_and_signatures(modules, name):
    module = modules[name]
    assert Path(module.__file__).resolve() == BACKEND / (name.replace(".", "/") + ".py")
    assert set(DEPENDENCIES[name].split()) <= vars(module).keys()
    for row in SIGNATURES[name].strip().splitlines():
        path, expected = row.strip().split(" ", 1)
        obj = module
        for part in path.split("."):
            obj = getattr(obj, part)
        assert inspect.isfunction(obj)
        assert obj.__module__ == name
        assert str(inspect.signature(obj)).replace(repr(BACKEND), "<backend>") == expected, path


@pytest.mark.parametrize("name", CLI_FLAGS)
def test_script_and_module_help_without_pythonpath(name, tmp_path):
    env = dict(os.environ, PYTHONUTF8="1", COLUMNS="100")
    env.pop("PYTHONPATH", None)
    outputs = []
    for cwd, argv in (
        (tmp_path, [str(BACKEND / "scripts" / (name + ".py"))]),
        (BACKEND, ["-m", "scripts." + name]),
        (REPO, ["-m", "pacer.backend.scripts." + name]),
    ):
        proc = subprocess.run([sys.executable, *argv, "--help"], cwd=cwd, env=env,
                              capture_output=True, encoding="utf-8", timeout=60)
        assert proc.returncode == 0, proc.stderr
        assert proc.stdout.startswith("usage: " + name + ".py")
        outputs.append(proc.stdout)
    assert outputs[0] == outputs[1] == outputs[2]
    options = [line for line in outputs[0].splitlines() if line.startswith(("  -h", "  --"))]
    assert set(re.findall(r"--[a-z][a-z0-9-]*", " ".join(options))) == set(CLI_FLAGS[name].split())


def test_file_loaded_d1_worker_leaves_external_project_names_free(tmp_path):
    script = BACKEND / "scripts/larc_d1_prerace_skill_worker.py"
    code = """
import importlib.util
import sys

original_path = list(sys.path)
spec = importlib.util.spec_from_file_location('external_worker', sys.argv[1])
worker = importlib.util.module_from_spec(spec)
spec.loader.exec_module(worker)
assert sys.path == original_path
assert not any(k.split('.')[0] in {'core', 'scripts', 'desktop'} for k in sys.modules)
report = worker.run_skill_batch(d1_root=None, run_root=None, output_dir=None,
    run_style=None, year=2, resolver_catalog=None, planner_catalog=None, external_skill_db_path=None)
assert report['reason'] == 'dry_run_no_device_actions'
"""
    proc = subprocess.run([sys.executable, "-I", "-B", "-c", code, str(script)], cwd=tmp_path,
                          capture_output=True, encoding="utf-8", timeout=30)
    assert proc.returncode == 0, proc.stderr


def test_runner_uses_patched_context_and_summary_writer_when_detached(modules, monkeypatch, tmp_path):
    runner = modules["scripts.larc_autonomous_run"]
    ctx = SimpleNamespace(root=tmp_path, run_id="detached", progress={"device": "test"})
    monkeypatch.delitem(sys.modules, runner.__name__)
    monkeypatch.setattr(runner, "_context", Mock(return_value=ctx))
    monkeypatch.setattr(runner, "_attach_continuation_runtime", Mock())
    monkeypatch.setattr(runner, "load_goal_config", Mock(return_value=SimpleNamespace()))
    write = Mock()
    monkeypatch.setattr(runner, "_atomic_write_json", write)
    summary, code = runner._run(SimpleNamespace(execute=False, max_actions=2))
    assert (code, summary["status"], summary["run_session_id"]) == (0, "dry_run", "detached")
    assert ctx.batch_limit == 2
    write.assert_called_once_with(ctx.segment_root / "summary.json", summary, buffered_diagnostic=True)


@pytest.fixture
def menu_route(modules, monkeypatch, tmp_path):
    runner = modules["scripts.larc_autonomous_run"]
    ctx = SimpleNamespace(root=tmp_path, route=tmp_path / "route", ledger=tmp_path / "ledger",
                          skip=tmp_path / "skip", run_id="run", port=1234, progress={"next_turn": 4},
                          screen_reader=object(), event_goal=object(), allow_fixed_races=False,
                          cut_farming_hook=object(), allow_adaptations=False, d1_skill_root=None)
    monkeypatch.setattr(runner, "_terminal_finish_verified", Mock(return_value=False))
    session = Mock()
    session.load.return_value.current_state = "event_choice"
    monkeypatch.setattr(runner, "RouteTransitionSession", session)
    for name in ("_atomic_write_json", "_record_career_outcome", "_observe_events", "observe_mei_unlock"):
        monkeypatch.setattr(runner, name, Mock())
    monkeypatch.setattr(runner, "monotonic", lambda: 23.5)
    return runner, ctx


@pytest.mark.parametrize("observe_only", [False, True])
def test_menu_route_passes_observed_event_to_its_owner(menu_route, monkeypatch, tmp_path, observe_only):
    runner, ctx = menu_route
    observed = {"result": {"frame_safety": {"safe": True}, "decision": {"evidence": {"image": "event.png"}}}}
    menu = {"result": {"decision": {"route_state": "main_menu"}}}
    advance = Mock(side_effect=[
        ({"is_valid": True, "stop_reason": "event_choice", "step_reports": [observed]}, 0),
        ({"is_valid": True, "stop_reason": "ready_main_menu",
          "source_screenshot_path": "returned.png", "step_reports": [menu]}, 0)])
    choose = Mock(return_value=({"is_valid": True, "stop_reason": "ready_main_menu",
                                 "performed_steps": 1, "step_reports": []}, 0))
    monkeypatch.setattr(runner, "advance", advance)
    monkeypatch.setattr(runner, "event", choose)
    summary = {"route_reports": [], "consumed_turns_this_run": 0}
    result = runner._route_to_menu(ctx, tmp_path, summary, Mock(), observe_only=observe_only)
    if observe_only:
        assert result == (None, "event_choice")
        assert advance.call_count == 1
        assert advance.call_args.args[0].execute is False
        choose.assert_not_called()
    else:
        assert result == ("returned.png", "ready_main_menu")
        assert advance.call_count == 2
        choose.assert_called_once()
        assert choose.call_args.args[0]._prior_observation == {
            "observed_at": 23.5, "path": "event.png", "frame_safety": {"safe": True}}
        assert ctx.menu_observation == menu
        assert [row["reason"] for row in summary["route_reports"]] == [
            "event_choice", "ready_main_menu", "ready_main_menu"]


def test_terminal_settlement_returns_its_owners_value(menu_route, monkeypatch, tmp_path):
    runner, ctx = menu_route
    ctx.terminal_skill_enabled = True
    advance = Mock(return_value=({"is_valid": True, "stop_reason": "career_end_confirmation"}, 0))
    settle = Mock(return_value=None)
    monkeypatch.setattr(runner, "advance", advance)
    monkeypatch.setattr(runner, "_finish_terminal", Mock(return_value=(True, "submitted")))
    monkeypatch.setattr(runner, "_settle_finished_career", settle)
    summary, save = {"route_reports": []}, Mock()
    assert runner._route_to_menu(ctx, tmp_path, summary, save) is None
    settle.assert_called_once_with(ctx, tmp_path / "terminal", summary, save)
    advance.assert_called_once()


def test_safe_advance_uses_initial_frame_once_then_reports_stall(modules, monkeypatch, tmp_path):
    advance = modules["scripts.ug_parent_safe_advance"]
    executor = Mock()
    executor.return_value.run_once.side_effect = lambda **kw: {
        "performed": True, "decision": {"action": "tap", "reason": "same_control",
        "tap": {"coordinate_name": "same_control", "x": 100, "y": 200}}}
    monkeypatch.setattr(advance, "SafeAdvanceExecutor", executor)
    args = advance.parse_args(["--screenshot-dir", str(tmp_path), "--max-steps", "5"])
    frame = args._initial_frame = object()
    report, code = advance.run(args, larc_observed_turn=7)
    calls = executor.return_value.run_once.call_args_list
    assert (code, report["stop_reason"], report["performed_steps"]) == (0, "route_stalled", 3)
    assert [call.kwargs.get("initial_frame") for call in calls] == [frame, None, None]
    assert all(call.kwargs["larc_observed_turn"] == 7 for call in calls)
    assert "_initial_frame" not in vars(args)


def test_skill_cart_recovery_resolves_public_worker_patch(modules, monkeypatch, tmp_path):
    worker = modules["scripts.larc_d1_prerace_skill_worker"]
    report = dict(purpose="prerace", ok=False, stage="selection_pending", returned=False,
                  selection={"id": "old-cart"}, before={"current_skill_points": 27})
    assert worker.unconfirmed_capture_recovery_points(report, tmp_path) is None
    predicate = Mock(return_value=True)
    monkeypatch.setattr(worker, "_is_unconfirmed_capture_failure", predicate)
    assert worker.unconfirmed_capture_recovery_points(report, tmp_path) == 27
    predicate.assert_called_once_with(report["selection"])
    (tmp_path / "confirmation").mkdir()
    assert worker.unconfirmed_capture_recovery_points(report, tmp_path) is None


def test_outing_gate_precedes_sessions_and_capture(modules, monkeypatch):
    outing = modules["core.auto_trainer.larc_outing_route"]
    gate = Mock(return_value=(False, "token_mismatch"))
    monkeypatch.setattr(outing, "validate_training_execution_gate", gate)
    session = Mock()
    monkeypatch.setattr(outing, "MeiOutingSession", session)
    route = outing.MeiOutingRoute(adb=Mock(), reader=Mock(), safety=Mock(), gate=Mock(),
                                 menu_reader=Mock(), training_prechecker=Mock())
    report = route.run(run_id="run", turn=5, session_path=None, transition_path=None, output_dir=None,
                       mode="live", execute_training_confirm=True, confirm_token="wrong", max_turns=1)
    assert (report["reason"], report["tap_performed"], report["turn_consumed"]) == ("token_mismatch", False, False)
    session.load.assert_not_called()
    assert route.adb.mock_calls == []


@pytest.mark.parametrize(("energy", "discount", "score", "before", "after"), [
    (14., .95, -6.8568, ["rest", "train", "train", "rest"], ["train", "rest", "train", "train"]),
    (54., .70, -7.2595, ["train", "train", "rest", "train"], ["train", "train", "train", "rest"]),
])
def test_recovery_search_matches_original_routes_with_patched_discount(
        modules, monkeypatch, energy, discount, score, before, after):
    model = modules["core.auto_trainer.larc_recovery_routes"]
    monkeypatch.setattr(model, "FUTURE_DISCOUNT", discount)
    state = SimpleNamespace(scenario_state={}, vitality=energy, turn=4, training_options=[])
    goal = SimpleNamespace(risk_tolerance="medium", scenario="larc", larc_policy={"variant": "alpha"})
    result = model.route_continuation(
        state, goal, 15., training_value=60., training_cost=21., wisdom_value=31., wisdom_recovery=12.,
        layouts=[(70, 15), (30, 20)], outings=[dict(stage=1, recovery_percent=18., numeric_value=10.)])
    assert (result["score"], result["future_route_before"], result["future_route_after"]) == (score, before, after)


def test_interrupted_turn_reobserves_and_commits_one_receipt(modules, monkeypatch, tmp_path):
    runner = modules["scripts.larc_autonomous_run"]
    session = tmp_path / "session"
    session.mkdir()
    ctx = SimpleNamespace(
        root=tmp_path, run_id=tmp_path.name, port=1234,
        progress={"run_session_id": tmp_path.name, "device": "test", "actions_completed": 0, "next_turn": 1},
        route=session / "route", ledger=session / "ledger", skip=session / "skip", roster=session / "roster",
        pending=session / "pending", fan_pending=None, recovery=None, expected=None, menu_observation={},
        screen_reader=object(), growth_recollections={}, allow_fixed_races=False, allow_adaptations=False,
        cut_farming_hook=SimpleNamespace(before_training=Mock(return_value={})))
    ctx.roster.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(runner, "_context", Mock(return_value=ctx))
    monkeypatch.setattr(runner, "load_goal_config", Mock(return_value=SimpleNamespace(scenario="larc")))
    for name in ("_make_transition_probe", "_resume_submitted_adaptation", "resume_arc_skill_learning",
                 "resume_support_skill_completion", "_notify_career_outcome"):
        monkeypatch.setattr(runner, name, Mock(return_value=None))
    monkeypatch.setattr(runner, "TrainingParser", Mock())
    provider = {"valid_for_training": True, "larc_period": {"status": "verified", "value": {"year_index": 1}},
                "state_context": {"scenario_state": {"scenario": "larc"}}}
    monkeypatch.setattr(runner, "provide_main_menu_state", Mock(return_value=provider))
    for name in ("prepare_deck_inspection", "prepare_support_skills", "prepare_mei_outing"):
        monkeypatch.setattr(runner, name, lambda ctx, source, provider, *a, **kw: (None, source, provider))
    home = Mock(side_effect=[("first.png", "ready_main_menu"), ("second.png", "ready_main_menu"),
                             (None, "batch_limit_reached")])
    monkeypatch.setattr(runner, "_route_to_menu", home)
    receipt = {"performed": True, "reason": "executed_rest_confirmed"}
    pipeline = Mock(side_effect=[runner.ReplanTurn(), (
        {"status": "complete", "is_valid": True, "stages": {"live_loop": {"execution": receipt}}}, 0)])
    monkeypatch.setattr(runner, "run_pipeline", pipeline)
    monkeypatch.setattr(runner, "_record_rest_route_receipt", Mock(return_value={"route": "rest"}))
    args = SimpleNamespace(execute=True, run_root=tmp_path, live_takeover=False, max_actions=1, training_records=None)
    summary, code = runner.run(args)
    assert (code, summary["status"]) == (0, "batch_limit_reached"), summary.get("error")
    assert [(r["turn_index"], r["turn_consumed"]) for r in summary["turns"]] == [(1, False), (1, True)]
    interrupted, consumed = summary["turns"]
    assert interrupted["control_interrupted_before_action"] is True
    assert consumed["output"] == interrupted["output"] + "_reobserve_1"
    assert ctx.progress["next_turn"] == 2 and ctx.progress["actions_completed"] == 1
    assert runner._read(tmp_path / "progress.json") == ctx.progress
    assert runner._read(Path(consumed["output"]) / "action_receipt.json") == receipt
    assert not ctx.pending.exists()
    assert not (Path(interrupted["output"]) / "action_receipt.json").exists()
    assert home.call_count == 3 and pipeline.call_count == 2
