"""Race confirmation only. Full name and venue/surface/distance stay mandatory."""
from pathlib import Path
import sys
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from core.career_runtime.screen import Hold, Page
from core.uaf_cn.plan import race_map
from core.uaf_cn.races import Races, _green_giii_badge


def sheet(*, bars=3, color=(96,190,48), name='札幌初级锦标赛',
          course='札幌草地1800米', badge='GII', shift=0, modal='参赛确认', more=(), date='初级9月'):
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
              (date,347,726),('要参加比赛吗',365,838),('参赛',520,919),*more]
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


@pytest.mark.parametrize('date,expected', [('经典级3月', True), ('初级9月', False)])
def test_real_g2_still_uses_existing_path(date, expected):
    p = sheet(name='春季锦标赛', course='中山草地1800米', bars=2, color=(174,143,243), date=date)
    h=Races()
    h.plan=dict(schedule={'29':'race.2010.classic.03.second'},goals=[])
    h.state=dict(turn=29,pending=None)
    assert not _green_giii_badge(p.im)
    assert h.confirmed_race_title(p,dict(turn=29,phase='ready',name='春季锦标赛')) is expected


def test_existing_matching_name_and_grade_do_not_require_extra_pixels():
    assert check(sheet(bars=0,badge='GIII',course=''))


def _ready(mode, rid='race.3051.junior.09.first'):
    turn, row = race_map()[rid]
    race = dict(turn=turn, name=row['name_zh_cn'], phase='ready', goal=False)
    runner = Races()
    runner.plan = dict(schedule={}, goals=[])
    if mode == 'planned':
        runner.plan['schedule'][str(turn)] = rid
    else:
        race['fan_card'] = dict(name=race['name'], suitable=True, grade=row['grade'],
                                surface=row['surface_zh'], meters=row['distance_m'])
        if mode == 'pt':
            race.update(pt_extra=True, pt_race_id=rid)
    runner.state = dict(turn=turn, pending=None, race=race)
    runner.log, runner.tap, runner.mark_action = Mock(), Mock(), Mock()
    return runner, race


def _noisy_ribbon(**changes):
    # Two rows of text and a 155-pixel first stroke in a 7x26 box.
    p = sheet(name='札幌初级', more=[('锦标赛',361,551)], **changes)
    p.im[379:381,74] = 250
    p.im[379:382,80] = p.im[380,72]
    return p


@pytest.mark.parametrize('mode', ['planned', 'quota', 'pt'])
def test_split_g3_with_widened_stroke_submits_once(mode):
    h, race = _ready(mode)
    p = _noisy_ribbon()
    assert _green_giii_badge(p.im)
    assert h.race_screen(p)
    h.mark_action.assert_called_once_with(16, 'race:札幌初级锦标赛')
    h.tap.assert_called_once_with('confirm-race', (520,919), limit=1)
    with pytest.raises(Hold, match='不重复确认'):
        h.race_screen(p)
    h.tap.assert_called_once()


@pytest.mark.parametrize('mode', ['planned', 'quota', 'pt'])
@pytest.mark.parametrize('name,bars,color', [
    ('春季锦标赛', 2, (174,143,243)),  # The actual G2 on this date and course.
    ('百花杯', 2, (174,143,243)),       # Even if the title is mistaken.
    ('百花杯', 2, (96,190,48)),
    ('春季锦标赛', 3, (96,190,48)),   # The title still has to agree.
])
def test_same_day_same_course_g2_does_not_confirm_g3(mode, name, bars, color):
    h, race = _ready(mode, 'race.3022.classic.03.second')
    assert race['name'] == '百花杯'
    p = sheet(name=name, course='中山草地1800米', date='经典级3月', bars=bars, color=color)
    for _ in range(2):
        assert h.race_screen(p)
    with pytest.raises(Hold, match='比赛名称与赛程不一致'):
        h.race_screen(p)
    h.tap.assert_not_called()
    h.mark_action.assert_not_called()


@pytest.mark.parametrize('rid,name,badge,bars,color', [
    ('race.2010.classic.03.second', '百花杯', 'GII', 3, (96,190,48)),
    ('race.3022.classic.03.second', '春季锦标赛', 'GIII', 2, (174,143,243)),
])
def test_grade_read_as_planned_cannot_identify_shared_course(rid, name, badge, bars, color):
    h, race = _ready('planned', rid)
    p = sheet(name=name, course='中山草地1800米', badge=badge, date='经典级3月', bars=bars, color=color)
    assert not h.confirmed_race_title(p, race)


@pytest.mark.parametrize('changes', [
    dict(course='小仓草地1800米'), dict(course='札幌泥地1800米'), dict(course='札幌草地1200米'),
    dict(date='经典级9月'), dict(date='初级10月'), dict(date=''), dict(badge='GI'), dict(bars=4),
])
def test_noisy_g3_does_not_override_conflicting_course_or_badge(changes):
    h, race = _ready('quota')
    assert not h.confirmed_race_title(_noisy_ribbon(**changes), race)


@pytest.mark.parametrize('card,patch', [
    (dict(suitable=False), {}), (dict(course_bound=True), {}), (dict(name='小仓初级锦标赛'), {}),
    (dict(open_grade=True), {}), (dict(grade='other'), {}), ({}, dict(pt_race_id='race.3052.junior.09.first')),
    ({}, dict(retry_phase='confirm')), ({}, dict(phase='menu')),
])
def test_ribbon_cannot_replace_card_or_receipt(card, patch):
    h, race = _ready('pt')
    race.update(patch)
    race['fan_card'].update(card)
    assert not h.confirmed_race_title(_noisy_ribbon(), race)


def test_only_sparse_edge_noise_is_removed():
    p = _noisy_ribbon()
    p.im[381,74] = 250
    p.im[382,80] = p.im[380,72]
    assert not _green_giii_badge(p.im)
    p = _noisy_ribbon()
    p.im[383:393,79:81] = p.im[380,72]  # Even the six-column core is below 86%.
    assert not _green_giii_badge(p.im)
