"""Pure mid-career event triggers: full-discount learning & support unique priority.

No ADB, OCR, network access, or per-turn skill-page scanning. Consumes only
in-place settled hint observations and verified skill-page receipts.
Shared by UAF and L'Arc and loadable inside the isolated D1 skill worker.
"""
from __future__ import annotations

from copy import deepcopy
from decimal import Decimal
import math
import re

# Evidence-backed support unique rules from local supports.json (unique.type_0 == 116):
# - 30134 [璨烂]目白拉莫娜 (SSR intelligence, lv>=30): value_0=1 (speed), value_0_3=5
# - 30154 [宛如海鸥]目白善信 (SSR speed, lv>=30): value_0=3 (recovery), value_0_3=3
# Same-character cards with different card_id (e.g. 30175 power Ramonu) never match.
SUPPORT_UNIQUE_RULES: dict[str, dict] = {
    "30134": {
        "card_id": "30134",
        "label": "智高峰（目白拉莫娜）",
        "rarity": "SSR",
        "card_type": "intelligence",
        "min_level": 30,
        "category": "speed",
        "required": 5,
    },
    "30154": {
        "card_id": "30154",
        "label": "速善信（目白善信）",
        "rarity": "SSR",
        "card_type": "speed",
        "min_level": 30,
        "category": "recovery",
        "required": 3,
    },
}

_CARD_TYPE_ALIASES = {
    "wisdom": "intelligence",
    "智力": "intelligence",
    "intelligence": "intelligence",
    "wit": "intelligence",
    "speed": "speed",
    "速度": "speed",
    "stamina": "stamina",
    "耐力": "stamina",
    "power": "power",
    "力量": "power",
    "guts": "guts",
    "毅力": "guts",
    "friend": "friend",
    "友人": "friend",
    "group": "group",
    "团队": "group",
}

_HINT_GAIN = re.compile(r"[“「『\"]([^”」』\"]+)[”」』\"]的启发等级提升了(\d+)")
_DISCOUNT_TO_LEVEL = (
    (40.0, 5),
    (35.0, 4),
    (30.0, 3),
    (20.0, 2),
    (10.0, 1),
    (0.0, 0),
)
_LIMIT_KEYS = ("max_skills", "max_cost", "spend_percent", "reserve_pt")


def _norm_name(text: object) -> str:
    if not isinstance(text, str):
        return ""
    return re.sub(r"[\s○◎◯×・·!！?？\.\-\*☆♪]+", "", text).casefold()


def _validate_limit_overrides(raw: dict, prefix: str) -> dict:
    out: dict = {}
    if "max_skills" in raw and raw["max_skills"] is not None:
        v = raw["max_skills"]
        if type(v) is not int or not 0 <= v <= 48:
            raise ValueError(f"{prefix}_max_skills_invalid")
        out["max_skills"] = v
    if "max_cost" in raw and raw["max_cost"] is not None:
        v = raw["max_cost"]
        if type(v) is not int or v < 0:
            raise ValueError(f"{prefix}_max_cost_invalid")
        out["max_cost"] = v
    if "reserve_pt" in raw and raw["reserve_pt"] is not None:
        v = raw["reserve_pt"]
        if type(v) is not int or v < 0:
            raise ValueError(f"{prefix}_reserve_pt_invalid")
        out["reserve_pt"] = v
    if "spend_percent" in raw and raw["spend_percent"] is not None:
        v = raw["spend_percent"]
        if type(v) not in {int, float} or not math.isfinite(v) or not 0 <= v <= 100:
            raise ValueError(f"{prefix}_spend_percent_invalid")
        out["spend_percent"] = float(v)
    return out


