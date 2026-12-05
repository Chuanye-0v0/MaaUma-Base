"""Summarize route, strategy, and procurement diagnostics for review."""


def _diagnostic_pick(hooks, value, *fields):
    """Keep short scalar explanations, never nested solver/input objects."""
    value=value if isinstance(value,dict) else {}
    result={}
    for field in fields:
        item=value.get(field)
        if field not in value or item is not None and type(item) not in (bool,int,float,str):continue
        item=hooks._clean(item)
        result[field]=item[:512] if isinstance(item,str) else item
    return result


def _diagnostic_stats(hooks, value):
    value=value if isinstance(value,dict) else {}
    return {key:hooks._clean(value[key]) for key in hooks.STATS if key in value
            and (value[key] is None or type(value[key]) in (int,float))}


def _diagnostic_route(hooks, value):
    result=[]
    for item in value[:16] if isinstance(value,list) else []:
        if not isinstance(item,str):continue
        item=hooks._clean(item)
        if isinstance(item,str):result.append(item[:80])
    return result


def _stateful_diagnostic(hooks, value):
    """Finite saved-model evidence, separate from actual game receipts.

    The solver has at most a two-step dynamic prefix. Three branch summaries
    and two before/after steps retain that explanation without exporting the
    full sampled layouts, recursive input packet, paths or source images.
    """
    if not isinstance(value,dict):return None
    result=hooks._diagnostic_pick(value,'status','reason','basis','prefix_steps','tail_steps',
        'tail_basis','future_value_before','future_value_after','evaluated_states',
        'layout_sample_cap','historical_layout_count','sampled_layout_count',
        'sample_status','stat_cap_status','current_transition_basis','sample_basis',
        'excluded_current_layouts','remaining_steps','max_stateful_steps',
        'before_basis_state_only','state_budget_scope','before_evaluated_states','after_evaluated_states')
    counts=value.get('historical_layout_counts')
    if isinstance(counts,list):
        result['historical_layout_counts']=[[item for item in row[:2]
            if type(item) is int and item>=0] for row in counts[:3] if isinstance(row,list)]
    if isinstance(value.get('after_current_action_stats'),dict):
        result['after_current_action_stats']=hooks._diagnostic_stats(value['after_current_action_stats'])
    for key in ('future_route_before','future_route_after'):
        if isinstance(value.get(key),list):result[key]=hooks._diagnostic_route(value[key])
    branches=value.get('branches')
    if isinstance(branches,list):
        result['branch_count']=len(branches)
        result['branches']=[]
        for branch in branches[:3]:
            if not isinstance(branch,dict):continue
            summary=hooks._diagnostic_pick(branch,'name','weight','future_value_before','future_value_after',
                'before_cycle_model_selected','after_cycle_model_selected',
                'before_proxy_value','before_cycle_value','after_proxy_value','after_cycle_value',
                'before_model_selection_basis','after_model_selection_basis',
                'before_original_charge_proxy_retained','after_original_charge_proxy_retained',
                'current_identified_charge_repriced','regeneration_in_representative_path','after_stateful_fallback')
            for key in ('future_route_before','future_route_after'):
                if isinstance(branch.get(key),list):summary[key]=hooks._diagnostic_route(branch[key])
            for key in ('stat_trace_before','stat_trace_after'):
                trace=branch.get(key)
                if not isinstance(trace,list):continue
                summary[key]=[]
                for step in trace[:2]:
                    if not isinstance(step,dict):continue
                    record=hooks._diagnostic_pick(step,'action','energy_after_action',
                        'scheduled_recovery_after','energy_after','immediate_value',
                        'held_skill_credit_status')
                    if isinstance(step.get('stats_after'),dict):
                        record['stats_after']=hooks._diagnostic_stats(step['stats_after'])
                    summary[key].append(record)
                if len(trace)>2:summary[key+'_truncated']=True
            result['branches'].append(summary)
        if len(branches)>3:result['branches_truncated']=True
    return result


def _close_training_diagnostic(hooks, value):
    if not isinstance(value,dict):return None
    return hooks._diagnostic_pick(value,'active','kind','steps','dedicated_recoveries','failure_rate',
        'first_recovery_index','productive_actions_before_recovery',
        'after_vitality_percent','usable_heal_percent','target_repair',
        'estimated_training_cost_percent','base_score','score_band_fraction','basis',
        'selected','previous_best','adjustment','training_group_score_ceiling',
        'game_gain_changed','energy_gain_recounted')


