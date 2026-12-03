"""Participant screens, race entry modals and selected-card entry."""
from __future__ import annotations

from .stage_frame import NEXT_CHECK, RaceFrame


def _portrait_or_home(planner, frame: RaceFrame, safe_planner):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    dialogue_record_footer = (
        any(term in frame.current_text for term in ("缩短版", "跳过"))
        and "记录" in frame.current_text
        and not any(term in frame.current_text for term in ("拍摄", "前往赛事", "查看结果", "赛事一览", "赛事详情"))
    )
    if not dialogue_record_footer and planner._looks_like_portrait_race_title(perception, img):
        return planner._portrait_scene_skip(policy, frame.observed_free_control and frame.result_owner,
            img, planner._portrait_race_title_skip_button(img), evidence)

    if planner._looks_like_large_rank_result_animation(perception, img):
        # The visual result layout and its foreground tap caption suffice.
        # The rank number is not needed to dismiss this overlay.
        observed_overlay = frame.observed_free_control and frame.result_owner and "点击" in frame.current_text
        return planner._continue_observed_result(policy, observed_overlay, planner._screen_continue_point(img), evidence)

    if planner._looks_like_rank_overlay_result(perception, img):
        # The visual result layout and its foreground tap caption suffice.
        # The rank number is not needed to dismiss this overlay.
        observed_overlay = frame.observed_free_control and frame.result_owner and "点击" in frame.current_text
        return planner._continue_observed_result(policy, observed_overlay, planner._screen_continue_point(img), evidence)

    if not dialogue_record_footer and planner._looks_like_gold_race_transition_controls(perception, img):
        return planner._portrait_scene_skip(policy, frame.observed_free_control and frame.result_owner,
            img, planner._portrait_race_intro_skip_button(img), evidence)

    if not dialogue_record_footer and planner._looks_like_portrait_race_scene_bottom_controls(perception, img):
        return planner._portrait_scene_skip(policy, frame.observed_free_control and frame.result_owner,
            img, planner._portrait_race_intro_skip_button(img), evidence)

    if not dialogue_record_footer and planner._looks_like_post_race_victory_controls(perception, img):
        return planner._portrait_scene_skip(policy, frame.observed_free_control and frame.result_owner,
            img, planner._portrait_race_intro_skip_button(img), evidence)

    if planner._looks_like_training_home_ready_for_race_entry(perception, img, safe_planner):
        if not policy.allow_enter_race_from_main_menu:
            return frame.hooks.handoff("ready_main_menu", evidence=evidence)
        height, width = img.shape[:2]
        return planner._tap(
            "enter_race_from_main_menu",
            "ready_main_menu",
            "main_menu.race",
            (int(width * 0.839), int(height * 0.867)),
            evidence,
        )
    return NEXT_CHECK


