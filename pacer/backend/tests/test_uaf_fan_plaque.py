"""UAF fan race confirmation. Synthetic prior card, labels and OCR only."""
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.career_runtime.screen import Hold, Page
from core.uaf_cn import plan, races


TITLE = '堇菜锦标赛'


@pytest.fixture
def case(monkeypatch):
    course = dict(apk_file_ref='4020.png', career_time=dict(global_turn=28), venue='hanshin',
                  schedule_status='verified', grade='OP', surface='turf', distance_m=2200)
    goal = dict(type='race', grade='OP', source='cn', turn=27, race_id=4020, name=TITLE,
                surface='turf', distance_m=2200)
    calendar = [course]
    goals = [goal, goal.copy()]
    read = plan.read

    def catalog(path):
        if path.name == 'cn_standard_v1.json':
            return dict(entries=calendar)
        if path.name == 'goals.json':
            return dict(entries=[dict(goals=goals)])
        return read(path)

    monkeypatch.setattr(plan, 'read', catalog)
    races._fan_course_facts.cache_clear()
    c = races.Races()
    card = dict(name=TITLE, suitable=True, grade='other', open_grade=True, surface='草地', meters=2200)
    race = dict(name=TITLE, turn=27, phase='ready', goal=False, fan_card=card)
    c.state = dict(turn=27, pending=None, race=race)
    c.plan = dict(goals=[11, 28], schedule={})
    c.eyes = Mock()
    c.eyes.read.return_value = [TITLE, TITLE]
    c.log = Mock()
    c.tap = Mock()
    c.mark_action = Mock()
    yield SimpleNamespace(**locals())
    races._fan_course_facts.cache_clear()


def dialog(title='董菜锦标赛', course='阪神草地2200米(中距离)', date='举办经典级2月', grade='OP', extra=()):
    def token(s, x, y):
        return dict(text=s, bbox=[x-15,y-9,x+15,y+9], confidence=.99)
    rows = [token('参赛确认',360,331), token(grade,74,392), token(course,212,687), token(date,343,726),
            token('要参加比赛吗？',355,845), token('取消',200,919), token('参赛',518,919),
            dict(text=title, bbox=[243,500,476,548], confidence=.886)]
    rows.extend(token(*item) for item in extra)
    image = np.zeros((1280,720,3),np.uint8)
    image[890:948,408:609] = (44,209,55)
    return Page(image,dict(tokens=rows))


def test_only_one_confirmation_with_two_exact_reads_and_identical_static_goal_rows(case):
    c = case.c
    p = dialog()
    assert c.race_screen(p)
    c.eyes.read.assert_called_once_with(p.im, [(233,494,486,554),(229,493,490,555)], .90)
    c.mark_action.assert_called_once_with(27, 'race:' + TITLE)
    c.tap.assert_called_once_with('confirm-race', (518,919), limit=1)
    with pytest.raises(Hold, match='不重复确认'):
        c.race_screen(p)
    c.tap.assert_called_once()
    assert c.plan['schedule'] == {} and case.race['name'] == TITLE


@pytest.mark.parametrize('change', [
    dict(grade='GII'), dict(grade='PRE-OP'), dict(grade=''), dict(date='举办经典级3月'),
    dict(date='举办高级2月'), dict(date='举办经典级2月上半月'), dict(date=''), dict(course=''),
    dict(course='中山草地2200米'), dict(course='阪神泥地2200米'), dict(course='阪神草地2000米'),
    dict(title='董菜'), dict(title='董莱锦标赛'), dict(title='风信子锦标赛'),
    dict(extra=[('使用闹钟',230,740)]), dict(extra=[('别的比赛',360,580)]),
])
def test_uncertain_or_conflicting_modal_does_not_get_title_fallback(case, change):
    assert not case.c.confirmed_race_title(dialog(**change), case.race)
    case.c.eyes.read.assert_not_called()


@pytest.mark.parametrize('change', [
    dict(suitable=False), dict(course_bound=True), dict(open_grade=False),
    dict(name='其他锦标赛'), dict(meters=2000), dict(surface='泥地'),
])
def test_cannot_override_list_selection_or_required_course(case, change):
    case.card.update(change)
    assert not case.c.confirmed_race_title(dialog(), case.race)
    case.c.eyes.read.assert_not_called()


@pytest.mark.parametrize('reason', ['unknown', 'conflict', 'wrong-day', 'unverified', 'wrong-id', 'missing',
                                    'wrong-name', 'submitted', 'pending', 'retry', 'menu', 'schedule'])
