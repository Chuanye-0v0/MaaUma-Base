"""Offline visual card-art matcher for support cards in 协助卡一览."""
from __future__ import annotations

from pathlib import Path
import cv2
import numpy as np


DEFAULT_INDEX_PATH = Path(__file__).resolve().parents[2] / 'data' / 'support_card_index.npz'


def extract_template_patch(card_art: np.ndarray) -> np.ndarray | None:
    """Extract normalized 36x36x3 BGR interior patch from a full support card image."""
    if card_art is None or card_art.size == 0 or card_art.ndim != 3:
        return None
    h, w = card_art.shape[:2]
    y0, y1 = int(h * 0.24), int(h * 0.78)
    x0, x1 = int(w * 0.08), int(w * 0.92)
    interior = card_art[y0:y1, x0:x1, :3]
    if interior.size == 0:
        return None
    return cv2.resize(interior, (36, 36), interpolation=cv2.INTER_AREA).astype(np.uint8)


def extract_query_patch(tile_crop: np.ndarray) -> np.ndarray | None:
    """Extract normalized 28x28x3 BGR interior patch from a list tile crop (e.g. 116x155)."""
    if tile_crop is None or tile_crop.size == 0 or tile_crop.ndim != 3:
        return None
    h, w = tile_crop.shape[:2]
    y0, y1 = int(h * 0.28), int(h * 0.74)
    x0, x1 = int(w * 0.12), int(w * 0.88)
    interior = tile_crop[y0:y1, x0:x1, :3]
    if interior.size == 0:
        return None
    return cv2.resize(interior, (28, 28), interpolation=cv2.INTER_AREA).astype(np.uint8)


class SupportCardMatcher:
    """Match support-card list tile crops against a prebuilt feature index."""

    def __init__(self, index_path: Path | None = None):
        self.index_path = Path(index_path) if index_path is not None else DEFAULT_INDEX_PATH
        self.templates: dict[str, np.ndarray] = {}
        self.rarities: dict[str, str] = {}
        self.types: dict[str, str] = {}
        self.reload()

    def reload(self) -> None:
        self.templates = {}
        self.rarities = {}
        self.types = {}
        if not self.index_path.is_file():
            return
        try:
            with np.load(self.index_path, allow_pickle=False) as data:
                ids = data['ids']
                tpls = data['templates']
                rarities = data['rarities'] if 'rarities' in data else [''] * len(ids)
                types = data['types'] if 'types' in data else [''] * len(ids)
                for cid, tpl, rar, typ in zip(ids, tpls, rarities, types):
                    key = str(cid).strip()
                    if key and tpl.shape == (36, 36, 3):
                        self.templates[key] = tpl.astype(np.uint8)
                        self.rarities[key] = str(rar).strip()
                        self.types[key] = str(typ).strip()
        except Exception:
            self.templates = {}

    def match(
        self,
        tile_crop: np.ndarray,
        *,
        rarity_hint: str | None = None,
        min_score: float = 0.48,
        min_margin: float = 0.10,
    ) -> dict:
        if not self.templates:
            return {'status': 'unknown', 'card_id': None, 'score': 0.0, 'margin': 0.0, 'candidates': []}
        query = extract_query_patch(tile_crop)
        if query is None:
            return {'status': 'unknown', 'card_id': None, 'score': 0.0, 'margin': 0.0, 'candidates': []}

        candidates_pool = [
            (cid, tpl)
            for cid, tpl in self.templates.items()
            if not rarity_hint or self.rarities.get(cid) == rarity_hint
        ]
        if not candidates_pool:
            candidates_pool = list(self.templates.items())

        scores: list[tuple[str, float]] = []
        for cid, tpl in candidates_pool:
            score = float(cv2.matchTemplate(tpl, query, cv2.TM_CCOEFF_NORMED).max())
            scores.append((cid, score))
        scores.sort(key=lambda item: item[1], reverse=True)
        best_id, best_score = scores[0]
        second_score = scores[1][1] if len(scores) > 1 else 0.0
        margin = best_score - second_score
        accepted = best_score >= min_score and margin >= min_margin
        return {
            'status': 'matched' if accepted else 'unknown',
            'card_id': best_id if accepted else None,
            'score': round(best_score, 4),
            'margin': round(margin, 4),
            'candidates': [(cid, round(sc, 4)) for cid, sc in scores[:3]],
        }
