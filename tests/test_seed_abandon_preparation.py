"""Public synthetic regression of the current-account seed preparation exit."""
from copy import deepcopy
import importlib.util
import json
from pathlib import Path
import sys
import threading

import pytest


BASE = Path(__file__).resolve().parents[1] / 'backend'
ENDPOINT = '127.0.0.1:5555'


@pytest.fixture
def backend(monkeypatch):
    relevant = lambda name: name.split('.', 1)[0] in {'core', 'desktop', 'scripts', 'config'}
    saved = {name: module for name, module in sys.modules.copy().items() if relevant(name)}
    for name in saved:
        sys.modules.pop(name, None)
    monkeypatch.syspath_prepend(str(BASE))
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    try:
        path = BASE / 'desktop/umaa_seed_cycle.py'
        spec = importlib.util.spec_from_file_location('desktop.umaa_seed_cycle', path)
        mod = importlib.util.module_from_spec(spec)
        sys.modules[spec.name] = mod
        spec.loader.exec_module(mod)
        yield mod
    finally:
        for name in list(sys.modules):
            if relevant(name):
                sys.modules.pop(name, None)
        sys.modules.update(saved)


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding='utf8')


def _read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))


@pytest.fixture
def owner(backend, tmp_path, monkeypatch):
    monkeypatch.setattr(backend, 'ROOT', tmp_path)
    monkeypatch.setenv('UMA_PUBLIC_LOCK_ROOT', str(tmp_path / 'locks'))
    directory = tmp_path / 'runs/seed-cycles/5555/123'
    source = directory / 'tasks/456/plant'
    # Four acknowledged navigation operations, then a support-deck OCR failure.
    records = []
    for i, action in enumerate(('open_training', 'continue_scenario', 'continue_trainee', 'continue_inheritance')):
        path = source / f'{i+1}-receipt.json'
        row = dict(action_id=action, performed=True, endpoint=ENDPOINT, status='observed',
                   source_frame_sha256=str(i + 1) * 64, receipt_path=str(path))
        _write(path, row)
        records.append(row)
    prior = dict(ok=False, reason='support_deck_index_unverified', current_account_only=True,
                 start_submitted=False, start_confirmed=False, records=records, device_actions=4,
                 last_observation=dict(page='support_deck', endpoint=ENDPOINT))
    _write(source / 'adapter_result.json', prior)
    _write(source / 'context.json', dict(mode='start', start_submitted=False, start_confirmed=False))
    _write(source / 'recovery/last-action.json', dict(execution_status='not_executed', input_attempts=0))
    state = dict(version=1, endpoint=ENDPOINT, status='paused', reason=prior['reason'],
                 config={'cycle': {'integrated': True}}, completed_cycles=1, tp_spent=30, jewel_spent=2,
                 history=[{'number': 1, 'target_met': False}],
                 current=dict(number=2, phase='plant', attempt=dict(output=str(source), options={})))
    _write(directory / 'state.json', state)
    _write(directory.parent / 'latest.json', dict(directory=str(directory)))
    adb = tmp_path / 'adb.exe'
    adb.write_bytes(b'fake')  # binding checks that a path exists; never executes it
    req = dict(action='abandon_setup', connection=dict(endpoint=ENDPOINT, adb_path=str(adb)))
    observations = []

    def home(endpoint, adb_path, where, stop=None):
        observations.append((endpoint, where))
        return {'page': 'home', 'frame_sha256': 'f' * 64, 'observed_at': 1.0}

    monkeypatch.setattr(backend, '_read_preparation_home', home)
    return directory, source, state, prior, req, observations


def _engine(backend):
    return backend.SeedCycle('', endpoint=ENDPOINT, adb_path='', skill_database=None)


def test_existing_navigation_gate_is_real_and_archive_preserves_receipts(backend, owner):
    directory, source, state, prior, req, observations = owner
    engine = _engine(backend)
    assert backend._public_fresh_start_guard(engine, state, directory) == 'verified_navigation'
    assert not observations
    receipt_bytes = {p: p.read_bytes() for p in source.rglob('*') if p.is_file()}
    result = backend.editor_request(req)['results'][0]
    assert result['abandoned'] and result['reason_code'] == 'seed_previous_setup_abandoned'
    assert observations == [(ENDPOINT, directory)]
    new = _read(directory / 'state.json')
    assert new['status'] == 'ended' and new['reason'] == 'operator_abandon_preparation'
    assert 'attempt' not in new['current']
    assert new['abandoned_preparations'][0]['attempt_output'] == str(source)
    assert new['abandoned_preparations'][0]['number'] == 2
    assert new['abandoned_preparations'][0]['observed']['frame_sha256'] == 'f' * 64
    for key in ('tp_spent', 'jewel_spent', 'completed_cycles', 'history'):
        assert new[key] == state[key]
    assert all(p.read_bytes() == before for p, before in receipt_bytes.items())
    assert not (directory / 'state.json').read_bytes().startswith(b'\xef\xbb\xbf')
    # No special bypass; standard fresh guard now allows the cleared owner.
    assert backend._public_fresh_start_guard(engine, new, directory) is None
    assert backend.editor_request(req)['results'][0]['abandoned']
    assert len(_read(directory / 'state.json')['abandoned_preparations']) == 1
    assert len(observations) == 1


