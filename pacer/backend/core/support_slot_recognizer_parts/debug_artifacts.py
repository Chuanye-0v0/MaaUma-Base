"""Write the slot, portrait and ROI debug images."""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from core.support_slot_recognizer import _BarCandidate, _CircleCandidate


def _write_debug_artifacts(
    hooks,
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
    debug_output_dir.mkdir(parents=True, exist_ok=True)
    hooks.cv2.imwrite(str(debug_output_dir / "roi.png"), roi_image)

    overlay = roi_image.copy()
    for circle in circles:
        hooks.cv2.circle(overlay, (circle.cx, circle.cy), circle.r, (0, 180, 255), 2)
    for bar in bars:
        hooks.cv2.rectangle(overlay, (bar.x1, bar.y1), (bar.x2, bar.y2), (0, 255, 0), 2)
    hooks.cv2.imwrite(str(debug_output_dir / "roi_overlay.png"), overlay)

    for slot in result.get("support_slots", []):
        bbox = slot.get("bbox")
        if not isinstance(bbox, list) or len(bbox) != 4:
            continue
        x1, y1, x2, y2 = [int(v) for v in bbox]
        crop = image[max(0, y1):max(0, y2), max(0, x1):max(0, x2)]
        if crop.size == 0:
            continue
        hooks.cv2.imwrite(str(debug_output_dir / f"slot_{slot.get('slot', 0)}_avatar.png"), crop)

        hint_bbox = slot.get("hint_badge_bbox")
        if not slot.get("hint_badge") or not isinstance(hint_bbox, list) or len(hint_bbox) != 4:
            continue
        hx1, hy1, hx2, hy2 = [int(v) for v in hint_bbox]
        hint_crop = image[max(0, hy1):max(0, hy2), max(0, hx1):max(0, hx2)]
        if hint_crop.size == 0:
            continue
        hint_crop_path = (debug_output_dir / f"slot_{slot.get('slot', 0)}_hint_badge.png").resolve()
        hooks.cv2.imwrite(str(hint_crop_path), hint_crop)
        slot["hint_badge_crop_path"] = str(hint_crop_path)
        evidence = slot.get("hint_badge_evidence")
        if isinstance(evidence, dict):
            evidence["crop_path"] = str(hint_crop_path)

    manifest = {
        "image": result.get("image", ""),
        "roi": list(roi),
        "support_count": result.get("support_count", 0),
        "hint_count": result.get("hint_count", 0),
        "circles": [
            {
                "cx": circle.cx,
                "cy": circle.cy,
                "r": circle.r,
                "band_score": round(circle.band_score, 3),
            }
            for circle in circles
        ],
        "bars": [
            {
                "x1": bar.x1,
                "y1": bar.y1,
                "x2": bar.x2,
                "y2": bar.y2,
                "width": bar.width,
                "area": bar.area,
            }
            for bar in bars
        ],
        "support_slots": result.get("support_slots", []),
    }
    (debug_output_dir / "debug_manifest.json").write_text(
        hooks.json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
