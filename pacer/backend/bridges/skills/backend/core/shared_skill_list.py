"""Stage-local snapshots shared by D1, Pacer and standalone skill learning.

No runtime imports: Pacer loads this module by filename in its own interpreter.
Skill ids are owned by the calling catalog. Cutoffs are inclusive, one-based
positions in the saved array, never the numeric part of a tier id.
"""
from __future__ import annotations


def _name(value):
    if not isinstance(value, str) or not value.strip() or len(value) > 160:
        raise ValueError("skill_list_text_invalid")
    return value.strip()


def _entries(values):
    if not isinstance(values, list):
        raise ValueError("skill_list_entries_invalid")
    return list(dict.fromkeys(_name(entry) for entry in values))


def normalize_skill_list(value):
    """Validate the complete binding without dropping the user's later tiers."""
    if not isinstance(value, dict):
        raise ValueError("skill_list_invalid")
    identity, name = _name(value.get("id")), _name(value.get("name"))
    if "tiers" not in value and "skill_ids" in value:
        tiers = [{"id": "T0", "label": "必学", "skills": value["skill_ids"]}]
        through = 1
    else:
        tiers, through = value.get("tiers"), value.get("through")
    if not isinstance(tiers, list) or not 1 <= len(tiers) <= 8:
        raise ValueError("skill_list_tiers_invalid")
    if type(through) is not int or not 1 <= through <= len(tiers):
        raise ValueError("skill_list_through_invalid")
    result, ids = [], set()
    for n, tier in enumerate(tiers):
        if not isinstance(tier, dict):
            raise ValueError("skill_list_tier_invalid")
        key = _name(tier.get("id", f"T{n}"))
        if key in ids:
            raise ValueError("skill_list_duplicate_tier")
        ids.add(key)
        result.append(dict(id=key, label=_name(tier.get("label", key)), skills=_entries(tier.get("skills"))))
    return dict(id=identity, name=name, tiers=result, avoid=_entries(value.get("avoid", [])), through=through)


def resolve_skill_list(value):
    """Return an independent, ordered allowlist. Exclusions always win."""
    if value is None:
        return dict(id="", name="", tiers=[], avoid=[], through=0, skill_ids=[])
    result = normalize_skill_list(value)
    result["tiers"] = result["tiers"][:result["through"]]
    seen = set(result["avoid"])
    result["skill_ids"] = []
    for tier in result["tiers"]:
        tier["skills"] = [entry for entry in tier["skills"] if entry not in seen]
        seen.update(tier["skills"])
        result["skill_ids"].extend(tier["skills"])
    return result
