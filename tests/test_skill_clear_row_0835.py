"""An overlapping, legible whole row can avoid a second pass without a single tap."""
from copy import deepcopy
from pathlib import Path

import cv2
import numpy as np
import pytest
from _backend_isolation import backend_imports


@pytest.fixture(scope="module", params=["backend", "pacer/backend/bridges/skills/backend"])
def reader(request):
    with pytest.MonkeyPatch.context() as env:
        env.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
        with backend_imports(Path(__file__).resolve().parents[1] / request.param):
            from core import skill_acquisition_parser
            from core.skill_acquisition_parser_parts import manifest
            from core.autonomous_training import skills
            yield skill_acquisition_parser, manifest, skills


def pair(tmp_path):
    # A 290 px verified scroll. The lower boundary detector misses eight
    # pixels on a partial row. The title and first line of the offer survive.
    paths = [tmp_path / f"page_{i}.png" for i in range(2)]
    im = np.full((1280, 720, 3), 243, np.uint8)
    rng = np.random.default_rng(29835)
    im[638:803, 30:690] = rng.integers(25, 226, (165, 660, 3), dtype=np.uint8)
    paths[1].write_bytes(cv2.imencode('.png', im)[1].tobytes())
    im[928:956] = im[638:666]
    im[956:] = 211
    paths[0].write_bytes(cv2.imencode('.png', im)[1].tobytes())
    items = []
    for i, extent in enumerate(((936, 1029), (638, 803))):
        evidence = dict(page_index=i, source_page=str(paths[i]),
                        normalized_row_bbox=[30, extent[0], 690, extent[1]])
        items.append(dict(name="另一项必学", rarity="normal", frame="normal",
                          acquired=False, plus_available=True, minus_state="disabled",
                          cost=160 if i else None, hint_level=2, discount_percent=20 if i else 30,
                          source_evidence=[evidence], source_pages=[str(paths[i])],
                          description="速度略微提升" if i else "（默认 速度略微提升",
                          unknown_reason=[] if i else ["row_partially_visible", "cost_unreadable"],
                          field_confidence=dict(name=.97, description=.99, cost=.95, structure=.95)))
    return paths, items


def test_whole_row_is_the_only_source(reader, tmp_path):
    api, m, sk = reader
    paths, rows = pair(tmp_path)
    before = deepcopy(rows)
    selected = m._prefer_clear_reobservations(api, rows, paths, {1: 290.0})
    assert rows == before and selected == [before[1]]
    # The same skill may also have a named partial observation at the top
    # of the following screen. If already admitted, do not rewind the list.
    sid = "cn:另一项必学"
    ctx = dict(terminal_build=True, target_mode="race", turn_id="test_terminal_batch_001",
               arc_policy=dict(enabled=True, ladder=dict(tiers=[dict(id='T0', skills=[sid])])))
    skipped = dict(skill_id=sid, reason='partial_row_not_planner_safe',
                   source_evidence=[dict(page_index=2, normalized_row_bbox=[30,468,690,576])])
    report = dict(inventory_packet=dict(allowed_action_ids=[sid]), planner_observation=dict(skipped=[skipped]))
    assert sk._t0_reveal_request(ctx, report, 3) is None
    report['inventory_packet']['allowed_action_ids'] = []
    assert sk._t0_reveal_request(ctx, report, 3) == (sid, 1)


@pytest.mark.parametrize("case", ["missing_shift", "wrong_shift", "title", "hint_pixels", "level",
                                  "price", "uncovered", "different", "clipped", "low_confidence",
                                  "ambiguous", "receipt", "selected", "tier", "too_little", "controls"])
def test_conflicts_and_unverified_edges_are_preserved(reader, tmp_path, case):
    api, m, _ = reader
    paths, rows = pair(tmp_path)
    old, new = rows
    shifts = {1: 290}
    if case == "missing_shift":
        shifts = {}
    elif case == "wrong_shift":
        shifts[1] = 282
    elif case in ('title', 'hint_pixels'):
        im = cv2.imdecode(np.frombuffer(paths[0].read_bytes(), 'uint8'), 1)
        x = 140 if case == 'title' else 522
        im[936:956, x:x+144] = 0
        paths[0].write_bytes(cv2.imencode('.png', im)[1].tobytes())
    elif case == "level":
        old["hint_level"] = 3
    elif case == "price":
        old["cost"] = 180
    elif case == "uncovered":
        old["description"] = new["description"]
    elif case == "different":
        old["name"] += "◎"
    elif case == "clipped":
        new["source_evidence"][0]["normalized_row_bbox"][3] -= 1
    elif case == "low_confidence":
        new["field_confidence"]["cost"] = .76
    elif case == "ambiguous":
        rows.append(deepcopy(new))
    elif case == "receipt":
        old["source_evidence"][0]["source_page"] = str(paths[1])
    elif case == "selected":
        new['minus_state'] = 'available'
    elif case == "tier":
        new['rarity'] = 'gold'
    elif case == "too_little":
        old['source_evidence'][0]['normalized_row_bbox'][1] = 941
    elif case == "controls":
        new["plus_available"] = False
    assert m._prefer_clear_reobservations(api, rows, paths, shifts) == rows

