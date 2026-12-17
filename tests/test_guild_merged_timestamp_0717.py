"""Donation rows whose nickname and relative age share one OCR token."""
import hashlib

import cv2
import numpy as np
import pytest


@pytest.fixture(scope="module")
def observe():
    from pathlib import Path
    from _backend_isolation import backend_imports

    with backend_imports(Path(__file__).resolve().parents[1] / "backend"):
        from core.guild_daily.observer import observe
        yield observe


def observe_donation(observe, label, *, member_name=None):
    image = np.zeros((1280, 720, 3), np.uint8)
    image[315:385, 520:680] = (45, 218, 72)
    tokens = [
        dict(text="道具捐赠请求", bbox=[100, 50, 620, 83], confidence=1),
        dict(text="短距离跑鞋", bbox=[70, 285, 230, 315], confidence=1),
        dict(text="捐赠", bbox=[550, 330, 640, 365], confidence=1),
        dict(text=label, bbox=[40, 397, 304, 426], confidence=1),
    ]
    if member_name:
        tokens[-1]["member_name"] = member_name
    return observe(cv2.imencode(".png", image)[1].tobytes(), image, tokens)


@pytest.mark.parametrize("age", ["31分前", "3分钟前", "2小时以内", "12秒前", "1天前"])
def test_merge_preserves_donation_key(observe, age):
    expected_key = hashlib.sha256("小小川叶|short".encode()).hexdigest()[:24]
    result = observe_donation(observe, "小小川叶" + age)
    assert result["requests"][0]["key"] == expected_key
    assert "donate_" + expected_key in result["actions"]
    assert not result.get("unresolved_requests")


def test_refined_name_beats_text_suffix(observe):
    result = observe_donation(observe, "小小川叶131分前", member_name="小小川叶1")
    key = hashlib.sha256("小小川叶1|short".encode()).hexdigest()[:24]
    assert result["requests"][0]["key"] == key
    assert "donate_" + key in result["actions"]


def test_time_only_is_not_a_member(observe):
    result = observe_donation(observe, "31分前")
    assert not result["requests"]
    assert not any(key.startswith("donate_") for key in result["actions"])
    assert result["unresolved_requests"] == 1
