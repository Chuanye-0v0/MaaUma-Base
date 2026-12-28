"""L'Arc setup may dismiss a verified guide without advancing the page below."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture
def opening(monkeypatch):
    with backend_imports(Path(__file__).resolve().parents[1] / 'pacer/backend',
                         ('core', 'desktop', 'scripts', 'config', 'bridges')):
        from core.auto_trainer import cut_restart_route as route
        from core.auto_trainer.cut_farming import CutFarmingConfig
        from core.career_runtime import modals
        from scripts.larc_ordinary_start import start_preselected_ordinary_career

        monkeypatch.setattr(route, 'button_boxes', lambda image: [(40, 1020, 120, 80)])
        monkeypatch.setattr(route, 'global_home_portal_point', lambda image: None)
        yield SimpleNamespace(route=route, config=CutFarmingConfig('103102'), modals=modals,
                              start=start_preselected_ordinary_career)


@pytest.mark.parametrize('scale', [1, 2])
def test_verified_guide_precedes_pick_and_outfit_backtrack(opening, tmp_path, monkeypatch, scale):
    from bridges.skills.backend.core import passive_tutorial
    from core.auto_trainer import cut_condition_probe

    im = np.full((1280, 720, 3), 165, np.uint8)
    cv2.circle(im, (360, 1156), 5, (24, 222, 156), -1)
    im[1174:1240, 540:700] = 245
    im[1194:1218, 595:645] = (20, 52, 110)
    buttons = np.random.default_rng(55).integers(0, 256, (2, 62, 240, 3), np.uint8)
    im[1176:1238, 241:481] = buttons[0]
    monkeypatch.setattr(passive_tutorial, 'button_template', lambda name: buttons[int(name == 'continue')])
    path = tmp_path / 'guide.png'
    assert cv2.imwrite(str(path), cv2.resize(im, (720 * scale, 1280 * scale), interpolation=cv2.INTER_NEAREST))
    # The illustration and underlying page have controls of their own.
    labels = [('协助卡编成', 140, 180), ('返回', 70, 1040), ('关闭', 320, 1190), ('帮助', 595, 1190)]
    rows = [([(x, y), (x+70, y+28)], text, .85 if text == '帮助' else .99) for text, x, y in labels]
    reader = Mock(return_value=rows)
    monkeypatch.setattr(cut_condition_probe, '_default_ocr_reader', lambda: SimpleNamespace(read_regions=reader))
    parents, deck = Mock(complete=False), Mock()

    def route_factory(session, perceptor, **kwargs):
        return lambda *args, **kw: perceptor(path, config=session.config, phase='setup', parent_picker=parents,
                                             support_preparation=deck)

    seen = opening.start(SimpleNamespace(port=16384), tmp_path, trainee_name='艾尼斯风神',
                         trainee_variant='103102', setup={}, d1_root=tmp_path, route_factory=route_factory)
    assert seen['state'] == 'dismiss_passive_tutorial'
    assert seen['center'] == [361 * scale, 1207 * scale]
    assert seen['guide']['button'] == '关闭' and seen['next_phase'] == 'setup'
    reader.assert_called_once()
    parents.analyze.assert_not_called()
    deck.analyze.assert_not_called()

    # A weak confirmation label still blocks the guide. It cannot authorize
    # a normal setup action, whose original threshold is .90.
    rows[:] = [rows[-1], ([(184, 800), (280, 836)], '确认', .75)]
    blocked = opening.route.analyze_restart_frame(path, config=opening.config, phase='setup', reader=reader)
    assert blocked['state'] == 'unknown' and blocked['ocr_text'] == ''
    assert blocked['reason'] == 'tutorial_footer_unreadable' and 'center' not in blocked


@pytest.mark.parametrize('phase, flags, text', [
    ('setup', {}, '购买商品'), ('setup', {'abandon_pending': True}, ''),
    ('starting', {}, ''), ('opening', {}, ''), ('refill', {}, ''), ('refill_return', {}, ''),
    ('setup', {'support_start_verified': True}, ''), ('setup', {'ordinary_start_verified': True}, ''),
])
def test_guide_is_not_used_for_pending_or_sensitive_inputs(opening, tmp_path, monkeypatch, phase, flags, text):
    route = opening.route
    path = tmp_path / 'frame.png'
    assert cv2.imwrite(str(path), np.full((1280, 720, 3), 165, np.uint8))
    detect = Mock(side_effect=AssertionError('out of scope'))
    monkeypatch.setattr(opening.modals, 'passive_guide', detect)
    monkeypatch.setattr(route, 'analyze_tp_refill', lambda *a, **kw: None)
    monkeypatch.setattr(route, '_foreground', lambda *a, **kw: None)
    rows = [([(240, 880), (400, 915)], text, .99)] if text else []
    seen = route.analyze_restart_frame(path, config=opening.config, phase=phase, reader=lambda _: rows, **flags)
    assert seen['state'] == 'unknown'
    if text:
        assert seen['reason'] == 'resource_action_outside_cut_scope'
    detect.assert_not_called()


def _run(opening, tmp_path, monkeypatch, pages, *, sent=True):
    route = opening.route
    session = SimpleNamespace(config=opening.config, data={'status': 'running'},
                              remaining_resources=lambda: {}, save=lambda: None)
    frames = Mock(adb=SimpleNamespace())
    frames.connect.return_value = True
    frames.tap.return_value = sent
    clock = [0.]
    submitted = []

    def screenshot(path):
        Path(path).write_bytes(str(frames.screenshot.call_count).encode())
        return True

    def read(path, **kwargs):
        page = pages.pop(0)
        if type(page) is int:
            guide = dict(page_index=page, page_count=3, content_key=f'page:{page}')
            return dict(state='dismiss_passive_tutorial', center=[360, 1200], guide=guide, next_phase='setup')
        if page == 'unknown':
            return dict(state='unknown', reason='restart_page_unrecognized')
        if page == 'done':
            return dict(state='existing_career_handoff')
        return dict(state=page, center=[360, 1080], next_phase='setup')

    frames.screenshot.side_effect = screenshot
    monkeypatch.setattr(route, 'ExecutionFrames', lambda _: frames)
    monkeypatch.setattr(route, 'target_from_profile', lambda _: None)
    restart = route.CutRestartRoute(session, adb_factory=lambda _: None, perceptor=read,
                                    sleep=lambda seconds: clock.__setitem__(0, clock[0] + seconds),
                                    clock=lambda: clock[0], on_submitted=lambda obs: submitted.append(obs['state']))
    result = restart(SimpleNamespace(), tmp_path / 'pages', start_phase='setup')
    return result, [call.args for call in frames.tap.call_args_list], session.data, submitted


def test_reobserve_without_replaying_inheritance_or_resetting_ledger(opening, tmp_path, monkeypatch):
    pages = ['continue_inheritance', 1, 1, 2, 3, 'unknown', 'continue_inheritance', 'done']
    result, taps, ledger, submitted = _run(opening, tmp_path, monkeypatch, pages)
    assert result['ok'] and not pages
    assert taps == [(360, 1080)] + [(360, 1200)] * 3
    assert submitted == ['continue_inheritance']
    assert ledger['pending_action']['state'] == 'continue_inheritance'


@pytest.mark.parametrize('pages, sent, reason', [
    ([1, 'unknown', 'done'], True, 'existing_career_handoff'),
    ([1, 3], True, 'passive_tutorial_progress_unverified'),
    ([1] * 30, True, 'passive_tutorial_progress_unverified'),
    ([1], False, 'restart_input_unconfirmed'),
])
def test_guide_never_retries_uncertain_input(opening, tmp_path, monkeypatch, pages, sent, reason):
    result, taps, ledger, submitted = _run(opening, tmp_path, monkeypatch, pages, sent=sent)
    assert result['reason'] == reason
    assert taps == [(360, 1200)]
    assert ledger == {'status': 'running'} and not submitted
