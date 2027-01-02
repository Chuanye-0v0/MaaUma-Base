"""Recovery may finish a confirmed purchase, but cannot initiate another one."""
import contextlib
import hashlib
import json
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
from _backend_isolation import backend_imports


@pytest.fixture(scope="module")
def api():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from scripts import larc_autonomy_skills as outer, larc_d1_skill_worker as worker
        from scripts import skill_learning_session as session
        from core.career_runtime.finish import FreeFinish
        from core.auto_trainer import larc_target_skills as policies
        yield SimpleNamespace(**locals())


def write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


@pytest.fixture
def batch(tmp_path):
    root = tmp_path / "career"
    src = tmp_path / "d1"
    catalogs = src / "data/skills/cn-20260916"
    out = root / "s/batch_002"
    endpoint = "127.0.0.1:16448"
    turn = f"{root.name}_turn61_terminal_batch_002"
    write(root / "progress.json", dict(run_session_id=root.name, next_turn=61, device=endpoint))
    binding = dict(run_session_id=root.name, endpoint=endpoint, turn_id=turn, output_dir=str(out))
    args = dict(d1_root=src, run_root=root, output_dir=out, turn_id=turn, endpoint=endpoint, execute=True,
                resolver_catalog=write(catalogs / "cn_skill_resolver_catalog.json", {}),
                planner_catalog=write(catalogs / "cn_skill_planner_catalog.json", {}),
                external_skill_db_path=write(tmp_path / "db.json", {}))
    return SimpleNamespace(root=root, out=out, args=args, binding=binding, path=out / "worker_report.json")


@pytest.mark.parametrize("status,reason", [
    ("blocked","optimizer_state_limit_exceeded"), ("ready","missing_plan_paths")
])
def test_terminal_preference_block_preserves_reason_without_buying(api, batch, status, reason):
    first = dict(status="ready", inventory_path="must-not-read", batch_plan_path="must-not-buy")
    result = dict(status=status, reason=reason, tap_count=0, purchase_executed=False)
    planner = SimpleNamespace(prepare=Mock(return_value=first), apply_race_preference=Mock(return_value=result),
                              select=Mock(side_effect=AssertionError("no unfiltered purchase")))
    sink = {}
    device = Mock()
    with pytest.raises(ValueError, match="race_skill_preference_failed:"+reason):
        api.worker._learn_race_skills(planner, device, batch.out, {}, None, 1518, report_sink=sink)
    assert sink["prepare_result"]==result and sink["purchase_executed"] is False
    assert sink["skill_step"] == "plan"
    assert sink["confirmation_opened"] is False and not device.mock_calls
    planner.select.assert_not_called()


@pytest.mark.parametrize("case", ["scan","different_balance","selection","confirmation","different_worker","input","ready","other_device"])
def test_resume_from_skill_list_is_only_for_last_readonly_worker(api,batch,monkeypatch,case):
    root=batch.root
    endpoint=batch.args["endpoint"]
    write(root/"progress.json",dict(run_session_id=root.name,scenario_id="uaf",next_turn=61,device=endpoint))
    first=batch.out.parent/"batch_001"/"worker_report.json"
    write(first,dict(batch.binding,ok=True,stage="complete",output_dir=str(first.parent),
                     turn_id=batch.binding["turn_id"].replace("002","001"),after={"current_skill_points":1518}))
    old=first.read_bytes()
    write(batch.path,dict(batch.binding,ok=False,stage="learning_pending",reason="KeyError:'inventory_path'",
                          before=dict(current_skill_points=1518)))
    write(batch.out/"transaction/prepare/skill_prepare.report.json",dict(status="ready",purchase_executed=False,tap_count=0))
    write(batch.out/"transaction/race_preference/skill_prepare.report.json",
          dict(status="blocked",reason="optimizer_state_limit_exceeded",purchase_executed=False,tap_count=int(case=="input")))
    write(batch.out/"capture/1-receipt.json",dict(endpoint=endpoint,action_id="open_skills",performed=True))
    if case in {"selection","confirmation"}:
        (batch.out/"transaction"/case).mkdir()
    common=dict(run_session_id=root.name,device=endpoint,turn_index=61)
    report=write(batch.out.parent/"report.json",dict(common,scenario="uaf",ready_to_finish=case=="ready",
        batches=[str(first),str(first if case=="different_worker" else batch.path)],
        remaining_skill_points=1520 if case=="different_balance" else 1518))
    if case=="other_device":common["device"]="127.0.0.1:65535"
    write(root/"session/terminal_skills.json",dict(common,status="ready" if case=="ready" else "pending",
        report_path=str(report),worker_report_path=str(batch.path)))
    monkeypatch.setattr(api.policies,"policy_from_run",lambda root:{"enabled":False})
    dispatch=Mock(side_effect=RuntimeError("offline_dispatch"))
    result,code=api.session.run_terminal_skills(run_root=root,output_dir=root/"s",
        d1_root=batch.args["d1_root"],external_skill_db_path=batch.args["external_skill_db_path"],
        adb_port=16448,scenario="uaf",resume_from_skills=True,process_runner=dispatch,
        resolve_runtime=lambda: SimpleNamespace(executable="fixture"),ocr_environment=lambda *a,**kw:{})
    assert code==2 and first.read_bytes()==old
    if case=="scan":
        dispatch.assert_called_once()
        argv=dispatch.call_args.args[0]
        assert argv[argv.index("--resume-readonly-prepare")+1]==str(batch.path)
        assert argv[argv.index("--turn-id")+1].endswith("batch_003")
        assert result["readonly_prepare_recoveries"][-1]["purchase_replayed"] is False
    else:
        dispatch.assert_not_called()
        assert not (root/"s3").exists()


