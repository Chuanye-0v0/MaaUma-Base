"""Maa agent for current-account tasks only. No account inventory or credentials."""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
PACKAGE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PACKAGE / 'backend'))
NATIVE = PACKAGE / 'runtimes/win-x64/native'
os.environ['PATH'] = str(NATIVE) + os.pathsep + str(PACKAGE / 'libs') + os.pathsep + os.environ.get('PATH', '')

class ProcessBackend:

    def __init__(self):
        self.root = PACKAGE / 'runs/jobs'

    def queue_generation(self):
        try:
            return (PACKAGE / 'runs/queue-generation.txt').read_text(encoding='utf-8-sig').strip()
        except (OSError, UnicodeError):
            return None

    def notify_queue_stopped(self, generation):
        # Publish the panel's opaque ID before post_stop, never account data.
        if generation:
            (PACKAGE / 'runs/queue-stopped.txt').write_text(generation, encoding='utf8')

    def remember_launch_failure(self, task, reason, error, generation):
        # Failure reporting must not trigger another operation or change the
        # outcome of the queue. The panel has a text fallback if writing fails.
        try:
            from desktop.maauma_error_feedback import record_launch_failure
            record_launch_failure(PACKAGE, task, reason, error, generation)
        except Exception:
            pass

    def _remember_failure(self, task, result, directory, generation):
        try:
            from desktop.maauma_error_feedback import record_task_failure
            record_task_failure(PACKAGE, task, result, directory.name, queue_id=generation)
        except Exception:
            pass

    def run(self, task, options, emit, stop, *, execute=False):
        from desktop.umaa_public_context import check_task
        check_task(task)
        if stop.is_set():
            return dict(ok=False, reason='operator_stop', game_task_complete=False, device_actions=0)
        generation = self.queue_generation()
        reason = 'connection_config_failed'
        try:
            connection = json.loads((PACKAGE / 'config/public-connection.json').read_text(encoding='utf8'))
            reason = 'worker_request_failed'
            self.root.mkdir(parents=True, exist_ok=True)
            directory = Path(tempfile.mkdtemp(prefix='job-', dir=self.root))
            request = directory / 'request.json'
            request.write_text(json.dumps(dict(task=task, options=options, execute=execute, connection=connection, parent_pid=os.getpid()), ensure_ascii=False), encoding='utf8')
            command = [str(PACKAGE / 'runtime/python.exe'), '-B', '-X', 'utf8', str(PACKAGE / 'backend/scripts/umaa_public_worker.py'), str(request)]
            reason = 'worker_start_failed'
            with subprocess.Popen(command, cwd=PACKAGE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0)) as worker:
                reason = 'worker_monitor_failed'
                offset = 0
                while True:
                    exited = worker.poll() is not None
                    if stop.is_set():
                        (directory / 'stop').touch(exist_ok=True)
                    events = directory / 'events.jsonl'
                    if events.exists():
                        with events.open('rb') as stream:
                            stream.seek(offset)
                            while True:
                                position = stream.tell()
                                line = stream.readline()
                                if not line or not line.endswith(b'\n'):
                                    offset = position
                                    break
                                offset = stream.tell()
                                try:
                                    emit(json.loads(line))
                                except Exception:
                                    reason = 'agent_receipt_failed'
                                    (directory / 'stop').touch(exist_ok=True)
                                    raise
                    if exited:
                        break
                    time.sleep(0.1)
            result = directory / 'result.json'
            if not result.is_file():
                answer = dict(ok=False, reason='worker_result_missing', game_task_complete=False, device_action_count_complete=False)
                self._remember_failure(task, answer, directory, generation)
                return answer
            reason = 'worker_result_invalid'
            answer = json.loads(result.read_text(encoding='utf8'))
            if not isinstance(answer, dict) or type(answer.get('ok')) is not bool:
                raise ValueError('worker_result_invalid')
            self._remember_failure(task, answer, directory, generation)
            return answer
        except Exception as error:
            if not stop.is_set():
                self.remember_launch_failure(task, reason, error, generation)
            raise

def main():
    # A legacy pretask expects an immediate exit. Starting IPC here would hang it.
    if sys.argv[1:2] == ['--guard']:
        print('日活启动检查未通过，组件与面板版本不匹配，未启动任务。请重新安装同一版本的完整包。', file=sys.stderr, flush=True)
        return 78  # EX_CONFIG, also reported by the panel's pretask handler.
    if sys.argv[1:] == ['--self-test']:
        from desktop.umaa_public_context import self_test
        print(json.dumps(self_test(), ensure_ascii=False))
        return 0
    from maa.agent.agent_server import AgentServer
    from maa.toolkit import Toolkit
    from maa.library import Library
    from mfa_action import BackendTaskAction
    from desktop.umaa_public_context import TASKS
    Library.open(NATIVE, agent_server=True)
    backend = ProcessBackend()
    names = {'racing_carnival': 'UmaRacingCarnival', 'strongest_team': 'UmaStrongestTeam', 'plant': 'UmaPlant', 'harvest': 'UmaHarvest', 'jjc': 'UmaJjc', 'activities': 'UmaActivities', 'daily_legend': 'UmaDailyLegend', 'limited_legend': 'UmaLimitedLegend', 'loh': 'UmaLoh', 'champions_registration': 'UmaChampionsRegistration', 'champions_race': 'UmaChampionsRace', 'story_event': 'UmaStoryEvent', 'daily_rewards': 'UmaDailyRewards', 'cleanup': 'UmaCleanup', 'seed_cycle': 'UmaSeedCycle', 'guild_daily': 'UmaGuildDaily', 'free_gacha': 'UmaFreeGacha'}
    names['monthly_match'] = 'UmaMonthlyMatch'
    for task in TASKS:
        AgentServer.register_custom_action(names[task] + 'BackendLive', BackendTaskAction(backend, task, execute=True))
    if len(sys.argv) != 2:
        return 2
    Toolkit.init_option(str(PACKAGE))
    AgentServer.start_up(sys.argv[-1])
    try:
        AgentServer.join()
    finally:
        AgentServer.shut_down()
    return 0
if __name__ == '__main__':
    raise SystemExit(main())
