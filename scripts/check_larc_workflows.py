"""Run with the packaged Python from an isolated L'Arc candidate that includes the skill data."""
import sys
from pathlib import Path

if __name__ == "__main__":
    backend = Path(sys.argv[1]).resolve(strict=True)
    if not (backend/"data/skills/cn_larc_end/cn_skill_master.json").is_file():
        raise SystemExit("Provide the candidate backend with the distribution's skill data.")
    sys.path.insert(0, str(backend))
    from core import career_workflow, career_workflow_library_v2
    from core.auto_trainer import larc_strategy_extension as extension

    reg = extension.ensure_bootstrapped()
    assert not reg.loaded_packs and not reg.load_errors and len(reg.build_presets) == 11
    modes = {"direct_career", "parent_career"}
    assert set(reg.unlocked_workflow_modes) == modes
    count = 0
    for item in reg.build_presets:
        for mode in reg.unlocked_workflow_modes:
            # A saved plan belongs to just one purpose. Import a fresh copy for each.
            build = career_workflow_library_v2.create_build_from_preset(
                {**item["build"], "purpose_id": mode})
            doc = career_workflow_library_v2.compile_v2_document(build, mode)
            assert doc["purpose_id"] == mode
            result = career_workflow.validate_start_document(doc)
            assert result["ok"], (item["id"], mode, result["errors"])
            for policy in doc["policies"].values():
                plan = policy.get("career_options", {}).get("factor_plan") or {}
                assert plan.get("tp_budget", 0) == plan.get("jewel_budget", 0) == 0
                assert not any(plan.get("reroll_sources", {}).get(k) for k in ("tp", "jewel"))
            assert doc.get("career_batch", {}).get("max_careers", 1) == 1
            count += 1
    assert count == len(modes) * len(reg.build_presets)
    print("PASS", count, "workflows validated without any device")
