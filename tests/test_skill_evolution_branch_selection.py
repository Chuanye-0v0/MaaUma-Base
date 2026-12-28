"""Offline tests for multi-branch / named skill evolution selection."""
from __future__ import annotations

import importlib.util
from copy import deepcopy
import json
import sys
from pathlib import Path

import cv2
import numpy as np
import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
PACER_BE = REPO_ROOT / "pacer" / "backend"
BRIDGE_BE = PACER_BE / "bridges" / "skills" / "backend"
if str(PACER_BE) not in sys.path:
    sys.path.insert(0, str(PACER_BE))

from core.skill_planner.tiered_skill_compiler import normalize_evolution_policy  # noqa: E402
from core.skill_planner import skill_evolution  # noqa: E402
from core.shared_skill_list import bind_career_skills, bind_workflow_skills  # noqa: E402


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_bridge_harvest_observer():
    if str(BRIDGE_BE) not in sys.path:
        sys.path.insert(0, str(BRIDGE_BE))
    return _load_module(
        "test_evo_harvest_observer",
        BRIDGE_BE / "core" / "autonomous_training" / "harvest_observer.py",
    )


def _encode(img: np.ndarray) -> bytes:
    ok, buf = cv2.imencode(".png", img)
    assert ok
    return buf.tobytes()


def _make_dual_branch_evo_frame(
    *,
    selected: str = "branch_1",  # "branch_1" | "branch_2" | "skip" | "none"
    confirm_bright: bool = True,
    with_bottom_header_only: bool = False,
) -> tuple[bytes, list[dict]]:
    img = np.full((1280, 720, 3), 245, dtype=np.uint8)
    # Two pink option cards at y=340..490 and y=510..660, x=110..660
    # BGR for HSV H~165, S~100, V~240 -> (210, 145, 240)
    img[340:490, 110:660] = (210, 145, 240)
    img[510:660, 110:660] = (210, 145, 240)

    # Radio circles at x=64, y=415 (branch_1), y=585 (branch_2), y=735 (不进化)
    y_map = {"branch_1": 415, "branch_2": 585, "skip": 735}
    for key, ry in y_map.items():
        if selected == key:
            cv2.circle(img, (64, ry), 14, (35, 195, 95), -1)  # HSV green
        else:
            cv2.circle(img, (64, ry), 14, (200, 200, 200), 2)

    if confirm_bright:
        img[1142:1214, 376:658] = (40, 210, 110)

    tokens = [
        {"text": "技能进化选择", "confidence": 0.99, "bbox": [240, 30, 480, 75]},
        {"text": "技能进化①", "confidence": 0.99, "bbox": [90, 110, 220, 140]},
        {"text": "大胃王", "confidence": 0.99, "bbox": [210, 155, 310, 190]},
        {"text": "<战术：跟前>", "confidence": 0.96, "bbox": [210, 215, 340, 240]},
        {"text": "笠松的大胃王", "confidence": 0.99, "bbox": [230, 360, 390, 390]},
        {"text": "饥饿的怪物", "confidence": 0.99, "bbox": [230, 530, 370, 560]},
        {"text": "不进化", "confidence": 0.99, "bbox": [130, 720, 220, 750]},
        {"text": "请选择进化技能", "confidence": 0.99, "bbox": [240, 1020, 480, 1060]},
        {"text": "确定", "confidence": 0.99, "bbox": [460, 1160, 570, 1200]},
    ]
    if with_bottom_header_only:
        tokens.append({"text": "技能进化②", "confidence": 0.99, "bbox": [90, 820, 220, 850]})
        tokens.append({"text": "曲线行家", "confidence": 0.99, "bbox": [210, 870, 340, 905]})
    return _encode(img), tokens


def test_normalize_evolution_policy_accepts_named_targets_and_branches():
    p = normalize_evolution_policy({
        "enabled": True,
        "default_branch": "original",
        "overrides": {
            "大胃王": "饥饿的怪物",
            "曲线行家": "skip",
            "弧线大师": "branch_2",
        },
    })
    assert p["overrides"]["大胃王"] == "饥饿的怪物"
    assert p["overrides"]["曲线行家"] == "skip"
    assert p["overrides"]["弧线大师"] == "branch_2"

    with pytest.raises(ValueError, match="arc_policy_evolution_override_entry_invalid"):
        normalize_evolution_policy({"enabled": True, "overrides": {"大胃王": ""}})


