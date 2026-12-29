"""A Windows reader may block a receipt, never trigger another skill purchase."""
from contextlib import nullcontext
import importlib.util
import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest
from _backend_isolation import backend_imports


PACER = Path(__file__).resolve().parents[1] / "pacer/backend"


@pytest.fixture
def worker():
    # Direct execution has no Pacer package and must leave the D1 names free.
    with backend_imports(PACER):
        spec = importlib.util.spec_from_file_location("isolated_worker", PACER / "scripts/larc_d1_skill_worker.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        yield module


def write(path, **data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.mark.parametrize("failures", [0, 1, 2, 3])
def test_only_final_replace_retries_and_never_replays_purchase(worker, tmp_path, monkeypatch, failures):
    root = tmp_path / "learn"
    batch = root / "skills/batch_001"
    receipt = batch / "worker_report.json"
    endpoint = worker.ENDPOINT
    write(root / "progress.json", run_session_id="learn", device=endpoint, next_turn=77, scenario_id="uaf")
    catalog = write(tmp_path / "catalog.json")
    args = dict(d1_root=tmp_path / "bridge", run_root=root, output_dir=batch, execute=True,
                turn_id="learn_turn77_terminal_batch_001", resolver_catalog=catalog,
                planner_catalog=catalog, external_skill_db_path=catalog)
    steps, publications = [], []

    class Device:
        def __init__(self, *a, **kw):
            self.context = {}

        def connect(self):
            pass

        def step(self, action_id, stop_event=None):
            steps.append(action_id)
            return dict(performed=True, action_id=action_id, observation={"page": "skills"})

        def capture(self):
            return dict(page="finish_ready", endpoint=endpoint, current_skill_points=1426)

    def load(*a, **kw):
        assert not {"core", "scripts", "desktop"}.intersection(sys.modules)
        return SimpleNamespace(Device=Device, ocr_session=lambda: nullcontext({"rapid_calls": 7}))

    def learn(api, device, transaction, *a, **kw):
        steps.append("purchase")
        write(transaction / "confirmation/final_confirmation_report.json", plan_id="one",
              final_confirmation_performed=True, actions=["skill_purchase.final_confirm"], mode="live", execute=True)
        proof = write(transaction / "return_after_learning/return_after_learning_report.json",
                      return_performed=True, device_endpoint=endpoint, verified_current_skill_points=1426, plan_id="one")
        return dict(ok=True, reason="race_skill_learning_verified", remaining_skill_points=1426,
                    return_after_learning_report_path=str(proof))

    def replace(src, dst):
        if dst == receipt and json.loads(src.read_bytes())["stage"] == "complete":
            publications.append(src)
            if len(publications) <= failures:
                error = PermissionError("busy")
                error.winerror = 5
                raise error
        os.replace(src, dst)

    policy = SimpleNamespace(policy_from_run=lambda root: {}, list_only_policy=lambda *a, **kw: {"enabled": True},
                             target_context=lambda context, policy: context, read_current_stats=lambda *a, **kw: {})
    helper = SimpleNamespace(valid_endpoint=lambda ep: ep == endpoint, _target_policy=lambda: policy)
    monkeypatch.setattr(worker, "_prerace_helper", lambda: helper)
    monkeypatch.setattr(worker, "_load_d1", load)
    monkeypatch.setattr(worker, "_terminal", lambda *a, **kw: ({"current_skill_points": 3994}, {"name": "测试"}))
    monkeypatch.setattr(worker, "_learn_race_skills", learn)
    monkeypatch.setattr(worker, "os", SimpleNamespace(replace=replace))
    if failures == 3:
        # The real recovery starts a new worker, separate from this one's
        # late opportunity-cache imports.
        with backend_imports(PACER), pytest.raises(PermissionError):
            worker.run_skill_batch(**args)
        assert worker.confirmed_return_state(receipt, run_root=root, endpoint=endpoint, turn_id=args["turn_id"])
        assert len(publications) == 3 and len(set(publications)) == 1
        publications.clear()
        worker._report_io.cache_clear()
        failures = 0
        args["resume_confirmed_return"] = True
    report = worker.run_skill_batch(**args)
    assert report["ok"], report["reason"]
    assert report["after"]["current_skill_points"] == 1426
    assert report["ocr_metrics"]["rapid_calls"] == 7 and "opportunity_cache" in report
    assert steps == ["open_skills", "purchase"]
    assert len(publications) == failures + 1 and len(set(publications)) == 1
    assert json.loads(receipt.read_bytes()) == report
    assert not list(batch.glob("*.tmp"))


def test_non_permission_error_is_not_retried(worker, tmp_path, monkeypatch):
    path = write(tmp_path / "worker_report.json", stage="verify_terminal")
    calls = []

    def replace(src, dst):
        calls.append(dst)
        raise OSError("disk full")

    monkeypatch.setattr(worker, "os", SimpleNamespace(replace=replace))
    with pytest.raises(OSError, match="disk full"):
        worker._write_worker_report(path, {"stage": "complete"})
    assert calls == [path] and json.loads(path.read_bytes()) == {"stage": "verify_terminal"}
    assert not list(tmp_path.glob("*.tmp"))