@pytest.mark.parametrize('case', ['scan', 'timeout', 'wrong_binding', 'unknown_step', 'planner', 'row'])
def test_failed_batch_evidence_is_local_to_one_attempt(api, batch, monkeypatch, case):
    root=batch.root
    endpoint=batch.args['endpoint']
    write(root/'progress.json', dict(run_session_id=root.name, scenario_id='uaf', next_turn=61, device=endpoint))
    monkeypatch.setattr(api.policies, 'scenario_skill_catalog', lambda *args,**kw: batch.args['planner_catalog'].parent)
    monkeypatch.setattr(api.policies, 'policy_from_run', lambda _: {'enabled':True})
    monkeypatch.setattr(api.policies, 'list_only_policy', lambda *args,**kw: {'enabled':True})

    def offline_worker(argv, **kwargs):
        assert kwargs['total_timeout'] == 900.0 and kwargs['startup_timeout'] == 35.0
        folder=Path(argv[argv.index('--output-dir')+1])
        reason = 'in_progress' if case=='timeout' else 'RuntimeError:skill_bottom_settlement_unverified'
        step = 'unknown' if case=='unknown_step' else 'scan'
        fields = {}
        if case in ('planner', 'wrong_binding'):
            reason = 'ValueError:race_skill_prepare_failed:skill_planner_failed'
            fields['prepare_result'] = dict(status='blocked', reason='skill_planner_failed',
                error_code='harvest_reverse_overlap_unverified', detail='private error text')
        if case == 'row':
            step = 'select'
            reason = 'ValueError:race_skill_confirmation_not_opened:fresh_page_capture_failed'
            fields['selection_result'] = dict(stop_reason='fresh_page_capture_failed',
                failure_diagnostics=dict(error_detail='multi_review_target_missing'))
        write(folder/'worker_report.json',dict(
            run_session_id=root.name, endpoint=endpoint if case!='wrong_binding' else 'other',
            turn_id=argv[argv.index('--turn-id')+1], output_dir=str(folder),
            stage='learning_pending',ok=False,skill_step=step, reason=reason, **fields))
        return SimpleNamespace(returncode=2, stdout='', stderr='', timed_out=case=='timeout')

    dispatch=Mock(side_effect=offline_worker)
    report,code=api.session.run_terminal_skills(
        run_root=root,output_dir=root/'s',d1_root=batch.args['d1_root'],
        external_skill_db_path=batch.args['external_skill_db_path'],adb_port=16448,
        scenario='uaf',process_runner=dispatch,resolve_runtime=lambda:SimpleNamespace(executable='fixture'),
        ocr_environment=lambda *args,**kw:{})
    dispatch.assert_called_once()
    assert code==2 and report['ready_to_finish'] is False
    assert report.get('failed_step') == {'scan':'scan', 'timeout':'scan', 'planner':'scan', 'row':'select'}.get(case)
    assert report.get('failed_detail_code') == {'planner':'harvest_reverse_overlap_unverified',
                                                'row':'multi_review_target_missing'}.get(case)
    assert report['stop_reason'].endswith({
        'timeout':'terminal_skill_worker_timeout','planner':'skill_planner_failed',
        'wrong_binding':'skill_planner_failed','row':'fresh_page_capture_failed',
    }.get(case, 'skill_bottom_settlement_unverified'))
    assert json.loads((root/'session/terminal_skills.json').read_bytes())['status']=='pending'