@pytest.mark.parametrize("card,expected", [
    ("100601", "饥饿的怪物"), ("100602", "大快朵颐式养生"), ("current", None), ("validation", None)
])
def test_outfit_specific_settings_freeze_before_d1_without_buying_gold(card, expected):
    policy = {"enabled": True, "by_card": {
        "100601": {"201351": "100601121", "200341": "skip"}, "100602": {"201351": "100602111"}}}
    options = {"setup": {"character_id": card}, "arc_policy": {"enabled": False, "evolution_policy": policy}}
    saved = deepcopy(options)
    timing = {"arc_policy": deepcopy(options["arc_policy"])}
    bind_career_skills(timing, options)
    frozen = timing["arc_policy"]["evolution_policy"]
    assert frozen["overrides"].get("大胃王") == expected
    assert frozen["overrides"].get("曲线行家") == ("skip" if card == "100601" else None)
    assert "by_card" not in frozen and not timing["arc_policy"]["enabled"]
    assert "shared_skill_lists" not in timing
    # The cut-to-career transition has no mid list or shared list.
    workflow = {}
    bind_workflow_skills(workflow, options, "career")
    assert workflow == {"skill_timing": {"arc_policy": {"evolution_policy": frozen}}}
    assert saved == options
    if card == "100601":
        raw, tokens = _make_dual_branch_evo_frame()
        observation = _load_bridge_harvest_observer().observe_harvest(raw, tokens, evolution_policy=frozen)
        assert observation["actions"]["select_skill_evolution"]["point"] == [64, 585]
        policy["by_card"]["100601"]["201351"] = "skip"
        assert frozen["overrides"]["大胃王"] == expected


@pytest.mark.parametrize("branch,y", [("100601121",585), ("skip",735), ("100602111",735)])
def test_uaf_freezes_outfit_and_honors_old_plans_in_awakening(monkeypatch, branch, y):
    from types import SimpleNamespace
    from unittest.mock import Mock
    from core.uaf_cn import plan
    from core.uaf_cn.finish import Finish
    from core.career_runtime.screen import Page

    key = ("100601", "201351")
    monkeypatch.setattr(skill_evolution, "_catalog", lambda _: (
        {key:"大胃王"}, {(key, "100601121"):"饥饿的怪物"}))
    monkeypatch.setattr(plan, "race_map", lambda: {})
    tables = {"roster.json":[dict(card_id=100601, name="小栗帽", outfit="原版")],
              "goals.json":[dict(card_id=100601, goals=[dict(type="debut",turn=11)])],
              "supports.json":[]}
    monkeypatch.setattr(plan, "read", lambda path: dict(entries=tables[path.name]))
    options = dict(enabled=True, default_branch="original",
                   by_card={"100601":{"201351":branch}},overrides={"全神贯注":"skip"})
    original = deepcopy(options)
    frozen = plan.compile_request(dict(schema="maauma.uaf.request.v1", character_id="100601",
        mode="regular", strategy_id="uaf.r3.reserve", evolution_policy=options))
    assert frozen["evolution_policy"]["overrides"] == {
        "大胃王":"饥饿的怪物" if branch=="100601121" else "skip", "全神贯注":"skip"}
    assert "by_card" not in frozen["evolution_policy"]
    raw, tokens = _make_dual_branch_evo_frame()
    tokens[0]["text"]="觉醒技能进化选择"
    page = Page(cv2.imdecode(np.frombuffer(raw,np.uint8),cv2.IMREAD_COLOR),dict(tokens=tokens))
    for policy in (options,frozen["evolution_policy"]):
        actor = SimpleNamespace(plan=dict(uma_id=100601,evolution_policy=policy),state={},log=Mock(),tap=Mock())
        assert Finish.evolve(actor,page)
        actor.tap.assert_called_once_with("pick-awakening",[64,y],limit=3)
    assert options == original


def test_card_specific_default_supersedes_legacy_override_only_for_that_card():
    policy = {"enabled":True, "overrides":{"大胃王":"skip"}, "by_card":{"100601":{"201351":"default"}}}
    assert skill_evolution.freeze_evolution(policy, "100601")["overrides"] == {}
    assert skill_evolution.freeze_evolution(policy, "100602")["overrides"] == {"大胃王":"skip"}
    policy["by_card"]["100601"]["201351"] = "100602111"
    assert skill_evolution.freeze_evolution(policy, "100601")["overrides"] == {"大胃王":"skip"}
    assert normalize_evolution_policy(None)["enabled"]
    with pytest.raises(ValueError, match="evolution_choice"):
        normalize_evolution_policy({"by_card":{"100601":{"201351":"饥饿的怪物"}}})


