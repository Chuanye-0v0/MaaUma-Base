"""Unit checks for terminal replay boundaries and D1 scroll guidance. Never opens a device."""
from hashlib import sha256
import json
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]/'pacer/backend'
ENDPOINT = '127.0.0.1:17491'
STYLES = dict(领跑='G',跟前='C',居中='A',后追='B')
IDENTITY = dict(name='菱奇宝',run_styles=STYLES)


@pytest.fixture
def session():
    with backend_imports(ROOT):
        from scripts import skill_learning_session
        yield skill_learning_session


def test_tight_grade_crops_are_not_a_vote_against_existing_readings(session):
    from core.career_runtime.skills import terminal_identity
    page = SimpleNamespace(im=None,has=lambda *_:True)
    reads = ['领跑G','跟前C','居中A','后追B','G','','A','B']
    def call(extra):
        eyes=SimpleNamespace(read=lambda im,b,t:reads if len(b)==8 else extra)
        return terminal_identity(eyes,page,'菱奇宝')
    assert call(['C','C'])==IDENTITY
    assert call(['C','']) is None
    assert call(['C','D']) is None
    reads[5]='D'
    assert call(['C','C']) is None


@pytest.mark.parametrize('row,wide,icon,ok', [
    ('', ['后追B','后追B'], 'B', True),
    ('', ['后追B','后追C'], 'B', False),
    ('', ['后追B',''], 'B', False),
    ('', ['后追B','后追B'], 'E', False),
    ('', ['居中B','居中B'], 'B', False),
    ('后追C', [], 'B', False),
    ('先行B', [], 'B', False),
    ('后追B', [], 'B', True),
])
def test_terminal_identity_rechecks_only_an_unreadable_line(session, row, wide, icon, ok):
    from core.career_runtime.skills import terminal_identity
    from unittest.mock import Mock
    page = SimpleNamespace(im=np.zeros((1280,720,3),np.uint8),has=lambda *_:True)
    first = ['领跑G','跟前C','居中A',row,'G','C','A',icon]
    eyes = SimpleNamespace(read=Mock(side_effect=[first,wide]))
    assert terminal_identity(eyes,page,'菱奇宝') == (IDENTITY if ok else None)
    assert eyes.read.call_count == (2 if not row else 1)
    if not row:
        _, boxes, threshold = eyes.read.call_args.args
        assert len(boxes)==2 and boxes[0]!=boxes[1] and threshold>=.90


def test_pre_input_identity_retry_must_match_every_capture(session,tmp_path):
    root=tmp_path/'learn'
    folder=root/'skills/batch_001'
    capture=folder/'capture'
    capture.mkdir(parents=True)
    worker_path=folder/'worker_report.json'
    turn='learn_turn77_terminal_batch_001'
    report=dict(device=ENDPOINT,turn_index=77)
    worker=dict(stage='loading',ok=False,input_may_have_occurred=False,run_session_id=root.name,
                run_root=str(root),turn_id=turn,turn_index=77,output_dir=str(folder),endpoint=ENDPOINT,
                reason='ValueError:terminal_identity_unverified',schema_version='larc_d1_skill_batch.v1')
    worker_path.write_text(json.dumps(worker))
    def can_retry(**flags):
        return session._untouched_identity_probe(worker_path,dict(worker,**flags),root,report,turn,IDENTITY)
    assert not can_retry()
    for i in range(2):
        frame=capture/f'{i}.png'
        frame.write_bytes(bytes([i]))
        obs=dict(endpoint=ENDPOINT,page='finish_ready',actions=dict(finish_training=dict(point=[525,1080])),
                 screenshot_path=str(frame),frame_sha256=sha256(frame.read_bytes()).hexdigest(),current_skill_points=3000,
                 finish_summary=dict(name=IDENTITY['name'],run_styles=dict(STYLES,跟前=None)))
        record=frame.with_suffix('.json')
        record.write_text(json.dumps(obs))
    assert can_retry()
    assert not can_retry(input_may_have_occurred=True)
    assert not can_retry(turn_index=76)
    assert not can_retry(endpoint='127.0.0.1:12345')
    assert not can_retry(before={})
    record.write_text(json.dumps(dict(obs,current_skill_points=2990)))
    assert not can_retry()
    record.write_text(json.dumps(obs))
    (folder/'transaction').mkdir()
    assert not can_retry()


