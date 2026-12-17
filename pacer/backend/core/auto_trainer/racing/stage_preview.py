"""Race previews, career home handoffs and detail confirmation."""
from __future__ import annotations

from .stage_frame import NEXT_CHECK, RaceFrame


def plan(planner, frame: RaceFrame, state):
    early_preview_actions = planner._race_preview_action_points(frame.img)
    decision = _preview_transition(planner, frame, early_preview_actions)
    if decision is not NEXT_CHECK:
        return decision
    decision = _pending_confirmation(planner, frame, early_preview_actions)
    if decision is not NEXT_CHECK:
        return decision
    decision = _career_and_goal_result(planner, frame)
    if decision is not NEXT_CHECK:
        return decision

    safe_planner = frame.hooks.SafeAdvancePlanner()
    decision = _early_result(planner, frame, safe_planner)
    if decision is not NEXT_CHECK:
        return decision

    training_check = frame.hooks.TrainingMenuPrechecker(scenario=frame.policy.scenario).check(frame.path)
    frame.evidence["training_menu_precheck"] = {
        "accepted": training_check.accepted,
        "reason": training_check.reason,
        "selected_tab": training_check.selected_tab,
        "failures": list(training_check.failures),
    }
    decision = _training_or_race_home(planner, frame, safe_planner, training_check)
    if decision is not NEXT_CHECK:
        return decision
    decision = _race_detail_confirmation(planner, frame)
    if decision is not NEXT_CHECK:
        return decision
    state.early_preview_actions = early_preview_actions
    state.safe_planner = safe_planner
    state.training_check = training_check
    return None


