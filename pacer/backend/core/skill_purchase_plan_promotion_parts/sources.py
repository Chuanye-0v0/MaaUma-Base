"""Select complete source rows, validate resource evidence and hash bindings."""
from __future__ import annotations

from typing import Any, Mapping


def _validate_resource_checks(checks: Mapping[str, Any]) -> None:
    expected = {
        "uses_skill_points_only": True,
        "uses_carrots": False,
        "uses_clocks": False,
        "uses_paid_currency": False,
    }
    if any(checks.get(key) is not value for key, value in expected.items()):
        raise ValueError("planner_resource_checks_invalid")


def _required_nonempty_string(mapping: Mapping[str, Any], key: str) -> str:
    value = mapping.get(key)
    if not isinstance(value, str) or not value:
        raise ValueError(f"required_string_missing:{key}")
    return value


def _normalized_source_binding(source: Mapping[str, Any], item_id: str) -> dict[str, Any]:
    source_page = source.get("source_page")
    page_index = source.get("page_index")
    row_index = source.get("row_index")
    row_bbox = source.get("row_bbox")
    if not isinstance(source_page, str) or not source_page:
        raise ValueError(f"source_page_invalid:{item_id}")
    if not isinstance(page_index, int) or isinstance(page_index, bool) or page_index < 0:
        raise ValueError(f"source_page_index_invalid:{item_id}")
    if not isinstance(row_index, int) or isinstance(row_index, bool) or row_index < 0:
        raise ValueError(f"source_row_index_invalid:{item_id}")
    if (
        not isinstance(row_bbox, list)
        or len(row_bbox) != 4
        or not all(
            isinstance(value, int) and not isinstance(value, bool)
            for value in row_bbox
        )
        or row_bbox[2] <= row_bbox[0]
        or row_bbox[3] <= row_bbox[1]
    ):
        raise ValueError(f"source_row_bbox_invalid:{item_id}")
    return {
        "source_page": source_page,
        "page_index": page_index,
        "row_index": row_index,
        "row_bbox": list(row_bbox),
    }


def _bboxes_overlap(left: list[int], right: list[int]) -> bool:
    return (
        min(left[2], right[2]) > max(left[0], right[0])
        and min(left[3], right[3]) > max(left[1], right[1])
    )


def _is_positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _validate_target_row(hooks, row: Mapping[str, Any]) -> None:
    exact = {
        "name": hooks.TARGET_NAME,
        "rarity": "normal",
        "acquired": False,
        "hint_level": None,
        "discount_percent": 30,
        "cost": hooks.TARGET_COST,
        "plus_available": True,
        "minus_state": "disabled",
    }
    for field, expected in exact.items():
        if row.get(field) != expected:
            raise ValueError(f"target_row_{field}_mismatch")
    unknown = row.get("unknown_reason")
    if not isinstance(unknown, list) or unknown:
        raise ValueError("target_row_has_unknown_reason")
    description = row.get("description")
    if not isinstance(description, str) or "中距离" not in hooks.re.sub(r"\s+", "", description):
        raise ValueError("target_row_distance_description_mismatch")


def _find_corroboration(hooks, database: Mapping[str, Any]) -> Mapping[str, Any]:
    skills = database.get("skills")
    if not isinstance(skills, list):
        raise ValueError("external_skills_invalid")
    matches = [
        item
        for item in skills
        if isinstance(item, hooks.Mapping)
        and item.get("name") == hooks.TARGET_NAME
        and item.get("rare") == "ノーマル"
        and item.get("db_id") == "200722"
        and item.get("icon_id") == "20011"
        and item.get("type") == 7
    ]
    if len(matches) != 1:
        raise ValueError("external_corroboration_mismatch")
    return matches[0]


def _unique_source(hooks, item: Mapping[str, Any]) -> Mapping[str, Any]:
    evidence = item.get("source_evidence")
    if not isinstance(evidence, list) or len(evidence) != 1:
        raise ValueError("source_evidence_not_unique")
    return hooks._require_mapping(evidence[0], "source_evidence_item")


def _select_unique_planner_candidate(
    hooks,
    candidates: list[Any], item_id: str
) -> Mapping[str, Any]:
    """Coalesce only semantically identical overlap observations.

    Continuous-scroll capture may emit the same complete skill on adjacent
    pages.  Every field other than ``source_evidence`` must remain exactly
    equal; otherwise the ambiguity stays fail-closed.
    """

    matches = [
        candidate
        for candidate in candidates
        if isinstance(candidate, hooks.Mapping) and candidate.get("skill_id") == item_id
    ]
    if not matches:
        raise ValueError(f"planner_candidate_not_unique:{item_id}")
    baseline = {
        key: value for key, value in matches[0].items() if key != "source_evidence"
    }
    merged = hooks.deepcopy(dict(matches[0]))
    merged_evidence = merged.get("source_evidence")
    if not isinstance(merged_evidence, list) or not merged_evidence:
        raise ValueError(f"planner_candidate_source_invalid:{item_id}")
    for candidate in matches[1:]:
        semantic = {
            key: value for key, value in candidate.items() if key != "source_evidence"
        }
        if semantic != baseline:
            raise ValueError(f"planner_candidate_conflict:{item_id}")
        evidence = candidate.get("source_evidence")
        if not isinstance(evidence, list) or not evidence:
            raise ValueError(f"planner_candidate_source_invalid:{item_id}")
        merged_evidence.extend(hooks.deepcopy(evidence))
    return merged


