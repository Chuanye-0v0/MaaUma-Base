"""Offline settlement of a single already-issued skill scroll; no real transport."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
BRIDGE = ROOT / 'pacer/backend/bridges/skills/backend'


@pytest.fixture(params=[ROOT / 'backend', BRIDGE])
def api(request, monkeypatch):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT', '127.0.0.1:1')
    with backend_imports(request.param):
        from core.autonomous_training import live
        from core.skill_scroll import skill_list_frames_match
        from core.image_io import write_image
        yield SimpleNamespace(**locals())


def _list():
    frame = np.full((1280,720,3), 236, np.uint8)
    rng = np.random.default_rng(503)
    for i in range(3):
        y = 478 + 178*i
        if i==1:
            frame[y:y+161,30:690] = (135,221,252)
        # Full-size textured skill icons participate in the original 90% pixel test.
        frame[y+22:y+92, 50:120] = rng.integers(20, 240, (70,70,3), dtype=np.uint8)
        for j in range(4):
            text = ''.join(rng.choice(list("HX529dYUIAB07LK"), 16))
            cv2.putText(frame, text,(144, y+27+31*j),cv2.FONT_HERSHEY_DUPLEX,.82,
                        (42,62,101),2,cv2.LINE_AA)
        cv2.putText(frame,str((160,280,140)[i]),(548,y+72),cv2.FONT_HERSHEY_DUPLEX,
                    1.05,(48,61,101),2,cv2.LINE_AA)
    return frame


def _obs(api, path, frame):
    assert api.write_image(path,frame)
    return dict(page='skills', skill_cart_disabled=True, skill_list_navigation_verified=True,
                current_skill_points=3584, endpoint='offline', skill_list_at_bottom=True,
                screenshot_path=str(path),actions={})


def _check(api,tmp_path,dy,edit=None,**fields):
    src = _list()
    dst = cv2.warpAffine(src,np.float32([[1,0,0],[0,1,dy]]),(720,1280),borderMode=cv2.BORDER_REPLICATE)
    if edit:
        edit(dst)
    a = _obs(api,tmp_path/'prev.png',src)
    b = _obs(api,tmp_path/'next.png',dst)
    b.update(fields)
    assert not api.skill_list_frames_match(src,dst)
    return api.live._bottom_rows_still(a,b,3584,'offline')


def test_stationary_ink_can_settle_without_changing_purchase_matcher(api,tmp_path):
    assert _check(api,tmp_path,0.375)


@pytest.mark.parametrize('dy',[-30,-2,-1,1,2,30])
def test_an_actual_scroll_is_not_still(api,tmp_path,dy):
    assert not _check(api,tmp_path,dy)


@pytest.mark.parametrize('fields', [
    dict(endpoint='other'),dict(page='unknown'),dict(current_skill_points=3583),
    dict(current_skill_points=None),dict(skill_cart_disabled=False),dict(skill_cart_disabled=None),
    dict(actions={'open_skill_confirmation':{}}),dict(skill_list_navigation_verified=False),
    dict(skill_list_at_bottom=False),
])
def test_fallback_needs_unchanged_balance_and_disabled_cart(api,tmp_path,fields):
    assert not _check(api,tmp_path,.375,**fields)


@pytest.mark.parametrize('x',[160,570])
def test_changed_name_or_cost_stays_unverified(api,tmp_path,x):
    assert not _check(api,tmp_path,.375,lambda im:cv2.rectangle(im,(x,481),(x+25,561),(242,242,242),-1))


@pytest.mark.parametrize('case',['disabled','active','missing','bad_size'])
def test_cart_pixels_in_non_ascii_installation(tmp_path,monkeypatch,case):
    monkeypatch.setenv('UMA_PUBLIC_ENDPOINT','127.0.0.1:1')
    with backend_imports(BRIDGE):
        from core.autonomous_training import takeover
        from core.image_io import write_image
        path=tmp_path/'技能 录屏'/'原帧.png'
        path.parent.mkdir()
        frame = _list()
        frame[1050:1115,230:490] = (12,142,68) if case=='disabled' else (40,241,111)
        if case!='missing':
            assert write_image(path,frame[:180] if case=='bad_size' else frame)
        observe = Mock(return_value={'page':'skills','screenshot_path':str(path)})
        monkeypatch.setattr(takeover.AutonomousDevice, 'capture', observe)
        dev = takeover.SkillTakeoverDevice.__new__(takeover.SkillTakeoverDevice)
        dev.command = Mock(side_effect=AssertionError('input forbidden'))
        if case in ('disabled','active'):
            assert dev.capture()['skill_cart_disabled'] is (case=='disabled')
        else:
            with pytest.raises(RuntimeError,match='skill_cart_frame_unreadable'):
                dev.capture()
        dev.command.assert_not_called()
