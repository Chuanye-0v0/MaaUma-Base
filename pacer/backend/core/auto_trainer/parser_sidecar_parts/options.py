"""Normalize parsed training options and apply scenario context."""
from __future__ import annotations

from typing import Any


def _normalize_parsed_option(
    hooks,
    parsed: Any, *, fallback_tab: str, scenario: str | None = "grand_masters"
) -> dict[str, Any]:
    if hasattr(parsed, "to_dict"):
        data = parsed.to_dict()
    elif isinstance(parsed, dict):
        data = dict(parsed)
    else:
        raise ValueError(f"parser_result_not_supported:{type(parsed).__name__}")
    if scenario != "grand_masters":
        data = dict(data)
        for key in ("fragment_color", "fragment_stat", "fragment_available", "fragment_state", "fragment_count"):
            data[key] = None
        data["fragments"] = []
        mechanics = hooks._clean_json_object(data.get("scenario_mechanics"))
        mechanics.pop("grand_masters", None)
        data["scenario_mechanics"] = mechanics
        if isinstance(data.get("unknown_fields"), list):
            data["unknown_fields"] = [key for key in data["unknown_fields"] if key != "fragment_color"]
        if isinstance(data.get("field_reliability"), dict):
            data["field_reliability"] = dict(data["field_reliability"])
            data["field_reliability"].pop("fragment", None)
    unknown_fields = (
        list(data.get("unknown_fields", []))
        if isinstance(data.get("unknown_fields", []), list)
        else []
    )
    stats_gain = hooks._clean_stats_mapping(data.get("stats_gain"))
    base_gain = hooks._clean_stats_mapping(data.get("base_gain"))
    bonus_gain = hooks._clean_stats_mapping(data.get("bonus_gain"))
    stats_gain_total = hooks._clean_stats_mapping(data.get("stats_gain_total"))

    stats_gain_ocr = data.get("stats_gain_ocr")
    if not isinstance(stats_gain_ocr, dict):
        # Nested raw_mimo is audit-only, never a formal OCR provenance source.
        stats_gain_ocr = None
        if stats_gain:
            hooks._append_unknown(unknown_fields, "stats_gain_unverified_provenance")
    stats_gain = hooks._reliable_exact_stats_gain(stats_gain, stats_gain_ocr)

    if hooks._stats_gain_is_unreliable(data, unknown_fields):
        if hooks._partial_stats_gain_is_usable(stats_gain, stats_gain_ocr):
            hooks._remove_unknown(unknown_fields, "local_template_incomplete")
            hooks._remove_unknown(unknown_fields, "local_ocr_value_unreliable")
            hooks._remove_unknown(unknown_fields, "stats_gain_unreliable")
            hooks._append_unknown(unknown_fields, "stats_gain_partial")
        else:
            stats_gain = {}
            hooks._append_unknown(unknown_fields, "stats_gain_unreliable")

    failure_rate = data.get("failure_rate")
    if "failure_rate" in unknown_fields or "failure_rate_unreliable" in unknown_fields:
        failure_rate = None
    failure_rate_ocr = data.get("failure_rate_ocr")
    if not isinstance(failure_rate_ocr, dict):
        failure_rate_ocr = None
    field_reliability = data.get("field_reliability")
    if not isinstance(field_reliability, dict):
        field_reliability = None
    elif isinstance(stats_gain_ocr, dict):
        field_reliability = dict(field_reliability)
        stats_quality = field_reliability.get("stats_gain")
        stats_quality = dict(stats_quality) if isinstance(stats_quality, dict) else {}
        columns = hooks._stats_gain_columns_by_attr(stats_gain_ocr)
        for key in hooks.STAT_KEYS:
            if hooks._dynamic_gain_is_reliable(
                stats_gain_ocr,
                columns.get(key),
                key,
                stats_gain.get(key),
            ):
                stats_quality[key] = "reliable"
                continue
            strict = hooks.classify_reliable_exact_gain(columns.get(key), attribute_id=key)
            if strict.get("status") == "reliable_exact" and stats_gain.get(key) == strict.get("value"):
                stats_quality[key] = "reliable"
            elif key in columns:
                stats_quality[key] = "partial"
            else:
                stats_quality[key] = "unreliable"
        field_reliability["stats_gain"] = stats_quality

    support_count = hooks._optional_int(data.get("support_count"))
    if (
        support_count is not None
        and (support_count < 0 or support_count > 6)
    ) or any(
        field in unknown_fields
        for field in ("support_detection_unreliable", "support_count_unreliable")
    ):
        support_count = None
        hooks._append_unknown(unknown_fields, "support_count_unreliable")

    hint_count = hooks._optional_int(data.get("hint_count"))
    hint_count_invalid = hint_count is not None and (hint_count < 0 or hint_count > 6)
    hint_count_explicitly_unreliable = "hint_count_unreliable" in unknown_fields
    hint_detection_unreliable = "hint_detection_unreliable" in unknown_fields
    if hint_count_invalid or hint_count_explicitly_unreliable:
        hint_count = None
        hooks._append_unknown(unknown_fields, "hint_count_unreliable")
    elif hint_count is None and hint_detection_unreliable:
        hooks._append_unknown(unknown_fields, "hint_count_unreliable")

    fragment_available = data.get("fragment_available")
    fragment_state = data.get("fragment_state")
    fragment_count = data.get("fragment_count")
    fragment_color = data.get("fragment_color")
    fragment_stat = data.get("fragment_stat")
    fragments = hooks._clean_fragments(data.get("fragments"))
    scenario_mechanics = hooks._canonicalize_fragment_production(
        hooks._clean_json_object(data.get("scenario_mechanics"))
    )
    if fragment_available is False or fragment_state in {"full", "effect_active"}:
        fragment_color = None
        fragment_stat = None
        fragments = []
        if not fragment_state:
            fragment_state = "effect_active"
    if fragments and not scenario_mechanics.get("grand_masters"):
        scenario_mechanics["grand_masters"] = {
            "mechanic": "fragments",
            "state": fragment_state,
            "fragments": fragments,
        }
    if fragment_state in {"full", "effect_active"}:
        grand_masters = scenario_mechanics.get("grand_masters")
        if not isinstance(grand_masters, dict):
            grand_masters = {}
        grand_masters["mechanic"] = "fragments"
        grand_masters["state"] = fragment_state
        grand_masters["fragments"] = []
        grand_masters["production"] = (
            "effect_active_only"
            if fragment_state == "effect_active"
            else "no_new_fragment"
        )
        scenario_mechanics["grand_masters"] = grand_masters

    gain_breakdown = hooks._build_gain_breakdown(
        stats_gain=stats_gain,
        base_gain=base_gain,
        fragment_or_scenario_gain=bonus_gain,
        total_gain=stats_gain_total,
        stats_gain_ocr=stats_gain_ocr,
        unknown_fields=unknown_fields,
    )

    support_slots = (
        data.get("support_slots", [])
        if isinstance(data.get("support_slots", []), list)
        else []
    )
    entity_counts = {
        field: hooks._bounded_optional_count(data.get(field))
        for field in (
            "visible_portrait_count",
            "effective_support_count",
            "non_support_npc_count",
            "unresolved_portrait_count",
        )
    }
    option = {
        "training_type": str(data.get("training_type") or fallback_tab),
        "stats_gain": stats_gain,
        "base_gain": base_gain,
        "bonus_gain": bonus_gain,
        "fragment_or_scenario_gain": bonus_gain,
        "stats_gain_total": stats_gain_total,
        "total_gain": stats_gain_total,
        "gain_breakdown": gain_breakdown,
        "failure_rate": failure_rate,
        "support_count": support_count,
        **entity_counts,
        "hint_count": hint_count,
        "friendship": data.get("friendship"),
        "fragment_color": fragment_color,
        "fragment_stat": fragment_stat,
        "fragment_available": fragment_available,
        "fragment_state": fragment_state,
        "fragment_count": fragment_count,
        "fragments": fragments,
        "scenario_mechanics": scenario_mechanics,
        "vitality_delta": data.get("vitality_delta"),
        "confidence": float(data.get("confidence", 0.0) or 0.0),
        "unknown_fields": unknown_fields,
        "stats_gain_ocr": stats_gain_ocr,
        "support_slots": support_slots,
    }
    if failure_rate_ocr is not None:
        option["failure_rate_ocr"] = dict(failure_rate_ocr)
    if field_reliability is not None:
        option["field_reliability"] = dict(field_reliability)
    option["head_count"] = support_count
    option["hint_badge_count"] = hint_count
    option["red_dot_count"] = hint_count
    option["identity_candidates"] = hooks._collect_identity_candidates(support_slots)
    # The shared score also counts GM fragments and optional contextual fields.
    # Complete verified L'Arc gain/failure evidence uses the existing usable
    # gain floor without pretending unknown friendship or vitality is known.
    if (scenario == "larc"
            and set(stats_gain) == hooks._EXPECTED_TRAINING_GAIN_KEYS.get(option["training_type"])
            and type(failure_rate) is int and 0 <= failure_rate <= 100
            and isinstance(failure_rate_ocr, dict) and failure_rate_ocr.get("status") == "accepted"
            and all(hooks._dynamic_gain_is_reliable(stats_gain_ocr,
                    hooks._stats_gain_columns_by_attr(stats_gain_ocr).get(key), key, value)
                    for key, value in stats_gain.items())):
        option["confidence"] = max(option["confidence"], 0.65)
    return option


