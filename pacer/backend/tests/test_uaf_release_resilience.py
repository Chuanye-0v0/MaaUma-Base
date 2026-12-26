"""Offline checks for normal navigation, turn-local UAF data and learned skills."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
import sys

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.autonomous_training import plant_support
from core.career_runtime.portrait import PortraitCareer
from core.career_runtime.screen import Hold, Page
from core.uaf_cn.pilot import Pilot
from core.uaf_cn.policy import assemble_board


def pilot(tmp_path, turn=0):
    h = Pilot.__new__(Pilot)
    h.log = Mock(root=tmp_path)
    h.dev = SimpleNamespace(serial="offline", tap=Mock(), swipe=Mock(), adb=None)
    h.eyes = SimpleNamespace(ocr=None, engine=None)
    h.prev = None
    h.repeats = 0
    h.plan = dict(goals=[11,28,30], schedule={}, mode="regular", uma_id=103202, deck=[])
    h.state = dict(turn=turn, actions=[], entered=turn > 0)
    h.save = lambda **values: h.state.update(values)
    return h


@pytest.mark.parametrize("short", [True, False])
def test_friend_selection_uses_the_list_budget_instead_of_a_three_tap_cap(tmp_path, short):
    h = pilot(tmp_path)
    p = Page(np.zeros((1280,720,3),np.uint8), dict(tokens=[
        dict(text="选择好友协助卡", bbox=[270,40,432,78], confidence=.99)]))
    h.support = Mock(api=plant_support)
    context = dict(support_options=dict(borrow_card_id=30188), support_filters_applied=True)
    observed = dict(page="support_friend", support_list_empty=short, support_list_bottom=True,
                    support_rows=[] if short else [{"index":i} for i in range(4)],
                    actions={"support_refresh":{"point":[652,1005]}})
    limit = plant_support.refresh_limit(observed, context)
    assert limit == (16 if short else 12)
    for n in range(limit):
        context["support_refreshes"] = n
        action = plant_support.choose(observed, context)
        assert action == "support_refresh"
        h.support.analyze.return_value = dict(state=action, support_action=action, center=[652,1005])
        assert PortraitCareer.entry(h,p,True)
    assert h.dev.tap.call_count == h.support.submitted.call_count == limit
    context["support_refreshes"] = limit
    with pytest.raises(RuntimeError, match="requested_borrow_card_not_found"):
        plant_support.choose(observed,context)
    # Retain the short limit for actions that are not list searches.
    for _ in range(3):
        h.tap("other", (10,10))
    with pytest.raises(Hold):
        h.tap("other", (10,10))


def consult_available(h):
    stats=[150,160,170,180,190,90]
    hud=dict(turn=h.state["turn"], vital=80, max_vital=100, mood=3, stats=stats,
             consultation_remaining=2, heat_remaining=[0,0,0])
    tabs=[dict(slot=i, color=c, risk=2, gain=[10]*6, level_gain=2, cards=[], stats=stats, consults=2)
          for i,c in enumerate(["blue","red","red","yellow","blue"])]
    board=assemble_board(h.plan, h.state, hud, tabs, [[22]*5 for _ in range(3)])
    return board["legal_controls"]["consultation"]


def test_consumed_turn_clears_unsettled_colour_change(tmp_path):
    h=pilot(tmp_path,40)
    h.state.update(conversion=dict(turn=40,count=2,cost=1))
    assert not consult_available(h)
    h.mark_action(40, "train:1")
    h.advance(41)
    assert h.state.get("conversion") is None and consult_available(h)
    assert len(h.state["actions"])==1 and not h.dev.tap.called


def test_resuming_old_colour_change_does_not_disable_later_turns(tmp_path):
    h=pilot(tmp_path,41)
    h.state["conversion"]=dict(turn=40,count=3,cost=1)
    assert consult_available(h)
    h.state.update(conversion=dict(turn=41,count=2,cost=1))
    assert not consult_available(h)
    h.state.update(conversion=None,converted_turn=41)
    assert not consult_available(h)


def terminal_runner(tmp_path):
    h=pilot(tmp_path,77)
    h.plan.update(mode="regular", name="offline", finish="list", skill_list={
        "tiers":[{"id":"T0","skills":["cn-db:202802"]}], "through":1,"avoid":[]})
    h.state.update(finishing=True,skills_started=True)
    return h


def finished():
    return dict(ready_to_finish=True,ready_reason="small_remainder_retained",
                remaining_skill_points=15,after={"current_skill_points":15},
                diagnostics=[{"previous_points_reading":{"previous":201,"current":200}}])


def test_verified_terminal_receipt_wins_over_old_pt_ocr(tmp_path):
    h=terminal_runner(tmp_path)
    with patch("core.career_runtime.skills.terminal_identity",return_value=None), \
         patch("scripts.skill_learning_session.run_listed_terminal",return_value=(finished(),0)) as session:
        assert h.run_terminal_session(Mock())
    assert session.call_count == 1 and h.state.get("skills_done") is True
    assert h.state["remaining_pt"]==15 and not h.dev.tap.called


@pytest.mark.parametrize("changed", [
    {"degraded_reason":"selection_unverified"},
    {"diagnostics":[{"finish_identity_reading_changed":True}]},
    {"diagnostics":[{"points_reading_did_not_decrease":{"before":100,"after":100}}]},
    {"diagnostics":[{"previous_points_reading":{}},{"pending_result":True}]},
    {"after":{"current_skill_points":500}},
    {"ready_to_finish":False},
])
def test_unresolved_purchase_or_changed_identity_stays_paused(tmp_path,changed):
    h=terminal_runner(tmp_path)
    with patch("core.career_runtime.skills.terminal_identity",return_value=None), \
         patch("scripts.skill_learning_session.run_listed_terminal",return_value=({**finished(),**changed},0)), \
         pytest.raises(Hold):
        h.run_terminal_session(Mock())
    assert not h.state.get("skills_done") and not h.dev.tap.called
