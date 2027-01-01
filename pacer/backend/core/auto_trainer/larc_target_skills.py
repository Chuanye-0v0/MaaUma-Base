"""L'Arc target policy and Pacer-local modules for the isolated D1 workers."""
from __future__ import annotations

import builtins
from copy import deepcopy
from functools import lru_cache
import importlib.util
import json
from pathlib import Path
import sys


TARGET_FIELDS = frozenset({"course_id", "distance_type", "style", "surface", "distance_m",
    "track_id", "ground_condition", "season", "weather", "rotation", "field_size"})


@lru_cache(maxsize=1)
def _compiler():
    path = Path(__file__).resolve().parents[1] / "skill_planner/cm_skill_compiler.py"
    spec = importlib.util.spec_from_file_location("_pacer_cm_skill_compiler", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def _tiered_compiler():
    path = Path(__file__).resolve().parents[1] / "skill_planner/tiered_skill_compiler.py"
    spec = importlib.util.spec_from_file_location("_pacer_tiered_skill_compiler", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


@lru_cache(maxsize=1)
def _ladder_presets():
    path = Path(__file__).resolve().parents[1] / "skill_planner/tiered_ladder_presets.py"
    spec = importlib.util.spec_from_file_location("_pacer_tiered_ladder_presets", path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _merge_preset_dict(base: dict, override) -> dict:
    if not isinstance(override, dict):
        return deepcopy(base)
    merged = deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(merged.get(k), dict):
            merged[k] = _merge_preset_dict(merged[k], v)
        else:
            merged[k] = deepcopy(v)
    return merged


def normalize_arc_policy(value=None):
    if value is None:
        value = {}
    if not isinstance(value, dict) or type(value.get("enabled", False)) is not bool:
        raise ValueError("arc_policy_invalid")
    ladder_preset_id = value.get("ladder_preset_id")
    ladder_preset = None
    if ladder_preset_id is not None:
        if not isinstance(ladder_preset_id, str) or not ladder_preset_id.strip():
            raise ValueError("arc_policy_ladder_preset_id_invalid")
        ladder_preset_id = ladder_preset_id.strip()
        ladder_preset = _ladder_presets().resolve_tiered_ladder_preset(ladder_preset_id)

    raw_target = value.get("final_target")
    if raw_target is not None and not isinstance(raw_target, dict):
        raise ValueError("arc_policy_final_target_invalid")
    # Editing the race is independent of choosing a skill ladder. A null
    # preset with an explicit target replaces (or clears) its old defaults.
    inherit_course = ladder_preset and not (raw_target is not None and
        ("course_id" in raw_target or ("preset_id" in value and value["preset_id"] is None)))
    target = {**(ladder_preset.get("final_target") or {}), **(raw_target or {})} if inherit_course else (raw_target or {})
    if set(target) - TARGET_FIELDS:
        raise ValueError("arc_policy_final_target_invalid")
    target = {k: v for k, v in target.items() if v not in (None, "", "any", "unknown")}
    for key, options in (("distance_type", {"short", "mile", "middle", "long"}),
                         ("style", {"leader", "front", "betweener", "chaser"}),
                         ("surface", {"turf", "dirt", "草地", "泥地"})):
        if key in target and target[key] not in options:
            raise ValueError("arc_policy_final_target_" + key + "_invalid")
    if "field_size" in target and (type(target["field_size"]) is not int or target["field_size"] not in {9, 12}):
        raise ValueError("arc_policy_final_target_field_size_invalid")
    for key in TARGET_FIELDS - {"distance_type", "style", "surface", "field_size"}:
        if key in target and (type(target[key]) is not int or target[key] <= 0):
            raise ValueError("arc_policy_final_target_" + key + "_invalid")
    if "course_id" in target:
        target, _ = _compiler().resolve_cm_target(target)
    elif "distance_m" in target and "distance_type" in target:
        if target["distance_type"] != _compiler().distance_type_for(target["distance_m"]):
            raise ValueError("arc_policy_distance_conflict")
    entries = value.get("classic_allowlist", [])
    if not isinstance(entries, list) or any(not isinstance(v, str) or not v.strip() for v in entries):
        raise ValueError("arc_policy_classic_allowlist_invalid")
    preset_id = value.get("preset_id") or (ladder_preset.get("preset_id") if inherit_course else None)
    if "course_id" in target:
        preset_id = None
    if preset_id is not None:
        if not isinstance(preset_id, str) or preset_id not in _compiler().CM_TRACK_PRESETS:
            raise ValueError("arc_policy_preset_id_invalid")
        target, _ = _compiler().resolve_cm_target(target, preset_id)
    auto_cm = value.get("auto_cm", True)
    if type(auto_cm) is not bool:
        raise ValueError("arc_policy_auto_cm_invalid")
    if type(value.get("classic_only", False)) is not bool:
        raise ValueError("arc_policy_classic_only_invalid")
    mid_reserve_pt = value.get("mid_reserve_pt", 360)
    min_mid_discount = value.get("min_mid_discount_percent", 20)
    if type(mid_reserve_pt) is not int or not 0 <= mid_reserve_pt <= 2000:
        raise ValueError("arc_policy_mid_reserve_pt_invalid")
    if type(min_mid_discount) is not int or not 0 <= min_mid_discount <= 60:
        raise ValueError("arc_policy_min_mid_discount_percent_invalid")
    mode = value.get("mode", "tiered_ladder" if ladder_preset else "auto_cm")
    if mode not in {"auto_cm", "tiered_ladder"}:
        raise ValueError("arc_policy_mode_invalid")
    result = {"enabled": value.get("enabled", False), "final_target": target,
            "classic_allowlist": list(dict.fromkeys(v.strip() for v in entries)), "preset_id": preset_id,
            "auto_cm": auto_cm, "mid_reserve_pt": mid_reserve_pt, "min_mid_discount_percent": min_mid_discount,
            "mode": mode}
    if "spend_down" in value:
        if type(value["spend_down"]) is not bool:
            raise ValueError("arc_policy_spend_down_invalid")
        result["spend_down"] = value["spend_down"]
    if ladder_preset_id is not None:
        result["ladder_preset_id"] = ladder_preset_id
    if value.get("classic_only"):
        result["classic_only"] = True
    if mode == "tiered_ladder" or value.get("ladder") is not None:
        raw_ladder = value.get("ladder")
        if raw_ladder is not None and not isinstance(raw_ladder, dict):
            raise ValueError("arc_policy_ladder_invalid")
        merged_ladder = _merge_preset_dict(ladder_preset.get("ladder") or {}, raw_ladder) if ladder_preset else raw_ladder
        result["ladder"] = _tiered_compiler().normalize_ladder_policy(merged_ladder)
    if mode == "tiered_ladder" or value.get("stage_policy") is not None:
        raw_stage = value.get("stage_policy")
        if raw_stage is not None and not isinstance(raw_stage, dict):
            raise ValueError("arc_policy_stage_policy_invalid")
        merged_stage = _merge_preset_dict(ladder_preset.get("stage_policy") or {}, raw_stage) if ladder_preset else raw_stage
        result["stage_policy"] = _tiered_compiler().normalize_stage_policy(merged_stage, mode=mode)
    if mode == "tiered_ladder" or value.get("evolution_policy") is not None:
        raw_evo = value.get("evolution_policy")
        if raw_evo is not None and not isinstance(raw_evo, dict):
            raise ValueError("arc_policy_evolution_invalid")
        merged_evo = _merge_preset_dict(ladder_preset.get("evolution_policy") or {}, raw_evo) if ladder_preset else raw_evo
        result["evolution_policy"] = _tiered_compiler().normalize_evolution_policy(merged_evo)
    return result


@lru_cache(maxsize=1)
def _shared_lists():
    # The skill worker runs under the D1 "core", so it must locate the
    # Pacer adapter by filename like the tiered planner above.
    path = Path(__file__).resolve().parents[1] / "shared_skill_list.py"
    spec = importlib.util.spec_from_file_location("_pacer_shared_skill_list", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def policy_from_timing(timing):
    result = normalize_arc_policy(timing.get("arc_policy"))
    if timing.get("shared_skill_lists"):
        result["shared_skill_lists"] = _shared_lists().normalize_bindings(timing["shared_skill_lists"])
    return result


def _apply_stage_list(result, stage, snapshot):
    """Materialize only the requested prefix. Keep race settings and the player's bans."""
    selected = _shared_lists().selected_skills(snapshot)
    compiler = _tiered_compiler()
    if "stage_policy" not in result:
        result["stage_policy"] = compiler.normalize_stage_policy({}, mode="auto_cm")
    cfg = result["stage_policy"][stage]
    if stage == "senior_arc" and cfg["mode"] == "t0_only":
        # Explicit "only the first group" is tighter than the common cutoff.
        selected["tiers"] = selected["tiers"][:1]
    allowed = [tier["id"] for tier in selected["tiers"]]
    old = result.get("ladder", {})
    ladder = {
        "tiers": selected["tiers"],
        "within_tier_order": "strict_order",
        "avoid": list(dict.fromkeys(old.get("avoid", []) + selected["avoid"])),
        "allow_lower_fallback": False,
        "unlisted_policy": "skip",
    }
    # Preserve existing constraints and explicit preferences, but a combo
    # referring to a tier outside the selected range must not reintroduce it.
    for key in ("groundwork_gate", "accel_group_caps", "mutex_groups", "green_skill_quota", "stamina_gap_boost"):
        if key in old:
            ladder[key] = old[key]
    ladder["combo_promotions"] = [row for row in old.get("combo_promotions", []) if row["target_tier"] in allowed]
    result["ladder"] = compiler.normalize_ladder_policy(ladder)
    if stage != "terminal":
        cfg["allowed_tiers"] = allowed
        cfg.pop("skill_allowlist", None)
    result["mode"] = "tiered_ladder"
    result.pop("classic_only", None)
    result.pop("ladder_preset_id", None)


def list_only_policy(policy, *, year=None, terminal=False):
    """Resolve a single purchase stage without editing the user's stored policy.

    A course or a skill recommendation is never a purchase list. Legacy explicit
    classic names stay local to that race, even if a later stage has a ladder.
    """
    if not terminal and year not in (2, 3):
        raise ValueError("arc_skill_year_invalid")
    result = normalize_arc_policy(policy)
    result["list_only"] = True
    if not terminal:
        result.pop("spend_down", None)
    result["auto_cm"] = False

    def skip(reason):
        result.update(enabled=False, skip_reason=reason)
        return result

    if not result["enabled"]:
        return skip("arc_skills_disabled")
    classic = not terminal and year == 2
    stage = "terminal" if terminal else "classic_arc" if classic else "senior_arc"
    cfg = result.get("stage_policy", {}).get(stage, {})
    if cfg.get("mode") == "skip":
        return skip("skipped_by_stage_policy")
    shared = policy.get("shared_skill_lists") or {}
    if stage in shared:
        _apply_stage_list(result, stage, shared[stage])
        cfg = result["stage_policy"][stage]

    legacy = result["mode"] == "auto_cm"
    if legacy and not classic:
        return skip("skill_list_empty")
    ladder = result.get("ladder", {})
    if classic and (legacy or result.get("classic_only")):
        names = result["classic_allowlist"]
        if not names:
            return skip("skill_list_empty" if legacy else "classic_allowlist_empty")
        # The old classic list was independent of all later tier and stage edits.
        ladder = _tiered_compiler().normalize_ladder_policy({
            "tiers": [{"id": "T0", "skills": names}],
            "avoid": ladder.get("avoid", []),
        })
        if legacy:
            cfg = dict(mode="allowlist", reserve_pt=result["mid_reserve_pt"],
                       min_discount_percent=result["min_mid_discount_percent"])
            result["stage_policy"] = _tiered_compiler().normalize_stage_policy(
                {"classic_arc": cfg}, mode="tiered_ladder")
    avoid = set(ladder.get("avoid", []))
    populated = {tier["id"] for tier in ladder.get("tiers", []) if any(s not in avoid for s in tier["skills"])}
    if not populated:
        return skip("skill_list_empty")
    if classic or (stage == "senior_arc" and cfg.get("mode") in {"t0_only", "speed_only"}):
        if populated.isdisjoint(cfg.get("allowed_tiers", ["T0"])) or cfg.get("skill_allowlist") == []:
            return skip("stage_list_empty")
    # An already expanded preset must not be re-merged into the restricted scope.
    result.pop("ladder_preset_id", None)
    result.pop("classic_only", None)
    result["mode"] = "tiered_ladder"
    ladder.update(unlisted_policy="skip", allow_lower_fallback=False)
    result["ladder"] = ladder
    return result


_APTITUDE_KEYS = ("turf", "dirt", "short", "mile", "middle", "long", "leader", "front", "betweener", "chaser")
_GRADE_RANK = {"SS": 8, "S": 7, "A": 6, "B": 5, "C": 4, "D": 3, "E": 2, "F": 1, "G": 0}
_STYLE_CN_MAP = {"领跑": "leader", "跟前": "front", "居中": "betweener", "后追": "chaser"}


@lru_cache(maxsize=2)
def _uaf_roster_by_name(data_dir: str) -> dict[str, tuple[list[str], dict[str, str]]]:
    path = Path(data_dir) / "roster.json"
    if not path.is_file():
        return {}
    entries = json.loads(path.read_text(encoding="utf-8")).get("entries") or []
    grouped: dict[str, tuple[list[str], dict[str, str]]] = {}
    for row in entries:
        name = str(row.get("name") or "").strip()
        cid = str(row.get("card_id") or "").strip()
        apt = row.get("aptitude")
        if not name:
            continue
        cids, best_apt = grouped.setdefault(name, ([], {}))
        if cid and cid not in cids:
            cids.append(cid)
        if isinstance(apt, list) and len(apt) == len(_APTITUDE_KEYS):
            for k, g in zip(_APTITUDE_KEYS, apt):
                if g in _GRADE_RANK and (k not in best_apt or _GRADE_RANK[g] > _GRADE_RANK[best_apt[k]]):
                    best_apt[k] = g
    return grouped


def scenario_skill_catalog(backend_root, scenario, *, fallback=None):
    """Keep L'Arc IDs frozen. Older installs without the UAF bundle keep their prior data."""
    root = Path(backend_root) / "data" / "skills"
    if scenario == "uaf" and (root / "cn_uaf_end" / "cn_skill_planner_catalog.json").is_file():
        return root / "cn_uaf_end"
    return Path(fallback) if fallback is not None else root / "cn_larc_end"


@lru_cache(maxsize=2)
def _uaf_evolution_base_index(backend_root: str) -> tuple[dict[str, set[str]], set[str]]:
    root = Path(backend_root)
    cat_path = scenario_skill_catalog(root, "uaf") / "cn_skill_planner_catalog.json"
    id_index: dict[str, str] = {}
    if cat_path.is_file():
        for row in json.loads(cat_path.read_text(encoding="utf-8")).get("skills") or ():
            sid = str(row.get("skill_id") or "").strip()
            if not sid or row.get("base_cost") == 0:
                continue
            ext = row.get("external_truth") or {}
            kb = row.get("knowledge") or {}
            for key in (sid, ext.get("db_id"), kb.get("db_id"), row.get("name_zh_cn")):
                k = str(key or "").strip()
                if k and k not in id_index:
                    id_index[k] = sid
    evo_path = root / "data/cn_uaf_end/evolution.json"
    by_card: dict[str, set[str]] = {}
    scen: set[str] = set()
    if evo_path.is_file():
        data = json.loads(evo_path.read_text(encoding="utf-8"))
        for row in data.get("entries") or ():
            cid = str(row.get("card_id") or "").strip()
            for key in (row.get("from_skill_id"), row.get("from_name")):
                k = str(key or "").strip()
                if k and k in id_index:
                    if cid:
                        by_card.setdefault(cid, set()).add(id_index[k])
                    break
        for row in data.get("scenario_entries") or ():
            if str(row.get("scenario_id") or "") != "uaf":
                continue
            for key in (row.get("from_skill_id"), row.get("from_name")):
                k = str(key or "").strip()
                if k and k in id_index:
                    scen.add(id_index[k])
                    break
    return by_card, scen


def _resolve_finish_aptitudes(context: dict) -> dict[str, str]:
    apts: dict[str, str] = {}
    if isinstance(context.get("aptitudes"), dict):
        for k, v in context["aptitudes"].items():
            if v in _GRADE_RANK:
                apts[str(k)] = str(v)
    identity = context.get("finish_identity")
    if isinstance(identity, dict):
        name = str(identity.get("name") or "").strip()
        if name:
            data_dir = str(Path(__file__).resolve().parents[2] / "data/cn_uaf_end")
            _cids, base_apt = _uaf_roster_by_name(data_dir).get(name, ([], {}))
            for k, v in base_apt.items():
                apts.setdefault(k, v)
        rs = identity.get("run_styles")
        if isinstance(rs, dict):
            for cn, en in _STYLE_CN_MAP.items():
                g = rs.get(cn)
                if g in _GRADE_RANK:
                    apts[en] = str(g)
    return apts


def _character_evolvable_catalog_ids(context: dict) -> set[str]:
    backend_root = str(Path(__file__).resolve().parents[2])
    by_card, scen = _uaf_evolution_base_index(backend_root)
    result = set(scen)
    identity = context.get("finish_identity")
    if isinstance(identity, dict):
        name = str(identity.get("name") or "").strip()
        if name:
            data_dir = str(Path(backend_root) / "data/cn_uaf_end")
            cids, _ = _uaf_roster_by_name(data_dir).get(name, ([], {}))
            for cid in cids:
                result.update(by_card.get(cid, ()))
    return result


def policy_from_run(run_root):
    root = Path(run_root)
    path = root / "goal.json"
    goal = json.loads(path.read_text(encoding="utf-8-sig")) if path.is_file() else {}
    timing = deepcopy(goal.get("skill_timing", {}))
    prog_path = root / "progress.json"
    scenario = None
    if prog_path.is_file():
        try:
            scenario = json.loads(prog_path.read_text(encoding="utf-8-sig")).get("scenario_id")
        except (OSError, ValueError, TypeError):
            scenario = None
    if scenario == "uaf" and isinstance(timing.get("arc_policy"), dict):
        ap = timing["arc_policy"]
        ft = ap.get("final_target") or {}
        has_target = isinstance(ft, dict) and any(v not in (None, "", "any", "unknown") for v in ft.values())
        ladder = ap.get("ladder")
        if not has_target and (ladder is None or (isinstance(ladder, dict) and "groundwork_gate" not in ladder)):
            ap["ladder"] = {**(ladder if isinstance(ladder, dict) else {}), "groundwork_gate": {"enabled": False}}
    return policy_from_timing(timing)


def target_context(context, policy):
    list_only = policy.get("list_only") is True if isinstance(policy, dict) else False
    policy = normalize_arc_policy(policy)
    if list_only:
        policy["list_only"] = True
    result = deepcopy(context)
    if not policy["enabled"]:
        return result
    target = policy["final_target"]
    if policy["auto_cm"] or policy["mode"] == "tiered_ladder":
        target, _ = _compiler().resolve_cm_target(target, policy["preset_id"])
    result.update(arc_policy=policy, final_target=target,
        current_race_profile=deepcopy(context.get("current_race_profile", context.get("race_profile", {}))),
        race_profile={"distance_type": "any", "style": "any", **target},
        target_mode="race", larc_skill_purpose="arc_target")
    result.setdefault("policy", {}).update(require_condition_match=False)
    result["policy"].setdefault("allow_gold_without_lower", True)
    # Terminal harvest filters must never overwrite the final race purpose.
    result["policy"].pop("harvest_only", None)
    return result


def read_current_stats(run_root, progress, *snapshots, terminal=False):
    """Use turn history only before the final race and its stat rewards."""
    merge = _compiler().merge_current_stats
    if terminal:
        return merge(*snapshots)
    stats = merge(progress.get("current_stats"), *snapshots)
    if len(stats) == 5 or type(progress.get("next_turn")) is not int:
        return stats
    turn = progress["next_turn"]
    available = {}
    for path in sorted(Path(run_root).glob("autonomous_*/summary.json"), reverse=True):
        try:
            summary = json.loads(path.read_text(encoding="utf-8-sig"))
            if (summary.get("run_session_id") != progress.get("run_session_id")
                    or summary.get("device") != progress.get("device")
                    or summary.get("final_progress", {}).get("next_turn") not in {turn, turn - 1}):
                continue
            for row in reversed(summary.get("turns", [])):
                index = row.get("turn_index")
                if index in {turn, turn - 1} and index not in available:
                    observation = merge(row.get("before", {}).get("current_stats"),
                                        row.get("after", {}).get("current_stats"), row.get("current_stats"))
                    if observation:
                        available[index] = observation
        except (OSError, ValueError, AttributeError, TypeError):
            continue
        if turn in available:
            break
    return merge(available.get(turn - 1), available.get(turn), stats)


def load_knowledge(planner_catalog):
    """Load U3 without replacing D1's core or scripts packages."""
    u3_root = Path(__file__).resolve().parents[2]
    uaf = scenario_skill_catalog(u3_root, "uaf")
    catalog_dir = (uaf if planner_catalog and Path(planner_catalog).resolve() == uaf / "cn_skill_planner_catalog.json"
                   else scenario_skill_catalog(u3_root, "larc"))
    def module(name, path):
        spec = importlib.util.spec_from_file_location(name, path)
        result = importlib.util.module_from_spec(spec)
        return spec, result
    spec, conditions = module("_arc_u3_conditions", u3_root / "core/skill_conditions.py")
    spec.loader.exec_module(conditions)
    spec, knowledge = module("_arc_u3_knowledge", u3_root / "core/skill_knowledge.py")
    def private_import(name, globals=None, locals=None, fromlist=(), level=0):
        if name == "core.skill_conditions" and level == 0:
            return conditions
        return builtins.__import__(name, globals, locals, fromlist, level)
    knowledge.__dict__["__builtins__"] = {**vars(builtins), "__import__": private_import}
    spec.loader.exec_module(knowledge)
    library = knowledge.SkillKnowledgeLibrary.load(catalog_dir / "cn_skill_master.json")
    library.arc_race_inputs = knowledge.race_inputs
    library.arc_evaluate_condition = conditions.evaluate_condition
    return library


def stage_skill_preference(profile, inventory, catalog, *, context, year, knowledge=None):
    configured = context.get("arc_policy") or {}
    policy = list_only_policy(configured, year=year, terminal=bool(context.get("terminal_build")))
    if not policy["enabled"]:
        blocked = deepcopy(profile)
        ids = dict.fromkeys(inventory.get("allowed_action_ids", []))
        ids.update(dict.fromkeys(row["skill_id"] for row in inventory.get("candidates", []) if row.get("skill_id")))
        blocked["rules"] = [{"selector": {"kind": "skill_id", "value": sid}, "mode": "avoid",
                             "priority": 100, "weight": 0.} for sid in ids]
        return blocked, {"enabled": True, "list_only": True, "eligible_skill_ids": [],
                         "listed_skill_ids": [], "skip_reason": policy["skip_reason"]}
    if knowledge is None:
        knowledge = load_knowledge(context.get("planner_catalog"))
    planner_policy = dict(context.get("policy") or {})
    if context.get("terminal_build") and policy.get("spend_down"):
        if context.get("uaf_regular") is True:
            planner_policy["filter_marginal_ranks"] = True
        apts = _resolve_finish_aptitudes(context)
        if apts:
            planner_policy.setdefault("finish_aptitudes", apts)
        evo_ids = _character_evolvable_catalog_ids(context)
        if evo_ids:
            planner_policy.setdefault("evolvable_priority_ids", sorted(evo_ids))
    return _tiered_compiler().compile_tiered_skill_profile(
        profile, inventory, catalog, policy=policy, current_stats=context.get("current_stats"),
        year=year, terminal=bool(context.get("terminal_build")),
        current_race_profile=context.get("current_race_profile"),
        planner_policy=planner_policy, knowledge=knowledge, cm_module=_compiler())


def validate_target_plan(actions, diagnostic, *, remaining_skill_points=None):
    if not diagnostic.get("enabled"):
        return
    selected = set(actions)
    if diagnostic.get("list_only"):
        allowed=set(diagnostic["listed_skill_ids"])
        if diagnostic.get("terminal_build") and diagnostic.get("spend_down"):
            allowed.update(diagnostic.get("spend_down_skill_ids", ()))
        if not selected <= allowed:
            raise ValueError("arc_target_plan_outside_user_list")
    if not selected <= set(diagnostic["eligible_skill_ids"]):
        raise ValueError("arc_target_plan_outside_qualified_inventory")
    if (selected and remaining_skill_points is not None
            and remaining_skill_points < diagnostic.get("reserve_skill_pt", 0)):
        raise ValueError("arc_target_plan_spends_reserved_points")
    for sid, bundle in diagnostic.get("groundwork_bundles", {}).items():
        if sid in selected and not set(bundle["required_skill_ids"]) <= selected:
            raise ValueError("arc_target_groundwork_sources_missing")


def _safe_json(path):
    try:
        return json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError, TypeError):
        return None


def _spent_from_worker(path):
    data = _safe_json(path)
    if not isinstance(data, dict):
        return 0
    if data.get("ok") is not True or data.get("stage") != "complete":
        return 0
    if data.get("reason") in {"no_suitable_skills", "no_purchase_return_verified"}:
        return 0
    if "selected_action_ids" in data and not data["selected_action_ids"]:
        return 0
    before = (data.get("before") or {}).get("current_skill_points")
    rem = data.get("remaining_skill_points")
    after = rem if type(rem) is int else (data.get("after") or {}).get("current_skill_points")
    if type(before) is int and type(after) is int and 0 <= after < before:
        return before - after
    return 0


def summarize_run_skill_pt(run_root, *, current_pt=None) -> dict:
    """Read-only per-stage Skill Pt spent/earned ledger for a run directory."""
    root = Path(run_root)

    def _norm_key(raw_path):
        p = Path(raw_path)
        if not p.is_absolute():
            p = root / p
        try:
            return str(p.resolve()), p
        except OSError:
            return str(p), p

    mid = 0
    support_ledger = _safe_json(root / "session/larc_support_skill_startup.json")
    seen_mid = set()
    has_history = False
    if isinstance(support_ledger, dict):
        history = support_ledger.get("purchase_history")
        if isinstance(history, list) and history:
            has_history = True
            for row in history:
                if not isinstance(row, dict):
                    continue
                raw_w = row.get("worker_report_path")
                if raw_w:
                    key, _ = _norm_key(raw_w)
                    if key in seen_mid:
                        continue
                    seen_mid.add(key)
                spent = row.get("spent_pt")
                if type(spent) is int and spent > 0:
                    mid += spent
    if not has_history:
        for wp in sorted(root.glob("**/support_skills_*/worker/worker_report.json")):
            key, p = _norm_key(wp)
            if key in seen_mid:
                continue
            seen_mid.add(key)
            mid += _spent_from_worker(p)

    arc_ledger = _safe_json(root / "session/larc_arc_skills.json")
    classic_arc = 0
    senior_arc = 0
    seen_arc = set()
    stages = arc_ledger.get("stages") if isinstance(arc_ledger, dict) else None
    if isinstance(stages, dict):
        for stage_key, bucket in (("2", "classic"), ("3", "senior")):
            st = stages.get(stage_key)
            if not isinstance(st, dict):
                continue
            for raw_batch in st.get("batches") or []:
                if not isinstance(raw_batch, (str, Path)):
                    continue
                key, p = _norm_key(raw_batch)
                if key in seen_arc:
                    continue
                seen_arc.add(key)
                spent = _spent_from_worker(p)
                if bucket == "classic":
                    classic_arc += spent
                else:
                    senior_arc += spent

    terminal = 0
    term_state = _safe_json(root / "session/terminal_skills.json") or _safe_json(root / "session/larc_terminal_skills.json")
    term_report = None
    if isinstance(term_state, dict) and term_state.get("report_path"):
        _, rp = _norm_key(term_state["report_path"])
        term_report = _safe_json(rp)
    seen_term = set()
    if isinstance(term_report, dict):
        for raw_batch in term_report.get("batches") or []:
            if not isinstance(raw_batch, (str, Path)):
                continue
            key, p = _norm_key(raw_batch)
            if key in seen_term:
                continue
            seen_term.add(key)
            terminal += _spent_from_worker(p)

    resolved_current_pt = current_pt if (type(current_pt) is int and current_pt >= 0) else None
    if resolved_current_pt is None and isinstance(term_report, dict):
        rem = term_report.get("remaining_skill_points")
        if type(rem) is int and rem >= 0:
            resolved_current_pt = rem
    if resolved_current_pt is None and isinstance(stages, dict):
        for stage_key in sorted(stages.keys(), reverse=True):
            st = stages.get(stage_key)
            if isinstance(st, dict):
                rem = st.get("remaining_skill_points")
                if type(rem) is int and rem >= 0:
                    resolved_current_pt = rem
                    break
    if resolved_current_pt is None and isinstance(support_ledger, dict):
        rem = support_ledger.get("last_checked_pt")
        if type(rem) is int and rem >= 0:
            resolved_current_pt = rem

    spent_total = mid + classic_arc + senior_arc + terminal
    return {
        "schema_version": "uma.run_skill_pt_ledger.v1",
        "mid": mid,
        "classic_arc": classic_arc,
        "senior_arc": senior_arc,
        "terminal": terminal,
        "spent_pt_total": spent_total,
        "current_pt": resolved_current_pt,
        "earned_pt_total": (spent_total + resolved_current_pt) if resolved_current_pt is not None else None,
    }