def _preview_transition(planner, frame: RaceFrame, early_preview_actions):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    screen_text = frame.screen_text
    session = frame.session
    preview_text = "".join(str((screen_text or {}).get("normalized_text", "")).split())
    preview_stat_hits = sum(
        1 for label in ("基础能力", "速度", "耐力", "力量", "毅力", "智力", "属性", "技能")
        if label in preview_text
    )
    main_menu_marker = (
        any(
            marker in preview_text
            for marker in (
                "休息",
                "海外适应性",
                "凯旋门信息",
                "训练/群星赛",
                "医务室",
                "距离代表交流赛还剩",
                "距离出赛",
                "距离经典赛",
            )
        )
        or ("养成" in preview_text and "回合" in preview_text and "体力" in preview_text)
    )
    preview_fade_in_cues = (
        any(cue in preview_text for cue in ("加载中", "小姐的建议"))
        or ("实况" in preview_text and "人气第" in preview_text)
    )
    preview_fade_in = (
        not main_menu_marker
        and "赛事一览" not in preview_text
        and "赛事详情" not in preview_text
        and "取消" not in preview_text
        and (
            preview_stat_hits >= 4
            or (preview_stat_hits >= 2 and any(cue in preview_text for cue in ("人气第", "实况", "参赛优俊少女")))
            or preview_fade_in_cues
        )
    )
    if policy.scenario == "larc" and early_preview_actions is None and preview_fade_in and (
        policy.post_entry_only or preview_fade_in_cues
    ):
        # After the confirmed entry, stat panels fade in before the two
        # preview controls (partial OCR may miss translucent stat labels).
        return {"action": "wait", "reason": "loading", "route_state": "loading", "evidence": evidence}
    if (policy.scenario == "larc"
            and (policy.desired_run_style is not None or policy.solo_leader_to_front)
            and not policy.count_reserved_only and not policy.wbc_only
            and not policy.inspection_only and not policy.allow_leave_race_detail
            and (policy.allow_quick_result or policy.allow_skip_race_scene)):
        from core.auto_trainer.larc_race_tactics import is_tactic_modal_visible, race_tactic_control
        tactic_modal_open = is_tactic_modal_visible(img, preview_text)
        is_preview = (early_preview_actions is not None
                      and ("前往赛事" in preview_text or "查看结果" in preview_text)
                      and not tactic_modal_open)
        # The tactics header and Cancel/OK can render before the style row.
        # Only a confirmed entry with a known tactic transition owns this wait.
        if policy.post_entry_only and session is not None and not tactic_modal_open:
            opening = session.pending_tactic_target is not None
            partial_modal = "战术" in preview_text and ("取消" in preview_text or "确定" in preview_text)
            if (opening and (partial_modal or is_preview)) or (session.tactic_modal_closing and partial_modal):
                reason = "race_tactic_modal_closing" if session.tactic_modal_closing else "race_tactic_selection_loading"
                return {"action": "wait", "reason": reason, "route_state": "loading", "evidence": evidence}
        if is_preview:
            tactic_desired = policy.desired_run_style
            modal_solo_fallback = False
        else:
            tactic_desired = (session.pending_tactic_target
                              if session is not None and session.pending_tactic_target is not None
                              else policy.desired_run_style)
            modal_solo_fallback = bool(session is not None and session.pending_tactic_solo_fallback)
        front_rejected = bool(policy.solo_leader_front_aptitude_rejected
                              or (session is not None and session.solo_leader_front_aptitude_rejected))
        tactic = race_tactic_control(
            img, preview_text, tactic_desired, preview=is_preview,
            modal_closing=bool(session is not None and session.tactic_modal_closing),
            solo_leader_to_front=policy.solo_leader_to_front,
            solo_leader_fallback=modal_solo_fallback,
            solo_leader_restore_style=policy.solo_leader_restore_style,
            front_aptitude_rejected=front_rejected,
            is_debut_race=policy.is_debut_race,
        )
        if tactic is not None:
            evidence["race_tactic"] = tactic
            if tactic["kind"] == "wait":
                return {"action": "wait", "reason": tactic["reason"], "route_state": "loading", "evidence": evidence}
            if tactic["kind"] != "ready":
                point = tuple(round(v * scale) for v, scale in zip(
                    tactic["point"], (img.shape[1] / 720, img.shape[0] / 1280)))
                return planner._tap("race_tactic_" + tactic["kind"],
                    "race_preview" if tactic["kind"] == "open" else "modal",
                    "race_tactic." + tactic["kind"], point, evidence)
    if (policy.scenario == "larc" and not policy.count_reserved_only and not policy.wbc_only
            and not policy.allow_leave_race_detail and early_preview_actions is not None
            and ("前往赛事" in preview_text or "查看结果" in preview_text)):
        # Entry is over: only the two preview buttons matter, not candidate OCR.
        if policy.allow_quick_result and not early_preview_actions["view_result_locked"]:
            return planner._configured_decision("race_detail_view_result", img, evidence) or planner._tap(
                "view_race_result", "race_preview", "race_detail.view_result",
                early_preview_actions["view_result"], evidence)
        if (policy.allow_quick_result and early_preview_actions["view_result_locked"]
                and session is not None and session.result_transition_pending):
            return {"action": "wait", "reason": "loading", "route_state": "loading", "evidence": evidence}
        if early_preview_actions["view_result_locked"] and policy.allow_locked_race_entry is not True:
            return planner._stop("race_preview:view_result_locked", route_state="race_detail", evidence=evidence)
        if not (policy.allow_confirm_race or policy.allow_skip_race_scene):
            return planner._stop("race_preview:advance_not_allowed", evidence=evidence)
        return planner._tap("go_to_race_from_detail", "race_detail", "race_detail.go_to_race",
                         early_preview_actions["go_to_race"], evidence)
    if (policy.scenario == "larc" and policy.post_entry_only
            and "赛事一览" in str((screen_text or {}).get("normalized_text", ""))):
        # The confirmed list can remain visible while the race loads. Never re-enter.
        return {"action": "wait", "reason": "loading", "route_state": "loading", "evidence": evidence}
    return NEXT_CHECK


