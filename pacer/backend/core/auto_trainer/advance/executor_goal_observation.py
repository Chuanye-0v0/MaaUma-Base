"""Observed goal summaries, validation and ledger persistence."""
from __future__ import annotations


def _persist_goal_observation(hooks, ctx, review):
    mode = ctx.mode
    screenshot_path = ctx.screenshot_path
    expected_action_id = ctx.expected_action_id
    career_goal_observed_turn = ctx.career_goal_observed_turn
    career_goal_ledger_path = ctx.career_goal_ledger_path
    career_goal_run_session_id = ctx.career_goal_run_session_id
    career_goal_ledger_store = ctx.career_goal_ledger_store
    allow_unbound_goal_summary_continue = ctx.allow_unbound_goal_summary_continue
    packet = ctx.packet
    planner_kwargs = ctx.planner_kwargs
    goal_config_supplied = ctx.goal_config_supplied
    goal_text_order_verified = ctx.goal_text_order_verified
    goal_observation = None
    if (not review.optional_tracking and not review.interrupted and review.completion is None
        and review.animation_pending is None and review.all_goals_confirmation is None):
        try:
            goal_observation = hooks.perceive_goal_page(
                screenshot_path,
                visible_text=packet.visible_text,
                source_frame_sha256=packet.source_image_sha256,
                observed_turn=(
                    career_goal_observed_turn if goal_config_supplied else 1
                ),
                text_order_verified=goal_text_order_verified,
            )
        except hooks.CareerGoalPerceptionError:
            return {
                "performed": False,
                "reason": "career_goal_observation_invalid",
                "decision": {},
                "frame_safety": packet.to_dict(),
            }
    review.summary_exception: dict[str, hooks.Any] | None = None
    if allow_unbound_goal_summary_continue:
        if goal_observation is None:
            return {
                "performed": False,
                "reason": "unbound_goal_summary_not_eligible",
                "decision": {},
                "frame_safety": packet.to_dict(),
            }
        layout = goal_observation.field_evidence.get("layout", {})
        layout_verified = (
            isinstance(layout, hooks.Mapping) and layout.get("verified") is True
        )
        matched_reason = (
            goal_observation.abstain_reasons[0]
            if len(goal_observation.abstain_reasons) == 1
            else None
        )
        review.summary_exception = {
            "matched_reason": matched_reason,
            "observation_sha256": goal_observation.observation_sha256,
            "source_image_sha256": packet.source_image_sha256,
            "layout_verified": layout_verified,
            "expected_action_id": expected_action_id,
            "actual_action_id": None,
            "expected_reason": next(
                (
                    reason
                    for action_id, reason in hooks._UNBOUND_GOAL_SUMMARY_ACTION_PAIRS
                    if action_id == expected_action_id
                ),
                None,
            ),
            "actual_reason": None,
            "ledger_written": False,
        }
        if not (
            packet.text_status == "ok"
            and not packet.errors
            and not packet.dangerous
            and not packet.resource_terms
            and goal_observation.screen == "goal_achievement_result"
            and layout_verified
            and goal_observation.source_frame_sha256
            == packet.source_image_sha256
            and matched_reason
            in {
                "goal_current_row_unsupported",
                "goal_text_order_unverified",
                "goal_remaining_unbound_multi_goal_summary",
            }
            and not goal_observation.is_complete
        ):
            return {
                "performed": False,
                "reason": "unbound_goal_summary_not_eligible",
                "decision": {},
                "frame_safety": packet.to_dict(),
                "goal_summary_exception": review.summary_exception,
            }
    if goal_observation is not None and goal_observation.screen != "unknown":
        if not goal_config_supplied:
            if not allow_unbound_goal_summary_continue:
                return {
                    "performed": False,
                    "reason": "career_goal_persistence_config_required",
                    "decision": {},
                    "frame_safety": packet.to_dict(),
                }
        if goal_config_supplied:
            planner_kwargs["career_goal_observed_turn"] = (
                career_goal_observed_turn
            )
        if goal_observation.is_content_complete and mode == "live":
            ledger_path = hooks.Path(career_goal_ledger_path)
            try:
                ledger = (
                    career_goal_ledger_store.load(
                        ledger_path,
                        expected_run_session_id=career_goal_run_session_id,
                    )
                    if hooks.io_path(ledger_path).exists()
                    else hooks.CareerGoalLedger.empty(
                        career_goal_run_session_id
                    )
                )
                merge = career_goal_ledger_store.merge_observation(
                    ledger,
                    goal_observation,
                )
                if merge.status == "updated":
                    career_goal_ledger_store.write_atomic(
                        ledger_path,
                        merge.ledger,
                    )
                persisted = career_goal_ledger_store.load(
                    ledger_path,
                    expected_run_session_id=career_goal_run_session_id,
                )
            except (hooks.CareerGoalLedgerError, OSError):
                return {
                    "performed": False,
                    "reason": "career_goal_persistence_failed",
                    "decision": {},
                    "frame_safety": packet.to_dict(),
                }
            observation_sha256 = goal_observation.observation_sha256
            bound_to_ledger = any(
                revision.get("source_sha256") == observation_sha256
                for revision in persisted.revisions
            ) or any(
                goal.source_packet_sha256 == observation_sha256
                or observation_sha256 in goal.evidence_refs
                for goal in persisted.goals
            )
            if persisted.revision <= 0 or not bound_to_ledger:
                return {
                    "performed": False,
                    "reason": "career_goal_persistence_failed",
                    "decision": {},
                    "frame_safety": packet.to_dict(),
                }
            planner_kwargs[
                "persisted_career_goal_observation_sha256"
            ] = observation_sha256
            planner_kwargs[
                "persisted_career_goal_ledger_revision"
            ] = persisted.revision
