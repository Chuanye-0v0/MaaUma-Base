"""Role-specific routing. No desktop process, emulator, service or live inputs."""
import json
from pathlib import Path
import sys

import pytest
ROOT=Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0,str(ROOT))

from core.uaf_cn.assets import load_strategy, resolve_strategy_spec
from core.uaf_cn.plan import compile_request
from core.uaf_cn.policy import Policy


def example(tmp_path,role,sid):
    for key,items in [('roster',[dict(card_id=103202,name='测试',outfit='默认')]),
                      ('goals',[dict(card_id=103202,goals=[dict(type='debut',turn=11)])]),
                      ('supports',[])]:
        (tmp_path/(key+'.json')).write_text(json.dumps({'entries':items}),encoding='utf8')
    return dict(schema="maauma.uaf.request.v1",mode=role,strategy_id=sid,
                character_id="103202",races=[],finish="skip",
                race_retry=dict(enabled=True,max_clock_uses=1,rules={'debut':'clock','goal':'free'}))


@pytest.mark.parametrize("role,sid,version,variant,default",[
    ('parent','uaf.r5.gauge_ue','R5','GaugeUE',28),
    ('parent','uaf.r5.gauge_ue_1link','R5-L','GaugeUE',28),
    ('regular','uaf.r5.reserve','R5','Reserve',28),
    ('parent','uaf.r3.gauge_ue','R3','GaugeUE',28),
    ('regular','uaf.r3.reserve','R3','Reserve',28),
    ('parent','uaf.w2.parent','W2-Parent',None,9),
    ('regular','uaf.w2.regular','W2',None,28),
])
def test_real_catalog_contract_and_new_request(tmp_path,role,sid,version,variant,default):
    req=example(tmp_path,role,sid)
    plan=compile_request(req,reference=tmp_path)
    engine,entry,digest=load_strategy(role,sid)
    assert plan['strategy_id']==sid and plan['strategy']==entry['name']==version
    if variant: assert plan['variant']==entry['variant']==variant
    assert plan['max_risk']==default
    assert plan['race_retry']['rules']['g1']=='off'
    req['race_retry']['rules']['debut']='off'
    assert plan['race_retry']['rules']['debut']=='clock'
    strict=compile_request(dict(req,max_risk=10,dynamic_risk=False),reference=tmp_path)
    assert strict['max_risk']==10
    if version in ('R5','R5-L'):
        assert engine.VERSION==plan['strategy_version']==entry['version']=='UAF-'+version+'-20261226'
        assert digest==entry['tree_sha256'] and strict['dynamic_risk'] is False
        assert engine.__name__.split('.')[-1]==entry['module']
        for k,v in [('strategy','R3'),('variant','Vote'),('strategy_version','wrong')]:
            with pytest.raises(ValueError):
                Policy(tmp_path,dict(plan,**{k:v}))
    else:
        assert 'strategy_version' not in plan and 'dynamic_risk' not in plan
    wrong='regular' if role=='parent' else 'parent'
    with pytest.raises(ValueError):resolve_strategy_spec(wrong,sid)
    with pytest.raises(ValueError):load_strategy(wrong,sid)


def test_invalid_snapshot_never_falls_back_to_another_strategy(monkeypatch):
    from core.uaf_cn import assets
    sid = 'uaf.r5.gauge_ue'
    monkeypatch.setitem(assets.LOCAL_R5_STRATEGIES[sid], "tree_sha256", "0" * 64)
    with pytest.raises(ValueError, match="版本混用"):
        load_strategy("parent", sid)
    assert load_strategy("parent", "uaf.r3.gauge_ue")[1]["name"] == "R3"
