"""Generic single-page guides, including late overlays and protected confirmations."""
from pathlib import Path
import hashlib
import json
from types import SimpleNamespace
import cv2
import numpy as np
import pytest
from _backend_isolation import backend_imports


@pytest.fixture(params=['backend','pacer/backend/bridges/skills/backend'])
def guide(monkeypatch,request):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT','127.0.0.1:65535')
    with backend_imports(Path(__file__).resolve().parents[1]/request.param):
        from core import passive_tutorial as tutorial
        from core import passive_popup_runtime as runtime
        from core.autonomous_training.observer import observe
        image=np.full((1280,720,3),240,np.uint8)
        cv2.circle(image,(360,1156),5,(24,222,156),-1)
        image[1194:1218,595:645]=(20,52,110)
        buttons=np.random.default_rng(55).integers(0,256,(2,62,240,3),dtype=np.uint8)
        image[1176:1238,241:481]=buttons[0]
        monkeypatch.setattr(tutorial,'button_template',lambda name:buttons[int(name=='continue')])
        tokens=[dict(text='活动说明',confidence=.98,bbox=[90,1020,300,1060]),
                dict(text='关闭',confidence=.99,bbox=[324,1195,393,1222]),
                dict(text='帮 助',confidence=.99,bbox=[587,1195,658,1222])]
        yield tutorial,runtime,observe,image,tokens


def test_single_guide_requires_both_buttons_and_a_safe_footer(guide):
    tutorial,_,_,im,tokens=guide
    found=tutorial.detect(im,tokens)
    assert found['point']==[361,1207] and found['page_count']==1 and found['button']=='关闭'
    assert not tutorial.detect(im,tokens[:-1])
    for danger in '是否 确定要 确认 购买 消耗 支付 充值 付费 密码 验证码 协议 连接 重试'.split():
        assert not tutorial.detect(im,[*tokens,dict(tokens[1],text=danger)])
    assert not tutorial.detect(im,[*tokens[:-1],dict(tokens[-1],text='奖励')])
    no_close=im.copy()
    no_close[1170:1245,190:520]=255
    assert not tutorial.detect(no_close,tokens)
    no_pager=im.copy()
    no_pager[1148:1166]=255
    assert not tutorial.detect(no_pager,tokens)


@pytest.mark.parametrize('page',['unknown','support_deck','skill_confirmation','factor_reroll_confirm'])
def test_guide_reobserves_without_replaying_navigation(guide,page,tmp_path):
    tutorial,runtime,observe,im,tokens=guide
    raw=cv2.imencode('.png',im)[1].tobytes()
    empty=cv2.imencode('.png',np.zeros_like(im))[1].tobytes()
    observed=observe(raw,tokens)
    assert observed['page']=='loading' and not observed['actions']
    taps=[]
    class Device:
        endpoint='127.0.0.1:65535'
        output_dir=tmp_path
        def command(self,*args):
            if args[2:5]==('shell','input','tap'):
                taps.append(args[5:])
                return b''
            assert args[2:]==('exec-out','screencap','-p')
            return empty if taps else raw
        def capture(self):
            buf=self.command('-s',self.endpoint,'exec-out','screencap','-p')
            return dict(page='support_deck' if taps else page,endpoint=self.endpoint,
                        frame_sha256=hashlib.sha256(buf).hexdigest(),
                        actions={},tutorial_footer=observed['tutorial_footer'])
    device=Device()
    stop=SimpleNamespace(is_set=lambda:False,wait=lambda t:False)
    with runtime.tutorial_scope(device,stop) as session:
        after=device.capture()
    if page in ('unknown','support_deck'):
        assert taps==[('361','1207')] and after['page']=='support_deck'
        assert len(session.receipts)==1
        receipt=json.loads(Path(session.receipts[0]).read_bytes())
        assert receipt['action_id']=='dismiss_passive_tutorial' and receipt['ok']
    else:
        assert not taps and after['page']==page and not session.receipts

