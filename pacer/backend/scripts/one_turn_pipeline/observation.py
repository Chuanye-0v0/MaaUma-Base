"""Build the training sidecar and verify page observations and their quality."""
from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any
from core.auto_trainer.config import load_goal_config
from core.auto_trainer.parser_sidecar import build_training_options_sidecar
from core.auto_trainer.pipeline_timing import timed_call
from core.auto_trainer.state import TRAINING_TYPES
from core.auto_trainer.training_page_observation import build_training_page_observation
from .capture import _stage_error
from .turn_state import PipelineTurn


def _read_training_pages(turn: PipelineTurn):
    args = turn.args
    capture_report = turn.capture_report
    execution_root = turn.execution_root
    manifest_path = turn.manifest_path
    provider_stage = turn.provider_stage
    state_context = turn.state_context
    # This goal is already bound to this call's fresh provider frame above.
    # Only SS can save this turn; unrelated training numbers cannot veto it.
    turn.sidecar_path = turn.training_page_observation_path = None
    turn.sidecar_report = {"is_valid": True, "status": "not_required_for_deadline_ss"}
    turn.training_page_observation_report = {"is_valid": True, "status": "not_required_for_deadline_ss"}
    turn.quality_gate = None
    if not turn.deadline_ss_only or turn.joint_collect:
        if args.training_options_json:
            turn.sidecar_path = Path(args.training_options_json)
            turn.sidecar_report = {
                "is_valid": True,
                "source": "reviewed_training_options",
                "output_path": str(turn.sidecar_path),
                "warnings": [],
                "errors": [],
            }
        else:
            turn.sidecar_path = (
                Path(args.sidecar_output_json)
                if args.sidecar_output_json
                else execution_root / "training_options.generated.json"
            )
            turn.sidecar_path.parent.mkdir(parents=True, exist_ok=True)
            turn.sidecar_report = timed_call('gains_and_participants',build_training_options_sidecar,
                manifest_path=manifest_path,
                execution_root=execution_root,
                actual_group_id=args.actual_group_id,
                output_path=turn.sidecar_path,
                parser=turn.training_parser,
                state_context=state_context,
                overwrite=True,
                pretty=args.pretty,
            )
        if not turn.sidecar_report.get("is_valid"):
            return _stage_error("sidecar", turn.sidecar_report, capture_report), 2

        if args.mode == "live":
            turn.quality_gate = _evaluate_sidecar_quality(
                sidecar_path=turn.sidecar_path,
                sidecar_report=turn.sidecar_report,
                min_confidence=args.min_live_sidecar_confidence,
                allow_partial=args.allow_partial_live_sidecar,
            )
            if not turn.quality_gate["accepted"]:
                return (
                    {
                        "is_valid": False,
                        "status": "sidecar_quality_failed",
                        "quality_gate": turn.quality_gate,
                        "stages": {
                            "capture": capture_report,
                            "sidecar": turn.sidecar_report,
                            **({"state_context_provider": provider_stage} if provider_stage else {}),
                        },
                    },
                    2,
                )

        turn.training_page_observation_path = (
            execution_root / "training_page_observation.generated.json"
        )
        turn.observation_reads = []

        from core.larc_growth_reader import read_training_growth
        turn.growth_reader = (read_training_growth
            if state_context.get("scenario_state", {}).get("scenario") == "larc" else None)
        turn.training_page_observation_report = timed_call('displayed_stats',build_training_page_observation,
            manifest_path=manifest_path,
            execution_root=execution_root,
            actual_group_id=args.actual_group_id,
            output_path=turn.training_page_observation_path,
            reader=turn.remember_stats,
            growth_reader=turn.growth_reader,
            main_menu_context=state_context,
            overwrite=True,
            pretty=args.pretty,
        )
        if (
            turn.training_page_observation_report.get("is_valid") is not True
            or turn.training_page_observation_report.get("consensus_complete") is not True
            or not turn.training_page_observation_path.is_file()
        ):
            return (
                {
                    "is_valid": False,
                    "status": "training_page_observation_failed",
                    "stages": {
                        "capture": capture_report,
                        "sidecar": turn.sidecar_report,
                        "training_page_observation": turn.training_page_observation_report,
                        **({"state_context_provider": provider_stage} if provider_stage else {}),
                    },
                },
                2,
            )

    turn.attribute_state = None
    if turn.attribute_session is not None and not turn.deadline_ss_only:
        from core.auto_trainer.capture_adapter import build_state_from_capture_artifacts
        from core.auto_trainer.larc_attribute_session import record_attribute_sample
        from core.auto_trainer.larc_strategy_params import unified_larc_enabled
        turn.attribute_state = build_state_from_capture_artifacts(
            manifest_path=manifest_path, execution_root=execution_root,
            actual_group_id=args.actual_group_id, training_options_path=turn.sidecar_path,
            training_page_observation_path=turn.training_page_observation_path, state_context=state_context)
        try:
            _unified_sample = unified_larc_enabled(load_goal_config(args.goal_config))
            record_attribute_sample(turn.attribute_session, args.run_session_id, turn.attribute_state,
                first_expedition_memory=_unified_sample,
                departure18_memory=_unified_sample)
        except (OSError, ValueError, TypeError) as exc:
            # Forecast history is optional. Keep the normal game route moving.
            capture_report["attribute_history_note"] = str(exc)


