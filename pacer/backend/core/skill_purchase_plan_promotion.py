"""Current-run-scoped promotion for a final skill purchase plan.

The promoter is deliberately narrow.  It corroborates one already parsed row
and emits a U1-bound plan without changing global catalog verification state.
It performs no OCR, ADB, file I/O, or device action.
"""

from __future__ import annotations

import hashlib
import json
import re
from copy import deepcopy
from typing import Any, Mapping

from core.skill_batch_purchase import (
    build_skill_batch_plan,
    build_skill_inventory_packet,
    project_ai_skill_actions,
    select_local_skill_action_ids,
    validate_skill_batch_plan,
)


def _load_parts():
    """Resolve sibling implementations even when a filename loader selected another backend."""
    from importlib import import_module
    from pathlib import Path
    import sys
    from types import ModuleType

    directory = Path(__file__).resolve().parent
    root = "core"
    if directory not in map(Path, getattr(sys.modules.get(root), "__path__", ())):
        # The public backend can own core. Give relative imports a private root
        # pointing at this checkout without changing sys.path or the public core.
        root = f"_pacer_split_core_{hash(directory):x}"
        package = ModuleType(root)
        package.__path__ = [str(directory)]
        sys.modules.setdefault(root, package)
    parts = import_module(f"{root}.skill_purchase_plan_promotion_parts")
    hooks = import_module(f"{root}.auto_trainer._split_hooks").ModuleHooks(globals())
    return parts, hooks


_parts, _hooks = _load_parts()

_validate_resource_checks = _parts.sources._validate_resource_checks
_required_nonempty_string = _parts.sources._required_nonempty_string
_normalized_source_binding = _parts.sources._normalized_source_binding
_bboxes_overlap = _parts.sources._bboxes_overlap
_is_positive_int = _parts.sources._is_positive_int
_same_source = _parts.sources._same_source
_confidence_at_least = _parts.sources._confidence_at_least


TARGET_SKILL_ID = "tempo_up"
TARGET_NAME = "加快节奏"
TARGET_COST = 112
INITIAL_SKILL_POINTS = 2119
EXPECTED_REMAINING = INITIAL_SKILL_POINTS - TARGET_COST
MIN_IDENTITY_CONFIDENCE = 0.90
GENERIC_MIN_IDENTITY_CONFIDENCE = 0.88
GENERIC_MIN_IDENTITY_MARGIN = 0.10
GENERIC_MIN_IDENTITY_DIMENSIONS = 3
GENERIC_HIGH_MARGIN_IDENTITY_CONFIDENCE = 0.82
GENERIC_HIGH_MARGIN_IDENTITY_MARGIN = 0.50
GENERIC_EXACT_NAME_REBIND_CONFIDENCE = 0.80
CATALOG_ALIAS_MIN_OCR_CONFIDENCE = 0.45
CATALOG_ALIAS_MIN_IDENTITY_MARGIN = 0.25
CURRENT_RUN_FUZZY_MIN_OCR_CONFIDENCE = 0.25
CURRENT_RUN_FUZZY_REQUIRED_EVIDENCE = {
    "name",
    "cost",
    "rarity",
    "icon_color",
}
CATALOG_ALIAS_REQUIRED_EVIDENCE = {
    "name",
    "description",
    "cost",
    "rarity",
    "icon_color",
}
NORMAL_EXTERNAL_RARITY = "\u30ce\u30fc\u30de\u30eb"
GOLD_EXTERNAL_RARITY = "\u30ec\u30a2"
SUPPORTED_EXTERNAL_RARITIES = {
    "normal": NORMAL_EXTERNAL_RARITY,
    "gold": GOLD_EXTERNAL_RARITY,
}


def promote_current_final_skill_plan(
    *,
    report: Mapping[str, Any],
    build_context: Mapping[str, Any],
    external_skill_db: Mapping[str, Any],
    source_report_sha256: str,
    session_id: str,
    capture_batch_id: str,
) -> dict[str, Any]:
    """Return one fail-closed current-run plan plus reviewed-row binding."""
    return _parts.current.promote_current_final_skill_plan(
        _hooks, report=report, build_context=build_context, external_skill_db=external_skill_db,
        source_report_sha256=source_report_sha256, session_id=session_id,
        capture_batch_id=capture_batch_id,
    )


