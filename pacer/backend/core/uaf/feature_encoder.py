"""GC3 NNInputV1 layout and goal conditioning for a single UAF decision turn."""

from __future__ import annotations

import copy
import json
import math
import os
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

import numpy as np

from .actions import CONSULT_TYPES, decode_action
from .contracts import ACTION_COUNT, BASE_FEATURES, COLORS, CONDITION_FEATURES, display_to_actual, integer
from .static_lookup import LINK_CHARACTERS


@dataclass
class EncodedTurn:
    board: dict
    features: np.ndarray
    condition: np.ndarray
    legal_mask: np.ndarray
    legal_actions: list
    estimated_fields: dict

    @property
    def tensor(self):
        return np.concatenate((self.features, self.condition)).reshape(1, -1)


def _required(mapping, key):
    if not isinstance(mapping, dict) or mapping.get(key) is None:
        raise ValueError(f"missing required field {key}")
    return mapping[key]


def _vector(values, shape, name):
    array = np.asarray(values)
    if array.shape != shape or array.dtype.kind not in "iuf":
        raise ValueError(f"{name} requires a numeric array of shape {shape}")
    array = array.astype(np.float32)
    if not np.isfinite(array).all():
        raise ValueError(f"{name} contains nonfinite values")
    return array


def _number(value, name):
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError(f"{name} requires a finite number")
    return value


def _bool(value, name):
    if type(value) is not bool:
        raise ValueError(f"{name} requires a boolean")
    return value


def _items(value, size, name):
    if not isinstance(value, (list, tuple)) or len(value) != size:
        raise ValueError(f"{name} requires {size} items")
    return value


def _color(value):
    if isinstance(value, str) and value in COLORS:
        return COLORS.index(value)
    return integer(value, "training color", 0, 2)


def _onehot(size, index):
    result = np.zeros(size, dtype=np.float32)
    result[index] = 1
    return result


_CM = {
    "cm_mid_long": ([1650, 1450, 1250, 1050, 1200], [1550, 1350, 1150, 950, 1100],
                    [1.05, 1.55, 1.2, .75, 1.0]),
    "cm_short_mile": ([1600, 650, 1450, 1200, 1200], [1550, 600, 1200, 1100, 1100],
                      [1.1, .25, 1.6, .85, 1.05]),
}
_PARENT = "parent_27g1_dense_schedule"
_TOURNAMENTS = (24, 36, 48, 60, 72)


def _profile_name(profile):
    return profile if isinstance(profile, str) else _required(profile, "name")


def _calendar(turn, goals, schedule):
    blocked = set(goals) | set(schedule)
    tournament = next((t for t in _TOURNAMENTS if t > turn), 78)
    free = sum(t not in blocked for t in range(turn, tournament))
    start = min((t for t in blocked if t >= turn), default=78)
    end = start
    while end in blocked:
        end += 1
    return free / 12, (start - turn) / 12, (end - start) / 6


