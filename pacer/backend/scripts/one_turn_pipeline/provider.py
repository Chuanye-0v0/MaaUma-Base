"""Provider for the one-turn UG parent pipeline."""
from __future__ import annotations

import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
from typing import Any
from core.auto_trainer.config import load_goal_config
from core.auto_trainer.main_menu_state_provider import (
    SCHEMA_VERSION as MAIN_MENU_STATE_CONTEXT_SCHEMA_VERSION,
    provide_main_menu_state,
)
from .artifacts import _atomic_write_json, _canonical_json_equal, _sha256_file


def _prepare_provider_state_context(args: argparse.Namespace) -> dict[str, Any] | None:
    if not args.state_context_provider:
        return None
    if args.state_context_provider != "main-menu-png":
        return {"is_valid": False, "error": "state_context_provider_unknown"}
    if args.start_screen != "main-menu":
        return {
            "is_valid": False,
            "error": "state_context_provider_requires_main_menu_start_screen",
        }
    if not args.main_menu_screenshot_path:
        return {"is_valid": False, "error": "main_menu_screenshot_path_required"}
    if not args.output_root:
        return {"is_valid": False, "error": "provider_output_root_required"}
    try:
        goal_scenario = load_goal_config(args.goal_config).scenario
    except Exception as exc:
        return {
            "is_valid": False,
            "error": f"goal_config_invalid:{type(exc).__name__}: {exc}",
        }

    screenshot_path = Path(args.main_menu_screenshot_path)
    if not screenshot_path.is_file():
        return {
            "is_valid": False,
            "error": f"main_menu_screenshot_missing:{screenshot_path}",
        }
    consensus_paths = [
        Path(path) for path in args.main_menu_consensus_screenshot_path
    ]
    for consensus_path in consensus_paths:
        if not consensus_path.is_file():
            return {
                "is_valid": False,
                "error": f"main_menu_consensus_screenshot_missing:{consensus_path}",
            }
        if _same_file_or_resolved_path(screenshot_path, consensus_path):
            return {
                "is_valid": False,
                "error": "main_menu_consensus_source_not_independent",
            }
    provider_root = Path(args.output_root)
    provider_path = provider_root / "state_context.provider.json"
    source_path = provider_root / "state_context.provider.source.json"
    snapshot_path = provider_root / "state_context.json"
    source_frame_path = provider_root / "state_context.source_frame.png"
    conflict = _provider_path_conflict(
        screenshot_path,
        {
            "provider_wrapper": provider_path,
            "context_source": source_path,
            "capture_snapshot": snapshot_path,
            "source_frame_archive": source_frame_path,
        },
    )
    if conflict is not None:
        return {"is_valid": False, "error": conflict}
    for consensus_path in consensus_paths:
        conflict = _provider_path_conflict(consensus_path, {
            "provider_wrapper": provider_path,
            "context_source": source_path,
            "capture_snapshot": snapshot_path,
            "source_frame_archive": source_frame_path,
        })
        if conflict is not None:
            return {"is_valid": False, "error": conflict}
    archive_error = _archive_source_screenshot(
        screenshot_path,
        source_frame_path,
    )
    if archive_error is not None:
        return {
            "is_valid": False,
            "error": archive_error,
            "source_screenshot_path": str(screenshot_path),
            "source_screenshot_archive_path": str(source_frame_path),
        }
    try:
        cached = getattr(args, "_main_menu_provider_report", None)
        if (isinstance(cached, dict) and not consensus_paths
                and cached.get("valid_for_training") is True
                and cached.get("state_context", {}).get("turn") == args.turn_index
                and cached.get("state_context", {}).get("scenario_state", {}).get("scenario") == goal_scenario
                and cached.get("source", {}).get("path") == str(screenshot_path)
                and cached.get("source", {}).get("sha256") == _sha256_file(source_frame_path)):
            provider_report = copy.deepcopy(cached)
            provider_report["source"]["path"] = str(source_frame_path)
            _atomic_write_json(provider_path, provider_report)
        else:
            provider_report = provide_main_menu_state(
                source_frame_path,
                provider_path,
                turn_index=args.turn_index,
                scenario=goal_scenario,
                consensus_png_paths=consensus_paths,
            )
    except Exception as exc:
        return {
            "is_valid": False,
            "error": f"{type(exc).__name__}: {exc}",
            "provider_path": str(provider_path),
            "source_screenshot_path": str(source_frame_path),
        }
    conflict = _provider_path_conflict(
        source_frame_path,
        {
            "provider_wrapper": provider_path,
            "context_source": source_path,
            "capture_snapshot": snapshot_path,
        },
    )
    if conflict is not None:
        return {"is_valid": False, "error": conflict}
    wrapper, wrapper_error = _read_and_validate_provider_wrapper(
        provider_path,
        source_frame_path,
        provider_report,
    )
    if wrapper_error is not None:
        return {
            "is_valid": False,
            "error": wrapper_error,
            "provider_path": str(provider_path),
            "source_screenshot_path": str(source_frame_path),
        }
    assert wrapper is not None
    state_context = wrapper["state_context"]
    if goal_scenario == "larc" and args.mode == "live":
        from core.auto_trainer.larc_expectation_history import guard_menu_expectation
        # Preserve the verified provider artifact; persist the guarded
        # projection as the source for capture, SS comparison and decisions.
        state_context = copy.deepcopy(state_context)
        session = Path(args.transition_session_json).parent if args.transition_session_json else None
        guard_menu_expectation({**wrapper, "state_context": state_context}, session,
                               args.run_session_id, args.turn_index)
    _atomic_write_json(source_path, state_context)
    args._provider_state_context_source_path = str(source_path)
    verified_source = wrapper["source"]
    return {
        "is_valid": True,
        "provider": "main-menu-png",
        "provider_path": str(provider_path),
        "state_context_source_path": str(source_path),
        "source_screenshot_path": str(verified_source["path"]),
        "source_screenshot_sha256": str(verified_source["sha256"]),
        "report": wrapper,
    }


