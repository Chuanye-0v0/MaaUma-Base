"""Compare primary field and gain readings to shadow candidates."""
from __future__ import annotations

from typing import Any


def build_numeric_shadow_report(
    hooks,
    image: Any,
    primary_fields: dict[str, Any],
    *,
    reader: Any = None,
) -> dict[str, Any]:
    """Compare PP-OCRv5 fields without mutating or authorizing primary state."""

    if reader is None:
        if hooks.os.environ.get("UMA_NUMERIC_OCR_SHADOW") != "1":
            return {
                "status": "abstained",
                "reason": "shadow_disabled_by_default",
                "engine": hooks.PpOcrV5NumericReader.engine_name,
                "fields": {},
            }
        reader = hooks.PpOcrV5NumericReader()
    shadow = reader.read_fields(image)
    fields: dict[str, Any] = {}
    for field, candidate in shadow.items():
        primary = primary_fields.get(field)
        primary_value = primary.get("value") if isinstance(primary, dict) else None
        status = "match" if candidate.value is not None and candidate.value == primary_value else "mismatch"
        if candidate.value is None:
            status = "abstain"
        fields[field] = {
            "status": status,
            "primary_value": primary_value,
            "shadow_value": candidate.value,
            "shadow_upper_bound": candidate.upper_bound,
            "raw_text": candidate.raw_text,
            "reason": candidate.reason,
        }
    return {"status": "shadow_only", "engine": hooks.PpOcrV5NumericReader.engine_name, "fields": fields}


def build_gain_shadow_report(
    hooks,
    image: Any,
    primary_fields: dict[str, Any],
    *,
    reader: Any = None,
) -> dict[str, Any]:
    """Compare training-gain totals without changing parser or decision state."""

    if reader is None:
        if hooks.os.environ.get("UMA_NUMERIC_OCR_SHADOW") != "1":
            return {
                "status": "abstained",
                "reason": "shadow_disabled_by_default",
                "engine": hooks.PpOcrV5NumericReader.engine_name,
                "fields": {},
            }
        reader = hooks.PpOcrV5NumericReader()
    shadow = reader.read_gains(image)
    fields: dict[str, Any] = {}
    for field, candidate in shadow.items():
        primary = primary_fields.get(field)
        primary_value = primary.get("value") if isinstance(primary, dict) else primary
        status = "match" if candidate.value is not None and candidate.value == primary_value else "mismatch"
        if candidate.value is None:
            status = "abstain"
        fields[field] = {
            "status": status,
            "primary_value": primary_value,
            "shadow_value": candidate.value,
            "raw_text": candidate.raw_text,
            "reason": candidate.reason,
        }
    return {"status": "shadow_only", "engine": hooks.PpOcrV5NumericReader.engine_name, "fields": fields}
