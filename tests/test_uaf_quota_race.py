import re
from types import SimpleNamespace
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BACKEND = ROOT / 'pacer' / 'backend'
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.career_runtime.races import fan_gap, placement_gap
from core.uaf_cn.quota_race import eligible_quota_turns, evaluate_proactive_quota_race


class _FakePage:
    def __init__(self, banner_text):
        self.labels = [(banner_text, 280, 95)]
        self.text = banner_text

    def has(self, pat, y0=0, y1=1280, x0=0, x1=720):
        return any(y0 <= y <= y1 and x0 <= x <= x1 and re.search(pat, s) for s, x, y in self.labels)


def _entry(action_idx, *, vital=60, streak=0, gain=(10, 5, 0, 0, 0), cards=1, shining=False, level_gain=3):
    slot = action_idx % 5 if action_idx < 50 else 0
    tabs = [dict(gain=list(gain), cards=[dict(shining=shining)] * cards, level_gain=level_gain) for _ in range(5)]
    trainings = [dict(shining=shining, level_gain=level_gain) for _ in range(5)]
    return dict(
        board=dict(vital=vital, race_streak=streak, trainings=trainings),
        decision=dict(index=action_idx),
        tabs=tabs,
    )


def test_fan_gap_extended_patterns():
    assert fan_gap(_FakePage('粉丝达到5,000人 达成条件剩余2,500人')) == 2500
    assert fan_gap(_FakePage('粉丝目标 剩余 1,800人')) == 1800
    assert fan_gap(_FakePage('粉丝目标 还差3,000人')) == 3000
    assert fan_gap(_FakePage('粉丝达到5,000人 目标达成')) is None
    assert fan_gap(_FakePage('在G1赛事中2次进入前3 达成条件剩余2次')) is None


def test_kitasan_fan_quota_proactive_decisions():
    plan = dict(
        uma_id=106801,
        aptitude=['A', 'G', 'E', 'C', 'A', 'A', 'A', 'B', 'C', 'G'],
        goals=[11, 41, 43, 47, 71, 73, 75, 77],
        schedule={},
        condition_days=[29],
        condition_goals=[dict(turn=29, condition_type=3, program_id=0, condition_value=5000, count=0, name='粉丝达到 5,000 人')],
    )
    cal = {
        'r1': (20, dict(name_zh_cn='弥生奖', grade='G2', surface='turf', distance_category='medium', fan_requirement=1000)),
        'r2': (22, dict(name_zh_cn='草月奖', grade='G1', surface='turf', distance_category='medium', fan_requirement=1500)),
        'r3': (24, dict(name_zh_cn='短途测试', grade='G2', surface='turf', distance_category='sprint', fan_requirement=1000)),
        'r4': (26, dict(name_zh_cn='泥地测试', grade='G2', surface='dirt', distance_category='medium', fan_requirement=1000)),
        'r5': (28, dict(name_zh_cn='青叶奖', grade='G2', surface='turf', distance_category='long', fan_requirement=1000)),
    }
    # The fixture has synthetic IDs. Supply separate entry and reward data,
    # just as the host joins the CN calendar with the eligibility table.
    for _, race in cal.values():
        race['min_fans'] = 1000
        race['fan_reward'] = 3800
    p = _FakePage('粉丝达到5,000人 达成条件剩余3,500人')
    quota = dict(kind='fan', gap=3500, need_races=1, deadline=29)
    turns, today = eligible_quota_turns(plan, {}, 20, quota, calendar_map=cal)
    assert turns == [20, 22, 28]  # excludes sprint & dirt
    assert today[0]['name_zh_cn'] == '弥生奖'

    # Rainbow training with slack=2 -> keep training
    assert evaluate_proactive_quota_race(
        p, plan, {}, dict(turn=20, vital=60),
        _entry(0, vital=60, gain=(35, 0, 15, 0, 0), cards=2, shining=True, level_gain=8),
        calendar_map=cal,
    ) is None

    # Weak training with slack=2 -> swap to race early
    d_weak = evaluate_proactive_quota_race(
        p, plan, {}, dict(turn=20, vital=60),
        _entry(0, vital=60, gain=(10, 5, 0, 0, 0), cards=1, shining=False, level_gain=3),
        calendar_map=cal,
    )
    assert d_weak and d_weak['run'] is True and d_weak['urgency'] == 'weak_turn'

    # Rest with high vital (60) -> race instead
    d_rest_hi = evaluate_proactive_quota_race(
        p, plan, {}, dict(turn=20, vital=60),
        _entry(50, vital=60),
        calendar_map=cal,
    )
    assert d_rest_hi and d_rest_hi['run'] is True and d_rest_hi['reason'] == 'weak_turn_rest_with_high_vital'

    # Rest with low vital (20) -> allow rest
    assert evaluate_proactive_quota_race(
        p, plan, {}, dict(turn=20, vital=20),
        _entry(50, vital=20),
        calendar_map=cal,
    ) is None

    # Streak=2 with slack=2 -> skip to avoid 3-in-a-row penalty
    assert evaluate_proactive_quota_race(
        p, plan, {}, dict(turn=20, vital=60),
        _entry(0, vital=60, streak=2, gain=(8, 4, 0, 0, 0)),
        calendar_map=cal,
    ) is None

    # Last eligible turn (slack=0) with streak=2 -> mandatory survival!
    d_last = evaluate_proactive_quota_race(
        p, plan, {}, dict(turn=28, vital=60),
        _entry(0, vital=60, streak=2, gain=(40, 0, 20, 0, 0), cards=3, shining=True),
        calendar_map=cal,
    )
    assert d_last and d_last['run'] is True and d_last['urgency'] == 'deadline'