def _wisdom_reserve_diagnostic(hooks, value):
    if not isinstance(value,dict):return None
    result=hooks._diagnostic_pick(value,'active','status','known_gap','reference_gain','history_samples',
        'remaining_training_budget','needed_trainings','pressure','current_quality',
        'score','basis','reference_basis','needed_trainings_ceil','remaining_free_actions',
        'reference_can_fit_shared_budget','attribute_importance','effective_wisdom_gain',
        'numeric_preference_cap','alternative_ss_wisdom_repair','alternative_ss_status',
        'incremental_wisdom_repair','real_gains_changed','fixed_training_quota')
    turns=value.get('sample_turns')
    if isinstance(turns,list):
        result['sample_turns']=[turn for turn in turns[:12] if type(turn) is int and turn>0]
    return result


def _recovery_policy_diagnostic(hooks, value):
    if not isinstance(value,dict):return None
    result=hooks._diagnostic_pick(value,'active','mei_currently_available','preference',
        'reason','basis','no_local_action_reason','dedicated_recovery_cap')
    actions=value.get('excluded_recovery_actions')
    if isinstance(actions,list):
        result['excluded_recovery_actions']=[action for action in actions[:3]
            if action in {'rest.normal','outing.normal'}]
    return result


def _purchase_coupling_diagnostic(hooks, value):
    if not isinstance(value,dict):return None
    result=hooks._diagnostic_pick(value,'enabled','active','allowed','reason',
        'training_action_forced','purchase_deferral_only','future_route_tail_used_as_current_score',
        'cash_or_receipts_modified','facility_phase','facility_training','candidate_after_action_id',
        'projected_current_best_action_id','projected_current_best_score','facility_projected_current_score',
        'missing_action_id','score_basis','normal_post_purchase_observation_still_selects_actual_action')
    basket=value.get('global_basket')
    if isinstance(basket,list):result['global_basket']=[v[:80]for v in basket[:4]if isinstance(v,str)]
    compared=value.get('current_comparison')
    if isinstance(compared,list):result['current_comparison']=[
        hooks._diagnostic_pick(row,'action_id','score','priority_rank')for row in compared[:8]if isinstance(row,dict)]
    return result


def _focused_procurement_diagnostic(hooks, value):
    if not isinstance(value,dict) or value.get('schema_version')!='larc_procurement_focus.v1':return None
    result=hooks._diagnostic_pick(value,'schema_version','revision','through_ordinal','cash_current',
        'current_payment_only','future_income_can_pay_current_purchase','candidate_count','forecast_only','baseline_score')
    levels=value.get('levels_current')
    if isinstance(levels,list) and len(levels)==10 and all(type(x)is int and 0<=x<=3 for x in levels):
        result['levels_current']=list(levels)
    result['income_assumptions']=hooks._clean(value.get('income_assumptions'))
    timing_fields=('scenario_weight','income_branch','current_training_success','already_owned','purchase_ordinal',
        'met_reference_43','unacquired','missed_free_actions_after_43','continuation_feasible','halted_at','forecast_only')
    result['friendship_timing_before']=[hooks._diagnostic_pick(r,*timing_fields)
        for r in value.get('friendship_timing_before',[])[:12] if isinstance(r,dict)]
    funding_fields=('deadline_ordinal','required_remaining','cash_current','income_estimate_before_deadline',
        'shortfall_estimate','forecast_only')
    rows=[]
    for row in value.get('considered',[])[:32]:
        if not isinstance(row,dict):continue
        item=hooks._diagnostic_pick(row,'phase','after_action_id','training','considered','selected','rejected',
            'rejection_reason','value_improved','score','current_score_after','future_utility_difference',
            'funding_risk_difference','imminent_preparation_required')
        item['purchase_phases']=[p[:80]for p in row.get('purchase_phases',[])[:4]if isinstance(p,str)]
        item['current_payment']=hooks._clean(row.get('current_payment'))
        targets=row.get('level_targets_after')
        if isinstance(targets,list)and len(targets)==10 and all(type(x)is int and 0<=x<=3 for x in targets):
            item['level_targets_after']=list(targets)
            item['level_targets_after_basis']='plan_only_not_consumption_receipt'
        item['conditional_current_action_income']=hooks._clean(row.get('conditional_current_action_income'))
        item['budget']=hooks._diagnostic_pick(row.get('budget'),'deadline_total','affordable_at_deadline',
            'protected_goal_blocked','unfunded_estimate','penalty')
        comparison=row.get('permanent_goal_comparison')or{}
        item['permanent_goal_comparison']={**hooks._diagnostic_pick(comparison,'mode'),
            'before':hooks._diagnostic_pick(comparison.get('before'),*funding_fields),
            'after':hooks._diagnostic_pick(comparison.get('after'),*funding_fields)}
        item['friendship_timing_after']=[hooks._diagnostic_pick(r,*timing_fields)
            for r in row.get('friendship_timing_after',[])[:12]if isinstance(r,dict)]
        item['training_windows']=hooks._clean(row.get('training_windows'))
        coupling=hooks._purchase_coupling_diagnostic(row.get('current_training_purchase_coupling'))
        if coupling is not None:item['current_training_purchase_coupling']=coupling
        rows.append(item)
    result['considered']=rows;result['exported_candidate_count']=len(rows)
    result['omitted_candidate_count']=max(0,int(value.get('candidate_count',len(rows)))-len(rows))
    return result


