"""Settlement for the L'Arc race route."""

from core.auto_trainer.route_handoff import is_route_handoff_result
from scripts.ug_parent_one_turn_pipeline import _atomic_write_json
from scripts.ug_parent_supervised_run import (
    _fan_shortfall_entry_progress,
    _record_race_owner_handoff,
)
from .fan_goal import _record_fan_list_home_observation
from .handoff import HANDOFF_STOPS
from .run_state import RaceRun
from .transitions import _cumulative_clock_usage, _fixed_race_entry_confirmed


def _finish_segment(race: RaceRun):
    output_dir = race.output_dir
    owner_args = race.owner_args
    report = race.report
    run_root = race.run_root
    session = race.session
    steps = race.steps
    report["career_clock_budget"]=race.clock_budget.snapshot()
    report.update(is_valid=race.status != "blocked", stop_reason=race.reason,
                  clock_retries_used=session.clock_retries_used,
                  **_cumulative_clock_usage(steps, race.clock_usage_baseline),
                  performed_steps=sum(row["result"].get("performed") is True for row in steps))
    if race.fan_goal is not None:
        report["fan_shortfall_progress"] = _fan_shortfall_entry_progress(report, allowed_grades=("G1", "G2", "G3"))
    if race.custom_race is not None:
        report["custom_race_outcome"] = (
            "completed" if _fixed_race_entry_confirmed(steps)
            else "skipped_unavailable" if report.get("custom_race_returned_to_home") and race.reason == "ready_main_menu"
            else "stopped"
        )
    if race.reason in HANDOFF_STOPS:
        last = steps[-1]["result"] if steps else {}
        if last.get("reason") == race.reason and is_route_handoff_result(last):
            report.update(status="handoff", handoff_target=last["decision"]["target"])
        try:
            from core.auto_trainer.larc_classic_arc_result import (
                extract_classic_arc_result,
                save_classic_arc_result,
            )

            arc_result = extract_classic_arc_result(report, read_roi=True)
            if arc_result is not None:
                report["classic_arc_result"] = arc_result
                save_classic_arc_result(
                    run_root,
                    race.run_id,
                    arc_result,
                    turn_index=race.turn,
                    report_path=str(output_dir / "report.json"),
                )
        except Exception:
            pass
        handoff_path = output_dir / "owner_handoff.json"
        report["owner_handoff_path"] = str(handoff_path)
        _atomic_write_json(output_dir / "report.json", report)
        try:
            handoff = (_record_fan_list_home_observation(owner_args, report, race.owner, run_root)
                if race.fan_list_resume and report.get("performed_steps") == 0 and race.reason == "ready_main_menu"
                else _record_race_owner_handoff(owner_args, report, race.owner))
            _atomic_write_json(handoff_path, handoff)
        except (ValueError, OSError) as exc:
            report.update(is_valid=False, status="stopped")
            report.pop("handoff_target", None)
            race.reason, race.status = f"race_owner_handoff:{exc}", "blocked"
        else:
            if race.reason in {"goal_achievement_loading", "goal_achievement_result"}:
                session.result_transition_pending = False
            race.save("handed_off", race.reason)
            return race.finish(race.reason, 0)
    race.save(race.status, race.reason)
    return race.finish(race.reason)
