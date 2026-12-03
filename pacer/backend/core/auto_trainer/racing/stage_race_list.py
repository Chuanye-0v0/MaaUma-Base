"""Race-list evidence, selection and fan-goal checks."""
from __future__ import annotations

from dataclasses import dataclass

from .stage_frame import NEXT_CHECK, RaceFrame
from . import stage_race_entry as _entry


@dataclass(frozen=True)
class RaceListEvidence:
    is_visual_race_list: bool
    text_verified_race_list: bool
    positive_non_goal_race: bool
    positive_target_race: bool
    looks_like_race_list: bool
    selected_race: dict | None
    selected_grade: str | None
    normalized_screen_text: str
    fan_shortfall_list: bool
    fan_shortfall_candidate: dict | None
    fan_goal_recommendation: dict | None
    locked_target_verification: dict | None


def plan(planner, frame: RaceFrame, state):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    session = frame.session
    early_preview_actions = state.early_preview_actions
    safe_planner = state.safe_planner
    is_visual_race_list = state.is_visual_race_list
    early_selected_race_card = state.early_selected_race_card
    early_race_list_title = state.early_race_list_title
    early_text_verified_race_list = state.early_text_verified_race_list
    positive_non_goal_race = planner._looks_like_non_goal_graded_selected_race(img)
    positive_target_race = planner._looks_like_target_race_list(img)
    selected_race_candidate = early_selected_race_card
    text_verified_race_list = early_text_verified_race_list
    looks_like_race_list = (
        is_visual_race_list or positive_target_race or early_race_list_title
    )
    selected_race = selected_race_candidate if looks_like_race_list else None
    if policy.count_reserved_only and selected_race is not None:
        if planner.count_card_reader is None:
            return planner._stop("count_race:selected_identity_required", evidence=evidence)
        try:
            card = planner.count_card_reader(frame.path)
            if (card.get("source_frame_sha256") != frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest()
                or session is None or card.get("race_id") not in session.planned_race_ids
                or card.get("grade") != selected_race.get("grade")):
                raise ValueError("selected_card_mismatch")
        except ValueError as exc:
            return planner._stop(f"count_race:{exc}", evidence=evidence)
        evidence["count_selected_card"] = card
        selected_race = {**selected_race, "race_id": card["race_id"],
                         "source_image_sha256": card["source_frame_sha256"]}
    if text_verified_race_list:
        evidence["race_list_text_verification"] = {
            "source": "screen_text.exact_title_and_selected_grade_badge",
            "title": "赛事一览",
        }
    if selected_race is not None:
        evidence["selected_race"] = selected_race
    decision = _scheduled_race_selection(planner, frame, looks_like_race_list)
    if decision is not NEXT_CHECK:
        return decision
    selected_grade = selected_race.get("grade") if isinstance(selected_race, dict) else None
    normalized_screen_text = "".join(
        str(evidence.get("screen_text", {}).get("normalized_text", "")).split()
    )
    fan_shortfall_list, fan_shortfall_candidate = (
        planner._fan_goal_shortfall_candidate_evidence(img, selected_race)
        if looks_like_race_list
        and (
            "参赛条件剩余" in normalized_screen_text
            or "达成条件剩余" in normalized_screen_text
        )
        else (False, None)
    )
    # The ordinary fan-shortfall list has its own proof and must not spend
    # another localized OCR pass trying to classify the older 3000-fan
    # recommendation card.
    fan_goal_recommendation = (
        None
        if fan_shortfall_list
        else (
            planner._fan_goal_recommended_race_evidence(evidence, img)
            if looks_like_race_list
            else None
        )
    )
    locked_target_verification = (
        session.locked_target_race_verification()
        if (
            policy.allow_locked_race_entry is True
            and session is not None
        )
        else None
    )
    listing = RaceListEvidence(
        is_visual_race_list=is_visual_race_list,
        text_verified_race_list=text_verified_race_list,
        positive_non_goal_race=positive_non_goal_race,
        positive_target_race=positive_target_race, looks_like_race_list=looks_like_race_list,
        selected_race=selected_race, selected_grade=selected_grade,
        normalized_screen_text=normalized_screen_text, fan_shortfall_list=fan_shortfall_list,
        fan_shortfall_candidate=fan_shortfall_candidate,
        fan_goal_recommendation=fan_goal_recommendation,
        locked_target_verification=locked_target_verification,
    )
    decision = _leave_or_reject_list(planner, frame, listing)
    if decision is not NEXT_CHECK:
        return decision
    decision = _fan_goal_entry(planner, frame, listing)
    if decision is not NEXT_CHECK:
        return decision
    scenario_final_capability = planner._pending_scenario_final_race(
        session,
        evidence,
    )
    decision = _visible_goal_or_participants(
        planner, frame, listing, scenario_final_capability, early_preview_actions,
    )
    if decision is not NEXT_CHECK:
        return decision
    decision = _entry._portrait_or_home(planner, frame, safe_planner)
    if decision is not NEXT_CHECK:
        return decision
    decision = _entry._race_modal(planner, frame, safe_planner)
    if decision is not NEXT_CHECK:
        return decision
    decision = _entry._participant_list(
        planner, frame, safe_planner, listing, early_preview_actions,
    )
    if decision is not NEXT_CHECK:
        return decision
    decision = _entry._race_list_entry(planner, frame, listing, scenario_final_capability)
    if decision is not NEXT_CHECK:
        return decision
    return None


