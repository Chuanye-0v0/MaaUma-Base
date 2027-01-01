# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional host-side preferences for the six public UAF strategies. Never execute input or change stored observations."""
from __future__ import annotations

import math
from collections import Counter

STRATEGY = "uaf.n1l.reserve"
PARENT = "uaf.n1p0.gauge_ue"
W2 = "uaf.w2.regular"
ORDINAL = ("uaf.r3.reserve", "uaf.r3.vote", "uaf.r5.reserve")
PUBLIC = (STRATEGY, PARENT, W2, *ORDINAL)
COLORS = ("blue", "red", "yellow")
GRADES = ("G1", "G2", "G3")
CAMPS = (36, 60)
# The descriptions are the source for the panel contract and the JSON schema.
# Kind, default, lower bound, upper bound, label.
FIELDS = {
    "consultation": {
        "max_per_turn": ("integer", 2, 0, 2, "每回合最多商量次数"),
        "allow_double_311": ("boolean", True, None, None, "允许 311 双转"),
        "reserve": ("integer", 0, 0, 3, "尽量留到本阶段后续自由日的次数"),
    },
    "color": {
        "blue": ("number", 1.0, .5, 1.5, "蓝色偏好"),
        "red": ("number", 1.0, .5, 1.5, "红色偏好"),
        "yellow": ("number", 1.0, .5, 1.5, "黄色偏好"),
        "camp_blue": ("number", 1.0, .5, 1.5, "合宿蓝色偏好"),
        "camp_red": ("number", 1.0, .5, 1.5, "合宿红色偏好"),
        "camp_yellow": ("number", 1.0, .5, 1.5, "合宿黄色偏好"),
        "senior_red_heat": ("number", 1.0, .5, 1.5, "资深年触发红爆发偏好"),
    },
    "energy": {
        "rest": ("number", 1.0, .5, 1.5, "普通休息偏好"),
        "ryoka": ("number", 1.0, .5, 1.5, "凉花外出偏好"),
        "camp_target": ("integer", 0, 0, 120, "合宿前目标体力，0 为自动"),
    },
    "race": {
        "enabled": ("boolean", False, None, None, "非战马 N1 策略自主加赛开关"),
        "allowed_grades": ("grades", list(GRADES), None, None, "可自主加赛的级别"),
        "max_extra": ("limit", None, 0, 30, "整局 Pt 主动加赛上限，留空不限"),
        "min_gap": ("integer", 0, 0, 12, "两次主动加赛最小日期差，0 为自动"),
        "allow_consecutive": ("boolean", True, None, None, "允许原策略的赛前两连战"),
        "aggressiveness": ("number", 1.0, 0, 4, "主动加赛倾向，0 为禁止，超过 2 只影响加赛"),
    },
}


