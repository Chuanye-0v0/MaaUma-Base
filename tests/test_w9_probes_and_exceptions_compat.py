"""Wave 9 compatibility contracts recorded from 4cc8bf6."""
import ast
import importlib
import inspect
import json
import logging
import sys
from dataclasses import dataclass, replace
from hashlib import sha256
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import numpy as np
import pytest

from _backend_isolation import backend_imports


REPO = Path(__file__).resolve().parents[1]
PACER = REPO / "pacer/backend"
DESKTOP = REPO / "backend"


def _signature(module, name):
    owner = module
    for part in name.split(".")[:-1]:
        owner = getattr(owner, part)
    value = inspect.getattr_static(owner, name.split(".")[-1])
    kind = ""
    if isinstance(value, (staticmethod, classmethod, property)):
        kind = type(value).__name__ + " "
        value = value.fget if isinstance(value, property) else value.__func__
    if inspect.isclass(value):
        kind = "class "
        if issubclass(value, BaseException) and "__init__" not in vars(value) and "__new__" not in vars(value):
            return "class exception"
    sig = inspect.signature(value)
    # ADB defaults are provided by the selected installation.
    defaults = {"ADB.__init__": {"host": "ADB_HOST", "port": "ADB_PORT"},
                "AdbProbe": {"endpoint": "DEFAULT_ADB_ENDPOINT"},
                "AdbProbe.__init__": {"endpoint": "DEFAULT_ADB_ENDPOINT"},
                "ADB": {"host": "ADB_HOST", "port": "ADB_PORT"}}
    params = []
    for param in sig.parameters.values():
        constant = defaults.get(name, {}).get(param.name)
        if constant:
            assert param.default == getattr(module, constant)
            param = param.replace(default=constant)
        params.append(param)
    return kind + str(sig.replace(parameters=params))


