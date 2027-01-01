"""Wave 9-D script contracts and offline regression cases."""
import importlib
import inspect
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


BACKEND = Path(__file__).resolve().parents[1] / "pacer/backend"


# Snapshots from 4cc8bf6. Include private helpers imported by sibling scripts.
SIGNATURES = {
    "capture_ug_parent_live_tabs": """
        _observation_precheck_result (result, *, scenario)
        _stable_capture_readers (scenario, gain_reader, participant_reader)
        _main_menu_entry_check (png_bytes, image, *, scenario)
        _publish_initial_precheck_attempts (*, precheck_path: 'Path', raw_dir: 'Path', selected_tab: 'str') -> 'list[Path]'
        _wait_for_stable_capture (*, adb, final_path: 'Path', verify, sleep_seconds: 'float', allowed_selected: 'set[str]', reject_conflicting_accepted_selected: 'bool' = False, tolerate_conflicting_trailing_selected: 'str | set[str] | None' = None, max_attempts: 'int' = 5, gain_stability_roi: 'tuple[int, int, int, int] | None' = None, gain_reader=None, participant_reader=None, capture_image=None) -> 'tuple[Path, object]'
        _larc_participant_signature (evidence) -> 'tuple | None'
        _verified_larc_gain_rows (path: 'Path', reader) -> 'tuple | None'
        _larc_gain_rows_from_image (image, reader) -> 'tuple | None'
        _selected_larc_tab_fast (image) -> 'str | None'
        _wait_for_native_capture (*, frame_stream, final_path: 'Path', verify, allowed_selected: 'set[str]', gain_reader, participant_reader, reject_conflicting_accepted_selected=False, timeout_seconds: 'float' = 4.0) -> 'tuple[Path, object]'
        parse_args (argv: 'list[str] | None' = None) -> 'argparse.Namespace'
        _refresh_sources (args, state_context)
        _transition_source (path: 'Path') -> 'str'
        _transition_preflight (session: 'RouteTransitionSession', *, source_path: 'Path', observed_state: 'str', action_id: 'str', coordinate_name: 'str', events: 'list[dict[str, object]]') -> 'str'
        _transition_postcheck (session: 'RouteTransitionSession', *, session_path: 'Path', source_path: 'Path', action_id: 'str', coordinate_name: 'str', source_sha: 'str', events: 'list[dict[str, object]]') -> 'None'
        _transition_persist_pending (session: 'RouteTransitionSession', *, session_path: 'Path', action_id: 'str', coordinate_name: 'str', events: 'list[dict[str, object]]') -> 'None'
        main (argv: 'list[str] | None' = None) -> 'int'
        _normalized_capture_size (scenario, transport)
        _AdbPngFrames (adb)
        _AdbPngFrames.__init__ (self, adb)
        _AdbPngFrames.read_image (self, *, deadline=None)
        _AdbPngFrames.screenshot (self, path)
        _AdbPngFrames.save_image (path, image)
        _AdbPngFrames.close (self)
        _dry_run_plan (args: 'argparse.Namespace') -> 'dict[str, object]'
        _diagnostic_screenshots (output_root: 'Path') -> 'list[str]'
    """,
    "career_workflow_runtime": """
        read (path)
        sieve_source_matches (source, run_root, turn)
        authorized_sieve_failure (store, run_root, report)
        authorized_continuation_restart (store, run_root, report)
        authorized_mei_unlock_restart (store, run_root, report)
        authorized_training_failure_restart (store, run_root, report)
        screening_node (store)
        screening_due (point, provider, data)
        screening_terminal (store, report)
        checkpoint_restart_record (store, run_root)
        screening_signature (value)
        _file_sha256 (path: pathlib.Path | str) -> str
        _checkpoint_signatures (document, point)
        _matches_checkpoint_signatures (record, store_document, disk_document, point)
        checkpoint_restart_permission (store, run_root)
        prepare_checkpoint_restart (session, run_root, report)
        checkpoint_restart_started (session, run_root)
        checkpoint_restart_finished (session, run_root, route)
        WorkflowState (root, document=None, *, endpoint=None, readonly=False)
        WorkflowState.__init__ (self, root, document=None, *, endpoint=None, readonly=False)
        WorkflowState.node (self)
        WorkflowState.save (self)
        WorkflowState.advance_controls (self)
        WorkflowState.choose (self, outcome, *, evidence=None)
        WorkflowState.bind (self, run_root)
        WorkflowState.record_segment (self, report)
        load_for_run (run_root)
        attach_attempt (session, root)
        cut_observed (ctx, result, provider, *, cutoff=False)
        _facts (ctx, provider)
        checkpoint_due (timing, provider, data)
        apply_policy (ctx, store, node)
        WorkflowRuntime (ctx, store, *, inspect=None, notify=None)
        WorkflowRuntime.__init__ (self, ctx, store, *, inspect=None, notify=None)
        WorkflowRuntime._cycle_continuation_runtime (self)
        WorkflowRuntime.sieve_checkpoint_due (self, checkpoint)
        WorkflowRuntime.before_ss_sieve (self, checkpoint, evidence)
        WorkflowRuntime.observe_report (self, report)
        WorkflowRuntime.can_continue_junior (self)
        WorkflowRuntime.sync_career_flow (self, period=None)
        WorkflowRuntime._resume_pending (self)
        WorkflowRuntime._screening_home (self, node, source, provider, output)
        WorkflowRuntime.before_home (self, source, provider, output)
        continue_after_cut_report (session, root, report, control, *, career_runner=None)
        run_career (args)
        _run_single_career (args)
        resume_checkpoint_restart (args, report)
        segment_disposition (session, root, report)
        finish_cut_state (session)
    """,
    "larc_cut_standalone_host": """
        configure (path)
        capture_probe (config)
        runtime_capture_info (snapshot, root)
        runtime_race_error (snapshot, root)
        make_host (config)
        self_test ()
        main ()
    """,
    "cut_farming": """
        make_attempt (session, *, template_root=None)
        local_alert (message)
        CutFarmingController (session, *, control=None, career_runner=None, probe=None, restart=None, alert=local_alert, notifier=None, freeze_recovery=None, race_recovery=None, stop_capture=None)
        CutFarmingController.__init__ (self, session, *, control=None, career_runner=None, probe=None, restart=None, alert=local_alert, notifier=None, freeze_recovery=None, race_recovery=None, stop_capture=None)
        CutFarmingController.run (self, *, execute=False, template_root=None, resume=False, take_over_current=False, checkpoint_restart_report=None)
        parse_args (argv=None)
        open_window ()
        run_control_window (controller, *, template_root=None, resume=False)
        main (argv=None)
    """,
    "larc_live_takeover": """
        enabled (args)
        reset_live_contexts (root, endpoint)
        scene_from_decisions (safe, race)
        _capture_error (ctx, device, error, *, stage='capture')
        _remember_game_frame (ctx, source, image)
        observe_current (ctx, output, *, adb=None, persist_route=True)
    """,
    "larc_run_continuity": """
        _phase_min_ordinal (hooks, phase: 'str') -> 'int'
        _valid_stats_snapshot (stats) -> 'dict[str, int] | None'
        _clear_stale_adaptations_for_year1_takeover (hooks, ctx, summary, save_summary, *, phases=None)
        _load_prior_career_fingerprint (hooks, ctx)
        _record_career_fingerprint (hooks, ctx, provider)
        _detect_career_discontinuity (hooks, ctx, provider, prior)
        _reconcile_live_takeover_career_continuity (hooks, ctx, provider, summary, save_summary)
    """,
}


