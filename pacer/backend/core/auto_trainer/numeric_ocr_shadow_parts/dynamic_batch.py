"""Collect occupied gain rows, run recognition passes and assemble columns."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..numeric_ocr_shadow import GainRowEvidence, NumericCandidate


def _read_dynamic_gains_batch(
    hooks,
    self,
    array: np.ndarray,
    rois: dict[str, tuple[int, int, int, int]],
    *,
    metrics: dict[str, Any] | None = None,
) -> dict[str, NumericCandidate]:
    row_records, row_evidence = _collect_gain_rows(hooks, array, rois, metrics)
    stat_rows = [
        row
        for field, rows in row_records.items()
        if field != "skill_pt"
        for row in rows
    ]
    skill_rows = row_records.get("skill_pt", [])
    skill_tight_rows = _predict_occupied_rows(hooks, self, stat_rows, skill_rows, metrics)
    _validate_stat_rows(hooks, self, stat_rows, row_evidence, metrics)
    _predict_skill_fallbacks(hooks, self, skill_tight_rows, skill_rows, metrics)
    return _finish_gain_columns(hooks, self, rois, skill_rows, row_evidence, metrics)


def _collect_gain_rows(hooks, array, rois, metrics):
    row_records: dict[str, list[dict[str, Any]]] = {field: [] for field in rois}
    row_evidence: dict[str, list[GainRowEvidence | None]] = {
        field: [None, None] for field in rois
    }
    batch_build_started = hooks.perf_counter()
    occupancy_elapsed = 0.0
    for field, (x1, _y1, x2, _y2) in rois.items():
        for row_index, (row_y1, row_y2) in enumerate(hooks._GAIN_ROW_Y):
            plus_y1, plus_y2 = hooks._GAIN_PLUS_ROW_Y[row_index]
            plus_crop = array[plus_y1:plus_y2, x1:x2]
            occupancy_started = hooks.perf_counter()
            present = hooks._has_visual_gain_plus(plus_crop)
            occupancy_elapsed += hooks.perf_counter() - occupancy_started
            if not present:
                row_evidence[field][row_index] = hooks.GainRowEvidence(
                    row_index, "absent", "absent"
                )
                continue
            if field == "skill_pt":
                sx1, sx2 = hooks._SKILL_GAIN_X
                crop = array[row_y1:row_y2, sx1:sx2]
                crop = hooks.cv2.copyMakeBorder(
                    crop,
                    8,
                    8,
                    8,
                    8,
                    hooks.cv2.BORDER_CONSTANT,
                    value=(255, 255, 255),
                )
                crop = hooks.cv2.resize(
                    crop, None, fx=2, fy=2, interpolation=hooks.cv2.INTER_CUBIC
                )
                visual_plus = False
            else:
                crop = array[row_y1:row_y2, x1:x2]
                visual_plus = row_index == 0 and hooks._has_blue_visual_gain_token(
                    array[hooks._GAIN_ROW_Y[0][0] : hooks._GAIN_ROW_Y[0][1]],
                    field_x1=x1,
                    field_x2=x2,
                )
            row_records[field].append(
                {
                    "field": field,
                    "row_index": row_index,
                    "crop": crop,
                    "occupancy_plus": True,
                    "visual_plus": visual_plus,
                    "batch_failed": False,
                    "crops": {"primary": crop},
                    "texts": {},
                }
            )

    if metrics is not None:
        build_elapsed = hooks.perf_counter() - batch_build_started
        metrics["occupancy_ms"] += occupancy_elapsed * 1000.0
        metrics["batch_build_ms"] += max(
            0.0, build_elapsed - occupancy_elapsed
        ) * 1000.0
    return row_records, row_evidence


def _predict_occupied_rows(hooks, self, stat_rows, skill_rows, metrics):
    batch_build_started = hooks.perf_counter()
    for row in stat_rows:
        row["crops"]["gray"] = hooks.cv2.cvtColor(
            hooks.cv2.cvtColor(row["crop"], hooks.cv2.COLOR_BGR2GRAY), hooks.cv2.COLOR_GRAY2BGR
        )
    for row in skill_rows:
        gray = hooks.cv2.cvtColor(row["crop"], hooks.cv2.COLOR_BGR2GRAY)
        row["crops"]["gray"] = hooks.cv2.cvtColor(gray, hooks.cv2.COLOR_GRAY2BGR)
        row["crops"]["color"] = row["crop"]
    if metrics is not None:
        metrics["batch_build_ms"] += (
            hooks.perf_counter() - batch_build_started
        ) * 1000.0
    self._predict_dynamic_variants(
        self._gain_engine,
        stat_rows,
        ("primary", "gray"),
        extra_items=[(row, "gray") for row in skill_rows],
        metrics=metrics,
    )
    batch_build_started = hooks.perf_counter()
    stat_tight_rows: list[dict[str, Any]] = []
    stat_mask_rows: list[dict[str, Any]] = []
    for row in stat_rows:
        primary = hooks.parse_gain_text(
            row["texts"].get("primary", ""), field=row["field"]
        )
        if row["batch_failed"]:
            continue
        gray = hooks.parse_gain_text(
            row["texts"].get("gray", ""), field=row["field"]
        )
        if not self._stat_mask_output_independent(
            primary, gray, visual_plus=row["visual_plus"]
        ):
            row["crops"]["mask"] = hooks._gain_mask_crop(row["crop"])
            stat_mask_rows.append(row)
        if primary.value is None or row["visual_plus"]:
            tight = hooks._tight_red_gain_crop(row["crop"])
            if tight is not None:
                row["crops"]["tight"] = tight
                stat_tight_rows.append(row)
    if metrics is not None:
        metrics["batch_build_ms"] += (
            hooks.perf_counter() - batch_build_started
        ) * 1000.0

    batch_build_started = hooks.perf_counter()
    skill_review_rows: list[dict[str, Any]] = []
    for row in skill_rows:
        gray = hooks.parse_skill_gain_text(row["texts"].get("gray", ""))
        if row["batch_failed"] or not hooks._skill_gain_needs_review(gray):
            continue
        tight = hooks._tight_red_gain_crop(row["crop"])
        if tight is None:
            continue
        row["crops"]["tight"] = tight
        row["crops"]["tight_gray"] = hooks.cv2.cvtColor(
            hooks.cv2.cvtColor(tight, hooks.cv2.COLOR_BGR2GRAY), hooks.cv2.COLOR_GRAY2BGR
        )
        skill_review_rows.append(row)
    skill_color_rows = [
        row
        for row in skill_rows
        if not row["batch_failed"]
        and not (
            (gray := hooks.parse_skill_gain_text(row["texts"].get("gray", ""))).value is not None
            and gray.reason != "skill_gain_bare_numeric"
        )
    ]
    if metrics is not None:
        metrics["batch_build_ms"] += (
            hooks.perf_counter() - batch_build_started
        ) * 1000.0
    batch_build_started = hooks.perf_counter()
    skill_tight_rows: list[dict[str, Any]] = []
    for row in skill_color_rows:
        tight = hooks._tight_red_gain_crop(row["crop"])
        if tight is None:
            continue
        row["crops"]["tight"] = tight
        skill_tight_rows.append(row)
    if metrics is not None:
        metrics["batch_build_ms"] += (
            hooks.perf_counter() - batch_build_started
        ) * 1000.0

    # A malformed heterogeneous result fails closed for every pending row;
    # no item may be reassigned to another field or variant.
    self._predict_dynamic_variants(
        self._gain_engine,
        stat_tight_rows,
        ("tight",),
        extra_items=(
            [(row, "mask") for row in stat_mask_rows]
            + [(row, "color") for row in skill_color_rows]
            + [(row, "tight") for row in skill_tight_rows]
            + [(row, "tight") for row in skill_review_rows]
            + [(row, "tight_gray") for row in skill_review_rows]
        ),
        metrics=metrics,
    )
    return skill_tight_rows


def _validate_stat_rows(hooks, self, stat_rows, row_evidence, metrics):
    stat_validate_started = hooks.perf_counter()
    for row in stat_rows:
        if row["batch_failed"]:
            raw_text = ""
            parsed = hooks.parse_gain_text(raw_text, field=row["field"])
        else:
            raw_text = self._resolve_dynamic_stat_row(row)
            parsed = hooks.parse_gain_text(raw_text, field=row["field"])
        row_evidence[row["field"]][row["row_index"]] = hooks.GainRowEvidence(
            row["row_index"],
            "present",
            "accepted" if parsed.value is not None else "unresolved",
            raw_text,
            parsed.value,
            parsed.reason,
        )
    if metrics is not None:
        metrics["row_validate_ms"] += (
            hooks.perf_counter() - stat_validate_started
        ) * 1000.0


def _predict_skill_fallbacks(hooks, self, skill_tight_rows, skill_rows, metrics):
    batch_build_started = hooks.perf_counter()
    skill_tight_gray_rows: list[dict[str, Any]] = []
    for row in skill_tight_rows:
        if row["batch_failed"]:
            continue
        color = hooks.parse_gain_text(row["texts"].get("color", ""), field="skill_pt")
        if color.value is not None:
            continue
        tight = hooks.parse_gain_text(row["texts"].get("tight", ""), field="skill_pt")
        if tight.value is not None:
            continue
        tight_gray = hooks.cv2.cvtColor(
            hooks.cv2.cvtColor(row["crops"]["tight"], hooks.cv2.COLOR_BGR2GRAY),
            hooks.cv2.COLOR_GRAY2BGR,
        )
        row["crops"]["tight_gray"] = tight_gray
        skill_tight_gray_rows.append(row)
    if metrics is not None:
        metrics["batch_build_ms"] += (
            hooks.perf_counter() - batch_build_started
        ) * 1000.0
    self._predict_dynamic_variant(
        self._gain_engine, skill_tight_gray_rows, "tight_gray", metrics=metrics
    )
    batch_build_started = hooks.perf_counter()
    skill_mask_rows: list[dict[str, Any]] = []
    for row in skill_rows:
        if row["batch_failed"]:
            continue
        gray = hooks.parse_skill_gain_text(row["texts"].get("gray", ""))
        color = hooks.parse_gain_text(row["texts"].get("color", ""), field="skill_pt")
        tight = hooks.parse_gain_text(row["texts"].get("tight", ""), field="skill_pt")
        tight_gray = hooks.parse_gain_text(
            row["texts"].get("tight_gray", ""), field="skill_pt"
        )
        if color.value is not None or tight.value is not None or tight_gray.value is not None:
            continue
        if gray.value is not None:
            continue
        row["crops"]["mask"] = hooks._gain_mask_crop(row["crop"])
        skill_mask_rows.append(row)
    if metrics is not None:
        metrics["batch_build_ms"] += (
            hooks.perf_counter() - batch_build_started
        ) * 1000.0
    self._predict_dynamic_variant(
        self._gain_engine, skill_mask_rows, "mask", metrics=metrics
    )


def _finish_gain_columns(hooks, self, rois, skill_rows, row_evidence, metrics):
    skill_validate_started = hooks.perf_counter()
    for row in skill_rows:
        if row["batch_failed"]:
            raw_text = ""
            parsed = hooks.parse_skill_gain_text(raw_text)
        else:
            raw_text, parsed = self._resolve_dynamic_skill_row(row)
        row_evidence[row["field"]][row["row_index"]] = hooks.GainRowEvidence(
            row["row_index"],
            "present",
            "accepted" if parsed.value is not None else "unresolved",
            raw_text,
            parsed.value,
            parsed.reason,
        )

    values: dict[str, NumericCandidate] = {}
    for field in rois:
        evidence = tuple(row for row in row_evidence[field] if row is not None)
        accepted = [row for row in evidence if row.status == "accepted"]
        unresolved = [row for row in evidence if row.status == "unresolved"]
        column_raw_text = " ".join(row.raw_text for row in evidence if row.raw_text)
        if unresolved:
            values[field] = hooks.NumericCandidate(
                self.engine_name,
                column_raw_text,
                None,
                None,
                "gain_rows_unresolved",
                rows=evidence,
            )
        elif accepted:
            values[field] = hooks.NumericCandidate(
                self.engine_name,
                column_raw_text,
                sum(int(row.value) for row in accepted),
                None,
                "gain_rows_verified",
                rows=evidence,
            )
        else:
            values[field] = hooks.NumericCandidate(
                self.engine_name,
                "",
                None,
                None,
                "gain_rows_not_found",
                rows=evidence,
            )
    if metrics is not None:
        metrics["row_validate_ms"] += (
            hooks.perf_counter() - skill_validate_started
        ) * 1000.0
    return values
