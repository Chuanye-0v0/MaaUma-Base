"""Public synthetic regression for an explicitly disabled skill-learning task."""
import hashlib
import importlib
import os
from pathlib import Path
import sys
import time

import pytest


@pytest.fixture
def backend_modules(monkeypatch):
    root = Path(__file__).resolve().parents[1] / 'backend'
    relevant = lambda name: name.split('.', 1)[0] in {'core', 'desktop', 'scripts', 'config'}
    saved = {name: module for name, module in sys.modules.copy().items() if relevant(name)}
    for name in saved:
        sys.modules.pop(name, None)
    monkeypatch.syspath_prepend(str(root))
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', '127.0.0.1:5555')
    try:
        yield (importlib.import_module('core.autonomous_training.harvest'),
               importlib.import_module('core.autonomous_training.live'))
    finally:
        for name in list(sys.modules):
            if relevant(name):
                sys.modules.pop(name, None)
        sys.modules.update(saved)


def _source(tmp_path):
    frame = tmp_path / 'frame.bin'
    frame.write_bytes(b'synthetic frame receipt')
    now = int(time.time() * 1000)
    return {'page': 'skills', 'endpoint': '127.0.0.1:5555',
            'skill_list_navigation_verified': True, 'current_skill_points': 800,
            'actions': {'return_harvest_skills': {'point': [80, 1180]}},
            'screenshot_path': str(frame), 'frame_sha256': hashlib.sha256(frame.read_bytes()).hexdigest(),
            'captured_at_unix_ms': now - 1, 'expires_at_unix_ms': now + 60000}


def _context():
    return {'mode': 'harvest', 'harvest_active': True, 'harvest_learn_skills': False}


def test_disabled_skill_learning_skips_list_and_allows_verified_free_return(backend_modules, tmp_path):
    harvest, live = backend_modules
    context = _context()
    ready = {'page': 'finish_ready', 'actions': {'open_skills': {}, 'finish_training': {}}, 'current_skill_points': 800}
    assert harvest.choose_harvest_action(ready, context) == 'finish_without_skills'
    source = _source(tmp_path)
    assert harvest.choose_harvest_action(source, context) == 'return_harvest_skills'
    live.authorize_action('return_harvest_skills', source, context)
    context['harvest_disabled_skill_return'] = {'submitted': True, 'source_current_skill_points': 800}
    assert harvest.choose_harvest_action(ready, context) == 'finish_without_skills'
    with pytest.raises(RuntimeError, match='skip_skills_return_points_changed'):
        harvest.choose_harvest_action({**ready, 'current_skill_points': 700}, context)


def test_disabled_return_does_not_override_pending_purchase_or_wrong_page(backend_modules, tmp_path):
    _, live = backend_modules
    source = _source(tmp_path)
    for changed in ({'harvest_skill_attempted': True}, {'finish_submitted': True},
                    {'harvest_disabled_skill_return': {'submitted': True}}):
        with pytest.raises(RuntimeError):
            live.authorize_action('return_harvest_skills', source, {**_context(), **changed})
    pending = {**source, 'actions': {**source['actions'], 'open_skill_confirmation': {'point': [350, 1100]}}}
    with pytest.raises(RuntimeError):
        live.authorize_action('return_harvest_skills', pending, _context())
    with pytest.raises(RuntimeError):
        live.authorize_action('return_harvest_skills', {**source, 'endpoint': '127.0.0.1:5557'}, _context())
    with pytest.raises(RuntimeError):
        live.authorize_action('return_harvest_skills', {**source, 'expires_at_unix_ms': 0}, _context())



def test_recover_skills_reads_summary_without_touching_a_nonempty_cart(backend_modules,tmp_path):
    harvest, live = backend_modules
    before=_source(tmp_path)
    ctx=dict(_context(),harvest_learn_skills=True)
    harvest.observe_harvest_entry(before,ctx)
    assert harvest.choose_harvest_action(before,ctx)=="return_harvest_skills"
    live.authorize_action("return_harvest_skills",before,ctx)
    unsafe=dict(before,actions=dict(before["actions"],open_skill_confirmation={"point":[333,1090]}))
    with pytest.raises(RuntimeError):
        live.authorize_action("return_harvest_skills",unsafe,ctx)
    assert ctx["harvest_learn_skills"] and not ctx.get("harvest_skill_attempted")
    ctx.update(harvest_summary={"name":"已读取"},skill_summary_return={"submitted":True})
    assert harvest.choose_harvest_action(before,ctx)=="learn_harvest_skills"


@pytest.mark.parametrize("start", ["training_rating","factor_result","training_summary","training_complete"])
def test_manual_settlement_rejoins_from_the_visible_stage_without_more_rolls(backend_modules,start):
    from threading import Event
    from types import SimpleNamespace
    harvest,live=backend_modules
    endpoint="127.0.0.1:5555"
    sequence=[]
    for page,action in [("training_rating","confirm_training_rating"),("factor_result","confirm_factors"),
                        ("factor_confirm","confirm_factor_choice"),("training_summary","next_training_summary"),
                        ("training_complete","close_completed_training")]:
        sequence.append(dict(endpoint=endpoint,page=page,frame_sha256="a"*64,actions={action:{"point":[200,300]}}))
    sequence.append(dict(endpoint=endpoint,page="home",actions={}))
    sequence=sequence[next(i for i,x in enumerate(sequence) if x['page']==start):]
    expected=[next(iter(x["actions"])) for x in sequence[:-1]]
    for step in sequence:
        if step["page"]=="factor_result":
            step["actions"]["factor_reroll"]={"point":[111,222]}
            step["factor_reroll_cost"]={"resource":"jewel","amount":30}
    actions=[]
    device=SimpleNamespace(endpoint=endpoint,context={},capture=lambda:sequence[0])
    def dispatch(action,stop):
        before=sequence.pop(0)
        harvest.authorize_harvest_action(action,before,device.context)
        harvest.mark_harvest_dispatch(action,before,device.context,"offline")
        actions.append(action)
        return dict(endpoint=endpoint,action_id=action,performed=True,observation=sequence[0])
    device.step=dispatch
    out=harvest.HarvestRunner(device,lambda _:None,Event()).run(update_team=False,execute=True,learn_skills=False)
    assert out["ok"] and not sequence[0]['actions'],out.get("reason")
    assert actions==expected and "factor_reroll" not in actions
    assert not device.context.get("completion_submitted")


def test_unbound_confirmations_and_foreign_endpoints_are_not_manual_entries(backend_modules):
    harvest,_=backend_modules
    for page in ["skill_confirmation","factor_confirm","factor_reroll_confirm","finish_confirm","team_formation","home"]:
        context=_context()
        harvest.observe_harvest_entry(dict(page=page,endpoint="127.0.0.1:5555",actions={"confirm_factor_choice":{}}),context)
        assert not context.get("visible_settlement")
    bad=dict(page="training_rating",actions={"confirm_training_rating":{}},endpoint="127.0.0.1:5556")
    with pytest.raises(RuntimeError):harvest.observe_harvest_entry(bad,_context())
    context=dict(_context(),completion_submitted=True)
    harvest.observe_harvest_entry(dict(bad,endpoint="127.0.0.1:5555"),context)
    assert not context.get("visible_settlement")
