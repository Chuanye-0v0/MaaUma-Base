"""Race safety verdicts and count-reserved and WBC scope checks."""
from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from .executor import RaceRoutePolicy, RaceRouteSession


def _run_stage_safety_and_scope_checks(hooks, self, _ctx: SimpleNamespace) -> dict[str, Any] | None:
    mode = _ctx.mode
    execute = _ctx.execute
    session = _ctx.session
    screenshot_path = _ctx.screenshot_path
    timings = _ctx.timings
    adb = _ctx.adb
    base_policy = _ctx.base_policy
    packet = _ctx.packet
    effective_policy = _ctx.effective_policy
    decision = _ctx.decision
    if (
        mode == "live"
        and decision.get("reason") == "race_result_continue"
        and packet.text_status != "ok"
    ):
        for refresh_index in range(1, hooks.RESULT_TRANSITION_RECAPTURE_LIMIT + 1):
            self.sleep_fn(hooks.RESULT_TRANSITION_RECAPTURE_DELAY_SECONDS)
            refresh_path = screenshot_path.with_name(
                f"{screenshot_path.stem}.result_refresh_{refresh_index:03d}"
                f"{screenshot_path.suffix or '.png'}"
            )
            try:
                adb.screenshot(str(refresh_path))
                refreshed_packet = self.safety_analyzer.analyze(refresh_path)
            except Exception:
                continue
            if refreshed_packet.text_status != "ok" or refreshed_packet.errors:
                continue
            screenshot_path = refresh_path
            packet = refreshed_packet
            effective_policy = hooks.replace(effective_policy, visible_text=packet.visible_text)
            decision = self.planner.plan(
                screenshot_path,
                policy=effective_policy,
                session=session,
            )
            break
    if session is not None and hooks.larc_exchange_entry_released(decision):
        # No input is needed to know that the recognized preview/scene/home
        # is past this confirmation. Do not retain stale ownership on wait.
        session.pending_larc_exchange = None
    if decision.get('reason') == 'cancel_clock_retry':
        from core.auto_trainer.race_clock_retry import authorized_decline
        current_frame = hooks.cv2.imread(str(screenshot_path))
        decline_policy = effective_policy
        if effective_policy.clock_retry_remaining is None and not effective_policy.allow_clock_retry:
            # A missing legacy budget cannot authorize spending. It also
            # must not prevent closing this verified existing retry page.
            decline_policy = hooks.replace(effective_policy, clock_retry_remaining=0)
        if not authorized_decline(decline_policy, decision, packet.visible_text, current_frame):
            return {'performed':False,'reason':'clock_retry_cancel_unverified','decision':decision}
        safety_verdict = self.safety_gate.evaluate(packet, decision)
    elif decision.get('reason')=='open_lost_race_retry':
        from core.auto_trainer.race_clock_retry import ENTRY_ACTION_ID, authorized_entry
        try:
            current_frame = hooks.cv2.imdecode(hooks.np.frombuffer(screenshot_path.read_bytes(), dtype=hooks.np.uint8), hooks.cv2.IMREAD_COLOR)
        except (OSError, hooks.cv2.error):
            current_frame = None
        if not authorized_entry(effective_policy,session,decision,packet.visible_text,
                image=current_frame):
            return {'performed':False,'reason':'clock_retry_entry_not_authorized','decision':decision}
        safety_verdict=self.safety_gate.evaluate(packet,decision,authorized_resource_action=ENTRY_ACTION_ID)
    elif decision.get("reason") == "retry_lost_race":
        from core.auto_trainer.race_clock_retry import ACTION_ID, authorized_retry
        if not authorized_retry(effective_policy, session, decision, packet.visible_text):
            return {"performed": False, "reason": "clock_retry_not_authorized", "decision": decision}
        safety_verdict = self.safety_gate.evaluate(packet, decision, authorized_resource_action=ACTION_ID)
    else:
        safety_verdict = self.safety_gate.evaluate(packet, decision)
    safety_evidence = {
        "frame_safety": packet.to_dict(),
        "safety_verdict": safety_verdict.to_dict(),
        "timing":timings,
    }
    if not safety_verdict.allowed:
        return {
            "performed": False,
            "reason": "action_safety_gate",
            "decision": decision,
            **safety_evidence,
        }
    observed_control = decision.get("evidence", {}).get("observed_free_race_control")
    if observed_control is not None and (
        observed_control.get("source_image_sha256") != packet.source_image_sha256
        or observed_control.get("action_id") != (decision.get("tap") or {}).get("coordinate_name")
        or (decision.get("reason"), decision.get("route_state"), observed_control.get("action_id")) not in {
            ("race_result_continue", "race_result", "race_result.continue"),
            ("close_trophy_reward", "race_result", "safe_advance.trophy_reward_close"),
            ("close_story_record_modal", "modal", "safe_advance.announcement_close"),
            ("larc_explanation_continue", "modal", "safe_advance.larc_explanation_continue"),
            ("continue_scenario_score_record", "race_result", "safe_advance.scenario_score_record_continue"),
            ("next_support_reward_page", "race_result", "safe_advance.support_reward_next_page"),
            ("skip_or_advance_race_scene", "race_scene", "race_scene.skip_or_advance"),
        }
    ):
        return {"performed": False, "reason": "observed_race_control_source_mismatch",
                "decision": decision, **safety_evidence}
    rank_points_overlay = decision.get("evidence", {}).get("larc_rank_points_overlay", {})
    compact_rank = (decision.get("evidence", {}).get("compact_rank_evidence")
                    or decision.get("evidence", {}).get("compact_brown_overlay_evidence")
                    or (rank_points_overlay if rank_points_overlay.get("compact_award") else None))
    if compact_rank is not None and not (
        compact_rank.get("source_image_sha256") == packet.source_image_sha256
        == hooks.hashlib.sha256(screenshot_path.read_bytes()).hexdigest()
    ):
        return {"performed": False, "reason": "compact_rank_source_mismatch", "decision": decision, **safety_evidence}
    if base_policy.count_reserved_only:
        error = self._count_scope_error(decision, session, effective_policy, packet.source_image_sha256)
        if error is not None:
            return {"performed": False, "reason": error, "decision": decision, **safety_evidence}
    if base_policy.inspection_only:
        error = hooks.RaceRoutePlanner._inspection_context_error(effective_policy, session)
        phase = session.inspection_phase if session is not None else None
        identity = (decision.get("action"), decision.get("reason"), decision.get("route_state"),
                    (decision.get("tap") or {}).get("coordinate_name"))
        allowed = {
            "new": {("tap", "enter_race_from_main_menu", "ready_main_menu", "main_menu.race")},
            "opened": {("tap", "leave_inspected_race_list", "race_list", "race_list.back"),
                       ("tap", "confirm_race_recommendation_top", "fan_goal_recommendation", "safe_advance.race_recommendation_top_confirm"),
                       ("wait", "loading", "loading", None),
                       ("wait", "transition", "transition", None)},
            "confirmed": {("tap", "leave_inspected_race_list", "race_list", "race_list.back"),
                       ("wait", "loading", "loading", None),
                       ("wait", "transition", "transition", None)},
            "returned": {("stop", "race_inspection_complete", "ready_main_menu", None),
                         ("wait", "loading", "loading", None),
                         ("wait", "transition", "transition", None)},
        }
        if error is None and identity not in allowed.get(phase, set()):
            error = "race_inspection:action_out_of_scope"
        if error is None and (hooks.hashlib.sha256(screenshot_path.read_bytes()).hexdigest() != packet.source_image_sha256
                              or packet.source_image_sha256 == session.inspection_source_sha256):
            error = "race_inspection:frame_not_fresh"
        if error is not None:
            return {"performed": False, "reason": error, "decision": decision, **safety_evidence}
        if not execute or mode != "live":
            return {"performed": False, "reason": "execute" if mode == "live" else "dry_run",
                    "decision": decision, **safety_evidence}
    if base_policy.wbc_only:
        if hooks.hashlib.sha256(screenshot_path.read_bytes()).hexdigest() != packet.source_image_sha256:
            scope_error = "frame_safety_sha_mismatch"
        else:
            scope_error = self._wbc_scope_error(
                decision, session, effective_policy, screenshot_path, packet.visible_text,
            )
        if scope_error is not None:
            return {
                "performed": False, "reason": scope_error,
                "decision": decision, **safety_evidence,
            }
    _ctx.screenshot_path = screenshot_path
    _ctx.packet = packet
    _ctx.effective_policy = effective_policy
    _ctx.decision = decision
    _ctx.safety_evidence = safety_evidence
    _ctx.observed_control = observed_control
    _ctx.rank_points_overlay = rank_points_overlay
    return None