def promote_planner_final_skill_plan(
    *, report: Mapping[str, Any], build_context: Mapping[str, Any],
    external_skill_db: Mapping[str, Any], source_report_sha256: str,
    session_id: str, capture_batch_id: str,
) -> dict[str, Any]:
    return _parts.batches.promote_planner_final_skill_plan(
        _hooks, report=report, build_context=build_context, external_skill_db=external_skill_db,
        source_report_sha256=source_report_sha256, session_id=session_id,
        capture_batch_id=capture_batch_id,
    )


def promote_local_auto_skill_batch_plan(
    *, report: Mapping[str, Any], build_context: Mapping[str, Any],
    batch_plan: Mapping[str, Any], external_skill_db: Mapping[str, Any],
    source_report_sha256: str, session_id: str, capture_batch_id: str,
) -> dict[str, Any]:
    """Promote the exact existing local-auto set, without inventing a build."""
    return _parts.batches.promote_local_auto_skill_batch_plan(
        _hooks, report=report, build_context=build_context, batch_plan=batch_plan,
        external_skill_db=external_skill_db, source_report_sha256=source_report_sha256,
        session_id=session_id, capture_batch_id=capture_batch_id,
    )


def promote_advisor_skill_batch_plan(
    *, report: Mapping[str, Any], build_context: Mapping[str, Any],
    batch_plan: Mapping[str, Any], advisor_response: Mapping[str, Any],
    external_skill_db: Mapping[str, Any], source_report_sha256: str,
    session_id: str, capture_batch_id: str,
) -> dict[str, Any]:
    """Promote only SHA-bound advisor actions already allowed by this inventory."""
    return _parts.batches.promote_advisor_skill_batch_plan(
        _hooks, report=report, build_context=build_context, batch_plan=batch_plan,
        advisor_response=advisor_response, external_skill_db=external_skill_db,
        source_report_sha256=source_report_sha256, session_id=session_id,
        capture_batch_id=capture_batch_id,
    )


def _source_auto_included_rows(
    report: Mapping[str, Any], candidate: Mapping[str, Any],
    *, legacy_source_policy: bool = False, source_policy: str = "live_name_bound_v3",
) -> list[dict[str, Any]]:
    """Use the existing trusted lower map and complete current source rows."""
    return _parts.batches._source_auto_included_rows(
        _hooks, report, candidate, legacy_source_policy=legacy_source_policy,
        source_policy=source_policy,
    )


def build_single_page_local_auto_skill_batch(*, report: Mapping[str, Any]) -> dict[str, Any]:
    """Replan one <=5-row batch from this captured subset, not an all-skills claim."""
    return _parts.batches.build_single_page_local_auto_skill_batch(_hooks, report=report)


def _build_single_page_local_auto_skill_batch(
    *, report: Mapping[str, Any], source_policy: str | None,
) -> dict[str, Any]:
    return _parts.batches._build_single_page_local_auto_skill_batch(
        _hooks, report=report, source_policy=source_policy,
    )


def validate_local_auto_skill_batch_inputs(
    *, report: Mapping[str, Any], build_context: Mapping[str, Any],
    batch_plan: Mapping[str, Any],
) -> None:
    """Replay the existing inventory/local selector contract without actions."""
    return _parts.batches.validate_local_auto_skill_batch_inputs(
        _hooks, report=report, build_context=build_context, batch_plan=batch_plan,
    )


