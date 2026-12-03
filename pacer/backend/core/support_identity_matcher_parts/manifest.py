"""Load the configured support deck and its avatar templates."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any
import cv2
from .models import _PreparedTemplate, _SupportDeckCard, logger


class _DeckManifest:
    def manifest_status(self) -> dict[str, Any]:
        manifest_path = str(self._manifest_path) if self._manifest_path is not None else None
        unknown_character_count = sum(1 for card in self._cards if card.character_id == "unknown")
        unlabeled_card_count = sum(
            1
            for card in self._cards
            if (
                card.character_id == "unknown"
                or card.display_name == ""
                or card.display_name.startswith("unknown_")
                or card.display_name.startswith("待标注 ")
                or card.card_type == "unknown"
            )
        )
        return {
            "manifest_path": manifest_path,
            "load_reason": self._load_reason,
            "card_count": len(self._cards),
            "loaded_template_count": len(self._templates),
            "missing_template_count": len(self._missing_templates),
            "missing_templates": list(self._missing_templates),
            "unknown_character_count": unknown_character_count,
            "unlabeled_card_count": unlabeled_card_count,
        }

    def _load_manifest(self) -> None:
        if self._manifest_path is None or not self._manifest_path.is_file():
            self._load_reason = "manifest_missing"
            return

        try:
            payload = json.loads(self._manifest_path.read_text(encoding="utf-8-sig"))
        except (OSError, json.JSONDecodeError) as exc:
            logger.warning("failed to read support deck manifest %s: %s", self._manifest_path, exc)
            self._load_reason = "manifest_invalid"
            return

        cards = payload.get("cards", [])
        non_support_entities = payload.get("non_support_entities", [])
        if not isinstance(cards, list):
            cards = []
        if not isinstance(non_support_entities, list):
            non_support_entities = []
        entries = [(entry, "support_card") for entry in cards] + [
            (entry, "non_support_npc") for entry in non_support_entities
        ]
        if not entries:
            self._load_reason = "no_templates_loaded"
            return

        manifest_dir = self._manifest_path.parent
        for entry, default_entity_kind in entries:
            if not isinstance(entry, dict):
                continue
            template_paths = self._resolve_template_paths(manifest_dir, entry)
            template_path = template_paths[0] if template_paths else None
            card_id = str(entry.get("card_id") or entry.get("entity_id") or "")
            display_name = self._display_name_or_unknown_label(
                card_id=card_id,
                display_name=str(self._first_present(entry, "card_name") or ""),
            )
            card_type = str(self._first_present(entry, "type") or "unknown")
            card = _SupportDeckCard(
                slot=self._normalize_optional_int(entry.get("slot")),
                card_id=card_id,
                character_id=str(entry.get("character_id") or "unknown"),
                character_name=str(self._first_present(entry, "character_name") or "unknown"),
                display_name=display_name,
                card_type=card_type,
                support_bonus_summary=self._normalize_support_bonus_summary(
                    self._first_present(entry, "stat_bonuses")
                ),
                event_hooks=self._normalize_string_list(
                    self._first_present(entry, "event_names")
                ),
                skill_hint_tags=self._normalize_string_list(self._first_present(entry, "skill_hints")),
                template_path=template_path,
                template_paths=template_paths,
                evidence_sources=self._normalize_evidence_sources(
                    self._first_present(entry, "evidence_sources")
                ),
                data_links=self._normalize_data_links(self._first_present(entry, "data_links")),
                notes=str(entry.get("notes") or ""),
                event_skill_notes=str(entry.get("event_skill_notes") or entry.get("event_notes") or ""),
                manual_status=self._normalize_manual_status(entry, card_id, display_name, card_type),
                entity_kind=str(entry.get("entity_kind") or default_entity_kind),
            )
            self._cards.append(card)

        for card in self._cards:
            for template_path in card.template_paths:
                prepared = self._load_template(card, template_path)
                if prepared is not None:
                    self._templates.append(prepared)
                else:
                    self._missing_templates.append(
                        {
                            "card_id": card.card_id,
                            "character_id": card.character_id,
                            "display_name": card.display_name,
                            "path": str(template_path),
                        }
                    )

        self._load_reason = "ready" if self._templates else "no_templates_loaded"

    def _load_template(self, card: _SupportDeckCard, template_path: Path) -> _PreparedTemplate | None:
        if not template_path.is_file():
            return None
        image = cv2.imread(str(template_path))
        if image is None:
            return None
        prepared = self._prepare_avatar(image)
        if prepared is None:
            return None
        gray, hist, dhash = prepared
        edges = cv2.Canny(gray, 80, 160)
        return _PreparedTemplate(
            card=card,
            template_path=template_path.resolve(),
            gray=gray,
            edges=edges,
            hist=hist,
            dhash=dhash,
        )

    @staticmethod
    def _resolve_template_paths(base_dir: Path, entry: dict[str, Any]) -> list[Path]:
        raw_paths: list[Any] = []
        raw_template_path = entry.get("avatar_template_path", entry.get("template_path"))
        if raw_template_path:
            raw_paths.append(raw_template_path)
        legacy_template_paths = entry.get("template_paths")
        if isinstance(legacy_template_paths, list):
            raw_paths.extend(legacy_template_paths)
        resolved: list[Path] = []
        seen: set[Path] = set()
        for raw_path in raw_paths:
            if not raw_path:
                continue
            path = Path(str(raw_path))
            if not path.is_absolute():
                path = (base_dir / path).resolve()
            if path in seen:
                continue
            seen.add(path)
            resolved.append(path)
        return resolved
