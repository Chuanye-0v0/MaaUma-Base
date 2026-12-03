"""Read and verify fan-shortfall race cards from positioned OCR and badge pixels."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.auto_trainer.racing.handlers.entry_and_list import (
        Any,
        np,
    )


def _read_shortfall_header(hooks, regions, height):
    parsed: list[tuple[tuple[int, int, int, int], str, float]] = []
    low_confidence_surface_star_boxes: list[tuple[int, int, int, int]] = []
    for item in regions:
        try:
            box, text, confidence = item[0], str(item[1]).strip(), float(item[2])
            xs = [float(point[0]) for point in box]
            ys = [float(point[1]) for point in box]
        except (IndexError, TypeError, ValueError):
            continue
        if text == "★草地" and 0.0 < confidence < 0.85:
            low_confidence_surface_star_boxes.append(
                (int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys)))
            )
        if not text or confidence < 0.85:
            continue
        parsed.append(
            ((int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))), text, confidence)
        )

    header = [
        item for item in parsed
        if item[0][1] < int(height * 0.16)
        and (
            "参赛条件剩余" in item[1]
            or "达成条件剩余" in item[1]
        )
    ]
    if len(header) != 1:
        return None
    header_box, _, _ = header[0]
    shortfall_matches = [
        (item, hooks.re.fullmatch(r"([1-9][0-9,]*)人", item[1]))
        for item in parsed
        if abs(item[0][1] - header_box[1]) <= int(height * 0.04)
        and item[0][0] > header_box[2]
    ]
    shortfalls = [
        (item, int(match.group(1).replace(",", "")))
        for item, match in shortfall_matches
        if match is not None
    ]
    if len(shortfalls) != 1:
        return None
    shortfall_item, shortfall = shortfalls[0]
    return parsed, low_confidence_surface_star_boxes, shortfall_item, shortfall


def _grade_matches(hooks, card_items, grade, width, height, row_top):
    grade_texts: set[str] = set()
    for item in card_items:
        if not (
            int(width * 0.35) <= item[0][0]
            and item[0][2] <= int(width * 0.48)
            and item[0][3] <= int(height * (row_top + 0.065))
        ):
            continue
        normalized_grade = (
            item[1].upper()
            .replace("Ⅰ", "I")
            .replace("Ⅱ", "II")
            .replace("Ⅲ", "III")
            .replace("1", "I")
        )
        normalized_grade = hooks.re.sub(r"[^A-Z]", "", normalized_grade)
        parsed_grade = {
            "GI": "G1",
            "GII": "G2",
            "GIII": "G3",
            "OP": "OPEN",
            "OPEN": "OPEN",
        }.get(normalized_grade)
        if parsed_grade is not None:
            grade_texts.add(parsed_grade)
    if grade == "G1":
        return grade_texts == {grade}
    return not grade_texts or grade_texts == {grade}


def _card_stars(handler, img, card_items, low_confidence_boxes, card_y0, card_y1,
                width, height, distance_item, distance):
    star_text = {
        item[1]
        for item in card_items
        if item[1].startswith("★")
        and item[0][0] >= int(width * 0.75)
    }
    for star_item in card_items:
        if star_item[1] != "★" or star_item[0][0] < int(width * 0.75):
            continue
        for label_item in card_items:
            if (
                label_item[1] in {"草地", "短距离", "英里", "中距离", "长距离"}
                and label_item[0][0] >= star_item[0][2] - int(width * 0.02)
                and abs(label_item[0][1] - star_item[0][1])
                <= int(height * 0.015)
            ):
                star_text.add(f"★{label_item[1]}")
    surface_star_icon = None
    if "★草地" not in star_text and "草地" in distance_item[1]:
        icon_evidence = [
            evidence
            for box in low_confidence_boxes
            if card_y0 <= box[1]
            and box[3] <= card_y1
            and (evidence := handler._surface_star_icon_evidence(img, box))
            is not None
        ]
        if len(icon_evidence) == 1:
            surface_star_icon = icon_evidence[0]
    verified = ("★草地" in star_text or surface_star_icon is not None) and f"★{distance}" in star_text
    return verified, surface_star_icon


def _fan_goal_shortfall_candidate_evidence(
    hooks,
    self,
    img: np.ndarray,
    selected_race: dict[str, Any] | None,
) -> tuple[bool, dict[str, Any] | None]:
    """Return one card candidate from the ordinary fan-shortfall list.

    This is intentionally separate from the old, game-rendered 3000-fan
    recommendation card.  The page header first opts into the narrow path;
    all candidate facts then come from one positioned local OCR pass.
    """

    height, width = img.shape[:2]
    if width > height:
        return False, None
    try:
        regions = self._fan_shortfall_regions_reader.read_regions(img)
    except Exception:
        return True, None
    header = _read_shortfall_header(hooks, regions, height)
    if header is None:
        return True, None
    parsed, low_confidence_surface_star_boxes, shortfall_item, shortfall = header

    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)
    green = (
        (hsv[:, :, 0] >= 38)
        & (hsv[:, :, 0] <= 92)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 80)
    )
    candidates: list[dict[str, hooks.Any]] = []
    for row_index, (row_top, row_bottom) in enumerate(
        ((0.54, 0.67), (0.675, 0.79))
    ):
        card_y0, card_y1 = int(height * row_top), int(height * row_bottom)
        card_bbox = [
            int(width * 0.03),
            card_y0,
            int(width * 0.97),
            card_y1,
        ]
        card_items = [
            item
            for item in parsed
            if (
                card_bbox[0] <= item[0][0]
                and item[0][2] <= card_bbox[2]
                and card_y0 <= item[0][1]
                and item[0][3] <= card_y1
            )
        ]
        grade = self._fan_shortfall_card_grade(hsv, row_top)
        if grade not in {"G1", "G2", "G3"}:
            continue
        names = [
            item
            for item in card_items
            if item[0][0] < int(width * 0.35)
            and not item[1].startswith(("G", "★", "+"))
            and "人" not in item[1]
        ]
        rewards = [
            (item, hooks.re.fullmatch(r"\+([1-9][0-9,]*)人", item[1]))
            for item in card_items
            if int(width * 0.40) <= item[0][0] <= int(width * 0.70)
        ]
        rewards = [
            (item, int(match.group(1).replace(",", "")))
            for item, match in rewards
            if match is not None
        ]
        distance_rows = [
            item
            for item in card_items
            if item[0][0] >= int(width * 0.35)
            and item[0][3] <= int(height * (row_top + 0.065))
            and not item[1].startswith("★")
            and hooks.re.search(r"(短距离|英里|中距离|长距离)", item[1]) is not None
        ]
        if not _grade_matches(hooks, card_items, grade, width, height, row_top):
            continue
        if not (1 <= len(names) <= 2 and len(rewards) == 1 and len(distance_rows) == 1):
            continue
        distance_item = distance_rows[0]
        distance_match = hooks.re.search(
            r"(短距离|英里|中距离|长距离)", distance_item[1]
        )
        assert distance_match is not None
        distance = distance_match.group(1)
        stars_verified, surface_star_icon = _card_stars(
            self, img, card_items, low_confidence_surface_star_boxes, card_y0, card_y1,
            width, height, distance_item, distance,
        )
        if not stars_verified:
            continue
        reward_item, reward = rewards[0]
        if reward < shortfall:
            continue
        names.sort(key=lambda item: (item[0][1], item[0][0]))
        race_name = "".join(item[1] for item in names)
        corners = [
            float(
                hooks.np.mean(
                    green[
                        int(height * y0) : int(height * y1),
                        int(width * x0) : int(width * x1),
                    ]
                )
            )
            for x0, x1, y0, y1 in (
                (0.014, 0.090, row_top, row_top + 0.05),
                (0.903, 0.993, row_top, row_top + 0.05),
                (0.014, 0.090, row_bottom - 0.04, row_bottom + 0.01),
                (0.903, 0.993, row_bottom - 0.04, row_bottom + 0.01),
            )
        ]
        selected = all(value > 0.07 for value in corners)
        name_bbox = [
            min(item[0][0] for item in names),
            min(item[0][1] for item in names),
            max(item[0][2] for item in names),
            max(item[0][3] for item in names),
        ]
        selected_detail_names = [
            item
            for item in parsed
            if (
                int(width * (0.50 if grade == "G1" else 0.38)) <= item[0][0]
                and item[0][2] <= int(width * 0.90)
                and int(height * 0.235) <= item[0][1]
                and item[0][3] <= int(height * (0.34 if grade == "G1" else 0.305))
                and not item[1].startswith(("G", "+", "★"))
                and hooks.re.fullmatch(r"[A-Za-z]+", item[1]) is None
                and "人" not in item[1]
            )
        ]
        selected_detail_name = (
            "".join(item[1] for item in sorted(
                selected_detail_names,
                key=lambda item: (item[0][1], item[0][0]),
            ))
            if selected_detail_names
            else None
        )
        if selected and selected_detail_name != race_name:
            if selected_detail_name and race_name in selected_detail_name:
                continue  # A partial logo does not invalidate another complete card.
            return True, None
        candidates.append(
            {
                "race_name": race_name,
                "grade": grade,
                "fan_shortfall": shortfall,
                "fan_reward": reward,
                "gold_star_surface_distance_evidence": ["草地", distance],
                "card_bbox": card_bbox,
                "card_center": [
                    int((card_bbox[0] + card_bbox[2]) / 2),
                    int((card_bbox[1] + card_bbox[3]) / 2),
                ],
                "row_index": row_index,
                "selected": selected,
                "selected_corner_green": [round(value, 4) for value in corners],
                "shortfall_bbox": list(shortfall_item[0]),
                "reward_bbox": list(reward_item[0]),
                "name_bbox": name_bbox,
                "distance_bbox": list(distance_item[0]),
                **(
                    {
                        "selected_detail_name": selected_detail_name,
                        "selected_detail_name_bboxes": [
                            list(item[0]) for item in selected_detail_names
                        ],
                    }
                    if selected_detail_name is not None
                    else {}
                ),
                **(
                    {"surface_star_icon_evidence": surface_star_icon}
                    if surface_star_icon is not None
                    else {}
                ),
            }
        )
    selected_candidates = [item for item in candidates if item["selected"]]
    if len(selected_candidates) == 1:
        return True, selected_candidates[0]
    if len(candidates) == 1:
        return True, candidates[0]
    return True, None


def _fan_shortfall_card_grade(hooks, hsv: np.ndarray, row_top: float) -> str:
    height, width = hsv.shape[:2]
    y0 = int(height * (row_top + 0.012))
    y1 = int(height * (row_top + 0.055))
    badge = hsv[y0:y1, int(width * 0.35) : int(width * 0.48)]
    if badge.size == 0:
        return "unknown"
    pink = float(
        hooks.np.mean(
            ((badge[:, :, 0] <= 8) | (badge[:, :, 0] >= 165))
            & (badge[:, :, 1] > 55)
            & (badge[:, :, 2] > 130)
        )
    )
    green = float(
        hooks.np.mean(
            (badge[:, :, 0] >= 38)
            & (badge[:, :, 0] <= 92)
            & (badge[:, :, 1] > 70)
            & (badge[:, :, 2] > 80)
        )
    )
    if pink > 0.10:
        return "G2"
    if green > 0.10:
        return "G3"
    blue = float(hooks.np.mean(
        (badge[:, :, 0] >= 85) & (badge[:, :, 0] <= 125)
        & (badge[:, :, 1] > 60) & (badge[:, :, 2] > 90)
    ))
    if blue > 0.10:
        return "G1"
    return "unknown"


def _surface_star_icon_evidence(
    hooks,
    img: np.ndarray,
    star_box: tuple[int, int, int, int],
) -> dict[str, Any] | None:
    """Verify only a low-confidence first-card ``★草地`` icon."""

    height, width = img.shape[:2]
    if width > height:
        return None
    scale_x = width / 720.0
    scale_y = height / 1280.0

    def scaled_box(box: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
        return tuple(
            int(round(value * (scale_x if index % 2 == 0 else scale_y)))
            for index, value in enumerate(box)
        )

    label_box = scaled_box((568, 761, 662, 806))
    if not (
        label_box[0] <= star_box[0]
        and star_box[2] <= label_box[2]
        and label_box[1] <= star_box[1]
        and star_box[3] <= label_box[3]
    ):
        return None
    icon_box = scaled_box((572, 764, 603, 800))
    x0, y0, x1, y1 = icon_box
    icon = img[y0:y1, x0:x1]
    if icon.size == 0:
        return None
    roi = hooks.cv2.cvtColor(icon, hooks.cv2.COLOR_BGR2HSV)
    gold = (
        (roi[:, :, 0] >= 12)
        & (roi[:, :, 0] <= 40)
        & (roi[:, :, 1] >= 90)
        & (roi[:, :, 2] >= 100)
    ).astype(hooks.np.uint8)
    contours, _ = hooks.cv2.findContours(
        gold,
        hooks.cv2.RETR_EXTERNAL,
        hooks.cv2.CHAIN_APPROX_NONE,
    )
    min_width = max(12, int(round(18 * scale_x)))
    max_width = max(min_width, int(round(30 * scale_x)))
    min_height = max(12, int(round(18 * scale_y)))
    max_height = max(min_height, int(round(30 * scale_y)))
    for contour in contours:
        x, y, contour_width, contour_height = hooks.cv2.boundingRect(contour)
        if not (
            min_width <= contour_width <= max_width
            and min_height <= contour_height <= max_height
        ):
            continue
        hull = hooks.cv2.convexHull(contour)
        hull_area = hooks.cv2.contourArea(hull)
        contour_area = hooks.cv2.contourArea(contour)
        if hull_area <= 0:
            continue
        solidity = contour_area / hull_area
        if not 0.50 <= solidity <= 0.70:
            continue
        hull_perimeter = hooks.cv2.arcLength(hull, True)
        vertices = hooks.cv2.approxPolyDP(hull, 0.03 * hull_perimeter, True)
        if len(vertices) not in {5, 6}:
            continue
        points = vertices.reshape(-1, 2).astype(hooks.np.float32)
        points[:, 0] -= x
        points[:, 1] -= y
        if not (
            hooks.np.min(points[:, 1]) <= contour_height * 0.20
            and contour_width * 0.25
            <= points[hooks.np.argmin(points[:, 1]), 0]
            <= contour_width * 0.75
            and hooks.np.any(
                (points[:, 0] <= contour_width * 0.15)
                & (points[:, 1] <= contour_height * 0.65)
            )
            and hooks.np.any(
                (points[:, 0] >= contour_width * 0.85)
                & (points[:, 1] <= contour_height * 0.65)
            )
            and hooks.np.count_nonzero(points[:, 1] >= contour_height * 0.80) >= 2
        ):
            continue
        hull_indices = hooks.cv2.convexHull(contour, returnPoints=False)
        defects = hooks.cv2.convexityDefects(contour, hull_indices)
        deep_defects = (
            0
            if defects is None
            else sum(
                defect[0][3] / 256.0 >= 3.0 * min(scale_x, scale_y)
                for defect in defects
            )
        )
        if deep_defects < 4:
            continue
        return {
            "source": "race_list.surface_star_icon_shape",
            "icon_bbox": [x0, y0, x1, y1],
            "contour_bbox": [x + x0, y + y0, contour_width, contour_height],
            "solidity": round(float(solidity), 4),
            "hull_vertices": len(vertices),
            "deep_defects": int(deep_defects),
        }
    return None
