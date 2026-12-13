"""Manual release is a host-only action, even when a cut batch owns the attempt."""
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
OTHER = "127.0.0.1:16416"


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


def _history(root):
    return {p.relative_to(root): p.read_bytes() for p in root.rglob("*.json")}


@pytest.fixture(scope="module", autouse=True)
def _isolated_backend():
    with backend_imports(BACKEND):
        yield


@pytest.fixture(params=["ace_career_cycle", "ss_sieve_cycle"])
def build(request, tmp_path, monkeypatch):
    from core.auto_trainer import larc_manual_handoff as handoff
    from core.career_workflow import templates
    from scripts.career_workflow_runtime import DOCUMENT, WorkflowState
    from scripts.larc_cut_standalone_host_parts.host import StandaloneHost

    def unexpected(*args, **kwargs):
        pytest.fail("release must not request ADB, game input, lease acquisition or acknowledgement")

    monkeypatch.setattr(handoff, "acknowledge", unexpected)
    monkeypatch.setattr("subprocess.Popen", unexpected)

    def fixture(stage, state):
        batch = tmp_path / "runs" / "cut_pacer_test"
        attempt = batch / "attempts" / "larc_panel_current"
        _write(attempt / "progress.json", dict(run_session_id=attempt.name, device=DEVICE,
                                               actions_completed=33, next_turn=34))
        doc = next(t for t in templates() if t["template_id"] == request.param)
        _write(batch / DOCUMENT, doc)
        store = WorkflowState(batch, doc, endpoint=DEVICE)
        store.bind(attempt)
        data = dict(schema_version="uma.cut_farming_session.v1",
                    status="stopped" if state == "stopped" else "running",
                    config=dict(device_port=16384, strategy="baseline", character_id="validation",
                                validation_mode=True, validation_character_name="fixture",
                                max_attempts=3, max_tp_items=0, max_carrots=0),
                    ss_sieve_cycle=dict(phase="growing", mode=request.param),
                    attempts=[dict(run_id=attempt.name, run_root=str(attempt), status="running",
                                   attempt_index=1)])
        _write(batch / "cut_farming.json", data)
        record = dict(schema_version=handoff.PAUSE_STATE_VERSION, run_session_id=attempt.name,
                      device=DEVICE, reason=handoff.REASONS[stage], stage=stage, pause_id="pause-1",
                      status="handed_off" if stage == "final_arc" else "waiting",
                      acknowledged_stages=[], acknowledged_dates=[], input_performed=False)
        _write(attempt / handoff.PAUSE_STATE, record)
        control = dict(state=state, tap_in_flight=False, run_id="controller-42", state_version=9)
        calls = []

        def submit(action, payload):
            calls.append((action, payload))
            assert action == "stop"
            control.update(state="stopped", state_version=10)

        lease = SimpleNamespace(probe=Mock(return_value=None), hold=unexpected)
        host = StandaloneHost(tmp_path, root=tmp_path, lease=lease)
        host.mode, host.run_root, host.endpoint = "cut", batch, DEVICE
        host._center_enabled = True
        host._realtime_luck = None
        host._connection_endpoint = DEVICE
        host._view_mode = "cut"
        host._current_record = lambda mode=None: {"mode": mode}
        host._require_adb = unexpected
        host.service = SimpleNamespace(snapshot=lambda: dict(control), submit=submit)
        end = dict(action="end_manual_handoff_task", request_id="manual-end-001",
                   mode="career", run_root=str(attempt), endpoint=DEVICE)
        return SimpleNamespace(host=host, control=control, batch=batch, attempt=attempt, end=end,
                               calls=calls, record=record, pause_path=attempt / handoff.PAUSE_STATE)

    yield fixture


@pytest.mark.parametrize("mode", ["cut", "career"])
@pytest.mark.parametrize("stage,state", [
    ("first_arc", "paused"), ("date", "paused"), ("final_arc", "stopped"),
])
def test_end_handoff_releases_only_the_owned_controller(build, stage, state, mode):
    case = build(stage, state)
    case.end["mode"] = mode
    if stage == "first_arc":
        case.host.lease.probe.return_value = dict(owner="pacer", pid=os.getpid(), endpoint=DEVICE)
    before = _history(case.batch)
    result = case.host.dispatch(case.end)
    assert result["mode"] == "cut" and case.host._view_mode == "cut"
    assert result["run_root"] == str(case.batch)
    assert result["current_record"]["mode"] == "cut"
    assert result["cut"]["current_attempt_root"] == str(case.attempt)
    assert result["manual_handoff"]["status"] == case.record["status"]
    assert result["control"]["state"] == "stopped"
    assert case.calls == ([] if state == "stopped" else [
        ("stop", dict(request_id=case.end["request_id"], expected_state_version=9, run_id="controller-42"))])
    assert _history(case.batch) == before


