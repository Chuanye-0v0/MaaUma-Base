"""Fail-closed numeric OCR normalization for offline shadow evaluation.

The live screen reader remains unchanged.  This module only turns numeric
engine text into a structured candidate and refuses ambiguous values.
"""

from __future__ import annotations

import os
import re
from collections import Counter
from dataclasses import dataclass
from time import perf_counter
from typing import Any, Iterable

import cv2
import numpy as np

from ._split_hooks import ModuleHooks as _ModuleHooks
from .numeric_ocr_shadow_parts import batch_predictions as _batch_predictions
from .numeric_ocr_shadow_parts import gain_pixels as _gain_pixels
from .numeric_ocr_shadow_parts import gain_consensus as _gain_consensus
from .numeric_ocr_shadow_parts import dynamic_batch as _dynamic_batch
from .numeric_ocr_shadow_parts import gain_reader as _gain_reader
from .numeric_ocr_shadow_parts import reports as _reports
from .numeric_ocr_shadow_parts import parsing as _parsing

# Resolve dependencies from this facade on every call, including during patched replays.
_hooks = _ModuleHooks(globals())


_PAIR_RE = re.compile(r"(?P<value>\d{1,6})\D{0,12}/\D{0,4}(?P<upper>\d{1,6})")
_OCR_BOUND_RE = re.compile(r"(?P<value>\d{1,6})\D{0,20}1(?P<upper>\d{4})")
_NUMBER_RE = re.compile(r"(?<!\d)\d{1,6}(?!\d)")
_PREPROCESS_VARIANTS = ("gray_up2", "contrast_up2", "binary_up2")
_SINGLE_GAIN_REVIEW_THRESHOLD = 60
_GAIN_CROSSCHECK_CONFLICT = "__gain_crosscheck_conflict__"

# Canonical 720x1280 main-menu value cells.  These are deliberately field
# crops: PP-OCRv5 sees six bounded strings, never one call per glyph and never
# the full anime frame.  The existing template reader remains authoritative.
_FIELD_ROIS: dict[str, tuple[int, int, int, int]] = {
    "speed": (74, 854, 134, 884),
    "stamina": (188, 854, 248, 884),
    "power": (300, 854, 360, 884),
    "guts": (413, 854, 473, 884),
    "wisdom": (526, 854, 586, 884),
    "skill_pt": (586, 862, 694, 892),
}
_FIELD_UPPER_BOUNDS = {
    "speed": 1200,
    "stamina": 1200,
    "power": 1200,
    "guts": 1200,
    "wisdom": 1200,
}

# Canonical 720x1280 training gain row.  Each crop is a column, not a glyph:
# OCR may return one or more ``+N`` components which are summed by the parser.
_GAIN_FIELD_ROIS: dict[str, tuple[int, int, int, int]] = {
    "speed": (10, 745, 140, 840),
    "stamina": (125, 745, 255, 840),
    "power": (240, 745, 370, 840),
    "guts": (350, 745, 485, 840),
    "wisdom": (465, 745, 585, 840),
    "skill_pt": (570, 745, 720, 840),
}
_GAIN_ROW_Y = ((740, 800), (795, 827))
_GAIN_PLUS_ROW_Y = ((740, 790), (790, 840))
_SKILL_GAIN_X = (585, 705)
_GAIN_STRATEGIES = ("fixed", "legacy", "dynamic")


@dataclass(frozen=True)
class GainRowEvidence:
    row_index: int
    occupancy: str
    status: str
    raw_text: str = ""
    value: int | None = None
    reason: str = ""


@dataclass(frozen=True)
class NumericCandidate:
    engine: str
    raw_text: str
    value: int | None
    upper_bound: int | None
    reason: str = ""
    alternatives: tuple[int, ...] = ()
    rows: tuple[GainRowEvidence, ...] = ()


@dataclass(frozen=True)
class NumericReconciliation:
    status: str
    value: int | None
    upper_bound: int | None
    reason: str


@dataclass(frozen=True)
class _GainBatchItem:
    batch_index: int
    field: str
    row_index: int
    variant: str
    crop: np.ndarray


def _normalize_batch_prediction(result: Any) -> str | None:
    return _batch_predictions._normalize_batch_prediction(result)