def _batch_plan_source(hooks, batch_plan: Any, item_id: str) -> Mapping[str, Any] | None:
    if not isinstance(batch_plan, hooks.Mapping) or not isinstance(batch_plan.get("items"), list):
        return None
    matches = [row for row in batch_plan["items"] if isinstance(row, hooks.Mapping) and row.get("action_id") == item_id]
    return matches[0] if len(matches) == 1 else None


def _select_complete_source_row(
    hooks,
    item: Mapping[str, Any],
    parser_rows: list[Any],
    item_id: str,
    *,
    planned_source: Mapping[str, Any] | None = None,
) -> tuple[dict[str, Any], Mapping[str, Any]]:
    """Choose one deterministic complete row from an overlapping capture.

    Overlap capture intentionally observes some skills on adjacent pages.  A
    fragment can never authorize a purchase; equivalent complete rows may.
    """

    evidence = item.get("source_evidence")
    if not isinstance(evidence, list) or not evidence:
        raise ValueError("source_evidence_not_unique")
    candidates: list[tuple[dict[str, Any], Mapping[str, Any]]] = []
    seen_sources: set[str] = set()
    for raw in evidence:
        source = hooks._require_mapping(raw, "source_evidence_item")
        if source.get("fragment_only") is True or source.get("row_index") is None:
            continue
        normalized = hooks._normalized_source_binding(source, item_id)
        source_sha = hooks._canonical_sha(normalized)
        if source_sha in seen_sources:
            raise ValueError("source_evidence_duplicate")
        seen_sources.add(source_sha)
        matched_rows = [
            row
            for row in parser_rows
            if isinstance(row, hooks.Mapping)
            and hooks._has_single_matching_source(row, source)
        ]
        if len(matched_rows) != 1:
            raise ValueError(f"parser_row_not_unique:{item_id}")
        row = matched_rows[0]
        if "row_partially_visible" in set(row.get("unknown_reason") or []):
            continue
        candidates.append((normalized, row))
    # The batch planner already chose the executable full-row evidence.  A
    # merged parser row can also retain a clipped source with its own bbox;
    # promotion must bind the same observation rather than the earlier clip.
    if planned_source is not None:
        planned_candidates = [pair for pair in candidates if hooks._same_source(pair[0], planned_source)]
        if planned_candidates:
            candidates = planned_candidates
    if not candidates:
        raise ValueError(f"parser_complete_row_missing:{item_id}")
    return min(
        candidates,
        key=lambda pair: (
            pair[0]["page_index"],
            pair[0]["row_index"],
            pair[0]["source_page"],
        ),
    )


def _same_source(left: Mapping[str, Any], right: Mapping[str, Any]) -> bool:
    return all(
        left.get(field) == right.get(field)
        for field in ("source_page", "page_index", "row_index", "row_bbox")
    )


def _has_matching_unique_source(
    hooks,
    item: Mapping[str, Any], candidate_source: Mapping[str, Any]
) -> bool:
    evidence = item.get("source_evidence")
    return (
        isinstance(evidence, list)
        and len(evidence) == 1
        and isinstance(evidence[0], hooks.Mapping)
        and hooks._same_source(evidence[0], candidate_source)
    )


def _has_single_matching_source(
    hooks,
    item: Mapping[str, Any], candidate_source: Mapping[str, Any]
) -> bool:
    evidence = item.get("source_evidence")
    if not isinstance(evidence, list):
        return False
    matches = [
        raw
        for raw in evidence
        if isinstance(raw, hooks.Mapping) and hooks._same_source(raw, candidate_source)
    ]
    return len(matches) == 1


def _require_mapping(hooks, mapping: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    if not isinstance(mapping, hooks.Mapping):
        raise ValueError(f"{name}_invalid")
    return mapping


def _required_mapping(hooks, mapping: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    return hooks._require_mapping(mapping.get(key), key)


def _confidence_at_least(value: Any, minimum: float) -> bool:
    return (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and 0.0 <= float(value) <= 1.0
        and float(value) >= minimum
    )


def _canonical_sha(hooks, value: Any) -> str:
    payload = hooks.json.dumps(
        value,
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")
    return hooks.hashlib.sha256(payload).hexdigest()
