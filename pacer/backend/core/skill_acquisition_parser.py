"""Offline parser for Uma Musume skill-acquisition screenshots.

The parser is deliberately conservative.  UI geometry and numeric fields are
read locally, while uncertain text remains low-confidence or unknown for human
review.  This module never performs device interaction or purchases.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import shutil
import sys
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import cv2
import numpy as np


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
    return import_module(f"{root}.skill_acquisition_parser_parts")


_parts = _load_parts()
_facade = _parts.ModuleHooks(globals())


SCHEMA_VERSION = "uma.skill_acquisition_manifest.v1"
REFERENCE_WIDTH = 720
REFERENCE_HEIGHT = 1280
LIST_VIEWPORT = (30, 468, 690, 1029)
ROW_STRIDE = 185
ROW_HEIGHT = 165
MIN_USABLE_ROW_HEIGHT = 75

SUPPORTED_OCR_BACKENDS = frozenset({"none", "tesseract", "rapidocr", "auto"})

_RAPIDOCR_ENGINE: Any | None = None


class SkillAcquisitionOcrRuntimeError(RuntimeError):
    """Raised when the local OCR runtime cannot satisfy OCR requirements."""


@dataclass(frozen=True)
class TesseractRuntime:
    executable: Path
    tessdata_dir: Path
    available_languages: frozenset[str]


_TESSERACT_RUNTIME_HEALTH: dict[str, bool] = {}


def _probe_tesseract_binary(path: Path) -> bool:
    key = str(path)
    cached = _TESSERACT_RUNTIME_HEALTH.get(key)
    if cached is not None:
        return cached
    ok = False
    if path.is_file() and path.stat().st_size > 4096:
        try:
            import subprocess
            flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            res = subprocess.run([str(path), "--version"], capture_output=True, timeout=5, creationflags=flags)
            ok = res.returncode == 0
        except Exception:
            ok = False
    _TESSERACT_RUNTIME_HEALTH[key] = ok
    return ok


def _tessdata_candidates(executable: Path) -> list[Path]:
    candidates: list[Path] = [
        executable.parent / "tessdata",
        executable.parents[1] / "share" / "tessdata",
        executable.parents[2] / "share" / "tessdata",
    ]
    local_bundled = Path(__file__).resolve().parents[2] / "ocr" / "tessdata"
    if local_bundled.is_dir():
        candidates.append(local_bundled)
    configured = os.environ.get("TESSDATA_PREFIX")
    if configured:
        prefix = Path(configured)
        candidates.extend((prefix, prefix / "tessdata"))
    candidates.append(Path(sys.prefix) / "share" / "tessdata")
    return list(dict.fromkeys(candidate.resolve() for candidate in candidates))


def _trained_languages(directory: Path) -> frozenset[str]:
    return frozenset(path.stem for path in directory.glob("*.traineddata"))


def resolve_tesseract_runtime(
    *,
    tessdata_dir: str | Path | None = None,
) -> TesseractRuntime:
    """Choose an installed, non-APK tessdata directory for offline OCR."""

    # The native host configures portable_root after Python startup, so
    # sitecustomize cannot add the bundled OCR to this process's PATH.
    exe_candidates: list[Path] = []
    portable_text = os.environ.get("UMA_CUT_PORTABLE_ROOT")
    if portable_text:
        portable = Path(portable_text).resolve()
        if portable.name.casefold() == "backend":
            portable = portable.parent
        bundled = portable / "ocr" / "tesseract.exe"
        if bundled.is_file():
            exe_candidates.append(bundled)
    sibling_bundled = Path(__file__).resolve().parents[2] / "ocr" / "tesseract.exe"
    if sibling_bundled.is_file():
        exe_candidates.append(sibling_bundled)
    which_hit = shutil.which("tesseract")
    if which_hit:
        exe_candidates.append(Path(which_hit))
    if sys.platform == "win32":
        installed = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Tesseract-OCR" / "tesseract.exe"
        if installed.is_file():
            exe_candidates.append(installed)
    dedup_exes: list[Path] = []
    seen_exes: set[Path] = set()
    for cand in exe_candidates:
        resolved_cand = cand.resolve()
        if resolved_cand not in seen_exes and resolved_cand.is_file():
            seen_exes.add(resolved_cand)
            dedup_exes.append(resolved_cand)
    if not dedup_exes:
        raise SkillAcquisitionOcrRuntimeError("tesseract_executable_missing")
    executable = next((c for c in dedup_exes if _probe_tesseract_binary(c)), dedup_exes[0])
    candidates = [Path(tessdata_dir).resolve()] if tessdata_dir is not None else _tessdata_candidates(executable)
    if tessdata_dir is not None and not candidates[0].is_dir():
        raise SkillAcquisitionOcrRuntimeError(
            f"tessdata_directory_missing:{candidates[0]}"
        )
    eng_fallback: TesseractRuntime | None = None
    for candidate in candidates:
        if not candidate.is_dir():
            continue
        languages = _trained_languages(candidate)
        if {"eng", "chi_sim"} <= languages:
            return TesseractRuntime(executable, candidate, languages)
        if "eng" in languages and eng_fallback is None:
            eng_fallback = TesseractRuntime(executable, candidate, languages)
    if eng_fallback is not None:
        return eng_fallback
    rendered = ";".join(str(candidate) for candidate in candidates)
    raise SkillAcquisitionOcrRuntimeError(f"tessdata_eng_missing:{rendered}")


def _read_image(path: Path) -> np.ndarray:
    return _parts.rows._read_image(_facade, path)


def _normalize_image(image: np.ndarray) -> tuple[np.ndarray, tuple[float, float]]:
    return _parts.rows._normalize_image(_facade, image)


def _contiguous_true_segments(mask: np.ndarray, min_length: int) -> list[tuple[int, int]]:
    return _parts.rows._contiguous_true_segments(mask, min_length)


def detect_skill_row_boxes(image: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Detect usable row cards in a normalized skill page.

    The current UI uses a stable 165 px card and 20 px gap.  We anchor the
    sequence on the first clean horizontal gap, which also handles a clipped
    row at the top after scrolling.
    """
    return _parts.rows.detect_skill_row_boxes(_facade, image)


