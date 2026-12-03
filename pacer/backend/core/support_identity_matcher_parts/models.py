"""Support match results, card templates, and manifest schema."""
from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any
import numpy as np


logger = logging.getLogger(__package__.rsplit(".", 1)[0] + ".support_identity_matcher")

ROOT = Path(__file__).resolve().parents[2]
DEFAULT_MANIFEST_PATH = ROOT / "config" / "current_support_deck.json"
DEFAULT_TODO_MANIFEST_PATH = ROOT / "config" / "current_support_deck.todo.json"
SUPPORT_DECK_SCHEMA_VERSION = "uma_current_support_deck.v1"
REQUIRED_SUPPORT_CARD_FIELDS = (
    "card_id",
    "card_name",
    "type",
    "avatar_template_path",
    "stat_bonuses",
    "event_names",
    "skill_hints",
)

SUPPORT_CARD_FIELD_ALIASES = {
    "card_name": ("card_name", "display_name", "name"),
    "type": ("type", "card_type"),
    "character_name": ("character_name", "character_display_name"),
    "stat_bonuses": ("stat_bonuses", "training_bonus_summary", "support_bonus_summary"),
    "event_names": ("event_names", "event_hooks", "event_tags"),
    "skill_hints": ("skill_hints", "skill_hint_tags"),
    "evidence_sources": ("evidence_sources", "sources"),
    "data_links": ("data_links", "event_skill_links", "association_links"),
}