def normalize(raw):
    """Reject malformed opt-in fields. Elide all neutral settings so frozen identities do not change."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise ValueError("uaf_advanced 必须是对象")
    version = raw.get("version", 1)
    if type(version) is not int or version != 1:
        raise ValueError("uaf_advanced.version 只支持 1")
    out = {}
    for group, entries in raw.items():
        if group == "version":
            continue
        if group not in FIELDS or not isinstance(entries, dict):
            raise ValueError(f"uaf_advanced.{group} 分组无效")
        for key, v in entries.items():
            path = f"uaf_advanced.{group}.{key}"
            spec = FIELDS[group].get(key)
            if spec is None:
                raise ValueError(f"{path} 未知设置")
            kind, default, lo, hi, _ = spec
            if kind == "grades":
                if (not isinstance(v, list) or len(v) > 3 or any(g not in GRADES for g in v)
                        or len(set(v)) != len(v)):
                    raise ValueError(f"{path} 只接受不重复的 G1、G2、G3 列表")
                v = [g for g in GRADES if g in v]
            elif kind == "boolean":
                if type(v) is not bool:
                    raise ValueError(f"{path} 应是开关")
            elif kind == "limit" and v is None:
                continue
            elif kind in ("integer", "limit"):
                if type(v) is not int or not lo <= v <= hi:
                    raise ValueError(f"{path} 应为 {lo} 到 {hi} 的整数")
            else:
                if type(v) not in (float, int) or not lo <= v <= hi or not math.isfinite(v):
                    raise ValueError(f"{path} 应在 {lo} 到 {hi} 之间")
                v = round(float(v), 4)
            if v != default:
                out.setdefault(group, {})[key] = v
    if out:
        out["version"] = 1
    return out


def _consult(o, cfg):
    """Intersect the observed legal mask. Do not falsify consultation inventory for N1 features."""
    if not cfg:
        return o, {}
    t, stock = o["turn"], o["consults"]
    stop = next(d for d in (11, 23, 35, 47, 59, 71, 77) if t <= d)
    goals = set(o["goals"])
    later = sum(day not in goals for day in range(t+1, stop+1))
    reserve = min(later, stock, cfg.get("reserve", 0))
    limit = min(cfg.get("max_per_turn", 2), stock - reserve)
    counts = sorted(Counter(o["training_colors"]).values())
    ban = counts == [1, 1, 3] and not cfg.get("allow_double_311", True)
    if ban:
        limit = min(1, limit)
    mask = list(o["mask"])
    blocked = [i for i in range(5, 50) if mask[i] and 1 + int(i >= 35) > limit]
    for i in blocked:
        mask[i] = False
    if not any(mask[:52]):
        raise ValueError("商量限制后无合法动作，请检查当前盘面")
    options = {i:z for i,z in o['options'].items() if mask[int(i)]}
    return (dict(o, mask=mask, options=options) if blocked else o), dict(
        reserved=reserve, max_cost=limit, layout_311=ban, blocked=blocked)


def _races(o, cfg, count, kwargs, *, require_pt=True):
    """Only restrict the voluntary Pt path. Never create eligibility or enable a disabled feature."""
    if not cfg:
        return kwargs, {}
    intensity = cfg.get("aggressiveness", 1.0)
    limit = cfg.get("max_extra")
    gap = kwargs.get("days_since_extra")
    today = o["turn"]
    grades = cfg.get("allowed_grades", GRADES)
    source = kwargs.get("available_races") or ()
    pool = [v for v in source if isinstance(v, dict) and v.get("grade") in grades]
    why = None
    if kwargs.get("allow_extra_races") is not True:
        why = "switch_off"
    elif require_pt and not (o.get("pt_weight") or o.get("pt_target")):
        why = "pt_not_configured"
    elif intensity == 0 or not grades or limit == 0:
        why = "disabled"
    elif limit is not None and (type(count) is not int or count < 0 or count >= limit):
        why = "race_limit"
    elif cfg.get("min_gap", 0) and (type(gap) is not int or gap < cfg["min_gap"]):
        why = "min_gap"
    elif not cfg.get("allow_consecutive", True) and (
            o.get("streak", 0) or today-1 in o["goals"] or today+1 in o["goals"]):
        why = "adjacent_goal"
    elif source and not pool:
        why = "grade"
    adjusted = dict(kwargs, available_races=[] if why else pool)
    if why:
        adjusted["allow_extra_races"] = False
    return adjusted, dict(reason=why, confirmed=count, offered=len(source),
                          kept=0 if why else len(pool), aggressiveness=intensity)


def _recovery(o, idx, camp):
    missing = max(0, o["max_vital"] - o["vital"])
    if idx == 50:
        return min(missing, 40 if camp else 50)
    fr = o.get("friend") or {}
    n = fr.get("used", 0)
    if n not in range(5):
        return 0
    # Expected recovery is used for valuation only. No assumption of curing a condition.
    value = (35, 30, 50, 30, 38.75)[n] * fr.get("hp_scale", 1.)
    return min(missing, value)


def _deltas(o, cfg, choices):
    """Bounded tie breaks, in N1 score units. Never add candidates to the engine's risk-filtered choice set."""
    color, energy = cfg.get("color", {}), cfg.get("energy", {})
    if not (color or energy):
        return {}
    day, goals = o["turn"], set(o["goals"])
    camp = any(d <= day < d+4 for d in CAMPS)
    target = min(energy.get("camp_target", 0), o["max_vital"])
    future = any(d not in goals for d in range(day+1, 78))
    start = next((d for d in CAMPS if day < d <= day+6), None)
    left = sum(d not in goals for d in range(day+1, start)) if start else 99
    # Protect the last few actual free dates, including a blocked June race.
    prep = bool(target and left <= 2 and any(d not in goals for d in range(start, start+4)))
    opts = {int(i):z for i,z in o["options"].items()}
    changes = {}
    for item in choices:
        i = item["index"]
        parts = {}
        if i < 50:
            z = opts[i]
            c = z["color"]
            name = COLORS[c]
            hp = z["hp"]
            general = color.get(name, 1.) - 1.
            if general:
                parts["color"] = 12 * general
            seasonal = color.get("camp_"+name, 1.) - 1.
            if camp and seasonal:
                parts["camp_color"] = 12 * seasonal
            heat = color.get("senior_red_heat", 1.) - 1.
            if heat and c == 1 and day >= 48 and future:
                red = o["colors"][1]
                if (red + z["net"]) // 50 > red // 50:
                    parts["red_heat"] = 12 * heat
        else:
            hp = _recovery(o, i, camp)
            key = "rest" if i == 50 else "ryoka"
            pref = energy.get(key, 1.) - 1.
            useful = max(min(hp/35., 1.), .5 if i == 51 and o["mood"] < 5 else 0.)
            if pref and useful:
                parts[key] = 20 * pref * useful
        if prep:
            now = o["vital"]
            deficit = max(0, target-now)
            diff = deficit - max(0, target-max(0, now+hp))
            if diff:
                parts["camp_target"] = max(-9., min(9., .30*diff/(1.+.5*left)))
        if parts:
            changes[i] = (max(-12., min(12., sum(parts.values()))), parts)
    return changes


