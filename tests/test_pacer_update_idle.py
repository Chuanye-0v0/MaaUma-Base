"""Installer probes inspect control state only, even without a selected device."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


def test_install_probe_needs_no_adb_or_history(tmp_path, monkeypatch):
    monkeypatch.setenv("UMA_ADB_PORT", "16384")
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from scripts.larc_pacer_standalone_host_parts.host import StandaloneHost

        forbidden = Mock(side_effect=AssertionError("unexpected dependency on device, history or presets"))
        host = StandaloneHost(tmp_path, root=tmp_path, lease=SimpleNamespace(probe=forbidden))
        host._connection_endpoint = "127.0.0.1:16384"
        host._connection = {"adb_path": ""}
        host._view_mode = "career"
        host._sync_workflow_career = host._current_record = host._require_adb = forbidden
        check = {"action": "snapshot", "update_check": True, "mode": "cut"}
        assert host.dispatch(check) == {"control": {"state": "idle", "tap_in_flight": False}, "closing": False}
        for state in ("starting", "running", "pause_requested", "paused", "stop_requested",
                      "stopped", "unresponsive", "error"):
            control = {"state": state, "tap_in_flight": state == "stop_requested"}
            host.service = SimpleNamespace(snapshot=Mock(return_value={**control, "runtime": {"turn": 20}}))
            assert host.dispatch(check) == {"control": control, "closing": False}
            host.service.snapshot.assert_called_once_with()
        host.closing = True
        assert host.dispatch(check)["closing"] is True
        assert host._view_mode == "career"
        with pytest.raises(ValueError, match="设备"):
            host.dispatch({**check, "endpoint":"127.0.0.1:16416"})
        forbidden.assert_not_called()
        with pytest.raises(AssertionError, match="unexpected dependency"):
            host.dispatch({"action":"snapshot"})


def test_full_snapshot_and_load_workflow_tolerate_unregistered_historical_revision(tmp_path, monkeypatch):
    """Historical runs/presets with an uninstalled revision stay readable and idle, never runnable."""
    import json
    monkeypatch.setenv("UMA_ADB_PORT", "16384")
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from core.auto_trainer.larc_strategy_versions import REVISION_POLICY_VERSIONS
        from core.career_panel_presets import CareerPanelPresets
        from core.career_workflow import templates
        from core.career_workflow_library_v2 import PREVIEW_ONLY
        from core.cut_panel_presets import CutPanelPresets
        from scripts.larc_pacer_standalone_host_parts.host import StandaloneHost

        # Simulate community edition where an old extension pack revision is not installed.
        missing_rev = "9.9_uninstalled"
        monkeypatch.delitem(REVISION_POLICY_VERSIONS, missing_rev, raising=False)

        endpoint = "127.0.0.1:16384"
        run_id = "larc_panel_261126153943_1760"
        run_dir = tmp_path / "runs" / run_id
        session_dir = run_dir / "session"
        panel_dir = tmp_path / "runs" / "standalone-panel"
        session_dir.mkdir(parents=True)
        panel_dir.mkdir(parents=True)

        doc = next(t for t in templates() if t["template_id"] == "direct_career")
        doc["policies"]["default"]["career_options"] = {
            "larc_policy": {"variant": "baseline", "revision": missing_rev}
        }
        workflow_path = session_dir / "career_workflow.json"
        workflow_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

        state_path = session_dir / "career_workflow_state.json"
        state = {
            "schema_version": "uma.career_workflow_state.v1",
            "workflow_id": doc["id"],
            "endpoint": endpoint,
            "active_node": doc["run_graph"]["entry"],
            "status": "stopped",
            "branches": [],
            "segments": [],
            "actions_consumed": 0,
            "run_id": run_id,
            "attempt_root": str(run_dir),
            "turn": 1,
        }
        state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
        orig_workflow_bytes = workflow_path.read_bytes()
        orig_state_bytes = state_path.read_bytes()

        (session_dir / "pacer_center_run.json").write_text(json.dumps({
            "schema_version": "uma.pacer_center_run.v1",
            "run_id": run_id,
            "mode": "career",
            "endpoint": endpoint,
            "source": "private_pacer_center",
            "started_at": "2026-11-26T15:39:43",
            "setup": {"character_id": "100602"},
        }, ensure_ascii=False), encoding="utf-8")
        (session_dir / "umaa_panel_options.json").write_text(json.dumps({
            "larc_policy": {"variant": "baseline", "revision": missing_rev},
            "setup": {"character_id": "100602"},
        }, ensure_ascii=False), encoding="utf-8")
        (run_dir / "goal.json").write_text(json.dumps({
            "larc_policy": {"variant": "baseline", "revision": missing_rev},
        }, ensure_ascii=False), encoding="utf-8")
        (run_dir / "progress.json").write_text(json.dumps({
            "run_session_id": run_id,
            "device": endpoint,
            "next_turn": 1,
            "actions_completed": 0,
        }, ensure_ascii=False), encoding="utf-8")

        pointer = json.dumps({"root": str(run_dir), "endpoint": endpoint}, ensure_ascii=False)
        (panel_dir / "career-workflow-current.json").write_text(pointer, encoding="utf-8")
        (panel_dir / "career-workflow-current-127.0.0.1-16384.json").write_text(pointer, encoding="utf-8")
        (panel_dir / "career-workflow.json").write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")

        host = StandaloneHost(
            tmp_path,
            root=tmp_path,
            lease=SimpleNamespace(probe=lambda *_args, **_kwargs: None),
        )
        host._connection_endpoint = endpoint
        host._connection = {"adb_path": ""}
        host._view_mode = "career"
        host._center_enabled = True
        host.run_root = run_dir
        host.endpoint = endpoint
        host.mode = "career"
        host._successful_career = None
        host._successful_batch = None
        host._realtime_luck = None
        host._panel_presets = CutPanelPresets(tmp_path, endpoint, lambda: [])
        host._career_presets = CareerPanelPresets(tmp_path, endpoint, host._panel_presets)
        host._require_adb = lambda: None

        # 1. Lightweight update check stays idle.
        assert host.dispatch({"action": "snapshot", "update_check": True}) == {
            "control": {"state": "idle", "tap_in_flight": False},
            "closing": False,
        }

        # 2. Full snapshot succeeds, preserves missing revision on disk & display, marks preview-only and non-resumable.
        snap = host.dispatch({"action": "snapshot", "mode": "career"})
        assert snap["control"]["state"] == "idle"
        wf = snap["workflow"]
        assert wf["document"]["policies"]["default"]["career_options"]["larc_policy"]["revision"] == missing_rev
        assert wf["document"][PREVIEW_ONLY] == [missing_rev]
        assert wf["can_resume"] is False
        assert missing_rev in wf["resume_reason"]
        assert snap["current_record"]["can_resume"] is False
        assert missing_rev in snap["current_record"]["resume_reason"]
        assert workflow_path.read_bytes() == orig_workflow_bytes
        assert state_path.read_bytes() == orig_state_bytes

        # 3. load_workflow & workflow_library_v2 both succeed without crashing.
        loaded = host.dispatch({"action": "load_workflow"})
        assert loaded["document"][PREVIEW_ONLY] == [missing_rev]
        assert loaded["document"]["policies"]["default"]["career_options"]["larc_policy"]["revision"] == missing_rev
        lib_v2 = host.dispatch({"action": "workflow_library_v2"})
        assert lib_v2["document"][PREVIEW_ONLY] == [missing_rev]
        assert missing_rev in lib_v2["unavailable_revisions"]

        # 4. Resuming the historical run strictly fails closed with a readable Chinese message.
        host._require_adb = lambda: None
        with pytest.raises(ValueError, match="未安装的旧版策略"):
            host.dispatch({
                "action": "start_workflow",
                "request_id": "resume-missing-rev-check",
                "workflow_root": str(run_dir),
            })
