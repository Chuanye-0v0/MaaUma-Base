"""Optional fixed-crop growth observations; no extra captures or navigation."""
import re

import cv2


def _read_crop(crop, reader):
    if reader is None:
        from core.auto_trainer.career_goal_perception import _GOAL_REGION_READER
        reader = _GOAL_REGION_READER.read_line
    try:
        text, confidence = reader(crop)
        return re.sub(r"\s+", "", text), float(confidence)
    except Exception:
        return "", 0.


def _line(image, roi, reader=None):
    x1, y1, x2, y2 = roi
    return _read_crop(image[y1:y2, x1:x2], reader)


def _percentage(text):
    match = re.fullmatch(r"([0-9]{1,3}(?:\.[0-9]+)?)[%％]", text)
    if match and 0 <= float(match[1]) <= 200:
        return float(match[1])
    return None


def read_expectation(image, reader):
    roi = (35, 302, 179, 348)
    text, confidence = _line(image, roi, reader)
    value = _percentage(text)
    # Trim the top/bottom decoration. Leave extra room for the leftmost
    # digit and keep the percent sign. Line OCR resizes this band as a unit.
    band = (30, 306, 179, 344)
    crop = image[band[1]:band[3], band[0]:band[2]]
    gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY) if crop.ndim == 3 else crop
    gray = cv2.normalize(gray, None, 0, 255, cv2.NORM_MINMAX)
    other_text, other_conf = _read_crop(cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR), reader)
    other = _percentage(other_text)
    primary = {"text": text, "confidence": confidence, "roi": list(roi)}
    secondary = {"text": other_text, "confidence": other_conf, "roi": list(band)}
    if (value is not None and other is not None and value != other
            and confidence >= .9 and other_conf >= .9):
        return None, {**primary, "reread": secondary, "read_mode": "same_frame_conflict"}
    if value is not None and confidence >= .9:
        mode = "same_frame_agreement" if other == value and other_conf >= .9 else "original_field"
        return value, {**primary, "reread": secondary, "read_mode": mode}
    if other is not None and other_conf >= .95 and (value is None or value == other):
        return other, {**secondary, "original": primary, "read_mode": "trimmed_border_same_frame"}
    return None, {}


def _balance_regions(period):
    # Overseas removes one lower-row button, shifting the balance left.
    domestic = (422, 1170, 510, 1208)
    overseas = (355, 1167, 435, 1203)
    year, month = (period or {}).get("year_index"), (period or {}).get("month")
    if year == 1:
        return (domestic,)
    if year in (2, 3) and type(month) is int and 1 <= month <= 12:
        return (overseas if 7 <= month <= 9 else domestic,)
    return domestic, overseas


def read_menu_growth(image, turn, *, reader=None, period=None):
    result = {"status": "unknown", "turn_index": turn, "evidence": {}}
    if image is None or image.shape[:2] != (1280, 720):
        return result
    expectation, evidence = read_expectation(image, reader)
    if evidence:
        result["evidence"]["expectation"] = evidence
    if expectation is not None:
        result["expectation"] = expectation
    elif evidence.get("read_mode") == "same_frame_conflict":
        result["expectation_quarantine"] = {"reason": "same_frame_conflict"}
    balances = []
    for roi in _balance_regions(period):
        text, confidence = _line(image, roi, reader)
        primary_number = int(text) if re.fullmatch(r"[0-9]{1,4}", text) else None
        mode = 'original_field'
        if primary_number is None or confidence < .9:
            # The capsule's right/bottom edge can be read as a decimal dot.
            # Keep its left edge (including a four-digit leading character),
            # and re-read only this same field. No new frame or looser parsing.
            inner = (roi[0], roi[1] + 4, roi[2] - 5, roi[3] - 5)
            fallback_text, fallback_confidence = _line(image, inner, reader)
            fallback_number = int(fallback_text) if re.fullmatch(r"[0-9]{1,4}", fallback_text) else None
            if (fallback_number is not None and fallback_confidence >= .95
                    and (primary_number is None or primary_number == fallback_number)):
                text, confidence, roi, mode = fallback_text, fallback_confidence, inner, 'trimmed_border_same_frame'
            else:
                continue
        if re.fullmatch(r"[0-9]{1,4}", text) and confidence >= .9:
            balances.append((int(text), text, confidence, roi, mode))
    if balances and len({row[0] for row in balances}) == 1:
        amount, text, confidence, roi, mode = max(balances, key=lambda row: row[2])
        result["adaptation_points"] = amount
        result["evidence"]["adaptation_points"] = {
            "text": text, "confidence": confidence, "roi": list(roi), "read_mode": mode}
    if expectation is not None or "adaptation_points" in result:
        result["status"] = "accepted"
    return result


def read_training_growth(image, training_type, *, reader=None):
    result = {"status": "unknown"}
    if image is None or image.shape[:2] != (1280, 720):
        return result
    text, confidence = _line(image, (94, 198, 221, 233), reader)
    match = re.search(r"(?:等级|等級|[Ll][Vv]\.?)\s*([1-5])$", text)
    if match and confidence >= .9:
        result.update(status="accepted", training_level=int(match[1]),
                      evidence={"text": text, "confidence": confidence})
    return result
