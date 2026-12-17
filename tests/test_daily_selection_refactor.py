"""Offline checks for upright ticket labels, inertial scrolling and disabled horses."""
from copy import deepcopy
from pathlib import Path
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module", autouse=True, params=["backend", "pacer/backend/bridges/skills/backend"])
def selected_backend(request):
    with backend_imports(Path(__file__).resolve().parents[1] / request.param):
        yield


@pytest.mark.parametrize("remaining,count", [(9, 9), (6, 6), (3, 2)])
def test_upright_ticket_counter(remaining, count):
    from core.daily_tasks.observer import read_tokens, observe

    frame = np.full((1280, 720, 3), 220, dtype=np.uint8)

    def label(text, x, y):
        return [[[x, y], [x + 84, y], [x + 84, y + 25], [x, y + 25]], text, .99]

    def ocr(source, **options):
        assert source is frame and options["use_cls"] is False
        return [
            label("一键参赛", 300, 380),
            label(f"{count}/{remaining}", 330, 620),
            label(f"{remaining}/{remaining}{remaining-count}/{remaining}", 425, 707),
            label("参赛！", 480, 815),
        ], None

    result = observe(cv2.imencode(".png", frame)[1].tobytes(), read_tokens(frame, ocr))
    assert result["count"] == count and result["tickets"] == remaining
    assert result["tickets_after"] == remaining - count
    assert "enter_multi" in result["actions"]
    assert ("increase_count" in result["actions"]) == (remaining > count)


