"""Offline observation replays through the real daily runners and action boundaries."""
import json
from pathlib import Path
from unittest.mock import Mock, call

import pytest

from _backend_isolation import backend_imports


REPO = Path(__file__).resolve().parents[1]
ENDPOINT = '127.0.0.1:16384'
EVENT = {'course': 'Replay course', 'opponent': 'Replay opponent'}
HORSE = {'name': 'Replay horse', 'score': 12000, 'surface': 'A', 'distance': 'A'}


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def selected_backend(request, monkeypatch):
    with backend_imports(REPO / request.param):
        monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', ENDPOINT)
        yield


class Replay:
    """Synthetic acquisition clock and transport. Every input is a mock call."""

    def __init__(self, monkeypatch):
        import time

        self.now = 100.0
        self.frames = iter(())
        self.trailing = None
        self.captures = []
        monkeypatch.setattr(time, 'monotonic', lambda: self.now)

    def is_set(self):
        return False

    def wait(self, seconds):
        self.now += seconds
        return False

    def load(self, frames, *, trailing=None):
        self.frames = iter(frames)
        self.trailing = trailing

    def capture(self, **_kwargs):
        assert len(self.captures) < 200, 'unbounded replay capture loop'
        frame = next(self.frames, self.trailing)
        assert frame is not None, 'unexpected capture after replay exhausted'
        observed = dict(frame, captured_monotonic=self.now,
                        frame_sha256=f'{len(self.captures) + 1:064x}')
        self.captures.append(observed)
        return observed


def frame(page, actions=None, **fields):
    return dict(page=page, endpoint=ENDPOINT,
                actions={action: {'point': list(point)} for action, point in (actions or {}).items()},
                **fields)


def tap(x, y):
    return call('-s', ENDPOINT, 'shell', 'input', 'tap', str(x), str(y))


def selection():
    return frame('selection', {'horse_0': (120, 400), 'confirm_selected': (360, 1100)},
                 selected=0, candidates=[dict(score=HORSE['score'], column=0,
                                              row_y=400, portrait='0' * 64)],
                 name=HORSE['name'], surface='A', distance='A',
                 grid_geometry_verified=True, filter_off=True,
                 sort_field='评价', direction='降序', at_top=True)


@pytest.fixture
def legend(selected_backend, tmp_path, monkeypatch):
    from core.daily_legend.live import DailyLegendDevice
    from core.daily_legend.runner import DailyLegendRunner

    replay = Replay(monkeypatch)
    device = DailyLegendDevice.__new__(DailyLegendDevice)
    device.endpoint = ENDPOINT
    device.output_dir = tmp_path / 'legend'
    device.output_dir.mkdir()
    device.event, device.horse = EVENT.copy(), HORSE.copy()
    device.target, device.target_verified = {'name': EVENT['opponent'], 'number': 22}, True
    device.capture, device.command = replay.capture, Mock()
    runner = DailyLegendRunner(device, Mock(), replay)
    replay.load([selection()])
    runner.current = replay.capture()
    runner.event, runner.seen_event = EVENT.copy(), EVENT.copy()
    runner.initial_tickets = runner.remaining = 3
    runner._acquire()
    # Stop this replay at the selected-horse submission boundary.
    runner._enter_from_lineup = Mock()
    legend_frame = frame('legend', {'open_details': (360, 900)}, event=EVENT, tickets=3)
    details = frame('details', {'open_selection': (360, 1000)}, event=EVENT)
    selected = selection()
    reselect = [legend_frame, details, details, details, selected, selected, selected, selected]
    return runner, replay, legend_frame, reselect


