"""Conditions for the supervised UG parent runner."""
from __future__ import annotations

import argparse
import json
import os
import secrets
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable
from config.settings import ADB_PORT
from core.auto_trainer.condition_authority import ConditionAuthorityCache
from core.auto_trainer.condition_context import (
    load_condition_assessment,
    load_explicit_condition_context,
)
from core.auto_trainer.condition_gate import (
    ConditionProbePolicy,
    apply_event_chain_risk,
    decide_condition_probe,
)
from core.auto_trainer.condition_tracker import (
    ConditionProbeReason,
    ConditionStatus,
    ConditionTracker,
)
from core.auto_trainer.condition_tracker_store import ConditionTrackerStore
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from .provider import (
    _add_action_accounting,
    _capture_condition_resync_source,
    _parse_condition_quick_snapshot,
)
from .route_io import _run_explicit_condition_probe


def _resolved_condition_probe_policy(args: argparse.Namespace) -> ConditionProbePolicy:
    explicit = args.condition_probe_policy
    if args.enable_explicit_condition_probe:
        if explicit not in (None, ConditionProbePolicy.ALWAYS.value):
            raise ValueError("condition_probe_policy_conflict")
        return ConditionProbePolicy.ALWAYS
    return ConditionProbePolicy(explicit or ConditionProbePolicy.OFF.value)


def _validate_explicit_condition_probe(args: argparse.Namespace) -> None:
    if (
        not isinstance(args.condition_audit_interval, int)
        or isinstance(args.condition_audit_interval, bool)
        or not 1 <= args.condition_audit_interval <= 78
    ):
        raise ValueError("condition_audit_interval_invalid")
    policy = _resolved_condition_probe_policy(args)
    if args.condition_triggered_recovery:
        if policy is not ConditionProbePolicy.TRIGGERED:
            raise ValueError("condition_triggered_recovery_requires_triggered")
        if args.max_training_turns != 1:
            raise ValueError(
                "condition_triggered_recovery_max_training_turns_must_be_1"
            )
    if policy is ConditionProbePolicy.OFF:
        if args.mode == "live":
            raise ValueError("condition_probe_off_forbidden_in_live")
        return
    if args.mode != "live":
        raise ValueError("explicit_condition_probe_live_mode_required")
    if args.state_context_provider != "main-menu-png":
        raise ValueError("explicit_condition_probe_requires_main_menu_provider")
    if not args.condition_probe_confirm_token:
        raise ValueError("condition_probe_confirm_token_required")
    if args.adb_port != ADB_PORT:
        raise ValueError(f"condition_probe_adb_port_must_be_{ADB_PORT}")


def _triggered_condition_failure(
    args: argparse.Namespace, reason: str
) -> tuple[dict[str, Any], int]:
    report = {
        "is_valid": False,
        "status": "stopped",
        "run_session_id": args.run_session_id,
        "completed_training_turns": 0,
        "requested_training_turns": args.max_training_turns,
        "stop_reason": reason,
        "turn_reports": [],
    }
    _add_action_accounting(report, requested=args.max_training_turns, completed=0)
    return report, 2


@dataclass(frozen=True)
class _ConditionTurnAuthority:
    report_path: Path
    binding_key: str
    summary: dict[str, Any]
    provider_source: dict[str, Any]


class _ConditionGateFailure(RuntimeError):
    pass


def _is_race_day_main_menu(source_path: str) -> bool:
    """Detect a race-day main menu without touching the device."""

    try:
        from core.auto_trainer.safe_advance import SafeAdvancePlanner

        plan = SafeAdvancePlanner().plan(source_path)
    except Exception:
        return False
    return plan.get("reason") == "race_day_main_menu"


