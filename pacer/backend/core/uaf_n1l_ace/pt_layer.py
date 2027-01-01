# SPDX-License-Identifier: GPL-3.0-or-later
"""Continuous outer Skill-Pt preference layer (with optional extra-race quoting)
for public UAF N1-Lite Ace.

Operates strictly on public menu observations and host-verified race offers
(zero hidden simulator state, zero retraining of base N1 weights).
- When ``pt_weight == 0`` and ``pt_target is None``, callers bypass this module
  completely for bit-exact N1 parity.
- When ``available_races`` is empty or extra races are disabled, behavior is
  pure free-training reranking + T76 settlement (zero extra races).
- When host-verified ``available_races`` are supplied and extra races are
  enabled, weak turns (including selected low-value singles) can emit an optional G1/G2/G3 race quote
  scaled smoothly by ``eff_w`` while protecting HP, consecutive-race streaks,
  5-stat floors, and UAF 75/75 tournament gates.
"""
from __future__ import annotations

import json
import math
from functools import lru_cache
from pathlib import Path

from .features import grade, raw

MAX_PT_WEIGHT = 2.0
MIN_PT_TARGET = 1000
MAX_PT_TARGET = 6000
RACE_COST = 15

# Clean, interpretable default curve parameters (v2: floor-safe, 75/75-safe, optional race quoting).
DEFAULT_CFG = {
    # Dedicated 2.0 setting. Other intensities retain the r3.2 race rule.
    "rush_hp": 35,
    "rush_delta": 6,
    "rush_single": 94,
    "rush_quality": 93,
    "rush_levels": 26,
    "rush_convert": 21,
    # --- Free-training reranking (T12..T75) ---
    "start_turn": 12,
    "margin_base": 2.8,
    "margin_slope": 1.8,
    "k_pt": 0.26,
    "phase_y1": 0.70,
    "phase_late": 1.75,
    "k_blue": 0.022,
    "blue_trigger": 12.0,
    "band_mult": 1.35,
    "floor_buf": 18.0,
    "k_urgent": 0.18,
    "k_target": 0.08,
    "k_excess": 0.015,
    "need_loss_base": 3.0,
    "need_loss_slope": 1.5,
    "raw_loss_base": 26.0,
    "raw_loss_slope": 6.0,
    "keep_ratio_base": 0.75,
    "keep_ratio_slope": 0.06,
    "keep_ratio_min": 0.60,
    "safe_loss_base": 11.0,
    "safe_loss_slope": 4.5,
    "max_lv_loss_base": 15.0,
    "max_lv_loss_slope": 0.0,
    "meet_fill_left": 10,
    "meet_prog_left": 10,
    "meet_prog_slack": 3,
    "uaf_prog_coef": 0.03,
    "uaf_nxt_coef": 0.07,
    "cost_step": 3.0,
    "cost_scarce": 2.2,
    "rainbow_drop": 4.0,
    "bias_base": 1.8,
    "bias_slope": 0.0,
    "require_pt_or_blue": True,
    # --- Dynamic pt_target pressure bandwidth ---
    "pt_band_floor": 45.0,
    "pt_band_base": 35.0,
    "pt_band_per_turn": 2.6,
    "pt_pressure_cap": 1.5,
    # --- Turn-76 settle_now closer ---
    "t76_grade_base": 0.068,
    "t76_grade_decay": 0.018,
    "t76_grade_min": 0.024,
    "t76_max_grade_loss_base": 130.0,
    "t76_max_grade_loss_slope": 60.0,
    "t76_rank_cut_cap": 1.55,
    "t76_floor_debt": 0.45,
    "t76_target_debt": 0.16,
    "t76_floor_bonus": 350.0,
    "t76_full_bonus": 300.0,
    "t76_fail_bonus": 3.0,
    "t76_penalty": 4.0,
    # --- Optional extra-race quoting (T15..T70, host-verified offers only) ---
    "race_start": 15,
    "race_end_base": 62,
    "race_end_slope": 5.0,       # T62 at w<=0.5 -> T67 at w=1.0 -> T70 cap at w>=1.6
    "race_cooldown_base": 6.0,
    "race_cooldown_slope": -1.5, # 5 at w=0.5..1.0 -> 4 at w=1.5 -> 3 min at w=2.0
    "race_cooldown_min": 3,
    "race_hp_base": 68.0,
    "race_hp_slope": -10.0,      # 63 at w=0.5 -> 58 at w=1.0 -> 53 at w=1.5 -> 48 at w=2.0
    "race_hp_min": 46,
    "race_accept_b_from": 0.70,  # Only accept B aptitude once eff_w >= 0.70
    "race_ticket_base": 24.0,
    "race_ticket_slope": -16.0,  # +16 at w=0.5 -> +8 at w=1.0 -> 0 at w=1.5 -> -8 at w=2.0
    "race_max_lv_base": 15.0,
    "race_max_lv_slope": 3.5,    # Never skip big UAF level gains
    "race_max_need_base": 3.5,
    "race_max_need_slope": 2.5,  # Tight floor-need protection
    "race_max_raw_base": 46.0,
    "race_max_raw_slope": 16.0,  # 54 at w=0.5 -> 62 at w=1.0 -> 70 at w=1.5 -> 78 at w=2.0
    "race_min_pt_delta": 14.0,
    "race_attr_price_base": 0.56,
    "race_attr_price_slope": -0.16,
    "race_attr_price_min": 0.22,
    "race_need_price": 0.85,
    "race_lv_price": 1.6,
    "race_target_price_base": 0.24,
    "race_target_price_slope": -0.08,
    "race_target_price_min": 0.08,
    "race_rainbow_limit": 95.0,
    "race_early_fee": 10.0,
    "race_g1_bonus": 4.0,
    "race_minor_fee": 3.0,
    "race_heat_blue_fee": 20.0,
    "race_meet_guard_left": 2,
    "race_prog_guard_y12": 4,
    # Additional choices apply only to races. They never change a free-menu score.
    "weak_edge": 5.0,
    "weak_need": 4.5,
    "weak_pt": 4.0,
    "single_from": 1.35,
    "single_quality": 77.0,
    "single_mixed": True,
    "pair_from": 1.35,
    "pair_hp": 70,
    "pair_price": 4.,
    "first_bonus_day": 24,
    "soft_limit": 14,
    "high_gap": 0.5,
}


