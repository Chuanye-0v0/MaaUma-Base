from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.frame_io import io_path
from core.auto_trainer.route_handoff import is_route_handoff_result
from core.auto_trainer.safe_advance import (
    post_wait_navigation_reobserve,
    POST_WAIT_FREEZE_MAX_FRAME_DIFF,
    POST_WAIT_FREEZE_POLL_SECONDS,
    POST_WAIT_FREEZE_STABLE_FRAMES,
    POST_WAIT_FREEZE_TIMEOUT_SECONDS,
    SafeAdvanceExecutor,
    SpecialPageWaitBudget,
)
from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver
from core.auto_trainer.career_goal_ledger import CareerGoalLedgerStore
from core.auto_trainer.larc_adaptation import LarcAdaptationSession
from core.auto_trainer.skip_session import RunSkipSession
from core.auto_trainer.route_transition_session import RouteTransitionSession
from core.auto_trainer.safe_advance_transition import is_global_route_interrupt

from scripts.ug_parent_safe_advance_parts import setup as _setup, steps as _steps

_hooks = _ModuleHooks(globals())


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Safely advance non-training Uma pages until a stop condition."
    )
    parser.add_argument("--mode", choices=["dry-run", "live"], default="dry-run")
    parser.add_argument("--max-steps", type=int, default=1)
    parser.add_argument(
        "--special-page-wait-limit",
        type=int,
        default=2,
        help="Hard cap for consecutive waits on recognized special-page transitions (1-3).",
    )
    parser.add_argument("--screenshot-dir", required=True)
    parser.add_argument("--input-image")
    parser.add_argument("--adb-port", type=int)
    parser.add_argument("--native-capture", action=argparse.BooleanOptionalAction, default=None,
                        help="Use MuMu device-2 renderer frames for this invocation only.")
    parser.add_argument("--scenario", choices=["grand_masters", "larc"], default="grand_masters")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--confirm-token")
    parser.add_argument(
        "--expected-action-id",
        help="Fail closed unless the fresh-frame tap uses this exact coordinate_name.",
    )
    parser.add_argument(
        "--allow-unbound-goal-summary-continue",
        action="store_true",
        help="One-shot, exact-action exception for an unbound goal summary page.",
    )
    parser.add_argument(
        "--run-session-id",
        help="Run identity bound to the persisted whole-run skip state.",
    )
    parser.add_argument(
        "--skip-session-json",
        help="Persisted whole-run skip state; requires --run-session-id.",
    )
    parser.add_argument(
        "--transition-session-json",
        help="Persisted expected-next-state route session; requires --run-session-id.",
    )
    parser.add_argument(
        "--transition-resync",
        action="store_true",
        help="Explicitly allow global reclassification for the first frame only.",
    )
    parser.add_argument("--loading-wait-resume-report")
    parser.add_argument("--loading-wait-resume-report-sha256")
    parser.add_argument("--capture-observation-report")
    parser.add_argument("--capture-observation-report-sha256")
    parser.add_argument("--capture-observation-invocation")
    parser.add_argument("--capture-observation-invocation-sha256")
    parser.add_argument(
        "--route-bootstrap-state",
        choices=[
            "training-menu",
            "main-menu",
            "dialogue",
            "event-choice",
            "loading",
            "modal",
            "race-list",
            "scenario-select",
            "career-opening",
            "live-career",
            "live-career-opening",
        ],
        help="Trusted actual screen for the first constrained route frame.",
    )
    parser.add_argument(
        "--career-goal-observed-turn",
        type=int,
        help="Current run turn used to bind structured career-goal perception.",
    )
    parser.add_argument(
        "--career-goal-ledger-json",
        help="Run-bound append-only career goal ledger.",
    )
    parser.add_argument("--allow-team-formation-confirm", action="store_true")
    parser.add_argument("--allow-return-main-menu-from-training", action="store_true")
    parser.add_argument("--allow-larc-ss", action="store_true")
    parser.add_argument("--allow-larc-first-arc-skill-inspection", action="store_true")
    parser.add_argument("--allow-larc-final-arc-skill-inspection", action="store_true")
    parser.add_argument("--larc-first-exchange-session-json",
                        help="Opt in to the two observed L'Arc race essentials, including menu entry and return.")
    parser.add_argument("--larc-first-expedition-session-json",
                        help="Opt in to the four CN-verified level-two essentials before the first expedition.")
    for training_kind in ("guts", "stamina", "power"):
        parser.add_argument(f"--larc-{training_kind}-expedition-session-json")
    parser.add_argument("--larc-speed-expedition-session-json",
                        help="Opt in to one nutrition-management level-two to level-three speed upgrade.")
    parser.add_argument("--larc-french-three-session-json",
                        help="Opt in to one French-ability level-two to level-three upgrade for 200 points.")
    parser.add_argument("--larc-expedition-skill-pt-session-json",
                        help="Opt in to one overseas-expedition level-one to level-three skill-point upgrade.")
    parser.add_argument("--larc-willpower-three-session-json",
                        help="Opt in to one willpower level-one to level-three upgrade.")
    parser.add_argument("--larc-courage-three-session-json",
                        help="Opt in to one courage level-two to level-three upgrade for 300 points.")
    parser.add_argument("--larc-first-overseas-race-session-json",
                        help="Opt in to the five verified level-two essentials for the first overseas race.")
    parser.add_argument("--larc-foy-prelude-session-json")
    parser.add_argument("--larc-first-arc-session-json",
                        help="Opt in to the eight observed level-two essentials for the first Arc race.")
    parser.add_argument("--larc-final-arc-session-json",
                        help="Opt in to the nine observed level-two essentials including the final Arc curse clearance.")
    parser.add_argument("--larc-champion-dream-two-session-json",
                        help="Opt in to the final Arc champion-dream level-one to level-two upgrade for 150 points.")
    parser.add_argument("--larc-bundle-session-json", help="Execute a saved multi-upgrade L'Arc plan in one visit.")
    parser.add_argument("--larc-inspect-adaptation-session-json",
                        help="Inspect unlocked aptitude details and return; never select an upgrade level.")
    parser.add_argument("--allow-enter-training-from-global-home", action="store_true")
    parser.add_argument("--allow-startup-promo-skip", action="store_true")
    parser.add_argument(
        "--allow-career-end-finish-after-skill-handoff",
        action="store_true",
    )
    parser.add_argument("--expected-career-end-skill-points", type=int)
    parser.add_argument("--expected-unused-skill-points", type=int)
    parser.add_argument("--allow-finish-training-with-unused-skill-points", action="store_true",
                        help="Finish after the skill owner returned; do not require a second exact Pt OCR.")
    parser.add_argument(
        "--visible-text",
        help="Optional OCR/manual visible text used as a secondary safety and screen-state hint.",
    )
    parser.add_argument("--wait-seconds", type=float, default=0.8)
    parser.add_argument("--settle-seconds", type=float, default=0.3)
    parser.add_argument(
        "--post-wait-freezes",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="Wait for post-tap frames to stabilize before the next safe-advance step.",
    )
    parser.add_argument(
        "--post-wait-freeze-poll-seconds",
        type=float,
        default=POST_WAIT_FREEZE_POLL_SECONDS,
    )
    parser.add_argument(
        "--post-wait-freeze-timeout-seconds",
        type=float,
        default=POST_WAIT_FREEZE_TIMEOUT_SECONDS,
    )
    parser.add_argument(
        "--post-wait-freeze-stable-frames",
        type=int,
        default=POST_WAIT_FREEZE_STABLE_FRAMES,
    )
    parser.add_argument(
        "--post-wait-freeze-max-frame-diff",
        type=float,
        default=POST_WAIT_FREEZE_MAX_FRAME_DIFF,
    )
    parser.add_argument("--pretty", action="store_true")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    indent = 2 if args.pretty else None
    try:
        report, code = run(args)
    except Exception as exc:
        return _print(
            {"is_valid": False, "status": "error", "error": f"{type(exc).__name__}: {exc}"},
            indent=indent,
            code=2,
        )
    return _print(report, indent=indent, code=code)