def _scheduled_race_selection(planner, frame: RaceFrame, looks_like_race_list):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    session = frame.session
    if policy.scenario == "larc" and policy.allow_first_win_rescue and looks_like_race_list:
        from core.auto_trainer.larc_first_win import selected_first_win_candidate
        if selected_first_win_candidate(img, (frame.screen_text or {}).get("normalized_text")):
            entry = planner._bottom_center_green_button(perception, img, min_y_ratio=.78)
            if policy.allow_enter_race and entry is not None:
                decision = planner._tap("enter_selected_first_win_race", "race_list",
                    "race_list.primary_entry", entry, evidence)
                decision["target_race_verification"] = {
                    "source": "race_list.current_first_win_requirement", "grade": "MAIDEN",
                    "source_image_sha256": frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest(),
                }
                return decision
    if (
        policy.scenario == "larc"
        and policy.allow_larc_custom_scheduled_race
        and isinstance(policy.custom_target_race, dict)
        and looks_like_race_list
        and frame.screen != "race_participant_list"
    ):
        from core.auto_trainer.larc_custom_race import inspect_race_list_for_custom_target
        custom_match = inspect_race_list_for_custom_target(
            img, policy.custom_target_race, planner._fan_shortfall_regions_reader
        )
        evidence["custom_race_inspection"] = custom_match
        height, width = img.shape[:2]
        if custom_match.get("status") == "selected_match":
            entry = (
                planner._bottom_center_green_button(perception, img, min_y_ratio=0.78)
                or planner._bottom_center_green_region(img, min_y_ratio=0.82)
            )
            if policy.allow_enter_race and entry is not None:
                decision = planner._tap(
                    "enter_custom_scheduled_race",
                    "race_list",
                    "race_list.primary_entry",
                    entry,
                    evidence,
                )
                decision["custom_scheduled_race_verification"] = {
                    **policy.custom_target_race,
                    "matched_text": custom_match.get("matched_text"),
                    "source": "race_list.custom_scheduled_selected_card",
                    "action_id": "race_list.primary_entry",
                    "source_image_sha256": frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest(),
                    "single_use": True,
                }
                return decision
            if policy.allow_leave_race_list:
                return planner._tap(
                    "leave_unavailable_custom_scheduled_race_list",
                    "race_list",
                    "race_list.back",
                    (int(width * 0.105), int(height * 0.963)),
                    evidence,
                )
        elif custom_match.get("status") == "unselected_match":
            center = custom_match["card_center"]
            return planner._tap(
                "select_custom_scheduled_race_card",
                "race_list",
                "race_list.select_custom_card",
                (int(center[0]), int(center[1])),
                evidence,
            )
        elif custom_match.get("status") == "not_visible":
            viewport_sha256 = planner._race_list_viewport_sha256(img)
            if (
                session is not None
                and len(session.race_list_scan_viewports) < 2
                and viewport_sha256 not in session.race_list_scan_viewports
            ):
                evidence["race_list_scan"] = {
                    "source": "race_list.viewport_pixels",
                    "viewport_sha256": viewport_sha256,
                    "scan_index": len(session.race_list_scan_viewports) + 1,
                    "max_scans": 2,
                }
                return {
                    "action": "swipe",
                    "reason": "scan_race_list_for_visible_g1",
                    "route_state": "race_list",
                    "gesture": {
                        "coordinate_name": "race_list.scan_for_visible_g1",
                        "x1": int(round(width * 0.50)),
                        "y1": int(round(height * 0.76)),
                        "x2": int(round(width * 0.50)),
                        "y2": int(round(height * 0.55)),
                        "duration_ms": 450,
                        "scaled": False,
                        "direction": "up",
                    },
                    "evidence": evidence,
                }
            if policy.allow_leave_race_list:
                return planner._tap(
                    "leave_unavailable_custom_scheduled_race_list",
                    "race_list",
                    "race_list.back",
                    (int(width * 0.105), int(height * 0.963)),
                    evidence,
                )
        else:
            return planner._stop(
                "custom_race:list_ocr_unreadable",
                route_state="race_list",
                evidence=evidence,
            )
    return NEXT_CHECK


