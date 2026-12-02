"""Consumed training wipe recovery, with a synthetic portrait frame and fake device."""
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
import hashlib
import json
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'pacer/backend'))

from core.auto_trainer.runtime_control import RunControl
from scripts import career_sieve_cycle as sieve
from scripts.larc_career_freeze_recovery import (
    friendship_freeze_candidate, recover_career_training_freeze, save_friendship_freeze_proof,
)


ENDPOINT = '127.0.0.1:16448'
PERIOD = {'stage': 'classic', 'year_index': 2, 'month': 12, 'half': 'first'}
AFTER = {**PERIOD, 'half': 'second'}


def write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value, ensure_ascii=False), encoding='utf8')


def read(path):
    return json.loads(path.read_text(encoding='utf8'))


def image(path, color):
    path.parent.mkdir(parents=True, exist_ok=True)
    pixels = np.full((1280, 720, 3), color, np.uint8)
    path.write_bytes(cv2.imencode('.png', pixels)[1].tobytes())
    return pixels


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def frozen(tmp_path):
    root = tmp_path/'attempts'/'career'
    output = root/'autonomous_1'
    turn = output/'turn_043'
    source = turn/'decision'/'source.png'
    image(source, 12)
    progress = {'run_session_id': root.name, 'device': ENDPOINT, 'actions_completed': 43, 'next_turn': 44}
    write(root/'progress.json', progress)
    receipt = {'performed': True, 'target': 'speed', 'route_action_receipt_source': {
        'action_id': 'training.execute', 'source_path': str(source), 'source_sha256': sha(source)}}
    write(turn/'action_receipt.json', receipt)
    route = {'schema_version': 'uma.route_transition_session.v1', 'run_session_id': root.name,
             'status': 'tracking', 'current_state': 'training_menu', 'last_action_id': 'training.execute',
             'expected_next_states': ['dialogue','event_choice','loading','main_menu','modal'],
             'observation_sha256': sha(source), 'action_source_sha256': sha(source),
             'mismatch_state': None, 'transition_version': 12}
    write(turn/'route_receipt.json', route)
    write(root/'session/transition_session.json', route)
    reports, frames = [], []
    for i in range(2):
        frame = turn/'after'/f'route_{i}'/'advance_step_001.png'
        image(frame, 220)
        frame_report = frame.parent/'report.json'
        write(frame_report, {'performed_steps': 0, 'route_transition': route, 'step_reports': [{
            'screenshot_path': str(frame), 'result': {'performed': False, 'frame_safety': {
                'source_image_sha256': sha(frame), 'visible_text': '触发\n友情训练！',
                'text_status': 'ok', 'dangerous': False}}}]})
        reports.append({'path': str(frame_report), 'reason': 'route_state_out_of_scope'})
        frames.append(frame)
    report = {'status': 'stopped', 'stop_reason': 'career_transition_no_progress_timeout',
              'run_session_id': root.name, 'device': ENDPOINT, 'output': str(output),
              'consumed_turns_this_run': 43, 'turns': [{'turn_index': 43, 'kind': 'train',
                  'turn_consumed': True, 'pipeline_code': 0, 'output': str(turn), 'execution': receipt,
                  'before': {'remaining_turns': 8, 'period': PERIOD, 'target_text': None}}],
              'route_reports': reports, 'technical_wait_stops': [{
                  'schema_version': 'uma.technical_wait_stop.v1', 'owner': 'career',
                  'run_session_id': root.name, 'turn_index': 44, 'reason': 'career_transition_no_progress_timeout',
                  'event_id': reports[-1]['path']+'#wait_stop_0', 'source_report_path': reports[-1]['path'],
                  'wait': {'phase': 'unknown', 'expired_by': ['idle'], 'idle_elapsed_seconds': 30.609,
                           'idle_limit_seconds': 30}, 'recovery': {'status':'not_attempted'}}]}
    before_identity = {'remaining_turns': 8, 'period': PERIOD, 'target_text': '目标甲'}
    proof = save_friendship_freeze_proof(root, report, header_reader=lambda _: before_identity)
    assert proof and proof['matching_idle_observations'] == 2
    assert friendship_freeze_candidate(root, report)
    report['friendship_freeze_proof'] = proof
    return SimpleNamespace(root=root, output=output, turn=turn, source=source, frames=frames, report=report,
                           progress=progress, receipt=receipt)


class Device:
    address = ENDPOINT

    def __init__(self, *, moving=False):
        self.commands = []
        self.moving = moving
        self.captures = 0

    def connect(self):
        return True

    def screenshot(self, path):
        self.captures += 1
        return image(Path(path), 219 if self.moving and self.captures > 1 else 220)

    def _run(self, *args, **kwargs):
        self.commands.append(args)
        return SimpleNamespace(returncode=0), True

    def close(self):
        pass


def recovery(frozen, device, control, *, danger=False, after=AFTER, remaining=7):
    def reconnect(ctx, folder, **kw):
        assert ctx.run_id == frozen.root.name and ctx.progress == frozen.progress
        assert ctx.port == 16448 and kw['require_existing_career'] is True
        target = folder/'return.png'
        image(target, 77)
        return {'ok': True, 'current_source': str(target)}
    return recover_career_training_freeze(frozen.root, frozen.report, adb_port=16448, authorized=True,
        ordinary_career_opening=True, control=control, friendship_cut_in_only=True,
        adb_factory=lambda: device, safety=SimpleNamespace(analyze=lambda path: SimpleNamespace(
            dangerous=danger, text_status='ok', visible_text='触发\n友情训练！', source_image_sha256=sha(path))),
        reconnect=reconnect, menu_reader=lambda *a, **kw: {'valid_for_training': True, 'state_context': {
            'remaining_turns': remaining, 'period': after, 'target_text': None}},
        header_reader=lambda _: {'remaining_turns': remaining, 'period': after, 'target_text': '目标甲'},
        sleep_fn=lambda _: None)