class _ConditionTurnCoordinator:
    """Materialize one current-turn condition authority without UI inference."""

    def __init__(
        self,
        *,
        args: argparse.Namespace,
        tracker: ConditionTracker,
        tracker_store: ConditionTrackerStore,
        authority_cache: ConditionAuthorityCache,
        resync_provider: Callable[[dict[str, Any], Path], dict[str, Any]] | None = None,
    ) -> None:
        self.args = args
        self.tracker = tracker
        self.tracker_store = tracker_store
        self.authority_cache = authority_cache
        self.resync_provider = resync_provider or (
            lambda source, destination: _capture_condition_resync_source(
                self.args, source, destination
            )
        )

    def prepare(
        self,
        *,
        current_provider_source: dict[str, Any],
        turn_root: Path,
        turn_id: str,
        turn_index: int,
        critical_race: bool,
        recovery_reason: str | None,
    ) -> _ConditionTurnAuthority:
        source_path = current_provider_source.get("path")
        source_sha256 = current_provider_source.get("sha256")
        if not isinstance(source_path, str) or not isinstance(source_sha256, str):
            raise _ConditionGateFailure("condition_quick_snapshot_unstable")
        try:
            snapshot = _parse_condition_quick_snapshot(
                current_provider_source,
                turn_root / "condition_gate" / "main_menu_state.provider.json",
                turn_index,
            )
        except (OSError, ValueError, RuntimeError):
            time.sleep(
                self.args.ready_recheck_delay_seconds
                if self.args.ready_recheck_delay_seconds > 0
                else 1
            )
            try:
                resynced_source = self.resync_provider(
                    current_provider_source,
                    turn_root / "condition_gate" / "resync_capture",
                )
                if resynced_source.get("path") == source_path:
                    raise ValueError("condition_resync_source_not_fresh")
                snapshot = _parse_condition_quick_snapshot(
                    resynced_source,
                    turn_root / "condition_gate" / "main_menu_state.provider.resync.json",
                    turn_index,
                )
                current_provider_source = resynced_source
                source_path = resynced_source["path"]
                source_sha256 = resynced_source["sha256"]
            except (OSError, ValueError, RuntimeError):
                snapshot = None
        if snapshot is None:
            self.tracker.mark_dirty()
            if _is_race_day_main_menu(source_path):
                # Race-day menus do not render the mood/vitality panel needed
                # for a quick snapshot.  A fresh probe would fail the same way,
                # so bypass the gate conservatively and let the race route run.
                summary = {
                    "schema_version": "condition_turn_summary.v1",
                    "policy": ConditionProbePolicy.TRIGGERED.value,
                    "status": "race_day_bypass",
                    "dirty": True,
                    "probe_performed": False,
                    "probe_reasons": [],
                    "last_explicit_probe_turn": self.tracker.last_explicit_probe_turn,
                    "next_periodic_due_turn": (
                        (self.tracker.last_explicit_probe_turn or 0)
                        + self.tracker.audit_interval
                        if self.tracker.audit_interval
                        else None
                    ),
                    "report_sha256": self.tracker.report_sha256,
                    "source_frame_sha256": self.tracker.source_frame_sha256,
                    "authority_id": None,
                    "provider_source_sha256": source_sha256,
                    "authority_rebound": False,
                    "recovery_reason": recovery_reason,
                }
                turn_root.mkdir(parents=True, exist_ok=True)
                _write_condition_turn_summary(turn_root, summary)
                return _ConditionTurnAuthority(
                    report_path=None,  # type: ignore[arg-type]
                    binding_key=None,  # type: ignore[arg-type]
                    summary=summary,
                    provider_source={
                        "path": source_path,
                        "sha256": source_sha256,
                        "consensus_paths": tuple(
                            current_provider_source.get("consensus_paths", ())
                        ),
                    },
                )
            if not critical_race:
                raise _ConditionGateFailure("condition_quick_snapshot_unstable")
        else:
            self.tracker.observe_main_menu(snapshot)
        decision = decide_condition_probe(
            ConditionProbePolicy.TRIGGERED,
            self.tracker,
            turn_index,
            critical_race,
        )
        binding_key = secrets.token_hex(32)
        probe_performed = decision.required
        authority_id: str | None = self.tracker.report_sha256

        if decision.required:
            report_path, authority_id = self._apply_fresh_probe(turn_root, turn_id, turn_index, binding_key)
        else:
            if (
                self.tracker.dirty
                or self.tracker.status is ConditionStatus.UNKNOWN
                or not self.tracker.report_sha256
            ):
                raise _ConditionGateFailure("condition_authority_unavailable")
            authority_id = self.tracker.report_sha256
            negative_recheck = (
                self.args.condition_triggered_recovery
                and self.tracker.status is ConditionStatus.NEGATIVE
                and self.tracker.last_explicit_probe_turn is not None
                and self.tracker.last_explicit_probe_turn < turn_index
            )
            if negative_recheck:
                try:
                    self.authority_cache.validate(authority_id)
                except ValueError as exc:
                    if str(exc) != "condition_authority_missing":
                        raise _ConditionGateFailure(
                            "condition_authority_unavailable"
                        ) from exc
                    recovery_reason = "condition_authority_missing"
                except OSError as exc:
                    raise _ConditionGateFailure(
                        "condition_authority_unavailable"
                    ) from exc
                else:
                    recovery_reason = "condition_negative_recheck"
                report_path, authority_id = self._apply_fresh_probe(turn_root, turn_id, turn_index, binding_key)
                probe_performed = True
            else:
                try:
                    materialized = self.authority_cache.materialize_formal_context(
                        authority_id=authority_id,
                        turn_root=turn_root,
                        turn_id=turn_id,
                        turn_index=turn_index,
                        binding_key=binding_key,
                    )
                    report_path = materialized.report_path
                except ValueError as exc:
                    if not (
                        self.args.condition_triggered_recovery
                        and str(exc) == "condition_authority_missing"
                    ):
                        raise _ConditionGateFailure(
                            "condition_authority_unavailable"
                        ) from exc
                    report_path, authority_id = self._apply_fresh_probe(turn_root, turn_id, turn_index, binding_key)
                    probe_performed = True
                    recovery_reason = "condition_authority_missing"
                except OSError as exc:
                    raise _ConditionGateFailure(
                        "condition_authority_unavailable"
                    ) from exc
        next_due = None
        if self.tracker.audit_interval:
            next_due = (self.tracker.last_explicit_probe_turn or 0) + self.tracker.audit_interval
        summary = {
            "schema_version": "condition_turn_summary.v1",
            "policy": ConditionProbePolicy.TRIGGERED.value,
            "status": self.tracker.status.value,
            "dirty": self.tracker.dirty,
            "probe_performed": probe_performed,
            "probe_reasons": list(decision.reasons),
            "last_explicit_probe_turn": self.tracker.last_explicit_probe_turn,
            "next_periodic_due_turn": next_due,
            "report_sha256": self.tracker.report_sha256,
            "source_frame_sha256": self.tracker.source_frame_sha256,
            "authority_id": authority_id,
            "provider_source_sha256": source_sha256,
            "authority_rebound": not probe_performed,
            "recovery_reason": recovery_reason,
        }
        turn_root.mkdir(parents=True, exist_ok=True)
        _write_condition_turn_summary(turn_root, summary)
        return _ConditionTurnAuthority(
            report_path=report_path,
            binding_key=binding_key,
            summary=summary,
            provider_source={
                "path": source_path,
                "sha256": source_sha256,
                "consensus_paths": tuple(
                    current_provider_source.get("consensus_paths", ())
                ),
            },
        )

    def _apply_fresh_probe(self, turn_root, turn_id, turn_index, binding_key) -> tuple[Path, str]:
        report_path, _probe_report, code = _run_explicit_condition_probe(
            self.args,
            turn_root,
            turn_id=turn_id,
            turn_index=turn_index,
            formal_condition_binding_key=binding_key,
        )
        if code != 0 or report_path is None:
            raise _ConditionGateFailure("condition_probe_failed")
        try:
            formal = load_explicit_condition_context(
                report_path,
                required_turn_root=turn_root,
                formal_live=True,
                formal_binding_key=binding_key,
                expected_turn_id=turn_id,
                expected_turn_index=turn_index,
            )
            source = formal["metadata"]["source"]["condition_source_sha256"]
            assessment = load_condition_assessment(
                report_path=report_path,
                artifact_path=report_path.parent / "ability_details.png",
                expected_source_sha256=source,
            )
            if assessment["status"] == ConditionStatus.UNKNOWN.value:
                raise ValueError("condition_assessment_unknown")
            self.tracker.apply_assessment(assessment, turn_index)
            cached = self.authority_cache.store_verified(
                report_path=report_path,
                artifact_path=report_path.parent / "ability_details.png",
                assessment=assessment,
            )
        except (KeyError, OSError, ValueError) as exc:
            raise _ConditionGateFailure("condition_probe_failed") from exc
        return report_path, cached.authority_id


