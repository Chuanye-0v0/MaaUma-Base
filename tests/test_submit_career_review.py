"""Synthetic portable roots and an intercepted HTTP opener. No live feedback."""
import io
import json
from pathlib import Path
import sys
from unittest.mock import Mock
from urllib.error import HTTPError

import pytest

from _backend_isolation import backend_imports

BACKEND = Path(__file__).resolve().parents[1] / 'pacer/backend'
ID = 'f127168c-4fbe-4dc5-979b-f9f4a0332607'
ACK = 'BF-12345678-1234-1234-1234-1234567890ab'
REVIEW = dict(action='submit_career_review', submission_id=ID, title='育成复盘 · UAF 第 2 局',
              steps='第 1 回合 休息\n第 2 回合 速度', actual='技能 3 项\n因子 未记录', expected='')


@pytest.fixture
def client(tmp_path, monkeypatch, capsys):
    with backend_imports(BACKEND):
        from desktop import recognition_failure_feedback as feedback
        from scripts import submit_career_review as script

        root = tmp_path.resolve()
        (root / 'pacer/backend').mkdir(parents=True)
        (root / 'maauma-suite.json').write_text('{"base_version":"0.8.30"}', encoding='utf-8-sig')
        monkeypatch.setattr(script, 'BACKEND', root / 'pacer/backend')
        monkeypatch.delenv('MAAUMA_SESSION_CATALOG', raising=False)
        opener = Mock()
        opener.open.return_value = io.BytesIO(json.dumps({'ok': True, 'feedback_id': ACK}).encode())
        monkeypatch.setattr(feedback, 'build_opener', lambda *args: opener)

        def call(value=REVIEW, path=root / 'pacer'):
            data = value if isinstance(value, str) else json.dumps(value)
            monkeypatch.setattr(sys, 'stdin', io.StringIO(data))
            code = script.main(['--root', str(path)])
            captured = capsys.readouterr()
            result = json.loads(captured.out)
            assert not captured.err
            assert code == (0 if result['ok'] else 1)
            assert result['submission_confirmed'] is result['ok']
            if not result['ok']:
                assert result['automatic_retry'] is False and 'feedback_id' not in result
                assert 'do-not-echo' not in captured.out
            return result

        yield call, opener.open, root


def test_one_public_text_post_only(client):
    call, send, root = client
    assert call() == {'ok': True, 'feedback_id': ACK, 'submission_confirmed': True}
    send.assert_called_once()
    request = send.call_args.args[0]
    assert request.full_url == 'https://api.maauma.top/v1/bug-feedback'
    assert request.get_method() == 'POST'
    assert not request.has_header('Authorization') and not request.has_header('Cookie')
    assert json.loads(request.data) == {
        **{k: v for k, v in REVIEW.items() if k != 'action'},
        'area': '育成复盘', 'app_version': '0.8.30', 'contact': '',
    }
    assert (root / 'pacer/updates/backend.lock').is_file()
    assert not (root / 'logs').exists() and not (root / 'pacer/runs').exists()


def test_exact_utf16_limits_and_suite_root(client):
    call, send, root = client
    (root / 'maauma-suite.json').write_text('{}', encoding='utf-8')
    (root / 'maauma-edition.json').write_text('{"version":"0.8.29-beta.1"}', encoding='utf-8')
    review = dict(REVIEW, title='育成复盘' + '🐎' * 78, steps='🐎' * 2000,
                  actual='🐎' * 2000, expected='🐎' * 1000)
    assert call(review, root)['ok']
    sent = json.loads(send.call_args.args[0].data)
    assert sent['app_version'] == '0.8.29-beta.1'
    assert all(sent[key] == review[key] for key in ('title', 'steps', 'actual', 'expected'))


@pytest.mark.parametrize('change', [
    {'action': 'prepare_career_review'}, {'action': 'submit_runtime_stop_report'},
    {'submission_id': ID.upper()}, {'submission_id': ID.replace('-', '')}, {'submission_id': None},
    {'title': '其他反馈'}, {'title': '育成复盘' + '🐎' * 78 + '1'}, {'steps': '🐎' * 2000 + '1'},
    {'actual': '🐎' * 2000 + '1'}, {'expected': '🐎' * 1000 + '1'}, {'actual': '  '},
    {'steps': []}, {'actual': None}, {'expected': False}, {'title': '育成复盘\0'},
    {'steps': '\ud800'}, {'app_version': '0.1'}, {'area': '其他'}, {'contact': 'do-not-echo'},
    {'attachment': {}}, {'screenshot_path': 'do-not-echo'}, {'run_id': 'do-not-echo'},
    {'endpoint': 'https://example.invalid/'},
])
def test_reject_invalid_data_before_sending(client, change):
    call, send, _ = client
    assert call(dict(REVIEW, **change))['code'] == 'career_review_invalid'
    send.assert_not_called()


def test_strict_input_root_and_session_guard(client, monkeypatch):
    call, send, root = client
    duplicate = json.dumps(REVIEW)[:-1] + ', "expected": "do-not-echo"}'
    for bad in [duplicate, ' ', '[{}]', '{', ' ' * 65536 + json.dumps(REVIEW),
                {k: v for k, v in REVIEW.items() if k != 'expected'}]:
        assert call(bad)['code'] == 'career_review_invalid'
    assert call(path=root / 'unrelated')['code'] == 'career_review_root_invalid'
    monkeypatch.setenv('MAAUMA_SESSION_CATALOG', 'test-session')
    assert call()['code'] == 'career_review_local_only'
    send.assert_not_called()
    assert not (root / 'pacer/updates').exists()


@pytest.mark.parametrize('status,code', [
    (413, 'bug_feedback_too_large'), (429, 'career_review_rate_limited'),
    (503, 'feedback_storage_unavailable'), (500, 'career_review_unavailable'),
])
def test_one_attempt_and_no_error_body_disclosure(client, status, code):
    call, send, _ = client
    body = {'message': 'do-not-echo', 'code': 'feedback_storage_unavailable' if status == 503 else 'do-not-echo'}
    send.side_effect = HTTPError('test', status, 'do-not-echo', {}, io.BytesIO(json.dumps(body).encode()))
    result = call()
    assert result['code'] == code and result['http_status'] == status
    send.assert_called_once()


@pytest.mark.parametrize('reply', [
    {'ok': True}, {'ok': False, 'feedback_id': ACK}, {'ok': True, 'feedback_id': ID},
    {'ok': True, 'feedback_id': ACK + '\ndo-not-echo'}, {'ok': 1, 'feedback_id': ACK},
])
def test_requires_positive_reply_and_bf_number(client, reply):
    call, send, _ = client
    send.return_value = io.BytesIO(json.dumps(reply).encode())
    assert call()['code'] == 'invalid_response'
    send.assert_called_once()


def test_timeout_is_unconfirmed_without_automatic_retry(client):
    call, send, _ = client
    send.side_effect = TimeoutError('do-not-echo')
    assert call()['code'] == 'career_review_unavailable'
    send.assert_called_once()
