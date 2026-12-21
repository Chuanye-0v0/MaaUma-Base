"""Execute and verify one prepared skill selection, including bounded fallback carts."""


def confirmation_opened(selection):
    return selection.get("stop_reason") == "confirmation_opened" and selection.get("confirmation_opened") is True


def validate_purchase_plan(batch, prepared, inventory, plan, initial):
    """Apply the same inventory, budget and target constraints to a fresh or revised cart."""
    hooks, api = batch.hooks, batch.api
    valid, reason = api.validate(plan, inventory)
    if not valid:
        raise ValueError("prerace_plan_invalid:" + str(reason))
    actions = plan.get("selected_action_ids")
    remaining = plan.get("expected_remaining_skill_points")
    if (not isinstance(actions, list) or len(actions) > batch.max_purchase_count
            or plan.get("initial_skill_points") != initial or type(remaining) is not int
            or not 0 <= remaining <= initial
            or not hooks._within_senior_stage_budget(plan, batch.stage_budget, initial)
            or (not actions and remaining != initial) or (actions and remaining >= initial)):
        raise ValueError("prerace_plan_points_or_count_invalid")
    if batch.request.purpose == "support_startup":
        startup = batch.report["startup"]
        if (not set(actions) <= set(startup.get("selected_skill_ids", []))
                or len(actions) > startup.get("safe_remaining", 0)):
            raise ValueError("startup_plan_not_bound_to_qualified_candidates")
        # A replanned cart may drop items, but never exceed the original
        # qualified cost or the player's limit for this specific date.
        if actions and (len(actions) > startup["options"]["max_skills"]
                        or initial - remaining > startup["spending_budget"]
                        or initial - remaining > startup["spend_limit_pt"]):
            raise ValueError("startup_plan_exceeds_mid_limits")
    if batch.arc_policy["enabled"]:
        hooks._target_policy().validate_target_plan(actions, prepared["target_diagnostic"],
                                                    remaining_skill_points=remaining)
    return actions, remaining


def _retry_after_mismatch(batch, prepared, inventory, plan, planner_report_path, failed_id, initial):
    """Build at most one retry from the same captured inventory, before selecting anything."""
    hooks, api = batch.hooks, batch.api
    bundles = prepared.get("target_diagnostic", {}).get("groundwork_bundles", {})
    affected = {sid for sid in plan["selected_action_ids"] if sid != failed_id
                and failed_id in bundles.get(sid, {}).get("required_skill_ids", ())}
    if affected:
        # Removing a source can invalidate the entire bundle. Reuse the bound
        # observation, never the failed row, and keep all prior exclusions.
        excluded = set(batch.context.get("excluded_skill_ids") or ())
        excluded.add(failed_id)
        context = dict(batch.context, excluded_skill_ids=sorted(excluded))
        prepared = hooks.apply_race_preference(
            api, dict(prepared, planner_report_path=planner_report_path),
            batch.output / "selection_target_replan", context, batch.preference_path)
        batch.report["fallback_preparation"] = prepared
        if prepared.get("status") != "ready" or not prepared.get("target_diagnostic", {}).get("enabled"):
            raise ValueError("prerace_retry_no_target_plan")
        retry_inventory = hooks._read(prepared["inventory_path"])
        if (not inventory.get("capture_binding")
                or retry_inventory.get("capture_binding") != inventory["capture_binding"]):
            raise ValueError("prerace_retry_capture_changed")
        inventory = retry_inventory
        plan_path, report_path = prepared["batch_plan_path"], prepared["planner_report_path"]
        retry = hooks._read(plan_path)
        # Owned skills have not changed. A retained dependent still needs
        # a positive source proof, even if the replacement omitted its rule.
        new_bundles = prepared["target_diagnostic"].get("groundwork_bundles", {})
        for sid in affected.intersection(retry["selected_action_ids"]):
            if not new_bundles.get(sid, {}).get("required_skill_ids"):
                raise ValueError("prerace_retry_bundle_unverified")
        if excluded.intersection(retry["selected_action_ids"]):
            raise ValueError("prerace_retry_excluded_skill")
    else:
        artifacts = hooks._write_subset_plan_artifacts(
            inventory, plan, planner_report_path, batch.output / "selection_subset_fallback",
            exclude_action_ids=(failed_id,), build_plan=api.build_plan, validate=api.validate)
        if artifacts is None:
            return None
        plan_path, report_path, retry = artifacts
    actions, _ = validate_purchase_plan(batch, prepared, inventory, retry, initial)
    if not actions:
        return None
    return prepared, inventory, plan_path, report_path, retry


