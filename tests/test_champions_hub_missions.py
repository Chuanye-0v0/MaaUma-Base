"""Unit and end-to-end regressions for claiming daily 2 free tickets in champions_hub."""
import hashlib
import json
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports

EP = '127.0.0.1:16416'


@pytest.fixture(scope="module", autouse=True, params=["backend", "pacer/backend/bridges/skills/backend"])
def selected_backend(request):
    global ChampionsRaceDevice, observe, ChampionsRaceRunner
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("UMA_PUBLIC_ENDPOINT", EP)
        with backend_imports(Path(__file__).resolve().parents[1] / request.param):
            from core.champions_race.live import ChampionsRaceDevice
            from core.champions_race.observer import observe
            from core.champions_race.runner import ChampionsRaceRunner
            yield


class Clock:
    now = 0.0

    def is_set(self):
        return False

    def wait(self, seconds):
        self.now += seconds
        return False


@pytest.fixture
def clock(monkeypatch):
    value = Clock()
    monkeypatch.setattr('time.monotonic', lambda: value.now)
    return value


def _tok(text, bbox, conf=0.99):
    return dict(text=text, bbox=list(bbox), confidence=conf)


def _hub_image(*, red_dot=False, ticket_held=False):
    img = np.full((1280, 720, 3), (145, 125, 120), dtype=np.uint8)
    # Blue ribbon under 限定任务 icon (BGR: H~110)
    img[855:900, 610:705] = (230, 120, 20)
    # Internal red checkmark on clipboard (must NOT trigger red_dot)
    img[836:855, 640:662] = (60, 50, 235)
    if red_dot:
        # Pink/red notification badge at top-right corner of the icon
        cv2.circle(img, (686, 822), 14, (110, 60, 245), -1)
    if ticket_held:
        # Top-right white ticket counter bar
        img[8:42, 525:705] = (250, 250, 250)
        # Purple ticket icon next to 消耗
        img[945:970, 500:530] = (210, 100, 180)
    return img


def _hub_tokens(*, jewel_cost=False, remaining=3):
    toks = [
        _tok('群英联赛', [19, 13, 110, 43]),
        _tok('报名参赛', [296, 908, 423, 939]),
        _tok(f'日可报名次数{remaining}/3', [180, 946, 355, 972]),
        _tok('消耗', [455, 946, 497, 970]),
        _tok('主页', [338, 1242, 381, 1259]),
    ]
    if jewel_cost:
        toks.append(_tok('30', [521, 946, 562, 969]))
    return toks


def _missions_image(*, claim_all_enabled=True, row_claim_enabled=True):
    img = np.full((1280, 720, 3), 240, dtype=np.uint8)
    # Close button (bright white enabled surface)
    img[885:950, 100:320] = (245, 245, 245)
    # Claim-all button
    if claim_all_enabled:
        img[885:950, 395:645] = (30, 215, 90)
        cv2.putText(img, 'CLAIM', (465, 928), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (255, 255, 255), 3)
    else:
        img[885:950, 395:645] = (20, 130, 55)
        cv2.putText(img, 'CLAIM', (465, 928), cv2.FONT_HERSHEY_SIMPLEX, 0.9, (110, 150, 120), 3)
    # Row button
    if row_claim_enabled:
        img[420:475, 555:665] = (30, 215, 90)
        cv2.putText(img, 'OK', (585, 458), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (255, 255, 255), 3)
    else:
        img[420:475, 555:665] = (170, 170, 170)
    return img


def _missions_tokens(*, claimed=False):
    return [
        _tok('限定任务', [295, 311, 426, 348]),
        _tok('【日常】报名参加群英联赛', [169, 401, 449, 428]),
        _tok('已领取' if claimed else '领取', [575, 435, 644, 462]),
        _tok('1/1', [326, 479, 369, 504]),
        _tok('领取期限', [47, 819, 147, 849]),
        _tok('关闭', [161, 900, 242, 939]),
        _tok('一键领取', [460, 901, 580, 936]),
    ]


def _encode(img):
    ok, buf = cv2.imencode('.png', img)
    assert ok
    return buf.tobytes()


