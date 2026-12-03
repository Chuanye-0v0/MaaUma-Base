from __future__ import annotations

import hashlib
import json
import copy
import math
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from core import numeric_ocr_crosscheck as numeric_crosscheck


def _load_parts():
    """Load sibling helpers even when a filename loader has selected a different core."""
    from importlib import import_module
    from pathlib import Path
    import sys
    from types import ModuleType

    directory = Path(__file__).resolve().parent
    root = __package__ or "core"
    if directory not in map(Path, getattr(sys.modules.get(root), "__path__", ())):
        root = f"_pacer_split_core_{hash(directory):x}"
        package = ModuleType(root)
        package.__path__ = [str(directory)]
        sys.modules.setdefault(root, package)
    return import_module(f"{root}.main_menu_state_parts")


_parts = _load_parts()
_facade = _parts.ModuleHooks(globals())


CANONICAL_SIZE = (720, 1280)
SUPPORTED_SIZES = {CANONICAL_SIZE, (1440, 2560)}
HIGH_CONFIDENCE = 0.8
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
G_RANK_TEMPLATE_SIZE = (16, 16)
G_RANK_TEMPLATE_HEX = (
    "00000000000007181ffc307660434367"
    "8ffe8dfc98fcbbf8fe18fff8fff8fff8"
)
G_RANK_TEMPLATE_SOURCE_SHA256 = (
    "40bda623f0c1907ae32dade81ae99f6a5ad0d0ac008caecaedc851ba020a44b9"
)

FIELD_NAMES = (
    "screen",
    "remaining_turns",
    "target_text",
    "speed",
    "stamina",
    "power",
    "guts",
    "wisdom",
    "skill_pt",
    "vitality",
    "mood",
    "fragments",
)

NUMERIC_FIELDS = (
    "remaining_turns",
    "speed",
    "stamina",
    "power",
    "guts",
    "wisdom",
    "skill_pt",
)


def _score(value: Any) -> float | None:
    return _parts.confidence._score(_facade, value)


def secondary_number_accepted(second: Any, *, minimum: int = 0, maximum: int | None = None) -> bool:
    return _parts.confidence.secondary_number_accepted(_facade, second, minimum=minimum, maximum=maximum)


def field_confidence_accepted(field: Any, *, primary_threshold: float = HIGH_CONFIDENCE) -> bool:
    """Keep primary thresholds; validate the explicit secondary numeric evidence.

    A source label or an accepted boolean alone cannot lower a threshold. The
    independent result, actual score, bounds and rejected primary must agree.
    """
    return _parts.confidence.field_confidence_accepted(
        _facade, field, primary_threshold=primary_threshold,
    )


def numeric_field_accepted(field: Any, *, primary_threshold: float = HIGH_CONFIDENCE) -> bool:
    return _parts.confidence.numeric_field_accepted(_facade, field, primary_threshold=primary_threshold)


def _numeric_archive(site: str, decision: str, **payload: Any) -> None:
    try:
        numeric_crosscheck.archive(site, decision=decision, **payload)
    except Exception:
        pass


def supplement_numeric_field(
    field: str, image: np.ndarray, primary: dict[str, Any], *,
    numeric_reader: Any = None, site: str = "main_menu_state",
    source_frame_sha256: str | None = None, primary_threshold: float = HIGH_CONFIDENCE,
) -> dict[str, Any]:
    """Read only this confirmed page's fixed numeric slot, after primary abstention."""
    return _parts.confidence.supplement_numeric_field(
        _facade, field, image, primary, numeric_reader=numeric_reader, site=site,
        source_frame_sha256=source_frame_sha256, primary_threshold=primary_threshold,
    )

REQUIRED_FOR_DECISION = ("screen", "remaining_turns", "vitality")
OPTIONAL_DECISION_FIELDS = ("speed", "stamina", "power", "guts", "wisdom", "skill_pt")
REQUIRED_FOR_NUMERIC_STATE = REQUIRED_FOR_DECISION + OPTIONAL_DECISION_FIELDS