def _predict_batch(engine: Any, items: list[_GainBatchItem]) -> dict[int, str]:
    return _batch_predictions._predict_batch(_hooks, engine, items)


def _gain_mask_crop(crop: np.ndarray) -> np.ndarray:
    return _gain_pixels._gain_mask_crop(_hooks, crop)


def _skill_gain_needs_review(candidate: NumericCandidate) -> bool:
    # This is the existing production review boundary, not a game-value cap.
    return _gain_consensus._skill_gain_needs_review(_hooks, candidate)


class PpOcrV5NumericReader:
    """Lazy PP-OCRv5 field reader for shadow comparison only.

    The constructor accepts an injected engine for deterministic tests.  A
    real engine is created only when the reader is explicitly instantiated;
    importing this module never imports PaddleOCR or downloads a model.
    """

    engine_name = "ppocrv5_mobile"

    def __init__(
        self,
        engine: Any | None = None,
        gain_engine: Any | None = None,
        *,
        cpu_threads: int | None = None,
    ) -> None:
        if cpu_threads is not None and (
            isinstance(cpu_threads, bool)
            or not isinstance(cpu_threads, int)
            or cpu_threads < 1
        ):
            raise ValueError("cpu_threads_invalid")
        # Dynamic gains use only the recognition engine. Load the full
        # detector/recognizer only if a field-reading path actually needs it.
        self._engine = engine
        self._gain_engine = (
            gain_engine
            if gain_engine is not None
            else engine
            if engine is not None
            else self._build_gain_engine(cpu_threads=cpu_threads)
        )
        self._model_warm = False
        self._model_warmup_ms = 0.0
        self._warmup_failed = False

    @staticmethod
    def _build_engine() -> Any:
        from paddleocr import PaddleOCR

        return PaddleOCR(
            text_detection_model_name="PP-OCRv5_mobile_det",
            text_recognition_model_name="PP-OCRv5_mobile_rec",
            use_doc_orientation_classify=False,
            use_doc_unwarping=False,
            use_textline_orientation=False,
        )

    @staticmethod
    def _build_gain_engine(*, cpu_threads: int | None = None) -> Any:
        # Preserve the default OCR import order before initializing native
        # Paddle thread pools (Paddle-first can break Torch DLL loading).
        from paddleocr import TextRecognition

        if cpu_threads is not None:
            from paddle.base import core

            core.set_num_threads(cpu_threads)

        kwargs = {"model_name": "PP-OCRv5_mobile_rec"}
        if cpu_threads is not None:
            kwargs["cpu_threads"] = cpu_threads
        return TextRecognition(**kwargs)

    def read_fields(self, image: Any) -> dict[str, NumericCandidate]:
        array = np.asarray(image)
        if array.ndim not in (2, 3):
            raise ValueError("numeric_image_shape_invalid")
        height, width = array.shape[:2]
        if (width, height) != (720, 1280):
            raise ValueError("numeric_image_size_invalid")

        values: dict[str, NumericCandidate] = {}
        for field, (x1, y1, x2, y2) in _FIELD_ROIS.items():
            crop = array[y1:y2, x1:x2]
            raw_text = self._recognize(crop)
            if field == "skill_pt":
                candidate = parse_numeric_text(raw_text, field="pt", expected_upper=None)
            else:
                # The denominator is part of the game UI and varies by
                # scenario (for example /1500 versus /1400).  Parse it from
                # this same crop, then apply the structural pair/range gate.
                pair = _PAIR_RE.search(_clean(raw_text))
                inferred_upper = int(pair.group("upper")) if pair else None
                if inferred_upper is not None:
                    candidate = parse_numeric_text(
                        raw_text, field="stat", expected_upper=inferred_upper
                    )
                else:
                    plain = parse_numeric_text(raw_text, field="pt", expected_upper=None)
                    candidate = NumericCandidate(
                        self.engine_name,
                        raw_text,
                        plain.value if plain.value is not None and plain.value <= 1200 else None,
                        None,
                        "stat_value" if plain.value is not None and plain.value <= 1200 else "stat_value_invalid",
                    )
            values[field] = NumericCandidate(
                self.engine_name,
                candidate.raw_text,
                candidate.value,
                candidate.upper_bound,
                candidate.reason,
                candidate.alternatives,
            )
        return values

    def warm_up(self) -> bool:
        if self._warmup_failed:
            return False
        self._model_warm = False
        started = perf_counter()
        stat_crop = np.zeros((60, 130, 3), dtype=np.uint8)
        skill_gray_crop = np.zeros((152, 272, 3), dtype=np.uint8)
        items = [
            _GainBatchItem(0, "__warmup__", 0, "stat_primary", stat_crop),
            _GainBatchItem(1, "__warmup__", 0, "skill_gray", skill_gray_crop),
        ]
        try:
            if not _predict_batch(self._gain_engine, items):
                raise RuntimeError("numeric_ocr_warmup_invalid_result")
        except Exception:
            self._warmup_failed = True
            self._model_warmup_ms = (perf_counter() - started) * 1000.0
            return False
        self._model_warm = True
        self._model_warmup_ms = (perf_counter() - started) * 1000.0
        return True

    def read_gains(
        self, image: Any, *, strategy: str = "fixed"
    ) -> dict[str, NumericCandidate]:
        """Read six training-gain columns for shadow comparison only.

        ``fixed`` is the existing bounded reader. ``legacy`` trims each row
        using a left-to-right red/orange scan before recognition. ``dynamic``
        classifies plus occupancy in each fixed row ROI before recognition.
        All three strategies share the same parser.
        """

        values, _metrics = self._read_gains_execution(
            image, strategy=strategy, include_batch_signature=False
        )
        return values

    def read_gains_with_metrics(
        self,
        image: Any,
        *,
        strategy: str = "dynamic",
        include_batch_signature: bool = True,
    ) -> tuple[dict[str, NumericCandidate], dict[str, Any]]:
        return self._read_gains_execution(
            image,
            strategy=strategy,
            include_batch_signature=include_batch_signature,
        )

    def _attach_model_metrics(self, metrics: dict[str, Any]) -> None:
        engine = self._gain_engine
        metrics.update(
            {
                "model_warm": self._model_warm,
                "model_name": getattr(engine, "model_name", self.engine_name),
                "model_version": getattr(
                    engine,
                    "model_version",
                    getattr(engine, "model_name", "PP-OCRv5_mobile"),
                ),
                "execution_provider": getattr(
                    engine, "execution_provider", "unknown"
                ),
                "model_warmup_ms": self._model_warmup_ms,
            }
        )

    def _unavailable_gain_candidates(self) -> dict[str, NumericCandidate]:
        return {
            field: NumericCandidate(
                self.engine_name,
                "",
                None,
                None,
                "ppocrv5_unavailable",
            )
            for field in _GAIN_FIELD_ROIS
        }

    def _read_gains_execution(
        self,
        image: Any,
        *,
        strategy: str,
        include_batch_signature: bool = False,
    ) -> tuple[dict[str, NumericCandidate], dict[str, Any]]:
        metrics: dict[str, Any] = {
            "occupancy_ms": 0.0,
            "batch_build_ms": 0.0,
            "ocr_ms": 0.0,
            "row_validate_ms": 0.0,
            "batch_count": 0,
            "batch_item_count": 0,
        }
        if include_batch_signature:
            metrics["batch_signature"] = []
        if self._warmup_failed:
            self._attach_model_metrics(metrics)
            return self._unavailable_gain_candidates(), metrics
        array = np.asarray(image)
        if array.ndim not in (2, 3):
            raise ValueError("numeric_image_shape_invalid")
        height, width = array.shape[:2]
        if (width, height) != (720, 1280):
            raise ValueError("numeric_image_size_invalid")
        if strategy not in _GAIN_STRATEGIES:
            raise ValueError("numeric_gain_strategy_invalid")
        values = self._read_gains_from_rois(
            array,
            _GAIN_FIELD_ROIS,
            strategy=strategy,
            metrics=metrics,
        )
        self._attach_model_metrics(metrics)
        return values, metrics

    @staticmethod
    def _predict_dynamic_variants(
        engine: Any,
        rows: list[dict[str, Any]],
        variants: tuple[str, ...],
        *,
        extra_items: Iterable[tuple[dict[str, Any], str]] = (),
        metrics: dict[str, Any] | None = None,
    ) -> None:
        return _batch_predictions._predict_dynamic_variants(
            _hooks,
            engine,
            rows,
            variants,
            extra_items=extra_items,
            metrics=metrics,
        )

    @staticmethod
    def _predict_dynamic_variant(
        engine: Any,
        rows: list[dict[str, Any]],
        variant: str,
        *,
        metrics: dict[str, Any] | None = None,
    ) -> None:
        return _batch_predictions._predict_dynamic_variant(_hooks, engine, rows, variant, metrics=metrics)

    def _read_dynamic_gains_batch(
        self,
        array: np.ndarray,
        rois: dict[str, tuple[int, int, int, int]],
        *,
        metrics: dict[str, Any] | None = None,
    ) -> dict[str, NumericCandidate]:
        return _dynamic_batch._read_dynamic_gains_batch(_hooks, self, array, rois, metrics=metrics)

    @staticmethod
    def _stat_mask_output_independent(
        primary: NumericCandidate,
        gray: NumericCandidate,
        *,
        visual_plus: bool,
    ) -> bool:
        return _gain_consensus._stat_mask_output_independent(primary, gray, visual_plus=visual_plus)

    @staticmethod
    def _resolve_dynamic_stat_row(row: dict[str, Any]) -> str:
        return _gain_consensus._resolve_dynamic_stat_row(_hooks, row)

    @staticmethod
    def _resolve_dynamic_skill_row(
        row: dict[str, Any],
    ) -> tuple[str, NumericCandidate]:
        return _gain_consensus._resolve_dynamic_skill_row(_hooks, row)

    def _read_gains_from_rois(
        self,
        array: np.ndarray,
        rois: dict[str, tuple[int, int, int, int]],
        *,
        strategy: str,
        metrics: dict[str, Any] | None = None,
    ) -> dict[str, NumericCandidate]:
        return _gain_reader._read_gains_from_rois(
            _hooks,
            self,
            array,
            rois,
            strategy=strategy,
            metrics=metrics,
        )

    def _recognize_skill_gain_row(self, crop: np.ndarray) -> tuple[str, NumericCandidate]:
        """Read a skill-point row with a gray-first bounded cross-check.

        The small red skill-point digits are prone to valid-looking color OCR
        errors (for example ``+8`` instead of ``+3`` or ``+63`` instead of
        ``+6``).  Always run both gray and color crops, preferring gray.  A
        bare number is accepted only from the isolated gray crop; the normal
        gain parser remains strict for every other field and for the color
        crop.
        """
        return _gain_reader._recognize_skill_gain_row(_hooks, self, crop)

    def _recognize_gain_row(
        self,
        crop: np.ndarray,
        *,
        field: str,
        engine: Any,
        strict_crosscheck: bool = False,
        foreground_gate: bool = False,
        allow_visual_plus_recovery: bool = False,
    ) -> str:
        """Return the first bounded preprocessing result with explicit ``+N``."""
        return _gain_reader._recognize_gain_row(
            _hooks,
            self,
            crop,
            field=field,
            engine=engine,
            strict_crosscheck=strict_crosscheck,
            foreground_gate=foreground_gate,
            allow_visual_plus_recovery=allow_visual_plus_recovery,
        )

    def _recognize(self, crop: np.ndarray, *, engine: Any | None = None) -> str:
        return _gain_reader._recognize(self, crop, engine=engine)


