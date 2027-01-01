"""Select stage-eligible skills, bind groundwork sources and emit purchase rules."""
from __future__ import annotations

import re

_GRADE_RANK = {"SS": 8, "S": 7, "A": 6, "B": 5, "C": 4, "D": 3, "E": 2, "F": 1, "G": 0}
_DIST_KEYS = frozenset(("short", "mile", "middle", "long"))
_STYLE_KEYS = frozenset(("leader", "front", "betweener", "chaser"))


def _affordable_sources(
    ranked: list[tuple[str, str, int, bool]], count: int, budget: int, *, active: int | None = None,
) -> list[str] | None:
    """Pick the first affordable set in preference order, at most one per family.

    For a reliable package, keep the original green-first order and exact
    active count. Otherwise all sources share the same quota. A small DP
    over the remaining families checks whether taking a source still leaves
    a feasible completion. No subset enumeration or table indexed by Pt.
    """
    if count == 0:
        return []
    if count > len(ranked) or budget < 0:
        return None
    if active is not None:
        ranked = sorted(ranked, key=lambda row: row[3])  # greens before actives

    picked, used = [], set()

    def can_finish(start, slots, acts, remaining):
        if not 0 <= acts <= slots or remaining < 0:
            return False
        if not slots:
            return True
        families = {}
        for _, family, price, is_active in ranked[start:]:
            if family in used or price > remaining:
                continue
            category = int(is_active and active is not None)
            prices = families.setdefault(family, {})
            if category not in prices or price < prices[category]:
                prices[category] = price
        if len(families) < slots:
            return False
        costs = {(0, 0): 0}
        for prices in families.values():
            # All versions of a family extend the same previous states.
            previous = tuple(costs.items())
            for (n, a), spent in previous:
                for category, price in prices.items():
                    key = n + 1, a + category
                    total = spent + price
                    if key[0] > slots or key[1] > acts or total > remaining:
                        continue
                    if key == (slots, acts):
                        return True
                    if total < costs.get(key, remaining + 1):
                        costs[key] = total
        return False

    acts = active or 0
    if not can_finish(0, count, acts, budget):
        return None
    for i, (sid, family, price, is_active) in enumerate(ranked):
        if family in used:
            continue
        after = acts - int(is_active and active is not None)
        used.add(family)
        if not can_finish(i + 1, count - len(picked) - 1, after, budget - price):
            used.remove(family)
            continue
        picked.append(sid)
        budget -= price
        acts = after
        if len(picked) == count:
            return picked
    return None


