"""Project verified race schedules, ledger revisions and calendar entries."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from core.auto_trainer.race_calendar import RaceCalendar


def _build_career_race_view(
    hooks,
    run_dir: Path,
    turn_index: int,
) -> dict[str, Any]:
    required = (
        run_dir / "career_goal_ledger.json",
        run_dir / "race_calendar_manifest.json",
        run_dir / "race_plan_snapshot.json",
    )
    if any(not path.is_file() for path in required):
        return {
            "status": "unknown",
            "current_turn": turn_index,
            "reserve_opportunities": None,
            "active_goals": [],
            "verified_opportunities": [],
            "directives": [],
            "current_decision": {"status": "unknown"},
            "recent_results": [],
            "warnings": ["career_race_evidence_missing"],
            "artifact_sha256": None,
        }
    warnings: list[str] = []
    decision_path = (
        run_dir / "race_schedule_decisions" / f"turn_{turn_index:03d}.json"
    )
    paths = [*required]
    if decision_path.is_file():
        paths.append(decision_path)
    try:
        ledger = hooks.CareerGoalLedgerStore().load(
            required[0],
            expected_run_session_id=run_dir.name,
        )
        race_context = hooks._load_race_calendar_context(run_dir)
        if race_context["status"] != "verified":
            raise hooks.DashboardLookupError("race_calendar_context_invalid")
        calendar = race_context["calendar"]
        plan = race_context["plan"]
        decision_payload = (
            hooks._load_json(decision_path)
            if decision_path.is_file()
            else None
        )
        current_decision, ledger_view = hooks._validated_schedule_decision(
            decision_payload,
            run_dir=run_dir,
            turn_index=turn_index,
            ledger=ledger,
        )
        if current_decision["status"] == "unknown":
            warnings.append("race_schedule_decision_missing")
        opportunity_map = current_decision.get(
            "verified_opportunity_race_ids",
            {},
        )
        active_goals = []
        goals = ledger_view["goals"]
        for goal in goals:
            if goal["status"] != "active":
                continue
            required_remaining = max(
                int(goal["required_count"])
                - int(goal["completed_count"]),
                0,
            )
            active_goals.append(
                {
                    **dict(goal),
                    "required_remaining": required_remaining,
                    "force_by_turn": hooks._force_by_turn(
                        calendar,
                        opportunity_map.get(goal["goal_instance_id"], []),
                        required_remaining=required_remaining,
                        reserve_opportunities=plan.reserve_opportunities,
                    ),
                }
            )
        opportunity_ids = {
            race_id
            for values in opportunity_map.values()
            for race_id in values
        }
        verified_opportunities = [
            hooks._calendar_entry_for_dashboard(calendar.get(race_id))
            for race_id in sorted(opportunity_ids)
            if calendar.get(race_id) is not None
        ]
        directives = [
            {
                "race_id": item.race_id,
                "directive": item.directive,
                "priority": item.priority,
                "source": item.source,
                "enabled": item.enabled,
                "executable": item.executable,
                "outcome_requirement": (
                    dict(item.outcome_requirement)
                    if item.outcome_requirement is not None
                    else None
                ),
            }
            for item in plan.directives
        ]
        recent_results = []
        for item in ledger_view["race_results"][-5:]:
            observation_sha256 = item.get("observation_sha256")
            if not hooks._is_sha256(observation_sha256):
                raise hooks.DashboardLookupError(
                    "career_race_result_binding_invalid"
                )
            recent_results.append(
                {
                    **dict(item),
                    "progressed_goal_ids": [
                        goal["goal_instance_id"]
                        for goal in goals
                        if observation_sha256
                        in goal["evidence_refs"]
                    ],
                }
            )
    except (
        hooks.CareerGoalLedgerError,
        hooks.DashboardLookupError,
        hooks.RaceCalendarError,
        hooks.RacePlanError,
        TypeError,
        ValueError,
    ) as exc:
        return {
            "status": "conflict",
            "current_turn": turn_index,
            "reserve_opportunities": None,
            "active_goals": [],
            "verified_opportunities": [],
            "directives": [],
            "current_decision": {"status": "conflict"},
            "recent_results": [],
            "warnings": [f"career_race_evidence_conflict:{exc}"],
            "artifact_sha256": hooks._artifact_sha256(paths),
        }
    return {
        "status": "verified",
        "current_turn": turn_index,
        "reserve_opportunities": plan.reserve_opportunities,
        "active_goals": active_goals,
        "verified_opportunities": verified_opportunities,
        "directives": directives,
        "current_decision": current_decision,
        "recent_results": recent_results,
        "warnings": warnings,
        "artifact_sha256": hooks._artifact_sha256(paths),
    }


def _load_race_calendar_context(hooks, run_dir: Path) -> dict[str, Any]:
    manifest = hooks._load_json(run_dir / "race_calendar_manifest.json")
    snapshot = hooks._load_json(run_dir / "race_plan_snapshot.json")
    if not isinstance(manifest, dict) or not isinstance(snapshot, dict):
        return {"status": "unknown", "calendar": None, "plan": None}
    try:
        calendar = hooks.RaceCalendar.load(hooks._DEFAULT_RACE_CALENDAR)
        if (
            manifest.get("schema_version")
            != "race_calendar_manifest.v1"
            or manifest.get("run_session_id") != run_dir.name
            or manifest.get("calendar_id") != calendar.calendar_id
            or manifest.get("calendar_sha256")
            != calendar.calendar_sha256
            or manifest.get("apk_database_sha256")
            != calendar.apk_database_sha256
            or manifest.get("entry_count") != len(calendar.entries)
        ):
            raise hooks.DashboardLookupError("race_calendar_manifest_mismatch")
        plan_payload = dict(snapshot)
        if plan_payload.pop("run_session_id", None) != run_dir.name:
            raise hooks.DashboardLookupError("race_plan_run_mismatch")
        plan = hooks.RacePlan.from_dict(plan_payload)
    except (
        hooks.DashboardLookupError,
        hooks.RaceCalendarError,
        hooks.RacePlanError,
        TypeError,
        ValueError,
    ):
        return {"status": "conflict", "calendar": None, "plan": None}
    return {"status": "verified", "calendar": calendar, "plan": plan}


def _validated_schedule_decision(
    hooks,
    payload: dict[str, Any] | None,
    *,
    run_dir: Path,
    turn_index: int,
    ledger: Any,
) -> tuple[dict[str, Any], dict[str, Any]]:
    if payload is None:
        return (
            {
                "status": "unknown",
                "candidates": [],
                "verified_opportunity_race_ids": {},
            },
            hooks._current_ledger_view(ledger),
        )
    required_keys = {
        "schema_version",
        "run_session_id",
        "turn_index",
        "source_frame_sha256",
        "ledger_path",
        "ledger_revision",
        "ledger_view_sha256",
        "decision",
    }
    if (
        set(payload) != required_keys
        or payload.get("schema_version") != "race_schedule_decision.v1"
        or payload.get("run_session_id") != run_dir.name
        or payload.get("turn_index") != turn_index
        or not isinstance(payload.get("ledger_path"), str)
        or hooks.Path(payload["ledger_path"]).resolve()
        != (run_dir / "career_goal_ledger.json").resolve()
        or not hooks._is_sha256(payload.get("source_frame_sha256"))
    ):
        raise hooks.DashboardLookupError("race_schedule_binding_mismatch")
    ledger_view = hooks._ledger_view_for_revision(
        ledger,
        payload.get("ledger_revision"),
        payload.get("ledger_view_sha256"),
    )
    decision = payload.get("decision")
    if not isinstance(decision, dict):
        raise hooks.DashboardLookupError("race_schedule_decision_invalid")
    if (
        not isinstance(decision.get("status"), str)
        or not hooks._is_sha256(decision.get("packet_sha256"))
        or not isinstance(decision.get("candidates"), list)
        or not isinstance(
            decision.get("verified_opportunity_race_ids"),
            dict,
        )
    ):
        raise hooks.DashboardLookupError("race_schedule_decision_invalid")
    for candidate in decision["candidates"]:
        if (
            not isinstance(candidate, dict)
            or not hooks._is_sha256(candidate.get("evidence_sha256"))
            or candidate.get("action_kind")
            not in {"enter_race", "defer_to_local_policy", "stop"}
        ):
            raise hooks.DashboardLookupError("race_schedule_candidate_invalid")
    return hooks.json.loads(hooks.json.dumps(decision)), ledger_view


def _current_ledger_view(hooks, ledger: Any) -> dict[str, Any]:
    if ledger.revisions:
        return hooks.json.loads(hooks.json.dumps(ledger.revisions[-1]["view"]))
    return {
        "run_session_id": ledger.run_session_id,
        "revision": ledger.revision,
        "observed_turn": ledger.observed_turn,
        "goals": [goal.to_dict() for goal in ledger.goals],
        "race_results": [dict(result) for result in ledger.race_results],
    }


def _ledger_view_for_revision(
    hooks,
    ledger: Any,
    revision: object,
    expected_view_sha256: object,
) -> dict[str, Any]:
    if (
        type(revision) is not int
        or revision <= 0
        or not hooks._is_sha256(expected_view_sha256)
    ):
        raise hooks.DashboardLookupError("race_schedule_binding_mismatch")
    record = next(
        (
            item
            for item in ledger.revisions
            if item.get("revision") == revision
        ),
        None,
    )
    if not isinstance(record, dict):
        raise hooks.DashboardLookupError("race_schedule_binding_mismatch")
    view = record.get("view")
    revision_sha256 = record.get("revision_sha256")
    if not isinstance(view, dict) or not hooks._is_sha256(revision_sha256):
        raise hooks.DashboardLookupError("race_schedule_binding_mismatch")
    actual_view_sha256 = hooks.hashlib.sha256(
        hooks.json.dumps(
            {
                "view": view,
                "head_revision_sha256": revision_sha256,
            },
            ensure_ascii=False,
            allow_nan=False,
            sort_keys=True,
            separators=(",", ":"),
        ).encode("utf-8")
    ).hexdigest()
    if actual_view_sha256 != expected_view_sha256:
        raise hooks.DashboardLookupError("race_schedule_binding_mismatch")
    return hooks.json.loads(hooks.json.dumps(view))


def _force_by_turn(
    calendar: RaceCalendar,
    race_ids: object,
    *,
    required_remaining: int,
    reserve_opportunities: int,
) -> int | None:
    if not isinstance(race_ids, list):
        return None
    turns = sorted(
        {
            entry.career_time.global_turn
            for race_id in race_ids
            if isinstance(race_id, str)
            for entry in [calendar.get(race_id)]
            if entry is not None
            and entry.career_time is not None
            and entry.schedule_status == "verified"
        }
    )
    if not turns:
        return None
    threshold = required_remaining + reserve_opportunities
    index = max(0, len(turns) - threshold)
    return turns[min(index, len(turns) - 1)]


def _timeline_race_entries(
    hooks,
    context: dict[str, Any],
    turn_index: int,
) -> list[dict[str, Any]]:
    if context.get("status") != "verified":
        return []
    calendar = context["calendar"]
    plan = context["plan"]
    directives = {
        item.race_id: item.directive
        for item in plan.directives
        if item.executable
    }
    return [
        {
            **hooks._calendar_entry_for_dashboard(entry),
            "directive": directives.get(entry.race_id),
        }
        for entry in calendar.query_turn(turn_index, formal_only=True)
    ]


def _race_schedule_status_for_turn(
    hooks,
    run_dir: Path,
    turn_index: int,
) -> str:
    payload = hooks._load_json(
        run_dir
        / "race_schedule_decisions"
        / f"turn_{turn_index:03d}.json"
    )
    decision = payload.get("decision") if isinstance(payload, dict) else None
    status = decision.get("status") if isinstance(decision, dict) else None
    return status if isinstance(status, str) else "unknown"


def _calendar_entry_for_dashboard(entry: Any) -> dict[str, Any]:
    career_time = entry.career_time
    names = dict(entry.names)
    name = (
        names.get("zh_cn")
        or names.get("zh")
        or names.get("ja")
        or entry.race_id
    )
    return {
        "race_id": entry.race_id,
        "name": name,
        "grade": entry.grade,
        "global_turn": (
            career_time.global_turn
            if career_time is not None
            else None
        ),
    }


def _artifact_sha256(hooks, paths: list[Path]) -> str | None:
    if not paths or any(not path.is_file() for path in paths):
        return None
    digest = hooks.hashlib.sha256()
    for path in paths:
        digest.update(path.name.encode("utf-8"))
        digest.update(b"\0")
        digest.update(path.read_bytes())
        digest.update(b"\0")
    return digest.hexdigest()