VITALITY_ROI = (229, 149, 505, 174)


@dataclass(frozen=True)
class ImageTemplate:
    label: Any
    path: str
    image: np.ndarray
    min_prior_improvement: float = 0.0


def analyze_main_menu_navigation(png_bytes: bytes, *, numeric_reader: Any = None) -> dict[str, Any]:
    """Current L'Arc entry fields; never a full strategy state/context.

    Keep every original required numeric field and numeric-complete shortcut.
    Target text and mood are not consulted by the entry-navigation check; their
    full strategy observations still come from the ordinary outer provider.
    """
    source_sha = hashlib.sha256(png_bytes).hexdigest()
    result = _new_result(source_sha)
    result['fields'].pop('fragments')
    image = _decode_png(png_bytes)
    if image is None:
        result['errors'].append('decode_failed')
        return result
    height, width = image.shape[:2]
    result['source']['size'] = [width, height]
    canonical = _normalize_main_menu_image(image)
    if canonical is None:
        result['normalization']['mode'] = 'unsupported'
        result['errors'].append('unsupported_layout')
        return result
    from core.auto_trainer.transition_wait import connecting_overlay_visible
    if connecting_overlay_visible(canonical):
        result['warnings'].append('connecting_overlay')
        return result
    result['canonical_size'] = list(CANONICAL_SIZE)
    result['normalization'] = _normalization_evidence(width, height)
    result['fields']['remaining_turns'] = _analyze_numeric_field('remaining_turns', canonical, scenario='larc')
    result['fields']['screen'] = _detect_main_menu(canonical, scenario='larc')
    if result['fields']['screen']['abstained']:
        result['warnings'].append('main_menu_anchor_missing')
        return result
    for name in NUMERIC_FIELDS:
        if name != 'remaining_turns':
            result['fields'][name] = _analyze_numeric_field(name, canonical, scenario='larc')
    for name in NUMERIC_FIELDS:
        result['fields'][name] = supplement_numeric_field(name, canonical,
            result['fields'][name], numeric_reader=numeric_reader, source_frame_sha256=source_sha)
    result['fields']['vitality'] = _analyze_vitality(canonical)
    _set_training_readiness(result, allow_partial=True)
    return result


def analyze_main_menu_state(png_bytes: bytes, *, scenario: str | None = "grand_masters", numeric_reader: Any = None) -> dict[str, Any]:
    source_sha = hashlib.sha256(png_bytes).hexdigest()
    result = _new_result(source_sha)
    if scenario != "grand_masters":
        result["fields"].pop("fragments")
    image = _decode_png(png_bytes)
    if image is None:
        result["errors"].append("decode_failed")
        return result

    height, width = image.shape[:2]
    result["source"]["size"] = [width, height]
    canonical = _normalize_main_menu_image(image)
    if canonical is None:
        result["normalization"]["mode"] = "unsupported"
        result["errors"].append("unsupported_layout")
        return result
    if scenario == "larc":
        from core.auto_trainer.transition_wait import connecting_overlay_visible
        if connecting_overlay_visible(canonical):
            result["warnings"].append("connecting_overlay")
            return result
    result["canonical_size"] = list(CANONICAL_SIZE)
    result["normalization"] = _normalization_evidence(width, height)

    result["fields"]["target_text"] = _analyze_target_text(canonical)
    result["fields"]["remaining_turns"] = _analyze_numeric_field(
        "remaining_turns", canonical, scenario=scenario
    )
    screen = _detect_main_menu(canonical, scenario=scenario)
    result["fields"]["screen"] = screen
    if screen["abstained"]:
        result["warnings"].append("main_menu_anchor_missing")
        _numeric_archive("main_menu_state", "page_unconfirmed", reason="main_menu_anchor_missing", source_frame_sha256=source_sha)
        return result

    for field in NUMERIC_FIELDS:
        if field == "remaining_turns":
            continue
        result["fields"][field] = _analyze_numeric_field(field, canonical, scenario=scenario)
    for field in NUMERIC_FIELDS:
        result["fields"][field] = supplement_numeric_field(field, canonical,
            result["fields"][field], numeric_reader=numeric_reader, source_frame_sha256=source_sha)
    result["fields"]["vitality"] = _analyze_vitality(canonical)
    result["fields"]["mood"] = _classify_local_template("mood", canonical)
    if scenario == "grand_masters":
        result["fields"]["fragments"] = _analyze_fragments(canonical)
    _set_training_readiness(result, allow_partial=scenario == "larc")
    return result


