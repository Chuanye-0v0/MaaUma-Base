"""Foy Stakes T52: tactic header and footer appeared before the style row."""
from dataclasses import replace
from types import SimpleNamespace

import cv2

from test_larc_solo_leader_tactics import _synth_modal_image, _synth_preview_image
from core.auto_trainer.racing.executor_postconditions import apply_session_updates
from core.auto_trainer.racing.models import RaceRoutePolicy, RaceRouteSession
from core.auto_trainer.racing.planner import RaceRoutePlanner
from scripts.larc_race.transitions import _race_text_transition


LOADING_TEXT = "战术\n序盘~中盘\n取消\n确定"
MODAL_TEXT = "战术 序盘~中盘 后追B 居中A 跟前A 领跑C 已选择 取消 确定"
PREVIEW_TEXT = ("GII 福伊锦标 人气第1 属性 技能 基础能力 适应性 草地A 中距离 居中A 干劲 极佳 "
                "战术 跟前 居中 领跑 后追 更改战术 查看结果 前往赛事")


def test_foy_preview_waits_for_four_styles_and_resumes_original_race(tmp_path):
    planner = RaceRoutePlanner()
    session = RaceRouteSession()
    policy = RaceRoutePolicy(
        scenario="larc", desired_run_style="front", post_entry_only=True,
        allow_enter_race=False, allow_locked_race_entry=True, allow_confirm_race=True,
        allow_quick_result=True, allow_skip_race_scene=True,
    )
    taps = []

    def plan(image, text):
        path = tmp_path / "preview.png"
        assert cv2.imwrite(str(path), image)
        result = planner.plan(path, policy=replace(policy, visible_text=text), session=session,
                              allow_gentle_transition_wait=True)
        if result["action"] == "tap":
            taps.append(result["reason"])
            apply_session_updates(SimpleNamespace(session=session, base_policy=policy, decision=result),
                                  result["tap"])
        return result

    preview = _synth_preview_image(solo_leader=False)
    assert plan(preview, PREVIEW_TEXT)["reason"] == "race_tactic_open"
    assert session.pending_tactic_target == "front"
    # The Foy frame has a blank white area below the course diagram.
    loading = _synth_modal_image("middle")
    loading[612:876, 5:715] = 250
    waiting = plan(loading, LOADING_TEXT)
    assert waiting["reason"] == "race_tactic_selection_loading"
    assert _race_text_transition({"performed": True, "decision": waiting, "reason": waiting["reason"]})
    assert session.pending_tactic_target == "front" and not waiting.get("tap")

    selecting = plan(_synth_modal_image("middle"), MODAL_TEXT)
    assert selecting["reason"] == "race_tactic_select"
    assert selecting["tap"]["x"] == 436
    assert plan(_synth_modal_image("front"), MODAL_TEXT)["reason"] == "race_tactic_confirm"
    assert session.pending_tactic_target is None and session.tactic_modal_closing
    assert plan(loading, LOADING_TEXT)["reason"] == "race_tactic_modal_closing"
    plan(preview, PREVIEW_TEXT.replace("居中A", "跟前A"))
    assert taps == ["race_tactic_open", "race_tactic_select", "race_tactic_confirm", "view_race_result"]