def _leave_or_reject_list(planner, frame: RaceFrame, listing):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    session = frame.session
    if (
        policy.allow_leave_race_list is True
        and listing.fan_shortfall_list
        and listing.fan_shortfall_candidate is None
        and "暂无可以参加的比赛" in listing.normalized_screen_text
        and listing.text_verified_race_list
        and (
            session is None
            or (
                not session.scheduled_binding_active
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
            )
        )
    ):
        height, width = img.shape[:2]
        return planner._tap(
            "leave_empty_fan_goal_shortfall_race_list",
            "race_list",
            "race_list.back",
            (int(width * 0.105), int(height * 0.963)),
            evidence,
        )
    if (
        policy.allow_leave_race_list is True
        and policy.allow_enter_race is False
        and policy.allow_confirm_race is False
        and frame.screen == "race_participant_list"
        and listing.text_verified_race_list
        and "赛事一览" in {
            line.strip()
            for line in str((frame.screen_text or {}).get("normalized_text", "")).splitlines()
        }
        and listing.selected_grade in {"G2", "G3", "OPEN"}
        and listing.fan_goal_recommendation is None
        and not listing.fan_shortfall_list
        and (
            session is None
            or (
                not session.scheduled_binding_active
                and all(pending is None for pending in (
                    session.pending_target_race,
                    session.pending_locked_target_race,
                    session.pending_scenario_final_race,
                    session.pending_fan_goal_recommendation,
                    session.pending_fan_goal_shortfall_selected,
                    session.pending_wbc_hub_race,
                    session.pending_gur_race,
                ))
            )
        )
    ):
        height, width = img.shape[:2]
        return planner._tap(
            "leave_selected_non_g1_race_list", "race_list", "race_list.back",
            (int(width * 0.105), int(height * 0.963)), evidence,
        )
    if (
        policy.allow_leave_race_list
        and not policy.allow_enter_race
        and listing.is_visual_race_list
        and listing.fan_goal_recommendation is not None
    ):
        height, width = img.shape[:2]
        return planner._tap(
            "leave_fan_goal_recommendation_list",
            "race_list",
            "race_list.back",
            (int(width * 0.105), int(height * 0.963)),
            evidence,
        )
    if (
        policy.allow_leave_race_list
        and policy.allow_leave_unverified_g1_race_list
        and not policy.allow_enter_race
        and listing.looks_like_race_list
        and listing.selected_grade == "G1"
    ):
        height, width = img.shape[:2]
        return planner._tap(
            "leave_unverified_g1_race_list",
            "race_list",
            "race_list.back",
            (int(width * 0.105), int(height * 0.963)),
            evidence,
        )
    if (
        policy.allow_leave_race_list
        and listing.locked_target_verification is None
        and not listing.positive_target_race
        and listing.fan_goal_recommendation is None
        and not listing.fan_shortfall_list
        and frame.screen != "race_participant_list"
        and (listing.is_visual_race_list or listing.text_verified_race_list)
        and listing.selected_grade in {"G2", "G3", "OPEN"}
    ):
        height, width = img.shape[:2]
        return planner._tap(
            "leave_selected_non_g1_race_list",
            "race_list",
            "race_list.back",
            (int(width * 0.105), int(height * 0.963)),
            evidence,
        )
    if (
        frame.screen != "race_participant_list"
        and listing.is_visual_race_list
        and listing.positive_non_goal_race
        and listing.positive_target_race
    ):
        return planner._stop(
            "race_list:target_non_goal_conflict",
            route_state="race_list",
            evidence=evidence,
        )
    return NEXT_CHECK


