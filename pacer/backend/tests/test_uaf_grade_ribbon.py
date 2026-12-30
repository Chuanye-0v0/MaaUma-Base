"""Race confirmation only. Full name and venue/surface/distance stay mandatory."""
from pathlib import Path
import sys

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.career_runtime.screen import Page
from core.uaf_cn.races import Races, _green_giii_badge


def sheet(*, bars=3, color=(96,190,48), name='札幌初级锦标赛',
          course='札幌草地1800米', badge='GII', shift=0, modal='参赛确认', more=()):
    im = np.zeros((1280,720,3), np.uint8)
    im[370:415,10:128] = color
    im[378:406,47:70] = 251
    im[383:401,53:70] = color
    im[392:401,64:70] = 251
    for n in range(bars):
        x = 75 + shift + 8*n
        im[379:405,x:x+6] = 250
    im[880:950,380:645] = (28,206,60)
    labels = [(modal,360,325),(badge,74,394),(name,358,518),(course,175,680),
              ('初级9月',347,726),('要参加比赛吗',365,838),('参赛',520,919),*more]
    return Page(im,dict(tokens=[dict(text=s,confidence=.874,bbox=[x-20,y-10,x+20,y+10])
                                for s,x,y in labels]))


def check(page):
    h = Races()
    h.plan = dict(schedule={'16':'race.3051.junior.09.first'}, goals=[])
    h.state = dict(turn=16,pending=None)
    return h.confirmed_race_title(page,dict(turn=16,phase='ready',name='札幌初级锦标赛'))


@pytest.mark.parametrize('shift',[-1,0,1])
def test_three_visible_strokes_can_repair_one_missing_i(shift):
    p=sheet(shift=shift)
    assert _green_giii_badge(p.im) and check(p)
    compressed=cv2.imencode('.jpg',p.im,[cv2.IMWRITE_JPEG_QUALITY,80])[1]
    p.im=cv2.imdecode(compressed,1)
    assert check(p)


@pytest.mark.parametrize('kw',[
    dict(bars=0), dict(bars=1), dict(bars=2), dict(bars=4),
    dict(color=(174,143,243)),dict(color=(251,138,29)),dict(badge='GI'),dict(badge='OP'),
    dict(course='东京草地1800米'),dict(course='札幌泥地1800米'),dict(course='札幌草地1600米'),
    dict(course='草地1800米'),dict(name='每日杯'),dict(modal='赛事详情'),
    dict(more=[('GI',77,455)]),dict(more=[('OP',72,455)]),
    dict(more=[('经典级9月上半月',330,49)]),
])
def test_does_not_explain_other_disagreements(kw):
    assert not check(sheet(**kw))


def test_real_g2_still_uses_existing_path():
    p = sheet(name='春季锦标赛', course='中山草地1800米', bars=2, color=(174,143,243))
    h=Races()
    h.plan=dict(schedule={'29':'race.2010.classic.03.second'},goals=[])
    h.state=dict(turn=29,pending=None)
    assert not _green_giii_badge(p.im)
    assert h.confirmed_race_title(p,dict(turn=29,phase='ready',name='春季锦标赛'))


def test_existing_matching_name_and_grade_do_not_require_extra_pixels():
    assert check(sheet(bars=0,badge='GIII',course=''))