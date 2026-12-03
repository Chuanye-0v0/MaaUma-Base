"""Decode captures and load provenance-checked templates."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..condition_probe import AbilityButtonTemplate


def _decode_png(hooks, png_bytes: bytes) -> np.ndarray | None:
    if not png_bytes.startswith(hooks.PNG_SIGNATURE):
        return None
    return hooks.cv2.imdecode(hooks.np.frombuffer(png_bytes, dtype=hooks.np.uint8), hooks.cv2.IMREAD_COLOR)


def _to_canonical(hooks, image: np.ndarray, width: int, height: int) -> np.ndarray:
    if (width, height) == hooks.CANONICAL_SIZE:
        return image
    return hooks.cv2.resize(image, hooks.CANONICAL_SIZE, interpolation=hooks.cv2.INTER_AREA)


def _load_verified_template(hooks, path: Path, source_sha256: str) -> np.ndarray | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if hooks.hashlib.sha256(data).hexdigest() != source_sha256:
        return None
    image = hooks._decode_png(data)
    if image is None:
        return None
    height, width = image.shape[:2]
    if (width, height) not in hooks.SUPPORTED_SIZES:
        return None
    return hooks._to_canonical(image, width, height)


def _load_verified_ability_button_template(
    hooks,
    definition: AbilityButtonTemplate,
    roi: tuple[int, int, int, int],
) -> np.ndarray | None:
    return hooks._load_verified_roi_template(
        definition.template_path,
        definition.template_sha256,
        roi,
    )


def _load_verified_roi_template(
    hooks,
    path: Path,
    template_sha256: str,
    roi: tuple[int, int, int, int],
) -> np.ndarray | None:
    try:
        data = path.read_bytes()
    except OSError:
        return None
    if hooks.hashlib.sha256(data).hexdigest() != template_sha256:
        return None
    image = hooks._decode_png(data)
    expected_width = roi[2] - roi[0]
    expected_height = roi[3] - roi[1]
    if image is None or image.shape[:2] != (expected_height, expected_width):
        return None
    return image


def _load_hint_card_template(hooks) -> tuple[np.ndarray, tuple[int, int, int, int], float] | None:
    """Load the verified skill-hint card template used by the blank fallback."""

    manifest = hooks._load_json_manifest(hooks.HINT_CARD_MANIFEST)
    if manifest is None or manifest.get("schema_version") != "condition_probe.hint_card.v1":
        return None
    roi = hooks._manifest_roi(manifest.get("roi"))
    threshold = hooks._manifest_threshold(manifest.get("threshold"))
    template = manifest.get("template")
    if roi is None or threshold is None or not isinstance(template, dict):
        return None
    path = hooks._manifest_asset_path(template.get("path"))
    asset_sha256 = hooks._manifest_sha256(template.get("asset_sha256"))
    source_sha256 = hooks._manifest_sha256(template.get("source_sha256"))
    provenance = template.get("source_path")
    if (
        path is None
        or asset_sha256 is None
        or source_sha256 is None
        or not isinstance(provenance, str)
        or not provenance
    ):
        return None
    loaded = hooks._load_verified_roi_template(path, asset_sha256, roi)
    if loaded is None:
        return None
    return loaded, roi, threshold


def _roi_score(hooks, image: np.ndarray, template: np.ndarray, roi: tuple[int, int, int, int]) -> float:
    x0, y0, x1, y1 = roi
    return hooks._roi_template_score(image, template[y0:y1, x0:x1], roi)


def _roi_template_score(
    hooks,
    image: np.ndarray,
    reference: np.ndarray,
    roi: tuple[int, int, int, int],
) -> float:
    x0, y0, x1, y1 = roi
    candidate = image[y0:y1, x0:x1]
    if candidate.size == 0 or candidate.shape != reference.shape:
        return 0.0
    return float(hooks.cv2.matchTemplate(candidate, reference, hooks.cv2.TM_CCOEFF_NORMED)[0, 0])
