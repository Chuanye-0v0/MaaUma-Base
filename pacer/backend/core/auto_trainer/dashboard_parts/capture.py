"""Summarize captured tabs, screenshots and the reliability of training options."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def _summarize_capture(hooks, turn_dir: Path, workspace: Path) -> dict[str, Any]:
    capture_dir = turn_dir / "capture"
    sidecar_path = capture_dir / "training_options.generated.json"
    sidecar = hooks._load_json(sidecar_path)
    options = sidecar.get("training_options", []) if isinstance(sidecar, dict) else []
    option_summaries = [hooks._summarize_training_option(option, capture_dir, workspace) for option in options]
    montage = capture_dir / "five_tabs_montage.jpg"
    status, status_reason = hooks._capture_status(capture_dir, sidecar_path, sidecar, options)
    screenshots = hooks._summarize_capture_screenshots(capture_dir, workspace)
    if not option_summaries:
        option_summaries = hooks._summarize_raw_tab_options(capture_dir, workspace)
    return {
        "status": status,
        "status_reason": status_reason,
        "option_count": len(option_summaries),
        "options": option_summaries,
        "montage": hooks._rel(montage, workspace) if montage.exists() else None,
        "screenshot_count": len(screenshots),
        "last_screenshot": screenshots[-1]["path"] if screenshots else None,
        "screenshots": screenshots[-12:],
        "state_context": hooks._rel(capture_dir / "state_context.json", workspace)
        if (capture_dir / "state_context.json").exists()
        else None,
    }


def _summarize_raw_tab_options(hooks, capture_dir: Path, workspace: Path) -> list[dict[str, Any]]:
    options: list[dict[str, Any]] = []
    for training_type in hooks.TRAINING_TYPES:
        image_path = capture_dir / "raw_720" / f"{training_type}.png"
        if not image_path.exists():
            continue
        options.append(
            {
                "training_type": training_type,
                "failure_rate": None,
                "support_count": None,
                "hint_count": None,
                "fragment_color": None,
                "fragment_available": None,
                "fragment_state": None,
                "fragment_count": None,
                "fragment_inventory": None,
                "wisdom_effect_active": None,
                "prospective_fragment_output": None,
                "confidence": None,
                "base_gain": {},
                "bonus_gain": {},
                "stats_gain_total": {},
                "stats_gain": {},
                "decision_summary_status": "reliable",
                "decision_summary_label": "决策摘要",
                "decision_summary_reliable": True,
                "stats_gain_ocr": None,
                "support_slot_count": 0,
                "support_slots": [],
                "unknown_fields": ["training_options_sidecar_missing"],
                "image": hooks._rel(image_path, workspace),
                "image_path": hooks._rel(image_path, workspace),
                "image_source_name": image_path.name,
            }
        )
    return options


def _summarize_capture_screenshots(hooks, capture_dir: Path, workspace: Path) -> list[dict[str, Any]]:
    raw_dir = capture_dir / "raw_720"
    if not raw_dir.exists():
        return []
    screenshots = sorted(raw_dir.glob("*.png"), key=lambda path: (path.stat().st_mtime, path.name))
    return [hooks._capture_screenshot_summary(path, workspace) for path in screenshots]


def _capture_screenshot_summary(hooks, path: Path, workspace: Path) -> dict[str, Any]:
    stem = path.stem
    training_type = stem.split(".", 1)[0]
    kind = "attempt" if ".attempt-" in path.name else "final"
    return {
        "path": hooks._rel(path, workspace),
        "name": path.name,
        "training_type": training_type if training_type in hooks.TRAINING_TYPES else None,
        "kind": kind,
        "label": hooks._capture_screenshot_label(path.name, training_type, kind),
        "last_modified": path.stat().st_mtime,
    }


def _capture_screenshot_label(name: str, training_type: str, kind: str) -> str:
    training_label = {
        "speed": "速度",
        "stamina": "耐力",
        "power": "力量",
        "guts": "根性",
        "wisdom": "智力",
    }.get(training_type, training_type or name)
    if kind == "attempt":
        attempt = ""
        for part in name.split("."):
            if part.startswith("attempt-"):
                attempt = part.replace("attempt-", "尝试")
                break
        return f"{training_label} {attempt}".strip()
    return f"{training_label} 完成图".strip()


def _summarize_training_option(hooks, option: dict[str, Any], capture_dir: Path, workspace: Path) -> dict[str, Any]:
    raw_capture = hooks._get(option, "raw_data", "capture") or hooks._get(option, "capture") or {}
    training_type = option.get("training_type")
    image_path = hooks._resolve_training_option_image(training_type, raw_capture, capture_dir)
    unknown_fields = option.get("unknown_fields") or []
    if not isinstance(unknown_fields, list):
        unknown_fields = []
    raw_support_slots = option.get("support_slots", [])
    support_slots = hooks._summarize_support_slots(raw_support_slots)
    red_dot_count = hooks._reliable_count(
        option.get("red_dot_count", option.get("hint_count")),
        unknown_fields,
        {"hint_detection_unreliable", "hint_count_unreliable"},
    )
    identity_candidates = hooks._collect_identity_candidates(raw_support_slots)
    support_identity_summary = hooks._support_identity_summary(support_slots)
    image = hooks._rel(image_path, workspace) if image_path and image_path.exists() else None
    grand_masters = hooks._get(option, "scenario_mechanics", "grand_masters")
    if not isinstance(grand_masters, dict):
        grand_masters = {}
    return {
        "training_type": training_type,
        "failure_rate": hooks._reliable_failure_rate(option.get("failure_rate"), unknown_fields),
        "support_count": hooks._reliable_count(
            option.get("support_count"),
            unknown_fields,
            {"support_detection_unreliable", "support_count_unreliable"},
        ),
        "visible_portrait_count": hooks._reliable_count(
            option.get("visible_portrait_count"),
            unknown_fields,
            set(),
        ),
        "effective_support_count": hooks._reliable_count(
            option.get("effective_support_count"),
            unknown_fields,
            set(),
        ),
        "non_support_npc_count": hooks._reliable_count(
            option.get("non_support_npc_count"),
            unknown_fields,
            set(),
        ),
        "unresolved_portrait_count": hooks._reliable_count(
            option.get("unresolved_portrait_count"),
            unknown_fields,
            set(),
        ),
        "hint_count": hooks._reliable_count(
            option.get("hint_count"),
            unknown_fields,
            {"hint_detection_unreliable", "hint_count_unreliable"},
        ),
        "red_dot_count": red_dot_count,
        "support_right_lane_shadow": hooks._summarize_support_right_lane_shadow(
            option.get("support_right_lane_shadow")
        ),
        "identity_candidates": identity_candidates,
        "support_identity_summary": support_identity_summary,
        "support_slot_summary": {
            "count": len(support_slots),
            "red_dot_count": red_dot_count,
            "identity_candidates": identity_candidates,
            "identity_summary": support_identity_summary,
        },
        "fragment_color": option.get("fragment_color"),
        "fragment_available": option.get("fragment_available"),
        "fragment_state": option.get("fragment_state"),
        "fragment_count": option.get("fragment_count"),
        "fragment_inventory": hooks._dict_or_empty(grand_masters.get("fragment_inventory")),
        "wisdom_effect_active": grand_masters.get("wisdom_effect_active"),
        "prospective_fragment_output": hooks._dict_or_empty(grand_masters.get("prospective_fragment_output")),
        "confidence": option.get("confidence"),
        "base_gain": hooks._dict_or_empty(option.get("base_gain")),
        "bonus_gain": hooks._dict_or_empty(option.get("bonus_gain")),
        "fragment_or_scenario_gain": hooks._dict_or_empty(option.get("fragment_or_scenario_gain")),
        "stats_gain_total": hooks._dict_or_empty(option.get("stats_gain_total")),
        "total_gain": hooks._dict_or_empty(option.get("total_gain")),
        "gain_breakdown": hooks._dict_or_empty(option.get("gain_breakdown")),
        "stats_gain": hooks._reliable_stats_gain(option.get("stats_gain"), unknown_fields),
        "decision_summary_status": hooks._decision_summary_status(unknown_fields),
        "decision_summary_label": hooks._decision_summary_label(unknown_fields),
        "decision_summary_reliable": hooks._decision_summary_status(unknown_fields) == "reliable",
        "stats_gain_ocr": hooks._summarize_stats_gain_ocr(option.get("stats_gain_ocr")),
        "support_slot_count": len(support_slots),
        "support_slots": support_slots,
        "unknown_fields": unknown_fields,
        "image": image,
        "image_path": image,
        "image_source_name": image_path.name if image_path and image_path.exists() else None,
    }


def _reliable_failure_rate(value: Any, unknown_fields: list[Any]) -> int | None:
    if any(field in unknown_fields for field in ("failure_rate", "failure_rate_unreliable")):
        return None
    if not isinstance(value, int):
        return None
    if value < 0 or value > 100:
        return None
    return value


def _reliable_count(value: Any, unknown_fields: list[Any], unreliable_fields: set[str]) -> int | None:
    if any(field in unknown_fields for field in unreliable_fields):
        return None
    if not isinstance(value, int):
        return None
    if value < 0 or value > 6:
        return None
    return value


def _summarize_support_right_lane_shadow(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    if value.get("schema_version") != "support_right_lane_shadow_sidecar.v1":
        return {}
    if value.get("production_ready") is not False:
        return {}
    status = value.get("status")
    reason = value.get("reason")
    if status not in {"accepted", "abstained"}:
        return {}
    if not isinstance(reason, str) or not reason:
        return {}
    source_sha256 = value.get("source_sha256")
    if source_sha256 is not None and not (
        isinstance(source_sha256, str)
        and len(source_sha256) == 64
        and all(character in "0123456789abcdef" for character in source_sha256.lower())
    ):
        return {}
    heads = value.get("visible_portrait_count")
    hints = value.get("verified_red_exclamation_count")
    support_match = value.get("primary_support_count_match")
    hint_match = value.get("primary_red_dot_count_match")
    if status == "accepted":
        if value.get("recognizer_schema_version") != "support_right_lane_count_shadow.v1":
            return {}
        if not (
            type(heads) is int
            and 0 <= heads <= 6
            and type(hints) is int
            and 0 <= hints <= heads
            and (support_match is None or type(support_match) is bool)
            and (hint_match is None or type(hint_match) is bool)
            and source_sha256 is not None
        ):
            return {}
    elif any(
        item is not None for item in (heads, hints, support_match, hint_match)
    ):
        return {}
    allowed_fields = (
        "schema_version",
        "recognizer_schema_version",
        "status",
        "reason",
        "source_sha256",
        "visible_portrait_count",
        "verified_red_exclamation_count",
        "primary_support_count_match",
        "primary_red_dot_count_match",
        "production_ready",
    )
    return {key: value.get(key) for key in allowed_fields}


def _reliable_stats_gain(value: Any, unknown_fields: list[Any]) -> dict[str, Any]:
    unreliable_fields = {
        "local_template_incomplete",
        "local_ocr_value_unreliable",
        "stats_gain_unreliable",
    }
    if any(field in unknown_fields for field in unreliable_fields):
        return {}
    return value if isinstance(value, dict) else {}


def _dict_or_empty(value: Any) -> dict[str, Any]:
    return value if isinstance(value, dict) else {}


def _decision_summary_status(hooks, unknown_fields: list[Any]) -> str:
    fields = {str(field) for field in unknown_fields}
    return "partial" if fields & hooks.DECISION_UNRELIABLE_FIELDS else "reliable"


def _decision_summary_label(hooks, unknown_fields: list[Any]) -> str:
    if hooks._decision_summary_status(unknown_fields) == "partial":
        return "部分摘要 · 不计入可靠收益评分 · 仅供核对"
    return "决策摘要"


def _summarize_stats_gain_ocr(value: Any) -> dict[str, Any] | None:
    if not isinstance(value, dict):
        return None
    columns = value.get("columns")
    if isinstance(columns, list):
        summarized_columns = []
        for column in columns:
            if not isinstance(column, dict):
                continue
            summarized_columns.append(
                {
                    "attribute_id": column.get("attribute_id"),
                    "roi": column.get("roi"),
                    "value": column.get("value"),
                    "sum": column.get("sum"),
                    "accepted_value": column.get("accepted_value"),
                    "score": column.get("score"),
                    "status": column.get("status"),
                    "reason": column.get("reason"),
                    "candidates": column.get("candidates") if isinstance(column.get("candidates"), list) else [],
                }
            )
        copy = dict(value)
        copy["columns"] = summarized_columns
        return copy
    return dict(value)


def _capture_status(
    capture_dir: Path,
    sidecar_path: Path,
    sidecar: Any,
    options: Any,
) -> tuple[str, str]:
    if not capture_dir.exists():
        return "missing_capture", "capture directory not found"
    if not sidecar_path.exists():
        return "missing_sidecar", "training_options.generated.json not found"
    if not isinstance(sidecar, dict):
        return "invalid_sidecar", "training_options.generated.json could not be parsed"
    if not isinstance(options, list):
        return "invalid_sidecar", "training_options is not a list"
    if not options:
        return "empty", "training_options is empty"
    return "ok", ""


def _candidate_rejected_reason(item: dict[str, Any]) -> str | None:
    reason = item.get("rejected_reason") or item.get("reject_reason")
    if reason:
        return str(reason)
    if item.get("rejected") and item.get("reason"):
        return str(item.get("reason"))
    return None


def _resolve_capture_image(hooks, raw_capture: dict[str, Any], capture_dir: Path) -> Path | None:
    absolute = raw_capture.get("absolute_path")
    if absolute:
        return hooks.Path(absolute)
    relative = raw_capture.get("relative_path")
    if relative:
        return capture_dir / relative
    tab = raw_capture.get("tab")
    if tab in hooks.TRAINING_TYPES:
        return capture_dir / "raw_720" / f"{tab}.png"
    return None


def _resolve_training_option_image(hooks, training_type: Any, raw_capture: dict[str, Any], capture_dir: Path) -> Path | None:
    if training_type in hooks.TRAINING_TYPES:
        canonical = capture_dir / "raw_720" / f"{training_type}.png"
        if canonical.exists():
            return canonical
    resolved = hooks._resolve_capture_image(raw_capture, capture_dir)
    if hooks._image_belongs_to_other_training_type(resolved, training_type):
        return None
    return resolved


def _image_belongs_to_other_training_type(hooks, path: Path | None, training_type: Any) -> bool:
    if path is None or training_type not in hooks.TRAINING_TYPES:
        return False
    stem = path.stem.split(".", 1)[0]
    return stem in hooks.TRAINING_TYPES and stem != training_type