def run(
    args: argparse.Namespace,
    *,
    control_driver: CooperativeRunnerDriver | None = None,
    larc_member_roster: Any | None = None,
    larc_member_roster_path: str | Path | None = None,
    larc_observed_turn: int | None = None,
    larc_supporter_goal: dict[str, Any] | None = None,
    larc_ss_preview_only: bool = False,
    larc_ss_preview_decider: Any | None = None,
) -> tuple[dict[str, Any], int]:
    loading_resume, capture_resume = _setup.validate_request(_hooks, args)
    screenshot_dir = Path(args.screenshot_dir)
    adaptation_session = _setup.load_adaptation(_hooks, args)
    executor = SafeAdvanceExecutor(adb_factory=(lambda: args._capture_adb) if getattr(args, "_capture_adb", None) is not None else _adb_factory(
        args.adb_port, native_capture=args.native_capture),
        **({"safety_analyzer": args._safety_analyzer} if getattr(args, "_safety_analyzer", None) is not None else {}))
    special_page_wait_budget = SpecialPageWaitBudget(
        limit=args.special_page_wait_limit,
    )
    skip_session_path = Path(args.skip_session_json) if args.skip_session_json else None
    skip_session = None
    if skip_session_path is not None:
        skip_session = (
            RunSkipSession.load(
                skip_session_path,
                expected_run_session_id=args.run_session_id,
            )
            if io_path(skip_session_path).exists()
            else RunSkipSession.new(args.run_session_id)
        )
    transition_session_path = (
        Path(args.transition_session_json)
        if args.transition_session_json
        else None
    )
    transition_session = None
    if transition_session_path is not None:
        transition_session = (
            RouteTransitionSession.load(
                transition_session_path,
                expected_run_session_id=args.run_session_id,
            )
            if io_path(transition_session_path).exists()
            else RouteTransitionSession.new(args.run_session_id)
        )
    step_reports: list[dict[str, Any]] = []
    performed = 0
    stop_reason = "max_steps_reached"
    last_tap_signature: tuple[Any, ...] | None = None
    repeated_tap_count = 0
    adb_tap_reobserve_count = 0
    recent_reasons: list[str] = []
    # The immediately preceding observer may hand off one native home frame.
    # Consume it once; subsequent steps and post-tap captures must stay fresh.
    initial_frame = vars(args).pop("_initial_frame", None)

    training = dict(
        larc_ss_preview_only=larc_ss_preview_only, larc_ss_preview_decider=larc_ss_preview_decider,
        larc_supporter_goal=larc_supporter_goal, larc_adaptation_session=adaptation_session,
        larc_member_roster=larc_member_roster, larc_member_roster_path=larc_member_roster_path,
        larc_observed_turn=larc_observed_turn)
    for step in range(1, args.max_steps + 1):
        screenshot_path, result = _steps.execute_step(
            _hooks, args, step, executor, screenshot_dir, initial_frame, training=training,
            skip_session=skip_session, transition_session=transition_session,
            transition_session_path=transition_session_path, loading_resume=loading_resume, capture_resume=capture_resume,
            special_page_wait_budget=special_page_wait_budget, control_driver=control_driver)
        _steps.persist_sessions(_hooks, args, result, adaptation_session, skip_session, skip_session_path,
                                transition_session, transition_session_path, loading_resume, capture_resume)
        step_reports.append(
            {"step": step, "screenshot_path": str(screenshot_path), "result": result}
        )
        if result.get("performed"):
            performed += 1
            if result.get("reason") in {"career_complete", "terminal_confirmation_unknown"}:
                stop_reason = str(result["reason"])
                break
            decision = result.get("decision")
            if isinstance(decision, dict) and is_global_route_interrupt(decision):
                stop_reason = "global_route_interrupt_performed"
                break
            reason = _result_reason(result)
            signature = _tap_signature(result)
            if signature is not None and signature == last_tap_signature:
                repeated_tap_count += 1
            else:
                last_tap_signature = signature
                repeated_tap_count = 1 if signature is not None else 0
            recent_reasons.append(reason)
            if _unexpected_game_home_after_setup(recent_reasons):
                stop_reason = "unexpected_game_home_after_setup"
                break
            if repeated_tap_count >= 3:
                stop_reason = "route_stalled"
                break
            continue
        if result.get("tap_performed"):
            performed += 1
        if post_wait_navigation_reobserve(result):
            # Navigation was submitted, but no page/result completion is claimed.
            # Re-enter the normal reader with a new frame; never replay a stored tap.
            result['read_only_recovery']='fresh_observation_after_navigation'
            continue
        if (
            result.get("reason") == "post_wait_freeze_insufficient_budget"
            and result.get("tap_performed")
        ):
            # The tap was already executed; only the post-tap freeze
            # verification budget was exhausted on a slow emulator.  Treat the
            # step as performed and let the next step re-capture/re-plan.
            continue
        if (
            result.get("reason") == "skip_session_regression_probe"
            and not result.get("tap_performed")
            and isinstance(result.get("decision"), dict)
            and result["decision"].get("action") == "wait"
        ):
            continue
        if (
            args.mode == "live"
            and not (loading_resume or capture_resume)
            and adb_tap_reobserve_count < 1
            and _safe_adb_tap_reobserve(result, adaptation_session)
        ):
            adb_tap_reobserve_count += 1
            result["read_only_recovery"] = "fresh_observation_after_adb_tap_failure"
            continue
        stop_reason = str(result.get("reason", "stopped"))
        break
    else:
        stop_reason = "max_steps_reached"

    report = {
            "is_valid": True,
            "status": ("completed" if stop_reason == "max_steps_reached" else
                       "handoff" if step_reports and is_route_handoff_result(step_reports[-1]["result"])
                       else "stopped"),
            "performed_steps": performed,
            "requested_steps": args.max_steps,
            "stop_reason": stop_reason,
            "step_reports": step_reports,
    }
    if skip_session is not None:
        report["skip_session"] = skip_session.to_dict()
        report["skip_session_path"] = str(skip_session_path)
    if transition_session is not None:
        preview = (
            step_reports[-1]["result"].get("route_transition")
            if args.mode == "dry-run" and step_reports
            else None
        )
        report["route_transition"] = preview or transition_session.to_dict()
        report["transition_session_path"] = str(transition_session_path)
    if stop_reason == "ready_main_menu" and step_reports:
        source_path = Path(step_reports[-1]["screenshot_path"])
        if io_path(source_path).is_file():
            report["source_screenshot_path"] = str(source_path)
        else:
            report["is_valid"] = False
            report["status"] = "stopped"
            report["stop_reason"] = "ready_main_menu_source_missing"
            return (report, 2)
    if stop_reason.startswith(("loading_wait_resume_persistence:", "capture_observation_handoff_persistence:")):
        report["is_valid"] = False
        return (report, 2)
    return (report, 0)