def _promote_planner_final_skill_plan(
    *,
    report: Mapping[str, Any],
    build_context: Mapping[str, Any],
    external_skill_db: Mapping[str, Any],
    source_report_sha256: str,
    session_id: str,
    capture_batch_id: str,
    local_auto_batch: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Promote every safe planner purchase with per-row current-run bindings.

    This generic path deliberately supports only normal-rarity rows for which
    the planner emitted verified type/rarity metadata.  The APK database is
    identity corroboration only; its opaque ``type`` value is never converted
    into planner semantics.
    """
    return _parts.planner._promote_planner_final_skill_plan(
        _hooks, report=report, build_context=build_context, external_skill_db=external_skill_db,
        source_report_sha256=source_report_sha256, session_id=session_id,
        capture_batch_id=capture_batch_id, local_auto_batch=local_auto_batch,
    )


def _validate_identity_binding(binding: Mapping[str, Any], item_id: str) -> None:
    return _parts.identity._validate_identity_binding(_hooks, binding, item_id)


def _live_name_binding_source(binding: Mapping[str, Any], row: Mapping[str, Any]) -> str:
    """The same existing name contract gates selection and final promotion."""
    return _parts.identity._live_name_binding_source(_hooks, binding, row)


def _high_margin_identity_binding(binding: Mapping[str, Any]) -> bool:
    return _parts.identity._high_margin_identity_binding(_hooks, binding)


def _catalog_corroborated_alias_binding(binding: Mapping[str, Any]) -> bool:
    return _parts.identity._catalog_corroborated_alias_binding(_hooks, binding)


def _current_run_fuzzy_identity_binding(binding: Mapping[str, Any]) -> bool:
    return _parts.identity._current_run_fuzzy_identity_binding(_hooks, binding)


def _current_run_multi_evidence_identity_binding(
    binding: Mapping[str, Any],
) -> bool:
    return _parts.identity._current_run_multi_evidence_identity_binding(_hooks, binding)


def _validate_generic_row(
    row: Mapping[str, Any], purchase: Mapping[str, Any], candidate: Mapping[str, Any]
) -> None:
    return _parts.identity._validate_generic_row(_hooks, row, purchase, candidate)


def _description_binding_token(row: Mapping[str, Any], item_id: str) -> str:
    return _parts.identity._description_binding_token(_hooks, row, item_id)


def _review_hint_confidence(row: Mapping[str, Any]) -> float:
    return _parts.identity._review_hint_confidence(_hooks, row)


def _reviewed_name_aliases(
    row: Mapping[str, Any],
    *,
    min_confidence: float = 0.60,
) -> list[dict[str, Any]]:
    return _parts.identity._reviewed_name_aliases(_hooks, row, min_confidence=min_confidence)


def _find_generic_corroboration(
    database: Mapping[str, Any],
    *,
    name: str,
    rarity: str,
    allow_inherited_unique_rarity: bool = False,
) -> Mapping[str, Any]:
    return _parts.identity._find_generic_corroboration(
        _hooks, database, name=name, rarity=rarity,
        allow_inherited_unique_rarity=allow_inherited_unique_rarity,
    )


def _find_generic_alias_corroboration(
    database: Mapping[str, Any],
    *,
    aliases: list[str],
    rarity: str,
) -> Mapping[str, Any]:
    return _parts.identity._find_generic_alias_corroboration(_hooks, database, aliases=aliases, rarity=rarity)


def _validate_target_row(row: Mapping[str, Any]) -> None:
    return _parts.sources._validate_target_row(_hooks, row)


def _find_corroboration(database: Mapping[str, Any]) -> Mapping[str, Any]:
    return _parts.sources._find_corroboration(_hooks, database)


def _unique_source(item: Mapping[str, Any]) -> Mapping[str, Any]:
    return _parts.sources._unique_source(_hooks, item)


def _select_unique_planner_candidate(
    candidates: list[Any], item_id: str
) -> Mapping[str, Any]:
    """Coalesce only semantically identical overlap observations.

    Continuous-scroll capture may emit the same complete skill on adjacent
    pages.  Every field other than ``source_evidence`` must remain exactly
    equal; otherwise the ambiguity stays fail-closed.
    """
    return _parts.sources._select_unique_planner_candidate(_hooks, candidates, item_id)


def _batch_plan_source(batch_plan: Any, item_id: str) -> Mapping[str, Any] | None:
    return _parts.sources._batch_plan_source(_hooks, batch_plan, item_id)


def _select_complete_source_row(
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
    return _parts.sources._select_complete_source_row(
        _hooks, item, parser_rows, item_id, planned_source=planned_source,
    )


def _has_matching_unique_source(
    item: Mapping[str, Any], candidate_source: Mapping[str, Any]
) -> bool:
    return _parts.sources._has_matching_unique_source(_hooks, item, candidate_source)


def _has_single_matching_source(
    item: Mapping[str, Any], candidate_source: Mapping[str, Any]
) -> bool:
    return _parts.sources._has_single_matching_source(_hooks, item, candidate_source)


def _require_mapping(mapping: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    return _parts.sources._require_mapping(_hooks, mapping, name)


def _required_mapping(mapping: Mapping[str, Any], key: str) -> Mapping[str, Any]:
    return _parts.sources._required_mapping(_hooks, mapping, key)


def _canonical_sha(value: Any) -> str:
    return _parts.sources._canonical_sha(_hooks, value)


__all__ = [
    "EXPECTED_REMAINING",
    "INITIAL_SKILL_POINTS",
    "TARGET_COST",
    "TARGET_NAME",
    "TARGET_SKILL_ID",
    "promote_current_final_skill_plan",
    "promote_planner_final_skill_plan",
]