CONTRACTS = {
    "core.auto_trainer.larc_ss_information_probe": (
        (
            "ASSETS FormalActionSafetyGate FrameSafetyAnalyzer LarcSSInformationReader MAX_SCROLLS "
            "PROBE_CONFIRM_TOKEN Path RouteTransitionSession TrainingMenuPrechecker _runs asdict cv2 hashlib "
            "json np re replace tap_without_settle time "
        ),
        """
_navigation_template (kind)
_close_only_navigation (image, *, reader=None)
_same_training_hud (before, after)
_training_hud_comparison (before, after)
_read_locked_ss_slot (canonical, width, height)
_read_overseas_ss_unavailable (canonical, width, height, *, line_reader=None)
read_navigation (image, *, reader=None)
LarcSSInformationProbe class (*, adb, safety_analyzer=None, sleep_fn=<built-in function sleep>)
LarcSSInformationProbe.__init__ (self, *, adb, safety_analyzer=None, sleep_fn=<built-in function sleep>)
LarcSSInformationProbe.run (self, *, run_session_id, turn_index, roster, roster_path, transition_session_path, output_dir, execute, confirm_token)
""",
    ),
    "core.auto_trainer.larc_ss_choice": (
        (
            "LarcOpeningStrategy POLICY_VERSION STAT_KEYS adaptation_timing_value charming_value "
            "deadline_larc_supporter_goal enabled is_hard_rejected params_for_goal planning_evaluation "
            "points_to_percent policy_version preferences_configured recovery_delta recovery_value replace "
            "ss_battery_release_value ss_cycle_value ss_recovery ss_victory_evidence strategy_v4_enabled "
            "unified_larc_enabled user_preferences visible_ss_participants "
        ),
        """
_release_after_explicit_cycle (release, continuity, goal)
visible_full_group_wait (preview, candidates, fallback_actions)
_bound_supporter_goal (state)
_phase_post_full (state, goal, preview)
_local_identity (row)
choose_larc_ss (state, goal, preview, *, ss_executions, preflight_only=False)
_choose_larc_ss_matched (state, goal, preview, *, ss_executions, preflight_only=False)
_choose_larc_ss_original (state, goal, preview, *, ss_executions, preflight_only=False)
_choose_larc_ss_scored (state, goal, preview, *, ss_executions, preflight_only=False)
""",
    ),
    "core.auto_trainer.larc_stateful_routes": (
        (
            "MAX_LAYOUTS MAX_PREFIX_STEPS MAX_STATES TRAINING_TYPES display_gain lru_cache math raw_gain replace "
            "soft_gaps "
        ),
        """
_number (value)
_stats (values)
_mapping (values)
add_gains (values, gains)
revalue_gain (state, goal, current, gains, period, context, remaining_budget)
_complete (layout)
_historical (layout, state)
_stable_historical (layout, state)
_held_skill_adjustment (state, goal, current, gains, period)
compare_stateful_routes (state, goal, *, calendar, cases, opportunity_layouts, context, consumed_gains, historical_layout_count, before_energy, after_energy, capacity, cost, reserve, automatic_after, charge_factors, rest_percent, terminal_weight, outings, held, held_available, held_numeric_value, held_gains, consumed_outing, consumed_held_ss, held_fan_values, energy_key, legacy_solve, discount=0.95, held_numeric_value_after=None, ss_cycles=(), cycle_before_states=(), cycle_after_states=())
""",
    ),
    "core.auto_trainer.race_scheduler": (
        (
            "CareerGoal CareerGoalLedger CareerGoalLedgerError CareerGoalLedgerStore Literal Mapping "
            "MappingProxyType Path RaceCalendar RaceCalendarEntry RacePlan _SHA256_RE annotations dataclass "
            "hashlib json math re "
        ),
        """
RaceSchedulerError class exception
RaceEligibilityEvidence class (race_id: 'str', aptitude_ok: 'bool | None', condition_ok: 'bool | None', consecutive_race_ok: 'bool | None', evidence_sha256: 'str') -> None
RaceEligibilityEvidence.__post_init__ (self) -> 'None'
RaceEligibilityEvidence.formally_eligible property (self) -> 'bool'
RaceEligibilityEvidence.to_dict (self) -> 'dict[str, object]'
CountRaceEligibilityEvidence class (run_session_id: 'str', calendar_turn: 'int', race_id: 'str', source_path: 'str', source_frame_sha256: 'str', aptitude_ok: 'bool | None', condition_ok: 'bool | None', consecutive_race_ok: 'bool | None', entry_conditions_met: 'bool | None', evidence: 'Mapping[str, object]') -> None
CountRaceEligibilityEvidence.__post_init__ (self) -> 'None'
CountRaceEligibilityEvidence.formally_eligible property (self) -> 'bool'
CountRaceEligibilityEvidence.to_dict (self) -> 'dict[str, object]'
RaceSchedulingState class (current_turn: 'int', observed_runner_turn: 'int', fan_count: 'int | None', eligibility_by_race_id: 'Mapping[str, RaceEligibilityEvidence]') -> None
RaceSchedulingState.__post_init__ (self) -> 'None'
CandidateAction class (action_id: 'str', action_kind: "Literal['enter_race', 'defer_to_local_policy', 'stop']", race_id: 'str | None', priority: "Literal['hard', 'must', 'prefer', 'none']", source_goal_ids: 'tuple[str, ...]', reasons: 'tuple[str, ...]', evidence_sha256: 'str') -> None
RaceScheduleDecision class (candidates: 'tuple[CandidateAction, ...]', required_remaining: 'Mapping[str, int]', verified_opportunity_race_ids: 'Mapping[str, tuple[str, ...]]', status: 'str', packet_sha256: 'str') -> None
CountRaceReservationPlan class (reservation: 'Mapping[str, object]', decision: 'RaceScheduleDecision') -> None
CountRaceReservationPlan.__post_init__ (self) -> 'None'
CountRaceReservationPlan.reservation_dict (self) -> 'dict[str, object]'
CountRaceReservationPlan.to_dict (self) -> 'dict[str, object]'
OpportunityConstrainedRaceScheduler class ()
OpportunityConstrainedRaceScheduler.get_schedule_candidates (self, *, career_state: 'RaceSchedulingState', ledger: 'CareerGoalLedger', calendar: 'RaceCalendar', race_plan: 'RacePlan', scenario_mandatory: 'tuple[str, ...]') -> 'RaceScheduleDecision'
build_count_race_reservation (*, ledger: 'CareerGoalLedger', calendar: 'RaceCalendar', main_anchor: 'Mapping[str, object]', main_source_path: 'str | Path', observed_runner_turn: 'int', eligibility: 'CountRaceEligibilityEvidence') -> 'CountRaceReservationPlan'
race_schedule_decision_to_dict (decision: 'RaceScheduleDecision') -> 'dict[str, object]'
_entry_is_formally_eligible (entry: 'RaceCalendarEntry', state: 'RaceSchedulingState') -> 'bool'
_goal_matches_race (goal: 'CareerGoal', entry: 'RaceCalendarEntry') -> 'bool'
_candidate (*, input_sha: 'str', action_kind: "Literal['enter_race', 'defer_to_local_policy', 'stop']", race_id: 'str | None', priority: "Literal['hard', 'must', 'prefer', 'none']", source_goal_ids: 'tuple[str, ...]', reasons: 'tuple[str, ...]') -> 'CandidateAction'
_decision (*, candidates: 'tuple[CandidateAction, ...]', required_remaining: 'Mapping[str, int]', opportunities: 'Mapping[str, tuple[str, ...]]', status: 'str', input_sha: 'str') -> 'RaceScheduleDecision'
_input_packet (*, career_state: 'RaceSchedulingState', ledger: 'CareerGoalLedger', calendar: 'RaceCalendar', race_plan: 'RacePlan', scenario_mandatory: 'tuple[str, ...]', required_remaining: 'Mapping[str, int]', opportunities: 'Mapping[str, tuple[str, ...]]') -> 'dict[str, object]'
_calendar_identity (calendar: 'RaceCalendar') -> 'dict[str, object]'
_plan_identity (plan: 'RacePlan') -> 'dict[str, object]'
_verified_source_file (value: 'str | Path', expected_sha256: 'str', reason: 'str') -> 'Path'
_freeze_json (value: 'object') -> 'object'
_thaw_json (value: 'object') -> 'object'
_canonical_sha (value: 'object') -> 'str'
_require_text (value: 'object', reason: 'str') -> 'None'
_require_sha (value: 'object', reason: 'str') -> 'None'
""",
    ),
}

