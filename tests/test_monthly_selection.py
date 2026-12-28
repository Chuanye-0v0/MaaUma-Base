"""Offline monthly roster checks. No accounts, saved frames or OCR models."""
from copy import deepcopy
from pathlib import Path

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module")
def api():
    with backend_imports(Path(__file__).resolve().parents[1] / "backend"):
        from core.monthly_match import selection
        yield selection


def roster(surface="泥地", distance="英里", selected=(0,)):
    image = np.full((1280, 720, 3), 255, np.uint8)
    tokens = []

    def add(text, x, y, w=40):
        tokens.append(dict(text=text, bbox=[x, y, x + w, y + 20], confidence=.99))

    track = "泥地" if surface == "泥地" else distance
    add("选择参赛优俊少女", 18, 14, 178)
    add(f"常规赛事 第1周 {track}", 106, 70, 250)
    add(f"阪神{surface}1800米（{distance}）顺", 38, 115, 340)
    add(surface, 482, 200)
    add(distance, 469, 245, 64)
    add("A", 548, 203, 22)
    add("S", 548, 245, 22)
    add("测试选手", 30, 500, 100)
    add("筛选：开", 274, 980, 85)
    add("评价", 418, 980)
    add("降序三", 603, 980, 67)
    add("确定", 320, 1065, 80)
    image[1043:1118, 220:500] = (20, 210, 144)
    image[653:694, 699:704] = (138, 121, 124)
    for i in range(10):
        x, y = 92 + i % 5 * 136, 791 + i // 5 * 157
        add(f"{32345 - i * 100:,}", x - 36, y - 10, 72)
        image[y - 115:y - 40, x - 36:x + 36] = (210, 80, 25)
        if i in selected:
            for side in (x - 67, x + 51):
                for top in (y - 134, y - 36):
                    image[top:top + 14, side:side + 14] = (25, 230, 160)
    return image, tokens


@pytest.mark.parametrize("surface,distance,track", [
    ("泥地", "英里", "dirt"), ("草地", "短距离", "sprint"), ("草地", "英里", "mile"),
    ("草地", "中距离", "medium"), ("草地", "长距离", "long"),
])
def test_current_filter_and_top_selected(api, surface, distance, track):
    obs = api.observe_selection(*roster(surface, distance))
    assert obs["filter_state"] == "on" and obs["track"] == track and obs["at_top"]
    assert obs["horse"] == dict(name="测试选手", score=32345, surface="A", distance="S")
    assert not ({"open_sort", "descending", "horse_0"} & obs["actions"].keys())
    memory = {}
    assert api.choose_selection(obs, memory) == "confirm_selected"
    assert api.choose_selection(obs, memory) is None


@pytest.mark.parametrize("case", ["no_grade", "no_name", "unknown_filter", "no_button", "disabled",
                                   "ascending_score", "no_score", "conflict", "wrong_course", "loading"])
def test_missing_or_contradictory_evidence_never_confirms(api, case):
    image, tokens = roster()
    if case == "disabled":
        image[1043:1118, 220:500] = 151
    elif case == "ascending_score":
        tokens[-1]["text"] = "39,999"
    elif case == "conflict":
        tokens.append(dict(text="G", bbox=[548, 245, 570, 265], confidence=.98))
    elif case == "wrong_course":
        tokens[1]["text"] = "常规赛事第1周短距离"
    elif case == "loading":
        tokens.append(dict(text="连接中", bbox=[590, 45, 678, 72], confidence=.98))
    else:
        omit = {"no_grade": "S", "no_name": "测试选手", "unknown_filter": "筛选：开",
                "no_button": "确定", "no_score": "32,345"}[case]
        tokens = [t for t in tokens if t["text"] != omit]
    obs = api.observe_selection(image, tokens)
    assert "confirm_selected" not in (obs or {}).get("actions", {})
    assert api.choose_selection(obs, {}) is None


@pytest.mark.parametrize("marks", [(), (0, 1)])
def test_missing_or_double_selection_not_a_receipt(api, marks):
    obs = api.observe_selection(*roster(selected=marks))
    assert obs["selected"] is None and "confirm_selected" not in obs["actions"]
    memory = {}
    assert api.choose_selection(obs, memory) == "horse_0"
    assert api.choose_selection(obs, memory) is None