def test_resume_route_uses_skill_page_recognizer_not_an_extra_back_tap(api,monkeypatch):
    monkeypatch.setattr("core.career_runtime.finish.manual_finish_home",lambda page:False)
    page=SimpleNamespace(has=lambda key,*a:key=="^技能获取$")
    runner=SimpleNamespace(scenario="uaf",final_turn=77,plan={"finish":"list"},
        state=dict(entered=True,finishing=True,turn=77,skills_started=True),
        on_skill_page=Mock(return_value=True), run_terminal_session=Mock(return_value=True))
    assert api.FreeFinish.terminal(runner,page)
    runner.on_skill_page.assert_called_once_with(page)
    runner.run_terminal_session.assert_called_once_with(page,resume_from_skills=True)


@pytest.mark.parametrize("identity,excluded", [(False,False),(True,False),(False,True),(True,True)])
def test_restart_argv_roundtrips_through_real_worker_parser(api, batch, monkeypatch, identity, excluded):
    outer, inner = api.outer, api.worker
    write(batch.path, dict(batch.binding, ok=False, stage="learning_pending", before={"current_skill_points":145},
            learning_result=dict(reason="skill_prepare_not_ready",child_plan_path=None,device_action_count_complete=True)))
    write(batch.out/"transaction/prepare/skill_prepare.report.json",
          dict(status="blocked", reason="skill_planner_failed",purchase_executed=False,tap_count=0))
    write(batch.out/"capture/1-receipt.json",dict(endpoint=batch.args["endpoint"],performed=True,action_id="open_skills"))
    previous=batch.out.parent/"batch_001/worker_report.json"
    write(previous,dict(batch.binding,turn_id=batch.args["turn_id"].replace("002","001"),
                        output_dir=str(previous.parent),stage="complete",ok=True,after={"current_skill_points":145}))
    archived=dict(run_session_id=batch.root.name,device=batch.args["endpoint"],turn_index=61,
                  batches=[str(previous),str(batch.path)],remaining_skill_points=145)
    if identity:
        archived["finish_identity"]={"name":"测试角色","run_styles":{"跟前":"A"}}
    if excluded:
        archived["selection_retry_batches"]=[{"excluded_skill_id":"cn:test"},{"excluded_skill_id":"cn:second"}]
    saved=write(batch.out.parent/"report.json",archived)
    write(batch.root/"session/larc_terminal_skills.json",dict(run_session_id=batch.root.name,
          device=batch.args["endpoint"],turn_index=61,status="pending",report_path=str(saved),worker_report_path=str(batch.path)))
    called=Mock(return_value={"ok": True})
    def dispatch(argv, **kwargs):
        monkeypatch.setattr(sys, "argv", argv[2:])
        inner.main()
        raise RuntimeError("stop_after_parse")
    monkeypatch.setattr(inner, "run_skill_batch", called)
    monkeypatch.setattr(outer, "resolve_tesseract_runtime", lambda:SimpleNamespace(executable="fixture"))
    monkeypatch.setattr(outer, "skill_ocr_environment", lambda *a,**kw:{})
    monkeypatch.setattr(outer, "run_controlled_process", dispatch)
    monkeypatch.setattr(api.policies, "policy_from_run", lambda root:{"enabled":False})
    report,code=outer.run_larc_terminal_skills(run_root=batch.root,output_dir=batch.root/"s",d1_root=batch.args["d1_root"],
                                               external_skill_db_path=batch.args["external_skill_db_path"],adb_port=16448)
    assert code==2 and report["stop_reason"].endswith("stop_after_parse"),report["stop_reason"]
    called.assert_called_once()
    parsed=called.call_args.kwargs
    assert parsed["resume_readonly_prepare"]==batch.path and parsed["execute"]
    assert parsed["prior_identity"]==archived.get("finish_identity")
    assert parsed["excluded_skill_ids"]==(["cn:test","cn:second"] if excluded else [])