def _unit(v: float) -> float:
    return 0.0 if v <= 0.0 else (1.0 if v >= 1.0 else v)


def _clamp(v: float, lo: float, hi: float) -> float:
    return lo if v <= lo else (hi if v >= hi else v)


def _camp(t: int) -> bool:
    return 36 <= t <= 39 or 60 <= t <= 63


@lru_cache(maxsize=2)
def load_projection(path: Path | None = None) -> dict:
    p = path or Path(__file__).with_name("projection.json")
    return json.loads(p.read_bytes())


@lru_cache(maxsize=2)
def load_races(path: Path | None = None) -> dict[str, dict]:
    p = path or Path(__file__).with_name("races.json")
    return {r["id"]: r for r in json.loads(p.read_bytes())}


def filter_verified_races(turn: int, offers) -> list[dict]:
    """Keep only host-verified G1/G2/G3 offers matching the canonical race calendar."""
    if not offers:
        return []
    catalog = load_races()
    seen: set[str] = set()
    out: list[dict] = []
    for v in offers:
        if type(v) is not dict or v.get("eligible") is not True:
            continue
        rid = v.get("id")
        if type(rid) is not str or not rid or rid.strip() != rid or rid in seen:
            continue
        rule = catalog.get(rid)
        if not rule or rule["turn"] != turn or type(v.get("turn")) is not int or v["turn"] != turn:
            continue
        if v.get("grade") != rule["grade"]:
            continue
        if v.get("surface_fit") not in ("S", "A", "B") or v.get("distance_fit") not in ("S", "A", "B"):
            continue
        seen.add(rid)
        out.append(v)
    return out


def _pick_best_offer(offers: list[dict], turn: int) -> dict | None:
    pool = []
    for q in offers:
        if type(q) is not dict or q.get("eligible") is not True or q.get("turn") != turn:
            continue
        if q.get("grade") not in ("G1", "G2", "G3"):
            continue
        surface = q.get("surface_fit")
        distance = q.get("distance_fit")
        if surface not in ("S", "A", "B") or distance not in ("S", "A", "B"):
            continue
        kind = int(q["grade"][-1])
        weak = int("B" in (surface, distance))
        pool.append((kind + 2 * weak + int(kind != 1), kind, weak, q["id"], q))
    return min(pool, key=lambda v: v[:3])[-1] if pool else None


