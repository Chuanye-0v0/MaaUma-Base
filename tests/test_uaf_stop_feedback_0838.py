"""Public UAF diagnostics only. Fake transport verifies the submitted request body."""
import hashlib
import io
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import uuid

import pytest
from _backend_isolation import backend_imports


RUN = '65432-20261229-222222-123'
TIME = '2026-12-29 22:31:03'
ACE = 'uaf.n1l.reserve'
PARENT = 'uaf.n1p0.gauge_ue'
REASON = '请检查本轮方案与当前界面（ValueError） · failure_rate 取值无效 · core.uaf.contracts.integer 第 24 行'
SECRET = 'FreePrivateName'
ACK = 'BF-11111111-2222-3333-4444-555555555555'


@pytest.fixture
def api(monkeypatch):
    with backend_imports(Path(__file__).resolve().parents[1] / 'backend'):
        from desktop import maauma_error_feedback as f
        monkeypatch.setattr(f, 'build_opener', Mock(side_effect=AssertionError('Offline test')))
        yield f


def write(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False), encoding='utf8')


def prepare(root, *steps, number=2, message=REASON):
    folder = root / 'pacer/runs/uaf-cn' / RUN
    if number != 1:
        folder = folder / f'round-{number:04d}'
    folder.mkdir(parents=True, exist_ok=True)
    rows = [*steps, dict(at=TIME, kind='pause', message=message, stack=SECRET)]
    (folder / 'trace.jsonl').write_text(''.join(json.dumps(v)+'\n' for v in rows), encoding='utf8')
    return folder, dict(action='prepare_uaf_failure', run_id=RUN, round=number, paused_at=TIME, app_version='0.8.38')


def test_submission_is_the_bound_preview_without_free_form_fields(api, tmp_path):
    folder, req = prepare(tmp_path,
        dict(kind='input', purpose='open-race'), dict(kind='pause'), dict(kind='run', message=SECRET),
        dict(kind='input', purpose='preview-guts', points=[12345, 34343]),
        dict(kind='decision', turn=32, chosen='consult:blue:red+train:4', message=SECRET),
        dict(kind='training-verified', turn=32, slot=4, name=SECRET),
        dict(kind='submitted', turn=32, action='train:4', title=SECRET),
        dict(kind='input', purpose='execute-wisdom'), dict(kind='input', purpose=SECRET),
        dict(kind='decision', chosen=SECRET), dict(kind='event', title=SECRET, chosen=2))
    write(folder / 'state.json', dict(entered=True, turn=32, strategy_id=ACE, username=SECRET))
    write(folder / 'plan.json', dict(mode='regular', strategy_id=ACE, label=SECRET, weights=[900001]))
    write(folder / 'policy.json', dict(branch='regular', strategy_id=ACE, model=SECRET))
    draft = api.dispatch(tmp_path, req)
    text = draft['preview_text']
    assert not draft['include_screenshot_default'] and draft['network_requests'] == 0
    assert hashlib.sha256(text.encode()).hexdigest() == draft['preview_sha256']
    for label in ('战马 N1', '第 2 局', '第 33/78 回合', '预览毅力训练', '商量（蓝转红）后智力训练',
                  '确认训练 · 智力', '执行智力训练', '事件选择 · 第 2 项', REASON):
        assert label in text
    for banned in (RUN, '900001', SECRET, '12345', ACE, '打开赛事', '失败阶段', 'round-0002'):
        assert banned not in text
    write(folder / 'state.json', dict(turn=63, strategy_id=PARENT))
    sent = []
    def receive(request, timeout):
        sent.append(json.loads(request.data))
        return io.BytesIO(json.dumps(dict(ok=True, feedback_id=ACK, status='open')).encode())
    api.build_opener.side_effect = None
    api.build_opener.return_value = SimpleNamespace(open=receive)
    args = dict(action='submit', report_id=draft['report_id'], preview_sha256=draft['preview_sha256'])
    api.dispatch(tmp_path, args)
    assert api.dispatch(tmp_path, args)['idempotent'] and len(sent) == 1
    assert 'attachment' not in sent[0]
    assert sent[0]['steps'] in text and sent[0]['actual'] in text and REASON in sent[0]['actual']
    assert '战马 N1' in sent[0]['actual'] and '第 33/78 回合' in sent[0]['actual']
    assert SECRET not in json.dumps(sent)


