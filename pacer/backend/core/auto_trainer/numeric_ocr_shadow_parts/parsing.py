"""Normalize numeric text, reconcile candidate values and preprocess OCR images."""
from __future__ import annotations

from typing import Any, Iterable, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..numeric_ocr_shadow import NumericCandidate, NumericReconciliation


def _clean(text: str) -> str:
    return (
        str(text or "")
        .replace("／", "/")
        .replace("﹨", "/")
        .replace("，", ",")
        .replace(" ", "")
    )


def _remove_glued_suffix(value: int, upper_bound: int) -> tuple[int, bool]:
    if value <= upper_bound:
        return value, False
    raw = str(value)
    # OCR often glues a one-character grade/icon to the current value.  Keep
    # the longest prefix that is still a legal current value.
    for suffix_len in range(1, len(raw)):
        prefix = int(raw[:-suffix_len])
        if 0 <= prefix <= upper_bound:
            return prefix, True
    return value, False


def parse_numeric_text(
    hooks,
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

    cleaned = hooks._clean(text)
    if field == "pt":
        values = [int(item) for item in hooks._NUMBER_RE.findall(cleaned)]
        values = [item for item in values if 0 <= item <= 3000]
        if not values:
            return hooks.NumericCandidate("unknown", text, None, None, "pt_not_found")
        return hooks.NumericCandidate("unknown", text, values[-1], None, "pt_value")

    if field != "stat" or expected_upper is None or expected_upper < 0:
        return hooks.NumericCandidate("unknown", text, None, None, "invalid_field_spec")

    matches = list(hooks._PAIR_RE.finditer(cleaned))
    if not matches:
        matches = list(hooks._OCR_BOUND_RE.finditer(cleaned))
    if not matches:
        return hooks.NumericCandidate("unknown", text, None, None, "stat_pair_not_found")
    match = matches[-1]
    raw_value = int(match.group("value"))
    upper_bound = int(match.group("upper"))
    if upper_bound != expected_upper:
        return hooks.NumericCandidate("unknown", text, None, upper_bound, "upper_bound_mismatch")
    value, glued = hooks._remove_glued_suffix(raw_value, upper_bound)
    alternatives: list[int] = []
    if raw_value > upper_bound:
        raw = str(raw_value)
        for suffix_len in range(1, len(raw)):
            alternatives.append(int(raw[:-suffix_len]))
            alternatives.append(int(raw[suffix_len:]))
        alternatives = [item for item in alternatives if 0 <= item <= upper_bound]
        alternatives = list(dict.fromkeys(alternatives))
    if value < 0 or value > upper_bound:
        return hooks.NumericCandidate("unknown", text, None, upper_bound, "value_out_of_range")
    return hooks.NumericCandidate(
        "unknown",
        text,
        value,
        upper_bound,
        "glued_suffix_removed" if glued else "structural_pair",
        tuple(alternatives),
    )


def parse_gain_text(hooks, text: str, *, field: str) -> NumericCandidate:
    """Parse one gain column, summing explicit ``+N`` components."""

    cleaned = hooks._clean(text)
    if "+" not in cleaned:
        return hooks.NumericCandidate("unknown", text, None, None, "gain_plus_not_found")
    # A column contains at most two explicit, one-to-three-digit gain rows.
    # Do not truncate a four-digit current attribute or discard one large row.
    tokens = hooks.re.findall(r"\+[0-9]{1,3}(?![0-9])", cleaned)
    residue = hooks.re.sub(r"\+[0-9]{1,3}(?![0-9])", "", cleaned)
    if not 1 <= len(tokens) <= 2 or hooks.re.search(r"[0-9+]", residue):
        return hooks.NumericCandidate("unknown", text, None, None, "gain_not_found")
    numbers = [int(token[1:]) for token in tokens]
    return hooks.NumericCandidate("unknown", text, sum(numbers), None, "gain_components" if len(numbers) > 1 else "gain_value")


def parse_skill_gain_text(hooks, text: str) -> NumericCandidate:
    """Parse a skill-point gain, allowing one bare digit-only gray token.

    The allowance is intentionally separate from :func:`parse_gain_text` and
    is used only after the skill-point capsule has been isolated and rendered
    through the gray-first path.  Text containing multiple numeric tokens or
    an out-of-range value remains rejected.
    """

    explicit = hooks.parse_gain_text(text, field="skill_pt")
    if explicit.value is not None:
        return explicit
    cleaned = hooks._clean(text)
    match = hooks.re.fullmatch(r"(\d{1,2})", cleaned)
    if match is None:
        return hooks.NumericCandidate("unknown", text, None, None, "skill_gain_plus_not_found")
    value = int(match.group(1))
    if value > 60:
        return hooks.NumericCandidate("unknown", text, None, None, "skill_gain_out_of_range")
    return hooks.NumericCandidate("unknown", text, value, None, "skill_gain_bare_numeric")


def reconcile_numeric_candidates(hooks, candidates: Iterable[NumericCandidate]) -> NumericReconciliation:
    valid = [candidate for candidate in candidates if candidate.value is not None or candidate.alternatives]
    if not valid:
        return hooks.NumericReconciliation("abstain", None, None, "no_valid_candidate")
    candidate_sets = []
    for candidate in valid:
        values = set(candidate.alternatives)
        if candidate.value is not None:
            values.add(candidate.value)
        candidate_sets.append({(value, candidate.upper_bound) for value in values})
    keys = set.intersection(*candidate_sets)
    if len(keys) == 1:
        value, upper_bound = next(iter(keys))
        return hooks.NumericReconciliation("accepted", value, upper_bound, "engines_agree")
    primary_counts = hooks.Counter(
        (candidate.value, candidate.upper_bound)
        for candidate in valid
        if candidate.value is not None
    )
    if primary_counts:
        best_key, best_count = primary_counts.most_common(1)[0]
        tied = sum(1 for count in primary_counts.values() if count == best_count)
        if best_count >= 2 and tied == 1:
            value, upper_bound = best_key
            return hooks.NumericReconciliation("accepted", value, upper_bound, "engine_majority")
    if len(valid) == 1 and valid[0].value is not None:
        return hooks.NumericReconciliation(
            "accepted", valid[0].value, valid[0].upper_bound, "single_structural_candidate"
        )
    return hooks.NumericReconciliation("conflict", None, None, "valid_values_conflict")


def build_numeric_preprocess_variants(hooks, image: Any) -> tuple[str, ...]:
    """Return the bounded preprocessing schedule used by numeric shadow OCR."""

    return hooks._PREPROCESS_VARIANTS


def preprocess_numeric_image(hooks, image: Any, variant: str) -> np.ndarray:
    """Apply one bounded numeric preprocessing variant."""

    if variant not in hooks._PREPROCESS_VARIANTS:
        raise ValueError("numeric_preprocess_variant_invalid")
    array = hooks.np.asarray(image)
    if array.ndim == 3:
        gray = hooks.cv2.cvtColor(array, hooks.cv2.COLOR_BGR2GRAY)
    elif array.ndim == 2:
        gray = array.astype(hooks.np.uint8, copy=False)
    else:
        raise ValueError("numeric_image_shape_invalid")
    if variant == "gray_up2":
        prepared = gray
    elif variant == "contrast_up2":
        prepared = hooks.cv2.convertScaleAbs(gray, alpha=1.6, beta=-48)
    else:
        prepared = hooks.cv2.threshold(gray, 0, 255, hooks.cv2.THRESH_BINARY + hooks.cv2.THRESH_OTSU)[1]
    return hooks.cv2.resize(prepared, None, fx=2, fy=2, interpolation=hooks.cv2.INTER_CUBIC)