def test_cart_retry_needs_an_unspent_same_turn_receipt(session,tmp_path):
    root=tmp_path/'learn'
    report=root/'s2/report.json'
    p=root/'s2/batch_004/worker_report.json'
    p.parent.mkdir(parents=True)
    reason='ValueError:race_skill_confirmation_not_opened:planned_row_identity_mismatch:cn:技能'
    worker=dict(ok=False,stage='learning_pending',turn_id='learn_turn77_terminal_batch_004',
                turn_index=77,endpoint=ENDPOINT,run_session_id=root.name,run_root=str(root),output_dir=str(p.parent),
                reason=reason,purchase_executed=False,confirmation_opened=False,returned_after_unconfirmed_selection=True,
                finish_identity=IDENTITY,before=dict(current_skill_points=525),after_return_points=525)
    saved=dict(finish_identity=IDENTITY,final_worker_report_path=str(p),device=ENDPOINT,turn_index=77,
               batches=[str(p)],ready_reason='degraded_terminal_skill_selection_skipped',degraded_reason=reason,
               remaining_skill_points=525,ready_to_finish=True)
    def retry(**flags):
        p.write_text(json.dumps(dict(worker,**flags)))
        return session._unconfirmed_retry(saved,report,root,dict(worker_report_path=str(p)),IDENTITY)
    assert retry()==525
    for change in (dict(purchase_executed=True),dict(confirmation_opened=True),dict(after_return_points=0),
                   dict(before=dict(current_skill_points=620)),dict(turn_index=76),dict(finish_identity=None),
                   dict(returned_after_unconfirmed_selection=False)):
        with pytest.raises(ValueError):retry(**change)
    (p.parent/'transaction/confirmation').mkdir(parents=True)
    with pytest.raises(ValueError):retry()


