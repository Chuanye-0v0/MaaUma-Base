"""Offline regressions for terminal selection retry diagnostics and repeat-drift exclusion."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACER = ROOT / "pacer/backend"
BACKEND = ROOT / "backend"


def _load_session():
    if str(PACER) not in sys.path:
        sys.path.insert(0, str(PACER))
    from scripts import skill_learning_session as sls
    return sls


@pytest.mark.parametrize("case", ["verified","wrong_pt","purchase","ledger","retry","wrong_page","confirmation"])
def test_reverse_row_missing_after_selection_has_one_verified_forward_path(tmp_path,case,monkeypatch):
    from unittest.mock import Mock, patch
    from _backend_isolation import backend_imports
    with backend_imports(PACER), patch("time.sleep"):
        from scripts import larc_d1_skill_worker as worker
        def store(name, obj):
            path=tmp_path/name
            path.write_text(json.dumps(obj),encoding="utf8")
            return str(path)
        ids=["cn:技能甲","cn:技能乙","cn:开始行动"]
        plan=dict(selected_action_ids=ids,initial_skill_points=3631,expected_remaining_skill_points=2911,
                  reverse_scroll_shifts=[360,360],plan_sha256="reverse")
        prepared=dict(status="ready", inventory_path=store("i",dict(packet_sha256="i")),
                      batch_plan_path=store("p",plan),planner_report_path=store("r",dict(batch_plan=plan)),
                      capture_manifest_path="unused")
        fail=dict(schema_version="uma.autonomous_skill_purchase_preflight.v1", tap_count=2,
                  stop_reason="planned_row_identity_mismatch:cn:开始行动", confirmation_opened=case=="confirmation",
                  purchase_may_have_occurred=case=="purchase", selection_ledger_path="path" if case=="ledger" else None)
        selected=dict(confirmation_opened=True,stop_reason="confirmation_opened")
        api=NS(prepare=Mock(return_value=prepared),apply_race_preference=lambda *_:prepared,
               validate=lambda *_:(True,None),canonical_plan_sha256=lambda *_:"forward",token="offline",
               select=Mock(side_effect=[fail,selected]),complete=Mock())
        empty=dict(page="other" if case=="wrong_page" else "skills",endpoint="offline",actions={},
                   skill_cart_disabled=True,current_skill_points=3630 if case=="wrong_pt" else 3631)
        staged=dict(empty,page="skills",current_skill_points=3046,skill_cart_disabled=False,
                    actions=dict(reset_skill_selection=dict(point=[92,870])))
        batch=tmp_path/"learn/s/batch_001"
        tx=batch/"transaction"
        dev=Mock(skill_run_root=tmp_path/"learn",output_dir=batch/"capture")
        dev.capture.side_effect=[staged]+[empty]*5
        report={}
        def invoke():
            return worker._learn_race_skills(api,dev,tx,dict(turn_id="t",policy={"max_purchase_count":24},
                external_skill_db_path="unused"),None,3631,expected_endpoint="offline",report_sink=report,
                allow_cart_retry=case!="retry")
        if case!="verified":
            with pytest.raises(ValueError):
                invoke()
            assert api.select.call_count==1 and not api.complete.called
            if case in ("purchase","ledger","confirmation"):
                assert not dev.command.called
            return
        # Run the installed bridge's real scope gate. Intercept only the downstream verification and input.
        monkeypatch.setenv("UMA_PUBLIC_ENDPOINT","127.0.0.1:65535")
        with backend_imports(PACER/"bridges/skills/backend"):
            from core.autonomous_training import harvest_skills as harvest
        root=tx/"selection_forward_after_reset_run"
        (root/"live_capture").mkdir(parents=True)
        selected.update(selection_ledger_path=store(root/"selection_ledger.json",{}),
                        selection_ledger_frame_path=store(root/"live_capture/batch_001.png",{}))
        store(root/"selection_checkpoint.json",{})
        (tx/"confirmation").mkdir()
        store(tx/"confirmation/final_confirmation_report.json",{})
        api.complete=Mock(wraps=harvest.complete_harvest_selection)
        with patch.object(harvest,"_issue_final_confirmation",return_value=dict(
                child_plan_path=str(root/"issued/child.json"),confirmation_inputs={})) as issue, \
             patch.object(harvest,"confirm_final_skill_learning",return_value=dict(
                stop_reason="final_confirmation_probe_complete",final_confirmation_performed=True)) as confirm, \
             patch.object(harvest,"close_and_return_harvest_selection",return_value=dict(
                ok=True,remaining_skill_points=2911)) as close:
            assert invoke()["ok"] and api.complete.call_count==1 and api.select.call_count==2
            assert issue.call_count==confirm.call_count==close.call_count==1
            assert issue.call_args.kwargs["project_root"]==confirm.call_args.kwargs["project_root"]==root
            assert dev.command.call_count==1
        assert api.complete.call_args.args[2]==root
        first,second=api.select.call_args_list
        assert first.kwargs["session_id"]!=second.kwargs["session_id"]
        forward=json.loads(Path(second.kwargs["plan_path"]).read_bytes())
        assert forward["selected_action_ids"]==ids and "reverse_scroll_shifts" not in forward
        assert report["selection_cart_resets"][0]["ok"]


@pytest.mark.parametrize("backend",[BACKEND,PACER/"bridges/skills/backend"])
def test_reset_forward_selection_scope_stays_in_current_batch(tmp_path,monkeypatch,backend):
    from unittest.mock import Mock, patch
    from _backend_isolation import backend_imports
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT","127.0.0.1:65535")
    with backend_imports(backend):
        from core.autonomous_training import harvest_skills as harvest
        run=tmp_path/"learn"
        tx=run/"s/batch_002/transaction"
        stale=run/"s/batch_001/transaction"
        root=tx/"selection_forward_after_reset_run"
        dev=Mock(skill_run_root=run,output_dir=tx.parent/"capture")
        def selection(folder):
            (folder/"live_capture").mkdir(parents=True,exist_ok=True)
            for name in ("selection_checkpoint.json","selection_ledger.json","live_capture/batch_001.png"):
                (folder/name).touch()
            return dict(confirmation_opened=True,stop_reason="confirmation_opened",
                        selection_ledger_path=str(folder/"selection_ledger.json"),
                        selection_ledger_frame_path=str(folder/"live_capture/batch_001.png"))
        current=selection(root)
        old=selection(stale/root.name)
        with patch.object(harvest,"_issue_final_confirmation",return_value={"stop_reason":"selection_artifacts_invalid"}) as issue, \
             patch.object(harvest,"confirm_final_skill_learning") as confirm:
            def invoke(batch,folder,receipt):
                return harvest.complete_harvest_selection(dev,batch,folder,receipt,{"ok":False},90,3,None,"offline")
            for batch,folder,receipt in [
                    (tx,tx/(root.name+"_old"),selection(tx/(root.name+"_old"))),
                    (tx,stale/root.name,old),(stale,stale/root.name,old),(tx,root,old),
                    (tx,root,dict(current,selection_ledger_frame_path=old["selection_ledger_frame_path"])),
                    (tx,root,dict(current,confirmation_opened=False))]:
                assert invoke(batch,folder,receipt)["reason"]=="selection_outside_skill_batch"
            issue.assert_not_called()
            assert invoke(tx,root,current)["reason"]=="selection_artifacts_invalid"
            issue.assert_called_once()
            confirm.assert_not_called()
            dev.command.assert_not_called()


@pytest.mark.parametrize("size",[9,12])
def test_unlisted_rank_overlap_keeps_broad_alternative(size):
    from _backend_isolation import backend_imports
    with backend_imports(PACER):
        from core.auto_trainer.larc_target_skills import _compiler
        cm=_compiler()
        def evaluate(node, values):
            return all(values['order']>=t['value'] for t in node["all"])
        def marginal(style):
            return cm.marginal_rank_only(master, dict(style=style,field_size=size),{},evaluate)
        master=dict(activation_branches=[dict(condition_ast=dict(variable="order_rate",value=30))])
        assert marginal('leader') and not marginal('betweener') and not marginal('any')
        master['activation_branches'].append(dict(condition_ast=dict(constant=True)))
        assert not marginal('leader')


def test_skill_batch_purchase_executor_dual_parity():
    a = (BACKEND / "core/skill_batch_purchase_executor.py").read_bytes().replace(b"\r\n", b"\n")
    b = (PACER / "bridges/skills/backend/core/skill_batch_purchase_executor.py").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(a).hexdigest() == hashlib.sha256(b).hexdigest()


def test_executor_records_safe_failure_diagnostics_on_post_tap_drift():
    from _backend_isolation import backend_imports
    with backend_imports(PACER / "bridges/skills/backend"):
        from core.skill_batch_purchase_executor import SkillBatchPurchaseExecutor
        from core.skill_batch_purchase import build_skill_inventory_packet, build_skill_batch_plan

        binding = dict(schema_version="uma.skill_capture_binding.v1", turn_id="t", capture_sha256="a" * 64,
                       captured_at_unix_ms=1000, expires_at_unix_ms=301000,
                       page_hashes=[dict(name="page_00.png", sha256="b" * 64)])
        obs = [dict(
            skill_id="cn:全神贯注", display_cost=120, recognition_confidence=0.98, cost_basis="observed_final",
            observed_discount_percent=20,
            identity_binding=dict(status="auto_confirmed", confidence=0.98, margin=0.65, evidence_dimensions=4),
            source_evidence=[dict(source_page="capture/page_00.png", page_index=0, row_index=0,
                                  row_bbox=[30, 480, 690, 645], fragment_only=False)])]
        inv = build_skill_inventory_packet(
            capture_binding=binding,
            planner_observation=dict(schema_version="uma.skill_planner_observation.v1",
                                     current_skill_pt=1000, available_skills=obs),
            planner_plan=dict(purchases=[], resource_checks=dict(uses_skill_points_only=True, uses_carrots=False,
                                                                uses_clocks=False, uses_paid_currency=False)),
            build_context=dict(target_mode="parent"))
        plan = build_skill_batch_plan(inventory=inv, selected_action_ids=["cn:全神贯注"], decision_source="local_auto")

        seq = {"n": 0}
        class DriftAdapter:
            def rewind_to_top(self, _max): return True
            def tap_plus(self, _ctrl, _aid): seq["tapped"] = seq.get("tapped", 0) + 1
            def persist_checkpoint(self, _cp): pass
            def capture_page(self, _ids):
                seq["n"] += 1
                sha = f"{seq['n']:064x}"
                return dict(
                    fresh=True, frame_sha256=sha,
                    page_kind="skill_acquisition", screen_kind="skill_acquisition",
                    currency_scope="skill_points_only", dangerous_resource_flags=[],
                    current_skill_points=1000, # never dropped after tap!
                    rows=[dict(item_id="cn:全神贯注", row_index=0, observed_final_cost=120,
                               observed_discount_percent=20, selected=False, plus_available=True,
                               plus_control={"x": 600, "y": 540, "bbox": [580, 520, 620, 560]})],
                )
        ex = SkillBatchPurchaseExecutor(
            inventory=inv, plan=plan, adapter=DriftAdapter(),
            mode="live", execute=True, safety_token="UG_PARENT_SKILL_BATCH_PURCHASE",
            expected_inventory_sha256=inv["packet_sha256"], expected_plan_sha256=plan["plan_sha256"],
            now_unix_ms=2000,
        )
        res = ex.run_selection()
        assert res.stop_reason == "current_skill_points_drift"
        assert res.confirmation_opened is False
        assert seq["tapped"] == 2 # 1 initial + 1 single-row relocated retry, never loops
        assert res.failure_diagnostics is not None
        assert res.failure_diagnostics["stage"] == "post_tap_verify"
        assert res.failure_diagnostics["expected_pt"] == 880
        assert res.failure_diagnostics["observed_pt"] == 1000


def test_r3_relocates_shifted_plus_once_and_refuses_unsafe_retaps():
    from _backend_isolation import backend_imports
    with backend_imports(PACER / "bridges/skills/backend"):
        from core.skill_batch_purchase_executor import SkillBatchPurchaseExecutor
        from core.skill_batch_purchase import build_skill_inventory_packet, build_skill_batch_plan

        binding = dict(schema_version="uma.skill_capture_binding.v1", turn_id="t", capture_sha256="a" * 64,
                       captured_at_unix_ms=1000, expires_at_unix_ms=301000,
                       page_hashes=[dict(name="page_00.png", sha256="b" * 64)])
        obs = [dict(
            skill_id="cn:全神贯注", display_cost=255, recognition_confidence=0.98, cost_basis="observed_final",
            observed_discount_percent=0,
            identity_binding=dict(status="auto_confirmed", confidence=0.98, margin=0.65, evidence_dimensions=4),
            source_evidence=[dict(source_page="capture/page_00.png", page_index=0, row_index=0,
                                  row_bbox=[30, 570, 690, 730], fragment_only=False)])]
        inv = build_skill_inventory_packet(
            capture_binding=binding,
            planner_observation=dict(schema_version="uma.skill_planner_observation.v1",
                                     current_skill_pt=2523, available_skills=obs),
            planner_plan=dict(purchases=[], resource_checks=dict(uses_skill_points_only=True, uses_carrots=False,
                                                                uses_clocks=False, uses_paid_currency=False)),
            build_context=dict(target_mode="parent"))
        plan = build_skill_batch_plan(inventory=inv, selected_action_ids=["cn:全神贯注"], decision_source="local_auto")

        # Positive: row shifts 40px (y=650 -> y=610), Pt unchanged (2523), re-taps NEW coord once and succeeds!
        taps = []
        seq = {"n": 0}
        class ShiftedAdapter:
            def rewind_to_top(self, _max): return True
            def persist_checkpoint(self, _cp): pass
            def open_confirmation(self, _ctrl): seq["confirmed"] = True
            def tap_plus(self, ctrl, _aid): taps.append((ctrl["x"], ctrl["y"]))
            def capture_page(self, _ids):
                seq["n"] += 1
                sha = f"{seq['n']:064x}"
                if len(taps) == 0:
                    return dict(fresh=True, frame_sha256=sha, page_kind="skill_acquisition",
                                screen_kind="skill_acquisition", currency_scope="skill_points_only",
                                dangerous_resource_flags=[], current_skill_points=2523,
                                rows=[dict(item_id="cn:全神贯注", row_index=0, observed_final_cost=255,
                                           observed_discount_percent=0, selected=False, plus_available=True,
                                           plus_control={"x": 650, "y": 650, "bbox": [630, 630, 670, 670]})])
                if len(taps) == 1:
                    # Tap missed because row shifted up 40px to y=610; Pt strictly unchanged
                    return dict(fresh=True, frame_sha256=sha, page_kind="skill_acquisition",
                                screen_kind="skill_acquisition", currency_scope="skill_points_only",
                                dangerous_resource_flags=[], current_skill_points=2523,
                                rows=[dict(item_id="cn:全神贯注", row_index=0, observed_final_cost=255,
                                           observed_discount_percent=0, selected=False, plus_available=True,
                                           plus_control={"x": 650, "y": 610, "bbox": [630, 590, 670, 630]})])
                # Relocated tap succeeded!
                return dict(fresh=True, frame_sha256=sha, page_kind="skill_acquisition",
                            screen_kind="skill_acquisition", currency_scope="skill_points_only",
                            dangerous_resource_flags=[], current_skill_points=2268,
                            selected_item_ids=["cn:全神贯注"], selected_total=255,
                            remaining_skill_points=2268, remaining_points_semantics="post_selection",
                            green_confirm_control={"x": 360, "y": 1180, "bbox": [240, 1140, 480, 1220]},
                            rows=[dict(item_id="cn:全神贯注", row_index=0, observed_final_cost=255,
                                       observed_discount_percent=0, selected=True, plus_available=False,
                                       plus_control={"x": 650, "y": 610, "bbox": [630, 590, 670, 630]})])
        res = SkillBatchPurchaseExecutor(
            inventory=inv, plan=plan, adapter=ShiftedAdapter(),
            mode="live", execute=True, safety_token="UG_PARENT_SKILL_BATCH_PURCHASE",
            expected_inventory_sha256=inv["packet_sha256"], expected_plan_sha256=plan["plan_sha256"],
            now_unix_ms=2000,
        ).run_selection()
        assert res.confirmation_opened is True
        assert taps == [(650, 650), (650, 610)]

        # Negative cases: MUST NOT re-tap (taps stays length 1)
        for label, bad_pt, bad_cost, bad_sel in [
            ("pt_changed", 2400, 255, False),
            ("price_changed", 2523, 290, False),
            ("already_selected", 2523, 255, True),
        ]:
            neg_taps = []
            neg_seq = {"n": 0}
            class NegAdapter:
                def rewind_to_top(self, _max): return True
                def persist_checkpoint(self, _cp): pass
                def tap_plus(self, ctrl, _aid): neg_taps.append((ctrl["x"], ctrl["y"]))
                def capture_page(self, _ids):
                    neg_seq["n"] += 1
                    sha = f"{neg_seq['n']:064x}"
                    if len(neg_taps) == 0:
                        return dict(fresh=True, frame_sha256=sha, page_kind="skill_acquisition",
                                    screen_kind="skill_acquisition", currency_scope="skill_points_only",
                                    dangerous_resource_flags=[], current_skill_points=2523,
                                    rows=[dict(item_id="cn:全神贯注", row_index=0, observed_final_cost=255,
                                               observed_discount_percent=0, selected=False, plus_available=True,
                                               plus_control={"x": 650, "y": 650, "bbox": [630, 630, 670, 670]})])
                    return dict(fresh=True, frame_sha256=sha, page_kind="skill_acquisition",
                                screen_kind="skill_acquisition", currency_scope="skill_points_only",
                                dangerous_resource_flags=[], current_skill_points=bad_pt,
                                rows=[dict(item_id="cn:全神贯注", row_index=0, observed_final_cost=bad_cost,
                                           observed_discount_percent=0, selected=bad_sel, plus_available=not bad_sel,
                                           plus_control={"x": 650, "y": 610, "bbox": [630, 590, 670, 630]})])
            neg_res = SkillBatchPurchaseExecutor(
                inventory=inv, plan=plan, adapter=NegAdapter(),
                mode="live", execute=True, safety_token="UG_PARENT_SKILL_BATCH_PURCHASE",
                expected_inventory_sha256=inv["packet_sha256"], expected_plan_sha256=plan["plan_sha256"],
                now_unix_ms=2000,
            ).run_selection()
            assert neg_res.stop_reason == "current_skill_points_drift", label
            assert len(neg_taps) == 1, label


def test_build_safe_selection_diagnostics_redacts_private_fields(tmp_path):
    sls = _load_session()
    wdir = tmp_path / "batch_003"
    cp = wdir / "transaction/selection/selection_checkpoint.json"
    cp.parent.mkdir(parents=True)
    cp.write_text(json.dumps({
        "status": "selection_unverified",
        "pending_group_ids": ["cn:烈风一闪"],
    }), encoding="utf-8")
    worker = {
        "reason": "ValueError:race_skill_confirmation_not_opened:current_skill_points_drift",
        "purchase_executed": False,
        "confirmation_opened": False,
        "returned_after_unconfirmed_selection": True,
        "before": {"current_skill_points": 1518},
        "after_return_points": 1518,
        "selection_result": {
            "stop_reason": "current_skill_points_drift",
            "failure_diagnostics": {
                "stage": "post_tap_verify",
                "expected_pt": 1398,
                "observed_pt": 1518,
            },
        },
    }
    report = {"selection_retry_batches": [{"batch": "secret/path/127.0.0.1:16384"}]}
    diag = sls.build_safe_selection_diagnostics(report, worker, wdir / "worker_report.json", excluded_skill_ids=["cn:烈风一闪"])
    assert diag == {
        "code": "current_skill_points_drift",
        "stage": "post_tap_verify",
        "batch": "batch_003",
        "skill_name": "烈风一闪",
        "expected_pt": 1398,
        "observed_pt": 1518,
        "retry_count": 1,
        "undo_status": "undone_pt_unchanged",
        "excluded_count": 1,
    }
    # Numeric DB IDs and paths/endpoints are never leaked as skill_name
    assert sls._safe_skill_label("cn-db:202801") is None
    assert sls._safe_skill_label("C:\\Users\\secret\\foo") is None
    assert sls._safe_skill_label("127.0.0.1:16384") is None


def test_checkpoint_single_pending_returns_only_single_unverified(tmp_path):
    sls = _load_session()
    wdir = tmp_path / "batch_001"
    cp = wdir / "transaction/selection/selection_checkpoint.json"
    cp.parent.mkdir(parents=True)
    cp.write_text(json.dumps({"status": "selection_unverified", "pending_group_ids": ["cn:全神贯注"]}), encoding="utf-8")
    assert sls._checkpoint_single_pending(wdir / "worker_report.json") == ("selection_unverified", "cn:全神贯注")

    cp.write_text(json.dumps({"status": "selection_unverified", "pending_group_ids": ["cn:a", "cn:b"]}), encoding="utf-8")
    assert sls._checkpoint_single_pending(wdir / "worker_report.json") == ("selection_unverified", None)

    cp.write_text(json.dumps({"status": "page_verified", "pending_group_ids": []}), encoding="utf-8")
    assert sls._checkpoint_single_pending(wdir / "worker_report.json") == ("page_verified", None)


def test_stop_report_formats_selection_diag_and_clears_on_new_run(tmp_path):
    from _backend_isolation import backend_imports
    with backend_imports(BACKEND):
        from desktop import maauma_error_feedback as fb
        from desktop import stop_evidence as se
        run_dir = tmp_path / "pacer/runs/uaf-cn/16384-20261231-083048-227/round-0004"
        run_dir.mkdir(parents=True)
        events = [
            {"kind": "career-start", "index": 4, "total": 5},
            {"kind": "skill-selection-diag", "code": "current_skill_points_drift", "stage": "post_tap_verify",
             "batch": "batch_003", "skill_name": "烈风一闪", "expected_pt": 1398, "observed_pt": 1518,
             "retry_count": 2, "undo_status": "undone_pt_unchanged", "excluded_count": 0},
            {"kind": "skill-block", "reason": "degraded"},
            {"kind": "pause", "at": "2026-12-31 12:00:00", "message": "已撤销勾选且 Pt 未扣。点「继续原局」或「继续本轮」可核对余额并重扫一次"},
        ]
        (run_dir / "trace.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")
        info, reason, _ = se.uaf_failure(tmp_path, "16384-20261231-083048-227", 4, "2026-12-31 12:00:00")
        assert reason == "已撤销勾选且 Pt 未扣。点「继续原局」或「继续本轮」可核对余额并重扫一次"
        assert info["selection_diag"]["code"] == "current_skill_points_drift"
        assert info["selection_diag"]["skill_name"] == "烈风一闪"
        assert info["selection_diag"]["expected_pt"] == 1398
        assert info["selection_diag"]["observed_pt"] == 1518


def test_r2_purchase_py_dual_parity_and_forward_diagnostics():
    a = (BACKEND / "core/autonomous_training/purchase.py").read_bytes().replace(b"\r\n", b"\n")
    b = (PACER / "bridges/skills/backend/core/autonomous_training/purchase.py").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(a).hexdigest() == hashlib.sha256(b).hexdigest()
    assert b"failure_diagnostics" in a


def test_r2_forward_fallback_checkpoint_and_strict_pt_gate(tmp_path):
    sls = _load_session()
    wdir = tmp_path / "batch_004"
    stale_cp = wdir / "transaction/selection/selection_checkpoint.json"
    fwd_cp = wdir / "transaction/selection_forward/selection_checkpoint.json"
    stale_cp.parent.mkdir(parents=True)
    fwd_cp.parent.mkdir(parents=True)
    stale_cp.write_text(json.dumps({"status": "selection_unverified", "pending_group_ids": ["cn:旧技能"]}), encoding="utf-8")
    fwd_cp.write_text(json.dumps({"status": "selection_unverified", "pending_group_ids": ["cn:正向回退技能"]}), encoding="utf-8")

    worker_fwd = {"selection_fallback_mode": "forward_scroll"}
    assert sls._checkpoint_single_pending(wdir / "worker_report.json", worker_fwd) == ("selection_unverified", "cn:正向回退技能")
    # Unknown fallback mode never falls back to stale selection/
    assert sls._checkpoint_single_pending(wdir / "worker_report.json", {"selection_fallback_mode": "unknown_mode"}) == (None, None)

    # Strict balance-unchanged gate
    safe_worker = {
        "returned_after_unconfirmed_selection": True,
        "confirmation_opened": False,
        "purchase_executed": False,
        "before": {"current_skill_points": 1518},
        "after_return_points": 1518,
    }
    assert sls._pt_unchanged_safe(safe_worker) is True
    for bad in (
        {**safe_worker, "after_return_points": 1400},
        {**safe_worker, "confirmation_opened": True},
        {**safe_worker, "purchase_executed": True},
        {**safe_worker, "returned_after_unconfirmed_selection": False},
        {**safe_worker, "after_return_points": None},
    ):
        assert sls._pt_unchanged_safe(bad) is False
        diag = sls.build_safe_selection_diagnostics({"selection_retry_batches": []}, bad, wdir / "worker_report.json", excluded_skill_ids=[])
        assert diag["undo_status"] == "unverified"


def test_r2_dual_whitelist_preview_and_intercepted_submit(tmp_path):
    import io
    from unittest.mock import patch
    from _backend_isolation import backend_imports
    with backend_imports(BACKEND):
        from desktop import maauma_error_feedback as fb
        from desktop import stop_evidence as se

        # Outbound sanitizer rejects tampered/private fields
        dirty = {
            "code": "C:\\Users\\admin\\secret",
            "stage": "Traceback (most recent call last)",
            "batch": "batch_99999_evil",
            "error_detail": "secret/trace.log",
            "undo_status": "token=sk-12345",
            "skill_name": "https://evil.example/token",
            "expected_pt": True,
            "observed_pt": 1518,
            "retry_count": 2,
            "excluded_count": 1,
        }
        cleaned = se._clean_selection_diag(dirty)
        assert cleaned == {"observed_pt": 1518, "retry_count": 2, "excluded_count": 1}
        for code, detail in (("planned_row_identity_mismatch", "target_row_missing"),
                             ("fresh_page_capture_failed", "multi_review_target_missing")):
            diag = {"code": code, "error_detail": detail}
            assert se._clean_selection_diag(diag) == diag
            assert se._clean_selection_diag(dict(diag, error_detail="secret/file")) == {"code": code}

        # Real prepare_uaf_failure preview + intercepted submit payload
        run_dir = tmp_path / "pacer/runs/uaf-cn/16384-20261231-083048-227/round-0004"
        run_dir.mkdir(parents=True)
        (tmp_path / "logs/error-feedback/drafts").mkdir(parents=True, exist_ok=True)
        events = [
            {"kind": "career-start", "index": 4, "total": 5},
            {"kind": "skill-selection-diag", "code": "current_skill_points_drift", "stage": "post_tap_verify",
             "batch": "batch_003", "skill_name": "烈风一闪", "expected_pt": 1398, "observed_pt": 1518,
             "retry_count": 2, "undo_status": "undone_pt_unchanged", "excluded_count": 1},
            {"kind": "skill-block", "reason": "degraded"},
            {"kind": "pause", "at": "2026-12-31 12:00:00", "message": "已撤销勾选且 Pt 未扣。点「继续原局」或「继续本轮」可核对余额并重扫一次"},
        ]
        (run_dir / "trace.jsonl").write_text("\n".join(json.dumps(e, ensure_ascii=False) for e in events) + "\n", encoding="utf-8")
        preview = fb.prepare_uaf_failure(tmp_path, {
            "run_id": "16384-20261231-083048-227", "round": 4,
            "paused_at": "2026-12-31 12:00:00", "app_version": "0.8.46",
        })
        text = preview["preview_text"]
        assert "已撤销勾选且 Pt 未扣" in text
        assert "学技诊断：失败码=current_skill_points_drift" in text
        assert "阶段=post_tap_verify" in text
        assert "批次=batch_003" in text
        assert "目标技能=烈风一闪" in text
        assert "预期Pt=1398" in text
        assert "实读Pt=1518" in text
        assert "127.0.0.1" not in text

        captured = {}
        class _Resp(io.BytesIO):
            status = 200
            def __enter__(self): return self
            def __exit__(self, *a): return False
        class _Opener:
            def open(self, req, timeout=20):
                captured["body"] = json.loads(req.data.decode("utf-8"))
                return _Resp(json.dumps({"ok": True, "feedback_id": "BF-11111111-2222-3333-4444-555555555555", "status": "open"}).encode("utf-8"))

        with patch.object(fb, "build_opener", return_value=_Opener()):
            fb.submit(tmp_path, preview["report_id"], preview_sha256=preview["preview_sha256"])
        submitted_msg = captured["body"].get("actual") or captured["body"].get("message") or json.dumps(captured["body"], ensure_ascii=False)
        assert "current_skill_points_drift" in submitted_msg
        assert "烈风一闪" in submitted_msg
        assert "C:\\" not in submitted_msg and "16384" not in submitted_msg

        # A 0.8.50 mixed diagnostic should still identify the failed row when
        # the user upgrades before submitting the saved stop report.
        events[1].update(code="planned_row_identity_mismatch", stage="page_base_check",
                         expected_pt=2988, observed_pt=3213, skill_name="回避失速优俊少女")
        cleaned = se._clean_selection_diag(events[1])
        assert cleaned["stage"] == "pre_tap_row_check"
        assert not {"expected_pt", "observed_pt"}.intersection(cleaned)
        events[1]["error_detail"] = "target_row_missing"
        (run_dir / "trace.jsonl").write_text(
            "".join(json.dumps(e, ensure_ascii=False) + "\n" for e in events), encoding="utf-8")
        text = fb.prepare_uaf_failure(tmp_path, {
            "run_id": run_dir.parent.name, "round": 4, "paused_at": "2026-12-31 12:00:00",
            "app_version": "0.8.50",
        })["preview_text"]
        assert "目标技能=回避失速优俊少女" in text and "行核对=target_row_missing" in text
        assert "阶段=pre_tap_row_check" in text and "预期Pt" not in text and "实读Pt" not in text
