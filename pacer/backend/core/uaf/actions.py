"""Policy action decoding and career-scoped, durable dispatch."""

from __future__ import annotations

import json
import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .contracts import ACTION_COUNT, COLORS, RaceId, UafPolicyConfig, UafStaticContext, UafTurnState, integer, race_id
from .state_machine import SettledAction


@dataclass(frozen=True)
class ConsultMode:
    source: str
    target: str

    def __post_init__(self):
        if self.source not in (*COLORS, "all") or self.target not in COLORS or self.source == self.target:
            raise ValueError("invalid consultation")

    @property
    def cost(self):
        return 2 if self.source == "all" else 1

    def project(self, colors):
        return tuple(self.target if self.source in (c, "all") else c for c in colors)


# Group-major policy order. Each group has slots speed, stamina, power, guts, wisdom.
CONSULT_TYPES = (
    ConsultMode("blue", "red"), ConsultMode("blue", "yellow"),
    ConsultMode("red", "blue"), ConsultMode("red", "yellow"),
    ConsultMode("yellow", "blue"), ConsultMode("yellow", "red"),
    ConsultMode("all", "blue"), ConsultMode("all", "red"), ConsultMode("all", "yellow"),
)


@dataclass(frozen=True)
class UafAction:
    kind: str
    slot: int | None = None
    consult: ConsultMode | None = None
    race_ids: tuple[RaceId, ...] = ()


def decode_action(action_id: int, consult_types: Sequence[ConsultMode] = CONSULT_TYPES,
                  *, forced_race_id: RaceId | None = None) -> UafAction:
    integer(action_id, "action_id", 0, ACTION_COUNT - 1)
    if len(consult_types) != 9 or set(consult_types) != set(CONSULT_TYPES):
        raise ValueError("consult_types must contain each of the nine modes once")
    if forced_race_id is not None:
        if action_id != 52:
            raise ValueError("forced_race_id requires race action_id 52")
        return UafAction("race", race_ids=(race_id(forced_race_id),))
    if action_id < 50:
        group, slot = divmod(action_id, 5)
        return UafAction("train", slot, consult_types[group - 1] if group else None)
    return UafAction(("rest", "outing", "race", "infirmary")[action_id - 50])


class ActionPort(Protocol):
    """Commands are bound to the expected actionable turn. A popup cannot acknowledge a command."""

    def consult(self, turn: int, mode: ConsultMode) -> None:
        """Return only after the complete conversion was acknowledged. Raise on interruption."""
        ...

    def perform(self, turn: int, action: UafAction) -> SettledAction | None:
        """For a race, choose one available scheduled ID in order. None means outcome uncertain."""
        ...


class ActionJournal:
    """SQLite compare-and-set across executors. Reopen the same path and career ID on reconnect."""

    def __init__(self, path: Path | str):
        if not str(path) or str(path) == ":memory:":
            raise ValueError("action journal requires a persistent path")
        self.path = Path(path).resolve()
        with closing(self._connect()) as db, db:
            db.execute("""
                CREATE TABLE IF NOT EXISTS uaf_action (
                    career TEXT NOT NULL, turn INTEGER NOT NULL, action_id INTEGER NOT NULL,
                    phase TEXT NOT NULL, expected_colors TEXT, expected_remaining INTEGER,
                    consult_committed_turn INTEGER, PRIMARY KEY (career, turn)
                )
            """)

    def _connect(self):
        db = sqlite3.connect(self.path)
        db.row_factory = sqlite3.Row
        return db

    def get(self, career, turn):
        with closing(self._connect()) as db:
            return db.execute("SELECT * FROM uaf_action WHERE career=? AND turn=?", (career, turn)).fetchone()

    def _begin(self, career, turn, action_id, phase, colors=None, remaining=None):
        with closing(self._connect()) as db, db:
            return db.execute("""
                INSERT INTO uaf_action(career,turn,action_id,phase,expected_colors,expected_remaining)
                VALUES (?,?,?,?,?,?) ON CONFLICT(career,turn) DO NOTHING
            """, (career, turn, action_id, phase, json.dumps(colors), remaining)).rowcount == 1

    def rearm_unsubmitted_consult(self, career, turn, action_id):
        """The caller proved original count AND colors are still unchanged."""
        with closing(self._connect()) as db, db:
            return db.execute("""
                DELETE FROM uaf_action WHERE career=? AND turn=? AND action_id=?
                    AND action_id BETWEEN 5 AND 49 AND phase='pending'
                    AND consult_committed_turn IS NULL
            """, (career, turn, action_id)).rowcount == 1

    def rearm_unsubmitted_race(self, career, turn):
        """Release only a race dispatch whose port proved no entry was submitted.

        Callers must first retain the failure evidence and verify the race list
        was cancelled back to this exact turn. Never use for a pending or
        submitted race, or for consultation/training.
        """
        with closing(self._connect()) as db, db:
            return db.execute("""
                DELETE FROM uaf_action WHERE career=? AND turn=? AND action_id=52 AND phase='dispatching'
            """, (career, turn)).rowcount == 1

    def _advance(self, career, turn, previous, phase):
        with closing(self._connect()) as db, db:
            return db.execute("""
                UPDATE uaf_action SET phase=?,
                    consult_committed_turn=CASE WHEN ?='committed' THEN turn ELSE consult_committed_turn END
                WHERE career=? AND turn=? AND phase=?
            """, (phase, phase, career, turn, previous)).rowcount == 1


