"""Build compact offline portrait feature index (uma_portrait_index.npz) for swipe-only Uma scanning."""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
from pathlib import Path
import time
import urllib.error
import urllib.request

import cv2
import numpy as np


ROOT = Path(__file__).resolve().parents[2]
KNOWLEDGE_DIR = ROOT / 'knowledge-tools' / 'data' / 'knowledge'
OUTPUT_PATH = ROOT / 'backend' / 'data' / 'uma_portrait_index.npz'
ICON_URL_TEMPLATE = 'https://raw.githubusercontent.com/Tsuyuchan-jp/umamusume-data/main/assets/characters/{oid}.webp'


def collect_costume_ids(knowledge_dir: Path = KNOWLEDGE_DIR) -> list[str]:
    ids: set[str] = set()
    roster = json.loads((knowledge_dir / 'roster.json').read_text(encoding='utf-8-sig'))
    for rec in roster.get('records', []):
        if isinstance(rec, dict) and rec.get('id'):
            ids.add(str(rec['id']))
    jp_umas = json.loads((knowledge_dir / 'jp-umas.json').read_text(encoding='utf-8-sig'))
    if isinstance(jp_umas, dict):
        for val in jp_umas.values():
            if isinstance(val, dict):
                for oid in (val.get('outfits') or {}):
                    ids.add(str(oid))
    entities_path = knowledge_dir / 'entities.json'
    if entities_path.is_file():
        entities = json.loads(entities_path.read_text(encoding='utf-8-sig'))
        for ch in entities.get('characters', []):
            for costume in ch.get('costumes', []) if isinstance(ch, dict) else []:
                if isinstance(costume, dict) and costume.get('costume_id'):
                    ids.add(str(costume['costume_id']))
    return sorted(x for x in ids if x.isdigit() and len(x) == 6)


def fetch_template(oid: str) -> tuple[str, np.ndarray | None]:
    url = ICON_URL_TEMPLATE.format(oid=oid)
    for attempt in range(2):
        try:
            req = urllib.request.Request(url, headers={'User-Agent': 'Mozilla/5.0'})
            with urllib.request.urlopen(req, timeout=10) as resp:
                raw = resp.read()
            im = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_UNCHANGED)
            if im is None or im.size == 0:
                return oid, None
            if im.ndim == 3 and im.shape[2] == 4:
                alpha = im[:, :, 3:4].astype(np.float32) / 255.0
                bgr = (im[:, :, :3].astype(np.float32) * alpha + 245.0 * (1.0 - alpha)).astype(np.uint8)
            elif im.ndim == 2:
                bgr = cv2.cvtColor(im, cv2.COLOR_GRAY2BGR)
            else:
                bgr = im[:, :, :3]
            h, w = bgr.shape[:2]
            crop = bgr[int(h * 0.08):int(h * 0.78), int(w * 0.10):int(w * 0.90)]
            if crop.size == 0:
                return oid, None
            tpl = cv2.resize(crop, (32, 32), interpolation=cv2.INTER_AREA).astype(np.uint8)
            return oid, tpl
        except urllib.error.HTTPError as err:
            if err.code == 404:
                return oid, None
        except Exception:
            if attempt == 0:
                time.sleep(0.3)
    return oid, None


def build_index(output_path: Path = OUTPUT_PATH, workers: int = 16) -> tuple[int, int]:
    costume_ids = collect_costume_ids()
    results: dict[str, np.ndarray] = {}
    with ThreadPoolExecutor(max_workers=workers) as pool:
        futures = {pool.submit(fetch_template, oid): oid for oid in costume_ids}
        for fut in as_completed(futures):
            oid, tpl = fut.result()
            if tpl is not None:
                results[oid] = tpl

    ordered_ids = sorted(results.keys())
    if not ordered_ids:
        raise RuntimeError('no_portrait_templates_fetched')
    templates = np.stack([results[oid] for oid in ordered_ids]).astype(np.uint8)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    np.savez_compressed(
        output_path,
        schema_version=np.array('uma.portrait_index.v1'),
        ids=np.array(ordered_ids, dtype='<U16'),
        templates=templates,
    )
    return len(ordered_ids), len(costume_ids)


if __name__ == '__main__':
    indexed, total = build_index()
    size_kb = OUTPUT_PATH.stat().st_size / 1024.0
    print(f'INDEXED={indexed}/{total} SIZE_KB={size_kb:.1f} PATH={OUTPUT_PATH.name}')
