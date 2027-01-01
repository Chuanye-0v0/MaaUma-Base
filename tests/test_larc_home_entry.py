"""Offline ordinary L'Arc entry. No emulator, live OCR, or saved plans."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope='module')
def pacer():
    with backend_imports(Path(__file__).resolve().parents[1] / 'pacer/backend'):
        from core.auto_trainer import ability_ocr_probe as cut_condition_probe, frame_safety, runtime_control
        from core.career_runtime import home_entry
        from scripts import larc_live_takeover, larc_ordinary_entry
        yield SimpleNamespace(entry=larc_ordinary_entry, live=larc_live_takeover, home=home_entry,
                              probe=cut_condition_probe, safety=frame_safety, control=runtime_control)


@pytest.fixture
def run(pacer, tmp_path, monkeypatch):
    endpoint = '127.0.0.1:16384'
    setup = dict(character_id='103102', character_name='艾尼斯风神')
    progress = dict(run_session_id=tmp_path.name, device=endpoint, actions_completed=0)
    session = tmp_path / 'session'
    session.mkdir()
    config = session / 'ordinary_setup.json'
    config.write_text(json.dumps(dict(progress, setup=setup)), encoding='utf-8')
    outside = np.zeros((1280, 720, 3), np.uint8)
    home = np.full_like(outside, 177)
    adb = Mock(address=endpoint, **{'screenshot.return_value':outside, 'tap.return_value':True})
    ctx = SimpleNamespace(root=tmp_path, run_id=tmp_path.name, port=16384, progress=progress,
                          transition_probe=SimpleNamespace(adb=adb))
    scene = dict(owner='unknown', state=None, source='external.png')
    arrival = dict(scene, source='arrival.png')
    observe = Mock(return_value=arrival)
    monkeypatch.setattr(pacer.live, 'observe_current', observe)
    images = {'external.png':outside, 'arrival.png':home}
    texts = {'external.png':'强化编成 主页', 'arrival.png':'主页 养成'}
    monkeypatch.setattr(pacer.entry, 'read_image_with_retry', lambda path: images[path.name])
    monkeypatch.setattr(pacer.entry, 'is_global_home', lambda im: im[0, 0, 0] == 177)
    monkeypatch.setattr(pacer.entry, '_looks_like_global_home_screen', lambda *_: False)
    monkeypatch.setattr(pacer.entry, 'Perception', Mock())
    monkeypatch.setattr(pacer.entry.SafeAdvancePlanner, '_continue_training_modal_button', Mock(return_value=None))
    monkeypatch.setattr(pacer.safety.FrameSafetyAnalyzer, 'analyze',
                        lambda _, path: SimpleNamespace(visible_text=texts[path.name]))
    labels = [('强化编成', 10, 155), ('协助卡', 460, 860), ('主页', 318, 1200)]
    rows = [([(x, y), (x+80, y+36)], text, .99) for text, x, y in labels]
    engine = Mock(return_value=(rows, None))
    reader = Mock()
    reader.return_value._get_engine.return_value = engine
    monkeypatch.setattr(pacer.probe, '_default_ocr_reader', reader)
    starter = Mock(return_value=dict(ok=True))
    reconnect = Mock(return_value=dict(ok=True))
    owner = session / 'ordinary_opening_owner.json'

    def start():
        return pacer.entry.prepare_ordinary_entry(ctx, scene, tmp_path/'entry',
                                                   starter=starter, reconnect=reconnect)

    return SimpleNamespace(ctx=ctx, adb=adb, scene=scene, arrival=arrival, observe=observe,
                           config=config, owner=owner, texts=texts, engine=engine, start=start,
                           starter=starter, reconnect=reconnect, reader=reader, outside=outside)


def _navigate(image, tokens, *, capture, tap, endpoint, checkpoint, **kw):
    assert endpoint == '127.0.0.1:16384'
    assert image.shape == (1280, 720, 3)
    assert tokens[-1] == dict(text='主页', confidence=.99, bbox=[318, 1200, 398, 1236])
    checkpoint()
    frame, fresh = capture()
    assert frame.shape == image.shape and fresh == tokens
    tap('back_home', (358, 1218))
    return True


@pytest.mark.parametrize('scale', [1, 2])
def test_fresh_scale_and_arrival_own_the_opening(pacer, run, monkeypatch, scale):
    monkeypatch.setattr(pacer.home, 'return_to_home', _navigate)
    run.adb.screenshot.return_value = np.zeros((1280*scale, 720*scale, 3), np.uint8)
    run.arrival.update(owner='common', state='main_menu', safe_reason='global_home')
    result = run.start()
    assert result['ok'] and result['changed'] and result['new_career_started']
    run.adb.tap.assert_called_once_with(358*scale, 1218*scale, scaled=False)
    assert run.observe.call_args.kwargs['adb'] is run.adb
    run.reconnect.assert_not_called()
    run.starter.assert_called_once()
    assert run.starter.call_args.kwargs['max_tp_items'] == 0
    assert run.starter.call_args.kwargs['trainee_variant'] == '103102'
    assert json.loads(run.owner.read_text(encoding='utf-8'))['new_career_started'] is True


def test_return_to_home_preserves_existing_career(pacer, run, monkeypatch):
    monkeypatch.setattr(pacer.home, 'return_to_home', _navigate)
    run.texts['arrival.png'] = '养成 经典级 五月'
    result = run.start()
    assert result['ok'] and result['changed'] and not result['new_career_started']
    run.reconnect.assert_called_once()
    assert run.reconnect.call_args.kwargs['require_existing_career']
    run.starter.assert_not_called()
    assert not run.owner.exists()


@pytest.mark.parametrize('arrival', [dict(owner='race', state='race_scene'),
                                     dict(owner='common', state='training_menu'),
                                     dict(owner='unknown', state=None)])
def test_changed_arrival_goes_back_to_takeover_only_once(pacer, run, monkeypatch, arrival):
    route = Mock(side_effect=_navigate)
    monkeypatch.setattr(pacer.home, 'return_to_home', route)
    run.arrival.update(arrival, source='external.png')
    assert run.start() == dict(ok=True, reason='current_career_takeover', changed=True)
    route.assert_called_once()
    run.starter.assert_not_called()
    run.reconnect.assert_not_called()


@pytest.mark.parametrize('block', ['unconfigured', 'pending', 'completed', 'progress', 'account',
                                   'payment', 'current', 'race', 'event_choice', 'loading', 'modal'])
def test_external_navigation_does_not_steal_owned_or_sensitive_pages(run, block):
    if block == 'unconfigured':
        run.config.unlink()
    elif block in ('pending', 'completed'):
        run.owner.write_text(json.dumps(dict(run.ctx.progress, status=block)), encoding='utf-8')
    elif block == 'progress':
        run.ctx.progress['actions_completed'] = 2
    elif block in ('account', 'payment'):
        run.texts['external.png'] += ' 购买宝石' if block == 'payment' else ' 更换账号'
    elif block == 'current':
        run.config.write_text(json.dumps(dict(run.ctx.progress, setup={})), encoding='utf-8')
    else:
        run.scene.update(owner='race' if block == 'race' else 'common', state=block)
    assert not run.start()['changed']
    run.reader.assert_not_called()
    run.adb.screenshot.assert_not_called()
    run.adb.tap.assert_not_called()
    run.starter.assert_not_called()


def test_normal_setup_uses_no_navigation_ocr(run):
    run.texts['external.png'] = '选择育成剧本'
    assert run.start()['new_career_started']
    run.reader.assert_not_called()
    run.adb.tap.assert_not_called()


@pytest.mark.parametrize('failure', ['device', 'capture', 'tap', 'unchanged'])
def test_uncertain_navigation_stops_without_input_replay(pacer, run, monkeypatch, failure):
    def navigate(*args, **kwargs):
        _navigate(*args, **kwargs)
        raise pacer.entry.Hold('same_page')

    monkeypatch.setattr(pacer.home, 'return_to_home', navigate)
    if failure == 'device':
        run.adb.address = '127.0.0.1:16416'
    if failure == 'capture':
        run.adb.screenshot.return_value = None
    if failure == 'tap':
        run.adb.tap.return_value = False
    result = run.start()
    assert not result['ok'] and result['reason'] == 'ordinary_home_navigation_failed'
    assert run.adb.tap.call_count == int(failure in ('tap', 'unchanged'))
    run.observe.assert_not_called()
    run.starter.assert_not_called()
    assert not run.owner.exists()


def test_unrecognized_frame_does_not_connect_or_dispatch(run):
    run.engine.return_value = ([], None)
    assert run.start() == dict(ok=True, reason='current_career_takeover', changed=False)
    run.adb.screenshot.assert_not_called()
    run.adb.tap.assert_not_called()
    run.observe.assert_not_called()


@pytest.mark.parametrize('before_tap_change', [False, True])
def test_real_races_return_with_bottom_tab_crop_and_fresh_handoff(pacer, run, monkeypatch, before_tap_change):
    """Use the shipped observer and navigator. Never enter races from the menu."""
    from core import page_identity
    # This source checkout inherits optional image anchors during packaging.
    # Exercise the OCR-only route without borrowing an installed copy.
    monkeypatch.setattr(page_identity, '_manifest', lambda: [])
    monkeypatch.setattr(pacer.control, 'controlled_sleep', Mock())
    menu = [([(x, y), (x+125, y+32)], label, .98)
            for x, y, label in [(40, 150, '赛事'), (125, 885, '团队竞技场'), (420, 875, '赛事活动')]]
    # Only the three-times crop recognizes the missing bottom tab. Its
    # rechecked position differs from the first frame; do not tap the old one.
    first = [([(153, 225), (273, 285)], '主页', .99)]
    second = [([(186, 225), (306, 285)], '主页', .99)]
    arrived = [([(265, 380), (440, 420)], '继续养成', .99)]
    frames = [menu, first] + ([] if before_tap_change else [menu, second]) + [arrived]
    run.engine.side_effect = [(rows, None) for rows in frames]
    run.texts.update({'external.png':'赛事 团队竞技场 赛事活动', 'arrival.png':'养成 初级 出道前'})
    result = run.start()
    assert result['ok'] and result['changed'] and not result['new_career_started']
    if before_tap_change:
        run.adb.tap.assert_not_called()
    else:
        run.adb.tap.assert_called_once_with(361, 1245, scaled=False)
    run.reconnect.assert_called_once()
    run.starter.assert_not_called()