def _apply_scenario_context_to_option(
    hooks,
    option: dict[str, Any],
    state_context: dict[str, Any] | None,
) -> None:
    if not isinstance(state_context, dict):
        return
    scenario_state = state_context.get("scenario_state")
    if not isinstance(scenario_state, dict):
        return
    if scenario_state.get("scenario") != "grand_masters":
        return

    if hooks._passion_zone_is_explicitly_enabled(scenario_state):
        hooks._promote_self_consistent_layered_totals(option)

    fragment_count = hooks._optional_int(scenario_state.get("fragment_count"))
    fragment_state_text = str(scenario_state.get("fragment_state") or "")
    fragments_full = bool(fragment_count is not None and fragment_count >= 8)
    effect_active = "effect_active" in fragment_state_text
    full_or_effect = "full_or_effect_active" in fragment_state_text
    full_state = fragments_full or fragment_state_text == "full" or full_or_effect
    if not (full_state or effect_active):
        return

    scenario_mechanics = option.get("scenario_mechanics")
    if not isinstance(scenario_mechanics, dict):
        scenario_mechanics = {}
    grand_masters = scenario_mechanics.get("grand_masters")
    if not isinstance(grand_masters, dict):
        grand_masters = {}
    legacy_state = "effect_active" if effect_active and not full_or_effect else "full"
    grand_masters["legacy_state_context"] = {"state": legacy_state, "fragment_count": fragment_count}
    recognized_state = grand_masters.get("state") or option.get("fragment_state")
    if recognized_state and recognized_state != legacy_state:
        grand_masters["legacy_conflict"] = True
        grand_masters["prospective_fragment_output"] = {"status": "abstain", "reason": "legacy_state_context_conflict"}
    else:
        grand_masters["legacy_conflict"] = False
    scenario_mechanics["grand_masters"] = grand_masters
    option["scenario_mechanics"] = scenario_mechanics


