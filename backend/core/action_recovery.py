"""Common action boundary: observe freely, never replay an uncertain input.

The executor still owns authorization and the task owns settlement. This layer
does not infer transaction success from a page, error string or ADB return code.
"""
import functools
import json
import os
from pathlib import Path
import tempfile
import time
from .connection_wait import busy_observation, wait_for_clear, ConnectionWaitExpired

class ReobserveRequired(RuntimeError):

    def __init__(self, action, observation):
        super().__init__('action_page_changed:' + action)
        self.observation = observation

class ObservationTimeout(RuntimeError):
    pass

def require_fresh_observation(observed, action, *, reason='stale_frame'):
    """Expired neutral candidates yield for reobservation before any input.

    The domain authorizer still verifies the newly offered action. Missing or
    dishonest clocks and resource/unknown actions never gain retry authority.
    action_boundary rejects this handoff if capture already dispatched input.
    """
    from core.observation_timing import action_kind, observation_age, maximum_age
    age = observation_age(observed)
    if age is not None and age <= maximum_age(observed, action):
        return
    if age is not None and observed.get('page') not in {'unknown', 'loading', None} and (action_kind(observed, action) != 'transaction'):
        error = ReobserveRequired(action, observed)
        error.reason = reason
        raise error
    raise RuntimeError(reason)

def recovery_decision(status, page, stopped=False):
    if stopped:
        return 'stop'
    if page == 'connection_conflict':
        return 'pause_account'
    if status == 'uncertain':
        return 'reconcile_original_progress'
    if page in {'connection_interrupted', 'disconnected'}:
        return 'reconnect_then_reconcile'
    if page in {'auth_blocked', 'password', 'recent', 'records'}:
        return 'identity_required'
    return 'reobserve' if status == 'not_executed' else 'verify_postcondition'

def failure_details(error):
    details = getattr(error, 'action_outcome', None)
    return {'action_outcome': details} if isinstance(details, dict) else {}


def exception_details(error):
    """Bounded private-report metadata; never include locals, source or commands.

    This is the backend's first redaction pass. The receiving feedback service
    must independently redact and enforce its own report limits.
    """
    kind = 'Exception'
    try:
        import re
        import subprocess
        kind = type(error).__name__
        if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,79}', kind):
            kind = 'Exception'
        if isinstance(error, subprocess.CalledProcessError):
            code = error.returncode
            message = 'process_exit_status:' + (str(code) if type(code) is int else 'unknown')
        elif isinstance(error, subprocess.TimeoutExpired):
            message = 'process_timeout'
        else:
            message = str(error)
            if len(message) > 4096:
                message = 'exception_message_too_long'
            # Payloads may contain nested or unlabeled personal fields. Preserve
            # their surrounding technical explanation, not a partial payload.
            message = re.sub(r'\{.*\}|\[.*\]', '<payload>', message, flags=re.S)
            message = re.sub(r'[\[{].*', '<payload>', message, flags=re.S)
            message = re.sub(r'\b[A-Za-z][A-Za-z0-9+.-]*://[^\s<>]+', '<url>', message)
            # Quoted paths may contain spaces. Unquoted absolute paths stop at
            # the next colon so OpenCV's error code and assertion remain useful.
            message = re.sub(r"([\"'])(?:[A-Za-z]:[\\/]|\\\\|/(?:Users|home|private|var|tmp|mnt)/).*?\1",
                             '<path>', message, flags=re.S)
            message = re.sub(r'(?:[A-Za-z]:[\\/]|\\\\|/(?:(?:Users|home|private|var|tmp|mnt)/))[^:\r\n]+',
                             '<path>', message)
            labels = (r'password|passwd|pwd|secret|credentials?|'
                      r'(?:access[_-]?|refresh[_-]?)?token|api[_-]?key|'
                      r'auth(?:orization)?|cookie|user[_-]?name|'
                      r'account(?:[_-]?(?:id|name|number))?|'
                      r'sdk(?:[_-]?(?:id|key|token|secret|session))?|session[_-]?id')
            value = r""""(?:\\.|[^"\\])*(?:"|$)|'(?:\\.|[^'\\])*(?:'|$)|[^;,|\r\n]+"""
            message = re.sub(r'(?i)\b([A-Za-z0-9_.-]*(?:' + labels
                             + r")[A-Za-z0-9_.-]*)\b[\"']?\s*(?:[:=]\s*|\s+)(?:" + value + ')',
                             lambda match: match.group(1) + '=<redacted>', message)
            message = re.sub(r"(?i)\bcookies?\b[\"']?\s*[:=]\s*[^\r\n]+",
                             'cookie=<redacted>', message)
            message = re.sub(r'(?i)\b(?:Bearer|Basic)\s+[^\s;,]+', '<credential>', message)
            message = re.sub(r'\bsk-[A-Za-z0-9_-]{8,}|\beyJ[A-Za-z0-9_-]+(?:\.[A-Za-z0-9_-]+){1,2}',
                             '<credential>', message)
            message = re.sub(r'[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]', '', message)
            message = message.strip()[:512] or 'exception_message_unavailable'
        frames, trace = [], error.__traceback__
        while trace is not None and len(frames) < 16:
            code = trace.tb_frame.f_code
            parts = code.co_filename.replace('\\', '/').split('/')
            starts = [i for i, part in enumerate(parts) if part in {'core', 'desktop', 'scripts', 'agent', 'tests'}]
            relative = '/'.join(parts[starts[-1]:]) if starts else '<external>'
            if ('..' in relative.split('/') or len(relative) > 160
                    or not re.fullmatch(r'[A-Za-z0-9_./-]+|<external>', relative)):
                relative = '<external>'
            name = code.co_name
            if not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_]{0,79}|<module>|<lambda>', name):
                name = '<function>'
            frames.append(f'{relative}:{int(trace.tb_lineno)} in {name}')
            trace = trace.tb_next
        return {'error_type': kind, 'error': message, 'traceback': '\n'.join(frames)}
    except BaseException:
        return {'error_type': kind if type(kind) is str else 'Exception',
                'error': 'exception_message_unavailable', 'traceback': ''}

