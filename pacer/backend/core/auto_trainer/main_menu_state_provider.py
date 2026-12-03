from __future__ import annotations

import copy
import hashlib
import json
import math
import os
import re
import tempfile
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from core.main_menu_state import (
    HIGH_CONFIDENCE, OPTIONAL_DECISION_FIELDS, REQUIRED_FOR_NUMERIC_STATE, SUPPORTED_SIZES,
    analyze_main_menu_state, field_confidence_accepted, _is_valid_for_training,
    _normalize_main_menu_image, _numeric_fields_complete,
)
from core.auto_trainer.career_goal_perception import (
    _GOAL_REGION_READER as _CALENDAR_REGION_READER,
    match_main_menu_count_goal,
    match_main_menu_named_goal,
)
from core.auto_trainer.race_calendar import RaceCalendar, career_global_turn

import logging as _logging
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.main_menu_state_provider_parts import (
    calendar as _calendar,
    projection as _projection,
)

_hooks = _ModuleHooks(globals())
_logger = _logging.getLogger(__name__)


SCHEMA_VERSION = "main_menu_state_context.v1"
TARGET_IDS = {"参加初级新人战": "participate_in_debut_race"}
STAT_FIELDS = OPTIONAL_DECISION_FIELDS


class MainMenuStateProviderError(RuntimeError):
    """Stable failure raised when a provider artifact cannot be safely written."""


def provide_main_menu_state(
    source_png_path: str | Path,
    output_path: str | Path,
    *,
    turn_index: int,
    scenario: str | None = "grand_masters",
    tracker: Any | None = None,
    consensus_png_paths: list[str | Path] | tuple[str | Path, ...] | None = None,
    race_calendar: RaceCalendar | None = None,
) -> dict[str, Any]:
    """Analyze one ready-main-menu PNG and atomically persist its state context."""
    source_path = Path(source_png_path)
    destination = Path(output_path)
    if _paths_conflict(source_path, destination):
        raise MainMenuStateProviderError("source_output_path_conflict")

    if isinstance(turn_index, bool) or not isinstance(turn_index, int) or turn_index < 0:
        raise MainMenuStateProviderError("main_menu_state_provider_turn_index_invalid")

    try:
        png_bytes = source_path.read_bytes()
    except OSError as error:
        raise MainMenuStateProviderError(
            "main_menu_state_provider_read_failed"
        ) from error

    actual_sha256 = hashlib.sha256(png_bytes).hexdigest()
    observation = _analyze_for_scenario(png_bytes, scenario)
    calendar_anchor = (
        _build_career_calendar_anchor(png_bytes, observation, race_calendar)
        if race_calendar is not None and scenario == "grand_masters" else None
    )
    observation, consensus = _apply_ready_main_menu_consensus(
        source_path=source_path,
        source_sha256=actual_sha256,
        observation=observation,
        consensus_png_paths=consensus_png_paths,
        scenario=scenario,
    )
    tracker_observation = tracker.observe(observation) if tracker is not None else None
    report = _build_report(
        source_path=source_path,
        png_bytes=png_bytes,
        actual_sha256=actual_sha256,
        observation=observation,
        turn_index=turn_index,
        scenario=scenario,
        tracker_observation=tracker_observation,
        consensus=consensus,
    )
    if calendar_anchor is not None:
        calendar_anchor["goal_achieved_marker"] = _read_goal_achieved_marker(
            png_bytes, calendar_anchor,
        )
        report["career_calendar_anchor"] = calendar_anchor
        if report["state_context"] is not None:
            report["state_context"]["scenario_state"]["career_calendar_anchor"] = copy.deepcopy(calendar_anchor)
    if scenario == "larc":
        period = read_main_menu_date(png_bytes, observation, allow_pre_debut=True)
        report["larc_period"] = period
        if report["state_context"] is not None:
            report["state_context"]["scenario_state"]["larc_period"] = copy.deepcopy(period)
            from core.larc_growth_reader import read_menu_growth
            image = cv2.imdecode(np.frombuffer(png_bytes, dtype=np.uint8), cv2.IMREAD_COLOR)
            growth = read_menu_growth(image, turn_index,
                period=period.get("value") if period.get("status") == "verified" else None)
            growth["source_frame_sha256"] = actual_sha256
            report["state_context"]["scenario_state"]["larc_growth_observation"] = growth
    _atomic_write_json(destination, report)
    return report