@pytest.mark.parametrize('mutation', ['submitted', 'confirmed', 'prior_tp', 'receipt_uncertain', 'unrecorded_receipt',
                                      'pending_refill', 'account_conflict', 'current_cost', 'harvest_phase', 'wrong_endpoint',
                                      'saved_plan', 'pending_factor', 'unknown_extra'])
def test_abandon_refuses_unconfirmed_or_committed_evidence(backend, owner, mutation):
    directory, source, state, prior, req, observations = owner
    context = _read(source / 'context.json')
    if mutation == 'submitted': context['start_submitted'] = True
    if mutation == 'confirmed': prior['start_confirmed'] = True
    if mutation == 'prior_tp': prior['tp_spent'] = 30
    if mutation == 'receipt_uncertain': _write(source / 'recovery/last-action.json', {'execution_status':'uncertain', 'input_attempts':1})
    if mutation == 'unrecorded_receipt': _write(source / '999-receipt.json', {'action_id':'start_autonomous','performed':True})
    if mutation == 'pending_refill': prior['tp_refill'] = {'pending': True}
    if mutation == 'account_conflict': prior['account_conflict'] = True
    if mutation == 'current_cost': state['current']['plant_cost_accounted'] = True
    if mutation == 'harvest_phase': state['current']['phase'] = 'harvest'
    if mutation == 'wrong_endpoint': state['endpoint'] = '127.0.0.1:5556'
    if mutation == 'saved_plan':
        prior['records'][3]['action_id'] = 'plan_save_races'
        _write(source / '4-receipt.json', prior['records'][3])
    if mutation == 'pending_factor': prior['factor_selection'] = {'pending': True}
    if mutation == 'unknown_extra': _write(source / 'unknown.json', {'device_actions':1})
    _write(source / 'context.json', context)
    _write(source / 'adapter_result.json', prior)
    _write(directory / 'state.json', state)
    before = (directory / 'state.json').read_bytes()
    result = backend.editor_request(req)['results'][0]
    assert not result['abandoned']
    assert (directory / 'state.json').read_bytes() == before
    assert not observations


def test_unknown_or_changed_owner_read_keeps_original(backend, owner, monkeypatch):
    directory, source, state, prior, req, observations = owner
    before = (directory / 'state.json').read_bytes()
    monkeypatch.setattr(backend, '_read_preparation_home', lambda *args, **kwargs: None)
    assert backend.editor_request(req)['results'][0]['reason_code'] == 'seed_abandon_observation_unverified'
    assert (directory / 'state.json').read_bytes() == before

    def changed(*args, **kwargs):
        state['reason'] = 'changed'
        _write(directory / 'state.json', state)
        return {'page': 'home', 'frame_sha256': 'a' * 64}

    monkeypatch.setattr(backend, '_read_preparation_home', changed)
    assert backend.editor_request(req)['results'][0]['reason_code'] == 'seed_abandon_owner_changed'
    assert _read(directory / 'state.json')['current']['attempt'] == state['current']['attempt']


def test_verified_navigation_aggregate_counts_are_not_extra_inputs(backend, owner):
    directory, source, state, prior, req, observations = owner
    context = _read(source / 'context.json')
    context.update(device_actions=4, acknowledged_inputs=4)
    _write(source / 'context.json', context)
    _write(source / 'duplicate-summary.json', dict(records=prior['records'], device_actions=4,
                                                   input_attempts=4, endpoint=ENDPOINT))
    assert backend._public_fresh_start_guard(_engine(backend), state, directory) == 'verified_navigation'
    assert backend.editor_request(req)['results'][0]['abandoned']


@pytest.mark.parametrize('change', ['count_mismatch', 'other_records', 'other_endpoint', 'extra_receipt', 'extra_intent'])
def test_unbound_summary_or_additional_receipt_keeps_guard(backend, owner, change):
    directory, source, state, prior, req, observations = owner
    summary = dict(records=deepcopy(prior['records']), device_actions=4, endpoint=ENDPOINT)
    if change == 'count_mismatch': summary['device_actions'] = 5
    if change == 'other_records': summary['records'][0]['action_id'] = 'another'
    if change == 'other_endpoint': summary['endpoint'] = '127.0.0.1:5556'
    if change == 'extra_receipt': _write(source/'sub/extra-receipt.json', dict(performed=False))
    if change == 'extra_intent': _write(source/'sub/extra-intent.json', {})
    _write(source/'duplicate-summary.json', summary)
    with pytest.raises(RuntimeError, match='seed_new_start_previous_transaction_unverified'):
        backend._public_fresh_start_guard(_engine(backend), state, directory)
    assert not backend.editor_request(req)['results'][0]['abandoned']
    assert not observations


