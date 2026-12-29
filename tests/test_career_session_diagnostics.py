"""Real UAF pause trace and in-process stop preview, with a fake controller."""
import json
from pathlib import Path
import re

import pytest

from _backend_isolation import backend_imports
from test_portrait_lifecycle import app, session


def test_contract_error_reaches_stop_preview_without_the_input(app, session, monkeypatch, tmp_path):
    from core.uaf.contracts import integer

    def run(self, *, allow_start):
        integer(r'C:\Users\私密昵称\user-data.txt', 'failure_rate')

    monkeypatch.setattr(session.Runner, 'run', run)
    assert session.main('--start') == 2
    event = json.loads((session.root/'trace.jsonl').read_text('utf8').splitlines()[-1])
    assert event['kind'] == 'pause'
    message = event['message']
    assert re.fullmatch(r'请检查本轮方案与当前界面（ValueError） · failure_rate 取值无效 · '
                        r'core\.uaf\.contracts\.integer 第 \d+ 行', message)
    with backend_imports(Path(__file__).resolve().parents[1]/'backend'):
        from desktop.maauma_error_feedback import prepare_uaf_failure
        draft = prepare_uaf_failure(tmp_path, dict(run_id=session.root.name, round=1, paused_at=event['at']))
    assert draft['network_requests'] == 0 and message in draft['preview_text']
    for secret in ('私密昵称', 'user-data', 'Users', 'Traceback', 'invalid failure_rate', str(tmp_path)):
        assert secret not in draft['preview_text']


@pytest.mark.parametrize('text, hint', [
    ('stats_display needs 5 values', ' · stats_display 需要 5 项'),
    ('stats_display needs 12345 values', ''),
    ('invalid token: 12345', ''),
    ('invalid 账号: 12345', ''),
    ('invalid failure_rate=12345', ''),
    ('six support descriptions required: 12345', ''),
    ('cannot parse 私密昵称 at /home/user/12345.py', ''),
])
def test_no_external_frame_or_unlisted_detail(app, text, hint):
    with pytest.raises(ValueError) as exc:
        raise ValueError(text)
    assert app.career_session._pause_message(exc.value) == '请检查本轮方案与当前界面（ValueError）' + hint


@pytest.mark.parametrize('role', ['parent', 'ace'])
def test_n1_six_support_error_points_to_the_correct_package(app, monkeypatch, role):
    from core import uaf_n1l_ace, uaf_n1p0_parent
    engine = uaf_n1l_ace if role == 'ace' else uaf_n1p0_parent
    monkeypatch.setattr(engine, '_v', lambda *_: dict(mask=[True]*54, people=[]))
    with pytest.raises(ValueError, match='^six support descriptions required$') as exc:
        engine.decide({}, role, 28)
    msg = app.career_session._pause_message(exc.value)
    assert '需要 6 个卡位' in msg and engine.__name__ + '._select 第 ' in msg
    assert str(exc.value) not in msg


def test_user_messages_are_preserved(app, tmp_path):
    from core.uaf_cn.assets import checked
    from core.career_batch import normalize, MAX_CAREERS
    with pytest.raises(ValueError) as exc:
        app.career_session.target('invalid')
    assert app.career_session._pause_message(exc.value) == '请选择面板中的本机模拟器连接'
    assert app.career_session._pause_message(app.screen.Hold('等待继续')) == '等待继续'
    with pytest.raises(ValueError) as exc:
        normalize(dict(max_careers=0))
    assert app.career_session._pause_message(exc.value) == f'本轮育成次数请填1～{MAX_CAREERS}的整数。'
    path = tmp_path/'用户自定义文件.txt'
    path.write_bytes(b'')
    with pytest.raises(ValueError) as exc:
        checked(path, expected='mismatch')
    assert app.career_session._pause_message(exc.value) == 'UAF 资源校验失败，请修复安装'


def test_unknown_user_input_cannot_change_the_report_type(app):
    named_error = type('PrivateError12345', (ValueError,), {})
    assert app.career_session._pause_message(named_error('秘密')) == '请检查本轮方案与当前界面（ValueError）'
