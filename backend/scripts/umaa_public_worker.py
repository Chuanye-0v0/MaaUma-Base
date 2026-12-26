"""One current-account task in the embedded public runtime; no device discovery."""
import json
import os
from pathlib import Path
import sys
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

def main():
    from desktop.umaa_public_context import bind, check_task, endpoint, self_test
    if sys.argv[1:] == ['--self-test']:
        print(json.dumps(self_test(), ensure_ascii=False))
        return 0
    request_path = Path(sys.argv[1]).resolve()
    package = ROOT.parent.resolve()
    if not request_path.is_relative_to(package / 'runs/jobs'):
        raise ValueError('public_request_scope_invalid')
    request = json.loads(request_path.read_text(encoding='utf8'))
    check_task(request['task'])
    bind(request['connection'])
    ocr = package / 'ocr'
    os.environ['PATH'] = str(ocr) + os.pathsep + os.environ.get('PATH', '')
    os.environ['TESSDATA_PREFIX'] = str(ocr / 'tessdata')
    from scripts.mfa_worker import FileStop
    stop = FileStop(request_path.parent / 'stop', request.get('parent_pid'))

    from core import task_failure_frame
    token = task_failure_frame.begin(request.get('execute') is True)

    def emit(event):
        with (request_path.parent / 'events.jsonl').open('a', encoding='utf8') as stream:
            stream.write(json.dumps(event, ensure_ascii=False) + '\n')
    try:
        from desktop.mfa_backend import CurrentAccountBackend
        try:
            from desktop.umaa_screenshot_retention import worker_maintenance
            worker_maintenance(ROOT, request.get('execute') is True, emit, stop)
        except Exception:
            try:
                emit(dict(type='maintenance', message='历史截图清理未完成；任务照常继续。'))
            except Exception:
                pass
        if request['task'] == 'seed_cycle':
            from desktop.umaa_seed_cycle import SeedCycle
            backend = SeedCycle(ROOT / 'runs/seed-cycles', endpoint=endpoint(), adb_path=request['connection']['adb_path'], skill_database=ROOT / 'data/skill_database.json')
            result = backend.run(request['options'], emit, stop, execute=request.get('execute') is True)
        else:
            backend = CurrentAccountBackend(ROOT / 'runs/public-tasks', endpoint=endpoint(), adb_path=request['connection']['adb_path'], skill_database=ROOT / 'data/skill_database.json', live_enabled=True)
            result = backend.run(request['task'], request['options'], emit, stop, execute=request.get('execute') is True)
    except Exception as error:
        reason = str(error) if request['task'] == 'seed_cycle' and isinstance(error, (ValueError, RuntimeError)) else 'worker_exception'
        try:
            from core.action_recovery import exception_details
            diagnostic = exception_details(error)
        except Exception:
            diagnostic = dict(error_type=type(error).__name__, error='exception_details_unavailable', traceback='')
        result = dict(ok=False, game_task_complete=False, reason=reason, **diagnostic, device_action_count_complete=False)
        if isinstance(locals().get('request'), dict) and request.get('task'):
            result['kind'] = request['task']
        try:
            emit(dict(type='error', message=f"{request['task']}: {result['error_type']}: {result['error']}", reason=result['reason'], error_type=result['error_type']))
        except Exception:
            pass
    finally:
        stop.close()
    try:
        task_failure_frame.finish(token, request_path.parent, result)
    except Exception:
        # Evidence is optional. Never change the outcome or rerun a game action.
        pass
    (request_path.parent / 'result.json').write_text(json.dumps(result, ensure_ascii=False), encoding='utf8')
    try:
        from desktop.umaa_screenshot_retention import worker_maintenance
        worker_maintenance(ROOT, request.get('execute') is True, emit, stop)
    except Exception:
        try:
            emit(dict(type='maintenance', message='历史截图清理未完成；任务照常继续。'))
        except Exception:
            pass
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