def _fan_goal_entry(planner, frame: RaceFrame, listing):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    perception = frame.perception
    session = frame.session
    if (
        policy.allow_fan_goal_recommended_race is True
        and listing.fan_goal_recommendation is not None
        and listing.selected_grade == "G1"
    ):
        entry = (
            planner._bottom_center_green_button(
                perception,
                img,
                min_y_ratio=0.78,
            )
            or planner._bottom_center_green_region(
                img,
                min_y_ratio=0.82,
            )
        )
        if entry is not None:
            decision = planner._tap(
                "enter_fan_goal_recommended_race",
                "race_list",
                "race_list.fan_goal_recommended_entry",
                entry,
                evidence,
            )
            decision["fan_goal_recommendation_verification"] = {
                **listing.fan_goal_recommendation,
                "source_image_sha256": frame.hooks.hashlib.sha256(
                    frame.path.read_bytes()
                ).hexdigest(),
                "action_id": "race_list.fan_goal_recommended_entry",
                "single_use": True,
            }
            return decision
    if (listing.fan_shortfall_list and policy.return_fan_shortfall_to_home
            and "赛事一览" in listing.normalized_screen_text
            and not policy.allow_fan_goal_recommended_race
            and not policy.count_reserved_only
            and (session is None or (not session.scheduled_binding_active and all(
                pending is None for pending in (
                    session.pending_target_race, session.pending_scenario_final_race,
                    session.pending_fan_goal_recommendation, session.pending_fan_goal_shortfall_selected,
                    session.pending_wbc_hub_race, session.pending_gur_race))))):
        # No race has been submitted by opening this list. Return the
        # ordinary turn to its training/SS owner instead of treating the
        # closed supplemental-race switch as a fatal route error.
        height, width = img.shape[:2]
        return planner._tap("leave_fan_goal_shortfall_race_list", "race_list", "race_list.back",
            (int(width * 0.105), int(height * 0.963)), evidence)
    if (
        policy.scenario == "larc"
        and policy.allow_leave_race_list is True
        and listing.looks_like_race_list
        and "赛事一览" in listing.normalized_screen_text
        and not policy.allow_larc_custom_scheduled_race
        and not policy.allow_fan_goal_recommended_race
        and not policy.allow_first_win_rescue
        and not policy.allow_select_visible_g1
        and not policy.count_reserved_only
        and listing.locked_target_verification is None
        and not listing.positive_target_race
        and (
            session is None
            or (
                not session.scheduled_binding_active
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
            )
        )
    ):
        height, width = img.shape[:2]
        leave_reason = (
            "leave_unverified_g1_race_list"
            if listing.selected_grade == "G1"
            else "leave_selected_non_g1_race_list"
        )
        return planner._tap(
            leave_reason,
            "race_list",
            "race_list.back",
            (int(width * 0.105), int(height * 0.963)),
            evidence,
        )
    if listing.fan_shortfall_list and not (
        policy.count_reserved_only and listing.selected_race is not None
    ):
        if not (
            policy.allow_enter_race
            and policy.allow_fan_goal_recommended_race
        ):
            return planner._stop(
                "fan_goal_shortfall:entry_not_allowed",
                route_state="race_list",
                evidence=evidence,
            )
        if (
            listing.fan_shortfall_candidate is None
            or (
                session is not None
                and (
                    session.scheduled_binding_active
                    or any(
                        pending is not None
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
                )
            )
        ):
            return planner._stop(
                "fan_goal_shortfall:candidate_unverified",
                route_state="race_list",
                evidence=evidence,
            )
        evidence["fan_goal_shortfall_candidate"] = listing.fan_shortfall_candidate
        if not listing.fan_shortfall_candidate["selected"]:
            center = listing.fan_shortfall_candidate["card_center"]
            return planner._tap(
                "select_fan_goal_shortfall_candidate",
                "race_list",
                "race_list.fan_goal_shortfall_candidate",
                (int(center[0]), int(center[1])),
                evidence,
            )
        entry = planner._bottom_center_green_button(
            perception,
            img,
            min_y_ratio=0.78,
        )
        if entry is None:
            return planner._stop(
                "fan_goal_shortfall:entry_unverified",
                route_state="race_list",
                evidence=evidence,
            )
        decision = planner._tap(
            "enter_fan_goal_shortfall_selected_race",
            "race_list",
            "race_list.fan_goal_shortfall_selected_entry",
            entry,
            evidence,
        )
        decision["fan_goal_shortfall_selected_verification"] = {
            **listing.fan_shortfall_candidate,
            "source": "race_list.fan_goal_shortfall_selected_card",
            "source_image_sha256": frame.hooks.hashlib.sha256(frame.path.read_bytes()).hexdigest(),
            "action_id": "race_list.fan_goal_shortfall_selected_entry",
            "single_use": True,
        }
        return decision
    return NEXT_CHECK


def _visible_goal_or_participants(
    planner, frame: RaceFrame, listing, scenario_final_capability, early_preview_actions,
):
    policy = frame.policy
    img = frame.img
    evidence = frame.evidence
    session = frame.session
    if (
        policy.allow_select_visible_g1
        and listing.locked_target_verification is None
        and scenario_final_capability is None
        and (
            listing.is_visual_race_list
            or listing.positive_target_race
            or listing.text_verified_race_list
        )
        and listing.selected_grade != "G1"
        and (session is None or not session.scheduled_binding_active)
    ):
        visible_g1 = planner._visible_g1_race_candidate(img)
        if visible_g1 is not None:
            evidence["visible_g1_candidate"] = visible_g1
            center = visible_g1["center"]
            return planner._tap(
                "select_visible_g1_candidate",
                "race_list",
                "race_list.visible_g1_candidate",
                (int(center[0]), int(center[1])),
                evidence,
            )
        if policy.allow_scan_race_list_for_g1:
            if session is None:
                return planner._stop(
                    "race_list_scan:session_required",
                    route_state="race_list",
                    evidence=evidence,
                )
            viewport_sha256 = planner._race_list_viewport_sha256(img)
            if viewport_sha256 in session.race_list_scan_viewports:
                return planner._stop(
                    "race_list_scan:viewport_repeated",
                    route_state="race_list",
                    evidence=evidence,
                )
            if len(session.race_list_scan_viewports) >= 2:
                return planner._stop(
                    "race_list_scan:limit_reached",
                    route_state="race_list",
                    evidence=evidence,
                )
            evidence["race_list_scan"] = {
                "source": "race_list.viewport_pixels",
                "viewport_sha256": viewport_sha256,
                "scan_index": len(session.race_list_scan_viewports) + 1,
                "max_scans": 2,
            }
            return {
                "action": "swipe",
                "reason": "scan_race_list_for_visible_g1",
                "route_state": "race_list",
                "gesture": {
                    "coordinate_name": "race_list.scan_for_visible_g1",
                    "x1": int(round(img.shape[1] * 0.50)),
                    "y1": int(round(img.shape[0] * 0.76)),
                    "x2": int(round(img.shape[1] * 0.50)),
                    "y2": int(round(img.shape[0] * 0.55)),
                    "duration_ms": 450,
                    "scaled": False,
                    "direction": "up",
                },
                "evidence": evidence,
            }
    if (
        policy.allow_leave_race_list
        and listing.fan_goal_recommendation is None
        and scenario_final_capability is None
        and frame.screen != "race_participant_list"
        and listing.is_visual_race_list
        and listing.selected_grade != "G1"
    ):
        if listing.positive_non_goal_race:
            height, width = img.shape[:2]
            return planner._tap(
                "leave_non_goal_race_list",
                "race_list",
                "race_list.back",
                (int(width * 0.105), int(height * 0.963)),
                evidence,
            )
        if not listing.positive_target_race:
            return planner._stop(
                "race_list:leave_not_confirmed_non_goal",
                route_state="race_list",
                evidence=evidence,
            )
    if (
        listing.positive_non_goal_race
        and listing.looks_like_race_list
        and scenario_final_capability is None
        and not any(cue in frame.current_text for cue in ("加载中", "小姐的建议", "实况"))
    ):
        return planner._stop("race_list:no_goal_race_candidate", route_state="race_list", evidence=evidence)
    if (
        frame.screen == "race_participant_list"
        and not listing.looks_like_race_list
        and early_preview_actions is None
    ):
        return _entry.enter_participants(planner, frame)
    return NEXT_CHECK
