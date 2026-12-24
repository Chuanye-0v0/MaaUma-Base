"""Career, observation and policy contracts. All turns and slots are zero based."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from math import isfinite
from types import MappingProxyType
from typing import Literal


COLORS = ("blue", "red", "yellow")
Color = Literal["blue", "red", "yellow", "unknown"]
RaceId = int | str
BASE_FEATURES, CONDITION_FEATURES, ACTION_COUNT = 1121, 40, 54
ZERO5 = (0,) * 5
ZERO6 = (0,) * 6


def integer(value, name, low=None, high=None):
    if type(value) is not int or (low is not None and value < low) or (
        high is not None and value > high
    ):
        raise ValueError(f"invalid {name}: {value!r}")
    return value


def numbers(values, name, size, low=0, high=None, *, fractional=False):
    if not isinstance(values, (list, tuple)) or len(values) != size:
        raise ValueError(f"{name} needs {size} values")
    for value in values:
        if fractional:
            if type(value) not in (float, int) or not isfinite(value) or (
                low is not None and value < low
            ) or (high is not None and value > high):
                raise ValueError(f"invalid {name}: {value!r}")
        else:
            integer(value, name, low, high)
    return tuple(values)


def _frozen(value):
    if isinstance(value, Mapping):
        return MappingProxyType({k: _frozen(v) for k, v in value.items()})
    if isinstance(value, (list, tuple)):
        return tuple(_frozen(v) for v in value)
    return value


def _fields(values):
    if isinstance(values, str) or any(not isinstance(v, str) or not v for v in values):
        raise ValueError("unknown_fields needs field names")
    return frozenset(values)


def display_to_actual(value: int) -> int:
    """Convert a displayed stat or cap to the policy's internal stat units."""
    return integer(value, "display stat", 0) + max(0, value - 1200)


def actual_to_display(value: int) -> int:
    """The UI rounds an odd internal point above 1200 down."""
    return (integer(value, "actual stat", 0) + min(1200, value)) // 2


def race_id(value):
    if isinstance(value, str) and value.strip():
        return value
    return integer(value, "race id", 1)


@dataclass(frozen=True)
class UafDeckCard:
    card_id: int
    limit_break: int
    base_effects: Mapping[str, object]
    unique: Mapping[str, object]
    saihou: int
    ryoka_type: int
    card_type: int | None = None
    is_link: bool = False

    def __post_init__(self):
        integer(self.card_id, "card_id", 1)
        integer(self.limit_break, "limit_break", 0, 4)
        integer(self.saihou, "saihou", 0)
        integer(self.ryoka_type, "ryoka_type", 0, 2)
        for name in ("base_effects", "unique"):
            if not isinstance(getattr(self, name), Mapping):
                raise ValueError(f"{name} must be a mapping")
            object.__setattr__(self, name, _frozen(getattr(self, name)))


@dataclass(frozen=True, kw_only=True)
class UafStaticContext:
    uma_id: int
    growth_rates: tuple[int, ...]
    is_link_uma: bool
    goal_turns: frozenset[int]
    deck: tuple[UafDeckCard, ...]
    blue_factors: tuple[int, ...] = ZERO5
    extra_factors: tuple[int, ...] = ZERO6
    saihou: int = field(init=False)
    ryoka_type: int = field(init=False)

    def __post_init__(self):
        integer(self.uma_id, "uma_id", 1)
        if type(self.is_link_uma) is not bool:
            raise ValueError("is_link_uma must be boolean")
        deck = tuple(self.deck)
        if len(deck) != 6 or not all(isinstance(c, UafDeckCard) for c in deck):
            raise ValueError("deck requires six resolved cards")
        object.__setattr__(self, "deck", deck)
        object.__setattr__(self, "saihou", sum(c.saihou for c in deck))
        object.__setattr__(self, "ryoka_type", max(c.ryoka_type for c in deck))
        goals = frozenset(integer(t, "goal turn", 0, 77) for t in self.goal_turns)
        object.__setattr__(self, "goal_turns", goals)
        for name, size in (("growth_rates", 5), ("blue_factors", 5), ("extra_factors", 6)):
            object.__setattr__(self, name, numbers(getattr(self, name), name, size))