def _detect_skill_row_layout(image: np.ndarray) -> dict[str, Any]:
    return _parts.rows._detect_skill_row_layout(_facade, image)


def _tesseract_module(runtime: TesseractRuntime):
    return _parts.ocr._tesseract_module(runtime)


def rapidocr_available() -> bool:
    """Return whether the RapidOCR package can be imported."""
    return _parts.ocr.rapidocr_available()


def resolve_ocr_backend(requested: str) -> tuple[str, bool]:
    """Resolve a requested backend to the effective backend to use.

    ``auto`` prefers RapidOCR for Chinese name/description reading and falls
    back to Tesseract when the package is not installed.  Numeric fields still
    use the Tesseract runtime regardless of the chosen name backend.
    """
    return _parts.ocr.resolve_ocr_backend(_facade, requested)


def _rapidocr_engine():
    if _RAPIDOCR_ENGINE is not None:
        return _RAPIDOCR_ENGINE  # Explicit injected engine remains authoritative.
    try:
        from core.local_ocr_runtime import default_rapidocr_engine
        return default_rapidocr_engine()
    except ImportError as exc:
        raise SkillAcquisitionOcrRuntimeError("rapidocr_module_missing") from exc
    except Exception as exc:
        raise SkillAcquisitionOcrRuntimeError(f"rapidocr_engine_init_failed:{exc}") from exc


def _rapidocr_ocr_data(
    image: np.ndarray,
    *,
    upscale: int = 2,
) -> list[dict[str, Any]]:
    return _parts.ocr._rapidocr_ocr_data(_facade, image, upscale=upscale)


def _rapidocr_box_center(box: Any) -> tuple[float, float]:
    return _parts.ocr._rapidocr_box_center(box)


def _rapidocr_join_text(
    items: list[dict[str, Any]],
    *,
    min_confidence: float = 0.5,
    multi_line: bool = False,
) -> tuple[str, float]:
    return _parts.ocr._rapidocr_join_text(
        _facade, items, min_confidence=min_confidence, multi_line=multi_line,
    )


def _read_name_rapidocr(crop: np.ndarray) -> dict[str, Any]:
    return _parts.ocr._read_name_rapidocr(_facade, crop)


def _read_description_rapidocr(crop: np.ndarray) -> dict[str, Any]:
    return _parts.ocr._read_description_rapidocr(_facade, crop)


def _ocr_data(
    image: np.ndarray,
    *,
    lang: str = "chi_sim+eng",
    psm: int = 7,
    whitelist: str | None = None,
    runtime: TesseractRuntime | None = None,
) -> tuple[str, float]:
    return _parts.ocr._ocr_data(_facade, image, lang=lang, psm=psm, whitelist=whitelist, runtime=runtime)


def _prepare_text_variants(crop: np.ndarray) -> list[tuple[str, np.ndarray]]:
    return _parts.ocr._prepare_text_variants(_facade, crop)


def _normalize_ocr_text(text: str) -> str:
    return _parts.ocr._normalize_ocr_text(_facade, text)


def _read_name(
    crop: np.ndarray, backend: str, runtime: TesseractRuntime | None = None
) -> dict[str, Any]:
    return _parts.ocr._read_name(_facade, crop, backend, runtime)


def _read_description(
    crop: np.ndarray, backend: str, runtime: TesseractRuntime | None = None
) -> dict[str, Any]:
    return _parts.ocr._read_description(_facade, crop, backend, runtime)


def _read_numeric_tokens(
    crop: np.ndarray,
    psm: int = 6,
    runtime: TesseractRuntime | None = None,
) -> list[int]:
    return _parts.ocr._read_numeric_tokens(_facade, crop, psm, runtime)


