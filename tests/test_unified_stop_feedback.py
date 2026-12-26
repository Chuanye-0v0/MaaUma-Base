"""Synthetic failures: no game, network, user configuration or stored reports."""
import base64
import hashlib
import io
import json
from pathlib import Path
import shutil
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
RUN = '12345-20261001-120000-123'
STAMP = '2026-10-01 12:00:00'
ACK = 'BF-12345678-1234-1234-1234-1234567890ab'


def picture(ext='.png', shade=90):
    return cv2.imencode(ext, np.full((640, 360, 3), shade, dtype=np.uint8))[1].tobytes()


def put(path, doc):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(doc, ensure_ascii=False), encoding='utf-8')


def job(root, worker, result, name='job-123', *, enabled=True, input_after=False):
    from core import task_failure_frame
    from core.screenshot_retention import install_capture_retention, ScreenshotSession

    folder = root / 'runs/jobs' / name
    folder.mkdir(parents=True)
    flag = task_failure_frame.begin(enabled)
    with ScreenshotSession() as session:
        device = SimpleNamespace(output_dir=folder, command=lambda *args: picture(),
                                 step=lambda: None, capture=lambda: None)
        install_capture_retention(device)
        device.command('-s', 'dummy', 'exec-out', 'screencap', '-p')
        if input_after:
            device.command('shell', 'input', 'tap')
        session.finish(result, complete=result.get('ok') is True)
    task_failure_frame.finish(flag, folder, result)
    put(folder/'result.json', result)
    worker.record_task_failure(root, 'seed_cycle', result, name)
    return folder


def fake_http(calls):
    def receive(req, timeout):
        calls.append(json.loads(req.data))
        return io.BytesIO(json.dumps({'ok': True, 'feedback_id': ACK, 'status': 'open'}).encode())
    return SimpleNamespace(open=receive)


def submit_args(preview, image):
    result = {'action': 'submit', 'report_id': preview['report_id'], 'include_screenshot': image,
              'preview_sha256': preview['preview_sha256']}
    if image:
        result['screenshot_sha256'] = preview['image']['sha256']
    return result


@pytest.mark.parametrize('attach', [True, False])
def test_seed_cycle_private_preview_and_explicit_consent(tmp_path, attach):
    with backend_imports(ROOT/'backend'):
        from desktop import maauma_error_feedback as f
        result = dict(ok=False, kind='seed_cycle', reason='task_entry_page_unverified:unknown',
                      seed_round=2, seed_total=3, seed_phase='harvest', error='password=do-not-copy')
        directory = job(tmp_path, f, result)
        (directory/'events.jsonl').write_text('{"phase":"seed_cycle","message":"account private"}\n', encoding='utf8')
        calls = []
        with patch.object(f, 'build_opener', return_value=fake_http(calls)):
            req = {'action': 'prepare_task_failure', 'app_version': '0.8.18'}
            preview = f.dispatch(tmp_path, req)
            assert not calls and preview['include_screenshot_default'] is False
            assert preview['network_requests'] == 0
            assert '第 2/3 轮 · 收菜与因子' in preview['preview_text']
            assert '未提供' not in preview['preview_text'] and 'do-not-copy' not in preview['preview_text']
            image = preview['image']
            assert image['media_type'] == 'image/jpeg'
            assert base64.b64decode(image['data_base64']) == (directory/'failure.jpg').read_bytes()
            ack = f.dispatch(tmp_path, submit_args(preview, attach))
            assert ack['feedback_id'] == ACK and ack['submission_confirmed']
            assert ack['screenshot_count'] == int(attach)
            assert f.dispatch(tmp_path, submit_args(preview, attach))['idempotent']
            assert f.dispatch(tmp_path, req)['acknowledgement']['feedback_id'] == ACK
        assert len(calls) == 1 and calls[0]['area'] == '日活停机报告'
        if attach:
            assert calls[0]['attachment'] == {'name':'runtime-stop.jpg', 'media_type':'image/jpeg',
                                              'data_base64':image['data_base64']}
        else:
            assert 'attachment' not in calls[0]
        for hidden in ('private', 'do-not-copy', 'failure.jpg', 'frame_sha256'):
            assert hidden not in json.dumps(calls[0])


@pytest.mark.parametrize('reason,enabled,acted', [
    ('operator_stop', True, False), ('login_required', True, False), ('seed_current_account_changed', True, False),
    ('failed', False, False), ('failed', True, True), ('success', True, False)])
def test_daily_skip_unsafe_or_stale_frame(tmp_path, reason, enabled, acted):
    with backend_imports(ROOT/'backend'):
        from desktop import maauma_error_feedback as f
        result = dict(ok=reason=='success', reason=reason)
        folder = job(tmp_path, f, result, enabled=enabled, input_after=acted)
        assert not (folder/'failure.jpg').exists() and 'failure_frame' not in result


