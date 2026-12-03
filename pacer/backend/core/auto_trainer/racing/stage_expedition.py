"""L’Arc retry ownership, reward screens and expedition entry."""
from __future__ import annotations

from .stage_frame import NEXT_CHECK, RaceFrame


def plan(planner, frame: RaceFrame):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    screen_text = frame.screen_text
    session = frame.session
    decision = _clock_retry(planner, frame)
    if decision is not NEXT_CHECK:
        return decision
    decision = _reward_and_loading(planner, frame)
    if decision is not NEXT_CHECK:
        return decision

    # Career choices can retain the race-day HUD and a "race victory"
    # title. Route the actual choice before generic race-scene controls.
    career_text = str((screen_text or {}).get("normalized_text", ""))
    if (policy.scenario == "larc" and not policy.inspection_only
            and not policy.count_reserved_only
            and any(label in career_text for label in
                    ("选项效果", "协助卡事件", "主线事件", "养成优俊少女事件"))
            and planner._looks_like_event_choice_layout(img)):
        return frame.hooks.handoff("event_choice", evidence=evidence)

    if (policy.count_reserved_only and not policy.count_result_persisted
        and planner._looks_like_ranking_list_result(img)):
        # The count owner must persist the exact rank before clearing it.
        return planner._stop("race_result:continue_not_allowed", route_state="race_result", evidence=evidence)
    larc_result_surface = (
        (policy.post_entry_only and not policy.inspection_only and not policy.wbc_only)
        or (session is not None and session.result_transition_pending)
    )
    if policy.scenario == "larc":
        post_race_text = str((screen_text or {}).get("normalized_text", ""))
        if (larc_result_surface
                and not policy.count_reserved_only
                and '恭喜' in post_race_text and '排名表' in post_race_text
                and any(word in post_race_text for word in ('协助者积分','段位','粉丝数'))
                and not any(word in post_race_text for word in ('继续','点击','下一步','前往演出','获得道具','下一页'))
                and planner._race_result_next_button_from_image(img) is None
                and planner._race_result_continue_button(perception, img, screen_text) is None):
            # The points/rank table enters before its continue caption.
            # Only wait in a confirmed result owner; never synthesize a
            # click or treat the underlying stat labels as training.
            evidence['larc_exchange_rank_table_pending']=True
            return {'action':'wait','reason':'larc_exchange_rank_table_loading',
                'route_state':'race_result','evidence':evidence}
        if (larc_result_surface
                and not policy.count_reserved_only and "点击" in post_race_text
                and (frame.hooks.re.search(r"[0-9][0-9,，.]*积分", post_race_text)
                     or ("排名表" in post_race_text and any(w in post_race_text for w in ("段位", "粉丝数", "协助者"))))):
            # Exchange races display a large animated rank; OCR can miss
            # the digit while the points and tap-to-continue are readable.
            hsv = frame.hooks.cv2.cvtColor(frame.hooks.cv2.resize(img, (720, 1280)), frame.hooks.cv2.COLOR_BGR2HSV)
            rank = hsv[650:1030, 80:650]
            gold = (rank[:, :, 0] >= 15) & (rank[:, :, 0] <= 38) & (rank[:, :, 1] > 100) & (rank[:, :, 2] > 180)
            if img.shape[0] > img.shape[1] and gold.mean() > .08:
                evidence["larc_exchange_rank_overlay"] = True
                return planner._continue_observed_result(policy, frame.observed_free_control,
                    (round(img.shape[1]*.5), round(img.shape[0]*.88)), evidence)
    if (policy.scenario=='larc' and larc_result_surface
            and not policy.inspection_only and not policy.count_reserved_only and not policy.wbc_only):
        overlay=planner._larc_rank_points_overlay(img,career_text)
        if overlay is not None:
            if overlay.get('compact_award'):
                if policy.clock_retry_unresolved or (session is not None and session.clock_retry_entry_pending):
                    return {'action':'wait','reason':'clock_retry_outcome_pending',
                            'route_state':'race_result','evidence':evidence}
                overlay['source_image_sha256'] = frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest()
            evidence['larc_rank_points_overlay']=overlay
            return planner._continue_observed_result(policy, frame.observed_free_control,
                (round(img.shape[1]*.5),round(img.shape[0]*.83)), evidence)
        compact=''.join(career_text.split())
        career_dialogue_surface = any(
            word in compact for word in frame.hooks._LARC_OVERLAY_EXCLUDED_CAREER_TERMS
        )
        rank_points_text=(
            not career_dialogue_surface
            and frame.hooks.re.search(r'第[1-9][0-9]*名|(?<![0-9A-Za-z.+-])[1-9][0-9]*第名|(?<![0-9A-Za-z.+-])[1-9][0-9]*名第',compact)
            and frame.hooks.re.search(r'[0-9][0-9,，.]*积分',compact)
        )
        visual_candidate=(
            None
            if career_dialogue_surface
            else planner._larc_rank_points_overlay(img,'',visual_only=True)
        )
        if ((rank_points_text or visual_candidate is not None)
                and planner._portrait_race_result_click_point(perception,img) is None):
            # A rejected foreground award must not fall into a broader
            # stat-table/body detector and become a guessed result tap.
            evidence['larc_rank_points_overlay_unverified']=True
            return {'action':'wait','reason':'race_result_overlay_unverified',
                    'route_state':'race_result','evidence':evidence}
    if ((policy.count_reserved_only and session is not None and session.count_phase == "watching"
         and session.scheduled_entry_consumed is True)
        or (policy.scenario == "larc" and not policy.count_reserved_only)
        or frame.observed_free_control):
        controls = planner._count_portrait_watch_controls(img, policy.visible_text)
        if controls is not None:
            evidence["count_portrait_watch_controls"] = controls
            if controls["skip_point"] is not None and (policy.allow_skip_race_scene or frame.observed_free_control):
                return planner._skip_observed_scene(policy, controls["skip_point"], evidence)
            return {"action": "wait", "reason": "race_scene_running", "route_state": "race_scene", "evidence": evidence}
    if policy.inspection_only:
        error = planner._inspection_context_error(policy, session)
        if error is not None:
            return planner._stop(error, evidence=evidence)
        assert session is not None
        safe = frame.hooks.SafeAdvancePlanner(action_table=planner.action_table)
        if planner._looks_like_training_home_ready_for_race_entry(perception, img, safe):
            if session.inspection_phase == "returned":
                return planner._stop("race_inspection_complete", route_state="ready_main_menu", evidence=evidence)
            if session.inspection_phase == "new":
                height, width = img.shape[:2]
                return planner._tap("enter_race_from_main_menu", "ready_main_menu", "main_menu.race",
                                 (int(width * 0.839), int(height * 0.867)), evidence)
        recommendation = safe._race_recommendation_top_confirm_button(evidence, perception, img)
        if session.inspection_phase == "opened" and recommendation is not None:
            return planner._tap("confirm_race_recommendation_top", "fan_goal_recommendation",
                             "safe_advance.race_recommendation_top_confirm", recommendation, evidence)
        selected = planner._selected_race_card_evidence(img)
        if (session.inspection_phase in {"opened", "confirmed"}
            and planner._looks_like_race_list_postcondition(img,policy.visible_text)):
            evidence["selected_race"] = selected
            evidence["inspection"] = {"eligibility_status": "not_assessed", "selected_race": selected,
                "grade_status": "read" if isinstance(selected,dict) and selected.get("grade") else "unknown"}
            height, width = img.shape[:2]
            return planner._tap("leave_inspected_race_list", "race_list", "race_list.back",
                             (int(width * 0.105), int(height * 0.963)), evidence)
        return planner._stop("race_inspection:screen_unverified", evidence=evidence)

    if "赛事推荐功能" in str((screen_text or {}).get("normalized_text", "")):
        recommendation = frame.hooks.SafeAdvancePlanner._race_recommendation_top_confirm_button(
            evidence, perception, img,
        )
        if recommendation is None:
            return planner._stop("fan_goal_recommendation:confirm_unverified",
                              route_state="fan_goal_recommendation", evidence=evidence)
        if not (policy.allow_enter_race and policy.allow_fan_goal_recommended_race):
            return planner._stop("fan_goal_recommendation:confirm_not_allowed",
                              route_state="fan_goal_recommendation", evidence=evidence)
        return planner._tap("confirm_race_recommendation_top", "fan_goal_recommendation",
                         "safe_advance.race_recommendation_top_confirm", recommendation, evidence)

    if policy.scenario == "larc":
        post_race_text = str((screen_text or {}).get("normalized_text", ""))
        career_dialogue_result_bar = (
            planner._is_career_dialogue_result_bar_text("".join(post_race_text.split()))
            and planner._bottom_center_green_button(perception, img, min_y_ratio=0.72) is None
        )
        if (
            frame.can_handoff_dialogue
            and frame.hooks.SafeAdvancePlanner._looks_like_training_result_dialogue(img)
            and (("主线事件" in post_race_text and "赛后" in post_race_text) or career_dialogue_result_bar)
        ):
            return frame.hooks.handoff("post_race_dialogue", evidence=evidence)
        if policy.allow_skip_race_scene and not policy.count_reserved_only:
            transition = frame.hooks.larc_race_transition_kind(img, evidence)
            if transition is not None:
                evidence["larc_race_transition"] = {"kind": transition}
                return {"action": "wait", "reason": "race_scene_running",
                        "route_state": "race_scene", "evidence": evidence}
        if str((screen_text or {}).get("normalized_text", "")).startswith("获得协助者积分"):
            notification = frame.hooks.plan_larc_explanation(img, evidence)
            if notification is not None:
                observed_reward = (frame.observed_free_control and
                    evidence.get("larc_explanation", {}).get("kind") == "supporter_points_reward")
                return planner._verified_result_notice(policy, observed_reward, notification, evidence)
        from core.auto_trainer.larc_pages import (
            larc_adaptation_warning_button, larc_exchange_schedule_continue_button,
        )
        exchange_continue = larc_exchange_schedule_continue_button(img, evidence)
        if exchange_continue is not None:
            evidence["larc_exchange_schedule"] = {"verified": True}
            return planner._continue_observed_result(policy, frame.observed_free_control, exchange_continue, evidence)
        adaptation_warning = larc_adaptation_warning_button(img, evidence)
        if adaptation_warning is not None:
            evidence["larc_adaptation_warning"] = {"verified": True}
            if policy.allow_leave_race_detail and not policy.allow_confirm_race:
                hsv = frame.hooks.cv2.cvtColor(frame.hooks.cv2.resize(img, (720, 1280)), frame.hooks.cv2.COLOR_BGR2HSV)
                cancel = hsv[810:860, 65:335]
                if frame.hooks.np.mean((cancel[:, :, 1] < 60) & (cancel[:, :, 2] > 175)) > 0.70:
                    return planner._tap("cancel_unverified_race_confirm", "race_detail_confirm",
                                     "race_detail.back", (round(img.shape[1] * 202 / 720), adaptation_warning[1]), evidence)
            exchange = planner._larc_exchange_owner(session, evidence, policy=policy)
            exchange_allowed = exchange is not None and (
                policy.allow_confirm_race or policy.post_entry_only and policy.allow_locked_race_entry)
            if not (exchange_allowed or policy.allow_larc_unupgraded_entry and (policy.allow_confirm_race
                    or policy.post_entry_only and policy.allow_locked_race_entry)):
                return planner._stop("larc_adaptation_warning:confirmation_not_allowed", evidence=evidence)
            decision = planner._tap("confirm_larc_unupgraded_entry", "race_entry_confirm",
                                 "race_confirm.primary", adaptation_warning, evidence)
            if exchange_allowed:
                decision["larc_exchange_verification"] = exchange
                evidence["larc_exchange_adaptation_advice"] = {
                    "incomplete": True, "reason": "普通交流赛继续，未克服难关仅作策略提示。"}
            return decision
    return None


