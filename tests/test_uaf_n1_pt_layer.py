"""Offline regression tests for UAF N1-Lite Ace Pt priority layer (r4) & optional extra races."""
from copy import deepcopy
import json
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

PACER = Path(__file__).resolve().parents[1] / "pacer/backend"
if str(PACER) not in sys.path:
    sys.path.insert(0, str(PACER))

from core.uaf_cn.assets import LOCAL_R6_STRATEGIES, load_strategy  # noqa: E402
from core.uaf_cn.events import rank_effect  # noqa: E402
from core.uaf_cn.plan import profile_for  # noqa: E402
from core.uaf_cn.policy import _pt_available_races  # noqa: E402
from core.uaf_cn.races import Races  # noqa: E402
from core.uaf_cn.device import Hold  # noqa: E402


def _free_menu(turn=30, *, hp=60, pt=1200, rainbow=False):
    levels = [[40, 40, 40, 40, 40], [40, 40, 40, 40, 40], [40, 40, 40, 40, 40]]
    options = {}
    mask = [False] * 54
    actions = [f"a{i}" for i in range(54)]
    actions[50] = "rest"
    actions[51] = "ryoka_outing"
    mask[50] = True
    for slot in range(5):
        mask[slot] = True
        options[slot] = {
            "slot": slot,
            "color": slot % 3,
            "fail": 0,
            "cost": 0,
            "links": 1,
            "hp": -20,
            "gain": [8, 6, 6, 4, 4] if not rainbow else [40, 20, 10, 0, 0],
            "pt": 10 if slot != 4 else 14,
            "disc": [3, 0, 0, 0, 0],
            "bond": [0, 0, 0, 0, 0],
            "rainbow": 1 if (rainbow and slot == 0) else 0,
            "people": 1,
        }
    people = [
        {"kind": "support", "typ": i % 5, "at": i % 5, "bond": 80, "hint": False, "link": False, "hint_bonus": [0] * 6}
        for i in range(5)
    ] + [{"kind": "ryoka", "typ": None, "at": None, "bond": 80, "hint": False, "link": True, "hint_bonus": [0] * 6}]
    return {
        "turn": turn,
        "goals": [11, 23, 35, 47, 59, 71, 73, 75, 77],
        "stats": [900, 800, 750, 500, 700],
        "caps": [1700, 1500, 1500, 1500, 1300],
        "target": [1650, 1450, 1250, 1050, 1200],
        "floor": [1550, 1350, 1130, 930, 1100],
        "growth": [20, 10, 0, 0, 0],
        "weights": [1.0, 1.0, 1.0, 1.0, 1.0],
        "last_nontrain": False,
        "vital": hp,
        "max_vital": 100,
        "mood": 5,
        "bad_skin": False,
        "heat": [0, 0, 0],
        "levels": levels,
        "colors": [200, 200, 200],
        "consults": 2,
        "uaf_wins": [15] * sum(turn >= t for t in (23, 35, 47, 59, 71)),
        "free_left": 78 - turn,
        "races_left": 0,
        "mask": mask,
        "actions": actions,
        "races": [],
        "streak": 0,
        "skill_pt": pt,
        "unique": 340,
        "options": options,
        "people": people,
        "training_colors": ["blue", "red", "yellow", "blue", "red"],
    }


def test_n1_pt_layer_tree_hash_and_zero_weight_parity():
    spec = LOCAL_R6_STRATEGIES["uaf.n1l.reserve"]
    assert spec["version"] == "UAF-N1-Lite-Ace-Pt-20270101-r4"
    assert spec["tree_sha256"] == "ae0d1c185a04b6a9fcbd1b86c9e8a09a87b4cdf21f9892dc21bdbe4fee38eadd"
    engine, rule, digest = load_strategy("regular", "uaf.n1l.reserve")
    assert digest == spec["tree_sha256"]
    assert rule["version"] == spec["version"]

    obs = _free_menu(turn=30, hp=65, pt=1200)
    base = engine.decide(obs, role="ace", risk_limit=28, variant="Reserve", dynamic_risk=True)
    explicit_zero = engine.decide(
        {**obs, "pt_weight": 0.0, "pt_target": None, "extra_races": False},
        role="ace", risk_limit=28, variant="Reserve", dynamic_risk=True,
    )
    assert explicit_zero["pick"] == base["pick"]
    assert explicit_zero["choices"] == base["choices"]
    assert "pt_meta" not in explicit_zero
    assert "race" not in explicit_zero