# The exception-only edits span nine additional modules. Freeze their full signatures
# compactly, including property accessors, class constructors and private methods.
RUNTIME_CONTRACTS = {
    "core.auto_trainer.structured_advisor_runtime": (
        (
            "BinaryIO Callable Literal Mapping MappingProxyType Path Protocol StructuredAdvisorError StructuredAdvisorRequest "
            "StructuredAdvisorResolution TurnDecisionPacket _CLASSIFIED_COMMAND_FAILURE_PREFIX _CLASSIFIED_UNAVAILABLE_PREFIX "
            "_FIXED_BASE_URL _SAFE_AUDIT_OPTIONAL_KEYS _SAFE_AUDIT_REQUIRED_KEYS _SAFE_CLASSIFIED_FAILURE_SUFFIXES "
            "_SAFE_CLI_ERROR_KEYS _SAFE_GATEWAY_ERROR_CODES _SAFE_MODEL_PATTERN _SAFE_PROVIDER_CONTENT_KINDS _SHA_PATTERN "
            "_SYSTEM_ENV_KEYS annotations build_structured_advisor_request dataclass hashlib json os re "
            "resolve_structured_advisor_response subprocess threading "
        ),
        (
            "StructuredAdvisorClient StructuredAdvisorClient.request_advice _AdvisorSecret _AdvisorSecret.__init__ "
            "_AdvisorSecret.__repr__ _AdvisorSecret.reveal build_restricted_advisor_environment "
            "CommandStructuredAdvisorClient CommandStructuredAdvisorClient.__init__ "
            "CommandStructuredAdvisorClient.credential_present CommandStructuredAdvisorClient.request_advice "
            "_read_bounded_pipe _run_bounded_command _classify_safe_advisor_stderr _classified_unavailable_reason "
            "StructuredAdvisorAudit StructuredAdvisorAudit.__post_init__ StructuredAdvisorAudit.to_dict "
            "StructuredAdvisorOutcome StructuredAdvisorOutcome.selected_action_id StructuredAdvisorRuntime "
            "StructuredAdvisorRuntime.__init__ StructuredAdvisorRuntime.evaluate _build_audit _canonical_sha _require_sha "
        ),
        "117120f794d692b8f05a0da60459c0d1b37fc08251d9fd01714f1bafad63fc2c",
    ),
    "core.auto_trainer.controlled_process": (
        "Listener Path Reobserve RunStopped ctypes current json os secrets subprocess threading time wintypes ",
        (
            "_process_cpu_seconds _kill_process_tree _decode_stream _persist_stream_logs _write_hang_diagnostics "
            "ChildControlServer ChildControlServer.__init__ ChildControlServer.environment ChildControlServer._serve "
            "ChildControlServer._client ChildControlServer.close run_controlled_process "
        ),
        "2f6f398d894b3d223e3e02467e3312b0b1a5ba65ed5cfd3b6e1c1ac3e4d17632",
    ),
    "core.auto_trainer.dashboard_control": (
        (
            "Any Callable CheckpointDecision ControlAction ControlBoundary Literal Mapping Path Protocol RunnerFactory "
            "RunnerOutcome _ACTIVE_RUNNER_STATES annotations ctypes dataclass hashlib json metadata_target "
            "note_metadata_failure os permission_retry safe_metadata_failure secrets sys threading time traceback "
        ),
        (
            "ControlProfile RunnerControlPort RunnerControlPort.run_id RunnerControlPort.session_id "
            "RunnerControlPort.heartbeat RunnerControlPort.checkpoint RunnerControlPort.finish ControlStateError "
            "ControlStateError.__init__ _BoundRunnerPort _BoundRunnerPort.__init__ _BoundRunnerPort.heartbeat "
            "_BoundRunnerPort.heartbeat_failed _BoundRunnerPort.attach_runtime _BoundRunnerPort.runtime_state "
            "_BoundRunnerPort.checkpoint _BoundRunnerPort.finish _canonical _pid_alive DashboardControlService "
            "DashboardControlService.__init__ DashboardControlService._recover_stale_lock_if_dead "
            "DashboardControlService.token DashboardControlService.recover_detached_runner DashboardControlService.snapshot "
            "DashboardControlService.submit DashboardControlService.request_result DashboardControlService.runner_port "
            "DashboardControlService._validate_request DashboardControlService._submit_start "
            "DashboardControlService._submit_control DashboardControlService._attach_runtime "
            "DashboardControlService._runtime_state DashboardControlService._run_factory "
            "DashboardControlService._runner_heartbeat DashboardControlService._runner_heartbeat_failed "
            "DashboardControlService._runner_checkpoint DashboardControlService._runner_finish "
            "DashboardControlService._transition_from_runner DashboardControlService._require_runner "
            "DashboardControlService._expire_heartbeat_if_needed DashboardControlService._acquire_runner_lock "
            "DashboardControlService._release_runner_lock DashboardControlService._persist_state "
            "DashboardControlService._persist_checkpoint_state DashboardControlService._record_audit "
            "DashboardControlService.close DashboardControlService._read_json DashboardControlService._write_json "
        ),
        "d570a1134796b921985fcc9b92f50b6bec1773d1d3c98ca1b856da4075568a02",
    ),
    "core.auto_trainer.runner_error_diagnostics": (
        (
            "Path SCHEMA_VERSION _INLINE_SECRET _SENSITIVE_KEY _TOKENS _USER_HOME_PATH _io annotations datetime json os re "
            "sys timezone traceback uuid "
        ),
        (
            "redact_text _short_location _primary_frame _atomic_write_json build_runner_error_payload record_runner_error "
            "load_runner_error "
        ),
        "78be2165991bbc6a3e41962c52f1e067a339178d64a77df98c64c93b987f9c65",
    ),
    "core.auto_trainer.cut_stop_diagnostic": (
        (
            "FOLDER MAX_IMAGE_BYTES MAX_RECENT_AGE_SECONDS Path base64 cv2 datetime hashlib json math np re subprocess time "
            "timezone "
        ),
        (
            "preview_jpeg _folder _decode _recent_metadata remember_recent_game_frame _recent_frame _consume_recent "
            "forget_recent_game_frame _capture_error _capture _saved_game_frame save_stop_diagnostic _pick_newer_saved_frame "
            "_skill_worker_saved_frame _ordinary_saved_frame save_ordinary_stop_diagnostic save_outing_failure_diagnostic "
            "read_stop_diagnostic feedback_image "
        ),
        "3a47a8a5a3fb9144e38a6b665707e941462b64e14684679e16736f8900323840",
    ),
    "core.auto_trainer.condition_tracker_store": (
        (
            "ConditionProbeReason ConditionStatus ConditionTracker Path STATE_KEYS STATE_SCHEMA_VERSION Sequence annotations "
            "dataclass hashlib json os tempfile "
        ),
        (
            "ConditionTrackerLoadResult ConditionTrackerStore ConditionTrackerStore.__init__ ConditionTrackerStore.load "
            "ConditionTrackerStore.save _load_condition_tracker_state _encode_condition_tracker_state "
            "_atomic_replace_verified _recovery _decode_reasons _validate_reasons _require_run_id _require_turn "
            "_require_audit_interval _fsync_parent_directory _reject_duplicate_json_members _reject_nonstandard_json_constant "
        ),
        "9f381b1152349c69a956de7e35d3213d994586829a663cfe31898cd45db8f215",
    ),
    "core.adb": (
        (
            "ADB_HOST ADB_PATH ADB_PORT Any CAPTURE_FAILURE_SCHEMA ContextVar CoordinateConfig CoordinateScaler "
            "DEFAULT_REFERENCE_SIZE SWIPE_DELAY TAP_DELAY _CAPTURE_BACKENDS _CAPTURE_ERRORS _CAPTURE_REASONS _CAPTURE_STAGES "
            "_PRE_SHELL_TRANSPORT_ERROR_PATTERNS _capture_listener _capture_listener_depth annotations capture_checkpoint "
            "controlled_sleep for_device guarded_input io_path math os re read_image_compat struct subprocess tempfile "
            "threading time wraps "
        ),
        (
            "_is_pre_shell_transport_disconnect bind_capture_listener reset_capture_listener safe_capture_failure "
            "capture_failure _capture_exceptions ADB ADB.__init__ ADB._capture_failed ADB._capture_succeeded "
            "ADB._begin_capture ADB._capture_run ADB._save_capture ADB._diagnostic_capture_backend "
            "ADB._native_fallback_diagnostic ADB.supports_in_memory_capture ADB.capture_backend_name ADB.capture_diagnostics "
            "ADB._capture_display_dimensions ADB.close ADB.__del__ ADB.save_frame ADB._read_portable_native_frame "
            "ADB._reconnect_transport ADB._run ADB.connect ADB.disconnect ADB.is_connected ADB.screenshot "
            "ADB.screenshot_exec_out ADB.read_frame ADB._read_compatible_adb_frame ADB._read_raw_frame ADB._read_png_frame "
            "ADB.open_raw_frame_stream ADB.get_screen_size ADB._current_screen_size ADB.scale_point ADB.tap ADB.tap_no_wait "
            "ADB.swipe ADB.long_press ADB.key_event ADB.back ADB.home ADB.swipe_skill_overlap resolve_screen_size "
            "RawScreencapStream RawScreencapStream.__init__ RawScreencapStream.start RawScreencapStream._read_exact "
            "RawScreencapStream._read_frames RawScreencapStream.screenshot RawScreencapStream.close "
        ),
        "ec767e8b9b331e4dfea7b3165dfe7f1d152f26a9d50a13e19022d10089b023d3",
    ),
    "desktop.adb_probe": (
        (
            "Any Callable DEFAULT_ADB_ENDPOINT Path _KNOWN_MUMU_ADB_PATH _PNG_MAGIC _public_endpoint annotations hashlib re "
            "shutil subprocess tempfile uuid "
        ),
        (
            "AdbProbe AdbProbe.__init__ AdbProbe.run AdbProbe._resolve_adb_path AdbProbe._validate_endpoint "
            "AdbProbe._run_command AdbProbe._run_subprocess AdbProbe._stopped AdbProbe._decode AdbProbe._as_bytes "
        ),
        "cb53483c8d5d04914fd798f183ffc009acb321a6c80f1266f398f05b6af1ec35",
    ),
    "desktop.mfa_racing_carnival": (
        "Journal Path atomic_write json normalize_options ",
        "validate_options _source_has_pending_mutation active_source _execute_operation execute classify ",
        "ddc97cf053cc42685b5c22362bc7602fa263ffb95d5deb423f9f96bd4bcc1211",
    ),
}