def normalize_full_discount_trigger(raw) -> dict | None:
    """Optional opt-in config for buying target skills on verified full discount."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("full_discount_trigger_invalid")
    allowed = {"enabled", "min_discount", "skill_list", "target_skills", *_LIMIT_KEYS}
    if set(raw) - allowed:
        raise ValueError("full_discount_trigger_unknown_field")
    enabled = raw.get("enabled", False)
    if type(enabled) is not bool:
        raise ValueError("full_discount_trigger_enabled_invalid")
    min_discount = raw.get("min_discount", 40)
    if type(min_discount) not in {int, float} or not math.isfinite(min_discount) or not 0 <= min_discount <= 100:
        raise ValueError("full_discount_trigger_min_discount_invalid")
    out: dict = {"enabled": enabled, "min_discount": float(min_discount)}
    if raw.get("skill_list") is not None:
        from core.shared_skill_list import normalize_skill_list
        out["skill_list"] = normalize_skill_list(raw["skill_list"])
    if raw.get("target_skills") is not None:
        targets = raw["target_skills"]
        if not isinstance(targets, list) or any(not isinstance(x, str) or not x.strip() for x in targets):
            raise ValueError("full_discount_trigger_targets_invalid")
        out["target_skills"] = list(dict.fromkeys(x.strip() for x in targets))
    out.update(_validate_limit_overrides(raw, "full_discount_trigger"))
    return out


def normalize_support_unique_trigger(raw) -> dict | None:
    """Optional opt-in config for prioritizing verified support-card unique skill counts."""
    if raw is None:
        return None
    if not isinstance(raw, dict):
        raise ValueError("support_unique_trigger_invalid")
    allowed = {"enabled", "cards", "skill_list", "min_discount", *_LIMIT_KEYS}
    if set(raw) - allowed:
        raise ValueError("support_unique_trigger_unknown_field")
    enabled = raw.get("enabled", False)
    if type(enabled) is not bool:
        raise ValueError("support_unique_trigger_enabled_invalid")
    out: dict = {"enabled": enabled}
    if raw.get("cards") is not None:
        cards = raw["cards"]
        if not isinstance(cards, list) or any(str(c) not in SUPPORT_UNIQUE_RULES for c in cards):
            raise ValueError("support_unique_trigger_cards_invalid")
        out["cards"] = list(dict.fromkeys(str(c) for c in cards))
    else:
        out["cards"] = list(SUPPORT_UNIQUE_RULES)
    if raw.get("skill_list") is not None:
        from core.shared_skill_list import normalize_skill_list
        out["skill_list"] = normalize_skill_list(raw["skill_list"])
    if raw.get("min_discount") is not None:
        v = raw["min_discount"]
        if type(v) not in {int, float} or not math.isfinite(v) or not 0 <= v <= 100:
            raise ValueError("support_unique_trigger_min_discount_invalid")
        out["min_discount"] = float(v)
    out.update(_validate_limit_overrides(raw, "support_unique_trigger"))
    return out


def discount_to_hint_level(discount_pct: int | float | None) -> int | None:
    if type(discount_pct) not in {int, float} or not math.isfinite(discount_pct):
        return None
    val = float(discount_pct)
    if val < 0 or val > 100:
        return None
    for threshold, level in _DISCOUNT_TO_LEVEL:
        if val >= threshold:
            return level
    return 0


def required_hint_level(min_discount: int | float) -> int:
    val = float(min_discount)
    if val >= 40:
        return 5
    if val >= 35:
        return 4
    if val >= 30:
        return 3
    if val >= 20:
        return 2
    if val >= 10:
        return 1
    return 0


def _card_id_token(raw: object) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return None
    match = re.search(r"(?:^|[:_/])(\d{5})$", text)
    if match:
        return match.group(1)
    return text if text.isdecimal() else None


def _card_matches_rule(card: dict, rule: dict) -> bool:
    cid = _card_id_token(card.get("card_id"))
    if cid != rule["card_id"]:
        return False
    rarity = card.get("rarity")
    if rarity is not None and rarity != rule["rarity"]:
        return False
    raw_type = card.get("type") if card.get("type") is not None else card.get("card_type")
    if raw_type is not None:
        norm_type = _CARD_TYPE_ALIASES.get(str(raw_type).strip().lower(), str(raw_type).strip().lower())
        if norm_type != rule["card_type"]:
            return False
    level = card.get("level")
    if type(level) is int and level < rule["min_level"]:
        return False
    return True


def active_support_unique_rules(deck_or_profile, trigger_cfg: dict | None = None) -> list[dict]:
    """Return active unique rules strictly matched against the real run deck/profile."""
    if isinstance(trigger_cfg, dict) and trigger_cfg.get("enabled") is False:
        return []
    allowed_ids = set(trigger_cfg.get("cards", list(SUPPORT_UNIQUE_RULES))) if isinstance(trigger_cfg, dict) else set(SUPPORT_UNIQUE_RULES)
    cards: list[dict] = []
    if isinstance(deck_or_profile, dict):
        if isinstance(deck_or_profile.get("cards"), list):
            cards = [c for c in deck_or_profile["cards"] if isinstance(c, dict)]
        elif isinstance(deck_or_profile.get("locked_deck"), list):
            cards = [c for c in deck_or_profile["locked_deck"] if isinstance(c, dict)]
    elif isinstance(deck_or_profile, list):
        cards = [c for c in deck_or_profile if isinstance(c, dict)]
    if not cards:
        return []
    matched: list[dict] = []
    seen: set[str] = set()
    for cid, rule in SUPPORT_UNIQUE_RULES.items():
        if cid not in allowed_ids or cid in seen:
            continue
        if any(_card_matches_rule(card, rule) for card in cards):
            matched.append(deepcopy(rule))
            seen.add(cid)
    return matched


def recovery_effect(row: dict | None) -> bool | None:
    """Classify positive stamina-recovery skills using structured catalog knowledge."""
    if not isinstance(row, dict):
        return None
    if row.get("type") == "green":
        return False
    knowledge = row.get("knowledge")
    if not isinstance(knowledge, dict):
        knowledge = {}
    all_effects: list = []
    effects = knowledge.get("effects", row.get("effects"))
    if isinstance(effects, list):
        all_effects.extend(effects)
    branches = knowledge.get("activation_branches", row.get("activation_branches"))
    if isinstance(branches, list):
        for branch in branches:
            if isinstance(branch, dict) and isinstance(branch.get("effects"), list):
                all_effects.extend(branch["effects"])
    if all_effects:
        if any(
            isinstance(e, dict)
            and e.get("kind") in {"stamina_recovery", "recovery", "hp_recovery"}
            and not any(bad in str(e.get("type_raw", "")) for bad in ("减少", "降低", "消耗", "debuff"))
            and type(e.get("value")) in {int, float}
            and e["value"] > 0
            for e in all_effects
        ):
            return True
        if any(not isinstance(e, dict) or e.get("kind") in {None, "unknown"} for e in all_effects):
            type_raw = str(knowledge.get("type_raw") or row.get("type_raw") or "")
            if any(tok in type_raw for tok in ("耐力恢复", "体力恢复", "回复")) and not any(
                bad in type_raw for bad in ("减少", "降低", "消耗")
            ):
                return True
            return None
        return False
    if row.get("type") == "recovery":
        return True
    type_raw = str(knowledge.get("type_raw") or row.get("type_raw") or "")
    if any(tok in type_raw for tok in ("耐力恢复", "体力恢复", "回复")) and not any(
        bad in type_raw for bad in ("减少", "降低", "消耗")
    ):
        return True
    if row.get("type") in {"speed", "acceleration", "green", "debuff"}:
        return False
    return None


def _speed_effect(row: dict | None) -> bool | None:
    if not isinstance(row, dict):
        return None
    if row.get("type") == "green":
        return False
    knowledge = row.get("knowledge")
    if not isinstance(knowledge, dict):
        knowledge = {}
    all_effects: list = []
    effects = knowledge.get("effects", row.get("effects"))
    if isinstance(effects, list):
        all_effects.extend(effects)
    branches = knowledge.get("activation_branches", row.get("activation_branches"))
    if isinstance(branches, list):
        for branch in branches:
            if isinstance(branch, dict) and isinstance(branch.get("effects"), list):
                all_effects.extend(branch["effects"])
    if all_effects:
        if any(
            isinstance(e, dict)
            and e.get("kind") in {"speed", "instant_speed", "current_speed", "target_speed"}
            and not any(bad in str(e.get("type_raw", "")) for bad in ("被动", "减速", "降低", "目标速度降低"))
            and type(e.get("value")) in {int, float}
            and e["value"] > 0
            for e in all_effects
        ):
            return True
        if any(not isinstance(e, dict) or e.get("kind") in {None, "unknown"} for e in all_effects):
            type_raw = str(knowledge.get("type_raw") or row.get("type_raw") or "")
            if "速度" in type_raw and not any(bad in type_raw for bad in ("被动", "减速", "降低", "目标速度降低")):
                return True
            return None
        return False
    if row.get("type") == "speed":
        return True
    type_raw = str(knowledge.get("type_raw") or row.get("type_raw") or "")
    if "速度" in type_raw and not any(bad in type_raw for bad in ("被动", "减速", "降低", "目标速度降低")):
        return True
    if row.get("type") in {"acceleration", "green", "recovery", "debuff"}:
        return False
    return None


def skill_matches_category(row: dict | None, category: str) -> bool | None:
    if category == "speed":
        return _speed_effect(row)
    if category == "recovery":
        return recovery_effect(row)
    return None


def _relations(row: dict | None) -> set[str]:
    if not isinstance(row, dict):
        return set()
    rel = row.get("relations") or {}
    return set(rel.get("lower", ())) | set(rel.get("supersedes", ()))


def held_category_skills(
    owned_ids,
    catalog: dict | None,
    category: str,
    *,
    unknown_owned: int = 0,
    native_known: bool = False,
) -> dict:
    """Count unique owned skills in a category, deduplicating upper/lower pairs."""
    rows = {r["skill_id"]: r for r in (catalog or {}).get("skills", []) if isinstance(r, dict) and r.get("skill_id")}
    owned = set(owned_ids or ())
    covered: set[str] = set()
    for sid in owned:
        covered.update(_relations(rows.get(sid)))
    active = owned - covered
    confirmed: list[str] = []
    unknown: list[str] = []
    for sid in sorted(active):
        eff = skill_matches_category(rows.get(sid), category)
        if eff is True:
            confirmed.append(sid)
        elif eff is None:
            unknown.append(sid)
    native_seen = native_known or any(
        rows.get(sid, {}).get("rarity") == "unique" and rows.get(sid, {}).get("base_cost") == 0
        for sid in owned
    )
    unresolved = max(0, unknown_owned) + len(unknown) + (0 if native_seen else 1)
    return {
        "category": category,
        "confirmed_count": len(confirmed),
        "confirmed_skill_ids": confirmed,
        "owned_skill_ids": sorted(owned),
        "unknown_skill_ids": unknown,
        "unknown_count": unresolved,
        "native_observation_covered": bool(native_seen),
        "possible_count": len(confirmed) + unresolved,
    }


def extract_hint_gains(text: str | None) -> list[dict]:
    """Extract only real settled hint-gain lines (never option previews or icons)."""
    if not isinstance(text, str) or "启发等级提升了" not in text:
        return []
    out: list[dict] = []
    for line in text.splitlines():
        for match in _HINT_GAIN.finditer(line.strip()):
            name = match.group(1).strip()
            amount = int(match.group(2))
            if name and amount >= 1:
                out.append({"name": name, "increment": amount})
    return out


def new_hint_tracker(run_id: str | None = None) -> dict:
    return {
        "schema_version": "uma.hint_tracker.v1",
        "run_id": run_id,
        "revision": 0,
        "popup_seq": 0,
        "active_popup_id": None,
        "active_popup_turn": None,
        "active_popup_sig": None,
        "seen_keys": [],
        "unverified_increments": {},
        "last_seen_turn": None,
    }


def observe_hint_frame(
    tracker: dict | None,
    *,
    run_id: str,
    turn: int | None,
    text: str | None,
) -> tuple[dict, int, bool]:
    """Track hint popups across changing neighbor labels and process restarts.

    Uses only extracted hint lines (never neighbor OCR labels or salted hash()).
    Returns (tracker, added_count, changed).
    """
    gains = extract_hint_gains(text)
    if not isinstance(tracker, dict) or tracker.get("run_id") != run_id:
        out = new_hint_tracker(run_id)
        existed_active = False
    else:
        existed_active = bool(tracker.get("active_popup_id"))
        if not gains and not existed_active:
            return tracker, 0, False
        out = deepcopy(tracker)
    if not gains:
        out["active_popup_id"] = None
        out["active_popup_turn"] = None
        out["active_popup_sig"] = None
        return out, 0, existed_active
    hint_sig = sorted([_norm_name(g["name"]), int(g["increment"])] for g in gains if _norm_name(g["name"]))
    if not hint_sig:
        return out, 0, False
    if (out.get("active_popup_id")
            and out.get("active_popup_turn") == turn
            and out.get("active_popup_sig") == hint_sig):
        # Same active popup (neighbor text faded or process restarted).
        return out, 0, False
    seq = int(out.get("popup_seq", 0)) + 1
    popup_id = f"t{turn}-p{seq}"
    out["popup_seq"] = seq
    out["active_popup_id"] = popup_id
    out["active_popup_turn"] = turn
    out["active_popup_sig"] = hint_sig
    updated, added = observe_hint_text(out, run_id=run_id, turn=turn, text=text, source_key=popup_id)
    updated["popup_seq"] = seq
    updated["active_popup_id"] = popup_id
    updated["active_popup_turn"] = turn
    updated["active_popup_sig"] = hint_sig
    return updated, added, True


def observe_hint_text(
    tracker: dict | None,
    *,
    run_id: str,
    turn: int | None,
    text: str | None,
    source_key: str,
) -> tuple[dict, int]:
    """Deduplicated in-place update from an already-OCR'd frame. Returns (tracker, added_count)."""
    gains = extract_hint_gains(text)
    if not gains:
        base = tracker if isinstance(tracker, dict) and tracker.get("run_id") == run_id else new_hint_tracker(run_id)
        return base, 0
    if not isinstance(tracker, dict) or tracker.get("run_id") != run_id:
        out = new_hint_tracker(run_id)
    else:
        out = deepcopy(tracker)
    seen = set(out.get("seen_keys", []))
    added = 0
    inc_map = out.setdefault("unverified_increments", {})
    for gain in gains:
        norm = _norm_name(gain["name"])
        if not norm:
            continue
        dedupe_key = f"{run_id}:{turn}:{source_key}:{norm}:{gain['increment']}"
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        inc_map[norm] = int(inc_map.get(norm, 0)) + int(gain["increment"])
        added += 1
    if added:
        out["revision"] = int(out.get("revision", 0)) + 1
        seen_list = list(out.get("seen_keys", []))
        for gain in gains:
            norm = _norm_name(gain["name"])
            if norm:
                k = f"{run_id}:{turn}:{source_key}:{norm}:{gain['increment']}"
                if k not in seen_list:
                    seen_list.append(k)
        out["seen_keys"] = seen_list[-300:]
        out["last_seen_turn"] = turn
    return out, added


