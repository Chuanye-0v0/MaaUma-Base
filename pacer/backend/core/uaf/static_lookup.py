"""Resolve the two opening databases once, before taking turn observations."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from pathlib import Path

from .contracts import UafDeckCard, UafStaticContext, ZERO5, ZERO6, integer


LINK_CHARACTERS = frozenset({9044, 1027, 1035, 1048, 1072, 1077})
RYOKA_CARDS = {10104: 1, 30188: 2}


def _load(source):
    if isinstance(source, Mapping):
        return source
    with Path(source).open(encoding="utf-8-sig") as stream:
        data = json.load(stream)
    if not isinstance(data, dict):
        raise ValueError(f"expected an ID-indexed database in {source}")
    return data


def _row(db, key, label):
    record = db.get(str(key), db.get(key))
    if not isinstance(record, Mapping):
        raise KeyError(f"{label} has no record for {key}")
    return record


class UafStaticLookup:
    def __init__(self, uma_db: Mapping | Path | str, card_db: Mapping | Path | str):
        self.uma_db = _load(uma_db)
        self.card_db = _load(card_db)

    @classmethod
    def from_repository(cls, root: Path | None = None):
        root = Path(root) if root is not None else Path(__file__).resolve().parents[4]
        for directory in (root / "db", root / "pacer/backend/data/db", root / "pacer/backend/data",
                          root / "data/db", root / "data", root / "upstream/umaai-uaf/db", root):
            uma, card = directory / "umaDB.json", directory / "cardDB.json"
            if uma.is_file() and card.is_file():
                return cls(uma, card)
        raise FileNotFoundError(f"no umaDB.json and cardDB.json pair in {root}; supply both sources")

    def _card(self, selection):
        # UmaAi's packed ID is base card ID * 10 + limit break.
        if type(selection) is int:
            card_id, limit_break = divmod(selection, 10)
        elif isinstance(selection, Mapping):
            card_id, limit_break = selection["card_id"], selection["limit_break"]
        else:
            card_id, limit_break = selection
        integer(card_id, "card_id", 1)
        integer(limit_break, "limit_break", 0, 4)
        row = _row(self.card_db, card_id, "cardDB")
        if "cardValue" in row:
            effects = row["cardValue"][limit_break]
        else:
            effects = row["base_effects"]
        if not isinstance(effects, Mapping) or effects.get("filled") is False:
            raise ValueError(f"missing base effects for card {card_id} at limit break {limit_break}")
        unique = row.get("unique", {k: v for k, v in row.items() if k.startswith("uniqueEffect")})
        return UafDeckCard(
            card_id, limit_break, effects, unique,
            effects.get("saiHou", effects.get("saihou", row.get("saihou", 0))),
            row.get("ryoka_type", RYOKA_CARDS.get(card_id, 0)),
            card_type=row.get("cardType"), is_link=row.get("charaId") in LINK_CHARACTERS,
        )

    def open_career(
        self, uma_id: int, deck: Sequence, *, blue_factors=ZERO5, extra_factors=ZERO6,
        goal_turns=None,
    ) -> UafStaticContext:
        """Resolve six (card_id, limit_break) pairs, equivalent mappings, or packed IDs."""
        row = _row(self.uma_db, uma_id, "umaDB")
        if goal_turns is None:
            # Raw umaDB lacks the three fixed URA races. A normalized schedule is complete.
            goal_turns = row["goal_turns"] if "goal_turns" in row else (*row["races"], 73, 75, 77)
        chara_id = row.get("charaId", uma_id // 100 if uma_id >= 100000 else uma_id)
        return UafStaticContext(
            uma_id=uma_id, growth_rates=row.get("growth_rates", row.get("fiveStatusBonus")),
            is_link_uma=row.get("is_link_uma", chara_id in LINK_CHARACTERS), goal_turns=goal_turns,
            deck=tuple(self._card(c) for c in deck), blue_factors=blue_factors, extra_factors=extra_factors,
        )