@pytest.mark.parametrize("bad", [
    "stale_attempt", "wrong_device", "wrong_controller", "wrong_batch", "batch_path", "sealed",
    "tap", "unknown_tap", "busy", "other_pacer", "daily_pending", "daily_running",
    "not_waiting", "no_explicit_end",
])
def test_never_stop_or_ack_another_task(build, bad):
    case = build("date", "paused")
    if bad == "stale_attempt":
        other = case.batch / "attempts" / "larc_panel_old"
        _write(other / "progress.json", dict(run_session_id=other.name, device=DEVICE, next_turn=7))
        case.end.update(run_root=str(other))
    elif bad == "wrong_device":
        case.end.update(endpoint=OTHER)
    elif bad == "wrong_controller":
        case.host.endpoint = OTHER
    elif bad == "wrong_batch":
        case.host.run_root = case.batch.with_name("cut_pacer_other")
    elif bad == "batch_path":
        case.end.update(run_root=str(case.batch))
    elif bad == "sealed":
        path = case.batch / "cut_farming.json"
        archive = json.loads(path.read_bytes())
        archive["attempts"][-1]["ss_sieve_outcome"] = "completed"
        _write(path, archive)
    elif bad == "tap":
        case.control["tap_in_flight"] = True
    elif bad == "unknown_tap":
        case.control.pop("tap_in_flight")
    elif bad == "busy":
        case.host.lease.probe.return_value = dict(owner="umaa_daily", pid=os.getpid(), endpoint=DEVICE)
    elif bad == "other_pacer":
        case.host.lease.probe.return_value = dict(owner="pacer", pid=os.getpid() + 1, endpoint=DEVICE)
    elif bad == "daily_pending":
        _write(case.host.umaa_root / "runs/mfa-live/active.json", dict(endpoint=DEVICE))
    elif bad == "daily_running":
        case.end.update(daily_running=True)
    elif bad == "not_waiting":
        _write(case.pause_path, dict(case.record, status="acknowledged"))
    case.end["mode"] = "cut"
    before = _history(case.batch)
    if bad == "no_explicit_end":
        snapshot = case.host.dispatch(dict(action="snapshot", mode="cut", endpoint=DEVICE,
                                           run_root=str(case.batch)))
        assert snapshot["manual_handoff"]["status"] == "waiting"
    else:
        with pytest.raises(ValueError):
            case.host.dispatch(case.end)
    assert not case.calls and case.control["state"] == "paused"
    assert _history(case.batch) == before


@pytest.mark.parametrize("bad", ["input_pending", "input_unknown", "occupied"])
def test_terminal_release_requires_idle_device(build, bad):
    case = build("final_arc", "stopped")
    case.end["mode"] = "cut"
    if bad == "occupied":
        case.host.lease.probe.return_value = dict(owner="pacer", pid=os.getpid(), endpoint=DEVICE)
    elif bad == "input_pending":
        case.control["tap_in_flight"] = True
    else:
        case.control.pop("tap_in_flight")
    before = _history(case.batch)
    with pytest.raises(ValueError):
        case.host.dispatch(case.end)
    assert not case.calls and _history(case.batch) == before


def _new_document():
    from core.career_workflow import templates
    doc = next(t for t in templates() if t["template_id"] == "ace_career_cycle")
    doc["policies"]["default"]["career_options"]["setup"] = {"character_id": "101001", "character_name": "测试角色"}
    doc["policies"]["default"]["cut_options"]["cut"].update(max_tp_items=0, max_carrots=0)
    return doc


@pytest.mark.parametrize("stage", ["first_arc", "date", "final_arc"])
def test_selected_document_creates_a_new_batch_without_acknowledging_old_attempt(build, stage):
    case = build(stage, "stopped" if stage == "final_arc" else "paused")
    host = case.host
    before = _history(case.batch)
    if stage != "final_arc":
        case.end.update(mode="cut", pause_id=case.record["pause_id"])
        host.dispatch(case.end)
    assert case.control["state"] == "stopped"
    # Exercise the actual document -> new cut batch path. Only the final
    # controller and its connection check are substituted; no game is run.
    host._require_adb = Mock()
    host.service.close = Mock()
    new_service = SimpleNamespace(snapshot=lambda: dict(state="running", state_version=1,
                                  tap_in_flight=False, run_id="new-controller"), submit=Mock())
    host.cut_service_factory = Mock(return_value=new_service)
    doc = _new_document()
    result = host.dispatch(dict(action="start_workflow", endpoint=DEVICE, request_id="new-workflow-123",
                                document=doc))
    current = host.cut_service_factory.call_args.args[1]["current"]
    assert current["resume"] is False
    assert Path(current["batch_root"]) == host.run_root == Path(result["run_root"])
    assert host.run_root != case.batch and host.run_root.parent == case.batch.parent
    assert result["workflow"]["root"] == str(host.run_root)
    assert new_service.submit.call_count == 1 and new_service.submit.call_args.args[0] == "start"
    assert _history(case.batch) == before


def test_changed_date_pause_rejects_old_explicit_request(build):
    case = build("date", "paused")
    before = _history(case.batch)
    with pytest.raises(ValueError):
        case.host.dispatch(dict(case.end, mode="cut", pause_id="old-pause"))
    assert not case.calls and _history(case.batch) == before


@pytest.mark.parametrize("tap", [True, None])
def test_fresh_launch_rechecks_input_after_terminal_handoff(build, tap):
    case = build("final_arc", "stopped")
    case.host._require_adb = Mock()
    case.control["tap_in_flight"] = tap
    before = _history(case.batch)
    with pytest.raises(ValueError, match="输入"):
        case.host.dispatch(dict(action="start_workflow", endpoint=DEVICE,
                                request_id="fresh-run-busy", document=_new_document()))
    assert not case.calls and _history(case.batch) == before
    assert list(case.batch.parent.glob("cut_pacer_*")) == [case.batch]