def _analyze_for_scenario(png_bytes: bytes, scenario: str | None) -> dict[str, Any]:
    if scenario == "grand_masters":
        return analyze_main_menu_state(png_bytes)
    return analyze_main_menu_state(png_bytes, scenario=scenario)


def _read_goal_achieved_marker(
    png_bytes: bytes, calendar_anchor: dict[str, Any],
) -> dict[str, Any]:
    """Verify the orange target-header phrase only after the same-frame anchor."""
    return _calendar._read_goal_achieved_marker(_hooks, png_bytes, calendar_anchor)


def _calendar_foreground_date(image: np.ndarray):
    """One bounded same-frame OCR variant; never guess unreadable dates."""
    return _calendar._calendar_foreground_date(_hooks, image)


def _read_main_menu_header(
    png_bytes: bytes,
    atomic_observation: dict[str, Any],
    *,
    require_remaining: bool,
    date_line_only: bool = False,
) -> dict[str, Any]:
    return _calendar._read_main_menu_header(
        _hooks, png_bytes, atomic_observation, require_remaining=require_remaining,
        date_line_only=date_line_only,
    )


def read_main_menu_date(
    png_bytes: bytes, observation: dict[str, Any], *, allow_pre_debut: bool = False,
) -> dict[str, Any]:
    """Read a same-frame calendar date, without inferring a goal or global turn."""
    return _calendar.read_main_menu_date(
        _hooks, png_bytes, observation, allow_pre_debut=allow_pre_debut,
    )


def _parse_header_date_value(text: str) -> dict[str, Any] | None:
    return _calendar._parse_header_date_value(_hooks, text)


def _match_main_menu_fan_goal(goal_text: object) -> dict[str, object] | None:
    return _calendar._match_main_menu_fan_goal(_hooks, goal_text)


def _build_career_calendar_anchor(
    png_bytes: bytes,
    atomic_observation: dict[str, Any],
    calendar: RaceCalendar,
) -> dict[str, Any]:
    return _calendar._build_career_calendar_anchor(_hooks, png_bytes, atomic_observation, calendar)


def _paths_conflict(source: Path, destination: Path) -> bool:
    if source.exists() and destination.exists():
        try:
            return os.path.samefile(source, destination)
        except OSError:
            _logger.debug("File identity unavailable; comparing resolved paths", exc_info=True)
    return os.path.normcase(str(source.resolve(strict=False))) == os.path.normcase(
        str(destination.resolve(strict=False))
    )


