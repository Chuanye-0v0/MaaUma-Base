"""Validate card metadata and template references in a support deck manifest."""
from __future__ import annotations

from pathlib import Path
from typing import Any
from .models import (
    REQUIRED_SUPPORT_CARD_FIELDS,
    SUPPORT_CARD_FIELD_ALIASES,
    SUPPORT_DECK_SCHEMA_VERSION,
)


def _validate_manifest(matcher,
    payload: dict[str, Any],
    *,
    manifest_dir: str | Path | None = None,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    annotation_todos: list[dict[str, Any]] = []

    if payload.get("schema_version") != SUPPORT_DECK_SCHEMA_VERSION:
        errors.append("schema_version_invalid")

    cards = payload.get("cards")
    if not isinstance(cards, list):
        errors.append("cards_not_list")
        cards = []

    base_dir = Path(manifest_dir) if manifest_dir is not None else Path.cwd()
    card_template_paths: set[Path] = set()
    non_support_template_paths: set[Path] = set()

    def resolve_template_path(template_path: str) -> Path:
        path = Path(template_path)
        if not path.is_absolute():
            path = base_dir / path
        return path.resolve()

    def entry_template_paths(entry: dict[str, Any]) -> list[str]:
        paths: list[str] = []
        primary_path = entry.get("avatar_template_path")
        if isinstance(primary_path, str) and primary_path:
            paths.append(primary_path)
        extra_paths = entry.get("template_paths")
        if isinstance(extra_paths, list):
            paths.extend(path for path in extra_paths if isinstance(path, str) and path)
        return paths

    def is_npc_namespace(template_path: str) -> bool:
        return "npc_live" in {part.lower() for part in Path(template_path).parts}

    seen_card_ids: set[str] = set()
    for index, entry in enumerate(cards):
        prefix = f"cards[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{prefix}.not_object")
            continue

        for field in REQUIRED_SUPPORT_CARD_FIELDS:
            aliases = SUPPORT_CARD_FIELD_ALIASES.get(field, (field,))
            if not any(alias in entry for alias in aliases):
                errors.append(f"{prefix}.missing_{field}")

        card_id = str(entry.get("card_id") or "")
        if not card_id:
            errors.append(f"{prefix}.card_id_empty")
        elif card_id in seen_card_ids:
            errors.append(f"{prefix}.duplicate_card_id:{card_id}")
        seen_card_ids.add(card_id)

        template_path = entry.get("avatar_template_path")
        awaiting_avatar_capture = (
            entry.get("manual_status") == "planned_unverified"
            and entry.get("avatar_template_status") == "pending_live_sample"
        )
        if not isinstance(template_path, str) or not template_path:
            if awaiting_avatar_capture:
                warnings.append(f"{prefix}.avatar_template_pending_capture")
            else:
                errors.append(f"{prefix}.avatar_template_path_empty")
        else:
            resolved = resolve_template_path(template_path)
            if not resolved.is_file():
                errors.append(f"{prefix}.avatar_template_path_missing:{template_path}")

        for path in entry_template_paths(entry):
            resolved = resolve_template_path(path)
            if not resolved.is_file():
                errors.append(f"{prefix}.template_path_missing:{path}")
                continue
            card_template_paths.add(resolved)
            if entry.get("manual_status") == "verified" and is_npc_namespace(path):
                errors.append(f"{prefix}.verified_template_in_npc_namespace")

        stat_bonuses = matcher._first_present(entry, "stat_bonuses")
        event_names = matcher._first_present(entry, "event_names")
        skill_hints = matcher._first_present(entry, "skill_hints")
        if not isinstance(stat_bonuses, (dict, list, str)):
            errors.append(f"{prefix}.stat_bonuses_invalid")
        if not isinstance(event_names, list):
            errors.append(f"{prefix}.event_names_not_list")
        if not isinstance(skill_hints, list):
            errors.append(f"{prefix}.skill_hints_not_list")

        character_id = str(entry.get("character_id") or "unknown")
        display_name = str(matcher._first_present(entry, "card_name") or "")
        card_type = str(matcher._first_present(entry, "type") or "unknown")
        if card_type == "unknown" or display_name == "" or display_name.startswith("unknown_"):
            annotation_todos.append(
                {
                    "card_id": card_id,
                    "display_name": matcher._display_name_or_unknown_label(
                        card_id=card_id,
                        display_name=display_name,
                    ),
                    "avatar_template_path": str(template_path or ""),
                    "missing_fields": [
                        field
                        for field, is_missing in (
                            ("card_name", display_name == "" or display_name.startswith("unknown_")),
                            ("type", card_type == "unknown"),
                        )
                        if is_missing
                    ],
                }
            )

    non_support_entities = payload.get("non_support_entities", [])
    if not isinstance(non_support_entities, list):
        errors.append("non_support_entities_not_list")
        non_support_entities = []
    seen_entity_ids: set[str] = set()
    for index, entry in enumerate(non_support_entities):
        prefix = f"non_support_entities[{index}]"
        if not isinstance(entry, dict):
            errors.append(f"{prefix}.not_object")
            continue

        entity_id = str(entry.get("entity_id") or "")
        if not entity_id:
            errors.append(f"{prefix}.entity_id_empty")
        elif entity_id in seen_entity_ids:
            errors.append(f"{prefix}.duplicate_entity_id:{entity_id}")
        seen_entity_ids.add(entity_id)

        if entry.get("entity_kind") != "non_support_npc":
            errors.append(f"{prefix}.entity_kind_invalid")
        if entry.get("matched_card_id") is not None:
            errors.append(f"{prefix}.matched_card_id_must_be_null")

        template_paths = entry_template_paths(entry)
        if not template_paths:
            errors.append(f"{prefix}.avatar_template_path_empty")
        for path in template_paths:
            resolved = resolve_template_path(path)
            if not resolved.is_file():
                errors.append(f"{prefix}.template_path_missing:{path}")
                continue
            non_support_template_paths.add(resolved)

    if card_template_paths & non_support_template_paths:
        errors.append("template_path_shared_between_card_and_non_support_entity")

    return {
        "schema_version": SUPPORT_DECK_SCHEMA_VERSION,
        "required_card_fields": list(REQUIRED_SUPPORT_CARD_FIELDS),
        "card_count": len(cards),
        "non_support_entity_count": len(non_support_entities),
        "annotation_todo_count": len(annotation_todos),
        "annotation_todos": annotation_todos,
        "errors": errors,
        "warnings": warnings,
        "is_valid": not errors,
    }