def tracker_from_event_progress(progress_state: dict | None, prior_tracker: dict | None = None, *, run_id: str | None = None) -> dict:
    """Ingest L'Arc session/event_progress.json hint_increase_observations without re-OCR."""
    target_run = run_id or (progress_state or {}).get("run_id")
    if isinstance(prior_tracker, dict) and prior_tracker.get("run_id") == target_run:
        out = deepcopy(prior_tracker)
    else:
        out = new_hint_tracker(target_run)
    if not isinstance(progress_state, dict):
        return out
    if target_run and progress_state.get("run_id") not in (None, target_run):
        return out
    seen = set(out.get("seen_keys", []))
    seen_list = list(out.get("seen_keys", []))
    inc_map = out.setdefault("unverified_increments", {})
    added = 0
    for item in progress_state.get("hint_increase_observations", []):
        if not isinstance(item, dict):
            continue
        name = item.get("name")
        amount = item.get("increment")
        popup = item.get("hint_popup_id") or ""
        if not isinstance(name, str) or type(amount) is not int or amount < 1:
            continue
        norm = _norm_name(name)
        if not norm:
            continue
        dedupe_key = f"ep:{target_run}:{popup}:{norm}:{amount}"
        if dedupe_key in seen:
            continue
        seen.add(dedupe_key)
        seen_list.append(dedupe_key)
        inc_map[norm] = int(inc_map.get(norm, 0)) + amount
        added += 1
    if added:
        out["revision"] = int(out.get("revision", 0)) + 1
        out["seen_keys"] = seen_list[-300:]
    return out


