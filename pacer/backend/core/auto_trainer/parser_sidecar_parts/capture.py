"""Build the sidecar from a bound capture group."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def build_training_options_sidecar(
    hooks,
    *,
    manifest_path: str | Path,
    execution_root: str | Path,
    actual_group_id: str,
    output_path: str | Path,
    parser: Any | None = None,
    support_right_lane_recognizer: Any | None = None,
    state_context: dict[str, Any] | None = None,
    formal_capture: bool = True,
    overwrite: bool = False,
    pretty: bool = False,
) -> dict[str, Any]:
    output_path = hooks.Path(output_path)
    if hooks._io(output_path).exists() and not overwrite:
        return {
            "is_valid": False,
            "errors": [f"output_exists:{output_path}"],
            "warnings": [],
            "output_path": str(output_path),
        }

    raw_by_tab = hooks.load_capture_group_raws(
        manifest_path=manifest_path,
        execution_root=execution_root,
        actual_group_id=actual_group_id,
        formal_capture=formal_capture,
    )
    hooks._validate_formal_sidecar_context(
        state_context=state_context,
        group_turn=raw_by_tab[hooks.TRAINING_TYPES[0]]["turn_index"],
        formal_capture=formal_capture,
    )
    parser = parser or hooks._default_parser()
    scenario_state = state_context.get("scenario_state") if isinstance(state_context, dict) else None
    scenario = scenario_state.get("scenario") if isinstance(scenario_state, dict) else None
    shadow_enabled = (
        hooks.LIVE_SUPPORT_RIGHT_LANE_SHADOW_ENABLED
        or hooks.os.environ.get("UMA_SUPPORT_RIGHT_LANE_SHADOW") == "1"
    )
    if scenario != "larc" and support_right_lane_recognizer is None and shadow_enabled:
        support_right_lane_recognizer = hooks._default_support_right_lane_recognizer()

    training_options: list[dict[str, Any]] = []
    errors: list[str] = []
    warnings: list[str] = []
    for tab in hooks.TRAINING_TYPES:
        raw = raw_by_tab[tab]
        precheck_consensus: dict[str, Any] | None = None
        try:
            bind_larc = getattr(parser, "bind_larc_capture", None)
            if scenario == "larc" and callable(bind_larc):
                bind_larc(raw)
            parsed = hooks._parse_for_scenario(parser, raw["absolute_path"], scenario)
            option = hooks._normalize_parsed_option(parsed, fallback_tab=tab, scenario=scenario)
            hooks._apply_scenario_context_to_option(option, state_context)
            precheck_consensus = hooks._apply_stable_precheck_gain_consensus(
                option=option,
                parser=parser,
                execution_root=hooks.Path(execution_root),
                tab=tab,
                scenario=scenario,
            )
            if option["training_type"] == "unknown":
                option["training_type"] = tab
                option["unknown_fields"] = [
                    field for field in option["unknown_fields"] if field != "training_type"
                ]
            elif option["training_type"] != tab:
                warnings.append(
                    f"parser_training_type_mismatch:{tab}:{option['training_type']}"
                )
                option["training_type"] = tab
        except Exception as exc:
            errors.append(f"parse_failed:{tab}:{type(exc).__name__}:{exc}")
            option = {
                "training_type": tab,
                "stats_gain": {},
                "base_gain": {},
                "fragment_or_scenario_gain": {},
                "total_gain": {},
                "gain_breakdown": hooks._empty_gain_breakdown(),
                "confidence": 0.0,
                "unknown_fields": ["parse_failed"],
            }
        raw_data = dict(option.get("raw_data", {})) if isinstance(option.get("raw_data"), dict) else {}
        raw_data["capture"] = raw
        if precheck_consensus is not None:
            raw_data["stable_precheck_gain_consensus"] = precheck_consensus
        option["raw_data"] = raw_data
        option["support_right_lane_shadow"] = hooks._abstained_support_right_lane_shadow(
            reason="larc_uses_unified_participants", source_sha256=raw.get("sha256"),
        ) if scenario == "larc" else hooks._build_support_right_lane_shadow(
            image_path=hooks.Path(raw["absolute_path"]),
            source_sha256=raw.get("sha256"),
            option=option,
            recognizer=support_right_lane_recognizer,
        )
        training_options.append(option)

    if scenario == "grand_masters":
        hooks._aggregate_grand_masters_fragment_layers(training_options)

    sidecar = {
        "schema_version": hooks.SIDECAR_SCHEMA_VERSION,
        "actual_group_id": actual_group_id,
        "source_manifest": str(hooks.Path(manifest_path)),
        "execution_root": str(hooks.Path(execution_root)),
        "state_context": hooks._clean_json_object(state_context or {}),
        "training_options": training_options,
        "warnings": warnings,
        "errors": errors,
        "is_valid": not errors,
    }
    hooks._io(output_path.parent).mkdir(parents=True, exist_ok=True)
    hooks._io(output_path).write_text(
        hooks.json.dumps(sidecar, ensure_ascii=False, indent=2 if pretty else None),
        encoding="utf-8",
    )
    return {
        "is_valid": not errors,
        "errors": errors,
        "warnings": warnings,
        "output_path": str(output_path),
        "training_option_count": len(training_options),
    }


def _validate_formal_sidecar_context(
    *,
    state_context: dict[str, Any] | None,
    group_turn: Any,
    formal_capture: bool,
) -> None:
    if not formal_capture:
        return
    if not isinstance(state_context, dict) or type(state_context.get("turn")) is not int:
        raise ValueError("capture_context_turn_invalid")
    if state_context["turn"] != group_turn:
        raise ValueError("capture_context_turn_mismatch")


def _default_parser() -> Any:
    from core.training_parser import TrainingParser

    return TrainingParser(use_mimo=False, recognition_mode="lightweight")


def _parse_for_scenario(parser: Any, image_path: str | Path, scenario: str | None) -> Any:
    parse = getattr(parser, "parse_for_scenario", None)
    if callable(parse):
        return parse(image_path, scenario=scenario)
    return parser.parse(image_path)