@pytest.mark.parametrize("name", [*CONTRACTS, *RUNTIME_CONTRACTS])
def test_original_module_contract(name, monkeypatch):
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
    with backend_imports(DESKTOP if name.startswith("desktop.") else PACER):
        module = importlib.import_module(name)
        if name in CONTRACTS:
            bindings, rows = CONTRACTS[name]
            for row in rows.strip().splitlines():
                symbol, expected = row.split(" ", 1)
                assert _signature(module, symbol) == expected, symbol
        else:
            bindings, symbols, digest = RUNTIME_CONTRACTS[name]
            observed = "\n".join(f"{s} {_signature(module, s)}" for s in symbols.split())
            assert sha256(observed.encode()).hexdigest() == digest, observed
        assert not (set(bindings.split()) - vars(module).keys())


def test_no_silent_handlers():
    paths = {(DESKTOP / "desktop") / p for p in ("adb_probe.py", "mfa_racing_carnival.py")}
    paths.update(PACER / "bridges/skills/backend/desktop" / p.name for p in tuple(paths))
    paths.update((DESKTOP / "desktop").rglob("*.py"))
    paths.update(PACER / (name.replace(".", "/") + ".py")
                 for name in RUNTIME_CONTRACTS if name.startswith("core."))
    for path in paths:
        tree = ast.parse(path.read_bytes())
        assert not [n.lineno for n in ast.walk(tree) if isinstance(n, ast.ExceptHandler)
                    and all(isinstance(stmt, ast.Pass) for stmt in n.body)], path


