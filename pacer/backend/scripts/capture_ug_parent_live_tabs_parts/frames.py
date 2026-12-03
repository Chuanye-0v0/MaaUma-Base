"""Verify selected training tabs and retain their stable frames."""
from __future__ import annotations

import os
import shutil
import time
from dataclasses import replace
from pathlib import Path

from core.auto_trainer.pacer_storage import _io
from core.auto_trainer.state import TRAINING_TYPES
from core.bounded_training_tab_capture import POST_TAP_MAX_ATTEMPTS


def _observation_precheck_result(result, *, scenario):
    """Treat a missing color strip as an observation warning on proven L'Arc tabs."""
    if scenario != 'larc' or result.failures != ['failure_rate_region']:
        return result
    return replace(result, accepted=True, reason='training_menu_observation_without_failure_region',
                   evidence={**result.evidence, 'observation_warning': 'failure_rate_region'}, failures=[])


def _stable_capture_readers(scenario, gain_reader, participant_reader):
    """The native/portable fast wait only observes the UI tab, not gains."""
    if scenario == 'larc' and gain_reader is None:
        from core.lightweight_gain_reader import LightweightGainReader
        from core.larc_support_reader import LarcSupportReader
        gain_reader = LightweightGainReader()
        participant_reader = LarcSupportReader()
    return gain_reader, participant_reader


def _main_menu_entry_check(png_bytes, image, *, scenario):
    """Keep the old entry decision, skipping only fields it never consults."""
    from core.main_menu_state import analyze_main_menu_state, analyze_main_menu_navigation
    from core.auto_trainer.main_menu_state_provider import main_menu_navigation_check
    observation = (analyze_main_menu_navigation(png_bytes) if scenario == 'larc'
        else analyze_main_menu_state(png_bytes, scenario=scenario))
    return main_menu_navigation_check(observation, image, scenario=scenario)


def _publish_initial_precheck_attempts(
    *,
    precheck_path: Path,
    raw_dir: Path,
    selected_tab: str,
) -> list[Path]:
    """Publish verified initial-tab frames where sidecar consensus reads them.

    The first selected training tab is observed before any tab tap, so its
    normalized precheck frames live under ``precheck/``.  Later tabs already
    write their frames below ``raw_720/``.  Keep the original precheck evidence
    intact while copying only this selected tab's current stable-attempt frames
    into the common raw namespace used by field-level consensus.
    """
    _io(raw_dir).mkdir(parents=True, exist_ok=True)
    for stale_path in _io(raw_dir).glob(f"{selected_tab}.attempt-*.precheck_*.png"):
        stale_path.unlink(missing_ok=True)

    source_pattern = f"{precheck_path.stem}.attempt-*.precheck_*.png"
    source_paths = sorted(_io(precheck_path.parent).glob(source_pattern))
    published: list[Path] = []
    for source_path in source_paths:
        suffix = source_path.name.removeprefix(f"{precheck_path.stem}.")
        destination = raw_dir / f"{selected_tab}.{suffix}"
        shutil.copy2(_io(source_path), _io(destination))
        published.append(destination)
    return published