@pytest.mark.parametrize("module_name", SIGNATURES)
def test_original_signatures(module_name):
    with backend_imports(BACKEND):
        module = importlib.import_module(f"scripts.{module_name}")
        for line in SIGNATURES[module_name].strip().splitlines():
            name, expected = line.strip().split(" ", 1)
            obj = module
            for part in name.split("."):
                obj = getattr(obj, part)
            if isinstance(obj, property):
                obj = obj.fget
            actual = re.sub(r"<function (\w+) at 0x[0-9a-fA-F]+>", r"\1", str(inspect.signature(obj)))
            assert actual == expected, name


@pytest.mark.parametrize(("name", "options"), [
    ("larc_autonomous_run", ["--run-root", "--training-records", "--allow-fixed-races"]),
    ("cut_farming", ["--session-root", "--execute", "--control-window"]),
    ("larc_cut_standalone_host", ["--config", "--self-test", "--capture-diagnostics"]),
    ("capture_ug_parent_live_tabs", ["--actual-group-id", "--refresh-tabs", "--capture-transport"]),
])
def test_cli_help_from_unrelated_directory(tmp_path, name, options):
    env = os.environ.copy()
    env.pop("PYTHONPATH", None)
    env["PYTHONUTF8"] = "1"
    result = subprocess.run(
        [sys.executable, str(BACKEND / "scripts" / f"{name}.py"), "--help"],
        cwd=tmp_path, env=env, capture_output=True, encoding="utf-8", timeout=90,
    )
    assert result.returncode == 0, result.stderr
    assert f"usage: {name}.py" in result.stdout
    for option in options:
        assert option in result.stdout


