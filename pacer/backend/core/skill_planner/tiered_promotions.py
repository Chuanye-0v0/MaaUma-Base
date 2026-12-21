"""Apply combo, recovery and green-skill promotions in policy order."""
from __future__ import annotations


class PromotionPasses:
    def apply_promotions(self):
        # Lightweight online gap checks (for terminal or senior pre-race when enabled)
        self.stage_skip = (
            (self.classic and self.stage_policy["classic_arc"]["mode"] == "skip")
            or (self.senior_pre and self.stage_policy["senior_arc"]["mode"] == "skip")
            or (self.terminal and self.stage_policy["terminal"]["mode"] == "skip")
        )
        self.stage_allow_recovery = (
            True if self.terminal
            else self.stage_policy["classic_arc"]["allow_recovery"] if self.classic
            else self.stage_policy["senior_arc"]["allow_recovery"]
        )
        active_gap_stage = (self.terminal or (self.senior_pre and self.stage_policy["senior_arc"]["mode"] != "skip")) and not self.stage_skip

        self.exclusive_recovery_active = False
        self.exclusive_allowed_recovery_ids: set[str] = set()
        self.exclusive_combo_ids: list[str] = []
        self.blocked_unfired_combo_ids: set[str] = set()
        if active_gap_stage:
            self._promote_combos()
            # CandidatePasses has already restricted the pool to the user's
            # list. These optional preferences only affect its ordering.
            self._boost_stamina()
            self._promote_greens()
            self._exclude_conflicting_recovery()

    def _promote_combos(self):
        # 1. Combo conditional promotions (evaluate before stamina_gap_boost so exclusive recovery triggers suppress extra heals)
        fired_combo_promo_ids: set[str] = set()
        unfired_combo_promo_ids: set[str] = set()
        for combo in self.ladder["combo_promotions"]:
            req_ids, _ = self.resolve_skills(combo["require_all"])
            promo_ids, _ = self.resolve_skills(combo["promote_skills"])
            if len(req_ids) != len(combo["require_all"]):
                for p_sid in promo_ids:
                    if p_sid not in self.explicit_assignment:
                        unfired_combo_promo_ids.add(p_sid)
                continue
            target_tid = combo["target_tier"]
            target_t_idx = self.tier_id_to_idx.get(target_tid, 0)
            req_ok = True
            req_cost = 0
            for r_sid in req_ids:
                if self._is_owned_sid(r_sid):
                    continue
                if r_sid in self.avoid_set or r_sid not in self.learnable_clickable:
                    req_ok = False
                    break
                req_cost += self.learnable_clickable[r_sid]["display_cost"]
            combo_fired = req_ok and req_cost <= self.budget
            if combo_fired:
                fired_combo_promo_ids.update(promo_ids)
                for p_rank, p_sid in enumerate(promo_ids):
                    if p_sid in self.avoid_set or p_sid not in self.learnable_clickable:
                        continue
                    cur_t = self.eff_tier.get(p_sid, self.fallback_tier_idx + 1)
                    if cur_t > target_t_idx:
                        self.eff_tier[p_sid] = target_t_idx
                        self.eff_rank[p_sid] = 50 + p_rank
                        self.decisions[p_sid]["tier_id"] = target_tid
                        self.promoted_reasons[p_sid] = f"combo:{combo['combo_id']}"
                        self.dynamic_promotions.append({
                            "skill_id": p_sid,
                            "reason": f"combo:{combo['combo_id']}",
                            "target_tier": target_tid,
                        })
            else:
                for p_sid in promo_ids:
                    if p_sid not in self.explicit_assignment:
                        unfired_combo_promo_ids.add(p_sid)
            if combo.get("exclusive_recovery_trigger"):
                anchor_owned = any(
                    self._is_owned_sid(r_sid)
                    for r_sid in req_ids
                    if not self._is_recovery_skill(r_sid) or self._is_inherited_unique(r_sid)
                )
                if combo_fired or anchor_owned:
                    self.exclusive_recovery_active = True
                    self.exclusive_allowed_recovery_ids.update(req_ids)
                    self.exclusive_allowed_recovery_ids.update(promo_ids)
                    self.exclusive_combo_ids.append(combo["combo_id"])
        self.blocked_unfired_combo_ids = unfired_combo_promo_ids - fired_combo_promo_ids

    def _boost_stamina(self):
        # 2. Stamina gap boost (suppressed when an exclusive recovery combo like Xmas Oguri + 777 is active)
        sb = self.ladder["stamina_gap_boost"]
        if sb["enabled"] and self.stage_allow_recovery and not self.exclusive_recovery_active:
            obs_stats = self.cm.merge_current_stats(self.current_stats)
            obs_sta = obs_stats.get("stamina")
            by_threshold = sb["min_stamina"] is not None and obs_sta is not None and obs_sta < sb["min_stamina"]
            gate_status = self.gate.get("status")
            initial_hp = float(self.gate.get("initial_hp") or 2000.0)
            if sb["use_hp_gate"] and gate_status in {"surplus", "deficit"}:
                hp_gap = max(0.0, float(self.gate.get("conservation_deficit_hp") or 0.0)) if gate_status == "deficit" else 0.0
                should_boost = gate_status == "deficit" and hp_gap > 0
            else:
                raw_gap = (
                    max(0.0, float(sb["min_stamina"] - obs_sta) * 1.6) - self.owned_heal * initial_hp
                    if by_threshold and obs_sta is not None
                    else 0.0
                )
                hp_gap = max(0.0, raw_gap)
                should_boost = by_threshold and hp_gap > 0
            if should_boost and hp_gap > 0:
                promo_ids, _ = self.resolve_skills(sb["promote_skills"])
                promo_order = {sid: idx for idx, sid in enumerate(promo_ids)}
                rec_cands = []
                for sid in self.learnable_clickable:
                    if sid in self.avoid_set:
                        continue
                    rating = self.cand_ratings[sid]
                    in_promo = sid in promo_order
                    # A sprint's configured rescue pool must not expand to every
                    # heal in the shop just because a small shortfall remains.
                    if (self.terminal and self.target.get("distance_type") == "short"
                            and sb["promote_skills"] and not in_promo):
                        continue
                    has_early_rec = rating.recovery_rate > 0
                    if not (in_promo or has_early_rec):
                        continue
                    rec_cands.append((
                        0 if in_promo else 1,
                        promo_order.get(sid, 999),
                        -(rating.recovery_rate / max(1, self.learnable_clickable[sid]["display_cost"])),
                        self.learnable_clickable[sid]["display_cost"],
                        sid,
                    ))
                rec_cands.sort()
                promoted_recs = []
                for _in_p, _po, _eff_ratio, _cost, sid in rec_cands:
                    self.eff_tier[sid] = 0
                    self.eff_rank.setdefault(sid, 0)
                    if self.tier_defs:
                        self.decisions[sid]["tier_id"] = self.tier_defs[0]["id"]
                    self.promoted_reasons[sid] = "stamina_gap_boost"
                    promoted_recs.append(sid)
                    self.dynamic_promotions.append({"skill_id": sid, "reason": "stamina_gap_boost"})
                    heal_gain = self.cand_ratings[sid].recovery_rate * initial_hp
                    hp_gap -= heal_gain
                    if hp_gap <= 0 and promoted_recs:
                        break

    def _promote_greens(self):
        # 3. Green skill quota (terminal LoH build only, never pre-L'Arc races)
        gq = self.ladder["green_skill_quota"]
        if gq["enabled"] and self.terminal:
            gq_ids, _ = self.resolve_skills(gq["skills"])
            gq_set = set(gq_ids)
            gq_order = {sid: idx for idx, sid in enumerate(gq_ids)}
            lr_ids, _ = self.resolve_skills(gq.get("last_resort_skills", []))
            lr_set = set(lr_ids)
            owned_green_families = set()
            for mid, master in self.owned.items():
                if mid in self.superseded_masters:
                    continue
                row_id = master.get("skill_id")
                matching_sid = next((s for s, m in self.masters.items() if m and m.get("skill_id") == row_id), row_id)
                r = self.owned_ratings[mid]
                if r.reason == "matched_green" or row_id in gq_set or matching_sid in gq_set or row_id in lr_set or matching_sid in lr_set:
                    owned_green_families.add(self.family_id(matching_sid))

            green_cands = []
            for sid in self.learnable_clickable:
                if sid in self.avoid_set or self.decisions[sid].get("reason") == "blocked_by_exclusive_recovery_combo":
                    continue
                r, exc = self.cand_ratings[sid], self.cand_exclusions[sid]
                in_gq = sid in gq_set
                in_lr = sid in lr_set
                if exc or r.reason != "matched_green":
                    continue
                base_pt = self.cand_quotes[sid].get("cost_pt")
                disc = self.discount_percent(self.learnable_clickable[sid], base_pt) or 0.0
                t_rank = self.eff_tier.get(sid, self.fallback_tier_idx + 1)
                cost = self.learnable_clickable[sid]["display_cost"]
                q_bucket = self._green_quota_bucket(sid, cost, in_gq=in_gq, in_lr=in_lr)
                is_gold_spd = self._is_full_speed_green(sid) and (
                    self.rows.get(sid, {}).get("rarity") == "gold" or (self.masters.get(sid) or {}).get("rarity") == "gold"
                )
                green_cands.append((
                    0 if (t_rank == 0 and not in_lr) else 1,
                    q_bucket,
                    0 if is_gold_spd else 1,
                    cost,
                    -disc,
                    gq_order.get(sid, 999),
                    sid,
                ))
            green_cands.sort()
            need = max(0, gq["min_count"] - len(owned_green_families))
            used_families = set(owned_green_families)
            kept = 0
            for _t0, _qb, _gspd, _c, _d, _ord, sid in green_cands:
                fam = self.family_id(sid)
                if sid in gq_set and _gspd == 0 and fam in owned_green_families:
                    if self.eff_tier.get(sid, self.fallback_tier_idx + 1) > 0:
                        self.eff_tier[sid] = 0
                        self.eff_rank.setdefault(sid, 0)
                        if self.tier_defs:
                            self.decisions[sid]["tier_id"] = self.tier_defs[0]["id"]
                        self.promoted_reasons[sid] = "green_skill_quota_gold_upgrade"
                        self.dynamic_promotions.append({"skill_id": sid, "reason": "green_skill_quota_gold_upgrade"})
                    continue
                if kept >= need:
                    continue
                if fam in used_families:
                    continue
                used_families.add(fam)
                kept += 1
                if self.eff_tier.get(sid, self.fallback_tier_idx + 1) > 0:
                    self.eff_tier[sid] = 0
                    self.eff_rank.setdefault(sid, 0)
                    if self.tier_defs:
                        self.decisions[sid]["tier_id"] = self.tier_defs[0]["id"]
                    self.promoted_reasons[sid] = "green_skill_quota"
                    self.dynamic_promotions.append({"skill_id": sid, "reason": "green_skill_quota"})

        if gq["spillover_enabled"] and self.terminal and self.tier_defs:
            sp_gq_ids, _ = self.resolve_skills(gq["skills"])
            speed_green_t_idx = self.tier_id_to_idx.get("T2", min(2, len(self.tier_defs) - 1))
            tail_green_t_idx = len(self.tier_defs) - 1
            for g_ord, sid in enumerate(sp_gq_ids):
                if (
                    sid not in self.learnable_clickable
                    or sid in self.avoid_set
                    or self.decisions[sid].get("reason") == "blocked_by_exclusive_recovery_combo"
                ):
                    continue
                if self.cand_exclusions[sid] is not None or self.cand_ratings[sid].reason != "matched_green":
                    continue
                spd_val = self._speed_green_value(sid)
                if spd_val <= 0.0:
                    continue
                cost = self.learnable_clickable[sid]["display_cost"]
                target_sp_t_idx = (
                    speed_green_t_idx
                    if (spd_val >= 40.0 or cost <= self.HALF_SPEED_GREEN_CHEAP_COST_CAP)
                    else tail_green_t_idx
                )
                from_lower_fb = (
                    sid not in self.explicit_assignment
                    and sid not in self.promoted_reasons
                    and "lower_fallback_of" in self.decisions[sid]
                )
                if sid in self.eff_tier and not (from_lower_fb and self.eff_tier[sid] > target_sp_t_idx):
                    continue
                if from_lower_fb:
                    self.decisions[sid].pop("lower_fallback_of", None)
                if target_sp_t_idx == speed_green_t_idx:
                    self.eff_tier[sid] = speed_green_t_idx
                    self.eff_rank[sid] = 30 + g_ord
                    self.decisions[sid]["tier_id"] = self.tier_defs[speed_green_t_idx]["id"]
                    self.promoted_reasons[sid] = "green_pool_speed_spillover"
                else:
                    self.eff_tier[sid] = tail_green_t_idx
                    self.eff_rank[sid] = 35 + g_ord
                    self.decisions[sid]["tier_id"] = self.tier_defs[tail_green_t_idx]["id"]
                    self.promoted_reasons[sid] = "green_pool_tail_spillover"

    def _exclude_conflicting_recovery(self):
        if self.exclusive_recovery_active:
            for sid in list(self.learnable_clickable):
                if sid not in self.exclusive_allowed_recovery_ids and self._has_positive_recovery(sid):
                    self.eff_tier.pop(sid, None)
                    self.eff_rank.pop(sid, None)
                    self.promoted_reasons.pop(sid, None)
                    self.decisions[sid]["tier_id"] = None
                    self.decisions[sid]["reason"] = "blocked_by_exclusive_recovery_combo"