def wait_for_stable_capture(
    hooks,
    *,
    adb,
    final_path: Path,
    verify,
    sleep_seconds: float,
    allowed_selected: set[str],
    reject_conflicting_accepted_selected: bool = False,
    tolerate_conflicting_trailing_selected: str | set[str] | None = None,
    max_attempts: int = POST_TAP_MAX_ATTEMPTS,
    gain_stability_roi: tuple[int, int, int, int] | None = None,
    gain_reader=None,
    participant_reader=None,
    capture_image=None,
) -> tuple[Path, object]:
    for stale_path in _io(final_path.parent).glob(
        f"{final_path.stem}.attempt-*.precheck_*.png"
    ):
        stale_path.unlink(missing_ok=True)
    consecutive = 0
    last_match: str | None = None
    last_result = None
    had_matched_attempt = False
    accepted_selected_seen: set[str] = set()
    attempt_trace: list[str] = []
    attempt_paths: list[Path] = []
    last_matching_frame_path: Path | None = None
    last_gain_display_difference: float | None = None
    real_precheck_seen = False
    screenshot_failure_count = 0
    charge_preview_ready = True
    direct_screenshot = getattr(type(adb), "screenshot_exec_out", None)

    try:
        for attempt in range(1, max_attempts + 1):
            time.sleep(sleep_seconds if attempt == 1 else hooks.POST_TAP_INTERVAL_SECONDS)
            attempt_path = final_path.with_name(f"{final_path.stem}.attempt-{attempt:02d}.png")
            attempt_paths.append(attempt_path)
            image = (capture_image(str(attempt_path)) if capture_image is not None
                     else direct_screenshot(adb, str(attempt_path)) if direct_screenshot is not None
                     else adb.screenshot(str(attempt_path)))
            if image is None:
                screenshot_failure_count += 1
                attempt_trace.append(f"attempt={attempt} screenshot_failed")
                consecutive = 0
                last_match = None
                last_matching_frame_path = None
                last_gain_display_difference = None
                continue
            if not _io(attempt_path).exists():
                _io(attempt_path).touch()
            result = verify(attempt_path)
            real_precheck_seen = real_precheck_seen or isinstance(
                result,
                hooks.TrainingMenuPrecheckResult,
            )
            last_result = result
            selected = getattr(result, "selected_tab", None)
            accepted = getattr(result, "accepted", False)
            reason = getattr(result, "reason", "unknown")
            attempt_trace.append(
                f"attempt={attempt} accepted={accepted} "
                f"reason={reason} selected_tab={selected}"
            )
            if accepted and selected in allowed_selected:
                accepted_selected_seen.add(str(selected))
            matched_selected = (
                selected
                if accepted and selected in allowed_selected
                else None
            )
            if matched_selected is None:
                consecutive = 0
                last_match = None
                last_matching_frame_path = None
                last_gain_display_difference = None
                if not real_precheck_seen and attempt >= hooks.POST_TAP_MAX_ATTEMPTS:
                    break
                continue
            had_matched_attempt = True
            if matched_selected == last_match:
                consecutive += 1
                if (
                    isinstance(result, hooks.TrainingMenuPrecheckResult)
                    and last_matching_frame_path is not None
                ):
                    last_gain_display_difference = hooks.gain_display_foreground_xor_ratio(
                        last_matching_frame_path,
                        attempt_path,
                        **({"roi": gain_stability_roi} if gain_stability_roi is not None else {}),
                    )
                    attempt_trace[-1] += (
                        " gain_display_foreground_xor="
                        f"{last_gain_display_difference:.6f}"
                    )
            else:
                consecutive = 1
                last_match = matched_selected
                last_gain_display_difference = None
            requires_gain_stability = isinstance(result, hooks.TrainingMenuPrecheckResult)
            if consecutive >= hooks.POST_TAP_REQUIRED_CONSECUTIVE_MATCHES:
                if isinstance(tolerate_conflicting_trailing_selected, set):
                    conflict_is_tolerated = (
                        matched_selected in tolerate_conflicting_trailing_selected
                    )
                else:
                    conflict_is_tolerated = (
                        tolerate_conflicting_trailing_selected is not None
                        and matched_selected == tolerate_conflicting_trailing_selected
                    )
                if (
                    reject_conflicting_accepted_selected
                    and len(accepted_selected_seen) > 1
                    and not conflict_is_tolerated
                ):
                    raise RuntimeError(
                        "precheck_conflicting_selected_tab:"
                        + " | ".join(attempt_trace)
                    )
                gain_display_is_stable = (
                    not requires_gain_stability
                    or (
                        last_gain_display_difference is not None
                        and last_gain_display_difference
                        <= hooks.GAIN_DISPLAY_MAX_FOREGROUND_XOR_RATIO
                    )
                )
                if not gain_display_is_stable and gain_reader is not None and last_matching_frame_path is not None:
                    # Red clothing can animate inside the L'Arc ROI. Compare
                    # the existing reader's two rows, not only their sums.
                    earlier_rows = hooks._verified_larc_gain_rows(last_matching_frame_path, gain_reader)
                    later_rows = hooks._verified_larc_gain_rows(attempt_path, gain_reader)
                    gain_display_is_stable = earlier_rows is not None and earlier_rows == later_rows
                    attempt_trace[-1] += f" verified_larc_gain_rows_match={gain_display_is_stable}"
                if gain_display_is_stable:
                    charge_preview_ready = True
                    if participant_reader is not None and matched_selected != "ss":
                        participants = participant_reader.read(image)
                        charges = [row["charge"] for row in participants["participants"]
                                   if row["charge"]["status"] != "not_visible"]
                        charge_preview_ready = participants["status"] == "accepted" and all(
                            charge["status"] == "accepted" for charge in charges)
                        attempt_trace[-1] += f" charge_preview_ready={charge_preview_ready}"
                    if charge_preview_ready:
                        os.replace(str(_io(attempt_path)), str(_io(final_path)))
                        attempt_paths.remove(attempt_path)
                        return final_path, result
            last_matching_frame_path = attempt_path
            if not real_precheck_seen and attempt >= hooks.POST_TAP_MAX_ATTEMPTS:
                break
        if not charge_preview_ready:
            raise RuntimeError("precheck_charge_preview_not_ready:" + " | ".join(attempt_trace))
        if had_matched_attempt:
            if last_gain_display_difference is not None:
                raise RuntimeError(
                    "precheck_gain_display_unstable:"
                    + " | ".join(attempt_trace)
                )
            raise RuntimeError(
                "precheck_unstable_selected_tab:"
                + " | ".join(attempt_trace)
            )
        if screenshot_failure_count == max_attempts:
            raise RuntimeError(
                f"screenshot_failed:{final_path.stem}:attempts={max_attempts}"
            )
        raise RuntimeError(str(getattr(last_result, "reason", "unknown")))
    finally:
        for attempt_path in attempt_paths:
            _io(attempt_path).unlink(missing_ok=True)