def merge_skill_page_observations(
    ledger: dict,
    observed_candidates: dict | None,
    *,
    revision: int | None = None,
    turn: int | None = None,
    held_by_category: dict | None = None,
    consumed_hint_norms: list[str] | None = None,
) -> dict:
    """Persist real skill-page observed discount/cost baselines into the run ledger."""
    out = deepcopy(ledger) if isinstance(ledger, dict) else {}
    cache = dict(out.get("observed_candidates") or {})
    if isinstance(observed_candidates, dict):
        for sid, info in observed_candidates.items():
            if not isinstance(info, dict):
                continue
            disc = info.get("observed_discount_percent")
            cost = info.get("display_cost")
            cache[sid] = {
                "display_cost": cost if type(cost) is int else None,
                "observed_discount_percent": float(disc) if type(disc) in {int, float} else None,
                "level": discount_to_hint_level(disc),
                "name_norm": _norm_name(info.get("name_zh_cn") or ""),
                "turn": turn,
            }
    out["observed_candidates"] = cache
    if isinstance(held_by_category, dict):
        out["held_by_category"] = deepcopy(held_by_category)
    if type(revision) is int:
        out["last_checked_hint_revision"] = revision
    if consumed_hint_norms:
        consumed = set(out.get("consumed_hint_norms") or ())
        consumed.update(consumed_hint_norms)
        out["consumed_hint_norms"] = sorted(consumed)
    return out