def test_actual_sieve_entry_recovers_same_attempt_only_once(frozen, monkeypatch):
    # Model normal retention after the proof was sealed.
    frozen.source.unlink()
    frozen.frames[-1].unlink()
    device = Device()
    control = RunControl()
    owner = {'run_id': frozen.root.name, 'run_root': str(frozen.root)}
    data = {sieve.CYCLE: {'phase':'growing'}, 'attempts':[owner], 'status':'running', 'pending_action':None}
    session = SimpleNamespace(data=data, root=frozen.root.parent.parent, config=SimpleNamespace(device_port=16448),
        resume_attempt=lambda: frozen.root, save=lambda: None,
        stop=lambda status, **ev: data.update(status=status, stop=ev))
    calls = []
    def runner(args):
        calls.append((args.run_root, args.max_actions, args._continuation_user_continue))
        assert read(frozen.root/'progress.json') == frozen.progress
        if len(calls) == 1:
            return frozen.report, 2
        return {'status':'batch_limit_reached', 'stop_reason':'batch_limit_reached'}, 0
    engine = sieve.SieveCycle(session, control, runner=runner,
        friendship_recovery=lambda *a, **kw: recovery(frozen, device, control))
    monkeypatch.setattr(engine, '_args', lambda root: SimpleNamespace(
        run_root=root, max_actions=60, execute=True, confirm_token='LARC_AUTONOMY_TEST'))
    monkeypatch.setattr(engine, '_publish_state', lambda status='running': {})
    monkeypatch.setattr(sieve, 'load_for_run', lambda _: SimpleNamespace(record_segment=lambda _: None))
    result = engine.run(resume=True)
    assert result['reason'] == 'batch_limit_reached'
    assert calls == [(frozen.root, 60, True), (frozen.root, 17, False)]
    assert len(data['attempts']) == 1 and owner['ordinary_training_recoveries'][0]['recovery']['ok']
    assert len(device.commands) == 2 and device.commands[0][:3] == ('shell','am','force-stop')
    assert read(frozen.root/'progress.json') == frozen.progress
    assert frozen.report['technical_wait_stops'][0]['recovery']['status'] == 'recovered'


@pytest.mark.parametrize('reason', ['moving','danger','pending','missing_proof'])
def test_no_restart_for_unsafe_or_unproven_state(frozen, reason):
    device = Device(moving=reason=='moving')
    if reason == 'pending':
        write(frozen.root/'session/larc_arc_skills.json', {'stages': {'senior': {'pending_worker':'worker'}}})
    elif reason == 'missing_proof':
        (frozen.output/'friendship_freeze_proof.json').unlink()
    result = recovery(frozen, device, RunControl(), danger=reason=='danger')
    assert not result['ok'] and not device.commands
    assert read(frozen.root/'progress.json') == frozen.progress


def test_unapplied_training_is_not_replayed_or_restarted_again(frozen):
    device = Device()
    result = recovery(frozen, device, RunControl(), after=PERIOD, remaining=8)
    assert result['handled'] and not result['ok'] and len(device.commands) == 2
    assert result['reason'] == 'friendship_freeze_training_outcome_unverified_no_replay'
    assert read(frozen.root/'progress.json') == frozen.progress
    history = read(frozen.root/'session/ordinary_training_freeze_recovery.json')
    assert history['records'][0]['status'] == 'unknown'
    # New invocation has its own valid control, but the unverified restart
    # remains durable. It cannot retry the force-stop or the old training.
    again = recovery(frozen, device, RunControl())
    assert not again['ok'] and len(device.commands) == 2


def test_already_applied_recovery_never_restarts_same_receipt(frozen):
    device = Device()
    assert recovery(frozen, device, RunControl())['ok']
    assert not recovery(frozen, device, RunControl())['ok'] and len(device.commands) == 2
    assert read(frozen.root/'progress.json') == frozen.progress


def test_sieve_recovery_failure_reports_reason_and_preserves_attempt(frozen, monkeypatch):
    owner = {'run_id': frozen.root.name, 'run_root': str(frozen.root)}
    data = {sieve.CYCLE: {'phase':'growing'}, 'attempts':[owner], 'status':'running', 'pending_action':None}
    session = SimpleNamespace(data=data, root=frozen.root.parent.parent, config=SimpleNamespace(device_port=16448),
        resume_attempt=lambda: frozen.root, save=lambda: None,
        stop=lambda status, **ev: data.update(status=status, stop=ev))
    calls = []
    def runner(args):
        calls.append(args.run_root)
        return frozen.report, 2
    engine = sieve.SieveCycle(session, RunControl(), runner=runner,
        friendship_recovery=lambda *a, **kw: {'handled': True, 'ok': False,
            'reason': 'ordinary_training_same_career_resume_unverified'})
    monkeypatch.setattr(engine, '_args', lambda root: SimpleNamespace(
        run_root=root, max_actions=60, execute=True, confirm_token='LARC_AUTONOMY_TEST'))
    monkeypatch.setattr(engine, '_publish_state', lambda status='running': {})
    monkeypatch.setattr(sieve, 'load_for_run', lambda _: SimpleNamespace(record_segment=lambda _: None))
    result = engine.run(resume=True)
    assert result['reason'] == data['stop']['reason'] == 'ordinary_training_same_career_resume_unverified'
    assert calls == [frozen.root] and sieve.sieve_resumable(data)
    assert frozen.report['technical_wait_stops'][0]['recovery']['status'] == 'failed'
    assert read(frozen.root/'progress.json') == frozen.progress
