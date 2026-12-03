"""Check condition, event choice and perception reliability evidence."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def _load_json(hooks, path: Path) -> dict[str, Any] | None:
    try:
        data = hooks.json.loads(path.read_text(encoding="utf-8"))
    except (OSError, hooks.json.JSONDecodeError):
        return None
    return data if isinstance(data, dict) else None


def _unknown_progress() -> dict[str, str]:
    return {"status": "unknown"}


def _load_tracker_or_unknown(hooks, turn_dir: Path, name: str) -> dict[str, Any]:
    data = hooks._load_json(turn_dir / name)
    if data is None:
        return hooks._unknown_progress()
    return data if isinstance(data.get("status"), str) else {"status": "unknown", "evidence": data}


def _unknown_condition_summary() -> dict[str, Any]:
    return {
        "status": "unknown", "dirty": True, "probe_performed": False,
        "probe_reasons": ["condition_summary_missing"],
        "last_explicit_probe_turn": None, "next_periodic_due_turn": None,
        "report_sha256": None, "source_frame_sha256": None,
    }


def _is_sha256(value: Any) -> bool:
    return (
        isinstance(value, str)
        and len(value) == 64
        and all(character in "0123456789abcdef" for character in value)
    )


def _load_condition_summary_or_unknown(hooks, turn_dir: Path) -> dict[str, Any]:
    """Load display-only condition evidence from this turn root, never elsewhere.

    This is packet-bound dashboard data, not live condition authority.  A malformed
    or absent local summary is deliberately indistinguishable from unknown state.
    """
    summary = hooks._load_json(turn_dir / "condition_turn_summary.json")
    if not isinstance(summary, dict) or set(summary) != hooks._CONDITION_SUMMARY_KEYS:
        return hooks._unknown_condition_summary()
    if (
        summary.get("schema_version") != "condition_turn_summary.v1"
        or summary.get("policy") != "triggered"
        or summary.get("status") not in hooks._CONDITION_STATUSES
        or not isinstance(summary.get("dirty"), bool)
        or not isinstance(summary.get("probe_performed"), bool)
        or not isinstance(summary.get("authority_rebound"), bool)
        or not isinstance(summary.get("probe_reasons"), list)
        or any(
            not isinstance(reason, str) or reason not in hooks._CONDITION_PROBE_REASONS
            for reason in summary["probe_reasons"]
        )
        or summary["probe_reasons"] != sorted(
            set(summary["probe_reasons"]), key=hooks._CONDITION_PROBE_REASONS.index
        )
        or any(
            not isinstance(value, int) or isinstance(value, bool) or value < 0
            for value in (summary.get("last_explicit_probe_turn"), summary.get("next_periodic_due_turn"))
        )
        or summary["next_periodic_due_turn"] < summary["last_explicit_probe_turn"]
        or any(
            not hooks._is_sha256(summary.get(key))
            for key in ("report_sha256", "source_frame_sha256", "authority_id", "provider_source_sha256")
        )
        or (summary.get("recovery_reason") is not None and not isinstance(summary.get("recovery_reason"), str))
        or summary["probe_performed"] == summary["authority_rebound"]
        or (summary["probe_performed"] and not summary["probe_reasons"])
        or (summary["authority_rebound"] and summary["probe_reasons"])
    ):
        return hooks._unknown_condition_summary()
    return summary


def _load_event_choice_shadow_audit(hooks, turn_dir: Path) -> dict[str, Any]:
    """Project the non-executable supervised turn-report slot, fail closed."""
    report = hooks._load_json(turn_dir / "turn_report.json")
    slot = report.get("event_choice_shadow") if isinstance(report, dict) else None
    if not isinstance(slot, dict) or set(slot) != hooks._EVENT_CHOICE_SHADOW_FIELDS:
        return {"status": "unavailable"}
    status = slot.get("status")
    reason = slot.get("abstain_reason")
    if (
        slot.get("schema_version") != hooks._EVENT_CHOICE_SHADOW_SCHEMA
        or slot.get("action_eligible") is not False
        or status not in {"identified", "abstain"}
        or (status == "abstain" and (not isinstance(reason, str) or not reason))
        or (status == "identified" and reason is not None)
    ):
        return {"status": "unavailable"}
    return {
        "status": status,
        "abstain_reason": reason,
        "action_eligible": False,
    }


def _has_trusted_detached_turn_packet_digest(
    hooks,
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
    packet_path = turn_dir / "turn_packet.json"
    archive_path = turn_dir / "training_evidence_archive.json"
    try:
        if (
            not packet_path.is_file()
            or packet_path.is_symlink()
            or not archive_path.is_file()
            or archive_path.is_symlink()
        ):
            return False
        raw_packet = packet_path.read_bytes()
        archive = hooks._load_strict_training_archive(archive_path)
    except OSError:
        return False
    return (
        type(archive) is dict
        and bool(hooks._validate_training_archive_cards(
            turn_dir,
            packet,
            turn_packet_sha256=hooks.packet_sha256(packet),
            workspace_root=workspace_root,
            manifest=archive,
        ))
        and hooks.hashlib.sha256(raw_packet).hexdigest()
        == archive["turn_packet_bytes_sha256"]
    )


def _load_perception_reliability_audit(
    hooks,
    turn_dir: Path,
    *,
    run_dir: Path,
    packet: dict[str, Any],
    packet_status: str,
    workspace_root: str | Path,
    expected_turn_index: int,
) -> dict[str, Any]:
    """Project audit data after local consistency checks, never as tamper-proof."""
    unavailable = lambda: dict(hooks._RELIABILITY_UNAVAILABLE)
    report = hooks._load_json(turn_dir / "turn_report.json")
    artifacts = report.get("artifacts") if isinstance(report, dict) else None
    if not isinstance(artifacts, dict):
        stages = report.get("stages") if isinstance(report, dict) else None
        stage = (
            stages.get("perception_reliability")
            if isinstance(stages, dict)
            else None
        )
        if (
            isinstance(stage, dict)
            and stage.get("status") == "unavailable"
            and stage.get("reason")
            == "legacy_formal_capture_provenance_missing"
        ):
            return {
                "status": "unavailable",
                "reason": "legacy_formal_capture_provenance_missing",
            }
        return unavailable()
    if not hooks._has_trusted_detached_turn_packet_digest(
        turn_dir,
        packet,
        workspace_root=workspace_root,
    ):
        return unavailable()
    binding = (
        packet.get("perception_authority_binding")
        if packet_status == "reliable" and isinstance(packet, dict)
        else None
    )
    if (
        type(binding) is not dict
        or frozenset(binding) != hooks._RELIABILITY_BINDING_KEYS
        or binding.get("schema_version")
        != "ug_parent_dashboard.v2.perception_authority_binding"
        or type(binding.get("run_session_id")) is not str
        or not binding["run_session_id"]
        or type(binding.get("generation")) is not int
        or binding["generation"] <= 0
        or type(binding.get("global_action_turn")) is not int
        or binding["global_action_turn"] != expected_turn_index
        or type(binding.get("turn_id")) is not str
        or not binding["turn_id"]
        or any(
            not hooks._is_sha256(binding.get(key))
            for key in (
                "authority_bundle_sha256",
                "training_packet_sha256",
                "perception_reliability_sha256",
            )
        )
    ):
        return unavailable()
    requested = artifacts.get("perception_reliability_path")
    expected_sha = artifacts.get("perception_reliability_sha256")
    expected_authority = artifacts.get("perception_authority_bundle_sha256")
    if (
        type(requested) is not str
        or not requested
        or not hooks._is_sha256(expected_sha)
        or not hooks._is_sha256(expected_authority)
        or expected_sha != binding["perception_reliability_sha256"]
        or expected_authority != binding["authority_bundle_sha256"]
    ):
        return unavailable()
    try:
        root = run_dir.resolve(strict=True)
        workspace = hooks.Path(workspace_root).resolve(strict=True)
        root.relative_to(workspace)
        path = hooks.Path(requested)
        path = (path if path.is_absolute() else turn_dir / path).resolve(strict=True)
        path.relative_to(root)
        raw = path.read_bytes()
    except (OSError, ValueError):
        return unavailable()
    if len(raw) > 1_000_000 or hooks.hashlib.sha256(raw).hexdigest() != expected_sha:
        return unavailable()

    def reject_duplicates(pairs):
        value = {}
        for key, item in pairs:
            if key in value:
                raise ValueError("duplicate_key")
            value[key] = item
        return value

    try:
        bundle = hooks.json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=reject_duplicates,
            parse_constant=lambda _value: (_ for _ in ()).throw(ValueError()),
        )
    except (UnicodeDecodeError, ValueError, hooks.json.JSONDecodeError):
        return unavailable()
    canonical = (
        hooks.json.dumps(
            bundle,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
        + b"\n"
    )
    if raw != canonical:
        return unavailable()
    if (
        type(bundle) is not dict
        or frozenset(bundle) != hooks._RELIABILITY_BUNDLE_KEYS
        or bundle.get("schema_version") != "uma.perception_reliability_bundle.v1"
        or type(bundle.get("run_session_id")) is not str
        or not bundle["run_session_id"]
        or type(bundle.get("generation")) is not int
        or bundle["generation"] <= 0
        or type(bundle.get("global_action_turn")) is not int
        or bundle["global_action_turn"] != expected_turn_index
        or type(bundle.get("turn_id")) is not str
        or not bundle["turn_id"]
        or bundle.get("run_session_id") != binding["run_session_id"]
        or bundle.get("generation") != binding["generation"]
        or bundle.get("global_action_turn") != binding["global_action_turn"]
        or bundle.get("turn_id") != binding["turn_id"]
        or bundle.get("authority_bundle_sha256")
        != binding["authority_bundle_sha256"]
        or bundle.get("training_packet_sha256")
        != binding["training_packet_sha256"]
        or not hooks._is_sha256(bundle.get("training_packet_sha256"))
        or bundle.get("gate_manifest_id") != hooks._TRUSTED_RELIABILITY_GATE_ID
        or bundle.get("gate_manifest_sha256") != hooks._TRUSTED_RELIABILITY_GATE_SHA
    ):
        return unavailable()
    projected_tabs = _project_reliability_tabs(hooks, bundle)
    if projected_tabs is None:
        return unavailable()
    return {
        "status": "available",
        "artifact_sha256": expected_sha,
        "authority_bundle_sha256": expected_authority,
        "tabs": projected_tabs,
    }


def _project_reliability_tabs(hooks, bundle):
    training = bundle.get("training")
    if (
        type(training) is not dict
        or frozenset(training) != frozenset(hooks._RELIABILITY_TABS)
    ):
        return None
    projected_tabs = []
    for tab in hooks._RELIABILITY_TABS:
        raw_tab = training.get(tab)
        if type(raw_tab) is not dict or frozenset(raw_tab) != hooks._RELIABILITY_TAB_KEYS:
            return None
        frame_sha = raw_tab.get("source_frame_sha256")
        fields = raw_tab.get("fields")
        if (
            not hooks._is_sha256(frame_sha)
            or type(fields) is not dict
            or frozenset(fields)
            != frozenset(hooks._RELIABILITY_SUPPORT_COUNT_FIELDS)
        ):
            return None
        projected_fields = []
        for field_name, specification in (
            hooks._RELIABILITY_SUPPORT_COUNT_FIELDS.items()
        ):
            field = fields[field_name]
            expected_path = f"training.{tab}.{field_name}"
            reasons = (
                field.get("reasons") if isinstance(field, dict) else None
            )
            status = field.get("status") if isinstance(field, dict) else None
            value = field.get("value") if isinstance(field, dict) else None
            if (
                type(field) is not dict
                or frozenset(field) != hooks._RELIABILITY_FIELD_KEYS
                or field.get("path") != expected_path
                or field.get("turn_id") != bundle["turn_id"]
                or field.get("source_frame_sha256") != frame_sha
                or field.get("evidence_schema")
                != specification["evidence_schema"]
                or field.get("gate_id") != specification["gate_id"]
                or type(reasons) is not list
                or any(
                    type(reason) is not str
                    or hooks.re.fullmatch(r"[a-z0-9_.-]+", reason) is None
                    for reason in reasons
                )
                or len(reasons) != len(set(reasons))
                or status not in {"decision_safe", "shadow", "unknown"}
                or (
                    status == "decision_safe"
                    and (
                        type(value) is not int
                        or not 0 <= value <= 6
                        or reasons
                    )
                )
                or (
                    status == "shadow"
                    and (
                        type(value) is not int
                        or not 0 <= value <= 6
                        or not reasons
                    )
                )
                or (
                    status == "unknown"
                    and (value is not None or not reasons)
                )
            ):
                return None
            projected_fields.append({
                "path": expected_path,
                "status": status,
                "value": value,
                "gate_id": field["gate_id"],
                "source_frame_sha256": frame_sha,
                "reasons": list(reasons),
            })
        projected_tabs.append({
            "tab": tab,
            "source_frame_sha256": frame_sha,
            "fields": projected_fields,
        })
    return projected_tabs
