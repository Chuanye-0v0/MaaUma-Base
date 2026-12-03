"""Read fresh frames and verify their sequence and source bindings."""
from __future__ import annotations

from typing import Any, Callable, Mapping


def _read_green_confirmation(
    executor, selected_ids: list[str], *, state: Mapping[str, Any] | None = None,
) -> tuple[Mapping[str, Any] | None, str | None]:
    def check(current):
        return executor._green_confirmation_error(current, selected_ids)

    if state is not None:
        error = check(state)
        if error != "green_confirm_control_invalid":
            return state, error
        executor._observation_flags.add("green_confirm_control_reread")
        return executor._fresh_state(check=check, max_reads=1)
    return executor._fresh_state(check=check, max_reads=2)


def _green_confirmation_error(executor, state: Mapping[str, Any], selected_ids: list[str]) -> str | None:
    error = executor._validate_green_confirm_preconditions(state, selected_ids)
    if error is not None:
        return error
    if not executor._valid_control(state.get("green_confirm_control")):
        return "green_confirm_control_invalid"
    return None


def _read_post_confirmation_frame(executor) -> bool:
    for attempt in range(2):
        try:
            if executor.adb.screenshot() is not None:
                return True
        except Exception:
            pass
        if attempt == 0:
            executor._observation_flags.add("post_confirmation_frame_reread")
    return False


def _fresh_state(
    facade,
    executor, *, expect_ui_change: bool = False,
    check: Callable[[Mapping[str, Any]], str | None] | None = None, max_reads: int = 2,
) -> tuple[Mapping[str, Any] | None, str | None]:
    for attempt in range(max_reads):
        state, error = executor._read_fresh_state(expect_ui_change=expect_ui_change)
        if error is None and check is not None:
            assert state is not None
            error = check(state)
        if attempt + 1 == max_reads:
            return state, error
        if error == "green_confirm_control_invalid":
            executor._observation_flags.add("green_confirm_control_reread")
        elif error in facade._FRESH_OBSERVATION_READ_FAILURES:
            executor._observation_flags.add("fresh_state_reread")
        else:
            return state, error


def _read_fresh_state(
    facade,
    executor, *, expect_ui_change: bool
) -> tuple[Mapping[str, Any] | None, str | None]:
    try:
        screenshot = executor.adb.screenshot()
    except Exception:
        return None, "fresh_screenshot_or_parse_failed"
    if screenshot is None:
        return None, "fresh_state_invalid"
    try:
        state = executor.parse_fresh_state(screenshot)
    except (OSError, UnicodeError, facade.json.JSONDecodeError):
        return None, "fresh_screenshot_or_parse_failed"
    except ValueError as exc:
        # The existing capture session raises before returning a state on
        # replay. Never treat that as an unreadable screenshot.
        detail = str(exc)
        if detail == "frame SHA already seen":
            return None, "frame_sha256_replayed"
        if detail.startswith(("image_path is not a file:", "image cannot be decoded:")):
            return None, "fresh_screenshot_or_parse_failed"
        return None, "fresh_state_validation_failed"
    except Exception:
        return None, "fresh_state_validation_failed"
    if not isinstance(state, facade.Mapping):
        return None, "fresh_state_invalid"
    binding_error = executor._validate_fresh_binding(state)
    if binding_error:
        return None, binding_error
    evidence_error = executor._validate_frame_evidence(
        state, expect_ui_change=expect_ui_change
    )
    if evidence_error:
        return None, evidence_error
    if executor._parser_observation_abstained(state, accepted_points=executor._stage_observation_balances()):
        return None, "fresh_state_observation_abstained"
    return state, None


def _stage_observation_balances(facade, executor) -> tuple[int, ...]:
    initial = executor.plan["input"]["current_skill_points"]
    remaining = executor.plan["expected_remaining_skill_points"]
    if executor.stage in {"return_after_purchase_probe", "batch_return_after_purchase_probe", "batch_return_after_final_probe"}:
        return (remaining,)
    if executor.stage == "open_confirmation_probe":
        return initial, remaining
    if executor.stage in {"full", "select_plus_probe", "multi_confirmation_capture_probe"}:
        if not executor._actions:
            return (initial,)
        if executor._actions[-1] in {"planned_plus", facade._SELECT_PLUS_ACTION_ID, facade._MULTI_CAPTURE_SELECT_ACTION_ID}:
            return initial, executor.plan["purchases"][len(executor._actions) - 1]["expected_skill_points_after"]
    return ()