@pytest.mark.parametrize('drifts_again', [False, True])
def test_legend_selection_to_legend_recovers_at_most_once(legend, drifts_again):
    from core.action_recovery import ReobserveRequired

    runner, replay, legend_frame, reselection = legend
    device = runner.device
    marker = device.output_dir / 'confirm_selected-submitted.json'
    recovery = device.output_dir / 'recovery' / 'last-action.json'
    choose = runner._choose

    def rechoose():
        outcome = json.loads(recovery.read_text(encoding='utf8'))
        assert outcome['action_id'] == 'confirm_selected'
        assert outcome['observed_page'] == 'legend'
        assert outcome['execution_status'] == 'not_executed'
        assert outcome['input_attempts'] == outcome['acknowledged_inputs'] == 0
        assert not marker.exists()
        device.command.assert_not_called()
        assert device.horse is None
        choose()

    runner._choose = Mock(side_effect=rechoose)
    after = [legend_frame] * 3 if drifts_again else [selection(), frame('lineup')]
    replay.load([legend_frame] * 3 + reselection + after)

    if drifts_again:
        with pytest.raises(ReobserveRequired) as caught:
            runner._enter()
        assert caught.value.action_outcome['input_attempts'] == 0
        assert not marker.exists()
        runner._enter_from_lineup.assert_not_called()
    else:
        runner._enter()
        assert runner.current['page'] == 'lineup'
        assert marker.exists()
        runner._enter_from_lineup.assert_called_once_with()
    runner._choose.assert_called_once_with()
    expected = [tap(360, 900), tap(360, 1000), tap(120, 400)]
    if not drifts_again:
        expected.append(tap(360, 1100))
    assert device.command.call_args_list == expected
    assert runner.actions == len(expected)

    if not drifts_again:
        # A later drift cannot authorize reselection or repeat a submission
        # whose durable marker already exists.
        submitted = marker.read_bytes()
        replay.load([selection()] + [legend_frame] * 3)
        runner.current = replay.capture()
        with pytest.raises(ReobserveRequired) as caught:
            runner._enter()
        assert caught.value.action_outcome['input_attempts'] == 0
        assert marker.read_bytes() == submitted
        assert device.command.call_args_list == expected
        runner._choose.assert_called_once_with()
        runner._enter_from_lineup.assert_called_once_with()


def test_legend_uncertain_confirmation_cannot_replay(legend):
    runner, replay, _, _ = legend
    device = runner.device
    marker = device.output_dir / 'confirm_selected-submitted.json'
    replay.load([selection()])
    device.command.side_effect = RuntimeError('input acknowledgement lost')
    runner._choose = Mock()
    with pytest.raises(RuntimeError, match='input acknowledgement lost') as caught:
        runner._enter()
    assert caught.value.action_outcome['execution_status'] == 'uncertain'
    assert caught.value.action_outcome['input_attempts'] == 1
    assert marker.exists()
    device.command.assert_called_once_with(*tap(360, 1100).args)
    runner._choose.assert_not_called()
    runner._enter_from_lineup.assert_not_called()
    submitted = marker.read_bytes()
    device.command.side_effect = None
    replay.load([selection()])
    with pytest.raises(RuntimeError, match='already_submitted') as caught:
        runner._enter()
    assert caught.value.action_outcome['input_attempts'] == 0
    assert marker.read_bytes() == submitted
    device.command.assert_called_once_with(*tap(360, 1100).args)