def test_hub_detects_red_dot_and_cost_without_false_positive_on_checkmark():
    dot_img = _hub_image(red_dot=True, ticket_held=False)
    dot_obs = observe(_encode(dot_img), dot_img, _hub_tokens(jewel_cost=True, remaining=3))
    assert dot_obs['page'] == 'champions_hub'
    assert dot_obs['missions_icon_present'] is True
    assert dot_obs['missions_red_dot'] is True
    assert dot_obs['hub_entry_cost'] == 'jewels'
    assert dot_obs['hub_ticket_held'] is False
    assert dot_obs['hub_entries_remaining'] == 3
    assert 'open_champions_missions' in dot_obs['actions']

    no_dot_img = _hub_image(red_dot=False, ticket_held=True)
    no_dot_obs = observe(_encode(no_dot_img), no_dot_img, _hub_tokens(jewel_cost=False, remaining=2))
    assert no_dot_obs['page'] == 'champions_hub'
    assert no_dot_obs['missions_icon_present'] is True
    assert no_dot_obs['missions_red_dot'] is False
    assert no_dot_obs['hub_entry_cost'] == 'ticket'
    assert no_dot_obs['hub_ticket_held'] is True
    assert 'open_champions_missions' not in no_dot_obs['actions']


def test_missions_modal_distinguishes_enabled_vs_disabled_claim_all():
    en_img = _missions_image(claim_all_enabled=True, row_claim_enabled=True)
    en_obs = observe(_encode(en_img), en_img, _missions_tokens(claimed=False))
    assert en_obs['page'] == 'champions_missions'
    assert en_obs['claim_enabled'] is True
    assert en_obs['missions_settled'] is False
    assert 'claim_champions_missions' in en_obs['actions']
    assert 'close_champions_missions' in en_obs['actions']

    dis_img = _missions_image(claim_all_enabled=False, row_claim_enabled=False)
    dis_obs = observe(_encode(dis_img), dis_img, _missions_tokens(claimed=True))
    assert dis_obs['page'] == 'champions_missions'
    assert dis_obs['claim_enabled'] is False
    assert dis_obs['claimed_rows'] == 1
    assert dis_obs['missions_settled'] is True
    assert 'claim_champions_missions' not in dis_obs['actions']
    assert 'close_champions_missions' in dis_obs['actions']