def _larc_participant_signature(evidence) -> tuple | None:
    if not isinstance(evidence, dict) or evidence.get("status") != "accepted":
        return None
    rows = []
    for participant in evidence.get("participants", []):
        role = participant["role"]
        bond = participant["bond"]
        charge = participant["charge"]
        hint = participant["training_hint"]
        reward = participant["ss_reward"]
        rows.append((
            participant["slot"], role.get("kind"), role.get("icon_type"),
            bond.get("status"), bond.get("color"), bond.get("is_max"),
            charge.get("status"), charge.get("filled_cells"),
            charge.get("preview_cells"), charge.get("is_full"),
            hint.get("status"), hint.get("present"),
            reward.get("status"), reward.get("kind"), reward.get("amount"),
        ))
    return tuple(rows)


def _verified_larc_gain_rows(path: Path, reader) -> tuple | None:
    import cv2
    from core.frame_io import read_image_compat

    image = read_image_compat(path)
    if image is None or image.shape[:2] not in {(1280, 720), (2560, 1440)}:
        return None
    if image.shape[:2] == (2560, 1440):
        image = cv2.resize(image, (720, 1280))
    return _larc_gain_rows_from_image(image, reader)


def _larc_gain_rows_from_image(image, reader) -> tuple | None:
    import cv2
    from core.lightweight_gain_reader import FIELDS

    if image.shape[:2] == (2560, 1440):
        image = cv2.resize(image, (720, 1280), interpolation=cv2.INTER_AREA)
    gains = reader.read_gains(image, scenario="larc")
    rows = tuple((row["status"], row["value"]) for field in FIELDS for row in gains[field]["rows"])
    if (len(rows) != 12 or not any(status == "accepted" for status, _ in rows)
            or any(status not in {"accepted", "absent", "unresolved"} for status, _ in rows)):
        return None
    # Raw capture is not a numeric correctness gate. Preserve an unreadable
    # row as unresolved/None for the parser and candidate scoring; one such
    # row must not prevent collecting the other four pages or an SS preview.
    return rows


