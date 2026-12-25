"""Inspect single and multi-skill success layouts and close controls."""
from __future__ import annotations

from typing import Any, Mapping

import numpy as np


def inspect_skill_purchase_success_dialog(
    facade,
    image: Any, *, reviewed_rows: Mapping[str, Any]
) -> dict[str, Any]:
    rejected = facade._rejected_success_state()
    if not isinstance(reviewed_rows, facade.Mapping) or len(reviewed_rows) != 1:
        return rejected
    review = next(iter(reviewed_rows.values()))
    if not facade._valid_review(review):
        return rejected
    allowed_icon_counts = (
        (1, 2)
        if review.get("rarity_or_icon_type") == "gold"
        else (1,)
    )
    for expected_icon_count in allowed_icon_counts:
        state = facade._inspect_skill_purchase_success_layout(
            image,
            confirmed_item_ids=[str(review["item_id"])],
            expected_icon_count=expected_icon_count,
        )
        if state.get("accepted") is True:
            return state
    return rejected


def inspect_skill_batch_purchase_success_dialog(
    facade,
    image: Any, *, reviewed_rows: Mapping[str, Any]
) -> dict[str, Any]:
    rejected = facade._rejected_success_state()
    if not isinstance(reviewed_rows, facade.Mapping) or len(reviewed_rows) != 2:
        return rejected
    reviews = list(reviewed_rows.values())
    if not facade._valid_batch_reviews(reviews):
        return rejected
    return facade._inspect_skill_purchase_success_layout(
        image,
        confirmed_item_ids=[str(review["item_id"]) for review in reviews],
        expected_icon_count=2,
    )


def inspect_skill_multi_purchase_success_dialog(
    facade,
    image: Any, *, confirmed_item_ids: Any
) -> dict[str, Any]:
    rejected = facade._rejected_success_state()
    if (
        not isinstance(image, facade.np.ndarray)
        or image.shape != (1280, 720, 3)
        or not isinstance(confirmed_item_ids, list)
        or not 2 <= len(confirmed_item_ids) <= 6
        or not all(
            isinstance(item_id, str) and item_id
            for item_id in confirmed_item_ids
        )
        or len(set(confirmed_item_ids)) != len(confirmed_item_ids)
    ):
        return rejected
    close_control = facade._outlined_enabled_control(image, (210, 785, 510, 887))
    grid_regions = [
        (30, 475),
        (160, 475),
        (290, 475),
        (420, 475),
        (550, 475),
        (30, 610),
        (160, 610),
        (290, 610),
        (420, 610),
        (550, 610),
    ]
    icon_regions = grid_regions[: len(confirmed_item_ids)]
    trailing_regions = grid_regions[len(confirmed_item_ids) :]
    icon_chroma = [
        facade._icon_chroma_ratio(image[y : y + 125, x : x + 125])
        for x, y in icon_regions
    ]
    trailing_chroma = [
        facade._icon_chroma_ratio(image[y : y + 125, x : x + 125])
        for x, y in trailing_regions
    ]
    if (
        close_control is None
        or any(ratio < 0.35 for ratio in icon_chroma)
        or any(ratio >= 0.20 for ratio in trailing_chroma)
    ):
        return rejected

    runtime = facade.resolve_tesseract_runtime()
    read_text = (
        facade._multi_success_rapidocr_variants
        if "chi_sim" not in getattr(runtime, "available_languages", {"chi_sim"})
        else facade._ocr_variants
    )
    title_crop = image[375:450, 115:610]
    title = read_text(title_crop, runtime=runtime)
    status = read_text(image[735:790, 200:525], runtime=runtime)
    close = read_text(image[810:855, 275:445], runtime=runtime)
    title_ok = facade._supported_exact(
        title, "成功获得技能", minimum=0.90, count=2
    )
    if not title_ok and read_text is not facade._multi_success_rapidocr_variants:
        rapid_title = facade._multi_success_rapidocr_variants(title_crop, runtime=runtime)
        title = title + rapid_title
        title_ok = (
            facade._supported_exact(title, "成功获得技能", minimum=0.90, count=2)
            or facade._supported_exact(rapid_title, "成功获得技能", minimum=0.90, count=1)
        )
    status_ok = facade._supported_exact(
        status, "已获得技能", minimum=0.85, count=4
    )
    close_ok = facade._supported_exact(close, "关闭", minimum=0.40, count=2)
    recognized_text = " ".join(
        str(candidate.get("raw_text", candidate["text"]))
        for candidate in title + status + close
    )
    danger = (
        ["forbidden_resource_text"]
        if facade._contains_forbidden_resource_terms(recognized_text)
        else []
    )
    if not (title_ok and status_ok and close_ok) or danger:
        return rejected
    return {
        "accepted": True,
        "page_kind": "skill_purchase_success",
        "screen_kind": "skill_purchase_success",
        "dialog_title": "成功获得技能",
        "status_text": "已获得技能",
        "confirmed_item_ids": list(confirmed_item_ids),
        "icon_count": len(confirmed_item_ids),
        "icon_chroma": [round(value, 4) for value in icon_chroma],
        "trailing_chroma": [round(value, 4) for value in trailing_chroma],
        "close_control": close_control,
        "dangerous_resource_flags": [],
        "currency_scope": "skill_points_only",
        "observed_currency": "skill_points",
    }


