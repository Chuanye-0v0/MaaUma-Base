"""Offline label contract for a card, distinct from appraisal/paid rerolls."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import pytest
from _backend_isolation import backend_imports
from test_shared_factor_pacer import (pacer, d1, playback, plan, result, TAIL, controls, ENDPOINT)

ROOT=Path(__file__).resolve().parents[1]


@pytest.mark.parametrize("previous",[None,"open_designation","change_designation","pick_designation",
                                     "apply_designation","use_designation"])
def test_portrait_unassigned_warning_never_discards_a_requested_factor(previous):
    from unittest.mock import Mock
    import numpy as np
    with backend_imports(ROOT/"pacer/backend"):
        from core.career_runtime.finish import FreeFinish
        from core.career_runtime.screen import Page, Hold
        image=np.zeros((1280,720,3),np.uint8)
        image[800:900,390:625]=(40,210,110)
        labels=[("指定因子确认",360,420),("尚未指定因子，直接完成养成？",360,645),
                ("取消",150,851),("确定",518,851)]
        page=Page(image,dict(tokens=[dict(confidence=.98,text=t,bbox=[x-40,y-15,x+40,y+15])
                                     for t,x,y in labels]))
        pilot=SimpleNamespace(plan=dict(factor_plan=dict(factor_profile=dict(designated_factor="blue:速度"))),
            state=dict(finishing=True,designation_action=previous,exit_training=previous=="use_designation"),
            save=Mock(),tap=Mock(),log=Mock())
        if previous:
            with pytest.raises(Hold,match="指定因子尚未生效"):
                FreeFinish.terminal(pilot,page)
            pilot.tap.assert_not_called()
            pilot.save.assert_not_called()
        else:
            assert FreeFinish.terminal(pilot,page)
            pilot.tap.assert_called_once_with("cancel-unassigned-factor",(150,851),limit=2)
            pilot.tap.reset_mock()
            pilot.plan={}
            assert FreeFinish.terminal(pilot,page)
            pilot.tap.assert_called_once_with("confirm-unassigned-factor",(518,851),limit=1)


def observation(api, ctx, *labels):
    frame=dict(page="unknown", endpoint=ENDPOINT, actions={})
    tokens=[dict(text=word,confidence=1,bbox=[120,200+40*i,320,230+40*i]) for i,word in enumerate(labels)]
    api.observe(tokens,frame,ctx)
    return frame


@pytest.mark.parametrize("backend",["backend","pacer/backend/bridges/skills/backend"])
@pytest.mark.parametrize("key",["pink:中距离","blue:耐力"])
def test_single_factor_selection_only_on_active_pass(backend,key,monkeypatch):
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT",ENDPOINT)
    with backend_imports(ROOT/backend):
        from core import factor_designation as api
        from core.autonomous_training.harvest import choose_harvest_action,authorize_harvest_action,mark_harvest_dispatch
        ctx=dict(harvest_active=True,mode="harvest",completion_submitted=True,
                 harvest_preset={"factor_profile":{"designated_factor":key}})
        def click(expected,*labels):
            frame=observation(api,ctx,*labels)
            action=choose_harvest_action(frame,ctx)
            assert action==expected
            authorize_harvest_action(action,frame,ctx)
            mark_harvest_dispatch(action,frame,ctx,Path("offline-only"))
            return frame
        click("open_designation","不指定因子并完成","指定因子并完成")
        click("change_designation","因子指定","速度","变更","因子指定通行证已生效","取消","使用")
        choices=["变更指定因子","速度","耐力","中距离","长距离","取消","确定"]
        choice=click("pick_designation",*choices)
        assert choice["actions"]["pick_designation"]["point"][1]==215+40*choices.index(key.split(":")[1])
        click("apply_designation",*choices)
        with pytest.raises(RuntimeError,match="不符"):
            choose_harvest_action(observation(api,ctx,"因子指定","速度","变更","因子指定通行证已生效","取消","使用"),ctx)
        labels=["因子指定",key.split(":")[1],"变更","因子指定通行证已生效","取消","使用"]
        use=observation(api,ctx,*labels)
        assert choose_harvest_action(use,ctx)=="use_designation"
        for price in ("消耗100个宝石","使用因子指定券","购买通行证",""):
            changed=observation(api,ctx,*labels[:3],price,*labels[-2:])
            with pytest.raises(RuntimeError):
                choose_harvest_action(changed,ctx)
        click("use_designation",*labels)
        with pytest.raises(RuntimeError):
            choose_harvest_action(use,ctx)


def test_pacer_settlement_uses_frozen_red_factor_no_reroll(playback):
    p=playback
    profile=plan(rolls=0,tp=0,jewel=0)
    key="pink:英里"
    profile["factor_profile"].update(designated_factor=key,requirements={},weights=[])
    p.bind(profile)
    def screen(page,action,**kw):
        return dict(page=page,actions=controls(action),designation_target=key,**kw)
    p.frames=[screen("designation_offer","open_designation"),
              screen("designation_pass","change_designation",designation_current="blue:速度",designation_pass_valid=True),
              screen("designation_choices","pick_designation"),
              screen("designation_choices","apply_designation"),
              screen("designation_pass","use_designation",designation_current=key,designation_pass_valid=True),
              result(1,key=key),*TAIL]
    out=p.call()
    assert out["ok"],out["reason"]
    assert p.actions==["open_designation","change_designation","pick_designation","apply_designation",
                       "use_designation","confirm_factors","confirm_factor_choice"]
    assert p.call()==out and len(p.actions)==7


def test_pacer_unconfigured_never_uses_a_pass(playback):
    playback.bind(None)
    playback.frames=[dict(page="designation_offer",designation_target=None,actions=controls("skip_designation")),result(1),*TAIL]
    out=playback.call()
    assert out["ok"],out["reason"]
    assert playback.actions==["skip_designation","confirm_factors","confirm_factor_choice"]


@pytest.fixture
def finish_offer():
    from unittest.mock import Mock
    with backend_imports(ROOT / "pacer/backend"):
        from core.career_runtime import portrait
        from core.career_runtime.finish import FreeFinish
        from core.career_runtime.screen import Page, Hold

        class Pilot(FreeFinish, portrait.PortraitCareer):
            def __init__(self):
                self.idle = 0
                self.plan = dict(factor_plan=dict(factor_profile=dict(designated_factor="pink:长距离")))
                self.state = dict(finishing=True, skills_done=True)
                self.log, self.tap = Mock(), Mock()

            def save(self, **fields):
                self.state.update(fields)

        def page(*rows):
            tokens = [dict(text=text, bbox=[x-8,y-8,x+8,y+8], confidence=score)
                      for text,x,y,score in rows]
            return Page(None, dict(tokens=tokens))

        def offer(text="", confidence=.99, *extra):
            return page(("养成结束确认",360,326,.99), ("确定要结束养成吗",360,422,.99),
                        ("指定因子后结束",191,786,.99), ("完成",531,786,.99),
                        (text,191,814,confidence), ("取消",360,920,.99), *extra)

        yield Pilot(), page, offer, Hold


def test_pass_fade_reobserves_without_saving_or_skipping(finish_offer):
    pilot, _, offer, _ = finish_offer
    before = deepcopy(pilot.state)
    pilot._finish(offer("指定奥子通行证生效中", .78))
    pilot._finish(offer("指定因子通行证生效中", .79))
    assert pilot.idle == 2 and pilot.state == before
    pilot.tap.assert_not_called()
    stable = offer("指定因子通行证生效中", .80)
    pilot._finish(stable)
    pilot._finish(stable)
    pilot.tap.assert_called_once_with("open-designation", (191,786), limit=1)
    assert pilot.state["designation_action"] == "open_designation"


def test_absent_pass_holds_after_two_read_only_rechecks(finish_offer):
    pilot, _, offer, Hold = finish_offer
    for _ in range(2):
        pilot._finish(offer())
    with pytest.raises(Hold, match="未确认指定因子通行证免费有效"):
        pilot._finish(offer())
    assert pilot.log.wait.call_count == 2
    pilot.tap.assert_not_called()
    assert "designation_action" not in pilot.state


@pytest.mark.parametrize("caption", ["", "指定因子通行证生效中"])
@pytest.mark.parametrize("price", ["使用因子指定券", "消耗100个宝石", "100", "通行证已过期"])
def test_priced_offer_still_holds_immediately(finish_offer, caption, price):
    pilot, _, offer, Hold = finish_offer
    with pytest.raises(Hold, match="未确认指定因子通行证"):
        pilot._finish(offer(caption, .99, (price,200,600,.99)))
    pilot.tap.assert_not_called()
    assert pilot.idle == 0


@pytest.mark.parametrize("caption,after", [("", "500"), ("指定因子通行证生效中", "400")])
def test_pass_confirmation_missing_or_not_free_still_holds(finish_offer, caption, after):
    pilot, page, _, Hold = finish_offer
    pilot.state["designation_action"] = "open_designation"
    modal = page(("确认指定因子",360,350,.99), ("长距离",300,570,.99),
                 ("变更",515,570,.99), (caption,260,630,.99), ("持有",160,700,.99),
                 ("500",302,700,.99), (after,470,700,.99),
                 ("取消",186,850,.99), ("使用",517,850,.99))
    with pytest.raises(Hold, match="未确认指定因子通行证"):
        pilot._finish(modal)
    pilot.tap.assert_not_called()
    assert pilot.idle == 0


@pytest.mark.parametrize("backend", ["backend", "pacer/backend/bridges/skills/backend"])
def test_unread_offer_does_not_authorize_dispatch(backend):
    with backend_imports(ROOT / backend):
        from core import factor_designation as api
        ctx = dict(mode="harvest", harvest_active=True, finish_entry_verified=True,
                   harvest_preset={"factor_profile": {"designated_factor": "pink:长距离"}})
        for text, unread in [("还剩24天截止", True), ("消耗100个宝石", False)]:
            obs = observation(api, ctx, "指定因子后结束", "完成", text)
            assert obs["designation_pass_unread"] is unread
            assert obs["designation_pass_valid"] is False and obs["actions"] == {}
            with pytest.raises(RuntimeError, match="未确认因子指定通行证"):
                api.choose(obs, ctx)