@dataclass
class _TrainingTab:
    accepted: bool = True
    selected_tab: str = "speed"


@pytest.mark.parametrize("confirm_close", [True, False])
def test_information_scan_receipts(tmp_path, monkeypatch, confirm_close):
    with backend_imports(PACER):
        from core.auto_trainer import larc_ss_information_probe as mod

        adb = Mock(spec=["connect", "screenshot", "swipe"])
        safety, roster, route = Mock(), Mock(), Mock()
        image = np.zeros((1280, 720, 3), dtype=np.uint8)
        encoded = mod.cv2.imencode(".png", image)[1].tobytes()

        def capture(filename):
            Path(filename).write_bytes(encoded)
            return image

        adb.screenshot.side_effect = capture
        adb.swipe.return_value = True
        safety.analyze.return_value = SimpleNamespace(source_image_sha256=sha256(encoded).hexdigest(),
                                                      text_source="fixture", text_status="ok", dangerous=False)
        probe = mod.LarcSSInformationProbe(adb=adb, safety_analyzer=safety, sleep_fn=lambda _: None)
        probe.prechecker = Mock()
        probe.prechecker.check.return_value = _TrainingTab()
        probe.gate = Mock()
        probe.gate.evaluate.return_value = SimpleNamespace(allowed=True, to_dict=lambda: {"allowed": True})
        roster.observe_information.side_effect = lambda frame, result, source: result
        monkeypatch.setattr(mod.RouteTransitionSession, "load", Mock(return_value=route))
        taps = Mock(side_effect=[True, confirm_close])
        monkeypatch.setattr(mod, "tap_without_settle", taps)
        info = {"page_verified": True, "close": [2, 3], "information": {"status": "accepted"}}
        nav = [{"page_verified": False, "open": [3, 2]}, dict(info, scroll={"at_top": True, "at_bottom": False}),
               dict(info, scroll={"at_top": False, "at_bottom": True})]
        monkeypatch.setattr(mod, "read_navigation", Mock(side_effect=nav))
        args = dict(run_session_id="probe9", turn_index=3, roster=roster, roster_path=tmp_path / "roster",
                    transition_session_path=tmp_path / "route", output_dir=tmp_path / "scan",
                    confirm_token=mod.PROBE_CONFIRM_TOKEN)
        assert probe.run(**args, execute=False)["reason"] == "execution_gate_required"
        assert not args["output_dir"].exists()
        result = probe.run(**args, execute=True)
        assert result == json.loads((args["output_dir"] / "report.json").read_text("utf8"))
        assert [s["decision"]["reason"].split(".")[-1] for s in result["steps"]] == ["open", "scroll_down", "close"]
        assert [s["input_performed"] for s in result["steps"]] == [True, True, confirm_close]
        assert result["returned_to_training"] and result["turn_consumed"] is False
        assert taps.call_count == 2 and adb.swipe.call_count == 1
        assert roster.observe_information.call_count == (2 if confirm_close else 0)
        assert roster.mark_information_scan_complete.call_count == int(confirm_close)
        assert result["reason"] == ("returned_after_collection" if confirm_close else "input_not_confirmed")
        if not confirm_close:
            assert result["failure_stage"] == "close"
            assert result["failure_cleanup"]["status"] == "returned_to_training"
        roster.save.assert_called_once_with(args["roster_path"])


