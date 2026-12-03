"""Support deck identity models and avatar matching."""
from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import cv2
import numpy as np
from .support_identity_matcher_parts.comparison import _AvatarComparison
from .support_identity_matcher_parts.manifest import _DeckManifest
from .support_identity_matcher_parts.models import (
    DEFAULT_MANIFEST_PATH,
    DEFAULT_TODO_MANIFEST_PATH,
    REQUIRED_SUPPORT_CARD_FIELDS,
    ROOT,
    SUPPORT_CARD_FIELD_ALIASES,
    SUPPORT_DECK_SCHEMA_VERSION,
    SupportIdentityMatch,
    _PreparedTemplate,
    _SupportDeckCard,
    logger,
)
from .support_identity_matcher_parts.validation import _validate_manifest


class SupportIdentityMatcher(_DeckManifest, _AvatarComparison):
    def __init__(
        self,
        manifest_path: str | Path | None = None,
        *,
        min_match_score: float = 0.78,
        template_size: int = 64,
    ):
        self._manifest_path = self._resolve_manifest_path(manifest_path)
        self._min_match_score = float(min_match_score)
        self._template_size = int(template_size)
        self._cards: list[_SupportDeckCard] = []
        self._templates: list[_PreparedTemplate] = []
        self._missing_templates: list[dict[str, str]] = []
        self._load_reason = "manifest_missing"
        self._load_manifest()

    def match_slot(
        self,
        *,
        image: np.ndarray,
        bbox: list[int],
        slot_index: int,
        slot_payload: dict[str, Any] | None = None,
    ) -> SupportIdentityMatch:
        _ = slot_index, slot_payload
        if image is None or image.size == 0:
            return SupportIdentityMatch(reason="empty_image")
        if not self._templates:
            return SupportIdentityMatch(reason=self._load_reason, manual_status="needs_manual_label")

        crop = self._crop_bbox(image, bbox)
        if crop is None:
            return SupportIdentityMatch(reason="invalid_bbox")
        prepared = self._prepare_avatar(crop)
        if prepared is None:
            return SupportIdentityMatch(reason="invalid_crop")

        candidate_gray, candidate_hist, candidate_hash = prepared
        best_template: _PreparedTemplate | None = None
        best_score = -1.0
        scored_candidates: list[tuple[float, _PreparedTemplate]] = []
        for template in self._templates:
            score = self._score_template(
                candidate_gray=candidate_gray,
                candidate_hist=candidate_hist,
                candidate_hash=candidate_hash,
                template=template,
            )
            scored_candidates.append((score, template))
            if score > best_score:
                best_score = score
                best_template = template

        # Normalized 1440 captures can shift the Hough avatar box by a few
        # pixels from the live 720 template. Preserve the threshold and only
        # search nearby same-size crops after the original box abstains.
        if best_score < self._min_match_score:
            translated_prepared = self._prepare_translated_avatar_crops(image, bbox)
            if translated_prepared:
                rescored_candidates: list[tuple[float, _PreparedTemplate]] = []
                for original_score, template in scored_candidates:
                    translated_score = max(
                        (
                            self._score_template(
                                candidate_gray=gray,
                                candidate_hist=hist,
                                candidate_hash=dhash,
                                template=template,
                            )
                            for gray, hist, dhash in translated_prepared
                        ),
                        default=original_score,
                    )
                    score = max(original_score, translated_score)
                    rescored_candidates.append((score, template))
                    if score > best_score:
                        best_score = score
                        best_template = template
                scored_candidates = rescored_candidates

        confidence = round(max(best_score, 0.0), 3)
        scored_candidates.sort(key=lambda item: item[0], reverse=True)
        if best_template is None:
            return SupportIdentityMatch(confidence=confidence, reason="no_templates_loaded")
        candidate_reason = "matched_template" if best_score >= self._min_match_score else "below_threshold"
        identity_candidates = [
            self._candidate_payload(template=template, score=score, reason=candidate_reason)
            for score, template in scored_candidates[:5]
        ]
        if best_score < self._min_match_score:
            return SupportIdentityMatch(
                confidence=confidence,
                reason="below_threshold",
                identity_candidates=identity_candidates,
            )

        card = best_template.card
        return SupportIdentityMatch(
            slot=card.slot,
            character_id=card.character_id,
            character_name=card.character_name,
            card_id=card.card_id,
            display_name=card.display_name,
            card_type=card.card_type,
            support_bonus_summary=card.support_bonus_summary,
            event_hooks=card.event_hooks,
            skill_hint_tags=card.skill_hint_tags,
            template_path=str(card.template_path) if card.template_path is not None else None,
            confidence=confidence,
            reason="matched_template",
            matched_template_path=str(best_template.template_path),
            identity_candidates=identity_candidates,
            evidence_sources=self._build_evidence_sources(
                card=card,
                template=best_template,
                confidence=confidence,
            ),
            data_links=card.data_links,
            event_skill_notes=card.event_skill_notes,
            manual_status=card.manual_status,
            entity_kind=card.entity_kind,
        )

    def compare_avatar_images(self, left: np.ndarray, right: np.ndarray) -> float:
        left_prepared = self._prepare_avatar(left)
        right_prepared = self._prepare_avatar(right)
        if left_prepared is None or right_prepared is None:
            return 0.0
        left_gray, left_hist, left_hash = left_prepared
        right_gray, right_hist, right_hash = right_prepared
        template = _PreparedTemplate(
                card=_SupportDeckCard(
                slot=None,
                card_id="",
                character_id="unknown",
                character_name="unknown",
                display_name="",
                card_type="unknown",
                support_bonus_summary={},
                event_hooks=[],
                skill_hint_tags=[],
                template_path=None,
                template_paths=[],
                evidence_sources=[],
                data_links={"events": [], "skills": [], "hints": []},
                notes="",
                event_skill_notes="",
                manual_status="unknown",
                entity_kind="unknown_portrait",
            ),
            template_path=Path(),
            gray=right_gray,
            edges=cv2.Canny(right_gray, 80, 160),
            hist=right_hist,
            dhash=right_hash,
        )
        return round(
            self._score_template(
                candidate_gray=left_gray,
                candidate_hist=left_hist,
                candidate_hash=left_hash,
                template=template,
            ),
            3,
        )

    def find_scaled_template_matches(
        self,
        image: np.ndarray,
        *,
        minimum_score: float = 0.82,
        search_bbox: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        """Locate verified live-avatar templates at the screenshot's native scale.

        This returns identity evidence only. Callers must still associate every
        match with an independently detected avatar geometry before creating a
        visible slot.
        """
        if image is None or image.size == 0 or not self._templates:
            return []
        threshold = max(float(minimum_score), 0.82)
        search_x1, search_y1 = 0, 0
        search_image = image
        if search_bbox is not None:
            crop = self._crop_bbox(image, search_bbox)
            if crop is None:
                return []
            search_x1, search_y1 = int(search_bbox[0]), int(search_bbox[1])
            search_image = crop

        search_gray = cv2.cvtColor(search_image, cv2.COLOR_BGR2GRAY)
        native_scale = image.shape[1] / 720.0
        scale_factors = (0.65, 0.8, 0.9, 1.0, 1.1, 1.2)
        best_by_entity: dict[tuple[str, str], dict[str, Any]] = {}
        for template in self._templates:
            template_image = cv2.imread(str(template.template_path))
            if template_image is None:
                continue
            template_gray = cv2.cvtColor(template_image, cv2.COLOR_BGR2GRAY)
            base_height, base_width = template_gray.shape[:2]
            for factor in scale_factors:
                scale = native_scale * factor
                width = max(16, int(round(base_width * scale)))
                height = max(16, int(round(base_height * scale)))
                if width > search_gray.shape[1] or height > search_gray.shape[0]:
                    continue
                interpolation = cv2.INTER_AREA if scale <= 1.0 else cv2.INTER_CUBIC
                scaled_template = cv2.resize(template_gray, (width, height), interpolation=interpolation)
                response = cv2.matchTemplate(search_gray, scaled_template, cv2.TM_CCOEFF_NORMED)
                _, score, _, location = cv2.minMaxLoc(response)
                if score < threshold:
                    continue
                entity_key = (template.card.entity_kind, template.card.card_id)
                candidate = {
                    "bbox": [
                        int(search_x1 + location[0]),
                        int(search_y1 + location[1]),
                        int(search_x1 + location[0] + width),
                        int(search_y1 + location[1] + height),
                    ],
                    "identity": self._match_from_prepared_template(template, score),
                    "template_match_confidence": round(float(score), 3),
                    "template_path": str(template.template_path),
                    "template_scale": round(float(scale), 3),
                    "source": "scaled_template_location",
                }
                previous = best_by_entity.get(entity_key)
                if previous is None or candidate["template_match_confidence"] > previous["template_match_confidence"]:
                    best_by_entity[entity_key] = candidate

        return sorted(
            self._spatial_nms_template_matches(list(best_by_entity.values())),
            key=lambda item: (item["bbox"][1], item["bbox"][0]),
        )

    def _match_from_prepared_template(
        self,
        template: _PreparedTemplate,
        score: float,
    ) -> SupportIdentityMatch:
        card = template.card
        confidence = round(max(float(score), 0.0), 3)
        return SupportIdentityMatch(
            slot=card.slot,
            character_id=card.character_id,
            character_name=card.character_name,
            card_id=card.card_id,
            display_name=card.display_name,
            card_type=card.card_type,
            support_bonus_summary=card.support_bonus_summary,
            event_hooks=card.event_hooks,
            skill_hint_tags=card.skill_hint_tags,
            template_path=str(card.template_path) if card.template_path is not None else None,
            confidence=confidence,
            source="scaled_template_location",
            reason="matched_template",
            matched_template_path=str(template.template_path),
            identity_candidates=[
                self._candidate_payload(template=template, score=confidence, reason="matched_template")
            ],
            evidence_sources=self._build_evidence_sources(
                card=card,
                template=template,
                confidence=confidence,
            ),
            data_links=card.data_links,
            event_skill_notes=card.event_skill_notes,
            manual_status=card.manual_status,
            entity_kind=card.entity_kind,
        )

    def find_exact_template_matches(
        self,
        image: np.ndarray,
        *,
        minimum_score: float = 0.98,
        search_bbox: list[int] | None = None,
    ) -> list[dict[str, Any]]:
        """Find only near-pixel-exact verified templates in a full training image."""
        if image is None or image.size == 0 or not self._templates:
            return []
        threshold = max(float(minimum_score), 0.98)
        search_x1, search_y1 = 0, 0
        search_image = image
        if search_bbox is not None:
            crop = self._crop_bbox(image, search_bbox)
            if crop is None:
                return []
            search_x1, search_y1 = int(search_bbox[0]), int(search_bbox[1])
            search_image = crop
        image_gray = cv2.cvtColor(search_image, cv2.COLOR_BGR2GRAY)
        raw_matches: list[dict[str, Any]] = []
        for template in self._templates:
            template_image = cv2.imread(str(template.template_path))
            if template_image is None:
                continue
            template_height, template_width = template_image.shape[:2]
            if template_height > search_image.shape[0] or template_width > search_image.shape[1]:
                continue
            template_gray = cv2.cvtColor(template_image, cv2.COLOR_BGR2GRAY)
            response = cv2.matchTemplate(image_gray, template_gray, cv2.TM_CCOEFF_NORMED)
            while True:
                _, score, _, location = cv2.minMaxLoc(response)
                if score < threshold:
                    break
                bbox = [
                    int(search_x1 + location[0]),
                    int(search_y1 + location[1]),
                    int(search_x1 + location[0] + template_width),
                    int(search_y1 + location[1] + template_height),
                ]
                identity = self.match_slot(image=image, bbox=bbox, slot_index=0)
                if identity.status == "known":
                    raw_matches.append(
                        {
                            "bbox": bbox,
                            "identity": identity,
                            "template_match_confidence": round(float(score), 3),
                            "template_path": str(template.template_path),
                        }
                    )

                x1 = max(0, int(location[0] - template_width // 2))
                y1 = max(0, int(location[1] - template_height // 2))
                x2 = min(response.shape[1], int(location[0] + template_width // 2 + 1))
                y2 = min(response.shape[0], int(location[1] + template_height // 2 + 1))
                response[y1:y2, x1:x2] = -1.0
        return sorted(
            self._spatial_nms_template_matches(raw_matches),
            key=lambda item: (item["bbox"][1], item["bbox"][0]),
        )

    @staticmethod
    def _spatial_nms_template_matches(matches: list[dict[str, Any]]) -> list[dict[str, Any]]:
        retained: list[dict[str, Any]] = []
        for match in sorted(matches, key=lambda item: item["template_match_confidence"], reverse=True):
            if any(SupportIdentityMatcher._template_match_boxes_overlap(match["bbox"], kept["bbox"]) for kept in retained):
                continue
            retained.append(match)
        return retained

    @staticmethod
    def _template_match_boxes_overlap(left: list[int], right: list[int]) -> bool:
        left_area = max(0, left[2] - left[0]) * max(0, left[3] - left[1])
        right_area = max(0, right[2] - right[0]) * max(0, right[3] - right[1])
        intersection_width = max(0, min(left[2], right[2]) - max(left[0], right[0]))
        intersection_height = max(0, min(left[3], right[3]) - max(left[1], right[1]))
        intersection_area = intersection_width * intersection_height
        union_area = left_area + right_area - intersection_area
        if union_area and (intersection_area / union_area) >= 0.5:
            return True
        left_center = ((left[0] + left[2]) / 2.0, (left[1] + left[3]) / 2.0)
        right_center = ((right[0] + right[2]) / 2.0, (right[1] + right[3]) / 2.0)
        return (
            abs(left_center[0] - right_center[0]) <= min(left[2] - left[0], right[2] - right[0]) * 0.2
            and abs(left_center[1] - right_center[1]) <= min(left[3] - left[1], right[3] - right[1]) * 0.2
        )

    @staticmethod
    def _resolve_manifest_path(manifest_path: str | Path | None) -> Path | None:
        if manifest_path is None:
            if DEFAULT_MANIFEST_PATH.is_file():
                return DEFAULT_MANIFEST_PATH
            if DEFAULT_TODO_MANIFEST_PATH.is_file():
                return DEFAULT_TODO_MANIFEST_PATH
            return None
        return Path(manifest_path)

    @staticmethod
    def _normalize_string_list(value: Any) -> list[str]:
        if not isinstance(value, list):
            return []
        return [str(item) for item in value if item is not None]

    @staticmethod
    def _normalize_evidence_sources(value: Any) -> list[dict[str, Any]]:
        if not isinstance(value, list):
            return []
        sources: list[dict[str, Any]] = []
        for item in value:
            if not isinstance(item, dict):
                continue
            normalized = {str(key): item[key] for key in item}
            if "source_type" not in normalized:
                normalized["source_type"] = "external"
            sources.append(normalized)
        return SupportIdentityMatcher._dedupe_evidence_sources(sources)

    @staticmethod
    def _dedupe_evidence_sources(sources: list[dict[str, Any]]) -> list[dict[str, Any]]:
        deduped: list[dict[str, Any]] = []
        seen: set[str] = set()
        for source in sources:
            key = json.dumps(source, ensure_ascii=False, sort_keys=True)
            if key in seen:
                continue
            seen.add(key)
            deduped.append(dict(source))
        return deduped

    @staticmethod
    def _normalize_data_links(value: Any) -> dict[str, list[str]]:
        if not isinstance(value, dict):
            return {"events": [], "skills": [], "hints": []}
        return {
            "events": SupportIdentityMatcher._normalize_string_list(value.get("events")),
            "skills": SupportIdentityMatcher._normalize_string_list(value.get("skills")),
            "hints": SupportIdentityMatcher._normalize_string_list(value.get("hints")),
        }

    @staticmethod
    def _normalize_support_bonus_summary(value: Any) -> dict[str, Any] | list[Any] | str:
        if isinstance(value, dict):
            return dict(value)
        if isinstance(value, list):
            return list(value)
        if isinstance(value, str):
            return value
        return {}

    @staticmethod
    def _normalize_optional_int(value: Any) -> int | None:
        if value is None or value == "":
            return None
        try:
            return int(value)
        except (TypeError, ValueError):
            return None

    @staticmethod
    def _normalize_manual_status(
        entry: dict[str, Any],
        card_id: str,
        display_name: str,
        card_type: str,
    ) -> str:
        raw_status = str(entry.get("manual_status") or "").strip()
        if raw_status:
            return raw_status
        if (
            card_id.startswith("cluster_")
            or card_type == "unknown"
            or not display_name
            or display_name.startswith("unknown_")
            or display_name.startswith("待标注 ")
        ):
            return "needs_manual_label"
        return "verified"

    @staticmethod
    def _first_present(entry: dict[str, Any], canonical_field: str) -> Any:
        for field in SUPPORT_CARD_FIELD_ALIASES.get(canonical_field, (canonical_field,)):
            if field in entry:
                return entry.get(field)
        return None

    @staticmethod
    def _display_name_or_unknown_label(*, card_id: str, display_name: str) -> str:
        if display_name and not display_name.startswith("unknown_"):
            return display_name
        if card_id.startswith("cluster_"):
            return f"unknown_{card_id}"
        return display_name


def validate_support_deck_manifest_payload(
    payload: dict[str, Any],
    *,
    manifest_dir: str | Path | None = None,
) -> dict[str, Any]:
    return _validate_manifest(SupportIdentityMatcher, payload, manifest_dir=manifest_dir)
