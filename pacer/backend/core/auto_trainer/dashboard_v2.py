from __future__ import annotations

import hashlib
import json
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from core.auto_trainer.pacer_storage import _io, _rglob

from core.auto_trainer.dashboard_progress import build_progress_snapshot, build_verified_deck_status
from core.auto_trainer.dashboard_training_evidence import build_training_evidence
from core.auto_trainer.career_goal_ledger import (
    CareerGoalLedgerError,
    CareerGoalLedgerStore,
)
from core.auto_trainer.race_calendar import RaceCalendar, RaceCalendarError
from core.auto_trainer.race_plan import RacePlan, RacePlanError

from core.auto_trainer.dashboard import _looks_like_turn_dir, _turn_sort_key, summarize_turn
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.dashboard_v2_parts import (
    catalog as _catalog,
    archive as _archive,
    audits as _audits,
    turn_index as _records,
    views as _views,
    race_schedule as _race_schedule,
    summary as _summary,
)

# Each facade instance retains its own live patch points, including isolated imports.
_hooks = _ModuleHooks(globals())

_DEFAULT_RUN_PHASES = (
    ("career_setup", "新局配置", "completed"),
    ("shorten_events", "缩短所有事件", "completed"),
    ("double_skip", "跳过双箭头", "completed"),
    ("regular_turns", "常规回合", "running"),
    ("career_goals", "生涯目标", "pending"),
    ("skill_purchase", "技能购买", "pending"),
    ("settlement", "终局结算", "pending"),
    ("factor_inheritance", "因子继承", "pending"),
)
_PHASE_STATUSES = {"pending", "running", "completed", "warning", "blocked"}
_TRAINING_TYPES = ("speed", "stamina", "power", "guts", "wisdom")
_TRAINING_ARCHIVE_SCHEMA = "ug_parent_dashboard.v2.training_evidence_archive"
_TRAINING_ARCHIVE_KEYS = frozenset({
    "schema_version", "turn_packet_sha256",
    "turn_packet_bytes_sha256", "cards",
})
_TRAINING_ARCHIVE_CARD_KEYS = frozenset({
    "training_type", "packet_image_path", "archive_path",
    "source_image_sha256",
})
_MAX_TRAINING_ARCHIVE_BYTES = 1_000_000
_DEFAULT_RACE_CALENDAR = (
    Path(__file__).resolve().parents[2]
    / "data"
    / "race_calendar"
    / "cn_standard_v1.json"
)
_STAT_KEYS = ("speed", "stamina", "power", "guts", "wisdom", "skill_pt")
_FINAL_SECTIONS = ("profile", "final_stats", "skills", "races", "factors", "inheritance", "evidence")
_CONDITION_SUMMARY_KEYS = frozenset({
    "schema_version", "policy", "status", "dirty", "probe_performed",
    "probe_reasons", "last_explicit_probe_turn", "next_periodic_due_turn",
    "report_sha256", "source_frame_sha256", "authority_id",
    "provider_source_sha256", "authority_rebound", "recovery_reason",
})
_CONDITION_STATUSES = frozenset({"healthy", "registered", "negative"})
_CONDITION_PROBE_REASONS = (
    "dirty", "suspected_negative", "last_unknown", "critical_race", "periodic_audit",
)
_EVENT_CHOICE_SHADOW_SCHEMA = "uma.event_choice_shadow_slot.v1"
_EVENT_CHOICE_SHADOW_FIELDS = frozenset({
    "schema_version", "status", "abstain_reason", "action_eligible",
})
_RELIABILITY_BUNDLE_KEYS = frozenset({
    "schema_version", "run_session_id", "generation", "global_action_turn",
    "turn_id", "authority_bundle_sha256", "training_packet_sha256",
    "gate_manifest_id", "gate_manifest_sha256", "training",
})
_RELIABILITY_TAB_KEYS = frozenset({"source_frame_sha256", "fields"})
_RELIABILITY_FIELD_KEYS = frozenset({
    "path", "status", "value", "turn_id", "source_frame_sha256",
    "evidence_schema", "gate_id", "reasons",
})
_RELIABILITY_TABS = ("speed", "stamina", "power", "guts", "wisdom")
_RELIABILITY_BINDING_KEYS = frozenset({
    "schema_version", "run_session_id", "generation", "global_action_turn",
    "turn_id", "authority_bundle_sha256", "training_packet_sha256",
    "perception_reliability_sha256",
})
_RELIABILITY_UNAVAILABLE = {
    "status": "unavailable",
    "reason": "perception_reliability_unavailable",
}
_TRUSTED_RELIABILITY_GATE_SHA = (
    "451d48629ca02f8a20e612f3287ba004cfc83a89f518cc5e74f69e3a87d95eaa"
)
_TRUSTED_RELIABILITY_GATE_ID = "perception-gates-20260810-v1"
_RELIABILITY_SUPPORT_COUNT_FIELDS = {
    "support.visible_count": {
        "evidence_schema": "support-visible-count-evidence.v1",
        "gate_id": "support-visible-count-20260729-v1",
    },
    "support.effective_count": {
        "evidence_schema": "support-effective-count-evidence.v1",
        "gate_id": "support-effective-count-20260729-v1",
    },
}
_DEFAULT_DECK_MANIFEST = Path(__file__).resolve().parents[2] / "config" / "current_support_deck.json"