@pytest.mark.parametrize("training_score,kind,expected", [
    (1, "SSS", "ss_value_preferred"), (10000, "SSS", "training_value_preferred"),
    (1, "SS", "ss_victory_unverified"),
])
def test_choice_compares_the_incumbent(monkeypatch, training_score, kind, expected):
    with backend_imports(PACER):
        from core.auto_trainer import larc_ss_choice as choice
        from core.auto_trainer.config import UGParentGoal
        from core.auto_trainer.state import TrainingTurnState

        goal = replace(UGParentGoal.default(), scenario="larc")
        stats = dict.fromkeys(choice.STAT_KEYS, 200)
        state = TrainingTurnState("training_menu", 7, 60, stats, {"scenario": "larc"})
        row = {"action_id": "train:speed", "training_type": "speed", "score": training_score}
        local = SimpleNamespace(action="train", target="speed", reason="fixture", risk_flags=[], scored_candidates=[row])
        strategy = Mock()
        strategy.evaluate.return_value = local
        strategy.validation_stop.return_value = None
        monkeypatch.setattr(choice, "LarcOpeningStrategy", Mock(return_value=strategy))
        preview = {"stage": "preview", "status": "accepted", "ready_count": 5, "kind": kind,
                   "stats_gain": dict.fromkeys(choice.STAT_KEYS, 10)}
        assert choice.choose_larc_ss(state, goal, preview, ss_executions=0, preflight_only=True)["status"] == "eligible"
        result = choice.choose_larc_ss(state, goal, preview, ss_executions=0)
        assert result["reason"] == expected and result["training_score"] == training_score
        assert result["selected"] == (expected == "ss_value_preferred")
        if kind == "SSS":
            assert result["score"] == 83.117
            assert result["planning"]["ss_victory"]["basis"] == "sss_scenario_rule"
        else:
            assert result["score"] is None and "ss_win_guarantee" in result["unknown_fields"]


@pytest.mark.parametrize("cycle_enabled", [True, False])
def test_stateful_route_branches_and_budget(monkeypatch, cycle_enabled):
    with backend_imports(PACER):
        from core.auto_trainer import larc_stateful_routes as routes
        from core.auto_trainer.config import UGParentGoal
        from core.auto_trainer.state import TrainingTurnState

        goal = replace(UGParentGoal.default(), scenario="larc", larc_policy={"variant": "baseline"} if cycle_enabled else {})
        stats = dict.fromkeys((*routes.TRAINING_TYPES, "skill_pt"), 100)
        state = TrainingTurnState("training_menu", 7, 60, stats, {"scenario": "larc"})
        layout = [dict(tab=tab, gains={tab: 20 if tab == "speed" else 1, "skill_pt": 2}, cost=10,
                       wisdom_recovery_percent=5, forecast_metadata={"source_turn_index": 6})
                  for tab in routes.TRAINING_TYPES]
        cycle = Mock()
        cycle.available.return_value = False
        cycle.advance.side_effect = lambda cells, *args, **kwargs: cells
        monkeypatch.setattr(routes, "revalue_gain", lambda state, goal, current, gains, *rest: sum(gains.values()))
        legacy = Mock(return_value=(0, ()))
        kwargs = dict(calendar=[{"kind": "domestic"}], cases=[{"name": "sample", "weight": 1}],
                      opportunity_layouts=[layout], context={"utility": True, "attributes": stats},
                      consumed_gains={"speed": 4}, historical_layout_count=1, before_energy=60, after_energy=50,
                      capacity=100, cost=10, reserve=0, automatic_after=[0], charge_factors=[1],
                      rest_percent=[(20, 1)], terminal_weight=0, outings=(), held={}, held_available=False,
                      held_numeric_value=0, held_gains={}, consumed_outing=False, consumed_held_ss=False,
                      held_fan_values=(), energy_key=lambda energy, ss: energy, legacy_solve=legacy,
                      ss_cycles=(cycle,) if cycle_enabled else ())
        result = routes.compare_stateful_routes(state, goal, **kwargs)
        assert result["status"] == "applied"
        assert result["future_value_before"] == result["future_value_after"] == 22
        assert result["future_route_before"] == result["future_route_after"] == ["train:speed"]
        assert result["after_current_action_stats"]["speed"] == 104
        assert result["branches"][0]["stat_trace_after"][0]["stats_after"]["speed"] == 124
        assert result["evaluated_states"] == (28 if cycle_enabled else 14)
        if cycle_enabled:
            unresolved = routes.compare_stateful_routes(state, goal, **{**kwargs, "consumed_gains": None})
            assert unresolved["branches"][0]["after_stateful_fallback"] == "current_action_gains_unknown"
            assert unresolved["future_value_before"] == 22
            assert unresolved["future_value_after"] == 0
        monkeypatch.setattr(routes, "MAX_STATES", 1)
        limited = routes.compare_stateful_routes(state, goal, **kwargs)
        assert (limited["reason"], limited["evaluated_states"]) == ("bounded_state_budget_exceeded", 2)