def _clock_retry(planner, frame: RaceFrame):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    screen_text = frame.screen_text
    session = frame.session
    observed_retry = None
    if policy.scenario == "larc":
        if frame.hooks.home_connecting_loading_visible(img, screen_text, frame.perception):
            evidence["screen_text"] = screen_text
            evidence["loading_source"] = "home_connecting_navigation"
            return {"action": "wait", "reason": "loading", "route_state": "loading", "evidence": evidence}
        from core.auto_trainer.transition_wait import career_comic_loading_visible
        if career_comic_loading_visible(img):
            if screen_text is not None:
                evidence["screen_text"] = screen_text
            evidence["loading_source"] = "career_comic_visual"
            return {"action":"wait", "reason":"loading", "route_state":"loading", "evidence":evidence}
    if (policy.scenario == 'larc' and policy.clock_retry_unresolved and policy.post_entry_only
            and not policy.inspection_only and not policy.count_reserved_only
            and frame.hooks.retry_prompt_visible(policy.visible_text)):
        return {'action':'wait','reason':'clock_retry_outcome_pending','route_state':'race_result','evidence':evidence}
    if (policy.scenario=='larc' and policy.allow_clock_retry
            and (policy.allow_debut_retry_entry or policy.allow_result_retry_entry)
            and policy.post_entry_only and not policy.inspection_only and not policy.count_reserved_only
            and session is not None and session.clock_retries_used<5 and not session.clock_retry_declined
            and not frame.hooks.retry_prompt_visible(policy.visible_text)):
        from core.auto_trainer.race_clock_retry import (
            ENTRY_ACTION_ID, result_entry_text, read_result_entry_and_candidate, result_retry_candidate, entry_point,
        )
        if policy.allow_result_retry_entry or result_entry_text(policy.visible_text) is not None:
            entry, candidate = read_result_entry_and_candidate(img, policy.visible_text, ordinary=policy.allow_result_retry_entry)
            if entry is not None:
                if policy.clock_retry_unresolved:
                    return {'action':'wait','reason':'clock_retry_outcome_pending','route_state':'race_result','evidence':evidence}
                if session.clock_retry_entry_pending:
                    return {'action':'wait','reason':'clock_retry_entry_transition','route_state':'race_result','evidence':evidence}
                evidence['clock_retry_entry']=entry
                return planner._tap('open_lost_race_retry','race_result',ENTRY_ACTION_ID,entry_point(entry),evidence)
            if candidate is None:
                # An absent first observation still gets the original
                # candidate re-read; only successful reads are shared.
                candidate = result_retry_candidate(img, policy.visible_text,
                    ordinary=policy.allow_result_retry_entry)
            if candidate is None and policy.allow_result_retry_entry:
                # The strict entry reader may have no rank at all. An
                # identifiable paired result still owns the requested
                # retry decision; do not silently spend that choice on Next.
                candidate = planner._result_retry_page_candidate(img, policy.visible_text)
            if (candidate is not None and candidate.get("rank") == 1
                    and not policy.clock_retry_unresolved and not session.clock_retry_entry_pending):
                evidence["clock_retry_not_needed"] = candidate
                candidate = None
            if candidate is not None:
                if candidate.get('retry_enabled') is False:
                    # A disabled retry is already observed, not unreadable.
                    # Keep pending input ownership; otherwise use only the
                    # existing, separately authorized result continuation.
                    if policy.clock_retry_unresolved:
                        return {'action':'wait','reason':'clock_retry_outcome_pending','route_state':'race_result','evidence':evidence}
                    if session.clock_retry_entry_pending:
                        return {'action':'wait','reason':'clock_retry_entry_transition','route_state':'race_result','evidence':evidence}
                    evidence['clock_retry_disabled'] = candidate
                else:
                    # An enabled or unresolved retry still needs fresh
                    # observation, never a guessed tap or a silent Next.
                    evidence['clock_retry_entry_unverified'] = candidate
                    return {'action':'wait', 'reason':'clock_retry_entry_unverified',
                            'route_state':'race_result', 'evidence':evidence}
    if (policy.scenario == "larc" and (policy.clock_retry_remaining is not None or not policy.allow_clock_retry)
            and policy.post_entry_only and not policy.inspection_only and not policy.count_reserved_only
            and session is not None and frame.hooks.retry_prompt_visible(policy.visible_text)):
        from core.auto_trainer.race_clock_retry import decline_retry, read_retry, decline_point
        observed_retry = frame.hooks._current_clock_retry(img, policy.visible_text,
            allow_stock_reobserve=policy.clock_retry_remaining is not None) if policy.allow_clock_retry else None
        if (not policy.allow_clock_retry or observed_retry is None
                or observed_retry.get("free") is not True and policy.clock_retry_remaining is not None and policy.clock_retry_remaining <= 0):
            decline = decline_retry(img, policy.visible_text)
            if decline is not None:
                evidence["clock_retry_decline"] = decline
                evidence["clock_retry_decline_reason"] = ("disabled" if not policy.allow_clock_retry
                    else "unavailable" if observed_retry is None else "career_budget_exhausted")
                return planner._tap("cancel_clock_retry", "race_result", "safe_advance.clock_retry_cancel",
                    decline_point(decline), evidence)
    if (policy.scenario == "larc" and policy.allow_clock_retry and policy.post_entry_only
            and not policy.inspection_only and not policy.count_reserved_only
            and session is not None and frame.hooks.retry_prompt_visible(policy.visible_text)):
        from core.auto_trainer.race_clock_retry import ACTION_ID, read_retry, retry_point
        proof = observed_retry if policy.clock_retry_remaining is not None else read_retry(img, policy.visible_text)
        if proof is None:
            return planner._stop("clock_retry_unavailable", evidence=evidence)
        evidence["clock_retry"] = proof
        if session.clock_retries_used >= 5:
            return planner._stop("clock_retry_limit", evidence=evidence)
        if (session.last_clock_retry_remaining is not None
                and proof["remaining"] >= session.last_clock_retry_remaining):
            return {"action": "wait", "reason": "clock_retry_transition", "route_state": "race_result", "evidence": evidence}
        return planner._tap("retry_lost_race", "race_result", ACTION_ID, retry_point(proof), evidence)
    return NEXT_CHECK