def test_oguri_g1_placement_quota_proactive_decisions():
    plan = dict(
        uma_id=100601,
        aptitude=['A', 'B', 'E', 'A', 'A', 'B', 'F', 'A', 'A', 'D'],
        goals=[11, 32, 45, 47, 67, 71, 73, 75, 77],
        schedule={},
        condition_days=[23, 59],
        condition_goals=[
            dict(turn=23, condition_type=3, program_id=0, condition_value=3000, count=0, name='粉丝达到 3,000 人'),
            dict(turn=59, condition_type=2, program_id=100, condition_value=3, count=2, name='G1 前 3 名累计 2 次'),
        ],
    )
    cal = {
        'g1a': (49, dict(name_zh_cn='二月锦标赛', grade='G1', surface='dirt', distance_category='mile', fan_requirement=4000)),
        'g1b': (53, dict(name_zh_cn='大阪杯', grade='G1', surface='turf', distance_category='medium', fan_requirement=6000)),
        'g3a': (54, dict(name_zh_cn='某G3赛', grade='G3', surface='turf', distance_category='medium', fan_requirement=1000)),
        'g1c': (55, dict(name_zh_cn='天王奖(春)', grade='G1', surface='turf', distance_category='long', fan_requirement=8000)),
        'g1d': (58, dict(name_zh_cn='宝冢纪念', grade='G1', surface='turf', distance_category='medium', fan_requirement=10000)),
    }
    p_unmet = _FakePage('在G1赛事中2次进入前3 达成条件剩余2次')
    assert placement_gap(p_unmet)['count'] == 2

    # Completed banner -> never triggers
    p_done = _FakePage('在G1赛事中2次进入前3 目标已达成')
    assert evaluate_proactive_quota_race(p_done, plan, {}, dict(turn=49, vital=60), _entry(0), calendar_map=cal) is None

    # Turn 49: 4 G1s left (49, 53, 55, 58), need 2 -> slack=2; rainbow training skips
    assert evaluate_proactive_quota_race(
        p_unmet, plan, {}, dict(turn=49, vital=60),
        _entry(0, gain=(35, 0, 20, 0, 0), cards=2, shining=True, level_gain=8),
        calendar_map=cal,
    ) is None

    # Turn 49 weak training -> runs 二月锦标赛 (dirt B, mile A)
    d_early = evaluate_proactive_quota_race(
        p_unmet, plan, {}, dict(turn=49, vital=60),
        _entry(0, gain=(10, 5, 0, 0, 0), cards=1, shining=False, level_gain=3),
        calendar_map=cal,
    )
    assert d_early and d_early['run'] is True and d_early['race']['name_zh_cn'] == '二月锦标赛'

    # Turn 53: 3 G1s left (53, 55, 58), need 2 -> slack=1 buffer triggers deadline mode even on good training!
    d_buf = evaluate_proactive_quota_race(
        p_unmet, plan, {}, dict(turn=53, vital=60),
        _entry(0, gain=(35, 0, 20, 0, 0), cards=2, shining=True, level_gain=8),
        calendar_map=cal,
    )
    assert d_buf and d_buf['run'] is True and d_buf['urgency'] == 'deadline' and d_buf['race']['name_zh_cn'] == '大阪杯'