def _icon_chroma_ratio(facade, image: np.ndarray) -> float:
    hsv = facade.cv2.cvtColor(image, facade.cv2.COLOR_BGR2HSV)
    return float(
        facade.np.mean(
            (hsv[:, :, 1] >= 120)
            & (hsv[:, :, 2] >= 150)
        )
    )


def _inspect_skill_purchase_success_layout(
    facade,
    image: Any,
    *,
    confirmed_item_ids: list[str],
    expected_icon_count: int,
) -> dict[str, Any]:
    rejected = facade._rejected_success_state()
    if not isinstance(image, facade.np.ndarray) or image.shape != (1280, 720, 3):
        return rejected
    close_control = facade._outlined_enabled_control(image, (210, 785, 510, 887))
    icon_chroma: list[float] = []
    for icon_index in range(expected_icon_count):
        x0 = 30 + 130 * icon_index
        x1 = x0 + 125
        icon_hsv = facade.cv2.cvtColor(image[475:600, x0:x1], facade.cv2.COLOR_BGR2HSV)
        icon_chroma.append(
            float(
                facade.np.mean(
                    (icon_hsv[:, :, 1] >= 120)
                    & (icon_hsv[:, :, 2] >= 150)
                )
            )
        )
    trailing_x0 = 30 + 130 * expected_icon_count
    trailing_hsv = facade.cv2.cvtColor(
        image[475:600, trailing_x0 : trailing_x0 + 125],
        facade.cv2.COLOR_BGR2HSV,
    )
    trailing_chroma = float(
        facade.np.mean(
            (trailing_hsv[:, :, 1] >= 120)
            & (trailing_hsv[:, :, 2] >= 150)
        )
    )
    if (
        close_control is None
        or any(ratio < 0.35 for ratio in icon_chroma)
        or trailing_chroma >= 0.20
    ):
        return rejected

    runtime = facade.resolve_tesseract_runtime()
    title_crop = image[375:450, 115:610]
    title = facade._ocr_variants(title_crop, runtime=runtime)
    status = facade._ocr_variants(image[735:790, 200:525], runtime=runtime)
    close = facade._ocr_variants(image[810:855, 275:445], runtime=runtime)
    title_ok = facade._supported_exact(title, "成功获得技能", minimum=0.90, count=2)
    if not title_ok:
        rapid_title = facade._multi_success_rapidocr_variants(title_crop, runtime=runtime)
        title = title + rapid_title
        title_ok = (
            facade._supported_exact(title, "成功获得技能", minimum=0.90, count=2)
            or facade._supported_exact(rapid_title, "成功获得技能", minimum=0.90, count=1)
        )
    status_ok = facade._supported_exact(status, "已获得技能", minimum=0.85, count=4)
    close_ok = facade._supported_exact(close, "关闭", minimum=0.40, count=2)
    recognized_text = " ".join(
        str(candidate["text"]) for candidate in title + status + close
    )
    danger = (
        ["forbidden_resource_text"]
        if facade._contains_forbidden_resource_terms(recognized_text)
        else []
    )
    if not (title_ok and status_ok and close_ok) or danger:
        return rejected
    return {
        "accepted": True,
        "page_kind": "skill_purchase_success",
        "screen_kind": "skill_purchase_success",
        "dialog_title": "成功获得技能",
        "status_text": "已获得技能",
        "confirmed_item_ids": list(confirmed_item_ids),
        "success_icon_count": expected_icon_count,
        "close_control": close_control,
        "dangerous_resource_flags": [],
        "currency_scope": "skill_points_only",
        "observed_currency": "skill_points",
    }