def _available_pt(points: int, spend_fraction: float, reserve_pt: int) -> int:
    fraction = Decimal(str(spend_fraction))
    return max(0, min(int(points * fraction), points - reserve_pt))


def _resolve_scope(raw_list, raw_targets, default_allowlist, default_avoid, catalog):
    allow: list[str] = []
    avoid: list[str] = []
    if raw_list is not None:
        from core.shared_skill_list import selected_skills
        sel = selected_skills(raw_list)
        allow.extend(sel.get("skill_ids", []))
        avoid.extend(sel.get("avoid", []))
    if raw_targets:
        allow.extend(raw_targets)
    if raw_list is None and not raw_targets:
        allow.extend(default_allowlist or ())
        avoid.extend(default_avoid or ())
    elif default_avoid:
        avoid.extend(default_avoid)
    allow = list(dict.fromkeys(allow))
    avoid = list(dict.fromkeys(avoid))
    if catalog is None:
        return allow, avoid, {_norm_name(s): s for s in allow if _norm_name(s)}
    rows = {r["skill_id"]: r for r in catalog.get("skills", []) if isinstance(r, dict) and r.get("skill_id")}
    resolved_ids: list[str] = []
    norms: dict[str, str] = {}
    for entry in allow:
        text = str(entry).strip()
        if text in rows:
            sid = text
        else:
            hits = [sid for sid, r in rows.items() if r.get("name_zh_cn") == text]
            sid = hits[0] if len(hits) == 1 else None
        if sid and sid not in resolved_ids:
            resolved_ids.append(sid)
            name_norm = _norm_name(rows[sid].get("name_zh_cn"))
            if name_norm:
                norms[name_norm] = sid
        elif not sid and _norm_name(text):
            norms.setdefault(_norm_name(text), text)
    return resolved_ids or allow, avoid, norms


