"""Migrate shared V2 builds to independent scenario/purpose plans, without running them."""
from copy import deepcopy
from .recipes import (
    BUILTIN_MODE_IDS, BUILTIN_MODE_NAMES, CAREER_PURPOSES, PARENT_MODE, _MIGRATION_PRIORITY,
    default_mode_settings, scenario_id,
)

ORDINARY = "direct_career"
TYPED_BACKUP = "career-workflow-library-v2.before-typed.json"


def purpose_id(build):
    purpose = build.get("purpose_id")
    if purpose not in BUILTIN_MODE_IDS:
        raise ValueError("培养方案用途不受支持。")
    return purpose


def scope(build):
    return scenario_id(build), purpose_id(build)


def unused_name(name, used):
    existing = {item.strip().casefold() for item in used}
    trial = name.strip()
    n = 2
    while trial.casefold() in existing:
        trial = f"{name.strip()} {n}"
        n += 1
    return trial


def without_payment(plan):
    result = deepcopy(plan)
    sources = result.get("reroll_sources") or {}
    result.update(tp_budget=0, jewel_budget=0,
                  reroll_sources={"free": sources.get("free", True) is True, "tp": False, "jewel": False})
    return result


def _different(value, default):
    """A partial default settings object from a template is not evidence of use."""
    if isinstance(value, dict):
        if not isinstance(default, dict):
            return bool(value)
        return any(_different(v, default[k]) if k in default else v not in (None, {}, [], False)
                   for k, v in value.items())
    return value != default


def _new_id(stem, used):
    ident = stem
    index = 2
    while ident in used:
        ident = f"{stem}_{index}"
        index += 1
    used.add(ident)
    return ident


def _factor(value):
    plan = value.get("factor_plan") if isinstance(value, dict) else None
    return plan if isinstance(plan, dict) and plan.get("factor_profile") else None


def detach_recipe_plans(build):
    """Old shared options and grow overrides cannot authorize a new payment."""
    recipe = build.get("recipe") or {}
    containers = [recipe, recipe.get("extra_options")]
    for key, setting in (build.get("mode_settings") or {}).items():
        if isinstance(setting, dict):
            containers.append(setting.get("grow_overrides"))
            if key != PARENT_MODE and key in BUILTIN_MODE_NAMES:
                containers.append(setting)
    plans = []
    for container in containers:
        if not isinstance(container, dict):
            continue
        plan = _factor(container)
        if plan and not any(plan["factor_profile"] == old["factor_profile"] for old in plans):
            plans.append(plan)
        container.pop("factor_plan", None)
    return plans


def _legacy_purposes(build, selected, sources, defaults):
    configured = build.get("mode_settings") or {}
    used = {key for key in BUILTIN_MODE_IDS if key in configured and _different(configured[key], defaults[key])}
    origins = set()
    available = set()
    for origin in sources:
        purpose, _, pid = origin.partition("/")
        # The old setup wizard made one placeholder in every mode. Likewise,
        # two cycle templates reused the same legacy career slot.
        if purpose in defaults:
            available.add(purpose)
            if pid != "default" and not pid.startswith("legacy-"):
                origins.add(purpose)
    preferred = [selected, build.get("last_used_mode_id"), build.get("selected_mode_id")]
    preferred = [p for p in preferred if p in BUILTIN_MODE_IDS]
    priority = [p for p in _MIGRATION_PRIORITY if p in origins]
    if not priority and not preferred:
        # A default profile that belonged exclusively to one advanced mode
        # must not silently reappear as an ordinary public career.
        priority = [p for p in _MIGRATION_PRIORITY if p in (available or used)]
    primary = next(iter(preferred + priority), ORDINARY)
    modes = used | origins | set(preferred)
    return [primary] + [p for p in BUILTIN_MODE_IDS if p in modes and p != primary]


def _copy_for(build, purpose, ident):
    result = deepcopy(build)
    result.update(id=ident, purpose_id=purpose, scenario_id=scenario_id(build))
    return result


def needs_migration(value):
    return isinstance(value, dict) and isinstance(value.get("builds"), list) and any(
        isinstance(item, dict) and "purpose_id" not in item for item in value["builds"])


