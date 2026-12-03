from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from core.support_bond_bar import measure_bond_bar
from core.support_identity_matcher import SupportIdentityMatcher

from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.support_slot_recognizer_parts import (
    debug_artifacts as _debug_artifacts,
    geometry as _geometry,
    hint_badges as _hint_badges,
    resolution as _resolution,
    slot_summary as _slot_summary,
    slots as _slots,
)


# Keep late-bound dependencies local to this facade, including filename-loaded bridge copies.
_hooks = _ModuleHooks(globals())


REF_W = 1440
REF_H = 2560
ROI_X1 = 1120
ROI_Y1 = 250
ROI_X2 = 1440
ROI_Y2 = 1700


@dataclass
class _CircleCandidate:
    cx: int
    cy: int
    r: int
    band_score: float


@dataclass
class _BarCandidate:
    x1: int
    y1: int
    x2: int
    y2: int
    width: int
    area: int


class SupportSlotRecognizer:
    def __init__(self, identity_matcher: SupportIdentityMatcher | None = None):
        self._identity_matcher = identity_matcher or SupportIdentityMatcher()

    def recognize(self, image_path: str | Path) -> dict[str, Any]:
        path = Path(image_path)
        image = cv2.imread(str(path))
        if image is None:
            raise ValueError(f"unable_to_read_image:{path}")
        return self.recognize_array(image, image_path=path)

    def recognize_array(
        self,
        image: np.ndarray,
        *,
        image_path: str | Path | None = None,
        debug_output_dir: str | Path | None = None,
    ) -> dict[str, Any]:
        return _resolution.recognize_array(
            _hooks, self, image, image_path=image_path, debug_output_dir=debug_output_dir,
        )

    def _recognize_native_resolution(
        self,
        image: np.ndarray,
        *,
        image_path: str | Path | None,
    ) -> dict[str, Any]:
        return _resolution._recognize_native_resolution(self, image, image_path=image_path)

    @staticmethod
    def _prefer_native_single_slot_result(
        canonical: dict[str, Any],
        native: dict[str, Any],
    ) -> bool:
        # A canonical frame with verified template evidence has more precise
        # identity/portrait geometry than the native heuristic.  Do not let a
        # coarser native pass replace it just because it found an extra circle.
        return _resolution._prefer_native_single_slot_result(_hooks, canonical, native)

    @staticmethod
    def _is_unsupported_inferred_slot(slot: dict[str, Any]) -> bool:
        return _resolution._is_unsupported_inferred_slot(slot)

    def _reconcile_scaled_template_geometry_slots(
        self,
        image: np.ndarray,
        result: dict[str, Any],
    ) -> bool:
        """Associate scaled template evidence without replacing detector slots.

        Verified templates can name an already-detected portrait.  They may
        create slots only when the detector produced no slots at all and each
        added slot also overlaps independent circle geometry.  This keeps
        portrait counting separate from identity matching.
        """
        return _resolution._reconcile_scaled_template_geometry_slots(self, image, result)

    def _apply_scaled_template_identity_overlays(
        self,
        roi_image: np.ndarray,
        roi: tuple[int, int, int, int],
        slots: list[dict[str, Any]],
        matches: list[dict[str, Any]],
        geometry_candidates: list[_CircleCandidate],
    ) -> None:
        """Write verified identities onto existing slots using one-to-one geometry."""
        return _resolution._apply_scaled_template_identity_overlays(
            self, roi_image, roi, slots, matches, geometry_candidates,
        )

    def _correct_verified_template_hint_badges(
        self,
        roi_image: np.ndarray,
        slots: list[dict[str, Any]],
        roi: tuple[int, int, int, int],
    ) -> None:
        """Confirm red exclamation evidence without discarding other hint icons."""
        return _hint_badges._correct_verified_template_hint_badges(self, roi_image, slots, roi)

    @staticmethod
    def _legacy_hint_bbox_is_red(
        roi_image: np.ndarray,
        slot: dict[str, Any],
        roi: tuple[int, int, int, int],
    ) -> bool:
        return _hint_badges._legacy_hint_bbox_is_red(_hooks, roi_image, slot, roi)

    def _detect_template_geometry_candidates(self, roi_image: np.ndarray) -> list[_CircleCandidate]:
        return _resolution._detect_template_geometry_candidates(_hooks, self, roi_image)

    @staticmethod
    def _find_overlapping_template_geometry(
        candidates: list[_CircleCandidate],
        roi: tuple[int, int, int, int],
        template_bbox: list[int],
        used_indices: set[int],
    ) -> tuple[int, _CircleCandidate | None]:
        return _resolution._find_overlapping_template_geometry(candidates, roi, template_bbox, used_indices)

    def _apply_full_roi_hint_badges(
        self,
        roi_image: np.ndarray,
        slots: list[dict[str, Any]],
        roi: tuple[int, int, int, int],
    ) -> None:
        return _hint_badges._apply_full_roi_hint_badges(self, roi_image, slots, roi)

    def _confirm_legacy_hint_badges(
        self,
        roi_image: np.ndarray,
        slots: list[dict[str, Any]],
        roi: tuple[int, int, int, int],
    ) -> None:
        """Require full red-exclamation evidence before promoting legacy candidates."""
        return _hint_badges._confirm_legacy_hint_badges(self, roi_image, slots, roi)

    @staticmethod
    def _full_roi_badge_for_slot(
        slot: dict[str, Any],
        badges: list[dict[str, Any]],
        roi: tuple[int, int, int, int],
    ) -> dict[str, Any] | None:
        return _hint_badges._full_roi_badge_for_slot(slot, badges, roi)

    def _set_full_roi_hint_badge(
        self,
        slot: dict[str, Any],
        badge: dict[str, Any],
        roi: tuple[int, int, int, int],
    ) -> None:
        return _hint_badges._set_full_roi_hint_badge(self, slot, badge, roi)

    @staticmethod
    def _detect_full_roi_hint_badges(roi_image: np.ndarray) -> list[dict[str, Any]]:
        return _hint_badges._detect_full_roi_hint_badges(_hooks, roi_image)

    @staticmethod
    def compute_roi(width: int, height: int) -> tuple[int, int, int, int]:
        return _geometry.compute_roi(_hooks, width, height)

    def _build_slots(
        self,
        roi_image: np.ndarray,
        circles: list[_CircleCandidate],
        bars: list[_BarCandidate],
        roi: tuple[int, int, int, int],
    ) -> list[dict[str, Any]]:
        return _slots._build_slots(self, roi_image, circles, bars, roi)

    @staticmethod
    def _summarize_entity_counts(slots: list[dict[str, Any]]) -> dict[str, int]:
        return _slot_summary._summarize_entity_counts(slots)

    def _reconcile_exact_template_slots(
        self,
        image: np.ndarray,
        result: dict[str, Any],
        *,
        image_path: str | Path | None,
    ) -> None:
        return _resolution._reconcile_exact_template_slots(self, image, result, image_path=image_path)

    def _refresh_result_slots(self, result: dict[str, Any], slots: list[dict[str, Any]]) -> None:
        return _slot_summary._refresh_result_slots(self, result, slots)

    @staticmethod
    def _legacy_friendship_from_slots(slots: list[dict[str, Any]]) -> bool:
        return _slot_summary._legacy_friendship_from_slots(slots)

    @staticmethod
    def _identity_entity_key(identity: Any) -> tuple[str, str] | None:
        return _slot_summary._identity_entity_key(identity)

    @staticmethod
    def _mark_slot_unresolved_duplicate_entity(slot: dict[str, Any], match: dict[str, Any]) -> None:
        return _slot_summary._mark_slot_unresolved_duplicate_entity(slot, match)

    @staticmethod
    def _slot_template_overlap_score(slot: dict[str, Any], template_bbox: list[int]) -> float:
        return _slot_summary._slot_template_overlap_score(slot, template_bbox)

    @classmethod
    def _slot_overlaps_template_geometry(cls, slot: dict[str, Any], template_bbox: list[int]) -> bool:
        return _slot_summary._slot_overlaps_template_geometry(cls, slot, template_bbox)

    @staticmethod
    def _circle_overlapping_template(
        circles: list[_CircleCandidate],
        roi: tuple[int, int, int, int],
        template_bbox: list[int],
    ) -> _CircleCandidate | None:
        return _slots._circle_overlapping_template(circles, roi, template_bbox)

    @staticmethod
    def _slot_is_near_circle_geometry(
        slot: dict[str, Any],
        circle: _CircleCandidate,
        roi: tuple[int, int, int, int],
    ) -> bool:
        return _slots._slot_is_near_circle_geometry(slot, circle, roi)

    @staticmethod
    def _apply_identity_match(slot: dict[str, Any], match: Any) -> None:
        return _slots._apply_identity_match(slot, match)

    def _write_debug_artifacts(
        self,
        *,
        image: np.ndarray,
        roi: tuple[int, int, int, int],
        roi_image: np.ndarray,
        circles: list[_CircleCandidate],
        bars: list[_BarCandidate],
        result: dict[str, Any],
        debug_output_dir: Path,
    ) -> None:
        return _debug_artifacts._write_debug_artifacts(
            _hooks, self, image=image, roi=roi, roi_image=roi_image, circles=circles, bars=bars,
            result=result, debug_output_dir=debug_output_dir,
        )

    def _make_slot(
        self,
        roi_image: np.ndarray,
        circle: _CircleCandidate,
        bar: _BarCandidate,
        roi: tuple[int, int, int, int],
        *,
        bond_bar_source: str,
    ) -> dict[str, Any]:
        return _slots._make_slot(_hooks, self, roi_image, circle, bar, roi, bond_bar_source=bond_bar_source)

    @staticmethod
    def _portrait_visual_evidence(
        roi_image: np.ndarray,
        bbox: list[int],
    ) -> dict[str, Any]:
        return _slots._portrait_visual_evidence(_hooks, roi_image, bbox)

    def _detect_avatar_candidates(self, roi_image: np.ndarray) -> list[_CircleCandidate]:
        return _geometry._detect_avatar_candidates(_hooks, self, roi_image)

    def _detect_bond_bars(self, roi_image: np.ndarray) -> list[_BarCandidate]:
        return _geometry._detect_bond_bars(_hooks, self, roi_image)

    def _infer_bond_bar(self, roi_image: np.ndarray, circle: _CircleCandidate) -> _BarCandidate:
        return _geometry._infer_bond_bar(_hooks, self, roi_image, circle)

    def _summarize_bond_bar(self, roi_image: np.ndarray, bar: _BarCandidate) -> dict[str, Any]:
        return _geometry._summarize_bond_bar(_hooks, self, roi_image, bar)

    def _detect_badge(self, roi_image: np.ndarray, circle: _CircleCandidate) -> dict[str, Any]:
        return _hint_badges._detect_badge(self, roi_image, circle)

    @staticmethod
    def _is_header_band_circle(roi_image: np.ndarray, circle: _CircleCandidate) -> bool:
        return _geometry._is_header_band_circle(roi_image, circle)

    def _detect_badge_region(
        self,
        roi_image: np.ndarray,
        circle: _CircleCandidate,
        *,
        side: str,
    ) -> dict[str, Any]:
        return _hint_badges._detect_badge_region(_hooks, self, roi_image, circle, side=side)

    @staticmethod
    def _map_bbox_to_original(
        bbox_roi: list[int],
        roi: tuple[int, int, int, int],
    ) -> list[int]:
        return _geometry._map_bbox_to_original(bbox_roi, roi)

    @staticmethod
    def _normalize_badge_bbox(raw_bbox: Any, width: int, height: int) -> list[int] | None:
        return _hint_badges._normalize_badge_bbox(raw_bbox, width, height)

    @staticmethod
    def _collect_identity_candidates(slots: list[dict[str, Any]]) -> list[dict[str, Any]]:
        return _slot_summary._collect_identity_candidates(slots)

    @staticmethod
    def _band_score(roi_image: np.ndarray, cx: int, cy: int, r: int) -> float:
        return _slot_summary._band_score(_hooks, roi_image, cx, cy, r)
