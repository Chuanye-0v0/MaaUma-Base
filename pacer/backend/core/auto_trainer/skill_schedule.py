"""Scenario-neutral mid-career checks. A scenario supplies verified dates and race identities."""
from dataclasses import replace
import math


def game_date(value):
    if not isinstance(value, dict):
        return None
    year, month, half = value.get("year_index"), value.get("month"), value.get("half")
    if (type(year) is not int or year not in (1, 2, 3)
            or type(month) is not int or not 1 <= month <= 12 or half not in ("first", "second")):
        return None
    return {"year_index": year, "month": month, "half": half}


def date_key(value):
    return f'{value["year_index"]}-{value["month"]:02d}-{value["half"]}'


def _node(entry, fields):
    from core.auto_trainer.larc_support_skill_startup import MID_LIMITS, validate_mid_limits
    if not isinstance(entry, dict) or set(entry) - fields - {"skill_list", "max_cost", "min_discount", "spend_percent"} - MID_LIMITS.keys():
        raise ValueError("mid_skill_learning_date_invalid")
    validate_mid_limits(entry)
    out = {key: entry[key] for key in MID_LIMITS if key in entry}
    if entry.get("skill_list") is not None:
        from core.shared_skill_list import normalize_skill_list
        out["skill_list"] = normalize_skill_list(entry["skill_list"])
    if entry.get("max_cost") is not None:
        price = entry["max_cost"]
        if type(price) is not int or price < 0:
            raise ValueError("mid_skill_learning_date_invalid")
        out["max_cost"] = price
    for key in ("min_discount", "spend_percent"):
        number = entry.get(key)
        if number is not None:
            if type(number) not in {int, float} or not math.isfinite(number) or not 0 <= number <= 100:
                raise ValueError("mid_skill_learning_date_invalid")
            out[key] = number
    return out


def normalize_nodes(settings):
    if not isinstance(settings["dates"], list):
        raise ValueError("mid_skill_learning_dates_invalid")
    dates = {}
    for raw in settings["dates"]:
        date = game_date(raw)
        if not date:
            raise ValueError("mid_skill_learning_date_invalid")
        entry = {**date, **_node(raw, set(date))}
        key = date_key(date)
        if key in dates and dates[key] != entry:
            raise ValueError("同一育成日期只能设置一份学习计划。")
        dates[key] = entry
    settings["dates"] = [dates[k] for k in sorted(dates)]
    if "before_race" in settings:
        race = settings["before_race"]
        if not isinstance(race, dict) or type(race.get("enabled")) is not bool:
            raise ValueError("mid_skill_learning_before_race_invalid")
        settings["before_race"] = {"enabled": race["enabled"], **_node(race, {"enabled"})}
    return settings


def select_node(settings, period, *, before_race=False):
    """A dated plan takes precedence. Unspecified fields inherit the common mid plan."""
    date = game_date(period)
    dated = next((entry for entry in settings.get("dates", [])
                  if date and date_key(entry) == date_key(date)), None)
    race = settings.get("before_race", {})
    if before_race and race.get("enabled"):
        if dated is not None:
            return {**race, **dated}
        return race
    return dated or {}


def date_skill_owner(settings, period, manual):
    """A date owns the visit even when its list is empty or has already been checked."""
    date = game_date(period)
    if manual.get("status") in {"waiting", "handed_off"} or (
            date and date_key(date) in manual.get("acknowledged_dates", [])):
        return "manual_handoff"
    if settings.get("enabled") and select_node(settings, date):
        return "scheduled_date"
    return None


def for_node(timing, period, *, before_race=False):
    """Resolve only this visit. Do not change the saved timing or another stage."""
    settings = getattr(timing, "mid_skill_learning", None) or {}
    chosen = select_node(settings, period, before_race=before_race).get("skill_list")
    if chosen is None or not settings.get("enabled"):
        return timing
    from core.shared_skill_list import selected_skills
    policy = getattr(timing, "arc_policy", {}) or {}
    snapshot = {**policy, "shared_skill_lists": {**policy.get("shared_skill_lists", {}), "mid": chosen}}
    # SkillTiming is frozen. The schedule never edits its source or the library.
    return replace(timing, early_skill_allowlist=selected_skills(chosen)["skill_ids"],
                   mid_skill_learning={**settings, "mode": "allowlist_v1"}, arc_policy=snapshot)


def has_event_triggers(settings):
    """True when full-discount or support-unique opt-in triggers are active."""
    if not isinstance(settings, dict) or not settings.get("enabled"):
        return False
    fd = settings.get("full_discount_trigger")
    su = settings.get("support_unique_trigger")
    return bool(
        (isinstance(fd, dict) and fd.get("enabled") is True)
        or (isinstance(su, dict) and su.get("enabled") is True)
    )


def trigger_reasons(settings, ledger, turn, period, *, race_id=None, race_day=False):
    """Combine coincident checks into one visit. Intervals require a normal action menu."""
    if not settings["enabled"] or ledger.get("last_checked_turn") == turn:
        return []
    date = game_date(period)
    if date is not None and date_key(date) in ledger.get("checked_dates", []):
        return []
    reasons = []
    if date is not None and any(date_key(entry) == date_key(date) for entry in settings["dates"]):
        reasons.append("date:" + date_key(date))
    if race_id and settings.get("before_race", {}).get("enabled"):
        key = (date_key(date) + ":" if date else "") + race_id
        if key not in ledger.get("checked_races", []):
            reasons.append("race:" + key)
    last = ledger.get("last_checked_turn")
    if not race_day and settings["interval_enabled"] and (type(last) is not int or turn - last >= settings["interval_turns"]):
        reasons.append("interval")
    return reasons