def encode_goal_condition(board, profile):
    """Encode the 40 GC3 channels using display stats and this career's calendar."""
    name = _profile_name(profile)
    spec = {} if isinstance(profile, str) else profile
    if name not in (*_CM, "pure_uc_mayano", _PARENT):
        raise ValueError(f"unknown goal profile {name}")
    turn = integer(_required(board, "turn"), "turn", 0, 77)
    goals = _required(board, "goal_turns")
    if not isinstance(goals, (list, tuple)):
        raise ValueError("goal_turns must be a list")
    for t in goals:
        integer(t, "goal turn", 0, 77)
    if turn in goals or len(set(goals)) != len(goals):
        raise ValueError("invalid decision turn or duplicate goal_turns")
    stats = _vector(_required(board, "stats"), (5,), "stats")
    levels = _vector(_required(board, "discipline_levels"), (3, 5), "discipline_levels")
    if np.any(stats < 0) or np.any((levels < 0) | (levels > 100)) or np.any(levels != np.floor(levels)):
        raise ValueError("invalid stats or discipline levels")
    target_level = integer(_required(board, "uaf_target_level"), "uaf_target_level", 10, 60)
    if target_level % 10:
        raise ValueError("invalid tournament target level")
    schedule = {}
    c = np.zeros(CONDITION_FEATURES, np.float32)
    c[13:18] = 1
    if name in _CM:
        target, floor, weights = [
            _vector(spec.get(key, default), (5,), key)
            for key, default in zip(("target", "floor", "weights"), _CM[name])
        ]
        short = name == "cm_short_mile"
        if short != (target[1] < 1000) or min(weights) < 0 or max(weights) <= 0:
            raise ValueError("invalid CM route or weights")
        c[:5] = np.clip((target - stats) / 600, -1, 2)
        c[5:10] = np.clip((floor - stats) / 600, -1, 2)
        c[10 if short else 11] = 1
        c[13:18] = weights / weights.mean()
    elif {"target", "floor", "weights"}.intersection(spec):
        raise ValueError("CM overrides require a CM profile")
    if name == _PARENT:
        raw = _required(spec, "scheduled_g1_map")
        if not isinstance(raw, dict):
            raise ValueError("scheduled_g1_map requires actual turn-to-race entries")
        for key, race in raw.items():
            t = int(key) if isinstance(key, str) and key.isdecimal() else key
            integer(t, "scheduled turn", 0, 77)
            if t in schedule or not isinstance(race, str) or not race.strip():
                raise ValueError("invalid scheduled race")
            schedule[t] = race
        c[12] = 1
    elif "scheduled_g1_map" in spec:
        raise ValueError("scheduled_g1_map requires the parent profile")
    c[18:21] = _calendar(turn, goals, schedule)
    c[21:24] = np.maximum(0, target_level - levels).sum(axis=1) / 50
    skin = _bool(_required(board, "bad_skin"), "bad_skin")
    unlocked = _bool(_required(board, "ryoka_unlocked"), "ryoka_unlocked")
    outings = integer(_required(board, "ryoka_outings_completed"), "outings", 0, 5)
    vital = _number(_required(board, "vital"), "vital")
    maximum = _number(_required(board, "max_vital"), "max_vital")
    if not 1 <= maximum <= 1000 or not 0 <= vital <= maximum:
        raise ValueError("invalid current or maximum vitality")
    streak = integer(_required(board, "race_streak"), "race_streak", 0, 78)
    mood = integer(_required(board, "mood"), "mood", 1, 5)
    remaining = integer(_required(board, "consultation_remaining"), "consultation_remaining", 0, 3)
    c[24:32] = (skin, unlocked and outings == 2, stats.min() / 600,
                sum(t >= turn for t in schedule) / 27, vital / maximum,
                min(streak, 6) / 6, turn / 78, remaining / 3)
    c[32:35] = np.clip((400 - levels.sum(axis=1)) / 200, -.5, 2)
    c[35:] = (skin, (mood - 2) / 2, vital / maximum, min(1, streak / 4), remaining / 3)
    return c


def _summer(turn):
    return 36 <= turn <= 39 or 60 <= turn <= 63


def base_legal_mask(board):
    """The 53 Game::isLegal bits embedded at NNInputV1[6:59]."""
    turn = integer(_required(board, "turn"), "turn", 0, 77)
    remaining = integer(_required(board, "consultation_remaining"), "consultation_remaining", 0, 3)
    colors = [COLORS[_color(v)] for v in _items(_required(board, "training_colors"), 5, "colors")]
    legal = [True] * 5
    for mode in CONSULT_TYPES:
        if mode.source == "all":
            present = all(c in colors for c in COLORS if c != mode.target)
            legal.extend([present and remaining >= mode.cost] * 5)
        else:
            available = remaining >= mode.cost and mode.source in colors
            legal.extend(available and c in (mode.source, mode.target) for c in colors)
    return np.array([*legal, True, not _summer(turn), 12 < turn < 72], dtype=bool)


def _action_name(index, board, explicit):
    action = decode_action(index)
    if action.kind == "train":
        train = f"train:{action.slot}"
        mode = action.consult
        return f"consult:{mode.source}:{mode.target}+{train}" if mode else train
    if index == 51 and board["ryoka_unlocked"] and board["ryoka_outings_completed"] < 5:
        return "ryoka_outing"
    if index == 52:
        name = explicit or board.get("race_action_id", "upstream_race")
        if name != "upstream_race" and not (isinstance(name, str) and name.startswith("race:") and name[5:].strip()):
            raise ValueError("invalid race action ID")
        return name
    return action.kind