def evaluate_event_triggers(
    settings: dict | None,
    ledger: dict | None,
    *,
    turn: int,
    points: int | None,
    hint_tracker: dict | None = None,
    deck_profile=None,
    catalog: dict | None = None,
    default_allowlist=(),
    default_avoid=(),
    race_day: bool = False,
    scheduled_firing: bool = False,
) -> tuple[list[str], dict | None]:
    """Evaluate full-discount & support-unique triggers without opening the skill page.

    Returns (trigger_reasons, trigger_plan). When neither feature is enabled or
    nothing new warrants a skill-page check, returns ([], None).
    """
    if not isinstance(settings, dict) or not settings.get("enabled"):
        return [], None
    fd_cfg = settings.get("full_discount_trigger")
    su_cfg = settings.get("support_unique_trigger")
    fd_on = isinstance(fd_cfg, dict) and fd_cfg.get("enabled") is True
    su_on = isinstance(su_cfg, dict) and su_cfg.get("enabled") is True
    if not fd_on and not su_on:
        return [], None

    led = ledger if isinstance(ledger, dict) else {}
    if led.get("last_checked_turn") == turn or led.get("status") == "pending_purchase":
        return [], None

    owned = set(led.get("owned_skill_ids") or ())
    obs_cache = led.get("observed_candidates") or {}
    unverified = (hint_tracker or {}).get("unverified_increments") or {}
    cur_rev = int((hint_tracker or {}).get("revision", 0)) if isinstance(hint_tracker, dict) else 0
    last_rev = int(led.get("last_checked_hint_revision", 0))
    baseline_map = led.get("hint_baseline_increments") or {}

    base_spend = float(settings.get("spend_percent", 60)) / 100.0
    base_reserve = int(settings.get("reserve_pt", 0))
    base_min_disc = float(settings.get("min_discount", 10))
    base_max_cost = int(settings.get("max_cost", 180))
    base_max_skills = int(settings.get("max_skills", 2))

    reasons: list[str] = []
    plan: dict = {
        "hint_revision": cur_rev,
        "observed_hint_snapshot": dict(unverified),
    }

    rows = {r["skill_id"]: r for r in (catalog or {}).get("skills", []) if isinstance(r, dict) and r.get("skill_id")}

    def _banned_set(avoid_list):
        out = set()
        for entry in avoid_list or ():
            text = str(entry).strip()
            if text in rows:
                out.add(text)
            else:
                hits = [sid for sid, r in rows.items() if r.get("name_zh_cn") == text]
                if len(hits) == 1:
                    out.add(hits[0])
                else:
                    out.add(text)
        return out

    # --- 1) Full-discount trigger ---
    if fd_on:
        min_disc = float(fd_cfg.get("min_discount", 40))
        req_lv = required_hint_level(min_disc)
        spend_frac = float(fd_cfg.get("spend_percent", base_spend * 100)) / 100.0
        reserve = int(fd_cfg.get("reserve_pt", base_reserve))
        max_cost = int(fd_cfg.get("max_cost", base_max_cost))
        max_skills = int(fd_cfg.get("max_skills", base_max_skills))
        allow_ids, avoid_ids, name_map = _resolve_scope(
            fd_cfg.get("skill_list"), fd_cfg.get("target_skills"), default_allowlist, default_avoid, catalog,
        )
        banned = _banned_set(avoid_ids)
        candidates = [sid for sid in allow_ids if sid not in owned and sid not in banned]
        budget = _available_pt(points, spend_frac, reserve) if type(points) is int else None
        if candidates and max_skills > 0 and max_cost > 0 and (race_day or budget is None or budget > 0):
            can_trigger = False
            # (a) New unverified hint observation that can plausibly reach req_lv
            if cur_rev > last_rev:
                for norm, sid in name_map.items():
                    if sid in owned or sid in banned:
                        continue
                    total_inc = int(unverified.get(norm, 0))
                    prev_inc = int(baseline_map.get(norm, 0))
                    delta = total_inc - prev_inc
                    if delta <= 0:
                        continue
                    cached = obs_cache.get(sid) or {}
                    cached_lv = cached.get("level")
                    if type(cached_lv) is int:
                        if cached_lv + delta >= req_lv:
                            can_trigger = True
                            break
                    else:
                        # Never scanned before: allow one verification check to establish real level.
                        can_trigger = True
                        break
            # (b) Already verified full-discount candidate that became newly affordable
            if not can_trigger and type(budget) is int and budget > 0:
                for sid in candidates:
                    cached = obs_cache.get(sid) or {}
                    disc = cached.get("observed_discount_percent")
                    cost = cached.get("display_cost")
                    if (type(disc) in {int, float} and disc >= min_disc
                            and type(cost) is int and 0 < cost <= max_cost and cost <= budget):
                        can_trigger = True
                        break
            if can_trigger or scheduled_firing:
                if can_trigger:
                    reasons.append("full_discount")
                plan["full_discount"] = {
                    "enabled": True,
                    "min_discount": min_disc,
                    "allowlist": candidates,
                    "avoid": avoid_ids,
                    "max_skills": max_skills,
                    "max_cost": max_cost,
                    "spend_fraction": spend_frac,
                    "reserve_pt": reserve,
                }

    # --- 2) Support unique trigger (30134 Ramonu speedx5, 30154 Zenno recoveryx3) ---
    if su_on:
        active_rules = active_support_unique_rules(deck_profile, su_cfg)
        spend_frac = float(su_cfg.get("spend_percent", base_spend * 100)) / 100.0
        reserve = int(su_cfg.get("reserve_pt", base_reserve))
        max_cost = int(su_cfg.get("max_cost", base_max_cost))
        max_skills = int(su_cfg.get("max_skills", base_max_skills))
        min_disc = float(su_cfg.get("min_discount", base_min_disc))
        allow_ids, avoid_ids, name_map = _resolve_scope(
            su_cfg.get("skill_list"), None, default_allowlist, default_avoid, catalog,
        )
        banned = _banned_set(avoid_ids)
        budget = _available_pt(points, spend_frac, reserve) if type(points) is int else None
        held_map = led.get("held_by_category") or {}
        deficits: list[dict] = []
        for rule in active_rules:
            cat = rule["category"]
            if catalog is not None and owned:
                held = held_category_skills(owned, catalog, cat,
                                            native_known=bool(led.get("native_observation_covered")))
            else:
                held = held_map.get(cat) or {
                    "confirmed_count": 0, "possible_count": 0, "unknown_count": 0,
                }
            # Respect confirmed & conservatively reserved possible counts so saturation stops purchases.
            confirmed = int(held.get("confirmed_count", 0))
            possible = int(held.get("possible_count", confirmed))
            remaining = max(0, rule["required"] - max(confirmed, possible))
            if confirmed >= rule["required"] or remaining == 0:
                continue
            deficits.append({**rule, "safe_remaining": remaining, "confirmed_count": confirmed})
        if deficits and allow_ids and max_skills > 0 and max_cost > 0 and (race_day or budget is None or budget > 0):
            needed_cats = {d["category"] for d in deficits}
            can_trigger = False
            if cur_rev > last_rev:
                for norm, sid in name_map.items():
                    if sid in owned or sid in banned:
                        continue
                    delta = int(unverified.get(norm, 0)) - int(baseline_map.get(norm, 0))
                    if delta <= 0:
                        continue
                    row = rows.get(sid)
                    if row is None or any(skill_matches_category(row, cat) is True for cat in needed_cats):
                        can_trigger = True
                        break
            if not can_trigger and type(budget) is int and budget > 0:
                for sid in allow_ids:
                    if sid in owned or sid in banned:
                        continue
                    row = rows.get(sid)
                    if row is not None and not any(skill_matches_category(row, cat) is True for cat in needed_cats):
                        continue
                    cached = obs_cache.get(sid) or {}
                    disc = cached.get("observed_discount_percent")
                    cost = cached.get("display_cost")
                    if (type(disc) in {int, float} and disc >= min_disc
                            and type(cost) is int and 0 < cost <= max_cost and cost <= budget):
                        can_trigger = True
                        break
            if can_trigger or scheduled_firing or ("full_discount" in reasons):
                if can_trigger:
                    reasons.append("support_unique")
                plan["support_unique"] = {
                    "enabled": True,
                    "rules": deficits,
                    "min_discount": min_disc,
                    "allowlist": [sid for sid in allow_ids if sid not in banned],
                    "avoid": avoid_ids,
                    "max_skills": max_skills,
                    "max_cost": max_cost,
                    "spend_fraction": spend_frac,
                    "reserve_pt": reserve,
                }

    if not reasons and not (scheduled_firing and ("full_discount" in plan or "support_unique" in plan)):
        return [], None
    return reasons, plan
