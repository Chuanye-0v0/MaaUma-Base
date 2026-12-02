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
    runtime = getattr(ctx, 'continuation_runtime', None)
    due = getattr(runtime, 'sieve_checkpoint_due', None)
    return due(checkpoint) if callable(due) else None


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
    checkpoint = evidence['checkpoint']
    result = ctx.continuation_runtime.before_ss_sieve(checkpoint, evidence)
    summary.setdefault('ss_sieve_checks', []).append({'evidence': evidence, **result})
    if result.get('stop_reason') and isinstance(result.get('ss_sieve'), dict):
        summary['ss_sieve'] = result['ss_sieve']
    return result.get('stop_reason')


def _ss_sieve_before_debut(hooks, ctx, race_context, summary):
    if (hooks._ss_sieve_config(ctx, 'pre_debut_end') is None or race_context.get('status') != 'verified'
            or race_context.get('target_id') != 'participate_in_debut_race'):
        return None
    period = race_context['period']
    source = race_context['source']
    if (period.get('status') != 'verified' or (period.get('value') or {}).get('pre_debut') is not True
            or not source.get('absolute_path') or not source.get('sha256')
            or period.get('source_frame_sha256') != source['sha256']):
        return None
    from core.auto_trainer.larc_ss_sieve import checkpoint_evidence
    evidence = checkpoint_evidence(ctx, 'pre_debut_end', page_kind='race_day',
        path=source['absolute_path'], sha256=source['sha256'], period=period)
    evidence['target_id'] = race_context['target_id']
    return hooks._ss_sieve_dispatch(ctx, evidence, summary)


def _ss_sieve_year1_home(hooks, ctx, source, provider):
    period = provider.get('larc_period') or {}
    date = period.get('value') or {}
    binding = provider.get('source') or {}
    state = provider.get('state_context') or {}
    if (provider.get('valid_for_training') is not True or period.get('status') != 'verified'
            or (date.get('year_index'), date.get('month'), date.get('half')) != (2, 1, 'first')
            or state.get('turn') != ctx.progress['next_turn'] or not binding.get('path')
            or (state.get('scenario_state') or {}).get('scenario') != 'larc'
            or hooks.Path(binding['path']).resolve() != hooks.Path(source).resolve() or not binding.get('sha256')
            or period.get('source_frame_sha256') != binding['sha256']):
        return None
    from core.auto_trainer.larc_ss_sieve import checkpoint_evidence
    return checkpoint_evidence(ctx, 'year1_end', page_kind='training_home', path=source,
        sha256=binding['sha256'], period=period)


def _record_missed_sieve_checkpoints(hooks, ctx, source, provider, summary):
    # The caller already verified this ordinary home and its game date.
    period = provider['larc_period']
    date = period['value']
    year = date.get('year_index')
    if type(year) is not int or not date.get('month'):
        return
    missed = [('pre_debut_end', 'debut_boundary_not_observed')]
    if year > 2 or year == 2 and (date.get('month'), date.get('half')) != (1, 'first'):
        missed.append(('year1_end', 'year1_boundary_not_observed'))
    for checkpoint, reason in missed:
        if hooks._ss_sieve_config(ctx, checkpoint) is not None:
            from core.auto_trainer.larc_ss_sieve import checkpoint_evidence
            hooks._ss_sieve_dispatch(ctx, checkpoint_evidence(ctx, checkpoint, page_kind='training_home',
                path=source, sha256=provider['source']['sha256'], period=period, unavailable=reason), summary)


def _ss_sieve_from_capture(hooks, ctx, args, capture, config, evidence, summary):
    from core.auto_trainer.capture_adapter import load_capture_group_raws
    from core.auto_trainer.larc_ss_sieve import decide, read_ready_count
    try:
        raw = load_capture_group_raws(manifest_path=hooks.Path(capture['manifest_path']),
            execution_root=hooks.Path(capture['output_root']), actual_group_id=args.actual_group_id,
            formal_capture=True)['wisdom']
        count, binding = read_ready_count(raw, run_id=ctx.run_id, turn=evidence['turn'])
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        count, binding = None, None
    evidence = {**evidence, 'ready_count': count, 'ready_source': binding}
    if decide(checkpoint='year1_end', full5_ss=evidence['full5_ss'], ready_count=count,
              config=config)['decision'] == 'screen_out':
        return evidence  # The ordinary owner verifies a fresh home before requesting restart.
    hooks._ss_sieve_dispatch(ctx, evidence, summary)
    return None


def _ss_sieve_return_home(hooks, ctx, turn_root, old_evidence, summary, save_summary):
    # This pipeline outcome is explicitly pre-action. Release only its intent.
    ctx.pending.unlink(missing_ok=True)
    source, reason = hooks._route_to_menu(ctx, turn_root / 'ss_sieve_return_home', summary, save_summary)
    if source is None:
        return source, reason
    provider = hooks.provide_main_menu_state(source, turn_root / 'ss_sieve_home.json',
        turn_index=old_evidence['turn'], scenario='larc')
    evidence = hooks._ss_sieve_year1_home(ctx, source, provider)
    if (evidence is None or evidence['turn'] != old_evidence['turn']
            or evidence['full5_ss'] != old_evidence['full5_ss']):
        evidence = {**old_evidence, 'full5_ss': None, 'ready_count': None, 'ready_source': None,
                    'evidence_reason': 'sieve_return_home_unverified'}
    else:
        evidence.update(ready_count=old_evidence['ready_count'], ready_source=old_evidence['ready_source'])
    stop = hooks._ss_sieve_dispatch(ctx, evidence, summary)
    if stop:
        summary.update(status='continuation_checkpoint', stop_reason=stop)
        return None, stop
    return source, reason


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
    from desktop.notifications import send_event
    value = payload.get('current_date') or {}
    grade = {1: '初级', 2: '经典', 3: '高级'}.get(value.get('year_index'))
    half = {'first': '上半月', 'second': '下半月'}.get(value.get('half'))
    label = (f"{grade}年{value['month']}月{half}" if grade and half and value.get('month') else '指定节点')
    return send_event(event_id='manual_takeover', title='MaaUma 需要人工处理',
        content=f'已到育成停点（{label}），请查看面板并确认安全暂停后接管。',
        dedupe_key=f"career:{payload['run_session_id']}:{payload['pause_id']}:manual")