def build_legal_mask(board, profile, *, allow_controls=True):
    """Intersect confirmed controls with scenario legality, or validate an explicit mask."""
    base = base_legal_mask(board)
    allowed = np.append(base, _bool(_required(board, "bad_skin"), "bad_skin") and not _summer(board["turn"]))
    if _profile_name(profile) == _PARENT:
        allowed[52] = False
    actions = board.get("actions")
    mask = board.get("legal_mask")
    if actions is not None:
        _items(actions, ACTION_COUNT, "actions")
        if any(a is not None and not (isinstance(a, str) and a.strip()) for a in actions):
            raise ValueError("actions must be strings or null")
        action_mask = [a is not None for a in actions]
        if mask is None:
            mask = action_mask
        elif list(mask) != action_mask:
            raise ValueError("actions and legal_mask disagree")
    if mask is None and allow_controls:
        controls = _required(board, "legal_controls")
        trains = [_bool(v, "train") for v in _items(_required(controls, "train"), 5, "train")]
        consult = _bool(_required(controls, "consultation"), "consultation")
        mask = [trains[i % 5] and (i < 5 or consult) for i in range(50)]
        mask.extend(_bool(_required(controls, k), k) for k in ("rest", "outing", "race", "infirmary"))
        mask = (allowed & mask).tolist()
    mask = np.array([_bool(v, "legal_mask") for v in _items(mask, ACTION_COUNT, "legal_mask")])
    if not mask.any() or np.any(mask & ~allowed):
        raise ValueError("empty mask or illegal action for current colors, consultations or turn")
    names = [None] * ACTION_COUNT
    for index in np.flatnonzero(mask):
        explicit = actions[index] if actions is not None else None
        names[index] = _action_name(int(index), board, explicit)
        if explicit is not None and explicit != names[index]:
            raise ValueError(f"action ID disagrees with slot {index}")
    return mask, names


def encode_strict(request):
    board = _required(request, "board")
    provenance = _required(board, "features_provenance")
    source = _required(provenance, "source")
    if (provenance.get("kind") != "verified_nninput_v1" or not isinstance(source, str)
            or not source.strip() or board.get("estimated_fields") or board.get("unknown_fields")
            or provenance.get("estimated_count")):
        raise ValueError("strict inference requires verified_nninput_v1 features and observed inputs")
    flat = board.get("features")
    features = None if flat is None else _vector(flat, (BASE_FEATURES,), "features")
    if board.get("global_nn587") is not None or board.get("card_nn89") is not None:
        glob = _vector(_required(board, "global_nn587"), (587,), "global_nn587")
        cards = _vector(_required(board, "card_nn89"), (6, 89), "card_nn89")
        split = np.concatenate((glob, cards.ravel()))
        if features is not None and not np.array_equal(features, split):
            raise ValueError("flat and split 1121 features disagree")
        features = split
    if features is None:
        raise ValueError("missing 1121 features")
    profile = _required(request, "profile")
    condition = encode_goal_condition(board, profile)
    mask, actions = build_legal_mask(board, profile, allow_controls=False)
    goals = np.isin(np.arange(78), board["goal_turns"])
    # The UI drops an odd internal point at and above the 1200 threshold.
    display = _vector(board["stats"], (5,), "stats")
    lower = display + np.maximum(0, display - 1200)
    stat_channels = features[229:234]
    stats_match = np.isclose(stat_channels, lower * .003, rtol=0, atol=1e-6)
    stats_match |= (display >= 1200) & np.isclose(stat_channels, (lower + 1) * .003, rtol=0, atol=1e-6)
    colors = [_color(c) for c in board["training_colors"]]
    if (not np.isclose(features[0], np.log(6), rtol=0, atol=1e-6)
            or np.any(features[1:6]) or not np.isin(features[6:59], (0, 1)).all()
            or not np.array_equal(features[60:138], _onehot(78, board["turn"]))
            or not np.array_equal(features[138:216], goals)
            or not np.isclose(features[222], (board["vital"] - 50) * .02, atol=1e-6)
            or not np.isclose(features[223], (board["max_vital"] - 100) * .1, atol=1e-6)
            or not np.array_equal(features[224:229], _onehot(5, board["mood"] - 1))
            or not stats_match.all() or not np.array_equal(features[284:299], np.eye(3)[colors].ravel())
            or not np.allclose(features[299:419:8], np.ravel(board["discipline_levels"]) * .02, rtol=0, atol=1e-6)
            or not np.array_equal(features[420:424], _onehot(4, board["consultation_remaining"]))
            or np.any(mask[:53] & (features[6:59] != 1))):
        raise ValueError("fixed NNInputV1 channels or embedded legality disagree with board")
    return EncodedTurn(board, features, condition, mask, actions, {})


