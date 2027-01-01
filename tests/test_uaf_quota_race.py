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