def _passion_zone_is_explicitly_enabled(scenario_state: dict[str, Any]) -> bool:
    condition_context = scenario_state.get("condition_context")
    if not isinstance(condition_context, dict):
        return False
    if condition_context.get("schema_version") != "condition_context.v1":
        return False
    source = condition_context.get("source")
    if not isinstance(source, dict):
        return False
    if not all(
        isinstance(source.get(key), str) and bool(source.get(key))
        for key in ("report_path", "report_sha256", "condition_source_sha256")
    ):
        return False
    condition_source_sha256 = source["condition_source_sha256"]
    conditions = scenario_state.get("conditions")
    if not isinstance(conditions, list):
        return False
    return any(
        isinstance(condition, dict)
        and condition.get("condition_id") == "ancestral_guidance_passion_zone"
        and isinstance(condition.get("effects"), dict)
        and condition["effects"].get("group_card_friendship_training_enabled") is True
        and condition.get("source_sha256") == condition_source_sha256
        for condition in conditions
    )


def _collect_identity_candidates(hooks, support_slots: list[Any]) -> list[dict[str, Any]]:
    candidates: list[dict[str, Any]] = []
    for slot_index, slot in enumerate(support_slots):
        if not isinstance(slot, dict):
            continue
        slot_number = hooks._optional_int(slot.get("slot"))
        if slot_number is None:
            slot_number = slot_index
        raw_candidates = slot.get("identity_candidates")
        if isinstance(raw_candidates, list) and raw_candidates:
            for candidate in raw_candidates:
                if not isinstance(candidate, dict):
                    continue
                payload = hooks._clean_json_object(candidate)
                payload["slot"] = slot_number
                if "matched_card_id" not in payload:
                    payload["matched_card_id"] = (
                        slot.get("matched_card_id") if payload.get("status") == "known" else None
                    )
                candidates.append(payload)
            continue

        identity = slot.get("identity")
        if not isinstance(identity, dict):
            identity = {}
        payload = {
            "slot": slot_number,
            "card_id": slot.get("card_id"),
            "matched_card_id": slot.get("matched_card_id"),
            "character_id": slot.get("character_id", "unknown"),
            "display_name": slot.get("identity_display_name", ""),
            "type": slot.get("identity_card_type", "unknown"),
            "confidence": identity.get("confidence", slot.get("confidence", 0.0)),
            "status": identity.get("status", slot.get("identity_status", "unknown")),
            "identity_state": identity.get(
                "identity_state",
                slot.get("identity_state", "unknown_identity"),
            ),
            "reason": identity.get("reason", slot.get("identity_reason")),
            "source": identity.get("source", slot.get("identity_source")),
        }
        candidates.append(hooks._clean_json_object(payload))
    return candidates