def migrate_shared_builds(value):
    """Return a read-only projection. Stable ids keep migrating twice a no-op."""
    if not needs_migration(value):
        return value
    result = deepcopy(value)
    builds = result["builds"]
    if any(not isinstance(b, dict) or not isinstance(b.get("id"), str) or not isinstance(b.get("name"), str)
           or not isinstance(b.get("recipe", {}), (dict, type(None)))
           or not isinstance(b.get("mode_settings", {}), (dict, type(None))) for b in builds):
        raise ValueError("培养方案条目需要标识、名称和有效的配置对象。")
    defaults = default_mode_settings()
    used_ids = {b["id"] for b in builds}
    selected = result.get("selected_build_id") or builds[0]["id"]
    meta = result.setdefault("migration_meta", {})
    if not isinstance(meta, dict) or not isinstance(meta.get("source_map", {}), dict):
        raise ValueError("培养方案迁移记录无效。")
    source_map = meta.get("source_map") or {}
    names = {}
    for build in builds:
        if "purpose_id" in build:
            names.setdefault(scope(build), []).append(build["name"])
    new = []
    for build in builds:
        if "purpose_id" in build:
            new.append(build)
            continue
        bid = build["id"]
        sources = [k for k, v in source_map.items() if v == bid and isinstance(k, str)]
        slots = build.get("legacy_slots")
        origins = sources or list(slots if isinstance(slots, dict) else {})
        selected_mode = result.get("selected_mode_id") if bid == selected else None
        modes = _legacy_purposes(build, selected_mode, origins, defaults)
        displaced = detach_recipe_plans(build)
        existing = _factor((build.get("mode_settings") or {}).get(PARENT_MODE))
        if existing:
            displaced = [p for p in displaced if p["factor_profile"] != existing["factor_profile"]]
        copies = {}
        for i, mode in enumerate(modes):
            ident = bid if i == 0 else _new_id(f"{bid}__{mode}", used_ids)
            row = _copy_for(build, mode, ident)
            copies[mode] = row
        extra = []
        for plan in displaced:
            # A separate explicit parent selection retains its own budget;
            # former general-purpose spending is never inherited as paid.
            row = _copy_for(build, PARENT_MODE, _new_id(f"{bid}__legacy_parent", used_ids))
            row["name"] = f"{build['name']} · 种马（旧重抽）"
            row["mode_settings"] = {PARENT_MODE: {"factor_plan": without_payment(plan)}}
            extra.append(row)
        for origin in sources:
            mode = origin.partition("/")[0]
            if mode in copies:
                source_map[origin] = copies[mode]["id"]
        for row in (*copies.values(), *extra):
            used = names.setdefault(scope(row), [])
            row["name"] = unused_name(row["name"], used)
            used.append(row["name"])
            new.append(row)
    result["builds"] = new
    meta["typed_plans"] = True
    return result


def import_plan(build):
    """Prepare one imported plan. Importing content never copies a paid authorization."""
    settings = build.get("mode_settings") or {}
    if not isinstance(settings, dict):
        raise ValueError("培养方案 mode_settings 应为对象。")
    direct = _factor(build.get("recipe"))
    detach_recipe_plans(build)
    parent = _factor(settings.get(PARENT_MODE))
    mode = build.setdefault("purpose_id", PARENT_MODE if parent or direct else ORDINARY)
    purpose_id(build)
    selected = deepcopy(settings.get(mode) or default_mode_settings()[mode])
    if mode == PARENT_MODE and (parent or direct):
        selected["factor_plan"] = without_payment(parent or direct)
        selected["factor_plan"].update(rerolls=0, reroll_sources={"free": False, "tp": False, "jewel": False})
    build["mode_settings"] = {mode: selected}
    return build


def preserve_hidden(candidate, existing):
    """An editor without the extension may not see all records in the prior library."""
    if not existing or not isinstance(candidate, dict) or not isinstance(candidate.get("builds"), list):
        return candidate
    from core.career_access import advanced_available
    if advanced_available():
        return candidate
    result = deepcopy(candidate)
    for field in ("builds", "custom_modes"):
        hidden = {b["id"]: b for b in existing.get(field, [])
                  if field == "custom_modes" or b.get("purpose_id") not in CAREER_PURPOSES}
        if not hidden:
            continue
        rows = result.setdefault(field, [])
        for i, row in enumerate(rows):
            if isinstance(row, dict) and row.get("id") in hidden:
                prior = hidden.pop(row["id"])
                if field == "builds" and row.get("purpose_id") != prior.get("purpose_id"):
                    raise ValueError("请另存为新方案，已有内部方案不能改作其他用途。")
                rows[i] = deepcopy(prior)
        rows.extend(deepcopy(list(hidden.values())))
    return result