def _visible_text_for_step(
    visible_text: str | None,
    *,
    mode: str,
    input_image: bool,
) -> str | None:
    if mode == "dry-run" and input_image:
        return visible_text
    return None


def _adb_factory(adb_port: int | None, *, native_capture: bool | None = None):
    from core.native_capture_adb import native_instance_id
    cached = None
    def create_adb():
        nonlocal cached
        if native_capture is True or (native_capture is None and native_instance_id(adb_port) is not None):
            from core.native_capture_adb import NativeCaptureADB

            if cached is None:
                cached = NativeCaptureADB(port=adb_port)
            return cached
        from core.adb import ADB

        return ADB(port=adb_port) if adb_port is not None else ADB()

    return create_adb


SETUP_REASONS = {
    "scenario_select_continue",
    "trainee_select_continue",
    "inheritance_select_continue",
    "support_deck_select_friend",
    "support_deck_start_training",
    "friend_support_select_first",
}
REPEAT_STALL_EXEMPT_REASONS = {
    "advance_dialogue",
    "skip_bottom_dialogue",
    "enable_bottom_skip_toggle",
    "story_fast_forward",
    "skip_race_story_scene",
}
_NON_REOBSERVABLE_SPEND_OR_TERMINAL_TAPS = {
    "safe_advance.larc_adaptation_upgrade",
    "safe_advance.larc_ss_confirm",
    "safe_advance.finish_training",
    "safe_advance.career_end_finish",
}


