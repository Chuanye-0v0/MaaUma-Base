"""Validate departure requests and initialize the bounded route search."""
from __future__ import annotations


def _parse_effect(hooks, data, request, *, past=False):
    if not isinstance(data, dict) or not hooks._source_binding(data.get("source"), request, past=past):
        raise ValueError("action_source_run_or_turn")
    kind = data.get("kind")
    aid = data.get("action_id")
    if kind not in ("train", "ss", "mei_outing", "rest") or not isinstance(aid, str):
        raise ValueError("action_kind_or_id")
    gains = data.get("raw_gain")
    pt = data.get("Pt")
    p = data.get("p_percent")
    if (
        not isinstance(gains, (list, tuple))
        or len(gains) != 5
        or any(not hooks.num(x) or x < 0 for x in gains)
        or not hooks.num(pt)
        or pt < 0
    ):
        raise ValueError("complete_preview_raw_equivalent_or_Pt_unknown")
    if not hooks.num(p) or not 0 <= p <= 100:
        raise ValueError("risk_unknown")
    hp = data.get("hp_delta_points")
    cap = data.get("cap_delta_points", 0.0)
    interval = data.get("hp_delta_bounds")
    if hp is None and isinstance(interval, (list, tuple)) and len(interval) == 2 and all(hooks.num(x) for x in interval):
        hp = min(interval)
    if not hooks.num(hp) or not hooks.num(cap) or cap < 0:
        raise ValueError("HP_points_or_cap_unknown")
    outcomes = data.get("recovery_outcomes")
    if outcomes is None:
        outcomes = ((1.0, hp, cap),)
    else:
        outcomes = tuple(tuple(x) for x in outcomes)
        if (
            not outcomes
            or any(len(x) != 3 or not all(hooks.num(v) for v in x) or x[0] < 0 or x[2] < 0 for x in outcomes)
            or abs(sum(x[0] for x in outcomes) - 1) > 1e-8
        ):
            raise ValueError("declared_recovery_outcomes_invalid")
    t = data.get("training_type")
    t = hooks.STATS.index(t) if t in hooks.STATS else t
    if kind == "train" and (type(t) is not int or not 0 <= t < 5):
        raise ValueError("training_type_unknown")
    if past and kind == "train" and (not hooks.num(data.get("anchor_hp_points")) or type(data.get("training_level_prior")) is not int):
        raise ValueError("past_risk_anchor_or_declared_level_unknown")
    legacy = data.get("legacy_residual", 0.0)
    if not hooks.num(legacy) or (legacy and not data.get("legacy_residual_basis")):
        raise ValueError("legacy_residual_requires_explicit_basis")
    action = hooks.K.Action(
        aid,
        kind,
        tuple(gains),
        pt,
        hp,
        cap,
        p,
        training_type=t,
        anchor_hp=data.get("anchor_hp_points"),
        public_training_level=data.get("training_level_prior"),
        allowed=data.get("allowed") is True,
        baseline_score=data.get("baseline_score"),
        residual=legacy,
        assumptions=tuple(data.get("assumptions", ())),
    )
    newly = data.get("newly_full_lower_bound", 0)
    if type(newly) is not int or not 0 <= newly <= 15:
        raise ValueError("newly_full_lower_bound_unknown")
    if newly and not data.get("newly_full_basis"):
        raise ValueError("newly_full_basis_required")
    components = tuple((k, float(v)) for k, v in (data.get("components") or {}).items() if hooks.num(v))
    fractions = tuple(
        (k, float(v))
        for k, v in (data.get("modeled_proxy_fractions") or {}).items()
        if k in hooks.PROXY_KEYS and hooks.num(v) and 0 <= v <= 1
    )
    income = data.get("conditional_income_points")
    if income is not None and (not hooks.num(income) or income < 0):
        raise ValueError("income_not_nonnegative_or_unknown")
    cost = data.get("current_basket_cost", 0.0)
    if not hooks.num(cost) or cost < 0 or (past and cost):
        raise ValueError("future_or_negative_payment_not_supported")
    return hooks.Effect(
        action,
        outcomes,
        income,
        cost,
        newly,
        data.get("mei_stage"),
        components,
        fractions,
        str(data.get("basis", "")),
    )