def _count_scope_error(hooks, decision, session, policy, source_sha):
    if (session is None or len(session.planned_race_ids) != 1 or not session.schedule_packet_sha256
        or policy.wbc_only or policy.inspection_only or any(getattr(policy, name) for name in (
            "allow_fan_goal_recommended_race", "allow_select_visible_g1", "allow_scan_race_list_for_g1",
            "allow_leave_race_list", "allow_leave_unverified_g1_race_list", "allow_leave_race_detail",
            "allow_locked_race_entry", "allow_grand_masters_final_race_confirm", "allow_cancel_unverified_grand_masters_final"))):
        return "count_race:binding_or_capability_invalid"
    if any(getattr(session, name) is not None for name in ("pending_locked_target_race", "pending_scenario_final_race",
        "pending_fan_goal_recommendation", "pending_fan_goal_shortfall_selected", "pending_wbc_hub_race", "pending_gur_race")):
        return "count_race:foreign_proof"
    if session.count_phase in {"confirmed", "watching"} and session.scheduled_entry_consumed is not True:
        return "count_race:confirmation_required"
    if session.count_resume_restart_title is not None:
        source = hooks.Path((decision.get("evidence") or {}).get("image", ""))
        img = hooks.cv2.imread(str(source))
        lines = tuple(line.strip() for line in hooks.analyze_screen_text(policy.visible_text or "")["normalized_text"].splitlines() if line.strip())
        point = hooks.RaceRoutePlanner._bottom_center_green_region(img, min_y_ratio=0.82) if img is not None else None
        tap = decision.get("tap") or {}
        if (session.count_phase != "watching" or decision.get("action") != "tap"
            or decision.get("reason") != "race_scene_start_or_continue" or decision.get("route_state") != "race_scene"
            or tap.get("coordinate_name") != "race_scene.start_or_continue" or (tap.get("x"), tap.get("y")) != point
            or lines[:2] != session.count_resume_restart_title or lines[-1:] != ("参赛!",)
            or (decision.get("evidence") or {}).get("perception", {}).get("screen") != "race_participant_list"
            or img is None or img.shape[:2] != (1280, 720) or point is None
            or hooks.SafeAdvancePlanner._looks_like_race_list(img) or hooks.RaceRoutePlanner._race_preview_action_points(img) is not None
            or hooks.hashlib.sha256(source.read_bytes()).hexdigest() != source_sha):
            return "count_race:restart_start_unverified"
    elif session.count_resume_watch_pending:
        source = hooks.Path((decision.get("evidence") or {}).get("image", ""))
        img = hooks.cv2.imread(str(source))
        rank_stop = (decision.get("action") == "stop" and decision.get("reason") == "race_result:continue_not_allowed"
                     and img is not None and hooks.RaceRoutePlanner._looks_like_ranking_list_result(img))
        controls = hooks.RaceRoutePlanner._count_portrait_watch_controls(img, policy.visible_text) if img is not None else None
        scene = (controls is not None and decision.get("route_state") == "race_scene"
                 and ((decision.get("action"), decision.get("reason")) == ("wait", "race_scene_running")
                      or (decision.get("action") == "tap" and decision.get("reason") == "skip_or_advance_race_scene"
                          and [(decision.get("tap") or {}).get("x"), (decision.get("tap") or {}).get("y")] == controls["skip_point"])))
        if (session.count_phase != "watching" or not (rank_stop or scene)
            or hooks.hashlib.sha256(source.read_bytes()).hexdigest() != source_sha):
            return "count_race:resume_watch_changed"
    if session.count_resume_preview_title is not None:
        lines = tuple(hooks.re.sub(r"[^\S\r\n]+", "", line) for line in (policy.visible_text or "").splitlines() if line.strip())
        grade, name = session.count_resume_preview_title
        if (decision.get("action") != "tap" or decision.get("reason") not in {"go_to_race_from_detail", "view_race_result"}
            or grade != "GI" or not (lines[:2] == (grade, name) or lines[:1] == (name,))):
            return "count_race:resume_preview_changed"
        source = hooks.Path((decision.get("evidence") or {}).get("image", ""))
        img = hooks.cv2.imread(str(source))
        points = hooks.RaceRoutePlanner._race_preview_action_points(img) if img is not None else None
        locked = decision.get("reason") == "go_to_race_from_detail"
        tap = decision.get("tap") or {}
        if (img is None or img.shape[:2] != (1280, 720) or points is None
            or points.get("view_result_locked") is not locked
            or (decision.get("route_state"), tap.get("coordinate_name")) != (
                ("race_detail", "race_detail.go_to_race") if locked
                else ("race_preview", "race_detail.view_result"))
            or (tap.get("x"), tap.get("y")) != points["go_to_race" if locked else "view_result"]
            or hooks.hashlib.sha256(source.read_bytes()).hexdigest() != source_sha):
            return "count_race:resume_preview_unverified"
        # Preview header ROI, not the selected-list-card ROI. Reuse the
        # existing G1 badge palette; full-text OCR and its cutoff stay intact.
        badge = hooks.cv2.cvtColor(img[31:58, 48:110], hooks.cv2.COLOR_BGR2HSV)
        blue = float(hooks.np.mean((badge[:, :, 0] >= 85) & (badge[:, :, 0] <= 125)
                             & (badge[:, :, 1] > 60) & (badge[:, :, 2] > 90)))
        pink = float(hooks.np.mean(((badge[:, :, 0] <= 8) | (badge[:, :, 0] >= 165))
                             & (badge[:, :, 1] > 55) & (badge[:, :, 2] > 130)))
        orange = float(hooks.np.mean((badge[:, :, 0] >= 5) & (badge[:, :, 0] <= 35)
                               & (badge[:, :, 1] > 60) & (badge[:, :, 2] > 100)))
        green = float(hooks.np.mean((badge[:, :, 0] >= 38) & (badge[:, :, 0] <= 92)
                              & (badge[:, :, 1] > 70) & (badge[:, :, 2] > 80)))
        if not (blue > 0.40 and pink < 0.10 and orange < 0.10 and green < 0.10):
            return "count_race:resume_grade_unverified"
        decision["evidence"]["count_resume_preview_identity"] = {
            "source_frame_sha256": source_sha, "race_name": name, "grade": "G1",
            "grade_source": "race_preview.header_grade_badge", "grade_roi": [48, 31, 110, 58],
            "grade_scores": {"blue": round(blue, 4), "pink": round(pink, 4),
                             "orange": round(orange, 4), "green": round(green, 4)}}
    if decision.get("action") == "stop" or hooks.is_route_handoff(decision):
        return None
    identity = (decision.get("action"), decision.get("reason"), decision.get("route_state"),
                (decision.get("tap") or {}).get("coordinate_name"))
    if identity == ("wait", "count_race_post_confirm_wait", "race_list", None):
        selected = (decision.get("evidence") or {}).get("selected_race") or {}
        if (session.count_phase == "confirmed" and session.scheduled_entry_consumed is True
            and decision.get("tap") is None and selected.get("grade") == "G1"
            and selected.get("race_id") == session.planned_race_ids[0]
            and selected.get("source_image_sha256") == source_sha):
            return None
        return "count_race:post_confirm_wait_unverified"
    allowed = {
        "new": {("tap", "enter_race_from_main_menu", "ready_main_menu", "main_menu.race")},
        "opened": {("tap", "enter_selected_target_race", "race_list", "race_list.primary_entry")},
        "entered": {("tap", "confirm_race_entry", "race_entry_confirm", "race_confirm.primary"),
                    ("tap", "confirm_race_entry", "race_detail_confirm", "race_confirm.primary")},
        "confirmed": {("tap", "view_race_result", "race_preview", "race_detail.view_result"),
                      ("tap", "go_to_race_from_detail", "race_detail", "race_detail.go_to_race"),
                      ("tap", "race_scene_start_or_continue", "race_scene", "race_scene.start_or_continue"),
                      ("tap", "skip_or_advance_race_scene", "race_scene", "race_scene.skip_or_advance"),
                      ("tap", "confirm_race_playback", "race_playback_confirm", "race_confirm.primary"),
                      ("tap", "race_result_continue", "race_result", "race_result.continue")},
        "watching": {("tap", "race_scene_start_or_continue", "race_scene", "race_scene.start_or_continue"),
                     ("tap", "skip_or_advance_race_scene", "race_scene", "race_scene.skip_or_advance"),
                     ("tap", "race_result_continue", "race_result", "race_result.continue")},
    }
    if decision.get("action") == "wait" and decision.get("route_state") in {"loading", "race_scene"}:
        return None
    if identity not in allowed.get(session.count_phase, set()):
        return "count_race:action_out_of_scope"
    if decision.get("reason") in {"race_scene_start_or_continue", "skip_or_advance_race_scene"} and policy.allow_skip_race_scene is not True:
        return "count_race:scene_permission_required"
    if decision.get("reason") == "confirm_race_playback":
        img = hooks.cv2.imread(str((decision.get("evidence") or {}).get("image", "")))
        if (policy.allow_confirm_race is not True or decision.get("consume_target_race_verification")
            or decision.get("target_race_verification") is not None
            or img is None or not hooks.RaceRoutePlanner._looks_like_race_playback_modal(img)):
            return "count_race:playback_unverified"
    if decision.get("reason") == "go_to_race_from_detail":
        source = hooks.Path((decision.get("evidence") or {}).get("image", ""))
        img = hooks.cv2.imread(str(source))
        points = hooks.RaceRoutePlanner._race_preview_action_points(img) if img is not None else None
        tap = decision.get("tap") or {}
        if (not session.scheduled_entry_consumed or policy.allow_confirm_race is not True
            or points is None or points.get("view_result_locked") is not True
            or (tap.get("x"), tap.get("y")) != points["go_to_race"]
            or hooks.hashlib.sha256(source.read_bytes()).hexdigest() != source_sha):
            return "count_race:locked_preview_unverified"
    if session.count_phase == "opened":
        proof = decision.get("target_race_verification") or {}
        if (proof.get("race_id") != session.planned_race_ids[0] or proof.get("grade") != "G1"
            or proof.get("schedule_packet_sha256") != session.schedule_packet_sha256
            or proof.get("source_image_sha256") != source_sha):
            return "count_race:selected_proof_invalid"
    if session.count_phase == "entered" and (decision.get("consume_target_race_verification") is not True
        or (decision.get("evidence") or {}).get("prior_target_race_verification") != session.target_race_verification()):
        return "count_race:confirmation_proof_invalid"
    return None