def test_uaf_translations_cannot_replace_named_cn_branches_or_authorize_input(tmp_path):
    import shutil
    master = Path("skills/cn_larc_end/cn_skill_planner_catalog.json")
    (tmp_path/master.parent).mkdir(parents=True)
    shutil.copyfile(skill_evolution.DATA/master, tmp_path/master)
    path = tmp_path/"cn_uaf_end/evolution.json"
    path.parent.mkdir()
    entry = dict(card_id="100601", from_skill_id="201351", from_name="大胃王", name="仅供参考", cn_verified=False)
    path.write_text(json.dumps({"schema":1,"entries":[dict(entry, skill_id="100601121"),
        dict(entry, skill_id="100601131"), dict(entry, skill_id="100601141", cn_verified=True, name="已确认追加分支")]}),
        encoding="utf-8")
    originals, branches = skill_evolution._catalog(tmp_path)
    key = ("100601", "201351")
    assert originals[key] == "大胃王"
    assert branches[key, "100601121"] == "饥饿的怪物"
    assert (key, "100601131") not in branches
    assert branches[key, "100601141"] == "已确认追加分支"


def test_dual_branch_evolution_selects_branch2_then_confirms():
    ho = _load_bridge_harvest_observer()
    sw = _load_module(
        "test_evo_settlement_worker",
        PACER_BE / "scripts" / "larc_d1_settlement_worker.py",
    )
    policy = {"enabled": True, "default_branch": "original", "overrides": {"大胃王": "饥饿的怪物"}}

    # 1. Default branch_1 (笠松的大胃王) selected + confirm bright -> must click branch_2 (饥饿的怪物) at y=585
    raw1, toks1 = _make_dual_branch_evo_frame(selected="branch_1", confirm_bright=True)
    obs1 = ho.observe_harvest(raw1, toks1, evolution_policy=policy)
    assert obs1["page"] == "skill_evolution_select"
    assert "confirm_skill_evolution_selection" not in obs1["actions"]
    assert obs1["actions"]["select_skill_evolution"]["point"] == [64, 585]
    assert sw._settlement_action(obs1, {}) == "select_skill_evolution"

    # 2. branch_2 (饥饿的怪物) now green + confirm bright -> confirms
    raw2, toks2 = _make_dual_branch_evo_frame(selected="branch_2", confirm_bright=True)
    obs2 = ho.observe_harvest(raw2, toks2, evolution_policy=policy)
    assert "select_skill_evolution" not in obs2["actions"]
    assert "confirm_skill_evolution_selection" in obs2["actions"]
    assert sw._settlement_action(obs2, {}) == "confirm_skill_evolution_selection"


def test_dual_branch_evolution_skip_and_scroll_for_offscreen_override():
    ho = _load_bridge_harvest_observer()

    # Skip override selects 不进化 radio at y=735
    skip_policy = {"enabled": True, "default_branch": "original", "overrides": {"大胃王": "skip"}}
    raw_skip, toks_skip = _make_dual_branch_evo_frame(selected="branch_1", confirm_bright=True)
    obs_skip = ho.observe_harvest(raw_skip, toks_skip, evolution_policy=skip_policy)
    assert obs_skip["actions"]["select_skill_evolution"]["point"] == [64, 735]

    # When 大胃王 is satisfied (branch_2 green) and 曲线行家 options are scrolled off-screen -> scroll
    scroll_policy = {
        "enabled": True,
        "default_branch": "original",
        "overrides": {"大胃王": "饥饿的怪物", "曲线行家": "skip"},
    }
    raw_scroll, toks_scroll = _make_dual_branch_evo_frame(
        selected="branch_2", confirm_bright=True, with_bottom_header_only=True
    )
    obs_scroll = ho.observe_harvest(raw_scroll, toks_scroll, evolution_policy=scroll_policy)
    assert "scroll_skill_evolution" in obs_scroll["actions"]
    assert "confirm_skill_evolution_selection" not in obs_scroll["actions"]

    # Without policy, legacy behavior confirms immediately when confirm is bright
    raw_leg, toks_leg = _make_dual_branch_evo_frame(selected="branch_1", confirm_bright=True)
    obs_leg = ho.observe_harvest(raw_leg, toks_leg, evolution_policy=None)
    assert "confirm_skill_evolution_selection" in obs_leg["actions"]


