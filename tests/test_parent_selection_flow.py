"""Exercise the existing CN opener, not the Taiwanese display reference."""
from types import SimpleNamespace

import cv2
import pytest

from core.auto_trainer import cut_restart_route as route
from core.auto_trainer.cut_farming import CutFarmingConfig, CutSession
from core.auto_trainer.parent_picker import ParentPicker
from core.career_workflow_library_v2_parts.compiler import compile_v2_document
from scripts.career_sieve_cycle import create_sieve_batch
from scripts.larc_ordinary_start import start_preselected_ordinary_career
from scripts.larc_ordinary_setup import parse_ordinary_setup
from test_parent_picker import DEFAULT, grid, label, summary, target


def document(mode):
    from core.auto_trainer.larc_strategy_versions import CURRENT_REVISION
    setup = {'character_id':'104602', 'character_name':'醒目飞鹰',
             'parent_selection':{'left':target()}}
    return compile_v2_document({'id':'one','name':'one','recipe':{'setup':setup,
        'larc_policy':{'variant':'baseline','revision':CURRENT_REVISION}}}, mode)


@pytest.mark.parametrize('mode', ['direct_career','cut_preserve','cut_then_career','ss_sieve_cycle','ace_career_cycle'])
def test_named_plan_reaches_opening(mode, tmp_path):
    doc = document(mode)
    options = doc['policies']['default']
    if mode.startswith('cut'):
        assert options['cut_options']['cut']['parent_selection']['left']['score']==DEFAULT[1]
    else:
        setup = parse_ordinary_setup(options['career_options']['setup'])
        batch=None
        if mode!='direct_career':
            root, cfg=create_sieve_batch(tmp_path,'127.0.0.1:16416',doc)
            batch=CutSession(root,cfg)
        observed=[]
        def make(session,**kwargs):
            observed.append(session.config.parent_selection)
            return lambda *args,**kw: {'ok':True}
        start_preselected_ordinary_career(SimpleNamespace(port=16416), tmp_path/'opening',
            trainee_name='醒目飞鹰', trainee_variant='104602', setup=setup, route_factory=make,
            batch_session=batch)
        assert observed[0]['left']['variant_id']==DEFAULT[0]
        assert observed[0]['left']['score']==DEFAULT[1]


def test_cn_picker_routes_return_to_existing_continue(tmp_path,monkeypatch):
    picker=ParentPicker({'left':target()})
    cfg=CutFarmingConfig('104602',device_port=16416)
    assert 'parent_selection' not in cfg.public_dict()
    monkeypatch.setattr(route,'connecting_overlay_visible',lambda *a:False)
    monkeypatch.setattr(route,'career_comic_loading_visible',lambda *a:False)
    monkeypatch.setattr(route.SafeAdvancePlanner,'_looks_like_white_loading_tips',lambda *a:False)
    monkeypatch.setattr(route.SafeAdvancePlanner,'_inheritance_select_continue_button',lambda *a:(360,1100))
    monkeypatch.setattr(route,'button_boxes',lambda image:[(200,1060,320,80)])
    def analyze(page,with_selection=True):
        image,tokens=page
        f=tmp_path/'frame.png'
        cv2.imencode('.png',image)[1].tofile(str(f))
        monkeypatch.setattr(route,'ocr_tokens',lambda *a:tokens)
        return route.analyze_restart_frame(f,config=cfg,phase='setup',check_start_tp=False,
                                         parent_picker=picker if with_selection else None)
    image,labels=summary()
    pair=image,labels+[label('继续',360,1100)]
    assert analyze(pair,False)['state']=='continue_inheritance'
    assert analyze((image,[label('协助卡编成',200,42)]))['reason']=='parent_selection_not_checked'
    for page,action in [(pair,'parent_open'),(grid(DEFAULT),'parent_select'),(grid(DEFAULT,chosen=0),'parent_confirm')]:
        result=analyze(page)
        assert result.get('parent_action')==action, result
        picker.submitted(result['parent_action'])
    assert analyze(pair)['state']=='continue_inheritance'
    assert picker.complete