# SupportCard::getCardParamNNInputV1 writes 77 channels starting at person offset 12.
_EFFECTS = {
    1: (6, .04), 2: (7, .02), 8: (8, .05), 27: (9, .04), 28: (10, .05), 31: (11, .2),
    3: (0, .5), 4: (1, .5), 5: (2, .5), 6: (3, .5), 7: (4, .5), 30: (5, .5),
}
_CARD_TYPES = ("speed", "stamina", "power", "guts", "wisdom", "friend", "group")
_FRIEND_VITAL = {1: (1.4, 1.45, 1.5, 1.55, 1.6), 2: (1.2, 1.23, 1.26, 1.3, 1.3)}
_FRIEND_STATUS = {1: (1.2, 1.21, 1.23, 1.25, 1.25), 2: (1.1, 1.11, 1.13, 1.15, 1.15)}


def _card_type(value):
    if value in _CARD_TYPES:
        return _CARD_TYPES.index(value)
    if isinstance(value, str) and value in tuple("速耐力根智友团"):
        return "速耐力根智友团".index(value)
    return integer(value, "card type", 0, 6)


@lru_cache(maxsize=4)
def _read_database(path, mtime_ns):
    with path.open(encoding="utf-8-sig") as stream:
        return json.load(stream)


def _database(path):
    if path is None:
        return {}
    path = Path(path).resolve()
    return _read_database(path, path.stat().st_mtime_ns)


def _base_parameters(card, level):
    values = card["cardValue"][level]
    result = np.zeros(77, np.float32)
    result[card["cardType"]] = 1
    for index, key, scale in (
        (7, "youQing", .04), (8, "ganJing", .02), (9, "xunLian", .05),
        (16, "wizVitalBonus", .2), (23, "hintProbIncrease", .02), (24, "deYiLv", .02),
        (25, "failRateDrop", .04), (26, "vitalCostDrop", .05),
    ):
        result[index] = values.get(key, 0) * scale
    result[10:16] = _vector(values["bonus"], (6,), "bonus") * .5
    result[17:23] = _vector(values["hintBonus"], (6,), "hintBonus") * .05
    return result


def _representative(db, typ, level):
    if typ == 5:
        return db.get("30188")
    candidates = [c for c in db.values() if c["cardType"] == typ and c.get("rarity") == 3
                  and c["cardValue"][level].get("filled")]
    if not candidates:
        return None
    vectors = np.stack([_base_parameters(c, level)[7:27] for c in candidates])
    distances = np.abs(vectors - np.median(vectors, axis=0)).sum(axis=1)
    return candidates[int(np.argmin(distances))]


def _unique_parameters(result, card, counts):
    flags, effect = result[29:64], result[64:]
    typ = card.get("uniqueEffectType", 0)
    p = card.get("uniqueEffectParam", [])

    def write(key, value):
        if key < 0 or key in (0, 15, 19):
            return
        if key == 41:
            effect[:5] = .5
            return
        if key not in _EFFECTS:
            raise ValueError(f"unsupported unique effect key {key}")
        index, scale = _EFFECTS[key]
        effect[index] = value * scale

    if typ in (0, 3, 4, 7, 8, 9, 10, 11, 12, 13, 14, 18, 19):
        flags[typ] = 1
    elif typ in (1, 2):
        if p[1] not in (80, 100):
            raise ValueError(f"unsupported bond threshold {p[1]}")
        flags[1 if p[1] == 80 else 2] = 1
        write(p[2], p[3])
        write(p[4], p[5])
        if card["cardId"] == 30137:
            write(1, 10)
            write(2, 15)
    elif typ == 6:
        flags[6] = 1
        write(1, p[1] * p[3])
    elif typ == 16:
        idx = {(1, 5): 16, (1, 3): 30, (2, 3): 31, (3, 3): 32}.get((p[1], p[4]))
        if idx is None:
            raise ValueError(f"unsupported skill-count effect {p}")
        flags[idx] = 1
        write(p[2], p[4] * p[3])
    elif typ == 17:
        flags[17] = 1
        write(8, p[3])
    elif typ == 20:
        flags[20] = 1
        for index, count in enumerate(counts[:5]):
            if count:
                write(index + 3, min(count, 2))
        if counts[5] + counts[6]:
            write(30, min(counts[5] + counts[6], 2))
    elif typ == 21:
        if sum(n > 0 for n in counts) >= p[1]:
            flags[21] = 1
            write(p[2], p[3])
    elif typ not in (5, 15):
        raise ValueError(f"unsupported unique effect type {typ}")


@dataclass
class _Card:
    identity: int | None
    typ: int | None
    level: int
    record: dict | None
    effects: dict
    bond: float
    positions: set
    shining: set
    hint: bool


