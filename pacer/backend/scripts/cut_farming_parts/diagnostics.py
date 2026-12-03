"""Preserve the stopped segment's frame before screenshot release."""
import logging
import time

from .attempts import complete_feedback


def save_outing_diagnostic(controller, root, report):
    if not controller.stop_capture:
        return None
    # The actual failed frame must be preserved before
    # release_images can remove this attempt's PNGs.
    from core.auto_trainer.cut_stop_diagnostic import save_outing_failure_diagnostic
    started=int(time.time()*1000)
    try:
        saved=save_outing_failure_diagnostic(root,controller.session.config.device_port,
            report.get('stop_reason','career_stopped'),report)
        if saved is not None:
            return {'run_root':root,'segment':report.get('output'),
                'capture_started_at_ms':started,'metadata':saved}
    except Exception as error:
        controller.session.data['stop_diagnostic_warning']=type(error).__name__
        # The helper returns None before any I/O for other
        # faults. A persistence error here belongs to this
        # reader frame and never authorizes a fresh image.
        from core.auto_trainer.recognition_failure_archive import bound_reader_failure
        if (bound_reader_failure(report) and report.get('run_session_id')==root.name):
            return {'run_root':root,'segment':report.get('output'),
                'capture_started_at_ms':started,'metadata':{'status':'unavailable'}}


def record_stop_diagnostic(controller, root, report, outing_stop_diagnostic, remember_current_frame):
    session = controller.session
    if controller.stop_capture and root is not None and session.data['status'] in {'unknown','route_failed'}:
        saved=(outing_stop_diagnostic if outing_stop_diagnostic is not None
            and outing_stop_diagnostic['run_root']==root
            and outing_stop_diagnostic['segment']==(report or {}).get('output') else None)
        if saved is not None:
            capture_started_at_ms=saved['capture_started_at_ms']
        else:
            try:remember_current_frame()
            except Exception as error:session.data['recent_frame_warning']=type(error).__name__
            capture_started_at_ms=int(time.time()*1000)
            try:
                # Other faults keep their existing fresh/cache path.
                controller.stop_capture(root,session.config.device_port,(session.data.get('stop') or {}).get('reason',session.data['status']))
            except Exception as error:
                session.data['stop_diagnostic_warning']=type(error).__name__
        try:
            from core.auto_trainer.recognition_failure_archive import archive_abnormal_stop
            session.data['recognition_failure_archive']=archive_abnormal_stop(root,session.data,
                summary=report,capture_started_at_ms=capture_started_at_ms,operator_stopping=controller.control.stopping)
            session.save()
        except Exception:
            logging.getLogger(__name__).warning("Could not archive abnormal stop", exc_info=True)
    if (root is not None and session.data.get('status') == 'stopped'
            and (session.data.get('stop') or {}).get('reason') == 'user_stop'):
        complete_feedback(root, 'operator_stop')