def test_bound_round_even_with_identical_trace_and_no_first_round_fallback(api, tmp_path):
    first, a = prepare(tmp_path, number=1)
    second, b = prepare(tmp_path, number=2)
    write(first / 'state.json', dict(turn=0, entered=True, strategy_id=PARENT))
    one = api.dispatch(tmp_path, a)
    two = api.dispatch(tmp_path, b)
    assert '第 1/78 回合' in one['preview_text'] and '历战种马 N1' in one['preview_text']
    assert '第 2 局' in two['preview_text'] and '策略：' not in two['preview_text']
    assert '回合' not in two['preview_text']
    assert one['report_id'] != two['report_id']


def test_proven_stage_and_batch_without_copying_worker_error(api, tmp_path):
    folder, req = prepare(tmp_path, dict(kind='skill-session'), dict(kind='skill-batch', batch='batch_002'),
                          dict(kind='skill-block', reason=SECRET), dict(kind='timing', message=SECRET),
                          message='共用学技暂未完成，已保留现场和购买回执')
    write(folder / 'policy.json', dict(strategy_id=PARENT))
    write(folder / 'state.json', dict(scenario='uaf', turn=77, finishing=True))
    text = api.dispatch(tmp_path, req)['preview_text']
    for part in ('历战种马 N1', '第 78/78 回合', '第 2 批核对技能点', '失败阶段：终局学技'):
        assert part in text
    assert SECRET not in text
    assert not api.build_opener.called


@pytest.mark.parametrize('stage,code', [
    ('race_skill_learning_failed', 'selection_outside_skill_batch'),
    ('race_skill_learning_failed', 'final_confirmation_not_verified'),
    ('race_skill_confirmation_not_opened', 'planned_row_identity_mismatch'),
    ('race_skill_prepare_failed', 'skill_scroll_overlap_not_verified'),
    ('unconfirmed_cart_reset_failed', 'reset_unverified'),
])
def test_generic_terminal_stop_exposes_only_the_current_worker_codes(api, tmp_path, stage, code):
    reason = ('terminal_skill_stopped:ValueError:terminal_skill_worker_failed:ValueError:'
              f'{stage}:{code}:cn:{SECRET}:/home/private')
    folder, req = prepare(tmp_path, dict(kind='skill-session'), dict(kind='skill-batch', batch='batch_001'),
                          dict(kind='skill-block', reason=reason), dict(kind='timing'),
                          message='共用学技暂未完成，已保留现场和购买回执')
    write(folder/'state.json', dict(turn=77, strategy_id=ACE))
    draft = api.dispatch(tmp_path, req)
    text = draft['preview_text']
    assert f'失败码={code} · 阶段={stage} · 批次=batch_001' in text
    assert '第 78/78 回合' in text and '战马 N1' in text
    assert all(v not in text for v in (SECRET, '/home', 'ValueError', '已撤销', '未扣点', '目标技能='))
    assert not api.build_opener.called
    sent = []
    def receive(request, timeout):
        sent.append(json.loads(request.data))
        return io.BytesIO(json.dumps(dict(ok=True, feedback_id=ACK, status='open')).encode())
    api.build_opener.side_effect = None
    api.build_opener.return_value = SimpleNamespace(open=receive)
    api.dispatch(tmp_path, dict(action='submit', report_id=draft['report_id'], preview_sha256=draft['preview_sha256']))
    assert len(sent) == 1 and sent[0]['actual'] in text and code in sent[0]['actual']
    assert SECRET not in json.dumps(sent) and 'attachment' not in sent[0]