class DashboardLookupError(ValueError):
    """Raised when a dashboard v2 resource cannot be resolved safely."""


@dataclass(frozen=True)
class TurnRecordIndexV2:
    """Per-request, run-bound evidence index; it is never process-cached."""

    run_root: Path
    workspace_root: Path
    groups: dict[int, list[dict[str, Any]]]
    events: tuple[dict[str, Any], ...]


def resolve_run_dir(runs_root: str | Path, run_id: str) -> Path:
    return _catalog.resolve_run_dir(_hooks, runs_root, run_id)


def find_turn_dirs(run_dir: str | Path) -> list[Path]:
    return _catalog.find_turn_dirs(_hooks, run_dir)


def _supervised_turn_roots(run_dir: Path) -> list[Path]:
    """Return only the run-local supervisor containers that hold turn packages."""
    return _catalog._supervised_turn_roots(_hooks, run_dir)


def _is_within(path: Path, root: Path) -> bool:
    return _catalog._is_within(path, root)


def list_runs_v2(
    runs_root: str | Path,
    *,
    workspace_root: str | Path,
    full_limit: int = 2,
) -> dict[str, Any]:
    return _catalog.list_runs_v2(_hooks, runs_root, workspace_root=workspace_root, full_limit=full_limit)


def _catalog_display_text(run_dir: Path) -> tuple[str, str]:
    return _catalog._catalog_display_text(_hooks, run_dir)


def _canonical_run_manifest(run_dir: Path) -> dict[str, Any] | None:
    return _catalog._canonical_run_manifest(_hooks, run_dir)


def record_dashboard_turn(
    run_dir: str | Path,
    source_turn_dir: str | Path,
    *,
    turn_index: int,
    workspace_root: str | Path,
    display_title: str,
    display_subtitle: str,
) -> dict[str, Any]:
    return _archive.record_dashboard_turn(
        _hooks, run_dir, source_turn_dir, turn_index=turn_index, workspace_root=workspace_root,
        display_title=display_title, display_subtitle=display_subtitle,
    )


def archive_recorded_turn_training_evidence(
    run_dir: str | Path,
    *,
    turn_index: int,
    source_workspace_root: str | Path,
) -> dict[str, Any]:
    return _archive.archive_recorded_turn_training_evidence(
        _hooks, run_dir, turn_index=turn_index, source_workspace_root=source_workspace_root,
    )


def _write_json_exclusive(path: Path, payload: dict[str, Any]) -> None:
    return _archive._write_json_exclusive(_hooks, path, payload)


def _archive_training_images(
    turn_dir: Path,
    packet: dict[str, Any],
    *,
    turn_packet_sha256: str,
    workspace_root: str | Path,
    source_turn_root: str | Path | None = None,
) -> Path | None:
    return _archive._archive_training_images(
        _hooks, turn_dir, packet, turn_packet_sha256=turn_packet_sha256, workspace_root=workspace_root,
        source_turn_root=source_turn_root,
    )


def _path_is_within(path: Path, root: Path) -> bool:
    return _archive._path_is_within(path, root)


def _load_strict_training_archive(path: Path) -> dict[str, Any] | None:
    return _archive._load_strict_training_archive(_hooks, path)


def _validate_training_archive_cards(
    turn_dir: Path,
    packet: dict[str, Any],
    *,
    turn_packet_sha256: str,
    workspace_root: str | Path,
    manifest: dict[str, Any],
) -> dict[str, str]:
    return _archive._validate_training_archive_cards(
        _hooks, turn_dir, packet, turn_packet_sha256=turn_packet_sha256, workspace_root=workspace_root,
        manifest=manifest,
    )


def _archived_training_image_paths(
    turn_dir: Path,
    packet: dict[str, Any],
    *,
    turn_packet_sha256: str,
    workspace_root: str | Path,
) -> dict[str, str] | None:
    return _archive._archived_training_image_paths(
        _hooks, turn_dir, packet, turn_packet_sha256=turn_packet_sha256, workspace_root=workspace_root,
    )


def _load_json(path: Path) -> dict[str, Any] | None:
    return _audits._load_json(_hooks, path)


