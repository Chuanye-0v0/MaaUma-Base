"""Freeze per-outfit evolution preferences into the existing D1 OCR contract."""
from functools import lru_cache
import json
from pathlib import Path

from .tiered_skill_compiler import normalize_evolution_policy

DATA = Path(__file__).resolve().parents[2] / "data"


@lru_cache(maxsize=1)
def _catalog(data):
    rows = json.loads((data / "skills/cn_larc_end/cn_skill_planner_catalog.json")
                      .read_text(encoding="utf-8-sig"))["skills"]
    by_key = {row["skill_id"]: row for row in rows}
    originals, branches = {}, {}
    for row in rows:
        if row.get("rarity") != "evolved":
            continue
        for link in row["knowledge"]["evolution"]:
            original = by_key[link["from_skill_id"]]
            key = str(link["card_id"]), str(original["knowledge"]["db_id"])
            originals[key] = original["name_zh_cn"]
            branches[key, str(row["knowledge"]["db_id"])] = row["name_zh_cn"]
    extra = data / "cn_uaf_end/evolution.json"
    if extra.is_file():
        try:
            payload = json.loads(extra.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            return originals, branches
        if isinstance(payload, dict) and payload.get("schema") == 1 and isinstance(payload.get("entries"), list):
            for row in payload["entries"]:
                if not isinstance(row, dict) or row.get("cn_verified") is not True:
                    continue
                if not all(row.get(k) for k in ("card_id", "from_skill_id", "skill_id", "from_name", "name")):
                    continue
                key = str(row["card_id"]), str(row["from_skill_id"])
                originals.setdefault(key, row["from_name"])
                branches.setdefault((key, str(row["skill_id"])), row["name"])
    return originals, branches


def freeze_evolution(policy, card_id):
    """Resolve IDs once for the selected trainee, without modifying any skill purchase list."""
    result = normalize_evolution_policy(policy)
    choices = result.pop("by_card", {}).get(card_id)
    if not result["enabled"] or not choices:
        return result
    originals, branches = _catalog(DATA)
    overrides = result["overrides"]
    for base, target in choices.items():
        key = card_id, base
        name = originals.get(key)
        if not name:
            continue
        if target == "default":
            overrides.pop(name, None)
        else:
            # Never bind another outfit's branch or an unverified translation.
            overrides[name] = branches.get((key, target), "skip")
    return result