def select_and_complete(batch, prepared, inventory, plan, actions, remaining, initial):
    hooks = batch.hooks
    report = batch.report
    device = batch.device
    output = batch.output
    catalogs = batch.catalogs
    stage_budget = batch.stage_budget
    api = batch.api
    endpoint = batch.request.endpoint
    purpose = batch.request.purpose

    def select(plan, plan_path, report_path, selection_dir, *, source=prepared, packet=inventory):
        nonce = f"{batch.turn_id}-{hooks.time.time_ns()}"
        return api.select(
            device=device, inventory_path=source["inventory_path"], plan_path=plan_path,
            review_path=None, output_dir=selection_dir, mode="live", execute=True,
            expected_inventory_sha256=packet["packet_sha256"], expected_plan_sha256=plan["plan_sha256"],
            planner_report_path=report_path, capture_manifest_path=source["capture_manifest_path"],
            external_skill_db_path=catalogs["external_skill_db_path"], session_id=f"prerace-session-{nonce}",
            capture_batch_id=f"prerace-capture-{nonce}", safety_token=api.token, expected_endpoint=endpoint)

    selection_root = output / "selection"
    active_plan = plan
    active_report_path = prepared["planner_report_path"]
    cart_verified_empty = False
    cart_resets = []
    report.update(stage="selection_pending", purchase_may_have_occurred=True)
    batch.save()
    selection = select(plan, prepared["batch_plan_path"], prepared["planner_report_path"], selection_root)
    report["selection"] = selection
    if (not confirmation_opened(selection)
            and "reverse_scroll_shifts" in plan and hooks._is_zero_input_selection_rejection(selection)):
        fwd_plan_path, fwd_report_path, fwd_plan = hooks._write_forward_fallback_artifacts(
            inventory, plan, prepared["planner_report_path"], output / "selection_forward_fallback",
            canonical_plan_sha256=api.canonical_plan_sha256, validate=api.validate)
        fwd_selection_root = output / "selection_forward"
        fwd_selection = select(fwd_plan, fwd_plan_path, fwd_report_path, fwd_selection_root)
        report["selection_reverse_failed"] = selection
        report["selection_fallback_mode"] = "forward_scroll"
        selection = fwd_selection
        active_plan = fwd_plan
        active_report_path = fwd_report_path
        report["selection"] = selection
        if confirmation_opened(selection):
            selection_root = fwd_selection_root
    if (not confirmation_opened(selection)
            and hooks._is_unconfirmed_row_identity_mismatch(selection)):
        reset_ok, reset_reason, _reset_obs = hooks._reset_unconfirmed_skill_cart(device, endpoint, initial)
        cart_resets.append({"reason": reset_reason, "ok": reset_ok, "stop_reason": selection.get("stop_reason")})
        report["selection_cart_resets"] = cart_resets
        if not reset_ok:
            report["selection_cart_reset_error"] = reset_reason
        else:
            cart_verified_empty = True
            if "reverse_scroll_shifts" in active_plan:
                fwd_plan_path, fwd_report_path, fwd_plan = hooks._write_forward_fallback_artifacts(
                    inventory, active_plan, active_report_path, output / "selection_forward_after_reset",
                    canonical_plan_sha256=api.canonical_plan_sha256, validate=api.validate)
                fwd_run_root = output / "selection_forward_after_reset_run"
                fwd_selection = select(fwd_plan, fwd_plan_path, fwd_report_path, fwd_run_root)
                report["selection_reverse_failed"] = selection
                report["selection_fallback_mode"] = "cart_reset_forward_scroll"
                selection = fwd_selection
                active_plan = fwd_plan
                active_report_path = fwd_report_path
                report["selection"] = selection
                if confirmation_opened(selection):
                    selection_root = fwd_run_root
                    cart_verified_empty = False
                elif hooks._is_zero_input_selection_rejection(selection):
                    cart_verified_empty = True
                elif hooks._is_unconfirmed_row_identity_mismatch(selection):
                    reset2_ok, reset2_reason, _reset2_obs = hooks._reset_unconfirmed_skill_cart(device, endpoint, initial)
                    cart_resets.append({"reason": reset2_reason, "ok": reset2_ok, "stop_reason": selection.get("stop_reason")})
                    if not reset2_ok:
                        report["selection_cart_reset_error"] = reset2_reason
                    cart_verified_empty = reset2_ok
                else:
                    cart_verified_empty = False
            if (purpose == "prerace" and cart_verified_empty
                    and hooks._is_unconfirmed_row_identity_mismatch(selection)
                    and callable(getattr(api, "build_plan", None))):
                failed_id = hooks._mismatched_action_id(selection)
                if failed_id in active_plan.get("selected_action_ids", []) and len(active_plan.get("selected_action_ids", [])) > 1:
                    try:
                        retry = _retry_after_mismatch(
                            batch, prepared, inventory, active_plan, active_report_path, failed_id, initial)
                    except ValueError as exc:
                        # No retry has touched the device. The normal skip path
                        # below still requires fresh evidence of an empty cart.
                        report["selection_retry_rejected"] = str(exc)
                        retry = None
                    if retry is not None:
                        source, packet, sub_plan_path, sub_report_path, sub_plan = retry
                        sub_selection_root = output / "selection_subset"
                        sub_selection = select(sub_plan, sub_plan_path, sub_report_path, sub_selection_root,
                                               source=source, packet=packet)
                        report["selection_mismatch_failed"] = selection
                        report["degraded_excluded_action_ids"] = [failed_id]
                        report["selection_fallback_mode"] = "cart_reset_subset_forward"
                        selection = sub_selection
                        report["selection"] = selection
                        if confirmation_opened(selection):
                            plan = sub_plan
                            actions = list(sub_plan["selected_action_ids"])
                            remaining = sub_plan["expected_remaining_skill_points"]
                            selection_root = sub_selection_root
                            cart_verified_empty = False
                            report.update(selected_action_ids=actions, selected_skills=sub_plan.get("items", []),
                                          remaining_skill_points=remaining)
                        elif hooks._is_zero_input_selection_rejection(selection):
                            cart_verified_empty = True
                        elif hooks._is_unconfirmed_row_identity_mismatch(selection):
                            reset3_ok, reset3_reason, _reset3_obs = hooks._reset_unconfirmed_skill_cart(device, endpoint, initial)
                            cart_resets.append({"reason": reset3_reason, "ok": reset3_ok, "stop_reason": selection.get("stop_reason")})
                            if not reset3_ok:
                                report["selection_cart_reset_error"] = reset3_reason
                            cart_verified_empty = reset3_ok
                        else:
                            cart_verified_empty = False
    if not confirmation_opened(selection):
        if purpose == "prerace" and hooks._is_unconfirmed_capture_failure(selection):
            if hooks._skip_unconfirmed_capture_failure(report, device, endpoint, initial, actions):
                batch.save()
                return report
        elif hooks._is_zero_input_selection_rejection(selection):
            report.update(stage="selection_rejected", purchase_may_have_occurred=False,
                          remaining_skill_points=initial)
            if purpose == "prerace":
                fresh = device.capture()
                if (fresh.get("endpoint") == endpoint and fresh.get("page") == "skills"
                        and fresh.get("current_skill_points") == initial
                        and "open_skill_confirmation" not in fresh.get("actions", {})):
                    report.update(ok=True, stage="complete",
                                  reason="prerace_selection_skipped_zero_input",
                                  remaining_skill_points=initial,
                                  requires_menu_return=True)
                    if stage_budget is not None:
                        report.update(skipped_planned_action_ids=list(actions),
                                      selected_action_ids=[], selected_skills=[])
                    batch.save()
                    return report
        elif purpose == "prerace" and cart_verified_empty:
            fresh = device.capture()
            if hooks._cart_is_empty(fresh, endpoint, initial):
                report.update(ok=True, stage="complete",
                              reason="prerace_selection_skipped_after_cart_reset",
                              purchase_may_have_occurred=False,
                              skipped_planned_action_ids=list(actions),
                              selected_action_ids=[],
                              selected_skills=[],
                              remaining_skill_points=initial,
                              requires_menu_return=True)
                batch.save()
                return report
        raise ValueError("prerace_selection_not_confirmed")
    report["stage"] = "confirmation_pending"
    batch.save()
    # Despite its historical name this helper only confirms the selected
    # skills, closes success, and taps the skill-page back control.
    learned = api.complete(device, output, selection_root, selection, hooks._confirmation_base(),
                           remaining, len(actions), None, endpoint)
    report["learning_result"] = learned
    owned_remaining = learned.get("remaining_skill_points")
    if learned.get("ok") is not True or type(owned_remaining) is not int or owned_remaining < 0:
        raise ValueError("prerace_learning_failed:" + str(learned.get("reason")))
    if owned_remaining != remaining:
        report["skill_pt_reading_discrepancy"] = {"planned":remaining,"verified_owner":owned_remaining}
    report["remaining_skill_points"] = owned_remaining
    proof = hooks.Path(learned.get("return_after_learning_report_path", "")).resolve()
    if not proof.is_relative_to(output) or not proof.is_file():
        raise ValueError("prerace_return_report_missing")
    if purpose=="support_startup":
        policy=hooks._startup_policy();ids=report["startup"]["held"]["owned_skill_ids"]+[row["skill_id"] for row in plan.get("items",[]) if row.get("skill_id")]
        report["startup"]["after"]=policy.held_speed_skills(ids,hooks._read(catalogs["planner_catalog"]),
            unknown_owned=max(0,report["startup"]["held"]["unknown_count"]-len(report["startup"]["held"]["unknown_skill_ids"])-(0 if report["startup"]["held"]["native_observation_covered"] else 1)),
            native_known=report["startup"]["held"]["native_observation_covered"])
    report.update(ok=True, stage="complete", reason="prerace_skills_learned",
                  returned=True, return_report_path=str(proof), requires_menu_observation=True)