def _resolve_card(slot, card, db, turn, estimates):
    prefix = f"cards[{slot}]."
    for key, reason in card.get("estimated_fields", {}).items():
        estimates[prefix + key] = reason
    identity = card.get("card_id")
    level = card.get("limit_break")
    if identity is not None:
        identity = int(identity)
        if identity >= 100000:
            identity, packed_level = divmod(identity, 10)
            if level is not None and level != packed_level:
                raise ValueError("packed card ID and limit_break disagree")
            level = packed_level
    if level is None:
        level = 4
        estimates[prefix + "limit_break"] = "unknown limit break assumed fully uncapped"
    integer(level, "limit_break", 0, 4)
    record = db.get(str(identity))
    typ = card.get("type", card.get("card_type"))
    if typ is not None:
        typ = _card_type(typ)
    if record:
        if typ is not None and typ != record["cardType"]:
            estimates[prefix + "type"] = "database type used for matched identity"
        typ = record["cardType"]
    if record is None or not record["cardValue"][level].get("filled"):
        record = _representative(db, typ, level) if typ is not None and db else None
        reason = "card parameters unavailable, neutral static channels"
        if record:
            identity = record["cardId"]
            reason = f"same-type representative card {identity} at limit break {level}"
        estimates[prefix + "parameters"] = reason
    effects = record["cardValue"][level] if record else {}
    if record and record.get("uniqueEffectType") == 18:
        estimates[prefix + "unique"] = "friend identity outside training harness"
    bond = card.get("bond")
    if bond is None:
        if card.get("bond_range") is not None:
            low, high = _vector(card["bond_range"], (2,), "bond range")
            if not 0 <= low <= high <= 100:
                raise ValueError("invalid bond range")
            bond = float((low + high) / 2)
            estimates.setdefault(prefix + "bond", "midpoint of visual bond range")
        else:
            bond = min(100, effects.get("initialJiBan", 0) + 2 * turn)
            estimates[prefix + "bond"] = "initial bond (zero if unavailable) plus two per turn"
    if not 0 <= _number(bond, "bond") <= 100:
        raise ValueError("bond outside 0..100")
    positions = card.get("trainings")
    if positions is None:
        positions = []
        estimates[prefix + "trainings"] = "unknown training assignments omitted"
    positions = {_card_type(p) for p in positions}
    if any(p >= 5 for p in positions):
        raise ValueError("invalid training position")
    shining = card.get("shining_trainings")
    if shining is None:
        shining = {p for p in positions if p == typ and bond >= 80}
        estimates[prefix + "shining_trainings"] = "inferred from position, type and bond"
    else:
        shining = {_card_type(p) for p in shining}
        if not shining <= positions:
            raise ValueError("shining outside assigned positions")
    if card.get("hint") is None:
        estimates[prefix + "hint"] = "unread hint assumed absent"
    hint = False if card.get("hint") is None else _bool(card["hint"], "hint")
    return _Card(identity, typ, level, record, effects, bond, positions, shining, hint)


def _encode_cards(inputs, db, turn, mood, estimates):
    cards = [_resolve_card(i, c, db, turn, estimates)
             for i, c in enumerate(_items(inputs, 6, "cards"))]
    counts = [sum(c.typ == t for c in cards) for t in range(7)]
    blocks = np.zeros((6, 89), np.float32)
    meta = dict(ryoka_type=0, ryoka_status_bonus=1., ryoka_vital_bonus=1.,
                ryoka_guyou_effective=False, race_bonus=0)
    for block, card in zip(blocks, cards):
        block[:4] = [card.bond / 100, card.bond >= 80, card.bond >= 100, card.hint]
        for pos in card.positions:
            block[7 + pos] = 1
        if card.record:
            block[12:] = _base_parameters(card.record, card.level)
            _unique_parameters(block[12:], card.record, counts)
        elif card.typ is not None:
            block[12 + card.typ] = 1
        meta["race_bonus"] += card.effects.get("saiHou", 0)
        if card.identity in (30188, 10104):
            # NNInput uses SSR=1 and R=2 for the friend type one-hot.
            friend = 1 if card.identity == 30188 else 2
            meta.update(ryoka_type=friend, ryoka_guyou_effective=friend == 1 and card.bond >= 60,
                        ryoka_vital_bonus=_FRIEND_VITAL[friend][card.level],
                        ryoka_status_bonus=_FRIEND_STATUS[friend][card.level])
    multipliers = []
    for t in range(5):
        present = [c for c in cards if t in c.positions]
        training = sum(c.effects.get("xunLian", 0) for c in present)
        motivation = sum(c.effects.get("ganJing", 0) for c in present)
        friend = math.prod(1 + .01 * c.effects.get("youQing", 0) for c in present if t in c.shining)
        multipliers.append((1 + .05 * len(present)) * (1 + .01 * training)
                           * (1 + .1 * (mood - 3) * (1 + .01 * motivation)) * friend)
    meta["train_card_multipliers"] = multipliers
    return blocks, meta