@dataclass
class SupportIdentityMatch:
    slot: int | None = None
    character_id: str = "unknown"
    character_name: str = "unknown"
    card_id: str | None = None
    display_name: str = ""
    card_type: str = "unknown"
    support_bonus_summary: dict[str, Any] | list[Any] | str | None = None
    event_hooks: list[str] | None = None
    skill_hint_tags: list[str] | None = None
    template_path: str | None = None
    confidence: float = 0.0
    source: str = "support_identity_matcher"
    reason: str = "identity_unavailable"
    matched_template_path: str | None = None
    identity_candidates: list[dict[str, Any]] | None = None
    evidence_sources: list[dict[str, Any]] | None = None
    data_links: dict[str, Any] | None = None
    event_skill_notes: str = ""
    manual_status: str = "unknown"
    entity_kind: str = "unknown_portrait"

    @property
    def status(self) -> str:
        if (
            self.entity_kind == "non_support_npc"
            and self.character_id != "unknown"
            and self.character_name != "unknown"
        ):
            return "known"
        if self.reason == "below_threshold":
            return "ambiguous"
        if (
            self.card_id
            and not self.card_id.startswith("cluster_")
            and self.card_type != "unknown"
            and self.display_name
            and not self.display_name.startswith("unknown_")
            and not self.display_name.startswith("待标注 ")
        ):
            return "known"
        return "unknown"

    @property
    def matched_card_id(self) -> str | None:
        return self.card_id if self.status == "known" and self.entity_kind == "support_card" else None

    @property
    def identity_state(self) -> str:
        if self.status == "known":
            return "known_identity"
        if self.manual_status == "needs_manual_label":
            return "needs_manual_label"
        return "unknown_identity"

    @staticmethod
    def _unknown_reason_for(*, status: str, identity_state: str, reason: str) -> str:
        if status == "known":
            return ""
        if identity_state == "needs_manual_label" and reason == "matched_template":
            return "needs_manual_label"
        return reason

    def to_dict(self) -> dict[str, Any]:
        bonus_summary = self.support_bonus_summary if self.support_bonus_summary is not None else {}
        evidence_sources = list(self.evidence_sources or [])
        data_links = self._normalized_data_links()
        unknown_reason = self._unknown_reason_for(
            status=self.status,
            identity_state=self.identity_state,
            reason=self.reason,
        )
        support_card = {
            "slot": self.slot,
            "card_id": self.card_id,
            "matched_card_id": self.matched_card_id,
            "character_id": self.character_id,
            "character_name": self.character_name,
            "display_name": self.display_name,
            "card_name": self.display_name,
            "type": self.card_type,
            "card_type": self.card_type,
            "entity_kind": self.entity_kind,
            "is_effective_support": self.entity_kind == "support_card" and self.status == "known",
            "confidence": self.confidence,
            "identity_confidence": self.confidence,
            "status": self.status,
            "identity_state": self.identity_state,
            "reason": self.reason,
            "unknown_reason": unknown_reason,
            "source": self.source,
            "evidence_sources": evidence_sources,
            "template_path": self.template_path,
            "avatar_template_path": self.template_path,
            "matched_template_path": self.matched_template_path,
            "support_bonus_summary": bonus_summary,
            "training_bonus_summary": bonus_summary,
            "stat_bonuses": bonus_summary,
            "event_hooks": list(self.event_hooks or []),
            "event_names": list(self.event_hooks or []),
            "skill_hint_tags": list(self.skill_hint_tags or []),
            "skill_hints": list(self.skill_hint_tags or []),
            "data_links": data_links,
            "event_skill_notes": self.event_skill_notes,
            "manual_status": self.manual_status,
            "needs_manual_label": self.identity_state == "needs_manual_label",
        }
        return {
            "status": self.status,
            "identity_state": self.identity_state,
            "slot": self.slot,
            "matched_card_id": self.matched_card_id,
            "character_id": self.character_id,
            "character_name": self.character_name,
            "card_id": self.card_id,
            "display_name": self.display_name,
            "card_name": self.display_name,
            "card_type": self.card_type,
            "entity_kind": self.entity_kind,
            "is_effective_support": self.entity_kind == "support_card" and self.status == "known",
            "type": self.card_type,
            "support_bonus_summary": bonus_summary,
            "training_bonus_summary": bonus_summary,
            "stat_bonuses": bonus_summary,
            "event_hooks": list(self.event_hooks or []),
            "event_names": list(self.event_hooks or []),
            "skill_hint_tags": list(self.skill_hint_tags or []),
            "skill_hints": list(self.skill_hint_tags or []),
            "template_path": self.template_path,
            "avatar_template_path": self.template_path,
            "confidence": self.confidence,
            "identity_confidence": self.confidence,
            "source": self.source,
            "reason": self.reason,
            "unknown_reason": unknown_reason,
            "matched_template_path": self.matched_template_path,
            "identity_candidates": list(self.identity_candidates or []),
            "evidence_sources": evidence_sources,
            "support_card": support_card,
            "data_links": data_links,
            "event_skill_notes": self.event_skill_notes,
            "manual_status": self.manual_status,
            "needs_manual_label": self.identity_state == "needs_manual_label",
        }

    def _normalized_data_links(self) -> dict[str, list[str]]:
        if not isinstance(self.data_links, dict):
            return {"events": [], "skills": [], "hints": []}
        return {
            "events": [str(item) for item in self.data_links.get("events", []) if item is not None],
            "skills": [str(item) for item in self.data_links.get("skills", []) if item is not None],
            "hints": [str(item) for item in self.data_links.get("hints", []) if item is not None],
        }


@dataclass
class _SupportDeckCard:
    slot: int | None
    card_id: str
    character_id: str
    character_name: str
    display_name: str
    card_type: str
    support_bonus_summary: dict[str, Any] | list[Any] | str
    event_hooks: list[str]
    skill_hint_tags: list[str]
    template_path: Path | None
    template_paths: list[Path]
    evidence_sources: list[dict[str, Any]]
    data_links: dict[str, list[str]]
    notes: str
    event_skill_notes: str
    manual_status: str
    entity_kind: str


@dataclass
class _PreparedTemplate:
    card: _SupportDeckCard
    template_path: Path
    gray: np.ndarray
    edges: np.ndarray
    hist: np.ndarray
    dhash: np.ndarray