def read_current_skill_points(
    image: np.ndarray, *, runtime: TesseractRuntime | None = None
) -> int | None:
    return _parts.page_fields.read_current_skill_points(_facade, image, runtime=runtime)


def inspect_skill_acquisition_page(
    image: np.ndarray, *, runtime: TesseractRuntime | None = None
) -> dict[str, Any]:
    """Return structural evidence that a frame is the skill acquisition page."""
    return _parts.page_fields.inspect_skill_acquisition_page(_facade, image, runtime=runtime)


def _read_cost(
    row: np.ndarray,
    *,
    top_partial: bool = False,
    runtime: TesseractRuntime | None = None,
) -> int | None:
    return _parts.page_fields._read_cost(_facade, row, top_partial=top_partial, runtime=runtime)


def parse_hint_ocr_text(raw_text: str) -> tuple[int | None, int | None]:
    """Parse hint level and discount independently from OCR text."""
    return _parts.page_fields.parse_hint_ocr_text(_facade, raw_text)


def _read_hint(
    row: np.ndarray, *, runtime: TesseractRuntime | None = None
) -> tuple[int | None, int | None, str]:
    return _parts.page_fields._read_hint(_facade, row, runtime=runtime)


def _green_ratio(roi: np.ndarray) -> float:
    return _parts.rows._green_ratio(_facade, roi)


def _pink_ratio(roi: np.ndarray) -> float:
    return _parts.rows._pink_ratio(_facade, roi)


def _row_frame(row: np.ndarray, acquired: bool) -> tuple[str, str]:
    return _parts.rows._row_frame(_facade, row, acquired)


def _perceptual_fingerprint(image: np.ndarray) -> str:
    return _parts.rows._perceptual_fingerprint(_facade, image)


def _scaled_bbox(
    bbox: tuple[int, int, int, int], scale: tuple[float, float]
) -> list[int]:
    return _parts.rows._scaled_bbox(bbox, scale)


def _parse_row(
    normalized: np.ndarray,
    bbox: tuple[int, int, int, int],
    *,
    source_page: Path,
    page_index: int,
    row_index: int,
    source_scale: tuple[float, float],
    output_dir: Path | None,
    ocr_backend: str,
    runtime: TesseractRuntime | None,
) -> dict[str, Any]:
    return _parts.rows._parse_row(
        _facade, normalized, bbox, source_page=source_page, page_index=page_index, row_index=row_index,
        source_scale=source_scale, output_dir=output_dir, ocr_backend=ocr_backend, runtime=runtime,
    )


def _dedupe_key(entry: dict[str, Any]) -> tuple[str, str]:
    return _parts.manifest._dedupe_key(_facade, entry)


def deduplicate_skill_entries(entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge duplicate rows while retaining every source evidence item."""
    return _parts.manifest.deduplicate_skill_entries(_facade, entries)


def _has_current_run_multi_evidence_binding(
    skill: dict[str, Any], resolution: Any
) -> bool:
    return _parts.planner._has_current_run_multi_evidence_binding(skill, resolution)


def build_skill_planner_observation(
    manifest: dict[str, Any],
    *,
    name_to_skill_id: dict[str, str],
    min_confidence: float = 0.75,
) -> dict[str, Any]:
    """Convert reviewed recognition output into planner-safe observations.

    Exact, externally supplied name mappings are mandatory.  This adapter does
    not fuzzy-match OCR text and never creates a purchase request.
    """
    return _parts.planner.build_skill_planner_observation(
        _facade, manifest, name_to_skill_id=name_to_skill_id, min_confidence=min_confidence,
    )


def _write_review_pack(manifest: dict[str, Any], output_dir: Path) -> None:
    return _parts.manifest._write_review_pack(_facade, manifest, output_dir)


def parse_skill_acquisition_pages(
    page_paths: Iterable[str | Path],
    *,
    output_dir: str | Path | None = None,
    ocr_backend: str = "auto",
    assume_continuous_scroll: bool = False,
    tessdata_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Parse and deduplicate one or more skill-acquisition screenshots."""
    return _parts.manifest.parse_skill_acquisition_pages(
        _facade, page_paths, output_dir=output_dir, ocr_backend=ocr_backend,
        assume_continuous_scroll=assume_continuous_scroll, tessdata_dir=tessdata_dir,
    )


__all__ = [
    "LIST_VIEWPORT",
    "SCHEMA_VERSION",
    "SUPPORTED_OCR_BACKENDS",
    "SkillAcquisitionOcrRuntimeError",
    "TesseractRuntime",
    "build_skill_planner_observation",
    "deduplicate_skill_entries",
    "detect_skill_row_boxes",
    "inspect_skill_acquisition_page",
    "parse_hint_ocr_text",
    "parse_skill_acquisition_pages",
    "rapidocr_available",
    "read_current_skill_points",
    "resolve_ocr_backend",
    "resolve_tesseract_runtime",
]