def active(plan):
    """Only the six menu strategies. Frozen version pins and legacy parent profiles stay out."""
    return plan.get("strategy_id") in PUBLIC and bool((plan.get("profile") or {}).get("uaf_advanced"))


def elective(profile, strategy):
    if strategy == STRATEGY:
        return profile.get("extra_races") is True and (
            float(profile.get("pt_weight") or 0) > 0 or profile.get("pt_target") is not None)
    return strategy in PUBLIC and (profile.get("uaf_advanced") or {}).get("race", {}).get("enabled") is True


def constrain(menu, settings):
    return _consult(menu, settings.get("consultation"))


def _invoke(engine, obs, kwargs):
    # Some historical scorers narrow their own mask in place.
    clone = dict(obs, mask=list(obs["mask"]), options=dict(obs["options"]))
    return engine.decide(clone, **kwargs)


def _legacy_order(engine, obs, kwargs, current, settings, strategy):
    """Get reserve choices from the same policy. Never manufacture missing native Q values."""
    first = current["pick"]
    order = [first]
    original_mask = list(obs["mask"])
    safe = engine._normalize_obs(dict(obs, mask=original_mask, options=dict(obs["options"])), "ace")
    cap = kwargs["risk_limit"]
    if kwargs.get("dynamic_risk", True) and cap > 10:
        extra = {"role":"ace"} if strategy == "uaf.r5.reserve" else {}
        safe = engine._apply_dynamic_risk(safe, base_cap=10, burst_cap=cap, **extra)
    rows = {i:z for i,z in safe["options"].items() if 0 <= i < 50 and safe["mask"][i]
            and z["fail"] <= cap and z["cost"] <= obs["consults"]}
    if first < 50 and first not in rows:
        raise ValueError("首选不在动态风控允许的动作中")
    # Never expose a new risk tier on a more restricted alternative menu.
    eligible = set(rows) | {i for i in (50,51) if safe["mask"][i]}
    deltas = _deltas(obs, settings, [{"index":i} for i in eligible])
    shift = lambda i: deltas.get(i, (0.,))[0]
    if not any(shift(i)>shift(first) for i in eligible):
        return order
    # Keep recovery available to engines which assume a recovery action. For
    # recovery-first days, only probe training if at least one safe class exists.
    for _ in range(2):
        rest = eligible.difference(order)
        if not rest or not any(shift(i)>shift(first) for i in rest):
            break
        if len(rest)==1:
            order.append(next(iter(rest)))
            break
        other = dict(obs, mask=[i in rest for i in range(54)],
                     options={k:v for k,v in rows.items() if k in rest})
        if not other["options"]:
            break
        # Some legacy scorers can still ask for an unavailable recovery.
        # Do not force an arbitrary course in that case.
        try:
            new = _invoke(engine, other, kwargs)["pick"]
        except ValueError as exc:
            # Only the optional search for a runner-up may be abandoned.
            # An error during the initial or mandatory filtered decision still propagates.
            if (strategy in ORDINAL and not rest.intersection((50, 51))
                    and str(exc) in ("illegal R2 action",
                                     "Strategy returned illegal action index 50",
                                     "Strategy returned illegal action index 51")):
                break
            raise
        if new not in rest:
            raise ValueError("备选动作不符合训练限制")
        order.append(new)
    return order


