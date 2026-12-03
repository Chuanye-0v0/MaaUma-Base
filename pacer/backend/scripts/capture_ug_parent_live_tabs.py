from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sys
import time
import uuid
from dataclasses import replace
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.auto_trainer.live_capture_package import build_live_capture_package
from core.auto_trainer.pacer_storage import _io
from core.auto_trainer.executor import DefaultTrainingExecutionVerifier
from core.auto_trainer.route_transition_session import RouteTransitionSession
from core.auto_trainer.state import TRAINING_TYPES
from core.bounded_training_tab_capture import (
    GAIN_DISPLAY_MAX_FOREGROUND_XOR_RATIO,
    POST_TAP_INTERVAL_SECONDS,
    POST_TAP_MAX_ATTEMPTS,
    POST_TAP_REQUIRED_CONSECUTIVE_MATCHES,
    gain_display_foreground_xor_ratio,
)
from core.coordinates import CoordinateConfig
from core.training_menu_precheck import TrainingMenuPrecheckResult, TrainingMenuPrechecker


from core.auto_trainer._split_hooks import ModuleHooks
from scripts.capture_ug_parent_live_tabs_parts import frames
from scripts.capture_ug_parent_live_tabs_parts.frames import (
    _AdbPngFrames, _larc_gain_rows_from_image, _larc_participant_signature, _main_menu_entry_check,
    _normalized_capture_size, _observation_precheck_result, _publish_initial_precheck_attempts,
    _selected_larc_tab_fast, _stable_capture_readers, _verified_larc_gain_rows,
)
from scripts.capture_ug_parent_live_tabs_parts.menu import TrainingMenuCapture


_hooks = ModuleHooks(globals())
CONFIRM_TOKEN = "CAPTURE_UG_PARENT_LIVE_TABS"
FORMAL_STABLE_CAPTURE_MAX_ATTEMPTS = 16  # Slow L'Arc charge previews; successful pages still exit early.


def _wait_for_stable_capture(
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
    return frames.wait_for_stable_capture(
        _hooks, adb=adb, final_path=final_path, verify=verify, sleep_seconds=sleep_seconds,
        allowed_selected=allowed_selected, reject_conflicting_accepted_selected=reject_conflicting_accepted_selected,
        tolerate_conflicting_trailing_selected=tolerate_conflicting_trailing_selected, max_attempts=max_attempts,
        gain_stability_roi=gain_stability_roi, gain_reader=gain_reader, participant_reader=participant_reader,
        capture_image=capture_image,
    )


def _wait_for_native_capture(
    *, frame_stream, final_path: Path, verify, allowed_selected: set[str],
    gain_reader, participant_reader, reject_conflicting_accepted_selected=False,
    timeout_seconds: float = 4.0,
) -> tuple[Path, object]:
    """Wait for the selected UI tab; raw capture is not a perception audit."""
    return frames.wait_for_native_capture(
        _hooks, frame_stream=frame_stream, final_path=final_path, verify=verify, allowed_selected=allowed_selected,
        gain_reader=gain_reader, participant_reader=participant_reader,
        reject_conflicting_accepted_selected=reject_conflicting_accepted_selected, timeout_seconds=timeout_seconds,
    )


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Capture five UG parent training tabs from a live emulator."
    )
    parser.add_argument("--output-root", required=True)
    parser.add_argument("--actual-group-id", required=True)
    parser.add_argument("--run-session-id", required=True)
    parser.add_argument("--turn-index", type=int, required=True)
    parser.add_argument("--source-state-key", required=True)
    parser.add_argument("--operator-id", required=True)
    parser.add_argument("--state-context-json", required=True)
    parser.add_argument("--transition-session-json")
    parser.add_argument("--adb-port", type=int, default=None)
    parser.add_argument("--settle-seconds", type=float, default=0.9)
    parser.add_argument(
        "--capture-transport", choices=("auto", "direct-png", "raw-stream", "mumu-ipc", "adb-png"),
        default="auto",
        help="auto uses MuMu IPC for device 2's L'Arc pages, otherwise direct PNG",
    )
    parser.add_argument(
        "--start-screen",
        choices=["main-menu", "training-menu"],
        default="main-menu",
        help="Screen where live capture starts. Defaults to the main training screen.",
    )
    parser.add_argument("--live", action="store_true")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-token")
    parser.add_argument("--pretty", action="store_true")
    parser.add_argument("--refresh-tabs", nargs="+", choices=TRAINING_TYPES,
                        help="Refresh at most two tabs in an already captured, unconsumed turn.")
    parser.add_argument("--prior-manifest")
    parser.add_argument("--prior-execution-root")
    return parser.parse_args(argv)