@pytest.mark.parametrize('failure,step,expected,stage', [
    ('terminal_skill_worker_failed:RuntimeError:skill_bottom_settlement_unverified', 'scan',
     'skill_bottom_settlement_unverified', 'skill_scroll'),
    ('terminal_skill_worker_failed:RuntimeError:skill_scroll_unverified_after_adb_255', 'scan',
     'skill_scroll_unverified_after_adb_255', 'skill_scroll'),
    ('terminal_skill_worker_failed:RuntimeError:skill_cart_frame_unreadable', 'select',
     'skill_cart_frame_unreadable', 'skill_capture'),
    ('terminal_skill_worker_failed:RuntimeError:connection_wait_timeout', 'scan',
     'connection_wait_timeout', 'skill_capture'),
    ('terminal_skill_worker_failed:ValueError:race_skill_prepare_failed:skill_points_unknown', 'scan',
     'skill_points_unknown', 'race_skill_prepare_failed'),
    ('terminal_skill_worker_failed:ValueError:race_skill_preference_failed:optimizer_state_limit_exceeded',
     'plan', 'optimizer_state_limit_exceeded', 'race_skill_preference_failed'),
    ('terminal_skill_worker_failed:CalledProcessError:' + SECRET, 'scan', 'transport_error', 'scan'),
    ('terminal_skill_worker_failed:TimeoutExpired:' + SECRET, None, 'transport_timeout', 'skill_process'),
    ('terminal_skill_worker_failed:KeyError:' + SECRET, 'plan', 'worker_error', 'plan'),
    ('terminal_skill_worker_failed:OSError:' + SECRET, 'validate', 'io_error', 'validate'),
    ('terminal_skill_worker_failed:in_progress', None, 'worker_incomplete', 'skill_process'),
    ('terminal_skill_worker_missing_report:rc=1:stalled=True', None, 'worker_startup_stalled', 'skill_process'),
    ('terminal_skill_worker_missing_report:rc=2:stalled=False', None, 'worker_missing_report', 'skill_process'),
    ('terminal_skill_worker_timeout', None, 'worker_timeout', 'skill_process'),
])
def test_current_terminal_failure_retains_only_known_diagnostics(api, tmp_path, failure, step, expected, stage):
    _, req = prepare(tmp_path, dict(kind='skill-batch', batch='batch_001'),
                     dict(kind='skill-block', failed_step=step,
                          reason='terminal_skill_stopped:ValueError:' + failure),
                     message='第 1 批学技暂停，请核对当前勾选和剩余 Pt')
    text = api.dispatch(tmp_path, req)['preview_text']
    assert f'失败码={expected} · 阶段={stage} · 批次=batch_001' in text
    assert all(t not in text for t in (SECRET, '未扣点', '已撤销', 'Traceback', 'RuntimeError', 'CalledProcessError'))
    assert not api.build_opener.called


@pytest.mark.parametrize('reason,detail,expected', [
    ('race_skill_prepare_failed:skill_planner_failed', 'harvest_reverse_overlap_unverified',
     'harvest_reverse_overlap_unverified'),
    ('race_skill_confirmation_not_opened:fresh_page_capture_failed', 'multi_review_target_missing',
     'multi_review_target_missing'),
    ('race_skill_plan_invalid:inventory_invalid:packet_sha_mismatch', None, 'packet_sha_mismatch'),
    ('race_skill_prepare_failed:skill_planner_failed', 'multi_review_target_missing', None),
    ('race_skill_prepare_failed:skill_planner_failed', 'harvest_reverse_overlap_unverified:'+SECRET, None),
    ('race_skill_prepare_failed:skill_planner_failed', [SECRET], None),
])
def test_skill_detail_code_in_bound_text_submission(api,tmp_path,reason,detail,expected):
    failure='terminal_skill_stopped:ValueError:terminal_skill_worker_failed:ValueError:' + reason
    folder, req = prepare(tmp_path, dict(kind='skill-batch',batch='batch_001'),
        dict(kind='skill-block',reason=failure+':'+SECRET,failed_detail_code=detail),
        message='核对技能点。' * 120)
    write(folder/'state.json',dict(turn=77,strategy_id=ACE))
    draft=api.dispatch(tmp_path, req)
    assert not draft['include_screenshot_default'] and not api.build_opener.called
    sent=[]
    def receive(request,timeout):
        sent.append(json.loads(request.data))
        return io.BytesIO(json.dumps(dict(ok=True, feedback_id=ACK, status='open')).encode())
    api.build_opener.side_effect=None
    api.build_opener.return_value=SimpleNamespace(open=receive)
    args=dict(action='submit', report_id=draft['report_id'], preview_sha256=draft['preview_sha256'])
    api.dispatch(tmp_path,args)
    assert api.dispatch(tmp_path,args)['idempotent'] and len(sent)==1
    actual=sent[0]['actual']
    assert actual in draft['preview_text'] and 'attachment' not in sent[0]
    assert '失败码='+reason.split(':')[1] in actual and '批次=batch_001' in actual
    assert SECRET not in json.dumps(sent) and 'ValueError' not in actual
    if expected:
        assert '底层码='+expected in actual
    else:
        assert '底层码=' not in actual