def test_job_bound_no_stale_or_arbitrary_upload(tmp_path):
    with backend_imports(ROOT/'backend'):
        from desktop import maauma_error_feedback as f
        old = job(tmp_path, f, dict(ok=False, reason='failed'))
        put(old/'events.jsonl', {'phase':'seed_cycle', 'message':'种马 1/3：开种'})
        preview = f.prepare_task_failure(tmp_path, {})
        assert '第 1/3 轮 · 开种' in preview['preview_text']
        job(tmp_path, f, dict(ok=False, reason='login_required'), 'job-new')
        assert f.prepare_task_failure(tmp_path, {})['image'] is None
        (old/'failure.jpg').write_bytes(picture('.jpg', 100))
        with patch.object(f, 'build_opener') as network:
            args = submit_args(preview, True)
            for bad in [args, dict(args, screenshot_sha256='f'*64), dict(args, include_screenshot='true'),
                        dict(args, attachment='bad'), dict(args, preview_sha256='0'*64)]:
                with pytest.raises(f.FeedbackError):
                    f.dispatch(tmp_path, bad)
            network.assert_not_called()


def setup_uaf(root, *, name='000008-hold.jpg'):
    folder = root / 'pacer/runs/uaf-cn' / RUN / 'round-0002'
    (folder/'frames').mkdir(parents=True)
    (folder/'frames/000008-hold.jpg').write_bytes(picture('.jpg'))
    lines = [dict(kind='decision', chosen='speed', turn=17, message='do-not-copy'),
             dict(kind='pause', at=STAMP, frame=name, message='测试暂停 token=privatevalue')]
    (folder/'trace.jsonl').write_text(''.join(json.dumps(line)+'\n' for line in lines), encoding='utf8')
    req = dict(action='prepare_uaf_failure', run_id=RUN, round=2, paused_at=STAMP, app_version='0.8.18')
    return folder, req


def test_uaf_uses_only_displayed_round_and_last_pause(tmp_path):
    with backend_imports(ROOT/'backend'):
        from desktop import maauma_error_feedback as f
        folder, req = setup_uaf(tmp_path)
        with patch.object(f, 'build_opener') as network:
            preview = f.dispatch(tmp_path, req)
            assert preview['image'] and '第 2 局' in preview['preview_text'] and 'speed' in preview['preview_text']
            for forbidden in (RUN, 'do-not-copy', 'privatevalue', 'round-0002'):
                assert forbidden not in preview['preview_text']
            for bad in [dict(req,round=1), dict(req,round=False),dict(req,run_id='../other'),dict(req,paused_at='different')]:
                with pytest.raises(f.FeedbackError):
                    f.dispatch(tmp_path,bad)
            with (folder/'trace.jsonl').open('a', encoding='utf8') as log:
                log.write('{"kind":"return"}\n')
            with pytest.raises(f.FeedbackError):
                f.dispatch(tmp_path,req)
            with pytest.raises(f.FeedbackError):
                f.dispatch(tmp_path,submit_args(preview,True))
            network.assert_not_called()


@pytest.mark.parametrize('name', [None,'../000008-hold.jpg','000008-ctx-hold.jpg','000003-hold.jpg'])
def test_uaf_text_still_works_without_this_frame(tmp_path, name):
    with backend_imports(ROOT/'backend'):
        from desktop import maauma_error_feedback as f
        _, req = setup_uaf(tmp_path, name=name)
        preview = f.dispatch(tmp_path,req)
        assert preview['image'] is None
        calls = []
        with patch.object(f,'build_opener',return_value=fake_http(calls)):
            f.dispatch(tmp_path,submit_args(preview,False))
        assert 'attachment' not in calls[0] and calls[0]['area']=='Pacer 停机报告'