def _refresh_sources(args, state_context):
    """Reuse only verified pages from this exact run, turn and capture group."""
    tabs = getattr(args, 'refresh_tabs', None)
    if not tabs:
        if args.prior_manifest or args.prior_execution_root:
            raise ValueError('refresh_tabs_required')
        return {}, None
    if (len(tabs) > 2 or len(set(tabs)) != len(tabs) or not args.prior_manifest
            or not args.prior_execution_root or args.start_screen != 'training-menu'):
        raise ValueError('candidate_refresh_context_invalid')
    from core.auto_trainer.capture_adapter import load_capture_group_raws
    root = Path(args.prior_execution_root).resolve()
    if root != Path(args.output_root).resolve():
        raise ValueError('candidate_refresh_root_mismatch')
    manifest = json.loads(_io(Path(args.prior_manifest)).read_text(encoding='utf-8-sig'))
    group = next((g for g in manifest.get('groups', [])
                  if g.get('actual_group_id') == args.actual_group_id), {})
    if (group.get('run_session_id') != args.run_session_id
            or group.get('turn_index') != args.turn_index
            or group.get('source_state_key') != args.source_state_key
            or state_context.get('turn') != args.turn_index):
        raise ValueError('candidate_refresh_run_or_turn_mismatch')
    load_capture_group_raws(manifest_path=args.prior_manifest, execution_root=root,
                           actual_group_id=args.actual_group_id)
    result = {}
    for tab in TRAINING_TYPES:
        item = group.get('provenance', {}).get('source_images_by_tab', {}).get(tab, {})
        path = Path(item.get('path', '')).resolve()
        if not path.is_relative_to(root) or not _io(path).is_file():
            raise ValueError(f'candidate_refresh_source_outside_group:{tab}')
        if hashlib.sha256(_io(path).read_bytes()).hexdigest() != item.get('sha256'):
            raise ValueError(f'candidate_refresh_source_changed:{tab}')
        if tab in tabs:
            retained = root / 'candidate_refresh_sources' / f'{tab}.png'
            _io(retained.parent).mkdir(parents=True, exist_ok=True)
            shutil.copyfile(_io(path), _io(retained))
            result[tab] = retained
        else:
            result[tab] = path
    return result, group


def _transition_source(path: Path) -> str:
    data = _io(path).read_bytes()
    if not data:
        raise RuntimeError(f"transition_source_empty:{path}")
    return hashlib.sha256(data).hexdigest()


def _transition_preflight(
    session: RouteTransitionSession,
    *,
    source_path: Path,
    observed_state: str,
    action_id: str,
    coordinate_name: str,
    events: list[dict[str, object]],
) -> str:
    source_sha = _transition_source(source_path)
    session.observe(observed_state, source_sha256=source_sha)
    session.commit_action(
        action_id,
        expected_next_states=("training_menu",),
        source_sha256=source_sha,
    )
    events.append({
        "phase": "preflight",
        "observed_state": observed_state,
        "action_id": action_id,
        "coordinate_name": coordinate_name,
        "source_path": str(source_path.resolve()),
        "source_sha256": source_sha,
        "expected_next_states": ["training_menu"],
    })
    return source_sha


def _transition_postcheck(
    session: RouteTransitionSession,
    *,
    session_path: Path,
    source_path: Path,
    action_id: str,
    coordinate_name: str,
    source_sha: str,
    events: list[dict[str, object]],
) -> None:
    post_sha = _transition_source(source_path)
    session.observe("training_menu", source_sha256=post_sha)
    events.append({
        "phase": "postcheck",
        "observed_state": "training_menu",
        "action_id": action_id,
        "coordinate_name": coordinate_name,
        "source_path": str(source_path.resolve()),
        "source_sha256": post_sha,
        "preflight_source_sha256": source_sha,
        "tap_succeeded": True,
    })
    session.save(session_path)