def _race_modal(planner, frame: RaceFrame, safe_planner):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    session = frame.session
    race_entry_modal = planner._looks_like_race_modal(img)
    race_playback_modal = planner._looks_like_race_playback_modal(img)
    if race_entry_modal or race_playback_modal:
        visual_state = "race_entry_confirm" if race_entry_modal else "race_playback_confirm"
        if (
            race_entry_modal
            and policy.allow_leave_race_detail
            and not policy.allow_confirm_race
        ):
            return planner._tap(
                "cancel_unverified_race_confirm",
                visual_state,
                "race_detail.back",
                planner._race_confirm_cancel_point(evidence, img),
                evidence,
            )
        if not (policy.allow_confirm_race or (race_playback_modal
                and not race_entry_modal and policy.allow_skip_race_scene)):
            return planner._stop(
                "race_confirm:confirm_not_allowed",
                route_state=visual_state,
                evidence=evidence,
            )
        has_pending_target = planner._has_pending_target_race(session, evidence)
        exchange = planner._larc_exchange_owner(session, evidence, policy=policy, current_detail=True)
        if race_entry_modal and exchange is not None:
            button = planner._primary_confirm_button(perception, img)
            if button is None:
                return planner._stop("race_confirm:no_confirm_button", route_state=visual_state, evidence=evidence)
            return planner._larc_exchange_confirm_tap(visual_state, button, evidence, exchange,
                consume_target=has_pending_target)
        wbc_capability = planner._pending_wbc_hub_race(session, evidence)
        gur_capability = planner._pending_gur_race(session, evidence)
        if (
            race_entry_modal
            and not has_pending_target
            and wbc_capability is None
            and gur_capability is None
        ):
            if policy.allow_leave_race_detail is True:
                return planner._tap(
                    "cancel_unverified_race_confirm",
                    visual_state,
                    "race_detail.back",
                    planner._race_confirm_cancel_point(evidence, img),
                    evidence,
                )
            return planner._stop(
                "race_confirm:target_verification_required",
                route_state=visual_state,
                evidence=evidence,
            )
        button = planner._primary_confirm_button(perception, img)
        if button is None:
            return planner._stop("race_confirm:no_confirm_button", route_state=visual_state, evidence=evidence)
        reason = (
            "confirm_race_entry"
            if race_entry_modal and button[1] / max(img.shape[0], 1) >= 0.69
            else "confirm_race_playback"
        )
        state = (
            "race_entry_confirm"
            if reason == "confirm_race_entry"
            else "race_playback_confirm"
        )
        if reason == "confirm_race_entry":
            if wbc_capability is not None:
                evidence["wbc_hub_verification"] = {
                    **wbc_capability,
                    "confirmation_source": "race_entry_confirm.visual_modal",
                }
                decision = planner._tap(
                    "confirm_wbc_hub_race",
                    state,
                    "race_confirm.wbc_hub",
                    button,
                    evidence,
                )
                decision["consume_wbc_hub_verification"] = True
                return decision
            if gur_capability is not None:
                evidence["gur_race_verification"] = {
                    **gur_capability,
                    "confirmation_source": "race_entry_confirm.visual_modal",
                }
                decision = planner._tap(
                    "confirm_gur_race",
                    state,
                    "race_confirm.gur",
                    button,
                    evidence,
                )
                decision["consume_gur_race_verification"] = True
                return decision
            return planner._target_race_confirm_tap(state, button, evidence)
        return planner._tap(reason, state, "race_confirm.primary", button, evidence)
    if frame.screen == "modal_confirm":
        if not policy.allow_confirm_race:
            return planner._stop("modal_confirm:confirm_not_allowed", evidence=evidence)
        safe_confirm = safe_planner._safe_green_confirm_button(perception, img)
        if safe_confirm is not None:
            return planner._tap(
                "confirm_safe_modal",
                "safe_modal",
                "safe_advance.safe_confirm",
                safe_confirm,
                evidence,
            )
        return planner._stop("modal_confirm:unsupported", evidence=evidence)
    return NEXT_CHECK


def _participant_list(planner, frame: RaceFrame, safe_planner, listing, early_preview_actions):
    img = frame.img
    if (
        safe_planner._looks_like_race_participant_list(img)
        and not listing.looks_like_race_list
        and early_preview_actions is None
    ):
        return enter_participants(planner, frame)
    return NEXT_CHECK


def enter_participants(planner, frame: RaceFrame):
    img = frame.img
    policy = frame.policy
    evidence = frame.evidence
    button = planner._bottom_center_green_region(img, min_y_ratio=0.82)
    if button is None:
        return planner._stop("race_list:no_primary_entry", evidence=evidence)
    if policy.scenario == "larc":
        evidence["larc_race_participants"] = {"verified": True}
    if policy.allow_skip_race_scene:
        return planner._tap(
            "race_scene_start_or_continue",
            "race_scene",
            "race_scene.start_or_continue",
            button,
            evidence,
        )
    if not policy.allow_enter_race:
        return planner._stop("race_list:enter_not_allowed", evidence=evidence)
    return planner._tap(
        "enter_race_from_list",
        "race_list",
        "race_list.primary_entry",
        button,
        evidence,
    )


