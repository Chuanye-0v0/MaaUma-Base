"""Build and validate goal completion receipts."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from core.auto_trainer.career_goal_ledger import (
        CareerGoal,
        CareerGoalLedger,
        CountGoalCompletionReceipt,
        CountGoalMainMenuCompletionReceipt,
        NamedGoalCompletionReceipt,
    )


def build_named_goal_completion_receipt(
    hooks,
    *, run_session_id: str, observed_turn: int, active_goal: CareerGoal,
    source_path: str | Path, source_frame_sha256: str, visible_text: str,
    allow_continue_variant: bool = False,
) -> NamedGoalCompletionReceipt:
    hooks._validate_goal(active_goal)
    if (active_goal.goal_kind != "named_race_rank" or active_goal.status != "active"
        or active_goal.target_race_id is None):
        raise hooks.CareerGoalLedgerError("named_goal_completion_active_bound_goal_required")
    if type(visible_text) is not str:
        raise hooks.CareerGoalLedgerError("named_goal_completion_text_invalid")
    normalized = "\n".join(line.strip() for line in hooks.unicodedata.normalize("NFKC", visible_text).strip().splitlines())
    if normalized.splitlines()[-1:] == ["继续"] and allow_continue_variant is not True:
        raise hooks.CareerGoalLedgerError("named_goal_completion_continue_not_verified")
    receipt = hooks.NamedGoalCompletionReceipt(
        run_session_id=run_session_id, observed_turn=observed_turn,
        goal_instance_id=active_goal.goal_instance_id, target_race_id=active_goal.target_race_id,
        grade=active_goal.grade, required_rank=active_goal.required_rank,
        required_count=active_goal.required_count, candidate_race_ids=active_goal.candidate_race_ids,
        source_path=str(hooks.Path(source_path).resolve()),
        source_frame_sha256=source_frame_sha256, normalized_text=normalized,
        normalized_text_sha256=hooks.hashlib.sha256(normalized.encode("utf-8")).hexdigest(), receipt_sha256="",
    )
    material = receipt.to_dict()
    material.pop("receipt_sha256")
    receipt = hooks.replace(receipt, receipt_sha256=hooks._canonical_sha(material))
    hooks._validate_named_goal_completion_receipt(receipt)
    return receipt


def _validate_named_goal_completion_receipt(hooks, receipt: NamedGoalCompletionReceipt) -> None:
    if not isinstance(receipt, hooks.NamedGoalCompletionReceipt):
        raise hooks.CareerGoalLedgerError("named_goal_completion_receipt_required")
    for value in (receipt.run_session_id, receipt.goal_instance_id, receipt.target_race_id, receipt.source_path):
        hooks._require_nonempty_string(value, "named_goal_completion_identity_invalid")
    hooks._require_positive_int(receipt.observed_turn, "observed_turn_invalid")
    hooks._validate_candidate_ids(receipt.candidate_race_ids)
    for value in (receipt.source_frame_sha256,
                  receipt.normalized_text_sha256, receipt.receipt_sha256):
        hooks._require_sha(value, "named_goal_completion_sha_invalid")
    material = receipt.to_dict()
    material.pop("receipt_sha256")
    if hooks._canonical_sha(material) != receipt.receipt_sha256:
        raise hooks.CareerGoalLedgerError("named_goal_completion_receipt_sha_mismatch")
    text = receipt.normalized_text
    if (type(text) is not str
        or hooks.hashlib.sha256(text.encode("utf-8")).hexdigest() != receipt.normalized_text_sha256):
        raise hooks.CareerGoalLedgerError("named_goal_completion_text_sha_mismatch")
    lines = text.splitlines()
    contract = hooks.match_main_menu_named_goal(lines[1]) if len(lines) == 3 else None
    if (len(lines) != 3 or not hooks.is_goal_achievement_title(lines[0]) or lines[2] not in {"完成!", "继续"} or not contract
        or receipt.grade != contract["grade"] or type(receipt.required_rank) is not int
        or receipt.required_rank != contract["required_rank"] or type(receipt.required_count) is not int
        or receipt.required_count != 1
        or receipt.candidate_race_ids != tuple(contract.get("candidate_race_ids", ()))
        or (receipt.target_race_id not in receipt.candidate_race_ids if receipt.candidate_race_ids
            else receipt.target_race_id != contract["target_race_id"])):
        raise hooks.CareerGoalLedgerError("named_goal_completion_contract_mismatch")
    try:
        raw = hooks.Path(receipt.source_path).read_bytes()
    except OSError as exc:
        raise hooks.CareerGoalLedgerError("named_goal_completion_source_missing") from exc
    if not raw or hooks.hashlib.sha256(raw).hexdigest() != receipt.source_frame_sha256:
        raise hooks.CareerGoalLedgerError("named_goal_completion_source_sha_mismatch")


def build_count_goal_completion_receipt(
    hooks,
    *, run_session_id: str, observed_turn: int, active_goal: CareerGoal,
    source_path: str | Path, source_frame_sha256: str, visible_text: str,
    allow_continue_variant: bool = False,
) -> CountGoalCompletionReceipt:
    hooks._validate_goal(active_goal)
    if (active_goal.goal_kind != "graded_race_rank_count" or active_goal.status != "active"
        or active_goal.progress_basis != "verified_lower_bound" or active_goal.deadline_turn is None
        or active_goal.completed_count < active_goal.required_count):
        raise hooks.CareerGoalLedgerError("count_goal_completion_verified_goal_required")
    if type(visible_text) is not str:
        raise hooks.CareerGoalLedgerError("count_goal_completion_text_invalid")
    normalized = "\n".join(line.strip() for line in hooks.unicodedata.normalize("NFKC", visible_text).strip().splitlines())
    if normalized.splitlines()[-1:] == ["继续"] and allow_continue_variant is not True:
        raise hooks.CareerGoalLedgerError("count_goal_completion_continue_not_verified")
    receipt = hooks.CountGoalCompletionReceipt(
        run_session_id=run_session_id, observed_turn=observed_turn,
        goal_instance_id=active_goal.goal_instance_id, grade=active_goal.grade,
        required_rank=active_goal.required_rank, required_count=active_goal.required_count,
        source_path=str(hooks.Path(source_path).resolve()), source_frame_sha256=source_frame_sha256,
        normalized_text=normalized, normalized_text_sha256=hooks.hashlib.sha256(normalized.encode("utf-8")).hexdigest(),
        receipt_sha256="",
    )
    material = receipt.to_dict()
    material.pop("receipt_sha256")
    receipt = hooks.replace(receipt, receipt_sha256=hooks._canonical_sha(material))
    hooks._validate_count_goal_completion_receipt(receipt)
    return receipt


def _validate_count_goal_completion_receipt(hooks, receipt: CountGoalCompletionReceipt) -> None:
    if not isinstance(receipt, hooks.CountGoalCompletionReceipt):
        raise hooks.CareerGoalLedgerError("count_goal_completion_receipt_required")
    for value in (receipt.run_session_id, receipt.goal_instance_id, receipt.source_path):
        hooks._require_nonempty_string(value, "count_goal_completion_identity_invalid")
    hooks._require_positive_int(receipt.observed_turn, "observed_turn_invalid")
    for value in (receipt.source_frame_sha256, receipt.normalized_text_sha256, receipt.receipt_sha256):
        hooks._require_sha(value, "count_goal_completion_sha_invalid")
    material = receipt.to_dict()
    material.pop("receipt_sha256")
    if hooks._canonical_sha(material) != receipt.receipt_sha256:
        raise hooks.CareerGoalLedgerError("count_goal_completion_receipt_sha_mismatch")
    text = receipt.normalized_text
    if type(text) is not str or hooks.hashlib.sha256(text.encode("utf-8")).hexdigest() != receipt.normalized_text_sha256:
        raise hooks.CareerGoalLedgerError("count_goal_completion_text_sha_mismatch")
    lines = text.splitlines()
    contract = hooks.match_main_menu_count_goal(lines[1]) if len(lines) == 3 else None
    if (len(lines) != 3 or not hooks.is_goal_achievement_title(lines[0]) or lines[2] not in {"完成!", "继续"}
        or not contract or receipt.grade != contract["grade"]
        or type(receipt.required_rank) is not int or receipt.required_rank != contract["required_rank"]
        or type(receipt.required_count) is not int or receipt.required_count != contract["required_count"]):
        raise hooks.CareerGoalLedgerError("count_goal_completion_contract_mismatch")
    try:
        raw = hooks.Path(receipt.source_path).read_bytes()
    except OSError as exc:
        raise hooks.CareerGoalLedgerError("count_goal_completion_source_missing") from exc
    if not raw or hooks.hashlib.sha256(raw).hexdigest() != receipt.source_frame_sha256:
        raise hooks.CareerGoalLedgerError("count_goal_completion_source_sha_mismatch")


def _validate_count_main_menu_predecessor(hooks, goal: Mapping[str, object], revision: Mapping[str, object],
                                        prior_view: Mapping[str, object]) -> None:
    error = "count_goal_main_menu_qualifying_result_required"
    prior = next((item for item in prior_view["goals"]
                  if item["goal_instance_id"] == goal["goal_instance_id"]), None)
    view = revision["view"]
    results, prior_results = view["race_results"], prior_view["race_results"]
    if (revision["event_kind"] != "count_race_result" or prior is None
        or goal["goal_kind"] != "graded_race_rank_count" or goal["status"] != "active"
        or goal.get("progress_basis") != "verified_lower_bound" or goal["deadline_turn"] is None
        or goal["completed_count"] not in {goal["required_count"] - 1, goal["required_count"]}
        or prior["status"] != "active" or prior["completed_count"] != goal["completed_count"] - 1
        or any(prior.get(key) != goal.get(key) for key in (
            "goal_kind", "grade", "required_rank", "required_count", "deadline_turn", "progress_basis"))
        or revision["source_sha256"] not in goal["evidence_refs"]
        or revision["source_sha256"] in prior["evidence_refs"]
        or len(results) != len(prior_results) + 1 or results[:-1] != prior_results):
        raise hooks.CareerGoalLedgerError(error)
    result = results[-1]
    if (result["grade"] != goal["grade"] or result["rank"] > goal["required_rank"]
        or result["abstain_reasons"] or result["observed_turn"] != view["observed_turn"]
        or any(item["race_id"] == result["race_id"]
               or item["schedule_packet_sha256"] == result["schedule_packet_sha256"] for item in prior_results)):
        raise hooks.CareerGoalLedgerError(error)


def _count_main_menu_completion_goal(hooks, ledger: CareerGoalLedger) -> CareerGoal:
    active = ledger.active_goals()
    if len(active) != 1 or len(ledger.revisions) < 2:
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_active_goal_required")
    goal = active[0]
    hooks._validate_count_main_menu_predecessor(goal.to_dict(), ledger.revisions[-1], ledger.revisions[-2]["view"])
    return goal


def build_count_goal_main_menu_completion_receipt(
    hooks,
    *, ledger: CareerGoalLedger, anchor: Mapping[str, object], run_session_id: str,
    observed_turn: int, source_path: str | Path, source_frame_sha256: str,
) -> CountGoalMainMenuCompletionReceipt:
    """Bind a main-menu achieved marker to the latest qualifying count result."""
    hooks.CareerGoalLedgerStore().verify_hash_chain(ledger)
    if ledger.run_session_id != run_session_id:
        raise hooks.CareerGoalLedgerError("run_session_mismatch")
    hooks._require_positive_int(observed_turn, "observed_turn_invalid")
    if observed_turn < ledger.observed_turn:
        raise hooks.CareerGoalLedgerError("observed_turn_regression")
    if observed_turn != ledger.observed_turn + 1:
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_next_turn_required")
    goal = hooks._count_main_menu_completion_goal(ledger)
    if not isinstance(anchor, hooks.Mapping):
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_anchor_invalid")
    try:
        source = str(hooks.Path(source_path).resolve())
    except (OSError, TypeError, ValueError) as exc:
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_source_missing") from exc
    receipt = hooks.CountGoalMainMenuCompletionReceipt(
        run_session_id=run_session_id, observed_turn=observed_turn, ledger_revision=ledger.revision,
        ledger_view_sha256=ledger.current_view_sha256, goal_instance_id=goal.goal_instance_id,
        grade=goal.grade, required_rank=goal.required_rank, required_count=goal.required_count,
        deadline_turn=goal.deadline_turn, anchor=hooks._json_copy(anchor),
        source_path=source, source_frame_sha256=source_frame_sha256, receipt_sha256="")
    material = receipt.to_dict()
    material.pop("receipt_sha256")
    receipt = hooks.replace(receipt, receipt_sha256=hooks._canonical_sha(material))
    hooks._validate_count_goal_main_menu_completion_receipt(receipt)
    return receipt


def _validate_count_goal_main_menu_completion_receipt(hooks, receipt: CountGoalMainMenuCompletionReceipt) -> None:
    if not isinstance(receipt, hooks.CountGoalMainMenuCompletionReceipt):
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_receipt_required")
    for value in (receipt.run_session_id, receipt.goal_instance_id, receipt.source_path):
        hooks._require_nonempty_string(value, "count_goal_main_menu_identity_invalid")
    for value in (receipt.observed_turn, receipt.ledger_revision, receipt.required_rank,
                  receipt.required_count, receipt.deadline_turn):
        hooks._require_positive_int(value, "count_goal_main_menu_contract_invalid")
    for value in (receipt.ledger_view_sha256, receipt.source_frame_sha256, receipt.receipt_sha256):
        hooks._require_sha(value, "count_goal_main_menu_sha_invalid")
    material = receipt.to_dict()
    material.pop("receipt_sha256")
    if hooks._canonical_sha(material) != receipt.receipt_sha256:
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_receipt_sha_mismatch")
    anchor = receipt.anchor
    if (not isinstance(anchor, hooks.Mapping) or anchor.get("status") != "verified"
        or anchor.get("basis") != "same_frame_main_menu_header"
        or anchor.get("source_frame_sha256") != receipt.source_frame_sha256
        or "target_race_id" in anchor or "candidate_race_ids" in anchor):
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_anchor_invalid")
    evidence, marker = anchor.get("evidence"), anchor.get("goal_achieved_marker")
    if (not isinstance(evidence, hooks.Mapping) or not isinstance(marker, hooks.Mapping)
        or marker.get("status") != "verified"
        or marker.get("verified") is not True or marker.get("present") is not True
        or marker.get("source_frame_sha256") != receipt.source_frame_sha256
        or type(marker.get("text")) is not str
        or hooks.re.sub(r"\s+", "", hooks.unicodedata.normalize("NFKC", marker["text"])) != "目标达成!"
        or type(marker.get("confidence")) not in (int, float) or not .95 <= marker["confidence"] <= 1
        or type(evidence.get("goal_confidence")) not in (int, float)
        or not .95 <= evidence["goal_confidence"] <= 1):
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_marker_unverified")
    roi, bbox, color = marker.get("roi"), marker.get("bbox"), marker.get("color_evidence")
    if (not isinstance(roi, (list, tuple)) or len(roi) != 4 or any(type(v) is not int for v in roi)
        or list(roi) != [496, 104, 609, 132]
        or not isinstance(bbox, (list, tuple)) or len(bbox) != 4
        or any(type(v) not in (int, float) or not hooks.math.isfinite(v) for v in bbox)
        or not (roi[0] <= bbox[0] < bbox[2] <= roi[2] and roi[1] <= bbox[1] < bbox[3] <= roi[3])):
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_marker_bbox_invalid")
    if (not isinstance(color, hooks.Mapping)
        or set(color) != {"hsv_lower", "hsv_upper", "orange_pixels", "orange_ratio"}
        or color.get("hsv_lower") != [5, 120, 140] or color.get("hsv_upper") != [30, 255, 255]
        or type(color.get("orange_pixels")) is not int or color["orange_pixels"] < 100
        or type(color.get("orange_ratio")) not in (int, float) or not .05 <= color["orange_ratio"] <= .50
        or abs(color["orange_ratio"] - color["orange_pixels"] / ((roi[2] - roi[0]) * (roi[3] - roi[1]))) > 1e-9):
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_marker_color_invalid")
    contract = hooks.match_main_menu_count_goal(evidence.get("goal_text"))
    if (not contract or contract != {"goal_kind": "graded_race_rank_count", "grade": receipt.grade,
        "required_rank": receipt.required_rank, "required_count": receipt.required_count}
        or any(anchor.get(key) != value for key, value in contract.items())
        or any(type(anchor.get(key)) is not int for key in ("required_rank", "required_count", "deadline_turn"))
        or anchor["deadline_turn"] != receipt.deadline_turn):
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_contract_mismatch")
    time, remaining = anchor.get("career_time"), anchor.get("remaining_turns")
    if not isinstance(time, hooks.Mapping):
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_calendar_invalid")
    try:
        calendar_turn = hooks.career_global_turn(stage=time.get("stage"), year_index=time.get("year_index"),
            month=time.get("month"), half=time.get("half"))
    except (hooks.RaceCalendarError, TypeError) as exc:
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_calendar_invalid") from exc
    if (type(time.get("global_turn")) is not int or time["global_turn"] != calendar_turn
        or type(remaining) is not int or not 0 <= remaining <= 99
        or calendar_turn + remaining != receipt.deadline_turn):
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_calendar_invalid")
    try:
        raw = hooks.Path(receipt.source_path).read_bytes()
    except OSError as exc:
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_source_missing") from exc
    if not raw or hooks.hashlib.sha256(raw).hexdigest() != receipt.source_frame_sha256:
        raise hooks.CareerGoalLedgerError("count_goal_main_menu_source_sha_mismatch")