def _apply_scores(engine, menu, cfg, result, strategy, kwargs):
    first = result["pick"]
    basis = "native"
    if not (cfg.get("color") or cfg.get("energy")):
        return first, result["choices"], [], basis
    if strategy in ORDINAL:
        order = _legacy_order(engine, menu, kwargs, result, cfg, strategy)
        # Rank points for this comparison only. These are not model logits.
        basis = "preference_rank"
        choices = [dict(index=i, action=menu["actions"][i], total=1.-3.*rank)
                   for rank,i in enumerate(order)]
    else:
        choices = [dict(row,index=row["index"] if "index" in row else row["i"])
                   for row in result["choices"]]
    delta = _deltas(menu, cfg, choices)
    if not delta or len(choices) == 1:
        return first, result["choices"], [], "native"
    ranked = [dict(row, total=row["total"] + delta.get(row["index"], (0.,))[0]) for row in choices]
    ranked.sort(key=lambda row:(row["total"],row["index"]==first), reverse=True)
    pick = ranked[0]["index"]
    audit = [dict(index=i, delta=round(d, 4), parts={k:round(v,4) for k,v in parts.items()})
             for i,(d,parts) in sorted(delta.items())]
    return pick, ranked, audit, basis


def _additional_quote(menu, first, args, audit, cfg, *, level=None, original_pick=None, ace=False):
    """An opt-in, deterministic course-vs-race check. No N1 model or Pt reranking is called here."""
    if (not ace and not cfg.get("enabled")) or audit.get("reason"):
        return None
    if first >= 50 or (original_pick is not None and original_pick >= 50):
        audit["reason"]="recovery"
        return None
    from ..uaf_n1l_ace import pt_layer
    t=menu["turn"]
    offers=pt_layer.filter_verified_races(t,args.get("available_races"))
    if not offers:
        audit["reason"]="no_verified_offer"
        return None
    plan=set(menu["goals"])
    if t in plan or t>=71 or t-1 in plan or (t+1 in plan and not cfg.get("allow_consecutive", True)):
        audit["reason"]="adjacent_goal"
        return None
    end=next(d for d in (23,35,47,59,71) if t<=d)
    left=sum(d not in plan for d in range(t+1,end+1))
    cut=end//12*10
    short=sum(x<cut for row in menu["levels"]for x in row)
    allowed={int(i):z for i,z in menu["options"].items() if menu["mask"][int(i)]}
    c=dict(pt_layer.DEFAULT_CFG)
    before = first if original_pick is None else original_pick
    if level is None:
        c["rush_delta"]=round(14-5*audit["aggressiveness"])
    else:
        # Both sliders use one absolute range. No multiplying or summing the two.
        x = (level - 2.) / 2.
        c.update(rush_delta=(2. if ace else 4.) - 16.*x,
                 rush_quality=93. + 22.*x, rush_single=94. + 18.*x,
                 rush_levels=26. + 4.*x, rush_convert=21. + 4.*x, rush_hp=35. - 5.*x)
        audit["level"] = level
    trace={}
    offer=pt_layer._pt_first_race(menu,before,first,allowed,plan,short,left,offers,
                                 args.get("days_since_extra"),c,trace)
    # A point-equivalent concession is only a decision price. Do not pay it
    # into the ledger or exchange the course for an inferior immediate Pt gain.
    if level is not None:
        if offer and trace["pt_gain_over_train"] < 1:
            trace["race_reason"] = "no_pt_gain"
            offer = None
        audit["comparison"] = {k:trace[k] for k in ("pt_gain_over_train","best_course","forfeited_level",
            "three_colors","single","pre_goal_pair") if k in trace}
    audit.update(reason=trace["race_reason"],edge=trace.get("race_edge"))
    return offer