def _parser_observation_abstained(
    facade,
    state: Mapping[str, Any], *, accepted_points: tuple[int, ...],
) -> bool:
    # The live adapter explicitly projects an unread page as unknown
    # with no selection or currency evidence. A known conflict is not
    # a reason to retry into a different decision.
    if (state.get("page_kind") != "unknown" or state.get("screen_kind") != "unknown"
            or state.get("currency_scope") != "unknown" or state.get("observed_currency") != "unknown"
            or state.get("dangerous_resource_flags") != []
            or state.get("remaining_points_semantics") != "unavailable"
            or state.get("selected_item_ids") is not None or state.get("selected_total") is not None):
        return False
    manifest = state.get("parser_manifest")
    detector = manifest.get("page_detector") if isinstance(manifest, facade.Mapping) else None
    if not isinstance(detector, facade.Mapping):
        return False
    points, detected_points = state.get("current_skill_points"), detector.get("current_skill_points")
    if type(points) is int and type(detected_points) is int and points != detected_points:
        return False
    return detector.get("accepted") is False or (
        detector.get("accepted") is True and points is None
        and type(detected_points) is int and detected_points in accepted_points
    )


def _validate_initial_state(executor, state: Mapping[str, Any]) -> str | None:
    binding_error = executor._validate_fresh_binding(state)
    if binding_error:
        return binding_error
    page_error = executor._validate_skill_acquisition_page(state, phase="fresh")
    if page_error:
        return page_error
    preflight = executor.plan["preflight_must_satisfy_ocr"]
    if state.get("page_kind") != preflight.get("page_kind"):
        return "fresh_page_kind_mismatch"
    if state.get("current_skill_points") != preflight.get("current_skill_points"):
        return "fresh_current_skill_points_mismatch"
    if not executor._at_least(
        state.get("current_skill_points_confidence"),
        preflight.get("current_skill_points_confidence_min"),
    ):
        return "fresh_current_skill_points_confidence_low"
    safety_error = executor._validate_live_state_safety(state)
    if safety_error:
        return safety_error
    return executor._validate_selection_state(state, [], 0, executor.plan["input"]["current_skill_points"])


def _validate_fresh_binding(executor, state: Mapping[str, Any]) -> str | None:
    promotion = executor.plan["execution_promotion"]
    if state.get("fresh") is not True:
        return "fresh_capture_required"
    if state.get("plan_id") != executor.plan.get("plan_id"):
        return "fresh_plan_id_mismatch"
    if state.get("sample_id") != promotion.get("sample_id"):
        return "fresh_sample_id_mismatch"
    if state.get("session_id") != promotion.get("session_id"):
        return "fresh_session_mismatch"
    if state.get("capture_batch_id") != promotion.get("fresh_capture_id"):
        return "fresh_capture_batch_mismatch"
    return None


def _validate_frame_evidence(
    facade,
    executor, state: Mapping[str, Any], *, expect_ui_change: bool
) -> str | None:
    frame_capture_id = state.get("frame_capture_id")
    if not isinstance(frame_capture_id, str) or not frame_capture_id:
        return "frame_capture_id_missing"
    if frame_capture_id in executor._seen_frame_capture_ids:
        return "frame_capture_id_replayed"
    frame_sequence = state.get("frame_sequence")
    if not executor._is_int(frame_sequence):
        return "frame_sequence_invalid"
    if (
        executor._last_frame_sequence is not None
        and frame_sequence <= executor._last_frame_sequence
    ):
        return "frame_sequence_not_monotonic"
    frame_sha256 = state.get("frame_sha256")
    if not isinstance(frame_sha256, str) or not facade.re.fullmatch(
        r"[0-9a-f]{64}", frame_sha256
    ):
        return "frame_sha256_invalid"
    if frame_sha256 in executor._seen_frame_sha256:
        return "frame_sha256_replayed"
    executor._seen_frame_capture_ids.add(frame_capture_id)
    executor._seen_frame_sha256.add(frame_sha256)
    executor._last_frame_sequence = frame_sequence
    executor._last_frame_sha256 = frame_sha256
    return None