def _reward_and_loading(planner, frame: RaceFrame):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    screen_text = frame.screen_text
    session = frame.session
    if screen_text is not None:
        evidence["screen_text"] = screen_text
        reward_text = str(screen_text.get("normalized_text", ""))
        if (policy.scenario == "larc" and policy.post_entry_only
                and "加载中" in reward_text and planner._looks_like_loading(img)):
            return {"action": "wait", "reason": "loading", "route_state": "loading", "evidence": evidence}
        if ((policy.allow_result_continue or frame.observed_free_control) and not policy.count_reserved_only
                and all(label in reward_text for label in ("奖杯陈列室", "关闭"))):
            close = frame.hooks.SafeAdvancePlanner._trophy_reward_close_button(img)
            if close is not None:
                if not policy.allow_result_continue:
                    planner._bind_observed_free_control(evidence, "safe_advance.trophy_reward_close")
                return planner._tap("close_trophy_reward", "race_result", "safe_advance.trophy_reward_close", close, evidence)
        if screen_text.get("dangerous"):
            return planner._stop("resource_prompt", evidence=evidence)
        reward_lines = {line.strip() for line in reward_text.splitlines() if line.strip()}
        if (
            policy.scenario == "larc"
            and (policy.allow_result_continue or policy.allow_skip_race_scene or frame.observed_free_control)
            and not policy.count_reserved_only
            and not policy.inspection_only
            and "记录" in reward_lines
            and "关闭" in reward_lines
            and not any(term in reward_text for term in ("赛事一览", "赛事详情", "参赛确认", "是否参加", "取消", "重新挑战"))
        ):
            close = frame.hooks.SafeAdvancePlanner._announcement_close_button(img)
            if close is not None:
                if not (policy.allow_result_continue or policy.allow_skip_race_scene):
                    planner._bind_observed_free_control(evidence, "safe_advance.announcement_close")
                return planner._tap("close_story_record_modal", "modal", "safe_advance.announcement_close", close, evidence)

        if (policy.scenario == "larc"
                and "".join(reward_text.split()) == "日期变化日期发生了变化确定"):
            if not (policy.allow_result_continue or policy.allow_confirm_race or policy._confirmed_live_ordinary_route):
                return planner._stop("date_change:confirm_not_allowed", evidence=evidence)
            # Reuse the existing exact system-modal handler and button
            # geometry. This is not authorization for a generic confirm.
            date_decision=frame.hooks.SafeAdvancePlanner().plan(frame.path,scenario="larc",visible_text=policy.visible_text)
            if date_decision.get("tap",{}).get("coordinate_name")=="safe_advance.date_change_confirm":
                return {**date_decision,"route_state":"safe_modal"}
            return planner._stop("date_change:control_unverified",evidence=evidence)

        if "连接中" in {
            line.strip()
            for line in str(screen_text.get("normalized_text", "")).splitlines()
        }:
            if frame.hooks.SafeAdvancePlanner._is_account_login_conflict_text(reward_text):
                return planner._stop("account_login_conflict", evidence=evidence)
            if frame.hooks.SafeAdvancePlanner._connection_conflict_return_title_button(img) is not None:
                return planner._stop("connection_conflict", evidence=evidence)
            # A loading foreground may retain stale race-list labels/badges.
            # It authorizes waiting only, never a background tap.
            return {
                "action": "wait",
                "reason": "loading",
                "route_state": "loading",
                "evidence": evidence,
            }
        if frame.hooks.SafeAdvancePlanner._is_account_login_conflict_text(reward_text):
            return planner._stop("account_login_conflict", evidence=evidence)

    if policy.scenario == "larc":
        reward_footer = planner._larc_reward_footer(img, policy.visible_text)
        if reward_footer is not None:
            # Reward sections can leave the generic perception button list
            # empty. Recognize the page before the rank-animation fallback,
            # then use only a control located in this frame's footer.
            evidence["larc_reward_footer"] = {
                **reward_footer,
                "source_image_sha256": frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest(),
            }
            point = reward_footer["point"]
            if point is None and (policy.allow_result_continue or frame.observed_free_control):
                return {"action": "wait", "reason": "race_result_controls_loading",
                        "route_state": "race_result", "evidence": evidence}
            return planner._continue_observed_result(policy, frame.observed_free_control, point, evidence)
        if session is not None and session.result_transition_pending:
            point = planner._pending_rank_overlay_point(img, str((screen_text or {}).get("normalized_text", "")),
                result_owned=(policy.post_entry_only and not policy.inspection_only
                    and not policy.count_reserved_only and not policy.wbc_only))
            if point is not None:
                evidence["pending_rank_overlay"] = {"rank": None, "navigation_only": True}
                return planner._continue_observed_result(policy, frame.observed_free_control, point, evidence)
        if policy.post_entry_only and planner._looks_like_blue_white_transition(img):
            # Blank striped wipes can produce punctuation from OCR and a
            # spurious blue G1 badge; they are not a selectable race list.
            return {"action": "wait", "reason": "loading",
                    "route_state": "loading", "evidence": evidence}
        if (policy.post_entry_only and screen_text is not None
                and not str(screen_text.get("normalized_text", "")).strip()
                and planner._looks_like_loading(img)):
            # Race animation flashes match the existing loading detector,
            # but generic list perception can otherwise stop first.
            return {"action": "wait", "reason": "loading",
                    "route_state": "loading", "evidence": evidence}
        from core.auto_trainer.larc_control_wait import modal_content_pending
        if modal_content_pending(img):
            return {"action": "wait", "reason": "race_modal_content_loading",
                    "route_state": "loading", "evidence": evidence}
    return NEXT_CHECK
