"""First-entry overlays precede the deck, even with a plausible deck illustration."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture
def guide(monkeypatch):
    with backend_imports(Path(__file__).resolve().parents[1]/'pacer/backend', ('core','bridges','scripts','desktop')):
        from bridges.skills.backend.core import passive_tutorial
        from core.career_runtime.portrait import PortraitCareer
        from core.career_runtime.screen import Page
        from core.career_runtime.modals import handle_passive_guide
        from core.career_runtime.flow import REOBSERVE

        im=np.full((1280,720,3),240,np.uint8)
        cv2.circle(im,(360,1156),5,(24,222,156),-1)
        im[1194:1218,595:645]=(20,52,110)
        buttons=np.random.default_rng(13).integers(0,256,(2,62,240,3),dtype=np.uint8)
        im[1176:1238,241:481]=buttons[0]
        monkeypatch.setattr(passive_tutorial,'button_template',lambda name:buttons[int(name=='continue')])
        words=[dict(text='协助卡编成',bbox=[42,148,204,186],confidence=.99),
               dict(text='效果一览',bbox=[520,1031,680,1088],confidence=.99),
               dict(text='关闭',bbox=[323,1195,393,1222],confidence=.99),
               dict(text='帮助',bbox=[587,1195,658,1222],confidence=.99)]

        class Run(PortraitCareer):
            def __init__(self):
                self.log=Mock()
                self.dev=Mock()
                self.prev=None
                self.state={"entered":False,"turn":0}
                self.run_label=lambda:'offline'
                self._unrecognized=Mock(return_value=REOBSERVE)
            def _opening(self,p):
                assert p is self.deck
                return 'deck'
            def route(self,p):raise AssertionError
            def story(self,p):raise AssertionError
            def handle_options(self,p):raise AssertionError
        yield SimpleNamespace(image=im,words=words,run=Run(),Page=Page,handler=handle_passive_guide)


def test_cover_then_fade_then_deck(guide):
    run=guide.run
    overlay=guide.Page(guide.image,{'tokens':guide.words})
    run.deck=guide.Page(np.zeros_like(guide.image),{'tokens':guide.words[:2]})
    run.page=Mock(side_effect=[overlay,overlay,run.deck])
    assert run.run(max_steps=3)=='deck'
    run.dev.tap.assert_called_once_with('dismiss_passive_tutorial',361,1207)
    assert run.state=={"entered":False,"turn":0}


@pytest.mark.parametrize('bad',['支付','借用确认','取消','重试','确认','验证码','协议','帮助缺失'])
def test_cover_cannot_fall_through_to_business_actions(guide,bad):
    tokens=guide.words[:-1] if bad=='帮助缺失' else [*guide.words,dict(guide.words[2],text=bad)]
    guide.handler(guide.run,guide.Page(guide.image,{'tokens':tokens}))
    guide.run.dev.tap.assert_not_called()
    guide.run._unrecognized.assert_called_once()