def test_select_highest_compatible_and_wait_for_highlight(api):
    memory = {}
    low = api.observe_selection(*roster(selected=(4,)))
    assert api.choose_selection(low, memory) == "horse_0"
    assert api.choose_selection(low, memory) is None
    first = api.observe_selection(*roster())
    first["distance"] = "C"
    assert api.choose_selection(first, memory) == "horse_1"
    assert api.choose_selection(first, memory) is None
    second = api.observe_selection(*roster(selected=(1,)))
    second.update(surface="B", distance="A")
    assert api.choose_selection(second, memory) == "confirm_selected"


@pytest.mark.parametrize("distance,accepted", [("A",True),("S",True),("B",False),("C",False)])
def test_monthly_distance_bonus_keeps_the_original_reading(api,distance,accepted):
    image,tokens=roster()
    tokens=[dict(t,text=distance) if t["text"]=="S" else t for t in tokens]
    obs=api.observe_selection(image,tokens)
    assert obs["distance"]==distance
    assert api.choose_selection(obs,{})==("confirm_selected" if accepted else "horse_1")
    assert api.qualifies(dict(obs,surface="C",distance="A")) is False


def test_skip_disabled_and_preserve_available_tie(api):
    obs = api.observe_selection(*roster(selected=(2,)))
    obs["candidates"][0]["dimmed"] = True
    assert api.choose_selection(obs, {}) == "horse_1"
    obs["candidates"][2]["score"] = obs["candidates"][1]["score"]
    assert api.choose_selection(obs, {}) == "confirm_selected"


def test_order_context_and_list_changes_stop(api):
    obs = api.observe_selection(*roster(selected=(3,)))
    with pytest.raises(RuntimeError, match="selection_not_sorted"):
        api.choose_selection(dict(obs, direction="升序"), {})
    memory = {}
    assert api.choose_selection(obs, memory) == "horse_0"
    with pytest.raises(RuntimeError, match="selection_context_changed"):
        api.choose_selection(dict(obs, filter_state="off"), memory)
    changed = deepcopy(obs)
    changed["candidates"][0]["score"] += 1
    with pytest.raises(RuntimeError, match="selection_candidate_list_changed"):
        api.choose_selection(changed, memory)


def test_scroll_requires_overlap_and_only_checks_new_slots(api):
    image, tokens = roster()
    image[653:694, 699:704] = 255
    image[770:810, 699:704] = (138, 121, 124)
    middle = api.observe_selection(image, tokens)
    memory = {}
    assert api.choose_selection(middle, memory) == "scroll_top"
    assert api.choose_selection(middle, memory) is None
    top = api.observe_selection(*roster(selected=(9,)))
    for slot in top["candidates"][:9]:
        slot["dimmed"] = True
    top["surface"] = "D"
    assert api.choose_selection(top, memory) == "scroll_next"
    assert api.choose_selection(top, memory) is None
    for slot in middle["candidates"]:
        slot["score"] -= 1000
    with pytest.raises(RuntimeError, match="selection_scroll_overlap_unverified"):
        api.choose_selection(middle, memory)
    for i, slot in enumerate(middle["candidates"]):
        slot["score"] += 500
        slot["dimmed"] = i < 4
    assert api.choose_selection(middle, memory) == "horse_5"


def test_no_suitable_horse_at_verified_bottom(api):
    obs = api.observe_selection(*roster())
    for slot in obs["candidates"][1:]:
        slot["dimmed"] = True
    with pytest.raises(RuntimeError, match="no_qualified_horse"):
        api.choose_selection(dict(obs, distance="C", at_bottom=True), {})


@pytest.mark.parametrize("local,expected", [("筛选：开", "confirm_selected"), ("筛选：关", None)])
def test_weak_filter_read_requires_local_agreement(api, local, expected):
    image, tokens = roster()
    next(t for t in tokens if t["text"] == "筛选：开")["confidence"] = .86

    def ocr(crop, **options):
        return ([[local, .97]] if crop.shape[1] == 380 else []), None

    assert api.choose_selection(api.observe_selection(image, tokens, ocr), {}) == expected


def test_cannot_skip_higher_slot_without_rejection(api):
    frame = api.observe_selection(*roster(selected=(3,)))
    memory = {}
    assert api.choose_selection(frame, memory) == "horse_0"
    assert api.choose_selection(frame, memory) is None
    assert api.choose_selection(dict(frame, selection_rejection="unavailable"), memory) is None
    assert api.choose_selection(frame, memory) == "horse_1"


def test_unreadable_initial_frame_does_not_establish_top(api):
    obs = api.observe_selection(*roster())
    memory = {}
    assert api.choose_selection(dict(obs, distance=None), memory) is None
    middle = dict(obs, at_top=False, thumb_y=741, actions={"scroll_top": {}})
    assert api.choose_selection(middle, memory) == "scroll_top"