def _schedule_inputs(mod, mandatory):
    from core.auto_trainer.race_calendar import CareerTime
    from core.auto_trainer.race_plan import RacePlanDirective

    race = "race.sample"
    entry = mod.RaceCalendarEntry("v1", race, "sample", {}, CareerTime("junior", 1, 1, "first", 1),
                                  "G1", "turf", 1600, "mile", "left", "venue", {"fan_count": 20},
                                  "verified", (), "a" * 64)
    calendar = mod.RaceCalendar("v1", "fixture", "2026-01-01", "b" * 64, (entry,))
    directive = RacePlanDirective(race, "avoid_run", 1, "user", True, None)
    plan = mod.RacePlan("race_plan.v1", "plan", 0, False, (directive,))
    ledger = mod.CareerGoalLedger.empty("sample")
    evidence = mod.RaceEligibilityEvidence(race, True, True, True, "c" * 64)
    state = mod.RaceSchedulingState(1, 1, 20, {race: evidence})
    return dict(ledger=ledger, career_state=state, calendar=calendar, race_plan=plan,
                scenario_mandatory=(race,) if mandatory else ())


@pytest.mark.parametrize("mandatory", [True, False])
def test_scheduler_packet_and_eligibility(mandatory):
    with backend_imports(PACER):
        from core.auto_trainer import race_scheduler as mod
        args = _schedule_inputs(mod, mandatory)
        state = args["career_state"]
        race = "race.sample"
        decide = mod.OpportunityConstrainedRaceScheduler().get_schedule_candidates
        with backend_imports(PACER):  # Keep the originating scheduler and evidence types bound.
            result = mod.race_schedule_decision_to_dict(decide(**args))
        assert result["status"] == ("must_race_candidate" if mandatory else "no_active_goal")
        assert result["packet_sha256"] == (
            "543d20a2e0e84fa944c54ad3ac62823980b531782df68265bf2ff6bd1706b9af" if mandatory
            else "193eb26d5051d74253616eebcf744ba3caf2910b453b3dc78b12e1953a26ed71")
        assert result["candidates"][0]["reasons"] == (
            ["scenario_mandatory", "user_avoid_overridden_by_scenario_mandatory"] if mandatory
            else ["local_policy_retains_primary_action_choice"])
        assert decide(**{**args, "career_state": replace(state, fan_count=19)}).status == "no_active_goal"
        with pytest.raises(mod.RaceSchedulerError, match="scenario_mandatory_invalid"):
            decide(**{**args, "scenario_mandatory": (race, race)})


def test_scheduler_count_goal_windows(monkeypatch):
    with backend_imports(PACER):
        from core.auto_trainer import race_scheduler as mod

        args = _schedule_inputs(mod, False)
        ledger = args["ledger"]
        goal = mod.CareerGoal("g", "graded_race_rank_count", "G1", 1, 1, 0, 1, "active", "d" * 64, ())
        verify = Mock()
        monkeypatch.setattr(mod.CareerGoalLedgerStore, "verify_hash_chain", verify)
        decide = mod.OpportunityConstrainedRaceScheduler().get_schedule_candidates

        def schedule(**changes):
            return decide(**{**args, "ledger": replace(ledger, goals=(replace(goal, **changes),))})

        hard = schedule()
        assert hard.status == "hard_race_candidate" and hard.required_remaining == {"g": 1}
        assert hard.candidates[0].reasons == ("career_goal_force_window", "user_avoid_overridden_by_career_hard_goal")
        assert schedule(required_count=2).status == "career_goal_schedule_unfulfillable"
        with pytest.raises(mod.RaceSchedulerError, match="count_goal_eligibility_required"):
            schedule(progress_basis="verified_lower_bound")
        lower = schedule(progress_basis="verified_lower_bound", completed_count=1)
        assert lower.required_remaining == {} and lower.candidates[0].reasons == ("count_goal_requirement_verified_waiting_system",)
        assert verify.call_count == 4