@pytest.mark.parametrize("case",["success","fails_again","missing_report","unknown","charged","wrong_identity","low_pt","pending"])
def test_uaf_resume_rescans_only_one_verified_cleared_cart(session,tmp_path,monkeypatch,case):
    from core.auto_trainer import larc_target_skills as policy
    from core.career_runtime import skills
    from core.career_runtime.screen import Hold
    from unittest.mock import Mock
    root=tmp_path/"learn"
    folder=root/"s2/batch_004"
    reason="ValueError:race_skill_confirmation_not_opened:planned_row_identity_mismatch:cn:技能"
    worker_path=folder/"worker_report.json"
    original=folder.parent/"report.json"
    state_path=root/"session/terminal_skills.json"
    def write(path,row):
        path.parent.mkdir(parents=True,exist_ok=True)
        path.write_text(json.dumps(row),encoding="utf8")
    write(root/"progress.json",dict(scenario_id="uaf",run_session_id="learn",device=ENDPOINT,next_turn=77))
    shared=dict(run_session_id="learn",device=ENDPOINT,turn_index=77,report_path=str(original))
    state=dict(shared,status="pending" if case=="pending" else "ready",worker_report_path=str(worker_path))
    worker=dict(ok=False,stage="learning_pending",turn_id="learn_turn77_terminal_batch_004",
        turn_index=77,endpoint=ENDPOINT,run_session_id=root.name,run_root=str(root),output_dir=str(folder),
        reason=reason,purchase_executed=False,confirmation_opened=False,returned_after_unconfirmed_selection=True,
        finish_identity=IDENTITY,before=dict(current_skill_points=525),after_return_points=525)
    if case=="unknown":
        worker.pop("purchase_executed")
    if case=="charged":
        worker["after_return_points"]=425
    if case=="pending":
        worker["confirmation_opened"]=True
    write(worker_path,worker)
    saved=dict(shared,scenario="uaf",finish_identity=IDENTITY,final_worker_report_path=str(worker_path),
        batches=[str(folder.parent/f"batch_{n:03d}/worker_report.json") for n in range(1,5)],
        ready_reason="degraded_terminal_skill_selection_skipped",degraded_reason=reason,
        remaining_skill_points=525,ready_to_finish=True,unconfirmed_retry_available=True)
    if case=="low_pt":
        saved["ready_reason"]="degraded_terminal_skill_prepare_low_pt_skipped"
    write(original,saved)
    write(state_path,state)

    for filename in ("cn_skill_resolver_catalog.json","cn_skill_planner_catalog.json","skill_database.json"):
        write(tmp_path/filename,{})
    monkeypatch.setattr(policy,"scenario_skill_catalog",lambda *_:tmp_path)
    monkeypatch.setattr(policy,"policy_from_run",lambda *_:{})
    monkeypatch.setattr(policy,"list_only_policy",lambda *a,**k:dict(enabled=True))
    monkeypatch.setattr(policy,"summarize_run_skill_pt",lambda *a,**k:{})
    def process(argv,**kwargs):
        assert argv[argv.index("--expected-unspent-points")+1]=="525"
        assert json.loads(argv[argv.index("--prior-identity-json")+1])==IDENTITY
        batch=Path(argv[argv.index("--output-dir")+1])
        assert not batch.exists() and batch!=folder
        if case=="missing_report":
            return SimpleNamespace(returncode=2,stdout="",stderr="")
        new=dict(worker,turn_id=argv[argv.index("--turn-id")+1],output_dir=str(batch))
        if case=="success":
            proof=batch/"verified.json"
            write(proof,{})
            new.update(ok=True,stage="complete",reason="no_purchase_return_verified",
                       after=dict(current_skill_points=525),return_proof_path=str(proof))
        write(batch/"worker_report.json",new)
        return SimpleNamespace(returncode=int(not new["ok"]),stdout="",stderr="")
    worker_process=Mock(side_effect=process)
    observed=None if case=="wrong_identity" else IDENTITY
    def run(*args,retry_unconfirmed=False,**kwargs):
        return session.run_terminal_skills(run_root=root,output_dir=root/"skills",d1_root=tmp_path/"d1",
            external_skill_db_path=tmp_path/"skill_database.json",adb_port=17491,scenario="uaf",
            process_runner=worker_process,resolve_runtime=lambda:SimpleNamespace(executable="offline"),
            ocr_environment=lambda *a,**k:{},observed_identity=observed,retry_unconfirmed=retry_unconfirmed)
    monkeypatch.setattr(session,"run_listed_terminal",run)
    monkeypatch.setattr(skills,"terminal_identity",lambda *a:observed)
    pilot=SimpleNamespace(scenario="uaf",log=Mock(root=tmp_path),dev=Mock(serial=ENDPOINT,adb=None),
        eyes=None,terminal_list=lambda:{},skill_target=lambda:{},skill_rules=lambda:{},
        plan=dict(name=IDENTITY["name"]),state=dict(turn=77,skills_started=True))
    pilot.save=pilot.state.update
    eligible=case in ("success","fails_again","missing_report")
    with pytest.raises(Hold) as stop:
        skills.TerminalSkills.run_terminal_session(pilot,None)
    assert ("继续原局" in str(stop.value)) == eligible
    worker_process.assert_not_called()
    pilot.retry_unconfirmed=True
    for _ in range(2):
        if case=="success":
            assert skills.TerminalSkills.run_terminal_session(pilot,None)
            assert pilot.state.get("skills_done") and pilot.state["remaining_pt"]==525
        else:
            with pytest.raises(Hold) as stop:
                skills.TerminalSkills.run_terminal_session(pilot,None)
            assert "继续原局" not in str(stop.value) and not pilot.state.get("skills_done")
    assert worker_process.call_count==int(eligible)
    assert json.loads(original.read_bytes())==saved


