"""Pacer's own end-of-career authorization. Shared D1 definitions, never D1's selected budget."""
from copy import deepcopy
from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


FIELDS = ("factor_profile", "rerolls", "tp_budget", "jewel_budget", "reroll_sources")
_SELECTION_META_FIELDS = ("skill_list_id", "factor_profile_id")


@lru_cache(maxsize=1)
def _validator():
    # The development checkout carries the generated data in the skills bridge.
    # Installed packages also have it under their main backend.
    pacer = Path(__file__).resolve().parents[1]
    roots = (pacer.parents[1] / "backend", pacer / "bridges/skills/backend")
    source = next((base / "core/harvest_presets.py" for base in roots
                   if (base / "core/harvest_presets.py").is_file()), None)
    data = next((base / "data/harvest/catalog.json" for base in roots
                 if (base / "data/harvest/catalog.json").is_file()), None)
    if source is None or data is None:
        raise ValueError("缺少因子方案组件或因子目录，请更新程序。")
    spec = spec_from_file_location("_pacer_factor_presets", source)
    api = module_from_spec(spec)
    spec.loader.exec_module(api)
    return api.validate_snapshot, api.catalog(data)


def normalize_factor_plan(value):
    if value is None or value == {}:
        return None
    if not isinstance(value, dict) or (set(value) - set(FIELDS) - set(_SELECTION_META_FIELDS)):
        raise ValueError("factor_plan_invalid")
    if value.get("factor_profile") in (None, {}):
        return None
    clean = {k: v for k, v in value.items() if k in FIELDS}
    validate, library = _validator()
    preset = validate({"version": 1, "skill_list": None, "rerolls": 0,
                       "tp_budget": 0, "jewel_budget": 0, **deepcopy(clean)}, library)
    return {k: preset[k] for k in FIELDS if k in preset}


def copy_factor_plan(target, options):
    """An omitted switch on a legacy setup is not a new payment authorization."""
    plan = normalize_factor_plan(options.get("factor_plan"))
    if plan is not None:
        if options.get("terminal_skills") is not True:
            plan.update(rerolls=0, tp_budget=0, jewel_budget=0)
            if "reroll_sources" in plan:
                plan["reroll_sources"] = dict(free=False, tp=False, jewel=False)
        target["factor_plan"] = plan
    else:
        target.pop("factor_plan", None)


def automatic_factor_plan(options):
    if options.get("terminal_skills") is not True:
        return None
    return normalize_factor_plan(options.get("factor_plan"))
