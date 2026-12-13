"""Execute rest, confirm an open rest dialog and handle low vitality."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from core.auto_trainer.dashboard_runner import CooperativeRunnerDriver, FreshFrameEvidence


def execute_rest(
    hooks,
    self,
    *,
    mode: str,
    execute_training_confirm: bool,
    confirm_token: str | None,
    max_turns: int | None,
    settle_seconds: float = 0.7,
    safety_screenshot_dir: str | Path | None = None,
    control_driver: CooperativeRunnerDriver | None = None,
    structured_action_guard: Any | None = None,
    recovery_kind: str = "rest",
) -> dict[str, Any]:
    if recovery_kind not in {"rest","outing"} or (recovery_kind=="outing" and self.scenario!='larc'):
        return {'performed':False,'reason':'ordinary_recovery_kind_unverified','tap_plan':[]}
    tap_plan = self._rest_tap_plan() if recovery_kind=="rest" else self._rest_tap_plan("outing")
    ok, reason = hooks.validate_training_execution_gate(
        mode=mode,
        execute_training_confirm=execute_training_confirm,
        confirm_token=confirm_token,
        max_turns=max_turns,
    )
    if not ok:
        return {
            "performed": False,
            "target": None,
            "reason": reason,
            "tap_plan": tap_plan,
        }
    if mode == "dry-run":
        return {
            "performed": False,
            "target": None,
            "reason": "dry_run",
            "tap_plan": tap_plan,
        }

    adb = self.adb_factory()
    if not adb.connect():
        return {
            "performed": False,
            "target": None,
            "reason": "adb_connect_failed",
            "tap_plan": tap_plan,
        }
    screen_size = self._resolve_screen_size(adb)
    if screen_size not in hooks.SUPPORTED_EXECUTION_SCREEN_SIZES:
        return {
            "performed": False,
            "target": None,
            "reason": f"unsupported_screen_size:{screen_size}",
            "tap_plan": tap_plan,
            **self._execution_context(screen_size),
        }
    tap_plan = self._tap_plan_with_device_points(tap_plan, screen_size)

    safety_checks: list[dict[str, Any]] = []
    fresh_frames: list[FreshFrameEvidence] = []
    precheck_path = self._capture_safety_frame(
        adb,
        "precheck",
        "rest",
        safety_screenshot_dir=safety_screenshot_dir,
    )
    precheck = self.execution_verifier.precheck(precheck_path)
    safety_checks.append(self._verification_record("precheck", precheck, precheck_path))
    if not getattr(precheck, "accepted", False):
        return {
            "performed": False,
            "target": None,
            "reason": f"precheck_rejected:{getattr(precheck, 'reason', 'unknown')}",
            **hooks.precheck_page_handoff(precheck, precheck_path),
            "tap_plan": tap_plan,
            "safety_checks": safety_checks,
            **self._execution_context(screen_size),
        }

    back_tap = tap_plan[0]
    outcome = self._perform_controlled_tap(
        adb=adb,
        tap=back_tap,
        target="rest",
        control_driver=control_driver,
        safety_screenshot_dir=safety_screenshot_dir,
        settle_seconds=settle_seconds,
    )
    if outcome is not None and outcome.get("continue") is not True:
        return self._tap_outcome_result(
            outcome,
            target=None,
            tap_plan=tap_plan,
            fresh_frames=fresh_frames,
            safety_checks=safety_checks,
            **self._execution_context(screen_size),
        )
    self._append_fresh_frame(fresh_frames, outcome)

    main_menu_path = self._capture_safety_frame(
        adb,
        "main_menu",
        "rest",
        safety_screenshot_dir=safety_screenshot_dir,
    )
    main_menu_check = self._main_menu_verification_record(main_menu_path)
    safety_checks.append(main_menu_check)
    if not main_menu_check["accepted"]:
        return {
            "performed": False,
            "target": None,
            "reason": "main_menu_verification_rejected",
            **hooks.main_menu_page_handoff(main_menu_path),
            "tap_plan": tap_plan,
            "safety_checks": safety_checks,
            **self._fresh_frames_report(fresh_frames),
            **self._execution_context(screen_size),
        }

    if recovery_kind=='outing':
        import cv2
        from core.larc_outing_reader import MeiOutingReader
        home=MeiOutingReader().read(cv2.imread(str(main_menu_path)))
        point=home.get('open')
        if home.get('status')!='accepted' or home.get('screen')!='main_menu' or not point:
            return {'performed':False,'reason':'normal_outing_button_unverified','tap_plan':tap_plan,
                    'safety_checks':safety_checks,**self._execution_context(screen_size)}
        tap_plan.extend(self._tap_plan_with_device_points([{'coordinate_name':'main_menu.outing',
            'x':point[0],'y':point[1],'scaled':False}],screen_size))
    rest_tap = tap_plan[1]
    outcome = self._perform_controlled_tap(
        adb=adb,
        tap=rest_tap,
        target="rest",
        control_driver=control_driver,
        safety_screenshot_dir=safety_screenshot_dir,
        settle_seconds=settle_seconds,
        structured_action_guard=structured_action_guard,
    )
    if outcome is not None and outcome.get("continue") is not True:
        return self._tap_outcome_result(
            outcome,
            target=None,
            tap_plan=tap_plan,
            fresh_frames=fresh_frames,
            safety_checks=safety_checks,
            **self._execution_context(screen_size),
        )
    self._append_fresh_frame(fresh_frames, outcome)
    self._append_structured_action_safety(safety_checks, outcome)

    return self._confirm_open_rest(
        adb=adb, screen_size=screen_size, tap_plan=tap_plan,
        safety_checks=safety_checks, fresh_frames=fresh_frames,
        control_driver=control_driver, safety_screenshot_dir=safety_screenshot_dir,
        settle_seconds=settle_seconds,
        opening_source=main_menu_path,
        recovery_kind=recovery_kind,
        expected_confirmation_pair=("confirm_normal_outing","safe_advance.normal_outing_confirm") if recovery_kind=="outing" else None,
    )


def _confirm_open_rest(
    hooks,
    self, *, adb: Any, screen_size: tuple[int, int],
    tap_plan: list[dict[str, Any]], safety_checks: list[dict[str, Any]],
    fresh_frames: list[FreshFrameEvidence],
    control_driver: CooperativeRunnerDriver | None,
    safety_screenshot_dir: str | Path | None, settle_seconds: float,
    expected_confirmation_pair: tuple[str, str] | None = None,
    opening_source: Path | None = None,
    _read_attempt: int = 0,
    recovery_kind: str = "rest",
) -> dict[str, Any]:
    """Confirm the rest modal after its caller has verified the opening stage."""
    confirm_path = self._capture_safety_frame(
        adb,
        "confirm_modal" if not _read_attempt else f"confirm_modal_retry{_read_attempt}",
        "rest",
        safety_screenshot_dir=safety_screenshot_dir,
    )
    packet = self.frame_safety_analyzer.analyze(confirm_path)
    frame_safety = packet.to_dict()
    confirm_sha256 = hooks.hashlib.sha256(confirm_path.read_bytes()).hexdigest()
    if packet.source_image_sha256 != confirm_sha256:
        return {
            "performed": False,
            "target": None,
            "reason": "frame_sha_mismatch",
            "tap_plan": tap_plan,
            "safety_checks": safety_checks,
            "frame_safety": frame_safety,
            **self._fresh_frames_report(fresh_frames),
            **self._execution_context(screen_size),
        }
    try:
        if recovery_kind=='outing':
            import cv2
            from core.larc_outing_reader import MeiOutingReader
            observed=MeiOutingReader().read(cv2.imread(str(confirm_path)))
            point=observed.get('confirm')
            decision=({'action':'tap','reason':'confirm_normal_outing',
                'tap':{'coordinate_name':'safe_advance.normal_outing_confirm',
                       'x':point[0],'y':point[1],'scaled':False}}
                if observed.get('screen')=='mei_outing_confirm' and observed.get('status')=='accepted' and point else None)
        else:
            decision = self.rest_confirm_planner(
                confirm_path,
                visible_text=packet.visible_text,
            )
    except Exception:
        decision = None
    tap = decision.get("tap") if isinstance(decision, dict) else None
    confirmation_pairs=({('confirm_normal_outing','safe_advance.normal_outing_confirm')}
        if recovery_kind=='outing' else {('confirm_rest','safe_advance.rest_confirm'),
            ('confirm_rest_outing','safe_advance.rest_outing_confirm')})
    confirm_verified = (
        isinstance(decision, dict)
        and decision.get("action") == "tap"
        and isinstance(tap, dict)
        and (decision.get("reason"), tap.get("coordinate_name")) in confirmation_pairs
        and (expected_confirmation_pair is None
             or (decision.get("reason"), tap.get("coordinate_name")) == expected_confirmation_pair)
    )
    safety_checks.append(
        {
            "label": "rest_confirm",
            "accepted": confirm_verified,
            "reason": (
                "rest_confirm_verified"
                if confirm_verified
                else "rest_confirm_modal_unverified"
            ),
            "image_path": str(confirm_path),
            "decision": decision,
        }
    )
    if not confirm_verified:
        if self.scenario == 'larc' and opening_source is not None:
            from core.auto_trainer.optional_confirmation import direct_action_started
            started = None
            if recovery_kind == 'outing':
                started = direct_action_started(confirm_path, before_path=opening_source)
            elif not frame_safety.get('dangerous') and not frame_safety.get('resource_terms'):
                started = direct_action_started(
                    confirm_path, before_path=opening_source,
                    rest_decision=decision if expected_confirmation_pair is None else None,
                )
            if started is not None:
                if started.get('overseas_rest'):
                    safety_checks[-1].update(accepted=True, reason='overseas_rest_dialogue')
                return {
                    'performed':True, 'target':'normal' if recovery_kind=='outing' else None,
                    'reason':'executed_normal_outing' if recovery_kind=='outing' else 'executed_rest_confirmed',
                    'confirmation_mode':'disabled', 'direct_start_observation':started,
                    'tap_plan':tap_plan, 'safety_checks':safety_checks, 'frame_safety':frame_safety,
                    'route_action_receipt_source':{
                        'action_id':recovery_kind+'.execute', 'action_state':'main_menu',
                        'coordinate_name':'main_menu.'+recovery_kind,
                        'source_path':str(hooks.Path(opening_source).resolve()),
                        'source_sha256':hooks.hashlib.sha256(hooks.Path(opening_source).read_bytes()).hexdigest()},
                    **self._fresh_frames_report(fresh_frames), **self._execution_context(screen_size)}
            if _read_attempt < 2:
                self.sleep_fn(.15)
                return self._confirm_open_rest(adb=adb,screen_size=screen_size,tap_plan=tap_plan,
                    safety_checks=safety_checks,fresh_frames=fresh_frames,control_driver=control_driver,
                    safety_screenshot_dir=safety_screenshot_dir,settle_seconds=settle_seconds,
                    expected_confirmation_pair=expected_confirmation_pair,opening_source=opening_source,
                    _read_attempt=_read_attempt+1,recovery_kind=recovery_kind)
        return {
            "performed": False,
            "target": None,
            "reason": "rest_confirm_modal_unverified",
            "tap_plan": tap_plan,
            "safety_checks": safety_checks,
            "frame_safety": frame_safety,
            **self._fresh_frames_report(fresh_frames),
            **self._execution_context(screen_size),
        }

    verdict = self.action_safety_gate.evaluate(packet, decision)
    action_safety = verdict.to_dict()
    if not verdict.allowed:
        return {
            "performed": False,
            "target": None,
            "reason": verdict.reason,
            "tap_plan": tap_plan,
            "safety_checks": safety_checks,
            "frame_safety": frame_safety,
            "action_safety": action_safety,
            "decision": decision,
            **self._fresh_frames_report(fresh_frames),
            **self._execution_context(screen_size),
        }

    annotated_confirm_tap = self._tap_plan_with_device_points([tap], screen_size)[0]
    tap_plan.append(annotated_confirm_tap)
    outcome = self._perform_controlled_tap(
        adb=adb,
        tap={
            **annotated_confirm_tap,
            "x": annotated_confirm_tap["device_x"],
            "y": annotated_confirm_tap["device_y"],
            "scaled": False,
        },
        target="rest",
        control_driver=control_driver,
        safety_screenshot_dir=safety_screenshot_dir,
        settle_seconds=settle_seconds,
    )
    if outcome is not None and outcome.get("continue") is not True:
        return self._tap_outcome_result(
            outcome,
            target=None,
            tap_plan=tap_plan,
            fresh_frames=fresh_frames,
            safety_checks=safety_checks,
            frame_safety=frame_safety,
            action_safety=action_safety,
            decision=decision,
            **self._execution_context(screen_size),
        )
    self._append_fresh_frame(fresh_frames, outcome)
    return {
        "performed": True,
        "target": "normal" if recovery_kind=="outing" else None,
        "reason": "executed_normal_outing" if recovery_kind=="outing" else "executed_rest_confirmed",
        "tap_plan": tap_plan,
        "safety_checks": safety_checks,
        "frame_safety": frame_safety,
        "action_safety": action_safety,
        "decision": decision,
        "route_action_receipt_source": {
            "action_id": tap["coordinate_name"],
            "action_state": "modal",
            "coordinate_name": tap["coordinate_name"],
            "source_path": str(confirm_path.resolve()),
            "source_sha256": confirm_sha256,
        },
        **self._fresh_frames_report(fresh_frames),
        **self._execution_context(screen_size),
    }


def execute_low_vitality_rest_from_main_menu(
    hooks,
    self,
    *,
    mode: str,
    execute_training_confirm: bool,
    confirm_token: str | None,
    max_turns: int | None,
    vitality_threshold: float = 35.0,
    capture_preflight: bool = False,
    settle_seconds: float = 0.7,
    safety_screenshot_dir: str | Path | None = None,
    control_driver: CooperativeRunnerDriver | None = None,
) -> dict[str, Any]:
    """Atomically rest from a freshly verified low-vitality main menu.

    This path deliberately has no training-menu back tap.  The main-menu
    analyzer, resource-text packet, action verdict, and executed tap are all
    derived from the same freshly captured frame.
    """

    rest_x, rest_y = self.coordinates.point("main_menu", "rest")
    tap_plan = [
        {
            "coordinate_name": "main_menu.rest",
            "x": rest_x,
            "y": rest_y,
            "scaled": True,
        }
    ]
    ok, reason = hooks.validate_training_execution_gate(
        mode=mode,
        execute_training_confirm=execute_training_confirm,
        confirm_token=confirm_token,
        max_turns=max_turns,
    )
    if not ok:
        return {
            "performed": False,
            "target": None,
            "reason": reason,
            "tap_plan": tap_plan,
        }
    if mode == "dry-run" and not capture_preflight:
        return {
            "performed": False,
            "target": None,
            "reason": "dry_run",
            "tap_plan": tap_plan,
        }

    adb = self.adb_factory()
    if not adb.connect():
        return {
            "performed": False,
            "target": None,
            "reason": "adb_connect_failed",
            "tap_plan": tap_plan,
        }
    screen_size = self._resolve_screen_size(adb)
    if screen_size not in hooks.SUPPORTED_EXECUTION_SCREEN_SIZES:
        return {
            "performed": False,
            "target": None,
            "reason": f"unsupported_screen_size:{screen_size}",
            "tap_plan": tap_plan,
            **self._execution_context(screen_size),
        }
    tap_plan = self._tap_plan_with_device_points(tap_plan, screen_size)

    frame_path = self._capture_safety_frame(
        adb,
        "main_menu_precheck",
        "low_vitality_rest",
        safety_screenshot_dir=safety_screenshot_dir,
    )
    main_menu_check = self._main_menu_verification_record(frame_path)
    if not main_menu_check["accepted"]:
        return {
            "performed": False,
            "target": None,
            "reason": "main_menu_verification_rejected",
            **hooks.main_menu_page_handoff(frame_path, navigation_attempted=False),
            "tap_plan": tap_plan,
            "safety_checks": [main_menu_check],
            **self._execution_context(screen_size),
        }

    vitality_percent = self._main_menu_vitality_percent(
        main_menu_check.get("evidence")
    )
    if vitality_percent is None or vitality_percent >= float(vitality_threshold):
        return {
            "performed": False,
            "target": None,
            "reason": "low_vitality_policy_not_satisfied",
            "tap_plan": tap_plan,
            "safety_checks": [main_menu_check],
            "policy_evidence": {
                "vitality_percent": vitality_percent,
                "threshold": float(vitality_threshold),
            },
            **self._execution_context(screen_size),
        }

    packet = self.frame_safety_analyzer.analyze(frame_path)
    frame_safety = packet.to_dict()
    actual_sha256 = hooks.hashlib.sha256(frame_path.read_bytes()).hexdigest()
    if packet.source_image_sha256 != actual_sha256:
        return {
            "performed": False,
            "target": None,
            "reason": "frame_sha_mismatch",
            "tap_plan": tap_plan,
            "safety_checks": [main_menu_check],
            "frame_safety": frame_safety,
            **self._execution_context(screen_size),
        }
    if packet.text_status != "ok":
        return {
            "performed": False,
            "target": None,
            "reason": "frame_text_untrusted",
            "tap_plan": tap_plan,
            "safety_checks": [main_menu_check],
            "frame_safety": frame_safety,
            **self._execution_context(screen_size),
        }

    decision = {
        "action": "tap",
        "reason": "low_vitality_rest",
        "tap": tap_plan[0],
        "evidence": {
            "vitality_percent": vitality_percent,
            "threshold": float(vitality_threshold),
            "source_image_sha256": actual_sha256,
        },
    }
    verdict = self.action_safety_gate.evaluate(packet, decision)
    action_safety = verdict.to_dict()
    if not verdict.allowed:
        return {
            "performed": False,
            "target": None,
            "reason": verdict.reason,
            "tap_plan": tap_plan,
            "safety_checks": [main_menu_check],
            "frame_safety": frame_safety,
            "action_safety": action_safety,
            "decision": decision,
            **self._execution_context(screen_size),
        }

    if mode == "dry-run":
        return {
            "performed": False,
            "target": None,
            "reason": "preflight_ready",
            "tap_plan": tap_plan,
            "safety_checks": [main_menu_check],
            "frame_safety": frame_safety,
            "action_safety": action_safety,
            "decision": decision,
            **self._execution_context(screen_size),
        }

    tap = tap_plan[0]
    outcome = self._perform_controlled_tap(
        adb=adb,
        tap=tap,
        target="low_vitality_rest",
        control_driver=control_driver,
        safety_screenshot_dir=safety_screenshot_dir,
        settle_seconds=settle_seconds,
    )
    if outcome is not None and outcome.get("continue") is not True:
        return self._tap_outcome_result(
            outcome,
            target=None,
            tap_plan=tap_plan,
            fresh_frames=[],
            safety_checks=[main_menu_check],
            frame_safety=frame_safety,
            action_safety=action_safety,
            decision=decision,
            **self._execution_context(screen_size),
        )
    fresh_frames: list[FreshFrameEvidence] = []
    self._append_fresh_frame(fresh_frames, outcome)
    return {
        "performed": True,
        "target": None,
        "reason": "executed_low_vitality_rest",
        "tap_plan": tap_plan,
        "safety_checks": [main_menu_check],
        "frame_safety": frame_safety,
        "action_safety": action_safety,
        "decision": decision,
        **self._fresh_frames_report(fresh_frames),
        **self._execution_context(screen_size),
    }
