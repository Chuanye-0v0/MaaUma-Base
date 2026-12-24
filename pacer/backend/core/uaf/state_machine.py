"""Fuse visible readings, settled actions and occasional full-detail calibrations."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Literal

from .contracts import COLORS, UafTrainingTabState, UafTurnState, integer


TOURNAMENT_TURNS = (23, 35, 47, 59, 71)


@dataclass(frozen=True)
class ReadingLimits:
    """OCR outlier budgets per elapsed turn, configurable by the caller."""

    turn_step: int = 1
    fans: int = 200_000
    stat: int = 250
    discipline: int = 35

    def __post_init__(self):
        for name, value in vars(self).items():
            integer(value, name, 1)


@dataclass(frozen=True)
class SettledAction:
    """A completed turn, including the final result of any race retries."""

    kind: Literal["train", "rest", "outing", "ryoka", "race", "infirmary"]
    slot: int | None = None
    training_succeeded: bool | None = None
    master_race_id: int | None = None
    won: bool | None = None

    def __post_init__(self):
        if self.kind not in ("train", "rest", "outing", "ryoka", "race", "infirmary"):
            raise ValueError("invalid settled action")
        if self.kind == "train":
            integer(self.slot, "slot", 0, 4)
        elif self.slot is not None or self.training_succeeded is not None:
            raise ValueError("training outcome requires a training action")
        if self.kind != "race" and (self.master_race_id is not None or self.won is not None):
            raise ValueError("race outcome requires a race action")
        if self.master_race_id is not None:
            integer(self.master_race_id, "master_race_id", 1)
        for value in (self.training_succeeded, self.won):
            if value is not None and type(value) is not bool:
                raise ValueError("invalid result flag")


def _within(value, baseline, budget):
    return type(value) is int and baseline <= value <= baseline + budget


def _vector(value, size):
    return isinstance(value, (tuple, list)) and len(value) == size


def _cell(color, slot):
    return f"discipline_levels.{color}.{slot}"


class UafStateTracker:
    def __init__(self, initial_state: UafTurnState | None = None, *, limits=ReadingLimits()):
        self.state = initial_state or UafTurnState()
        self.limits = limits
        self._observed = initial_state is not None
        self._confirmed = [list(row) for row in self.state.discipline_levels]
        self._confirmed_turn = [[self.state.turn] * 5 for _ in COLORS]
        self._fans_turn = self.state.turn
        self._stat_turns = [self.state.turn if initial_state is not None else None] * 5
        self._settled: dict[int, SettledAction] = {}
        self._dirty: set[str] = set()
        self._boundary(self.state.turn)

    @property
    def calibration_reasons(self) -> frozenset[str]:
        return frozenset(self._dirty)

    @property
    def needs_calibration(self) -> bool:
        return bool(self._dirty)

    def mark_dirty(self, reason: str):
        """For discipline events discovered outside the ordinary turn observation."""
        self._dirty.add(reason)

    def _boundary(self, turn):
        if turn in TOURNAMENT_TURNS:
            self.mark_dirty("pre_tournament")
        if turn - 1 in TOURNAMENT_TURNS:
            self.mark_dirty("post_tournament")

    def _stats(self, turn, updates, unknown, reported):
        old = self.state
        if "stat_caps_display" in updates:
            caps = list(old.stat_caps_display)
            raw = updates["stat_caps_display"]
            for i in range(5):
                key = f"stat_caps_display.{i}"
                if (_vector(raw, 5) and key not in reported and type(raw[i]) is int
                    and raw[i] >= old.stats_display[i]):
                    caps[i] = raw[i]
                    unknown.discard(key)
                else:
                    unknown.add(key)
            updates["stat_caps_display"] = caps
        if "stats_display" not in updates:
            return []
        raw = updates["stats_display"]
        caps = updates.get("stat_caps_display", old.stat_caps_display)
        stats = list(old.stats_display)
        accepted = []
        for i, base in enumerate(stats):
            key = f"stats_display.{i}"
            last = self._stat_turns[i]
            budget = caps[i] if last is None else self.limits.stat * max(1, turn - last)
            if (_vector(raw, 5) and key not in reported and _within(raw[i], base, budget)
                and raw[i] <= caps[i]):
                stats[i] = raw[i]
                accepted.append(i)
                unknown.discard(key)
            else:
                unknown.add(key)
        updates["stats_display"] = stats
        return accepted

    def _board_fields(self, fresh_turn, updates, unknown, reported):
        old = self.state
        if "training_tabs" in updates:
            tabs = tuple(UafTrainingTabState(**t) if isinstance(t, Mapping) else t
                         for t in updates["training_tabs"])
            updates["training_tabs"] = tabs
            if "training_colors" not in reported:
                updates.setdefault("training_colors", tuple(
                    "unknown" if "color" in t.unknown_fields else t.color for t in tabs
                ))
                unknown.discard("training_colors")
        if fresh_turn:
            if "training_colors" not in updates:
                updates["training_colors"] = ("unknown",) * 5
                unknown.add("training_colors")
            if "consultation_remaining" not in updates:
                unknown.add("consultation_remaining")
        colors = tuple(updates.get("training_colors", old.training_colors))
        if len(colors) != 5:
            raise ValueError("training_colors requires five slots")
        if "training_colors" in updates:
            for i, color in enumerate(colors):
                key = f"training_colors.{i}"
                if color != "unknown" and key not in reported:
                    unknown.discard(key)
        if "training_tabs" in updates:
            for tab, color in zip(updates["training_tabs"], colors):
                if tab.color in COLORS and color in COLORS and tab.color != color:
                    unknown.update(("training_tabs", "training_colors"))
        elif fresh_turn or colors != old.training_colors:
            updates["training_tabs"] = tuple(UafTrainingTabState(i, c) for i, c in enumerate(colors))
            unknown.add("training_tabs")
        if "training_colors" in unknown or "training_colors" in reported:
            return ("unknown",) * 5
        unavailable = unknown | reported
        return tuple("unknown" if f"training_colors.{i}" in unavailable else c for i, c in enumerate(colors))

    def _levels(self, turn, colors, visible, detail, unknown, reported):
        levels = [list(row) for row in self.state.discipline_levels]
        confirmed = []
        if detail is not None and not (_vector(detail, 3) and all(_vector(r, 5) for r in detail)):
            unknown.add("discipline_levels")
            return levels, confirmed
        if detail is None and ("visible_levels" in reported or not _vector(visible, 5)):
            unknown.add("visible_levels")
            return levels, confirmed
        unknown.discard("visible_levels")
        if detail is not None and "discipline_levels" not in reported:
            unknown.discard("discipline_levels")
        for ci, color in enumerate(COLORS):
            for slot in range(5):
                if detail is None and colors[slot] != color:
                    continue
                key = _cell(color, slot)
                base = self._confirmed[ci][slot]
                elapsed = max(1, turn - self._confirmed_turn[ci][slot])
                value = detail[ci][slot] if detail is not None else visible[slot]
                # A calibration can correct a projection, but never regress a confirmed read.
                minimum = base if detail is not None else max(base, levels[ci][slot])
                if ("discipline_levels" in reported or key in reported or type(value) is not int
                    or not minimum <= value <= min(100, base + self.limits.discipline * elapsed)):
                    unknown.add(key)
                    continue
                levels[ci][slot] = value
                confirmed.append((ci, slot, value))
                unknown.discard(key)
        return levels, confirmed

    def observe_turn(self, turn: int, *, visible_levels=None, detail_levels=None,
                     reconnect=False, takeover=False, discipline_event=False, **readings) -> UafTurnState:
        """Merge a partial board. visible_levels contains the absolute level of each colored slot."""
        old = self.state
        resumed = reconnect or takeover
        if (type(turn) is not int or not old.turn <= turn <= 77
            or (turn - old.turn > self.limits.turn_step and not resumed)
            or "turn" in readings.get("unknown_fields", ())):
            self.state = replace(old, unknown_fields=old.unknown_fields | {"turn"})
            return self.state

        advanced = turn != old.turn
        reported = frozenset(readings.pop("unknown_fields", ()))
        unknown = set(old.unknown_fields) - {"turn"}
        updates = {k: v for k, v in readings.items() if k not in reported}
        unknown.difference_update(updates)
        fan_budget = self.limits.fans * max(1, turn - self._fans_turn)
        if "fans" in updates and not _within(updates["fans"], old.fans, fan_budget):
            del updates["fans"]
            unknown.add("fans")
        stat_reads = self._stats(turn, updates, unknown, reported)
        colors = self._board_fields(advanced or resumed or not self._observed, updates, unknown, reported)
        if "discipline_levels" in updates:
            if detail_levels is not None:
                raise ValueError("supply a single full-detail reading")
            detail_levels = updates.pop("discipline_levels")
        confirmed = []
        if visible_levels is not None or detail_levels is not None:
            updates["discipline_levels"], confirmed = self._levels(
                turn, colors, visible_levels, detail_levels, unknown, reported
            )
            # Hidden events and corrections can cross thresholds. Remaining uses also
            # depend on intervening training attempts, so wait for the heat counter.
            if "heat_remaining" not in updates and any(
                sum(row) // 50 != old.heat_triggers_crossed[c]
                for c, row in zip(COLORS, updates["discipline_levels"])
            ):
                unknown.add("heat_remaining")
        if advanced:
            updates.setdefault("field_confidences", {})
        if (resumed or discipline_event) and len(confirmed) != 15:
            unknown.add("discipline_levels")
        self.state = replace(old, turn=turn, **updates, unknown_fields=unknown | reported)
        if "fans" in updates:
            self._fans_turn = turn
        for i in stat_reads:
            self._stat_turns[i] = turn
        self._observed = True
        if advanced:
            self._boundary(turn)
        if resumed:
            self.mark_dirty("takeover" if takeover else "reconnect")
        if discipline_event:
            self.mark_dirty("discipline_event")
        for ci, slot, value in confirmed:
            self._confirmed[ci][slot] = value
            self._confirmed_turn[ci][slot] = turn
        if detail_levels is not None:
            if len(confirmed) == 15:
                self._dirty.clear()
            else:
                self.mark_dirty("incomplete_detail")
        return self.state

    def _training(self, action, unknown):
        state = self.state
        levels = [list(row) for row in state.discipline_levels]
        tab = state.training_tabs[action.slot]
        color = state.training_colors[action.slot]
        if action.training_succeeded is not False:
            if (action.training_succeeded is None or color not in COLORS or
                {"training_colors", "training_tabs"} & unknown or
                f"training_colors.{action.slot}" in unknown or
                {"color", "discipline_gain"} & tab.unknown_fields or tab.color != color):
                self.mark_dirty("unobserved_training")
                unknown.add("discipline_levels")
            else:
                ci = COLORS.index(color)
                for slot, other in enumerate(state.training_colors):
                    if other == "unknown" or f"training_colors.{slot}" in unknown:
                        self.mark_dirty("unknown_link")
                        unknown.add(_cell(color, slot))
                    elif other == color:
                        gain = tab.discipline_gain[slot]
                        if (gain > self.limits.discipline or
                            f"discipline_gain.{slot}" in tab.unknown_fields):
                            self.mark_dirty("unknown_gain")
                            unknown.add(_cell(color, slot))
                        else:
                            levels[ci][slot] = min(100, levels[ci][slot] + gain)
        heat = {}
        for ci, c in enumerate(COLORS):
            crossed = sum(levels[ci]) // 50 - state.heat_triggers_crossed[c]
            heat[c] = min(5, max(0, state.heat_remaining[c] - 1) + 2 * crossed)
        return dict(discipline_levels=levels, heat_remaining=heat)

    def record_action(self, turn: int, action: SettledAction) -> UafTurnState:
        """Apply a settled receipt once. Goal-race handlers may supply their own receipt."""
        if turn in self._settled:
            if self._settled[turn] != action:
                raise ValueError("conflicting settlement for turn")
            return self.state
        state = self.state
        if turn != state.turn:
            raise ValueError("settlement needs its own observed board")
        unknown = set(state.unknown_fields)
        unknown.discard("previous_nontraining")
        updates = dict(previous_nontraining=action.kind != "train", race_streak=0)
        if action.kind != "race":
            unknown.discard("race_streak")
        if action.kind == "race":
            updates.update(race_streak=state.race_streak + 1, races_run=state.races_run + 1,
                           races_won=state.races_won + (action.won is True))
            if action.won is None:
                unknown.add("races_won")
            if action.master_race_id is None:
                unknown.add("distinct_master_race_ids")
            else:
                updates["distinct_master_race_ids"] = state.distinct_master_race_ids | {action.master_race_id}
        elif action.kind == "train":
            updates.update(self._training(action, unknown))
        elif action.kind == "ryoka":
            updates["ryoka_outings_completed"] = state.ryoka_outings_completed + 1
            self.mark_dirty("ryoka_outing")
            unknown.add("discipline_levels")
        self.state = replace(state, **updates, unknown_fields=unknown)
        self._settled[turn] = action
        return self.state