def test_core_cleanup_diagnostics_preserve_fallbacks(monkeypatch, caplog, tmp_path):
    import io
    import threading

    caplog.set_level(logging.DEBUG)
    with backend_imports(PACER):
        from core import adb
        from core.auto_trainer import structured_advisor_runtime as advisor, runner_error_diagnostics as diagnostics

        error = OSError("private-diagnostic-detail")
        process = Mock()
        process.kill.side_effect = error
        overflow = threading.Event()
        chunks = []
        advisor._read_bounded_pipe(io.BytesIO(b"12"), limit=1, chunks=chunks, overflow=overflow, process=process)
        assert overflow.is_set() and chunks == []
        device = Mock()
        device.get_screen_size.side_effect = [None, (720, 1280)]
        device.connect.side_effect = error
        assert adb.resolve_screen_size(device, retry_delay=0) == (720, 1280)
        monkeypatch.setattr(diagnostics, "_atomic_write_json", Mock(side_effect=error))
        payload = diagnostics.record_runner_error(tmp_path, ValueError("primary"), control_state_dir=tmp_path)
        assert payload["error_message"] == "primary"
        assert all(any(message in record.message for record in caplog.records) for message in
                   ("advisor after output limit", "Reconnect failed", "run-specific runner diagnostic", "last runner diagnostic"))
        assert "private-diagnostic-detail" not in caplog.text


def test_best_effort_cleanup_still_finishes(monkeypatch, caplog, tmp_path):
    caplog.set_level(logging.DEBUG)
    error = OSError("private-diagnostic-detail")
    with backend_imports(PACER):
        from core.auto_trainer import condition_tracker_store, controlled_process, cut_stop_diagnostic, dashboard_control

        child = Mock()
        child.poll.return_value = None
        child.terminate.side_effect = child.kill.side_effect = error
        monkeypatch.setattr(controlled_process.subprocess, "run", Mock(side_effect=error))
        controlled_process._kill_process_tree(child)
        child.kill.assert_called_once()
        with monkeypatch.context() as patch:
            patch.setattr(condition_tracker_store.os, "open", lambda *_: 123)
            patch.setattr(condition_tracker_store.os, "fsync", Mock(side_effect=error))
            close = Mock(side_effect=error)
            patch.setattr(condition_tracker_store.os, "close", close)
            condition_tracker_store._fsync_parent_directory(tmp_path)
            close.assert_called_once_with(123)
        with monkeypatch.context() as patch:
            patch.setattr(dashboard_control.os, "chmod", Mock(side_effect=error))
            path = tmp_path / "control_state.json"
            dashboard_control.DashboardControlService._write_json(path, {"state": "stopped"})
            assert json.loads(path.read_text("utf8")) == {"state": "stopped"}
        monkeypatch.setattr(cut_stop_diagnostic, "_folder", lambda run: (tmp_path, tmp_path))
        monkeypatch.setattr(cut_stop_diagnostic, "_consume_recent", Mock(side_effect=error))
        report = cut_stop_diagnostic.save_stop_diagnostic(tmp_path, None, "original-stop", saved_only=True)
        assert report["reason"] == "original-stop" and report["status"] == "unavailable"
        assert all(message in caplog.text for message in (
            "kill remaining skill process", "sync condition state", "close condition state",
            "restrict permissions", "clear recent stop frame"))
        assert "private-diagnostic-detail" not in caplog.text


def test_desktop_optional_lookups_preserve_primary_failure(tmp_path, monkeypatch, caplog):
    caplog.set_level(logging.DEBUG)
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
    with backend_imports(DESKTOP):
        from desktop import adb_probe, mfa_racing_carnival as racing, mfa_racing_carnival_public as scope

        monkeypatch.setitem(sys.modules, "config.settings", None)
        monkeypatch.setattr(adb_probe.shutil, "which", lambda value: None)
        assert adb_probe.AdbProbe(output_dir=tmp_path)._resolve_adb_path() is None
        failure = ValueError("original_carnival_error")
        failure.journal_path = str(tmp_path / "missing-ledger")
        monkeypatch.setattr(scope, "execution_scope", Mock(side_effect=failure))
        result = racing._execute_operation({}, endpoint="127.0.0.1:65535", adb_path="", output=tmp_path,
                                           emit=Mock(), stop=SimpleNamespace(is_set=lambda: False))
        assert result["reason"] == str(failure) and result["pending"] and result["state_path"] is None
        assert "Optional ADB setting unavailable" in caplog.text
        assert "previous Racing Carnival state reference" in caplog.text
