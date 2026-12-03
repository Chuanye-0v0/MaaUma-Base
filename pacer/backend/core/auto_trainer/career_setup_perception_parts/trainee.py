"""Match the selected trainee and validate the visible identity."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ..career_setup_perception import CareerSetupPagePacket


def analyze_trainee(hooks, self, png_bytes: bytes) -> CareerSetupPagePacket:
    source_sha = hooks.hashlib.sha256(png_bytes).hexdigest()
    frame = hooks._decode_and_normalize(png_bytes)
    if frame is None:
        return self._invalid_packet(png_bytes, "trainee")
    perception = hooks.Perception().analyze_image(frame)
    button = hooks.SafeAdvancePlanner._trainee_select_continue_button(perception, frame)
    gray = hooks.cv2.cvtColor(frame, hooks.cv2.COLOR_BGR2GRAY)
    x1, y1, x2, y2 = hooks.TRAINEE_SEARCH_BBOX
    search = gray[y1:y2, x1:x2]
    response = hooks.cv2.matchTemplate(search, self._trainee_template, hooks.cv2.TM_CCOEFF_NORMED)
    template_height, template_width = self._trainee_template.shape[:2]
    best, local_point, second = hooks._nms_two_scores(
        response,
        (template_width, template_height),
    )
    match_x = x1 + local_point[0]
    match_y = y1 + local_point[1]
    candidate_match = bool(
        best >= hooks.TRAINEE_MATCH_THRESHOLD
        and best - second >= hooks.TRAINEE_MATCH_MARGIN
    )
    selected_marker, marker_ratios = hooks._trainee_green_selection_marker(
        frame,
        x=match_x,
        y=match_y,
        width=template_width,
        height=template_height,
    )
    visual_match = bool(
        candidate_match
        and selected_marker
    )
    normalized_name, _raw_name, name_matcher = hooks._read_trainee_name(frame)
    name_match = hooks.match_character_name(normalized_name, self.allowlist.trainee.display_name)
    candidate_ready = bool(button is not None and candidate_match and not visual_match)
    errors: list[str] = []
    if button is None:
        errors.append("trainee_page_geometry_mismatch")
    if not visual_match and not candidate_ready:
        errors.append("trainee_visual_mismatch")
    if visual_match and not name_match:
        errors.append("trainee_name_mismatch")
    accepted = button is not None and visual_match and name_match
    if candidate_ready:
        target_bbox = (
            match_x,
            match_y,
            match_x + template_width,
            match_y + template_height,
        )
    elif button is not None:
        target_bbox = (button[0] - 140, button[1] - 48, button[0] + 140, button[1] + 48)
    else:
        target_bbox = None
    actionable = accepted or candidate_ready
    return hooks.CareerSetupPagePacket(
        page_state=(
            "trainee_select_ready"
            if accepted
            else "trainee_allowlisted_candidate_ready"
            if candidate_ready
            else "identity_mismatch"
        ),
        source_sha256=source_sha,
        page_family="trainee",
        action_id=(
            "safe_advance.trainee_continue"
            if accepted
            else "career_setup.select_allowlisted_trainee"
            if candidate_ready
            else None
        ),
        canonical_target_bbox=target_bbox,
        identities=(
            self.allowlist.trainee.identity_id if actionable else "unknown",
        ),
        identity_matches=(actionable,),
        matcher_versions=(
            ("name", name_matcher),
            (
                "visual",
                "candidate_roi_ncc_green_marker_v2:"
                f"{best:.6f}:{second:.6f}:"
                + ",".join(f"{ratio:.4f}" for ratio in marker_ratios),
            ),
        ),
        errors=tuple(errors),
    )
