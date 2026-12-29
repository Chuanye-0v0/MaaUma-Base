"""Offline identity matching for a bounded, full support-card rectangle.

No OCR, device calls, clicks, deck changes, or selectability decisions live here.
The caller must locate the card rectangle for its page layout separately.
"""
from __future__ import annotations

from dataclasses import asdict, dataclass
import json
from pathlib import Path

import cv2
import numpy as np


@dataclass(frozen=True)
class CardArtMatch:
    status: str
    card_id: int | None
    reason: str
    score: float = 0.0
    margin: float = 0.0
    candidates: tuple[tuple[int, float], ...] = ()

    def to_dict(self) -> dict:
        return asdict(self)


def read_image(path: Path) -> np.ndarray:
    image = cv2.imdecode(np.fromfile(path, dtype=np.uint8), cv2.IMREAD_COLOR)
    if image is None:
        raise ValueError(f'Cannot decode card image: {path}')
    return image


class CardArtMatcher:
    """Compare central artwork while ignoring rarity/type/level/status overlays."""

    def __init__(self, references: dict[int, np.ndarray], *,
                 min_score: float = 0.80, min_margin: float = 0.10):
        if not references:
            raise ValueError('No support-card reference art loaded')
        self.min_score = min_score
        self.min_margin = min_margin
        self.templates = {}
        for card_id, image in references.items():
            gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
            # Small scale differences account for borders in the three UI layouts.
            self.templates[card_id] = [
                cv2.resize(gray, (round(96 * scale), round(128 * scale)),
                           interpolation=cv2.INTER_AREA)
                for scale in (0.94, 1.0, 1.06)
            ]

    @classmethod
    def from_catalog(cls, path: Path, **kwargs) -> CardArtMatcher:
        catalog = json.loads(path.read_text(encoding='utf-8'))
        if catalog.get('schema') != 'uma.support_card_art.v1':
            raise ValueError('Unsupported support-card catalog schema')
        references = {}
        for card in catalog['cards']:
            if card['image_status'] != 'ready':
                continue
            card_id = int(card['card_id'])
            if card_id in references:
                raise ValueError(f'Duplicate support card ID: {card_id}')
            references[card_id] = read_image(path.parent / card['image_path'])
        return cls(references, **kwargs)

    def _score_band(self, patch: np.ndarray, center_y_ratio: float, half_h: int) -> list[tuple[int, float]]:
        """Score a centered artwork band against all reference scales."""
        scores = []
        for card_id, variants in self.templates.items():
            best = -1.0
            for reference in variants:
                # Restrict the search around the expected centre, not arbitrary patches.
                x = (reference.shape[1] - 60) // 2
                y = round(reference.shape[0] * center_y_ratio) - half_h
                window = reference[max(0, y - 6):y + half_h * 2 + 6, max(0, x - 6):x + 66]
                if window.shape[0] >= patch.shape[0] and window.shape[1] >= patch.shape[1]:
                    score = float(cv2.matchTemplate(window, patch, cv2.TM_CCOEFF_NORMED).max())
                    best = max(best, score)
            scores.append((card_id, best))
        scores.sort(key=lambda row: row[1], reverse=True)
        return scores

    def match(self, crop: np.ndarray) -> CardArtMatch:
        if crop is None or crop.size == 0:
            return CardArtMatch('unknown', None, 'empty_crop')
        height, width = crop.shape[:2]
        if min(height, width) < 40 or not 0.65 <= width / height <= 0.85:
            return CardArtMatch('unknown', None, 'not_full_portrait_card')
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        normalized = cv2.resize(gray, (96, 128), interpolation=cv2.INTER_AREA)
        artwork = normalized[36:98, 18:78]
        if float(artwork.std()) < 8:
            return CardArtMatch('unknown', None, 'no_artwork_detail')
        scores = self._score_band(artwork, 67 / 128, 31)
        best_id, best_score = scores[0]
        margin = best_score - (scores[1][1] if len(scores) > 1 else 0.0)
        reason = ('low_similarity' if best_score < self.min_score else
                  'ambiguous_artwork' if margin < self.min_margin else 'matched_artwork')
        if reason == 'low_similarity':
            # Event bonus ribbons (e.g. "Pt↑ EP xx%") cover normalized rows 84..98;
            # recover via the unoccluded upper-central band only when unambiguous.
            upper = normalized[32:82, 18:78]
            if float(upper.std()) >= 8:
                upper_scores = self._score_band(upper, 57 / 128, 25)
                upper_id, upper_score = upper_scores[0]
                upper_margin = upper_score - (upper_scores[1][1] if len(upper_scores) > 1 else 0.0)
                if (upper_id == best_id
                        and upper_score >= max(self.min_score + 0.05, 0.85)
                        and upper_margin >= max(self.min_margin + 0.05, 0.15)):
                    return CardArtMatch('matched', upper_id, 'matched_artwork_upper_band',
                                        round(upper_score, 4), round(upper_margin, 4),
                                        tuple((cid, round(s, 4)) for cid, s in upper_scores[:3]))
        accepted = reason == 'matched_artwork'
        return CardArtMatch('matched' if accepted else 'unknown', best_id if accepted else None,
                            reason, round(best_score, 4), round(margin, 4),
                            tuple((card_id, round(score, 4)) for card_id, score in scores[:3]))

    def match_friend_slot(self, crop: np.ndarray) -> CardArtMatch:
        """A bottom ribbon may hide the artwork. Never override a conflicting top hit."""
        first = self.match(crop)
        if first.reason != 'low_similarity' or not first.candidates:
            return first
        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        normal = cv2.resize(gray, (96, 128), interpolation=cv2.INTER_AREA)
        upper = normal[36:86, 18:78]
        if float(upper.std()) < 8:
            return first
        scores = self._score_band(upper, 61 / 128, 25)
        cid, score = scores[0]
        gap = score - (scores[1][1] if len(scores) > 1 else 0.0)
        if (cid != first.candidates[0][0] or score < self.min_score or gap < self.min_margin):
            return first
        return CardArtMatch('matched', cid, 'matched_friend_artwork_above_ribbon',
                            round(score, 4), round(gap, 4),
                            tuple((key, round(value, 4)) for key, value in scores[:3]))
