"""Limited-legend race replays: no device, real accounts, or absolute fixture paths."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

ENDPOINT = '127.0.0.1:65535'
EVENT = dict(course='中京短途赛', opponent='帝王光辉')
HORSE = dict(name='大拓太阳神', score=12000)


class Stop:
    def is_set(self):
        return False

    def wait(self, _):
        return False


def frame(page, *actions, **data):
    return dict(page=page, endpoint=ENDPOINT, actions={a: {} for a in actions}, **data)


def pending(api, tmp_path, stage='run_race'):
    """The initial post-submit capture was already acknowledged but still in transition."""
    source = tmp_path / 'limited_legend'
    race = source / 'race-001'
    (race / 'recovery').mkdir(parents=True)
    write = lambda path, data: path.write_text(json.dumps(data), encoding='utf8')
    write(tmp_path / 'active.json', dict(run=str(source), endpoint=ENDPOINT, stage=stage,
          state='pending', horse=HORSE, event=EVENT, tickets_before=1, tickets_after=1, races=[]))
    write(source / 'context.json', {})
    for index, (action, page) in enumerate([('enter_race', 'unknown'), ('start_race', 'orientation'),
                                            ('run_race', 'animation')]):
        marker = dict(action_id=action, horse=HORSE, event=EVENT, source_frame_sha256=action)
        if action == 'enter_race':
            marker.update(tickets=1, tickets_after=0)
        write(race / (action + '-submitted.json'), marker)
        write(race / f'{index}-receipt.json', dict(action_id=action, source_frame_sha256=action,
                                                   observation=frame(page)))
        if action == stage:
            break
    write(race / 'recovery/last-action.json', dict(action_id=stage, source_frame_sha256=stage,
          source_page='items' if stage == 'enter_race' else 'race_grid',
          execution_status='executed', input_attempts=1, acknowledged_inputs=1))
    device = SimpleNamespace(endpoint=ENDPOINT, horse=None, event=None, output_dir=source,
                             resumed_playback_bound=lambda: False, capture=Mock(), step=Mock())
    runner = api.runner.LimitedLegendRunner(device, lambda _: None, Stop())
    runner.resume_from = source
    return runner, race


def test_bound_playback_after_transition_does_not_enter_again(api, tmp_path):
    runner, race = pending(api, tmp_path)
    (race / 'recovery/last-action.json').write_text(json.dumps(dict(
        action_id='skip_race', execution_status='not_executed', input_attempts=0, acknowledged_inputs=0)))
    runner._acquire()
    runner.current = frame('animation', 'skip_race')
    runner.device.capture.side_effect = [frame('loading'), frame('trophy', 'close_trophy', event=EVENT)]
    runner.device.step.side_effect = [
        dict(observation=frame('rewards', 'continue_rewards')),
        dict(observation=frame('legend', tickets=0, event=EVENT)),
    ]
    runner._resume_submitted_playback()
    assert [c.args[0] for c in runner.device.step.call_args_list] == ['close_trophy', 'continue_rewards']
    assert runner.remaining == 0 and not runner.pending and len(runner.races) == 1


@pytest.mark.parametrize('stage,page,expected', [('enter_race', 'race_ready', 'view_result'),
                                                  ('start_race', 'race_grid', 'run_race')])
def test_resume_exactly_after_the_last_submission(api, tmp_path, stage, page, expected):
    runner, _ = pending(api, tmp_path, stage)
    runner._acquire()
    runner.current = frame(page, expected, event=EVENT, race_horse=HORSE['name'])
    runner.device.step.side_effect = [
        dict(observation=frame('victory', 'continue_victory', victory=True, event=EVENT)),
        dict(observation=frame('rewards', 'continue_rewards')),
        dict(observation=frame('legend', tickets=0, event=EVENT)),
    ]
    runner._resume_submitted_playback()
    assert [c.args[0] for c in runner.device.step.call_args_list] == [expected, 'continue_victory', 'continue_rewards']
    assert runner.remaining == 0 and not runner.pending


@pytest.mark.parametrize('corrupt', ['receipt', 'event', 'uncertain', 'duplicate'])
def test_unverified_transition_cannot_resume(api, tmp_path, corrupt):
    runner, race = pending(api, tmp_path)
    if corrupt == 'receipt':
        (race / '2-receipt.json').write_text('{}')
    elif corrupt == 'event':
        file = race / 'start_race-submitted.json'
        payload = json.loads(file.read_text())
        payload['event'] = dict(EVENT, opponent='另一位')
        file.write_text(json.dumps(payload))
    elif corrupt == 'duplicate':
        (race / 'extra-receipt.json').write_bytes((race / '0-receipt.json').read_bytes())
    else:
        (race / 'recovery/last-action.json').write_text('{"execution_status":"uncertain"}')
    with pytest.raises(RuntimeError, match='resume_entry_unverified'):
        runner._acquire()
    runner.device.step.assert_not_called()


@pytest.mark.parametrize('page', ['race_grid', 'trophy'])
def test_mismatched_identity_never_advances(api, tmp_path, page):
    runner, _ = pending(api, tmp_path, 'start_race' if page == 'race_grid' else 'run_race')
    runner._acquire()
    runner.current = frame(page, 'run_race', 'close_trophy', race_horse='其他马', event={'opponent': '其他对手'})
    with pytest.raises(RuntimeError, match='not_bound'):
        runner._resume_submitted_playback()
    runner.device.step.assert_not_called()


@pytest.mark.parametrize('mode', ['timeout', 'no_button', 'unknown_input', 'unrelated', 'stuck'])
def test_animation_waits_for_natural_finish_once(api, tmp_path, mode):
    runner, _ = pending(api, tmp_path)
    runner._acquire()
    runner.current = frame('animation') if mode == 'no_button' else frame('animation', 'skip_race')
    error = api.timeout('action_readiness_timeout:skip_race')
    error.observation = frame('items' if mode == 'unrelated' else 'animation')
    error.action_outcome = dict(action_id='skip_race', execution_status='not_executed',
                                input_attempts=int(mode == 'unknown_input'), acknowledged_inputs=0)
    runner.device.step.side_effect = error
    runner.device.capture.side_effect = [frame('animation')] * (200 if mode == 'stuck' else 24) + [
        frame('victory', 'continue_victory', victory=True)]
    if mode in {'unknown_input', 'unrelated'}:
        with pytest.raises(api.timeout):
            runner._finish_playback()
        runner.device.capture.assert_not_called()
    elif mode == 'stuck':
        with pytest.raises(RuntimeError, match='race_result_unknown'):
            runner._finish_playback()
        assert runner.device.capture.call_count <= 180
    else:
        runner._finish_playback()
        assert runner.current['page'] == 'victory'
    assert runner.device.step.call_count == int(mode != 'no_button')


def test_grid_long_name_needs_one_highlighted_row(api):
    def token(text, box):
        return dict(text=text, bbox=box, confidence=.99)

    frame = np.full((1280, 720, 3), 160, np.uint8)
    tokens = [token('中京短途赛困难', [311, 77, 479, 102]), token('参赛！', [320, 1140, 405, 1190]),
              token(HORSE['name'], [319, 589, 442, 619])]

    def read():
        return api.observe(cv2.imencode('.png', frame)[1].tobytes(), tokens, event=EVENT)

    assert 'run_race' not in read()['actions']
    frame[589:619, 447:477] = (35, 195, 230)
    assert read()['race_horse'] == HORSE['name']
    tokens.append(token('另一匹', [319, 625, 442, 655]))
    frame[625:655, 447:477] = (35, 195, 230)
    assert 'run_race' not in read()['actions']


@pytest.mark.parametrize('updated', [True, False])
@pytest.mark.parametrize('displayed', [1, 3])
def test_limited_ticket_repaint_is_read_only(api, tmp_path, updated, displayed):
    runner, _ = pending(api, tmp_path)
    runner._acquire()
    runner.current = frame('legend', tickets=displayed, event=EVENT)
    runner.device.capture.return_value = frame('legend', tickets=0 if updated else displayed, event=EVENT)
    if updated:
        runner._record_settlement('victory')
        assert len(runner.races) == 1 and runner.remaining == 0
        assert runner.device.capture.call_count == 1
    else:
        with pytest.raises(RuntimeError, match='ticket_delta_unverified'):
            runner._record_settlement('victory')
        assert runner.pending and not runner.races and runner.device.capture.call_count == 6
    runner.device.step.assert_not_called()


def test_trophy_fast_path_reads_missing_opponent_on_same_frame(api, monkeypatch):
    from core.limited_legend import live
    device = live.LimitedLegendDevice.__new__(live.LimitedLegendDevice)
    device.event, device.horse, device.target_verified = EVENT, HORSE, True
    device.ocr = Mock(side_effect=AssertionError('Unexpected OCR path'))
    image = np.full((1280, 720, 3), 175, dtype=np.uint8)
    raw = cv2.imencode('.png', image)[1].tobytes()
    fast = frame('trophy', 'close_trophy', frame_sha256='static')
    full = frame('trophy', 'close_trophy', event={'opponent': EVENT['opponent']})
    monkeypatch.setattr(live, 'fast_display', lambda *args: fast)
    monkeypatch.setattr('core.legend_race.items.fast_items', lambda *args: None)
    reader = Mock(return_value=full)
    monkeypatch.setattr(live, 'read_observation', reader)
    assert device.read_observation(raw, image, True) is full
    assert reader.call_count == 1
    assert reader.call_args.args[0] == raw and reader.call_args.args[1] is image


def modules():
    from core.action_recovery import ObservationTimeout
    from core.legend_race.observer import observe
    from core.limited_legend import runner
    return SimpleNamespace(runner=runner, timeout=ObservationTimeout, observe=observe)


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def api(request, monkeypatch):
    from _backend_isolation import backend_imports
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
    with backend_imports(Path(__file__).resolve().parents[1] / request.param):
        yield modules()
