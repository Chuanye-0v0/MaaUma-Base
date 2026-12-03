"""Capture or abstain from right-lane support observations."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def _default_support_right_lane_recognizer() -> Any:
    from core.support_right_lane_recognizer import SupportRightLaneRecognizer

    return SupportRightLaneRecognizer()


def _build_support_right_lane_shadow(
    hooks,
    *,
    image_path: Path,
    source_sha256: Any,
    option: dict[str, Any],
    recognizer: Any,
) -> dict[str, Any]:
    normalized_sha = (
        source_sha256.lower()
        if isinstance(source_sha256, str)
        and len(source_sha256) == 64
        and all(character in "0123456789abcdefABCDEF" for character in source_sha256)
        else None
    )
    if recognizer is None:
        if (
            not hooks.LIVE_SUPPORT_RIGHT_LANE_SHADOW_ENABLED
            and hooks.os.environ.get("UMA_SUPPORT_RIGHT_LANE_SHADOW") != "1"
        ):
            return hooks._abstained_support_right_lane_shadow(
                reason="shadow_disabled_by_default",
                source_sha256=normalized_sha,
            )
        recognizer = hooks._default_support_right_lane_recognizer()
    try:
        result = recognizer.recognize(image_path)
    except Exception as exc:
        return hooks._abstained_support_right_lane_shadow(
            reason=f"recognizer_exception:{type(exc).__name__}",
            source_sha256=normalized_sha,
        )
    if not isinstance(result, dict):
        return hooks._abstained_support_right_lane_shadow(
            reason="recognizer_result_not_object",
            source_sha256=normalized_sha,
        )
    recognizer_schema = result.get("schema_version")
    if result.get("status") != "accepted":
        reason = result.get("reason")
        return hooks._abstained_support_right_lane_shadow(
            reason=reason if isinstance(reason, str) and reason else "recognizer_abstained",
            source_sha256=normalized_sha,
            recognizer_schema_version=recognizer_schema,
        )
    heads = result.get("visible_portrait_count")
    hints = result.get("verified_red_exclamation_count")
    counts_valid = (
        type(heads) is int
        and 0 <= heads <= 6
        and type(hints) is int
        and 0 <= hints <= heads
    )
    if (
        recognizer_schema != "support_right_lane_count_shadow.v1"
        or result.get("production_ready") is not False
        or not counts_valid
        or normalized_sha is None
    ):
        return hooks._abstained_support_right_lane_shadow(
            reason="recognizer_result_invalid",
            source_sha256=normalized_sha,
            recognizer_schema_version=recognizer_schema,
        )
    primary_support = option.get("support_count")
    primary_hints = option.get("red_dot_count")
    return {
        "schema_version": hooks.SUPPORT_RIGHT_LANE_SHADOW_SCHEMA_VERSION,
        "recognizer_schema_version": recognizer_schema,
        "status": "accepted",
        "reason": str(result.get("reason") or "fixed_right_lane_evaluated"),
        "source_sha256": normalized_sha,
        "visible_portrait_count": heads,
        "verified_red_exclamation_count": hints,
        "primary_support_count_match": (
            heads == primary_support if type(primary_support) is int else None
        ),
        "primary_red_dot_count_match": (
            hints == primary_hints if type(primary_hints) is int else None
        ),
        "production_ready": False,
    }


def _abstained_support_right_lane_shadow(
    hooks,
    *,
    reason: str,
    source_sha256: str | None,
    recognizer_schema_version: Any = None,
) -> dict[str, Any]:
    return {
        "schema_version": hooks.SUPPORT_RIGHT_LANE_SHADOW_SCHEMA_VERSION,
        "recognizer_schema_version": (
            recognizer_schema_version
            if isinstance(recognizer_schema_version, str)
            else None
        ),
        "status": "abstained",
        "reason": reason,
        "source_sha256": source_sha256,
        "visible_portrait_count": None,
        "verified_red_exclamation_count": None,
        "primary_support_count_match": None,
        "primary_red_dot_count_match": None,
        "production_ready": False,
    }