def test_pacer_original_stop_manifest_text_optional_picture_and_retry(tmp_path):
    with backend_imports(ROOT/'pacer/backend'):
        from desktop import runtime_stop_reports as p
        from desktop import pacer_stop_context
        put(tmp_path/'maauma-suite.json', {})
        helper = tmp_path/'backend/desktop/maauma_error_feedback.py'
        helper.parent.mkdir(parents=True)
        shutil.copyfile(ROOT/'backend/desktop/maauma_error_feedback.py',helper)
        host = SimpleNamespace(umaa_root=tmp_path/'backend')
        run = tmp_path/'pacer/runs/test-arc'
        loc = run/'session/stop_diagnostic'
        jpeg = picture('.jpg')
        meta = dict(schema_version='uma.stop_diagnostic.v1', run_id=run.name, status='ready',
                    scope='game_screen_at_abnormal_stop', reason='reader_timeout', segment_id='autonomous_013',
                    source_run_session_id=run.name, image_sha256=hashlib.sha256(jpeg).hexdigest(),
                    width=360,height=640,stop_recorded_at='2026-10-01T00:00:00+00:00',captured_at='2026-10-01T00:00:00+00:00')
        put(loc/'manifest.json',meta)
        (loc/'stop.jpg').write_bytes(jpeg)
        outer = dict(selection_scope='current_attempt',current_stop_context={'reason':meta['reason'],'step':'training'},
                     last_segment_result={'segment_id':meta['segment_id']})
        segment = run/meta['segment_id']
        put(segment/'summary.json',dict(output=str(segment),run_session_id=run.name,stop_reason=meta['reason']))
        with patch.object(p,'_resolve',return_value=({},run)), patch.object(pacer_stop_context,'for_report',return_value=outer), \
                patch.object(p.feedback,'_send',return_value=ACK) as sender:
            args = dict(mode='career',run_id=run.name)
            evidence = p.evidence_for_host(host,args)
            assert evidence['image'] and not evidence['include_screenshot_default']
            args.update(app_version='0.8.18',message='暂停',stack_trace='token=do-not-copy',context=evidence['context'])
            text = p.prepare_for_host(host,args)
            image = p.prepare_for_host(host,dict(args,include_screenshot=True))
            assert text['screenshot_count']==0 and image['screenshot_count']==1
            assert '当前步骤 · training' in text['preview_text'] and '停止原因：reader_timeout' in text['preview_text']
            assert image['screenshot_sha256']==meta['image_sha256']
            assert text['preview_text']==image['preview_text'] and 'do-not-copy' not in image['preview_text']
            sender.assert_not_called()
            (loc/'stop.jpg').write_bytes(picture('.jpg',110))
            assert not p.prepare_for_host(host,dict(args,include_screenshot=True))['ok']
            submit = dict(report_id=image['report_id'])
            ack = p.submit_for_host(host,submit)
            assert ack['feedback_id']==ACK and ack['screenshot_count']==1
            assert p.submit_for_host(host,submit)['idempotent'] and sender.call_count==1
            assert p.submit_for_host(host,dict(report_id=text['report_id']))['feedback_id']==ACK
            (loc/'stop.jpg').write_bytes(jpeg)
            assert p.prepare_for_host(host,args)['acknowledgement']['screenshot_count']==1
            assert sender.call_count==1
            payload = json.loads(sender.call_args.args[0])
            assert payload['area']=='Pacer 停机报告'
            assert base64.b64decode(payload['attachment']['data_base64'])==jpeg


def test_click_never_sends_secret_fields_when_spool_write_fails(tmp_path):
    with backend_imports(ROOT/'backend'):
        from desktop import maauma_error_feedback as f
        job(tmp_path, f, dict(ok=False, reason='unknown',error='CDK=privatevalue UID=123456789 昵称=changed'))
        preview=f.prepare_task_failure(tmp_path, {})
        for item in ('privatevalue','123456789','changed'):
            assert item not in preview['preview_text']
        calls=[]
        with patch.object(f,'build_opener',return_value=fake_http(calls)), patch.object(f,'write_json',side_effect=OSError()):
            result=f.dispatch(tmp_path,submit_args(preview,False))
        assert result['feedback_id']==ACK and result['submission_confirmed'] and len(calls)==1
        assert 'attachment' not in calls[0]


def test_old_failure_without_frame_does_not_search_neighbor(tmp_path):
    with backend_imports(ROOT/'backend'):
        from desktop import maauma_error_feedback as f
        job(tmp_path, f, dict(ok=False,reason='failed'), 'job-neighbor')
        f.record_task_failure(tmp_path, 'seed_cycle',dict(ok=False,reason='task_entry_page_unverified:unknown'),'job-legacy')
        preview = f.prepare_task_failure(tmp_path,{})
        assert preview['image'] is None and 'job-legacy' in preview['preview_text']
        calls=[]
        with patch.object(f,'build_opener',return_value=fake_http(calls)):
            result=f.dispatch(tmp_path,submit_args(preview,False))
        assert result['screenshot_count']==0 and len(calls)==1


def test_uaf_uploaded_bytes_match_preview_and_old_receipt(tmp_path):
    with backend_imports(ROOT/'backend'):
        from desktop import maauma_error_feedback as f
        _, req=setup_uaf(tmp_path)
        preview=f.dispatch(tmp_path,req)
        calls=[]
        with patch.object(f,'build_opener',return_value=fake_http(calls)):
            result=f.dispatch(tmp_path,submit_args(preview,True))
            assert result['feedback_id']==ACK and len(calls)==1
            assert calls[0]['attachment']['data_base64']==preview['image']['data_base64']
            assert f.dispatch(tmp_path,req)['acknowledgement']['feedback_id']==ACK