def _clean_fragments(hooks, values: Any) -> list[dict[str, Any]]:
    if not isinstance(values, list):
        return []
    fragments: list[dict[str, Any]] = []
    for item in values:
        if not isinstance(item, dict):
            continue
        color = item.get("color")
        stat = item.get("stat") or item.get("kind")
        count = hooks._optional_int(item.get("count"))
        confidence = item.get("confidence")
        if not color or not stat:
            continue
        fragment: dict[str, Any] = {
            "color": str(color),
            "stat": str(stat),
            "kind": str(item.get("kind") or stat),
            "count": count if count is not None and count > 0 else 1,
            "confidence": float(confidence)
            if isinstance(confidence, (int, float)) and not isinstance(confidence, bool)
            else 0.0,
        }
        source_crop = item.get("source_crop")
        if isinstance(source_crop, dict):
            fragment["source_crop"] = hooks._clean_json_object(source_crop)
        fragments.append(fragment)
    return fragments


def _clean_json_object(hooks, value: Any) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    return {
        str(key): hooks._clean_json_value(item)
        for key, item in value.items()
        if isinstance(key, str)
    }


def _clean_json_value(hooks, value: Any) -> Any:
    if isinstance(value, dict):
        return hooks._clean_json_object(value)
    if isinstance(value, list):
        return [hooks._clean_json_value(item) for item in value]
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def _append_unknown(unknown_fields: list[Any], field: str) -> None:
    if field not in unknown_fields:
        unknown_fields.append(field)


def _remove_unknown(unknown_fields: list[Any], field: str) -> None:
    while field in unknown_fields:
        unknown_fields.remove(field)


def _optional_int(value: Any) -> int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    return None


def _bounded_optional_count(hooks, value: Any) -> int | None:
    parsed = hooks._optional_int(value)
    return parsed if parsed is not None and 0 <= parsed <= 6 else None
