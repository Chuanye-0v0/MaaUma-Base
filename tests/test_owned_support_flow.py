"""New-career owned deck integration. No device, login or spend actions."""
from pathlib import Path
from types import SimpleNamespace

import cv2
import pytest

from core.auto_trainer.cut_farming import CutFarmingConfig
from core.auto_trainer.cut_support_selection import SupportPreparation, owned_plan, support_api
from core.auto_trainer.run_support_profile import SCHEMA, normalize_declaration, freeze_declaration
from scripts.larc_ordinary_start import start_preselected_ordinary_career
from test_owned_support import TARGET, OLD, deck, picker, token, cards, support, DECK, LIST


def profile(ids=TARGET, active=True):
    return dict(schema_version=SCHEMA, source={'kind': 'user_declared'},
                **({'apply_owned_cards': True} if active else {}),
                cards=[dict(slot=i, card_id=str(n)) for i, n in enumerate(ids)])


def config(**kwargs):
    return CutFarmingConfig('104602', device_port=16416, support_deck=7, **kwargs)


def test_declaration_cannot_silently_edit():
    assert owned_plan(normalize_declaration(profile(active=False)), {}) is None
    imported = profile()
    imported['source']['kind'] = 'toolbox_recommendation'
    assert owned_plan(normalize_declaration(imported), vars(config())) is None
    assert 'apply_owned_cards' not in normalize_declaration(profile(active=False))


def test_five_slots_and_explicit_group():
    with pytest.raises(ValueError, match='卡组'):
        owned_plan(profile(), {'support_deck':0})
    with pytest.raises(ValueError, match='五张'):
        owned_plan(profile(TARGET[:4]), vars(config()))
    with pytest.raises(ValueError, match='重复'):
        owned_plan(profile((*TARGET,TARGET[0])), vars(config()))
    with pytest.raises(ValueError, match='不一致'):
        owned_plan(profile((*TARGET,30172)), vars(config(borrow_card_id=30114)))
    assert owned_plan(profile((*TARGET,30172)), vars(config()))['borrow_card_id']==30172


def test_frozen_profile_reaches_ordinary_start(tmp_path):
    root = tmp_path / 'one'
    freeze_declaration(root, root.name, profile())
    def factory(session, **kwargs):
        def run(ctx, output, **options):
            return session.data.get('owned_support_plan')
        return run
    plan = start_preselected_ordinary_career(SimpleNamespace(root=root, port=16416), tmp_path,
        trainee_name='醒目飞鹰', trainee_variant='104602', setup={'support_deck':7},
        route_factory=factory)
    assert plan == dict(deck=7,card_ids=list(TARGET),borrow_card_id=0)


def test_group_navigation_and_picking_are_one_flow(cards,monkeypatch):
    api = support_api()
    monkeypatch.setattr(api,'matcher',support.matcher)
    cfg=config(borrow_card_id=30172)
    prepared=SupportPreparation(cfg,api=api,ocr=lambda *_:([],None),plan=owned_plan(profile(),vars(cfg)))
    # Start on group 6. A verified green arrow is present.
    image=deck(cards,n=6)
    cv2.circle(image,(690,570),16,(30,210,125),-1)
    result=prepared.analyze(image,DECK)
    assert result['state']=='support_next',result
    prepared.submitted(result['support_action'])
    result=prepared.analyze(deck(cards),DECK)
    assert result['state']=='support_owned_open',result
    assert prepared.pending_action is None
    prepared.submitted(result['support_action'])
    assert prepared.pending_action=='support_owned_open'
    result=prepared.analyze(picker(),LIST)
    assert result['state']=='support_owned_pick',result
    prepared.submitted(result['support_action'])
    assert prepared.analyze(deck(cards,OLD),DECK)['state']=='wait'
    result=prepared.analyze(deck(cards,TARGET),DECK)
    assert prepared.pending_action is None
    assert result['state']=='support_open_friend',result
    prepared.submitted(result['support_action'])
    assert prepared.pending_action=='support_open_friend'
    prepared.reset_pending(clear_selection_state=True)
    assert prepared.pending_action is None

def build_doc(mode):
    from core.auto_trainer.larc_strategy_versions import CURRENT_REVISION
    from core.career_workflow_library_v2_parts.compiler import compile_v2_document
    return compile_v2_document({'id':'deck', 'name':'deck', 'recipe':{
        'setup':{'character_id':'104602','character_name':'醒目飞鹰','support_deck':7},
        'larc_policy':{'variant':'baseline','revision':CURRENT_REVISION},
        'support_profile':profile((*TARGET,30172))}}, mode)


@pytest.mark.parametrize('mode,phases',[
    ('direct_career',['career']),('cut_preserve',['cut']),('cut_then_career',['cut','career']),
    ('ss_sieve_cycle',['career']),('ace_career_cycle',['career'])])
def test_five_workflow_modes_keep_intent(mode, phases):
    options=build_doc(mode)['policies']['default']
    for phase in phases:
        value=options[phase+'_options']
        assert value['support_profile']['apply_owned_cards'] is True
        assert value['cut' if phase=='cut' else 'setup']['support_deck']==7


@pytest.mark.parametrize('mode',['ss_sieve_cycle','ace_career_cycle'])
def test_cycle_freezes_the_numbered_deck_before_dispatch(tmp_path,mode):
    from scripts.career_sieve_cycle import create_sieve_batch
    from core.auto_trainer.cut_farming import CutSession
    doc=build_doc(mode)
    root,cfg=create_sieve_batch(tmp_path,'127.0.0.1:16416',doc)
    reloaded=CutSession(root,cfg)
    assert reloaded.data['owned_support_plan']==dict(deck=7,card_ids=list(TARGET),borrow_card_id=30172)


def test_old_friend_must_move_before_same_character_owned(cards,monkeypatch):
    api=support_api()
    monkeypatch.setattr(api,'matcher',support.matcher)
    cfg=config(borrow_card_id=30172)
    prep=SupportPreparation(cfg,api=api,ocr=lambda *a,**kw:([],None),plan=owned_plan(profile(),vars(cfg)))
    frame=deck(cards)
    # Old friend's El Condor Pasa (30007) blocks 30161 in our first slot.
    frame[535:795,478:674]=cv2.resize(cards[30007],(196,260))
    action=prep.analyze(frame,DECK)
    assert action['state']=='support_open_friend',action
    assert action['center']==[575,650]
    frame[535:795,478:674]=cv2.resize(cards[30172],(196,260))
    result=prep.analyze(frame,DECK)
    assert result['state']=='support_owned_open',result
    assert result['owned_support_target']['card_id']==30161


def test_v2_save_and_start_reject_wrong_deck_before_directory(tmp_path):
    from scripts.larc_umaa_cut import create_batch
    from core.career_workflow import validate_start_document
    from core.career_workflow_library_v2 import normalize_library_v2, SCHEMA_V2
    setup={'character_id':'104602','character_name':'醒目飞鹰','support_deck':0}
    doc=build_doc('direct_career')
    doc['policies']['default']['career_options']['setup']=setup
    assert not validate_start_document(doc)['ok']
    with pytest.raises(ValueError,match='卡组'):
        normalize_library_v2({'schema_version':SCHEMA_V2,'builds':[{'id':'test','name':'test',
            'recipe':{'setup':setup,'support_profile':profile()}}]})
    with pytest.raises(ValueError,match='五张'):
        create_batch(tmp_path,config(),support_profile=profile(TARGET[:-1]))
    assert not (tmp_path/'runs').exists()