def parse_pt_inputs(obs: dict, pt_weight=None, pt_target=None) -> tuple[float, int | None]:
    """Validate and resolve (pt_weight, pt_target) from kwargs or obs."""
    raw_w = obs.get("pt_weight", 0.0) if pt_weight is None else pt_weight
    raw_t = obs.get("pt_target", None) if pt_target is None else pt_target

    if raw_w is None:
        w = 0.0
    else:
        if isinstance(raw_w, bool) or not isinstance(raw_w, (int, float)):
            raise ValueError("pt_weight must be a finite number in [0.0, 2.0]")
        w = float(raw_w)
        if not math.isfinite(w) or not 0.0 <= w <= MAX_PT_WEIGHT:
            raise ValueError(f"pt_weight must be in [0.0, {MAX_PT_WEIGHT}]")

    if raw_t is None or raw_t == 0:
        target = None
    else:
        if isinstance(raw_t, bool) or type(raw_t) is not int:
            raise ValueError("pt_target must be None or an integer in [1000, 6000]")
        if not MIN_PT_TARGET <= raw_t <= MAX_PT_TARGET:
            raise ValueError(f"pt_target must be in [{MIN_PT_TARGET}, {MAX_PT_TARGET}]")
        target = raw_t

    return w, target


def effective_weight(
    obs: dict,
    pt_weight: float,
    pt_target: int | None,
    projection: dict,
    cfg: dict,
) -> tuple[float, dict]:
    """Compute effective Pt intensity and diagnostic telemetry."""
    t = obs["turn"]
    cur_pt = obs.get("skill_pt", 0) or 0
    rem_arr = projection.get("remaining") or ()
    rem_pt = rem_arr[t] if 0 <= t < len(rem_arr) else 0
    est_pt = cur_pt + rem_pt

    if pt_target is None:
        eff_w = pt_weight
        pressure = None
    else:
        band = max(cfg["pt_band_floor"], cfg["pt_band_base"] + cfg["pt_band_per_turn"] * max(0, 76 - t))
        gap = pt_target - est_pt
        pressure = _clamp(0.5 + gap / (2.0 * band), 0.0, cfg["pt_pressure_cap"])
        base_w = pt_weight if pt_weight > 0.0 else 1.0
        eff_w = min(MAX_PT_WEIGHT, base_w * pressure)

    meta = dict(
        pt_weight=round(pt_weight, 4),
        pt_target=pt_target,
        est_pt=int(est_pt),
        pt_pressure=None if pressure is None else round(pressure, 4),
        eff_w=round(eff_w, 4),
        active=eff_w > 1e-9,
    )
    return eff_w, meta