def _trim_gain_row_left_to_right(crop: np.ndarray) -> np.ndarray:
    """Trim a gain row to its left-to-right red/orange foreground tokens."""
    return _gain_pixels._trim_gain_row_left_to_right(_hooks, crop)


def _parse_bare_gain_text(text: str) -> int | None:
    return _gain_consensus._parse_bare_gain_text(_hooks, text)


def _has_red_orange_foreground(crop: np.ndarray) -> bool:
    return _gain_pixels._has_red_orange_foreground(_hooks, crop)


def _has_visual_gain_plus(crop: np.ndarray) -> bool:
    """Detect a bounded red/orange plus token inside one gain row ROI."""
    return _gain_pixels._has_visual_gain_plus(_hooks, crop)


def _has_gain_token_foreground(crop: np.ndarray) -> bool:
    """Require a bounded digit-sized red/orange component for dynamic OCR."""
    return _gain_pixels._has_gain_token_foreground(_hooks, crop)


def _has_blue_visual_gain_token(
    top_row: np.ndarray,
    *,
    field_x1: int,
    field_x2: int,
) -> bool:
    """Verify the local blue outline beside a visual ``+digits`` token."""
    return _gain_pixels._has_blue_visual_gain_token(_hooks, top_row, field_x1=field_x1, field_x2=field_x2)