def _bind_past_menus(hooks, self, request, now):
    self.menus = {"domestic": [], "overseas": []}
    for phase, rows in (request.get("past_menus_by_phase") or {}).items():
        if phase not in self.menus:
            continue
        for row in rows:
            source = row.get("source") or {}
            day = row.get("source_calendar")
            try:
                if not hooks._source_binding(source, request, past=True) or type(day) is not int or day >= now:
                    raise ValueError("not_strict_past_menu")
                if any((x.get("source") or {}).get("turn_index") != source["turn_index"] for x in row["actions"]):
                    raise ValueError("past_joint_menu_mixed_turns")
                effects = tuple(hooks._parse_effect(x, request, past=True) for x in row["actions"])
                if (
                    len(effects) != 5
                    or {e.action.training_type for e in effects} != set(range(5))
                    or any(e.action.kind != "train" for e in effects)
                ):
                    raise ValueError("complete_joint_five_past_trainings_required")
                self.menus[phase].append(hooks.Menu(str(row["source_id"]), source["turn_index"], day, effects))
            except (KeyError, TypeError, ValueError) as exc:
                self.notes.append({"menu": row.get("source_id"), "reason": str(exc)})
    for day in self.days[1:]:
        if not self.menus[self.phase(day)]:
            raise ValueError("strict_past_projected_menu_missing_for_" + self.phase(day))


def _bind_terminal_contracts(hooks, self, request, now):
    self.events = tuple(request.get("scheduled_events") or ())
    if any(
        type(e.get("calendar")) is not int
        or e["calendar"] < now
        or e["calendar"] > self.stop
        or (e["calendar"] == now and e.get("application_phase") != "after_main_action")
        for e in self.events
    ):
        raise ValueError("scheduled_event_outside_explicit_future_window")
    for event in self.events:
        phase = event.get("application_phase", "between_free_actions")
        if phase not in ("between_free_actions", "after_main_action") or (
            phase == "after_main_action" and event["calendar"] not in self.days
        ):
            raise ValueError("scheduled_event_application_phase_invalid")
        if "cash_after_event" in event:
            raise ValueError("scheduled_cash_must_be_explicit_income_delta_not_absolute_balance")
        if any(not hooks.num(event.get(k, 0.0)) for k in ("Pt", "HP_points", "capacity_points", "cash_income_points")):
            raise ValueError("scheduled_numeric_units_unknown")
        if event.get("cash_income_points", 0.0) < 0:
            raise ValueError("scheduled_income_must_be_nonnegative_delta")
        if event.get("condition") not in (
            "observed_fixed_rule",
            "condition_on_normal_progress",
            "condition_on_normal_settlement",
        ):
            raise ValueError("scheduled_event_condition_unknown")
        if len(event.get("stats_gain", [0] * 5)) != 5 or event.get("stats_unit", "raw") not in ("raw", "display"):
            raise ValueError("scheduled_event_units")
    self.completion_bonus = request.get("terminal_mei_completion_bonus")
    initial_completed = self.mei.get("completed") if self.mei.get("unlocked") is True else 0
    can_complete = (
        type(initial_completed) is int
        and initial_completed < 5
        and initial_completed + min(len(self.outings), sum(not hooks.CAL.is_overseas(d) for d in self.days)) >= 5
    )
    if can_complete and self.stop >= 66 and self.completion_bonus is None:
        raise ValueError("stage5_terminal_completion_delta_contract_required")
    if self.completion_bonus is not None:
        bonus = self.completion_bonus
        if (
            bonus.get("calendar") not in (66, 67)
            or bonus.get("base_mei_completed") is not False
            or bonus.get("condition") != "condition_on_normal_settlement"
            or bonus.get("stats_unit") not in ("raw", "display")
            or len(bonus.get("stats_gain", ())) != 5
            or any(not hooks.num(v) for v in bonus["stats_gain"])
            or not hooks.num(bonus.get("Pt"))
            or not bonus.get("basis")
        ):
            raise ValueError("terminal_Mei_completion_delta_contract_invalid")
    self.terminal = request.get("terminal_energy_contract") or {}
    self.entry_energy_contract = request.get("expedition_entry_energy_contract") or {}
    self.entry_band_calendar = (
        self.entry_energy_contract.get("entry_calendar")
        if self.entry_energy_contract.get("active") is True
        else None
    )
    self.terminal_hp_covered = self.stop >= 65 or hooks.num(self.terminal.get("legacy_coefficient"))
    if not self.terminal_hp_covered:
        self.notes.append({"reason": "window_after_HP_value_uncovered_not_complete_career_Q"})


