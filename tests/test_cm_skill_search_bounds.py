"""Targeted regressions for exact DP pruning in cm_skill_search."""
from __future__ import annotations

import hashlib
import itertools
from pathlib import Path
import sys
from types import SimpleNamespace as NS

import pytest

ROOT = Path(__file__).resolve().parents[1]
PACER = ROOT / "pacer/backend"
if str(PACER) not in sys.path:
    sys.path.insert(0, str(PACER))

from core.skill_planner import cm_skill_search as cm  # noqa: E402


def _make_inputs(items, *, pt=1000, reserve=0, batch_cap=20, filler="spend_all_safe",
                 auto_lower=True, groundwork=None, must_ids=()):
    candidates = {}
    options = []
    for sid, cost, util, mode, pref_w, prio, lower in items:
        cand = NS(
            skill=NS(skill_id=sid, cost_basis="observed_final"),
            row=NS(relations={"lower": list(lower), "supersedes": []}),
            rule=NS(mode=mode, prefer_weight=pref_w, priority=prio),
            final_cost=cost,
            utility=float(util),
        )
        candidates[sid] = cand
        options.append(NS(root_id=sid, selected_ids=frozenset([sid])))
    rules = [NS(selector=NS(kind="skill_id", value=sid), mode=mode, priority=prio)
             for sid, _, _, mode, _, prio, _ in items]
    if groundwork:
        for sid, prio in groundwork.items():
            rules.append(NS(selector=NS(kind="skill_id", value=sid), mode="prefer", priority=prio))
    profile = NS(
        profile_id="larc-race-arc-target-cm",
        max_batch_size=batch_cap,
        reserve_skill_pt=reserve,
        filler_policy=filler,
        rules=rules,
    )
    context = NS(
        current_skill_pt=pt,
        policy=NS(
            max_purchase_count=batch_cap,
            reserve_skill_pt=reserve,
            trigger_budget=None,
            allow_gold_without_lower=auto_lower,
        ),
    )
    return tuple(options), candidates, context, profile, tuple(must_ids)


def _brute_force(options, candidates, context, profile, must_targets, initial_selected=frozenset()):
    opts = cm._bind_groundwork(options, profile)
    batch_cap = min(profile.max_batch_size, context.policy.max_purchase_count)
    cost_cap = context.current_skill_pt - max(context.policy.reserve_skill_pt, profile.reserve_skill_pt)
    spenddown = profile.filler_policy == "spend_all_safe"
    must_bits = {sid: 1 << i for i, sid in enumerate(reversed(must_targets))}
    conflicts = {
        sid: set(c.row.relations.get("lower", [])) | set(c.row.relations.get("supersedes", []))
        for sid, c in candidates.items() if context.policy.allow_gold_without_lower
    }
    best = None
    best_key = None
    for mask in range(1 << len(opts)):
        merged = set(initial_selected)
        for i, opt in enumerate(opts):
            if mask & (1 << i):
                merged.update(opt.selected_ids)
        if len(merged) > batch_cap:
            continue
        if any(conflicts.get(sid, set()) & merged for sid in merged):
            continue
        cost = sum(candidates[s].final_cost for s in merged)
        if cost > cost_cap:
            continue
        mb = sum(must_bits.get(s, 0) for s in merged)
        util = sum(candidates[s].utility for s in sorted(merged))
        ids = frozenset(merged)
        key = (mb, (cost, util) if spenddown else (util, -cost), tuple(sorted(ids)))
        if best_key is None or key > best_key:
            best_key = key
            best = ids
    return best


@pytest.mark.parametrize("batch_cap,pt,filler", [
    (3, 350, "spend_all_safe"),   # tight batch_cap binds
    (8, 350, "spend_all_safe"),   # loose batch_cap collapses count to -1
    (3, 350, "safe_useful_only"), # core objective with tight cap
    (8, 350, "safe_useful_only"), # core objective with loose cap
])
def test_exact_equivalence_with_brute_force(batch_cap, pt, filler):
    items = [
        ("g1", 180, 100, "prefer", 10, 0, ["l1"]),
        ("l1", 90, 50, "prefer", 0, 0, []),
        ("a", 80, 40, "prefer", 0, 0, []),
        ("b", 80, 40, "prefer", 0, 0, []),
        ("c", 110, 60, "must_buy_if_safe", 0, 1, []),
        ("d", 70, 35, "prefer", 0, 0, []),
        ("e", 60, 25, "prefer", 0, 0, []),
    ]
    opts, cands, ctx, prof, must = _make_inputs(
        items, pt=pt, batch_cap=batch_cap, filler=filler, must_ids=["c"]
    )
    limits = NS(max_states=50000)
    got, explored, exceeded = cm.search_cm_options(opts, cands, ctx, prof, must, limits)
    expected = _brute_force(opts, cands, ctx, prof, must)
    assert exceeded is False
    assert explored <= 50000
    assert got == expected


def test_same_cost_and_utility_different_counts_keep_original_id_tiebreak():
    items = [(sid, cost, cost, "prefer", 0, 0, [])
             for sid, cost in zip("abcdef", (100, 50, 50, 40, 10, 10))]
    args = _make_inputs(items, pt=140, batch_cap=3, filler="spend_all_safe")
    got, _, exceeded = cm.search_cm_options(*args, NS(max_states=50000))
    assert not exceeded and got == _brute_force(*args) == frozenset("bcd")


def test_real_scale_batch_002_like_stays_well_under_state_limit():
    items = [(f"s{i:02d}", 58 + (i * 17) % 140, 0 if i % 4 else -10, "prefer", 0, 0, [])
             for i in range(42)]
    opts, cands, ctx, prof, must = _make_inputs(items, pt=1518, batch_cap=20, filler="spend_all_safe")
    initial = frozenset(["s00", "s01", "s02", "s03"])
    got, explored, exceeded = cm.search_cm_options(
        opts, cands, ctx, prof, must, NS(max_states=50000), initial_selected=initial
    )
    assert exceeded is False
    assert explored < 25000
    assert initial <= got
    assert len(got) <= 20
    assert sum(cands[s].final_cost for s in got) <= 1518


def test_state_limit_remains_fail_closed():
    items = [(f"s{i:02d}", 55 + i * 7, i, "prefer", 0, 0, []) for i in range(18)]
    opts, cands, ctx, prof, must = _make_inputs(items, pt=900, batch_cap=10, filler="spend_all_safe")
    got, explored, exceeded = cm.search_cm_options(opts, cands, ctx, prof, must, NS(max_states=5))
    assert exceeded is True
    assert explored == 5
    assert got == frozenset()


def test_dual_global_optimizer_parity():
    a = (ROOT / "backend/core/skill_planner/global_optimizer.py").read_bytes().replace(b"\r\n", b"\n")
    b = (ROOT / "pacer/backend/bridges/skills/backend/core/skill_planner/global_optimizer.py").read_bytes().replace(b"\r\n", b"\n")
    assert hashlib.sha256(a).hexdigest() == hashlib.sha256(b).hexdigest()