@pytest.mark.parametrize("selected,bright,partial", [
    ("branch_2", True, False), ("skip", True, False),
    ("branch_1", False, False), ("branch_1", True, True),
])
def test_legacy_confirmation_cannot_switch_options_or_approve_partial_groups(selected,bright,partial):
    raw,tokens=_make_dual_branch_evo_frame(selected=selected,confirm_bright=bright,
                                          with_bottom_header_only=partial)
    obs=_load_bridge_harvest_observer().observe_harvest(raw,tokens,evolution_policy=None)
    assert not {"confirm_skill_evolution_selection","select_skill_evolution"} & obs["actions"].keys()


def _numbered_policy(target="branch_2"):
    return {"enabled": True, "default_branch": "original", "overrides": {"大胃王": target}}


@pytest.mark.parametrize("selection", ["none", "branch_1"])
def test_missing_lower_view_never_promotes_first_card(selection):
    ho = _load_bridge_harvest_observer()
    raw, tokens = _make_dual_branch_evo_frame(selected=selection)
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    img[505:770] = 245
    clipped = [t for t in tokens if not 505 <= t["bbox"][1] < 770]
    obs = ho.observe_harvest(_encode(img), clipped, evolution_policy=_numbered_policy())
    assert obs["page"] == "skill_evolution_select"
    assert obs["actions"] == {}
    # Restoring the same page must immediately select branch 2, even when
    # the first option was already green and the confirm control was lit.
    after = ho.observe_harvest(raw, tokens, evolution_policy=_numbered_policy())
    assert after["actions"]["select_skill_evolution"]["point"] == [64, 585]


@pytest.mark.parametrize("selected", [False, True])
def test_complete_single_option_still_works_without_extra_swipes(selected):
    ho = _load_bridge_harvest_observer()
    raw, tokens = _make_dual_branch_evo_frame(selected="branch_1" if selected else "none")
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    img[500:770] = 245
    cv2.circle(img, (64, 565), 14, (200, 200, 200), 2)
    tokens = [t for t in tokens if t["text"] != "饥饿的怪物"]
    next(t for t in tokens if t["text"] == "不进化")["bbox"] = [130, 550, 220, 580]
    single = _encode(img)
    policy = {"enabled": True, "default_branch": "scenario", "overrides": {}}
    obs = ho.observe_harvest(single, tokens, evolution_policy=policy)
    if selected:
        assert list(obs["actions"]) == ["confirm_skill_evolution_selection"]
    else:
        assert obs["actions"]["select_skill_evolution"]["point"] == [64, 415]
    # An explicit name is not a general preference for the second option.
    strict = ho.observe_harvest(single, tokens, evolution_policy=_numbered_policy("饥饿的怪物"))
    assert not strict["actions"]


def test_occluded_card_does_not_look_like_single_choice():
    ho = _load_bridge_harvest_observer()
    raw, tokens = _make_dual_branch_evo_frame(selected="branch_1")
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    img[505:690] = 245  # gap before 不进化 is still the size of another card
    obs = ho.observe_harvest(_encode(img), [t for t in tokens if t["text"] != "饥饿的怪物"],
                             evolution_policy=_numbered_policy())
    assert obs["actions"] == {}


def test_named_evolution_waits_for_its_title_and_radio():
    ho = _load_bridge_harvest_observer()
    raw, tokens = _make_dual_branch_evo_frame(selected="branch_1")
    policy = _numbered_policy("饥饿的怪物")
    partial = [dict(t, text="怪物") if t["text"] == "饥饿的怪物" else t for t in tokens]
    assert not ho.observe_harvest(raw, partial, evolution_policy=policy)["actions"]
    both = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    cv2.circle(both, (64, 585), 14, (35, 195, 95), -1)
    assert not ho.observe_harvest(_encode(both), tokens, evolution_policy=policy)["actions"]


