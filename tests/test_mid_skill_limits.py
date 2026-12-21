"""Dated mid-career limits, up to the offline D1 cart validation boundary."""
from pathlib import Path
from types import SimpleNamespace as NS

import pytest

from _backend_isolation import backend_imports

BACKEND = Path(__file__).resolve().parents[1] / "pacer/backend"


@pytest.fixture(scope="module")
def api():
    with backend_imports(BACKEND):
        from scripts import larc_d1_prerace_skill_worker as worker
        from scripts.larc_d1_prerace_parts.purchase import validate_purchase_plan
        startup = worker._startup_policy()
        with backend_imports(BACKEND / "bridges/skills/backend"):
            from core import skill_batch_purchase as d1
            yield NS(worker=worker, startup=startup, d1=d1, validate=validate_purchase_plan)


def choose(api, candidates, limits, *, points=500, order=None):
    binding = dict(schema_version="uma.skill_capture_binding.v1", turn_id="test", capture_sha256="a"*64,
                   captured_at_unix_ms=1000, expires_at_unix_ms=301000,
                   page_hashes=[dict(name="page_00.png", sha256="b"*64)])
    observed = []
    catalog = []
    for i, (sid, cost, discount) in enumerate(candidates):
        y = 480 + 170*i
        observed.append(dict(
            skill_id=sid, display_cost=cost, recognition_confidence=.98, cost_basis="observed_final",
            observed_discount_percent=discount,
            identity_binding=dict(status="auto_confirmed", confidence=.98, margin=.65, evidence_dimensions=4),
            source_evidence=[dict(source_page="capture/page_00.png", page_index=0, row_index=i,
                                  row_bbox=[30, y, 690, y+165], fragment_only=False)]))
        catalog.append(dict(skill_id=sid, base_cost=200, type="speed",
                            relations={"lower": ["low"]} if sid == "gold" else {}))
    inv = api.d1.build_skill_inventory_packet(
        capture_binding=binding,
        planner_observation=dict(schema_version="uma.skill_planner_observation.v1", current_skill_pt=points,
                                 available_skills=observed),
        planner_plan=dict(purchases=[], resource_checks=dict(uses_skill_points_only=True, uses_carrots=False,
                                                            uses_clocks=False, uses_paid_currency=False)),
        build_context=dict(target_mode="parent"))
    permitted = order if order is not None else [item[0] for item in candidates]
    profile, diag = api.startup.startup_preference(inv, {"skills": catalog}, required=len(permitted),
        mode="allowlist_v1", allowlist=permitted, shared_avoid=[], options=limits)
    return profile, diag, inv


def test_count_cap_obeys_tier_order_and_skips_unconfirmed_discount(api):
    candidates = [("under", 60, 20), ("unknown", 40, None), ("expensive", 181, 40),
                  ("cheap", 80, 35), ("first", 140, 30), ("last", 40, 40), ("unlisted", 10, 40)]
    limits = dict(max_skills=2, min_discount=30, max_cost=180, spend_fraction=.6)
    profile, diag, _ = choose(api, candidates, limits,
                              order=["under", "unknown", "expensive", "first", "cheap", "last"])
    assert diag["selected_skill_ids"] == ["first", "cheap"]
    assert profile["max_batch_size"] == 2 and profile["reserve_skill_pt"] == 280
    assert diag["deferred_by_batch_limit"] == 1


@pytest.mark.parametrize("minimum,expected", [(10, []), (0, ["normal", "gold"])])
def test_original_price_and_unknown_discount_require_zero_threshold(api, minimum, expected):
    _, diag, _ = choose(api, [("normal", 100, 0), ("gold", 170, None), ("bad", 1, 101)],
                        dict(min_discount=minimum))
    assert diag["selected_skill_ids"] == expected


@pytest.mark.parametrize("points,ratio,reserve,available", [
    (500, .60, 0, 300), (500, .60, 250, 250), (501, .5, 0, 250),
    (100, .29, 0, 29), (100, 1, 200, 0), (500, 0, 100, 0)])
def test_spending_is_the_tighter_whole_pt_bound(api, points, ratio, reserve, available):
    _, diag, _ = choose(api, [("first", 120, 30), ("second", 150, 25)],
                        dict(max_skills=3, reserve_pt=reserve, spend_fraction=ratio), points=points)
    assert diag["spend_limit_pt"] == available
    assert diag["spending_budget"] <= available
    assert diag["selected_skill_ids"] == (["first", "second"] if available >= 270 else
                                           ["first"] if available >= 120 else [])


def test_no_fill_and_single_combined_price(api):
    _, diag, _ = choose(api, [("gold", 180, 30), ("low", 60, 30), ("other", 20, 0)],
                        dict(max_skills=4, reserve_pt=320, min_discount=30))
    assert diag["selected_skill_ids"] == ["gold"]
    assert diag["spending_budget"] == 180
    _, diag, _ = choose(api, [("gold", 180, 30)], dict(max_skills=0))
    assert not diag["selected_skill_ids"]


def test_worker_rechecks_budget_and_count_on_d1_plan(api):
    _, diag, inventory = choose(api, [("left", 130, 35), ("right", 120, 40)],
                                 dict(max_skills=2, reserve_pt=250))
    batch = NS(hooks=api.worker, api=NS(validate=api.d1.validate_skill_batch_plan),
               stage_budget=None, max_purchase_count=48, request=NS(purpose="support_startup"),
               report={"startup": diag}, arc_policy={"enabled": False})
    plan = api.d1.build_skill_batch_plan(inventory=inventory, selected_action_ids=["left", "right"],
                                         decision_source="local_auto")
    assert api.validate(batch, {}, inventory, plan, 500) == (["left", "right"], 250)
    diag["options"]["max_skills"] = 1
    with pytest.raises(ValueError, match="startup_plan_exceeds_mid_limits"):
        api.validate(batch, {}, inventory, plan, 500)
    diag["options"]["max_skills"] = 2
    diag["spend_limit_pt"] = 249
    with pytest.raises(ValueError, match="startup_plan_exceeds_mid_limits"):
        api.validate(batch, {}, inventory, plan, 500)
    smaller = api.d1.build_skill_batch_plan(inventory=inventory, selected_action_ids=["left"],
                                            decision_source="local_auto")
    assert api.validate(batch, {}, inventory, smaller, 500) == (["left"], 370)
