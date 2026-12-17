"""Offline match action boundary, transaction lifetime and pre-0.8.2 receipts."""
import hashlib
import json
import time
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(params=['backend', 'pacer/backend/bridges/skills/backend'])
def case(request, tmp_path, monkeypatch, ticket_entry):
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:5555")
    with backend_imports(Path(__file__).resolve().parents[1] / request.param):
        from core import screenshot_retention as retention
        from core.champions_race import resume
        from core.champions_race.live import ChampionsRaceDevice
        from core.champions_race.runner import ChampionsRaceRunner

        pages = [
            ('champions_board', 'launch_match'),
            ('champions_standings', 'continue_standings'),
            ('champions_preview', 'view_match_result'),
            ('champions_outcome', 'dismiss_match_outcome'),
            ('champions_match_result', 'continue_match_result'),
        ]
        if ticket_entry:
            pages.insert(0, ('champions_entry_confirm', 'confirm_entry'))
        device = ChampionsRaceDevice.__new__(ChampionsRaceDevice)
        device.endpoint = '127.0.0.1:5555'
        device.output_dir = tmp_path
        device.horse = device.division = None
        device.event = {'competition': 'champions_race', 'division': None}
        device.context = {}
        device.book = {}
        clock = SimpleNamespace(wait=lambda _: False, is_set=lambda: False)
        actions, packets, frames = [], {}, []

        def capture(**kwargs):
            page, action = pages[len(actions)]
            name = str(1000 + len(frames))
            path = device.output_dir / (name + '.png')
            # Pixels encode a unique frame number only. The recognizer is stubbed.
            raw = cv2.imencode('.png', np.full((3, 3), len(frames), dtype=np.uint8))[1].tobytes()
            path.write_bytes(raw)
            button = {'point': [300, 1100]}
            packet = dict(page=page, endpoint=device.endpoint, event_phase=1, match_index=1,
                          table_verified=True, next_match=1, completed_matches=0,
                          preview={'view_result_locked': False}, screenshot_path=str(path),
                          frame_sha256=hashlib.sha256(raw).hexdigest(), captured_monotonic=time.monotonic(),
                          actions={action: button, action+'_1': button})
            if page == 'champions_entry_confirm':
                packet['entry_resource'] = dict(kind='ticket', cost=1, ticket_verified=True)
            path.with_suffix('.json').write_text(json.dumps(packet), encoding='utf8')
            packets[raw] = deepcopy(packet)
            frames.append(path)
            return packet

        def command(*args):
            assert 'input' in args
            actions.append(pages[len(actions)][1])
            return b''

        device.capture = capture
        device.command = command
        monkeypatch.setattr(resume, 'observe', lambda raw, *args, **kwargs: deepcopy(packets[raw]))
        with retention.ScreenshotSession() as session:
            retention.install_capture_retention(device)
            runner = ChampionsRaceRunner(device, lambda _: None, clock, max_rounds=1)
            runner.current = device.capture()
            runner.book = dict(kind='champions_race', division=None, rounds=[], event_phase=1,
                               resources_used=dict(free=0, tickets=0, jewels=0), device_actions=0)
            if ticket_entry:
                runner._enter()
            else:
                runner._adopt()
            runner._scope(1)
            pairs = []
            for action in ('launch_match', 'continue_standings', 'view_match_result'):
                runner._act(action + '_1')
                pairs.append(tuple(frames[-2:]))
            runner._persist()
            yield SimpleNamespace(session=session, runner=runner, device=device, clock=clock,
                                  resume=resume, retention=retention, pairs=pairs, frames=frames,
                                  actions=actions, root=tmp_path, directory=device.output_dir)


def test_no_archive_retains_action_pairs_until_task_is_settled(case):
    c = case
    for _ in range(2 * c.retention.RECENT_FRAMES):
        c.device.capture()
    assert not c.frames[7].exists()  # ordinary transition frames still roll off
    assert all(path.is_file() for pair in c.pairs for path in pair)
    c.runner._act('dismiss_match_outcome_1')
    assert c.actions == ['launch_match', 'continue_standings', 'view_match_result', 'dismiss_match_outcome']
    c.session.finish({'pending': True}, complete=False)
    assert c.resume.load_pending(c.root, c.device.endpoint)['active_round']['match_index'] == 1
    with c.retention.ScreenshotSession() as reopened:
        reopened.store(c.root)
        assert all(path.is_file() for pair in c.pairs for path in pair)
        reopened.finish({'game_task_complete': True}, complete=True)
    assert not any(path.exists() for path in c.frames)
    assert len(list(c.directory.glob('*-receipt.json'))) == 4


def test_old_missing_after_images_allow_only_verified_outcome_dismissal(case):
    c = case
    for _, path in c.pairs:
        path.unlink()
    book = c.resume.load_pending(c.root, c.device.endpoint)
    assert book['started'] and book['active_round']['match_index'] == 1
    c.runner._act('dismiss_match_outcome_1')
    assert c.actions == ['launch_match', 'continue_standings', 'view_match_result', 'dismiss_match_outcome']
    assert not (c.directory/'confirm_entry-submitted.json').exists()


@pytest.mark.parametrize('damage', ['sidecar', 'hash', 'receipt', 'round', 'admission'])
def test_unverifiable_proofs_never_issue_input(case, damage):
    c = case
    image = c.pairs[0][1]
    if damage == 'hash':
        image.write_bytes(b'corrupt image')
    else:
        image.unlink()
        if damage == 'sidecar':
            image.with_suffix('.json').unlink()
        elif damage == 'receipt':
            receipt = next(f for f in c.directory.glob('*-receipt.json')
                           if json.loads(f.read_bytes())['action_id'] == 'launch_match_1')
            receipt.unlink()
        elif damage == 'round':
            c.runner.book['active_round']['number'] = 2
        else:
            c.runner.book['started'] = False
    with pytest.raises(RuntimeError, match='champions_preview_source_unverified'):
        c.runner._act('dismiss_match_outcome_1')
    assert len(c.actions) == 3
    assert not (c.directory/'dismiss_match_outcome_1-submitted.json').exists()


@pytest.fixture
def ticket_entry():
    return False


@pytest.mark.parametrize('ticket_entry', [True])
def test_old_receipt_fallback_does_not_resubmit_the_ticket(case):
    c = case
    for _, path in c.pairs:
        path.unlink()
    assert c.resume.load_pending(c.root, c.device.endpoint)['resources_used']['tickets'] == 1
    c.runner._act('dismiss_match_outcome_1')
    assert c.actions.count('confirm_entry') == 1
    assert c.actions[-1] == 'dismiss_match_outcome'
    assert c.runner.book['resources_used'] == {'free': 0, 'tickets': 1, 'jewels': 0}
    entry = next(json.loads(f.read_bytes()) for f in c.directory.glob('*-receipt.json')
                 if json.loads(f.read_bytes())['action_id'] == 'confirm_entry')
    Path(entry['observation']['screenshot_path']).unlink()
    with pytest.raises(RuntimeError, match='champions_race_resume_evidence_invalid'):
        c.resume.load_pending(c.root, c.device.endpoint)