def _pending_confirmation(planner, frame: RaceFrame, early_preview_actions):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    session = frame.session
    early_quick_result_available = (
        policy.allow_quick_result is True
        and early_preview_actions is not None
        and not early_preview_actions.get("view_result_locked")
    )
    center_race_detail_action_layout = (
        planner._looks_like_center_race_detail_action_layout(img)
    )
    pending_target_race = bool(
        policy.allow_confirm_race is True
        and center_race_detail_action_layout
        and (
            planner._has_pending_target_race(session, evidence)
            or (session is not None and session.custom_scheduled_race_verification() is not None)
        )
    )
    if frame.screen != "race_detail_confirm" and pending_target_race:
        button = planner._bottom_center_green_button(
            frame.perception,
            img,
            min_y_ratio=0.80,
        )
        if button is None:
            return planner._stop(
                "race_detail:no_go_to_race_button",
                route_state="race_detail",
                evidence=evidence,
            )
        return planner._tap(
            "go_to_race_from_detail",
            "race_detail",
            "race_detail.go_to_race",
            button,
            evidence,
        )
    scenario_final_selected_list = bool(
        policy.allow_enter_race is True
        and policy.allow_grand_masters_final_race_confirm is True
        and session is not None
        and not session.scheduled_binding_active
        and session.scenario_final_race_verification() is not None
        and planner._grand_masters_final_selected_list(evidence, img) is not None
    )
    scenario_final_confirmation_pending = bool(
        policy.allow_confirm_race is True
        and policy.allow_grand_masters_final_race_confirm is True
        and session is not None
        and not session.scheduled_binding_active
        and session.scenario_final_race_verification() is not None
        and planner._grand_masters_final_confirmation(evidence) is not None
    )
    if (
        policy.allow_leave_race_detail is True
        and not early_quick_result_available
        and not pending_target_race
        and not scenario_final_selected_list
        and not scenario_final_confirmation_pending
        and frame.screen != "race_detail_confirm"
        and center_race_detail_action_layout
    ):
        back = planner._race_detail_back_button(img)
        if back is not None:
            return planner._tap(
                "leave_race_detail",
                "race_detail",
                "race_detail.back",
                back,
                evidence,
            )
    return NEXT_CHECK


def _career_and_goal_result(planner, frame: RaceFrame):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    screen_text = frame.screen_text
    if frame.hooks.SafeAdvancePlanner.is_post_career_global_home(img):
        return frame.hooks.handoff("ready_main_menu", evidence=evidence)

    final_loss_recovery = (
        None
        if frame.screen == "race_detail_confirm"
        else frame.hooks.SafeAdvancePlanner._final_loss_recovery_decision(img, evidence)
    )
    if final_loss_recovery is not None:
        if final_loss_recovery.get("reason") in {"continue_scenario_score_record", "next_support_reward_page"}:
            return planner._verified_result_notice(policy, frame.observed_free_control and frame.result_owner,
                                                final_loss_recovery, evidence)
        return final_loss_recovery

    goal_animation = frame.hooks.SafeAdvancePlanner._looks_like_goal_achievement_animation(
        perception, img, goal_layout_only=policy.scenario == "larc")
    goal_continue = frame.hooks.SafeAdvancePlanner._goal_achieved_continue_button(
        perception, img, goal_layout_only=policy.scenario == "larc") is not None
    if goal_animation or goal_continue:
        if policy.scenario == "larc":
            # This is a navigation handoff after the race, not a new
            # decision based on the reward/goal description. The existing
            # visual goal layout does not require the generic catalog.
            goal_text_verified = True
            marker_verified = True
        else:
            goal_lines = str((screen_text or {}).get("normalized_text", "")).splitlines()
            goal_text_verified = (
                len(goal_lines) >= 2
                and frame.hooks.is_goal_achievement_title(goal_lines[0])
                and frame.hooks.match_main_menu_named_goal(goal_lines[1]) is not None
            )
            marker_verified = (
                goal_animation
                and len(goal_lines) in {2, 3}
                and (len(goal_lines) == 2 or goal_lines[2] == "完成!")
            ) or (
                goal_continue
                and len(goal_lines) == 3
                and goal_lines[2] == "继续"
            )
        if (
            goal_animation == goal_continue
            or not goal_text_verified
            or not marker_verified
        ):
            return planner._stop("goal_achievement_unverified", evidence=evidence)
        return planner._stop(
            "goal_achievement_loading" if goal_animation else "goal_achievement_result",
            evidence=evidence,
        )

    early_goal_continue = planner._goal_achieved_continue_button(img)
    if early_goal_continue is not None:
        observed_goal = (frame.observed_free_control and frame.result_owner and "继续" in frame.current_text
            and any(frame.hooks.is_goal_achievement_title(line.strip())
                for line in str((screen_text or {}).get("normalized_text", "")).splitlines()))
        return planner._continue_observed_result(policy, observed_goal, early_goal_continue, evidence)
    return NEXT_CHECK


