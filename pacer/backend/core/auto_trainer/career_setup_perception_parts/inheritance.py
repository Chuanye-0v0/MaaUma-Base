"""Identify inheritance slots and selected parents."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..career_setup_perception import CareerSetupPagePacket


def _auto_selected_inheritance_page(
    hooks,
    self,
    frame: np.ndarray,
    continue_button: tuple[int, int],
) -> bool:
    tokens = self._read_screen_tokens(frame)
    visible_text = hooks.re.sub(r"\s+", "", "".join(text for text, _bbox in tokens))
    if not all(
        term in visible_text
        for term in ("选择继承优俊少女", "第1人", "第2人", "自动选择", "继续")
    ):
        return False
    first = next((bbox for text, bbox in tokens if text == "第1人"), None)
    second = next((bbox for text, bbox in tokens if text == "第2人"), None)
    continue_text = next((bbox for text, bbox in tokens if text == "继续"), None)
    if first is None or second is None or continue_text is None:
        return False
    first_center = ((first[0] + first[2]) // 2, (first[1] + first[3]) // 2)
    second_center = ((second[0] + second[2]) // 2, (second[1] + second[3]) // 2)
    continue_center = (
        (continue_text[0] + continue_text[2]) // 2,
        (continue_text[1] + continue_text[3]) // 2,
    )
    return bool(
        first_center[0] < 360 < second_center[0]
        and 600 <= first_center[1] <= 760
        and 600 <= second_center[1] <= 760
        and abs(continue_center[0] - continue_button[0]) <= 100
        and abs(continue_center[1] - continue_button[1]) <= 60
    )


def _filled_inheritance_auto_select_button(
    hooks,
    self,
    frame: np.ndarray,
    continue_button: tuple[int, int],
) -> tuple[int, int, int, int] | None:
    if not self._auto_selected_inheritance_page(frame, continue_button):
        return None
    tokens = self._read_screen_tokens(frame)
    if not any(text == "选择继承优俊少女" for text, _bbox in tokens):
        return None
    auto_text = next((bbox for text, bbox in tokens if text == "自动选择"), None)
    if auto_text is None:
        return None
    hsv = hooks.cv2.cvtColor(frame, hooks.cv2.COLOR_BGR2HSV)
    origin_x, origin_y = 360, 922
    mask = hooks.cv2.inRange(
        hsv[origin_y:1012, origin_x:676],
        hooks.np.array([35, 60, 80], dtype=hooks.np.uint8),
        hooks.np.array([92, 255, 255], dtype=hooks.np.uint8),
    )
    mask = hooks.cv2.morphologyEx(
        mask,
        hooks.cv2.MORPH_CLOSE,
        hooks.np.ones((7, 7), dtype=hooks.np.uint8),
        iterations=2,
    )
    candidates: list[tuple[int, int, int, int]] = []
    contours, _hierarchy = hooks.cv2.findContours(
        mask,
        hooks.cv2.RETR_EXTERNAL,
        hooks.cv2.CHAIN_APPROX_SIMPLE,
    )
    for contour in contours:
        x, y, width, height = hooks.cv2.boundingRect(contour)
        if 0 <= x <= 20 and 15 <= y <= 40 and 280 <= width <= 316 and 35 <= height <= 70:
            candidates.append(
                (origin_x + x, origin_y + y, origin_x + x + width, origin_y + y + height)
            )
    if len(candidates) != 1:
        return None
    button = candidates[0]
    if not (
        button[0] <= auto_text[0] < auto_text[2] <= button[2]
        and button[1] <= auto_text[1] < auto_text[3] <= button[3]
    ):
        return None
    return button


def analyze_inheritance(
    hooks,
    self,
    png_bytes: bytes,
    *,
    allow_auto_selected: bool = False,
    allow_filled_auto_select: bool = False,
) -> CareerSetupPagePacket:
    source_sha = hooks.hashlib.sha256(png_bytes).hexdigest()
    frame = hooks._decode_and_normalize(png_bytes)
    if frame is None:
        return self._invalid_packet(png_bytes, "inheritance")
    perception = hooks.Perception().analyze_image(frame)
    confirm = self._auto_select_confirm_button(frame, perception)
    if confirm is not None:
        return hooks.CareerSetupPagePacket(
            page_state="inheritance_auto_select_borrow_confirm_ready",
            source_sha256=source_sha,
            page_family="inheritance",
            action_id="career_setup.confirm_inheritance_auto_select_borrow",
            canonical_target_bbox=confirm,
            matcher_versions=(
                ("screen_text", "rapidocr_exact_auto_select_borrow_v1"),
                ("visual", "modal_confirm_primary_green_bound_v1"),
            ),
            resource_policy="ordinary_game_gold_borrow_allowed",
        )
    auto_select = hooks.SafeAdvancePlanner._inheritance_auto_select_button(frame)
    if auto_select is not None:
        return hooks.CareerSetupPagePacket(
            page_state="inheritance_auto_select_ready",
            source_sha256=source_sha,
            page_family="inheritance",
            action_id="safe_advance.inheritance_auto_select",
            canonical_target_bbox=(360, 922, 676, 1012),
            matcher_versions=(("visual", "empty_parent_slots_auto_select_v1"),),
        )
    button = hooks.SafeAdvancePlanner._inheritance_select_continue_button(perception, frame)
    gray = hooks.cv2.cvtColor(frame, hooks.cv2.COLOR_BGR2GRAY)
    matches: list[bool] = []
    scores: list[float] = []
    for parent, template in zip(
        self.allowlist.inheritance_parents,
        self._parent_templates,
        strict=True,
    ):
        x1, y1, x2, y2 = parent.canonical_bbox
        observed = gray[y1:y2, x1:x2]
        if observed.shape != template.shape:
            score = -1.0
        else:
            score = float(
                hooks.cv2.matchTemplate(
                    observed,
                    template,
                    hooks.cv2.TM_CCOEFF_NORMED,
                )[0, 0]
            )
        scores.append(score)
        matches.append(score >= hooks.PARENT_MATCH_THRESHOLD)
    if (
        allow_filled_auto_select
        and not allow_auto_selected
        and button is not None
        and not all(matches)
    ):
        filled_auto_select = self._filled_inheritance_auto_select_button(frame, button)
        if filled_auto_select is not None:
            return hooks.CareerSetupPagePacket(
                page_state="inheritance_auto_select_ready",
                source_sha256=source_sha,
                page_family="inheritance",
                action_id="safe_advance.inheritance_auto_select",
                canonical_target_bbox=filled_auto_select,
                matcher_versions=(
                    ("screen_text", "rapidocr_exact_inheritance_auto_select_v1"),
                    ("visual", "filled_parent_slots_auto_select_bound_v1"),
                ),
            )
    auto_selected = bool(
        allow_auto_selected
        and button is not None
        and self._auto_selected_inheritance_page(frame, button)
    )
    if auto_selected:
        return hooks.CareerSetupPagePacket(
            page_state="inheritance_select_ready",
            source_sha256=source_sha,
            page_family="inheritance",
            action_id="safe_advance.inheritance_continue",
            canonical_target_bbox=(
                button[0] - 140,
                button[1] - 48,
                button[0] + 140,
                button[1] + 48,
            ),
            identities=("auto_selected_parent_1", "auto_selected_parent_2"),
            identity_matches=(True, True),
            matcher_versions=(
                ("screen_text", "rapidocr_auto_selected_parent_slots_v1"),
                ("visual", "inheritance_continue_bound_v1"),
            ),
        )
    accepted = button is not None and all(matches)
    errors: list[str] = []
    if button is None:
        errors.append("inheritance_page_geometry_mismatch")
    if not all(matches):
        errors.append("inheritance_identity_mismatch")
    target_bbox = None
    if button is not None:
        target_bbox = (button[0] - 140, button[1] - 48, button[0] + 140, button[1] + 48)
    identities = tuple(
        parent.identity_id if matched else "unknown"
        for parent, matched in zip(
            self.allowlist.inheritance_parents,
            matches,
            strict=True,
        )
    )
    return hooks.CareerSetupPagePacket(
        page_state="inheritance_select_ready" if accepted else "identity_mismatch",
        source_sha256=source_sha,
        page_family="inheritance",
        action_id="safe_advance.inheritance_continue" if accepted else None,
        canonical_target_bbox=target_bbox,
        identities=identities,
        identity_matches=tuple(matches),
        matcher_versions=(
            ("visual", "ordered_parent_roi_ncc_v1:" + ",".join(f"{score:.6f}" for score in scores)),
        ),
        errors=tuple(errors),
    )