def _race_list_entry(planner, frame: RaceFrame, listing, scenario_final_capability):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    session = frame.session
    selected_race = listing.selected_race
    race_list_entry = (
        planner._bottom_center_green_button(perception, img, min_y_ratio=0.78)
        or planner._bottom_center_green_region(img, min_y_ratio=0.82)
        if listing.looks_like_race_list
        else None
    )
    has_enterable_race_list = listing.looks_like_race_list and race_list_entry is not None

    if not has_enterable_race_list and planner._looks_like_rank_points_result(img):
        point = planner._rank_points_next_button(perception, img)
        if point is None and policy.allow_result_continue:
            point = planner._screen_continue_point(img)
        return planner._continue_observed_result(policy, frame.observed_free_control, point, evidence)

    if not has_enterable_race_list and planner._looks_like_ranking_list_result(img):
        point = planner._rank_points_next_button(perception, img)
        if point is None and policy.allow_result_continue:
            point = planner._screen_continue_point(img)
        return planner._continue_observed_result(policy, frame.observed_free_control, point, evidence)

    if listing.looks_like_race_list:
        if not policy.allow_enter_race:
            return planner._stop("race_list:enter_not_allowed", evidence=evidence)
        if race_list_entry is None:
            return planner._stop("race_list:no_primary_entry", evidence=evidence)
        final_capability = scenario_final_capability
        final_card = planner._grand_masters_final_selected_list(evidence, img)
        if (policy.allow_grand_masters_final_race_confirm is True
            and session is not None and not session.scheduled_binding_active
            and final_capability is not None and final_card is not None):
            if final_capability.get("list_entry_source_image_sha256") is not None:
                return planner._stop("race_list:scenario_final_entry_consumed", route_state="race_list", evidence=evidence)
            evidence["scenario_final_selected_card"] = final_card
            decision = planner._tap("enter_grand_masters_final_from_list", "race_list",
                                 "race_list.primary_entry", race_list_entry, evidence)
            decision["scenario_final_list_entry_verification"] = {
                **final_capability, "list_entry_source_image_sha256": frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest(),
            }
            return decision
        if (
            policy.allow_fan_goal_recommended_race is True
            and listing.fan_goal_recommendation is not None
            and listing.selected_grade == "G1"
        ):
            decision = planner._tap(
                "enter_fan_goal_recommended_race",
                "race_list",
                "race_list.fan_goal_recommended_entry",
                race_list_entry,
                evidence,
            )
            decision["fan_goal_recommendation_verification"] = {
                **listing.fan_goal_recommendation,
                "source_image_sha256": frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest(),
                "action_id": "race_list.fan_goal_recommended_entry",
                "single_use": True,
            }
            return decision
        if selected_race is None or selected_race.get("grade") != "G1":
            locked_verification = listing.locked_target_verification
            if (
                locked_verification is not None
                and listing.selected_grade in {"G2", "G3", "OPEN"}
                and (listing.positive_target_race or listing.text_verified_race_list)
            ):
                evidence["prior_locked_target_verification"] = (
                    locked_verification
                )
                return planner._tap(
                    "enter_locked_target_race_from_list",
                    "race_list",
                    "race_list.primary_entry",
                    race_list_entry,
                    evidence,
                )
            if (
                policy.allow_locked_race_entry is True
                and listing.selected_grade in {"G2", "G3", "OPEN"}
                and listing.positive_target_race
                and not listing.positive_non_goal_race
                and session is not None
                and not session.scheduled_binding_active
                and all(
                    pending is None
                    for pending in (
                        session.pending_target_race,
                        session.pending_locked_target_race,
                        session.pending_scenario_final_race,
                        session.pending_fan_goal_recommendation,
                        session.pending_fan_goal_shortfall_selected,
                        session.pending_wbc_hub_race,
                        session.pending_gur_race,
                    )
                )
            ):
                decision = planner._tap(
                    "enter_locked_target_race_from_list",
                    "race_list",
                    "race_list.primary_entry",
                    race_list_entry,
                    evidence,
                )
                decision["locked_target_verification"] = {
                    "source": "race_list.same_frame_locked_target",
                    "action_id": "race_list.primary_entry",
                    "source_image_sha256": frame.hooks.hashlib.sha256(
                        frame.path.read_bytes()
                    ).hexdigest(),
                    "grade": listing.selected_grade,
                    "single_use": True,
                }
                return decision
            return planner._stop(
                "race_list:selected_grade_not_g1",
                route_state="race_list",
                evidence=evidence,
            )
        if session is not None and session.scheduled_binding_active:
            if session.scheduled_entry_consumed:
                if (policy.count_reserved_only and session.count_phase == "confirmed"
                    and len(session.planned_race_ids) == 1
                    and selected_race.get("race_id") == session.planned_race_ids[0]
                    and selected_race.get("source_image_sha256") == frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest()):
                    return {"action": "wait", "reason": "count_race_post_confirm_wait",
                            "route_state": "race_list", "evidence": evidence}
                return planner._stop(
                    "race_list:scheduled_session_consumed",
                    route_state="race_list",
                    evidence=evidence,
                )
            selected_race_id = selected_race.get("race_id")
            if not isinstance(selected_race_id, str) or not selected_race_id:
                return planner._stop(
                    "race_list:selected_race_id_required",
                    route_state="race_list",
                    evidence=evidence,
                )
            if selected_race_id not in session.planned_race_ids:
                return planner._stop(
                    "race_list:selected_race_not_planned",
                    route_state="race_list",
                    evidence=evidence,
                )
            selected_race = {
                **selected_race,
                "schedule_packet_sha256": session.schedule_packet_sha256,
            }
        locked_verification = (
            session.locked_target_race_verification()
            if (
                policy.allow_locked_race_entry is True
                and session is not None
            )
            else None
        )
        if locked_verification is not None:
            evidence["prior_locked_target_verification"] = (
                locked_verification
            )
        decision = planner._tap(
            "enter_selected_target_race",
            "race_list",
            "race_list.primary_entry",
            race_list_entry,
            evidence,
        )
        decision["target_race_verification"] = selected_race
        return decision
    return NEXT_CHECK