def test_stale_incomplete_batch_never_becomes_current_diagnostic(api, tmp_path):
    _, req = prepare(tmp_path, dict(kind='skill-batch', batch='batch_001'),
                     dict(kind='skill-block', failed_step='scan',
                          reason='terminal_skill_stopped:ValueError:terminal_skill_worker_failed:in_progress'),
                     dict(kind='skill-batch', batch='batch_002'),
                     dict(kind='skill-block', failed_step=SECRET,
                          reason='terminal_skill_stopped:ValueError:terminal_skill_worker_failed:RuntimeError:'+SECRET),
                     message='共用学技暂未完成，已保留现场和购买回执')
    text = api.dispatch(tmp_path, req)['preview_text']
    assert '学技诊断' not in text and SECRET not in text
    assert not api.build_opener.called


@pytest.mark.parametrize('tail', [
    dict(kind='run'), dict(kind='pause'), dict(kind='skill-batch', batch='batch_002'),
    dict(kind='input', purpose='event-effects'),
    dict(kind='skill-block', reason=['selection_outside_skill_batch']),
    dict(kind='skill-block', reason='terminal_skill_stopped:ValueError:terminal_skill_worker_failed:'
         'ValueError:race_skill_learning_failed:selection_outside_skill_batch_private'),
])
def test_no_earlier_or_malformed_worker_reason_in_generic_stop(api, tmp_path, tail):
    earlier = ('terminal_skill_stopped:ValueError:terminal_skill_worker_failed:ValueError:'
               'race_skill_learning_failed:selection_outside_skill_batch')
    _, req = prepare(tmp_path, dict(kind='skill-batch', batch='batch_001'),
                     dict(kind='skill-block', reason=earlier), tail,
                     message='共用学技暂未完成，已保留现场和购买回执')
    text = api.dispatch(tmp_path, req)['preview_text']
    assert '学技诊断' not in text and 'selection_outside_skill_batch' not in text
    assert not api.build_opener.called


@pytest.mark.parametrize('state,stage', [
    (dict(race=dict(turn=56, phase='ready', name=SECRET)), '参赛确认'),
    (dict(race=dict(turn=55, phase='ready', name=SECRET)), None),
    (dict(race=dict(turn=56, phase=SECRET)), None),
    (dict(mid_pending=dict(turn=56)), '中途学技'),
    (dict(factor_worker=True), '因子选择'),
])
def test_no_guessed_stage(api, tmp_path, state, stage):
    folder, req = prepare(tmp_path, dict(kind='decision', turn=55, chosen='rest'))
    write(folder / 'state.json', dict(turn=56, **state))
    text = api.dispatch(tmp_path, req)['preview_text']
    assert '第 57/78 回合' in text and '第 56 回合 · 回合决策 · 休息' in text
    assert SECRET not in text
    if stage:
        assert '失败阶段：'+stage in text
    else:
        assert '失败阶段' not in text


def test_broken_optional_files_and_legacy_trace_use_only_valid_turn(api, tmp_path):
    folder, req = prepare(tmp_path, dict(kind='decision', chosen='train:1', turn=17),
                          dict(kind='event', chosen=['x'], turn=False), dict(kind='decision', turn=78),
                          dict(kind='input', purpose=['bad']),
                          message='请核对 token=never-send C:\\Users\\私密文件\\state.json\nTraceback (most recent call last):')
    (folder / 'state.json').write_bytes(b'{')
    (folder / 'policy.json').write_bytes(b'[' * 3000)
    (folder / 'plan.json').write_text(json.dumps(dict(strategy_id=ACE, label='x'*300000)), encoding='utf8')
    text = api.dispatch(tmp_path, req)['preview_text']
    assert '最近记录：第 18/78 回合' in text and '耐力训练' in text
    for token in ('策略：', '私密文件', 'never-send', 'Traceback', '第 79 回合'):
        assert token not in text