class SelectionPasses:
    def _is_negative_or_debuff(self, sid: str) -> bool:
        row = self.rows.get(sid) or {}
        if row.get("type") == "debuff":
            return True
        master = self.masters.get(sid) or {}
        if master.get("type") == "debuff":
            return True
        for branch in master.get("activation_branches") or (master,):
            if not isinstance(branch, dict):
                continue
            for eff in branch.get("effects") or ():
                if isinstance(eff, dict) and eff.get("target_type", 1) == 1:
                    val = eff.get("value")
                    if type(val) in (int, float) and val < 0:
                        return True
        return False

    def _fallback_aptitude_bucket(self, sid: str) -> str:
        apts = self.planner_policy.get("finish_aptitudes")
        if not isinstance(apts, dict) or not apts:
            return "universal"
        row = self.rows.get(sid) or {}
        cond = row.get("conditions") or {}
        distances = {d for d in (cond.get("distance") or ()) if d in _DIST_KEYS}
        styles = {s for s in (cond.get("style") or ()) if s in _STYLE_KEYS}
        surfaces: set[str] = set()
        kb = row.get("knowledge") if isinstance(row.get("knowledge"), dict) else {}
        desc = str(kb.get("description") or "")
        for tag in re.findall(r"[<＜]([^<>＜＞]+)[>＞]", desc):
            if "草地" in tag or "芝" in tag:
                surfaces.add("turf")
            if "泥地" in tag or "沙地" in tag:
                surfaces.add("dirt")
        if not surfaces:
            branches = kb.get("activation_branches") or ()
            if branches and all("ground_type==2" in str(br.get("condition_code") or "") for br in branches):
                surfaces.add("dirt")
            elif branches and all("ground_type==1" in str(br.get("condition_code") or "") for br in branches):
                surfaces.add("turf")
        if not distances and not styles and not surfaces:
            return "universal"
        axes = []
        if distances:
            axes.append(max((_GRADE_RANK.get(apts.get(d, ""), -1) for d in distances), default=-1))
        if styles:
            axes.append(max((_GRADE_RANK.get(apts.get(s, ""), -1) for s in styles), default=-1))
        if surfaces:
            axes.append(max((_GRADE_RANK.get(apts.get(sf, ""), -1) for sf in surfaces), default=-1))
        if any(r < 0 for r in axes):
            return "universal"
        lo = min(axes)
        if lo >= 7:
            return "s_apt"
        if lo == 6:
            return "a_apt"
        if lo in (4, 5):
            return "bc_apt"
        return "low_apt"

    def add_unlisted_fallbacks(self):
        if self.ladder["unlisted_policy"] == "safe_cm_fallback":
            targetless_parent_spend = self.spend_down and not self.target
            for sid in self.learnable_clickable:
                if sid in self.eff_tier or sid in self.avoid_set:
                    continue
                if self.decisions[sid].get("reason") == "blocked_by_exclusive_recovery_combo":
                    continue
                if sid in self.blocked_unfired_combo_ids:
                    self.decisions[sid]["reason"] = "combo_prerequisite_missing"
                    continue
                green_quota = self.ladder["green_skill_quota"]
                if (green_quota["enabled"] or green_quota["spillover_enabled"]) and self._is_green_skill(sid):
                    continue
                rating, exclusion = self.cand_ratings[sid], self.cand_exclusions[sid]
                if (self.spend_down and self.planner_policy.get("filter_marginal_ranks")
                        and self.cm.marginal_rank_only(self.masters[sid], self.target, self.inputs, self.evaluate)):
                    self.decisions[sid]["reason"] = "marginal_rank_for_style"
                    continue
                if targetless_parent_spend:
                    if self._is_negative_or_debuff(sid):
                        self.decisions[sid]["reason"] = "negative_or_debuff_skipped"
                        continue
                    if exclusion not in (None, "unknown_target_requirement"):
                        continue
                    if self._fallback_aptitude_bucket(sid) == "low_apt":
                        self.decisions[sid]["reason"] = "low_aptitude_skipped"
                        continue
                    if rating.start_requirement and self.ladder["groundwork_gate"]["enabled"]:
                        continue
                    self.eff_tier[sid] = self.fallback_tier_idx
                    self.eff_rank[sid] = 999
                    self.decisions[sid]["tier_id"] = "__fallback__"
                    continue
                # Spenddown maximizes cost after locking the core skills. A
                # low-need heal would otherwise win over useful sprint fillers.
                # Explicit tiers, actual gap promotions and speed effects remain eligible.
                if self.terminal and self.target.get("distance_type") == "short" and rating.reason == "low_recovery_need":
                    master = self.masters[sid]
                    has_other_effect = any(
                        kind != "stamina_recovery" and value > 0
                        for branch in master.get("activation_branches") or [master]
                        for kind, value in self.cm._self_effects(branch, master).items()
                    )
                    if not has_other_effect:
                        self.decisions[sid]["reason"] = "low_recovery_need"
                        continue
                if not exclusion and rating.tier < 3 and not rating.start_requirement:
                    self.eff_tier[sid] = self.fallback_tier_idx
                    self.eff_rank[sid] = 999
                    self.decisions[sid]["tier_id"] = "__fallback__"

    def select_stage_skills(self):
        self.eligible = set()
        if self.stage_skip:
            for sid in self.learnable_clickable:
                self.decisions[sid]["reason"] = "stage_skipped_by_policy"
        elif self.classic:
            c_cfg = self.stage_policy["classic_arc"]
            for sid in sorted(self.learnable_clickable):
                if not self.stage_allow_recovery and self._is_recovery_skill(sid):
                    self.decisions[sid]["reason"] = "recovery_blocked_before_terminal"
                    continue
                if sid not in self.eff_tier:
                    self.decisions[sid]["reason"] = "not_in_ladder"
                    continue
                tid = self.decisions[sid].get("tier_id")
                if tid not in c_cfg["allowed_tiers"]:
                    self.decisions[sid]["reason"] = "not_in_classic_allowed_tiers"
                    continue
                base_pt = self.cand_quotes[sid].get("cost_pt")
                if (c_cfg["min_discount_percent"] or not self.list_only) and not self.cm._eligible_discount(
                    self.learnable_clickable[sid], base_pt, c_cfg["min_discount_percent"]
                ):
                    self.decisions[sid]["reason"] = "classic_discount_below_minimum_or_unverified"
                    continue
                if self.list_only and c_cfg["mode"] == "allowlist":
                    # The player explicitly scheduled this skill. Keep the
                    # extra Arc-specific checks in the rescue mode only.
                    self.eligible.add(sid)
                    continue
                disc = self.discount_percent(self.learnable_clickable[sid], base_pt)
                if self._is_inherited_unique(sid) and (disc is None or disc < 40.0):
                    self.decisions[sid]["reason"] = "classic_inherited_unique_deferred_before_year3_inheritance"
                    continue
                if self.current_target:
                    act_r, act_exc = self.cm._rating(
                        self.masters[sid], self.current_target, self.current_course,
                        self.current_gate, self.current_inputs, self.evaluate,
                    )
                    self.decisions[sid]["current_race_reason"] = act_exc or act_r.reason
                    if act_exc or act_r.tier >= 3 or act_r.start_requirement:
                        self.decisions[sid]["reason"] = "not_classic_race_compatible"
                        continue
                self.eligible.add(sid)
        elif self.senior_pre and self.stage_policy["senior_arc"]["mode"] in {"t0_only", "speed_only"}:
            s_cfg = self.stage_policy["senior_arc"]
            allowed_tids = set(s_cfg["allowed_tiers"])
            for sid in sorted(self.learnable_clickable):
                if not self.stage_allow_recovery and self._is_recovery_skill(sid):
                    self.decisions[sid]["reason"] = "recovery_blocked_before_terminal"
                    continue
                if sid not in self.eff_tier:
                    self.decisions[sid]["reason"] = "not_in_ladder"
                    continue
                tid = self.decisions[sid].get("tier_id")
                is_t0_promo = sid in self.promoted_reasons and self.eff_tier.get(sid) == 0
                if tid not in allowed_tids and not is_t0_promo:
                    self.decisions[sid]["reason"] = "not_in_senior_allowed_tiers"
                    continue
                if self.senior_speed_only and self.current_target:
                    if self.masters[sid].get("activation_branches"):
                        act_r, act_exc = self.cm._rating(
                            self.masters[sid], self.current_target, self.current_course,
                            self.current_gate, self.current_inputs, self.evaluate,
                        )
                        self.decisions[sid]["current_race_reason"] = act_exc or act_r.reason
                    else:
                        # Without activation metadata there is nothing to
                        # statically contradict the actual race profile.
                        act_exc = "unknown_target_requirement"
                        self.decisions[sid]["current_race_reason"] = act_exc
                    # Buy for the actual Arc race, not the eventual LoH target.
                    # Missing static course/style data remains unknown, and
                    # dynamic trigger likelihood isn't a new purchase gate.
                    if act_exc == "final_target_incompatible":
                        self.decisions[sid]["reason"] = "not_senior_race_compatible"
                        continue
                self.eligible.add(sid)
        else:
            for sid in sorted(self.learnable_clickable):
                if self.decisions[sid].get("reason") == "blocked_by_exclusive_recovery_combo":
                    continue
                if not self.terminal and not self.stage_allow_recovery and self._is_recovery_skill(sid):
                    self.decisions[sid]["reason"] = "recovery_blocked_before_terminal"
                    continue
                if sid in self.eff_tier:
                    self.eligible.add(sid)
                elif self.decisions[sid].get("reason") is None:
                    self.decisions[sid]["reason"] = "not_in_ladder"

    def bundle_groundwork(self):
        # Groundwork gate & atomic source bundling
        self.groundwork_bundles = {}
        self.link_priorities = {}
        gw_cfg = self.ladder["groundwork_gate"]
        if gw_cfg["enabled"] and not self.stage_skip:
            gw_ids = [sid for sid in sorted(self.eligible) if self.cand_ratings[sid].start_requirement > 0]
            owned_gw_reqs = [
                self.owned_ratings[mid].start_requirement
                for mid in self.owned
                if mid not in self.superseded_masters and self.owned_ratings[mid].start_requirement > 0
            ]
            if gw_ids or (self.terminal and owned_gw_reqs):
                gq_cfg = self.ladder["green_skill_quota"]
                gq_ids, _ = self.resolve_skills(gq_cfg.get("skills", []))
                gq_order = {sid: idx for idx, sid in enumerate(gq_ids)}
                lr_ids, _ = self.resolve_skills(gq_cfg.get("last_resort_skills", []))
                lr_set = set(lr_ids)

                owned_source_fams = set()
                owned_green_fams = set()
                owned_active_fams = set()
                for mid in self.owned:
                    if mid in self.superseded_masters or not self.owned_ratings[mid].start_source:
                        continue
                    m_row = self.owned[mid]
                    fam = str((m_row.get("cost") or {}).get("chain", [mid])[0])
                    owned_source_fams.add(fam)
                    if m_row.get("type") == "green":
                        owned_green_fams.add(fam)
                    else:
                        owned_active_fams.add(fam)

                avail_sources = []
                seen_src_fams = set(owned_source_fams)
                min_gw_tier = min((self.eff_tier[g] for g in gw_ids), default=0)
                for sid in self.learnable_clickable:
                    if sid in self.avoid_set or self.decisions[sid].get("reason") == "blocked_by_exclusive_recovery_combo":
                        continue
                    if (self.list_only or self.senior_skill_ids is not None) and sid not in self.eligible:
                        continue
                    if not self.cand_ratings[sid].start_source:
                        continue
                    fam = self.family_id(sid)
                    if fam in seen_src_fams:
                        continue
                    if sid not in self.eligible and self.cand_exclusions[sid]:
                        continue
                    cost = self.learnable_clickable[sid]["display_cost"]
                    is_green = self._is_green_skill(sid)
                    already_at_gw_tier = (
                        0 if (sid in self.eligible and self.eff_tier.get(sid, self.fallback_tier_idx + 1) <= min_gw_tier) else 1
                    )
                    cur_tier_for_already = self.eff_tier.get(sid, self.fallback_tier_idx + 1) if already_at_gw_tier == 0 else 0
                    green_bucket = (
                        self._green_quota_bucket(sid, cost, in_gq=(sid in gq_order), in_lr=(sid in lr_set))
                        if is_green
                        else 0
                    )
                    is_gold_spd = (
                        self._is_full_speed_green(sid)
                        and (self.rows.get(sid, {}).get("rarity") == "gold" or (self.masters.get(sid) or {}).get("rarity") == "gold")
                    ) if is_green else False
                    green_rank = gq_order.get(sid, 999) if is_green else 999
                    base_pt = self.cand_quotes[sid].get("cost_pt")
                    disc = self.discount_percent(self.learnable_clickable[sid], base_pt) or 0.0
                    avail_sources.append((
                        already_at_gw_tier,
                        cur_tier_for_already,
                        green_bucket,
                        0 if is_gold_spd else 1,
                        cost,
                        -disc,
                        green_rank,
                        sid,
                        fam,
                    ))
                avail_sources.sort()
                ranked = []
                for *_, cost, _disc, _rank, sid, fam in avail_sources:
                    kind = self.rows.get(sid, {}).get("type") or (self.masters.get(sid) or {}).get("type")
                    ranked.append((sid, fam, cost, kind != "green"))

                def _pick_groundwork_sources(req: int, gw_cost: int, gw_tier: int, extra_slots: int) -> list[str] | None:
                    missing = max(0, req - len(owned_source_fams))
                    slots = self.batch_cap - extra_slots
                    budget = self.budget - gw_cost
                    if gw_cfg["reliable_active_pair"] and req >= 3:
                        need_g3 = max(0, req - len(owned_green_fams))
                        need_g2 = max(0, req - 1 - len(owned_green_fams))
                        need_a2 = max(0, 2 - len(owned_active_fams))
                        valid_pkgs = []
                        for count, active in ((need_g3, 0), (need_g2 + need_a2, need_a2)):
                            if count <= slots and budget >= 0:
                                pkg = _affordable_sources(ranked, count, budget, active=active)
                                if pkg is not None:
                                    valid_pkgs.append(pkg)
                        if valid_pkgs:
                            return min(
                                valid_pkgs,
                                key=lambda pkg: (
                                    sum(
                                        1 for x in pkg if x not in self.eligible
                                        or self.eff_tier.get(x, self.fallback_tier_idx + 1) > gw_tier
                                    ),
                                    len(pkg),
                                    sum(self.learnable_clickable[x]["display_cost"] for x in pkg),
                                ),
                            )
                    if missing > slots:
                        return None
                    return _affordable_sources(ranked, missing, budget)

                def _apply_chosen_sources(chosen: list[str], gw_tier: int) -> None:
                    for src in chosen:
                        self.eligible.add(src)
                        if self.eff_tier.get(src, self.fallback_tier_idx + 1) > gw_tier:
                            self.eff_tier[src] = gw_tier
                            self.eff_rank.setdefault(src, 0)
                            if gw_tier < len(self.tier_defs):
                                self.decisions[src]["tier_id"] = self.tier_defs[gw_tier]["id"]
                            if src not in self.promoted_reasons:
                                self.promoted_reasons[src] = "groundwork_start_source"
                                self.dynamic_promotions.append({"skill_id": src, "reason": "groundwork_start_source"})
                        self.link_priorities[src] = self.cm.CM_START_SOURCE_LINK
                        self.decisions[src]["reason"] = None

                for gw_sid in gw_ids:
                    req = max(self.cand_ratings[gw_sid].start_requirement, gw_cfg["min_sources"])
                    chosen = _pick_groundwork_sources(
                        req, self.learnable_clickable[gw_sid]["display_cost"], self.eff_tier[gw_sid], 1
                    )
                    if chosen is None:
                        self.eligible.discard(gw_sid)
                        self.decisions[gw_sid]["reason"] = "insufficient_start_activation_sources"
                        continue
                    if not chosen:
                        continue
                    _apply_chosen_sources(chosen, self.eff_tier[gw_sid])
                    self.link_priorities[gw_sid] = self.cm.CM_GROUNDWORK_LINK
                    self.groundwork_bundles[gw_sid] = {
                        "required": req,
                        "owned_source_count": len(owned_source_fams),
                        "required_skill_ids": chosen,
                    }

                if not gw_ids and self.terminal and owned_gw_reqs:
                    req = max(max(owned_gw_reqs), gw_cfg["min_sources"])
                    chosen = _pick_groundwork_sources(req, 0, 0, 0)
                    if chosen:
                        _apply_chosen_sources(chosen, 0)
                        self.groundwork_bundles["__owned_groundwork__"] = {
                            "required": req,
                            "owned_source_count": len(owned_source_fams),
                            "required_skill_ids": chosen,
                        }

    def _within_bonus(self, sid: str) -> int:
        t_idx = self.eff_tier.get(sid, self.fallback_tier_idx)
        if t_idx >= len(self.tier_defs):
            r = self.cand_ratings[sid]
            if self.spend_down:
                row=self.rows[sid]
                cond=row.get("conditions") or {}
                generic=all("any" in (cond.get(key) or ["any"]) for key in ("distance","style"))
                discount=self.discount_percent(self.learnable_clickable[sid],self.cand_quotes[sid].get("cost_pt")) or 0
                gold=row.get("rarity")=="gold"
                special=sid in {"cn-db:210301","cn:全神贯注","cn:弧线大师","cn:好转一息","cn:全身全灵",
                                "cn:脱颖而出","cn:疾风一文字","cn:一鼓作气","cn:领先一步"}
                if not self.target:
                    evo_ids=set(self.planner_policy.get("evolvable_priority_ids") or ())
                    apt_b=self._fallback_aptitude_bucket(sid)
                    good_apt=apt_b in ("s_apt","a_apt","universal")
                    if sid in evo_ids and good_apt:
                        rank=5
                    elif (special or (gold and discount>0)) and good_apt:
                        rank=4
                    elif good_apt:
                        rank=3
                    else:
                        rank=1
                    detail=min(999,(180 if gold else 0)+int(max(0.0,discount)*8)+min(250,max(1,int(r.utility))))
                    return rank*1000+detail
                rank=4 if special or gold and discount>0 else 3 if generic else 2
                return rank*1000+min(999,max(1,int(r.utility))+int(max(0,discount)*5))
            return min(8000, max(1, int(r.utility)))
        order_mode = self.tier_defs[t_idx]["within_tier_order"]
        rank = self.eff_rank.get(sid, 0)
        if order_mode == "strict_order":
            return max(0, 8000 - 200 * min(rank, 39))
        item = self.learnable_clickable[sid]
        cost = item["display_cost"]
        base_pt = self.cand_quotes[sid].get("cost_pt")
        disc = self.discount_percent(item, base_pt) or 0.0
        white_bonus = (
            120
            if (self.classic and self.stage_policy["classic_arc"]["prefer_white"]
                and self.rows.get(sid, {}).get("rarity") == "normal"
                and not self._is_inherited_unique(sid))
            else 0
        )
        raw = round(60.0 * min(max(disc, 0.0), 50.0) + max(0, 220 - min(cost, 220)) * 20)
        tie = max(0, 40 - min(rank, 40))
        return min(8000, raw + white_bonus + tie)

    def apply_acceleration_caps(self):
        # Accel group caps (shift overflow candidates down)
        for cap in self.ladder["accel_group_caps"]:
            cap_ids, _ = self.resolve_skills(cap["skills"])
            cap_set = set(cap_ids)
            owned_count = sum(
                1
                for mid in self.owned
                if mid not in self.superseded_masters
                and (mid in cap_set or any(s in cap_set for s in (self.rows.get(mid, {}).get("relations", {}).get("supersedes", []))))
            )
            in_group = [sid for sid in self.eligible if sid in cap_set]
            in_group.sort(key=lambda sid: (
                self.eff_tier[sid], -self._within_bonus(sid), self.learnable_clickable[sid]["display_cost"], sid,
            ))
            keep = max(0, cap["max_count"] - owned_count)
            max_explicit_idx = max(0, len(self.tier_defs) - 1)
            for sid in in_group[keep:]:
                self.eff_tier[sid] = min(max_explicit_idx, self.eff_tier[sid] + cap["overflow_tier_shift"])
                self.decisions[sid]["accel_cap_shifted"] = cap["group_id"]

    def apply_mutex_groups(self):
        # Mutex group caps (strict-order or value-ordered 1..K-of-N mutual exclusion)
        for mgrp in self.ladder.get("mutex_groups", []):
            m_ids, _ = self.resolve_skills(mgrp["skills"])
            m_rank = {sid: idx for idx, sid in enumerate(m_ids)}
            m_set = set(m_ids)
            owned_m_fams = set()
            for mid in self.owned:
                if mid in self.superseded_masters:
                    continue
                m_supersedes = set((self.rows.get(mid, {}).get("relations") or {}).get("supersedes", [])) | set(
                    ((self.owned.get(mid) or {}).get("relations") or {}).get("supersedes", [])
                )
                matching = next(
                    (
                        s
                        for s in m_ids
                        if self._is_owned_sid(s) and self.family_id(s) == self.family_id(mid)
                    ),
                    None,
                )
                if mid in m_set or matching is not None or (m_supersedes & m_set):
                    owned_m_fams.add(self.family_id(matching or mid))
            keep_m = max(0, mgrp["max_count"] - len(owned_m_fams))
            in_m = [sid for sid in self.eligible if sid in m_rank]
            if mgrp["order"] == "strict_order":
                in_m.sort(key=lambda sid: (m_rank[sid], self.learnable_clickable[sid]["display_cost"], sid))
            else:
                in_m.sort(
                    key=lambda sid: (
                        self.eff_tier[sid],
                        -self._within_bonus(sid),
                        self.learnable_clickable[sid]["display_cost"],
                        m_rank[sid],
                        sid,
                    )
                )
            kept_m: list[str] = []
            kept_fams = set(owned_m_fams)
            rem_b = self.budget
            for sid in in_m:
                if len(kept_m) >= keep_m:
                    break
                fam = self.family_id(sid)
                if fam in kept_fams:
                    continue
                cost = self.learnable_clickable[sid]["display_cost"]
                if cost <= rem_b:
                    kept_m.append(sid)
                    kept_fams.add(fam)
                    rem_b -= cost
            if len(kept_m) < keep_m:
                for sid in in_m:
                    if len(kept_m) >= keep_m:
                        break
                    fam = self.family_id(sid)
                    if fam in kept_fams:
                        continue
                    kept_m.append(sid)
                    kept_fams.add(fam)
            kept_m_set = set(kept_m)
            for sid in in_m:
                if sid not in kept_m_set:
                    self.eligible.discard(sid)
                    self.decisions[sid]["reason"] = f"mutex_group_excluded:{mgrp['group_id']}"

    def shortlist(self):
        # Optional per-tier max_count cap
        for idx, tier in enumerate(self.tier_defs):
            cap_n = tier.get("max_count")
            if cap_n is None:
                continue
            in_tier = [sid for sid in self.eligible if self.eff_tier.get(sid) == idx and sid not in self.link_priorities]
            if len(in_tier) > cap_n:
                in_tier.sort(key=lambda sid: (-self._within_bonus(sid), self.learnable_clickable[sid]["display_cost"], sid))
                for sid in in_tier[cap_n:]:
                    self.eligible.discard(sid)
                    self.decisions[sid]["reason"] = "tier_max_count_exceeded"

        # Shortlist to CM _MAX_CANDIDATES (48)
        ordered = sorted(
            self.eligible,
            key=lambda sid: (
                self.learnable_clickable[sid]["display_cost"] > self.budget,
                self.eff_tier.get(sid, self.fallback_tier_idx),
                -self._within_bonus(sid),
                self.learnable_clickable[sid]["display_cost"],
                sid,
            ),
        )
        kept = set(ordered[: self.cm._MAX_CANDIDATES])
        for sid in self.eligible - kept:
            self.decisions[sid]["reason"] = "optimizer_candidate_shortlist"
        self.eligible = kept

        for gw_sid, bundle in list(self.groundwork_bundles.items()):
            if gw_sid in self.eligible and not set(bundle["required_skill_ids"]) <= self.eligible:
                self.eligible.remove(gw_sid)
                self.decisions[gw_sid]["reason"] = "insufficient_start_activation_sources"

    def emit_profile(self):
        # Compute target integer utility & emit exact SkillPreferenceProfile rules
        num_explicit = max(1, len(self.tier_defs))
        step_utilities: dict[str, int] = {}
        for sid in sorted(self.eligible):
            t_idx = self.eff_tier.get(sid, self.fallback_tier_idx)
            bonus = self._within_bonus(sid)
            if t_idx < len(self.tier_defs):
                band = 100_000 * (12 ** max(0, num_explicit - 1 - t_idx))
                gold_bonus = 10_000 if (not self.classic and self.rows.get(sid, {}).get("rarity") == "gold") else 0
                step_utilities[sid] = int(band + bonus + gold_bonus)
            else:
                r = self.cand_ratings[sid]
                if self.spend_down:
                    base_score = min(150, max(1, bonus // 35))
                    if self.rows.get(sid, {}).get("relations", {}).get("lower"):
                        base_score = max(int(self.cm._native_utility(self.rows[sid])), base_score)
                    step_utilities[sid] = base_score
                else:
                    step_utilities[sid] = int(max(1, min(150, round(r.utility))))

        utilities = dict(step_utilities)
        if self.planner_policy.get("allow_gold_without_lower", True) is not False:
            for sid in sorted(self.eligible):
                if self.rows.get(sid, {}).get("rarity") != "gold":
                    continue
                unowned_lows = [
                    low_sid
                    for low_sid in self.rows.get(sid, {}).get("relations", {}).get("lower", [])
                    if not self._is_owned_sid(low_sid) and low_sid in step_utilities
                ]
                if unowned_lows:
                    best_low = max(unowned_lows, key=lambda l: step_utilities[l])
                    utilities[sid] = int(
                        step_utilities[sid]
                        + step_utilities[best_low]
                        + self.cm._native_utility(self.rows[best_low])
                    )

        candidate_ids = set(self.rows) | set(self.items)
        self.result["rules"] = [
            rule
            for rule in self.result.get("rules", [])
            if not (rule["selector"]["kind"] == "skill_id" and rule["selector"]["value"] in candidate_ids)
        ]
        self.result["rules"].extend(self.cm._rule(sid, "avoid") for sid in sorted(candidate_ids - self.eligible))

        for sid in sorted(self.eligible):
            t_idx = self.eff_tier.get(sid, self.fallback_tier_idx)
            base = self.cm._native_utility(self.rows[sid])
            target_util = utilities[sid]
            if t_idx == 0 and self.tier_defs:
                must_prio = 1000 + min(4000, self._within_bonus(sid) // 2)
                self.result["rules"].append(self.cm._rule(sid, "must_buy_if_safe", priority=must_prio))
            if t_idx >= len(self.tier_defs):
                # Fallback skill: keep prefer_weight <= 0 so is_cm_core_candidate == False (pass 2 filler)
                fallback_weight = min(0, int(target_util) - base)
                if int(target_util) - base > 0:
                    fallback_weight = 0
                self.result["rules"].append(
                    self.cm._rule(sid, "prefer", priority=self.link_priorities.get(sid, 0), weight=fallback_weight)
                )
            else:
                self.result["rules"].append(
                    self.cm._rule(sid, "prefer", priority=self.link_priorities.get(sid, 0), weight=target_util - base)
                )
            self.decisions[sid].update(
                tier=f"T{t_idx}" if t_idx < len(self.tier_defs) else None,
                cm_reason=self.promoted_reasons.get(
                    sid, "lower_fallback" if self.decisions[sid].get("lower_fallback_of") else "ladder_tier",
                ),
                cm_utility=target_util,
            )

        self.result["profile_id"] += self.cm.CM_PROFILE_SUFFIX
        diagnostic = {
            "enabled": True,
            "mode": "tiered_ladder",
            "auto_cm": False,
            "year": self.year,
            "terminal_build": self.terminal,
            "final_target": self.target,
            "preset_id": self.geometry,
            "current_stats": self.cm.merge_current_stats(self.current_stats),
            "stamina_recovery_gate": self.gate,
            "eligible_skill_ids": sorted(self.eligible),
            "groundwork_bundles": {
                sid: data for sid, data in self.groundwork_bundles.items()
                if sid in self.eligible or sid == "__owned_groundwork__"
            },
            "reserve_skill_pt": self.result["reserve_skill_pt"],
            "ladder_resolution": self.ladder_resolution,
            "dynamic_promotions": self.dynamic_promotions,
            "exclusive_recovery_combos": self.exclusive_combo_ids,
            "skills": list(self.decisions.values()),
        }
        if self.spend_down:
            diagnostic.update(spend_down=True,spend_down_skill_ids=sorted(self.eligible-set(self.explicit_assignment)))
        if self.list_only:
            diagnostic.update(
                list_only=True,
                listed_skill_ids=sorted(self.explicit_assignment),
                prerequisites_by_target={
                    sid: self.prerequisites[sid] for sid in sorted(self.eligible) if self.prerequisites[sid]
                },
                max_batch_size=self.batch_cap,
            )
        return self.result, diagnostic
