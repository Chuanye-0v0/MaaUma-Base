"""Only a witnessed expedition dialogue after a rest tap can bypass its modal."""
import hashlib
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope='module')
def api():
    with backend_imports(Path(__file__).resolve().parents[1] / 'pacer/backend'):
        from core.auto_trainer import executor, optional_confirmation, event_options, larc_control_wait, transition_wait
        from core.auto_trainer.safe_advance import SafeAdvanceExecutor, SafeAdvancePlanner
        yield SimpleNamespace(**locals())


def plan(action='wait', reason='bottom_skip_double_enabled', page='dialogue'):
    result = dict(action=action, reason=reason, evidence={'larc_page': {'page_id': page, 'owner': 'safe_advance'}})
    if action == 'tap':
        name = 'rest_confirm' if reason == 'confirm_rest' else 'bottom_skip_toggle'
        result['tap'] = dict(coordinate_name='safe_advance.' + name, x=350, y=710, scaled=False)
    return result


def run(api, tmp_path, monkeypatch, decisions, *, overseas=True, danger=False, modal=False, home=False):
    coords = Mock(reference_size=(1440,2560))
    coords.point.return_value = (100, 150)
    adb = Mock()
    adb.connect.return_value = True
    machine = api.executor.TrainingActionExecutor(
        scenario='larc', coordinate_config=coords, adb_factory=lambda: adb, sleep_fn=lambda _: None,
        execution_verifier=Mock(precheck=Mock(return_value=SimpleNamespace(accepted=True))),
        rest_confirm_planner=Mock(side_effect=decisions),
    )
    machine._resolve_screen_size = lambda _: (720, 1280)
    machine._verification_record = lambda *a: {'accepted': True}
    machine._main_menu_verification_record = lambda _: {'accepted': True}
    image = tmp_path/'frame.png'
    image.write_bytes(b'fixture')
    machine._capture_safety_frame = lambda *a, **k: image
    digest = hashlib.sha256(image.read_bytes()).hexdigest()
    machine.frame_safety_analyzer = Mock(analyze=Mock(return_value=SimpleNamespace(
        source_image_sha256=digest,visible_text='',
        to_dict=lambda: dict(dangerous=danger,resource_terms=['宝石'] if danger else []))))
    machine.action_safety_gate = Mock(evaluate=Mock(return_value=SimpleNamespace(
        allowed=True, to_dict=lambda: {'allowed': True})))
    taps = []
    machine._perform_controlled_tap = lambda **kw: taps.append(kw['tap']['coordinate_name'])
    oc = api.optional_confirmation
    monkeypatch.setattr(oc.cv2, 'imread', lambda _:np.zeros((1280,720,3),dtype=np.uint8))
    monkeypatch.setattr(oc, '_position', lambda _:dict(period=dict(year_index=2, month=7 if overseas else 5, half='second')))
    for obj, names in (
        (api.transition_wait, ['connecting_overlay_visible','career_comic_loading_visible']),
        (api.event_options, ['help_carousel_visible','event_option_rows_ready']),
        (api.larc_control_wait, ['modal_content_pending','modal_controls']),
        (api.SafeAdvancePlanner, ['_looks_like_training_result_dialogue','_looks_like_training_story_dialogue',
                                  '_looks_like_dimmed_training_narration','_looks_like_story_dialogue_with_record_controls']),
    ):
        for name in names:
            monkeypatch.setattr(obj,name,lambda _:False)
    monkeypatch.setattr(api.SafeAdvancePlanner,'_looks_like_confirm_modal_panel',lambda _:modal)
    monkeypatch.setattr(api.SafeAdvancePlanner,'_looks_like_active_bottom_skip_button',lambda _:True)
    monkeypatch.setattr(api.SafeAdvanceExecutor,'_career_home_controls_ready',lambda _:home)
    result = machine.execute_rest(mode='live', execute_training_confirm=True,
        confirm_token=api.executor.REQUIRED_EXECUTION_TOKEN, max_turns=1)
    return result, taps


def test_transition_to_double_skip_consumes_one_rest(api,tmp_path,monkeypatch):
    transition = plan('stop','common_career_page_unrecognized','unknown')
    result,taps = run(api,tmp_path,monkeypatch,[transition,transition,plan()])
    assert result['performed'] and result['reason']=='executed_rest_confirmed'
    assert result['confirmation_mode']=='disabled' and result['direct_start_observation']['screen']=='dialogue'
    assert result['route_action_receipt_source']['action_id']=='rest.execute'
    assert taps==['training_menu.back','main_menu.rest']


def test_toggle_is_left_to_the_next_advance_pass(api,tmp_path,monkeypatch):
    result,taps = run(api,tmp_path,monkeypatch,[plan('tap','enable_bottom_skip_toggle')]*3)
    assert result['performed'] and taps==['training_menu.back','main_menu.rest']


def test_normal_confirmation_still_uses_its_button(api,tmp_path,monkeypatch):
    result,taps = run(api,tmp_path,monkeypatch,[plan('tap','confirm_rest','rest_confirmation')])
    assert result['performed'] and result['route_action_receipt_source']['action_id']=='safe_advance.rest_confirm'
    assert taps==['training_menu.back','main_menu.rest','safe_advance.rest_confirm']


@pytest.mark.parametrize('flags',[{'overseas':False},{'danger':True},{'modal':True},{'home':True}])
def test_other_screens_and_danger_are_not_rest_success(api,tmp_path,monkeypatch,flags):
    result,taps = run(api,tmp_path,monkeypatch,[plan()]*3,**flags)
    assert not result['performed'] and taps==['training_menu.back','main_menu.rest']


def test_animation_only_does_not_consume_turn(api,tmp_path,monkeypatch):
    result,taps = run(api,tmp_path,monkeypatch,[plan('stop','common_career_page_unrecognized','unknown')]*3)
    assert not result['performed'] and taps==['training_menu.back','main_menu.rest']