def _early_result(planner, frame: RaceFrame, safe_planner):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    screen_text = frame.screen_text
    if policy.scenario == "larc":
        from core.auto_trainer.larc_pages import is_larc_race_day, larc_race_day_controls
        caption = ''.join(str(evidence.get('screen_text', {}).get('normalized_text', '')).split())
        if (all(term in caption for term in ('比赛日','参赛条件已达成','目标','体力'))
                and not any(term in caption for term in ('参赛确认','海外适应性升级确认','查看结果'))
                and not planner._looks_like_race_list_postcondition(img,policy.visible_text)
                and not larc_race_day_controls(img)):
            return {'action':'wait','reason':'larc_race_day_controls_loading',
                'route_state':'loading','evidence':evidence}
        if is_larc_race_day(img, evidence):
            return planner._race_day_main_menu_decision(img, policy, evidence)
    if (
        planner._looks_like_race_day_main_menu_action_layout(img)
        or safe_planner._looks_like_race_day_main_menu(img)
    ):
        return planner._race_day_main_menu_decision(
            img,
            policy,
            evidence,
            scenario_final=safe_planner._looks_like_grand_masters_final_race_day_main_menu(img),
        )

    if (frame.screen in {"portrait_ui", "race_result_ready"}
            and not planner._looks_like_race_modal(img)
            and not planner._looks_like_race_playback_modal(img)):
        safe_goal_decision = frame.hooks.SafeAdvancePlanner().plan(
            frame.path,
            scenario=policy.scenario,
            visible_text=policy.visible_text,
        )
        safe_goal_tap = safe_goal_decision.get("tap")
        if (
            safe_goal_decision.get("reason") == "continue_goal_achievement_result"
            and isinstance(safe_goal_tap, dict)
            and isinstance(safe_goal_tap.get("x"), int)
            and isinstance(safe_goal_tap.get("y"), int)
        ):
            return planner._stop("goal_achievement_result" if policy.scenario == "larc"
                              else "goal_achievement_unverified", evidence=evidence)
        if (
            safe_goal_decision.get("reason") in {
                "continue_fullscreen_result",
                "continue_swbc_skill_shortage_result",
                "continue_swbc_ranked_reward",
                "continue_swbc_growth_summary",
            }
            and isinstance(safe_goal_tap, dict)
            and isinstance(safe_goal_tap.get("x"), int)
            and isinstance(safe_goal_tap.get("y"), int)
        ):
            observed_result = frame.observed_free_control and (
                safe_goal_decision["reason"] != "continue_fullscreen_result"
                or frame.result_owner and ("比赛结果" in frame.current_text or "排名表" in frame.current_text))
            return planner._continue_observed_result(policy, observed_result,
                (safe_goal_tap["x"], safe_goal_tap["y"]), evidence)

    if (frame.screen == "race_result_ready" and not planner._looks_like_race_modal(img)
            and not planner._looks_like_race_playback_modal(img)):
        if not policy.allow_result_continue:
            if frame.result_owner or planner._looks_like_ranking_list_result(img):
                button = planner._race_result_continue_button(perception, img, screen_text)
            else:
                button = planner._race_result_next_button_from_image(img)
            return planner._continue_observed_result(policy, frame.observed_free_control, button, evidence)
        button = planner._race_result_continue_button(perception, img, screen_text)
        if button is not None:
            return planner._tap(
                "race_result_continue",
                "race_result",
                "race_result.continue",
                button,
                evidence,
            )
        return planner._configured_decision("race_result_continue", img, evidence) or planner._tap(
            "race_result_continue",
            "race_result",
            "race_result.continue",
            planner._screen_continue_point(img),
            evidence,
        )
    return NEXT_CHECK


