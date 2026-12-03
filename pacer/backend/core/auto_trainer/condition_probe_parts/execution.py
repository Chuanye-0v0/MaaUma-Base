"""Capture, verify and close the details page."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def run_once(
    hooks,
    self,
    *,
    execute: bool,
    confirm_token: str | None,
    screenshot_dir: str | Path | None = None,
    settle_seconds: float = 0.3,
) -> dict[str, Any]:
    if not execute:
        return self._stop("execute_required")
    if confirm_token != hooks.CONDITION_PROBE_CONFIRM_TOKEN:
        return self._stop("confirm_token_required")
    if settle_seconds < 0:
        return self._stop("invalid_settle_seconds")

    try:
        self.coordinates.require_verified("main_menu", "ability_details")
        self.coordinates.require_verified("race_day_main_menu", "ability_details")
        self.coordinates.require_verified("ability_details", "close")
    except ValueError as exc:
        return self._stop(str(exc))

    adb = self.adb_factory()
    if not adb.connect():
        return self._stop("adb_connect_failed")
    screen_size = hooks.resolve_screen_size(adb, supported=hooks.SUPPORTED_SIZES)
    if screen_size not in hooks.SUPPORTED_SIZES:
        return self._stop("unsupported_screen_size", screen_size=list(screen_size))

    destination = hooks.Path(screenshot_dir) if screenshot_dir is not None else (
        hooks.Path(hooks.tempfile.gettempdir()) / "uma_condition_probe"
    )
    before_path = destination / "before_details.png"
    details_path = destination / "ability_details.png"
    after_path = destination / "after_close.png"
    capture = self._capture(adb, before_path)
    if not capture["captured"]:
        return self._stop("before_screenshot_failed", capture=capture)

    image_bytes = self._read_capture(before_path)
    if image_bytes is None:
        return self._stop("before_screenshot_read_failed")
    main_menu = self.main_menu_analyzer(image_bytes)
    race_day_button_anchor = hooks.analyze_race_day_ability_details_button_anchor(
        image_bytes,
        # The large race button has an independent sparkle/character
        # animation.  The stable race-day layout plus the shifted,
        # geometry-verified ability button are the click authority here.
        require_primary_action=False,
    )
    if not race_day_button_anchor["abstained"]:
        source_section = "race_day_main_menu"
        button_anchor = race_day_button_anchor
    elif self._is_high_confidence_main_menu(main_menu):
        source_section = "main_menu"
        button_anchor = hooks.analyze_ability_details_button_anchor(image_bytes)
    else:
        return self._stop(
            "main_menu_unverified",
            main_menu=main_menu,
            race_day_button_anchor=race_day_button_anchor,
        )
    if button_anchor["abstained"]:
        return self._stop("ability_details_button_unverified", button_anchor=button_anchor)

    open_tap = self._scaled_tap(source_section, "ability_details", screen_size)
    adb.tap(open_tap["x"], open_tap["y"], scaled=False)
    hooks.time.sleep(settle_seconds)
    capture = self._capture(adb, details_path)
    if not capture["captured"]:
        return self._stop(
            "ability_details_screenshot_failed",
            taps=[open_tap],
            capture=capture,
            recovery=self._recover_close(adb, screen_size, settle_seconds),
        )

    details_bytes = self._read_capture(details_path)
    if details_bytes is None:
        return self._stop_after_open(
            "condition_report_invalid",
            adb=adb,
            screen_size=screen_size,
            settle_seconds=settle_seconds,
            taps=[open_tap],
            condition_report_error={"stage": "capture", "error": "details_read_failed"},
        )
    details_sha256 = hooks.hashlib.sha256(details_bytes).hexdigest()

    analyzer_completed = False
    try:
        condition_report = self.condition_analyzer(details_path)
        analyzer_completed = True
        page, confidence = self._validate_condition_report(condition_report, details_sha256)
    except Exception as exc:
        return self._stop_after_open(
            "condition_report_invalid",
            adb=adb,
            screen_size=screen_size,
            settle_seconds=settle_seconds,
            taps=[open_tap],
            condition_report_error={
                "stage": "validation" if analyzer_completed else "analyzer",
                "error": type(exc).__name__,
            },
        )

    if (
        page["abstained"]
        or page["value"] != "ability_details"
        or confidence < hooks.PAGE_MATCH_THRESHOLD
    ):
        return self._stop_after_open(
            "ability_details_unverified",
            adb=adb,
            screen_size=screen_size,
            settle_seconds=settle_seconds,
            taps=[open_tap],
            condition_report=condition_report,
        )
    if condition_report.get("abstained") is not False:
        return self._stop_after_open(
            "condition_content_unverified",
            adb=adb,
            screen_size=screen_size,
            settle_seconds=settle_seconds,
            taps=[open_tap],
            condition_report=condition_report,
        )

    close_tap = self._scaled_tap("ability_details", "close", screen_size)
    adb.tap(close_tap["x"], close_tap["y"], scaled=False)
    returned_menu = None
    returned_source = None
    returned_verified = False
    return_attempts = 0
    for attempt in range(1, hooks.RETURN_VERIFY_MAX_ATTEMPTS + 1):
        hooks.time.sleep(settle_seconds if attempt == 1 else hooks.RETURN_VERIFY_RETRY_SECONDS)
        capture = self._capture(adb, after_path)
        if not capture["captured"]:
            continue
        after_bytes = self._read_capture(after_path)
        if after_bytes is None:
            continue
        returned_menu = self.main_menu_analyzer(after_bytes)
        if source_section == "race_day_main_menu":
            returned_source = hooks.analyze_race_day_ability_details_button_anchor(
                after_bytes,
                require_primary_action=False,
            )
            returned_verified = not returned_source["abstained"]
        else:
            returned_source = returned_menu
            returned_verified = self._is_high_confidence_main_menu(returned_menu)
        return_attempts = attempt
        if returned_verified:
            break
    if not returned_verified:
        return self._stop(
            f"{source_section}_return_unverified",
            taps=[open_tap, close_tap],
            condition_report=condition_report,
            returned_menu=returned_menu,
            returned_source=returned_source,
            return_attempts=return_attempts,
        )
    return {
        "performed": True,
        "reason": "completed",
        "conditions": condition_report.get("conditions", []),
        "condition_report": condition_report,
        "taps": [open_tap, close_tap],
    }


def _capture(adb: Any, path: Path) -> dict[str, Any]:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        return {"captured": False, "stage": "mkdir", "error": type(exc).__name__}
    try:
        adb.screenshot(str(path))
    except OSError as exc:
        return {"captured": False, "stage": "screenshot", "error": type(exc).__name__}
    try:
        size = path.stat().st_size
    except OSError as exc:
        return {"captured": False, "stage": "stat", "error": type(exc).__name__}
    if size <= 0:
        return {"captured": False, "stage": "stat", "error": "empty_file"}
    return {"captured": True, "size": size}


def _read_capture(path: Path) -> bytes | None:
    try:
        return path.read_bytes()
    except OSError:
        return None


def _recover_close(
    hooks,
    self, adb: Any, screen_size: tuple[int, int], settle_seconds: float
) -> dict[str, Any]:
    close_tap = self._scaled_tap("ability_details", "close", screen_size)
    try:
        adb.tap(close_tap["x"], close_tap["y"], scaled=False)
    except Exception as exc:
        return {
            "status": "close_tap_failed",
            "tap": close_tap,
            "error": type(exc).__name__,
        }
    hooks.time.sleep(settle_seconds)
    return {"status": "close_tap_attempted", "tap": close_tap}


def _stop_after_open(
    self,
    reason: str,
    *,
    adb: Any,
    screen_size: tuple[int, int],
    settle_seconds: float,
    **extra: Any,
) -> dict[str, Any]:
    return self._stop(
        reason,
        **extra,
        recovery=self._recover_close(adb, screen_size, settle_seconds),
    )


def _is_high_confidence_main_menu(hooks, observation: dict[str, Any]) -> bool:
    screen = observation.get("fields", {}).get("screen", {})
    return (
        isinstance(screen, dict)
        and not screen.get("abstained", True)
        and screen.get("value") == "main_menu"
        and float(screen.get("confidence", 0.0) or 0.0) >= hooks.HIGH_CONFIDENCE
    )


def _scaled_tap(
    hooks,
    self, section: str, name: str, screen_size: tuple[int, int]
) -> dict[str, Any]:
    reference_x, reference_y = self.coordinates.verified_point(section, name)
    x, y = hooks.CoordinateScaler(
        self.coordinates.reference_size,
        screen_size,
    ).scale_point(reference_x, reference_y)
    return {
        "coordinate_name": f"{section}.{name}",
        "x": x,
        "y": y,
        "scaled": False,
    }


def _stop(reason: str, **extra: Any) -> dict[str, Any]:
    return {"performed": False, "reason": reason, **extra}


def _default_adb_factory() -> Any:
    from core.adb import ADB

    return ADB()
