"""Corroborate reviewed skill identities across OCR candidates."""
from __future__ import annotations

from typing import Any, Mapping


def _dialog_identity_evidence_accepted(
    *,
    name_ok: bool,
    description_ok: bool,
    full_description_once_ok: bool,
    high_margin_review: bool,
    direct_parser_review: bool = False,
) -> bool:
    return bool(
        (
            name_ok
            and (
                description_ok
                or full_description_once_ok
                or direct_parser_review
            )
        )
        or (
            high_margin_review
            and full_description_once_ok
        )
    )


def _supported_exact(
    candidates: list[dict[str, Any]], expected: str, *, minimum: float, count: int
) -> bool:
    matches = [
        candidate
        for candidate in candidates
        if candidate.get("text") == expected
        and isinstance(candidate.get("confidence"), (int, float))
        and float(candidate["confidence"]) >= minimum
    ]
    return len(matches) >= count


def _supported_contains(
    candidates: list[dict[str, Any]], expected: str, *, minimum: float, count: int
) -> bool:
    matches = [
        candidate
        for candidate in candidates
        if expected in str(candidate.get("text", ""))
        and isinstance(candidate.get("confidence"), (int, float))
        and float(candidate["confidence"]) >= minimum
    ]
    return len(matches) >= count


def _supported_direct_exact_name(
    facade,
    candidates: list[dict[str, Any]], expected: str
) -> bool:
    return facade._supported_exact(
        candidates, expected, minimum=0.80, count=2
    ) or facade._supported_exact_across_variants(
        candidates,
        expected,
        minimum=0.70,
        distinct_variants=3,
    )


def _supported_exact_across_variants(
    candidates: list[dict[str, Any]],
    expected: str,
    *,
    minimum: float,
    distinct_variants: int,
) -> bool:
    variants = {
        str(candidate["variant"])
        for candidate in candidates
        if candidate.get("text") == expected
        and isinstance(candidate.get("variant"), str)
        and isinstance(candidate.get("confidence"), (int, float))
        and not isinstance(candidate.get("confidence"), bool)
        and float(candidate["confidence"]) >= minimum
    }
    return len(variants) >= distinct_variants


def _supported_full_description_once(
    facade,
    expected: str,
    candidates: list[dict[str, Any]],
    *,
    minimum: float,
) -> bool:
    return any(
        facade._full_description_exact(expected, candidate.get("text"))
        and isinstance(candidate.get("confidence"), (int, float))
        and not isinstance(candidate.get("confidence"), bool)
        and float(candidate["confidence"]) >= minimum
        for candidate in candidates
    )


def _supported_multi_page_expected_row(
    facade,
    expected: Mapping[str, Any],
    *,
    name_candidates: list[dict[str, Any]],
    description_candidates: list[dict[str, Any]],
) -> bool:
    expected_description = str(expected.get("description", ""))
    if facade._supported_full_description_once(
        expected_description, description_candidates, minimum=0.70
    ):
        return True

    normalize = lambda value: facade.re.sub(
        r"[\s，,。．.!！?？:：;；]+", "", str(value)
    ).replace("<", "").replace(">", "").casefold()
    expected_compact = normalize(expected_description)
    observed_descriptions = [
        normalize(candidate.get("text"))
        for candidate in description_candidates
        if isinstance(candidate.get("confidence"), (int, float))
        and not isinstance(candidate.get("confidence"), bool)
        and float(candidate["confidence"]) >= 0.70
    ]
    expected_name = expected.get("name")
    if not isinstance(expected_name, str) or not facade._supported_direct_exact_name(
        name_candidates, expected_name
    ):
        return False
    if any(
        min(len(expected_compact), len(observed)) >= 10
        and facade.SequenceMatcher(None, expected_compact, observed).ratio() >= 0.88
        for observed in observed_descriptions
    ):
        return True

    return any(
        facade._common_suffix_length(expected_compact, observed) >= 6
        for observed in observed_descriptions
    )


def _matching_multi_page_expected_indexes(
    facade,
    expected_rows: list[Mapping[str, Any]],
    *,
    name_candidates: list[dict[str, Any]],
    description_candidates: list[dict[str, Any]],
) -> list[int]:
    exact_matches = [
        index
        for index, expected in enumerate(expected_rows)
        if facade._supported_full_description_once(
            str(expected.get("description", "")),
            description_candidates,
            minimum=0.70,
        )
    ]
    if exact_matches:
        return exact_matches

    identity_supported_matches = [
        index
        for index, expected in enumerate(expected_rows)
        if facade._supported_multi_page_expected_row(
            expected,
            name_candidates=name_candidates,
            description_candidates=description_candidates,
        )
    ]
    if identity_supported_matches:
        return identity_supported_matches

    return [
        index
        for index, expected in enumerate(expected_rows)
        if facade._supported_high_similarity_description(
            str(expected.get("description", "")), description_candidates
        )
    ]


def _supported_high_similarity_description(
    facade,
    expected: str, candidates: list[dict[str, Any]]
) -> bool:
    normalize = lambda value: facade.re.sub(
        r"[\s，,。．.!！?？:：;；]+", "", str(value)
    ).replace("<", "").replace(">", "").casefold()
    expected_compact = normalize(expected)
    return any(
        isinstance(candidate.get("confidence"), (int, float))
        and not isinstance(candidate.get("confidence"), bool)
        and float(candidate["confidence"]) >= 0.70
        and min(len(expected_compact), len(normalize(candidate.get("text"))))
        >= 10
        and facade.SequenceMatcher(
            None, expected_compact, normalize(candidate.get("text"))
        ).ratio()
        >= 0.88
        for candidate in candidates
    )


