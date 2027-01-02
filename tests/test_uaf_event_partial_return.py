"""Offline UAF event returns with an incomplete first frame and a fading sparkle."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.mark.parametrize('case', [
    'fast', 'partial', 'missing_text', 'stuck', 'unreadable', 'reordered', 'other_title',
])
def test_three_effects_require_three_matching_buttons_before_manual_choice(tmp_path, case):
    with backend_imports(Path(__file__).resolve().parents[1] / 'pacer/backend'):
        from core.career_runtime.screen import Page, Hold
        from core.uaf_cn import events

        def screen(image, labels):
            return Page(image, dict(tokens=[dict(text=s, bbox=[100, y-8, 420, y+8], confidence=.99)
                                             for s, y in labels]))

        title = '小栗帽的大胃王比赛'
        rows = ('尽情去战斗吧', '希望你可以节制一点', '吃吧吃吧将一切都吃光吧')
        centers = (605, 717, 829)

        def choices(names=rows, heading=title):
            image = np.full((1280, 720, 3), 55, np.uint8)
            for y in centers[:len(names)]:
                image[y-36:y+37, 26:694] = 248
            if len(names) == 3:
                image[864:921, 338:361] = 248
            return screen(image, [(heading, 261), *zip(names, centers), ('选项效果', 922)])

        # Render the three bands parsed by the real effects reader.
        image = np.zeros((1280, 720, 3), np.uint8)
        labels = [('选项', 320), ('关闭', 927)]
        for i, effect in enumerate(('速度+1', '体力+1', '技能点数+50')):
            y = 405 + i*130
            image[y:y+28, 65:670] = (20, 195, 150)
            labels.append((effect, y+70))
        modal = screen(image, labels)
        partial, full = choices(rows[:2]), choices()
        assert events.button_points(full) == [(360, y) for y in centers]
        assert len(events.effects(modal)) == 3
        returns = {
            'fast': [full],
            'partial': [partial, partial, full],
            'missing_text': [choices((*rows[:2], '')), full],
            'stuck': [partial] * 12,
            'unreadable': [choices((*rows[:2], ''))] * 12,
            'reordered': [partial] + [choices((rows[1], rows[0], rows[2]))] * 3,
            'other_title': [partial] + [choices(heading='另一个事件')] * 3,
        }[case]
        folder = tmp_path / 'cn_uaf_end'
        folder.mkdir()
        fixture = dict(name=title, story_id='sample', trainee_ids=[], options=[{}, {}, {}])
        (folder / 'events.json').write_text(json.dumps(dict(entries=[fixture])), encoding='utf8')
        plan = dict(uma_id=100601, deck=[], event_choices={'sample': 2}, personal_event_option_counts={'sample': 3})
        host = SimpleNamespace(assets=tmp_path/'uaf', plan=plan, state={}, log=Mock(root=tmp_path/'run'),
                               page=Mock(side_effect=[modal, *returns]), tap=Mock(), save=Mock())
        if case in ('fast', 'partial', 'missing_text'):
            assert events.Events.handle_options(host, partial)
            assert host.tap.call_count == 3
            assert host.tap.call_args.args[1] == (360, 717)
            assert host.log.event.call_args.kwargs['source'] == '方案指定'
        else:
            reason = {'stuck': '选项布局变化', 'unreadable': '选项文字未读全'}.get(case, '标题或选项变化')
            with pytest.raises(Hold, match=reason):
                events.Events.handle_options(host, partial)
            assert host.tap.call_count == 2
        assert [c.args[0] for c in host.tap.call_args_list[:2]] == ['event-effects', 'hide-effects']
        assert host.page.call_count == 1 + len(returns)