def confirmed(batch):
    proof=write(batch.out/"transaction/return_after_learning/return_after_learning_report.json",
                dict(return_performed=True,device_endpoint=batch.args["endpoint"],verified_current_skill_points=4,plan_id="proof"))
    write(batch.out/"transaction/confirmation/final_confirmation_report.json",
          dict(final_confirmation_performed=True,actions=["skill_purchase.final_confirm"],mode="live",execute=True,plan_id="proof"))
    write(batch.path,dict(batch.binding,stage="verify_terminal",ok=False,
                         learning_result=dict(ok=True,reason="race_skill_learning_verified",remaining_skill_points=4),
                         return_proof_path=str(proof),return_proof_sha256=hashlib.sha256(proof.read_bytes()).hexdigest()))
    batch.args["resume_confirmed_return"]=True
    return proof


def valid(api,batch):
    return api.worker.confirmed_return_state(batch.path,run_root=batch.root,endpoint=batch.args["endpoint"],
                                             turn_id=batch.args["turn_id"])


@pytest.mark.parametrize("failure",["loading","connect","navigation","exit"])
def test_recovery_failure_preserves_confirmed_receipt_and_later_returns_once(api,batch,monkeypatch,failure):
    confirmed(batch)
    original=batch.path.read_bytes()
    assert valid(api,batch)
    class Device:
        def __init__(self,*a,**kw):pass
        def connect(self):
            if failure=="connect":raise ConnectionError("offline test")
        def capture(self):
            if failure=="exit":raise SystemExit(9)
            if failure=="navigation":raise OSError("read failed")
            return dict(endpoint=batch.args["endpoint"],page="finish_ready",current_skill_points=4)
    def load(*a,**kw):
        if failure=="loading":raise OSError("load failed")
        return SimpleNamespace(Device=Device,ocr_session=contextlib.nullcontext)
    def forbidden(*a,**kw):
        pytest.fail("confirmed purchase must never be planned or submitted again")
    monkeypatch.setattr(api.worker,"_load_d1",load)
    monkeypatch.setattr(api.worker,"_terminal",forbidden)
    monkeypatch.setattr(api.worker,"_learn_race_skills",forbidden)
    if failure=="exit":
        with pytest.raises(SystemExit):
            api.worker.run_skill_batch(**batch.args)
    else:
        assert not api.worker.run_skill_batch(**batch.args)["ok"]
    assert batch.path.read_bytes()==original and valid(api,batch)
    failure=None
    result=api.worker.run_skill_batch(**batch.args)
    assert result["ok"] and result["stage"]=="complete" and result["after"]["current_skill_points"]==4
    assert result["return_recovery"]["purchase_replayed"] is False
    assert json.loads(batch.path.read_bytes())["stage"]=="complete"


def test_legacy_failed_resume_requires_matching_original_and_proof(api,batch):
    proof=confirmed(batch)
    prior=json.loads(batch.path.read_bytes())
    backup=write(batch.out/"worker_report.before_return_recovery.json",prior)
    saved=dict(prior,stage="loading",return_recovery=dict(original_report=str(backup), purchase_replayed=False))
    write(batch.path,saved)
    assert valid(api,batch)["stage"]=="verify_terminal"
    write(batch.path,dict(saved,turn_id="other"))
    assert valid(api,batch) is None
    write(batch.path,saved)
    write(backup,dict(prior,endpoint="other"))
    assert valid(api,batch) is None
    write(backup,prior)
    write(proof,dict(json.loads(proof.read_bytes()),plan_id="unrelated"))
    assert valid(api,batch) is None


def test_invalid_receipt_never_loads_or_learns(api,batch,monkeypatch):
    confirmed(batch)
    final=batch.out/"transaction/confirmation/final_confirmation_report.json"
    write(final,dict(json.loads(final.read_bytes()),plan_id="other-plan"))
    original=batch.path.read_bytes()
    load=Mock(side_effect=AssertionError("no device"))
    monkeypatch.setattr(api.worker,"_load_d1",load)
    result=api.worker.run_skill_batch(**batch.args)
    assert not result["ok"] and not load.called and original==batch.path.read_bytes()


def test_receipt_survives_interrupted_replacement(api, batch, monkeypatch):
    confirmed(batch)
    old = batch.path.read_bytes()
    with monkeypatch.context() as m:
        m.setattr(api.worker.os, "replace", Mock(side_effect=PermissionError("interrupted")))
        with pytest.raises(PermissionError):
            api.worker._write_worker_report(batch.path, {"ok": True, "stage": "complete"})
    assert batch.path.read_bytes() == old and valid(api,batch)
    assert not list(batch.out.glob(".skill-*.tmp"))


def test_different_return_proof_is_not_reusable(api,batch):
    proof=confirmed(batch)
    write(proof,dict(json.loads(proof.read_bytes()),unrelated=True))
    assert valid(api,batch) is None
