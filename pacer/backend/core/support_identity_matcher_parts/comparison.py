"""Score avatar crops and describe match evidence."""
from __future__ import annotations

from typing import Any
import cv2
import numpy as np
from .models import SupportIdentityMatch, _PreparedTemplate, _SupportDeckCard


class _AvatarComparison:
    def _prepare_avatar(self, image: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
        if image is None or image.size == 0:
            return None
        if image.ndim != 3 or image.shape[2] != 3:
            return None

        size = self._template_size
        resized = cv2.resize(image, (size, size), interpolation=cv2.INTER_AREA)
        mask = np.zeros((size, size), dtype=np.uint8)
        radius = int(size * 0.46)
        cv2.circle(mask, (size // 2, size // 2), radius, 255, thickness=-1)

        masked = resized.copy()
        masked[mask == 0] = 255
        gray = cv2.cvtColor(masked, cv2.COLOR_BGR2GRAY)

        hsv = cv2.cvtColor(masked, cv2.COLOR_BGR2HSV)
        hist = cv2.calcHist([hsv], [0, 1], mask, [16, 16], [0, 180, 0, 256])
        hist = cv2.normalize(hist, hist).flatten().astype(np.float32)
        dhash = self._compute_dhash(gray, mask)
        return gray, hist, dhash

    @staticmethod
    def _compute_dhash(gray: np.ndarray, mask: np.ndarray) -> np.ndarray:
        resized = cv2.resize(gray, (9, 8), interpolation=cv2.INTER_AREA)
        mask_small = cv2.resize(mask, (9, 8), interpolation=cv2.INTER_NEAREST) > 0
        diff = resized[:, 1:] > resized[:, :-1]
        usable = mask_small[:, 1:] & mask_small[:, :-1]
        hashed = np.zeros((8, 8), dtype=np.uint8)
        hashed[usable] = diff[usable].astype(np.uint8)
        return hashed.flatten()

    def _score_template(
        self,
        *,
        candidate_gray: np.ndarray,
        candidate_hist: np.ndarray,
        candidate_hash: np.ndarray,
        template: _PreparedTemplate,
    ) -> float:
        template_score = float(
            cv2.matchTemplate(candidate_gray, template.gray, cv2.TM_CCOEFF_NORMED)[0][0]
        )
        template_score = max(0.0, min(1.0, template_score))
        candidate_edges = cv2.Canny(candidate_gray, 80, 160)
        edge_score = float(
            cv2.matchTemplate(candidate_edges, template.edges, cv2.TM_CCOEFF_NORMED)[0][0]
        )
        edge_score = max(0.0, min(1.0, edge_score))

        hist_corr = float(cv2.compareHist(candidate_hist, template.hist, cv2.HISTCMP_CORREL))
        hist_score = max(0.0, min(1.0, (hist_corr + 1.0) / 2.0))

        hash_distance = float(np.count_nonzero(candidate_hash != template.dhash))
        hash_score = 1.0 - (hash_distance / max(float(candidate_hash.size), 1.0))
        hash_score = max(0.0, min(1.0, hash_score))

        weighted_sum = (
            (edge_score * 0.40)
            + (template_score * 0.30)
            + (hist_score * 0.20)
            + (hash_score * 0.10)
        )
        return weighted_sum * edge_score

    @staticmethod
    def _candidate_payload(
        *,
        template: _PreparedTemplate,
        score: float,
        reason: str,
    ) -> dict[str, Any]:
        card = template.card
        is_known = (
            card.card_id
            and not card.card_id.startswith("cluster_")
            and card.card_type != "unknown"
            and card.display_name
            and not card.display_name.startswith("unknown_")
            and not card.display_name.startswith("待标注 ")
        )
        status = "known" if is_known and reason == "matched_template" else "unknown"
        if status == "known":
            identity_state = "known_identity"
        elif card.manual_status == "needs_manual_label":
            identity_state = "needs_manual_label"
        else:
            identity_state = "unknown_identity"
        confidence = round(max(float(score), 0.0), 3)
        unknown_reason = SupportIdentityMatch._unknown_reason_for(
            status=status,
            identity_state=identity_state,
            reason=reason,
        )
        matched_card_id = card.card_id if status == "known" else None
        data_links = dict(card.data_links)
        evidence_sources = list(card.evidence_sources)
        support_card = {
            "card_id": card.card_id,
            "slot": card.slot,
            "matched_card_id": matched_card_id,
            "character_id": card.character_id,
            "character_name": card.character_name,
            "display_name": card.display_name,
            "card_name": card.display_name,
            "type": card.card_type,
            "card_type": card.card_type,
            "confidence": confidence,
            "identity_confidence": confidence,
            "status": status,
            "identity_state": identity_state,
            "reason": reason,
            "unknown_reason": unknown_reason,
            "source": "support_identity_matcher",
            "evidence_sources": evidence_sources,
            "matched_template_path": str(template.template_path),
            "template_path": str(card.template_path) if card.template_path is not None else None,
            "avatar_template_path": str(card.template_path) if card.template_path is not None else None,
            "support_bonus_summary": card.support_bonus_summary,
            "training_bonus_summary": card.support_bonus_summary,
            "stat_bonuses": card.support_bonus_summary,
            "event_hooks": list(card.event_hooks),
            "event_names": list(card.event_hooks),
            "skill_hint_tags": list(card.skill_hint_tags),
            "skill_hints": list(card.skill_hint_tags),
            "data_links": data_links,
            "event_skill_notes": card.event_skill_notes,
            "manual_status": card.manual_status,
            "needs_manual_label": card.manual_status == "needs_manual_label",
        }
        return {
            "card_id": card.card_id,
            "slot": card.slot,
            "matched_card_id": matched_card_id,
            "character_id": card.character_id,
            "character_name": card.character_name,
            "display_name": card.display_name,
            "card_name": card.display_name,
            "type": card.card_type,
            "card_type": card.card_type,
            "confidence": confidence,
            "identity_confidence": confidence,
            "status": status,
            "identity_state": identity_state,
            "reason": reason,
            "unknown_reason": unknown_reason,
            "source": "support_identity_matcher",
            "evidence_sources": evidence_sources,
            "matched_template_path": str(template.template_path),
            "template_path": str(card.template_path) if card.template_path is not None else None,
            "avatar_template_path": str(card.template_path) if card.template_path is not None else None,
            "support_bonus_summary": card.support_bonus_summary,
            "training_bonus_summary": card.support_bonus_summary,
            "stat_bonuses": card.support_bonus_summary,
            "event_hooks": list(card.event_hooks),
            "event_names": list(card.event_hooks),
            "skill_hint_tags": list(card.skill_hint_tags),
            "skill_hints": list(card.skill_hint_tags),
            "support_card": support_card,
            "data_links": data_links,
            "event_skill_notes": card.event_skill_notes,
            "manual_status": card.manual_status,
            "needs_manual_label": card.manual_status == "needs_manual_label",
        }

    def _build_evidence_sources(
        self,
        *,
        card: _SupportDeckCard,
        template: _PreparedTemplate,
        confidence: float,
    ) -> list[dict[str, Any]]:
        sources: list[dict[str, Any]] = []
        if self._manifest_path is not None:
            sources.append(
                {
                    "source_type": "support_deck_manifest",
                    "path": str(self._manifest_path),
                }
            )
        sources.append(
            {
                "source_type": "avatar_template_match",
                "path": str(template.template_path),
                "confidence": confidence,
            }
        )
        sources.extend(card.evidence_sources)
        return self._dedupe_evidence_sources(sources)

    @staticmethod
    def _crop_bbox(image: np.ndarray, bbox: list[int]) -> np.ndarray | None:
        if not isinstance(bbox, list) or len(bbox) != 4:
            return None
        try:
            x1, y1, x2, y2 = [int(v) for v in bbox]
        except (TypeError, ValueError):
            return None
        x1 = max(0, min(image.shape[1], x1))
        x2 = max(0, min(image.shape[1], x2))
        y1 = max(0, min(image.shape[0], y1))
        y2 = max(0, min(image.shape[0], y2))
        if x2 <= x1 or y2 <= y1:
            return None
        return image[y1:y2, x1:x2]

    def _prepare_translated_avatar_crops(
        self,
        image: np.ndarray,
        bbox: list[int],
    ) -> list[tuple[np.ndarray, np.ndarray, np.ndarray]]:
        if not isinstance(bbox, list) or len(bbox) != 4:
            return []
        try:
            x1, y1, x2, y2 = [int(value) for value in bbox]
        except (TypeError, ValueError):
            return []
        width = x2 - x1
        height = y2 - y1
        if width <= 0 or height <= 0:
            return []

        prepared_crops: list[tuple[np.ndarray, np.ndarray, np.ndarray]] = []
        for dy in range(-24, 25, 6):
            for dx in range(-24, 25, 6):
                if dx == 0 and dy == 0:
                    continue
                translated_bbox = [x1 + dx, y1 + dy, x2 + dx, y2 + dy]
                crop = self._crop_bbox(image, translated_bbox)
                if crop is None or crop.shape[:2] != (height, width):
                    continue
                prepared = self._prepare_avatar(crop)
                if prepared is not None:
                    prepared_crops.append(prepared)
        return prepared_crops
