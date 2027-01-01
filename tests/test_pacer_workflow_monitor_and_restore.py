"""Regression checks for ordinary monitoring and cold manual handoffs. No device I/O."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


BACKEND = Path(os.environ.get("MAAUMA_PACER_BACKEND_DIR") or
               Path(__file__).resolve().parents[1] / "pacer" / "backend")
DEVICE = "127.0.0.1:16384"


@pytest.fixture(scope="module", autouse=True)
def isolated_backend():
    with backend_imports(BACKEND):
        yield


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf8")


def direct_document(enabled=True):
    from core.career_workflow_library_v2_parts.compiler import compile_v2_document
    from core.career_workflow import validate_start_document
    rules = dict(enabled=enabled, notify=True, junior=dict(mode="filter", on_fail="restart",
                 conditions=[dict(kind="stat_sum_min", minimum=1700)]), inheritance=dict(mode="observe"))
    doc = compile_v2_document(dict(
        id="demo", name="demo", recipe=dict(setup=dict(character_id="101001", character_name="示例")),
        mode_settings=dict(direct_career=dict(continuation=rules, career_batch=dict(max_careers=2)))),
        "direct_career")
    assert validate_start_document(doc)["ok"]
    return doc


def progress(run):
    return dict(run_session_id=run.name, device=DEVICE, next_turn=24, actions_completed=23)


@pytest.mark.parametrize("enabled", [True, False])
def test_monitor_uses_bound_pause_rules_in_each_career(tmp_path, enabled):
    from core.auto_trainer.larc_continuation import STATS
    from scripts.career_batch_runtime import ensure_batch, record_completion
    from scripts.career_workflow_runtime import WorkflowState
    from scripts.larc_continuation_runtime import load_runtime, acknowledge_pending, OPTIONS, STATE

    first = tmp_path / "runs" / "larc_panel_first"
    store = WorkflowState(first, direct_document(enabled), endpoint=DEVICE)
    provider = dict(larc_period=dict(status="verified", value=dict(year_index=1, month=12, half="second")))
    for i, run in enumerate([first, first.with_name("larc_panel_second")]):
        record = progress(run)
        write(run / "progress.json", record)
        batch = ensure_batch(store, first)
        if i:
            batch["runs"].append(dict(run_id=run.name, run_root=str(run), status="created"))
            batch.update(started=2, current_run_id=run.name)
        store.bind(run)
        saved = json.loads((run / OPTIONS).read_bytes())
        assert saved["run_session_id"] == run.name
        assert saved["config"]["enabled"] == enabled
        assert saved["config"]["junior"]["on_fail"] == "pause"
        assert saved["config"]["junior"]["conditions"][0]["minimum"] == 1700
        if not i:
            # Older panels replaced the options with empty observe rules.
            write(run / OPTIONS, dict(run_session_id=run.name, config=dict(enabled=True, junior=dict(mode="observe"))))
        ctx = SimpleNamespace(run_id=run.name, root=run, progress=record)
        inspect = Mock(return_value=dict(ok=True, facts=dict(stats=dict.fromkeys(STATS, 270))))
        notify = Mock(return_value=dict(status="offline"))
        runtime = load_runtime(ctx, inspect=inspect, notify=notify)
        outcome = runtime.before_home("offline", provider, run)
        if enabled:
            assert outcome["stop_reason"] == "continuation_hold"
            assert outcome["node"] == "junior"
            assert json.loads((run / STATE).read_bytes())["nodes"]["junior"]["result"]["status"] == "failed"
            notify.assert_called_once()
            acknowledge_pending(run)
            resumed = load_runtime(ctx, inspect=inspect, notify=notify)
            assert resumed.before_home("offline", provider, run)["status"] == "reobserve"
            assert resumed.before_home("offline", provider, run)["status"] == "not_due"
            inspect.assert_called_once()
        else:
            assert outcome["status"] == "not_due"
            assert not (run / STATE).exists()
            inspect.assert_not_called()
            notify.assert_not_called()
        record_completion(store, record)


def cold_host(root):
    from core.career_panel_presets import CareerPanelPresets
    from core.cut_panel_presets import CutPanelPresets
    from scripts.larc_pacer_standalone_host_parts.host import StandaloneHost
    no_inputs = Mock(side_effect=AssertionError("device access"))
    service = SimpleNamespace(snapshot=Mock(return_value=dict(
        state="running", state_version=1, tap_in_flight=False, run_id="fake")), submit=Mock())
    host = StandaloneHost(root, root=root, immutable_career_settings=True,
        lease=SimpleNamespace(probe=Mock(return_value=None), hold=no_inputs),
        service_factory=Mock(return_value=service), cut_service_factory=Mock(return_value=service))
    host._center_enabled = True
    host.mode = host._view_mode = "cut"
    host._realtime_luck = host._successful_batch = host._successful_career = None
    host._connection_endpoint = DEVICE
    host._require_adb = Mock()
    host._panel_presets = CutPanelPresets(root, DEVICE, lambda: host.records(DEVICE, "cut"))
    host._career_presets = CareerPanelPresets(root, DEVICE, host._panel_presets)
    return host


def stopped_handoff(root, stage, template, second=False):
    from core.auto_trainer import larc_manual_handoff as handoff
    from core.career_workflow import templates
    from core.career_panel_presets import RUN_MARKER, RUN_SCHEMA
    from scripts.career_workflow_runtime import DOCUMENT, WorkflowState
    from scripts.career_workflow_host import _endpoint_pointer
    is_cut = template != "direct_career"
    owner = root / "runs" / ("cut_pacer_batch" if is_cut else "larc_panel_first")
    run = owner / "attempts" / "larc_panel_current" if is_cut else owner
    write(run / "progress.json", progress(run))
    doc = next(t for t in templates() if t["template_id"] == template)
    if second:
        doc["career_batch"] = {"max_careers": 2}
        doc["policies"]["default"]["career_options"]["setup"] = dict(character_id="101001", character_name="示例")
    write(owner / DOCUMENT, doc)
    store = WorkflowState(owner, doc, endpoint=DEVICE)
    store.bind(run)
    if second:
        from scripts.career_batch_runtime import ensure_batch, record_completion
        batch = ensure_batch(store, owner)
        record_completion(store, progress(owner))
        run = owner.with_name("larc_panel_second")
        write(run / "progress.json", progress(run))
        batch["runs"].append(dict(run_id=run.name, run_root=str(run), status="stopped"))
        batch.update(started=2, current_run_id=run.name)
        store.bind(run)
    store.data["status"] = "stopped"
    store.save()
    write(_endpoint_pointer(root, DEVICE), dict(root=str(owner), endpoint=DEVICE))
    if is_cut:
        write(owner / "cut_farming.json", dict(schema_version="uma.cut_farming_session.v1", status="stopped",
            config=dict(device_port=16384, strategy="baseline", character_id="validation",
                        validation_mode=True, validation_character_name="fixture",
                        max_attempts=3, max_tp_items=0, max_carrots=0),
            ss_sieve_cycle=dict(phase="growing", mode=template),
            attempts=[dict(run_id=run.name, run_root=str(run), status="running", attempt_index=1)]))
    else:
        write(run / RUN_MARKER, dict(schema_version=RUN_SCHEMA, mode="career", run_id=run.name,
                                    source="private_pacer_center", endpoint=DEVICE))
        write(run / "session/umaa_panel_options.json", dict(setup=dict(character_id="101001", character_name="示例")))
        for item in ("goal.json", "session/transition_session.json", "session/skip_session.json",
                     "session/larc_member_roster.json"):
            write(run / item, {})
    write(run / handoff.PAUSE_STATE, dict(
        schema_version=handoff.PAUSE_STATE_VERSION, run_session_id=run.name, device=DEVICE,
        reason=handoff.REASONS[stage], stage=stage, pause_id="pause-1", status="waiting",
        acknowledged_stages=[], acknowledged_dates=[], input_performed=False))
    return owner, run


def confirm(run):
    return dict(action="resume_manual_handoff", mode="career", endpoint=DEVICE,
                request_id="explicit-resume-1", run_root=str(run), pause_id="pause-1")


@pytest.mark.parametrize("second", [False, True])
@pytest.mark.parametrize("stage", ["first_arc", "date"])
def test_cold_handoff_returns_only_for_confirmation(tmp_path, second, stage):
    from core.auto_trainer import larc_manual_handoff as handoff
    from scripts.career_workflow_runtime import run_career

    owner, run = stopped_handoff(tmp_path, stage, "direct_career", second)
    host = cold_host(tmp_path)
    before = (run / handoff.PAUSE_STATE).read_bytes()
    mode = "career"
    expected = run
    listed = host.dispatch(dict(action="list", mode=mode, endpoint=DEVICE))
    assert listed["snapshot"]["run_root"] == str(expected)
    snap = host.dispatch(dict(action="snapshot", mode=mode, endpoint=DEVICE))
    assert snap["manual_handoff"]["status"] == "waiting"
    assert snap["manual_handoff"]["pause_id"] == "pause-1"
    assert snap["run_root"] == str(expected)
    assert snap["control"]["state"] == "idle" and host.run_root is None
    assert not snap["workflow"]["can_resume"]
    assert not host._require_adb.called
    with pytest.raises(ValueError, match="人工交接"):
        host.dispatch(dict(action="start_workflow", workflow_root=str(owner),
                           endpoint=DEVICE, request_id="normal-resume"))
    assert (run / handoff.PAUSE_STATE).read_bytes() == before
    assert not host.service_factory.called and not host.cut_service_factory.called
    result = host.dispatch(confirm(run))
    assert result["run_root"] == str(expected)
    assert handoff.snapshot(run)["status"] == "acknowledged"
    assert host.service_factory.call_args.kwargs["run"] is run_career
    if second:
        assert result["workflow"]["state"]["career_batch"]["completed"] == 1
        assert result["workflow"]["state"]["career_batch"]["current_run_id"] == run.name
    host.service.submit.assert_called_once()


@pytest.mark.parametrize("template", ["ace_career_cycle", "ss_sieve_cycle"])
@pytest.mark.parametrize("stage", ["first_arc", "date"])
def test_archived_handoff_cannot_restart(tmp_path, template, stage):
    from core.auto_trainer import larc_manual_handoff as handoff
    owner, run = stopped_handoff(tmp_path, stage, template)
    host = cold_host(tmp_path)
    before = (run / handoff.PAUSE_STATE).read_bytes()
    with pytest.raises(ValueError):
        host.dispatch(dict(action="start_workflow", workflow_root=str(owner),
                           endpoint=DEVICE, request_id="old-record"))
    with pytest.raises(ValueError):
        host.dispatch(confirm(run))
    assert (run / handoff.PAUSE_STATE).read_bytes() == before
    assert not host.service_factory.called and not host.cut_service_factory.called
    host.lease.hold.assert_not_called()


def test_cold_handoff_checks_current_owner_again(tmp_path):
    from core.auto_trainer import larc_manual_handoff as handoff
    from scripts.career_workflow_host import _endpoint_pointer
    owner, run = stopped_handoff(tmp_path, "date", "direct_career")
    host = cold_host(tmp_path)
    request = dict(action="snapshot", endpoint=DEVICE, mode="career")
    assert host.dispatch(request)["manual_handoff"]["status"] == "waiting"
    with pytest.raises(ValueError, match="设备"):
        host.dispatch(dict(confirm(run), endpoint="127.0.0.1:16416"))
    with pytest.raises(ValueError):
        host.dispatch(dict(confirm(run), pause_id="old-id"))
    host.lease.probe.return_value = {"owner":"umaa_daily"}
    with pytest.raises(ValueError, match="占用"):
        host.dispatch(confirm(run))
    host.lease.probe.return_value = None
    write(_endpoint_pointer(tmp_path, DEVICE), {})
    assert host.dispatch(request)["manual_handoff"] is None
    with pytest.raises(ValueError, match="已改变"):
        host.dispatch(confirm(run))
    assert handoff.snapshot(run)["status"] == "waiting"
    assert not host.service_factory.called