def _visual_plus_gain_consensus(
    texts: Iterable[str],
    *,
    field: str,
) -> int | None:
    """Recover a visually verified gain only when three OCR paths agree."""
    return _gain_consensus._visual_plus_gain_consensus(_hooks, texts, field=field)


def _tight_red_gain_crop(crop: np.ndarray) -> np.ndarray | None:
    return _gain_pixels._tight_red_gain_crop(_hooks, crop)


def build_numeric_shadow_report(
    image: Any,
    primary_fields: dict[str, Any],
    *,
    reader: Any = None,
) -> dict[str, Any]:
    """Compare PP-OCRv5 fields without mutating or authorizing primary state."""
    return _reports.build_numeric_shadow_report(_hooks, image, primary_fields, reader=reader)


def build_gain_shadow_report(
    image: Any,
    primary_fields: dict[str, Any],
    *,
    reader: Any = None,
) -> dict[str, Any]:
    """Compare training-gain totals without changing parser or decision state."""
    return _reports.build_gain_shadow_report(_hooks, image, primary_fields, reader=reader)


def _clean(text: str) -> str:
    return _parsing._clean(text)


def _remove_glued_suffix(value: int, upper_bound: int) -> tuple[int, bool]:
    return _parsing._remove_glued_suffix(value, upper_bound)