def receipt_replan(receipt, budget):
    """Normalize existing explicit zero-input handoffs without running hooks."""
    if receipt.get('execution_status') != 'not_executed' or not (receipt.get('performed') is False or ('action' in receipt and receipt['action'] is None)):
        return None
    error = ReobserveRequired(receipt.get('action_id') or receipt.get('action') or 'handoff', receipt['observation'])
    error.action_outcome = receipt['action_outcome']
    return budget.accept(error)

class _CheckpointBusy(RuntimeError):
    """An action journal could not be published even after a bounded wait."""


def _write_checkpoint(path, payload):
    path.parent.mkdir(parents=True, exist_ok=True)
    # Keep our own immutable payload across retries. Never rerun the step,
    # authorization, command or serialization when a Windows reader is active.
    temporary = tempfile.NamedTemporaryFile(mode='w', encoding='utf8', dir=path.parent,
                                           prefix='.last-action-', suffix='.tmp', delete=False)
    try:
        with temporary:
            json.dump(payload, temporary, ensure_ascii=False)
            temporary.flush()
            os.fsync(temporary.fileno())
        for attempt, delay in enumerate((.02, .05, .10, .20, .40, None)):
            try:
                os.replace(temporary.name, path)
                return attempt > 0
            except OSError as error:
                if getattr(error, 'winerror', None) not in (5, 32, 33):
                    raise
                if delay is None:
                    raise _CheckpointBusy('动作记录文件被占用或拒绝写入，已暂停。请解除占用并核对游戏画面，未重发操作') from error
                time.sleep(delay)
    except BaseException:
        try:
            Path(temporary.name).unlink(missing_ok=True)
        except OSError:
            pass  # Keep the original failure if the temporary file is also locked.
        raise