def _mission_scenario(output, clock, *, allow_jewels=False, tickets_arrive=True,
                      after_claim_cost=None, receipt_delay=0, skip_popup=False):
    device = ChampionsRaceDevice.__new__(ChampionsRaceDevice)
    device.output_dir = output
    device.endpoint = EP
    device.division = None
    device.horse = None
    device.event = dict(competition='champions_race', division=None)
    device.context = {}
    device.book = {}
    device.match_index = None
    device.adopted = False
    device.max_rounds = 4
    device.allow_final_jewels = False
    device.allow_jewels = allow_jewels
    device.additional_predecessors = {}

    state = dict(
        page='champions_hub',
        round=0,
        tickets=0,
        mission_red_dot=False,
        mission_claimed=False,
        match=1,
        completed=0,
    )
    commands = []
    entry_modes = []
    counter = [0]

    def build_obs():
        role = state['page']
        if role == 'champions_claim_receipt' and state.get('popup_frames', 0):
            state['popup_frames'] -= 1
            role = 'champions_missions'
        if role == 'champions_hub':
            remaining = max(0, 3 - max(0, state['round'] - 1))
            if state['mission_claimed'] and state['round'] == 1 and after_claim_cost:
                cost = after_claim_cost
            elif state['round'] == 0:
                cost = 'free'
            elif state['tickets'] > 0:
                cost = 'ticket'
            else:
                cost = 'jewels'
            return dict(
                page='champions_hub',
                actions={
                    'open_entry': {'point': [360, 920]},
                    'return_home': {'point': [360, 1250]},
                    **(
                        {'open_champions_missions': {'point': [656, 855]}}
                        if state['mission_red_dot'] or cost == 'jewels'
                        else {}
                    ),
                },
                missions_icon_present=True,
                missions_red_dot=state['mission_red_dot'],
                hub_entry_cost=cost,
                hub_ticket_held=cost == 'ticket',
                hub_entries_remaining=remaining,
            )
        if role == 'champions_missions':
            can_claim = not state['mission_claimed'] or state['page'] == 'champions_claim_receipt'
            return dict(
                page='champions_missions',
                claim_enabled=can_claim,
                claimable_rows=1 if can_claim else 0,
                claimed_rows=0 if can_claim else 1,
                missions_settled=not can_claim,
                actions={
                    'close_champions_missions': {'point': [200, 920]},
                    **({'claim_champions_missions': {'point': [520, 920]}} if can_claim else {}),
                },
            )
        if role == 'champions_claim_receipt':
            return dict(
                page='champions_claim_receipt',
                ticket_reward=state['mission_claimed'],
                actions={'close_claim': {'point': [360, 835]}},
            )
        if role == 'champions_entry_confirm':
            if state['round'] == 0:
                res = dict(kind='free', cost=0, free_verified=True)
            elif state['tickets'] > 0:
                res = dict(kind='ticket', cost=1, ticket_verified=True, today_remaining=3)
            else:
                res = dict(kind='jewels', cost=30, jewels_verified=True, today_remaining=1)
            return dict(
                page='champions_entry_confirm',
                entry_resource=res,
                actions={'confirm_entry': {'point': [520, 835]}, 'cancel_entry': {'point': [200, 835]}},
            )
        if role == 'champions_board':
            completed = state['completed']
            cur = state['match']
            return dict(
                page='champions_board',
                table_verified=True,
                unmatched=False,
                completed_matches=completed,
                next_match=cur if completed < 5 else None,
                match_states=['胜利'] * completed + (['正在参赛'] + ['参赛前'] * (4 - completed) if completed < 5 else []),
                actions={('launch_match' if completed < 5 else 'claim_round'): {'point': [360, 1100]}},
            )
        if role == 'champions_round_reward':
            return dict(page='champions_round_reward', actions={'advance_round_reward': {'point': [360, 1000]}})
        if role == 'home':
            return dict(page='home', actions={'open_races': {'point': [520, 1250]}})
        raise AssertionError(role)

    def capture(**kwargs):
        counter[0] += 1
        obs = build_obs()
        if device.match_index and obs['page'] == 'champions_board' and 'launch_match' in obs['actions']:
            obs['actions'][f"launch_match_{device.match_index}"] = obs['actions']['launch_match']
        raw = f'frame-{counter[0]}'.encode()
        device.output_dir.mkdir(parents=True, exist_ok=True)
        path = device.output_dir / f'{100 + counter[0]}.png'
        path.write_bytes(raw)
        obs.update(
            endpoint=EP,
            captured_monotonic=clock.now,
            screenshot_path=str(path),
            frame_sha256=hashlib.sha256(raw).hexdigest(),
            tokens=[],
        )
        path.with_suffix('.json').write_text(json.dumps(obs, ensure_ascii=False), encoding='utf8')
        return obs

    def command(*args):
        assert args[2:5] == ('shell', 'input', 'tap'), args
        action = device.book['stage']
        commands.append(action)
        if action == 'open_champions_missions':
            state['page'] = 'champions_missions'
        elif action == 'claim_champions_missions':
            state['mission_claimed'] = True
            state['mission_red_dot'] = False
            if tickets_arrive:
                state['tickets'] += 2
            state['popup_frames'] = receipt_delay
            state['page'] = 'champions_missions' if skip_popup else 'champions_claim_receipt'
        elif action == 'close_claim':
            if device.output_dir.name.startswith('missions-'):
                state['page'] = 'champions_missions'
            else:
                state['page'] = 'champions_hub'
                state['round'] += 1
                if state['round'] == 1 and not state['mission_claimed']:
                    state['mission_red_dot'] = True
        elif action == 'close_champions_missions':
            state['page'] = 'champions_hub'
        elif action == 'open_entry':
            state['page'] = 'champions_entry_confirm'
        elif action == 'confirm_entry':
            if state['round'] == 0:
                entry_modes.append('free')
            elif state['tickets'] > 0:
                entry_modes.append('ticket')
                state['tickets'] -= 1
            else:
                entry_modes.append('jewels')
            state.update(page='champions_board', completed=0, match=1)
        elif action.startswith('launch_match_'):
            idx = int(action[-1])
            state['completed'] = idx
            state['match'] = min(5, idx + 1)
        elif action == 'claim_round':
            state['page'] = 'champions_round_reward'
        elif action == 'advance_round_reward':
            state['page'] = 'champions_claim_receipt'
        elif action == 'cancel_entry':
            state['page'] = 'champions_hub'
        elif action == 'return_home':
            state['page'] = 'home'
        else:
            raise AssertionError(action)
        return b''

    device.capture = capture
    device.command = command
    return device, state, commands, entry_modes


@pytest.mark.parametrize('allow_jewels', [False, True])
def test_runner_claims_daily_mission_tickets_before_spending_jewels(tmp_path, clock, allow_jewels):
    device, state, commands, entry_modes = _mission_scenario(tmp_path / 'run', clock, allow_jewels=allow_jewels)
    result = ChampionsRaceRunner(device, Mock(), clock, max_rounds=4, allow_jewels=allow_jewels).run()
    assert result['ok'] is True, result
    assert 'open_champions_missions' in commands
    assert 'claim_champions_missions' in commands
    assert 'close_champions_missions' in commands
    if allow_jewels:
        assert entry_modes == ['free', 'ticket', 'ticket', 'jewels']
        assert result['completed_rounds'] == 4
        assert result['resources_used'] == dict(free=1, tickets=2, jewels=30)
    else:
        assert entry_modes == ['free', 'ticket', 'ticket']
        assert result['completed_rounds'] == 3
        assert result['resources_used'] == dict(free=1, tickets=2, jewels=0)
        assert result['skipped'] is True