def _common_suffix_length(left: str, right: str) -> int:
    count = 0
    for left_character, right_character in zip(reversed(left), reversed(right)):
        if left_character != right_character:
            break
        count += 1
    return count


def _full_description_exact(facade, expected: Any, observed: Any) -> bool:
    normalize = lambda value: facade.re.sub(
        r"[\s，,。．.!！?？:：;；]+", "", str(value)
    ).replace("<", "").replace(">", "")
    expected_compact = normalize(expected)
    observed_compact = normalize(observed)
    return bool(expected_compact) and expected_compact == observed_compact


def _high_margin_review_enabled(review: Mapping[str, Any]) -> bool:
    confidence = review.get("name_resolution_confidence")
    margin = review.get("name_resolution_margin")
    dimensions = review.get("name_resolution_evidence_dimensions")
    return (
        review.get("name_binding_source") == "unique_high_margin_resolver"
        and isinstance(confidence, (int, float))
        and not isinstance(confidence, bool)
        and float(confidence) >= 0.82
        and isinstance(margin, (int, float))
        and not isinstance(margin, bool)
        and float(margin) >= 0.50
        and isinstance(dimensions, int)
        and not isinstance(dimensions, bool)
        and dimensions >= 3
    )


def _direct_parser_review_enabled(facade, review: Mapping[str, Any]) -> bool:
    confidence = review.get("name_resolution_confidence")
    margin = review.get("name_resolution_margin")
    dimensions = review.get("name_resolution_evidence_dimensions")
    evidence = review.get("name_resolution_evidence")
    required = {"name", "rarity", "icon_color"}
    return (
        review.get("name_binding_source") == "direct_parser_name"
        and isinstance(confidence, (int, float))
        and not isinstance(confidence, bool)
        and float(confidence) >= 0.95
        and isinstance(margin, (int, float))
        and not isinstance(margin, bool)
        and float(margin) >= 0.25
        and isinstance(dimensions, int)
        and not isinstance(dimensions, bool)
        and dimensions >= len(required)
        and isinstance(evidence, facade.Mapping)
        and all(
            isinstance(evidence.get(key), (int, float))
            and not isinstance(evidence.get(key), bool)
            and float(evidence[key]) >= 0.95
            for key in required
        )
    )


def _supported_catalog_alias_name(
    facade,
    candidates: list[dict[str, Any]],
    review: Mapping[str, Any],
) -> bool:
    confidence = review.get("name_resolution_confidence")
    margin = review.get("name_resolution_margin")
    dimensions = review.get("name_resolution_evidence_dimensions")
    evidence = review.get("name_resolution_evidence")
    required = {"name", "description", "cost", "rarity", "icon_color"}
    if not (
        review.get("name_binding_source") == "catalog_corroborated_ocr_alias"
        and isinstance(confidence, (int, float))
        and not isinstance(confidence, bool)
        and float(confidence) >= 0.95
        and isinstance(margin, (int, float))
        and not isinstance(margin, bool)
        and float(margin) >= 0.25
        and isinstance(dimensions, int)
        and not isinstance(dimensions, bool)
        and dimensions >= len(required)
        and isinstance(evidence, facade.Mapping)
        and all(
            isinstance(evidence.get(key), (int, float))
            and not isinstance(evidence.get(key), bool)
            and float(evidence[key]) >= 0.95
            for key in required
        )
    ):
        return False
    aliases = review.get("observed_name_aliases")
    if not isinstance(aliases, list):
        return False
    trusted = {
        alias.get("text")
        for alias in aliases
        if isinstance(alias, facade.Mapping)
        and isinstance(alias.get("text"), str)
        and alias.get("text")
        and isinstance(alias.get("confidence"), (int, float))
        and not isinstance(alias.get("confidence"), bool)
        and float(alias["confidence"]) >= 0.45
    }
    return any(
        facade._supported_exact(candidates, alias, minimum=0.40, count=2)
        for alias in trusted
    )


def _compact(facade, text: Any) -> str:
    return facade.re.sub(r"\s+", "", str(text))


def _description_token_matches(facade, expected: Any, observed: Any) -> bool:
    punctuation = str.maketrans({"：": ":", "，": ":", ",": ":"})
    expected_compact = facade._compact(expected).translate(punctuation)
    observed_compact = facade._compact(observed).translate(punctuation)
    return bool(expected_compact) and expected_compact in observed_compact


def _description_token_supported(
    facade,
    expected: Any, candidates: Any, *, minimum: float = 0.80
) -> bool:
    if not isinstance(candidates, list):
        return False
    usable = [
        candidate
        for candidate in candidates
        if isinstance(candidate, facade.Mapping)
        and isinstance(candidate.get("text"), str)
        and isinstance(candidate.get("confidence"), (int, float))
        and not isinstance(candidate.get("confidence"), bool)
        and float(candidate["confidence"]) >= minimum
    ]
    full_matches = [
        candidate
        for candidate in usable
        if facade._description_token_matches(expected, candidate["text"])
    ]
    if len(full_matches) >= 2:
        return True
    punctuation = str.maketrans({"：": ":", "，": ":", ",": ":"})
    expected_compact = facade._compact(expected).translate(punctuation)
    qualifier = expected_compact.rsplit(":", 1)[-1]
    qualifier_support = [
        candidate
        for candidate in usable
        if qualifier and qualifier in facade._compact(candidate["text"]).translate(punctuation)
    ]
    return len(full_matches) == 1 and len(qualifier_support) >= 2