def _selected_larc_tab_fast(image) -> str | None:
    """Read only the selected Decide chevrons while polling a MuMu frame."""
    import cv2
    import numpy as np

    if image is None or image.shape != (1280, 720, 3):
        return None
    hsv = cv2.cvtColor(image[995:1175], cv2.COLOR_BGR2HSV)
    selected = []
    for tab, center in zip((*TRAINING_TYPES, "ss"), (67, 184, 302, 420, 538, 654)):
        ribbon = hsv[95:180, center - 48:center + 48]
        gold = (
            (ribbon[:, :, 0] >= 15) & (ribbon[:, :, 0] <= 38)
            & (ribbon[:, :, 1] > 100) & (ribbon[:, :, 2] > 150)
        ).astype(np.uint8)
        _, labels, components, _ = cv2.connectedComponentsWithStats(gold, connectivity=8)
        chevrons = []
        for label, row in enumerate(components[1:], start=1):
            x, y, width, height, area = row
            if width < 48 or not 12 <= height <= 35 or area < 250:
                continue
            component = labels[y:y + height, x:x + width] == label
            columns = component[:, [width // 10, width // 2, width * 9 // 10]]
            tops = np.argmax(columns, axis=0)
            if columns.any(axis=0).all() and tops[1] + 3 <= min(tops[0], tops[2]):
                chevrons.append(row)
        decided = (
            any(row[cv2.CC_STAT_TOP] < 28 for row in chevrons)
            and any(row[cv2.CC_STAT_TOP] > 40 for row in chevrons)
        )
        if tab == "ss":
            star = hsv[0:65, center - 48:center + 48]
            decided = decided and float(np.mean(
                (star[:, :, 0] >= 90) & (star[:, :, 0] <= 125)
                & (star[:, :, 1] > 70) & (star[:, :, 2] > 130)
            )) > 0.35
        if decided:
            selected.append(tab)
    return selected[0] if len(selected) == 1 else None


def wait_for_native_capture(
    hooks,
    *, frame_stream, final_path: Path, verify, allowed_selected: set[str],
    gain_reader, participant_reader, reject_conflicting_accepted_selected=False,
    timeout_seconds: float = 4.0,
) -> tuple[Path, object]:
    """Wait for the selected UI tab; raw capture is not a perception audit."""
    deadline = time.monotonic() + timeout_seconds
    started=deadline-timeout_seconds;capture_seconds=0.
    previous = None
    seen: set[str] = set()
    attempts = 0
    last_selected = None
    last_precheck = None
    try:
        while time.monotonic() < deadline:
            capture_started=time.monotonic()
            image = (frame_stream.read_image(deadline=deadline) if getattr(frame_stream,'accepts_deadline',False)
                     else frame_stream.read_image())
            capture_seconds+=time.monotonic()-capture_started
            attempts += 1
            selected = hooks._selected_larc_tab_fast(image)
            last_selected = selected
            if selected not in allowed_selected:
                previous = None
                time.sleep(0.015)
                continue
            if reject_conflicting_accepted_selected:
                seen.add(selected)
                if len(seen) > 1:
                    raise RuntimeError(f"native_conflicting_selected_tabs:{sorted(seen)}")
            # The actual parser reads these pixels after collection. Do not
            # duplicate its numeric/support/charge decisions while waiting for
            # the UI, or a blinking icon/uncertain digit can stop the whole run.
            current = selected
            if current == previous:
                frame_stream.save_image(str(final_path), image)
                result = (verify(final_path) if verify is not None else hooks.TrainingMenuPrecheckResult(
                    accepted=True,
                    reason="native_stable_larc_training_tab",
                    selected_tab=selected,
                    evidence={"source_resolution": [720, 1280], "stable_frames": 2,
                              "capture_backend":getattr(frame_stream,'transport','mumu-ipc'),
                              "capture_scope": "ui_page_only", "perception_verified": False},
                    failures=[],
                ))
                if getattr(result, "accepted", False) and getattr(result, "selected_tab", None) == selected:
                    result.evidence['capture_timing']={'tab':selected,'frames':attempts,
                        'capture_seconds':round(capture_seconds,4),'total_seconds':round(time.monotonic()-started,4),
                        'backend':getattr(frame_stream,'transport','mumu-ipc')}
                    return final_path, result
                last_precheck = getattr(result, "reason", "unknown")
                previous = None
            else:
                previous = current
            time.sleep(0.015)
        raise RuntimeError(
            f"native_capture_timeout:allowed={sorted(allowed_selected)}:"
            f"last_selected={last_selected}:frames={attempts}:last_precheck={last_precheck}"
        )
    except Exception:
        _io(final_path).unlink(missing_ok=True)
        raise


def _normalized_capture_size(scenario,transport):
    from core.cut_portable_runtime import generic_adb_capture
    # The L'Arc readers already consume native 720p on the MuMu fast path.
    # Reuse it in the standalone ADB path instead of enlarging then shrinking.
    return (720,1280) if transport in {'mumu-ipc','adb-png'} or scenario=='larc' and generic_adb_capture() else (1440,2560)


class _AdbPngFrames:
    """Feed the selected portable capture backend into page handoffs."""
    accepts_deadline=True
    transport='adb-png'
    def __init__(self,adb):self.adb=adb
    def read_image(self,*,deadline=None):return self.adb.read_frame(deadline=deadline)
    def screenshot(self,path):return self.adb.screenshot(path)
    @staticmethod
    def save_image(path,image):
        import cv2
        destination=Path(path);_io(destination.parent).mkdir(parents=True,exist_ok=True)
        ok,payload=cv2.imencode('.png',image)
        if not ok:raise RuntimeError('adb_png_encode_failed')
        _io(destination).write_bytes(payload.tobytes())
    def close(self):
        close=getattr(self.adb,'close',None)
        if close is not None:close()
