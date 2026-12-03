"""Goal-card verification and goal-ledger stage dispatch."""
from __future__ import annotations

from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

import numpy as np

from .executor_goal_observation import _persist_goal_observation
from .executor_handoffs import _configure_planner_options, _configure_skill_handoff


@dataclass
class _GoalReview:
    """Goal card and receipts from the current frame, prior to handoff."""

    frame: np.ndarray | None = None
    interrupted: bool = False
    completion: dict | None = None
    animation_pending: dict | None = None
    text: str = ""
    lines: list[str] = field(default_factory=list)
    all_goals_confirmation: dict | None = None
    optional_tracking: bool = False
    summary_exception: dict | None = None
    resume_requested: bool = False


def _run_stage_goal_ledger_and_handoff_args(hooks, self, ctx: SimpleNamespace) -> dict[str, Any] | None:
    review = _GoalReview()
    _read_goal_card(hooks, ctx, review)
    result = _verify_all_goals_confirmation(hooks, ctx, review)
    if result is not None:
        return result
    result = _verify_goal_completion(hooks, ctx, review)
    if result is not None:
        return result
    result = _persist_goal_observation(hooks, ctx, review)
    if result is not None:
        return result
    result = _configure_skill_handoff(hooks, ctx, review)
    if result is not None:
        return result
    _configure_planner_options(hooks, ctx)
    ctx.goal_completion = review.completion
    ctx.goal_animation_pending = review.animation_pending
    ctx.all_goals_confirmation = review.all_goals_confirmation
    ctx.optional_goal_tracking = review.optional_tracking
    ctx.goal_summary_exception = review.summary_exception
    ctx.resume_requested = review.resume_requested
    return None


def _read_goal_card(hooks, ctx, review):
    mode = ctx.mode
    execute = ctx.execute
    scenario = ctx.scenario
    goal_completion_observe_only = ctx.goal_completion_observe_only
    screenshot_path = ctx.screenshot_path
    transition_session = ctx.transition_session
    career_goal_run_session_id = ctx.career_goal_run_session_id
    packet = ctx.packet
    review.frame = hooks.read_image_compat(screenshot_path)
    review.interrupted = bool(
        review.frame is not None
        and hooks.SafeAdvancePlanner._connection_conflict_return_title_button(
            review.frame
        )
        is not None
    )
    review.text = hooks.analyze_screen_text(packet.visible_text)["normalized_text"]
    review.lines = review.text.splitlines()
    # A top-of-screen mission toast may precede the goal card in OCR order.
    # Parse the card's exact title/body section while the safety checks
    # below still inspect the complete original packet and source frame.
    goal_title_index = next((index for index, line in enumerate(review.lines)
        if hooks.is_goal_achievement_title(line, include_career_complete=True)), None)
    if goal_title_index is not None and goal_title_index > 0:
        goal_section = review.lines[goal_title_index:]
        section_structure = (len(goal_section) == 2 or len(goal_section) == 3
            and goal_section[2] in {"完成!", "继续"})
        if section_structure and review.frame is not None:
            section_text = "\n".join(goal_section)
            section_perception = hooks.fuse_perception_with_text(
                hooks.Perception().analyze_image(review.frame), hooks.analyze_screen_text(section_text))
            # The ordinary training HUD also says "目标达成". Only a
            # real completion-card layout may discard a preceding toast;
            # the HUD must remain available to the training/SS reader.
            section_layout = (hooks.SafeAdvancePlanner._goal_achieved_continue_button(
                section_perception, review.frame, goal_layout_only=True) is not None
                or hooks.SafeAdvancePlanner._looks_like_goal_achievement_animation(
                    section_perception, review.frame, goal_layout_only=True))
            if section_layout:
                review.lines, review.text = goal_section, section_text
    review.optional_tracking = goal_completion_observe_only and scenario == "larc"
    if review.optional_tracking:
        # The game owns goal completion. In ordinary L'Arc execution the
        # goal ledger is a report, not permission to press a free Continue.
        card = hooks.fuse_perception_with_text(hooks.Perception().analyze_image(review.frame),
            hooks.analyze_screen_text(review.text)) if review.frame is not None else {}
        card_point = (hooks.SafeAdvancePlanner._goal_achieved_continue_button(card,
            review.frame, goal_layout_only=True)
            if review.frame is not None else None)
        if (card_point is not None and packet.text_status == "ok" and not packet.errors
                and not packet.dangerous and not packet.resource_terms):
            review.completion = {"status":"game_ui_verified" if mode == "live" and execute else "preview",
                "run_session_id":(transition_session.run_session_id if transition_session else career_goal_run_session_id),
                "source_frame_sha256":packet.source_image_sha256,"layout_verified":True,
                "ledger_written":False,"basis":"game_reported_goal_card"}
            if review.lines == ["养成目标达成!", "已达成所有目标!", "继续"]:
                review.all_goals_confirmation = dict(review.completion)
        review.lines = []  # No target-name/ledger reconciliation gates.