def viewport(scores, *, y=800, top=True):
    cells = [dict(score=score, column=i % 5, row_y=y + 157 * (i // 5),
                  portrait=f"{score:016b}" * 4) for i, score in enumerate(scores)]
    return dict(page="selection", candidates=cells, selected=None, sort_field="评价", direction="降序",
                filter_off=True, grid_complete=True, at_top=top, at_bottom=True,
                actions={f"horse_{i}": {} for i in range(len(cells))})


def replay(frames, actions):
    from core.legend_selection.runner import LegendSelectionRunner

    stop = Mock()
    stop.is_set.return_value = stop.wait.return_value = False
    device = Mock()
    device.capture.side_effect = frames

    def step(action, stop, expected):
        assert actions.pop(0) == (action, device.capture.call_count)
        return {"observation": device.capture()}

    device.step.side_effect = step
    result = LegendSelectionRunner(device, lambda event: None, stop).run()
    assert not actions
    return result


def test_open_filter_stops_before_changing_sort_or_choosing_a_horse():
    top = dict(viewport([91]), sort_field="登记日", filter_off=False, filter_state="on")
    result = replay([top], [])
    assert not result["ok"] and result["reason"] == "filter_not_off"
    assert result["failure_observation"]["filter_state"] == "on"
    assert result["device_actions"] == 0


def test_unreadable_filter_is_reobserved_then_distinguished_from_on():
    top = viewport([91])
    unreadable = dict(top, filter_off=False, filter_state=None)
    selected = dict(top, selected=0, surface="A", distance="B", name="可选")
    assert replay([unreadable, top, selected, selected], [("horse_0", 2)])["ok"]
    result = replay([unreadable] * 3, [])
    assert result["reason"] == "filter_not_off" and not result["ok"]
    assert result["failure_observation"]["filter_state"] == "unknown"


def test_moon_race_keeps_filter_diagnostic_after_returning_home(tmp_path, monkeypatch):
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:16384")
    from core.daily_tasks.runner import DailyTasksRunner

    home = dict(page="home", actions={})
    top = dict(viewport([91]), filter_off=False, filter_state="on", actions={"return_home": {}})
    stop = Mock()
    stop.is_set.return_value = stop.wait.return_value = False
    device = Mock(endpoint="offline", output_dir=tmp_path, context={})
    device.capture.side_effect = [home, top]
    pages = {"open_daily_details": dict(page="daily_details", difficulty="困难", multi_enabled=True),
             "open_selection": top, "return_home": home}
    device.step.side_effect = lambda action, *_: {"observation": pages[action]}
    runner = DailyTasksRunner(device, Mock(), stop)
    runner._race_list = lambda: setattr(runner, "current", dict(
        page="daily_races", tickets=5, actions={"open_daily_details": {}}))
    result = runner.run(races=True, rewards=False)
    assert result["reason"] == "filter_not_off" and result["recovered_home"]
    assert result["failure_observation"]["filter_state"] == "on"
    assert result["last_observation"]["page"] == "home"
    assert result["initial_tickets"] == 5 and result["completed_races"] == 0
    assert [c.args[0] for c in device.step.call_args_list] == list(pages)


def test_top_waits_for_stable_positions_and_skips_disabled_slot():
    start = viewport([70], top=False)
    mid = viewport([90, 80], y=875, top=False)
    top = viewport([90, 80])
    top["candidates"][0]["dimmed"] = True
    selected = dict(top, selected=1, surface="A", distance="B", name="可选")
    result = replay([start, mid, top, top, selected, selected], [("scroll_top", 1), ("horse_1", 4)])
    assert result["ok"] and result["selected"]["score"] == 80 and result["rejected"] == 1


def test_disagreeing_names_are_not_confirmed_by_repeating_the_last_frame():
    top = viewport([91])
    changing = [dict(top, selected=0, surface="A", distance="B", name=name) for name in "甲乙丙丁"]
    result = replay([top, *changing], [("horse_0", 1)])
    assert not result["ok"] and result["reason"] == "selected_horse_not_stable"


def test_loading_frames_do_not_consume_the_stable_read_window():
    top = viewport([91])
    selected = dict(top, selected=0, surface="A", distance="B", name="可选")
    result = replay([top, *[{"page": "loading"}] * 4, selected, selected], [("horse_0", 1)])
    assert result["ok"] and result["device_actions"] == 1


def test_full_overlap_clipped_page_does_not_repeat_a_row():
    from core.legend_selection.runner import next_list_overlap

    first = viewport([98, 97, 96, 95, 94], y=901)
    next_page = viewport([98, 97, 96, 95, 94, 93])
    assert next_list_overlap(first, next_page) == 5
    assert next_list_overlap(next_page, viewport([93])) == 1
    changed = deepcopy(next_page)
    changed["candidates"][0]["portrait"] = "1" * 64
    assert next_list_overlap(first, changed) is None
    first["candidates"][0]["dimmed"] = True
    assert next_list_overlap(first, next_page) is None


@pytest.mark.parametrize("plate,portrait,disabled", [(178, 162, True), (255, 162, False), (178, 255, False)])
def test_gray_requires_both_plate_and_portrait(plate, portrait, disabled):
    from core.legend_selection.observer import _grid

    image = np.full((1280, 720, 3), 255, dtype=np.uint8)
    image[685:760, 56:128] = (20, 30, portrait)
    image[789:811, 40:144] = plate
    cells, _, _, _ = _grid(image, [{"text": "19801", "bbox": [54, 791, 124, 809]}])
    assert cells[0]["dimmed"] is disabled


def test_scroll_skips_the_same_scored_row_after_portrait_resampling():
    from core.legend_selection.observer import same_list
    from core.legend_selection.runner import next_list_overlap

    # Real 720p scroll: the row moved from y=956 to 832. Rounding the crop
    # changed 3, 4, 4, 4 and 2 bits respectively.
    scores = [32281, 31949, 31940, 31939, 31934]
    original = [0x8eab4e5886f15b63, 0xba6b5979b57972b6, 0xae633df46468d35b,
                0xae93c9c3e17058b0, 0x965bd091b3756b3e]
    shifted = [0xafab4e5886f15b73, 0xbb6bd969b5797236, 0xaf633df46c61d35b,
               0xaf93c9c3607058b1, 0x975bd091b3756b1e]
    start = dict(viewport(scores, y=956), at_bottom=False)
    clipped = dict(viewport(scores, y=832, top=False), at_bottom=False)
    for old, new, left, right in zip(start['candidates'], clipped['candidates'], original, shifted):
        old['portrait'] = f'{left:064b}'
        new['portrait'] = f'{right:064b}'
    assert next_list_overlap(start, clipped) == 5
    aligned = deepcopy(start)
    for cell in aligned['candidates']:
        cell['row_y'] = 832
    assert not same_list(aligned, clipped)
    assert next_list_overlap(dict(start, candidates=start['candidates'][1:]),
                             dict(clipped, candidates=clipped['candidates'][1:])) is None
    changed = deepcopy(clipped)
    changed['candidates'][2]['score'] -= 1
    assert next_list_overlap(start, changed) is None

    # A fully repeated viewport should trigger a second swipe, not five taps.
    frames, actions = [start], []
    for i in range(5):
        actions.append((f'horse_{i}', len(frames)))
        row = dict(start, selected=i, surface='A', distance='E', name='候选')
        frames.extend([row, row])
    fresh = viewport([30799], top=False)
    for page in (clipped, fresh):
        actions.append(('scroll_next', len(frames)))
        frames.extend([page, page])
    actions.append(('horse_0', len(frames)))
    winner = dict(fresh, selected=0, surface='A', distance='S', name='艾尼风神')
    result = replay(frames + [winner, winner], actions)
    assert result['ok'] and result['checked'] == 6
    assert result['selected']['score'] == 30799