def _training_or_race_home(planner, frame: RaceFrame, safe_planner, training_check):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    if policy.scenario != "larc" and planner._looks_like_wbc_race_hub(img):
        if not policy.allow_enter_race:
            return planner._stop("wbc_hub:enter_not_allowed", evidence=evidence)
        height, width = img.shape[:2]
        decision = planner._configured_decision("wbc_race_hub", img, evidence) or planner._tap(
            "enter_race_from_wbc_hub",
            "wbc_race_hub",
            "wbc_hub.race",
            (int(width * 0.71), int(height * 0.835)),
            evidence,
        )
        decision["wbc_hub_verification"] = {
            "source": "wbc_race_hub",
            "scenario": "grand_masters",
            "action_id": "wbc_hub.race",
            "source_image_sha256": frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest(),
            "single_use": True,
        }
        return decision
    safe_scenario_decision = safe_planner.plan(
        frame.path,
        visible_text=policy.visible_text,
        scenario=policy.scenario,
    )
    safe_scenario_reason = str(safe_scenario_decision.get("reason") or "")
    if policy.scenario == "larc" and safe_scenario_reason in {"ready_main_menu", "ready_training_menu"}:
        if (safe_scenario_reason == "ready_main_menu" and policy.allow_enter_race_from_main_menu
            and planner._looks_like_training_home_ready_for_race_entry(perception, img, safe_planner)):
            height, width = img.shape[:2]
            return planner._tap("enter_race_from_main_menu", "ready_main_menu", "main_menu.race",
                             (int(width * 0.839), int(height * 0.867)), evidence)
        return planner._stop(safe_scenario_reason, evidence=evidence)
    if policy.scenario == "larc" and safe_scenario_reason == "common_career_page_unrecognized":
        home_norm = "".join(str((frame.screen_text or {}).get("normalized_text", "")).split())
        if (
            "养成" in home_norm
            and "体力" in home_norm
            and any(marker in home_norm for marker in ("休息", "海外适应性", "能力详情", "距离代表交流赛还剩"))
            and not any(marker in home_norm for marker in ("赛事一览", "赛事详情", "查看结果", "比赛结果"))
        ):
            return {
                "action": "wait",
                "reason": "loading",
                "route_state": "loading",
                "evidence": evidence,
            }
    if safe_scenario_reason in {
        "close_knowledge_table",
        "confirm_wisdom_learning_prompt",
        "learn_wisdom_modal",
    }:
        evidence["scenario_mechanic"] = {
            "source": "safe_advance_specific_detector",
            "reason": safe_scenario_reason,
        }
        return planner._stop(
            "scenario_mechanic:handoff_required",
            route_state="scenario_mechanic",
            evidence=evidence,
        )
    if (
        safe_scenario_reason in {"go_to_race_modal", "fan_goal_warning_handoff"}
        and planner._has_fan_goal_shortfall_warning_text(evidence)
    ):
        safe_tap = safe_scenario_decision.get("tap")
        if safe_scenario_reason == "fan_goal_warning_handoff":
            point = safe_planner._go_to_race_modal_button(perception, img)
            safe_tap = {"x": point[0], "y": point[1]} if point is not None else None
        if not (
            isinstance(safe_tap, dict)
            and isinstance(safe_tap.get("x"), int)
            and isinstance(safe_tap.get("y"), int)
        ):
            return planner._stop(
                "fan_goal_modal:entry_unverified",
                route_state="fan_goal_modal",
                evidence=evidence,
            )
        if not (
            policy.allow_enter_race
            and policy.allow_fan_goal_recommended_race
        ):
            return planner._stop(
                "fan_goal_modal:entry_not_allowed",
                route_state="fan_goal_modal",
                evidence=evidence,
            )
        return planner._tap(
            "go_to_race_modal",
            "fan_goal_modal",
            "safe_advance.go_to_race",
            (safe_tap["x"], safe_tap["y"]),
            evidence,
        )
    grand_masters_final_race_day = (
        safe_planner._looks_like_grand_masters_final_race_day_main_menu(img)
    )
    if (
        grand_masters_final_race_day
        or planner._looks_like_race_day_main_menu_action_layout(img)
    ):
        return planner._race_day_main_menu_decision(
            img,
            policy,
            evidence,
            scenario_final=grand_masters_final_race_day,
        )
    if (
        safe_planner._looks_like_race_day_main_menu(img)
        and not training_check.accepted
    ):
        return planner._race_day_main_menu_decision(
            img,
            policy,
            evidence,
            scenario_final=grand_masters_final_race_day,
        )
    if policy.scenario != "larc" and safe_planner._looks_like_gur_race_entry(img):
        if not policy.allow_enter_race:
            return planner._stop("gur_race:enter_not_allowed", evidence=evidence)
        height, width = img.shape[:2]
        decision = planner._tap(
            "enter_gur_race",
            "gur_race_entry",
            "gur_race.primary_entry",
            (int(width * 0.70), int(height * 0.855)),
            evidence,
        )
        decision["gur_race_verification"] = {
            "source": "gur_race_entry.structured_frame",
            "scenario": "grand_masters",
            "action_id": "gur_race.primary_entry",
            "source_image_sha256": frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest(),
            "single_use": True,
        }
        return decision
    if training_check.accepted:
        return frame.hooks.handoff("ready_training_menu", evidence=evidence)
    return NEXT_CHECK


