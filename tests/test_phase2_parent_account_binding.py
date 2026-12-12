"""Offline A/B regression. Only synthetic data, including the simulated scanner."""
import importlib
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
from contextlib import nullcontext

import pytest
from _backend_isolation import backend_imports

REPO = Path(__file__).resolve().parents[1]


def _entry(owner, stars=1):
    return {"entry_id": "same", "nickname": owner, "character_name": "测试马",
            "self": {"status": "complete", "scope": ["blue"],
                     "factors": [{"kind": "blue", "raw_name": "速度", "factor_key": "blue:speed", "stars": stars}]},
            "parents": [None, None]}


@pytest.fixture
def local(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    registry = tmp_path / "MaaUmaToolbox/local-store/accounts.json"
    registry.parent.mkdir(parents=True)
    def activate(owner):
        registry.write_text(json.dumps({"active_account": owner, "accounts": {"A": {}, "B": {}, "default": {}}}), encoding="utf8")
    with backend_imports(REPO / "backend"):
        store = importlib.import_module("core.parent_library")
        api = importlib.import_module("desktop.parent_library_api")
        jobs = importlib.import_module("desktop.parent_library_jobs")
        activate("A")
        for owner in ("A", "B"):
            draft = store.upsert_entry(store.new_library(library_id="local"), _entry(owner))
            store.save_library(draft, expected_revision=0, account_id=owner)
        yield SimpleNamespace(store=store, api=api, jobs=jobs, activate=activate, root=tmp_path)


def _edit(**fields):
    return dict(action="parent_library_correct", entry_id="same", node="self", factor_index=0,
                changes={"stars": 3}, expected_revision=1, **fields)


def _snapshot(local):
    return {owner: local.store.store_path(account_id=owner).read_bytes() for owner in ("A", "B")}


@pytest.mark.parametrize("different_revision", [False, True])
def test_mismatched_owner_precedes_revision_and_preserves_both(local, different_revision):
    result = local.api.dispatch({"action": "parent_library_list"})["results"][0]
    assert result["account_id"] == "A"
    local.activate("B")
    if different_revision:
        local.store.save_library(local.store.load_library(account_id="B"), account_id="B", expected_revision=1)
    before = _snapshot(local)
    for action in [_edit(), {"action":"parent_library_import", "library":local.store.new_library(), "expected_revision":1},
                   {"action":"parent_library_get", "entry_id":"same"}, {"action":"parent_library_export"},
                   {"action":"parent_library_planner_snapshot"}, {"action":"parent_library_scan_status"},
                   {"action":"parent_library_scan_start"}, {"action":"parent_library_scan_stop"}]:
        reply = local.api.dispatch({**action, "expected_account_id": result["account_id"]})
        assert not reply["ok"] and reply["code"] == "parent_library_account_conflict", reply
    assert _snapshot(local) == before


def test_delayed_direct_correction_cannot_follow_active_or_explicit_other_account(local):
    original = local.store.load_library()
    edited = local.store.correct_factor(original, "same", "self", 0, {"stars": 3})
    local.activate("B")
    before = _snapshot(local)
    for account in (None, "B"):
        with pytest.raises(local.store.LibraryConflict):
            local.store.save_library(edited, account_id=account, expected_revision=1)
    assert _snapshot(local) == before
    assert local.store.save_library(edited, account_id="A", expected_revision=1)["revision"] == 2


def test_delayed_implicit_mutation_is_not_routed_by_just_revision(local):
    local.activate("B")
    before = _snapshot(local)
    for action in [_edit(), {"action":"parent_library_import", "library":local.store.new_library(), "expected_revision":1}]:
        response = local.api.dispatch(action)
        assert response["code"] == "parent_library_account_conflict"
    assert _snapshot(local) == before


def test_explicit_account_overrides_active_but_must_match_expected(local):
    local.activate("B")
    before = _snapshot(local)
    response = local.api.dispatch(_edit(account_id="A", expected_account_id="B"))
    assert response["code"] == "parent_library_account_conflict"
    assert _snapshot(local) == before
    response = local.api.dispatch(_edit(account_id="A"))
    assert response["ok"] and response["results"][0]["account_id"] == "A"
    assert _snapshot(local)["B"] == before["B"]
    assert local.store.load_library(account_id="A")["entries"][0]["self"]["factors"][0]["stars"] == 3
    assert local.api.dispatch(_edit(account_id="A"))["code"] == "parent_library_revision_conflict"
    exported = local.api.dispatch({"action":"parent_library_export", "account_id":"A"})["results"][0]
    assert exported["account_id"] == "A"
    assert set(exported["library"]) == {"schema_version", "name", "library_id", "revision", "entries"}


def test_switch_inside_request_resolves_only_once_and_never_saves_to_b(local, monkeypatch):
    calls = []
    def active():
        calls.append(None)
        return "A" if len(calls) == 1 else "B"
    monkeypatch.setattr(local.store, "active_account_id", active)
    before = _snapshot(local)
    reply = local.api.dispatch(_edit(expected_account_id="A"))
    assert reply["ok"] and len(calls) == 1
    assert _snapshot(local)["B"] == before["B"]
    assert local.store.load_library(account_id="A")["revision"] == 2
    for action in ({"action":"parent_library_get", "entry_id":"same"}, {"action":"parent_library_list"}):
        calls.clear()
        item = local.api.dispatch(action)["results"][0]
        assert item["account_id"] == "A" and len(calls) == 1


def test_legacy_default_root_and_unchanged_file_schema(local):
    root = local.root / "legacy"
    doc = local.store.upsert_entry(local.store.new_library(), _entry("legacy"))
    assert local.api.dispatch({"action":"parent_library_import", "library":doc, "expected_revision":0}, root=root)["ok"]
    assert local.api.dispatch(_edit(), root=root)["ok"]
    assert "account_id" not in json.loads((root / "library.json").read_text(encoding="utf8"))
    assert local.api.dispatch({"action":"parent_library_list"}, root=root)["results"][0]["account_id"] == "default"


def test_scan_binds_launch_account_and_status_without_spawning_worker(local, monkeypatch):
    fake_exe = local.root / "adb.exe"
    fake_exe.touch()
    launch = Mock(return_value=SimpleNamespace(pid=76543))
    monkeypatch.setattr(local.jobs.subprocess, "Popen", launch)
    monkeypatch.setattr(local.jobs, "_alive", lambda pid: True)
    command = dict(action="parent_library_scan_start", endpoint="127.0.0.1:1234", adb_path=str(fake_exe),
                   expected_revision=1, expected_account_id="A")
    assert local.api.dispatch({**command, "expected_revision":0})["code"] == "parent_library_revision_conflict"
    launch.assert_not_called()
    result = local.api.dispatch(command)["results"][0]
    assert result["account_id"] == "A"
    launch.assert_called_once()
    base = local.store.store_path(account_id="A").parent
    sid = result["scan_status"]["scan_id"]
    request = json.loads((base / "scans" / sid / "request.json").read_text(encoding="utf8"))
    assert request["account_id"] == "A" and request["expected_revision"] == 1
    local.activate("B")
    assert local.jobs.scan_status()["state"] == "idle"
    assert local.jobs.scan_status(account_id="A")["scan_id"] == sid
    assert local.api.dispatch({"action":"parent_library_scan_stop","scan_id":sid,"account_id":"A"})["ok"]
    assert (base / "scans" / sid / "stop").exists()


def test_wins_editor_cannot_cross_owner(local, monkeypatch):
    route = importlib.import_module("desktop.parent_route_api")
    monkeypatch.setattr(route.RaceCatalog, "load", lambda *_: SimpleNamespace(source={}))
    monkeypatch.setattr(route, "records_summary", lambda *_: {})
    get = dict(action="parent_planning_races_get", entry_id="same", node="self")
    result = route.dispatch_route(get)["results"][0]
    assert result["library_account_id"] == "A"
    local.activate("B")
    before = _snapshot(local)
    response = route.dispatch_route({**get, "action":"parent_planning_races_save", "race_records":None,
                                     "expected_revision":1, "expected_library_account_id":"A"})
    assert response["code"] == "parent_library_account_conflict"
    assert _snapshot(local) == before


@pytest.mark.parametrize("scenario", ["switched", "newer_save", "replaced_job"])
def test_delayed_scan_callback_stays_in_original_account(local, monkeypatch, scenario):
    # Exercise production worker bookkeeping and its on_entry callback. Both
    # the device class and the scanner are replaced before the worker starts.
    jobs = local.jobs
    scanner = importlib.import_module("core.parent_library_scan")
    monkeypatch.setattr(jobs, "ROOT", local.root / "synthetic-host")
    monkeypatch.setattr(jobs, "_device_lease", lambda *_: nullcontext())
    monkeypatch.setattr(jobs, "ScanDevice", lambda *_: SimpleNamespace(connect=lambda: None))
    monkeypatch.setattr(jobs.subprocess, "run", Mock(side_effect=AssertionError("device access forbidden")))
    for name in ("UMA_PUBLIC_ENDPOINT", "UMA_ADB_PORT", "UMA_ADB_PATH"):
        monkeypatch.setenv(name, "fake-device")
    sid = "a"*32
    base = local.store.store_path(account_id="A").parent
    config = {"scan_id":sid, "account_id":"A", "expected_revision":1, "adb_path":"fake-device",
              "endpoint":"127.0.0.1:1234"}
    job = base / "scans" / sid
    jobs._write(job / "request.json", config)
    jobs._write(base / "scan-status.json", {"account_id":"A","scan_id":sid,"running":True})
    original = _snapshot(local)

    def fake_scan(driver, *, on_entry, **_):
        local.activate("B")
        if scenario == "newer_save":
            assert local.api.dispatch(_edit(account_id="A"))["ok"]
        if scenario == "replaced_job":
            jobs._write(base / "scan-status.json", {"account_id":"A","scan_id":"c"*32})
        on_entry({**_entry("generated"), "entry_id":"scan1"})
        on_entry({**_entry("generated"), "entry_id":"scan2"})
        return {"reason":"scan_complete", "complete":True}

    monkeypatch.setattr(scanner, "run_scan", fake_scan)
    jobs.worker(sid, base)
    assert _snapshot(local)["B"] == original["B"]
    result = jobs._read(job / "result.json")
    current = local.store.load_library(account_id="A")
    if scenario == "switched":
        assert result["state"] == "completed" and result["saved_entry_ids"] == ["scan1","scan2"]
        assert current["revision"] == 3 and len(current["entries"]) == 3
    elif scenario == "newer_save":
        assert result["state"] == "error" and result["saved_entry_ids"] == []
        assert current["revision"] == 2 and len(current["entries"]) == 1
        assert current["entries"][0]["self"]["factors"][0]["stars"] == 3
    else:
        assert result["state"] == "error" and result["saved_entry_ids"] == []
        assert jobs._read(base / "scan-status.json")["scan_id"] == "c"*32
        assert _snapshot(local) == original


def test_unbound_legacy_default_still_works_when_only_account(local):
    path = local.root / "MaaUmaToolbox/local-store/accounts.json"
    path.write_text('{"active_account":"default","accounts":{"default":{}}}', encoding="utf8")
    doc = local.store.upsert_entry(local.store.new_library(), _entry("legacy-default"))
    assert local.api.dispatch({"action":"parent_library_import","library":doc,"expected_revision":0})["ok"]
    assert local.api.dispatch(_edit())["ok"]
    local.activate("default")
    assert local.api.dispatch({**_edit(), "expected_revision":2})["code"] == "parent_library_account_conflict"


def test_stale_scan_stop_cannot_target_different_job_at_other_account(local, monkeypatch):
    sid = "b"*32
    monkeypatch.setattr(local.jobs, "_alive", lambda _: True)
    for account in ("A", "B"):
        base = local.store.store_path(account_id=account).parent
        local.jobs._write(base / "scan-status.json", {"scan_id":sid, "account_id":account, "pid":9876, "running":True})
        (base / "scans" / sid).mkdir(parents=True)
    local.activate("B")
    reply = local.api.dispatch({"action":"parent_library_scan_stop", "scan_id":sid,
                                "expected_account_id":"A"})
    assert reply["code"] == "parent_library_account_conflict"
    assert not list(local.root.rglob("stop"))


def test_invalid_registry_never_silently_writes_to_default(local):
    path = local.root / "MaaUmaToolbox/local-store/accounts.json"
    path.write_text("{", encoding="utf8")
    assert not local.api.dispatch({"action":"parent_library_import", "expected_revision":0,
                                   "library":local.store.new_library()})["ok"]
    assert not local.store.store_path(account_id="default").exists()
    assert local.api.dispatch({"action":"parent_library_list","account_id":"B"})["ok"]


def test_save_reuses_resolved_path_for_revision_check(local, monkeypatch):
    before = _snapshot(local)
    doc = local.store.correct_factor(local.store.load_library(), "same", "self", 0, {"stars":2})
    changed = Mock(side_effect=["A", "B"])
    monkeypatch.setattr(local.store, "active_account_id", changed)
    assert local.store.save_library(doc, expected_revision=1)["revision"] == 2
    assert changed.call_count == 1
    assert _snapshot(local)["B"] == before["B"]


def test_detached_json_requires_deliberate_destination_in_multi_account(local):
    exported = local.store.export_library(local.store.load_library(account_id="A"))
    local.activate("B")
    before = _snapshot(local)
    with pytest.raises(local.store.LibraryConflict):
        local.store.save_library(exported, expected_revision=1)
    assert _snapshot(local) == before
    # Intentionally selecting a target for an import remains supported.
    assert local.api.dispatch({"action":"parent_library_import", "library":exported,
                               "account_id":"B", "expected_revision":1})["ok"]


def test_planning_state_exposes_actual_store_owner_once_and_not_planner_filter(local, monkeypatch):
    planning = importlib.import_module("desktop.parent_planning_api")
    monkeypatch.setattr(planning.CompatibilityCatalog, "load", lambda *_: object())
    monkeypatch.setattr(planning, "characters_from_roster", lambda *_: {})
    monkeypatch.setattr(planning, "entry_summaries", lambda library, *_: library["entries"])
    monkeypatch.setattr(planning, "_account_catalog", lambda *_: [{"id":"logical_planner", "label":"规划账号"}])
    roster = local.root / "dummy.json"
    roster.write_text("{}", encoding="utf8")
    counter = Mock(side_effect=["A", "B"])
    monkeypatch.setattr(local.store, "active_account_id", counter)
    reply = planning.dispatch({"action":"parent_planning_state"}, roster_path=roster, account_book_path=roster)
    assert reply["ok"] and counter.call_count == 1
    state = reply["results"][0]
    assert state["library_account_id"] == "A"
    assert state["entries"][0]["nickname"] == "A"
    assert state["accounts"][0]["id"] == "logical_planner"


def test_single_named_registry_can_still_save_legacy_drafts(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    registry = tmp_path / "MaaUmaToolbox/local-store/accounts.json"
    registry.parent.mkdir(parents=True)
    registry.write_text('{"active_account":"solo","accounts":{"solo":{"id":"solo"}}}', encoding="utf8")
    with backend_imports(REPO / "backend"):
        store = importlib.import_module("core.parent_library")
        api = importlib.import_module("desktop.parent_library_api")
        doc = store.upsert_entry(store.new_library(), _entry("solo"))
        assert api.dispatch({"action":"parent_library_import","library":doc,"expected_revision":0})["ok"]
        assert api.dispatch(_edit())["ok"]
        assert store.load_library(account_id="solo")["revision"] == 2
        assert not store.store_path(account_id="default").exists()