def _unknown_progress() -> dict[str, str]:
    return _audits._unknown_progress()


def _load_tracker_or_unknown(turn_dir: Path, name: str) -> dict[str, Any]:
    return _audits._load_tracker_or_unknown(_hooks, turn_dir, name)


def _unknown_condition_summary() -> dict[str, Any]:
    return _audits._unknown_condition_summary()


def _is_sha256(value: Any) -> bool:
    return _audits._is_sha256(value)


def _load_condition_summary_or_unknown(turn_dir: Path) -> dict[str, Any]:
    """Load display-only condition evidence from this turn root, never elsewhere.

    This is packet-bound dashboard data, not live condition authority.  A malformed
    or absent local summary is deliberately indistinguishable from unknown state.
    """
    return _audits._load_condition_summary_or_unknown(_hooks, turn_dir)


def _load_event_choice_shadow_audit(turn_dir: Path) -> dict[str, Any]:
    """Project the non-executable supervised turn-report slot, fail closed."""
    return _audits._load_event_choice_shadow_audit(_hooks, turn_dir)


def _has_trusted_detached_turn_packet_digest(
    turn_dir: Path,
    packet: dict[str, Any],
    *,
    workspace_root: str | Path,
) -> bool:
    """Check local archive consistency, not cryptographic tamper resistance.

    This rejects accidental replay, partial archives, conflicts, and association
    mistakes.  With no external key or immutable ledger, it does not defend
    against an actor who can coordinate writes to every file in the run directory.
    """
    return _audits._has_trusted_detached_turn_packet_digest(
        _hooks, turn_dir, packet, workspace_root=workspace_root,
    )


def _load_perception_reliability_audit(
    turn_dir: Path,
    *,
    run_dir: Path,
    packet: dict[str, Any],
    packet_status: str,
    workspace_root: str | Path,
    expected_turn_index: int,
) -> dict[str, Any]:
    """Project audit data after local consistency checks, never as tamper-proof."""
    return _audits._load_perception_reliability_audit(
        _hooks, turn_dir, run_dir=run_dir, packet=packet, packet_status=packet_status,
        workspace_root=workspace_root, expected_turn_index=expected_turn_index,
    )


def _normalize_game_state(game_state: dict[str, Any]) -> dict[str, Any]:
    return _records._normalize_game_state(_hooks, game_state)


def _relative_debug_evidence(turn_dir: Path, workspace_root: str | Path) -> list[str]:
    return _records._relative_debug_evidence(_hooks, turn_dir, workspace_root)


def _summarize_safety(execution: dict[str, Any]) -> dict[str, Any]:
    return _records._summarize_safety(execution)


def _turn_index(turn_dir: Path, turn: dict[str, Any]) -> int | None:
    return _records._turn_index(_hooks, turn_dir, turn)


def _packet_for_candidate(
    run_dir: Path,
    turn_dir: Path,
    turn_index: int,
    workspace_root: str | Path,
    legacy: dict[str, Any],
) -> tuple[dict[str, Any], str]:
    return _records._packet_for_candidate(_hooks, run_dir, turn_dir, turn_index, workspace_root, legacy)


def _candidate_has_complete_training_evidence(
    packet: dict[str, Any],
    *,
    workspace_root: str | Path,
) -> bool:
    return _records._candidate_has_complete_training_evidence(
        _hooks, packet, workspace_root=workspace_root,
    )


def _source_priority(run_dir: Path, turn_dir: Path) -> tuple[int, float, str]:
    return _records._source_priority(run_dir, turn_dir)


def _turn_record_groups(
    run_dir: Path,
    workspace_root: str | Path,
    *,
    turn_index: int | None = None,
) -> dict[int, list[dict[str, Any]]]:
    return _records._turn_record_groups(_hooks, run_dir, workspace_root, turn_index=turn_index)


def _select_turn_record(versions: list[dict[str, Any]]) -> dict[str, Any]:
    return _records._select_turn_record(versions)