def _verify_all_goals_confirmation(hooks, ctx, review):
    mode = ctx.mode
    execute = ctx.execute
    scenario = ctx.scenario
    screenshot_path = ctx.screenshot_path
    transition_session = ctx.transition_session
    career_goal_ledger_path = ctx.career_goal_ledger_path
    career_goal_run_session_id = ctx.career_goal_run_session_id
    career_goal_ledger_store = ctx.career_goal_ledger_store
    packet = ctx.packet
    goal_config_supplied = ctx.goal_config_supplied
    if review.interrupted or review.lines != ["养成目标达成!", "已达成所有目标!", "继续"]:
        return None
    if not goal_config_supplied:
        return {"performed": False, "reason": "career_goal_persistence_config_required",
                "decision": {}, "frame_safety": packet.to_dict()}
    try:
        if (packet.text_status != "ok" or packet.errors or packet.dangerous or packet.resource_terms
            or hooks.hashlib.sha256(hooks.io_path(screenshot_path).read_bytes()).hexdigest() != packet.source_image_sha256
            or review.frame is None or transition_session is None
            or transition_session.run_session_id != career_goal_run_session_id):
            raise hooks.CareerGoalLedgerError("all_goals_confirmation_source_invalid")
        goal_perception = hooks.fuse_perception_with_text(
            hooks.Perception().analyze_image(review.frame), hooks.analyze_screen_text(review.text))
        continue_point = hooks.SafeAdvancePlanner._goal_achieved_continue_button(goal_perception, review.frame)
        if continue_point is None:
            raise hooks.CareerGoalLedgerError("all_goals_confirmation_layout_invalid")
        ledger = career_goal_ledger_store.load(hooks.Path(career_goal_ledger_path),
            expected_run_session_id=career_goal_run_session_id)
        builtin_all_goals = (
            scenario == "larc" and not ledger.goals and ledger.revision == 0
            and transition_session.current_state == "dialogue"
            and transition_session.last_action_id == "safe_advance.goal_achievement_continue"
            and "dialogue" in transition_session.expected_next_states
            and transition_session.action_source_sha256 is not None
            and transition_session.action_source_sha256 != packet.source_image_sha256
        )
        if not builtin_all_goals and (not ledger.goals or ledger.active_goals()
                or any(goal.status != "completed" for goal in ledger.goals)):
            raise hooks.CareerGoalLedgerError("all_goals_confirmation_incomplete")
        review.all_goals_confirmation = {
            "status": ("builtin_verified" if builtin_all_goals else "verified")
                if mode == "live" and execute is True else "preview",
            "run_session_id": ledger.run_session_id,
            "source_frame_sha256": packet.source_image_sha256,
            "normalized_text_sha256": hooks.hashlib.sha256(review.text.encode("utf-8")).hexdigest(),
            "ledger_revision": ledger.revision, "ledger_view_sha256": ledger.current_view_sha256,
            "completed_goal_ids": [goal.goal_instance_id for goal in ledger.goals],
            "layout_verified": True, "ledger_written": False,
        }
    except (hooks.CareerGoalLedgerError, OSError):
        return {"performed": False, "reason": "career_all_goals_confirmation_failed",
                "decision": {}, "frame_safety": packet.to_dict()}