class MainMenuTurnTracker:
    def __init__(self, confidence_threshold: float = HIGH_CONFIDENCE) -> None:
        self.confidence_threshold = confidence_threshold
        self._last_sha: str | None = None
        self._last_remaining: int | None = None
        self._last_remaining_confident = False

    def observe(self, observation: dict[str, Any]) -> dict[str, Any]:
        source_sha = observation.get("source", {}).get("sha256")
        remaining = observation.get("fields", {}).get("remaining_turns", {})
        value = remaining.get("value")
        confidence = float(remaining.get("confidence") or 0.0)
        abstained = bool(remaining.get("abstained", True))
        current_confident = (
            not abstained
            and isinstance(value, int)
            and numeric_field_accepted(remaining, primary_threshold=self.confidence_threshold)
        )

        if self._last_sha is None:
            status = "unknown"
        elif source_sha == self._last_sha:
            status = "duplicate"
        elif not current_confident or not self._last_remaining_confident:
            status = "unknown"
        elif value == self._last_remaining:
            status = "same_turn"
        else:
            status = "new_turn_candidate"

        if source_sha:
            self._last_sha = source_sha
        if current_confident:
            self._last_remaining = value
            self._last_remaining_confident = True

        return {
            "status": status,
            "source_sha256": source_sha,
            "remaining_turns": value if current_confident else None,
            "remaining_confidence": confidence,
        }


def _new_result(source_sha: str) -> dict[str, Any]:
    return {
        "version": 2,
        "source": {"sha256": source_sha, "size": None},
        "canonical_size": None,
        "normalization": {"native": False, "mode": "unavailable", "scale": None},
        "fields": {name: _abstained_field() for name in FIELD_NAMES},
        "valid_for_training": False,
        "numeric_state_complete": False,
        "warnings": [],
        "errors": [],
    }


def _abstained_field(evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "value": None,
        "confidence": 0.0,
        "abstained": True,
        "evidence": evidence or {},
    }


def _field(value: Any, confidence: float, evidence: dict[str, Any]) -> dict[str, Any]:
    return {
        "value": value,
        "confidence": round(float(confidence), 4),
        "abstained": False,
        "evidence": evidence,
    }


def _decode_png(png_bytes: bytes) -> np.ndarray | None:
    if not png_bytes.startswith(PNG_SIGNATURE):
        return None
    data = np.frombuffer(png_bytes, dtype=np.uint8)
    return cv2.imdecode(data, cv2.IMREAD_COLOR)


def _to_canonical(image: np.ndarray, width: int, height: int) -> np.ndarray:
    if (width, height) == CANONICAL_SIZE:
        return image
    return cv2.resize(image, CANONICAL_SIZE, interpolation=cv2.INTER_AREA)


def _normalize_main_menu_image(image: np.ndarray | None) -> np.ndarray | None:
    if image is None:
        return None
    height, width = image.shape[:2]
    if width * CANONICAL_SIZE[1] != height * CANONICAL_SIZE[0]:
        return None
    return _to_canonical(image, width, height)