def _evidence_versions(versions: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return _records._evidence_versions(_hooks, versions)


def _extra_timeline_events(run_dir: Path) -> list[dict[str, Any]]:
    return _records._extra_timeline_events(_hooks, run_dir)


def build_turn_record_index_v2(
    run_dir: str | Path,
    *,
    workspace_root: str | Path,
) -> TurnRecordIndexV2:
    """Build one bounded snapshot for a single dashboard request.

    Callers that need a timeline plus several details can pass this object back to
    both builders.  The object is intentionally not stored outside the request.
    """
    return _records.build_turn_record_index_v2(_hooks, run_dir, workspace_root=workspace_root)


def _validated_turn_record_index(
    run_dir: Path,
    workspace_root: str | Path,
    index: TurnRecordIndexV2 | None,
) -> TurnRecordIndexV2 | None:
    return _records._validated_turn_record_index(_hooks, run_dir, workspace_root, index)


def canonical_turn_packet(
    turn_dir: str | Path,
    workspace_root: str | Path,
    *,
    legacy: dict[str, Any] | None = None,
) -> dict[str, Any]:
    return _records.canonical_turn_packet(_hooks, turn_dir, workspace_root, legacy=legacy)


def packet_sha256(packet: dict[str, Any]) -> str:
    return _records.packet_sha256(_hooks, packet)


def _conflict_packet(run_dir: Path, turn_index: int) -> dict[str, Any]:
    return _records._conflict_packet(_hooks, run_dir, turn_index)


def _packet_for_turn(
    run_dir: Path,
    turn_dir: Path,
    turn_index: int,
    workspace_root: str | Path,
    *,
    legacy: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], str]:
    return _records._packet_for_turn(_hooks, run_dir, turn_dir, turn_index, workspace_root, legacy=legacy)


def _find_turn_dir(run_dir: Path, turn_index: int, workspace_root: str | Path) -> Path:
    return _records._find_turn_dir(_hooks, run_dir, turn_index, workspace_root)


def _action_type(decision: dict[str, Any]) -> str:
    return _records._action_type(decision)


def build_turn_detail_v2(
    run_dir: str | Path,
    turn_index: int,
    *,
    workspace_root: str | Path,
    deck_manifest_path: str | Path | None = None,
    turn_record_index: TurnRecordIndexV2 | None = None,
) -> dict[str, Any]:
    return _views.build_turn_detail_v2(
        _hooks, run_dir, turn_index, workspace_root=workspace_root,
        deck_manifest_path=deck_manifest_path, turn_record_index=turn_record_index,
    )


def build_timeline_v2(
    run_dir: str | Path,
    *,
    workspace_root: str | Path,
    turn_record_index: TurnRecordIndexV2 | None = None,
) -> dict[str, Any]:
    return _views.build_timeline_v2(
        _hooks, run_dir, workspace_root=workspace_root, turn_record_index=turn_record_index,
    )


def _build_career_race_view(
    run_dir: Path,
    turn_index: int,
) -> dict[str, Any]:
    return _race_schedule._build_career_race_view(_hooks, run_dir, turn_index)


def _load_race_calendar_context(run_dir: Path) -> dict[str, Any]:
    return _race_schedule._load_race_calendar_context(_hooks, run_dir)


def _validated_schedule_decision(
    payload: dict[str, Any] | None,
    *,
    run_dir: Path,
    turn_index: int,
    ledger: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    return _race_schedule._validated_schedule_decision(
        _hooks, payload, run_dir=run_dir, turn_index=turn_index, ledger=ledger,
    )


def _current_ledger_view(ledger: Any) -> dict[str, Any]:
    return _race_schedule._current_ledger_view(_hooks, ledger)


def _ledger_view_for_revision(
    ledger: Any,
    revision: object,
    expected_view_sha256: object,
) -> dict[str, Any]:
    return _race_schedule._ledger_view_for_revision(_hooks, ledger, revision, expected_view_sha256)


def _force_by_turn(
    calendar: RaceCalendar,
    race_ids: object,
    *,
    required_remaining: int,
    reserve_opportunities: int,
) -> int | None:
    return _race_schedule._force_by_turn(
        calendar, race_ids, required_remaining=required_remaining,
        reserve_opportunities=reserve_opportunities,
    )


def _timeline_race_entries(
    context: dict[str, Any],
    turn_index: int,
) -> list[dict[str, Any]]:
    return _race_schedule._timeline_race_entries(_hooks, context, turn_index)


def _race_schedule_status_for_turn(
    run_dir: Path,
    turn_index: int,
) -> str:
    return _race_schedule._race_schedule_status_for_turn(_hooks, run_dir, turn_index)


def _calendar_entry_for_dashboard(entry: Any) -> dict[str, Any]:
    return _race_schedule._calendar_entry_for_dashboard(entry)


def _artifact_sha256(paths: list[Path]) -> str | None:
    return _race_schedule._artifact_sha256(_hooks, paths)


def build_final_summary_v2(run_dir: str | Path, *, workspace_root: str | Path) -> dict[str, Any]:
    return _summary.build_final_summary_v2(_hooks, run_dir, workspace_root=workspace_root)


def build_career_setup_status_v2(
    run_dir: str | Path,
    *,
    deck_manifest_path: str | Path | None = None,
) -> dict[str, Any]:
    return _summary.build_career_setup_status_v2(_hooks, run_dir, deck_manifest_path=deck_manifest_path)