def test_runner_aborts_instead_of_spending_jewels_if_claimed_tickets_not_arrived(tmp_path, clock):
    device, state, commands, entry_modes = _mission_scenario(
        tmp_path / 'run', clock, allow_jewels=True, tickets_arrive=False
    )
    result = ChampionsRaceRunner(device, Mock(), clock, max_rounds=4, allow_jewels=True).run()
    assert result['ok'] is False
    assert result['reason'] == 'champions_mission_tickets_not_arrived'
    assert entry_modes == ['free']
    assert result['resources_used'] == dict(free=1, tickets=0, jewels=0)


@pytest.mark.parametrize('cost', ['unknown', 'ticket'])
@pytest.mark.parametrize('allow', [True, False])
def test_pending_ticket_does_not_allow_a_paid_confirmation(tmp_path, clock, cost, allow):
    device, _, commands, modes = _mission_scenario(
        tmp_path / 'run', clock, allow_jewels=allow, tickets_arrive=False, after_claim_cost=cost)
    result = ChampionsRaceRunner(device, Mock(), clock, max_rounds=2, allow_jewels=allow).run()
    assert modes == ['free'] and result['jewels_used'] == 0
    assert commands.count('claim_champions_missions') == 1
    assert commands.count('confirm_entry') == 1
    assert result['reason'] == 'champions_mission_tickets_not_arrived'
    assert json.loads((tmp_path / 'run' / 'active.json').read_bytes())['mission_ticket_pending']


@pytest.mark.parametrize('delay,skip', [(1, False), (3, False), (0, True)])
def test_claim_waits_for_receipt_or_settled_missions(tmp_path, clock, delay, skip):
    device, _, commands, modes = _mission_scenario(
        tmp_path / 'run', clock, allow_jewels=True, receipt_delay=delay, skip_popup=skip)
    result = ChampionsRaceRunner(device, Mock(), clock, max_rounds=4, allow_jewels=True).run()
    assert result['ok'], result['reason']
    assert modes == ['free', 'ticket', 'ticket', 'jewels']
    assert commands.count('claim_champions_missions') == 1
    assert commands.count('close_champions_missions') == 1
    assert commands.count('close_claim') == 4 + int(not skip)


def test_unclear_hub_accepts_verified_ticket_and_releases_guard(tmp_path, clock):
    device, _, commands, modes = _mission_scenario(
        tmp_path / 'run', clock, allow_jewels=True, after_claim_cost='unknown')
    result = ChampionsRaceRunner(device, Mock(), clock, max_rounds=4, allow_jewels=True).run()
    assert result['ok'], result['reason']
    assert modes == ['free', 'ticket', 'ticket', 'jewels']
    assert commands.count('claim_champions_missions') == 1
    assert not device.book.get('mission_ticket_pending')


def test_stalled_claim_wait_is_bounded_and_never_replayed(tmp_path, clock):
    device, _, commands, modes = _mission_scenario(
        tmp_path / 'run', clock, allow_jewels=True, receipt_delay=500)
    result = ChampionsRaceRunner(device, Mock(), clock, max_rounds=2, allow_jewels=True).run()
    assert result['reason'] == 'champions_missions_not_settled'
    assert commands.count('claim_champions_missions') == 1 and modes == ['free']
    assert result['jewels_used'] == 0 and clock.now < 60
    book = json.loads((tmp_path / 'run' / 'active.json').read_bytes())
    assert book['mission_ticket_pending']


def test_pending_ticket_blocks_even_a_final_round_paid_quote():
    from core.champions_race.policy import admission_resource

    book = dict(endpoint=EP, rounds=[{}, {}, {}], mission_ticket_pending=True)
    confirm = dict(page='champions_entry_confirm', endpoint=EP)
    paid = dict(confirm, entry_resource=dict(kind='jewels', cost=30, jewels_verified=True))
    with pytest.raises(RuntimeError, match='champions_mission_tickets_not_arrived'):
        admission_resource(paid, book, allow_final_jewels=True)
    ticket = dict(confirm, entry_resource=dict(kind='ticket', cost=1, ticket_verified=True))
    assert admission_resource(ticket, book)['kind'] == 'ticket'
    assert book['mission_ticket_pending']  # Reading the price is not a confirmed entry.
    book.pop('mission_ticket_pending')
    assert admission_resource(paid, book, allow_final_jewels=True)['kind'] == 'jewels'
