"""Continuation checkpoints, SS sieve dispatch, and manual handoff notifications.

Functions with a hooks argument resolve dependencies through the calling
runner, preserving its patchable public and private attributes.
"""
from __future__ import annotations


def _cut_screening(ctx):
    hook = getattr(ctx, 'cut_farming_hook', None)
    return hook is not None and not getattr(hook, 'continuation_flow', False)


def _continuation_enabled(ctx):
    hook = getattr(ctx, 'cut_farming_hook', None)
    return hook is not None and bool(getattr(hook, 'continuation_flow', False))


def _ss_sieve_config(ctx, checkpoint):
    return None


def _attach_continuation_runtime(ctx, args):
    session = ctx.root / 'session'
    if not ((session / 'larc_continuation_options.json').is_file()
            or (session / 'career_workflow_context.json').is_file()):
        return
    from scripts.larc_continuation_runtime import load_runtime, acknowledge_pending
    if getattr(args, '_continuation_user_continue', False):
        acknowledge_pending(ctx.root)
    from scripts.larc_continuation_collect import send_notice
    ctx.continuation_runtime = load_runtime(ctx, notify=lambda node, entry: send_notice(ctx, node, entry))


def _ss_sieve_dispatch(ctx, evidence, summary):
    return None


def _ss_sieve_before_debut(hooks, ctx, race_context, summary):
    return None


def _ss_sieve_year1_home(hooks, ctx, source, provider):
    return None


def _record_missed_sieve_checkpoints(hooks, ctx, source, provider, summary):
    return None


def _ss_sieve_from_capture(hooks, ctx, args, capture, config, evidence, summary):
    return None


def _ss_sieve_return_home(hooks, ctx, turn_root, old_evidence, summary, save_summary):
    return None, None


def _manual_home_checkpoint(hooks, ctx, provider):
    """Use the current provider's game calendar, never the script turn count."""
    if not hooks._cut_screening(ctx):
        from core.auto_trainer.larc_manual_handoff import checkpoint
        checkpoint(ctx, period=provider.get('larc_period'), source=provider.get('source'))


def _manual_race_checkpoint(hooks, ctx, context, report):
    if hooks._cut_screening(ctx):
        return context
    from core.auto_trainer.larc_manual_handoff import snapshot, checkpoint
    config = snapshot(ctx.root)['config']
    configured = config['first_arc'] or config['final_arc'] or any(
        row.get('enabled', True) for row in config.get('dates', []))
    if not context and (ctx.allow_adaptations or configured):
        rows = report.get('step_reports') or []
        if rows:
            row = rows[-1]; result = row.get('result', {})
            context = hooks.read_larc_race_day_context(row.get('screenshot_path', ''),
                source_sha256=result.get('frame_safety', {}).get('source_image_sha256'),
                visible_text=result.get('decision', {}).get('evidence', {}).get('screen_text', {}).get('normalized_text', ''))
    checkpoint(ctx, context)
    return context


def _notify_manual_handoff(payload):
    from core.career_runtime.notices import send_handoff
    return send_handoff(payload.get('current_date') or {},
        f"career:{payload['run_session_id']}:{payload['pause_id']}:manual")
