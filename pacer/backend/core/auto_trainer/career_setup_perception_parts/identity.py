"""Decode identity templates and verify trainee selection and localized names."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..career_setup_perception import IdentityEvidence


def _decode_and_normalize(hooks, png_bytes: bytes) -> np.ndarray | None:
    frame = hooks.cv2.imdecode(hooks.np.frombuffer(png_bytes, dtype=hooks.np.uint8), hooks.cv2.IMREAD_COLOR)
    if frame is None:
        return None
    height, width = frame.shape[:2]
    if (width, height) == (720, 1280):
        return frame
    if (width, height) == (1440, 2560):
        return hooks.cv2.resize(frame, (720, 1280), interpolation=hooks.cv2.INTER_AREA)
    return None


def _load_identity_template(hooks, evidence: IdentityEvidence) -> np.ndarray:
    frame = hooks.cv2.imread(evidence.source_path, hooks.cv2.IMREAD_GRAYSCALE)
    if frame is None or frame.shape[:2] != (1280, 720):
        raise ValueError(f"identity_template_source_invalid:{evidence.identity_id}")
    x1, y1, x2, y2 = evidence.canonical_bbox
    template = frame[y1:y2, x1:x2]
    if template.size == 0:
        raise ValueError(f"identity_template_empty:{evidence.identity_id}")
    return template


def _nms_two_scores(
    hooks,
    response: np.ndarray,
    template_size: tuple[int, int],
) -> tuple[float, tuple[int, int], float]:
    _minimum, best_score, _minimum_loc, best_loc = hooks.cv2.minMaxLoc(response)
    suppressed = response.copy()
    template_width, template_height = template_size
    x, y = best_loc
    suppressed[
        max(0, y - template_height) : min(suppressed.shape[0], y + template_height),
        max(0, x - template_width) : min(suppressed.shape[1], x + template_width),
    ] = -1.0
    _minimum, second_score, _minimum_loc, _second_loc = hooks.cv2.minMaxLoc(suppressed)
    return float(best_score), (int(x), int(y)), float(second_score)


def _trainee_green_selection_marker(
    hooks,
    frame: np.ndarray,
    *,
    x: int,
    y: int,
    width: int,
    height: int,
) -> tuple[bool, tuple[float, float, float, float]]:
    hsv = hooks.cv2.cvtColor(frame, hooks.cv2.COLOR_BGR2HSV)
    regions = (
        hsv[max(0, y - 25) : min(1280, y + height + 25), max(0, x - 30) : x],
        hsv[max(0, y - 25) : min(1280, y + height + 25), x + width : min(720, x + width + 30)],
        hsv[max(0, y - 25) : y, max(0, x - 15) : min(720, x + width + 15)],
        hsv[y + height : min(1280, y + height + 25), max(0, x - 15) : min(720, x + width + 15)],
    )
    ratios: list[float] = []
    for region in regions:
        if region.size == 0:
            ratios.append(0.0)
            continue
        green = (
            (region[:, :, 0] >= 35)
            & (region[:, :, 0] <= 90)
            & (region[:, :, 1] >= 120)
            & (region[:, :, 2] >= 100)
        )
        ratios.append(float(hooks.np.mean(green)))
    left, right, top, bottom = ratios
    selected = bool(
        left >= 0.08
        and right >= 0.08
        and max(top, bottom) >= 0.06
    )
    return selected, (left, right, top, bottom)


def _normalize_name(hooks, raw_text: str) -> str | None:
    candidates = hooks.character_candidates()
    identifier, score, basis = hooks.match_character(raw_text, candidates)
    if not hooks.is_confident(score, basis):
        return None
    return next((row["name"] for row in candidates if row["character_id"] == identifier), None)


def _read_trainee_name(hooks, frame: np.ndarray) -> tuple[str | None, str, str]:
    x1, y1, x2, y2 = hooks.TRAINEE_NAME_BBOX
    crop = frame[y1:y2, x1:x2]

    def rapid_fallback(raw_text: str = "") -> tuple[str | None, str, str]:
        try:
            rapid = hooks._read_name_rapidocr(crop)
        except Exception:
            return None, raw_text, "localized_tesseract_alias_v1"
        rapid_text = str(rapid.get("text", "")).strip()
        return hooks._normalize_name(rapid_text), rapid_text, "rapidocr_alias_v1"

    hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
    white_ink = ((hsv[:, :, 1] < 120) & (hsv[:, :, 2] > 130)).astype(hooks.np.uint8) * 255
    binary = 255 - hooks.cv2.resize(
        white_ink,
        None,
        fx=4,
        fy=4,
        interpolation=hooks.cv2.INTER_NEAREST,
    )
    ok, encoded = hooks.cv2.imencode(".png", binary)
    if not ok:
        return rapid_fallback()
    runtime = hooks.resolve_tesseract_runtime()
    languages = [
        language for language in ("chi_sim", "eng") if language in runtime.available_languages
    ]
    if "chi_sim" not in languages:
        return rapid_fallback()
    completed = hooks.subprocess.run(
        [
            str(runtime.executable),
            "stdin",
            "stdout",
            "--tessdata-dir",
            str(runtime.tessdata_dir),
            "-l",
            "+".join(languages),
            "--psm",
            "7",
            "-c",
            "tessedit_create_tsv=1",
        ],
        input=bytes(encoded),
        capture_output=True,
        timeout=10,
        check=False,
        creationflags=getattr(hooks.subprocess, "CREATE_NO_WINDOW", 0),
    )
    if completed.returncode != 0:
        return rapid_fallback()
    rows = hooks.csv.DictReader(
        hooks.io.StringIO(completed.stdout.decode("utf-8", errors="replace")),
        delimiter="\t",
        quoting=hooks.csv.QUOTE_NONE,
    )
    tokens: list[str] = []
    for row in rows:
        text = str(row.get("text", "")).strip()
        try:
            confidence = float(row.get("conf", "-1"))
        except (TypeError, ValueError):
            continue
        if text and confidence >= 0:
            tokens.append(text)
    raw_text = "".join(tokens)
    normalized = hooks._normalize_name(raw_text)
    if normalized is not None:
        return normalized, raw_text, "localized_tesseract_alias_v1"
    return rapid_fallback(raw_text)