def test_profile_for_pt_fields_validation_and_legacy_defaults():
    # Legacy regular plan defaults cleanly
    p_def = profile_for("regular", {})
    assert p_def["pt_weight"] == 0.0
    assert p_def["pt_target"] is None
    assert p_def["extra_races"] is False

    # Valid explicit values
    p_ok = profile_for("regular", {"pt_weight": 1.2, "pt_target": 3650, "extra_races": True})
    assert p_ok["pt_weight"] == 1.2
    assert p_ok["pt_target"] == 3650
    assert p_ok["extra_races"] is True

    # pt_target=0 or "" normalizes to None
    assert profile_for("regular", {"pt_target": 0})["pt_target"] is None
    assert profile_for("regular", {"pt_target": ""})["pt_target"] is None

    # Parent mode ignores these fields
    p_parent = profile_for("parent", {"pt_weight": 1.5, "pt_target": 3500, "extra_races": True})
    assert "pt_weight" not in p_parent and "pt_target" not in p_parent and "extra_races" not in p_parent

    # Invalid inputs rejected
    for bad in (
        {"pt_weight": True},
        {"pt_weight": -0.1},
        {"pt_weight": 4.1},
        {"pt_weight": float("nan")},
        {"pt_target": True},
        {"pt_target": 999},
        {"pt_target": 6001},
        {"pt_target": "3650"},
        {"extra_races": 1},
    ):
        with pytest.raises(Hold):
            profile_for("regular", bad)


def test_extra_races_disabled_never_quotes_race():
    engine, _, _ = load_strategy("regular", "uaf.n1l.reserve")
    obs = _free_menu(turn=30, hp=80, pt=1000, rainbow=False)
    obs.update(pt_weight=1.5, pt_target=None, extra_races=False)
    out = engine.decide(
        obs, role="ace", risk_limit=28, variant="Reserve", dynamic_risk=True,
        available_races=[{"id": "race.1005.classic.04.first", "turn": 30, "grade": "G1",
                          "surface_fit": "A", "distance_fit": "A", "eligible": True}],
        days_since_extra=10,
        allow_extra_races=False,
    )
    assert out.get("race") is None
    assert 0 <= out["pick"] < 52


def test_rank_effect_pt_weight_scaling():
    base = rank_effect("技能点数+20", 5, 80, [1.0] * 5, pt_weight=0.0)
    boosted = rank_effect("技能点数+20", 5, 80, [1.0] * 5, pt_weight=1.0)
    assert base == pytest.approx(20 * 0.54, abs=0.02)
    assert boosted == pytest.approx(20 * 0.54 * 1.45, abs=0.02)
    assert boosted > base


def test_pt_available_races_filters_by_aptitude_and_schedule():
    plan = {
        "mode": "regular",
        "goals": [11, 23, 35, 47, 59, 71],
        "schedule": {},
        "aptitude": ["A", "G", "G", "A", "A", "A"],
    }
    state = {"actions": [{"turn": 11, "action": "race:goal"}, {"turn": 23, "action": "race:goal"}], "pt_races_run": []}
    # Turn 30 is 皋月赏 (G1 turf medium)
    offers = _pt_available_races(plan, state, 30, {"fans": 50000})
    assert any(r["grade"] == "G1" and r["surface_fit"] == "A" and r["distance_fit"] == "A" for r in offers)
    # Scheduled turn yields empty
    assert _pt_available_races({**plan, "schedule": {"30": "race.1005.classic.04.first"}}, state, 30, {"fans": 50000}) == []
    # Low fans filters out high fan_requirement G1
    low = _pt_available_races(plan, state, 30, {"fans": 100})
    assert not any(r["id"] == "race.1005.classic.04.first" for r in low)

def test_ace_entry_threshold_uses_minimum_not_first_place_reward():
    pid = "race.1024.junior.12.second"
    plan = {"mode": "regular", "goals":[11], "schedule":{}, "aptitude":["A"]*6}
    def eligible(n):
        return {x["id"] for x in _pt_available_races(plan, {}, 23, {"fans":n})}
    assert pid not in eligible(999)
    assert pid in eligible(1000)
    assert not _pt_available_races({**plan, "aptitude":[]}, {}, 23, {"fans":7000})
    assert not _pt_available_races(plan, {"uaf_fixed":[23]}, 23, {"fans":7000})


def test_pt_first_needs_the_explicit_maximum_and_extra_races():
    engine, _, _ = load_strategy("regular", "uaf.n1l.reserve")
    obs = _free_menu(turn=30, hp=95, pt=800)
    obs.update(race_bonus=35, goals=[11, 73, 75, 77])
    obs['mask'][50] = False
    for opt in obs["options"].values():
        opt['net'] = sum(opt['disc'])
    offers = _pt_available_races({'aptitude': ['A']*6}, {}, 30, {'fans': 20000})
    assert offers
    def decide(w, target, enabled):
        return engine.decide(dict(obs,pt_weight=w,pt_target=target,extra_races=enabled),
                             role='ace',risk_limit=28,variant='Reserve',
                             available_races=offers,days_since_extra=12,allow_extra_races=enabled)
    assert 'pt_meta' not in decide(0, None, True)
    for target in (None, 4000):
        on = decide(2., target, True)
        off = decide(2., target, False)
        assert on['pt_meta']['race_mode']=='pt_first' and on['race']
        assert not off['race'] and off['pt_meta'].get('race_mode')!='pt_first'
        assert (on['pick'],on['choices'])==(off['pick'],off['choices'])
    for w in (0.,1.0,1.9):
        result=decide(w,4000,True)
        assert result['pt_meta']['pt_target']==4000 and result['pt_meta'].get('race_mode')!='pt_first'
    obs['options'][0]['rainbow']=2
    assert not decide(2.,4000,True)['race']
