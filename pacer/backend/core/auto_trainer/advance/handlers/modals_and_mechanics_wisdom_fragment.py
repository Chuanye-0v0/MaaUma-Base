"""Wisdom fragment template loading, matching and resource checks."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from .modals_and_mechanics import WisdomFragmentDialogResult, _WisdomFragmentTemplateLoad


def _classify_wisdom_fragment_dialog(
    hooks,
    img: np.ndarray,
) -> WisdomFragmentDialogResult:
    """Recognize the exact Grand Masters no-fragment confirmation."""

    height, width = img.shape[:2]
    normalized = hooks.SafeAdvancePlanner._normalize_wisdom_fragment_frame(img)
    if normalized is None:
        return hooks.WisdomFragmentDialogResult(hooks.WisdomFragmentDialogState.NO_MATCH)
    template_load = hooks.SafeAdvancePlanner._load_wisdom_fragment_dialog_template()
    if template_load.error is not None or template_load.template is None:
        return hooks.WisdomFragmentDialogResult(
            hooks.WisdomFragmentDialogState.ASSET_ERROR,
            asset_error=template_load.error or "template_load_failed",
        )
    template = template_load.template

    dialog_x, dialog_y, dialog_width, dialog_height = hooks.WISDOM_FRAGMENT_DIALOG_ROI
    candidate = normalized[
        dialog_y : dialog_y + dialog_height,
        dialog_x : dialog_x + dialog_width,
    ]
    if candidate.shape != template.shape:
        return hooks.WisdomFragmentDialogResult(hooks.WisdomFragmentDialogState.NO_MATCH)

    for roi, gray_threshold, edge_threshold, color_distance_threshold in (
        hooks.WISDOM_FRAGMENT_DIALOG_ANCHORS.values()
    ):
        if not hooks.SafeAdvancePlanner._wisdom_fragment_anchor_matches(
            candidate,
            template,
            roi,
            gray_threshold=gray_threshold,
            edge_threshold=edge_threshold,
            color_distance_threshold=color_distance_threshold,
        ):
            return hooks.WisdomFragmentDialogResult(hooks.WisdomFragmentDialogState.NO_MATCH)
    return hooks.WisdomFragmentDialogResult(
        hooks.WisdomFragmentDialogState.MATCH,
        tap=(int(round(width * (520 / 720))), int(round(height * (835 / 1280)))),
    )


def _normalize_wisdom_fragment_frame(hooks, img: np.ndarray) -> np.ndarray | None:
    height, width = img.shape[:2]
    if (width, height) == (720, 1280):
        return img
    if (width, height) == (1440, 2560):
        return hooks.cv2.resize(img, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
    return None


def _load_wisdom_fragment_dialog_template(hooks) -> _WisdomFragmentTemplateLoad:
    manifest_path = hooks.sa_attr('WISDOM_FRAGMENT_DIALOG_MANIFEST_PATH', hooks.WISDOM_FRAGMENT_DIALOG_MANIFEST_PATH)
    template_path = hooks.sa_attr('WISDOM_FRAGMENT_DIALOG_TEMPLATE_PATH', hooks.WISDOM_FRAGMENT_DIALOG_TEMPLATE_PATH)
    if not manifest_path.is_file():
        return hooks._WisdomFragmentTemplateLoad(None, "manifest_missing")
    try:
        manifest_payload = manifest_path.read_bytes()
    except OSError:
        return hooks._WisdomFragmentTemplateLoad(None, "manifest_read_failed")
    try:
        manifest = hooks.json.loads(manifest_payload.decode("utf-8"))
    except (UnicodeDecodeError, hooks.json.JSONDecodeError):
        return hooks._WisdomFragmentTemplateLoad(None, "manifest_invalid")
    if not isinstance(manifest, dict):
        return hooks._WisdomFragmentTemplateLoad(None, "manifest_mismatch")

    expected_anchors = {
        name: list(spec[0]) for name, spec in hooks.WISDOM_FRAGMENT_DIALOG_ANCHORS.items()
    }
    source = manifest.get("source")
    template_entry = manifest.get("template")
    manifest_matches = (
        manifest.get("schema_version") == "uma.safe_advance_template.v1"
        and manifest.get("canonical_size") == [720, 1280]
        and isinstance(source, dict)
        and source.get("path") == hooks.WISDOM_FRAGMENT_DIALOG_SOURCE_PATH
        and source.get("sha256") == hooks.WISDOM_FRAGMENT_DIALOG_SOURCE_SHA256
        and source.get("size") == [720, 1280]
        and isinstance(template_entry, dict)
        and template_entry.get("path") == template_path.name
        and template_entry.get("sha256") == hooks.sa_attr('WISDOM_FRAGMENT_DIALOG_TEMPLATE_SHA256', hooks.WISDOM_FRAGMENT_DIALOG_TEMPLATE_SHA256)
        and template_entry.get("crop_roi_xywh") == list(hooks.WISDOM_FRAGMENT_DIALOG_ROI)
        and template_entry.get("anchors_xywh_relative_to_crop") == expected_anchors
    )
    if not manifest_matches:
        return hooks._WisdomFragmentTemplateLoad(None, "manifest_mismatch")
    if not template_path.is_file():
        return hooks._WisdomFragmentTemplateLoad(None, "template_missing")
    try:
        payload = template_path.read_bytes()
    except OSError:
        return hooks._WisdomFragmentTemplateLoad(None, "template_read_failed")
    if hooks.hashlib.sha256(payload).hexdigest().upper() != hooks.sa_attr('WISDOM_FRAGMENT_DIALOG_TEMPLATE_SHA256', hooks.WISDOM_FRAGMENT_DIALOG_TEMPLATE_SHA256):
        return hooks._WisdomFragmentTemplateLoad(None, "template_sha_mismatch")
    try:
        template = hooks.cv2.imdecode(hooks.np.frombuffer(payload, dtype=hooks.np.uint8), hooks.cv2.IMREAD_COLOR)
    except hooks.cv2.error:
        return hooks._WisdomFragmentTemplateLoad(None, "template_decode_failed")
    if template is None or template.shape != (530, 712, 3):
        return hooks._WisdomFragmentTemplateLoad(None, "template_decode_failed")
    return hooks._WisdomFragmentTemplateLoad(template)


def _looks_like_wisdom_fragment_candidate(hooks, img: np.ndarray) -> bool:
    """Coarsely identify this modal family without consulting production assets."""

    normalized = hooks.SafeAdvancePlanner._normalize_wisdom_fragment_frame(img)
    if normalized is None:
        return False
    hsv = hooks.cv2.cvtColor(normalized, hooks.cv2.COLOR_BGR2HSV)
    green = (
        (hsv[:, :, 0] >= 38)
        & (hsv[:, :, 0] <= 92)
        & (hsv[:, :, 1] > 70)
        & (hsv[:, :, 2] > 80)
    )
    white = (hsv[:, :, 1] < 70) & (hsv[:, :, 2] > 170)
    red = (
        ((hsv[:, :, 0] <= 12) | (hsv[:, :, 0] >= 170))
        & (hsv[:, :, 1] > 65)
        & (hsv[:, :, 2] > 100)
    )

    def ratio(mask: np.ndarray, y0: int, y1: int, x0: int, x1: int) -> float:
        region = mask[y0:y1, x0:x1]
        return float(hooks.np.mean(region)) if region.size else 0.0

    return bool(
        ratio(green, 377, 439, 4, 716) > 0.75
        and ratio(white, 439, 735, 20, 700) > 0.90
        and ratio(red, 740, 785, 120, 600) > 0.05
        and ratio(white, 794, 871, 55, 344) > 0.70
        and ratio(green, 794, 871, 376, 664) > 0.75
    )


def _wisdom_fragment_anchor_matches(
    hooks,
    candidate: np.ndarray,
    template: np.ndarray,
    roi: tuple[int, int, int, int],
    *,
    gray_threshold: float,
    edge_threshold: float,
    color_distance_threshold: float,
) -> bool:
    x, y, width, height = roi
    candidate_anchor = candidate[y : y + height, x : x + width]
    template_anchor = template[y : y + height, x : x + width]
    if candidate_anchor.shape != template_anchor.shape or candidate_anchor.size == 0:
        return False

    candidate_gray = hooks.cv2.cvtColor(candidate_anchor, hooks.cv2.COLOR_BGR2GRAY)
    template_gray = hooks.cv2.cvtColor(template_anchor, hooks.cv2.COLOR_BGR2GRAY)
    gray_score = float(
        hooks.cv2.matchTemplate(candidate_gray, template_gray, hooks.cv2.TM_CCOEFF_NORMED)[0, 0]
    )
    candidate_edges = hooks.cv2.Canny(candidate_gray, 60, 140)
    template_edges = hooks.cv2.Canny(template_gray, 60, 140)
    edge_score = float(
        hooks.cv2.matchTemplate(candidate_edges, template_edges, hooks.cv2.TM_CCOEFF_NORMED)[0, 0]
    )
    color_distance = float(
        hooks.np.mean(
            hooks.np.abs(candidate_anchor.astype(hooks.np.int16) - template_anchor.astype(hooks.np.int16))
        )
        / 255.0
    )
    return bool(
        hooks.np.isfinite(gray_score)
        and hooks.np.isfinite(edge_score)
        and gray_score >= gray_threshold
        and edge_score >= edge_threshold
        and color_distance <= color_distance_threshold
    )


def _looks_like_forbidden_spend_modal(hooks, img: np.ndarray) -> bool:
    """Fail closed on spend icons or values inside this dialog's otherwise blank body."""

    normalized = hooks.SafeAdvancePlanner._normalize_wisdom_fragment_frame(img)
    if normalized is None or not hooks.SafeAdvancePlanner._looks_like_wisdom_fragment_candidate(img):
        return False

    # Currency, carrot, clock, TP, and shop badges all introduce saturated icon pixels
    # or dark value glyphs into an area that is blank white in the exact warning dialog.
    body = normalized[450:730, 40:680]
    hsv = hooks.cv2.cvtColor(body, hooks.cv2.COLOR_BGR2HSV)
    gray = hooks.cv2.cvtColor(body, hooks.cv2.COLOR_BGR2GRAY)
    icon_mask = ((hsv[:, :, 1] > 70) & (hsv[:, :, 2] > 70)).astype(hooks.np.uint8)
    value_mask = (gray < 190).astype(hooks.np.uint8)

    def largest_component(mask: np.ndarray) -> int:
        count, _labels, stats, _centroids = hooks.cv2.connectedComponentsWithStats(mask)
        if count <= 1:
            return 0
        return int(hooks.np.max(stats[1:, hooks.cv2.CC_STAT_AREA]))

    return bool(largest_component(icon_mask) >= 40 or largest_component(value_mask) >= 18)
