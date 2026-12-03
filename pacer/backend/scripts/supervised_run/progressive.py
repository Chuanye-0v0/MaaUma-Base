"""Progressive for the supervised UG parent runner."""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from core.auto_trainer.progressive_route_action_port import DryRunProgressiveActionPort
from core.auto_trainer.progressive_route_graph import ProgressiveRouteGraph
from core.auto_trainer.progressive_route_packet import load_transition_packet
from core.auto_trainer.progressive_route_recognizer import ScopedRouteRecognizer
from core.auto_trainer.progressive_route_runner import ProgressiveRouteRunner, TransitionStore
from core.auto_trainer.progressive_route_runtime import (
    CapturedRouteFrame,
    ProgressiveRouteRuntime,
)
from core.auto_trainer.progressive_route_session import ProgressiveRouteSession
from core.auto_trainer.screen_graph import ScreenGraph


def _run_progressive_supervised(
    args: argparse.Namespace,
) -> tuple[dict[str, Any], int]:
    base: dict[str, Any] = {
        "run_session_id": args.run_session_id,
        "route_engine": "progressive",
        "requested_training_turns": args.max_training_turns,
        "completed_training_turns": 0,
        "performed": False,
    }
    if args.mode != "dry-run":
        return (
            {
                **base,
                "is_valid": False,
                "status": "stopped",
                "stop_reason": "progressive_live_not_authorized",
            },
            2,
        )
    try:
        session, store = _validate_progressive_resume_inputs(args)
        if args.progressive_max_directives <= 0:
            raise ValueError("progressive_max_directives_must_be_positive")
        progressive_runner = _build_progressive_dry_run_runner(
            args,
            session=session,
            store=store,
        )
    except (OSError, UnicodeError, ValueError) as exc:
        return (
            {
                **base,
                "is_valid": False,
                "status": "stopped",
                "stop_reason": f"progressive_resume_invalid:{exc}",
            },
            2,
        )
    try:
        result = progressive_runner.run(args.progressive_max_directives)
        session.save(args.progressive_session)
        load_transition_packet(
            store.packet_path,
            session=session,
            expected_run_session_id=args.run_session_id,
        )
    except (OSError, UnicodeError, ValueError, RuntimeError) as exc:
        return (
            {
                **base,
                "is_valid": False,
                "status": "stopped",
                "stop_reason": f"progressive_runner_failed:{exc}",
            },
            2,
        )
    if not isinstance(result, str):
        return (
            {
                **base,
                "is_valid": False,
                "status": "stopped",
                "stop_reason": "progressive_runner_result_invalid",
            },
            2,
        )
    completed = result in {"career_complete", "career_complete_main"}
    bounded = result == "max_directives_exhausted"
    valid_stop = result.startswith(
        ("explicit_probe:", "collect_scenario:", "handoff:", "controlled_stop:")
    )
    return (
        {
            **base,
            "is_valid": completed or bounded or valid_stop,
            "status": "completed" if completed or bounded else "stopped",
            "stop_reason": result,
        },
        0 if completed or bounded or valid_stop else 2,
    )


def _validate_progressive_resume_inputs(
    args: argparse.Namespace,
) -> tuple[ProgressiveRouteSession, TransitionStore]:
    if not args.progressive_run_id:
        raise ValueError("progressive_run_id_required")
    if not args.progressive_session:
        raise ValueError("progressive_session_required")
    if not args.progressive_transition_packet:
        raise ValueError("progressive_transition_packet_required")
    if not args.progressive_frame_trace:
        raise ValueError("progressive_frame_trace_required")
    if not args.progressive_frame_trace_sha256:
        raise ValueError("progressive_frame_trace_sha256_required")
    session = ProgressiveRouteSession.load(args.progressive_session)
    if session.run_session_id != args.run_session_id:
        raise ValueError("progressive_session_run_session_mismatch")
    packet_path = Path(args.progressive_transition_packet).resolve(strict=True)
    store = TransitionStore(
        packet_path.parent.parent,
        run_id=args.progressive_run_id,
        session_id=args.run_session_id,
    )
    if store.packet_path.resolve(strict=True) != packet_path:
        raise ValueError("progressive_transition_packet_store_mismatch")
    store.load_last_directive_sequence(session)
    load_transition_packet(
        packet_path,
        session=session,
        expected_run_session_id=args.run_session_id,
    )
    return session, store


class _StructuredTraceFrameSource:
    _FIELDS = frozenset(
        {
            "path",
            "source_sha256",
            "captured_at",
            "stable",
            "period_key",
            "calendar_ordinal",
            "perception",
        }
    )

    def __init__(self, path: Path, expected_sha256: str) -> None:
        payload = path.read_bytes()
        actual = hashlib.sha256(payload).hexdigest()
        if actual != expected_sha256:
            raise ValueError("progressive_frame_trace_sha256_mismatch")
        self._frames: list[CapturedRouteFrame] = []
        for line in payload.decode("utf-8").splitlines():
            if not line.strip():
                continue
            raw = json.loads(line)
            if not isinstance(raw, dict) or set(raw) != self._FIELDS:
                raise ValueError("progressive_frame_trace_record_invalid")
            self._frames.append(CapturedRouteFrame(**raw))
        if not self._frames:
            raise ValueError("progressive_frame_trace_empty")

    def capture(
        self,
        candidate_detector_ids: tuple[str, ...],
    ) -> CapturedRouteFrame:
        if not candidate_detector_ids:
            raise ValueError("progressive_candidate_detector_ids_empty")
        if not self._frames:
            raise ValueError("progressive_frame_trace_exhausted")
        return self._frames.pop(0)


class _OfflineProgressiveDriver:
    def __init__(self, *, run_id: str, session_id: str) -> None:
        self.port = SimpleNamespace(run_id=run_id, session_id=session_id)

    def reach(self, boundary: str) -> None:
        if not boundary:
            raise ValueError("progressive_boundary_empty")

    def after_fresh_frame(self, evidence: object) -> None:
        if getattr(evidence, "sha256", None) is None:
            raise ValueError("progressive_fresh_frame_evidence_invalid")


def _build_progressive_dry_run_runner(
    args: argparse.Namespace,
    *,
    session: ProgressiveRouteSession,
    store: TransitionStore,
) -> ProgressiveRouteRunner:
    graph = ProgressiveRouteGraph.load()
    runtime = ProgressiveRouteRuntime(
        graph,
        session,
        ScopedRouteRecognizer(graph, ScreenGraph.load()),
    )
    source = _StructuredTraceFrameSource(
        Path(args.progressive_frame_trace),
        args.progressive_frame_trace_sha256,
    )
    return ProgressiveRouteRunner(
        runtime=runtime,
        frame_source=source,
        action_port=DryRunProgressiveActionPort(),
        driver=_OfflineProgressiveDriver(
            run_id=args.progressive_run_id,
            session_id=args.run_session_id,
        ),
        transition_store=store,
        wait=lambda _seconds: None,
    )
