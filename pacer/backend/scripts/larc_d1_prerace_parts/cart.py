"""Prove cart state and bind fallback selections to the original purchase plan."""


def _is_zero_input_selection_rejection(selection):
    if not isinstance(selection, dict):
        return False
    if selection.get("schema_version") != "uma.autonomous_skill_purchase_preflight.v1":
        return False
    if (selection.get("confirmation_opened") is not False
            or selection.get("pre_tap_receipts_path") is not None
            or selection.get("execution") is not None
            or selection.get("input_may_have_occurred")
            or selection.get("purchase_may_have_occurred")):
        return False
    if selection.get("device_action_count") == 0:
        return True
    return (selection.get("tap_count") == 0
            and selection.get("stop_reason") in {"page_swipe_failed", "bottom_page_unverified"})


def _write_forward_fallback_artifacts(hooks, inventory, plan, planner_report_path, fallback_dir, *,
                                      canonical_plan_sha256, validate):
    fallback_dir.mkdir(parents=True, exist_ok=True)
    forward_plan = {k: v for k, v in plan.items() if k not in {"reverse_scroll_shifts", "plan_sha256"}}
    forward_plan["plan_sha256"] = canonical_plan_sha256(forward_plan)
    valid, reason = validate(forward_plan, inventory)
    if not valid:
        raise ValueError("forward_fallback_plan_invalid:" + str(reason))
    source_report = hooks._read(planner_report_path)
    source_report["batch_plan"] = forward_plan
    forward_plan_path = fallback_dir / "skill_batch.forward.plan.json"
    forward_report_path = fallback_dir / "fresh_skill_dry_run.forward.report.json"
    forward_plan_path.write_text(
        hooks.json.dumps(forward_plan, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    forward_report_path.write_text(
        hooks.json.dumps(source_report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return forward_plan_path, forward_report_path, forward_plan


def _is_unconfirmed_row_identity_mismatch(selection):
    if not isinstance(selection, dict):
        return False
    if selection.get("schema_version") != "uma.autonomous_skill_purchase_preflight.v1":
        return False
    if (selection.get("confirmation_opened") is not False
            or selection.get("selection_ledger_path") is not None
            or selection.get("purchase_may_have_occurred") is True):
        return False
    stop_reason = selection.get("stop_reason")
    return isinstance(stop_reason, str) and stop_reason.startswith("planned_row_identity_mismatch:")


def _is_unconfirmed_capture_failure(selection):
    return (
        isinstance(selection, dict)
        and selection.get("schema_version") == "uma.autonomous_skill_purchase_preflight.v1"
        and selection.get("stop_reason") == "fresh_page_capture_failed"
        and selection.get("confirmation_opened") is False
        and all(selection.get(key) is None for key in (
            "selection_ledger_path", "selection_ledger_state_path", "selection_ledger_frame_path"))
        and not selection.get("purchase_may_have_occurred")
    )


def unconfirmed_capture_recovery_points(hooks, report, source):
    initial = (report.get("before") or {}).get("current_skill_points")
    if (report.get("purpose") != "prerace" or report.get("ok") is not False
            or report.get("stage") != "selection_pending" or report.get("returned") is not False
            or not hooks._is_unconfirmed_capture_failure(report.get("selection"))
            or "learning_result" in report or type(initial) is not int or initial < 0
            or any((source / name).exists() for name in (
                "confirmation", "success_close", "return_after_learning"))):
        return None
    return initial


def _mismatched_action_id(selection):
    if not isinstance(selection, dict):
        return None
    stop_reason = selection.get("stop_reason")
    if not isinstance(stop_reason, str) or not stop_reason.startswith("planned_row_identity_mismatch:"):
        return None
    suffix = stop_reason.split("planned_row_identity_mismatch:", 1)[1].strip()
    return suffix or None


def _cart_is_empty(obs, endpoint, initial_points):
    if not isinstance(obs, dict):
        return False
    actions = obs.get("actions")
    return (
        obs.get("endpoint") == endpoint
        and obs.get("page") == "skills"
        and obs.get("current_skill_points") == initial_points
        and isinstance(actions, dict) and "open_skill_confirmation" not in actions
        and obs.get("skill_cart_disabled") is True
    )


def _valid_native_point(point):
    return (
        isinstance(point, (list, tuple))
        and len(point) == 2
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in point)
        and 0 <= int(point[0]) < 720
        and 0 <= int(point[1]) < 1280
    )


def _reset_unconfirmed_skill_cart(hooks, device, endpoint, initial_points):
    obs = device.capture()
    if hooks._cart_is_empty(obs, endpoint, initial_points):
        return True, "already_empty", obs
    for attempt in range(3):
        if not isinstance(obs, dict) or obs.get("endpoint") != endpoint or obs.get("page") != "skills":
            return False, "reset_control_missing", obs
        actions = obs.get("actions") if isinstance(obs, dict) else None
        reset_action = actions.get("reset_skill_selection") if isinstance(actions, dict) else None
        point = reset_action.get("point") if isinstance(reset_action, dict) else None
        points = obs.get("current_skill_points")
        if (obs.get("skill_cart_disabled") is False and type(points) is int
                and 0 <= points < initial_points and hooks._valid_native_point(point)):
            break
        if obs.get("skill_cart_disabled") is True and type(points) is int and points != initial_points:
            return False, "reset_unverified", obs
        if attempt == 2:
            return False, "reset_control_missing", obs
        hooks.time.sleep(0.35)
        obs = device.capture()
        if hooks._cart_is_empty(obs, endpoint, initial_points):
            return True, "already_empty", obs
    if not callable(getattr(device, "command", None)):
        return False, "reset_control_missing", obs
    device.command("-s", endpoint, "shell", "input", "tap", str(int(point[0])), str(int(point[1])))
    after = None
    for attempt in range(4):
        hooks.time.sleep(0.45 if attempt == 0 else 0.4)
        after = device.capture()
        if hooks._cart_is_empty(after, endpoint, initial_points):
            return True, "reset_verified", after
    return False, "reset_unverified", after


def _skip_unconfirmed_capture_failure(hooks, report, device, endpoint, initial, actions):
    reset_ok, reset_reason, _reset_obs = hooks._reset_unconfirmed_skill_cart(device, endpoint, initial)
    report.setdefault("selection_cart_resets", []).append({
        "reason": reset_reason, "ok": reset_ok, "stop_reason": "fresh_page_capture_failed"})
    if not reset_ok:
        report["selection_cart_reset_error"] = reset_reason
        return False
    report.update(ok=True, stage="complete", reason="prerace_selection_skipped_after_cart_reset",
                  purchase_may_have_occurred=False, skipped_planned_action_ids=list(actions),
                  selected_action_ids=[], selected_skills=[], remaining_skill_points=initial,
                  requires_menu_return=True)
    return True


def _write_subset_plan_artifacts(hooks, inventory, plan, planner_report_path, subset_dir, *,
                                 exclude_action_ids, build_plan, validate):
    excluded = set(exclude_action_ids)
    remaining_ids = [aid for aid in plan.get("selected_action_ids", []) if aid not in excluded]
    if not remaining_ids:
        return None
    subset_dir.mkdir(parents=True, exist_ok=True)
    subset_plan = build_plan(
        inventory=inventory,
        selected_action_ids=remaining_ids,
        decision_source=plan.get("decision_source", "local_auto"),
        reverse_scroll_shifts=None,
    )
    valid, reason = validate(subset_plan, inventory)
    if not valid:
        raise ValueError("subset_fallback_plan_invalid:" + str(reason))
    source_report = hooks._read(planner_report_path)
    source_report["batch_plan"] = subset_plan
    dry_run = source_report.get("planner_dry_run")
    if isinstance(dry_run, dict) and isinstance(dry_run.get("purchases"), list):
        kept_ids = set(subset_plan["selected_action_ids"])
        dry_run["purchases"] = [
            item for item in dry_run["purchases"]
            if isinstance(item, dict) and item.get("skill_id") in kept_ids
        ]
        dry_run["spent_skill_pt"] = subset_plan["spent_skill_points"]
        dry_run["remaining_skill_pt"] = subset_plan["expected_remaining_skill_points"]
    subset_plan_path = subset_dir / "skill_batch.subset.plan.json"
    subset_report_path = subset_dir / "fresh_skill_dry_run.subset.report.json"
    subset_plan_path.write_text(
        hooks.json.dumps(subset_plan, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    subset_report_path.write_text(
        hooks.json.dumps(source_report, ensure_ascii=False, indent=2, sort_keys=True), encoding="utf-8")
    return subset_plan_path, subset_report_path, subset_plan


def _apply_senior_stage_budget(context):
    """Bind the opted-in senior pre-race batch to its whole-stage budget."""
    arc_policy = context.get("arc_policy", {})
    senior = (arc_policy.get("stage_policy") or {}).get("senior_arc") or {}
    if (not arc_policy.get("enabled") or arc_policy.get("mode") != "tiered_ladder"
            or context.get("larc_year") != 3 or context.get("terminal_build")
            or senior.get("mode", "t0_only") not in {"t0_only", "speed_only"} or "max_spend_pt" not in senior):
        return None
    policy = context["policy"]
    cap = senior["max_spend_pt"]
    prior_cap = policy.get("trigger_budget")
    if type(prior_cap) is int:
        cap = min(cap, prior_cap)
    policy["trigger_budget"] = cap
    policy["max_purchase_count"] = min(policy["max_purchase_count"], senior.get("max_skills", 5))
    return {"max_spend_pt": cap, "max_skills": policy["max_purchase_count"],
            "reserve_pt": senior.get("reserve_pt", 500)}


def _within_senior_stage_budget(plan, budget, initial):
    if budget is None:
        return True
    actions = plan.get("selected_action_ids")
    remaining = plan.get("expected_remaining_skill_points")
    return (isinstance(actions, list) and len(actions) <= budget["max_skills"]
            and plan.get("initial_skill_points") == initial and type(remaining) is int
            and 0 <= remaining <= initial and initial - remaining <= budget["max_spend_pt"]
            and (remaining >= budget["reserve_pt"] if actions else remaining == initial))


def _terminal_preferences(profile, diagnostic, inventory, catalog, selected, known, policy, knowledge):
    """Try a larger cart only for a full first batch. No forecast authorizes a click."""
    from copy import deepcopy
    cap = min(40, len(diagnostic["eligible_skill_ids"]))
    if cap <= len(selected):
        raise ValueError("no_extension")
    rows = {r["skill_id"]:r for r in catalog["skills"]}
    allowed = set(inventory["allowed_action_ids"]) & set(diagnostic["eligible_skill_ids"])
    listed = set(diagnostic["listed_skill_ids"])
    slots = {v["skill_id"]:v for v in inventory["candidates"]}
    lower_to_gold = {}
    deferred = []
    for upper in sorted(listed):
        row = rows.get(upper, {})
        rel = row.get("relations") or {}
        lower = rel.get("lower") or []
        if len(lower)!=1 or lower[0] not in selected:
            continue
        low = lower[0]
        if (row.get("name_zh_cn","").endswith("◎") and upper not in slots
                and rows.get(low,{}).get("name_zh_cn","").endswith("○")):
            # The second offer is revealed in-place. Keep the old second visit;
            # its actual price and clickable identity are absent in this scan.
            deferred.append((low, upper))
        if (row.get("rarity")=="gold" and upper in allowed and low in rel.get("supersedes",[])
                and diagnostic.get("prerequisites_by_target",{}).get(upper)==[low]
                and policy.get("allow_gold_without_lower") is True
                and slots[upper].get("display_cost",0)>slots[low]["display_cost"]):
            if low in lower_to_gold:
                raise ValueError("ambiguous_upgrade")
            lower_to_gold[low]=upper
    if deferred:
        known["deferred_circles"]=[]
        for low, upper in deferred:
            pair=dict(lower=low,upper=upper)
            rate=slots[low].get("observed_discount_percent")
            if type(rate) is int and 0<=rate<=60 and knowledge is not None:
                quote=knowledge.quote_cost(upper,owned=(low,),extra_discount_percent=rate)
                pair.update(if_same_discount=rate,estimated_step_range=quote["cost_pt_range"])
            known["deferred_circles"].append(pair)
        raise ValueError("needs_revealed_circle")
    # For a visible gold with the exact same prerequisite, paying the displayed
    # total includes the lower. Keep all other first-cart choices compulsory.
    lock = {lower_to_gold.get(k,k) for k in selected}
    if len(lock)!=len(selected) or not lock<=allowed:
        raise ValueError("uncertain_family")
    result = deepcopy(profile)
    result["max_batch_size"]=cap
    rules=result["rules"]
    if any(r["selector"]["kind"]=="skill_id" and r["mode"]=="avoid"
           and r["selector"]["value"] in lock for r in rules):
        raise ValueError("excluded_skill")
    rules[:]=[r for r in rules if not (r["selector"]["kind"]=="skill_id"
              and r["mode"]=="must_buy_if_safe" and r["selector"]["value"] in lower_to_gold)]
    mandatory={r["selector"]["value"] for r in rules
               if r["selector"]["kind"]=="skill_id" and r["mode"]=="must_buy_if_safe"}
    for key in sorted(lock-mandatory):
        rules.append(dict(selector=dict(kind="skill_id",value=key),mode="must_buy_if_safe",priority=8000,weight=0))
    known["combined_gold"]=lower_to_gold
    return result,lock


def combine_terminal_cart(api, prepared, output, context, preference, diagnostic, catalog,
                          report, validate_target, ue_guard=None, knowledge=None):
    """Replay the unmodified scan, accepting only a complete, verified extension.

    The first plan remains on disk until all checks pass. Never handles a
    partially selected cart, changes a Pt budget or bypasses final confirmation.
    """
    import json
    from pathlib import Path
    import tempfile
    info={"combined":False}
    try:
        original=report["batch_plan"]
        inventory=report["inventory_packet"]
        selected=set(original["selected_action_ids"])
        policy=context["policy"]
        if not (len(selected)==20==policy.get("max_purchase_count")==diagnostic.get("max_batch_size")
                and context.get("terminal_build") is True and context.get("larc_skill_purpose")=="arc_target"
                and diagnostic.get("list_only") is True and diagnostic.get("terminal_build") is True
                and diagnostic.get("mode")=="tiered_ladder"
                and not diagnostic.get("groundwork_bundles") and not diagnostic.get("exclusive_recovery_combos")
                and not context.get("excluded_skill_ids") and policy.get("trigger_budget") is None
                and not policy.get("reserve_skill_pt") and not diagnostic.get("reserve_skill_pt")
                and original["expected_remaining_skill_points"]>=60
                and not original.get("contained_action_ids") and not report.get("batch_plan_omitted_action_ids")
                and report["verdict"]["planner_verdict"]=="PLANNER_READY"
                and api.validate(original,inventory)[0]):
            raise ValueError("not_full_first_cart")
        validate_target(selected,diagnostic,remaining_skill_points=original["expected_remaining_skill_points"])
        profile,lock=_terminal_preferences(json.loads(preference.read_bytes()),diagnostic,inventory,catalog,
                                           selected,info,policy,knowledge)
        cap=profile["max_batch_size"]
        new_context={**context,"policy":{**policy,"max_purchase_count":cap}}
        with tempfile.TemporaryDirectory(dir=output,prefix="combine-") as folder:
            temp=Path(folder)
            path=temp/"preference.json"
            path.write_text(json.dumps(profile,ensure_ascii=False),encoding="utf8")
            alt=api.replan(source_report_path=Path(prepared["planner_report_path"]),
                           planner_catalog=Path(context["planner_catalog"]),output_dir=temp,
                           build_context=new_context,preference_profile=api.load_preference(path))
            inv=alt["inventory_packet"];cart=alt["batch_plan"];ids=cart["selected_action_ids"]
            left=cart["expected_remaining_skill_points"]
            if not (alt["verdict"]["planner_verdict"]=="PLANNER_READY"
                    and alt["source_report_sha256"]==report["source_report_sha256"]
                    and inv["capture_binding"]==inventory["capture_binding"]
                    and not alt.get("batch_plan_omitted_action_ids") and not cart.get("contained_action_ids")
                    and 20<=len(ids)<=cap and lock<=set(ids) and len(ids)==len(set(ids))
                    and original["initial_skill_points"]==cart["initial_skill_points"]==inv["current_skill_points"]
                    and 0<=left<60 and api.validate(cart,inv)[0]):
                raise ValueError("incomplete_extension")
            chosen=set(ids)
            # D1 may omit contained_action_ids if the caller did not supply
            # relations. Independently veto both IDs of any superseding pair.
            if chosen.intersection(info["combined_gold"]):
                raise ValueError("duplicate_chain_charge")
            for row in catalog["skills"]:
                if row["skill_id"] in chosen:
                    rels=row.get("relations") or {}
                    if chosen.intersection(rels.get("lower",[])+rels.get("supersedes",[])):
                        raise ValueError("duplicate_chain_charge")
            if any(chosen.intersection(diagnostic.get("prerequisites_by_target",{}).get(k,())) for k in ids):
                raise ValueError("duplicate_chain_charge")
            prices={v["skill_id"]:v["display_cost"] for v in inventory["candidates"]
                    if v.get("cost_basis")=="observed_final" and not v.get("risk_flags")
                    and v.get("evidence") and type(v.get("display_cost")) is int and v["display_cost"]>0}
            if not (set(ids)<=set(inventory["allowed_action_ids"]) and set(ids)<=prices.keys()
                    and all(prices[item["skill_id"]]==item["display_cost"] for item in cart["items"])
                    and sum(prices[k] for k in ids)==cart["spent_skill_points"]==cart["initial_skill_points"]-left):
                raise ValueError("unverified_prices")
            validate_target(ids,diagnostic,remaining_skill_points=left)
            if ue_guard is not None and not ue_guard(alt):
                raise ValueError("keep_ue_review")
            rel=Path("planner/fresh_skill_dry_run.report.json")
            if json.loads((temp/rel).read_bytes())!=alt:raise ValueError("replan_mismatch")
            # The replan is still a dry report; ordinary promotion, selection,
            # receipt binding and cart verification remain mandatory.
            path.replace(output/"combined_preference.json")
            (temp/rel).replace(output/rel)
            policy["max_purchase_count"]=cap
            diagnostic["max_batch_size"]=cap
            info.update(combined=True,reason="one_cart",count=len(ids),remaining=left)
            report=alt
    except Exception as exc:
        if not info["combined"]:
            info["reason"]=str(exc) if type(exc) is ValueError and str(exc).isidentifier() else type(exc).__name__
    try:
        (output/"terminal_merge.json").write_text(json.dumps(info,ensure_ascii=False),encoding="utf8")
    except OSError:
        pass
    return report