def _discipline_levels(board, estimates):
    if board.get("discipline_levels") is not None:
        return board["discipline_levels"]
    totals = _items(_required(board, "color_totals"), 3, "color_totals")
    partial = _items(board.get("partial_discipline_levels", [[None] * 5] * 3), 3, "partial levels")
    result = []
    for color, total, row in zip(COLORS, totals, partial):
        row = list(_items(row, 5, "partial level row"))
        unknown = [i for i, level in enumerate(row) if level is None]
        known = sum(integer(v, "discipline level", 0, 100) for v in row if v is not None)
        residual = integer(total, "color total", 0, 500) - known
        if not 0 <= residual <= 100 * len(unknown):
            raise ValueError(f"partial levels disagree with {color} total")
        if unknown:
            quotient, remainder = divmod(residual, len(unknown))
            for j, i in enumerate(unknown):
                row[i] = quotient + int(j < remainder)
                estimates[f"discipline_levels.{color}.{i}"] = "distributed residual of observed color total"
        result.append(row)
    return result


def _training_features(board, estimates):
    training = np.empty((5, 7))
    risks, gains, shines = [], [], []
    for i, row in enumerate(board["trainings"]):
        prefix = f"trainings[{i}]."
        estimates.update({prefix + k: reason for k, reason in row.get("estimated_fields", {}).items()})
        displayed = _items(_required(row, "gains"), 6, "gains")
        for gain in displayed:
            integer(gain, "displayed gain", 0)
        raw = row.get("raw_gains")
        if raw is None:
            raw = [display_to_actual(stat + gain) - display_to_actual(stat)
                   for stat, gain in zip(board["stats"], displayed[:5])]
            raw.append(displayed[5])
            estimates[prefix + "raw_gains"] = "inverse of displayed gains, hidden odd points and caps unavailable"
        training[i, :6] = _vector(raw, (6,), "raw_gains").astype(np.float64) * .02
        shine = _bool(_required(row, "shining"), "shining")
        delta = row.get("vital_delta")
        if delta is None:
            delta = max(-board["vital"], -5 if i == 4 and shine else -15)
            estimates[prefix + "vital_delta"] = "base cost with wisdom rainbow proxy"
        elif row.get("vital_delta_estimated"):
            estimates.setdefault(prefix + "vital_delta", "caller-estimated preview vitality change")
        training[i, 6] = _number(delta, "vital_delta") * .05
        risks.append(integer(_required(row, "failure_rate"), "failure_rate", 0, 100))
        shines.append(shine)

        # Old trace files stored the preview in level_gain, including +0 at MAX.
        level = row.get("selected_level")
        if level is None:
            color = board["training_colors"][i]
            if ("discipline_levels" not in estimates
                    and f"discipline_levels.{COLORS[color]}.{i}" not in estimates):
                level = board["discipline_levels"][color][i]
        if level is not None:
            integer(level, "selected_level", 0, 100)
        visible = row.get("visible_effective_level_gain", row.get("level_gain"))
        if visible is not None:
            visible = integer(visible, "visible level gain", 0)
            if level is not None:
                visible = min(visible, 100 - level)
        elif level == 100:
            visible = 0
        raw_level = row.get("model_raw_level_gain")
        if raw_level is None:
            raw_level = row.get("level_gain")
            if raw_level is None:
                raw_level = visible
            if raw_level is None:
                raise ValueError(f"{prefix}missing level gain")
            estimates[prefix + "model_raw_level_gain"] = "preview used as proxy for uncapped model gain"
        row["visible_effective_level_gain"] = visible
        row["model_raw_level_gain"] = integer(raw_level, "model raw level gain", 0)
        gains.append(raw_level)
    return training.ravel(), np.asarray(risks) * .02, np.asarray(gains) * .2, shines


_BASE_CAP = np.array([2200, 1800, 1800, 1800, 1400])
_WIN_BONUS = (0, 1, 1, 1, 1, 3, 3, 3, 3, 3, 7, 7, 7, 7, 7, 12, 12, 12, 12, 12, 17, 17, 17, 17, 17, 17)


