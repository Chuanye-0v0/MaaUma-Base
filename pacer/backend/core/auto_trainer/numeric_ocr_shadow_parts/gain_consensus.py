"""Resolve independent stat and skill-point predictions for one row."""
from __future__ import annotations

from typing import Any, Iterable, TYPE_CHECKING

if TYPE_CHECKING:
    from ..numeric_ocr_shadow import NumericCandidate


def _skill_gain_needs_review(hooks, candidate: NumericCandidate) -> bool:
    # This is the existing production review boundary, not a game-value cap.
    return (
        candidate.value is not None
        and candidate.value > hooks._SINGLE_GAIN_REVIEW_THRESHOLD
        and "+" in candidate.raw_text
    )


def _stat_mask_output_independent(
    primary: NumericCandidate,
    gray: NumericCandidate,
    *,
    visual_plus: bool,
) -> bool:
    return (
        not visual_plus
        and bool(primary.raw_text.strip())
        and bool(gray.raw_text.strip())
        and primary.value is not None
        and gray.value is not None
        and primary.value == gray.value
        and primary.value > 5
        and not primary.raw_text.lstrip().startswith("-")
    )


def _resolve_dynamic_stat_row(hooks, row: dict[str, Any]) -> str:
    field = row["field"]
    texts = row["texts"]
    raw_text = texts.get("primary", "")
    primary = hooks.parse_gain_text(raw_text, field=field)
    visual_plus = row["visual_plus"]
    tight_text = texts.get("tight", "")
    tight = hooks.parse_gain_text(tight_text, field=field)
    if primary.value is None and tight.value is not None and not visual_plus:
        return tight_text

    retry_text = texts.get("gray", "")
    retry = hooks.parse_gain_text(retry_text, field=field)
    if primary.value is None and retry.value is not None:
        return retry_text
    if primary.value is None and retry.value is None:
        bare = hooks._parse_bare_gain_text(retry_text)
        if bare is not None and hooks._has_red_orange_foreground(row["crop"]):
            return f"+{bare}"

    mask_text = texts.get("mask", "")
    masked = hooks.parse_gain_text(mask_text, field=field)
    if primary.value is None and retry.value is None and masked.value is not None:
        return mask_text
    if (
        primary.value is None
        and retry.value is None
        and masked.value is None
        and (visual_plus or row.get("occupancy_plus") is True)
    ):
        recovered = hooks._visual_plus_gain_consensus(
            (raw_text, retry_text, mask_text, tight_text), field=field
        )
        if recovered is not None:
            return f"+{recovered}"
    if primary.value is not None and masked.value is None:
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
        if (
            masked.value is not None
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
        if visual_plus:
            recovered = hooks._visual_plus_gain_consensus(
                (raw_text, retry_text, mask_text, tight_text), field=field
            )
            if recovered is not None:
                return f"+{recovered}"
        return hooks._GAIN_CROSSCHECK_CONFLICT
    return raw_text


def _resolve_dynamic_skill_row(
    hooks,
    row: dict[str, Any],
) -> tuple[str, NumericCandidate]:
    texts = row["texts"]
    gray_text = texts.get("gray", "")
    gray_candidate = hooks.parse_skill_gain_text(gray_text)
    color_text = texts.get("color", "")
    color_candidate = hooks.parse_gain_text(color_text, field="skill_pt")
    if hooks._skill_gain_needs_review(gray_candidate):
        tight_text = texts.get("tight", "")
        tight = hooks.parse_gain_text(tight_text, field="skill_pt")
        tight_gray = hooks.parse_gain_text(texts.get("tight_gray", ""), field="skill_pt")
        if (
            tight.value is not None
            and 0 < tight.value <= hooks._SINGLE_GAIN_REVIEW_THRESHOLD
            and tight.value == tight_gray.value
        ):
            return tight_text, tight
        return gray_text, gray_candidate
    if gray_candidate.value is not None and gray_candidate.reason != "skill_gain_bare_numeric":
        return gray_text, gray_candidate
    if color_candidate.value is not None:
        return color_text, color_candidate
    tight_text = texts.get("tight", "")
    tight_candidate = hooks.parse_gain_text(tight_text, field="skill_pt")
    if tight_candidate.value is not None:
        return tight_text, tight_candidate
    tight_gray_text = texts.get("tight_gray", "")
    tight_gray_candidate = hooks.parse_gain_text(tight_gray_text, field="skill_pt")
    if tight_gray_candidate.value is not None:
        return tight_gray_text, tight_gray_candidate
    if gray_candidate.value is not None:
        return gray_text, gray_candidate
    mask_text = texts.get("mask", "")
    mask_candidate = hooks.parse_gain_text(mask_text, field="skill_pt")
    if mask_candidate.value is not None:
        return mask_text, mask_candidate
    if row.get("occupancy_plus") is True:
        artifact_match = hooks.re.fullmatch(r"(\d{1,2})\)", hooks._clean(gray_text))
        if artifact_match is not None:
            recovered_text = f"+{artifact_match.group(1)}"
            recovered = hooks.parse_gain_text(recovered_text, field="skill_pt")
            if recovered.value is not None and recovered.value <= 60:
                return recovered_text, recovered
        glow_match = hooks.re.fullmatch(r"(?:4|14|44)(\d{2})", hooks._clean(gray_text))
        if glow_match is not None:
            recovered_text = f"+{glow_match.group(1)}"
            recovered = hooks.parse_gain_text(recovered_text, field="skill_pt")
            if recovered.value is not None and recovered.value <= 60:
                return recovered_text, recovered
    return gray_text or color_text or mask_text, gray_candidate


def _parse_bare_gain_text(hooks, text: str) -> int | None:
    match = hooks.re.fullmatch(r"\d{1,2}", hooks._clean(text))
    if match is None:
        return None
    value = int(match.group(0))
    return value if 0 <= value <= 100 else None


def _visual_plus_gain_consensus(
    hooks,
    texts: Iterable[str],
    *,
    field: str,
) -> int | None:
    """Recover a visually verified gain only when three OCR paths agree."""

    votes: list[int] = []
    for text in texts:
        cleaned = hooks._clean(text)
        match = hooks.re.search(r"(\d{1,2})$", cleaned)
        if match is None:
            continue
        value = int(match.group(1))
        if hooks.parse_gain_text(f"+{value}", field=field).value != value:
            continue
        votes.append(value)
    counts = hooks.Counter(votes)
    winners = [value for value, count in counts.items() if count >= 3]
    if len(winners) != 1:
        return None
    return winners[0]