def _prepare_condition_turn_authority(
    *,
    args: argparse.Namespace,
    tracker: ConditionTracker,
    tracker_store: ConditionTrackerStore,
    authority_cache: ConditionAuthorityCache,
    current_provider_source: dict[str, Any],
    turn_root: Path,
    turn_id: str,
    turn_index: int,
    critical_race: bool,
    recovery_reason: str | None,
    control_driver: CooperativeRunnerDriver | None = None,
) -> _ConditionTurnAuthority:
    return _ConditionTurnCoordinator(
        args=args,
        tracker=tracker,
        tracker_store=tracker_store,
        authority_cache=authority_cache,
        resync_provider=lambda source, destination: _capture_condition_resync_source(
            args,
            source,
            destination,
            control_driver=control_driver,
        ),
    ).prepare(
        current_provider_source=current_provider_source,
        turn_root=turn_root,
        turn_id=turn_id,
        turn_index=turn_index,
        critical_race=critical_race,
        recovery_reason=recovery_reason,
    )


def _save_condition_tracker_after_action(
    *,
    args: argparse.Namespace,
    tracker: ConditionTracker,
    tracker_store: ConditionTrackerStore,
    turn_index: int,
    summary: dict[str, Any] | None,
) -> None:
    reasons = ()
    if isinstance(summary, dict):
        raw_reasons = summary.get("probe_reasons", [])
        if isinstance(raw_reasons, list):
            reasons = tuple(ConditionProbeReason(reason) for reason in raw_reasons)
    tracker_store.save(
        run_id=Path(args.dashboard_run_dir).name,
        last_committed_turn=turn_index,
        tracker=tracker,
        probe_reasons=reasons,
    )


