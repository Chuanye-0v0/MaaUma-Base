"""Check the run identity, catalogs, skill policy, and recorded recovery state."""


def prepare_context(batch):
    hooks = batch.hooks
    report = batch.report
    run_style = batch.request.run_style
    year = batch.request.year
    endpoint = batch.request.endpoint
    resume_confirmed_from = batch.request.resume_confirmed_from
    current_speed = batch.request.current_speed
    purpose = batch.request.purpose
    startup_required_count = batch.request.startup_required_count
    startup_owned_json = batch.request.startup_owned_json
    resume_unconfirmed_from = batch.request.resume_unconfirmed_from
    batch.max_purchase_count = batch.request.max_purchase_count
    batch.root, batch.output, batch.d1 = (hooks.Path(p).resolve() for p in (batch.request.run_root, batch.request.output_dir, batch.request.d1_root))
    batch.progress = hooks._read(batch.root / "progress.json")
    if (not hooks.valid_endpoint(endpoint) or batch.progress.get("device") != endpoint
            or batch.progress.get("run_session_id") != batch.root.name
            or type(batch.progress.get("next_turn")) is not int):
        raise ValueError("prerace_run_device_mismatch")
    if purpose not in {"prerace", "support_startup"}:
        raise ValueError("prerace_context_invalid")
    allowed_styles = (None, *hooks.STYLES)
    allowed_years = {2, 3} if purpose == "prerace" else {1, 2, 3}
    if (run_style not in allowed_styles or year not in allowed_years
            or type(startup_required_count) is not int or startup_required_count < 1 or type(year) is not int
            or type(batch.max_purchase_count) is not int or batch.max_purchase_count < 1):
        raise ValueError("prerace_context_invalid")
    if batch.output == batch.root or not batch.output.is_relative_to(batch.root) or batch.output.is_relative_to(batch.d1):
        raise ValueError("prerace_output_outside_run")
    if resume_unconfirmed_from is not None and (purpose != "prerace" or resume_confirmed_from is not None):
        raise ValueError("prerace_unconfirmed_resume_context_invalid")
    batch.arc_policy = {"enabled": False}
    if purpose == "prerace":
        target = hooks._target_policy()
        batch.arc_policy = target.policy_from_run(batch.root)
        # A pending cart uses its original profile for receipt matching only.
        if resume_confirmed_from is None and resume_unconfirmed_from is None:
            batch.arc_policy = target.list_only_policy(batch.arc_policy, year=year)
            if not batch.arc_policy["enabled"]:
                report.update(ok=True, stage="skipped", reason=batch.arc_policy["skip_reason"],
                              run_session_id=batch.root.name, turn_index=batch.progress["next_turn"],
                              year=year, purpose=purpose, selected_action_ids=[])
                return report
    batch.catalogs = {k: str(hooks.Path(v).resolve(strict=True)) for k, v in dict(
        resolver_catalog=batch.request.resolver_catalog, planner_catalog=batch.request.planner_catalog,
        external_skill_db_path=batch.request.external_skill_db_path).items()}
    if not all(hooks.Path(p).is_file() for p in batch.catalogs.values()):
        raise ValueError("prerace_catalog_missing")
    batch.output.mkdir(parents=True, exist_ok=False)
    batch.destination = batch.output
    batch.turn_id = f"{batch.root.name}_turn{batch.progress['next_turn']}_arc{year}" if purpose=="prerace" else f"{batch.root.name}_turn{batch.progress['next_turn']}_support_startup"
    batch.context = {"turn_id": batch.turn_id, "target_mode": "race" if purpose=="prerace" else "parent",
               "larc_year": year, "terminal_build": False,
               "race_profile": {"distance_type": "middle" if purpose=="prerace" else "any", "style": run_style or "any"},
               "policy": {"max_purchase_count": batch.max_purchase_count,
                          "allow_gold_without_lower": True}, **batch.catalogs}
    if batch.arc_policy["enabled"]:
        batch.context["current_race_profile"] = {
            **batch.context["race_profile"], "track_id": 10201, "distance_m": 2400,
            "style": run_style or batch.arc_policy["final_target"].get("style", "any")}
        senior_cfg = (batch.arc_policy.get("stage_policy") or {}).get("senior_arc") or {}
        if purpose == "prerace" and year == 3 and senior_cfg.get("mode") == "speed_only":
            # The late-Arc race takes place on Longchamp turf, using the
            # actual configured running style (not the final race target).
            batch.context["current_race_profile"].update(surface="turf", style=run_style or "any")
    batch.preference_path = None
    policy_dir = batch.root / "skill_policy"
    if purpose=="prerace" and (policy_dir / "race_build_context.json").is_file():
        configured = hooks._read(policy_dir / "race_build_context.json")
        if (configured.get("target_mode") != "race"
                or (not batch.arc_policy["enabled"] and configured.get("race_profile", {}).get("style") != run_style)):
            raise ValueError("prerace_skill_policy_style_mismatch")
        batch.context["race_profile"].update(configured["race_profile"])
        batch.context["current_stats"] = configured.get("current_stats")
        batch.context["policy"].update(configured.get("policy", {}))
        batch.context["policy"]["max_purchase_count"] = batch.max_purchase_count
        if isinstance(configured.get("larc_prerace_policy"), dict):
            batch.context["larc_prerace_policy"] = configured["larc_prerace_policy"]
        speed_ready = type(current_speed) is int and current_speed >= 1200
        batch.preference_path = policy_dir / ("speed_ge1200.preference.json" if speed_ready
                                         else "speed_lt1200.preference.json")
        if not batch.preference_path.is_file():
            if not batch.arc_policy["enabled"]:
                raise ValueError("prerace_skill_preference_missing")
            batch.preference_path = None
        if batch.preference_path is not None:
            report["preference_path"] = str(batch.preference_path)
    if batch.arc_policy["enabled"]:
        batch.context = hooks._target_policy().target_context(batch.context, batch.arc_policy)
    batch.extra_owned = []
    batch.native_known = False
    batch.startup_settings = {}
    batch.startup_allowlist = []
    batch.startup_mode = "legacy_speed_startup"
    if purpose=="support_startup":
        race_context=policy_dir/"race_build_context.json"
        if race_context.is_file():
            supplied=hooks._read(race_context)
            if supplied.get("run_session_id") in (None,batch.root.name):batch.context["race_profile"]=supplied.get("race_profile",batch.context["race_profile"])
        if startup_owned_json is not None:
            ownership=hooks._read(startup_owned_json)
            if ownership.get("run_session_id")!=batch.root.name:raise ValueError("startup_owned_run_mismatch")
            batch.extra_owned = ownership.get("owned_skill_ids", [])
            batch.native_known = ownership.get("native_observation_covered") is True
            batch.startup_settings=ownership.get("options",{})
            if ownership.get("race_day"):
                batch.context["mid_min_pt"] = ownership.get("min_pt", 0)
            batch.startup_allowlist=ownership.get("early_skill_allowlist",[])
            batch.startup_mode=ownership.get("target",{}).get("mode","legacy_speed_startup")
            selected = ownership.get("shared_mid_list")
            if selected is not None:
                scope = hooks._target_policy()._shared_lists().selected_skills(selected)
                batch.startup_allowlist = scope["skill_ids"]
                batch.startup_mode = "allowlist_v1"
                batch.context["shared_mid_avoid"] = scope["avoid"]
            if isinstance(ownership.get("trigger_plan"), dict):
                batch.context["mid_trigger_plan"] = ownership["trigger_plan"]
                if not batch.startup_allowlist:
                    merged_allow = []
                    for key in ("support_unique", "full_discount"):
                        sub = ownership["trigger_plan"].get(key)
                        if isinstance(sub, dict):
                            merged_allow.extend(sub.get("allowlist") or ())
                    if merged_allow:
                        batch.startup_allowlist = list(dict.fromkeys(merged_allow))
                        batch.startup_mode = "allowlist_v1"
    if purpose=="support_startup":
        if not isinstance(batch.startup_allowlist,list) or any(not isinstance(v,str) or not v.strip() for v in batch.startup_allowlist):
            raise ValueError("startup_allowlist_invalid")
        if not batch.startup_allowlist:
            report.update(ok=True,stage="skipped",reason="startup_allowlist_empty")
            return report
        batch.context["policy"]["require_condition_match"]=False #user explicitly authorized listed purposes
    batch.stage_budget = hooks._apply_senior_stage_budget(batch.context) if purpose == "prerace" else None
    if batch.stage_budget is not None:
        batch.max_purchase_count = batch.stage_budget["max_skills"]
    if purpose == "prerace":
        batch.context["current_stats"] = hooks._target_policy().read_current_stats(batch.root, batch.progress,
            batch.context.get("current_stats"), {"speed": current_speed, "stamina": batch.request.current_stamina})
    report.update(run_session_id=batch.root.name, turn_index=batch.progress["next_turn"], year=year, purpose=purpose,
                  context=batch.context, context_source="caller_current_run_race_plan",
                  stage="loading", reason="in_progress", purchase_may_have_occurred=False)
    batch.save()