def test_scroll_shift_has_direction_but_cannot_authorize_buy():
    with backend_imports(ROOT/'bridges/skills/backend'):
        from core.skill_scroll import reviewed_list_displacement as shift
        im=np.full((1280,720,3),255,np.uint8)
        assert shift(im,im) is None
        assert shift(None,im) is None
        rng=np.random.default_rng(24)
        ink=rng.choice([0,255],(551,319,1),p=[.08,.92])
        im[475:1026,145:464]=ink
        for dy in [-338,-310,-58,0,31,224,383]:
            moved=np.full_like(im,255)
            lo,hi=max(0,-dy),min(551,551-dy)
            moved[475+lo+dy:475+hi+dy,145:464]=ink[lo:hi]
            assert shift(im,moved)==dy
        im[475:1026,145:464]=np.tile(ink[:170],(4,1,1))[:551]
        assert shift(im,im) is None


def test_unpriced_exclusions_are_only_per_scan(session):
    from scripts.larc_d1_prerace_skill_worker import _unpriced_terminal_targets
    where=dict(source_page='a.png',row_index=1,row_bbox=[30,550,690,715])
    other=dict(where,source_page='b.png')
    inventory=dict(candidates=[dict(skill_id=name,evidence=[location])
        for name,location in [('a',where),('b',other),('c',dict(where,row_index=0)),('d',{})]])
    row=dict(cost=144,unknown_reason=['cost_unreadable'],source_evidence=[where])
    assert _unpriced_terminal_targets(inventory,dict(skills=[row]))=={'a'}
    assert _unpriced_terminal_targets(inventory,dict(skills=[dict(row,unknown_reason=[])]))==set()
    assert _unpriced_terminal_targets(inventory,dict(skills=[dict(row,source_evidence=[{}])]))==set()
    assert len(inventory['candidates'])==4


def test_reobservation_requires_an_independent_complete_row():
    with backend_imports(ROOT/'bridges/skills/backend'):
        from core.skill_acquisition_parser_parts.manifest import _prefer_clear_reobservations as prefer
        rng=np.random.default_rng(32)
        imgs=[np.zeros((1280,720,3),dtype=np.uint8) for _ in range(2)]
        title=rng.integers(0,255,(36,242,3),dtype=np.uint8)
        imgs[0][915:951,140:382]=title
        imgs[1][629:665,140:382]=title
        paths=['a','b']
        api=SimpleNamespace(ROW_HEIGHT=165,LIST_VIEWPORT=(30,468,690,1029),MAX_SKILL_OVERLAP_SHIFT=460,
                             _read_image=lambda p:imgs[paths.index(p)],_normalize_image=lambda x:(x,None))
        def evidence(i,start,end):
            return [dict(page_index=i,source_page=paths[i],normalized_row_bbox=[30,start,690,end])]
        full=dict(name='千里之行',rarity='gold',description='在赛事中期速度提升',plus_available=True,
                  minus_state='disabled',cost=360,acquired=False,hint_level=None,discount_percent=None,
                  field_confidence=dict(name=.98,structure=.95,cost=.98,description=.98),
                  unknown_reason=[],source_evidence=evidence(1,613,778))
        partial=dict(full,cost=None,description='赛事中期默认',source_evidence=evidence(0,907,1029),
                     unknown_reason=['cost_unreadable','row_partially_visible'])
        assert prefer(api,[partial,full],paths)==[full]
        for change in (dict(name='千里之行◎'),dict(cost=99),dict(hint_level=4),
                       dict(description='与上项完全不同'),dict(discount_percent=40),dict(acquired=True)):
            assert len(prefer(api,[dict(partial,**change),full],paths))==2
        assert len(prefer(api,[partial,dict(full,unknown_reason=['cost_unreadable'])],paths))==2
        imgs[1][:]=0
        assert len(prefer(api,[partial,full],paths))==2