def test_clipped_lower_group_scrolls_then_uses_the_original_group_name():
    ho = _load_bridge_harvest_observer()
    raw, tokens = _make_dual_branch_evo_frame(selected="branch_1")
    img = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    clipped = img.copy()
    clipped[100:1015] = 245
    clipped[540:1015] = img[110:585]
    shifted = []
    for t in tokens:
        x, y, right, bottom = t["bbox"]
        if 100 <= y < 1015:
            if bottom + 430 > 1015:
                continue
            t = dict(t, bbox=[x, y + 430, right, bottom + 430])
        shifted.append(t)
    first = ho.observe_harvest(_encode(clipped), shifted, evolution_policy=_numbered_policy())
    assert list(first["actions"]) == ["scroll_skill_evolution"]
    swipe = first["actions"]["scroll_skill_evolution"]
    assert swipe["point"][1] > swipe["end"][1]
    assert swipe["focus"][1] == "大胃王"
    seen = ho.observe_harvest(raw, tokens, evolution_policy=_numbered_policy(), evolution_anchor=swipe["focus"])
    assert seen["actions"]["select_skill_evolution"]["point"] == [64, 585]
    unbound = [t for t in tokens if t["text"] not in ("技能进化①", "大胃王")]
    after = ho.observe_harvest(raw, unbound, evolution_policy=_numbered_policy())
    assert list(after["actions"]) == ["scroll_skill_evolution"]
    rewind = after["actions"]["scroll_skill_evolution"]
    assert rewind["point"][1] < rewind["end"][1]


def test_disabled_policy_explicitly_selects_no_evolution():
    ho = _load_bridge_harvest_observer()
    raw, tokens = _make_dual_branch_evo_frame(selected="branch_1", confirm_bright=True)
    disabled = dict(_numbered_policy(), enabled=False)
    result = ho.observe_harvest(raw, tokens, evolution_policy=disabled)
    assert result["actions"]["select_skill_evolution"]["point"] == [64, 735]
    assert "confirm_skill_evolution_selection" not in result["actions"]
    raw, tokens = _make_dual_branch_evo_frame(selected="skip", confirm_bright=True)
    result = ho.observe_harvest(raw, tokens, evolution_policy=disabled)
    assert "confirm_skill_evolution_selection" in result["actions"]


def test_confirm_disabled_below_complete_group_can_reveal_next_section():
    ho = _load_bridge_harvest_observer()
    raw, tokens = _make_dual_branch_evo_frame(selected="branch_2", confirm_bright=False)
    obs = ho.observe_harvest(raw, tokens, evolution_policy=_numbered_policy())
    move = obs["actions"]["scroll_skill_evolution"]
    assert move["point"][1] > move["end"][1]


def test_scroll_overlapping_groups_keeps_named_target_and_ignores_prior_tail():
    ho = _load_bridge_harvest_observer()
    policy = _numbered_policy("饥饿的怪物")
    policy["overrides"]["曲线行家"] = "skip"
    raw, tokens = _make_dual_branch_evo_frame(selected="branch_2", with_bottom_header_only=True)
    first = ho.observe_harvest(raw, tokens, evolution_policy=policy)
    move = first["actions"]["scroll_skill_evolution"]
    assert move["focus"][1] == "曲线行家"

    view = np.full((1280, 720, 3), 245, dtype=np.uint8)
    view[103:200, 110:660] = (210, 145, 240)  # tail of 大胃王
    view[590:740, 110:660] = (210, 145, 240)
    view[1142:1214, 376:658] = (40, 210, 110)
    cv2.circle(view, (64, 665), 14, (35, 195, 95), -1)
    cv2.circle(view, (64, 815), 14, (200, 200, 200), 2)
    shifted = [t for t in tokens if t["text"] in {"技能进化选择", "请选择进化技能", "确定"}]
    for text, y in [("不进化", 260), ("技能进化②", 360), ("曲线行家", 410),
                    ("弧线大师", 610), ("不进化", 800)]:
        shifted.append(dict(text=text, confidence=.99, bbox=[140, y, 250, y + 30]))
    obs = ho.observe_harvest(_encode(view), shifted, evolution_policy=policy, evolution_anchor=move["focus"])
    assert obs["actions"]["select_skill_evolution"]["point"] == [64, 815]
    assert obs["actions"]["select_skill_evolution"]["base_skill"] == "曲线行家"
    wrong = ho.observe_harvest(_encode(view), shifted, evolution_policy=policy,
                               evolution_anchor=("技能进化②", "其他技能", False))
    assert not {"select_skill_evolution", "confirm_skill_evolution_selection"} & wrong["actions"].keys()
