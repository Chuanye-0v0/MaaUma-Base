"""Offline frame fixtures for guild shoe labels and request overlays."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module")
def observe():
    with backend_imports(Path(__file__).resolve().parents[1] / "backend"):
        from core.guild_daily.observer import observe as read_frame
        yield read_frame


def frame(observe, rows, green=()):
    image = np.full((1280, 720, 3), 240, np.uint8)
    for x0, y0, x1, y1 in green:
        image[y0:y1, x0:x1] = (40, 190, 80)
    labels = [dict(text=text, bbox=box, confidence=.99) for text, box in rows]
    return observe(cv2.imencode(".png", image)[1].tobytes(), image, labels)


@pytest.mark.parametrize("word,expected", [
    ("短距高跑鞋", "short"), ("短距窝跑鞋", "short"), ("短距商跑鞋", "short"),
    ("中距高跑鞋", "middle"), ("长距高跑鞋", "long"), ("短距离跑鞋", "short"),
    ("短距高优胜锦旗", None), ("长距离优胜锦旗", None),
    ("短距外跑鞋", None), ("短距高跑鞋中距离跑鞋", None),
])
def test_donation_identity_is_unique(observe, word, expected):
    result = frame(observe, [
        ("道具捐赠请求", [264, 50, 456, 83]), ("剩余时间剩余7小时", [488, 757, 675, 780]),
        (word, [272, 798, 462, 824]), ("捐赠", [578, 846, 646, 878]),
        ("已捐1个", [276, 862, 376, 886]), ("5/10", [475, 862, 536, 887]),
        ("团友甲3分前", [156, 904, 293, 928]), ("关闭", [320, 1164, 399, 1202])
    ], [(548, 831, 676, 893)])
    actions = [a for a in result["actions"] if a.startswith("donate_")]
    assert result["page"] == "guild_requests"
    if expected is None:
        assert not result["requests"] and not actions
        assert result["skipped_pennants" if "锦旗" in word else "unresolved_requests"] == 1
    else:
        assert [r["item"] for r in result["requests"]] == [expected]
        assert actions == ["donate_" + result["requests"][0]["key"]]
        assert not result.get("unresolved_requests")


@pytest.mark.parametrize("duplicate", [False, True])
def test_ocr_picker_needs_one_row_and_no_implicit_selection(observe, duplicate):
    rows = [("道具捐赠请求", [263, 48, 458, 84]), ("跑鞋", [167, 119, 235, 150]),
            ("短距窝跑鞋", [165, 197, 286, 223]), ("英里跑鞋", [158, 337, 260, 367]),
            ("中距离跑鞋", [160, 481, 283, 507]), ("长距离跑鞋", [160, 623, 283, 650]),
            ("泥地跑鞋", [159, 766, 259, 793]), ("取消", [320, 1163, 399, 1201])]
    if duplicate:
        rows.append(("短距离跑鞋", [165, 251, 286, 279]))
    result = frame(observe, rows)
    assert result["page"] == "guild_request_picker"
    assert result["selected_item"] is None and "confirm_request" not in result["actions"]
    if duplicate:
        assert "select_short" not in result["actions"]
    else:
        assert result["actions"]["select_short"]["label"] == "短距离跑鞋"
        assert result["actions"]["select_short"]["item"] == "short"


@pytest.mark.parametrize("header", ["regular", "low", "missing"])
@pytest.mark.parametrize("kind", ["normal", "mixed", "missing", "disabled"])
def test_confirm_ignores_picker_and_cooldown_text(observe, header, kind):
    rows = [("道具捐赠请求", [263, 48, 458, 84]), ("英里跑鞋", [158, 337, 260, 367]),
            ("捐赠上限", [292, 611, 382, 637]), ("发送选中道具的捐赠请求。", [215, 657, 496, 686]),
            ("是否确认执行？", [275, 692, 437, 718]), ("8小时内无法进行新的请求", [219, 739, 501, 764]),
            ("泥地跑鞋", [159, 900, 259, 927]), ("取消", [159, 814, 242, 855]),
            ("确定", [478, 817, 560, 855]), ("取消", [320, 1163, 399, 1201])]
    if header == "regular":
        rows.append(("请求确认", [295, 395, 427, 432]))
    elif header == "low":
        rows.append(("请求确认", [295, 445, 427, 479]))
        rows = [r for r in rows if r[0] not in ("发送选中道具的捐赠请求。", "是否确认执行？")]
    if kind != "missing":
        rows.append(("短距高跑鞋", [158, 484, 285, 513]))
    if kind == "mixed":
        rows.append(("长距离跑鞋", [158, 525, 285, 554]))
    result = frame(observe, rows, [] if kind == "disabled" else [(380, 795, 659, 873)])
    assert result["page"] != "guild_request_active"
    if kind in ("mixed", "missing"):
        assert not result["actions"]
        return
    assert result["page"] == "guild_request_confirm" and result["item"] == "short"
    assert result["actions"]["close"]["point"][1] < 900
    assert ("confirm_request" in result["actions"]) == (kind == "normal")


def test_cooldown_still_stops_without_another_request(observe):
    result = frame(observe, [("道具捐赠请求", [260, 362, 450, 398]),
                             ("距离上次请求未满8小时", [149, 523, 540, 561]),
                             ("无法发送请求", [211, 600, 432, 640]),
                             ("确定", [285, 806, 435, 864])])
    assert result["page"] == "guild_request_active"
    assert set(result["actions"]) == {"close"}