def test_bom_state_is_read_but_abandon_writes_no_bom(backend, owner):
    directory, _, _, _, req, _ = owner
    path = directory / 'state.json'
    path.write_bytes(b'\xef\xbb\xbf' + path.read_bytes())
    assert backend.editor_request(req)['results'][0]['abandoned']
    assert not path.read_bytes().startswith(b'\xef\xbb\xbf')


def test_fresh_start_on_preparation_page_keeps_owner(backend, owner, monkeypatch):
    directory, _, state, _, _, observations = owner
    monkeypatch.setattr(backend, '_read_preparation_home', lambda *args, **kwargs: None)
    engine = backend.SeedCycle(directory.parent.parent, endpoint=ENDPOINT, adb_path='', skill_database=None)
    options = {'cycle': {'resume': False, 'integrated': True}, 'plant': {}, 'harvest': {}}
    result = engine._run(options, lambda event: None, threading.Event())
    assert result['reason'] == 'seed_previous_navigation_home_required'
    assert result['device_actions'] == 0
    assert _read(directory / 'state.json') == state
    assert _read(directory.parent / 'latest.json')['directory'] == str(directory)


@pytest.mark.parametrize('page,active,expected', [('home', None, True), ('home', True, False),
                                                  ('training_status', None, False), ('autonomous_running', True, False),
                                                  ('connection_conflict', None, False), ('support_deck', None, False),
                                                  ('unknown', None, False)])
def test_home_recheck_is_readonly_and_refuses_actual_running_pages(backend, tmp_path, monkeypatch, page, active, expected):
    from core.autonomous_training import live
    actions = []

    class Device:
        def __init__(self, endpoint, adb_path, output): self.endpoint = endpoint
        def connect(self): actions.append('connect')
        def capture(self):
            actions.append('capture')
            return {'page': page, 'endpoint': ENDPOINT, 'frame_sha256': 'a'*64,
                    'autonomous_active': active, 'actions': {'open_training': {}}}
        def close(self): actions.append('close')
        def step(self, *args): raise AssertionError('readonly preflight clicked')

    monkeypatch.setattr(live, 'AutonomousDevice', Device)
    monkeypatch.setattr(backend.time, 'sleep', lambda *_: None)
    result = backend._read_preparation_home(ENDPOINT, '', tmp_path)
    assert bool(result) == expected
    assert actions[0] == 'connect' and actions[-1] == 'close'
    assert all(a in {'connect', 'capture', 'close'} for a in actions)



def _manual_request(owner):
    import hashlib
    directory, _, _, _, request, _ = owner
    return dict(request,action='archive_handled',batch_id=directory.name,confirmed=True,
                state_sha256=hashlib.sha256((directory/'state.json').read_bytes()).hexdigest())


@pytest.mark.parametrize("action", ["inspect_trainee_0","inspect_trainee_14","support_filter_0","support_filter_9",
                                     "scroll_exams_up","toggle_event_boost","course_3","auto_support","confirm_auto_support",
                                     "plan_open_slots","plan_cancel_races"])
def test_setup_actions_share_one_navigation_policy(backend, owner, action):
    from desktop.umaa_plant_setup_resume import setup_action_kind
    directory,source,state,prior,request,probes=owner
    row=prior['records'][-1]
    row['action_id']=action
    _write(source/'4-receipt.json',row)
    _write(source/'adapter_result.json',prior)
    assert setup_action_kind(action) in ('navigation','selection')
    assert backend._public_fresh_start_guard(_engine(backend),state,directory)=='verified_navigation'
    assert backend.editor_request(request)['results'][0]['abandoned']
    assert len(probes)==1


@pytest.mark.parametrize("action", ["inspect_trainee_15","support_filter_10","support_filter_untrusted",
                                    "course_0","course_8","start_autonomous","confirm_autonomous_start",
                                    "return_title_after_disconnect","confirm_factor_reroll","plan_save_races",
                                    "plan_store_3","plan_accept_overwrite"])
def test_non_preparation_cannot_use_free_abandon(backend,owner,action):
    directory,source,state,prior,request,probes=owner
    prior["records"][-1]["action_id"]=action
    _write(source/'4-receipt.json',prior["records"][-1])
    _write(source/'adapter_result.json',prior)
    assert not backend.editor_request(request)["results"][0]["abandoned"]
    assert not probes and _read(directory/'state.json')==state