def _normalization_evidence(width: int, height: int) -> dict[str, Any]:
    scale = [round(width / CANONICAL_SIZE[0], 4), round(height / CANONICAL_SIZE[1], 4)]
    if (width, height) == CANONICAL_SIZE:
        return {"native": True, "mode": "native", "scale": scale}
    return {
        "native": False,
        "mode": "controlled_downscale" if (width, height) in SUPPORTED_SIZES else "aspect_ratio_fallback",
        "scale": scale,
        "interpolation": "INTER_AREA",
    }


def _detect_main_menu(
    image: np.ndarray, *, scenario: str | None = "grand_masters",
) -> dict[str, Any]:
    return _parts.visual_fields._detect_main_menu(_facade, image, scenario=scenario)


def _analyze_numeric_field(
    field: str, image: np.ndarray, *, scenario: str | None = "grand_masters",
) -> dict[str, Any]:
    return _parts.numeric._analyze_numeric_field(_facade, field, image, scenario=scenario)


def _four_digit_low_margin_value(
    glyphs: list[dict[str, Any]],
    *,
    config: dict[str, Any],
    thresholds: dict[str, Any],
) -> tuple[int, float] | None:
    """Best-effort four-digit value when trailing glyphs have real shapes but
    weak template margins.

    This is deliberately narrower than ordinary glyph acceptance:
    - only four-digit stats recovered through the left-extension path;
    - the two leading glyphs must already be reliable (usually 1 and 0);
    - both trailing glyphs must have a recognisable shape (low best score,
      adequate coverage) so occlusion/damage still abstains;
    - the field range must bound the result to a four-digit interval.
    """
    return _parts.numeric._four_digit_low_margin_value(glyphs, config=config, thresholds=thresholds)


def _two_digit_g_rank_evidence(
    image: np.ndarray,
    numeric_roi: tuple[int, int, int, int],
) -> dict[str, Any]:
    return _parts.numeric._two_digit_g_rank_evidence(_facade, image, numeric_roi)


def _digit_mask(crop: np.ndarray, style: str) -> np.ndarray:
    return _parts.glyphs._digit_mask(_facade, crop, style)


def _segment_glyphs(
    mask: np.ndarray, style: str, *, split_touching_gold: bool = False,
) -> list[dict[str, Any]]:
    return _parts.glyphs._segment_glyphs(_facade, mask, style, split_touching_gold=split_touching_gold)