@dataclass(frozen=True)
class ExecutionResult:
    status: str
    outcome: SettledAction | None = None


def _known_consult_board(state):
    return ("consultation_remaining" not in state.unknown_fields
            and not any(f == "training_colors" or f.startswith("training_colors.") for f in state.unknown_fields)
            and "unknown" not in state.training_colors)


def _confirmed_conversion(state, row):
    return (_known_consult_board(state)
            and state.consultation_remaining == row["expected_remaining"]
            and list(state.training_colors) == json.loads(row["expected_colors"]))


class UafActionExecutor:
    def __init__(self, static: UafStaticContext, policy: UafPolicyConfig, *,
                 career_id: str, journal: ActionJournal, port: ActionPort,
                 observe_turn: Callable[[], UafTurnState | None], consult_types=CONSULT_TYPES):
        if not isinstance(career_id, str) or not career_id.strip():
            raise ValueError("journal requires a stable career_id")
        self.consult_types = tuple(consult_types)
        decode_action(0, self.consult_types)
        self.static = static
        self.policy = policy
        self.career_id = career_id
        self.journal = journal
        self.port = port
        self.observe_turn = observe_turn

    def _board(self, turn):
        state = self.observe_turn()
        if state is not None and state.turn == turn and "turn" not in state.unknown_fields:
            return state
        return None

    def _perform(self, turn, action):
        receipt = self.port.perform(turn, action)
        if receipt is None:
            return ExecutionResult("outcome_uncertain")
        if receipt.kind != action.kind or receipt.slot != action.slot:
            raise ValueError("port settled a different action")
        self.journal._advance(self.career_id, turn, "dispatching", "done")
        return ExecutionResult("executed", receipt)

    def _consult(self, turn, action_id, action, state, row):
        journal, career = self.journal, self.career_id
        mode = action.consult
        if row is None:
            colors = state.training_colors
            sources = set(COLORS) - {mode.target} if mode.source == "all" else {mode.source}
            if (not _known_consult_board(state)
                or state.consultation_remaining < mode.cost or not sources.issubset(colors)):
                return ExecutionResult("consult_unavailable")
            # Write ahead of the first external side effect, including the first tap of an all-color consult.
            if journal._begin(career, turn, action_id, "pending", mode.project(colors),
                              state.consultation_remaining - mode.cost):
                self.port.consult(turn, mode)
                journal._advance(career, turn, "pending", "committed")
            row = journal.get(career, turn)
        if row["action_id"] != action_id:
            return ExecutionResult("action_conflict")
        if row["phase"] == "pending":
            # The process may have died on either side of the spend. Only evidence can commit it.
            if not _confirmed_conversion(state, row):
                return ExecutionResult("consult_uncertain")
            journal._advance(career, turn, "pending", "committed")
        elif row["phase"] != "committed":
            return ExecutionResult("already_executed" if row["phase"] == "done" else "outcome_uncertain")
        fresh = self._board(turn)
        if fresh is None or not _confirmed_conversion(fresh, row):
            return ExecutionResult("awaiting_reobservation")
        if not journal._advance(career, turn, "committed", "dispatching"):
            return ExecutionResult("already_claimed")
        # The second command has no consult mode, so a driver cannot spend it again during training.
        return self._perform(turn, UafAction("train", action.slot))

    def execute_action(self, action_id: int, expected_turn: int,
                       *, forced_race_id: RaceId | None = None) -> ExecutionResult:
        action = decode_action(action_id, self.consult_types, forced_race_id=forced_race_id)
        turn = integer(expected_turn, "expected_turn", 0, 77)
        if turn in self.static.goal_turns:
            return ExecutionResult("yield_goal")
        row = self.journal.get(self.career_id, turn)
        if row is not None:
            if row["action_id"] != action_id:
                return ExecutionResult("action_conflict")
            if row["phase"] in ("dispatching", "done"):
                return ExecutionResult("already_executed" if row["phase"] == "done" else "outcome_uncertain")
        state = self._board(turn)
        if state is None:
            return ExecutionResult("awaiting_reobservation")
        if action.consult is not None:
            return self._consult(turn, action_id, action, state, row)
        if action.kind == "race":
            if not action.race_ids:
                options = self.policy.scheduled_g1_map.get(turn)
                if not options:
                    return ExecutionResult("unscheduled_race")
                action = UafAction("race", race_ids=options)
        elif action.kind == "outing":
            if "summer_camp" in state.unknown_fields:
                return ExecutionResult("awaiting_reobservation")
            if state.summer_camp:
                return ExecutionResult("outing_unavailable")
            if self.static.ryoka_type and {"ryoka_unlocked", "ryoka_outings_completed"} & state.unknown_fields:
                return ExecutionResult("awaiting_reobservation")
            if self.static.ryoka_type and state.ryoka_unlocked and state.ryoka_outings_completed < 5:
                action = UafAction("ryoka")
        if not self.journal._begin(self.career_id, turn, action_id, "dispatching"):
            return ExecutionResult("already_claimed")
        return self._perform(turn, action)