def _race_detail_confirmation(planner, frame: RaceFrame):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    screen_text = frame.screen_text
    session = frame.session
    race_detail_confirm_text = (
        isinstance(screen_text, dict)
        and isinstance(screen_text.get("primary_hint"), dict)
        and screen_text["primary_hint"].get("screen") == "race_detail_confirm"
    )
    if frame.screen == "race_detail_confirm" or race_detail_confirm_text:
        state = "race_detail_confirm"
        if policy.allow_leave_race_detail and not policy.allow_confirm_race:
            return planner._tap(
                "cancel_unverified_race_confirm",
                state,
                "race_detail.back",
                planner._race_confirm_cancel_point(evidence, img),
                evidence,
            )
        if not policy.allow_confirm_race:
            return planner._stop(
                "race_confirm:confirm_not_allowed",
                route_state=state,
                evidence=evidence,
            )
        has_pending_target = planner._has_pending_target_race(session, evidence)
        exchange = planner._larc_exchange_owner(session, evidence, policy=policy, current_detail=True)
        if exchange is not None:
            button = planner._primary_confirm_button(perception, img) or planner._bottom_center_green_region(img, min_y_ratio=0.66)
            if button is None:
                return planner._stop("race_confirm:no_confirm_button", route_state=state, evidence=evidence)
            return planner._larc_exchange_confirm_tap(state, button, evidence, exchange,
                consume_target=has_pending_target)
        fan_goal_recommendation = planner._pending_fan_goal_recommendation(
            session,
            evidence,
        )
        fan_goal_shortfall = planner._pending_fan_goal_shortfall_selected(
            session,
            evidence,
        )
        custom_scheduled = (
            session.custom_scheduled_race_verification()
            if session is not None
            else None
        )
        scenario_final_page = planner._grand_masters_final_confirmation(
            evidence
        )
        scenario_final_capability = planner._pending_scenario_final_race(
            session,
            evidence,
        )
        wbc_confirmation = planner._wbc_race_confirmation(evidence, img)
        wbc_capability = planner._pending_wbc_hub_race(session, evidence)
        gur_capability = planner._pending_gur_race(session, evidence)
        capability_count = sum(
            (
                int(has_pending_target),
                int(fan_goal_recommendation is not None),
                int(fan_goal_shortfall is not None),
                int(custom_scheduled is not None),
                int(scenario_final_capability is not None),
                int(wbc_capability is not None),
                int(gur_capability is not None),
            )
        )
        if capability_count > 1:
            return planner._stop(
                "race_confirm:ambiguous_session_capability",
                route_state=state,
                evidence=evidence,
            )
        scenario_final_allowed = (
            policy.allow_grand_masters_final_race_confirm is True
            and scenario_final_page is not None
            and scenario_final_capability is not None
        )
        wbc_allowed = wbc_confirmation is not None and wbc_capability is not None
        shortfall_confirmation = planner._fan_goal_shortfall_confirmation(
            evidence,
            fan_goal_shortfall,
            img,
        )
        if fan_goal_shortfall is not None and shortfall_confirmation is None:
            return planner._stop(
                "race_confirm:fan_goal_shortfall_identity_mismatch",
                route_state=state,
                evidence=evidence,
            )
        if (
            not has_pending_target
            and fan_goal_recommendation is None
            and fan_goal_shortfall is None
            and custom_scheduled is None
            and not scenario_final_allowed
            and not wbc_allowed
            and gur_capability is None
        ):
            if policy.allow_leave_race_detail is True:
                return planner._tap(
                    "cancel_unverified_race_confirm",
                    state,
                    "race_detail.back",
                    planner._race_confirm_cancel_point(evidence, img),
                    evidence,
                )
            if (
                scenario_final_page is not None
                and policy.allow_cancel_unverified_grand_masters_final is True
            ):
                return planner._tap(
                    "cancel_unverified_grand_masters_final",
                    state,
                    "race_confirm.grand_masters_final_cancel",
                    planner._race_confirm_cancel_point(evidence, img),
                    evidence,
                )
            return planner._stop(
                "race_confirm:target_verification_required",
                route_state=state,
                evidence=evidence,
            )
        button = planner._primary_confirm_button(perception, img) or planner._bottom_center_green_region(
            img,
            min_y_ratio=0.66,
        )
        if button is None:
            return planner._stop("race_confirm:no_confirm_button", route_state=state, evidence=evidence)
        if scenario_final_allowed and not has_pending_target:
            evidence["scenario_final_verification"] = {
                **scenario_final_capability,
                "confirmation_source": scenario_final_page["source"],
            }
            decision = planner._tap(
                "confirm_grand_masters_final_race",
                state,
                "race_confirm.grand_masters_final",
                button,
                evidence,
            )
            decision["consume_scenario_final_verification"] = True
            return decision
        if wbc_allowed:
            evidence["wbc_hub_verification"] = {
                **wbc_capability,
                "confirmation_source": wbc_confirmation["source"],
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
                "confirmation_source": "race_detail_confirm",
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
        if fan_goal_recommendation is not None:
            evidence["fan_goal_recommendation_verification"] = {
                **fan_goal_recommendation,
                "confirmation_source": "race_detail_confirm",
            }
            decision = planner._tap(
                "confirm_fan_goal_recommended_race",
                state,
                "race_confirm.fan_goal_recommended",
                button,
                evidence,
            )
            decision["consume_fan_goal_recommendation_verification"] = True
            return decision
        if fan_goal_shortfall is not None:
            evidence["fan_goal_shortfall_selected_verification"] = {
                **fan_goal_shortfall,
                "confirmation_source": shortfall_confirmation["source"],
            }
            decision = planner._tap(
                "confirm_fan_goal_shortfall_selected_race",
                state,
                "race_confirm.fan_goal_shortfall_selected",
                button,
                evidence,
            )
            decision["consume_fan_goal_shortfall_selected_verification"] = True
            return decision
        if custom_scheduled is not None:
            from core.auto_trainer.larc_custom_race import match_custom_race_name
            confirm_text = str((screen_text or {}).get("normalized_text", ""))
            if not match_custom_race_name(confirm_text, custom_scheduled):
                if policy.allow_leave_race_detail is True:
                    return planner._tap(
                        "cancel_unverified_race_confirm",
                        state,
                        "race_detail.back",
                        planner._race_confirm_cancel_point(evidence, img),
                        evidence,
                    )
                return planner._stop(
                    "race_confirm:custom_race_identity_mismatch",
                    route_state=state,
                    evidence=evidence,
                )
            evidence["custom_scheduled_race_verification"] = {
                **custom_scheduled,
                "confirmation_source": "race_detail_confirm",
            }
            decision = planner._tap(
                "confirm_custom_scheduled_race",
                state,
                "race_confirm.primary",
                button,
                evidence,
            )
            decision["consume_custom_scheduled_race_verification"] = True
            return decision
        return planner._target_race_confirm_tap(state, button, evidence)
    return NEXT_CHECK