def decide(engine, obs, settings, *, strategy=STRATEGY, confirmed_extra=None,
           offers=None, gap=None, **kwargs):
    """Use the original caller contract and return a separate voluntary race quote."""
    cfg = normalize(settings)
    requested = obs.get("pt_weight", 0.) if strategy == STRATEGY else 0.
    if requested is None:
        requested = 0.
    if type(requested) not in (int, float) or not 0 <= requested <= 4:
        raise ValueError("pt_weight 须为 0 到 4 的数值")
    if requested > 2.:
        obs = dict(obs, pt_weight=2.)
    level = max(requested, cfg.get("race", {}).get("aggressiveness", 1.))
    high = level > 2.
    original = _invoke(engine, obs, kwargs)
    if (not cfg and not high) or strategy not in PUBLIC:
        return original
    menu, consult = constrain(obs,cfg)
    rules = cfg.get("race",{})
    if strategy == STRATEGY:
        if high and not rules:
            rules = {"aggressiveness":1.}
        args, race = _races(obs, rules, confirmed_extra, kwargs)
        if not high and race and not race["reason"] and race["aggressiveness"] != 1.:
            strength = race["aggressiveness"] - 1.
            ref = engine.pt_layer.DEFAULT_CFG
            args["_pt_cfg"] = dict(race_ticket_base=ref["race_ticket_base"] - 6.*strength,
                                   rush_delta=max(2., ref["rush_delta"] - 4.*strength))
    else:
        args = kwargs
        race_args, race = _races(obs, rules, confirmed_extra,
            dict(available_races=offers, days_since_extra=gap, allow_extra_races=rules.get("enabled",False)),
            require_pt=False)
    changed = menu is not obs or args != kwargs
    result = _invoke(engine, menu, args) if changed else original
    old = result["pick"]
    pick, choices, adjustments, basis = _apply_scores(engine,menu,cfg,result,strategy,args)
    if not 0 <= pick < 52 or not menu["mask"][pick]:
        raise ValueError("高级设置返回了不可用的动作")
    if pick < 50:
        z=menu["options"][pick]
        if z["fail"] > kwargs["risk_limit"] or z["cost"]>menu["consults"]:
            raise ValueError("高级设置超过失败率或商量限制")
    quote = result.get("race")
    if high:
        ace = strategy == STRATEGY
        race.update(level=level, requested_pt=requested, pricing="single_max")
        meta = result.get("pt_meta") or {}
        if ace and not race.get("reason"):
            if pick != old:
                race["reason"] = "preferred_course"
            elif meta.get("skipped_reason"):
                race["reason"] = meta["skipped_reason"]
            elif meta.get("eff_w", 0.) < .20:
                race["reason"] = "pt_satisfied"
        quote = _additional_quote(menu, pick, args if ace else race_args, race, rules,
                                  level=level, original_pick=meta.get("base_pick",pick), ace=ace)
        if ace and meta:
            clean = {k:v for k,v in meta.items() if k not in ("race_edge","min_pt_gain","pt_gain_over_train",
                "forfeited_level","three_colors","single","best_course","pre_goal_pair","weak_race_window")}
            clean.update(race_mode="extra_priority",race_level=level,requested_pt_weight=requested,
                         extra_race_quoted=bool(quote),race_edge=race.get("edge"),**race.get("comparison",{}))
            result = dict(result,pt_meta=clean)
    elif strategy != STRATEGY:
        quote = _additional_quote(menu, pick, race_args, race, rules)
    elif quote and pick != old:
        # A quote based on a different course cannot take over after a preference switch.
        quote = None
        race["reason"] = "preferred_course"
        result = dict(result, pt_meta=dict(result["pt_meta"], extra_race_quoted=False,
                                            race_reason="preferred_course"))
    if race.get("reason") and result.get("pt_meta") is not None:
        result = dict(result, pt_meta=dict(result["pt_meta"], race_reason=race["reason"]))
    audit = dict(original_pick=original["pick"], original_action=original["action"],
                 original_race=(original.get("race") or {}).get("id"),
                 constrained_pick=old, selected=pick, selected_action=menu["actions"][pick],
                 selected_race=(quote or {}).get("id"), consultation=consult, race=race,
                 score_basis=basis, adjustments=adjustments)
    output=dict(result, choices=choices, pick=pick, action=menu["actions"][pick],
                race=quote, advanced=audit)
    if "score" in output and adjustments:
        output["score"]=choices[0]["total"]
    return output