def _evaluate_sidecar_quality(
    *,
    sidecar_path: Path,
    sidecar_report: dict[str, Any],
    min_confidence: float,
    allow_partial: bool = False,
) -> dict[str, Any]:
    errors: list[str] = []
    warnings: list[str] = []
    if sidecar_report.get("warnings"):
        errors.append("sidecar_warnings_present")
        warnings.extend(str(item) for item in sidecar_report.get("warnings", []))
    data = json.loads(sidecar_path.read_text(encoding="utf-8-sig"))
    if not isinstance(data, dict):
        return {
            "accepted": False,
            "min_confidence": min_confidence,
            "errors": ["sidecar_root_not_object"],
            "warnings": warnings,
        }
    if data.get("warnings"):
        errors.append("sidecar_file_warnings_present")
        warnings.extend(str(item) for item in data.get("warnings", []))
    options = data.get("training_options")
    if not isinstance(options, list):
        return {
            "accepted": False,
            "min_confidence": min_confidence,
            "errors": errors + ["training_options_missing"],
            "warnings": warnings,
        }

    seen: set[str] = set()
    critical_unknown = (
        {"parse_failed", "training_type"}
        if allow_partial
        else {"parse_failed", "training_type", "stats_gain", "failure_rate"}
    )
    for item in options:
        if not isinstance(item, dict):
            errors.append("training_option_not_object")
            continue
        tab = str(item.get("training_type", ""))
        if tab not in TRAINING_TYPES:
            errors.append(f"unknown_training_type:{tab}")
            continue
        if tab in seen:
            errors.append(f"duplicate_training_type:{tab}")
        seen.add(tab)
        confidence = item.get("confidence")
        if confidence is None:
            errors.append(f"confidence_missing:{tab}")
        elif not isinstance(confidence, (int, float)) or isinstance(confidence, bool):
            errors.append(f"confidence_invalid_type:{tab}:{type(confidence).__name__}")
        else:
            confidence_value = float(confidence)
            if not math.isfinite(confidence_value):
                errors.append(f"confidence_not_finite:{tab}:{confidence_value}")
            elif not 0.0 <= confidence_value <= 1.0:
                errors.append(f"confidence_out_of_range:{tab}:{confidence_value}")
            else:
                confidence_floor = (
                    PARTIAL_LIVE_SIDECAR_MIN_CONFIDENCE if allow_partial else min_confidence
                )
                if confidence_value < confidence_floor:
                    errors.append(f"low_confidence:{tab}:{round(confidence_value, 4)}")
                elif allow_partial and confidence_value < min_confidence:
                    warnings.append(
                        f"partial_low_confidence:{tab}:{round(confidence_value, 4)}"
                    )
        unknown_fields = item.get("unknown_fields", [])
        if isinstance(unknown_fields, list):
            partial_unknown = sorted(
                str(field)
                for field in unknown_fields
                if allow_partial and str(field) in {"stats_gain", "failure_rate"}
            )
            if partial_unknown:
                warnings.append(f"partial_unknown_fields:{tab}:{','.join(partial_unknown)}")
            bad_unknown = sorted(
                str(field) for field in unknown_fields if str(field) in critical_unknown
            )
            if bad_unknown:
                errors.append(f"critical_unknown_fields:{tab}:{','.join(bad_unknown)}")
        else:
            errors.append(f"unknown_fields_not_list:{tab}")

    missing = [tab for tab in TRAINING_TYPES if tab not in seen]
    if missing:
        errors.append(f"training_options_missing_tabs:{','.join(missing)}")
    return {
        "accepted": not errors,
        "min_confidence": min_confidence,
        "allow_partial": allow_partial,
        "partial_min_confidence": PARTIAL_LIVE_SIDECAR_MIN_CONFIDENCE,
        "errors": errors,
        "warnings": warnings,
    }


PARTIAL_LIVE_SIDECAR_MIN_CONFIDENCE = 0.35
_LEGACY_FORMAL_CAPTURE_ERRORS = (
    "capture_group_not_found:",
    "capture_group_missing_actual_group_id",
    "capture_group_missing_turn_index",
    "capture_raw_invalid_sha256:",
    "capture_raw_missing_file:",
    "capture_raw_missing_tabs:",
)
