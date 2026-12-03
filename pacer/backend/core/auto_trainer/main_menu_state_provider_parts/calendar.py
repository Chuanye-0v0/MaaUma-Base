"""Read calendar and goal evidence from a main-menu frame."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from core.auto_trainer.main_menu_state_provider import (
        Any,
        RaceCalendar,
        np,
    )


def _read_goal_achieved_marker(
    hooks,
    png_bytes: bytes, calendar_anchor: dict[str, Any],
) -> dict[str, Any]:
    """Verify the orange target-header phrase only after the same-frame anchor."""
    source_sha = hooks.hashlib.sha256(png_bytes).hexdigest()
    roi = [496, 104, 609, 132]
    marker: dict[str, hooks.Any] = {
        "status": "unverified", "verified": False, "present": False,
        "source_frame_sha256": source_sha, "roi": roi,
        "text": None, "confidence": None, "bbox": None, "color_evidence": {},
    }

    def reject(reason: str) -> dict[str, hooks.Any]:
        marker["reason"] = reason
        return marker

    if calendar_anchor.get("status") != "verified":
        return reject("goal_marker_anchor_unverified")
    if calendar_anchor.get("source_frame_sha256") != source_sha:
        return reject("goal_marker_source_sha_mismatch")
    image = hooks.cv2.imdecode(hooks.np.frombuffer(png_bytes, dtype=hooks.np.uint8), hooks.cv2.IMREAD_COLOR)
    if image is None or image.shape[:2] != (1280, 720):
        return reject("goal_marker_layout_unsupported")
    crop = image[roi[1]:roi[3], roi[0]:roi[2]]
    orange = hooks.cv2.inRange(hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV),
                         hooks.np.array([5, 120, 140]), hooks.np.array([30, 255, 255]))
    orange_pixels = int(hooks.cv2.countNonZero(orange))
    orange_ratio = orange_pixels / orange.size
    marker["color_evidence"] = {
        "hsv_lower": [5, 120, 140], "hsv_upper": [30, 255, 255],
        "orange_pixels": orange_pixels, "orange_ratio": orange_ratio,
    }
    if orange_pixels < 100 or not 0.05 <= orange_ratio <= 0.50:
        return reject("goal_marker_orange_unverified")
    # The native short phrase is too small for stable OCR. Keep both the scale
    # and padding fixed, then map the text box back into the original ROI.
    enlarged = hooks.cv2.resize(crop, None, fx=2, fy=2, interpolation=hooks.cv2.INTER_CUBIC)
    padded = hooks.cv2.copyMakeBorder(enlarged, 16, 16, 16, 16,
                               hooks.cv2.BORDER_CONSTANT, value=(255, 255, 255))
    try:
        regions = hooks._CALENDAR_REGION_READER.read_regions(padded)
        if calendar_anchor.get("goal_kind") == "fan_count":
            shortfalls = []
            for box, text, confidence in regions:
                match = hooks.re.fullmatch(
                    r"([1-9][0-9,]*)人",
                    hooks.re.sub(r"\s+", "", str(text)),
                )
                points = hooks.np.asarray(box, dtype=float)
                if (
                    match is None
                    or not hooks._confidence_is_valid(confidence)
                    or float(confidence) < 0.95
                    or points.shape != (4, 2)
                    or not hooks.np.isfinite(points).all()
                ):
                    continue
                mapped = (points - 16) / 2 + (roi[0], roi[1])
                bounds = [
                    float(mapped[:, 0].min()),
                    float(mapped[:, 1].min()),
                    float(mapped[:, 0].max()),
                    float(mapped[:, 1].max()),
                ]
                if not (
                    roi[0] - 4 <= bounds[0] < bounds[2] <= roi[2] + 4
                    and roi[1] - 4 <= bounds[1] < bounds[3] <= roi[3] + 4
                ):
                    continue
                bounds = [
                    max(float(roi[0]), bounds[0]),
                    max(float(roi[1]), bounds[1]),
                    min(float(roi[2]), bounds[2]),
                    min(float(roi[3]), bounds[3]),
                ]
                shortfalls.append(
                    (str(text), float(confidence), bounds, int(match.group(1).replace(",", "")))
                )
            if len(shortfalls) == 1:
                text, confidence, bounds, remaining_fans = shortfalls[0]
                marker.update(
                    status="verified",
                    verified=True,
                    present=False,
                    reason="fan_shortfall_verified",
                    text=text,
                    confidence=confidence,
                    bbox=bounds,
                    remaining_fans=remaining_fans,
                )
                return marker
        if len(regions) != 1:
            return reject("goal_marker_text_not_unique")
        box, text, confidence = regions[0]
        if (hooks.re.sub(r"\s+", "", str(text)).replace("！", "!") != "目标达成!"
            or not hooks._confidence_is_valid(confidence) or float(confidence) < 0.95):
            return reject("goal_marker_text_unverified")
        points = hooks.np.asarray(box, dtype=float)
        if points.shape != (4, 2) or not hooks.np.isfinite(points).all():
            return reject("goal_marker_bbox_unverified")
        points = (points - 16) / 2 + (roi[0], roi[1])
        bounds = [float(points[:, 0].min()), float(points[:, 1].min()),
                  float(points[:, 0].max()), float(points[:, 1].max())]
        if not (roi[0] <= bounds[0] < bounds[2] <= roi[2]
                and roi[1] <= bounds[1] < bounds[3] <= roi[3]):
            return reject("goal_marker_bbox_unverified")
    except Exception:
        return reject("goal_marker_ocr_failed")
    marker.update(status="verified", verified=True, present=True,
                  text=str(text), confidence=float(confidence), bbox=bounds)
    return marker


def _calendar_foreground_date(hooks, image: np.ndarray):
    """One bounded same-frame OCR variant; never guess unreadable dates."""
    roi = (155, 36, 345, 72)
    crop = image[roi[1]:roi[3], roi[0]:roi[2]]
    if crop.shape[:2] != (36, 190):
        return None
    hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
    # The local CN date glyphs are dark on a light header. Exclude the top
    # decorative edge, isolate the glyph bounds and remove excessive padding.
    mask = hooks.cv2.inRange(hsv, (0, 0, 0), (179, 255, 160))
    mask[:6] = 0
    points = hooks.cv2.findNonZero(mask)
    if points is None:
        return None
    x, y, width, height = hooks.cv2.boundingRect(points)
    if not (3 <= x and x+width < 188 and 60 <= width <= 185
            and 12 <= height <= 26 and y+height <= 34):
        return None
    density = float(hooks.np.mean(mask[y:y+height, x:x+width] > 0))
    if not .12 <= density <= .80:
        return None
    line = 255-mask[max(0,y-2):min(36,y+height+2), max(0,x-2):min(190,x+width+2)]
    line = hooks.cv2.resize(line, None, fx=2, fy=2, interpolation=hooks.cv2.INTER_NEAREST)
    line = hooks.cv2.copyMakeBorder(line, 8, 8, 8, 8, hooks.cv2.BORDER_CONSTANT, value=255)
    try:
        text, confidence = hooks._CALENDAR_REGION_READER.read_line(line)
    except Exception:
        return None
    text = hooks.re.sub(r"\s+", "", str(text))
    if (not hooks._confidence_is_valid(confidence) or float(confidence) < .95
            or (text != "初级出道前" and hooks._parse_header_date_value(text) is None)):
        return None
    return ([roi[0]+x, roi[1]+y, roi[0]+x+width, roi[1]+y+height], text, float(confidence))


def _read_main_menu_header(
    hooks,
    png_bytes: bytes,
    atomic_observation: dict[str, Any],
    *,
    require_remaining: bool,
    date_line_only: bool = False,
) -> dict[str, Any]:
    source_sha = hooks.hashlib.sha256(png_bytes).hexdigest()

    def reject(reason: str) -> dict[str, hooks.Any]:
        return {"status": "unverified", "reason": reason, "source_frame_sha256": source_sha}

    if atomic_observation.get("source", {}).get("sha256") != source_sha:
        return reject("anchor_source_sha_mismatch")
    fields = atomic_observation.get("fields", {})
    screen = fields.get("screen")
    if not hooks._field_is_high_confidence(screen) or screen.get("value") != "main_menu":
        return reject("anchor_main_menu_unverified")
    if (
        atomic_observation.get("source", {}).get("size") != [720, 1280]
        or atomic_observation.get("normalization", {}).get("native") is not True
    ):
        return reject("anchor_layout_unsupported")
    remaining = hooks._verified_remaining_turns(atomic_observation)
    if require_remaining and (remaining is None or not 0 <= remaining <= 99):
        return reject("anchor_remaining_unverified")
    image = hooks.cv2.imdecode(hooks.np.frombuffer(png_bytes, dtype=hooks.np.uint8), hooks.cv2.IMREAD_COLOR)
    if image is None or image.shape[:2] != (1280, 720):
        return reject("anchor_layout_unsupported")
    if date_line_only:
        roi = (155, 36, 345, 72)
        try:
            text, confidence = hooks._CALENDAR_REGION_READER.read_line(image[roi[1]:roi[3], roi[0]:roi[2]])
            if (hooks._confidence_is_valid(confidence) and confidence < 0.95
                    and hooks.re.sub(r"\s+", "", text) == "初级出道前"):
                # The short pre-debut label leaves excessive right padding in
                # the full calendar ROI. Verify its own crop at the same gate.
                roi = (155, 36, 280, 72)
                text, confidence = hooks._CALENDAR_REGION_READER.read_line(image[roi[1]:roi[3], roi[0]:roi[2]])
                if hooks.re.sub(r"\s+", "", text) != "初级出道前":
                    return reject("anchor_date_unverified")
        except Exception:
            text, confidence = "", None  # Not evidence; try the other bounded reader.
        compact_date = hooks.re.sub(r"\s+", "", text)
        if hooks._confidence_is_valid(confidence) and confidence >= 0.95 and (compact_date == "初级出道前"
                or hooks._parse_header_date_value(compact_date) is not None):
            return {"status": "verified", "source_frame_sha256": source_sha,
                    "fields": fields, "remaining": remaining,
                    "slots": {"date": [(list(roi), hooks.re.sub(r"\s+", "", text), confidence)], "goal": []},
                    "date_evidence": {"date_reader": "rapidocr_rec_only"},
                    "goal_regions": [], "goal_raw_texts": []}
        foreground_date = hooks._calendar_foreground_date(image)
        if foreground_date is not None:
            return {"status":"verified", "source_frame_sha256":source_sha,
                "fields":fields, "remaining":remaining,
                "slots":{"date":[foreground_date], "goal":[]},
                "date_evidence":{"date_reader":"rapidocr_date_foreground",
                    "foreground_threshold":160}, "goal_regions":[], "goal_raw_texts":[]}
        # Fixed crops can include background punctuation even at high OCR
        # confidence. Verify actual date syntax, then fall back to the same
        # frame's header detector with unchanged .95/ROI gates.
    slots: dict[str, list[tuple[list[float], str, float]]] = {"date": [], "goal": []}
    date_regions = []
    goal_raw_texts = []
    goal_regions = []
    try:
        # The provider has no pre-existing bound OCR regions. Read only this
        # header once, using the shared long-lived local reader. Numeric OCR
        # results are ignored: remaining comes from the same atomic frame.
        regions = hooks._CALENDAR_REGION_READER.read_regions(image[32:120, 0:720])
        for box, text, confidence in regions:
            points = hooks.np.asarray(box, dtype=float)
            if (
                points.shape != (4, 2) or not hooks.np.isfinite(points).all()
                or not hooks._confidence_is_valid(confidence) or float(confidence) < 0.95
            ):
                continue
            if not ((points >= (0, 0)).all() and (points <= (720, 88)).all()):
                continue
            points[:, 1] += 32
            bounds = [float(points[:, 0].min()), float(points[:, 1].min()),
                      float(points[:, 0].max()), float(points[:, 1].max())]
            for name, roi in (("date", (155, 36, 345, 72)), ("goal", (232, 72, 605, 113))):
                if roi[0] <= bounds[0] < bounds[2] <= roi[2] and roi[1] <= bounds[1] < bounds[3] <= roi[3]:
                    slots[name].append((bounds, hooks.re.sub(r"\s+", "", str(text)), float(confidence)))
                    if name == "date":
                        date_regions.append(hooks.copy.deepcopy([box, text, confidence]))
                    else:
                        goal_raw_texts.append(str(text))
                        goal_regions.append(hooks.copy.deepcopy([box, text, confidence]))
    except Exception:
        return reject("anchor_header_ocr_failed")
    split_date_evidence = {"date_reader": "rapidocr_regions"} if date_line_only else {}
    if not slots["date"] and not date_line_only:
        # The complete state/calendar path uses the same field fallback as
        # takeover/header-only reads. Ambiguous/conflicting boxes do not use it.
        foreground_date = hooks._calendar_foreground_date(image)
        if foreground_date is not None:
            slots["date"] = [foreground_date]
            split_date_evidence = {"date_reader":"rapidocr_date_foreground",
                "foreground_threshold":160}
    if len(slots["date"]) == 2:
        ordered = sorted(zip(slots["date"], date_regions), key=lambda item: item[0][0][0])
        (left, left_raw), (right, right_raw) = ordered
        if (left_raw[1] not in {"初级", "经典级", "高级"}
            or hooks.re.fullmatch(r"([1-9]|1[0-2])月(上|下)半月", str(right_raw[1])) is None
            # RapidOCR boxes for adjacent date runs can overlap by a few
            # pixels even though the recognized strings and baseline agree.
            or left[0][2] - right[0][0] > 4.0
            or max(left[0][1], right[0][1]) >= min(left[0][3], right[0][3])):
            return reject("anchor_date_unverified")
        slots["date"] = [([left[0][0], min(left[0][1], right[0][1]), right[0][2], max(left[0][3], right[0][3])],
                          left[1] + right[1], min(left[2], right[2]))]
        split_date_evidence = {"split_date_regions": [left_raw, right_raw]}
    elif len(slots["date"]) != 1:
        return reject("anchor_date_unverified")
    return {
        "status": "verified", "source_frame_sha256": source_sha,
        "fields": fields, "remaining": remaining, "slots": slots,
        "date_evidence": split_date_evidence, "goal_regions": goal_regions,
        "goal_raw_texts": goal_raw_texts,
    }


def read_main_menu_date(
    hooks,
    png_bytes: bytes, observation: dict[str, Any], *, allow_pre_debut: bool = False,
) -> dict[str, Any]:
    """Read a same-frame calendar date, without inferring a goal or global turn."""
    header = hooks._read_main_menu_header(png_bytes, observation, require_remaining=False,
                                    date_line_only=allow_pre_debut)
    if header["status"] != "verified":
        return header
    box, text, confidence = header["slots"]["date"][0]
    value = hooks._parse_header_date_value(text)
    if allow_pre_debut and text == "初级出道前":
        value = {"stage": "junior", "year_index": 1, "pre_debut": True}
    if value is None:
        return {"status": "unverified", "reason": "anchor_date_unverified",
                "source_frame_sha256": header["source_frame_sha256"]}
    return {"status": "verified", "source_frame_sha256": header["source_frame_sha256"],
            "value": value,
            "evidence": {"header_roi": [0, 32, 720, 120], "date_bbox": box,
                         "date_text": text, "date_confidence": confidence,
                         **header["date_evidence"]}}


def _parse_header_date_value(hooks, text: str) -> dict[str, Any] | None:
    match = hooks.re.fullmatch(r"(初级|经典级|高级)([1-9]|1[0-2])月(上|下)半月", text)
    if match is None:
        return None
    stage, year = {"初级": ("junior", 1), "经典级": ("classic", 2), "高级": ("senior", 3)}[match[1]]
    return {"stage": stage, "year_index": year, "month": int(match[2]),
            "half": "first" if match[3] == "上" else "second"}


def _match_main_menu_fan_goal(hooks, goal_text: object) -> dict[str, object] | None:
    if type(goal_text) is not str or goal_text.splitlines() != [goal_text]:
        return None
    match = hooks.re.fullmatch(r"获得([1-9][0-9]*)名粉丝", "".join(goal_text.split()))
    if match is None:
        return None
    return {"goal_kind": "fan_count", "required_fans": int(match.group(1))}


def _build_career_calendar_anchor(
    hooks,
    png_bytes: bytes,
    atomic_observation: dict[str, Any],
    calendar: RaceCalendar,
) -> dict[str, Any]:
    header = hooks._read_main_menu_header(png_bytes, atomic_observation, require_remaining=True)
    if header["status"] != "verified":
        return header
    source_sha = header["source_frame_sha256"]
    fields, remaining, slots = header["fields"], header["remaining"], header["slots"]
    split_date_evidence = header["date_evidence"]
    goal_raw_texts, goal_regions = header["goal_raw_texts"], header["goal_regions"]

    def reject(reason: str) -> dict[str, hooks.Any]:
        return {"status": "unverified", "reason": reason, "source_frame_sha256": source_sha}
    split_goal_evidence = {}
    if len(slots["goal"]) == 2:
        ordered = sorted(zip(slots["goal"], goal_regions), key=lambda item: item[0][0][0])
        (left, left_raw), (right, right_raw) = ordered
        if (any(not isinstance(raw[1], str) or raw[1].splitlines() != [raw[1]]
                for raw in (left_raw, right_raw))
            or left[0][2] > right[0][0]
            or not left[0][1] <= (right[0][1] + right[0][3]) / 2 <= left[0][3]
            or not right[0][1] <= (left[0][1] + left[0][3]) / 2 <= right[0][3]
            or (
                hooks.match_main_menu_named_goal(left[1] + right[1]) is None
                and hooks._match_main_menu_fan_goal(left[1] + right[1]) is None
            )):
            return reject("anchor_goal_unverified")
        slots["goal"] = [([left[0][0], min(left[0][1], right[0][1]), right[0][2], max(left[0][3], right[0][3])],
                          left[1] + right[1], min(left[2], right[2]))]
        split_goal_evidence = {"split_goal_regions": [left_raw, right_raw]}
    elif len(slots["goal"]) != 1:
        return reject("anchor_goal_unverified")
    date_box, date_text, date_confidence = slots["date"][0]
    goal_box, goal_text, goal_confidence = slots["goal"][0]
    date_value = hooks._parse_header_date_value(date_text)
    if date_value is None:
        return reject("anchor_date_unverified")
    stage, year = date_value["stage"], date_value["year_index"]
    month, half = date_value["month"], date_value["half"]
    turn = hooks.career_global_turn(stage=stage, year_index=year, month=month, half=half)
    goal = hooks.match_main_menu_named_goal(goal_text)
    if goal is None:
        fan_goal = hooks._match_main_menu_fan_goal(goal_text)
        if fan_goal is not None:
            return {
                "status": "verified", "basis": "same_frame_main_menu_header",
                "source_frame_sha256": source_sha,
                "career_time": {"stage": stage, "year_index": year, "month": month,
                                "half": half, "global_turn": turn},
                "remaining_turns": remaining, **fan_goal,
                "deadline_turn": turn + remaining,
                "evidence": {
                    "header_roi": [0, 32, 720, 120], "date_bbox": date_box,
                    "goal_bbox": goal_box, "date_text": date_text,
                    "goal_text": goal_text, "date_confidence": date_confidence,
                    "goal_confidence": goal_confidence,
                    "remaining_field_evidence": hooks.copy.deepcopy(fields["remaining_turns"]),
                    **split_date_evidence,
                    **split_goal_evidence,
                },
            }
        count_goal = hooks.match_main_menu_count_goal(goal_raw_texts[0])
        if count_goal is None:
            return reject("anchor_goal_unsupported")
        return {
            "status": "verified", "basis": "same_frame_main_menu_header",
            "source_frame_sha256": source_sha,
            "career_time": {"stage": stage, "year_index": year, "month": month,
                            "half": half, "global_turn": turn},
            "remaining_turns": remaining, **count_goal, "deadline_turn": turn + remaining,
            "evidence": {
                "header_roi": [0, 32, 720, 120], "date_bbox": date_box, "goal_bbox": goal_box,
                "date_text": date_text, "goal_text": goal_raw_texts[0],
                "date_confidence": date_confidence, "goal_confidence": goal_confidence,
                "remaining_field_evidence": hooks.copy.deepcopy(fields["remaining_turns"]),
                **split_date_evidence,
            },
        }
    if goal.get("candidate_race_ids"):
        matches = [calendar.get(race_id) for race_id in goal["candidate_race_ids"]]
        matches = [entry for entry in matches if entry is not None
                   and entry.schedule_status == "verified" and entry.career_time is not None
                   and entry.grade == goal["grade"]
                   and entry.career_time.global_turn == turn + remaining]
        if len(matches) != 1:
            return reject("anchor_target_date_conflict")
        goal = {**goal, "target_race_id": matches[0].race_id}
    entry = calendar.get(str(goal["target_race_id"]))
    if entry is None or entry.schedule_status != "verified" or entry.career_time is None:
        return reject("anchor_race_unverified")
    if turn + remaining != entry.career_time.global_turn:
        return reject("anchor_target_date_conflict")
    return {
        "status": "verified", "basis": "same_frame_main_menu_header",
        "source_frame_sha256": source_sha,
        "career_time": {"stage": stage, "year_index": year, "month": month,
                        "half": half, "global_turn": turn},
        "remaining_turns": remaining, **goal,
        "target_calendar_turn": entry.career_time.global_turn,
        "evidence": {
            "header_roi": [0, 32, 720, 120], "date_bbox": date_box, "goal_bbox": goal_box,
            "date_text": date_text, "goal_text": goal_text,
            "date_confidence": date_confidence, "goal_confidence": goal_confidence,
            "remaining_field_evidence": hooks.copy.deepcopy(fields["remaining_turns"]),
            **split_date_evidence,
            **split_goal_evidence,
        },
    }