@pytest.mark.parametrize('outcome', ['settled', 'timeout', 'unverified_tickets'])
def test_activities_multi_rewards_drift_requires_confirmed_settlement(
        selected_backend, tmp_path, monkeypatch, outcome):
    from core.daily_tasks.live import DailyDevice
    from core.daily_tasks.runner import DailyTasksRunner

    replay = Replay(monkeypatch)
    device = DailyDevice.__new__(DailyDevice)
    device.endpoint = ENDPOINT
    device.output_dir = tmp_path / 'activities'
    device.output_dir.mkdir()
    device.context = {}
    device.capture, device.command = replay.capture, Mock()
    runner = DailyTasksRunner(device, Mock(), replay)

    home = frame('home', {'open_races': (100, 1200)})
    races = frame('races', {'open_schedule': (200, 900)})
    schedule = frame('schedule', {'open_daily_races': (300, 800)})
    daily_races = frame('daily_races', tickets=6)
    multi_confirm = frame('multi_confirm', {'enter_multi': (360, 1000)},
                          tickets=6, tickets_after=0, count=6, maximum=6)
    rewards = frame('multi_rewards', {'close_multi_rewards': (360, 1180)})
    drift = frame('multi_rewards', {'close_multi_rewards': (369, 1189)})
    unknown = frame('unknown')
    summary = frame('daily_races', {'return_home': (100, 1200)},
                    tickets=None if outcome == 'unverified_tickets' else 0)

    def select():
        # Begin after the separate, already-verified horse-selection flow.
        assert runner.current['page'] == 'daily_races'
        device.context.update(course='月光奖', difficulty='困难', tickets=6,
                              horse=HORSE.copy(), selection_confirmed=True,
                              multi_enabled=True, pending=False)
        device.save_context()
        runner.current = device.capture()

    runner._select = Mock(side_effect=select)
    common = [home, home, races, races, schedule, schedule, daily_races,
              multi_confirm, multi_confirm, rewards, rewards, drift, unknown]
    final_frames = {'settled': [summary, summary, home, home, home],
                    'timeout': [], 'unverified_tickets': [summary]}
    replay.load(common + final_frames[outcome], trailing=unknown if outcome == 'timeout' else None)

    def capture(**kwargs):
        observed = replay.capture(**kwargs)
        settling_page = (observed['page'] in {'multi_rewards', 'unknown'}
                         or (observed['page'] == 'daily_races' and observed.get('tickets') != 6))
        if settling_page and runner.completed == 0:
            assert device.context['pending'] is True
        return observed

    device.capture = capture
    result = runner.run(races=True, rewards=False)
    runner._select.assert_called_once_with()
    receipts = [json.loads(path.read_text(encoding='utf8'))
                for path in device.output_dir.glob('*-receipt.json')]
    close_receipts = [receipt for receipt in receipts if receipt['action_id'] == 'close_multi_rewards']
    assert len(close_receipts) == 1, result
    close, = close_receipts
    assert len(close['dismiss_attempts']) == 1
    assert close['dismiss_attempts'][0]['acknowledged'] is True
    assert close['dismiss_attempts'][0]['point'] == [360, 1180]
    assert sum(receipt['action_id'] == 'enter_multi' for receipt in receipts) == 1
    expected = [tap(100, 1200), tap(200, 900), tap(300, 800),
                tap(360, 1000), tap(360, 1180)]
    saved = json.loads((device.output_dir / 'context.json').read_text(encoding='utf8'))
    journal = device.output_dir.parent / 'active.json'
    if outcome == 'settled':
        assert close['observation']['page'] == 'daily_races'
        assert close['observation']['tickets'] == 0
        assert result['ok'] is True
        assert result['completed_races'] == 6
        assert result['pending_race'] is saved['pending'] is False
        assert saved['tickets'] == 0 and saved['selection_confirmed'] is False
        assert result['last_observation']['page'] == 'home'
        assert not journal.exists()
        expected.append(tap(100, 1200))
    else:
        page = 'unknown' if outcome == 'timeout' else 'daily_races'
        reason = 'daily_transition_timeout' if outcome == 'timeout' else 'daily_ticket_delta_unverified'
        assert close['observation']['page'] == page
        assert result['ok'] is False and result['reason'] == reason
        assert result['completed_races'] == 0
        assert result['pending_race'] is saved['pending'] is True
        assert saved['tickets'] == 6 and saved['tickets_after'] == 0
        assert saved['selection_confirmed'] is True
        assert result['last_observation']['page'] == page
        assert journal.exists()
    assert device.command.call_args_list == expected
    assert result['device_actions'] == len(expected)