def _apply_ready_main_menu_consensus(
    *,
    source_path: Path,
    source_sha256: str,
    observation: dict[str, Any],
    consensus_png_paths: list[str | Path] | tuple[str | Path, ...] | None,
    scenario: str | None = "grand_masters",
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    if not consensus_png_paths:
        return observation, None

    sources = [{"path": str(source_path), "sha256": source_sha256}]
    observations = [observation]
    seen_sha256 = {source_sha256}
    for raw_path in consensus_png_paths:
        path = Path(raw_path)
        try:
            png_bytes = path.read_bytes()
        except OSError as error:
            raise MainMenuStateProviderError(
                "main_menu_state_provider_consensus_read_failed"
            ) from error
        sha256 = hashlib.sha256(png_bytes).hexdigest()
        sources.append({"path": str(path), "sha256": sha256})
        if sha256 in seen_sha256:
            return _reject_consensus(observation, sources, "source_sha256_not_independent")
        seen_sha256.add(sha256)
        observations.append(_analyze_for_scenario(png_bytes, scenario))

    layout = _ready_main_menu_layout(observations[0])
    remaining_turns = _verified_remaining_turns(observations[0])
    if layout is None:
        return _reject_consensus(observation, sources, "primary_not_verified_ready_main_menu")
    if remaining_turns is None:
        return _reject_consensus(observation, sources, "primary_remaining_turns_unverified")

    for candidate in observations[1:]:
        if _ready_main_menu_layout(candidate) != layout:
            return _reject_consensus(observation, sources, "screen_or_layout_mismatch")
        if _verified_remaining_turns(candidate) != remaining_turns:
            return _reject_consensus(observation, sources, "remaining_turns_conflict")

    merged = copy.deepcopy(observation)
    fields = merged.get("fields")
    if not isinstance(fields, dict):
        return _reject_consensus(observation, sources, "primary_fields_invalid")
    merged_fields: list[str] = []
    field_names = set().union(
        *(item.get("fields", {}).keys() for item in observations if isinstance(item.get("fields"), dict))
    )
    for name in sorted(field_names):
        candidates = [
            item.get("fields", {}).get(name)
            for item in observations
            if isinstance(item.get("fields"), dict)
        ]
        confident = [item for item in candidates if _field_is_high_confidence(item)]
        if not confident:
            continue
        reference = confident[0].get("value")
        if any(not _values_match(reference, item.get("value")) for item in confident[1:]):
            return _reject_consensus(observation, sources, f"field_conflict:{name}")
        if len(confident) != len(observations):
            continue
        chosen = max(confident, key=lambda item: float(item["confidence"]))
        evidence = copy.deepcopy(chosen.get("evidence", {}))
        if not isinstance(evidence, dict):
            evidence = {}
        evidence["ready_main_menu_consensus"] = {
            "source_sha256": [item["sha256"] for item in sources],
            "source_count": len(sources),
            "value_agreement": True,
        }
        chosen = copy.deepcopy(chosen)
        chosen["evidence"] = evidence
        fields[name] = chosen
        merged_fields.append(name)

    merged["numeric_state_complete"] = _numeric_fields_complete(fields)
    merged["valid_for_training"] = (_is_valid_for_training(fields) if scenario == "larc"
                                    else merged["numeric_state_complete"])
    return merged, {
        "status": "accepted",
        "source_count": len(sources),
        "sources": sources,
        "layout": layout,
        "remaining_turns": remaining_turns,
        "merged_fields": merged_fields,
    }


def _reject_consensus(
    observation: dict[str, Any], sources: list[dict[str, str]], reason: str
) -> tuple[dict[str, Any], dict[str, Any]]:
    rejected = copy.deepcopy(observation)
    rejected.update(valid_for_training=False, numeric_state_complete=False)
    errors = rejected.get("errors")
    if not isinstance(errors, list):
        errors = []
        rejected["errors"] = errors
    errors.append(f"ready_main_menu_consensus_{reason}")
    return rejected, {
        "status": "rejected",
        "reason": reason,
        "source_count": len(sources),
        "sources": sources,
    }


def _ready_main_menu_layout(observation: dict[str, Any]) -> dict[str, Any] | None:
    fields = observation.get("fields")
    if not isinstance(fields, dict):
        return None
    screen = fields.get("screen")
    if not _field_is_high_confidence(screen) or screen.get("value") != "main_menu":
        return None
    source = observation.get("source")
    normalization = observation.get("normalization")
    canonical_size = observation.get("canonical_size")
    if not isinstance(source, dict) or not isinstance(normalization, dict):
        return None
    size = source.get("size")
    if not isinstance(size, list) or not isinstance(canonical_size, list):
        return None
    mode = normalization.get("mode")
    scale = normalization.get("scale")
    if not isinstance(mode, str) or not isinstance(scale, list):
        return None
    return {
        "source_size": copy.deepcopy(size),
        "canonical_size": copy.deepcopy(canonical_size),
        "normalization_mode": mode,
        "normalization_scale": copy.deepcopy(scale),
    }


def _verified_remaining_turns(observation: dict[str, Any]) -> int | None:
    fields = observation.get("fields")
    if not isinstance(fields, dict):
        return None
    remaining = fields.get("remaining_turns")
    if not _field_is_high_confidence(remaining):
        return None
    value = remaining.get("value")
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _field_is_high_confidence(field: Any) -> bool:
    return field_confidence_accepted(field)


def _values_match(left: Any, right: Any) -> bool:
    try:
        return json.dumps(left, sort_keys=True, allow_nan=False) == json.dumps(
            right, sort_keys=True, allow_nan=False
        )
    except (TypeError, ValueError):
        return False


def _build_report(
    *,
    source_path: Path,
    png_bytes: bytes,
    actual_sha256: str,
    observation: dict[str, Any],
    turn_index: int,
    scenario: str | None,
    tracker_observation: dict[str, Any] | None,
    consensus: dict[str, Any] | None,
) -> dict[str, Any]:
    return _projection._build_report(
        _hooks, source_path=source_path, png_bytes=png_bytes, actual_sha256=actual_sha256,
        observation=observation, turn_index=turn_index, scenario=scenario,
        tracker_observation=tracker_observation, consensus=consensus,
    )


def main_menu_navigation_check(
    observation: dict[str, Any], image: np.ndarray | None, *, scenario: str | None,
) -> dict[str, Any]:
    """Share the existing entry-only allowance, not a training-action gate.

    A complete analyzer result keeps its normal meaning. On L'Arc only, unread
    stats may instead be obtained on the training page; screen, remaining turns,
    vitality and ready controls are still required on this same frame. This
    helper neither reads another frame nor fills in missing numbers.
    """
    return _projection.main_menu_navigation_check(_hooks, observation, image, scenario=scenario)


def _normalized_fields(fields: Any) -> dict[str, Any]:
    return _projection._normalized_fields(_hooks, fields)


def _normalize_target_field(field: dict[str, Any]) -> None:
    return _projection._normalize_target_field(_hooks, field)


def _json_safe_target_string(value: Any) -> bool:
    return _projection._json_safe_target_string(_hooks, value)


def _confidence_is_valid(value: Any) -> bool:
    return _projection._confidence_is_valid(_hooks, value)


def _normalize_confidence(value: Any) -> float | None:
    return _projection._normalize_confidence(_hooks, value)


def _confidence_label(value: Any) -> str:
    return _projection._confidence_label(_hooks, value)


def _project_state_context(
    fields: dict[str, Any], turn_index: int, scenario: str | None
) -> dict[str, Any]:
    return _projection._project_state_context(_hooks, fields, turn_index, scenario)


def _verified_target_text(field: dict[str, Any] | None) -> str | None:
    return _projection._verified_target_text(_hooks, field)


def _target_field_metadata(field: dict[str, Any] | None) -> dict[str, Any]:
    return _projection._target_field_metadata(_hooks, field)


def _target_confidence(field: dict[str, Any] | None, target_text: str | None) -> float:
    return _projection._target_confidence(field, target_text)


def _field_metadata(field: dict[str, Any] | None) -> dict[str, Any]:
    return _projection._field_metadata(_hooks, field)


def _runner_field_metadata(turn_index: int) -> dict[str, Any]:
    return _projection._runner_field_metadata(turn_index)


def _optional_value(field: dict[str, Any] | None) -> Any:
    return _projection._optional_value(_hooks, field)


def _mood_value(field: dict[str, Any] | None) -> str:
    return _projection._mood_value(_hooks, field)


def _mood_risk(field: dict[str, Any] | None) -> str | None:
    return _projection._mood_risk(_hooks, field)


def _vitality_percent(field: dict[str, Any] | None) -> float | None:
    return _projection._vitality_percent(_hooks, field)


def _fragment_state(fragment_count: Any) -> str:
    return _projection._fragment_state(fragment_count)


def _atomic_write_json(destination: Path, report: dict[str, Any]) -> None:
    try:
        payload = _serialize_report(report)
    except (TypeError, ValueError) as error:
        raise MainMenuStateProviderError(
            "main_menu_state_provider_serialize_failed"
        ) from error

    try:
        destination.parent.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        raise MainMenuStateProviderError(
            "main_menu_state_provider_write_failed"
        ) from error

    temporary_path: Path | None = None
    stage = "write"
    try:
        temporary_path = _write_temp_json(destination, payload)
        stage = "replace"
        os.replace(temporary_path, destination)
        temporary_path = None
    except OSError as error:
        raise MainMenuStateProviderError(
            f"main_menu_state_provider_{stage}_failed"
        ) from error
    finally:
        if temporary_path is not None:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                _logger.debug("Could not remove temporary report after replace failure", exc_info=True)

    # Directory fsync is not available on all Windows filesystems; replacement remains atomic.
    _fsync_parent_directory(destination.parent)


def _serialize_report(report: dict[str, Any]) -> bytes:
    return (
        json.dumps(
            report,
            allow_nan=False,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")


def _write_temp_json(destination: Path, payload: bytes) -> Path:
    temporary_path: Path | None = None
    complete = False
    try:
        with tempfile.NamedTemporaryFile(
            mode="xb",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            stream.write(payload)
            stream.flush()
            os.fsync(stream.fileno())
        complete = True
        return temporary_path
    finally:
        if temporary_path is not None and not complete:
            try:
                temporary_path.unlink(missing_ok=True)
            except OSError:
                _logger.debug("Could not remove incomplete temporary report", exc_info=True)


def _fsync_parent_directory(parent: Path) -> None:
    try:
        descriptor = os.open(parent, os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(descriptor)
    except OSError:
        _logger.debug("Directory fsync unavailable after atomic replace", exc_info=True)
    finally:
        try:
            os.close(descriptor)
        except OSError:
            _logger.debug("Could not close parent directory after fsync", exc_info=True)
