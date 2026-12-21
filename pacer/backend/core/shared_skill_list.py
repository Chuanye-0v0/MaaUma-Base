"""Load the D1 list contract by filename, keeping each process's core package intact."""
from functools import lru_cache
from importlib.util import module_from_spec, spec_from_file_location
from pathlib import Path


STAGES = frozenset(("mid", "classic_arc", "senior_arc", "terminal"))


@lru_cache(maxsize=1)
def _contract():
    backend = Path(__file__).resolve().parents[1]
    for root in (backend.parents[1] / "backend", backend / "bridges/skills/backend"):
        path = root / "core/shared_skill_list.py"
        if path.is_file() and path.resolve() != Path(__file__).resolve():
            spec = spec_from_file_location("_maauma_skill_list_contract", path)
            module = module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise ValueError("缺少共享技能清单组件，请更新基础程序。")


def normalize_skill_list(value):
    return _contract().normalize_skill_list(value)


def normalize_bindings(value):
    """Keep complete lists for storage. Missing stages retain their local settings."""
    if not isinstance(value, dict) or set(value) - STAGES:
        raise ValueError("shared_skill_lists_invalid")
    return {stage: normalize_skill_list(snapshot) for stage, snapshot in value.items()}


def selected_skills(snapshot):
    return _contract().resolve_skill_list(snapshot)


def set_skill_bindings(target, options):
    """Copy the selected per-stage snapshots without putting them in the legacy lists."""
    if "shared_skill_lists" in options:
        target["shared_skill_lists"] = normalize_bindings(options["shared_skill_lists"])


def has_mid_plan(options):
    """New cut plans may only use dated lists, with no common positive list."""
    if "mid" in (options.get("shared_skill_lists") or {}):
        return True
    config = options.get("mid_skill_learning")
    if not isinstance(config, dict):
        return False
    race = config.get("before_race")
    return (isinstance(race, dict) and race.get("enabled") is True
            or any(isinstance(row, dict) and row.get("skill_list") is not None
                   for row in config.get("dates") or []))


def cut_mid_key(key, options):
    return (key in {"mid_skill_learning", "early_skill_allowlist"} and has_mid_plan(options)
            and (key == "mid_skill_learning" or "mid" not in (options.get("shared_skill_lists") or {})))


def bind_cut_skills(timing, options):
    """Cut templates may come from another build. Only use the current batch's mid list."""
    timing.pop("shared_skill_lists", None)
    bindings = options.get("shared_skill_lists") or {}
    if "mid" in bindings:
        timing["shared_skill_lists"] = normalize_bindings({"mid": bindings["mid"]})


def bind_career_skills(timing, options):
    """Bind the actual trainee once. Keep reusable card preferences in the editor only."""
    set_skill_bindings(timing, options)
    source = (options.get("arc_policy") or {}).get("evolution_policy")
    if source is not None:
        from core.skill_planner.skill_evolution import freeze_evolution
        card = (options.get("setup") or {}).get("character_id")
        timing.setdefault("arc_policy", {})["evolution_policy"] = freeze_evolution(source, card)


def bind_workflow_skills(goal, options, phase):
    """Apply the frozen policy when a workflow hands a cut run over to a career."""
    bindings = options.get("shared_skill_lists")
    has_mid = has_mid_plan(options)
    evolution = phase == "career" and (options.get("arc_policy") or {}).get("evolution_policy")
    if not bindings and not has_mid and not evolution:
        return
    timing = goal.setdefault("skill_timing", {})
    if phase == "cut":
        bind_cut_skills(timing, options)
    else:
        if "arc_policy" in options and (bindings or has_mid):
            from core.auto_trainer.larc_target_skills import normalize_arc_policy
            timing["arc_policy"] = normalize_arc_policy(options["arc_policy"])
        bind_career_skills(timing, options)
    if has_mid and "mid_skill_learning" in options:
        from core.auto_trainer.larc_support_skill_startup import new_mid_skill_learning
        timing["mid_skill_learning"] = new_mid_skill_learning(options["mid_skill_learning"])
        if "mid" not in (bindings or {}):
            from scripts.larc_panel_setup import parse_early_skill_allowlist
            timing["early_skill_allowlist"] = parse_early_skill_allowlist(options.get("early_skill_allowlist", []))
