"""Read dialog text variants and measure enabled controls."""
from __future__ import annotations

from typing import Any

import numpy as np


def _multi_page_rapidocr_variants(facade, image: np.ndarray, *, runtime: Any) -> list[dict[str, Any]]:
    from core.skill_acquisition_parser import _rapidocr_ocr_data, _rapidocr_join_text

    del runtime
    candidates = []
    for upscale in (2, 3):
        items = _rapidocr_ocr_data(image, upscale=upscale)
        text, confidence = _rapidocr_join_text(items, multi_line=True)
        candidates.append({
            "variant": f"rapidocr_up{upscale}", "text": facade._normalize_ocr_text(text),
            "confidence": round(float(confidence), 4), "raw_items": items,
            # Resource checks retain even tokens below the reader's text filter.
            "raw_text": " ".join(str(item.get("text", "")) for item in items),
        })
    return candidates


def _confirmation_row_slot_state(facade, image: np.ndarray, y: int) -> bool | None:
    crop = image[max(0, y-4):y+171, 24:694]
    edges = facade.cv2.Canny(facade.cv2.cvtColor(crop, facade.cv2.COLOR_BGR2GRAY), 15, 50)
    contours, _ = facade.cv2.findContours(edges, facade.cv2.RETR_LIST, facade.cv2.CHAIN_APPROX_SIMPLE)
    if any(620 <= width <= 665 and 155 <= height <= 172 and -3 <= top-4 <= 5
           for _left, top, width, height in (facade.cv2.boundingRect(c) for c in contours)):
        return True
    interior = image[y+6:y+159, 45:675]
    ink_edges = facade.cv2.Canny(facade.cv2.cvtColor(interior, facade.cv2.COLOR_BGR2GRAY), 15, 50)
    components, _ = facade.cv2.findContours(ink_edges, facade.cv2.RETR_LIST, facade.cv2.CHAIN_APPROX_SIMPLE)
    if not any(max(facade.cv2.boundingRect(c)[2:]) >= 8 for c in components):
        return False
    return None


def _outlined_enabled_control(
    facade,
    image: np.ndarray, region: tuple[int, int, int, int]
) -> dict[str, int] | None:
    x0, y0, x1, y1 = region
    crop = image[y0:y1, x0:x1]
    if crop.size == 0:
        return None
    edges = facade.cv2.Canny(facade.cv2.cvtColor(crop, facade.cv2.COLOR_BGR2GRAY), 25, 80)
    contours, _ = facade.cv2.findContours(edges, facade.cv2.RETR_LIST, facade.cv2.CHAIN_APPROX_SIMPLE)
    boxes = [(x, y, width, height) for x, y, width, height in
             (facade.cv2.boundingRect(c) for c in contours)
             if width >= .80*(x1-x0) and height >= .55*(y1-y0)
             and width <= x1-x0-2 and height <= y1-y0-2]
    if not boxes:
        return None
    centers = [(x+width/2, y+height/2) for x, y, width, height in boxes]
    if (max(p[0] for p in centers)-min(p[0] for p in centers) > 12
            or max(p[1] for p in centers)-min(p[1] for p in centers) > 12):
        return None
    x, y, width, height = max(boxes, key=lambda box: box[2]*box[3])
    label = crop[y+height//4:y+3*height//4, x+width//4:x+3*width//4]
    hsv = facade.cv2.cvtColor(label, facade.cv2.COLOR_BGR2HSV)
    background_value = float(facade.np.percentile(hsv[:, :, 2], 85))
    if int(((hsv[:, :, 1] > 45) & (hsv[:, :, 2] < background_value-35)).sum()) < 20:
        return None
    return dict(x=x0+x+width//2, y=y0+y+height//2)


def _multi_success_rapidocr_variants(facade, image: np.ndarray, *, runtime: Any) -> list[dict[str, Any]]:
    from core.skill_acquisition_parser import _rapidocr_ocr_data, _rapidocr_join_text

    del runtime
    candidates = []
    for variant, prepared in facade._prepare_text_variants(image):
        items = _rapidocr_ocr_data(prepared, upscale=1)
        text, confidence = _rapidocr_join_text(items, multi_line=True)
        candidates.append({
            "variant": variant, "text": facade._normalize_ocr_text(text),
            "confidence": round(float(confidence), 4), "raw_items": items,
            "raw_text": " ".join(str(item.get("text", "")) for item in items),
        })
    return candidates


def _ocr_variants(facade, image: np.ndarray, *, runtime: Any) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for variant, crop in facade._prepare_text_variants(image):
        for psm in (6, 7):
            text, confidence = facade._ocr_data(crop, psm=psm, runtime=runtime)
            normalized = facade._normalize_ocr_text(text)
            if normalized:
                candidates.append(
                    {
                        "variant": variant,
                        "psm": psm,
                        "text": normalized,
                        "confidence": round(float(confidence), 4),
                    }
                )
    return candidates


def _final_green_control(facade, image: np.ndarray) -> dict[str, int] | None:
    candidates = []
    for button in facade.Perception().detect_green_buttons(image):
        x, y, width, height = button.bbox
        center_x, center_y = button.center
        if (
            button.kind == "primary_green"
            and button.score >= 0.90
            and 350 <= x <= 390
            and 1120 <= y <= 1160
            and 250 <= width <= 320
            and 60 <= height <= 95
            and 495 <= center_x <= 540
            and 1160 <= center_y <= 1205
        ):
            candidates.append(button)
    if len(candidates) != 1:
        return None
    button = candidates[0]
    x, y, width, height = button.bbox
    if facade._bright_green_ratio(image[y : y + height, x : x + width]) < 0.75:
        return None
    return {"x": int(button.center[0]), "y": int(button.center[1])}


def _bright_green_ratio(facade, image: np.ndarray) -> float:
    if image.size == 0:
        return 0.0
    hsv = facade.cv2.cvtColor(image, facade.cv2.COLOR_BGR2HSV)
    return float(
        facade.np.mean(
            (hsv[:, :, 0] >= 35)
            & (hsv[:, :, 0] <= 85)
            & (hsv[:, :, 1] >= 130)
            & (hsv[:, :, 2] >= 150)
        )
    )


def _white_ratio(facade, image: np.ndarray) -> float:
    if image.size == 0:
        return 0.0
    hsv = facade.cv2.cvtColor(image, facade.cv2.COLOR_BGR2HSV)
    return float(facade.np.mean((hsv[:, :, 1] < 45) & (hsv[:, :, 2] > 180)))