def _archive_source_screenshot(
    source_path: Path,
    archive_path: Path,
) -> str | None:
    source = Path(source_path)
    archive = Path(archive_path)
    if source.is_symlink():
        return "source_screenshot_symlink_rejected"
    try:
        source_resolved = source.resolve(strict=True)
    except (FileNotFoundError, OSError):
        return "source_screenshot_archive_source_invalid"
    if not source_resolved.is_file():
        return "source_screenshot_archive_source_invalid"
    try:
        source_bytes = source_resolved.read_bytes()
    except OSError:
        return "source_screenshot_archive_source_invalid"
    if not source_bytes:
        return "source_screenshot_archive_source_empty"

    archive.parent.mkdir(parents=True, exist_ok=True)
    try:
        with archive.open("xb") as handle:
            handle.write(source_bytes)
    except FileExistsError:
        try:
            if archive.read_bytes() != source_bytes:
                return "source_screenshot_archive_conflict"
        except OSError:
            return "source_screenshot_archive_invalid"
    except OSError:
        return "source_screenshot_archive_write_failed"
    return None


def _provider_path_conflict(
    screenshot_path: Path,
    destinations: dict[str, Path],
) -> str | None:
    for label, destination in destinations.items():
        if _same_file_or_resolved_path(screenshot_path, destination):
            return f"state_context_provider_path_conflict:screenshot:{label}"
    return None


def _same_file_or_resolved_path(left: Path, right: Path) -> bool:
    if left.exists() and right.exists():
        try:
            if os.path.samefile(left, right):
                return True
        except OSError:
            pass
    return os.path.normcase(str(left.resolve(strict=False))) == os.path.normcase(
        str(right.resolve(strict=False))
    )


def _validate_progressive_scenario_paths(
    *,
    session_path: Path,
    audit_path: Path,
    protected_paths: dict[str, Path],
) -> None:
    if _same_file_or_resolved_path(session_path, audit_path):
        raise ValueError("progressive scenario session and audit paths conflict")
    for label, protected in protected_paths.items():
        if _same_file_or_resolved_path(session_path, protected):
            raise ValueError(f"progressive scenario session path conflicts with {label}")
        if _same_file_or_resolved_path(audit_path, protected):
            raise ValueError(f"progressive scenario audit path conflicts with {label}")


def _read_and_validate_provider_wrapper(
    provider_path: Path,
    screenshot_path: Path,
    provider_report: Any,
) -> tuple[dict[str, Any] | None, str | None]:
    try:
        wrapper = json.loads(provider_path.read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        return None, "provider_wrapper_missing"
    except (OSError, json.JSONDecodeError):
        return None, "provider_wrapper_invalid_json"
    if not isinstance(wrapper, dict):
        return None, "provider_wrapper_root_not_object"
    if not _canonical_json_equal(provider_report, wrapper):
        return None, "state_context_provider_persisted_mismatch"
    if wrapper.get("schema_version") != MAIN_MENU_STATE_CONTEXT_SCHEMA_VERSION:
        return None, "provider_wrapper_schema_invalid"
    if wrapper.get("valid_for_training") is not True:
        return None, "provider_wrapper_not_valid_for_training"
    if not isinstance(wrapper.get("state_context"), dict):
        return None, "provider_wrapper_state_context_invalid"
    source = wrapper.get("source")
    if not isinstance(source, dict):
        return None, "provider_wrapper_source_invalid"
    persisted_source_path = source.get("path")
    if not isinstance(persisted_source_path, str) or not persisted_source_path:
        return None, "provider_wrapper_source_path_mismatch"
    if os.path.normcase(str(Path(persisted_source_path).resolve(strict=False))) != os.path.normcase(
        str(screenshot_path.resolve(strict=False))
    ):
        return None, "provider_wrapper_source_path_mismatch"
    try:
        actual_sha256 = hashlib.sha256(screenshot_path.read_bytes()).hexdigest()
    except OSError:
        return None, "provider_source_screenshot_read_failed"
    if source.get("sha256") != actual_sha256:
        return None, "provider_wrapper_source_sha256_mismatch"
    return wrapper, None
