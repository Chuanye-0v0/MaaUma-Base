"""One pre-Arc skill batch from an already-open skill page, using D1 modules.

The caller owns entering/leaving the game flow and supplies the current race
style. This worker never pretends that a race-day page is a finish page.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import re
import shutil
import sys
import time
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace

# The directly executed worker must not import Pacer's scripts or core package.
# D1 owns those names when the external project is loaded later in this process.
if __package__:
    from .larc_d1_prerace_parts import batch as _batch, cart as _cart, state as _state
else:
    _scripts_dir = str(Path(__file__).resolve().parent)
    sys.path.insert(0, _scripts_dir)
    try:
        from larc_d1_prerace_parts import batch as _batch, cart as _cart, state as _state
    finally:
        sys.path.pop(0)

_bindings = _state.WorkerBindings(globals())

ENDPOINT = "127.0.0.1:16448"
def valid_endpoint(endpoint):
    """The caller binds this selected loopback endpoint to its saved run."""
    match = re.fullmatch(r"127\.0\.0\.1:([0-9]{1,5})", endpoint) if isinstance(endpoint, str) else None
    return match is not None and 1 <= int(match.group(1)) <= 65535

SCROLL_ACTIONS = frozenset({"scroll_skill_list", "scroll_skill_reveal_bottom",
                            "scroll_skill_overlap", "scroll_skill_up"})
STYLES = ("leader", "front", "betweener", "chaser")


_TESSERACT_HEALTH_CACHE: dict[str, bool] = {}


def _tesseract_executable_healthy(path: Path) -> bool:
    key = str(path)
    cached = _TESSERACT_HEALTH_CACHE.get(key)
    if cached is not None:
        return cached
    ok = False
    if path.is_file() and path.stat().st_size > 4096:
        try:
            import subprocess
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            res = subprocess.run([str(path), "--version"], capture_output=True, timeout=5, creationflags=flags)
            ok = res.returncode == 0
        except Exception:
            ok = False
    _TESSERACT_HEALTH_CACHE[key] = ok
    return ok


def skill_ocr_environment(base_env, *, executable=None):
    """Pass an installed Chinese OCR dataset to the isolated D1 process."""
    env = dict(base_env)
    env["PYTHONUTF8"] = "1"
    env["PYTHONIOENCODING"] = "utf-8"
    env['UMA_ISOLATED_SKILL_WORKER'] = '1'
    bundled = Path(__file__).resolve().parents[2] / 'ocr/tesseract.exe'
    explicit_executable = executable is not None
    if explicit_executable:
        located = Path(executable)
    else:
        exe_candidates: list[Path] = []
        if bundled.is_file():
            exe_candidates.append(bundled)
        which_hit = shutil.which("tesseract", path=env.get("PATH"))
        if which_hit:
            exe_candidates.append(Path(which_hit))
        installed = Path(env.get("ProgramFiles", "C:/Program Files")) / "Tesseract-OCR/tesseract.exe"
        if installed.is_file():
            exe_candidates.append(installed)
        located = next((c for c in exe_candidates if _tesseract_executable_healthy(c)), None)
        if located is None:
            located = next((c for c in exe_candidates if c.is_file()), None)
    if located is None or not Path(located).is_file():
        raise ValueError("skill_tesseract_executable_missing")
    resolved_exe = Path(located).resolve()
    candidates = [resolved_exe.parent / "tessdata", resolved_exe.parents[1] / "share/tessdata"]
    if bundled.parent.joinpath("tessdata").is_dir():
        candidates.append((bundled.parent / "tessdata").resolve())
    if env.get("TESSDATA_PREFIX"):
        configured = Path(env["TESSDATA_PREFIX"])
        candidates.extend((configured, configured / "tessdata"))
    prefix = Path(sys.prefix)
    candidates.extend(path / "share/tessdata" for path in (prefix, *list(prefix.parents)[:2]))
    seen_dirs: set[Path] = set()
    for candidate in candidates:
        try:
            norm = candidate.resolve()
        except OSError:
            continue
        if norm in seen_dirs:
            continue
        seen_dirs.add(norm)
        if all((norm / (language + ".traineddata")).is_file() for language in ("eng", "chi_sim")):
            env["TESSDATA_PREFIX"] = str(norm)
            env["PATH"] = str(resolved_exe.parent) + os.pathsep + env.get("PATH", "")
            return env
    raise ValueError("skill_chinese_tessdata_missing")


def _load_d1(root, *, endpoint=None):
    if not (root / "core/autonomous_training/takeover.py").is_file():
        raise ValueError("d1_module_root_invalid")
    if any(name.split(".")[0] in {"core", "scripts", "desktop"} for name in sys.modules):
        raise RuntimeError("project_modules_already_loaded_requires_isolated_process")
    os.environ.update(skill_ocr_environment(os.environ))
    local = Path(__file__).resolve().parents[1]
    sys.dont_write_bytecode = True
    sys.path[:] = [str(root)] + [p for p in sys.path
        if p and Path(p).resolve() not in {local, local / "scripts", root}]
    if (root/'desktop/umaa_public_context.py').is_file():
        selected=endpoint or os.environ.get('UMA_PUBLIC_ENDPOINT') or ('127.0.0.1:'+os.environ.get('UMA_ADB_PORT',''))
        if not valid_endpoint(selected):
            raise ValueError('packaged_skill_endpoint_required')
        # Public bindings are consulted at import time; the caller has already
        # matched this explicit endpoint to the current run's progress.
        os.environ['UMA_PUBLIC_ENDPOINT']=selected
    install_d1_skill_points_consensus()
    from core.autonomous_training.takeover import SkillTakeoverDevice
    from core.autonomous_training.skills import prepare_skills
    from core.autonomous_training.purchase import (
        select_and_open_purchase_confirmation, SKILL_BATCH_PURCHASE_SAFETY_TOKEN,
    )
    from core.autonomous_training.harvest_skills import (
        complete_harvest_selection, close_and_return_harvest_selection,
    )
    install_d1_skill_compatibility()
    from core.skill_batch_purchase import (
        _canonical_plan_sha256,
        _primary_evidence,
        build_skill_batch_plan,
        validate_skill_batch_plan,
    )
    from core.skill_planner.preferences import load_skill_preference_profile
    from scripts import plan_fresh_skill_acquisition as planner_api
    from core.autonomous_training.skills import publish_skill_plan
    from core.skill_ocr_performance import harvest_skill_ocr
    spec = importlib.util.spec_from_file_location("u1_skill_completion_frames",
        Path(__file__).with_name("larc_skill_completion_frames.py"))
    frames = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(frames)
    return SimpleNamespace(Device=frames.completion_device_class(SkillTakeoverDevice),
        prepare=lambda device, output, context, **kwargs: prepare_for_arc_preference(
            prepare_skills, planner_api, device, output, context, **kwargs),
        select=select_and_open_purchase_confirmation, complete=complete_harvest_selection,
        close=close_and_return_harvest_selection,
        build_plan=build_skill_batch_plan,
        validate=validate_skill_batch_plan, primary_evidence=_primary_evidence,
        canonical_plan_sha256=_canonical_plan_sha256,
        token=SKILL_BATCH_PURCHASE_SAFETY_TOKEN,
        load_preference=load_skill_preference_profile,
        replan=lambda **kwargs: replan_with_startup_policy(planner_api, **kwargs),
        publish=publish_skill_plan, ocr_session=harvest_skill_ocr)


def install_d1_skill_points_consensus():
    """Install before transport imports capture the external parser alias."""
    from core import skill_acquisition_parser
    spec = importlib.util.spec_from_file_location("u1_skill_points_consensus",
        Path(__file__).with_name("larc_d1_skill_points_consensus.py"))
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    helper.install_skill_points_consensus(skill_acquisition_parser)


def install_d1_skill_compatibility():
    """Bind local compatibility hooks to this isolated D1 namespace only."""
    from core.autonomous_training import harvest_skills, success_close
    from core.skill_planner import global_optimizer
    for name, target in (("larc_d1_optimizer_search", global_optimizer),
                         ("larc_d1_success_auto_lower", (harvest_skills, success_close))):
        spec = importlib.util.spec_from_file_location("u1_" + name,
            Path(__file__).with_name(name + ".py"))
        helper = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(helper)
        if name == "larc_d1_optimizer_search":
            helper.install_small_batch_exact_search(target)
        else:
            helper.install_success_auto_lower(*target)


def prepare_for_arc_preference(prepare, planner_api, device, output, context, **kwargs):
    """Capture the full inventory before computing an arc-target purchase plan."""
    if context.get("larc_skill_purpose") != "arc_target":
        return prepare(device, output, context, **kwargs)
    original = planner_api._planner_available_skills
    original_verdict = planner_api.build_replay_verdict

    def capture_only(observation, build_context, catalog=None):
        available, _ = original(observation, build_context, catalog)
        return [], {"mode": "arc_target_capture_only", "observed_candidate_count": len(available)}

    def capture_verdict(**arguments):
        verdict = original_verdict(**arguments)
        if (verdict["parser_verdict"] == "PARSER_READY" and verdict["capture_binding_accepted"]
                and not arguments["planner_observation"].get("available_skills")):
            # An identified owned-only scan can still support a no-buy plan.
            verdict["planner_verdict"] = "PLANNER_READY"
        return verdict

    planner_api._planner_available_skills = capture_only
    planner_api.build_replay_verdict = capture_verdict
    try:
        return prepare(device, output, context, **kwargs)
    finally:
        planner_api._planner_available_skills = original
        planner_api.build_replay_verdict = original_verdict


def replan_with_startup_policy(planner_api, **kwargs):
    """Honor the existing condition-policy switch in this isolated worker.

    Older D1 adapters reset that switch during context conversion. Only the
    startup or final-target replan, constrained by its own candidate filter
    and purchase postcheck, can use tri-state conditions; other fields stay intact.
    """
    context = kwargs.get("build_context", {})
    purpose = context.get("larc_skill_purpose")
    if (purpose not in {"support_startup", "arc_target"}
            or context.get("policy", {}).get("require_condition_match") is not False):
        return planner_api.replan_fresh_report(**kwargs)
    original = planner_api._planner_policy_from_build_context
    optimizer = sys.modules.get("core.skill_planner.global_optimizer")
    classifier = getattr(getattr(optimizer, "_search_options", None), "_pacer_cm_core_candidate", None)
    cm_profile = getattr(kwargs.get("preference_profile"), "profile_id", "").endswith("-arc-target-cm")
    original_core = optimizer._is_core_candidate if cm_profile and classifier else None

    def startup_policy(build_context):
        policy = original(build_context)
        if (build_context.get("larc_skill_purpose") in {"support_startup", "arc_target"}
                and build_context.get("policy", {}).get("require_condition_match") is False):
            policy["require_condition_match"] = False
        if build_context.get("larc_skill_purpose") == "arc_target":
            for key in ("reserve_skill_pt", "trigger_budget", "max_purchase_count"):
                value = build_context["policy"].get(key)
                if type(value) is int and value >= 0:
                    policy[key] = value
        return policy

    planner_api._planner_policy_from_build_context = startup_policy
    if original_core:
        optimizer._is_core_candidate = classifier
    try:
        report = planner_api.replan_fresh_report(**kwargs)
        plan = report.get("planner_dry_run", {})
        if (purpose == "arc_target" and cm_profile
                and plan.get("status") == "partial" and plan.get("optimizer_status") == "ok"
                and plan.get("execution_allowed") is False and plan.get("unmet_required_skill_ids")):
            # Required targets are aspirational. D1 still validates the selected
            # identities, inventory binding and costs for this affordable subset.
            report["verdict"]["planner_verdict"] = "PLANNER_READY"
            planner_api._write_json(kwargs["output_dir"] / "planner/fresh_skill_dry_run.report.json", report)
        return report
    finally:
        planner_api._planner_policy_from_build_context = original
        if original_core:
            optimizer._is_core_candidate = original_core


def _read(path):
    value = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    if not isinstance(value, dict):
        raise ValueError("object_required")
    return value


def _confirmation_base(count=0):
    return {"ok": False, "device_action_count": count, "device_action_count_complete": True,
            "device_action_count_scope": "confirmation_close_return"}


def _target_policy():
    path = Path(__file__).resolve().parents[1] / "core/auto_trainer/larc_target_skills.py"
    spec = importlib.util.spec_from_file_location("_larc_target_skills", path)
    helper = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(helper)
    return helper


def _selectable_target_inventory(inventory, primary_evidence):
    """Keep captured rows for diagnostics and qualify only clickable rows."""
    allowed = set(inventory.get("allowed_action_ids", []))
    selectable = []
    for row in inventory.get("candidates", []):
        if row["skill_id"] in allowed:
            try:
                primary_evidence(row)
            except ValueError:
                continue
            selectable.append(row["skill_id"])
    return {**inventory, "allowed_action_ids": selectable}


def _unpriced_terminal_targets(inventory, parser_manifest):
    """Keep an uncertain price from invalidating a whole cart at promotion.

    The merged OCR manifest may include a price from one page and an
    unresolved price on another. Use the same source evidence, not a name
    comparison. Exclusions here last only for this captured inventory.
    """
    def location(row):
        if not isinstance(row,dict) or not isinstance(row.get("source_page"),str):
            return None
        box=row.get("row_bbox")
        if (type(row.get("row_index")) is not int or not isinstance(box,list)
                or len(box)!=4 or any(type(x) is not int for x in box)):
            return None
        return row["source_page"],row["row_index"],tuple(box)

    uncertain=set()
    for row in parser_manifest.get("skills",[]):
        if isinstance(row,dict) and "cost_unreadable" in (row.get("unknown_reason") or []):
            uncertain.update(location(item) for item in row.get("source_evidence",[]))
    uncertain.discard(None)
    if not uncertain:
        return set()
    return {row["skill_id"] for row in inventory.get("candidates",[])
            if isinstance(row.get("skill_id"),str)
            and any(location(item) in uncertain for item in row.get("evidence",[]))}


def apply_race_preference(api, prepared, output, context, preference_path):
    """Reuse the captured inventory; changing preferences must not scan again."""
    manifest = _read(prepared["capture_manifest_path"])
    output.mkdir(parents=True, exist_ok=False)
    (output / "capture_manifest.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")
    timing = None
    target_diagnostic = None
    target_enabled = context.get("arc_policy", {}).get("enabled") is True
    arc_policy = context.get("arc_policy", {})
    classic = context.get("larc_year") == 2 and not context.get("terminal_build")
    derived = target_enabled and (arc_policy.get("mode") == "tiered_ladder"
                                  or (not arc_policy.get("classic_allowlist") and arc_policy.get("auto_cm", True)))
    legacy_timing = classic and not derived
    excluded_ids = sorted({str(s) for s in (context.get("excluded_skill_ids") or ()) if isinstance(s, str) and s})
    if target_enabled or legacy_timing:
        inventory = _read(prepared["inventory_path"])
        if target_enabled and context.get("terminal_build") and prepared.get("planner_report_path"):
            source_report = _read(prepared["planner_report_path"])
            unpriced = _unpriced_terminal_targets(inventory,source_report.get("parser_manifest") or {})
            if unpriced:
                excluded_ids=sorted(set(excluded_ids)|unpriced)
                (output/"unpriced_this_scan.json").write_text(
                    json.dumps(sorted(unpriced),ensure_ascii=False),encoding="utf-8")
        if excluded_ids:
            excluded_set = set(excluded_ids)
            inventory = {
                **inventory,
                "allowed_action_ids": [sid for sid in inventory.get("allowed_action_ids", []) if sid not in excluded_set],
            }
        catalog = _read(context["planner_catalog"])
        base = _read(preference_path) if preference_path is not None else {
            "schema_version": "uma.skill_preference_profile.v1", "profile_id": "larc-race",
            "base_profile": "race", "reserve_skill_pt": 0, "filler_policy": "safe_useful_only",
            "max_batch_size": min(48, context["policy"]["max_purchase_count"]), "rules": []}
    if legacy_timing:
        path = Path(__file__).resolve().parents[1] / "core/auto_trainer/larc_prerace_skill_policy.py"
        spec = importlib.util.spec_from_file_location("_larc_prerace_skill_policy", path)
        policy = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(policy)
        profile, timing = policy.classic_skill_preference(base, inventory, catalog, context=context)
        preference_path = output / "classic_preference.json"
        preference_path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
        (output / "classic_policy.json").write_text(json.dumps(timing, ensure_ascii=False, indent=2), encoding="utf-8")
        if target_enabled:
            base = profile
    if target_enabled:
        primary_evidence = getattr(api, "primary_evidence", None)
        if primary_evidence is not None:
            inventory = _selectable_target_inventory(inventory, primary_evidence)
        profile, target_diagnostic = _target_policy().stage_skill_preference(base, inventory, catalog,
            context=context, year=context.get("larc_year", 3))
        if excluded_ids and isinstance(target_diagnostic, dict):
            excluded_set = set(excluded_ids)
            for key in ("required_skill_ids", "selected_target_ids"):
                if isinstance(target_diagnostic.get(key), list):
                    target_diagnostic[key] = [sid for sid in target_diagnostic[key] if sid not in excluded_set]
        preference_path = output / "target_preference.json"
        preference_path.write_text(json.dumps(profile, ensure_ascii=False, indent=2), encoding="utf-8")
        (output / "target_policy.json").write_text(json.dumps(target_diagnostic, ensure_ascii=False, indent=2), encoding="utf-8")
    if excluded_ids:
        excluded_set = set(excluded_ids)
        pref_data = _read(preference_path) if preference_path is not None else {
            "schema_version": "uma.skill_preference_profile.v1",
            "profile_id": "larc-excluded-race",
            "base_profile": "race",
            "reserve_skill_pt": 0,
            "filler_policy": "safe_useful_only",
            "max_batch_size": min(48, context["policy"]["max_purchase_count"]),
            "rules": [],
        }
        kept_rules = [
            rule for rule in (pref_data.get("rules") or [])
            if not (isinstance(rule, dict) and (rule.get("selector") or {}).get("kind") == "skill_id"
                    and (rule.get("selector") or {}).get("value") in excluded_set)
        ]
        for sid in excluded_ids:
            kept_rules.append({"selector": {"kind": "skill_id", "value": sid}, "mode": "avoid", "priority": 100})
        pref_data = {**pref_data, "rules": kept_rules}
        preference_path = output / "excluded_preference.json"
        preference_path.write_text(json.dumps(pref_data, ensure_ascii=False, indent=2), encoding="utf-8")
    report = api.replan(source_report_path=Path(prepared["planner_report_path"]),
        planner_catalog=Path(context["planner_catalog"]), output_dir=output,
        build_context=context, preference_profile=api.load_preference(preference_path))
    if (target_enabled and context.get("terminal_build") is True and
            getattr(api,"uaf_parent_ue_root",None) is not None):
        # The parent module can only propose a second dry run. D1 still owns
        # eligibility, immutable price evidence, validation and all purchases.
        root=Path(api.uaf_parent_ue_root)
        try:
            plan=_read(root.parent/"plan.json")
            if plan.get("uaf_parent_ue_finish") is True and plan.get("mode")=="parent":
                path=Path(__file__).resolve().parents[1]/"core/uaf_cn/parent_ue.py"
                spec=importlib.util.spec_from_file_location("_uaf_parent_ue",path)
                helper=importlib.util.module_from_spec(spec)
                spec.loader.exec_module(helper)
                report=helper.recommend(api,root,plan,prepared,output,context,
                    preference_path,target_diagnostic,report,_target_policy().validate_target_plan)
        except (ValueError,KeyError,OSError,TypeError,ImportError,AttributeError,RuntimeError) as exc:
            # Nothing has been sent to selection. Keep the original valid plan.
            (output/"ue-skip.txt").write_text(type(exc).__name__,encoding="utf-8")
    # Only a trusted terminal worker can request coalescing. A second scan or
    # an unconfirmed selection retry retains its original count and receipts.
    root=getattr(api,"first_uaf_cart_root",None)
    if (root is not None and target_enabled and context.get("terminal_build") is True
            and target_diagnostic and not excluded_ids):
        try:
            plan=_read(Path(root).parent/"plan.json")
            guard=None
            if plan.get("mode")=="parent" and plan.get("uaf_parent_ue_finish") is True:
                # Preserve an end-of-run UE opportunity. The first scan has no
                # prior purchase receipt; a forecast can only veto a merge.
                if _read(output/"parent_ue.json").get("reason") not in {"first_batch","first_purchase"}:
                    raise ValueError("ue_history_not_ready")
                guard=lambda alt: helper.merged_above_goal(root,plan,context,alt)
            target=_target_policy()
            report=_cart.combine_terminal_cart(api,prepared,output,context,preference_path,
                target_diagnostic,catalog,report,target.validate_target_plan,guard,
                target.load_knowledge(context["planner_catalog"]))
        except (ValueError,KeyError,OSError,TypeError,ImportError,AttributeError,RuntimeError) as exc:
            # No valid extension. Do not repeat a capture, change an existing
            # plan or infer that a purchase happened.
            (output/"combine-skip.txt").write_text(type(exc).__name__,encoding="utf-8")
    result = api.publish(output, report, manifest)
    if timing is not None:
        result["classic_policy_path"] = str(output / "classic_policy.json")
    if target_diagnostic is not None:
        result["target_diagnostic"] = target_diagnostic
    return result


def _confirmed_purchase(source, root, progress, context, *, allow_fallback_selection=False):
    source = Path(source).resolve()
    if source == root or not source.is_relative_to(root):
        raise ValueError("prerace_resume_outside_run")
    report_file = source / "worker_report.json"
    if not report_file.is_file():
        raise ValueError("prerace_worker_report_missing")
    original = _read(report_file)
    final_path = source / "confirmation/final_confirmation_report.json"
    if not final_path.is_file():
        raise ValueError("prerace_confirmation_missing")
    final = _read(final_path)
    child_path = Path(final.get("promotion_plan_path", "")).resolve()
    selection_root = source / "selection"
    if allow_fallback_selection:
        # Selection can finish through an already-supported, zero-purchase
        # cart-reset/fallback route. Recover its own confirmed child, not a
        # new cart in the initial selection directory.
        fallback_name = {
            "forward_scroll": "selection_forward",
            "cart_reset_forward_scroll": "selection_forward_after_reset_run",
            "cart_reset_subset_forward": "selection_subset",
        }.get(original.get("selection_fallback_mode"))
        if fallback_name is not None and child_path.is_relative_to(source / fallback_name):
            selection_root = source / fallback_name
    if not child_path.is_relative_to(selection_root) or not child_path.is_file():
        raise ValueError("prerace_confirmed_child_missing")
    child = _read(child_path)
    if (original.get("run_session_id") != root.name or original.get("endpoint") != progress.get("device")
            or original.get("turn_index") != progress["next_turn"]
            or original.get("context", {}).get("race_profile") != context["race_profile"]
            or original.get("year") != context["year"]
            or original.get("stage") != "confirmation_pending" or original.get("returned") is not False
            or final.get("final_confirmation_performed") is not True
            or final.get("stop_reason") not in {"final_confirmation_probe_complete", "batch_final_confirmation_probe_complete"}
            or final.get("actions") != ["skill_purchase.final_confirm"] or final.get("device_action_count") != 1
            or final.get("promotion_plan_sha256") != hashlib.sha256(child_path.read_bytes()).hexdigest()
            or child.get("expected_remaining_skill_points") != original.get("remaining_skill_points")
            or type(original.get("remaining_skill_points")) is not int):
        raise ValueError("prerace_final_confirmation_unverified")
    close_path = source / "success_close/success_close_report.json"
    if close_path.exists():
        close = _read(close_path)
        ret_path = source / "return_after_learning/return_after_learning_report.json"
        ret = _read(ret_path) if ret_path.is_file() else {}
        if not (
            close.get("close_success_performed") is True
            and close.get("stop_reason") in {"close_success_probe_complete", "batch_close_success_probe_complete"}
            and close.get("device_action_count") == 1
            and close.get("final_confirmation_report_sha256") == hashlib.sha256(final_path.read_bytes()).hexdigest()
            and close.get("child_plan_sha256") == hashlib.sha256(child_path.read_bytes()).hexdigest()
            and ret.get("return_performed") is not True
            and not ret.get("actions")
            and ret.get("device_action_count") in (None, 0)
        ):
            raise ValueError("prerace_close_already_attempted_use_its_receipt")
    return source, original, final_path, child_path, selection_root


def _startup_policy():
    path=Path(__file__).resolve().parents[1]/"core/auto_trainer/larc_support_skill_startup.py"
    spec=importlib.util.spec_from_file_location("_larc_support_startup",path)
    policy=importlib.util.module_from_spec(spec);spec.loader.exec_module(policy)
    return policy


def bind_startup_transport(endpoint,modules=None):
    """Configure only this isolated run-bound D1 process, never another account.

    Some vendor helpers keep old U1 transport constants. Bind those explicit
    transport parameters after checking progress.device, without endpoint
    spoofing, extra actions or modifying vendor source files.
    """
    for name,module in tuple((modules or sys.modules).items()):
        if name.startswith("core."):
            for key in ("U1_ENDPOINT","_ALLOWED_ENDPOINT","_ALLOWED_DEVICE_ENDPOINT"):
                if getattr(module,key,None) in {"127.0.0.1:16416","127.0.0.1:16448"}:setattr(module,key,endpoint)


def apply_startup_preference(api,prepared,output,context,*,required,extra_owned=(),native_known=False,options=None,allowlist=None,mode="legacy_speed_startup"):
    policy=_startup_policy();inventory=_read(prepared["inventory_path"]);catalog=_read(context["planner_catalog"])
    manifest=prepared.get("capture_manifest") or _read(prepared["capture_manifest_path"])
    observation=policy.owned_parser_observation(_read(prepared["planner_report_path"]),inventory,catalog,extra_owned=extra_owned)
    unknown=observation["unknown_owned"]
    native_known=native_known or observation["native_observation_covered"]
    merged_extra_owned=list(extra_owned)+list(observation.get("resolved_owned_ids",[]))
    if context.get("mid_min_pt", 0) > (inventory.get("current_skill_points") or 0):
        # The fixed-race header has no Pt counter. Use the verified skill page.
        options={**(options or {}), "spend_fraction":0}
    profile,diagnostic=policy.startup_preference(inventory,catalog,required=required,
        race_profile=context["race_profile"],extra_owned=merged_extra_owned,unknown_owned=unknown,native_known=native_known,
        options=options,allowlist=allowlist,mode=mode,shared_avoid=context.get("shared_mid_avoid"),
        trigger_plan=context.get("mid_trigger_plan"))
    output.mkdir(parents=True,exist_ok=False)
    (output/'capture_manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2),encoding='utf-8')
    profile_path=output/"startup_preference.json";profile_path.write_text(json.dumps(profile,ensure_ascii=False,indent=2),encoding="utf-8")
    authorized_context={**context,"larc_skill_purpose":"support_startup",
        "policy":{**context["policy"],"require_condition_match":False}}
    report=api.replan(source_report_path=Path(prepared["planner_report_path"]),planner_catalog=Path(context["planner_catalog"]),
        output_dir=output,build_context=authorized_context,preference_profile=api.load_preference(profile_path))
    result=api.publish(output,report,manifest)
    result["startup_diagnostic"]=diagnostic
    return result


def _is_zero_input_selection_rejection(selection):
    return _cart._is_zero_input_selection_rejection(selection)


def _write_forward_fallback_artifacts(inventory, plan, planner_report_path, fallback_dir, *,
                                      canonical_plan_sha256, validate):
    return _cart._write_forward_fallback_artifacts(_bindings, inventory, plan, planner_report_path, fallback_dir,
            canonical_plan_sha256=canonical_plan_sha256, validate=validate)


def _is_unconfirmed_row_identity_mismatch(selection):
    return _cart._is_unconfirmed_row_identity_mismatch(selection)


def _is_unconfirmed_capture_failure(selection):
    return _cart._is_unconfirmed_capture_failure(selection)


def unconfirmed_capture_recovery_points(report, source):
    return _cart.unconfirmed_capture_recovery_points(_bindings, report, source)


def _mismatched_action_id(selection):
    return _cart._mismatched_action_id(selection)


def _cart_is_empty(obs, endpoint, initial_points):
    return _cart._cart_is_empty(obs, endpoint, initial_points)


def _valid_native_point(point):
    return _cart._valid_native_point(point)


def _reset_unconfirmed_skill_cart(device, endpoint, initial_points):
    return _cart._reset_unconfirmed_skill_cart(_bindings, device, endpoint, initial_points)


def _skip_unconfirmed_capture_failure(report, device, endpoint, initial, actions):
    return _cart._skip_unconfirmed_capture_failure(_bindings, report, device, endpoint, initial, actions)


def _write_subset_plan_artifacts(inventory, plan, planner_report_path, subset_dir, *,
                                 exclude_action_ids, build_plan, validate):
    return _cart._write_subset_plan_artifacts(_bindings, inventory, plan, planner_report_path, subset_dir,
            exclude_action_ids=exclude_action_ids, build_plan=build_plan, validate=validate)


def _apply_senior_stage_budget(context):
    """Bind the opted-in senior pre-race batch to its whole-stage budget."""
    return _cart._apply_senior_stage_budget(context)


def _within_senior_stage_budget(plan, budget, initial):
    return _cart._within_senior_stage_budget(plan, budget, initial)


def run_skill_batch(*, d1_root, run_root, output_dir, run_style, year,
                    resolver_catalog, planner_catalog, external_skill_db_path,
                    endpoint=ENDPOINT, adb_path=None, max_purchase_count=5,
                    execute=False, resume_confirmed_from=None, current_speed=None, current_stamina=None,
                    purpose="prerace", startup_required_count=5, startup_owned_json=None,
                    resume_unconfirmed_from=None):
    request = _state.BatchRequest(
        d1_root=d1_root, run_root=run_root, output_dir=output_dir, run_style=run_style, year=year,
        resolver_catalog=resolver_catalog, planner_catalog=planner_catalog,
        external_skill_db_path=external_skill_db_path, endpoint=endpoint, adb_path=adb_path,
        max_purchase_count=max_purchase_count, resume_confirmed_from=resume_confirmed_from,
        current_speed=current_speed, current_stamina=current_stamina, purpose=purpose,
        startup_required_count=startup_required_count, startup_owned_json=startup_owned_json,
        resume_unconfirmed_from=resume_unconfirmed_from)
    return _batch.run_batch(_bindings, request, execute)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("d1-root", "run-root", "output-dir", "resolver-catalog", "planner-catalog", "external-skill-db-path"):
        parser.add_argument("--" + name, required=True, type=Path)
    parser.add_argument("--run-style", choices=STYLES)
    parser.add_argument("--year", type=int, choices=(1,2,3), default=1)
    parser.add_argument("--purpose", choices=("prerace","support_startup"), default="prerace")
    parser.add_argument("--startup-required-count",type=int,default=5)
    parser.add_argument("--startup-owned-json",type=Path)
    parser.add_argument("--endpoint", default=ENDPOINT)
    parser.add_argument("--adb-path")
    parser.add_argument("--max-purchase-count", type=int, default=5)
    parser.add_argument("--current-speed", type=int)
    parser.add_argument("--current-stamina", type=int)
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--resume-confirmed-from", type=Path)
    parser.add_argument("--resume-unconfirmed-from", type=Path)
    report = run_skill_batch(**vars(parser.parse_args()))
    print(json.dumps({k: report.get(k) for k in ("ok", "reason", "stage", "returned", "remaining_skill_points")}, ensure_ascii=False))
    return 0 if report["ok"] or report["reason"] == "dry_run_no_device_actions" else 2


if __name__ == "__main__":
    raise SystemExit(main())