def _ss_cycle_diagnostic(hooks, value):
    if not isinstance(value,dict):return None
    result=hooks._diagnostic_pick(value,'status','schema_version','mode','reason','identified_members',
        'future_SS_numeric_policy_estimate','future_SS_win_probability','future_SS_recovery_points',
        'future_SS_max_increase','max_generated_groups_in_route','third_or_later_cycles_not_modelled',
        'conditional_on_sampled_layout_and_training_success','ordinary_observed_sample_not_known_next_offer',
        'confirmed_future_full_members','conditional_scenario_credit','unknown_no_regeneration_weight',
        'replaces_future_charge_scalar','replaces_battery_release_credit','replaces_battery_release_fraction',
        'representative_path_not_committed_plan','no_extra_main_action_budget',
        'known_current_inventory_is_lower_bound','empirical_lag_does_not_replace_identified_cells',
        'unknown_scenario_preserves_identified_member_floor','future_SS_valuation_discount',
        'configured_release_fraction','release_overlap_basis')
    if isinstance(value.get('held_members'),list):
        result['held_members']=hooks._clean(value['held_members'][:5])
    result['observed_training_lags']=[hooks._diagnostic_pick(r,'training_actions','relative_empirical_weight')
        for r in value.get('observed_training_lags',[])[:12]if isinstance(r,dict)]
    result['scenario_branches']=[{**hooks._diagnostic_pick(r,'name','weight','future_value_before','future_value_after',
        'before_cycle_model_selected','after_cycle_model_selected',
        'before_proxy_value','before_cycle_value','after_proxy_value','after_cycle_value',
        'before_model_selection_basis','after_model_selection_basis',
        'before_original_charge_proxy_retained','after_original_charge_proxy_retained',
        'current_identified_charge_repriced','regeneration_in_representative_path'),
        'future_route_before':hooks._clean(r.get('future_route_before',[])[:12]),
        'future_route_after':hooks._clean(r.get('future_route_after',[])[:12])}
        for r in value.get('scenario_branches',[])[:12]if isinstance(r,dict)]
    return result


def _departure18_diagnostic(hooks, value):
    """Planning values stay in diagnostics, never in observed five-stat fields."""
    if not isinstance(value,dict):return None
    return hooks._clean(value)


def _strategy_identity(goal):
    from math import isfinite
    from types import SimpleNamespace
    from core.auto_trainer.larc_strategy_versions import (
        strategy_revision, policy_version_for_revision, preset_for_revision,
        behavior_base_revision,
    )
    try:
        frozen=SimpleNamespace(**goal)
        revision=strategy_revision(frozen)
        if revision is None:return None
        identity={'revision':revision,'strategy_preset':preset_for_revision(revision),
                  'policy_version':policy_version_for_revision(revision),
                  'behavior_base_revision':behavior_base_revision(frozen)}
    except (ValueError,TypeError):
        return None
    try:
        from core.auto_trainer.larc_strategy_params import params_for_goal
        params = params_for_goal(frozen)
        fallback = params.v292_preniel_fallback_only
        scale = params.v292_first_camp_entry_band_scale
        cliff_guard = params.v292_low_vit_cliff_guard
        if type(fallback) is bool and type(scale) in (int, float) and isfinite(scale):
            identity.update(v292_preniel_fallback_only=fallback, v292_first_camp_entry_band_scale=scale)
            if cliff_guard is True:
                identity['v292_low_vit_cliff_guard'] = True
    except Exception:
        # Optional providers and overrides from old goals may be unavailable.
        # The revision metadata above is still valid for the saved goal.
        pass
    return identity