def test_training_failure_restart_persists_receipt_before_summary(tmp_path):
    with backend_imports(BACKEND):
        from scripts.larc_autonomous_run import _training_failure_restart

        session = tmp_path / "session"
        session.mkdir()
        run_id = tmp_path.name
        endpoint = "127.0.0.1:16384"
        binding = {"run_session_id": run_id, "training_failure_restart": {"enabled": True}}
        (session / "ace_cycle_binding.json").write_text(json.dumps(binding), encoding="utf-8")
        evidence = {
            "screen_text": {"normalized_text": "养成优俊少女事件\n保重身体！"},
            "event_option_layout": {"option_count": 2},
            "event_selection": {"choice_index": 1, "last_training_action": {
                "status": "accepted", "run_session_id": run_id, "turn_index": 8, "training_type": "speed",
            }},
        }
        nav = tmp_path / "route.json"
        nav.write_text(json.dumps({"step_reports": [{"result": {
            "tap_performed": True, "decision": {"action": "tap", "evidence": evidence},
        }}]}), encoding="utf-8")
        summary = {"route_reports": [{"path": str(nav)}]}
        period = {"year_index": 1, "month": 6}
        ctx = SimpleNamespace(root=tmp_path, run_id=run_id, progress={"device": endpoint})
        receipt = session / "ace_training_failure.json"
        saved = Mock(side_effect=lambda: json.loads(receipt.read_text(encoding="utf-8")))
        reason = _training_failure_restart(ctx, {"larc_period": {"value": period}}, 9, summary, saved)

        saved.assert_called_once_with()
        assert reason == summary["status"] == summary["stop_reason"] == "training_failure_restart"
        failure = summary["training_failure_event"]
        assert (failure["family"], failure["action_turn"], failure["training_type"]) == ("minor", 8, "speed")
        assert json.loads(receipt.read_text(encoding="utf-8")) == {
            "schema_version": "larc.ace_training_failure.v1", "run_id": run_id,
            "endpoint": endpoint, "turn": 9, "period": period, "failure": failure,
        }