def _character_channels(x, b, optional, uma):
    x[59] = optional("is_link_uma", (b.get("uma_id") or 0) // 100 in LINK_CHARACTERS,
                     "costume ID link lookup, neutral if unknown")
    turn = b["turn"]
    x[60:138] = _onehot(78, turn)
    x[138:216] = np.isin(np.arange(78), b["goal_turns"])
    growth = optional("growth_bonuses", uma.get("fiveStatusBonus", [0] * 5),
                      "training database growth bonuses, neutral if unmatched")
    x[216:221] = _vector(growth, (5,), "growth").astype(np.float64) * .05
    x[221] = (optional("event_strength", 20, "simulator default event strength") - 20) * .2
    x[222:224] = ((b["vital"] - 50) * .02, (b["max_vital"] - 100) * .1)
    x[224:229] = _onehot(5, b["mood"] - 1)
    actual = optional("raw_stats", [display_to_actual(v) for v in b["stats"]], "lower bound from display stats")
    x[229:234] = np.asarray(_items(actual, 5, "raw_stats")) * .003
    blue = np.asarray(_items(optional("blue_factors", [0] * 5, "unknown inherited factors"), 5, "blue factors"))
    if b.get("stat_caps") is not None:
        caps = [display_to_actual(v) for v in _items(b["stat_caps"], 5, "stat_caps")]
    else:
        caps = (_BASE_CAP + np.floor(blue * 5.34 * 2) + blue * 2 * sum(turn >= t for t in (30, 54))).tolist()
    cap = optional("raw_stat_caps", caps, "display cap inversion or base cap plus blue factors")
    x[234:239] = (np.asarray(_items(cap, 5, "raw_stat_caps")) - _BASE_CAP) * .01
    rate = optional("pt_score_rate", 2., "default skill point score rate")
    stars = optional("uma_stars", uma.get("star", 3), "training database rarity, three stars if unknown")
    score = optional("skill_score", 170 * (stars - 2) if stars >= 3 else 120 * stars,
                     "initial unique skill only")
    bias = optional("failure_rate_bias", 0, "neutral practice status")
    x[239:245] = ((rate * _number(_required(b, "skill_pt"), "skill_pt") + score) * .0002, rate - 2,
                  min(bias, 0) * .5, max(bias, 0) * .5,
                  optional("aijiao", False, "unknown charming status"),
                  optional("positive_thinking", False, "unknown positive-thinking status"))
    x[245:250] = blue * .1
    extra = _items(optional("extra_factors", [0] * 6, "unknown extra inherited factors"), 6, "extra factors")
    x[250:255] = np.asarray(extra[:5]) * .03
    x[255] = extra[5] * .01


