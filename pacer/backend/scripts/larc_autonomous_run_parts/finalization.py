"""Persist diagnostics, release probes, and finalize the run summary."""


def finish(hooks, args, ctx, output, summary, save_summary, stop_frames):
    # Freeze the already observed frame before closing probes/journals.
    # Submission never captures the user's later game state.
    stopped_frame = stop_frames.freeze() if stop_frames is not None else None
    if stop_frames is not None:
        stop_frames.close()
    probe = getattr(ctx, "transition_probe", None)
    if probe is not None:
        probe.close()
    journal = getattr(ctx, "passive_events", None)
    if journal is not None:
        journal.close()
        hooks._drain_passive_events(ctx, summary)
    # Keep the failed reader's bound frame before disposable images go.
    # Reporting never alters this segment's stop/resume/abandon decision.
    if (args.execute and getattr(ctx, 'cut_farming_hook', None) is None
            and summary.get('stop_reason') != 'ss_sieve_confirmed_failure'
            and not (summary.get('stop_reason') == 'continuation_gate_failed'
                     and (ctx.root / 'session/ace_continuation_failure.json').is_file())):
        summary['stop_diagnostic']={'status':'unavailable','run_id':ctx.run_id,
            'segment_id':output.name,'reason':summary.get('stop_reason'),
            'stop_recorded_at':hooks.datetime.now(hooks.timezone.utc).isoformat()}
        try:
            from core.auto_trainer.cut_stop_diagnostic import save_ordinary_stop_diagnostic
            from core.auto_trainer.recognition_failure_archive import archive_abnormal_stop
            summary['stop_diagnostic']=save_ordinary_stop_diagnostic(ctx.root,ctx.port,summary,
                last_game_frame=stopped_frame or getattr(ctx,'last_game_frame',None),
                capture_failure=summary.get('capture_failure')or getattr(ctx,'capture_failure',None))
            if summary['stop_diagnostic'].get('status')in {'ready','unavailable'}:
                summary['abnormal_stop_archive']=archive_abnormal_stop(ctx.root,
                    {'status':'route_failed','stop':{'reason':summary.get('stop_reason'),'run_id':ctx.run_id}},summary=summary)
        except Exception as error:
            summary['stop_diagnostic'].update(status='unavailable',error=type(error).__name__,
                capture_error_reason='diagnostic_save_failed')
    try:
        from core.auto_trainer.recognition_failure_archive import archive_segment_failure, complete_run_feedback
        summary['final_progress'] = hooks.deepcopy(ctx.progress)
        summary['recognition_failure_archive'] = archive_segment_failure(ctx.root, summary)
        if (summary.get('status') == 'completed' and summary.get('career_complete') is True
                and summary.get('completion_scope') == 'normal_settlement'):
            complete_run_feedback(ctx.root, 'completed')
        elif summary.get('stopped_by_control') is True:
            complete_run_feedback(ctx.root, 'operator_stop')
    except Exception as error:
        summary['recognition_failure_archive'] = {'status': 'archive_unavailable', 'error': type(error).__name__}
    if (getattr(args, 'ordinary_career_opening', False) is True and args.execute
            and summary.get('stop_reason') == 'career_transition_no_progress_timeout'):
        try:
            from scripts.larc_career_freeze_recovery import friendship_freeze_candidate, save_friendship_freeze_proof
            # The ordinary SieveCycle consumes this lightweight receipt
            # after the segment exits; working PNG retention is unchanged.
            if friendship_freeze_candidate(ctx.root, summary):
                summary['friendship_freeze_candidate'] = True
                freeze_proof = save_friendship_freeze_proof(ctx.root, summary)
                if freeze_proof is not None:
                    summary['friendship_freeze_proof'] = freeze_proof
        except Exception as error:
            summary['friendship_freeze_proof_warning'] = type(error).__name__
    if getattr(args, "training_records", "keep") == "discard":
        from core.auto_trainer.training_review import discard_completed_training_images
        try:
            summary["working_training_images_removed"] = discard_completed_training_images(ctx.root, summary["turns"])
        except (OSError, ValueError, KeyError) as exc:
            summary["training_cleanup_warning"] = str(exc)
    if (getattr(args,"training_records",None)=="discard"
            and summary.get("status")=="completed" and summary.get("career_complete") is True
            and summary.get("completion_scope")=="normal_settlement"):
        try:
            from core.auto_trainer.pacer_storage import maintain
            summary["completed_image_retention"]=maintain(
                hooks.Path(hooks.__file__).resolve().parents[1],_completed_run=ctx.root)
        except Exception as error:
            summary["completed_image_retention"]={"errors":1,"warning":type(error).__name__}
    if hooks.current() is not None and not getattr(args,'_keep_run_control',False):
        hooks.current().finish()
    hooks._notify_career_outcome(ctx, summary)
    save_summary(final=True)