@pytest.mark.parametrize("tap_ok", [True, False])
def test_capture_records_only_confirmed_tab_transitions(tmp_path, monkeypatch, capsys, tap_ok):
    with backend_imports(BACKEND):
        from core import adb
        from scripts import capture_ug_parent_live_tabs as capture

        device = Mock()
        device.connect.return_value = True
        device.get_screen_size.return_value = (720, 1280)
        device.tap.return_value = tap_ok
        device.capture_diagnostics.return_value = {"backend": "offline"}
        monkeypatch.setattr(adb, "ADB", Mock(return_value=device))
        coords = Mock()
        coords.point.side_effect = lambda section, tab: (capture.TRAINING_TYPES.index(tab), 0)
        monkeypatch.setattr(capture, "CoordinateConfig", lambda: coords)
        monkeypatch.setattr(capture, "DefaultTrainingExecutionVerifier", Mock())

        def wait(**kwargs):
            path = kwargs["final_path"]
            tab = "speed" if path.stem == "training_menu" else path.stem
            path.write_bytes(tab.encode())
            return path, SimpleNamespace(accepted=True, selected_tab=tab, evidence={"capture_timing": {"tab": tab}})

        monkeypatch.setattr(capture, "_wait_for_stable_capture", wait)
        package = Mock(return_value={})
        monkeypatch.setattr(capture, "build_live_capture_package", package)
        state = tmp_path / "state.json"
        state.write_text("{}", encoding="utf-8")
        transitions = tmp_path / "transitions.json"
        capture.RouteTransitionSession.new("career").save(transitions)
        code = capture.main([
            "--output-root", str(tmp_path), "--actual-group-id", "group", "--run-session-id", "career",
            "--source-state-key", "state", "--turn-index", "1", "--operator-id", "operator",
            "--state-context-json", str(state), "--transition-session-json", str(transitions),
            "--start-screen", "training-menu", "--capture-transport", "direct-png",
            "--live", "--execute", "--confirm-token", capture.CONFIRM_TOKEN,
        ])
        result = json.loads(capsys.readouterr().out.strip().splitlines()[-1])
        phases = [event["phase"] for event in result["transition_events"]]
        if tap_ok:
            assert code == 0
            assert phases == ["observe"] + ["preflight", "tap_succeeded_pending_persisted", "postcheck"] * 4
            assert [call.args[0] for call in device.tap.call_args_list] == [1, 2, 3, 4]
            assert [row["tab"] for row in result["capture_timings"]] == list(capture.TRAINING_TYPES)
            assert set(package.call_args.kwargs["source_images"]) == set(capture.TRAINING_TYPES)
        else:
            assert code == 2
            assert phases == ["observe", "preflight", "tap_failed"]
            assert device.tap.call_count == 1
            package.assert_not_called()


def test_cut_restart_keeps_limit_and_receipt_on_feedback_error(tmp_path, monkeypatch, caplog):
    with backend_imports(BACKEND):
        from core.auto_trainer import pacer_storage, recognition_failure_archive
        from scripts import cut_farming as cut

        config = cut.CutFarmingConfig("103102", max_attempts=1, validation_mode=True,
                                      validation_character_name="风神")
        session = cut.CutSession(tmp_path / "batch", config)
        attempt = session.root / "attempts" / "first"
        attempt.mkdir(parents=True)
        monkeypatch.setattr(cut, "make_attempt", Mock(return_value=attempt))
        monkeypatch.setattr(pacer_storage, "maintain", Mock())
        monkeypatch.setattr(recognition_failure_archive, "complete_run_feedback", Mock(side_effect=OSError))
        runner = Mock(return_value=({"stop_reason": "cut_cutoff_absent"}, 2))
        route = {"ok": True, "reason": "ordinary_abandon_confirmed"}
        restart = Mock(return_value=route)
        controller = cut.CutFarmingController(session, career_runner=runner, restart=restart)
        result = controller.run(execute=True)
        assert result["status"] == "limit_reached"
        assert session.data["attempts"][0]["status"] == "abandoned"
        assert runner.call_count == restart.call_count == 1
        assert restart.call_args.kwargs == {"stop_after_abandon": True}
        assert json.loads((attempt / "cut_restart_report.json").read_text(encoding="utf-8")) == route
        assert "Could not complete abandoned feedback" in caplog.text


