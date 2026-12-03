"""Identify start confirmation, opening and event-shortening pages."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..career_setup_perception import CareerSetupPagePacket


def _training_points_equation(
    hooks,
    tokens: tuple[tuple[str, tuple[int, int, int, int]], ...],
) -> bool:
    visible_text = hooks.re.sub(r"\s+", "", "".join(text for text, _bbox in tokens))
    cost_match = hooks.re.search(r"消耗(\d{1,3})训练值开始养成", visible_text)
    if cost_match is None or "最终确认" not in visible_text:
        return False
    cost = int(cost_match.group(1))
    balance_digits = "".join(
        text
        for text, bbox in sorted(tokens, key=lambda item: item[1][0])
        if 1080 <= bbox[1] <= 1140 and hooks.re.fullmatch(r"\d{1,6}", text)
    )
    solutions = []
    for split in range(1, len(balance_digits)):
        before = int(balance_digits[:split])
        after = int(balance_digits[split:])
        if before >= cost and after == before - cost:
            solutions.append((before, after))
    return len(solutions) == 1


def _invalid_packet(hooks, png_bytes: bytes, family: str) -> CareerSetupPagePacket:
    return hooks.CareerSetupPagePacket(
        page_state="invalid_frame",
        source_sha256=hooks.hashlib.sha256(png_bytes).hexdigest(),
        page_family=family,
        errors=("image_decode_or_size",),
    )


def analyze_start_confirm(hooks, self, png_bytes: bytes) -> CareerSetupPagePacket:
    source_sha = hooks.hashlib.sha256(png_bytes).hexdigest()
    frame = hooks._decode_and_normalize(png_bytes)
    if frame is None:
        return self._invalid_packet(png_bytes, "start_confirm")
    perception = hooks.Perception().analyze_image(frame)
    button = hooks.SafeAdvancePlanner._support_deck_start_confirm_button(perception, frame)
    try:
        encoded_ok, canonical_png = hooks.cv2.imencode(".png", frame)
        if not encoded_ok:
            raise RuntimeError("start_confirm_encode_failed")
        tokens = self._read_tokens(bytes(canonical_png))
    except (OSError, RuntimeError, TypeError, AttributeError, ValueError):
        tokens = ()
    visible_text = "".join(token.text for token in tokens)
    screen_tokens = self._read_screen_tokens(frame)
    screen_text = "".join(text for text, _bbox in screen_tokens)
    forbidden = any(
        term in visible_text or term in screen_text
        for term in hooks._FORBIDDEN_START_TERMS
    )
    cost_values: list[int] = []
    balance_values: list[int] = []
    for token in tokens:
        if token.bbox is None or hooks.re.fullmatch(r"\d{1,3}", token.text) is None:
            continue
        x, y, _width, _height = token.bbox
        value = int(token.text)
        if 150 <= x <= 300 and 1030 <= y <= 1085:
            cost_values.append(value)
        elif 300 <= x <= 520 and 1080 <= y <= 1135:
            balance_values.append(value)
    tp_equation_valid = bool(
        len(cost_values) == 1
        and len(balance_values) == 2
        and balance_values[0] >= cost_values[0]
        and balance_values[1] == balance_values[0] - cost_values[0]
    )
    training_points_equation_valid = self._training_points_equation(screen_tokens)
    equation_valid = tp_equation_valid or training_points_equation_valid
    resource_policy = (
        "ordinary_tp_only"
        if tp_equation_valid
        else "ordinary_training_points_only"
        if training_points_equation_valid
        else None
    )
    errors: list[str] = []
    if button is None:
        errors.append("start_confirm_geometry_mismatch")
    if forbidden:
        errors.append("forbidden_resource_term")
    if not equation_valid:
        errors.append("ordinary_start_resource_equation_missing_or_invalid")
    accepted = button is not None and not forbidden and equation_valid
    page_state = "start_confirm_ready" if accepted else (
        "resource_forbidden" if forbidden else "resource_ambiguous"
    )
    target_bbox = None
    if button is not None:
        target_bbox = (button[0] - 150, button[1] - 48, button[0] + 150, button[1] + 48)
    return hooks.CareerSetupPagePacket(
        page_state=page_state,
        source_sha256=source_sha,
        page_family="start_confirm",
        action_id="safe_advance.support_deck_start_confirm" if accepted else None,
        canonical_target_bbox=target_bbox if accepted else None,
        matcher_versions=((
            "resource",
            "localized_tp_arithmetic_v1"
            if tp_equation_valid
            else "rapidocr_training_points_arithmetic_v1",
        ),),
        resource_policy=resource_policy if accepted else None,
        errors=tuple(errors),
    )


def analyze_shorten_settings(hooks, self, png_bytes: bytes) -> CareerSetupPagePacket:
    source_sha = hooks.hashlib.sha256(png_bytes).hexdigest()
    frame = hooks._decode_and_normalize(png_bytes)
    if frame is None:
        return self._invalid_packet(png_bytes, "shorten_settings")
    result = hooks.SafeAdvancePlanner._shortened_event_settings_action(frame)
    if result is None:
        return hooks.CareerSetupPagePacket(
            page_state="settings_ambiguous",
            source_sha256=source_sha,
            page_family="shorten_settings",
            errors=("shorten_settings_geometry_mismatch",),
        )
    state, point = result
    mapping = {
        "select_all": ("shorten_select_all", "safe_advance.shorten_all_events"),
        "uncheck_unread": (
            "shorten_uncheck_unread",
            "safe_advance.shorten_unread_toggle",
        ),
        "confirm": (
            "shorten_settings_ready",
            "safe_advance.shorten_events_confirm",
        ),
    }
    if state not in mapping:
        return hooks.CareerSetupPagePacket(
            page_state="settings_ambiguous",
            source_sha256=source_sha,
            page_family="shorten_settings",
            errors=("shorten_unread_checkbox_unknown",),
        )
    page_state, action_id = mapping[state]
    return hooks.CareerSetupPagePacket(
        page_state=page_state,
        source_sha256=source_sha,
        page_family="shorten_settings",
        action_id=action_id,
        canonical_target_bbox=(point[0] - 40, point[1] - 40, point[0] + 40, point[1] + 40),
        settings=(("keep_unread", False), ("mode", "all")),
        matcher_versions=(("settings", "safe_advance_shorten_state_v1"),),
    )


def analyze_career_opening(hooks, self, png_bytes: bytes) -> CareerSetupPagePacket:
    source_sha = hooks.hashlib.sha256(png_bytes).hexdigest()
    frame = hooks._decode_and_normalize(png_bytes)
    if frame is None:
        return self._invalid_packet(png_bytes, "career_opening")
    visible_text = "".join(
        text for text, _bbox in self._read_screen_tokens(frame)
    )
    opening = bool(
        (
            hooks.SafeAdvancePlanner._looks_like_training_top_hud(frame)
            and hooks.SafeAdvancePlanner._looks_like_large_bottom_dialogue(frame)
            and hooks.SafeAdvancePlanner._looks_like_dialogue_continue_arrow(frame)
            and hooks.SafeAdvancePlanner._looks_like_bottom_skip_off_pill(frame)
        )
        or hooks.SafeAdvancePlanner._current_vr_opening_fast_forward_button(
            frame,
            visible_text,
        )
        is not None
        or hooks.SafeAdvancePlanner._career_opening_movie_skip_button(frame)
        is not None
    )
    return hooks.CareerSetupPagePacket(
        page_state="career_opening" if opening else "unknown_page",
        source_sha256=source_sha,
        page_family="career_opening",
        matcher_versions=(("visual", "career_opening_handoff_v3"),),
        errors=() if opening else ("career_opening_geometry_mismatch",),
    )


def analyze_expected(self, png_bytes: bytes, status: str) -> CareerSetupPagePacket:
    if status in {"scenario_verified", "trainee_candidate_selected"}:
        return self.analyze_trainee(png_bytes)
    if status == "trainee_verified":
        return self.analyze_inheritance(png_bytes, allow_filled_auto_select=True)
    if status == "inheritance_auto_selected":
        return self.analyze_inheritance(png_bytes)
    if status == "inheritance_auto_confirmed":
        return self.analyze_inheritance(png_bytes, allow_auto_selected=True)
    if status == "inheritance_verified":
        return self.analyze_support(png_bytes)
    if status == "support_auto_formation_selected":
        return self.analyze_support(png_bytes)
    if status == "support_auto_formation_confirmed":
        return self.analyze_support(png_bytes, allow_auto_formed=True)
    if status == "friend_support_opened":
        friend = self.analyze_friend_support(png_bytes)
        if friend.page_state == "friend_support_30137_ready":
            return friend
        support = self.analyze_support(png_bytes)
        if support.page_state == "support_select_ready":
            return support
        return friend
    if status == "friend_support_selected":
        return self.analyze_support(png_bytes)
    if status == "support_verified":
        return self.analyze_start_confirm(png_bytes)
    if status == "start_confirm_verified":
        opening = self.analyze_career_opening(png_bytes)
        if not opening.errors:
            return opening
        # This page appears only after the opening has finished automatically.
        settings = self.analyze_shorten_settings(png_bytes)
        if settings.page_state == "shorten_settings_ready" and not settings.errors:
            return settings
        return opening
    if status in {
        "career_opening_observed",
        "shorten_mode_verified",
        "shorten_unread_verified",
    }:
        return self.analyze_shorten_settings(png_bytes)
    raise ValueError(f"unsupported_career_setup_status:{status}")