def test_missing_or_ambiguous_static_course_or_receipt(case, reason, monkeypatch):
    if reason == 'unknown':
        case.goals.clear()
    elif reason == 'conflict':
        case.calendar.append(dict(case.course, venue='tokyo'))
    elif reason == 'wrong-day':
        case.course['career_time']['global_turn'] = 27
    elif reason == 'unverified':
        case.course['schedule_status'] = 'unknown'
    elif reason == 'wrong-id':
        case.course['apk_file_ref'] = '4018.png'
    elif reason == 'missing':
        def read(path):
            if path.name == 'cn_standard_v1.json':
                raise FileNotFoundError
            return case.read(path)
        monkeypatch.setattr(plan, 'read', read)
    elif reason == 'wrong-name':
        case.race['name'] = '其他锦标赛'
    elif reason == 'pending':
        case.c.state['pending'] = {'turn':27,'action':'race:'+TITLE}
    elif reason == 'retry':
        case.race['retry_phase'] = 'confirm'
    elif reason == 'schedule':
        case.race.pop('fan_card')
    else:
        case.race['phase'] = reason
    assert not case.c.confirmed_race_title(dialog(),case.race)
    case.c.eyes.read.assert_not_called()


@pytest.mark.parametrize('lines', [[TITLE,''], [TITLE], ['其他锦标赛']*2, OSError(),
                                   [TITLE, '其他锦标赛'], [TITLE, '堇菜锦标春'], ['董菜锦标赛']*2])
def test_one_match_never_suffices_for_a_disagreement(case, lines):
    if isinstance(lines, Exception):
        case.c.eyes.read.side_effect = lines
    else:
        case.c.eyes.read.return_value = lines
    assert not case.c.confirmed_race_title(dialog(),case.race)
    case.c.eyes.read.assert_called_once()


def test_existing_exact_and_embedded_matches_stay_on_original_path(case):
    for title in (TITLE, '推荐'+TITLE+'OP'):
        assert case.c.confirmed_race_title(dialog(title=title),case.race)
    case.c.eyes.read.assert_not_called()


@pytest.mark.parametrize('second', [[TITLE, '董菜锦标赛'], [TITLE, ''], [TITLE],
                                    ['董菜锦标赛']*2, OSError()])
def test_split_first_read_needs_two_new_exact_reads(case, second):
    case.c.eyes.read.side_effect = [['董菜锦标赛', TITLE], second]
    assert not case.c.confirmed_race_title(dialog(), case.race)
    assert case.c.eyes.read.call_count == 2
    case.c.tap.assert_not_called()


def test_split_read_is_not_limited_to_a_specific_graded_race(case):
    case.c.eyes.read.side_effect = [[TITLE, '董菜锦标赛'], [TITLE, TITLE]]
    assert case.c.confirmed_race_title(dialog(), case.race)
    assert case.c.eyes.read.call_count == 2


@pytest.mark.parametrize('turn,title,heading,misread,grade,badge,venue,meters,date', [
    (48, '日经新春杯', '昌经新春杯', '目经新春杯', 'G2', 'GII', '京都', 2400, '高级1月'),
    (23, '希望锦标赛', '希塑锦标赛', '希忘锦标赛', 'G1', 'GI', '中山', 2000, '初级12月'),
    (21, '京都初级锦标赛', '京郁初级锦标赛', '京郡初级锦标赛', 'G3', 'GIII', '京都', 2000, '初级11月'),
])
def test_verified_race_uses_shifted_title_crops_once(
        case, turn, title, heading, misread, grade, badge, venue, meters, date):
    c = case.c
    c.state['turn'] = turn
    case.card.update(name=title, grade=grade, open_grade=False, meters=meters)
    case.race.update(turn=turn, name=title, pt_extra=(grade == 'G2'))
    c.eyes.read.side_effect = [[misread, title], [title, title]]
    p = dialog(heading, f'{venue}草地{meters}米', '举办'+date, badge)
    assert c.race_screen(p)
    assert c.eyes.read.call_count == 2
    c.eyes.read.assert_called_with(p.im, [(229,494,490,556),(229,492,490,554)], .90)
    c.mark_action.assert_called_once_with(turn, 'race:' + title)
    c.tap.assert_called_once_with('confirm-race', (518,919), limit=1)
    with pytest.raises(Hold, match='不重复确认'):
        c.race_screen(p)
    assert c.eyes.read.call_count == 2
    c.tap.assert_called_once()


def test_another_known_title_cannot_trigger_extra_crops(case):
    case.goals.append(dict(case.goal, name='董菜锦标赛'))
    case.c.eyes.read.side_effect = [[TITLE, '董菜锦标赛'], [TITLE, TITLE]]
    assert not case.c.confirmed_race_title(dialog(title='堇莱锦标赛'), case.race)
    case.c.eyes.read.assert_called_once()