def _verify_goal_completion(hooks, ctx, review):
    mode = ctx.mode
    execute = ctx.execute
    scenario = ctx.scenario
    screenshot_path = ctx.screenshot_path
    career_goal_ledger_path = ctx.career_goal_ledger_path
    career_goal_run_session_id = ctx.career_goal_run_session_id
    career_goal_ledger_store = ctx.career_goal_ledger_store
    packet = ctx.packet
    goal_config_supplied = ctx.goal_config_supplied
    if (review.interrupted or len(review.lines) < 2
            or not hooks.is_goal_achievement_title(review.lines[0])):
        return None
    if not goal_config_supplied:
        return {"performed": False, "reason": "career_goal_persistence_config_required",
                "decision": {}, "frame_safety": packet.to_dict()}
    try:
        animation_without_marker = len(review.lines) == 2
        if (packet.text_status != "ok" or packet.errors or packet.dangerous or packet.resource_terms
            or hooks.hashlib.sha256(hooks.io_path(screenshot_path).read_bytes()).hexdigest() != packet.source_image_sha256
            or not (animation_without_marker or (
                len(review.lines) == 3 and review.lines[2] in {"完成!", "继续"}))
            or review.frame is None):
            raise hooks.CareerGoalLedgerError("goal_completion_source_invalid")
        goal_perception = hooks.fuse_perception_with_text(
            hooks.Perception().analyze_image(review.frame), hooks.analyze_screen_text(review.text))
        continue_variant = len(review.lines) == 3 and review.lines[2] == "继续"
        layout_verified = (
            hooks.SafeAdvancePlanner._goal_achieved_continue_button(goal_perception, review.frame) is not None
            if continue_variant else hooks.SafeAdvancePlanner._looks_like_goal_achievement_animation(goal_perception, review.frame)
        )
        contract = hooks.match_main_menu_named_goal(review.lines[1])
        count_contract = hooks.match_main_menu_count_goal(review.lines[1]) if contract is None else None
        if count_contract is not None:
            contract = count_contract
        builtin_target_id = _builtin_goal_target(hooks, review, scenario)
        if (
            not layout_verified
            and animation_without_marker
            and (contract is not None or builtin_target_id is not None)
        ):
            # Title/known target may render before the stamp and continue
            # control. Do not write completion or stop the whole career.
            return {
                "performed": False,
                "tap_performed": False,
                "reason": "goal_achievement_loading",
                "decision": {
                    "action": "wait",
                    "reason": "goal_achievement_loading",
                    "route_state": "loading",
                    "evidence": {
                        "image": str(screenshot_path),
                        "goal_completion": "waiting_for_stable_layout",
                    },
                },
                "frame_safety": packet.to_dict(),
            }
        if not layout_verified or (
            contract is None and builtin_target_id is None
        ):
            raise hooks.CareerGoalLedgerError("goal_completion_layout_or_contract_invalid")
        ledger_path = hooks.Path(career_goal_ledger_path)
        ledger = career_goal_ledger_store.load(ledger_path, expected_run_session_id=career_goal_run_session_id)
        if builtin_target_id is not None:
            if contract is not None or ledger.goals or ledger.revision != 0:
                raise hooks.CareerGoalLedgerError("builtin_goal_ledger_conflict")
            completion_evidence = {
                "source_frame_sha256": packet.source_image_sha256,
                "normalized_text_sha256": hooks.hashlib.sha256(
                    review.text.encode("utf-8")
                ).hexdigest(),
                "target_id": builtin_target_id,
                "layout_verified": True,
                "layout": (
                    "goal_achievement_continue"
                    if continue_variant
                    else "goal_achievement_animation"
                ),
                "ledger_revision": ledger.revision,
                "ledger_view_sha256": ledger.current_view_sha256,
                "ledger_written": False,
            }
            if animation_without_marker:
                review.animation_pending = {
                    **completion_evidence,
                    "status": "waiting_for_completion_marker",
                }
            else:
                review.completion = {
                    **completion_evidence,
                    "status": (
                        "builtin_verified"
                        if mode == "live" and execute is True
                        else "preview"
                    ),
                }
        else:
            _reconcile_ledger_goal(
                hooks, ctx, review, ledger, ledger_path, contract, count_contract, continue_variant,
                animation_without_marker,
            )
    except (hooks.CareerGoalLedgerError, OSError) as exc:
        return {"performed": False, "reason": "career_goal_completion_failed",
                "error": str(exc), "decision": {}, "frame_safety": packet.to_dict()}


def _builtin_goal_target(hooks, review, scenario):
    builtin_target_id = hooks.TARGET_IDS.get(review.lines[1])
    fan_goal = hooks.re.fullmatch(r"获得([1-9][0-9]*)名粉丝", review.lines[1])
    if builtin_target_id is None and fan_goal is not None:
        builtin_target_id = f"obtain_{fan_goal.group(1)}_fans"
    if builtin_target_id is None and scenario == "larc":
        supporter_goal = hooks.re.fullmatch(r"获得([1-9][0-9]*)点协助者积分", review.lines[1])
        if supporter_goal is not None:
            builtin_target_id = f"larc_obtain_{supporter_goal.group(1)}_supporter_points"
        elif review.lines[1] in hooks.LARC_SYSTEM_GOAL_IDS:
            builtin_target_id = hooks.LARC_SYSTEM_GOAL_IDS[review.lines[1]]
    return builtin_target_id