def test_ura_final_parse_turn_race_day_overrides_expected():
    from core.uaf_cn.vision import parse_turn

    assert parse_turn('正在举办 总决赛 URA总决赛半决赛 比赛日', expected=74) == 75
    assert parse_turn('正在举办 总决赛 URA总决赛半决赛', remaining=1, expected=75) == 74
    assert parse_turn('正在举办 总决赛 URA总决赛预选 比赛日', expected=72) == 73
    assert parse_turn('正在举办 总决赛 URA总决赛决赛 比赛日', expected=76) == 77
    assert parse_turn('正在举办 总决赛 URA总决赛决赛', remaining=1, expected=74) == 76
    assert parse_turn('正在举办 总决赛 URA总决赛半决赛', expected=74) == 74


def test_parent_library_delete_entry_removes_duplicate_only():
    import importlib.util

    spec = importlib.util.spec_from_file_location(
        'desktop_parent_library',
        str(ROOT / 'backend' / 'core' / 'parent_library.py'),
    )
    store = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(store)

    lib = {
        'schema_version': store.SCHEMA,
        'library_id': 'lib-test',
        'name': '测试种马库',
        'revision': 0,
        'entries': [
            dict(entry_id='entry-dup-1', character_name='青云天空', variant_name='星夜猫咪舞会', self={'factors': []}, parents=[None, None]),
            dict(entry_id='entry-dup-2', character_name='青云天空', variant_name='星夜猫咪舞会', self={'factors': []}, parents=[None, None]),
        ],
    }
    updated = store.delete_entry(lib, 'entry-dup-1')
    assert [row['entry_id'] for row in updated['entries']] == ['entry-dup-2']
    try:
        store.delete_entry(updated, 'missing-id')
        raise AssertionError('Expected ValueError for missing entry_id')
    except ValueError:
        pass


def test_personal_events_fallback_matches_fullwidth_dot_title(tmp_path):
    import json
    from core.uaf_cn.personal_events import resolve_choices

    ref = tmp_path / 'cn_uaf_end'
    ek = tmp_path / 'event_knowledge'
    ref.mkdir()
    ek.mkdir()
    roster = {'107402': {'card_id': '107402', 'character_id': '1074', 'name_ja': 'メジロブライト', 'outfit_ja': '清らに星澄むスノーロリィタ', 'source': 'cn'}}
    (ref / 'events.json').write_text(json.dumps({
        'entries': [{
            'story_id': '501074703',
            'source': 'cn',
            'trainee_ids': [],
            'character_ids': ['1074'],
            'support_ids': [],
            'name': '光明漫游新世界',
            'name_ja': 'ブライト・イン・ニューワールド',
            'options': [{'index': 1}, {'index': 2}],
        }]
    }, ensure_ascii=False), encoding='utf-8')
    (ek / 'umaassistant_personal_v1.json').write_text(json.dumps({
        'events': [{
            'source_id': 'umaassistant:0fe912ddd10e9a41',
            'owner_type': 'character',
            'owner_name_ja': 'メジロブライト（清らに星澄むスノーロリィタ）',
            'titles': {'ja': 'ブライト．イン．ニューワールド'},
            'options': [{'index': 1}, {'index': 2}],
        }]
    }, ensure_ascii=False), encoding='utf-8')

    ev, meta = resolve_choices(
        {'personal_event_choices': {'umaassistant:0fe912ddd10e9a41': 1}},
        ref, roster, '107402', {},
    )
    assert ev == {'501074703': 1}
    assert not meta.get('event_choice_warnings')


