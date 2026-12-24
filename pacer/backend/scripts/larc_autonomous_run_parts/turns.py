"""Resume skill ownership and process successive observed turn attempts."""

from . import home, outing, pipeline, preparation
from .state import TurnAttempt, TurnFlow


def run_turns(career):
    hooks = career.hooks
    ctx, output = career.ctx, career.output
    summary, save_summary = career.summary, career.save_summary
    career.parser = hooks.TrainingParser(use_mimo=False, recognition_mode="lightweight", larc_roster_path=ctx.roster)
    recovered_arc = hooks.resume_arc_skill_learning(ctx, output / "arc_skill_completion_resume")
    if recovered_arc is not None:
        summary.setdefault("prerace_skills", []).append(recovered_arc)
        save_summary()
        if not recovered_arc.get("ok"):
            hooks._stop(summary, recovered_arc.get("reason", recovered_arc.get("status", "arc_skills_stopped")))
            return summary, 2
    # An unsettled purchase remains owned even if a future preset disables
    # learning. Recover it before entering either career or cut navigation.
    completed_skills = hooks.resume_support_skill_completion(ctx, output / "support_skill_completion_resume")
    if completed_skills is not None:
        summary['support_skill_completion_recovery'], career.source, _ = completed_skills
        career.reason = 'ready_main_menu'
        save_summary()
    else:
        career.source, career.reason = hooks._route_to_menu(ctx, output / "entry", summary, save_summary,
                                        observe_only=ctx.expected is not None)
    from core.career_runtime.flow import run_attempts
    run_attempts(career, ready=lambda c: c.source is not None,
                 new_attempt=lambda c: TurnAttempt(c.ctx.progress["next_turn"]),
                 handlers=(process_turn,), stop=TurnFlow.STOP)
    if summary["status"] == "running":
        hooks._stop(summary, career.reason)


def process_turn(career, turn):
    from core.career_runtime.flow import first_result
    return first_result(career, turn, (
        home.read_home, home.screen_home, home.check_home_targets, preparation.prepare_home,
        preparation.run_custom_race, outing.prepare_turn, pipeline.execute_pipeline,
        pipeline.resolve_pipeline,
    ))
