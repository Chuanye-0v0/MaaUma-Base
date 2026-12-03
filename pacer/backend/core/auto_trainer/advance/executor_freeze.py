"""Post-tap frame stability, screenshot capture and readiness checks."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Callable

import numpy as np


def _wait_for_post_tap_freeze(
    hooks,
    self,
    adb: Any,
    screenshot_path: Path,
    *,
    enabled: bool,
    poll_seconds: float,
    timeout_seconds: float,
    required_stable_frames: int,
    max_frame_diff: float,
    stop_on_home: bool = False,
    ready_predicate: Callable[[np.ndarray], bool] | None = None,
    semantic_pages: bool = False,
) -> dict[str, Any]:
    poll_interval = min(.1, float(poll_seconds)) if ready_predicate is not None else float(poll_seconds)
    timeout = float(timeout_seconds)
    required_frames = int(required_stable_frames)
    max_difference = float(max_frame_diff)
    use_memory = getattr(adb, "supports_in_memory_capture", False) is True
    latest_frame: np.ndarray | None = None

    def finish(**kwargs):
        if use_memory and latest_frame is not None:
            adb.save_frame(screenshot_path, latest_frame)
        return self._post_wait_freeze_result(**kwargs)

    if not enabled:
        return finish(
            enabled=False,
            status="disabled",
            poll_count=0,
            stable_frames=0,
            required_stable_frames=required_frames,
            max_frame_diff=max_difference,
            poll_interval_seconds=poll_interval,
            timeout_seconds=timeout,
            elapsed_seconds=0.0,
            normalized_differences=[],
            difference_count=0,
            difference_min=None,
            difference_max=None,
            difference_last=None,
        )

    started_at = self.monotonic_fn()
    deadline = started_at + timeout
    if use_memory and ready_predicate is not None:
        from core.execution_frames import wait_for_frame
        observation = wait_for_frame(adb, ready_predicate, timeout=timeout,
            interval=poll_interval, clock=self.monotonic_fn, sleep=self.sleep_fn)
        latest_frame = observation.frame
        if observation.error is None:
            return finish(enabled=True,
                status="stable" if observation.value else
                    "frame_unavailable" if observation.reason == "frame_unavailable" else "timeout",
                readiness_basis="larc_controls" if observation.value else None,
                poll_count=observation.polls, stable_frames=0,
                required_stable_frames=required_frames, max_frame_diff=max_difference,
                poll_interval_seconds=poll_interval, timeout_seconds=timeout,
                elapsed_seconds=observation.seconds, normalized_differences=[],
                difference_count=0, difference_min=None, difference_max=None, difference_last=None,
                capture_latencies=observation.capture_latencies)
        # Native capture failed: use the existing file fallback within the
        # original deadline, not a second full wait budget.
        use_memory, latest_frame = False, None
        ready_predicate = None
    normalized_differences: list[float] = []
    difference_count = 0
    difference_min: float | None = None
    difference_max: float | None = None
    difference_last: float | None = None
    poll_count = 0
    stable_frames = 0
    previous_frame: np.ndarray | None = None
    capture_latencies: list[float] = []
    max_poll_count = max(required_frames, hooks.math.ceil(timeout / poll_interval) + 1)

    def poll_result(status, now, **details):
        return finish(
            enabled=True, status=status, poll_count=poll_count, stable_frames=stable_frames,
            required_stable_frames=required_frames, max_frame_diff=max_difference,
            poll_interval_seconds=poll_interval, timeout_seconds=timeout,
            elapsed_seconds=max(0.0, now - started_at), normalized_differences=normalized_differences,
            difference_count=difference_count, difference_min=difference_min,
            difference_max=difference_max, difference_last=difference_last,
            capture_latencies=capture_latencies, **details,
        )

    while True:
        capture_started_at = self.monotonic_fn()
        if capture_started_at >= deadline:
            return poll_result('timeout', capture_started_at)
        if poll_count and capture_started_at + max(capture_latencies) >= deadline:
            return poll_result("insufficient_budget", capture_started_at)
        if use_memory:
            try:
                current_frame = adb.read_frame(deadline=deadline)
            except (OSError, RuntimeError, AttributeError):
                use_memory = False
                latest_frame = None
                self._capture_screenshot(
                    adb, screenshot_path, deadline=deadline,
                    timeout_seconds=deadline - capture_started_at,
                )
                current_frame = hooks.read_image_compat(screenshot_path, hooks.cv2.IMREAD_COLOR)
        else:
            self._capture_screenshot(
                adb, screenshot_path, deadline=deadline,
                timeout_seconds=deadline - capture_started_at,
            )
            current_frame = hooks.read_image_compat(screenshot_path, hooks.cv2.IMREAD_COLOR)
        poll_count += 1
        if use_memory and current_frame is not None:
            latest_frame = current_frame
        now = self.monotonic_fn()
        capture_latencies.append(max(0.0, now - capture_started_at))
        if current_frame is None:
            return poll_result('timeout' if now >= deadline else 'frame_unavailable', now)

        if previous_frame is None:
            stable_frames = 1
        else:
            difference = self._normalized_frame_difference(previous_frame, current_frame)
            difference_count += 1
            difference_min = difference if difference_min is None else min(difference_min, difference)
            difference_max = difference if difference_max is None else max(difference_max, difference)
            difference_last = difference
            if len(normalized_differences) >= hooks.POST_WAIT_FREEZE_DIFF_HISTORY_LIMIT:
                normalized_differences.pop(0)
            normalized_differences.append(difference)
            stable_frames = stable_frames + 1 if difference <= max_difference else 1
        if now >= deadline:
            return poll_result('timeout', now)
        home_ready = stop_on_home and self._career_home_controls_ready(current_frame)
        semantic_ready = self._post_tap_page_ready(current_frame) if semantic_pages and ready_predicate is None else None
        if stable_frames >= required_frames or home_ready or semantic_ready:
            readiness_basis = semantic_ready or ("career_home_controls" if home_ready else "frame_difference")
            return poll_result("stable", now, readiness_basis=readiness_basis)
        remaining_captures = required_frames - stable_frames
        predicted_capture_seconds = max(capture_latencies)
        minimum_completion_seconds = remaining_captures * (poll_interval + predicted_capture_seconds)
        if now + minimum_completion_seconds >= deadline:
            return poll_result('insufficient_budget', now)
        if poll_count >= max_poll_count:
            return poll_result('poll_limit', now)
        previous_frame = current_frame
        self.sleep_fn(poll_interval)


def _post_tap_page_ready(hooks, frame):
    # Identity/control readiness, not character art, sparkles or arrow animation.
    if hooks.SafeAdvanceExecutor._career_home_controls_ready(frame):return 'career_home_controls'
    if hooks.event_option_rows_ready(frame):return 'event_choice_controls'
    gray = hooks.cv2.cvtColor(frame, hooks.cv2.COLOR_BGR2GRAY)
    sharp_enough = float(hooks.cv2.Laplacian(gray, hooks.cv2.CV_64F).var()) >= 25.0
    if (not hooks.SafeAdvancePlanner._looks_like_confirm_modal_panel(frame)
            and hooks.SafeAdvancePlanner._looks_like_large_bottom_dialogue(frame)
            and (hooks.SafeAdvancePlanner._looks_like_dialogue_continue_arrow(frame)
                or hooks.SafeAdvancePlanner._looks_like_training_story_dialogue(frame)
                or hooks.SafeAdvancePlanner._looks_like_green_nameplate_bottom_dialogue(frame)
                or (sharp_enough and hooks.SafeAdvancePlanner._looks_like_training_animation_controls(frame)))):
        return 'dialogue_controls'
    return None


def _capture_screenshot(
    hooks,
    adb: Any,
    screenshot_path: Path,
    *,
    deadline: float,
    timeout_seconds: float,
) -> Any:
    screenshot = adb.screenshot
    try:
        parameters = tuple(hooks.inspect.signature(screenshot).parameters.values())
    except (TypeError, ValueError):
        return screenshot(str(screenshot_path))
    accepts_deadline = any(parameter.name == "deadline" for parameter in parameters)
    if accepts_deadline:
        return screenshot(str(screenshot_path), deadline=deadline)
    accepts_timeout = any(
        parameter.name == "timeout" or parameter.kind is hooks.inspect.Parameter.VAR_KEYWORD
        for parameter in parameters
    )
    if accepts_timeout:
        return screenshot(str(screenshot_path), timeout=max(0.0, timeout_seconds))
    return screenshot(str(screenshot_path))


def _career_home_controls_ready(hooks, image: np.ndarray) -> bool:
    # This only ends polling. The normal planner still checks the next action.
    from core.main_menu_state import CANONICAL_SIZE, SUPPORTED_SIZES, _detect_main_menu, _digit_mask
    from core.auto_trainer.event_options import event_option_rows_ready

    if image is None or image.ndim != 3 or image.shape[1::-1] not in SUPPORTED_SIZES:
        return False
    if image.shape[1::-1] != CANONICAL_SIZE:
        image = hooks.cv2.resize(image, CANONICAL_SIZE, interpolation=hooks.cv2.INTER_AREA)
    controls_ready = bool(
        _detect_main_menu(image, scenario="larc")["value"] == "main_menu"
        and hooks.SafeAdvancePlanner._looks_like_training_home_controls(image)
        and not hooks.SafeAdvancePlanner._looks_like_confirm_modal_panel(image)
        and not event_option_rows_ready(image)
    )
    if not controls_ready:
        return False
    # The remaining-turn number briefly enlarges across its normal slot.
    # Wait for that UI animation, without reading the number or comparing
    # attributes/rewards. An unreadable but normally sized slot is not a gate.
    mask = _digit_mask(image[68:119, 22:98], "remaining_blue")
    _, _, components, _ = hooks.cv2.connectedComponentsWithStats(mask)
    return not any(
        width >= 15 and height >= 48 and area >= 200
        for _, _, width, height, area in components[1:]
    )


def _wait_for_career_home(hooks, self, adb, wait_seconds: float) -> dict[str, Any]:
    """Observe cheap native frames during an existing wait; never tap or run OCR."""
    duration = max(0.0, float(wait_seconds))
    started = self.monotonic_fn()
    deadline = started + duration
    polls = 0
    ready = False
    # The count also bounds polling with synthetic clocks in offline callers.
    for _ in range(hooks.math.ceil(duration / 0.1)):
        if self.monotonic_fn() >= deadline:
            break
        try:
            frame = adb.read_frame(deadline=deadline)
        except (OSError, RuntimeError, AttributeError):
            break
        polls += 1
        if self._career_home_controls_ready(frame):
            ready = True
            break
        remaining = deadline - self.monotonic_fn()
        if remaining > 0:
            self.sleep_fn(min(0.1, remaining))
    if not ready:
        remaining = deadline - self.monotonic_fn()
        if remaining > 0:
            self.sleep_fn(remaining)
    return {"ready": ready, "poll_count": polls,
            "elapsed_seconds": max(0.0, self.monotonic_fn() - started)}


def _normalized_frame_difference(hooks, previous_frame: np.ndarray, current_frame: np.ndarray) -> float:
    if previous_frame.shape != current_frame.shape:
        return 1.0
    if (
        previous_frame.ndim == 3
        and current_frame.ndim == 3
        and hooks.SafeAdvancePlanner._looks_like_training_top_hud(previous_frame)
        and hooks.SafeAdvancePlanner._looks_like_training_top_hud(current_frame)
    ):
        width, height = hooks.POST_WAIT_TRAINING_HUD_REFERENCE_SIZE
        previous_normalized = hooks.cv2.resize(
            previous_frame,
            (width, height),
            interpolation=hooks.cv2.INTER_AREA,
        )
        current_normalized = hooks.cv2.resize(
            current_frame,
            (width, height),
            interpolation=hooks.cv2.INTER_AREA,
        )
        difference_sum = 0.0
        value_count = 0
        for x1, y1, x2, y2 in hooks.POST_WAIT_TRAINING_HUD_STABILITY_ROIS:
            previous_roi = previous_normalized[y1:y2, x1:x2]
            current_roi = current_normalized[y1:y2, x1:x2]
            difference_sum += float(
                hooks.np.abs(
                    previous_roi.astype(hooks.np.int16)
                    - current_roi.astype(hooks.np.int16)
                ).sum()
            )
            value_count += int(previous_roi.size)
        if value_count:
            return difference_sum / float(value_count * 255)
    return float(
        hooks.np.mean(hooks.np.abs(previous_frame.astype(hooks.np.int16) - current_frame.astype(hooks.np.int16))) / 255.0
    )


def _post_wait_freeze_result(
    hooks,
    *,
    enabled: bool,
    status: str,
    poll_count: int,
    stable_frames: int,
    required_stable_frames: int,
    max_frame_diff: float,
    poll_interval_seconds: float,
    timeout_seconds: float,
    elapsed_seconds: float,
    normalized_differences: list[float],
    difference_count: int,
    difference_min: float | None,
    difference_max: float | None,
    difference_last: float | None,
    capture_latencies: list[float] | None = None,
    readiness_basis: str | None = None,
) -> dict[str, Any]:
    latency_values = list(capture_latencies or [])
    wall_clock_elapsed_seconds = elapsed_seconds
    return {
        "enabled": enabled,
        "status": status,
        **({"readiness_basis": readiness_basis} if readiness_basis else {}),
        "poll_count": poll_count,
        "stable_frames": stable_frames,
        "required_stable_frames": required_stable_frames,
        "max_frame_diff": max_frame_diff,
        "poll_interval_seconds": poll_interval_seconds,
        "timeout_seconds": timeout_seconds,
        "elapsed_seconds": wall_clock_elapsed_seconds,
        "wall_clock_elapsed_seconds": wall_clock_elapsed_seconds,
        "capture_latency_seconds": latency_values,
        "capture_latency_summary": {
            "count": len(latency_values),
            "last": latency_values[-1] if latency_values else None,
            "min": min(latency_values) if latency_values else None,
            "max": max(latency_values) if latency_values else None,
            "total": sum(latency_values),
        },
        "differences": list(normalized_differences),
        "differences_truncated": difference_count > len(normalized_differences),
        "difference_summary": {
            "count": difference_count,
            "last": difference_last,
            "min": difference_min,
            "max": difference_max,
        },
    }


def validate_post_wait_freeze_options(
    hooks,
    *,
    poll_seconds: float,
    timeout_seconds: float,
    stable_frames: int,
    max_frame_diff: float,
) -> None:
    for name, value in (
        ("post_wait_freeze_poll_seconds", poll_seconds),
        ("post_wait_freeze_timeout_seconds", timeout_seconds),
        ("post_wait_freeze_max_frame_diff", max_frame_diff),
    ):
        try:
            numeric_value = float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{name}_must_be_finite") from exc
        if not hooks.math.isfinite(numeric_value):
            raise ValueError(f"{name}_must_be_finite")

    if float(poll_seconds) <= 0:
        raise ValueError("post_wait_freeze_poll_seconds_must_be_positive")
    if float(timeout_seconds) <= 0:
        raise ValueError("post_wait_freeze_timeout_seconds_must_be_positive")
    if not 0.0 <= float(max_frame_diff) <= 1.0:
        raise ValueError("post_wait_freeze_max_frame_diff_must_be_between_0_and_1")
    if isinstance(stable_frames, bool) or not isinstance(stable_frames, int) or stable_frames < 2:
        raise ValueError("post_wait_freeze_stable_frames_must_be_integer_at_least_2")