@dataclass(frozen=True, kw_only=True)
class UafPolicyConfig:
    mode: Literal["uc", "cm", "parent"] = "uc"
    gate: int = 0
    target: tuple[int, ...] = ZERO5
    floor: tuple[int, ...] = ZERO5
    weights: tuple[float, ...] = (1.0,) * 5
    scheduled_g1_map: Mapping[int, RaceId | Sequence[RaceId]] = field(default_factory=dict)
    guardrail_preset: str = "G2_skin_mood_vit"

    def __post_init__(self):
        integer(self.gate, "gate", 0, 1)
        if self.mode not in ("uc", "cm", "parent") or self.gate != int(self.mode != "uc"):
            raise ValueError("mode and conditioning gate disagree")
        if self.guardrail_preset not in ("baseline_v4_mix", "G1_skin_triage", "G2_skin_mood_vit", "G3_full_parent"):
            raise ValueError(f"invalid guardrail_preset: {self.guardrail_preset!r}")
        for name in ("target", "floor", "weights"):
            vector = numbers(getattr(self, name), name, 5, fractional=name == "weights")
            object.__setattr__(self, name, vector)
        schedule = {}
        for turn, ids in self.scheduled_g1_map.items():
            integer(turn, "scheduled turn", 0, 77)
            options = ids if isinstance(ids, (tuple, list)) else (ids,)
            if not options:
                raise ValueError("scheduled turn requires a race")
            schedule[turn] = tuple(race_id(i) for i in options)
        object.__setattr__(self, "scheduled_g1_map", MappingProxyType(schedule))


@dataclass(frozen=True)
class UafTrainingTabState:
    """Gains use slot order. Partner identities, bond and hint flags use board order."""

    slot: int
    color: Color = "unknown"
    stats_display_gain: tuple[int, ...] = ZERO5
    skill_pt_gain: int = 0
    vital_delta: int = 0
    failure_rate: int = 0
    discipline_gain: tuple[int, ...] = ZERO5
    rainbow_count: int = 0
    partners: tuple[int | str, ...] = ()
    bond: tuple[int, ...] = ()
    hint: tuple[bool, ...] = ()
    confidence: float = 0.0
    unknown_fields: frozenset[str] = frozenset()

    def __post_init__(self):
        integer(self.slot, "slot", 0, 4)
        if self.color not in (*COLORS, "unknown"):
            raise ValueError("invalid training color")
        for name in ("stats_display_gain", "discipline_gain"):
            object.__setattr__(self, name, numbers(getattr(self, name), name, 5))
        integer(self.skill_pt_gain, "skill_pt_gain", 0)
        integer(self.vital_delta, "vital_delta")
        integer(self.failure_rate, "failure_rate", 0, 100)
        integer(self.rainbow_count, "rainbow_count", 0, 5)
        numbers([self.confidence], "confidence", 1, 0, 1, fractional=True)
        object.__setattr__(self, "partners", tuple(self.partners))
        object.__setattr__(self, "bond", numbers(self.bond, "bond", len(self.bond), 0, 100))
        if any(type(v) is not bool for v in self.hint):
            raise ValueError("hint requires boolean flags")
        object.__setattr__(self, "hint", tuple(self.hint))
        object.__setattr__(self, "unknown_fields", _fields(self.unknown_fields))


def _color_counts(values, name, high):
    if set(values) != set(COLORS):
        raise ValueError(f"{name} requires all three colors")
    return MappingProxyType({c: integer(values[c], name, 0, high) for c in COLORS})


