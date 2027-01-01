"""TP item rows must not depend on recognising adjacent item names."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(params=["backend", "pacer/backend"])
def parser(request):
    with backend_imports(ROOT / request.param):
        if request.param == "backend":
            from core import tp_refill_perception as tp
        else:
            from core.auto_trainer import tp_refill as tp
        yield tp


def menu(*, extra="星之果实", drink=True, stock=True, split=False, offset=0, duplicate=False):
    image = np.full((1280, 720, 3), 240, np.uint8)
    tokens, boxes = [], []

    def token(text, x, y, width=74):
        tokens.append(dict(text=text, bbox=[x, y-12, x+width, y+12], confidence=0.99))

    def button(text, x, y):
        boxes.append((x-54, y-29, 108, 58))
        image[y-29:y+29, x-54:x+54] = 255
        image[y-8:y+8, x-12:x+12] = (40, 70, 110)
        token(text, x-24, y, 48)

    token("回复训练值", 280, 64)
    button("关闭", 360, 1180)
    for label, y in [("宝石", 181), ("能量饮料30", 321), (extra, 457), ("角色制作的巧克力", 594)]:
        y += offset
        if label == "能量饮料30" and split:
            token("能量饮料", 155, y-34, 95)
            token("30", 252, y-34, 31)
        elif label:
            token(label, 155, y-34)
        if stock:
            token("持有数", 171, y+7)
            token("48" if label == "能量饮料30" else "1", 279, y+7, 26)
        if drink or label != "能量饮料30":
            button("使用", 610, y)
        if duplicate and label == "能量饮料30":
            button("使用", 465, y)
    return image, dict(tokens=tokens, bbox=[8, 32, 712, 1250]), boxes


def observe(parser, *, remaining=None, returning=False, **kwargs):
    image, foreground, boxes = menu(**kwargs)
    return parser.analyze_tp_controls(image, foreground=foreground, boxes=boxes,
        remaining=remaining if remaining is not None else {"tp_items": 10, "carrots": 300},
        returning=returning)


@pytest.mark.parametrize("extra", ["星之果实", "限时赠品", "", "巧克力"])
def test_medicine_owns_only_its_use_and_stock(parser, extra):
    result = observe(parser, extra=extra)
    assert result["state"] == "choose_tp_item"
    assert tuple(result["center"]) == (610, 321) and result["observed_item_stock"] == 48


def test_scrolled_split_title_and_missing_stock(parser):
    result = observe(parser, extra="", stock=False, split=True, offset=61)
    assert result["state"] == "choose_tp_item"
    assert tuple(result["center"]) == (610, 382) and result["observed_item_stock"] is None


@pytest.mark.parametrize("conditions", [dict(drink=False), dict(duplicate=True)])
def test_no_borrowing_neighbour_or_falling_through_to_gems(parser, conditions):
    result = observe(parser, **conditions)
    assert result["reason"] == "tp_item_same_row_use_unverified"
    assert "center" not in result


def test_existing_budget_and_no_repeat(parser):
    assert observe(parser, remaining={"tp_items": 0, "carrots": 0})["reason"] == "tp_refill_limit"
    assert tuple(observe(parser, remaining={"tp_items": 0, "carrots": 30})["center"]) == (610, 181)
    assert observe(parser, returning=True)["state"] == "close_tp_menu"


def test_full_page_fallback_and_scaled_coordinates(tmp_path):
    with backend_imports(ROOT / "pacer/backend"):
        from core.auto_trainer import ordinary_career_start as route
        image, foreground, boxes = menu()
        path = tmp_path / "tp.png"
        cv2.imencode(".png", cv2.resize(image, (1440, 2560)))[1].tofile(str(path))
        config = SimpleNamespace(max_tp_items=10, max_carrots=300)
        with (patch.object(route, "analyze_tp_refill", return_value=None),
              patch.object(route, "ocr_tokens", return_value=foreground["tokens"]),
              patch.object(route, "button_boxes", return_value=boxes),
              patch.object(route, "connecting_overlay_visible", return_value=False),
              patch.object(route, "career_comic_loading_visible", return_value=False)):
            result = route.analyze_ordinary_start_frame(path, config=config, phase="refill", support_start_verified=True)
        assert result["state"] == "choose_tp_item" and result["center"] == [1220, 642]