def test_legacy_completed_batch_is_not_an_active_owner(backend,owner):
    directory,source,state,prior,request,probes=owner
    state['current']['phase']='completed'
    state.update(status="completed",completed_cycles=2,reason="seed_factor_result_incomplete")
    state["history"].append(dict(number=2,target_met=False))
    _write(directory/'state.json',state)
    assert backend.editor_request(dict(request, action="preflight_start"))["results"][0]["ready"]
    assert not probes and _read(directory/'state.json')==state


@pytest.mark.parametrize("phase",["plant","wait","harvest"])
def test_manual_archive_preserves_all_evidence_and_budget(backend,owner,phase):
    directory,source,state,prior,_,probes=owner
    state["current"]["phase"]=phase
    state["reason"]="seed_uncertain_input_or_account_pause"
    _write(directory/'state.json',state)
    _write(source/"recovery/last-action.json",dict(execution_status="uncertain",input_attempts=1))
    request=_manual_request(owner)
    files={p:p.read_bytes() for p in directory.rglob('*.json')}
    with pytest.raises(RuntimeError):
        backend._public_fresh_start_guard(_engine(backend),state,directory)
    response=backend.editor_request(request)['results'][0]
    assert response["archived"] and len(probes)==1
    assert all(p.read_bytes()==v for p,v in files.items())
    assert backend._latest_state(directory.parent)==(None,None)
    assert not backend.editor_request(request)["results"][0]["archived"]
    assert backend.editor_request(dict(action="preflight_start",connection=request['connection']))["results"][0]["ready"]


@pytest.mark.parametrize("cause",["unconfirmed","stale","other","during","not_home","busy"])
def test_manual_archive_is_explicit_and_bound_to_current_batch(backend,owner,monkeypatch,cause):
    directory,source,state,prior,_,probes=owner
    request=_manual_request(owner)
    latest=directory.parent/'latest.json'
    original=latest.read_bytes()
    if cause=="unconfirmed":
        request["confirmed"]=False
        with pytest.raises(ValueError):backend.editor_request(request)
        assert not probes and latest.read_bytes()==original
        return
    if cause=="stale":request["state_sha256"]="f"*64
    if cause=="other":request["batch_id"]="45678"
    if cause=="during":
        def changed(*args):
            _write(directory/'state.json',dict(state,tp_spent=90))
            return {"page":"home"}
        monkeypatch.setattr(backend,"_read_preparation_home",changed)
    if cause=="not_home":monkeypatch.setattr(backend,"_read_preparation_home",lambda *a:None)
    if cause=="busy":
        from core.device_occupancy import hold
        from desktop.umaa_public_context import lock_root
        # The lock intentionally allows reentrancy on its owning thread.
        from concurrent.futures import ThreadPoolExecutor
        with hold(lock_root(),ENDPOINT,'umaa_seed_cycle'), ThreadPoolExecutor(1) as pool:
            assert not pool.submit(backend.editor_request,request).result(timeout=5)['results'][0]['archived']
    else:
        assert not backend.editor_request(request)['results'][0]['archived']
    assert latest.read_bytes()==original
    assert not probes


@pytest.mark.parametrize("page,seconds,scene", [
    ("home",None,"home"),("scenario",None,"empty"),("training_status",30,"growing"),
    ("training_status",0,"mature"),("skills",None,"skills"),("factor_result",None,"factors"),
    ("training_rating",None,"settlement"),("support_deck",None,"preparation"),
    ("trainee",None,"preparation"),("connection_conflict",None,"account"),("unknown",None,"unknown")])
def test_inspect_current_scene_is_read_only(backend,owner,monkeypatch,page,seconds,scene):
    from core.autonomous_training import live
    directory,source,state,prior,request,probes=owner
    seen=[]
    class Device:
        def __init__(self,endpoint,adb,output):
            self.endpoint=endpoint
        def connect(self):seen.append("connect")
        def capture(self):
            seen.append("capture")
            return dict(page=page,remaining_seconds=seconds,endpoint=self.endpoint,frame_sha256="e"*64,
                        actions={"open_training":{}} if page=="home" else {})
        def step(self,*args):raise AssertionError("recheck must not send game inputs")
        def close(self):seen.append("close")
    monkeypatch.setattr(live,"AutonomousDevice",Device)
    monkeypatch.setattr(backend.time,"sleep",lambda *_:None)
    result=backend.editor_request(dict(request,action="inspect_current"))["results"][0]
    assert result["scene"]==scene and result["message"]
    assert seen[0]=='connect' and seen[-1]=='close' and 1<=seen.count("capture")<=4
    assert _read(directory/'state.json')==state and (directory.parent/'latest.json').exists()
    assert not probes