def _transition_persist_pending(
    session: RouteTransitionSession,
    *,
    session_path: Path,
    action_id: str,
    coordinate_name: str,
    events: list[dict[str, object]],
) -> None:
    event = {
        "phase": "tap_succeeded_persisting",
        "action_id": action_id,
        "coordinate_name": coordinate_name,
        "tap_succeeded": True,
        "pending_expected_next_states": ["training_menu"],
    }
    events.append(event)
    session.save(session_path)
    event["phase"] = "tap_succeeded_pending_persisted"


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    indent = 2 if args.pretty else None
    transition_events: list[dict[str, object]] = []
    transition_session: RouteTransitionSession | None = None
    transition_session_path = (
        Path(args.transition_session_json)
        if args.transition_session_json
        else None
    )
    if not (args.live and args.execute):
        print(json.dumps(_dry_run_plan(args), ensure_ascii=False, indent=indent))
        return 0
    if args.confirm_token != CONFIRM_TOKEN:
        print(
            json.dumps(
                {
                    "is_valid": False,
                    "error": "confirm_token_mismatch",
                    "required_confirm_token": CONFIRM_TOKEN,
                },
                ensure_ascii=False,
                indent=indent,
            )
        )
        return 2

    frame_stream = None
    menu = None
    capture_transport_fallback = None
    try:
        from core.adb import ADB
        from core.native_capture_adb import native_instance_id

        state_context = json.loads(
            Path(args.state_context_json).read_text(encoding="utf-8-sig")
        )
        if not isinstance(state_context, dict):
            raise ValueError("state_context_root_not_object")
        scenario = state_context.get("scenario_state", {}).get("scenario", "grand_masters")
        if scenario not in {"grand_masters", "larc"}:
            raise ValueError(f"unsupported_training_layout:{scenario}")
        requested_transport = args.capture_transport
        if requested_transport == "auto":
            from core.cut_portable_runtime import generic_adb_capture
            args.capture_transport = (
                "mumu-ipc" if scenario == "larc" and native_instance_id(args.adb_port) is not None
                else "adb-png" if scenario=='larc' and generic_adb_capture()
                else "direct-png"
            )
        if args.capture_transport in {"raw-stream", "mumu-ipc", "adb-png"} and scenario != "larc":
            raise ValueError(f"{args.capture_transport}_requires_larc")
        if args.capture_transport == "mumu-ipc" and (
                args.adb_port not in {16384, 16416, 16448} or native_instance_id(args.adb_port) is None):
            raise ValueError("mumu_ipc_requires_mapped_device")
        if transition_session_path is not None:
            transition_session = RouteTransitionSession.load(
                transition_session_path,
                expected_run_session_id=args.run_session_id,
            )
        adb = ADB(port=args.adb_port) if args.adb_port is not None else ADB()
        if not adb.connect():
            raise RuntimeError("adb_connect_failed")
        screen_size = None
        if args.capture_transport == "mumu-ipc":
            from config.settings import ADB_PATH
            from core.nemu_ipc_capture import NemuIpcCapture

            mumu_root = Path(ADB_PATH).resolve().parents[3]
            try:
                frame_stream = NemuIpcCapture(mumu_root, instance_id=native_instance_id(args.adb_port)).start()
                initial_native_frame = frame_stream.read_image()
                screen_size = (int(initial_native_frame.shape[1]), int(initial_native_frame.shape[0]))
            except Exception as exc:
                if frame_stream is not None:
                    frame_stream.close()
                    frame_stream = None
                if requested_transport != "auto":
                    raise
                capture_transport_fallback = f"{type(exc).__name__}:{exc}"
                args.capture_transport = "direct-png"

        if args.capture_transport != "mumu-ipc":
            screen_size = tuple(adb.get_screen_size())
        if screen_size != (720, 1280):
            raise RuntimeError(f"unsupported_screen_size:{screen_size}")
        if args.capture_transport=='adb-png':frame_stream=_AdbPngFrames(adb)

        output_root = Path(args.output_root)
        has_published_capture = _io(output_root / "execution_manifest.json").is_file()
        source_images, prior_group = _refresh_sources(args, state_context)
        # A refresh retains the previous formal pages until capture succeeds;
        # ordinary native capture writes the one canonical group directly.
        raw_dir = (output_root / "rf" / uuid.uuid4().hex[:6] if args.refresh_tabs or has_published_capture else
                   output_root / "r" / args.actual_group_id
                   if _normalized_capture_size(scenario, args.capture_transport) == (720, 1280)
                   else output_root / "raw_720")
        _io(raw_dir).mkdir(parents=True, exist_ok=True)
        capture_work_root = raw_dir if has_published_capture else output_root
        menu = TrainingMenuCapture(_hooks, args, scenario, adb, transition_session, transition_session_path, transition_events)
        entry_source = menu.enter(capture_work_root, frame_stream)
        if args.capture_transport == "raw-stream":
            frame_stream = adb.open_raw_frame_stream()
        refreshed = menu.capture_tabs(capture_work_root, raw_dir, source_images, frame_stream, entry_source)

        capture_backend_details = ({'backend': args.capture_transport}
            if args.capture_transport in {'mumu-ipc', 'raw-stream'} else
            getattr(adb, 'capture_diagnostics', lambda: {'backend': args.capture_transport})())
        if frame_stream is not None:
            frame_stream.close()
            frame_stream = None
        report = build_live_capture_package(
            output_root=output_root,
            actual_group_id=args.actual_group_id,
            run_session_id=args.run_session_id,
            turn_index=args.turn_index,
            source_state_key=args.source_state_key,
            operator_id=args.operator_id,
            source_images=source_images,
            state_context=state_context,
            source_resolution=(720, 1280),
            normalized_resolution=_normalized_capture_size(scenario,args.capture_transport),
            prior_group=prior_group,
            refreshed_tabs=refreshed,
        )
        if capture_transport_fallback is not None:
            report["capture_transport_fallback"] = capture_transport_fallback
        report['capture_transport']=args.capture_transport
        report['capture_backend_details']=capture_backend_details
        report['capture_timings']=menu.timings
        if menu.warning_tabs:
            report['observation_warnings'] = {
                'failure_rate_region': sorted(menu.warning_tabs),
            }
        if menu is not None and menu.entry_precheck is not None:
            report["main_menu_entry_precheck"] = menu.entry_precheck
        if transition_session is not None:
            report["transition_session_path"] = str(transition_session_path.resolve())
            report["transition_events"] = transition_events
        print(json.dumps(report, ensure_ascii=False, indent=indent))
        return 0
    except Exception as exc:
        output_root = Path(args.output_root)
        print(
            json.dumps(
                {
                    "is_valid": False,
                    "errors": [f"{type(exc).__name__}: {exc}"],
                    **({"main_menu_entry_precheck": menu.entry_precheck} if menu is not None and menu.entry_precheck is not None else {}),
                    **({"page_handoff": menu.page_handoff} if menu is not None and menu.page_handoff is not None else {}),
                    **(
                        {
                            "transition_session_path": str(transition_session_path.resolve()),
                            "transition_events": transition_events,
                        }
                        if transition_session_path is not None
                        else {}
                    ),
                    "diagnostics": {
                        "output_root": str(output_root),
                        "screenshots": _diagnostic_screenshots(output_root),
                    },
                },
                ensure_ascii=False,
                indent=indent,
            )
        )
        return 2
    finally:
        if frame_stream is not None:
            frame_stream.close()


def _dry_run_plan(args: argparse.Namespace) -> dict[str, object]:
    return {
        "dry_run": True,
        "will_tap": False,
        "tap_scaled": True,
        "required_live_gate": {
            "live": True,
            "execute": True,
            "confirm_token": CONFIRM_TOKEN,
        },
        "expected_screen_size": [720, 1280],
        "start_screen": args.start_screen,
        "capture_transport": args.capture_transport,
        "tab_order": list(TRAINING_TYPES),
        "output_root": str(Path(args.output_root)),
        "transition_session_json": args.transition_session_json,
        "actual_group_id": args.actual_group_id,
        "run_session_id": args.run_session_id,
        "turn_index": args.turn_index,
    }


def _diagnostic_screenshots(output_root: Path) -> list[str]:
    from core.auto_trainer.pacer_storage import _io, _rglob
    if not _io(output_root).exists():
        return []
    return [
        str(path)
        for path in sorted(_rglob(output_root, "*.png"))
        if _io(path).is_file()
    ]


if __name__ == "__main__":
    raise SystemExit(main())