def _split_touching_gold_stat(components: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return _parts.glyphs._split_touching_gold_stat(_facade, components)


def _normalize_binary_glyph(mask: np.ndarray, size: tuple[int, int]) -> np.ndarray:
    return _parts.glyphs._normalize_binary_glyph(_facade, mask, size)


def _rank_glyph_digits(
    query: np.ndarray, templates: list[ImageTemplate]
) -> list[dict[str, Any]]:
    return _parts.glyphs._rank_glyph_digits(_facade, query, templates)


def _recognition_confidence(
    best_score: float, margin: float, coverage: float, minimum_margin: float
) -> float:
    return _parts.glyphs._recognition_confidence(best_score, margin, coverage, minimum_margin)


def _analyze_target_text(image: np.ndarray) -> dict[str, Any]:
    return _parts.visual_fields._analyze_target_text(_facade, image)


def _target_text_mask(crop: np.ndarray) -> np.ndarray:
    return _parts.visual_fields._target_text_mask(_facade, crop)


def _analyze_fragments(image: np.ndarray) -> dict[str, Any]:
    return _parts.visual_fields._analyze_fragments(_facade, image)


def _classify_local_template(field: str, image: np.ndarray) -> dict[str, Any]:
    return _parts.visual_fields._classify_local_template(_facade, field, image)


def _analyze_vitality(image: np.ndarray) -> dict[str, Any]:
    return _parts.visual_fields._analyze_vitality(_facade, image)


def _is_valid_for_training(fields: dict[str, dict[str, Any]]) -> bool:
    if not all(field_confidence_accepted(fields.get(name)) for name in REQUIRED_FOR_DECISION):
        return False
    remaining = fields["remaining_turns"].get("value")
    vitality = fields["vitality"].get("value")
    percent = vitality.get("percent") if isinstance(vitality, dict) else None
    return (fields["screen"].get("value") == "main_menu"
            and type(remaining) is int and remaining >= 0
            and type(percent) in (int, float) and 0 <= percent <= 100)


def _numeric_fields_complete(fields):
    return _is_valid_for_training(fields) and all(
        field_confidence_accepted(fields.get(name))
        and type(fields[name].get("value")) is int and fields[name]["value"] >= 0
        for name in OPTIONAL_DECISION_FIELDS)


def _set_training_readiness(result, *, allow_partial):
    fields = result["fields"]
    numeric_complete = _numeric_fields_complete(fields)
    result["numeric_state_complete"] = numeric_complete
    result["valid_for_training"] = _is_valid_for_training(fields) if allow_partial else numeric_complete


def _crop(image: np.ndarray, roi: tuple[int, int, int, int] | list[int]) -> np.ndarray:
    return _parts.image_metrics._crop(image, roi)


def _red_ratio(crop: np.ndarray) -> float:
    return _parts.image_metrics._red_ratio(_facade, crop)


def _white_ratio(crop: np.ndarray) -> float:
    return _parts.image_metrics._white_ratio(_facade, crop)


def _blue_ratio(crop: np.ndarray) -> float:
    return _parts.image_metrics._blue_ratio(_facade, crop)


def _green_ratio(crop: np.ndarray) -> float:
    return _parts.image_metrics._green_ratio(_facade, crop)


def _saturated_ratio(crop: np.ndarray) -> float:
    return _parts.image_metrics._saturated_ratio(_facade, crop)


def _binary_metrics(left: np.ndarray, right: np.ndarray) -> tuple[float, float]:
    return _parts.image_metrics._binary_metrics(_facade, left, right)


def _normalized_absdiff(left: np.ndarray, right: np.ndarray) -> float:
    return _parts.image_metrics._normalized_absdiff(_facade, left, right)


@lru_cache(maxsize=1)
def _load_assets() -> tuple[dict[str, Any], dict[str, Any]]:
    root = Path(__file__).resolve().parents[1] / "assets" / "main_menu_state_templates"
    manifest = json.loads((root / "manifest.json").read_text(encoding="utf-8"))
    assets: dict[str, Any] = {
        "glyphs": {},
        "targets": [],
        "fragments": {},
        "local": {},
    }
    for style, entries in manifest["glyph_templates"].items():
        assets["glyphs"][style] = [
            _read_template(
                root,
                entry["path"],
                entry["digit"],
                cv2.IMREAD_GRAYSCALE,
                min_prior_improvement=float(entry.get("min_prior_improvement", 0.0)),
            )
            for entry in entries
        ]
    assets["targets"] = [
        _read_template(root, entry["path"], entry["value"], cv2.IMREAD_GRAYSCALE)
        for entry in manifest["target_templates"]
    ]
    for state, entries in manifest["fragment_templates"].items():
        assets["fragments"][state] = [
            _read_template(root, entry["path"], state, cv2.IMREAD_COLOR)
            for entry in entries
        ]
    for field, entries in manifest["templates"].items():
        assets["local"][field] = [
            _read_template(root, entry["path"], entry["value"], cv2.IMREAD_COLOR)
            for entry in entries
        ]
    return manifest, assets


def _read_template(
    root: Path,
    relative_path: str,
    label: Any,
    read_mode: int,
    *,
    min_prior_improvement: float = 0.0,
) -> ImageTemplate:
    image = cv2.imdecode(np.frombuffer((root / relative_path).read_bytes(), dtype=np.uint8), read_mode)
    if image is None:
        raise FileNotFoundError(root / relative_path)
    return ImageTemplate(
        label=label,
        path=relative_path,
        image=image,
        min_prior_improvement=min_prior_improvement,
    )