def action_boundary(method):
    """Record input intent before transport; keep the legacy receipt contract.

Wrappers are local to one synchronous step, restored even on failure. Tracking
the actual command boundary also covers compound gestures and popup inputs.
No command arguments, OCR text, account names or credentials are persisted.
"""

    @functools.wraps(method)
    def wrapped(device, action, *args, **kwargs):
        if getattr(device, '_action_boundary_active', False):
            return method(device, action, *args, **kwargs)
        original_command, original_capture = (device.command, device.capture)
        saved = {key: device.__dict__.get(key) for key in ('command', 'capture')}
        present = {key: key in device.__dict__ for key in saved}
        device._action_boundary_active = True
        state = dict(action_id=action, execution_status='not_executed', input_attempts=0, acknowledged_inputs=0, source_page=None, source_frame_sha256=None)
        latest = getattr(device, '_latest', None) or {}
        directory = getattr(device, 'output_dir', None)
        path = Path(directory) / 'recovery' / 'last-action.json' if directory is not None else None

        write_failed = False

        def checkpoint(payload=state):
            nonlocal write_failed
            if path is not None:
                write_failed = True
                delayed = _write_checkpoint(path, payload)
                write_failed = False
                return delayed

        def capture(*values, **options):
            nonlocal latest
            def read():
                nonlocal latest
                latest = original_capture(*values, **options)
                return latest
            read()
            if busy_observation(latest):
                stop = next((v for v in (*args, *kwargs.values())
                             if callable(getattr(v, 'is_set', None))), None)
                state['connection_wait'] = 'pending'
                try:
                    latest, reads = wait_for_clear(read, busy_observation, stop=stop)
                except ConnectionWaitExpired:
                    state['connection_wait'] = 'timeout'
                    raise
                state.update(connection_wait='cleared', connection_reads=reads)
            return latest

        def command(*values, **options):
            mutation = 'shell' in values and (not any((name in values for name in ('dumpsys', 'resolve-activity', 'pidof'))))
            if mutation:
                state.update(source_page=latest.get('page'), source_frame_sha256=latest.get('frame_sha256'))
                intent = dict(state, execution_status='uncertain', input_attempts=state['input_attempts'] + 1)
                if checkpoint(intent):
                    stop = args[0] if args else kwargs.get('stop_event', kwargs.get('stop'))
                    if stop is not None and callable(getattr(stop, 'is_set', None)) and stop.is_set():
                        raise RuntimeError('operator_stop')
                    if latest.get('captured_monotonic') is not None:
                        require_fresh_observation(latest, action)
                state.update(intent)
            result = original_command(*values, **options)
            if mutation:
                state['acknowledged_inputs'] += 1
            return result
        device.command, device.capture = (command, capture)
        pause_signal = next((value for value in (*args, *kwargs.values()) if callable(getattr(value, 'begin_action', None)) and callable(getattr(value, 'end_action', None))), None)
        pause_action_started = False
        try:
            if pause_signal is not None:
                pause_signal.begin_action()
                pause_action_started = True
            receipt = method(device, action, *args, **kwargs)
            if state['input_attempts'] and receipt.get('ok') is not False and receipt.get('observation'):
                state['execution_status'] = 'executed'
            state['observed_page'] = (receipt.get('observation') or latest).get('page')
            state['decision'] = recovery_decision(state['execution_status'], state['observed_page'], str(receipt.get('reason', '')).startswith('operator_stop'))
            checkpoint()
            device.last_action_outcome = dict(state)
            return dict(receipt, execution_status=state['execution_status'], action_outcome=dict(state))
        except Exception as error:
            if state['input_attempts'] == 0 and type(error) is RuntimeError and (str(error) in {'stale_frame', 'stale_observation'}) and (action in latest.get('actions', {})):
                try:
                    require_fresh_observation(latest, action, reason=str(error))
                except ReobserveRequired as reobserve:
                    error = reobserve
                except RuntimeError:
                    pass
            state['observed_page'] = getattr(error, 'observation', latest).get('page')
            state['decision'] = recovery_decision(state['execution_status'], state['observed_page'], str(error).startswith('operator_stop'))
            if state['decision'] == 'reobserve' and (not isinstance(error, ReobserveRequired)):
                state['decision'] = 'wait_exhausted' if isinstance(error, ObservationTimeout) else 'stop'
            device.last_action_outcome = dict(state)
            if not write_failed:
                try:
                    checkpoint()
                except (OSError, _CheckpointBusy):
                    pass
            if isinstance(error, ReobserveRequired) and state['input_attempts']:
                error = RuntimeError(str(error))
            error.action_outcome = dict(state)
            raise error
        finally:
            if pause_action_started:
                pause_signal.end_action()
            for key in saved:
                if present[key]:
                    setattr(device, key, saved[key])
                else:
                    device.__dict__.pop(key, None)
            device._action_boundary_active = False
    return wrapped

def await_candidate(capture, stop, action, observed, source_page, *, seconds=8, reads=16, reason=None, alternatives=()):
    """Only read while a source control is obscured; never move the old point.

Return a fresh offered candidate to the ORIGINAL domain authorization. A
different recognized page or an explicitly reviewed replacement control is a
typed zero-input handoff, not action success. No alternative is selected here.
"""
    deadline = time.monotonic() + seconds
    for attempt in range(reads + 1):
        if stop.is_set():
            raise RuntimeError('operator_stop')
        page = observed.get('page')
        if page in {'connection_conflict', 'connection_interrupted', 'disconnected', 'auth_blocked'}:
            raise ReobserveRequired(action, observed)
        if page == source_page and (action in observed.get('actions', {}) or action in observed.get('navigation_actions', {})):
            return observed
        if page == source_page and any((a in observed.get('actions', {}) for a in alternatives)):
            raise ReobserveRequired(action, observed)
        if page not in {source_page, 'unknown', 'loading'}:
            raise ReobserveRequired(action, observed)
        if attempt == reads or time.monotonic() >= deadline:
            error = ObservationTimeout(reason or 'action_readiness_timeout:' + action)
            error.observation = observed
            raise error
        if stop.wait(0.3):
            raise RuntimeError('operator_stop')
        observed = capture()

class ReobserveBudget:
    """Consecutive no-input replans cannot reset a deadline or grow unbounded."""

    def __init__(self, limit=6, seconds=30):
        self.limit, self.seconds = (limit, seconds)
        self.count, self.started = (0, None)

    def accept(self, error):
        outcome = getattr(error, 'action_outcome', {})
        if not isinstance(error, ReobserveRequired) or outcome.get('execution_status') != 'not_executed':
            raise error
        observed = error.observation
        if observed.get('page') in {'connection_conflict', 'connection_interrupted', 'disconnected', 'auth_blocked', 'password', 'recent', 'records'}:
            raise error
        now = time.monotonic()
        if self.started is None:
            self.started = now
        self.count += 1
        if self.count > self.limit or now - self.started >= self.seconds:
            exhausted = RuntimeError('action_reobserve_limit')
            exhausted.action_outcome = dict(outcome, decision='wait_exhausted')
            raise exhausted from error
        return observed

    def executed(self):
        self.count, self.started = (0, None)