def test_host_starts_and_serves_snapshot_after_optional_failures(tmp_path, monkeypatch, caplog):
    with backend_imports(BACKEND):
        from core.auto_trainer import recognition_failure_archive
        from desktop import cut_package_profile, larc_ai_status
        from scripts import larc_cut_standalone_host, larc_umaa_host

        root = tmp_path / "pacer/backend"
        root.mkdir(parents=True)
        (tmp_path / "backend").mkdir()
        monkeypatch.setattr(larc_cut_standalone_host, "ROOT", root)
        monkeypatch.setattr(cut_package_profile, "pacer_center_enabled", lambda root: False)
        monkeypatch.setattr(recognition_failure_archive, "installed_application_root", Mock(side_effect=OSError))
        base_snapshot = {"mode": "cut", "record": {}, "control": {"state": "idle"}}
        monkeypatch.setattr(larc_umaa_host.PacerHost, "snapshot", Mock(return_value=base_snapshot))
        monkeypatch.setattr(larc_ai_status, "for_host", Mock(side_effect=ValueError))
        caplog.set_level("DEBUG", logger="scripts.larc_pacer_standalone_host_parts.host")
        host = larc_cut_standalone_host.make_host({"adb_path": "", "adb_port": 16384})
        assert str(inspect.signature(type(host))) == "(*args, **kwargs)"
        snapshot = host.snapshot("127.0.0.1:16384")
        assert snapshot["control"] == {"state": "idle"}
        assert snapshot["allowed_modes"] == ["cut"]
        # Since the community bundle (0.8.0), opening the view must not flush feedback.
        recognition_failure_archive.installed_application_root.assert_not_called()
        assert "AI status display is unavailable" in caplog.text
        with pytest.raises(ValueError, match="adb.exe"):
            host.dispatch({"action": "probe_device"})


def test_takeover_keeps_original_error_and_frame_metadata(tmp_path, caplog):
    with backend_imports(BACKEND):
        from scripts import larc_live_takeover as takeover

        caplog.set_level("DEBUG", logger=takeover.__name__)
        original = RuntimeError("failed capture")
        assert takeover._capture_error(object(), object(), original) is original
        assert original.capture_failure
        assert "Cannot attach capture failure" in caplog.text
        image = SimpleNamespace(ndim=3, dtype="uint8", shape=(2, 2, 3), copy=Mock(side_effect=MemoryError))
        ctx = SimpleNamespace(run_id="career", segment_root=tmp_path / "segment")
        takeover._remember_game_frame(ctx, "frame.png", image)
        assert ctx.last_game_frame["path"] == "frame.png"
        assert ctx.last_game_frame["segment_id"] == "segment"
        assert "frame" not in ctx.last_game_frame
        assert "Could not copy diagnostic frame" in caplog.text


def test_unreadable_fingerprint_recovers_from_prior_segment(tmp_path, caplog):
    with backend_imports(BACKEND):
        from scripts import larc_autonomous_run as career

        caplog.set_level("DEBUG", logger="scripts.larc_run_continuity")
        (tmp_path / "session").mkdir()
        (tmp_path / "session/larc_career_fingerprint.json").write_text("{", encoding="utf-8")
        segment = tmp_path / "autonomous_001"
        segment.mkdir()
        report = {"run_session_id": tmp_path.name, "turns": [{
            "turn_index": 7, "before": {"period": {"year_index": 1, "month": 6, "half": "second"}},
        }]}
        (segment / "summary.json").write_text(json.dumps(report), encoding="utf-8")
        prior = career._load_prior_career_fingerprint(SimpleNamespace(root=tmp_path, run_id=tmp_path.name))
        assert prior["last_turn"] == 7
        assert prior["last_ordinal"] == 11
        assert "Could not read prior career fingerprint" in caplog.text
