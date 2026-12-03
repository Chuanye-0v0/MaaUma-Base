"""Persist ledgers atomically and verify their revision chains."""
from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING, Mapping

if TYPE_CHECKING:
    from core.auto_trainer.career_goal_ledger import CareerGoalLedger


def load(
    hooks,
    self,
    path: Path,
    *,
    expected_run_session_id: str,
) -> CareerGoalLedger:
    hooks._require_nonempty_string(
        expected_run_session_id,
        "run_session_id_invalid",
    )
    try:
        raw = hooks.Path(path).read_bytes()
    except OSError as exc:
        raise hooks.CareerGoalLedgerError("ledger_read_failed") from exc
    try:
        payload = hooks.json.loads(
            raw.decode("utf-8"),
            object_pairs_hook=hooks._reject_duplicate_members,
            parse_constant=hooks._reject_nonstandard_constant,
        )
    except (UnicodeDecodeError, hooks.json.JSONDecodeError, ValueError) as exc:
        raise hooks.CareerGoalLedgerError("ledger_json_invalid") from exc
    ledger = hooks._ledger_from_payload(payload)
    if ledger.run_session_id != expected_run_session_id:
        raise hooks.CareerGoalLedgerError("run_session_mismatch")
    self.verify_hash_chain(ledger)
    return ledger


def write_atomic(hooks, self, path: Path, ledger: CareerGoalLedger) -> None:
    self.verify_hash_chain(ledger)
    target = hooks.Path(path)
    payload = hooks._encode_ledger(ledger)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with hooks.tempfile.NamedTemporaryFile(
            mode="xb",
            dir=target.parent,
            prefix=f".{target.name}.",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary = hooks.Path(stream.name)
            stream.write(payload)
            stream.flush()
            hooks.os.fsync(stream.fileno())
        if temporary.read_bytes() != payload:
            raise OSError("temporary verification failed")
        hooks.os.replace(temporary, target)
        temporary = None
        hooks._fsync_parent_directory(target.parent)
    except OSError as exc:
        raise hooks.CareerGoalLedgerError("ledger_atomic_write_failed") from exc
    finally:
        if temporary is not None:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass


def verify_hash_chain(hooks, self, ledger: CareerGoalLedger) -> None:
    if not isinstance(ledger, hooks.CareerGoalLedger):
        raise hooks.CareerGoalLedgerError("ledger_required")
    hooks._require_nonempty_string(
        ledger.run_session_id,
        "run_session_id_invalid",
    )
    hooks._require_nonnegative_int(ledger.revision, "ledger_revision_invalid")
    hooks._require_nonnegative_int(
        ledger.observed_turn,
        "ledger_observed_turn_invalid",
    )
    if ledger.schema_version != hooks.SCHEMA_VERSION:
        raise hooks.CareerGoalLedgerError("ledger_schema_invalid")
    if ledger.revision != len(ledger.revisions):
        raise hooks.CareerGoalLedgerError("ledger_history_length_mismatch")
    for goal in ledger.goals:
        hooks._validate_goal(goal)
    for result in ledger.race_results:
        hooks._validate_stored_race_result(result)
        if result["run_session_id"] != ledger.run_session_id:
            raise hooks.CareerGoalLedgerError("run_session_mismatch")

    previous_sha = hooks._ZERO_SHA
    previous_turn = 0
    last_view: Mapping[str, object] | None = None
    for expected_revision, raw_revision in enumerate(
        ledger.revisions,
        start=1,
    ):
        if (
            not isinstance(raw_revision, hooks.Mapping)
            or frozenset(raw_revision) != hooks._REVISION_KEYS
        ):
            raise hooks.CareerGoalLedgerError("ledger_revision_invalid")
        revision = hooks._json_copy(raw_revision)
        if revision["revision"] != expected_revision:
            raise hooks.CareerGoalLedgerError("ledger_revision_sequence_invalid")
        if revision["previous_revision_sha256"] != previous_sha:
            raise hooks.CareerGoalLedgerError("ledger_previous_hash_mismatch")
        if revision["event_kind"] not in {
            "goal_observation",
            "goal_occurrence_binding",
            "count_deadline_binding",
            "goal_main_menu_recovery",
            "named_goal_completion",
            "count_goal_completion",
            "count_goal_main_menu_completion",
            "race_result",
            "count_race_result",
        }:
            raise hooks.CareerGoalLedgerError("ledger_event_kind_invalid")
        hooks._require_sha(revision["source_sha256"], "ledger_source_sha_invalid")
        view = revision["view"]
        hooks._validate_view(view)
        if view["run_session_id"] != ledger.run_session_id:
            raise hooks.CareerGoalLedgerError("run_session_mismatch")
        if view["revision"] != expected_revision:
            raise hooks.CareerGoalLedgerError("ledger_view_revision_mismatch")
        if view["observed_turn"] < previous_turn:
            raise hooks.CareerGoalLedgerError("observed_turn_regression")
        prior_goals = {goal["goal_instance_id"]: goal for goal in last_view["goals"]} if last_view else {}
        for goal in view["goals"]:
            if goal.get("progress_basis") == "verified_lower_bound" and goal["status"] == "completed":
                prior = prior_goals.get(goal["goal_instance_id"])
                if prior is None or (prior["status"] != "completed" and (
                    revision["event_kind"] not in {"count_goal_completion", "count_goal_main_menu_completion"}
                    or revision["source_sha256"] not in goal["evidence_refs"]
                    or revision["source_sha256"] in prior["evidence_refs"]
                )):
                    raise hooks.CareerGoalLedgerError("count_goal_completion_history_required")
                if prior is not None and prior["status"] != "completed" and revision["event_kind"] == "count_goal_main_menu_completion":
                    if (expected_revision < 3 or goal["completed_count"] != goal["required_count"]
                        or view["observed_turn"] != last_view["observed_turn"] + 1
                        or view["race_results"] != last_view["race_results"]
                        or any(goal.get(key) != prior.get(key) for key in prior
                               if key not in {"completed_count", "status", "evidence_refs"})):
                        raise hooks.CareerGoalLedgerError("count_goal_main_menu_completion_history_invalid")
                    hooks._validate_count_main_menu_predecessor(prior, ledger.revisions[expected_revision - 2],
                        ledger.revisions[expected_revision - 3]["view"])
        expected_sha = hooks._canonical_sha(
            {
                key: revision[key]
                for key in (
                    "revision",
                    "previous_revision_sha256",
                    "event_kind",
                    "source_sha256",
                    "view",
                )
            }
        )
        if revision["revision_sha256"] != expected_sha:
            raise hooks.CareerGoalLedgerError("ledger_revision_hash_mismatch")
        previous_sha = expected_sha
        previous_turn = int(view["observed_turn"])
        last_view = view

    current_view = hooks._view_dict(
        run_session_id=ledger.run_session_id,
        revision=ledger.revision,
        observed_turn=ledger.observed_turn,
        goals=ledger.goals,
        race_results=ledger.race_results,
    )
    if last_view is not None and hooks._canonical_json(last_view) != hooks._canonical_json(
        current_view
    ):
        raise hooks.CareerGoalLedgerError("ledger_current_view_mismatch")
    if last_view is None and ledger.revision != 0:
        raise hooks.CareerGoalLedgerError("ledger_history_length_mismatch")
    expected_view_sha = hooks._view_head_sha(current_view, previous_sha)
    if ledger.current_view_sha256 != expected_view_sha:
        raise hooks.CareerGoalLedgerError("ledger_current_view_hash_mismatch")
