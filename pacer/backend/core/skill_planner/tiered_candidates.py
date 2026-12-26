"""Resolve ladder identities, candidate prices and activation evidence."""
from __future__ import annotations


class CandidatePasses:
    def resolve_ladder(self):
        avoid_ids, avoid_res = self.resolve_skills(self.ladder["avoid"])
        self.avoid_set = set(avoid_ids)
        if self.list_only:
            # Quotes use knowledge IDs, which may differ from the clickable row.
            self.catalog_ids = {
                master["skill_id"]: sid for sid, master in self.masters.items() if master
            }
            if self.result.get("rules"):
                self.avoid_set.update(
                    sid for sid, row in self.rows.items()
                    if "avoid" in self.cm._hard_modes(self.cm._existing_rules(self.result, row))
                )
            self.banned_masters = {
                self.masters[sid]["skill_id"] for sid in self.avoid_set if self.masters.get(sid)
            }
            # A prerequisite need not have its own row in a partial catalog.
            for entry in self.ladder["avoid"]:
                try:
                    self.banned_masters.add(self.knowledge.get(entry)["skill_id"])
                except ValueError:
                    continue

        self.tier_defs = self.ladder["tiers"]
        self.tier_id_to_idx = {row["id"]: idx for idx, row in enumerate(self.tier_defs)}
        self.explicit_assignment: dict[str, tuple[int, int, str]] = {}
        self.ladder_resolution = {"tiers": [], "avoid": avoid_res}
        for idx, tier in enumerate(self.tier_defs):
            t_ids, t_res = self.resolve_skills(tier["skills"])
            self.ladder_resolution["tiers"].append({"id": tier["id"], "resolution": t_res})
            for rank, sid in enumerate(t_ids):
                if sid in self.avoid_set or sid in self.explicit_assignment:
                    continue
                self.explicit_assignment[sid] = (idx, rank, tier["id"])

        # The optional senior scope can only narrow the saved terminal ladder.
        # Resolve identities first, then keep all fallback/combination paths inside
        # the same scope rather than filtering only the final displayed names.
        self.senior_skill_ids = None
        self.senior_master_ids = set()
        self.allow_pure_speed_chain = False
        if self.senior_pre and (
            self.stage_policy["senior_arc"]["mode"] == "speed_only" or "skill_allowlist" in self.stage_policy["senior_arc"]
        ):
            senior_cfg = self.stage_policy["senior_arc"]
            self.senior_skill_ids = set(self.explicit_assignment)
            if "skill_allowlist" in senior_cfg:
                scoped_ids, _ = self.resolve_skills(
                    senior_cfg["skill_allowlist"]
                )
                self.senior_skill_ids.intersection_update(scoped_ids)
            if senior_cfg["mode"] == "speed_only":
                self.senior_skill_ids = {
                    sid for sid in self.senior_skill_ids
                    if self.explicit_assignment[sid][2] in senior_cfg["allowed_tiers"]
                    and self.is_direct_speed(self.masters[sid])
                }
                # A normal gold purchase may include its pure-speed lower
                # skill even when the terminal ladder only lists the gold.
                # An explicit allowlist, however, is a deliberate tighter scope.
                self.allow_pure_speed_chain = "skill_allowlist" not in senior_cfg
            self.senior_master_ids = {
                self.masters[sid]["skill_id"] for sid in self.senior_skill_ids
            }

    def rate_candidates(self, inventory):
        self.items = {item["skill_id"]: item for item in inventory.get("candidates", [])}
        action_ids = set(inventory.get("allowed_action_ids", self.items))
        self.decisions = {}
        self.learnable_clickable = {}
        self.cand_ratings = {}
        self.cand_exclusions = {}
        self.cand_quotes = {}
        self.prerequisites = {}

        for sid, item in sorted(self.items.items()):
            detail = self.decisions[sid] = {"skill_id": sid, "reason": None}
            row, master = self.rows.get(sid, {}), self.masters.get(sid)
            if not self.cm._is_learnable(row, master):
                detail["reason"] = "not_pt_learnable"
                continue
            if sid not in action_ids:
                detail["reason"] = "unselectable_capture_row"
                continue
            if sid in self.avoid_set:
                detail["reason"] = "ladder_avoid"
                continue
            # Filter before any promotion, bundle or fallback can nominate a row.
            if self.list_only and sid not in self.explicit_assignment and not (
                    self.spend_down and self.explicit_assignment):
                detail["reason"] = "not_in_ladder"
                continue
            if self.list_only and self.senior_pre:
                senior = self.stage_policy["senior_arc"]
                if senior["mode"] in {"speed_only", "t0_only"} and self.explicit_assignment[sid][2] not in senior["allowed_tiers"]:
                    detail["reason"] = "not_in_senior_allowed_tiers"
                    continue
            if self.senior_skill_ids is not None and sid not in self.senior_skill_ids:
                detail["reason"] = "not_in_senior_skill_allowlist"
                continue
            if (type(item.get("display_cost")) is not int or item["display_cost"] <= 0
                    or item.get("cost_basis") not in {"base", "observed_final"}):
                detail["reason"] = "unverified_skill_price"
                continue
            quote = self.knowledge.quote_cost(master["skill_id"], owned=tuple(self.owned))
            base_pt = quote.get("cost_pt")
            if base_pt == 0:
                detail["reason"] = quote["cost_basis"]
                continue
            # A combined upgrade can learn an unowned lower skill without its own
            # click. The exact cost quote exposes these remaining chain steps;
            # don't let that buy an otherwise excluded skill. Already-owned steps
            # are absent from the quote and continue to permit the normal upgrade.
            if self.list_only:
                steps = [step["skill_id"] for step in quote.get("steps", [])]
                if self.banned_masters.intersection(steps):
                    detail["reason"] = "ladder_avoid_in_chain"
                    continue
                self.prerequisites[sid] = [
                    self.catalog_ids.get(step, step) for step in steps if step != master["skill_id"]
                ]
            if self.senior_skill_ids is not None:
                outside_scope = False
                for step in quote.get("steps", []):
                    step_id = step.get("skill_id")
                    if step_id in self.senior_master_ids:
                        continue
                    if self.allow_pure_speed_chain:
                        try:
                            step_master = self.knowledge.get(step_id)
                        except ValueError:
                            step_master = None
                        if self.is_direct_speed(step_master):
                            continue
                    outside_scope = True
                    break
                if outside_scope:
                    detail["reason"] = "senior_skill_chain_outside_allowlist"
                    continue
            cost = item["display_cost"]
            discount = 100 * (base_pt - cost) / base_pt if type(base_pt) is int and base_pt > 0 else None
            detail.update(
                remaining_chain_base_pt=base_pt,
                cost_quote=quote,
                effective_discount_percent=discount,
                observed_step_discount_percent=item.get("observed_discount_percent"),
            )
            if item.get("cost_basis") != "observed_final" and len(quote.get("steps", [])) > 1:
                detail["reason"] = "unverified_chain_price"
                continue

            rating, exclusion = self.cm._rating(master, self.target, self.course, self.gate, self.inputs, self.evaluate)
            detail["target_status"] = (
                "conditional" if exclusion is None
                else "unknown" if exclusion == "unknown_target_requirement" else "incompatible"
            )
            self.learnable_clickable[sid] = item
            self.cand_ratings[sid] = rating
            self.cand_exclusions[sid] = exclusion
            self.cand_quotes[sid] = quote

    def assign_tiers(self):
        # Assign base tiers on learnable clickable candidates
        self.eff_tier: dict[str, int] = {}
        self.eff_rank: dict[str, int] = {}
        self.fallback_tier_idx = len(self.tier_defs)
        self.promoted_reasons: dict[str, str] = {}
        self.dynamic_promotions: list[dict] = []

        for sid in self.learnable_clickable:
            if sid in self.explicit_assignment:
                t_idx, rank, tid = self.explicit_assignment[sid]
                self.eff_tier[sid] = t_idx
                self.eff_rank[sid] = rank
                self.decisions[sid]["tier_id"] = tid

        # Lower fallback if upper tier skill is unavailable or unaffordable
        if self.ladder["allow_lower_fallback"] and self.tier_defs:
            for sid, (t_idx, _rank, _tid) in self.explicit_assignment.items():
                need_fallback = sid not in self.learnable_clickable or self.learnable_clickable[sid]["display_cost"] > self.budget
                if not need_fallback:
                    continue
                for low_sid in self.rows.get(sid, {}).get("relations", {}).get("lower", []):
                    if (low_sid in self.learnable_clickable and low_sid not in self.avoid_set
                            and low_sid not in self.eff_tier and low_sid not in self.owned):
                        fb_idx = min(t_idx + 1, len(self.tier_defs) - 1)
                        self.eff_tier[low_sid] = fb_idx
                        self.eff_rank[low_sid] = 50
                        self.decisions[low_sid]["lower_fallback_of"] = sid
                        self.decisions[low_sid]["tier_id"] = self.tier_defs[fb_idx]["id"]

    def _is_recovery_skill(self, sid: str) -> bool:
        return (
            self.rows.get(sid, {}).get("type") == "recovery"
            or (self.masters.get(sid) or {}).get("type") == "recovery"
        )

    def _is_green_skill(self, sid: str) -> bool:
        if (self.rows.get(sid, {}).get("type") or (self.masters.get(sid) or {}).get("type")) == "green":
            return True
        r = self.cand_ratings.get(sid)
        return r is not None and r.reason in {"matched_green", "conditional_green"}

    def _speed_green_value(self, sid: str) -> float:
        row = self.rows.get(sid, {})
        master = self.masters.get(sid) or {}
        kb = row.get("knowledge") if isinstance(row.get("knowledge"), dict) else {}
        eff_lists = [
            master.get("effects"),
            *[br.get("effects") for br in (master.get("activation_branches") or []) if isinstance(br, dict)],
            kb.get("effects"),
            *[br.get("effects") for br in (kb.get("activation_branches") or []) if isinstance(br, dict)],
            row.get("effects"),
        ]
        max_val = 0.0
        for effs in eff_lists:
            if not isinstance(effs, list):
                continue
            for ef in effs:
                if not isinstance(ef, dict):
                    continue
                ef_type_raw = str(ef.get("type_raw") or "")
                if (
                    ef.get("kind") in {"passive_speed", "speed", "target_speed"}
                    or "被动（速度）" in ef_type_raw
                    or "被动(速度)" in ef_type_raw
                ):
                    try:
                        val = float(ef.get("value") or 0.0)
                    except (TypeError, ValueError):
                        val = 0.0
                    if val > max_val:
                        max_val = val
        if max_val > 0.0:
            return max_val
        type_raw = str(kb.get("type_raw") or row.get("type_raw") or master.get("type_raw") or "")
        if "被动（速度）" in type_raw or "被动(速度)" in type_raw:
            return 40.0
        return 0.0

    def _is_full_speed_green(self, sid: str) -> bool:
        return self._speed_green_value(sid) >= 40.0

    HALF_SPEED_GREEN_CHEAP_COST_CAP = 126

    def _green_quota_bucket(self, sid: str, cost: int, *, in_gq: bool, in_lr: bool) -> int:
        if in_lr:
            return 3
        spd_val = self._speed_green_value(sid)
        if spd_val >= 40.0 or (0.0 < spd_val < 40.0 and cost <= self.HALF_SPEED_GREEN_CHEAP_COST_CAP):
            return 0 if in_gq else 2
        if spd_val <= 0.0:
            return 1 if in_gq else 2
        return 2

    def _has_positive_recovery(self, sid: str) -> bool:
        rating = self.cand_ratings.get(sid)
        if rating is not None and float(getattr(rating, "recovery_rate", 0.0) or 0.0) > 0.0:
            return True
        effs = (self.masters.get(sid) or {}).get("effects") or self.rows.get(sid, {}).get("effects") or []
        rec_effs = [ef for ef in effs if isinstance(ef, dict) and ef.get("kind") == "stamina_recovery"]
        if any(float(ef.get("value") or 0.0) > 0.0 for ef in rec_effs):
            return True
        if rec_effs:
            return False
        return self._is_recovery_skill(sid)

    def _is_owned_sid(self, r_sid: str) -> bool:
        r_master_id = (self.masters.get(r_sid) or {}).get("skill_id")
        if r_sid in self.owned or (r_master_id is not None and r_master_id in self.owned):
            return True
        if self._is_inherited_unique(r_sid):
            target_name = self.rows.get(r_sid, {}).get("name_zh_cn") or (self.masters.get(r_sid) or {}).get("name_zh_cn")
            if target_name and any(m.get("name_zh_cn") == target_name for m in self.owned.values()):
                return True
        return False
