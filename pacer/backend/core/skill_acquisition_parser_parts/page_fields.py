"""Read skill points, page identity, cost and hints."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..skill_acquisition_parser import TesseractRuntime


def read_current_skill_points(
    facade,
    image: np.ndarray, *, runtime: TesseractRuntime | None = None
) -> int | None:
    normalized, _scale = facade._normalize_image(image)
    crop = normalized[395:445, 520:650]
    enlarged = facade.cv2.resize(
        crop, None, fx=3, fy=3, interpolation=facade.cv2.INTER_CUBIC
    )

    def _vote(values: list[int]) -> int | None:
        if len(values) < 2:
            return None
        counts = facade.Counter(values)
        value, votes = counts.most_common(1)[0]
        if votes >= 2 and sum(count == votes for count in counts.values()) == 1:
            return value
        return None

    def _read_channel_thresholds(
        channel: np.ndarray, thresholds: tuple[int, ...]
    ) -> list[int]:
        found: list[int] = []
        for threshold in thresholds:
            _ignored, binary = facade.cv2.threshold(
                channel, threshold, 255, facade.cv2.THRESH_BINARY
            )
            text, _confidence = facade._ocr_data(
                binary,
                lang="eng",
                psm=7,
                whitelist="0123456789",
                runtime=runtime,
            )
            tokens = [
                int(token)
                for token in facade.re.findall(r"\d+", text)
                if 0 <= int(token) <= 99999
            ]
            if len(tokens) == 1:
                found.append(tokens[0])
        return found

    gray = facade.cv2.cvtColor(enlarged, facade.cv2.COLOR_BGR2GRAY)
    threshold_values = _read_channel_thresholds(gray, (170, 190, 200))
    voted_gray = _vote(threshold_values)
    if voted_gray is not None:
        return voted_gray

    raw_values = facade._read_numeric_tokens(crop, psm=7, runtime=runtime)
    raw_plausible = [value for value in raw_values if 0 <= value <= 99999]
    if (
        len(threshold_values) == 1
        and len(raw_plausible) == 1
        and threshold_values[0] == raw_plausible[0]
    ):
        return threshold_values[0]

    # Orange skill-point digits can split in grayscale; the blue channel gives
    # higher contrast against the light background.
    blue_values = _read_channel_thresholds(enlarged[:, :, 0], (110, 140, 170))
    voted_blue = _vote(blue_values)
    if voted_blue is not None:
        if len(raw_plausible) == 1 and raw_plausible[0] != voted_blue:
            return None
        if len(raw_plausible) == 1 and raw_plausible[0] == voted_blue:
            return voted_blue
        if not raw_plausible and blue_values.count(voted_blue) >= 3 and (
            not threshold_values or voted_blue in threshold_values
        ):
            return voted_blue
    return None


def inspect_skill_acquisition_page(
    facade,
    image: np.ndarray, *, runtime: TesseractRuntime | None = None
) -> dict[str, Any]:
    normalized, _scale = facade._normalize_image(image)
    title_crop = facade.cv2.resize(
        normalized[3:38, 20:135],
        None,
        fx=4,
        fy=4,
        interpolation=facade.cv2.INTER_CUBIC,
    )
    title_text, title_confidence = facade._ocr_data(title_crop, psm=7, runtime=runtime)
    normalized_title = facade.re.sub(r"\s+", "", title_text)
    title_region = normalized[0:45, 0:180]
    title_hsv = facade.cv2.cvtColor(title_region, facade.cv2.COLOR_BGR2HSV)
    title_purple = float(
        facade.np.mean(
            (title_hsv[:, :, 0] >= 115)
            & (title_hsv[:, :, 0] <= 160)
            & (title_hsv[:, :, 1] > 40)
            & (title_hsv[:, :, 2] > 60)
        )
    )
    title_white = float(
        facade.np.mean((title_hsv[:, :, 1] < 60) & (title_hsv[:, :, 2] > 175))
    )
    title_visual_matches = title_purple > 0.35 and title_white > 0.30
    title_matches = "技能" in normalized_title and "获取" in normalized_title
    current_points = facade.read_current_skill_points(normalized, runtime=runtime)
    row_count = len(facade.detect_skill_row_boxes(normalized))
    accepted = (
        (title_matches or title_visual_matches)
        and current_points is not None
        and row_count > 0
    )
    return {
        "accepted": accepted,
        "title_ocr": title_text,
        "title_confidence": round(title_confidence, 4),
        "title_matches": title_matches,
        "title_visual_matches": title_visual_matches,
        "title_visual_evidence": {
            "purple_ratio": round(title_purple, 4),
            "white_ratio": round(title_white, 4),
        },
        "current_skill_points": current_points,
        "detected_usable_rows": row_count,
    }


def _read_cost(
    facade,
    row: np.ndarray,
    *,
    top_partial: bool = False,
    runtime: TesseractRuntime | None = None,
) -> int | None:
    height = row.shape[0]
    start_y = 0 if top_partial else 45
    # Keep the full price glyphs while excluding both the gray minus button
    # and green plus control.  Starting too far left can turn visible 81 into
    # 31; ending too far right can turn it into 381.
    values = facade._read_numeric_tokens(
        row[start_y : min(height, 130), 515:595], psm=6, runtime=runtime
    )
    plausible = [value for value in values if 10 <= value <= 999]
    return plausible[-1] if plausible else None


def parse_hint_ocr_text(facade, raw_text: str) -> tuple[int | None, int | None]:
    compact = (
        facade.re.sub(r"\s+", "", raw_text)
        .upper()
        .replace("O", "0")
        .replace("\N{DEGREE SIGN}", "")
    )
    discount_match = facade.re.search(r"(10|20|30|35|40)%", compact)
    discount = int(discount_match.group(1)) if discount_match else None
    prefix = compact[: discount_match.start()] if discount_match else compact
    level_match = facade.re.search(r"(?:\u7b49\u7ea7|[A-Z]{1,4}R)([1-5])\D*$", prefix)
    level = int(level_match.group(1)) if level_match else None
    return level, discount


def _read_hint(
    facade,
    row: np.ndarray, *, runtime: TesseractRuntime | None = None
) -> tuple[int | None, int | None, str]:
    height = row.shape[0]
    raw_attempts: list[str] = []
    discount_only: int | None = None
    # A scrolled row at the top can expose only the lower half of the hint
    # bubble.  Try short crops first so the price below does not dominate OCR.
    for crop_height in (50, 60, 78):
        bubble = row[0 : min(height, crop_height), 492:608]
        if bubble.size == 0:
            continue
        hsv = facade.cv2.cvtColor(bubble, facade.cv2.COLOR_BGR2HSV)
        white_text = (
            (hsv[:, :, 1] < 90) & (hsv[:, :, 2] > 190)
        ).astype(facade.np.uint8) * 255
        variants = (
            white_text,
            facade.cv2.dilate(
                white_text,
                facade.cv2.getStructuringElement(facade.cv2.MORPH_RECT, (2, 2)),
                iterations=1,
            ),
        )
        for variant in variants:
            prepared = facade.cv2.resize(
                255 - variant,
                None,
                fx=4,
                fy=4,
                interpolation=facade.cv2.INTER_NEAREST,
            )
            raw_text, _confidence = facade._ocr_data(
                prepared, lang="eng", psm=6, runtime=runtime
            )
            raw_attempts.append(raw_text)
            level, discount = facade.parse_hint_ocr_text(raw_text)
            if level is not None and discount is not None:
                return level, discount, " | ".join(raw_attempts)
            if discount is not None and discount_only is None:
                discount_only = discount
    return None, discount_only, " | ".join(raw_attempts)
