"""Offline regressions for bounded, target-aware pre-race selection retries."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


@pytest.fixture
def worker():
    root = Path(__file__).resolve().parents[1] / "pacer" / "backend"
    with backend_imports(root):
        from scripts import larc_d1_prerace_skill_worker
        from scripts.larc_d1_prerace_parts import purchase

        yield larc_d1_prerace_skill_worker, purchase

def _plan(ids, remaining):
    return dict(selected_action_ids=ids, initial_skill_points=1250,
                expected_remaining_skill_points=remaining, plan_sha256="plan",
                spent_skill_points=1250 - remaining, items=[{"skill_id": sid} for sid in ids])


def _diagnostic(sources):
    return dict(enabled=True, eligible_skill_ids=["gw", "a", "b", "c", "d"],
                reserve_skill_pt=400, groundwork_bundles={"gw": {"required_skill_ids": sources}})


def _fixture(tmp_path, monkeypatch, worker, *, required=("a", "b", "c")):
    hooks, purchase = worker
    actions = ["gw", "a", "b", "c"]
    original = _plan(actions, 720)
    obs = dict(page="skills", endpoint="test", current_skill_points=1250,
               skill_cart_disabled=True, actions={})
    inventory = {"packet_sha256": "original", "capture_binding": {"capture_sha256": "frame"},
                 "allowed_action_ids": [*actions, "d"]}
    src = tmp_path / "report.json"
    src.write_text(json.dumps({"batch_plan": original}), encoding="utf-8")
    prepared = dict(planner_report_path=src, batch_plan_path="initial", inventory_path="inventory",
                    capture_manifest_path="manifest", target_diagnostic=_diagnostic(list(required)))
    mismatch = dict(schema_version="uma.autonomous_skill_purchase_preflight.v1",
                    stop_reason="planned_row_identity_mismatch:c", confirmation_opened=False)
    selected = dict(stop_reason="confirmation_opened", confirmation_opened=True)
    proof = tmp_path / "returned.json"
    proof.write_text("{}", encoding="utf-8")
    def complete(_dev, _out, _root, _sel, _base, remaining, count, *_):
        return dict(ok=True, remaining_skill_points=remaining, return_after_learning_report_path=str(proof))

    api = SimpleNamespace(
        select=Mock(side_effect=[mismatch, selected]), complete=Mock(side_effect=complete),
        build_plan=lambda **kw: _plan(kw["selected_action_ids"], 790),
        validate=lambda *args: (True, "ok"), token="offline")
    batch = SimpleNamespace(
        hooks=hooks, report={}, device=SimpleNamespace(capture=lambda: obs), output=tmp_path,
        turn_id="turn", request=SimpleNamespace(endpoint="test", purpose="prerace"),
        catalogs={"external_skill_db_path": "fake"}, api=api, save=Mock(),
        context=dict(excluded_skill_ids=["earlier"], arc_policy={"enabled": True}),
        arc_policy={"enabled": True}, max_purchase_count=5, preference_path=None,
        stage_budget=dict(max_skills=5, max_spend_pt=600, reserve_pt=400))
    monkeypatch.setattr(hooks, "_reset_unconfirmed_skill_cart", lambda *_: (True, "verified", obs))
    def run():
        purchase.select_and_complete(batch, prepared, inventory, original, actions, 720, 1250)
        return batch.report
    return batch, run, inventory, prepared


def _replan(batch, monkeypatch, inv, prepared, ids, *, remaining=700, same_capture=True):
    folder = batch.output
    packet = {**inv, "packet_sha256": "replanned"}
    if not same_capture:
        packet["capture_binding"] = {"capture_sha256": "other"}
    plan = _plan(ids, remaining)
    for key, obj in [("packet", packet), ("plan", plan), ("planner", {"batch_plan": plan})]:
        (folder / key).write_text(json.dumps(obj), encoding="utf-8")
    result = dict(prepared, status="ready", inventory_path=folder / "packet",
                  batch_plan_path=folder / "plan", planner_report_path=folder / "planner",
                  target_diagnostic=_diagnostic(["a", "b", "d"]))
    replan = Mock(return_value=result)
    monkeypatch.setattr(batch.hooks, "apply_race_preference", replan)
    return replan


@pytest.mark.parametrize("retry", [["gw", "a", "b", "d"], ["a", "b"]])
def test_replan_replaces_missing_source_or_removes_dependent(tmp_path, monkeypatch, worker, retry):
    batch, run, inv, prepared = _fixture(tmp_path, monkeypatch, worker)
    replan = _replan(batch, monkeypatch, inv, prepared, retry, remaining=700 if "gw" in retry else 1070)
    result = run()
    assert result["selected_action_ids"] == retry
    assert result["ok"] and batch.api.select.call_count == 2
    assert batch.api.select.call_args.kwargs["expected_inventory_sha256"] == "replanned"
    assert set(replan.call_args.args[3]["excluded_skill_ids"]) == {"earlier", "c"}
    assert batch.context["excluded_skill_ids"] == ["earlier"]
    assert batch.api.complete.call_count == 1


@pytest.mark.parametrize("ids,remaining,same_capture", [
    (["gw", "a", "b"], 790, True),
    (["gw", "a", "b", "c", "d"], 650, True),
    (["a", "b"], 1070, False),
    (["gw", "a", "b", "d"], 620, True),
    ([], 1250, True),
])
def test_unusable_replan_never_opens_confirmation(tmp_path, monkeypatch, worker,
                                                    ids, remaining, same_capture):
    batch, run, inv, prepared = _fixture(tmp_path, monkeypatch, worker)
    _replan(batch, monkeypatch, inv, prepared, ids, remaining=remaining, same_capture=same_capture)
    result = run()
    assert batch.api.select.call_count == 1
    batch.api.complete.assert_not_called()
    assert result["ok"] and not result["purchase_may_have_occurred"]
    assert result["remaining_skill_points"] == 1250 and not result["selected_action_ids"]


def test_already_owned_source_needs_no_replan(tmp_path, monkeypatch, worker):
    batch, run, _, _ = _fixture(tmp_path, monkeypatch, worker, required=("a", "b"))
    replan = Mock(side_effect=AssertionError("unaffected bundle"))
    monkeypatch.setattr(batch.hooks, "apply_race_preference", replan)
    result = run()
    assert result["ok"] and result["selected_action_ids"] == ["gw", "a", "b"]
    assert batch.api.complete.call_count == 1
    replan.assert_not_called()


def test_missing_bundle_proof_cannot_be_dropped(tmp_path, monkeypatch, worker):
    batch, run, inv, prepared = _fixture(tmp_path, monkeypatch, worker)
    replan = _replan(batch, monkeypatch, inv, prepared, ["gw", "a", "b"])
    replan.return_value["target_diagnostic"]["groundwork_bundles"].clear()
    result = run()
    batch.api.complete.assert_not_called()
    assert batch.api.select.call_count == 1
    assert result["selection_retry_rejected"] == "prerace_retry_bundle_unverified"


def test_real_preference_path_excludes_failed_source_without_recapture(tmp_path, monkeypatch, worker):
    batch, run, inv, prepared = _fixture(tmp_path, monkeypatch, worker)
    original_policy = batch.hooks._target_policy()
    desired = ["gw", "a", "b", "d"]
    diagnostic = _diagnostic(desired[1:])

    def stage(base, inventory, catalog, *, context, year):
        assert inventory["allowed_action_ids"] == desired
        return base, diagnostic

    def replan(**kwargs):
        avoided = [r["selector"]["value"] for r in kwargs["preference_profile"]["rules"]
                   if r["mode"] == "avoid"]
        assert sorted(avoided) == ["c", "earlier"]
        assert kwargs["source_report_path"] == prepared["planner_report_path"]
        return _plan(desired, 700)

    def publish(output, plan, manifest):
        assert manifest == {"group": "original"}
        for name, value in [("plan", plan), ("inv", {**inv, "packet_sha256": "new"}),
                            ("review", {"batch_plan": plan})]:
            (output / name).write_text(json.dumps(value), encoding="utf-8")
        return dict(prepared, status="ready", batch_plan_path=output / "plan",
                    inventory_path=output / "inv", planner_report_path=output / "review")

    for key, value in (("inventory_path", inv), ("capture_manifest_path", {"group": "original"})):
        prepared[key] = tmp_path / key
        prepared[key].write_text(json.dumps(value), encoding="utf-8")
    catalog = tmp_path / "catalog"
    catalog.write_text("{}", encoding="utf-8")
    batch.context.update(planner_catalog=catalog, larc_year=3, policy={"max_purchase_count": 5})
    batch.context["arc_policy"]["mode"] = "tiered_ladder"
    monkeypatch.setattr(original_policy, "stage_skill_preference", stage)
    monkeypatch.setattr(batch.hooks, "_target_policy", lambda: original_policy)
    batch.api.load_preference = batch.hooks._read
    batch.api.replan = replan
    batch.api.publish = publish
    batch.device.capture = Mock(side_effect=AssertionError("unexpected recapture"))
    result = run()
    assert result["ok"] and result["selected_action_ids"] == desired
    batch.api.complete.assert_called_once()
