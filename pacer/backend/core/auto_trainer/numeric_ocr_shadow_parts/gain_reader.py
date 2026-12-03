"""Fixed and legacy gain regions and single-row recognition."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..numeric_ocr_shadow import GainRowEvidence, NumericCandidate


def _read_gains_from_rois(
    hooks,
    self,
    array: np.ndarray,
    rois: dict[str, tuple[int, int, int, int]],
    *,
    strategy: str,
    metrics: dict[str, Any] | None = None,
) -> dict[str, NumericCandidate]:
    if strategy == "dynamic" and (
        type(self)._recognize_gain_row is hooks.PpOcrV5NumericReader._recognize_gain_row
        and type(self)._recognize_skill_gain_row
        is hooks.PpOcrV5NumericReader._recognize_skill_gain_row
    ):
        return self._read_dynamic_gains_batch(array, rois, metrics=metrics)
    values: dict[str, NumericCandidate] = {}
    for field, (x1, y1, x2, y2) in rois.items():
        if strategy == "dynamic":
            row_evidence: list[GainRowEvidence] = []
            for row_index, (row_y1, row_y2) in enumerate(hooks._GAIN_ROW_Y):
                plus_y1, plus_y2 = hooks._GAIN_PLUS_ROW_Y[row_index]
                plus_crop = array[plus_y1:plus_y2, x1:x2]
                if not hooks._has_visual_gain_plus(plus_crop):
                    row_evidence.append(hooks.GainRowEvidence(row_index, "absent", "absent"))
                    continue
                if field == "skill_pt":
                    sx1, sx2 = hooks._SKILL_GAIN_X
                    ocr_crop = array[row_y1:row_y2, sx1:sx2]
                    ocr_crop = hooks.cv2.copyMakeBorder(
                        ocr_crop,
                        8,
                        8,
                        8,
                        8,
                        hooks.cv2.BORDER_CONSTANT,
                        value=(255, 255, 255),
                    )
                    ocr_crop = hooks.cv2.resize(
                        ocr_crop, None, fx=2, fy=2, interpolation=hooks.cv2.INTER_CUBIC
                    )
                    raw_text, parsed = self._recognize_skill_gain_row(ocr_crop)
                else:
                    ocr_crop = array[row_y1:row_y2, x1:x2]
                    raw_text = self._recognize_gain_row(
                        ocr_crop,
                        field=field,
                        engine=self._gain_engine,
                        strict_crosscheck=True,
                        foreground_gate=False,
                        allow_visual_plus_recovery=(
                            row_index == 0
                            and hooks._has_blue_visual_gain_token(
                                array[hooks._GAIN_ROW_Y[0][0] : hooks._GAIN_ROW_Y[0][1]],
                                field_x1=x1,
                                field_x2=x2,
                            )
                        ),
                    )
                    parsed = hooks.parse_gain_text(raw_text, field=field)
                status = "accepted" if parsed.value is not None else "unresolved"
                row_evidence.append(
                    hooks.GainRowEvidence(
                        row_index,
                        "present",
                        status,
                        raw_text,
                        parsed.value,
                        parsed.reason,
                    )
                )
            accepted = [row for row in row_evidence if row.status == "accepted"]
            unresolved = [row for row in row_evidence if row.status == "unresolved"]
            column_raw_text = " ".join(row.raw_text for row in row_evidence if row.raw_text)
            if unresolved:
                values[field] = hooks.NumericCandidate(
                    self.engine_name,
                    column_raw_text,
                    None,
                    None,
                    "gain_rows_unresolved",
                    rows=tuple(row_evidence),
                )
            elif accepted:
                values[field] = hooks.NumericCandidate(
                    self.engine_name,
                    column_raw_text,
                    sum(int(row.value) for row in accepted),
                    None,
                    "gain_rows_verified",
                    rows=tuple(row_evidence),
                )
            else:
                values[field] = hooks.NumericCandidate(
                    self.engine_name,
                    "",
                    None,
                    None,
                    "gain_rows_not_found",
                    rows=tuple(row_evidence),
                )
            continue
        row_candidates: list[NumericCandidate] = []
        for row_index, (row_y1, row_y2) in enumerate(hooks._GAIN_ROW_Y):
            crop = array[row_y1:row_y2, x1:x2]
            if strategy == "legacy" and field != "skill_pt":
                crop = hooks._trim_gain_row_left_to_right(crop)
            if field == "skill_pt":
                # The upper skill-point token is a small red ``+1`` in
                # some pages.  Use the same isolated, padded upscale as
                # the lower token so PP-OCRv5 does not drop that row.
                sx1, sx2 = hooks._SKILL_GAIN_X
                crop = array[row_y1:row_y2, sx1:sx2]
                crop = hooks.cv2.copyMakeBorder(
                    crop, 8, 8, 8, 8, hooks.cv2.BORDER_CONSTANT, value=(255, 255, 255)
                )
                crop = hooks.cv2.resize(crop, None, fx=2, fy=2, interpolation=hooks.cv2.INTER_CUBIC)
            if field == "skill_pt":
                raw_text, parsed = self._recognize_skill_gain_row(crop)
            else:
                allow_visual_plus_recovery = row_index == 0 and hooks._has_blue_visual_gain_token(
                    array[hooks._GAIN_ROW_Y[0][0] : hooks._GAIN_ROW_Y[0][1]],
                    field_x1=x1,
                    field_x2=x2,
                )
                raw_text = self._recognize_gain_row(
                    crop,
                    field=field,
                    engine=self._gain_engine,
                    strict_crosscheck=strategy == "dynamic",
                    foreground_gate=strategy == "dynamic",
                    allow_visual_plus_recovery=allow_visual_plus_recovery,
                )
                parsed = hooks.parse_gain_text(raw_text, field=field)
            row_candidates.append(parsed)
        valid = [candidate for candidate in row_candidates if candidate.value is not None]
        raw_text = " ".join(candidate.raw_text for candidate in row_candidates if candidate.raw_text)
        if hooks._GAIN_CROSSCHECK_CONFLICT in raw_text:
            values[field] = hooks.NumericCandidate(
                self.engine_name,
                raw_text,
                None,
                None,
                "gain_crosscheck_conflict",
            )
            continue
        if not valid:
            values[field] = hooks.NumericCandidate(
                self.engine_name, raw_text, None, None, "gain_rows_not_found"
            )
            continue
        total = sum(int(candidate.value) for candidate in valid)
        reason = "gain_two_rows" if len(valid) == 2 else "gain_row_partial"
        values[field] = hooks.NumericCandidate(self.engine_name, raw_text, total, None, reason)
    return values


def _recognize_skill_gain_row(hooks, self, crop: np.ndarray) -> tuple[str, NumericCandidate]:
    """Read a skill-point row with a gray-first bounded cross-check.

    The small red skill-point digits are prone to valid-looking color OCR
    errors (for example ``+8`` instead of ``+3`` or ``+63`` instead of
    ``+6``).  Always run both gray and color crops, preferring gray.  A
    bare number is accepted only from the isolated gray crop; the normal
    gain parser remains strict for every other field and for the color
    crop.
    """

    gray = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2GRAY)
    gray = hooks.cv2.cvtColor(gray, hooks.cv2.COLOR_GRAY2BGR)
    gray_text = self._recognize(gray, engine=self._engine)
    gray_candidate = hooks.parse_skill_gain_text(gray_text)
    color_text = self._recognize(crop, engine=self._engine)
    color_candidate = hooks.parse_gain_text(color_text, field="skill_pt")
    if hooks._skill_gain_needs_review(gray_candidate):
        tight = hooks._tight_red_gain_crop(crop)
        if tight is None:
            return gray_text, gray_candidate
        tight_text = self._recognize(tight, engine=self._engine)
        tight_gray = hooks.cv2.cvtColor(
            hooks.cv2.cvtColor(tight, hooks.cv2.COLOR_BGR2GRAY), hooks.cv2.COLOR_GRAY2BGR
        )
        tight_gray_text = self._recognize(tight_gray, engine=self._engine)
        return self._resolve_dynamic_skill_row({"texts": {
            "gray": gray_text, "tight": tight_text, "tight_gray": tight_gray_text,
        }})
    if gray_candidate.value is not None and gray_candidate.reason != "skill_gain_bare_numeric":
        return gray_text, gray_candidate
    if color_candidate.value is not None:
        return color_text, color_candidate
    tight = hooks._tight_red_gain_crop(crop)
    if tight is not None:
        tight_text = self._recognize(tight, engine=self._engine)
        tight_candidate = hooks.parse_gain_text(tight_text, field="skill_pt")
        if tight_candidate.value is not None:
            return tight_text, tight_candidate
        tight_gray = hooks.cv2.cvtColor(tight, hooks.cv2.COLOR_BGR2GRAY)
        tight_gray = hooks.cv2.cvtColor(tight_gray, hooks.cv2.COLOR_GRAY2BGR)
        tight_gray_text = self._recognize(tight_gray, engine=self._engine)
        tight_gray_candidate = hooks.parse_gain_text(tight_gray_text, field="skill_pt")
        if tight_gray_candidate.value is not None:
            return tight_gray_text, tight_gray_candidate
    if gray_candidate.value is not None:
        return gray_text, gray_candidate

    hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
    mask = (
        (((hsv[:, :, 0] < 25) | (hsv[:, :, 0] > 170)) & (hsv[:, :, 1] > 60) & (hsv[:, :, 2] > 80))
        .astype(hooks.np.uint8)
        * 255
    )
    mask = hooks.cv2.cvtColor(mask, hooks.cv2.COLOR_GRAY2BGR)
    mask_text = self._recognize(mask, engine=self._engine)
    mask_candidate = hooks.parse_gain_text(mask_text, field="skill_pt")
    if mask_candidate.value is not None:
        return mask_text, mask_candidate
    return gray_text or color_text or mask_text, gray_candidate


def _recognize_gain_row(
    hooks,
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

    if foreground_gate and not hooks._has_gain_token_foreground(crop):
        return ""

    visual_plus = strict_crosscheck and allow_visual_plus_recovery
    tight_text = ""
    raw_text = self._recognize(crop, engine=engine)
    primary = hooks.parse_gain_text(raw_text, field=field)
    # A tight color crop is a recovery path when the full row has no
    # explicit token.  Do not let it override a valid full-row value:
    # badges and neighboring red glyphs can otherwise become a different
    # number (the crop is deliberately only a bounded fallback).
    if strict_crosscheck and primary.value is None:
        tight = hooks._tight_red_gain_crop(crop)
        if tight is not None:
            tight_text = self._recognize(tight, engine=engine)
            tight_candidate = hooks.parse_gain_text(tight_text, field=field)
            if tight_candidate.value is not None and not visual_plus:
                return tight_text
    if primary.value is not None and not strict_crosscheck and not (
        primary.reason == "gain_value"
        and primary.value >= hooks._SINGLE_GAIN_REVIEW_THRESHOLD
    ):
        return raw_text

    gray = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2GRAY)
    gray = hooks.cv2.cvtColor(gray, hooks.cv2.COLOR_GRAY2BGR)
    retry_text = self._recognize(gray, engine=engine)
    retry = hooks.parse_gain_text(retry_text, field=field)
    if primary.value is None and retry.value is not None:
        return retry_text
    if primary.value is None and retry.value is None:
        bare = hooks._parse_bare_gain_text(retry_text)
        if bare is not None and hooks._has_red_orange_foreground(crop):
            return f"+{bare}"

    hsv = hooks.cv2.cvtColor(crop, hooks.cv2.COLOR_BGR2HSV)
    mask = (
        (((hsv[:, :, 0] < 25) | (hsv[:, :, 0] > 170)) & (hsv[:, :, 1] > 60) & (hsv[:, :, 2] > 80))
        .astype(hooks.np.uint8)
        * 255
    )
    mask = hooks.cv2.cvtColor(mask, hooks.cv2.COLOR_GRAY2BGR)
    mask_text = self._recognize(mask, engine=engine)
    masked = hooks.parse_gain_text(mask_text, field=field)
    if primary.value is None and retry.value is None and masked.value is not None:
        return mask_text
    if (
        primary.value is None
        and retry.value is None
        and masked.value is None
        and visual_plus
    ):
        if not tight_text:
            tight = hooks._tight_red_gain_crop(crop)
            if tight is not None:
                tight_text = self._recognize(tight, engine=engine)
        recovered = hooks._visual_plus_gain_consensus(
            (raw_text, retry_text, mask_text, tight_text),
            field=field,
        )
        if recovered is not None:
            return f"+{recovered}"

    # A red-only mask can preserve a small single digit when the full row
    # recognizer glues it to a neighbouring glyph (for example ``+3`` vs
    # the isolated ``8``).  Do not override matching signed reads without
    # a primary minus artifact; two-digit noise such as ``43`` stays rejected.
    if strict_crosscheck and primary.value is not None and masked.value is None:
        masked_bare = hooks._parse_bare_gain_text(mask_text)
        if (
            masked_bare is not None and masked_bare <= 20 and primary.value <= 5
            and (
                retry.value != primary.value
                or (
                    raw_text.strip().startswith("-")
                    and not retry_text.strip().startswith("-")
                )
            )
        ):
            return f"+{masked_bare}"

    if primary.value is not None:
        candidates = [
            candidate
            for candidate in (primary, retry, masked)
            if candidate.value is not None
        ]
        # A leading minus is not a valid training-gain token.  PP-OCR can
        # occasionally attach a decorative stroke to the first ``+`` and
        # then misread the digit (the observed ``-+3``/``+3``/``+8``
        # pattern).  In that narrow case the red-only mask is the
        # independent glyph read and should win; ordinary disagreements
        # remain fail-closed below.
        if (
            strict_crosscheck
            and masked.value is not None
            and masked.value != primary.value
            and retry.value == primary.value
            and raw_text.strip().startswith("-")
            and not retry_text.strip().startswith("-")
        ):
            return mask_text
        counts = hooks.Counter(candidate.value for candidate in candidates)
        winners = [value for value, count in counts.items() if count >= 2]
        if len(winners) == 1:
            for candidate, text in (
                (primary, raw_text),
                (retry, retry_text),
                (masked, mask_text),
            ):
                if candidate.value == winners[0]:
                    return text
        if strict_crosscheck and visual_plus:
            if not tight_text:
                tight = hooks._tight_red_gain_crop(crop)
                if tight is not None:
                    tight_text = self._recognize(tight, engine=engine)
            recovered = hooks._visual_plus_gain_consensus(
                (raw_text, retry_text, mask_text, tight_text),
                field=field,
            )
            if recovered is not None:
                return f"+{recovered}"
        if strict_crosscheck:
            return hooks._GAIN_CROSSCHECK_CONFLICT
        # A high single-token value without two independent agreeing
        # preprocessings is not safe to pass downstream.
        return hooks._GAIN_CROSSCHECK_CONFLICT
    return raw_text


def _recognize(self, crop: np.ndarray, *, engine: Any | None = None) -> str:
    if engine is None and self._engine is None:
        self._engine = self._build_engine()
    active_engine = self._engine if engine is None else engine
    result = list(active_engine.predict(crop))
    if not result:
        return ""
    first: Any = result[0]
    if hasattr(first, "json"):
        first = first.json
    if callable(first):
        first = first()
    if isinstance(first, dict) and isinstance(first.get("res"), dict):
        first = first["res"]
    if not isinstance(first, dict):
        return ""
    direct_text = first.get("rec_text")
    if isinstance(direct_text, str):
        return direct_text
    texts = first.get("rec_texts", [])
    return "".join(str(text) for text in texts if isinstance(text, str))