def test_conflicting_strategy_ids_and_unrecognized_label_are_omitted(api, tmp_path):
    folder, req = prepare(tmp_path, dict(kind='run', message=SECRET))
    write(folder / 'state.json', dict(strategy_id=PARENT, turn=0, entered=False))
    write(folder / 'plan.json', dict(strategy_id=ACE, label=SECRET))
    text = api.dispatch(tmp_path, req)['preview_text']
    assert '策略：' not in text and '第 1/78 回合' not in text and SECRET not in text


@pytest.mark.parametrize('foreign', [dict(run_session_id='round-0001'), dict(scenario='larc'),
                                    dict(endpoint='127.0.0.1:65431')])
def test_foreign_snapshot_never_overrides_bound_trace(api, tmp_path, foreign):
    folder, req = prepare(tmp_path, dict(kind='decision', chosen='train:0', turn=5))
    write(folder / 'state.json', dict(entered=True, turn=25, skills_started=True, **foreign))
    write(folder / 'plan.json', dict(strategy_id=PARENT))
    text = api.dispatch(tmp_path, req)['preview_text']
    assert '第 6/78 回合' in text
    assert '策略：' not in text and '第 26/78 回合' not in text and '失败阶段：' not in text


def test_bound_tail_has_eight_distinct_steps_and_no_raw_addresses(api, tmp_path):
    rows = [dict(kind='decision', chosen='train:2', turn=i) for i in range(12)]
    folder, req = prepare(tmp_path, *rows, rows[-1],
                          message=f'暂停 {RUN} 127.0.0.1:65432 {PARENT} https://example.invalid/detail')
    write(folder / 'state.json', dict(turn=11, strategy_id='unrecognized.'+SECRET))
    text = api.dispatch(tmp_path, req)['preview_text']
    assert text.count('力量训练') == 8 and '第 4 回合' not in text and '第 5 回合' in text
    for token in (RUN, '127.0.0.1', PARENT, 'example.invalid', SECRET):
        assert token not in text


def test_old_acknowledgement_is_not_resubmitted(api, tmp_path):
    folder, req = prepare(tmp_path)
    digest = hashlib.sha256((folder / 'trace.jsonl').read_bytes()).hexdigest()
    old_id = str(uuid.uuid5(uuid.NAMESPACE_URL, f'maauma:uaf:{RUN}:{digest}'))
    old = dict(schema_version=api.SCHEMA, report_id=old_id, payload=api._payload({}, old_id),
               uaf_failure=dict(run=RUN, round=2, at=TIME, trace_sha256=digest),
               acknowledgement=dict(feedback_id=ACK, status='open'))
    api.write_json(api._path(tmp_path, old_id), old)
    assert api.dispatch(tmp_path, req)['acknowledgement']['feedback_id'] == ACK
    assert not api.build_opener.called


@pytest.mark.parametrize('reason,expected', [
    ('商量已发送，五格配色未读全，不重复发送', '失败阶段：商量结果核对'),
    ('商量已发送，五格配色相符，商量剩余次数不符，不重复发送', '失败阶段：商量结果核对'),
    ('未确认竞技详情已打开，已保留当前回合，请从养成主页继续', '失败阶段：竞技详情'),
    ('竞技详情尚未读全，不推测各项目等级', '失败阶段：竞技详情'),
    ('已按要求暂停', '停止类型：收到暂停请求'),
])
def test_ticket_diagnosis_is_bound_to_stop_not_old_action(api, tmp_path, reason, expected):
    folder, req = prepare(tmp_path, dict(kind='input', purpose='consult-result'), message=reason)
    write(folder/'state.json', dict(turn=48, entered=True, username=SECRET,
                                   skills_started=reason=='已按要求暂停'))
    draft = api.dispatch(tmp_path, req)
    assert expected in draft['preview_text']
    assert reason in draft['preview_text']
    assert SECRET not in draft['preview_text'] and draft['network_requests'] == 0
    if reason == '已按要求暂停':
        assert '失败阶段' not in draft['preview_text']