def _reconcile_ledger_goal(
    hooks, ctx, review, ledger, ledger_path, contract, count_contract, continue_variant,
    animation_without_marker,
):
    mode = ctx.mode
    execute = ctx.execute
    packet = ctx.packet
    screenshot_path = ctx.screenshot_path
    career_goal_ledger_store = ctx.career_goal_ledger_store
    career_goal_run_session_id = ctx.career_goal_run_session_id
    career_goal_observed_turn = ctx.career_goal_observed_turn
    completion_event_kind = "named_goal_completion"
    completion_builder = hooks.build_named_goal_completion_receipt
    record_completion = career_goal_ledger_store.record_named_goal_completion
    if count_contract is not None:
        matching = tuple(goal for goal in ledger.goals
            if goal.goal_kind == "graded_race_rank_count" and goal.grade == contract["grade"]
            and goal.required_rank == contract["required_rank"] and goal.required_count == contract["required_count"]
            and goal.progress_basis == "verified_lower_bound" and goal.deadline_turn is not None
            and goal.completed_count >= goal.required_count)
        completion_event_kind = "count_goal_completion"
        completion_builder = hooks.build_count_goal_completion_receipt
        record_completion = career_goal_ledger_store.record_count_goal_completion
    else:
        candidates = tuple(contract.get("candidate_race_ids", ()))
        matching = tuple(goal for goal in ledger.goals
            if goal.goal_kind == "named_race_rank" and goal.grade == contract["grade"]
            and goal.required_rank == contract["required_rank"] and goal.required_count == 1
            and goal.candidate_race_ids == candidates and goal.target_race_id is not None
            and (goal.target_race_id in candidates if candidates else goal.target_race_id == contract["target_race_id"]))
    if len(matching) != 1:
        raise hooks.CareerGoalLedgerError("goal_completion_goal_ambiguous")
    goal = matching[0]
    completion_evidence = {"source_frame_sha256": packet.source_image_sha256,
        "normalized_text_sha256": hooks.hashlib.sha256(review.text.encode("utf-8")).hexdigest(),
        "goal_instance_id": goal.goal_instance_id, "layout_verified": True,
        "layout": "goal_achievement_continue" if continue_variant else "goal_achievement_animation"}
    if animation_without_marker:
        review.animation_pending = {
            **completion_evidence,
            "status": "waiting_for_completion_marker",
            "ledger_revision": ledger.revision,
        }
    elif goal.status == "completed":
        review.completion = completion_evidence
        completion_event_kinds = {completion_event_kind}
        if count_contract is not None:
            completion_event_kinds.add("count_goal_main_menu_completion")
        prior = next((revision for revision in ledger.revisions
            if revision["event_kind"] in completion_event_kinds
            and revision["source_sha256"] in goal.evidence_refs
            and any(item["goal_instance_id"] == goal.goal_instance_id and item["status"] == "completed"
                    for item in revision["view"]["goals"])), None)
        if prior is None:
            raise hooks.CareerGoalLedgerError("goal_completion_prior_receipt_missing")
        review.completion.update(status="already_persisted", receipt_sha256=prior["source_sha256"],
                               ledger_revision=ledger.revision)
    else:
        review.completion = completion_evidence
        receipt = completion_builder(run_session_id=career_goal_run_session_id,
            observed_turn=career_goal_observed_turn, active_goal=goal, source_path=screenshot_path,
            source_frame_sha256=packet.source_image_sha256, visible_text=review.text,
            allow_continue_variant=continue_variant)
        merge = record_completion(ledger, receipt)
        review.completion.update(status="preview", receipt=receipt.to_dict(), receipt_sha256=receipt.receipt_sha256,
                               ledger_revision=merge.ledger.revision)
        if mode == "live" and execute is True:
            if merge.status == "updated":
                career_goal_ledger_store.write_atomic(ledger_path, merge.ledger)
            persisted = career_goal_ledger_store.load(ledger_path, expected_run_session_id=career_goal_run_session_id)
            if persisted.to_dict() != merge.ledger.to_dict():
                raise hooks.CareerGoalLedgerError("goal_completion_readback_mismatch")
            review.completion["status"] = "persisted"
    if review.completion is not None and (mode != "live" or execute is not True):
        review.completion["status"] = "preview"
