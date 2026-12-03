"""Run a bounded race segment and dispatch its checkpoint and execution stages."""

from pathlib import Path
from .policy import _configure_race_policy
from .resume import _read_checkpoint, _resume_checkpoint
from .run_state import RaceRun
from .settlement import _finish_segment
from .startup import _connect_executor, _enter_race, _open_run, _start_segment
from .steps import _execute_race_step, _initialize_step_budget, _observe_step_result


def run_larc_race_route(*, run_root: Path, output_dir: Path, adb_port: int,
                        max_steps: int = 24, resume: bool = False, fan_goal=None,
                        incomplete_first_arc_turn=None, resume_after_adaptation=None,
                        optional_upgrade_readiness_report=None, new_exchange_after_race=False,
                        safety_analyzer=None,debut_clock_retry=None,first_win_rescue=False,live_source=None,
                        custom_race: dict | None = None):
    from contextlib import ExitStack
    with ExitStack() as resources:
        return _run_larc_race_route(run_root=run_root, output_dir=output_dir, adb_port=adb_port,
            max_steps=max_steps, resume=resume, fan_goal=fan_goal,
            incomplete_first_arc_turn=incomplete_first_arc_turn, resume_after_adaptation=resume_after_adaptation,
            optional_upgrade_readiness_report=optional_upgrade_readiness_report,
            new_exchange_after_race=new_exchange_after_race, resources=resources,
            safety_analyzer=safety_analyzer,debut_clock_retry=debut_clock_retry,
            first_win_rescue=first_win_rescue, live_source=live_source,
            custom_race=custom_race)


def _run_larc_race_route(*, run_root: Path, output_dir: Path, adb_port: int,
                        max_steps: int, resume: bool, fan_goal,
                        incomplete_first_arc_turn, resume_after_adaptation,
                        optional_upgrade_readiness_report, new_exchange_after_race, resources,
                        safety_analyzer=None,debut_clock_retry=None,first_win_rescue=False,live_source=None,
                        custom_race: dict | None = None):
    race = RaceRun(
        run_root=run_root, output_dir=output_dir, adb_port=adb_port, max_steps=max_steps,
        resume=resume, fan_goal=fan_goal, incomplete_first_arc_turn=incomplete_first_arc_turn,
        resume_after_adaptation=resume_after_adaptation,
        optional_upgrade_readiness_report=optional_upgrade_readiness_report,
        new_exchange_after_race=new_exchange_after_race, resources=resources,
        safety_analyzer=safety_analyzer, debut_clock_retry=debut_clock_retry,
        first_win_rescue=first_win_rescue, live_source=live_source, custom_race=custom_race,
    )
    _open_run(race)
    result = _read_checkpoint(race)
    if result is not None:
        return result
    result = _resume_checkpoint(race) if race.saved else _enter_race(race)
    if result is not None:
        return result
    _start_segment(race)
    _connect_executor(race)
    result = _configure_race_policy(race)
    if result is not None:
        return result
    _initialize_step_budget(race)
    while race.iteration < max_steps * (1 + race.session.clock_retries_used - race.initial_retries):
        if not _execute_race_step(race) or not _observe_step_result(race):
            break
    return _finish_segment(race)
