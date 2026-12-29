"""Offline parser for Uma Musume skill-acquisition screenshots.

The parser is deliberately conservative.  UI geometry and numeric fields are
read locally, while uncertain text remains low-confidence or unknown for human
review.  This module never performs device interaction or purchases.
"""
from __future__ import annotations

if __package__ == "backend.core":
    from .skill_acquisition_parser_parts.worker_imports import load_worker_module

    load_worker_module(__name__, __file__)
else:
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
    from core.image_io import read_image, write_image
    from core.skill_ocr_performance import active_harvest_ocr, harvest_lock, tesseract_stdin
    from core.skill_scroll import MAX_SKILL_OVERLAP_SHIFT
    from core.skill_acquisition_parser_parts import fields as _fields, geometry as _geometry, manifest as _manifest, recognition as _recognition, rows as _rows
    from core.skill_acquisition_parser_parts.geometry import _contiguous_true_segments
    from core.skill_acquisition_parser_parts.recognition import (
        _is_top_discount_hint,
        _prepare_text_variants,
        _rapidocr_box_center,
    )
    from core.skill_acquisition_parser_parts.fields import parse_hint_ocr_text
    from core.skill_acquisition_parser_parts.rows import (
        _green_ratio,
        _perceptual_fingerprint,
        _pink_ratio,
        _row_frame,
        _scaled_bbox,
    )
    from core.skill_acquisition_parser_parts.manifest import (
        _dedupe_key,
        _has_current_run_multi_evidence_binding,
        _semantic_text,
        _write_review_pack,
    )
    from core.skill_acquisition_parser_parts.worker_imports import ModuleBindings as _ModuleBindings

    _parser = _ModuleBindings(globals())


    SCHEMA_VERSION = 'uma.skill_acquisition_manifest.v1'
    REFERENCE_WIDTH = 720
    REFERENCE_HEIGHT = 1280
    LIST_VIEWPORT = (30, 468, 690, 1029)
    ROW_STRIDE = 185
    ROW_HEIGHT = 165
    MIN_USABLE_ROW_HEIGHT = 75
    SUPPORTED_OCR_BACKENDS = frozenset({'none', 'tesseract', 'rapidocr', 'auto'})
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
                flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
                res = subprocess.run([str(path), '--version'], capture_output=True, timeout=5, creationflags=flags)
                ok = res.returncode == 0
            except Exception:
                ok = False
        _TESSERACT_RUNTIME_HEALTH[key] = ok
        return ok

    def _tessdata_candidates(executable: Path) -> list[Path]:
        candidates: list[Path] = [executable.parent / 'tessdata', executable.parents[1] / 'share' / 'tessdata', executable.parents[2] / 'share' / 'tessdata']
        for rel_up in (5, 2):
            if len(Path(__file__).resolve().parents) > rel_up:
                bundled_td = Path(__file__).resolve().parents[rel_up] / 'ocr' / 'tessdata'
                if bundled_td.is_dir():
                    candidates.append(bundled_td)
        configured = os.environ.get('TESSDATA_PREFIX')
        if configured:
            prefix = Path(configured)
            candidates.extend((prefix, prefix / 'tessdata'))
        candidates.append(Path(sys.prefix) / 'share' / 'tessdata')
        return list(dict.fromkeys((candidate.resolve() for candidate in candidates)))

    def _trained_languages(directory: Path) -> frozenset[str]:
        return frozenset((path.stem for path in directory.glob('*.traineddata')))

    def _tessdata_cli_path(directory: Path) -> str:
        """Return a Windows-safe Tesseract CLI path without mutating env vars."""
        text = str(directory.resolve()).replace('\\', '/')
        if os.name != 'nt' or ' ' not in text:
            return text
        import ctypes
        required = ctypes.windll.kernel32.GetShortPathNameW(text, None, 0)
        if required <= 0:
            raise SkillAcquisitionOcrRuntimeError('tessdata_short_path_unavailable')
        buffer = ctypes.create_unicode_buffer(required)
        if ctypes.windll.kernel32.GetShortPathNameW(text, buffer, required) <= 0:
            raise SkillAcquisitionOcrRuntimeError('tessdata_short_path_unavailable')
        return buffer.value.replace('\\', '/')

    def resolve_tesseract_runtime(*, tessdata_dir: str | Path | None=None) -> TesseractRuntime:
        """Choose an installed, non-APK tessdata directory for offline OCR."""
        exe_candidates: list[Path] = []
        which_hit = shutil.which('tesseract')
        if which_hit:
            exe_candidates.append(Path(which_hit))
        portable_text = os.environ.get('UMA_CUT_PORTABLE_ROOT')
        if portable_text:
            portable = Path(portable_text).resolve()
            if portable.name.casefold() == 'backend':
                portable = portable.parent
            if (portable / 'ocr' / 'tesseract.exe').is_file():
                exe_candidates.append(portable / 'ocr' / 'tesseract.exe')
        for rel_up in (5, 2):
            if len(Path(__file__).resolve().parents) > rel_up:
                bundled = Path(__file__).resolve().parents[rel_up] / 'ocr' / 'tesseract.exe'
                if bundled.is_file():
                    exe_candidates.append(bundled)
        if sys.platform == 'win32':
            installed = Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'Tesseract-OCR' / 'tesseract.exe'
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
            raise SkillAcquisitionOcrRuntimeError('tesseract_executable_missing')
        executable = next((c for c in dedup_exes if _probe_tesseract_binary(c)), dedup_exes[0])
        candidates = [Path(tessdata_dir).resolve()] if tessdata_dir is not None else _tessdata_candidates(executable)
        if tessdata_dir is not None and (not candidates[0].is_dir()):
            raise SkillAcquisitionOcrRuntimeError(f'tessdata_directory_missing:{candidates[0]}')
        eng_fallback: TesseractRuntime | None = None
        for candidate in candidates:
            if not candidate.is_dir():
                continue
            languages = _trained_languages(candidate)
            if {'eng', 'chi_sim'} <= languages:
                return TesseractRuntime(executable, candidate, languages)
            if 'eng' in languages and eng_fallback is None:
                eng_fallback = TesseractRuntime(executable, candidate, languages)
        if eng_fallback is not None:
            return eng_fallback
        rendered = ';'.join((str(candidate) for candidate in candidates))
        raise SkillAcquisitionOcrRuntimeError(f'tessdata_eng_missing:{rendered}')

    def _read_image(path: Path) -> np.ndarray:
        return _geometry._read_image(_parser, path)

    def _normalize_image(image: np.ndarray) -> tuple[np.ndarray, tuple[float, float]]:
        return _geometry._normalize_image(_parser, image)

    def detect_skill_row_boxes(image: np.ndarray) -> list[tuple[int, int, int, int]]:
        """Detect usable row cards in a normalized skill page.

        The current UI uses a stable 165 px card and 20 px gap.  We anchor the
        sequence on the first clean horizontal gap, which also handles a clipped
        row at the top after scrolling.
        """
        return _geometry.detect_skill_row_boxes(_parser, image)

    def _detect_skill_row_layout(image: np.ndarray) -> dict[str, Any]:
        return _geometry._detect_skill_row_layout(_parser, image)

    def _tesseract_module(runtime: TesseractRuntime):
        try:
            import pytesseract
        except ImportError:
            return None
        pytesseract.pytesseract.tesseract_cmd = str(runtime.executable)
        return pytesseract

    def rapidocr_available() -> bool:
        """Return whether the RapidOCR package can be imported."""
        try:
            import rapidocr_onnxruntime
        except ImportError:
            return False
        return True

    def resolve_ocr_backend(requested: str) -> tuple[str, bool]:
        """Resolve a requested backend to the effective backend to use.

        ``auto`` prefers RapidOCR when it is installed and falls back to
        Tesseract otherwise.  The selected backend reads both text and numbers.
        """
        if requested not in SUPPORTED_OCR_BACKENDS:
            raise ValueError(f'unsupported OCR backend: {requested}')
        if requested == 'none':
            return ('none', rapidocr_available())
        if requested == 'auto':
            return ('rapidocr' if rapidocr_available() else 'tesseract', rapidocr_available())
        return (requested, rapidocr_available())

    def _rapidocr_engine():
        global _RAPIDOCR_ENGINE
        harvest = active_harvest_ocr()
        if harvest is not None:
            with harvest_lock(harvest):
                if harvest['engine'] is None:
                    from rapidocr_onnxruntime import RapidOCR
                    harvest['engine'] = RapidOCR(det_limit_type='max', det_limit_side_len=960, intra_op_num_threads=2, inter_op_num_threads=1)
                return harvest['engine']
        if _RAPIDOCR_ENGINE is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
                from core.ocr_runtime import create_ocr
            except ImportError as exc:
                raise SkillAcquisitionOcrRuntimeError('rapidocr_module_missing') from exc
            try:
                _RAPIDOCR_ENGINE = create_ocr()
            except Exception as exc:
                raise SkillAcquisitionOcrRuntimeError(f'rapidocr_engine_init_failed:{exc}') from exc
        return _RAPIDOCR_ENGINE

    def _harvest_fixed_text_lines(image, engine, upscale, *, minimum=0.95):
        """Recognize ink-bounded lines in known field crops; uncertain cases fall back."""
        return _recognition._harvest_fixed_text_lines(_parser, image, engine, upscale, minimum=minimum)

    def _rapidocr_ocr_data(image: np.ndarray, *, upscale: int=2, force_detection: bool=False, full_resolution: bool=False) -> list[dict[str, Any]]:
        return _recognition._rapidocr_ocr_data(
            _parser, image, upscale=upscale, force_detection=force_detection,
            full_resolution=full_resolution,
        )

    def _rapidocr_join_text(items: list[dict[str, Any]], *, min_confidence: float=0.5, multi_line: bool=False) -> tuple[str, float]:
        return _recognition._rapidocr_join_text(_parser, items, min_confidence=min_confidence, multi_line=multi_line)

    def _rapidocr_numeric_tokens(crop: np.ndarray) -> list[int]:
        """Read a numeric field with RapidOCR and abstain on non-digit text."""
        return _recognition._rapidocr_numeric_tokens(_parser, crop)

    def _rapidocr_cost_tokens(crop: np.ndarray) -> list[int]:
        """Read the single price token while ignoring an adjacent hint label."""
        return _recognition._rapidocr_cost_tokens(_parser, crop)

    def _rapidocr_cost_evidence(crop: np.ndarray) -> tuple[int | None, str, float | None]:
        """Keep absent, weak, and conflicting RapidOCR prices distinct."""
        return _recognition._rapidocr_cost_evidence(_parser, crop)

    def _strip_evolution_badge_noise(text: str) -> str:
        cleaned = str(text or '')
        for _ in range(3):
            updated = re.sub(r'^(?:达成)?进化条件|^可进化|^考试加成|(?:达成)?进化条件$|可进化$|考试加成$', '', cleaned)
            if updated == cleaned:
                break
            cleaned = updated
        return cleaned

    def _read_name_rapidocr(crop: np.ndarray) -> dict[str, Any]:
        candidates: list[dict[str, Any]] = []
        saw_badge_noise = False
        exam_badge = False
        for upscale in (2, 3):
            items = _rapidocr_ocr_data(crop, upscale=upscale)
            text, confidence = _rapidocr_join_text(items)
            exam_badge |= "考试加成" in "".join(text.split())
            if exam_badge or any(badge in text for badge in ('进化条件', '达成进化条件', '可进化')):
                saw_badge_noise = True
            normalized = _strip_evolution_badge_noise(_normalize_ocr_text(text))
            if normalized:
                candidates.append({'variant': f'rapidocr_up{upscale}', 'text': normalized, 'confidence': round(min(1.0, confidence), 4)})
                if active_harvest_ocr() is not None and confidence >= 0.94 and not saw_badge_noise and len(normalized) >= 2 and re.search('[\\u3400-\\u9fff]', normalized):
                    break
        if (not candidates or saw_badge_noise) and (crop.shape[0] >= 24) and (crop.shape[1] > 48):
            # The exam label sits above the name. Keep the leading glyph when clearing it.
            left = 0 if exam_badge else 32
            badge_cleared = crop[min(10, crop.shape[0] // 4):min(48, crop.shape[0]), left:]
            if badge_cleared.size:
                for upscale in (2, 3):
                    text, confidence = _rapidocr_join_text(_rapidocr_ocr_data(badge_cleared, upscale=upscale))
                    normalized = _strip_evolution_badge_noise(_normalize_ocr_text(text))
                    if normalized:
                        candidates.append({'variant': f'rapidocr_badge_cleared_up{upscale}', 'text': normalized, 'confidence': round(min(1.0, confidence), 4)})
        full_width_conf = max((item['confidence'] for item in candidates if not item['variant'].startswith('rapidocr_badge_cleared_')), default=0.0)
        needs_inset = (max((item['confidence'] for item in candidates)) < 0.9) if saw_badge_noise else (full_width_conf < 0.9)
        if candidates and needs_inset and (crop.shape[0] >= 40):
            for upscale in (2, 3):
                text, confidence = _rapidocr_join_text(_rapidocr_ocr_data(crop[6:40], upscale=upscale))
                normalized = _strip_evolution_badge_noise(_normalize_ocr_text(text))
                if normalized:
                    candidates.append({'variant': f'rapidocr_name_inset_up{upscale}', 'text': normalized, 'confidence': round(min(1.0, confidence), 4)})
            inset = crop[6:46]
            hsv = cv2.cvtColor(inset, cv2.COLOR_BGR2HSV)
            ink = ((hsv[:, :, 0] >= 5) & (hsv[:, :, 0] <= 30) & (hsv[:, :, 1] > 70) & (hsv[:, :, 2] < 210)).astype(np.uint8)
            stats = cv2.connectedComponentsWithStats(ink)[2][1:]
            glyphs = [box for box in stats if box[3] >= 10 and box[4] >= 30]
            if len(glyphs) >= 2:
                right = min(inset.shape[1], max((int(box[0] + box[2]) for box in glyphs)) + 4)
                if right < inset.shape[1] - 20:
                    for upscale in (2, 3):
                        text, confidence = _rapidocr_join_text(_rapidocr_ocr_data(inset[:, :right], upscale=upscale, force_detection=True, full_resolution=True))
                        normalized = _strip_evolution_badge_noise(_normalize_ocr_text(text))
                        if normalized:
                            candidates.append(dict(variant=f'rapidocr_name_glyphs_up{upscale}', text=normalized, confidence=round(min(1.0, confidence), 4)))
        if not candidates:
            return {'text': None, 'confidence': 0.0, 'accepted': False, 'candidates': []}
        groups = Counter((item['text'] for item in candidates))
        candidates.sort(key=lambda item: (groups[item['text']], item['confidence'], len(item['text'])), reverse=True)
        best = candidates[0]
        support_count = groups[best['text']]
        consensus = support_count / len(candidates)
        confidence = best['confidence'] * (0.65 + 0.35 * consensus)
        contains_cjk = bool(re.search('[\\u3400-\\u9fff]', best['text']))
        latin_length = len(re.sub('[^0-9A-Za-z]', '', best['text']))
        accepted = support_count >= 2 and (contains_cjk or latin_length >= 5) or (best['confidence'] >= 0.9 and contains_cjk and (len(best['text']) >= 2)) or (best['confidence'] >= 0.9 and latin_length >= 5)
        return {'text': best['text'] if accepted else None, 'confidence': round(min(1.0, confidence), 4), 'accepted': accepted, 'candidates': candidates}

    def _read_description_rapidocr(crop: np.ndarray) -> dict[str, Any]:
        return _recognition._read_description_rapidocr(_parser, crop)

    def _ocr_data(image: np.ndarray, *, lang: str='chi_sim+eng', psm: int=7, whitelist: str | None=None, runtime: TesseractRuntime | None=None) -> tuple[str, float]:
        return _recognition._ocr_data(_parser, image, lang=lang, psm=psm, whitelist=whitelist, runtime=runtime)

    def _normalize_ocr_text(text: str) -> str:
        compact = re.sub('\\s+', '', text).strip('|_-')
        stripped = re.sub('[\\u3007\\u25cb\\u25ce，,。．.!！?？:：;；<>（）()]+$', '', compact)
        return _strip_evolution_badge_noise(stripped)

    def _read_name(crop: np.ndarray, backend: str, runtime: TesseractRuntime | None=None) -> dict[str, Any]:
        return _recognition._read_name(_parser, crop, backend, runtime)

    def _read_description(crop: np.ndarray, backend: str, runtime: TesseractRuntime | None=None) -> dict[str, Any]:
        return _recognition._read_description(_parser, crop, backend, runtime)

    def _read_numeric_tokens(crop: np.ndarray, psm: int=6, runtime: TesseractRuntime | None=None, backend: str='tesseract') -> list[int]:
        return _recognition._read_numeric_tokens(_parser, crop, psm, runtime, backend)

    def read_current_skill_points(image: np.ndarray, *, runtime: TesseractRuntime | None=None, backend: str='tesseract') -> int | None:
        return _fields.read_current_skill_points(_parser, image, runtime=runtime, backend=backend)

    def inspect_skill_acquisition_page(image: np.ndarray, *, runtime: TesseractRuntime | None=None) -> dict[str, Any]:
        """Return structural evidence that a frame is the skill acquisition page."""
        return _fields.inspect_skill_acquisition_page(_parser, image, runtime=runtime)

    def _read_cost(row: np.ndarray, *, top_partial: bool=False, runtime: TesseractRuntime | None=None, backend: str='tesseract') -> int | None:
        return _fields._read_cost(_parser, row, top_partial=top_partial, runtime=runtime, backend=backend)

    def _read_tesseract_cost_evidence(crop: np.ndarray, runtime: TesseractRuntime | None) -> tuple[int | None, float | None, str]:
        return _fields._read_tesseract_cost_evidence(_parser, crop, runtime)

    def _read_cost_evidence(row: np.ndarray, *, top_partial: bool=False, runtime: TesseractRuntime | None=None, backend: str='tesseract') -> dict[str, int | float | str | None]:
        return _fields._read_cost_evidence(_parser, row, top_partial=top_partial, runtime=runtime, backend=backend)

    def _read_hint(row: np.ndarray, *, runtime: TesseractRuntime | None=None, backend: str='tesseract') -> tuple[int | None, int | None, str]:
        return _fields._read_hint(_parser, row, runtime=runtime, backend=backend)

    def _write_row_icon(row: np.ndarray, *, output_dir: Path | None, page_index: int, row_index: int) -> str | None:
        return _rows._write_row_icon(_parser, row, output_dir=output_dir, page_index=page_index, row_index=row_index)

    def _reuse_shifted_row_entry(
        normalized: np.ndarray,
        bbox: tuple[int, int, int, int],
        *,
        prev_normalized: np.ndarray | None,
        prev_entries_by_bbox: dict[tuple[int, int, int, int], dict[str, Any]] | None,
        shift: float | None,
        source_page: Path,
        page_index: int,
        row_index: int,
        source_scale: tuple[float, float],
        output_dir: Path | None,
    ) -> dict[str, Any] | None:
        return _rows._reuse_shifted_row_entry(
            _parser, normalized, bbox, prev_normalized=prev_normalized,
            prev_entries_by_bbox=prev_entries_by_bbox, shift=shift, source_page=source_page,
            page_index=page_index, row_index=row_index, source_scale=source_scale, output_dir=output_dir,
        )

    def _parse_row(normalized: np.ndarray, bbox: tuple[int, int, int, int], *, source_page: Path, page_index: int, row_index: int, source_scale: tuple[float, float], output_dir: Path | None, ocr_backend: str, runtime: TesseractRuntime | None) -> dict[str, Any]:
        return _rows._parse_row(
            _parser, normalized, bbox, source_page=source_page, page_index=page_index, row_index=row_index,
            source_scale=source_scale, output_dir=output_dir, ocr_backend=ocr_backend, runtime=runtime,
        )

    def _continuation_entries_match(previous_entry: dict[str, Any], current_entry: dict[str, Any]) -> bool:
        """Require explicit identity before joining two visible fragments."""
        return _manifest._continuation_entries_match(_parser, previous_entry, current_entry)

    def _entry_has_complete_row(entry: dict[str, Any]) -> bool:
        return _manifest._entry_has_complete_row(_parser, entry)

    def _entry_field_value(entry: dict[str, Any], field: str) -> Any:
        return _manifest._entry_field_value(_parser, entry, field)

    def _bottom_clip_followed_by_full_row(partial: dict[str, Any], complete: dict[str, Any]) -> bool:
        """Recognize a bottom-clipped row reobserved in full on the next page."""
        return _manifest._bottom_clip_followed_by_full_row(_parser, partial, complete)

    def _partial_agrees_with_complete(partial: dict[str, Any], complete: dict[str, Any]) -> bool:
        return _manifest._partial_agrees_with_complete(_parser, partial, complete)

    def _complete_entries_agree(entries: list[dict[str, Any]]) -> bool:
        return _manifest._complete_entries_agree(_parser, entries)

    def deduplicate_skill_entries(entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
        """Merge duplicate rows while retaining every source evidence item."""
        return _manifest.deduplicate_skill_entries(_parser, entries)

    def build_skill_planner_observation(manifest: dict[str, Any], *, name_to_skill_id: dict[str, str], min_confidence: float=0.75) -> dict[str, Any]:
        """Convert reviewed recognition output into planner-safe observations.

        Exact, externally supplied name mappings are mandatory.  This adapter does
        not fuzzy-match OCR text and never creates a purchase request.
        """
        return _manifest.build_skill_planner_observation(
            _parser, manifest, name_to_skill_id=name_to_skill_id, min_confidence=min_confidence,
        )

    def parse_single_skill_page(
        path: Path,
        *,
        page_index: int,
        output_dir: Path | None,
        ocr_backend: str,
        runtime: TesseractRuntime | None,
        prev_normalized: np.ndarray | None = None,
        prev_entry_by_bbox: dict[tuple[int, int, int, int], dict[str, Any]] | None = None,
        prev_shift: float | None = None,
        prev_pt_crop: np.ndarray | None = None,
        prev_points: int | None = None,
    ) -> dict[str, Any]:
        return _manifest.parse_single_skill_page(
            _parser, path, page_index=page_index, output_dir=output_dir, ocr_backend=ocr_backend,
            runtime=runtime, prev_normalized=prev_normalized, prev_entry_by_bbox=prev_entry_by_bbox,
            prev_shift=prev_shift, prev_pt_crop=prev_pt_crop, prev_points=prev_points,
        )

    def parse_skill_acquisition_pages(page_paths: Iterable[str | Path], *, output_dir: str | Path | None=None, ocr_backend: str='auto', assume_continuous_scroll: bool=False, tessdata_dir: str | Path | None=None, overlap_evidence: list[dict[str, Any]] | None=None) -> dict[str, Any]:
        """Parse and deduplicate one or more skill-acquisition screenshots."""
        return _manifest.parse_skill_acquisition_pages(
            _parser, page_paths, output_dir=output_dir, ocr_backend=ocr_backend,
            assume_continuous_scroll=assume_continuous_scroll, tessdata_dir=tessdata_dir,
            overlap_evidence=overlap_evidence,
        )

    __all__ = ['LIST_VIEWPORT', 'SCHEMA_VERSION', 'SUPPORTED_OCR_BACKENDS', 'SkillAcquisitionOcrRuntimeError', 'TesseractRuntime', 'build_skill_planner_observation', 'deduplicate_skill_entries', 'detect_skill_row_boxes', 'inspect_skill_acquisition_page', 'parse_hint_ocr_text', 'parse_skill_acquisition_pages', 'rapidocr_available', 'read_current_skill_points', 'resolve_ocr_backend', 'resolve_tesseract_runtime']
