"""Offline visual portrait matcher for owned Umas in 养成优俊少女一览·解锁."""
from __future__ import annotations

import os
from pathlib import Path
import uuid

import cv2
import numpy as np


DEFAULT_INDEX_PATH = Path(__file__).resolve().parents[2] / 'data' / 'uma_portrait_index.npz'


def default_cache_path() -> Path | None:
    local = os.environ.get('LOCALAPPDATA')
    if not local:
        return None
    return Path(local) / 'UmaSuite' / 'uma-box' / 'portrait-cache.npz'


def extract_query_patch(tile_crop: np.ndarray) -> np.ndarray | None:
    """Extract normalized 24x24 BGR interior patch from a 95x95 list tile crop."""
    if tile_crop is None or tile_crop.size == 0 or tile_crop.ndim != 3:
        return None
    h, w = tile_crop.shape[:2]
    if h >= 80 and w >= 85:
        interior = tile_crop[5:80, 10:85]
    else:
        y0, y1 = int(h * 0.06), int(h * 0.84)
        x0, x1 = int(w * 0.10), int(w * 0.90)
        interior = tile_crop[y0:y1, x0:x1]
    if interior.size == 0:
        return None
    return cv2.resize(interior[:, :, :3], (24, 24), interpolation=cv2.INTER_AREA).astype(np.uint8)


def _to_cache_template(tile_crop: np.ndarray) -> np.ndarray | None:
    if tile_crop is None or tile_crop.size == 0 or tile_crop.ndim != 3:
        return None
    h, w = tile_crop.shape[:2]
    if h >= 88 and w >= 91:
        interior = tile_crop[0:88, 4:91]
    elif h >= 80 and w >= 85:
        interior = tile_crop[5:80, 10:85]
    else:
        interior = tile_crop
    if interior.size == 0:
        return None
    return cv2.resize(interior[:, :, :3], (32, 32), interpolation=cv2.INTER_AREA).astype(np.uint8)


class UmaPortraitMatcher:
    """Match list-view Uma tile crops against a prebuilt feature index and local cache."""

    def __init__(
        self,
        index_path: Path | None = None,
        cache_path: Path | None = None,
        *,
        use_default_cache: bool = True,
    ):
        self.index_path = Path(index_path) if index_path is not None else DEFAULT_INDEX_PATH
        if cache_path is not None:
            self.cache_path: Path | None = Path(cache_path)
        elif use_default_cache:
            self.cache_path = default_cache_path()
        else:
            self.cache_path = None
        self.templates: dict[str, np.ndarray] = {}
        self.reload()

    def reload(self) -> None:
        self.templates = {}
        self._load_npz(self.index_path)
        if self.cache_path is not None:
            self._load_npz(self.cache_path)

    def _load_npz(self, path: Path) -> None:
        if not path.is_file():
            return
        try:
            with np.load(path, allow_pickle=False) as data:
                ids = data['ids']
                tpls = data['templates']
                for uma_id, tpl in zip(ids, tpls):
                    key = str(uma_id).strip()
                    if key and tpl.shape == (32, 32, 3):
                        self.templates[key] = tpl.astype(np.uint8)
        except Exception:
            return

    def match(
        self,
        tile_crop: np.ndarray,
        *,
        min_score: float = 0.72,
        min_margin: float = 0.08,
    ) -> dict:
        if not self.templates:
            return {'status': 'unknown', 'uma_id': None, 'score': 0.0, 'margin': 0.0, 'candidates': []}
        query = extract_query_patch(tile_crop)
        if query is None:
            return {'status': 'unknown', 'uma_id': None, 'score': 0.0, 'margin': 0.0, 'candidates': []}

        scores: list[tuple[str, float]] = []
        for uma_id, tpl in self.templates.items():
            score = float(cv2.matchTemplate(tpl, query, cv2.TM_CCOEFF_NORMED).max())
            scores.append((uma_id, score))
        scores.sort(key=lambda item: item[1], reverse=True)
        best_id, best_score = scores[0]
        second_score = scores[1][1] if len(scores) > 1 else 0.0
        margin = best_score - second_score
        accepted = best_score >= min_score and margin >= min_margin
        return {
            'status': 'matched' if accepted else 'unknown',
            'uma_id': best_id if accepted else None,
            'score': round(best_score, 4),
            'margin': round(margin, 4),
            'candidates': [(cid, round(sc, 4)) for cid, sc in scores[:3]],
        }

    def remember(self, uma_id: str, tile_crop: np.ndarray) -> bool:
        key = str(uma_id or '').strip()
        tpl = _to_cache_template(tile_crop)
        if not key or tpl is None:
            return False
        self.templates[key] = tpl
        if self.cache_path is None:
            return True

        cached: dict[str, np.ndarray] = {}
        if self.cache_path.is_file():
            try:
                with np.load(self.cache_path, allow_pickle=False) as data:
                    for cid, ctpl in zip(data['ids'], data['templates']):
                        ckey = str(cid).strip()
                        if ckey and ctpl.shape == (32, 32, 3):
                            cached[ckey] = ctpl.astype(np.uint8)
            except Exception:
                cached = {}
        cached[key] = tpl

        ordered_ids = sorted(cached.keys())
        templates = np.stack([cached[cid] for cid in ordered_ids]).astype(np.uint8)
        self.cache_path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.cache_path.with_name(f'{self.cache_path.name}.{uuid.uuid4().hex}.tmp.npz')
        try:
            np.savez_compressed(
                temp,
                schema_version=np.array('uma.portrait_cache.v1'),
                ids=np.array(ordered_ids, dtype='<U16'),
                templates=templates,
            )
            temp.replace(self.cache_path)
        finally:
            if temp.exists():
                temp.unlink()
        return True