def parse_numeric_text(
    text: str,
    *,
    field: str,
    expected_upper: int | None,
) -> NumericCandidate:
    """Parse one stat ``value/upper`` pair or a skill-PT integer.

    ``expected_upper`` is supplied by the fixed 720x1280 field geometry and
    current training context.  It is a validation constraint, never a value
    source: a mismatching upper bound is rejected.
    """
    return _parsing.parse_numeric_text(_hooks, text, field=field, expected_upper=expected_upper)


def parse_gain_text(text: str, *, field: str) -> NumericCandidate:
    """Parse one gain column, summing explicit ``+N`` components."""
    return _parsing.parse_gain_text(_hooks, text, field=field)


def parse_skill_gain_text(text: str) -> NumericCandidate:
    """Parse a skill-point gain, allowing one bare digit-only gray token.

    The allowance is intentionally separate from :func:`parse_gain_text` and
    is used only after the skill-point capsule has been isolated and rendered
    through the gray-first path.  Text containing multiple numeric tokens or
    an out-of-range value remains rejected.
    """
    return _parsing.parse_skill_gain_text(_hooks, text)


def reconcile_numeric_candidates(candidates: Iterable[NumericCandidate]) -> NumericReconciliation:
    return _parsing.reconcile_numeric_candidates(_hooks, candidates)


def build_numeric_preprocess_variants(image: Any) -> tuple[str, ...]:
    """Return the bounded preprocessing schedule used by numeric shadow OCR."""
    return _parsing.build_numeric_preprocess_variants(_hooks, image)


def preprocess_numeric_image(image: Any, variant: str) -> np.ndarray:
    """Apply one bounded numeric preprocessing variant."""
    return _parsing.preprocess_numeric_image(_hooks, image, variant)


__all__ = [
    "GainRowEvidence",
    "NumericCandidate",
    "NumericReconciliation",
    "PpOcrV5NumericReader",
    "build_numeric_shadow_report",
    "build_gain_shadow_report",
    "build_numeric_preprocess_variants",
    "preprocess_numeric_image",
    "parse_numeric_text",
    "parse_gain_text",
    "parse_skill_gain_text",
    "reconcile_numeric_candidates",
]
