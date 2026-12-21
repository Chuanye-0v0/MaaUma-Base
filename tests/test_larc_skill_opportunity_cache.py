"""Synthetic coverage for terminal purchase evidence and read-only skill opportunities."""

from __future__ import annotations

import hashlib
import importlib
import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

from PIL import Image
import pytest

from _backend_isolation import backend_imports


REPO = Path(__file__).resolve().parents[1]
PACER = REPO / "pacer/backend"
BRIDGE = PACER / "bridges/skills/backend"
TURN = 61
ENDPOINT = "127.0.0.1:5555"


def _write_json(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def _read_json(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


@pytest.fixture
def policy_modules():
    with backend_imports(PACER):
        yield (
            importlib.import_module("core.auto_trainer.larc_policy"),
            importlib.import_module("core.skill_batch_purchase"),
        )


def _inventory(batch, turn_id, *, skipped=(), upgrade=False):
    capture = {
        "schema_version": "uma.skill_capture_binding.v1",
        "turn_id": turn_id,
        "capture_sha256": "a" * 64,
        "captured_at_unix_ms": 1000,
        "expires_at_unix_ms": 301000,
        "page_hashes": [{"name": "page_00.png", "sha256": "b" * 64}],
    }
    available = []
    purchases = []
    for index, (sid, cost) in enumerate((("skill_a", 120), ("skill_b", 190))):
        y = 480 + 170 * index
        available.append({
            "skill_id": sid,
            "display_cost": cost,
            "recognition_confidence": 0.96,
            "cost_basis": "observed_final",
            "observed_hint_level": 2,
            "observed_discount_percent": 30,
            "identity_binding": {"status": "auto_confirmed", "confidence": 0.96,
                                 "margin": 0.55, "evidence_dimensions": 5},
            "source_evidence": [{"source_page": "capture/page_00.png", "page_index": 0,
                                 "row_index": index, "row_bbox": [30, y, 690, y + 165],
                                 "fragment_only": False}],
        })
        purchases.append({"skill_id": sid, "name": sid, "type": "speed", "rarity": "normal",
                          "display_cost": cost, "final_cost": cost, "score": 50.0,
                          "risk_flags": [], "relations": {"lower": ["skill_a"]}
                          if upgrade and sid == "skill_b" else {}})
    return batch.build_skill_inventory_packet(
        capture_binding=capture,
        planner_observation={"schema_version": "uma.skill_planner_observation.v1",
                             "current_skill_pt": 500, "owned_skills": ["already_owned"],
                             "available_skills": available, "skipped": list(skipped)},
        planner_plan={"purchases": purchases,
                      "resource_checks": {"uses_skill_points_only": True, "uses_carrots": False,
                                          "uses_clocks": False, "uses_paid_currency": False}},
        build_context={"target_mode": "race"},
    )


def _worker(root, *, selected=True, points=380):
    output = root / "terminal"
    return {"run_session_id": root.name, "turn_index": TURN,
            "turn_id": f"{root.name}_turn{TURN}_terminal_{output.name}",
            "endpoint": ENDPOINT, "ok": True, "stage": "complete", "output_dir": str(output),
            "before": {"current_skill_points": 500}, "after": {"current_skill_points": points},
            "selected_skills": [{"skill_id": "skill_a"}] if selected else [],
            "selected_action_ids": ["skill_a"] if selected else []}


def test_cache_reads_executed_inventory_and_excludes_learned_skill(policy_modules, tmp_path):
    policy, batch = policy_modules
    root = tmp_path / "run"
    worker = _worker(root)
    output = Path(worker["output_dir"])
    inventory = _inventory(batch, worker["turn_id"])
    # Preparation was incomplete, but the actual race-preference packet was complete.
    _write_json(output / "transaction/prepare/skill_inventory.packet.json",
                _inventory(batch, worker["turn_id"], skipped=[{"reason": "name_unknown"}]))
    worker["executed_inventory_path"] = _write_json(
        output / "transaction/race_preference/skill_inventory.packet.json", inventory)
    result = policy.cache_worker_skill_opportunities(root, worker)
    packet = _read_json(result["path"])
    assert result["status"] == "accepted"
    assert packet["source"]["path"] == worker["executed_inventory_path"]
    assert packet["source"]["turn_id"] == worker["turn_id"]
    assert packet["learned_skill_ids"] == ["already_owned", "skill_a"]
    state = SimpleNamespace(turn=TURN, scenario_state={"larc_skill_opportunities": packet},
                            training_options=[SimpleNamespace(raw_data={
                                "capture": {"run_session_id": root.name}})])
    assert policy.skill_budget(state)["useful_budget"] == 190
    state.turn = TURN + 5
    assert policy.skill_budget(state)["status"] == "unknown"


def test_inventory_distinguishes_invalid_and_incomplete(policy_modules, tmp_path):
    policy, batch = policy_modules
    root = tmp_path / "run"
    worker = _worker(root, selected=False, points=500)
    source = {"turn_id": worker["turn_id"]}
    inventory = _inventory(batch, worker["turn_id"], skipped=[
        {"reason": "name_unknown"}, {"reason": "name_unknown"}, {"reason": "cost_unknown"}])
    incomplete = policy.import_d1_inventory(inventory, source=source)
    assert incomplete["status"] == "unknown"
    assert incomplete["reason"] == "d1_inventory_incomplete:abstentions"
    assert incomplete["abstention_count"] == 3
    assert incomplete["abstention_reason_histogram"] == {"name_unknown": 2, "cost_unknown": 1}
    worker["executed_inventory_path"] = _write_json(
        Path(worker["output_dir"]) / "transaction/race_preference/skill_inventory.packet.json", inventory)
    result = policy.cache_worker_skill_opportunities(root, worker)
    assert result["reason"] == incomplete["reason"]
    assert result["abstention_count"] == 3
    assert _read_json(result["path"])["abstention_reason_histogram"] == incomplete["abstention_reason_histogram"]
    inventory["current_skill_points"] = 499  # Violates the canonical packet hash.
    invalid = policy.import_d1_inventory(inventory, source=source)
    assert invalid["status"] == "unknown"
    assert invalid["reason"] == "d1_inventory_invalid:packet_sha_mismatch"
    _write_json(Path(worker["executed_inventory_path"]), inventory)
    result = policy.cache_worker_skill_opportunities(root, worker)
    assert result["reason"] == invalid["reason"]
    assert _read_json(result["path"])["reason"] == invalid["reason"]


@pytest.mark.parametrize("case,reason", [
    ("unknown_ids", "post_purchase_skill_ids_unknown"),
    ("upgrade", "post_purchase_upgrade_cost_unknown"),
    ("wrong_turn", "inventory_turn_binding_mismatch"),
    ("wrong_batch", "inventory_turn_binding_mismatch"),
    ("outside_run", "inventory_outside_run"),
])
def test_cache_refuses_unverified_purchase_context(policy_modules, tmp_path, case, reason):
    policy, batch = policy_modules
    root = tmp_path / "run"
    root.mkdir()
    worker = _worker(root, selected=case != "unknown_ids")
    turn_id = "unrelated_turn" if case == "wrong_turn" else worker["turn_id"]
    if case == "wrong_batch":
        turn_id = f"{root.name}_turn{TURN}_terminal_other_batch"
    inventory = _inventory(batch, turn_id, upgrade=case == "upgrade")
    location = tmp_path if case == "outside_run" else Path(worker["output_dir"])
    worker["executed_inventory_path"] = _write_json(location / "inventory.json", inventory)
    result = policy.cache_worker_skill_opportunities(root, worker)
    assert result["status"] == "unknown"
    assert result["reason"] == reason
    assert _read_json(result["path"])["status"] == "unknown"


@pytest.mark.parametrize("selected", [True, False])
def test_inventory_reference_uses_executed_path_and_refuses_unknown_ids(
        policy_modules, tmp_path, selected):
    policy, batch = policy_modules
    root = tmp_path / "run"
    worker = _worker(root, selected=selected)
    output = Path(worker["output_dir"])
    prepared_path = _write_json(output / "transaction/prepare/skill_inventory.packet.json",
                                _inventory(batch, worker["turn_id"], skipped=[{"reason": "unresolved"}]))
    worker["executed_inventory_path"] = _write_json(
        output / "transaction/race_preference/skill_inventory.packet.json",
        _inventory(batch, worker["turn_id"]))
    worker_path = _write_json(output / "worker_report.json", worker)
    _write_json(root / "session/larc_skill_inventory_ref.json", {
        "inventory_path": prepared_path,
        "worker_report_path": worker_path,
        "source": {"run_session_id": root.name, "turn_id": worker["turn_id"],
                   "observed_turn": TURN, "valid_until_turn": TURN + 4},
    })
    packet = policy.load_skill_context(root / "session", root.name, TURN)["larc_skill_opportunities"]
    assert packet["source"]["path"] == worker["executed_inventory_path"]
    if selected:
        assert packet["status"] == "accepted"
        assert "skill_a" in packet["learned_skill_ids"]
    else:
        assert packet["status"] == "unknown"
        assert packet["reason"] == "post_purchase_skill_ids_unknown"


def _purchase_artifacts(batch, output, turn_id, *, selection="selection", preparation="prepare",
                        race=False, retry=False):
    """Model the persisted, mutually SHA-bound final confirmation chain."""
    transaction = output / "transaction"
    prepared = transaction / preparation
    inventory = _inventory(batch, turn_id)
    inventory_path = _write_json(prepared / "skill_inventory.packet.json", inventory)
    plan = batch.build_skill_batch_plan(inventory=inventory, selected_action_ids=["skill_a"],
                                        decision_source="local_auto")
    selection_root = transaction / selection
    planner = (transaction / "selection_forward_fallback/fresh_skill_dry_run.forward.report.json"
               if selection == "selection_forward" else prepared / "planner/fresh_skill_dry_run.report.json")
    _write_json(planner, {"inventory_packet": inventory, "batch_plan": plan})
    ledger = _write_json(selection_root / "selection_ledger.json", {
        "session_id": "synthetic_session", "selected_action_ids": ["skill_a"],
        "rows": [{"item_id": "skill_a", "observed_final_cost": 120}],
        "selected_total": 120, "remaining_skill_points": 380,
    })
    evidence = _write_json(selection_root / "issued/final_confirmation_evidence.json", {
        "session_id": "synthetic_session", "selection_ledger_sha256": _sha(ledger),
        "capture_binding": {"turn_id": turn_id},
    })
    child = _write_json(selection_root / "issued/promotion_plan.final_child.json", {
        "plan_id": "synthetic_plan", "input": {"current_skill_points": 500,
                                               "source_report_sha256": _sha(planner)},
        "purchases": [{"item_id": "skill_a", "observed_final_cost": 120}],
        "spent_skill_points": 120, "expected_remaining_skill_points": 380,
        "execution_promotion": {"session_id": "synthetic_session"},
        "final_authorization": {"final_evidence_sha256": _sha(evidence)},
    })
    common = {"mode": "live", "execute": True, "plan_id": "synthetic_plan", "device_action_count": 1}
    final = _write_json(transaction / "confirmation/final_confirmation_report.json", {
        **common, "actions": ["skill_purchase.final_confirm"],
        "stop_reason": "batch_final_confirmation_probe_complete", "final_confirmation_performed": True,
        "promotion_plan_path": child, "promotion_plan_sha256": _sha(child),
    })
    close_root = transaction / "close-return-retry-1" if retry else transaction
    close = _write_json(close_root / "success_close/success_close_report.json", {
        **common, "actions": ["skill_purchase.close_success"], "stop_reason": "batch_close_success_probe_complete",
        "close_success_performed": True, "child_plan_sha256": _sha(child),
        "final_confirmation_report_sha256": _sha(final),
    })
    returned = _write_json(close_root / "return_after_learning/return_after_learning_report.json", {
        **common, "actions": ["skill_purchase.return_after_purchase"], "return_performed": True,
        "stop_reason": "batch_return_after_purchase_probe_complete", "child_plan_sha256": _sha(child),
        "final_confirmation_report_sha256": _sha(final), "success_close_report_sha256": _sha(close),
        "device_endpoint": ENDPOINT, "verified_current_skill_points": 380,
    })
    return {"ok": True, "reason": "race_skill_learning_verified" if race else "harvest_skill_learning_verified",
            "remaining_skill_points": 380, "child_plan_path": child,
            "return_after_learning_report_path": returned,
            **({"executed_inventory_path": inventory_path} if race else {})}


def _completed_report(root, learned):
    report = _worker(root, selected=False)
    report["learning_result"] = learned
    report["return_proof_path"] = learned["return_after_learning_report_path"]
    report["return_proof_sha256"] = _sha(report["return_proof_path"])
    report["after"].update(page="finish_ready", endpoint=ENDPOINT)
    return report


@pytest.mark.parametrize("tamper", ["ledger", "wrong_turn", "spent", "return_proof", "planner", "close"])
def test_terminal_purchase_identities_fail_closed(policy_modules, tmp_path, tamper):
    policy, batch = policy_modules
    worker_module = importlib.import_module("scripts.larc_d1_skill_worker")
    root = tmp_path / "run"
    output = root / "terminal"
    turn_id = _worker(root)["turn_id"]
    learned = _purchase_artifacts(batch, output, "other_turn" if tamper == "wrong_turn" else turn_id)
    report = _completed_report(root, learned)
    if tamper == "ledger":
        ledger = output / "transaction/selection/selection_ledger.json"
        _write_json(ledger, {**_read_json(ledger), "selected_action_ids": ["unverified_skill"]})
    elif tamper == "spent":
        report["before"]["current_skill_points"] = 501
    elif tamper == "return_proof":
        report["return_proof_sha256"] = "0" * 64
    elif tamper == "planner":
        (output / "transaction/prepare/planner/fresh_skill_dry_run.report.json").unlink()
    elif tamper == "close":
        (output / "transaction/success_close/success_close_report.json").unlink()
    worker_module._propagate_verified_purchase(report, output)
    assert not report.get("selected_skills")
    assert not report.get("selected_action_ids")
    if tamper != "wrong_turn":
        assert policy.cache_worker_skill_opportunities(root, report)["reason"] == "post_purchase_skill_ids_unknown"


@pytest.mark.parametrize("route", ["harvest_recovery", "race", "forward", "recovery"])
def test_terminal_worker_reports_executed_purchase(policy_modules, tmp_path, monkeypatch, route):
    _, batch = policy_modules
    worker_module = importlib.import_module("scripts.larc_d1_skill_worker")
    root = tmp_path / "run"
    output = root / "terminal"
    turn_id = _worker(root)["turn_id"]
    identity = {"name": "Synthetic", "run_styles": {}}
    before = {"current_skill_points": 500, "current_stats": {}}
    _write_json(root / "progress.json", {"run_session_id": root.name, "device": ENDPOINT, "next_turn": TURN})
    catalog = _write_json(tmp_path / "catalog.json", {})
    steps = []

    class Device:
        def __init__(self, *_args, **_kwargs):
            self.context = {}

        def connect(self):
            pass

        def step(self, action_id, stop_event=None):
            steps.append(action_id)
            assert action_id == "open_skills"
            return {"performed": True, "action_id": action_id, "observation": {"page": "skills"}}

        def capture(self):
            return {"page": "finish_ready", "endpoint": ENDPOINT, "current_skill_points": 379}

    recovering = route in {"harvest_recovery", "recovery"}
    race = route != "harvest_recovery"
    selection = "selection_forward" if route in {"forward", "recovery"} else "selection"
    preparation = "race_preference" if race else "prepare"
    calls = []

    def learn(*_args, **_kwargs):
        calls.append("learn")
        assert not recovering
        return _purchase_artifacts(batch, output, turn_id, selection=selection,
                                   preparation=preparation, race=race)

    api = SimpleNamespace(Device=Device, ocr_session=lambda: nullcontext({}))
    helper = SimpleNamespace(valid_endpoint=lambda endpoint: endpoint == ENDPOINT,
                             _target_policy=lambda: importlib.import_module("core.auto_trainer.larc_target_skills"))
    monkeypatch.setattr(worker_module, "_load_d1", lambda *_args, **_kwargs: api)
    monkeypatch.setattr(worker_module, "_prerace_helper", lambda: helper)
    monkeypatch.setattr(worker_module, "_terminal", lambda *_args, **_kwargs: (before, identity))
    if route in {"race", "forward"}:
        _write_json(root / "goal.json", {"skill_timing": {"arc_policy": {
            "enabled": True, "mode": "tiered_ladder",
            "ladder": {"tiers": [{"id": "T0", "skills": ["skill_a"]}]},
        }}})
        policy_dir = root / "skill_policy"
        _write_json(policy_dir / "race_build_context.json", {"target_mode": "race", "race_profile": {"style": "leader"}})
        _write_json(policy_dir / "speed_lt1200.preference.json", {})
        inventory = _inventory(batch, turn_id)
        plan = batch.build_skill_batch_plan(inventory=inventory, selected_action_ids=["skill_a"],
                                            decision_source="local_auto")

        def apply_preference(_api, _prepared, preference_root, *_args):
            original = dict(plan, reverse_scroll_shifts={}) if route == "forward" else plan
            return {"target_diagnostic": {"enabled": True, "list_only": True, "listed_skill_ids": ["skill_a"],
                                          "eligible_skill_ids": ["skill_a"]},
                    "inventory_path": _write_json(preference_root / "skill_inventory.packet.json", inventory),
                    "batch_plan_path": _write_json(preference_root / "skill_batch.plan.json", original),
                    "planner_report_path": _write_json(preference_root / "planner/fresh_skill_dry_run.report.json",
                                                      {"inventory_packet": inventory, "batch_plan": original}),
                    "capture_manifest_path": _write_json(preference_root / "capture_manifest.json", {})}

        def forward_artifacts(_inventory, _plan, _report_path, fallback_root, **_kwargs):
            return (_write_json(fallback_root / "skill_batch.forward.plan.json", plan),
                    _write_json(fallback_root / "fresh_skill_dry_run.forward.report.json",
                                {"inventory_packet": inventory, "batch_plan": plan}), plan)

        def select(**kwargs):
            name = kwargs["output_dir"].name
            calls.append(name)
            assert Path(kwargs["inventory_path"]).parent.name == "race_preference"
            if route == "forward" and name == "selection":
                return {"confirmation_opened": False, "stop_reason": "reverse_rejected", "tap_count": 0}
            return {"confirmation_opened": True, "stop_reason": "confirmation_opened"}

        def complete(_device, _output, selection_root, selected, *_args):
            assert selection_root.name == selection
            assert selected["confirmation_opened"] is True
            return learn()

        api.prepare = lambda *_args, **_kwargs: {"status": "ready"}
        api.apply_race_preference = apply_preference
        api.validate = lambda *_: (True, "ok")
        api.canonical_plan_sha256 = batch._canonical_plan_sha256
        api.select, api.complete = select, complete
        api.token = "synthetic"
        helper._is_zero_input_selection_rejection = lambda selected: selected["tap_count"] == 0
        helper._write_forward_fallback_artifacts = forward_artifacts
    if recovering:
        learned = _purchase_artifacts(batch, output, turn_id, selection=selection,
                                      preparation=preparation, race=race, retry=True)
        # Legacy recovery has no executed-inventory field: infer from actual child binding.
        learned.pop("executed_inventory_path", None)
        saved = _completed_report(root, learned)
        saved.update(ok=False, stage="verify_terminal")
        _write_json(output / "worker_report.json", saved)
    report = worker_module.run_skill_batch(
        d1_root=tmp_path / "d1", run_root=root, output_dir=output, turn_id=turn_id,
        resolver_catalog=Path(catalog), planner_catalog=Path(catalog), external_skill_db_path=Path(catalog),
        endpoint=ENDPOINT, execute=True, resume_confirmed_return=recovering,
    )
    assert report["ok"] is True, report.get("reason")
    assert report["selected_action_ids"] == ["skill_a"]
    assert report["selected_skills"][0]["skill_id"] == "skill_a"
    assert report["selected_skills"][0]["display_cost"] == 120
    assert report["remaining_skill_points"] == 380
    assert report["after"]["observed_current_skill_points"] == 379
    inventory_path = output / "transaction" / preparation / "skill_inventory.packet.json"
    assert Path(report["executed_inventory_path"]) == inventory_path
    assert _read_json(output / "worker_report.json")["selected_action_ids"] == ["skill_a"]
    assert report["opportunity_cache"]["status"] == "accepted"
    assert calls == {"harvest_recovery": [], "race": ["selection", "learn"],
                     "forward": ["selection", "selection_forward", "learn"], "recovery": []}[route]
    assert steps == ([] if recovering else ["open_skills"])


@pytest.mark.parametrize("backend", [REPO / "backend", BRIDGE], ids=["main", "bridge"])
@pytest.mark.parametrize("rgb,color", [
    ((220, 30, 20), "red"), ((220, 20, 35), "red"),
    ((255, 180, 0), "yellow"), ((50, 180, 60), "green"), ((20, 80, 220), "blue"),
    ((220, 220, 220), None),
])
def test_icon_color_and_conflicts(tmp_path, backend, rgb, color):
    with backend_imports(backend):
        resolver = importlib.import_module("core.skill_name_resolver")
        icon = tmp_path / "icon.png"
        Image.new("RGB", (40, 40), rgb).save(icon)
        assert resolver._classify_icon_color(icon) == color
        if color is None:
            return
        manifest = {"skills": [{"name": "Sample", "description": "Example effect", "rarity": "normal",
                                "cost": 100, "discount_percent": 0, "acquired": False,
                                "icon_crop": str(icon)}]}
        candidate = {"skill_id": "sample", "name": "Sample", "description": "Example effect",
                     "rarity": "normal", "icon_color": color, "base_cost": 100}
        resolved = resolver.resolve_skill_manifest(manifest, [candidate])["skills"][0]
        assert resolved["icon_category"] == color
        assert resolved["skill_id"] == "sample"
        assert resolved["name_resolution"]["status"] == "auto_confirmed"
        assert resolved["name_resolution"]["candidates"][0]["hard_conflicts"] == []
        candidate["icon_color"] = "yellow" if color != "yellow" else "red"
        rejected = resolver.resolve_skill_manifest(manifest, [candidate])["skills"][0]
        assert rejected["skill_id"] is None
        assert rejected["name_resolution"]["status"] == "needs_review"
        assert rejected["name_resolution"]["candidates"][0]["hard_conflicts"] == ["icon_color"]