def _scenario_channels(x, b, optional, meta, estimates):
    turn = b["turn"]
    x[256] = optional("race_bonus", meta["race_bonus"], "resolved deck race bonus") * .03
    friend = optional("ryoka_type", meta["ryoka_type"], "resolved friend identity")
    npc = optional("npc", [{} for _ in range(3)], "unknown NPCs have neutral bond and positions")
    for i, person in enumerate(_items(npc, 3, "npc")):
        if i == 2 and friend:
            break
        for key in ("bond", "trainings"):
            if key not in person:
                estimates[f"npc[{i}].{key}"] = "missing NPC reading, neutral value"
        bond = person.get("bond", 0)
        offset = 257 + 7 * i  # NNInputV1 overlaps the final two slots of adjacent NPCs.
        x[offset:offset + 4] = [bond * .01, bond >= 40, bond >= 60, bond >= 80]
        for pos in person.get("trainings", []):
            x[offset + 4 + integer(pos, "NPC training", 0, 4)] = 1
    x[284:299] = np.eye(3)[b["training_colors"]].ravel()
    levels = np.asarray(b["discipline_levels"], dtype=int)
    threshold = max(10, 10 * (turn // 12))
    slots = x[299:419].reshape(15, 8)
    for row, level in zip(slots, levels.ravel()):
        row[0] = level * .02
        row[1 + min(5, level // 10)] = 1
        row[7] = level >= threshold or threshold > 50
    previous = b.get("last_action") or ""
    x[419] = optional("last_turn_nontraining", bool(previous and "train:" not in previous),
                      "previous action or neutral when unknown")
    x[420:424] = _onehot(4, b["consultation_remaining"])
    heat = optional("heat_remaining", [0] * 3, "unread heat duration assumed inactive")
    for row, count in zip(x[424:442].reshape(3, 6), _items(heat, 3, "heat")):
        row[min(5, integer(count, "heat count", 0))] = 1
    if friend:
        stage = 2 if b["ryoka_unlocked"] else int(bool(b.get("ryoka_first_event_seen")))
        x[442:444] = _onehot(2, integer(friend, "ryoka_type", 1, 2) - 1)
        x[444:447] = _onehot(3, integer(optional("ryoka_stage", stage, "outing unlock/event evidence"), "ryoka_stage", 0, 2))
        x[447:453] = _onehot(6, b["ryoka_outings_completed"])
        for i, key, scale in [(453, "ryoka_vital_bonus", 2), (454, "ryoka_status_bonus", 4)]:
            x[i] = scale * (optional(key, meta[key], "friend rarity and limit break") - 1)
        x[455] = optional("ryoka_guyou_effective", meta["ryoka_guyou_effective"], "friend bond threshold")
    for row, total in zip(x[456:495].reshape(3, 13), levels.sum(axis=1)):
        quotient = total // 50
        row[:2] = (total * .004, (50 * (quotient + 1) - total) * .02)
        row[2 + min(10, quotient)] = 1
    tournaments = sum(turn >= t for t in _TOURNAMENTS)
    possible = tournaments * 5
    wins = _items(optional("tournament_color_wins", [possible] * 3, "missing tournament history assumes all wins"),
                  3, "tournament wins")
    for row, count in zip(x[495:516].reshape(3, 7), wins):
        row[min(6, max(0, possible - integer(count, "wins", 0, 25)))] = 1
    bonus = sum(_WIN_BONUS[count] for count in wins)
    x[516] = optional("permanent_training_bonus_pct", bonus, "accumulated tournament wins") * .02
    x[517:552], x[552:557], x[557:562], x[562:567] = _training_features(b, estimates)
    losses = optional("have_lose_color", [w < possible for w in wins], "color win history")
    x[567] = optional("have_lose", any(losses), "color loss flags")
    x[568] = optional("have_big_lose", tournaments == 1 and sum(possible - w for w in wins) > 3,
                      "first tournament losses, later event history unknown")
    x[569:572] = _items(losses, 3, "color loss flags")
    multiplier = optional("train_card_multipliers", meta["train_card_multipliers"],
                          "visible participation and base effects, dynamic unique modifiers omitted")
    x[572:577] = np.asarray(_items(multiplier, 5, "card multipliers")) - 1
    # Channels 577:587 are reserved.


def encode_approximate_live(request, *, card_db_path=None, uma_db_path=None):
    """Return derived model input and field-level estimates, preserving the caller's readings.

    Supply the training cardDB.json and umaDB.json by argument or environment. If
    only the card database is configured, its sibling umaDB.json is used if present.
    Omitted databases use neutral parameters with explicit provenance.
    """
    b = copy.deepcopy(_required(request, "board"))
    profile = _required(request, "profile")
    estimates = dict(b.get("estimated_fields", {}))

    def optional(key, fallback, reason):
        if b.get(key) is not None:
            return b[key]
        estimates.setdefault(key, reason)
        return fallback

    turn = integer(_required(b, "turn"), "turn", 0, 77)
    b["uaf_target_level"] = optional("uaf_target_level", 10 + 10 * sum(turn >= t for t in _TOURNAMENTS),
                                     "target for the current tournament period")
    b["discipline_levels"] = _discipline_levels(b, estimates)
    condition = encode_goal_condition(b, profile)
    rows = _items(_required(b, "trainings"), 5, "trainings")
    b["training_colors"] = [_color(_required(row, "color")) for row in rows]
    mask, actions = build_legal_mask(b, profile)
    card_path = card_db_path or os.getenv("UAF_CARD_DB_PATH")
    uma_path = uma_db_path or os.getenv("UAF_UMA_DB_PATH")
    if uma_path is None and card_path:
        sibling = Path(card_path).with_name("umaDB.json")
        if sibling.is_file():
            uma_path = sibling
    cards, meta = _encode_cards(_required(b, "cards"), _database(card_path), turn, b["mood"], estimates)
    uma = _database(uma_path).get(str(b.get("uma_id")), {}) if b.get("uma_id") else {}
    x = np.zeros(BASE_FEATURES, dtype=np.float32)
    x[0] = np.log(6)
    x[6:59] = base_legal_mask(b)
    _character_channels(x, b, optional, uma)
    _scenario_channels(x, b, optional, meta, estimates)
    x[587:] = cards.ravel()
    if not np.isfinite(x).all():
        raise ValueError("nonfinite approximate NNInputV1")
    b["features_provenance"] = {"kind": "approximate_live_nninput_v1", "source": "structured board",
                                "estimated_count": len(estimates)}
    return EncodedTurn(b, x, condition, mask, actions, estimates)