def _wbc_scope_error(
    hooks,
    decision: dict[str, Any], session: RaceRouteSession | None,
    policy: RaceRoutePolicy, source_path: Path, visible_text: str | None,
) -> str | None:
    if session is None:
        return "wbc_only:session_required"
    if session.planned_race_ids or session.schedule_packet_sha256 is not None:
        return "wbc_only:scheduled_binding_forbidden"
    if any(value is not None for value in (
        session.pending_target_race, session.pending_locked_target_race,
        session.pending_scenario_final_race, session.pending_fan_goal_recommendation,
        session.pending_fan_goal_shortfall_selected, session.pending_gur_race,
    )):
        return "wbc_only:other_capability_pending"
    pending = session.pending_wbc_hub_race
    confirmed = session.wbc_entry_confirmed
    if type(confirmed) is not bool or (pending is not None and confirmed):
        return "wbc_only:phase_conflict"
    action, reason, state = (decision.get(key) for key in ("action", "reason", "route_state"))
    tap = decision.get("tap")
    action_id = tap.get("coordinate_name") if isinstance(tap, dict) else None
    triplet = (reason, state, action_id)
    evidence = decision.get("evidence") or {}
    if not evidence.get("image") or hooks.Path(evidence["image"]).resolve() != source_path.resolve():
        return "wbc_only:decision_source_mismatch"
    if any(decision.get(key) is not None for key in (
        "target_race_verification", "locked_target_verification", "scenario_final_verification",
        "fan_goal_recommendation_verification", "fan_goal_shortfall_selected_verification",
        "gur_race_verification", "consume_target_race_verification",
        "consume_scenario_final_verification", "consume_fan_goal_recommendation_verification",
        "consume_fan_goal_shortfall_selected_verification", "consume_gur_race_verification",
    )):
        return "wbc_only:other_action_capability"
    if (
        decision.get("wbc_hub_verification") is not None
        and triplet != ("enter_race_from_wbc_hub", "wbc_race_hub", "wbc_hub.race")
    ) or (
        decision.get("consume_wbc_hub_verification") is not None
        and triplet != ("confirm_wbc_hub_race", "race_detail_confirm", "race_confirm.wbc_hub")
    ):
        return "wbc_only:phase_capability_mismatch"
    if action == "stop" or hooks.is_route_handoff(decision):
        if tap is not None:
            return "wbc_only:action_out_of_scope"
        if reason in {"post_race_dialogue", "event_choice", "ready_main_menu", "ready_training_menu",
                      "goal_achievement_loading", "goal_achievement_result"} and not confirmed:
            return "wbc_only:confirmation_required"
        return None  # Other stops are diagnostic; they do not grant a handoff.
    if action == "wait":
        waits = {("loading", "loading"), ("loading", "race_detail_loading"),
                 ("transition", "transition")}
        if confirmed:
            waits |= {(reason, "race_scene") for reason in hooks.RACE_SCENE_WAIT_REASONS}
        if (pending is not None or confirmed) and (reason, state) in waits and tap is None:
            return None
        return "wbc_only:action_out_of_scope"
    if action != "tap" or not isinstance(tap, dict):
        return "wbc_only:action_out_of_scope"
    if pending is None and not confirmed:
        if triplet != ("enter_race_from_wbc_hub", "wbc_race_hub", "wbc_hub.race"):
            return "wbc_only:entry_required"
        image = hooks.cv2.imread(str(source_path))
        if policy.allow_enter_race is not True or image is None or not hooks.RaceRoutePlanner._looks_like_wbc_race_hub(image):
            return "wbc_only:hub_verification_required"
        try:
            hooks.replace(session).stage_wbc_hub_race_entry(decision)
        except ValueError as exc:
            return f"wbc_only:{exc}"
        return None
    if pending is not None:
        if triplet != ("confirm_wbc_hub_race", "race_detail_confirm", "race_confirm.wbc_hub"):
            return "wbc_only:confirmation_required"
        verification = evidence.get("wbc_hub_verification")
        confirmation_img = hooks.cv2.imread(str(source_path))
        confirmation_text = hooks.analyze_screen_text(visible_text or "")
        confirmation_perception = (
            hooks.Perception().analyze_image(confirmation_img)
            if confirmation_img is not None
            else {}
        )
        if confirmation_img is not None:
            confirmation_perception = hooks.fuse_perception_with_text(
                confirmation_perception,
                confirmation_text,
            )
        confirmation = hooks.RaceRoutePlanner._wbc_race_confirmation(
            {
                "screen_text": confirmation_text,
                "perception": confirmation_perception,
            },
            confirmation_img,
        )
        if (
            policy.allow_confirm_race is not True
            or decision.get("consume_wbc_hub_verification") is not True
            or not isinstance(pending, dict) or not isinstance(verification, dict)
            or not all(verification.get(key) == value for key, value in pending.items())
            or pending.get("source") != "wbc_race_hub" or pending.get("scenario") != "grand_masters"
            or pending.get("action_id") != "wbc_hub.race" or pending.get("single_use") is not True
            or hooks.re.fullmatch(r"[0-9a-f]{64}", str(pending.get("source_image_sha256", ""))) is None
            or pending.get("source_image_sha256") == hooks.hashlib.sha256(source_path.read_bytes()).hexdigest()
            or confirmation is None
            or verification.get("confirmation_source") != confirmation["source"]
        ):
            return "wbc_only:confirmation_verification_required"
        return None
    permissions = {
        ("view_race_result", "race_preview", "race_detail.view_result"): policy.allow_quick_result is True,
        ("go_to_race_from_detail", "race_detail", "race_detail.go_to_race"):
            policy.allow_locked_race_entry is True and (policy.allow_confirm_race is True or policy.allow_skip_race_scene is True),
        ("race_scene_start_or_continue", "race_scene", "race_scene.start_or_continue"):
            policy.allow_enter_race is True or policy.allow_confirm_race is True,
        ("skip_or_advance_race_scene", "race_scene", "race_scene.skip_or_advance"): policy.allow_skip_race_scene is True,
        ("race_result_continue", "race_result", "race_result.continue"): policy.allow_result_continue is True,
        ("close_landscape_race_menu", "race_menu", "race_menu.close"): True,
    }
    if permissions.get(triplet) is not True:
        return "wbc_only:action_out_of_scope"
    if reason == "go_to_race_from_detail":
        image = hooks.cv2.imread(str(source_path))
        preview = hooks.RaceRoutePlanner._race_preview_action_points(image) if image is not None else None
        if preview is None or preview.get("view_result_locked") is not True:
            return "wbc_only:locked_preview_required"
    return None
