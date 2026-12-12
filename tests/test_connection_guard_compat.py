"""Exercise both public process entrypoints with a disposable, inert Maa runtime."""
import json
from pathlib import Path
import shutil
import subprocess
import sys

import pytest


ENTRYPOINTS = ('main.py', 'connection_bootstrap.py')


@pytest.fixture
def launch(tmp_path):
    agent = tmp_path / 'agent'
    agent.mkdir()
    source = Path(__file__).resolve().parents[1] / 'agent'
    for entry in ENTRYPOINTS:
        shutil.copyfile(source / entry, agent / entry)
    # -I -S excludes user paths and installed packages. main.py puts this
    # temporary backend first, even when invoked without the bootstrap.
    stubs = {
        'maa/agent/agent_server.py': """
print('import-agent')
class AgentServer:
    @staticmethod
    def register_custom_action(*args): pass
    @staticmethod
    def start_up(identifier): print('start', identifier)
    @staticmethod
    def join(): print('join')
    @staticmethod
    def shut_down(): print('shutdown')
""",
        'maa/toolkit.py': 'class Toolkit:\n    init_option = staticmethod(lambda path: None)',
        'maa/library.py': 'class Library:\n    open = staticmethod(lambda *a, **k: None)',
        'mfa_action.py': 'BackendTaskAction = lambda *a, **k: None',
        'desktop/umaa_public_context.py': "TASKS = ['plant']\ndef self_test(): return {'offline': True}",
    }
    for filename, content in stubs.items():
        path = tmp_path / 'backend' / filename
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding='utf-8')

    def run(entry, *args):
        return subprocess.run(
            [sys.executable, '-I', '-S', '-B', '-X', 'utf8', str(agent / entry), *args],
            cwd=tmp_path, capture_output=True, encoding='utf-8', timeout=8,
        )

    return run


@pytest.mark.parametrize('entry', ENTRYPOINTS)
@pytest.mark.parametrize('extra', [(), ('extra-launcher-argument',)])
def test_public_guard_exits_before_native_imports(launch, entry, extra):
    result = launch(entry, '--guard', *extra)
    assert result.returncode == 78, (result.stdout, result.stderr)
    assert not result.stdout
    assert '日活启动检查' in result.stderr
    assert '未启动任务' in result.stderr


@pytest.mark.parametrize('entry', ENTRYPOINTS)
def test_self_test_stays_offline(launch, entry):
    result = launch(entry, '--self-test')
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {'offline': True}


@pytest.mark.parametrize('entry, extra', [
    ('main.py', ()),
    ('connection_bootstrap.py', ('extra-socket', 'extra-instance')),
])
def test_regular_ipc_uses_first_identifier(launch, entry, extra):
    result = launch(entry, 'ipc-id', *extra)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ['import-agent', 'start ipc-id', 'join', 'shutdown']


def test_bootstrap_preserves_a_matching_agents_guard_handler(launch, tmp_path):
    (tmp_path / 'agent/main.py').write_text(
        "import sys\nraise SystemExit(17 if sys.argv[1:] == ['--guard'] else 2)\n",
        encoding='utf-8',
    )
    assert launch('connection_bootstrap.py', '--guard').returncode == 17


def test_registers_all_shipped_tasks_before_ipc(launch, tmp_path):
    # Verify the actual public task registry, not only the one-task smoke stub.
    source = Path(__file__).resolve().parents[1] / 'backend/desktop/umaa_public_context.py'
    shutil.copyfile(source, tmp_path / 'backend/desktop/umaa_public_context.py')
    result = launch('connection_bootstrap.py', 'offline-agent')
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines() == ['import-agent', 'start offline-agent', 'join', 'shutdown']
