"""Read fan goal recommendations and confirm a selected shortfall race."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.auto_trainer.racing.handlers.entry_and_list import (
        Any,
        np,
    )


def _fan_goal_recommended_race_evidence(
    hooks,
    self,
    evidence: dict[str, Any],
    img: np.ndarray,
) -> dict[str, Any] | None:
    screen_text = evidence.get("screen_text")
    if not isinstance(screen_text, dict):
        return None

    height, width = img.shape[:2]
    if width > height:
        return None
    hsv = hooks.cv2.cvtColor(img, hooks.cv2.COLOR_BGR2HSV)

    def ratio(
        x0: float,
        x1: float,
        y0: float,
        y1: float,
        mask: hooks.np.ndarray,
    ) -> float:
        crop = mask[
            int(height * y0) : int(height * y1),
            int(width * x0) : int(width * x1),
        ]
        return float(hooks.np.mean(crop)) if crop.size else 0.0

    green = (
        (hsv[:, :, 0] >= 38)
        & (hsv[:, :, 0] <= 92)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 80)
    )
    orange = (
        (hsv[:, :, 0] >= 5)
        & (hsv[:, :, 0] <= 25)
        & (hsv[:, :, 1] > 80)
        & (hsv[:, :, 2] > 120)
    )
    selected_corner_green = [
        ratio(0.014, 0.090, 0.539, 0.590, green),
        ratio(0.903, 0.993, 0.539, 0.590, green),
        ratio(0.014, 0.090, 0.637, 0.680, green),
        ratio(0.903, 0.993, 0.637, 0.680, green),
    ]
    recommendation_orange = ratio(0.785, 0.993, 0.531, 0.594, orange)
    entry_green = ratio(0.292, 0.701, 0.809, 0.879, green)
    if (
        any(value <= 0.07 for value in selected_corner_green)
        or recommendation_orange <= 0.04
        or entry_green <= 0.65
    ):
        return None

    normalized = "".join(str(screen_text.get("normalized_text", "")).split())
    rewards = self._positive_rewards(normalized)
    positive_fan_reward = rewards[0] if rewards else 0
    text_source = "full_frame_tesseract"
    if "获得3000名粉丝" not in normalized or positive_fan_reward <= 0:
        localized_goal, localized_reward = self.fan_goal_text_reader(img)
        normalized_goal = "".join(str(localized_goal).split())
        if "获得3000名粉丝" not in normalized_goal:
            return None
        if positive_fan_reward > 0:
            text_source = "localized_goal_full_frame_reward"
        else:
            localized_rewards = self._positive_rewards(
                "".join(str(localized_reward).split())
            )
            if not localized_rewards:
                return None
            positive_fan_reward = localized_rewards[0]
            text_source = "localized_targeted_tesseract"
    return {
        "source": "race_list.fan_goal_recommended_card",
        "goal_kind": "fans",
        "goal_target": 3000,
        "recommendation_rank": 1,
        "positive_fan_reward": positive_fan_reward,
        "text_source": text_source,
        "selected_corner_green": [round(value, 4) for value in selected_corner_green],
        "recommendation_orange": round(recommendation_orange, 4),
        "entry_green": round(entry_green, 4),
    }


def _positive_rewards(hooks, text: str) -> list[int]:
    return [
        int(match.replace(",", "").replace(".", ""))
        for match in hooks.re.findall(r"\+([0-9][0-9,.]*)", text)
        if match.replace(",", "").replace(".", "").isdigit()
    ]


def _localized_fan_goal_texts(hooks, img: np.ndarray) -> tuple[str, str]:
    normalized = hooks.cv2.resize(img, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
    crops = (
        normalized[65:140, 150:715],
        normalized[700:860, 20:710],
    )
    texts: list[str] = []
    try:
        with hooks.tempfile.TemporaryDirectory(prefix="uma-fan-goal-ocr-") as directory:
            for index, crop in enumerate(crops):
                enlarged = hooks.cv2.resize(
                    crop,
                    None,
                    fx=4,
                    fy=4,
                    interpolation=hooks.cv2.INTER_CUBIC,
                )
                path = hooks.Path(directory) / f"roi_{index}.png"
                if not hooks.cv2.imwrite(str(path), enlarged):
                    return "", ""
                packet = hooks.FrameSafetyAnalyzer().analyze(path)
                if packet.text_status != "ok":
                    return "", ""
                texts.append(packet.visible_text)
    except (OSError, RuntimeError, ValueError, hooks.cv2.error):
        return "", ""
    return texts[0], texts[1]


def _fan_goal_shortfall_confirmation(
    hooks,
    self,
    evidence: dict[str, Any],
    pending: dict[str, Any] | None,
    img: np.ndarray | None,
) -> dict[str, Any] | None:
    if img is None or pending is None or img.shape[:2] not in {(1280, 720), (2560, 1440)}:
        return None
    race_name = pending.get("race_name")
    expected_grade = pending.get("grade")
    if not isinstance(race_name, str) or expected_grade not in {"G1", "G2", "G3"}:
        return None
    height, width = img.shape[:2]
    try:
        regions = self._fan_shortfall_regions_reader.read_regions(img)
    except Exception:
        return None
    parsed: list[tuple[tuple[int, int, int, int], str, float]] = []
    for item in regions:
        try:
            box, text, confidence = item[0], str(item[1]).strip(), float(item[2])
            xs = [float(point[0]) for point in box]
            ys = [float(point[1]) for point in box]
        except (IndexError, TypeError, ValueError):
            continue
        if text:
            parsed.append(
                ((int(min(xs)), int(min(ys)), int(max(xs)), int(max(ys))), text, confidence)
            )

    def inside(
        item: tuple[tuple[int, int, int, int], str, float],
        x0: float,
        x1: float,
        y0: float,
        y1: float,
    ) -> bool:
        box = item[0]
        return (
            int(width * x0) <= box[0]
            and box[2] <= int(width * x1)
            and int(height * y0) <= box[1]
            and box[3] <= int(height * y1)
        )

    page_titles = [
        item
        for item in parsed
        if item[1] == "赛事详情"
        and item[2] >= 0.85
        and inside(item, 0.25, 0.75, 0.22, 0.29)
    ]
    prompts = [
        item
        for item in parsed
        if "要参加比赛吗" in item[1]
        and item[2] >= 0.85
        and inside(item, 0.25, 0.75, 0.62, 0.70)
    ]
    name_items = [
        item
        for item in parsed
        if item[2] >= 0.85 and inside(item, 0.18, 0.82, 0.36, 0.47)
    ]
    name_items.sort(key=lambda item: (item[0][1], item[0][0]))
    confirmed_name = "".join("".join(item[1].split()) for item in name_items)

    grades: list[tuple[tuple[int, int, int, int], str, float]] = []
    for item in parsed:
        if item[2] < 0.60 or not inside(item, 0.02, 0.22, 0.28, 0.35):
            continue
        roman = hooks.re.sub(r"[^GI1!|L]", "", item[1].upper())
        roman = roman.replace("1", "I").replace("!", "I").replace("|", "I").replace("L", "I")
        grade = {"GI": "G1", "GII": "G2", "GIII": "G3"}.get(roman)
        if grade is not None:
            grades.append((item[0], grade, item[2]))

    matching_grades = [item for item in grades if item[1] == expected_grade]
    if (
        len(page_titles) != 1
        or len(prompts) != 1
        or not name_items
        or confirmed_name != "".join(race_name.split())
        or len(matching_grades) != 1
    ):
        return None
    return {
        "source": "race_detail_confirm.foreground_positioned_ocr",
        "race_name": race_name,
        "grade": expected_grade,
        "title_bboxes": [list(item[0]) for item in name_items],
        "grade_bbox": list(matching_grades[0][0]),
        "prompt_bbox": list(prompts[0][0]),
        "image": evidence.get("image"),
    }