def _write_condition_turn_summary(turn_root: Path, summary: dict[str, Any]) -> None:
    """Atomically publish the summary consumed by dashboard archival."""
    turn_root.mkdir(parents=True, exist_ok=True)
    destination = turn_root / "condition_turn_summary.json"
    payload = json.dumps(summary, ensure_ascii=False, sort_keys=True, indent=2) + "\n"
    temporary = destination.with_name(f".{destination.name}.{secrets.token_hex(8)}.tmp")
    try:
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, destination)
        if destination.read_text(encoding="utf-8") != payload:
            raise OSError("condition_turn_summary_atomic_verify_failed")
    finally:
        temporary.unlink(missing_ok=True)


def _apply_condition_route_risk_and_persist(
    *,
    args: argparse.Namespace,
    tracker: ConditionTracker,
    tracker_store: ConditionTrackerStore,
    turn_index: int,
    turn_root: Path,
    turn_entry: dict[str, Any],
    summary: dict[str, Any] | None,
) -> None:
    """Persist conservative event-chain invalidation before dashboard archival."""
    if not apply_event_chain_risk(tracker, turn_entry.get("route_steps", [])):
        return
    if summary is not None:
        summary["dirty"] = True
        _write_condition_turn_summary(turn_root, summary)
    _save_condition_tracker_after_action(
        args=args,
        tracker=tracker,
        tracker_store=tracker_store,
        turn_index=turn_index,
        summary=summary,
    )


def _apply_pre_route_condition_risk_and_persist(
    *,
    args: argparse.Namespace,
    tracker: ConditionTracker,
    tracker_store: ConditionTrackerStore,
    pre_route_report: dict[str, Any],
) -> None:
    """Persist pre-action event risk against the last genuinely committed turn."""
    if not apply_event_chain_risk(tracker, pre_route_report.get("route_steps", [])):
        return
    prior_committed_turn = args.start_turn_index - 1
    if prior_committed_turn < 0:
        raise ValueError("condition_pre_route_prior_turn_invalid")
    _save_condition_tracker_after_action(
        args=args,
        tracker=tracker,
        tracker_store=tracker_store,
        turn_index=prior_committed_turn,
        summary=None,
    )