@dataclass(frozen=True, kw_only=True)
class UafTurnState:
    turn: int = 0
    summer_camp: bool = False
    stats_display: tuple[int, ...] = ZERO5
    stat_caps_display: tuple[int, ...] = (1700, 1500, 1500, 1500, 1300)
    skill_pt: int = 0
    vital: int = 100
    max_vital: int = 100
    motivation: int = 3
    bad_skin: bool = False
    failure_rate_bias: int = 0
    is_aijiao: bool = False
    is_positive_thinking: bool = False
    fans: int = 0
    race_streak: int = 0
    races_run: int = 0
    races_won: int = 0
    distinct_master_race_ids: frozenset[int] = frozenset()
    training_colors: tuple[Color, ...] = ("unknown",) * 5
    discipline_levels: tuple[tuple[int, ...], ...] = ((1,) * 5,) * 3
    consultation_remaining: int = 3
    heat_remaining: Mapping[str, int] = field(default_factory=lambda: dict.fromkeys(COLORS, 0))
    # Each result contains five possible wins per color, in COLORS order.
    tournament_history: tuple[tuple[int, ...] | None, ...] = (None,) * 5
    previous_nontraining: bool = False
    ryoka_unlocked: bool = False
    ryoka_outings_completed: int = 0
    training_tabs: tuple[UafTrainingTabState, ...] = field(
        default_factory=lambda: tuple(UafTrainingTabState(i) for i in range(5))
    )
    field_confidences: Mapping[str, float] = field(default_factory=dict)
    unknown_fields: frozenset[str] = frozenset()

    def __post_init__(self):
        for name in ("summer_camp", "bad_skin", "is_aijiao", "is_positive_thinking",
                     "previous_nontraining", "ryoka_unlocked"):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"{name} must be boolean")
        integer(self.turn, "turn", 0, 77)
        integer(self.motivation, "motivation", 1, 5)
        integer(self.consultation_remaining, "consultation_remaining", 0, 3)
        integer(self.ryoka_outings_completed, "ryoka_outings_completed", 0, 5)
        integer(self.max_vital, "max_vital", 1)
        integer(self.vital, "vital", 0, self.max_vital)
        integer(self.failure_rate_bias, "failure_rate_bias")
        for name in ("fans", "skill_pt", "races_run"):
            integer(getattr(self, name), name, 0)
        integer(self.races_won, "races_won", 0, self.races_run)
        integer(self.race_streak, "race_streak", 0, self.races_run)
        ids = frozenset(integer(i, "master race id", 1) for i in self.distinct_master_race_ids)
        object.__setattr__(self, "distinct_master_race_ids", ids)
        for name in ("stats_display", "stat_caps_display"):
            object.__setattr__(self, name, numbers(getattr(self, name), name, 5))
        colors = tuple(self.training_colors)
        if len(colors) != 5 or any(c not in (*COLORS, "unknown") for c in colors):
            raise ValueError("training_colors requires five slot colors")
        object.__setattr__(self, "training_colors", colors)
        tabs = tuple(self.training_tabs)
        if len(tabs) != 5 or any(not isinstance(t, UafTrainingTabState) or t.slot != i
                                 for i, t in enumerate(tabs)):
            raise ValueError("training_tabs requires slots 0..4 in order")
        object.__setattr__(self, "training_tabs", tabs)
        if len(self.discipline_levels) != 3:
            raise ValueError("discipline_levels requires three rows")
        levels = tuple(numbers(row, "discipline_levels", 5, 1, 100) for row in self.discipline_levels)
        object.__setattr__(self, "discipline_levels", levels)
        object.__setattr__(self, "heat_remaining", _color_counts(self.heat_remaining, "heat", 5))
        if len(self.tournament_history) != 5:
            raise ValueError("tournament_history requires five tournaments")
        history = tuple(None if row is None else numbers(row, "color wins", 3, 0, 5)
                        for row in self.tournament_history)
        object.__setattr__(self, "tournament_history", history)
        for key, value in self.field_confidences.items():
            numbers([value], key, 1, 0, 1, fractional=True)
        object.__setattr__(self, "field_confidences", _frozen(self.field_confidences))
        object.__setattr__(self, "unknown_fields", _fields(self.unknown_fields))

    @property
    def color_sums(self):
        return dict(zip(COLORS, map(sum, self.discipline_levels)))

    @property
    def stats_actual(self):
        return tuple(map(display_to_actual, self.stats_display))

    @property
    def stat_caps_actual(self):
        return tuple(map(display_to_actual, self.stat_caps_display))

    @property
    def blue_sum(self):
        return sum(self.discipline_levels[0])

    @property
    def red_sum(self):
        return sum(self.discipline_levels[1])

    @property
    def yellow_sum(self):
        return sum(self.discipline_levels[2])

    @property
    def heat_triggers_crossed(self):
        return {c: total // 50 for c, total in self.color_sums.items()}

    @property
    def uaf_factor_400_reached(self):
        return {c: total >= 400 for c, total in self.color_sums.items()}

    @property
    def permanent_training_bonus_pct(self):
        bonus = (0, 1, 3, 7, 12, 17)
        wins = (sum(row[i] for row in self.tournament_history if row is not None) for i in range(3))
        return sum(bonus[min(5, w // 5 + 1)] if w else 0 for w in wins)
