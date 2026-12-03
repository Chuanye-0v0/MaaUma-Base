"""Read the fresh skill page and validate its selected inventory and budget."""

from .purchase import select_and_complete


def prepare_and_purchase(batch):
    hooks = batch.hooks
    report = batch.report
    device = batch.device
    output = batch.output
    arc_policy = batch.arc_policy
    context = batch.context
    preference_path = batch.preference_path
    api = batch.api
    endpoint = batch.request.endpoint
    purpose = batch.request.purpose

    before = None
    for attempt in range(5):
        before = device.capture()
        if (before.get("endpoint") == endpoint and before.get("page") == "skills"
                and type(before.get("current_skill_points")) is int
                and before["current_skill_points"] >= 0
                and before.get("skill_cart_disabled") is True):
            break
        if (before.get("page") != "skills"
                and getattr(device, "last_capture_transport", None) == "mumu_ipc"
                and callable(getattr(device, "disable_native_capture", None))):
            device.disable_native_capture("prerace_non_skills_page")
        if attempt < 4:
            hooks.time.sleep(0.35)
    else:
        report["before_capture_failed"] = {
            "attempts": 5,
            "endpoint": before.get("endpoint") if isinstance(before, dict) else None,
            "page": before.get("page") if isinstance(before, dict) else None,
            "current_skill_points": before.get("current_skill_points") if isinstance(before, dict) else None,
            "skill_cart_disabled": before.get("skill_cart_disabled") if isinstance(before, dict) else None,
            "screenshot_path": before.get("screenshot_path") if isinstance(before, dict) else None,
            "capture_transport": getattr(device, "last_capture_transport", None),
            "capture_dimensions": getattr(device, "last_capture_dimensions", None),
        }
        batch.save()
        raise ValueError("fresh_empty_skill_page_required")
    report.update(before={k: before.get(k) for k in (
        "page", "current_skill_points", "screenshot_path", "frame_sha256")}, stage="preparing")
    batch.save()
    prepared = api.prepare(device, output / "prepare", context, expected_endpoint=endpoint)
    report["preparation"] = prepared
    if prepared.get("status") != "ready":
        raise ValueError("prerace_prepare_failed:" + str(prepared.get("reason")))
    if purpose=="support_startup":
        prepared=hooks.apply_startup_preference(api,prepared,output/"support_preference",context,
            required=batch.request.startup_required_count,extra_owned=batch.extra_owned,native_known=batch.native_known,options=batch.startup_settings,allowlist=batch.startup_allowlist,mode=batch.startup_mode)
        report["startup"]=prepared.get("startup_diagnostic",{})
        report["preference_preparation"]=prepared
    elif preference_path is not None or batch.request.year == 2 or arc_policy["enabled"]:
        prepared = hooks.apply_race_preference(api, prepared, output / "race_preference",
                                         context, preference_path)
        report["preference_preparation"] = prepared
    inventory = hooks._read(prepared["inventory_path"])
    plan = hooks._read(prepared["batch_plan_path"])
    valid, reason = api.validate(plan, inventory)
    if not valid:
        raise ValueError("prerace_plan_invalid:" + str(reason))
    actions = plan.get("selected_action_ids")
    remaining, initial = plan.get("expected_remaining_skill_points"), plan.get("initial_skill_points")
    if (not isinstance(actions, list) or len(actions) > batch.max_purchase_count
            or initial != before["current_skill_points"] or type(remaining) is not int
            or not 0 <= remaining <= initial
            or not hooks._within_senior_stage_budget(plan, batch.stage_budget, initial)
            or (not actions and remaining != initial) or (actions and remaining >= initial)):
        raise ValueError("prerace_plan_points_or_count_invalid")
    if purpose=="support_startup" and (not set(actions)<=set(report["startup"].get("selected_skill_ids",[])) or len(actions)>report["startup"].get("safe_remaining",0)):
        raise ValueError("startup_plan_not_bound_to_qualified_candidates")
    if arc_policy["enabled"]:
        hooks._target_policy().validate_target_plan(actions, prepared["target_diagnostic"],
                                             remaining_skill_points=remaining)
    report.update(selected_action_ids=actions, selected_skills=plan.get("items", []),
                  remaining_skill_points=remaining)
    if not actions:
        # No cart was selected. The caller can use its normal observed
        # skill-page back action; no terminal-only no-purchase proof is used.
        report.update(ok=True, stage="complete", reason="no_suitable_skills",
                      requires_menu_return=True)
        batch.save()
        return report
    return select_and_complete(batch, prepared, inventory, plan, actions, remaining, initial)
