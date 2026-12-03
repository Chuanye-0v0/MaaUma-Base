"""Verify the support deck, friend selection and auto-formation state."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..career_setup_perception import CareerSetupPagePacket


def _support_auto_formation_button(
    hooks,
    self,
    frame: np.ndarray,
    *,
    page_match: bool,
    empty_friend: tuple[int, int] | None,
) -> tuple[int, int, int, int] | None:
    if not page_match or empty_friend is None:
        return None
    tokens = self._read_screen_tokens(frame)
    visible_text = hooks.re.sub(r"\s+", "", "".join(text for text, _bbox in tokens))
    if not all(
        term in visible_text
        for term in ("协助卡编成", "自动编成", "好友", "开始养成")
    ):
        return None
    auto_text = next((bbox for text, bbox in tokens if text == "自动编成"), None)
    if auto_text is None:
        return None
    hsv = hooks.cv2.cvtColor(frame, hooks.cv2.COLOR_BGR2HSV)
    origin_x, origin_y = 340, 880
    crop = hsv[origin_y:980, origin_x:700]
    mask = hooks.cv2.inRange(
        crop,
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
        if 20 <= x <= 60 and 15 <= y <= 55 and 260 <= width <= 330 and 35 <= height <= 70:
            candidates.append(
                (origin_x + x, origin_y + y, origin_x + x + width, origin_y + y + height)
            )
    if len(candidates) != 1:
        return None
    button = candidates[0]
    text_center = (
        (auto_text[0] + auto_text[2]) // 2,
        (auto_text[1] + auto_text[3]) // 2,
    )
    if not (
        button[0] <= text_center[0] < button[2]
        and button[1] <= text_center[1] < button[3]
    ):
        return None
    return button


def _auto_formed_support_deck(
    hooks,
    self,
    frame: np.ndarray,
    *,
    page_match: bool,
    empty_friend: tuple[int, int] | None,
) -> bool:
    if not page_match or empty_friend is not None:
        return False
    tokens = self._read_screen_tokens(frame)
    visible_text = hooks.re.sub(r"\s+", "", "".join(text for text, _bbox in tokens))
    if not all(
        term in visible_text
        for term in ("协助卡编成", "卡组", "好友", "自动编成", "开始养成")
    ):
        return False
    if sum(text.startswith("等级") for text, _bbox in tokens) < 6:
        return False
    hsv = hooks.cv2.cvtColor(frame, hooks.cv2.COLOR_BGR2HSV)
    occupied_ratios = []
    for card in self.allowlist.support_cards:
        x1, y1, x2, y2 = card.canonical_bbox
        crop = hsv[y1:y2, x1:x2]
        occupied_ratios.append(
            float(hooks.np.mean((crop[:, :, 1] > 55) & (crop[:, :, 2] > 70)))
        )
    return all(ratio >= 0.35 for ratio in occupied_ratios)


def analyze_support(
    hooks,
    self,
    png_bytes: bytes,
    *,
    allow_auto_formed: bool = False,
) -> CareerSetupPagePacket:
    source_sha = hooks.hashlib.sha256(png_bytes).hexdigest()
    frame = hooks._decode_and_normalize(png_bytes)
    if frame is None:
        return self._invalid_packet(png_bytes, "support")
    perception = hooks.Perception().analyze_image(frame)
    formation_confirm = self._support_auto_formation_confirm_button(
        frame,
        perception,
    )
    if formation_confirm is not None:
        return hooks.CareerSetupPagePacket(
            page_state="support_auto_formation_confirm_ready",
            source_sha256=source_sha,
            page_family="support",
            action_id="career_setup.confirm_support_auto_formation",
            canonical_target_bbox=formation_confirm,
            matcher_versions=(
                ("screen_text", "rapidocr_exact_support_auto_formation_confirm_v1"),
                ("visual", "modal_confirm_primary_green_bound_v1"),
            ),
            resource_policy="no_resource_spend",
        )
    page_match = hooks.SafeAdvancePlanner._looks_like_support_deck_page(frame)
    empty_friend = hooks.SafeAdvancePlanner._support_deck_empty_friend_slot_button(frame)
    gray = hooks.cv2.cvtColor(frame, hooks.cv2.COLOR_BGR2GRAY)
    matches: list[bool] = []
    scores: list[float] = []
    for card, template in zip(
        self.allowlist.support_cards,
        self._support_templates,
        strict=True,
    ):
        x1, y1, x2, y2 = card.canonical_bbox
        observed = gray[y1:y2, x1:x2]
        score = -1.0
        if observed.shape == template.shape:
            score = float(
                hooks.cv2.matchTemplate(observed, template, hooks.cv2.TM_CCOEFF_NORMED)[0, 0]
            )
        scores.append(score)
        matches.append(score >= hooks.SUPPORT_MATCH_THRESHOLD)
    auto_formation = self._support_auto_formation_button(
        frame,
        page_match=page_match,
        empty_friend=empty_friend,
    )
    if auto_formation is not None and not all(matches[:5]):
        return hooks.CareerSetupPagePacket(
            page_state="support_auto_formation_ready",
            source_sha256=source_sha,
            page_family="support",
            action_id="career_setup.auto_form_support_deck",
            canonical_target_bbox=auto_formation,
            matcher_versions=(
                ("screen_text", "rapidocr_support_auto_formation_v1"),
                ("visual", "support_page_empty_friend_auto_button_v1"),
            ),
        )
    auto_formed = bool(
        allow_auto_formed
        and self._auto_formed_support_deck(
            frame,
            page_match=page_match,
            empty_friend=empty_friend,
        )
    )
    if auto_formed:
        return hooks.CareerSetupPagePacket(
            page_state="support_select_ready",
            source_sha256=source_sha,
            page_family="support",
            action_id="safe_advance.support_deck_start",
            canonical_target_bbox=(250, 1032, 470, 1128),
            identities=tuple(f"auto_formed_support_{index}" for index in range(1, 7)),
            identity_matches=(True,) * 6,
            matcher_versions=(
                ("screen_text", "rapidocr_auto_formed_six_card_deck_v1"),
                ("visual", "six_occupied_support_slots_v1"),
            ),
        )
    accepted = bool(page_match and empty_friend is None and all(matches))
    empty_ready = bool(
        page_match
        and empty_friend is not None
        and all(matches[:5])
        and not matches[5]
    )
    matcher_summary = "ordered_support_roi_ncc_v1:" + ",".join(
        f"{score:.6f}" for score in scores
    )
    if empty_ready:
        return hooks.CareerSetupPagePacket(
            page_state="support_friend_empty_ready",
            source_sha256=source_sha,
            page_family="support",
            action_id="career_setup.open_friend_support",
            canonical_target_bbox=self.allowlist.support_cards[-1].canonical_bbox,
            identities=tuple(
                card.identity_id for card in self.allowlist.support_cards[:5]
            ) + ("empty_friend_slot",),
            identity_matches=(True,) * 6,
            matcher_versions=(("visual", matcher_summary),),
        )
    errors: list[str] = []
    if not page_match:
        errors.append("support_page_geometry_mismatch")
    if empty_friend is not None:
        errors.append("support_friend_empty")
    if not all(matches):
        errors.append("support_identity_mismatch")
    identities = tuple(
        card.identity_id if matched else "unknown"
        for card, matched in zip(self.allowlist.support_cards, matches, strict=True)
    )
    return hooks.CareerSetupPagePacket(
        page_state="support_select_ready" if accepted else "identity_mismatch",
        source_sha256=source_sha,
        page_family="support",
        action_id="safe_advance.support_deck_start" if accepted else None,
        canonical_target_bbox=(250, 1032, 470, 1128) if accepted else None,
        identities=identities,
        identity_matches=tuple(matches),
        matcher_versions=(("visual", matcher_summary),),
        errors=tuple(errors),
    )


def analyze_friend_support(hooks, self, png_bytes: bytes) -> CareerSetupPagePacket:
    source_sha = hooks.hashlib.sha256(png_bytes).hexdigest()
    frame = hooks._decode_and_normalize(png_bytes)
    if frame is None:
        return self._invalid_packet(png_bytes, "friend_support")
    result = hooks.analyze_friend_support_structure(frame, self._support_templates[-1])
    unique = result.unique_30137
    if unique is not None:
        return hooks.CareerSetupPagePacket(
            page_state="friend_support_30137_ready",
            source_sha256=source_sha,
            page_family="friend_support",
            action_id="career_setup.select_friend_30137",
            canonical_target_bbox=unique.canonical_bbox,
            identities=("30137",),
            identity_matches=(True,),
            matcher_versions=((
                "visual",
                "friend_support_30137_orb_homography_v1:"
                f"{unique.inliers}:{unique.inlier_ratio:.3f}:"
                f"{unique.projected_area_ratio:.3f}",
            ),),
            errors=(),
        )
    return hooks.CareerSetupPagePacket(
        page_state="identity_mismatch",
        source_sha256=source_sha,
        page_family="friend_support",
        identities=("unknown",) if result.page_detected else (),
        identity_matches=(False,) if result.page_detected else (),
        matcher_versions=(("visual", "friend_support_30137_orb_homography_v1"),),
        errors=result.errors,
    )