def test_proactive_quota_race_log_event_no_duplicate_kind():
    """Regression test for T-20270101-024 (BF-691abd1a): log.event(kind, **data) collided with kind=q['kind']."""
    import ast
    from core.career_runtime.device import Log

    pilot_path = ROOT / 'pacer' / 'backend' / 'core' / 'uaf_cn' / 'pilot.py'
    tree = ast.parse(pilot_path.read_text(encoding='utf-8'))
    found = False
    for node in ast.walk(tree):
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'event':
            if node.args and isinstance(node.args[0], ast.Constant) and node.args[0].value == 'proactive-quota-race':
                found = True
                kw_names = [kw.arg for kw in node.keywords if kw.arg is not None]
                assert 'kind' not in kw_names, f"duplicate kind= kwarg in log.event: {kw_names}"
                assert 'quota_kind' in kw_names
    assert found, "proactive-quota-race log.event call not found in pilot.py"

    # Also confirm Log.event signature rejects duplicate kind= and accepts quota_kind=
    import tempfile
    with tempfile.TemporaryDirectory() as td:
        log = Log(Path(td))
        log.event('proactive-quota-race', turn=19, quota_kind='fan', urgency='weak_turn', slack=2, eligible_left=3, race='弥生奖', message='ok')
        assert (Path(td) / 'trace.jsonl').is_file()

def _kitafan():
    return dict(uma_id=106803, mode='regular', strategy_id='uaf.r3.reserve',
                aptitude=list('AGECAAABCG'),
                goals=[11,41,43,47,53,55,59,67,69,71,73,75,77],
                schedule={'30':'race.1005.classic.04.first','33':'race.1010.classic.05.second'},
                condition_days=[29], condition_goals=[dict(turn=29,condition_type=3,condition_value=5000)])


def test_kitasan_fan_reading_requires_explicit_consistent_shortfall():
    from core.uaf_cn.quota_race import active_quota_goal
    plan=_kitafan()
    def goal(text, hud='', use=plan):
        return active_quota_goal(_FakePage(text),use,{},23,hud={'goal':hud,'turn':23})
    for marker in ('剩余','剩全','还差','还需'):
        for amount in ('3,613','3.613','3613','３，６１３'):
            text=f'目标获得5000名粉丝成各件{marker}{amount}人'
            assert fan_gap(_FakePage(text))==3613
            for page,compact in ((text,''),('',text),('获得5000名粉丝',text)):
                result=goal(page,compact)
                assert result['gap']==3613 and result['fans']==1387 and result['deadline']==29
    p=_FakePage('目标获得5000名粉丝')
    p.labels.extend([('达成条件剩全',300,118),('3.613人',581,117),('剩余5,000人',300,395)])
    assert fan_gap(p)==3613
    for text in ('目标获得5000名粉丝','粉丝达到5,000人','目标获得5000名粉丝 3,613人',
                 '目标获得5000名粉丝剩余5,000人','获得5000名粉丝剩余5,001人',
                 '获得5000名粉丝剩余0人','获得5000名粉丝剩余3.61人','获得5000名粉丝剩余3,61.3人',
                 '获得5000名粉丝剩余3613次','在 G1 赛事中剩余 2 次',
                 '获得5000名粉丝剩余3,613人目标达成！'):
        assert goal(text) is None
    raw='目标获得5000名粉丝成各件剩全3.613人'
    assert goal(raw,'粉丝达到5000人剩余3,614人') is None
    assert goal(raw,'目标获得3000名粉丝') is None
    assert goal(raw,'目标已达成') is None
    assert goal('条件已达成',raw) is None
    wrong=dict(plan,condition_goals=[dict(turn=29,condition_type=2,condition_value=3),
                                  dict(turn=45,condition_type=3,condition_value=5000)])
    assert goal(raw,use=wrong) is None
    assert goal(raw,use=dict(plan,condition_goals=[dict(turn=29,condition_type=3,condition_value=3000)])) is None