def open_or_resume(batch):
    hooks = batch.hooks
    report = batch.report
    root = batch.root
    output = batch.output
    progress = batch.progress
    context = batch.context
    stage_budget = batch.stage_budget
    year = batch.request.year
    endpoint = batch.request.endpoint
    resume_confirmed_from = batch.request.resume_confirmed_from
    resume_unconfirmed_from = batch.request.resume_unconfirmed_from

    confirmed = (hooks._confirmed_purchase(resume_confirmed_from, root, progress,
                 {"race_profile": context["race_profile"], "year": year},
                 allow_fallback_selection=stage_budget is not None)
                 if resume_confirmed_from is not None else None)
    unconfirmed = None
    if resume_unconfirmed_from is not None:
        source = hooks.Path(resume_unconfirmed_from).resolve()
        if source == root or source == output or not source.is_relative_to(root):
            raise ValueError("prerace_resume_outside_run")
        original = hooks._read(source / "worker_report.json")
        initial = hooks.unconfirmed_capture_recovery_points(original, source)
        if (initial is None or original.get("run_session_id") != root.name
                or original.get("endpoint") != endpoint or original.get("turn_index") != progress["next_turn"]
                or original.get("year") != year
                or original.get("context", {}).get("race_profile") != context["race_profile"]
                or not isinstance(original.get("selected_action_ids"), list)):
            raise ValueError("prerace_unconfirmed_selection_unverified")
        unconfirmed = (original, initial)
    batch.api = hooks._load_d1(batch.d1,endpoint=endpoint)
    hooks.bind_startup_transport(endpoint)
    batch.ocr_metrics = batch.ocr_stack.enter_context(batch.api.ocr_session())

    class SkillsOnlyDevice(batch.api.Device):
        def step(self, action_id, stop_event=None):
            if action_id not in hooks.SCROLL_ACTIONS and action_id != "return_harvest_skills":
                raise RuntimeError("prerace_worker_action_forbidden:" + str(action_id))
            return super().step(action_id, stop_event)

        def close_completed(self, *args, **kwargs):
            raise RuntimeError("prerace_worker_action_forbidden:close_completed")

    batch.device = SkillsOnlyDevice(endpoint, batch.request.adb_path, output / "capture", expected_endpoint=endpoint)
    batch.device.connect()
    if unconfirmed is not None:
        original, initial = unconfirmed
        report.update(stage="selection_pending", purchase_may_have_occurred=True,
                      recovery_of=str(source), before=original["before"], selection=original["selection"],
                      selected_action_ids=original["selected_action_ids"],
                      selected_skills=original.get("selected_skills", []))
        batch.save()
        if not hooks._skip_unconfirmed_capture_failure(report, batch.device, endpoint, initial, original["selected_action_ids"]):
            raise ValueError("prerace_selection_not_confirmed")
        batch.save()
        return report
    if confirmed is not None:
        source, original, final_path, child_path, selection_root = confirmed
        remaining = original["remaining_skill_points"]
        if stage_budget is not None:
            # Keep the confirmed transaction's original spend/count in the
            # completed recovery receipt; a recovery never builds a new cart.
            report.update(before=original.get("before"),
                          selected_action_ids=original.get("selected_action_ids", []),
                          selected_skills=original.get("selected_skills", []))
        report.update(stage="close_return_pending", recovery_of=str(source),
                      remaining_skill_points=remaining, purchase_may_have_occurred=True,
                      purchase_confirmed_before_resume=True)
        batch.save()
        prev_close = source / "success_close" / "success_close_report.json"
        learned = batch.api.close(batch.device, output, selection_root, child_path,
                            final_path, hooks._confirmation_base(1), remaining, None, endpoint,
                            previous_close_report=(str(prev_close) if prev_close.is_file() else None))
        report["learning_result"] = learned
        if learned.get("ok") is not True or learned.get("remaining_skill_points") != remaining:
            raise ValueError("prerace_close_return_failed:" + str(learned.get("reason")))
        proof = hooks.Path(learned.get("return_after_learning_report_path", "")).resolve()
        if not proof.is_relative_to(output) or not proof.is_file():
            raise ValueError("prerace_return_report_missing")
        report.update(ok=True, stage="complete", reason="confirmed_purchase_returned",
                      returned=True, return_report_path=str(proof), requires_menu_observation=True)
        batch.save()
        return report