def _safe_adb_tap_reobserve(
    result: dict[str, Any],
    adaptation_session: Any | None = None,
) -> bool:
    """Allow one fresh-screen re-observation after a non-spending ADB tap failure."""
    if (
        result.get("performed") is not False
        or result.get("tap_performed")
        or result.get("reason") != "adb_tap_failed"
    ):
        return False
    if adaptation_session is not None and getattr(adaptation_session, "stage", None) == "submission_pending":
        return False
    decision = result.get("decision")
    if not isinstance(decision, dict) or decision.get("action") != "tap":
        return False
    tap = decision.get("tap")
    if not isinstance(tap, dict):
        return False
    coord = str(tap.get("coordinate_name") or "")
    return bool(coord) and coord not in _NON_REOBSERVABLE_SPEND_OR_TERMINAL_TAPS


def _result_reason(result: dict[str, Any]) -> str:
    decision = result.get("decision")
    if isinstance(decision, dict) and decision.get("reason"):
        return str(decision["reason"])
    return str(result.get("reason", "unknown"))


def _tap_signature(result: dict[str, Any]) -> tuple[Any, ...] | None:
    decision = result.get("decision")
    if not isinstance(decision, dict) or decision.get("action") != "tap":
        return None
    if str(decision.get("reason", "")) in REPEAT_STALL_EXEMPT_REASONS:
        return None
    tap = decision.get("tap") if isinstance(decision.get("tap"), dict) else {}
    explanation_text = None
    if decision.get("reason") == "larc_explanation_continue":
        evidence = decision.get("evidence", {})
        if evidence.get("larc_explanation", {}).get("kind") == "scenario_explanation":
            # Different tutorial pages share one continue button; preserve the
            # same-page stall limit without treating real page turns as stalls.
            explanation_text = evidence.get("screen_text", {}).get("normalized_text")
    return (
        decision.get("reason"),
        tap.get("coordinate_name"),
        tap.get("x"),
        tap.get("y"),
        tap.get("scaled"),
        explanation_text,
    )


def _unexpected_game_home_after_setup(recent_reasons: list[str]) -> bool:
    if not recent_reasons or recent_reasons[-1] != "enter_training_from_home":
        return False
    return any(reason in SETUP_REASONS for reason in recent_reasons[:-1])


def _print(data: dict[str, Any], *, indent: int | None, code: int) -> int:
    print(json.dumps(data, ensure_ascii=True, indent=indent))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
