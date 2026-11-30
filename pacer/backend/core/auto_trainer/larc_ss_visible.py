"""Current SS rows are independent of their historical roster associations."""


def visible_ss_participants(preview):
    observation = preview.get("participants_observation") or {}
    rows = observation.get("participants") or []
    count = preview.get("ready_count")
    if (preview.get("status") != "accepted" or preview.get("stage") != "preview"
            or preview.get("kind") not in {"SS", "SSS"}
            or type(count) is not int or not 1 <= count <= 5):
        return []
    current = observation.get("current_frame")
    if current is not None:
        if (len(rows) != count or current.get("status") != "accepted" or current.get("expected_count") != count
                or current.get("visible_portrait_count") != count):
            return []
    elif observation.get("status") != "accepted":
        # Old abstained records lack the independent visual verdict. Do not
        # retrospectively promote them by guessing why association failed.
        return []
    # Older accepted packets can expose only a subset of optional row fields.
    # Retain their known bond/reward facts; consumers needing a complete group
    # (recovery totals, phase ordering) still require len(rows) == ready_count.
    return rows


def ss_victory_evidence(preview):
    count=preview.get('ready_count')
    valid=(preview.get('status')=='accepted' and preview.get('stage')=='preview'
           and type(count) is int and 1<=count<=5)
    rows=visible_ss_participants(preview)
    known=sum(row.get('win_guaranteed') is True for row in rows)
    observation=preview.get('participants_observation') or {}
    if 'win_rates' in observation:
        rates=observation['win_rates'] or []
        complete=(observation.get('win_rates_status')=='accepted' and len(rates)==count
                  and [r.get('slot') for r in rates]==list(range(count or 0)))
        known=sum(r.get('band')=='blue' and r.get('guaranteed') is True for r in rates)
    else:
        complete=len(rows)==count
    # User-confirmed scenario rule: SSS wins independently of current energy.
    # Ordinary SS's "all wins" numeric panel is only a conditional reward.
    sss=valid and preview.get('kind')=='SSS'
    certain=bool(sss or valid and preview.get('kind')=='SS' and complete and known==count)
    return {'guaranteed':certain,'guaranteed_participants':count if sss else known,
        'expected_count':count,'basis':'sss_scenario_rule' if sss else
        'all_visible_win_badges_guaranteed' if certain else 'ordinary_ss_win_not_guaranteed'}


def ss_adaptation_income_quote(preview):
    """Conditional all-win AP, not a payment receipt or a spendable wallet.

    Prefer a supplied preview. Otherwise reuse the ten-per-member reference
    (SS and SSS) plus known, not-yet-earned AP member rewards. Unknown rewards
    are omitted rather than invented. This is a reference estimate.
    """
    import math
    if not isinstance(preview, dict):
        return None
    count = preview.get("ready_count")
    if (preview.get("status") != "accepted" or preview.get("stage") != "preview"
            or preview.get("kind") not in {"SS", "SSS"}
            or type(count) is not int or not 1 <= count <= 5):
        return None
    base = 10 * count
    amount = preview.get("adaptation_points_if_all_win")
    if type(amount) in (int, float) and math.isfinite(amount) and amount >= 0:
        return {"conditional_amount": amount, "base_ap_reference": base,
                "basis": "supplied_all_win_preview", "forecast_only": True,
                "not_current_cash": True}
    rows = visible_ss_participants(preview)
    rewards, seen, known = 0, set(), 0
    for index, row in enumerate(rows):
        if not isinstance(row, dict):
            continue
        slot = row.get("slot", index)
        if type(slot) is not int or not 0 <= slot < count or slot in seen:
            continue
        seen.add(slot)
        reward = row.get("current_reward") or {}
        if reward.get("status") != "accepted":
            continue
        known += 1
        if reward.get("earned") is True or reward.get("kind") not in {"aptitude_pt", "adaptation_pt"}:
            continue
        value = reward.get("amount")
        rewards += value if type(value) in (int, float) and math.isfinite(value) and value >= 0 else 50
    return {"conditional_amount": base + rewards, "base_ap_reference": base,
            "visible_reward_ap_reference": rewards, "unknown_member_rewards": max(0, count - known),
            "basis": "reference_base_and_visible_member_rewards_not_observed_AP",
            "forecast_only": True, "not_current_cash": True}