def _joint192_low_diagnostic(hooks, value):
    """Only quote counters, elapsed time and outcome; never solver rows/state."""
    if not isinstance(value,dict):return None
    result=hooks._diagnostic_pick(value,'applied','whole_quote_fallback','forecast_not_execution_or_payment')
    for field in ('applied','whole_quote_fallback','forecast_not_execution_or_payment'):
        result.setdefault(field,None)
    budget=value.get('budget')
    budget=budget if isinstance(budget,dict) else {}
    result['budget']={field:hooks._clean(budget[field])
        for field in ('states','edges','tail_calls','seconds')
        if type(budget.get(field)) in (int,float)}
    limits=budget.get('limits')
    if (isinstance(limits,(list,tuple)) and len(limits)==3
            and all(type(item)is int or type(item)is float and hooks.math.isfinite(item) for item in limits)):
        result['budget']['limits']=[hooks._clean(item) for item in limits]
    rows=value.get('rows')
    result['row_count']=len(rows) if isinstance(rows,list) else None
    return result


def _career_joint_diagnostic(hooks, value):
    """Bounded quote explanation, not a full future route or payment record."""
    if not isinstance(value,dict):return None
    result=hooks._diagnostic_pick(value,'applied','whole_quote_fallback','future_fixed_reference_approximation','execution_authorized')
    result['is_execution_or_payment_receipt']=False
    if isinstance(value.get('power_deferral'),dict):
        result['power_deferral']=hooks._diagnostic_pick(value['power_deferral'],'slot','cost','due_ordinal',
            'deferred_through_niel','forecast_only')
    reference=value.get('continuation_reference')
    if isinstance(reference,dict):
        result['continuation_reference']=hooks._diagnostic_pick(reference,'action_id','failure_rate','basis',
            'forecast_only','candidate_income_or_solvency_proof')
        result['continuation_reference']['income']=hooks._diagnostic_pick(reference.get('income'),
            'amount','basis','observed','source_kind','not_current_cash','conditional_amount')
    reserve=value.get('first_arc_reserve')
    if isinstance(reserve,dict):
        result['first_arc_reserve']=hooks._clean(reserve)
    budget=value.get('budget')
    if isinstance(budget,dict):
        result['budget']={k:hooks._clean(budget[k])for k in ('states','edges','seconds')
            if type(budget.get(k))in(int,float)and hooks.math.isfinite(budget[k])}
        limits=budget.get('limits')
        if (isinstance(limits,(tuple,list))and len(limits)==3
                and all(type(n)in(int,float)and hooks.math.isfinite(n)for n in limits)):
            result['budget']['limits']=list(limits)
    def current(row):
        if not isinstance(row,dict):return None
        out=hooks._diagnostic_pick(row,'offer_id','action_id','phase','cost','score','direct_score','future_value',
                             'current_risk','current_energy_and_risk_retained_once',
                             'future_reference_value','current_preparation_gap','reference_preparation_gap',
                             'additional_preparation_penalty')
        phases=row.get('phases')
        if isinstance(phases,list):out['phases']=[hooks._clean(n)for n in phases[:4]if isinstance(n,str)]
        out['current_income']=hooks._diagnostic_pick(row.get('current_income'),'amount','basis','observed',
                                             'source_kind','not_current_cash','conditional_amount')
        out['current_gate']=hooks._diagnostic_pick(row.get('current_gate'),'allowed','required_before_next_action',
                                           'known_current_income_credit','future_income_funds_current_purchase')
        return out
    selected=current(value.get('selected'))
    if selected is not None:result['selected']=selected
    ranking=value.get('ranking')
    if isinstance(ranking,list):
        result['ranking_count']=len(ranking)
        result['shown_candidates']=[current(row)for row in ranking[:6]if isinstance(row,dict)]
        result['shown_candidates_limit']=6
    intent=value.get('main_intent')
    if isinstance(intent,dict):result['main_intent']=hooks._diagnostic_pick(intent,'status','action_id','phase','cost',
        'score','calendar','selection_reason','execution_authorized','payment_claimed')
    return result
