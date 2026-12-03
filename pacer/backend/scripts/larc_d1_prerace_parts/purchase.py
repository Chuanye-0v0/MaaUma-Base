"""Execute and verify one prepared skill selection, including bounded fallback carts."""


def confirmation_opened(selection):
    return selection.get("stop_reason") == "confirmation_opened" and selection.get("confirmation_opened") is True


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

    def select(plan, plan_path, report_path, selection_dir):
        nonce = f"{batch.turn_id}-{hooks.time.time_ns()}"
        return api.select(
            device=device, inventory_path=prepared["inventory_path"], plan_path=plan_path,
            review_path=None, output_dir=selection_dir, mode="live", execute=True,
            expected_inventory_sha256=inventory["packet_sha256"], expected_plan_sha256=plan["plan_sha256"],
            planner_report_path=report_path, capture_manifest_path=prepared["capture_manifest_path"],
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
                    subset_artifacts = hooks._write_subset_plan_artifacts(
                        inventory, active_plan, active_report_path, output / "selection_subset_fallback",
                        exclude_action_ids=(failed_id,), build_plan=api.build_plan, validate=api.validate)
                    if (subset_artifacts is not None
                            and hooks._within_senior_stage_budget(subset_artifacts[2], stage_budget, initial)):
                        sub_plan_path, sub_report_path, sub_plan = subset_artifacts
                        sub_selection_root = output / "selection_subset"
                        sub_selection = select(sub_plan, sub_plan_path, sub_report_path, sub_selection_root)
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