def test_real_cn_race_thresholds_are_not_first_prizes():
    from core.uaf_cn.quota_race import active_quota_goal
    plan=_kitafan()
    for gap,day,expected in [(3613,23,[23,24]),(2613,24,[24,28]),(2613,25,[28]),
                             (4000,23,[23,24]),(4001,23,[]),(3250,25,[28]),(3251,25,[])]:
        p=_FakePage(f'目标获得5000名粉丝成各件剩全{gap}人')
        q=active_quota_goal(p,plan,{},day)
        days,today=eligible_quota_turns(plan,{},day,q)
        assert days==expected
        if day==23 and today:
            assert (today[0]['name_zh_cn'],today[0]['min_fans'],today[0]['fan_reward'])==('希望锦标赛',1000,7000)
    q=dict(kind='fan',gap=2613,total=5000,deadline=29)
    assert eligible_quota_turns(plan,{'uaf_schedule':{'28':'booked'}},25,q)==([],[])
    assert eligible_quota_turns(plan,{'uaf_fixed':[28]},25,q)==([],[])
    assert eligible_quota_turns(dict(plan,aptitude=['G']*10),{},25,q)==([],[])
    assert eligible_quota_turns(dict(plan,aptitude=[]),{},25,q)==([],[])


def test_proactive_uses_actual_calendar_and_survival_window():
    plan=_kitafan()
    good=_entry(0,gain=(106,8,13,3,8),shining=True,cards=3)
    weak=_entry(0)
    for t,amount in ((23,'3.613'),(24,'2.613'),(25,'2.613'),(28,'2.613')):
        hud=dict(turn=t,vital=80,goal=f'目标获得5000名粉丝成各件剩全{amount}人')
        def choose(entry):
            return evaluate_proactive_quota_race(_FakePage(''),plan,{},hud,entry)
        if t in (23,24):
            assert choose(good) is None
            assert choose(weak)['urgency']=='weak_turn'
        elif t==25:
            assert choose(weak) is None
        else:
            result=choose(good)
            assert result['urgency']=='deadline' and result['race']['name_zh_cn']=='弥生奖'
        assert evaluate_proactive_quota_race(_FakePage('目标已达成'),plan,{},hud,weak) is None
    high=_entry(0)
    high['decision']['option']={'rainbow':2}
    assert evaluate_proactive_quota_race(_FakePage('粉丝目标 剩全2.613人'),plan,{},dict(turn=24),high) is None


def test_fan_budget_counts_only_one_reward_per_day_and_excludes_locked_dates():
    from core.uaf_cn.quota_race import fan_warning_plan
    plan=_kitafan()
    def race(prize,minimum=1000):
        return dict(surface='turf',distance_category='medium',grade='G2',name_zh_cn='样例',
                    min_fans=minimum,fan_requirement=prize)
    p=_FakePage('粉丝目标 剩余3,613人')
    cal={'now':(22,race(4000)),'one':(24,race(1800)),'same':(24,race(1900)),
         'locked':(26,race(8000,2000)), 'unknown':(27,race(8000,None))}
    def choose():
        return evaluate_proactive_quota_race(p,plan,{},dict(turn=22),_entry(0,shining=True),calendar_map=cal)
    assert choose()['urgency']=='deadline'
    cal.update(two=(27,race(1900)))
    assert choose() is None
    assert fan_warning_plan(p,plan,{},25)['cancel'] is False
    assert fan_warning_plan(_FakePage('粉丝目标 剩余2,613人'),plan,{},25)['cancel'] is True


def test_fan_deadline_does_not_promise_a_free_action_on_check_day():
    plan = _kitafan()
    row = dict(surface='turf', distance_category='medium', grade='G2',
               name_zh_cn='可报名赛事', min_fans=1000, fan_reward=5400)
    cal = {'now': (28, row), 'check': (29, row)}
    page = _FakePage('目标获得5000名粉丝成各件剩全2.613人')
    for day in (28, 29):
        audit = {}
        result = evaluate_proactive_quota_race(
            page, plan, {}, dict(turn=day), _entry(0, shining=True), calendar_map=cal, audit=audit)
        assert result['urgency'] == 'deadline'
        assert [x['turn'] for x in audit['windows']] == [day]
        assert not audit['future_covers']