def _settle_now(o: dict, first: int, price: dict[int, float], eff_w: float, cfg: dict):
    """Turn-76 floor-safe and target-safe Pt closer over reporter rolls (0, 3, 5)."""
    if first >= 50 or len(o.get("uaf_wins", ())) != 5:
        return first, {}
    stats = o["stats"]
    caps = list(map(raw, o["caps"]))
    fl = o["floor"]
    tar = o["target"]
    wins = min(o["uaf_wins"])
    rb = int(o.get("race_bonus", 0))
    f = o.get("friend") or {}
    end = f.get("stage", 0) >= 2
    done = f.get("used", 0) == 5
    scale = round(f.get("stat_scale", 1.0) * 100)
    cash = (
        80 * (100 + rb) // 100
        + 30
        + (140 if wins == 15 else 90 if wins >= 12 else 70)
        + ((45 if done else 35) * scale // 100 if end else 0)
    )
    plus = 55 if wins == 15 else 30 if wins >= 12 else 20

    def estimate(v: dict, reporter: int):
        need = want = pts = 0
        for j in range(5):
            a = min(raw(stats[j] + v["gain"][j]), caps[j])
            for k in (
                int(10 * (1 + 0.01 * rb)),
                reporter,
                plus,
                ((30 if done else 25) * scale // 100 if (j == 0 or j == 4) and end else 0),
                5,
            ):
                a = min(caps[j], a + k)
                if a > 1200:
                    a = a // 2 * 2
            show = a if a < 1200 else 1200 + (a - 1200) // 2
            need += max(0, fl[j] - show)
            want += max(0, tar[j] - show)
            pts += grade(a)
        return (
            pts + 1020 + (o["skill_pt"] + v["pt"] + cash) * 230 // 100,
            need,
            want,
            need == 0,
            want == 0,
        )

    old = o["options"][first]
    a, lo, hi = [estimate(old, n) for n in (3, 0, 5)]
    k_grade = max(cfg["t76_grade_min"], cfg["t76_grade_base"] - cfg["t76_grade_decay"] * eff_w)
    max_loss = cfg["t76_max_grade_loss_base"] + cfg["t76_max_grade_loss_slope"] * eff_w
    protect_rank_cut = eff_w <= cfg["t76_rank_cut_cap"]

    top = first
    best = 0.0
    for k in sorted(price):
        if k >= 50 or k == first:
            continue
        v = o["options"][k]
        if v["fail"] > old["fail"] or (old["rainbow"] >= 2 and v["rainbow"] < 2):
            continue
        if cfg["require_pt_or_blue"] and v["pt"] <= old["pt"]:
            continue
        b, low, high = [estimate(v, n) for n in (3, 0, 5)]
        if any(r[j] < l[j] for l, r in ((a, b), (lo, low), (hi, high)) for j in (3, 4)):
            continue
        if protect_rank_cut and any(b[0] < q <= a[0] for q in (34400, 37500)):
            continue
        dg = b[0] - a[0]
        if dg < -max_loss and b[3] <= a[3] and b[4] <= a[4]:
            continue
        val = (
            eff_w * (v["pt"] - old["pt"])
            + k_grade * dg
            + cfg["t76_floor_debt"] * (a[1] - b[1])
            + cfg["t76_target_debt"] * (a[2] - b[2])
            + cfg["t76_floor_bonus"] * (b[3] - a[3])
            + cfg["t76_full_bonus"] * (b[4] - a[4])
            + cfg["t76_fail_bonus"] * (old["fail"] - v["fail"])
            - cfg["t76_penalty"]
        )
        if val > best:
            top, best = k, val

    return top, ({top: price[first] + best} if top != first else {})


def _pt_first_race(o, first, top, allowed, plan, short, left, offers, days_since_extra, c, trace):
    """At the very top of the slider compare a race directly with visible course quality.

    No present stat, target, growth, grade estimation or projected attribute deficit is
    charged against an offer. Existing training scores remain the safe fallback.
    """
    trace.update(race_mode="pt_first", eligible_count=len(offers or ()))
    def skip(reason):
        trace["race_reason"] = reason
        return None
    t = o["turn"]
    if not offers:
        return skip("no_verified_offer")
    if not 13 <= t <= 70 or _camp(t) or t in (35, 59):
        return skip("protected_date")
    if t in plan or t-1 in plan or o.get("streak", 0) > 0:
        return skip("recent_or_fixed_race")
    if type(days_since_extra) is not int or days_since_extra < 2:
        return skip("cooldown")
    hp = o["vital"]
    if o["mood"] < 3 or o.get("bad_skin") or hp < c["rush_hp"]:
        return skip("health")
    pair = t+1 in plan
    if pair and (hp < 70 or t+2 in plan or t in (33, 34, 57, 58)):
        return skip("next_goal")
    if (t in (34, 58) and hp < 88) or (t in (33, 57) and hp < 74):
        return skip("camp_prep")
    if short and (left < 2 or short >= 2*left):
        return skip("meet_close")
    if first not in allowed or top not in allowed:
        return skip("recovery")
    item = _pick_best_offer(offers, t)
    if not item:
        return skip("aptitude")
    if any(z["rainbow"] >= 2 for z in allowed.values()):
        return skip("double_rainbow")
    def quality(z):
        return sum(z["gain"]) + .65*z["pt"]
    # Protect large singles even if the first-ranked training is different.
    if any(z["rainbow"] and quality(z) >= c["rush_single"] for z in allowed.values()):
        return skip("strong_rainbow")
    kind = int(item["grade"][-1])
    poor = "B" in (item["surface_fit"], item["distance_fit"])
    cash = (45 if kind == 1 else 35) * (100 + int(o["race_bonus"])) // 100
    split = len(set(o["training_colors"])) == 3
    choices = [allowed[i] for i in dict.fromkeys((first, top))]
    delta = cash - max(z["pt"] for z in choices)
    level = max(z["net"] for z in choices)
    single = any(z["rainbow"] for z in choices)
    # Price the course itself, not the player's distance or remaining stat debt.
    # This is a preference adjustment, not simulated cash. A compulsory race
    # tomorrow cannot exploit the non-training bonus immediately.
    need = c["rush_delta"] + (4 if poor else 0) + (4 if pair else 0)
    need += 3 if o["last_nontrain"] else 0
    if not split:
        need += 3
    if o["heat"][0]:
        need += 6
    if o["heat"][1]:
        need += 4
    if single:
        need += 2
    peak = max(quality(z) for z in choices)
    trace.update(three_colors=split, pre_goal_pair=pair, single=single, pt_gain_over_train=delta,
                 min_pt_gain=need, forfeited_level=level, best_course=round(peak,2))
    if short and left <= 3:
        threshold = next(x for x in (23,35,47,59,71) if x>=t)//12*10
        for z in choices:
            if any(l < threshold <= l+inc for l,inc in zip(o["levels"][z["color"]],z["disc"])):
                return skip("meet_fill")
    if level > c["rush_levels"] or any(z["cost"] and z["net"] > c["rush_convert"] for z in choices):
        return skip("levels")
    if peak > c["rush_quality"] + (3 if split else 0):
        return skip("course_value")
    if delta < need:
        return skip("pt_gap")
    # Give the next-turn buff a small premium only when the next day is free.
    edge = delta - need + (3 if split and not pair and not o["last_nontrain"] else 0)
    edge -= .42*max(0., peak-56.) + .60*max(0, level-13)
    edge += min(3., .40*(min(-z["hp"] for z in choices)-RACE_COST))
    trace["race_edge"] = round(edge,6)
    if edge < 0:
        return skip("opportunity_cost")
    trace["race_reason"] = "quote"
    return dict(id=item["id"], turn=t, grade=item["grade"], expected_cash=cash, edge=round(edge,6))


def _quote_race(
    o: dict,
    first: int,
    top: int,
    allowed: dict[int, dict],
    details,
    eff_w: float,
    plan: set[int],
    short: int,
    left: int,
    p0: float,
    offers: list[dict],
    days_since_extra: int | None,
    c: dict,
    trace: dict | None = None,
) -> dict | None:
    """Evaluate host-verified G1/G2/G3 extra-race opportunity on a weak training turn."""
    def reject(reason):
        if trace is not None:
            trace["race_reason"] = reason
        return None

    if trace is not None:
        trace["eligible_count"] = len(offers or ())
    if not offers:
        return reject("no_verified_offer")
    if eff_w < .20:
        return reject("below_race_intensity")
    t = o["turn"]
    race_end = min(70, round(c["race_end_base"] + c["race_end_slope"] * eff_w))
    if t < max(13, c["race_start"]) or t > race_end or _camp(t) or t in (35, 59):
        return reject("protected_date")
    if t in plan or t-1 in plan or o.get("streak", 0) > 0:
        return reject("recent_or_fixed_race")

    cap = o["vital"]
    pair = t+1 in plan
    # Additional room opens after the first tournament. Avoid displacing bond-building training.
    expand = t >= c["first_bonus_day"] and t not in (33, 34, 57, 58)
    # Only race *before* a single scheduled day. The next contest gives no training bonus.
    if pair and (not expand or eff_w < c["pair_from"] or cap < max(70, c["pair_hp"]) or
                 t+2 in plan or t in (33, 34, 57, 58) or o.get("last_nontrain")):
        return reject("next_goal")
    cooldown = max(c["race_cooldown_min"], round(c["race_cooldown_base"] + c["race_cooldown_slope"] * eff_w))
    if type(days_since_extra) is not int or days_since_extra < max(2, cooldown):
        return reject("cooldown")
    hp_min = max(c["race_hp_min"], round(c["race_hp_base"] + c["race_hp_slope"] * eff_w))
    if cap < hp_min or o["mood"] < 4 or o.get("bad_skin"):
        return reject("health")
    if (t in (34, 58) and cap < 88) or (t in (33, 57) and cap < 74):
        return reject("camp_prep")
    if short and (left < 2 or short >= 2 * left or left <= c["race_meet_guard_left"]):
        return reject("meet_close")
    if t < 60 and short and p0 > c["race_prog_guard_y12"] and eff_w <= 1.25:
        return reject("meet_gap")
    if o["heat"][0] > 0 and eff_w < 1.35:
        return reject("blue_heat")
    # Compare the present five colors before spending any consultation.
    colors = o.get("training_colors") or ()
    split = len(colors)==5 and len(set(colors))==3
    low = split and not any(o["heat"][:2])
    single = bool(allowed[first]["rainbow"] or allowed[top]["rainbow"])
    if single and (not expand or eff_w < c["single_from"] or any(o["heat"][:2]) or pair
                   or (c["single_mixed"] and not split)):
        return reject("protected_single")
    if any(v["rainbow"] >= 2 for v in allowed.values()):
        return reject("double_rainbow")
    if any(v["rainbow"] and details(i)[0] + .65*v["pt"] >= c["race_rainbow_limit"]
           for i,v in allowed.items()):
        return reject("strong_rainbow")

    pool = [x for x in offers if eff_w >= c["race_accept_b_from"]
            or "B" not in (x["surface_fit"], x["distance_fit"])]
    item = _pick_best_offer(pool, t)
    if not item:
        return reject("aptitude")
    grade_num = int(item["grade"][-1])
    poor = int("B" in (item["surface_fit"], item["distance_fit"]))
    rf = 100 + int(o["race_bonus"])
    cash = (45 if grade_num == 1 else 35) * rf // 100
    statcash = (10 if grade_num == 1 else 8) * rf // 100
    max_lv = c["race_max_lv_base"] + c["race_max_lv_slope"] * eff_w
    max_need = c["race_max_need_base"] + c["race_max_need_slope"] * eff_w
    max_raw = c["race_max_raw_base"] + c["race_max_raw_slope"] * eff_w
    attr_price = max(c["race_attr_price_min"], c["race_attr_price_base"] + c["race_attr_price_slope"] * eff_w)
    target_price = max(c["race_target_price_min"], c["race_target_price_base"] + c["race_target_price_slope"] * eff_w)
    ticket = c["race_ticket_base"] + c["race_ticket_slope"] * eff_w
    min_delta = c["race_min_pt_delta"]
    # The strong slider already lowers the ordinary race ticket. Do not discount a plain course twice.
    weak_window = low and expand and not pair and not (short and left <= 3) and (single or eff_w < 1.35)
    if pair:
        ticket += c["pair_price"]
    elif weak_window:
        # This prices the chance to carry the non-training buff, not extra cash.
        ticket -= c["weak_edge"]
        max_need += c["weak_need"]
        min_delta = max(10., min_delta - c["weak_pt"])

    if trace is not None:
        trace.update(three_colors=split, weak_race_window=weak_window, single=single, pre_goal_pair=pair)
    margins = []
    for i in dict.fromkeys((first, top)):
        v = allowed[i]
        am, ne, _, _, ss, fill, lv, _, _, _ = details(i)
        if v["rainbow"] and (
            am + .65*v["pt"] >= c["single_quality"] or lv > c["soft_limit"]
            or ne > (c["race_max_need_base"] + c["race_max_need_slope"] * eff_w) * c["high_gap"]
        ):
            return reject("single_value")
        if lv > max_lv or (v["cost"] and lv > 15) or (fill > 0 and left <= 3):
            return reject("levels")
        if ne > max_need or am > max_raw:
            return reject("stat_need")
        if cash - v["pt"] < min_delta:
            return reject("pt_gap")
        alt = (
            (cash - v["pt"])
            - attr_price * (am - statcash)
            - c["race_need_price"] * ne
            - c["race_lv_price"] * max(0.0, lv - 10.0)
            - target_price * ss
            + 0.50 * (-RACE_COST - v["hp"])
            + 3.0 * v["cost"]
            - poor * 6.5
            - (7.0 if o.get("last_nontrain") else 0.0)
            - (c["race_early_fee"] if t < 24 else 0.0)
            + (c["race_g1_bonus"] if grade_num == 1 else (-c["race_minor_fee"] if eff_w < 1.35 else 0.0))
            - (c["race_heat_blue_fee"] if o["heat"][0] > 0 else 0.0)
        )
        margins.append(alt - ticket)
    edge = round(min(margins), 6)
    if trace is not None:
        trace["race_edge"] = edge
    if min(margins) < 0:
        return reject("opportunity_cost")
    if trace is not None:
        trace["race_reason"] = "quote"
    return dict(id=item["id"], turn=t, grade=item["grade"], expected_cash=int(cash), edge=edge)


def rerank(
    o: dict,
    price: dict[int, float],
    pt_weight: float = 0.0,
    pt_target: int | None = None,
    *,
    offers: list[dict] = (),
    days_since_extra: int | None = None,
    projection: dict | None = None,
    cfg: dict | None = None,
) -> tuple[int, dict[int, float], dict | None, dict]:
    """Rerank free training actions and optionally quote a verified extra race."""
    c = DEFAULT_CFG if cfg is None else {**DEFAULT_CFG, **cfg}
    proj = load_projection() if projection is None else projection
    first = max(price, key=price.get)
    eff_w, meta = effective_weight(o, pt_weight, pt_target, proj, c)
    meta["overridden"] = False
    meta["base_pick"] = first
    meta["extra_race_quoted"] = False

    if eff_w <= 1e-9:
        meta["race_reason"] = "pt_satisfied"
        return first, {}, None, meta
    if any(o.get(k) is None for k in ("caps", "growth", "floor", "target", "skill_pt", "race_bonus")):
        meta["skipped_reason"] = "missing_fields"
        return first, {}, None, meta

    t = o["turn"]
    if t == 76:
        top, edits = _settle_now(o, first, price, eff_w, c)
        meta["overridden"] = top != first
        return top, edits, None, meta

    if first >= 50 or t < c["start_turn"]:
        meta["race_reason"] = "recovery" if first >= 50 else "opening"
        return first, {}, None, meta

    cap = o["vital"]
    stock = o["consults"]
    plan = set(o["goals"])
    stats = o["stats"]
    flo = o["floor"]
    goal = o["target"]
    rem = sum(j not in plan for j in range(t + 1, 78))
    stage = max(j for j, day in enumerate(proj["split"]) if t >= day)
    fit = proj["model"][stage]

    f = [1.0, (77 - t) / 40.0, (rem + 1) / 30.0, cap / 100.0, stock / 3.0]
    for i in range(5):
        f.extend([
            (raw(stats[i]) - raw(flo[i])) / 800.0,
            (raw(goal[i]) - raw(flo[i])) / 180.0,
            (raw(flo[i]) - 1200) / 800.0,
            o["growth"][i] / 20.0,
        ])

    pressure = []
    sat = []
    use = []
    for i in range(5):
        x = sum(a * b for a, b in zip(f, fit["w"][i]))
        forecast = raw(stats[i]) + max(0.0, x)
        band = max(28.0, fit["err"][i] * c["band_mult"])
        pressure.append(_unit(0.5 + (raw(flo[i]) - forecast + c["floor_buf"]) / (2.0 * band)))
        sat.append(_unit(0.5 + (forecast - raw(goal[i])) / (2.0 * band)))
        use.append(_unit(0.5 + (raw(goal[i]) - forecast) / (2.0 * band)))

    end = next(d for d in (23, 35, 47, 59, 71, 77) if d >= t)
    cut = end // 12 * 10 if t <= 71 else 0
    left = sum(q not in plan for q in range(t + 1, end + 1))
    short = sum(x < cut for row in o["levels"] for x in row) if cut else 0
    blue = sum(o["levels"][0])
    allowed = {i: o["options"][i] for i in price if i < 50}
    cache = {}

    def details(idx: int):
        if idx in cache:
            return cache[idx]
        v = allowed[idx]
        levels = o["levels"][v["color"]]
        amount = need = extra = safe = lv = fill = prog = nxt = 0.0
        for j, d in enumerate(v["gain"]):
            x = raw(stats[j] + d) - raw(stats[j])
            amount += x
            need += x * pressure[j]
            extra += x * sat[j]
            safe += x * use[j]
            d0 = levels[j]
            inc = v["disc"][j]
            lv += inc
            fill += int(d0 < cut <= d0 + inc)
            if t < 72:
                prog += min(inc, max(0, cut - d0))
            nxt += min(inc, max(0, min(50, cut + 10) - d0))
        blue_cross = v["color"] == 0 and t < 74 and (blue // 50 < (blue + int(lv)) // 50)
        boost = (
            (1.0 if t < 64 else 0.6) * (min(30.0, lv) + (c["blue_trigger"] if blue_cross else 0.0))
            if v["color"] == 0 and t < 74
            else 0.0
        )
        res = (amount, need, extra, boost, safe, fill, lv, prog, nxt, blue_cross)
        cache[idx] = res
        return res

    old = allowed[first]
    a, n, e, b, s, f0, lv0, p0, q0, _ = details(first)

    margin = c["margin_base"] + c["margin_slope"] * eff_w
    need_loss = c["need_loss_base"] + c["need_loss_slope"] * eff_w
    raw_loss = c["raw_loss_base"] + c["raw_loss_slope"] * eff_w
    keep_ratio = max(c["keep_ratio_min"], c["keep_ratio_base"] - c["keep_ratio_slope"] * eff_w)
    safe_loss = c["safe_loss_base"] + c["safe_loss_slope"] * eff_w
    max_lv_loss = c["max_lv_loss_base"] + c["max_lv_loss_slope"] * eff_w
    bias = max(0.8, c["bias_base"] + c["bias_slope"] * eff_w)
    phase = c["phase_y1"] if t < 24 else (c["phase_late"] if t >= 64 else 1.0)

    top = first
    best = 0.0
    edits: dict[int, float] = {}

    for i in sorted(allowed):
        if i == first or price[first] - price[i] > margin:
            continue
        v = allowed[i]
        if v["fail"] > old["fail"] or (old["rainbow"] >= 2 and v["rainbow"] < 2):
            continue
        if v["cost"] > old["cost"] and old["rainbow"] and v["pt"] < old["pt"] + 6:
            continue
        if v["hp"] < old["hp"] - 2 and cap + old["hp"] < (65 if t == 72 or _camp(t) else 50):
            continue

        da, dn, de, db, ds, fill, lv, prog, nxt, blue_cross = details(i)

        if c["require_pt_or_blue"] and v["pt"] <= old["pt"] and not (blue_cross and v["pt"] >= old["pt"]):
            continue
        if fill < f0 and t < 72 and left <= 2:
            continue
        if lv + max_lv_loss < lv0 and t < 64:
            continue
        if cut > 0 and (
            (fill < f0 and left <= c["meet_fill_left"])
            or (prog < p0 and left <= c["meet_prog_left"])
            or (prog + c["meet_prog_slack"] < p0)
        ):
            continue
        if da - a < -raw_loss or da < a * keep_ratio or dn - n < -need_loss or ds - s < -safe_loss:
            continue

        val = (
            phase * (c["k_pt"] * eff_w) * (v["pt"] - old["pt"])
            + c["k_urgent"] * (dn - n)
            + c["k_target"] * (ds - s)
            + (c["k_excess"] * eff_w) * (e - de)
            + (c["k_blue"] * eff_w) * (db - b)
        )
        if v["cost"] > old["cost"]:
            val -= c["cost_step"] * (v["cost"] - old["cost"])
            if t < 70 and left > stock:
                val -= c["cost_scarce"]
        elif v["cost"] < old["cost"] and t < 70 and left > stock:
            val += c["cost_scarce"] * 0.5
        if old["rainbow"] and v["rainbow"] < old["rainbow"]:
            val -= c["rainbow_drop"]
        if t < 72:
            val += c["uaf_prog_coef"] * (prog - p0) + c["uaf_nxt_coef"] * (nxt - q0)
        val -= bias + (price[first] - price[i])

        if val > 0.0:
            edits[i] = price[first] + val
        if val > best:
            top, best = i, val

    meta["overridden"] = top != first
    if pt_weight == MAX_PT_WEIGHT and offers and eff_w >= .20:
        race_quote = _pt_first_race(
            o, first, top, allowed, plan, short, left, offers, days_since_extra, c, meta,
        )
    else:
        race_quote = _quote_race(
            o, first, top, allowed, details, eff_w, plan, short, left, p0,
            offers, days_since_extra, c, trace=meta,
        )
    meta["extra_race_quoted"] = race_quote is not None
    return top, edits, race_quote, meta