def initialize(hooks, self, request, max_ops, *, reserve_policy=None):
    self.r = request
    self.ops = 0
    self.max_ops = max_ops
    self.cache = {}
    self.notes = []
    if (
        request.get("schema_version") != hooks.SCHEMA
        or not isinstance(request.get("run_session_id"), str)
        or type(request.get("turn_index")) is not int
    ):
        raise ValueError("request_binding_schema")
    now = request.get("calendar_ordinal")
    end = request.get("last_free_day")
    if request.get("period_status") != "verified" or type(now) is not int or type(end) is not int or hooks.CAL.is_overseas(now):
        raise ValueError("verified_domestic_departure_scope_required")
    self.days = tuple(hooks.CAL.free_action_days(now, end + 1))
    if not self.days or self.days[0] != now or not any(hooks.CAL.is_overseas(d) for d in self.days) or len(self.days) > 8:
        raise ValueError("bounded_departure_free_action_budget")
    self.stop = request.get("settlement_through", end)
    if type(self.stop) is not int or self.stop < end:
        raise ValueError("window_settlement_boundary")
    self.goal = request["goal"]
    limit = self.goal.get("failure_limit")
    if request.get("risk_limit_contract") == "configured_goal_risk_v1":
        if not hooks.num(limit) or not 0 <= limit <= 100:
            raise ValueError("configured_risk_limit_must_be_percent_0_to_100")
    elif limit != 25:
        raise ValueError("original_risk25_scope_only_keep_original_goal")
    initial = request["state"]
    raw = initial.get("raw_equivalent")
    hp = initial.get("HP_points")
    cap = initial.get("capacity_points")
    pt = initial.get("Pt")
    cash = initial.get("cash")
    if (
        not isinstance(raw, (list, tuple))
        or len(raw) != 5
        or any(not hooks.num(x) or x < 0 for x in raw)
        or not all(hooks.num(x) for x in (hp, cap, pt, cash))
        or not 0 < cap <= 120
        or not 0 <= hp <= cap
        or cash < 0
    ):
        raise ValueError("current_state_units_or_cash_unknown")
    owned = initial.get("owned_levels")
    if (
        not isinstance(owned, (list, tuple))
        or len(owned) != 10
        or any(type(x) is not int or not 0 <= x <= (3 if i < 8 else 2) for i, x in enumerate(owned))
    ):
        raise ValueError("current_owned_levels_unknown")
    self.owned = tuple(owned)
    targets = self.goal.get("targets")
    importance = self.goal.get("importance", [1.0] * 5)
    if len(targets or ()) != 5 or len(importance) != 5 or any(not hooks.num(x) for x in (*targets, *importance)):
        raise ValueError("goal_targets_or_importance")
    caps = initial.get("caps_raw")
    if caps is not None and (len(caps) != 5 or any(not hooks.num(x) for x in caps)):
        raise ValueError("caps_unknown_or_invalid")
    sfs = self.goal.get("scarcity_factors")
    if sfs is None:
        scarcity_tuple = (1.0,) * 5
    elif len(sfs) != 5 or any(not hooks.num(x) for x in sfs):
        raise ValueError("goal_scarcity_factors")
    else:
        scarcity_tuple = tuple(float(x) for x in sfs)
    fsc = self.goal.get("far_surplus_credit")
    if fsc is not None and not hooks.num(fsc):
        raise ValueError("goal_far_surplus_credit")
    fsb = self.goal.get("far_surplus_buffer", 100.0)
    if not hooks.num(fsb):
        raise ValueError("goal_far_surplus_buffer")
    fs_exact = self.goal.get("far_surplus_exact_buffer", False)
    if type(fs_exact) is not bool:
        raise ValueError("goal_far_surplus_exact_buffer")
    self.valuation = hooks.K.Current(
        hooks.K.State(tuple(raw), hp, cap, pt, tuple(caps) if caps is not None else None),
        now,
        (),
        (),
        (),
        tuple(targets),
        tuple(importance),
        pt_factor=self.goal.get("pt_factor", 0.85),
        after_target_credit=self.goal.get("after_target_credit", 0.5),
        failure_limit=limit,
        risk_aversion_per_percent=self.goal.get("risk_aversion_per_percent", 0.5),
        far_surplus_credit=float(fsc) if fsc is not None else None,
        far_surplus_buffer=float(fsb),
        far_surplus_exact_buffer=fs_exact,
        scarcity_factors=scarcity_tuple,
    )
    from core.auto_trainer.larc_strategy_extension import active_provider

    self.arc2_reserve = None
    self._provider = active_provider()
    self._has_terminal_override = self._provider.planner_init_extras(self, request)
    self.root = tuple(hooks._parse_effect(x, request) for x in request.get("current_actions", []))
    if len({e.action.action_id for e in self.root}) != len(self.root):
        raise ValueError("duplicate_current_action_id")
    trains = [e for e in self.root if e.action.kind == "train"]
    if len(trains) != 5 or {e.action.training_type for e in trains} != set(range(5)):
        raise ValueError("current_joint_five_trainings_required")
    _bind_past_menus(hooks, self, request, now)
    self.ss = request.get("ss") or {}
    ready = self.ss.get("ready_count_lower_bound", 0)
    if type(ready) is not int or not 0 <= ready <= 15:
        raise ValueError("current_ready_lower_bound_unknown")
    self.held = None
    self.generated = None
    if self.ss.get("held_offer") is not None:
        self.held = hooks._parse_effect(self.ss["held_offer"], request)
        if self.held.action.kind != "ss" or self.ss.get("held_member_count") != 5 or ready < 5:
            raise ValueError("held_offer_not_current_full5")
    if self.ss.get("generated_offer_prior") is not None:
        packet = self.ss["generated_offer_prior"]
        if packet.get("estimated_not_current_offer") is not True:
            raise ValueError("generated_offer_must_be_explicit_past_prior")
        self.generated = hooks._parse_effect(packet, request, past=True)
        if self.generated.action.kind != "ss":
            raise ValueError("generated_offer_prior_kind")
    self.mei = request.get("mei") or {}
    self.outings = ()
    if self.mei.get("unlocked") is True:
        if self.mei.get("status") != "accepted" or not hooks._source_binding(self.mei.get("source"), request):
            raise ValueError("current_Mei_source_not_accepted")
        completed = self.mei.get("completed")
        if type(completed) is not int or not 0 <= completed <= 5:
            raise ValueError("Mei_completed_unknown")
        self.outings = tuple(hooks._parse_effect(x, request) for x in self.mei.get("next_stages", []))
        if any(
            e.action.kind != "mei_outing" or e.mei_stage != completed + i + 1 or e.mei_stage > 5
            for i, e in enumerate(self.outings)
        ):
            raise ValueError("Mei_stage_sequence_invalid")
    obligation = self.ss.get("deadline_obligation") or {}
    self.limit = obligation.get("max_deferrals") if obligation.get("enforced") is True else None
    self.debt_days = frozenset(obligation.get("scope_days", [])) if self.limit is not None else frozenset()
    if self.limit is not None and (self.limit not in (0, 1) or any(d not in self.days or hooks.CAL.is_overseas(d) for d in self.debt_days)):
        raise ValueError("explicit_stage_deadline_scope_invalid")
    deferred = obligation.get("already_deferred") if self.limit is not None else 0
    if type(deferred) is not int or deferred < 0:
        raise ValueError("deadline_debt_unknown_no_new_grace")
    self.initial = hooks.Node(self.valuation.state, cash, ready, self.held is not None, 0, deferred)
    _bind_terminal_contracts(hooks, self, request, now)
    self.entry_policy = None
    self.owned_menus = {}
    self._owned_menu_index = {}
    self.late_joint = False
    self.first_entry_adaptive = False
    self.reserve_policy = reserve_policy
    # An SS-deadline node without any priced SS effect may keep other actions when enabled.
    self.soft_ss_due = active_provider().planner_soft_ss_due(request)
    self.soft_due_relaxed = 0
    self.soft_rest_fallbacks = 0
    self.entry_choices = {}
    self.entry_finance_by_paid = {}
    self.post_paid_numeric_cache = {}
    self.post_paid_numeric_hits = 0
    self._choice_value_cache = {}
    self._parsed_rest = {}
    self.numeric_memo_enabled = request.get("late_numeric_memo", True) is not False
    self.entry_joint_stats = {"calls": 0, "cache_hits": 0, "Q_pairs": 0, "finance_checks": 0}
    self.entry_joint_examples = []
    self.first_entry_stats = {"calls": 0, "cache_hits": 0, "Q_pairs": 0, "unpriced_baskets": {}}
    self.first_entry_examples = []
    if request.get("entry_investment_policy") is not None:
        self.install_entry_policy(request["entry_investment_policy"])
    frontier = request.get("remaining_energy_frontier") or {}
    self.frontier_enabled = frontier.get("enabled") is True
    self.frontier_ops = 0
    self.frontier_tables = {}
    self.frontier_training_tables = {}
    self.frontier_rewards = {}
    if self.late_joint and not self.frontier_enabled:
        raise ValueError("late_joint_requires_original_H_continuation")
    if self.first_entry_adaptive and not self.frontier_enabled:
        raise ValueError("first_entry_adaptive_requires_original_H_continuation")
    if self.frontier_enabled:
        if frontier.get("grid_points") != 5:
            raise ValueError("remaining_energy_frontier_grid5_only")
        if any(not hooks.CAL.is_overseas(d) for d in self.days[3:]):
            raise ValueError("remaining_energy_frontier_requires_foreign_suffix")
        self.frontier_anchor = self.terminal_value(self.after_main(self.initial, self.days[0]), self.days[0])[1].physical
        self.frontier_anchor_utility = hooks.K.utility(self.frontier_anchor, self.valuation)
