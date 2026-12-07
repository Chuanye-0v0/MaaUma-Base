"""Summarize training, scoring, SS, and AI decisions."""


def _segment_summary(hooks, value):
    result=hooks._pick(value,'policy_version','policy_branch','status','stop_reason','error','elapsed_seconds',
        'actions_completed_this_run','consumed_turns_this_run','fixed_races_consumed_this_run',
        'race_reports','adaptation_reports','control_timing','route_reports')
    if value.get('policy_version') not in {'larc_unified_v1_7_preview','larc_unified_v1_7_1_preview','larc_unified_v1_7_2_preview','larc_unified_v1_7_3_preview','larc_unified_v1_7_4_preview','larc_unified_v1_7_4_1_preview','larc_unified_v1_7_5_preview','larc_unified_v1_7_15_preview','larc_unified_v1_7_16_1_preview','larc_unified_v1_7_26_3_preview','larc_unified_v1_8_preview','larc_unified_v1_8_1_preview','larc_unified_v1_8_2_preview','larc_unified_v1_8_3_preview','larc_unified_v1_8_4_preview','larc_unified_v1_8_5_preview','larc_unified_v1_8_5_1_preview','larc_unified_v1_9_preview','larc_unified_v1_9_2_preview','larc_unified_v1_9_2_1_preview','larc_unified_v1_9_3_preview','larc_unified_v1_9_4_preview','larc_unified_v1_9_5_preview','larc_unified_v1_9_6_preview','larc_unified_v1_9_7_preview','larc_unified_v1_9_8_preview','larc_unified_v1_9_9_preview','larc_unified_v1_9_10_preview', 'larc_unified_v1_9_11_preview', 'larc_unified_v1_9_12_preview', 'larc_unified_v2_0_preview', 'larc_unified_v2_1_preview', 'larc_unified_v2_2_preview', 'larc_unified_v2_3_preview', 'larc_unified_v2_4_preview'}:
        return result
    if isinstance(value.get('strategy181'),dict):result['strategy181']=hooks._clean(value['strategy181'])
    if isinstance(value.get('strategy182'),dict):result['strategy182']=hooks._clean(value['strategy182'])
    departure=hooks._departure18_diagnostic(value.get('departure18'))
    if departure is not None:result['departure18']=departure
    rows=value.get('growth_adaptations')
    if not isinstance(rows,list) or not rows:return result
    diagnostics=[]
    for row in rows[-80:]:
        if not isinstance(row,dict):continue
        rec=row.get('recommendation') or {}
        rec=rec if isinstance(rec,dict) else {}
        item=hooks._diagnostic_pick(row,'turn_index','ok','reason','upgraded','visited','requires_recollection')
        if isinstance(rec.get('tail263'),dict):item['tail263']=hooks._clean(rec['tail263'])
        if isinstance(rec.get('strategy182'),dict):item['strategy182']=hooks._clean(rec['strategy182'])
        departure=hooks._departure18_diagnostic(rec.get('departure18'))
        if departure is not None:item['departure18']=departure
        if value.get('policy_version') == 'larc_unified_v1_9_2_1_preview':
            joint=hooks._joint192_low_diagnostic(rec.get('joint192_low'))
            if joint is not None:item['joint192_low']=joint
        if value.get('policy_version') in {'larc_unified_v1_9_3_preview','larc_unified_v1_9_4_preview','larc_unified_v1_9_5_preview','larc_unified_v1_9_6_preview','larc_unified_v1_9_7_preview','larc_unified_v1_9_8_preview','larc_unified_v1_9_9_preview','larc_unified_v1_9_10_preview', 'larc_unified_v1_9_11_preview', 'larc_unified_v1_9_12_preview', 'larc_unified_v2_0_preview', 'larc_unified_v2_1_preview', 'larc_unified_v2_2_preview', 'larc_unified_v2_3_preview', 'larc_unified_v2_4_preview'}:
            joint=hooks._career_joint_diagnostic(rec.get('career_joint'))
            if joint is not None:item['career_joint']=joint
        item['selection']=hooks._diagnostic_pick(rec,'phase','cost','points_after_purchase',
            'reason','language_debuff_deferred','policy_kind')
        if value.get('policy_version') in {'larc_unified_v1_7_16_1_preview','larc_unified_v1_8_preview','larc_unified_v1_8_1_preview','larc_unified_v1_8_2_preview','larc_unified_v1_8_3_preview','larc_unified_v1_8_4_preview','larc_unified_v1_8_5_preview','larc_unified_v1_8_5_1_preview','larc_unified_v1_9_preview','larc_unified_v1_9_2_preview','larc_unified_v1_9_2_1_preview','larc_unified_v1_9_3_preview','larc_unified_v1_9_4_preview','larc_unified_v1_9_5_preview','larc_unified_v1_9_6_preview','larc_unified_v1_9_7_preview','larc_unified_v1_9_8_preview','larc_unified_v1_9_9_preview','larc_unified_v1_9_10_preview', 'larc_unified_v1_9_11_preview', 'larc_unified_v1_9_12_preview', 'larc_unified_v2_0_preview', 'larc_unified_v2_1_preview', 'larc_unified_v2_2_preview', 'larc_unified_v2_3_preview', 'larc_unified_v2_4_preview'}:
            coupling=hooks._purchase_coupling_diagnostic(rec.get('current_training_purchase_coupling'))
            if coupling is not None:item['current_training_purchase_coupling']=coupling
        if value.get('policy_version') in {'larc_unified_v1_7_1_preview','larc_unified_v1_7_2_preview','larc_unified_v1_7_3_preview','larc_unified_v1_7_4_preview','larc_unified_v1_7_4_1_preview','larc_unified_v1_7_5_preview','larc_unified_v1_7_15_preview','larc_unified_v1_7_16_1_preview','larc_unified_v1_7_26_3_preview','larc_unified_v1_8_preview','larc_unified_v1_8_1_preview','larc_unified_v1_8_2_preview','larc_unified_v1_8_3_preview','larc_unified_v1_8_4_preview','larc_unified_v1_8_5_preview','larc_unified_v1_8_5_1_preview','larc_unified_v1_9_preview','larc_unified_v1_9_2_preview','larc_unified_v1_9_2_1_preview','larc_unified_v1_9_3_preview','larc_unified_v1_9_4_preview','larc_unified_v1_9_5_preview','larc_unified_v1_9_6_preview','larc_unified_v1_9_7_preview','larc_unified_v1_9_8_preview','larc_unified_v1_9_9_preview','larc_unified_v1_9_10_preview', 'larc_unified_v1_9_11_preview', 'larc_unified_v1_9_12_preview', 'larc_unified_v2_0_preview', 'larc_unified_v2_1_preview', 'larc_unified_v2_2_preview', 'larc_unified_v2_3_preview', 'larc_unified_v2_4_preview'}:
            focused=hooks._focused_procurement_diagnostic(rec.get('procurement_trace'))
            if focused is not None:item['procurement_trace']=focused
        phases=rec.get('purchase_phases')
        if isinstance(phases,list):item['selection']['purchase_phases']=[
            phase[:80] for phase in phases[:4] if isinstance(phase,str)]
        grid=row.get('grid') or {}
        if isinstance(grid,dict):
            item['observed_grid']=hooks._diagnostic_pick(grid,'points','pending_cost')
            levels=grid.get('levels')
            if value.get('policy_version') in {'larc_unified_v1_7_1_preview','larc_unified_v1_7_2_preview','larc_unified_v1_7_3_preview','larc_unified_v1_7_4_preview','larc_unified_v1_7_4_1_preview','larc_unified_v1_7_5_preview','larc_unified_v1_7_15_preview','larc_unified_v1_7_16_1_preview','larc_unified_v1_7_26_3_preview','larc_unified_v1_8_preview','larc_unified_v1_8_1_preview','larc_unified_v1_8_2_preview','larc_unified_v1_8_3_preview','larc_unified_v1_8_4_preview','larc_unified_v1_8_5_preview','larc_unified_v1_8_5_1_preview','larc_unified_v1_9_preview','larc_unified_v1_9_2_preview','larc_unified_v1_9_2_1_preview','larc_unified_v1_9_3_preview','larc_unified_v1_9_4_preview','larc_unified_v1_9_5_preview','larc_unified_v1_9_6_preview','larc_unified_v1_9_7_preview','larc_unified_v1_9_8_preview','larc_unified_v1_9_9_preview','larc_unified_v1_9_10_preview', 'larc_unified_v1_9_11_preview', 'larc_unified_v1_9_12_preview', 'larc_unified_v2_0_preview', 'larc_unified_v2_1_preview', 'larc_unified_v2_2_preview', 'larc_unified_v2_3_preview', 'larc_unified_v2_4_preview'} and isinstance(levels,list) and len(levels)==10:
                if all(type(x)is int and 0<=x<=3 for x in levels):item['observed_grid']['levels']=list(levels)
        plan=rec.get('purchase_plan') or {}
        if isinstance(plan,dict):
            funding=plan.get('stage_funding') or {}
            item['stage_funding']=hooks._diagnostic_pick(funding,'deadline_ordinal','required_remaining',
                'cash_current','income_estimate_before_deadline','shortfall_estimate','forecast_only')
            goals=plan.get('goals') or {}
            friendship=goals.get('friendship') if isinstance(goals,dict) else None
            item['friendship_goal']=hooks._diagnostic_pick(friendship,'target_level','status',
                'preferred_ordinal','deadline_ordinal','selection_priority')
        diagnostics.append(item)
    result['purchase_decisions']=diagnostics
    if len(rows)>80:result['purchase_decisions_truncated']=True
    return result


def _score(hooks, value):
    result=hooks._pick(value,'action_id','action','training_type','target','score','phase','policy_version',
        'weights','components','features','rejected','source_confidence','failure_rate',
        'failure_rate_limit','unknown_fields','risk_flags','score_basis','training_equivalent_gains','gain_basis','decision_preferences','gain_evidence','score_tuning','score_workflow')
    if value.get('score_basis') in {'year1_b197_unified','year1_b198_combo'}:
        result.update(hooks._pick(value,'parent_score','b197_components','b197_sources'))
    if type(value.get('baseline161_score'))in(int,float)and hooks.math.isfinite(value['baseline161_score']):
        result['baseline161_score']=hooks._clean(value['baseline161_score'])
    old_components=value.get('baseline161_components')
    if isinstance(old_components,dict):
        result['baseline161_components']=hooks._clean({str(k)[:80]:v for k,v in list(old_components.items())[:64]
            if type(v)in(int,float)and hooks.math.isfinite(v)})
    result['participants_progress']=[hooks._pick(p,'slot','role','member_id','effective_bond','training_hint_bond',
        'hint_bond_fill_ratio_estimate','net_charge','newly_full','current_reward')
        for p in (value.get('evidence') or {}).get('participants',[]) if isinstance(p,dict)]
    if isinstance((value.get('planning')or{}).get('tail263'),dict):
        result.setdefault('planning',{})['tail263']=hooks._clean(value['planning']['tail263'])
    plan=value.get('planning') or {}
    result['planning']=hooks._pick(plan,'held_ss_recovery_percent','held_ss_available','unready_ss_reward','scheduled_recovery_percent',
        'planning_capacity','capacity_bounds','pre_expedition_weight','training_vitality_points',
        'training_vitality_percent','training_vitality_basis','ready_after_base_charge',
        'mei_charge','friend_startup_value','mei_initial_contact','recovery_timing','ss_redemption','reward_preparation_delay',
        'opening_preparation_preference','healing_charge_tie_preference','preferred_heads')
    if isinstance(plan.get('year1_b197'),dict):
        result['planning']['year1_b197']=hooks._clean(plan['year1_b197'])
    if isinstance(plan.get('tail263'),dict):result['planning']['tail263']=hooks._clean(plan['tail263'])
    if isinstance(plan.get('strategy181'),dict):result['planning']['strategy181']=hooks._clean(plan['strategy181'])
    if isinstance(plan.get('strategy182'),dict):result['planning']['strategy182']=hooks._clean(plan['strategy182'])
    departure=hooks._departure18_diagnostic(plan.get('departure18') or value.get('departure18'))
    if departure is not None:result['planning']['departure18']=departure
    if isinstance(plan.get('current_charge_overlap'),dict):
        result['planning']['current_charge_overlap']=hooks._clean(plan['current_charge_overlap'])
    if isinstance(plan.get('boundary_readiness'),dict):
        result['planning']['boundary_readiness']=hooks._clean(plan['boundary_readiness'])
    result['planning']['energy_horizon']=hooks._pick(plan.get('energy_horizon'),'active','score','kind','steps','unready_ss_reward',
        'continuation_value_delta','future_value_before','future_value_after','after_vitality_percent',
        'future_route_before','future_route_after','estimated_training_cost_percent','training_cost_basis',
        'future_training_value','future_wisdom_value_credit','terminal_energy_weight','terminal_weight',
        'future_numeric_training_value','rest_scenarios','basis','opening_charge_unlock',
        'opening_charge_future_credits','opening_charge_wisdom_credits',
        'held_inventory_timing_mix','historical_source_turns','future_numeric_reference_basis',
        'future_risk_basis','already_counted_recovery_value','planning_capacity','after_energy_points')
    energy=plan.get('energy_horizon') or {}
    cycle=hooks._ss_cycle_diagnostic(energy.get('ss_resource_cycle')) if isinstance(energy,dict) else None
    if cycle is not None:result['planning']['energy_horizon']['ss_resource_cycle']=cycle
    attribution=(energy.get('expedition_forecast')or{}).get('expectation_growth_attribution') if isinstance(energy,dict) else None
    if isinstance(attribution,dict):
        result['planning']['energy_horizon']['expectation_growth_attribution']=hooks._clean(attribution)
    stateful=hooks._stateful_diagnostic(energy.get('stateful_prefix')) if isinstance(energy,dict) else None
    if stateful is not None:result['planning']['energy_horizon']['stateful_prefix']=stateful
    close=hooks._close_training_diagnostic(plan.get('close_training_balance'))
    if close is not None:result['planning']['close_training_balance']=close
    reserve=hooks._wisdom_reserve_diagnostic(plan.get('wisdom_reserve'))
    if reserve is not None:result['planning']['wisdom_reserve']=reserve
    recovery_policy=hooks._recovery_policy_diagnostic(plan.get('recovery_policy'))
    if recovery_policy is not None:result['planning']['recovery_policy']=recovery_policy
    if (value.get('policy_version') == 'larc_unified_v1_9_preview'
            and isinstance(plan.get('energy_sequence'), dict)):
        result['planning']['energy_sequence'] = hooks._clean(plan['energy_sequence'])
    result['attribute_plan']=hooks._pick(value.get('attribute_plan'),'attributes','estimated_training_budget',
        'stage_pressure_weight','future_income_credit','utility','input_unknown')
    return result


def _ss_review(hooks, value, snapshot):
    """Keep SS's own comparison inputs, rather than an earlier capture state."""
    result=hooks._pick(value,'selected','reason','kind','ready_count','score','components','unknown_fields',
        'policy_version','local_action','local_target','training_score','selection_basis','recovery','supporter_goal',
        'partial_group_policy','deadline_resolution','decision_preferences','score_tuning','score_workflow','ss_deadline','ss_phase')
    if (value.get('policy_version') in {'larc_unified_v1_9_7_preview','larc_unified_v1_9_8_preview','larc_unified_v1_9_9_preview','larc_unified_v1_9_10_preview', 'larc_unified_v1_9_11_preview', 'larc_unified_v1_9_12_preview', 'larc_unified_v2_0_preview', 'larc_unified_v2_1_preview', 'larc_unified_v2_2_preview', 'larc_unified_v2_3_preview', 'larc_unified_v2_4_preview'}
            and isinstance(value.get('year1_b197'),dict)):
        result['year1_b197']=hooks._pick(value['year1_b197'],'action_id','reason','values','evidence',
            'ss','state_sources','projection_unknown','legacy_score_tuning_workflow',
            'effective_revision','score_basis','combo198')
    if (value.get('policy_version') in {'larc_unified_v1_8_5_1_preview','larc_unified_v1_9_preview','larc_unified_v1_9_2_preview','larc_unified_v1_9_2_1_preview','larc_unified_v1_9_3_preview','larc_unified_v1_9_4_preview','larc_unified_v1_9_5_preview','larc_unified_v1_9_6_preview','larc_unified_v1_9_7_preview','larc_unified_v1_9_8_preview','larc_unified_v1_9_9_preview','larc_unified_v1_9_10_preview', 'larc_unified_v1_9_11_preview', 'larc_unified_v1_9_12_preview', 'larc_unified_v2_0_preview', 'larc_unified_v2_1_preview', 'larc_unified_v2_2_preview', 'larc_unified_v2_3_preview', 'larc_unified_v2_4_preview'}
            and isinstance(value.get('matched_stock'), dict)):
        result['matched_stock'] = hooks._clean(value['matched_stock'])
    if (value.get('policy_version') == 'larc_unified_v1_9_preview'
            and isinstance(value.get('energy_sequence'), dict)):
        result['energy_sequence'] = hooks._clean(value['energy_sequence'])
    plan=value.get('planning') or {}
    plan=plan if isinstance(plan,dict) else {}
    result['planning']=hooks._pick(plan,'reward_cycle','charming',
        'visible_full_group_wait','battery_release','fan_route','adaptation_resource',
        'expectation_training_progress','support_bond','phase_comparison','ss_victory','ss_phase')
    if isinstance(plan.get('boundary_readiness'),dict):
        result['planning']['boundary_readiness']=hooks._clean(plan['boundary_readiness'])
    if isinstance(plan.get('strategy181'),dict):result['planning']['strategy181']=hooks._clean(plan['strategy181'])
    if isinstance(plan.get('strategy182'),dict):result['planning']['strategy182']=hooks._clean(plan['strategy182'])
    departure=hooks._departure18_diagnostic(plan.get('departure18') or value.get('departure18'))
    if departure is not None:result['planning']['departure18']=departure
    if 'energy_horizon' in plan:
        energy=plan['energy_horizon']
        stateful=hooks._stateful_diagnostic(energy.get('stateful_prefix')) if isinstance(energy,dict) else None
        if stateful is not None:energy={**energy,'stateful_prefix':stateful}
        if isinstance(energy,dict) and 'ss_resource_cycle' in energy:
            energy={**energy,'ss_resource_cycle':hooks._ss_cycle_diagnostic(energy['ss_resource_cycle'])}
        result['planning']['energy_horizon']=hooks._clean(energy)
    actual=snapshot.get('state') or {}
    result['state_before']=hooks._state(actual) if actual else None
    result['state_basis']='ss_comparison_snapshot' if actual else 'unavailable'
    preview=snapshot.get('preview') or {}
    result['preview']={**hooks._pick(preview,'status','kind','kind_basis','ready_count','stats_gain',
        'supporter_points_if_all_win','rewards','unknown_fields','win_policy'),
        'participants_status':(preview.get('participants_observation') or {}).get('status'),
        'current_frame':(preview.get('participants_observation') or {}).get('current_frame'),
        'win_rates':(preview.get('participants_observation') or {}).get('win_rates'),
        'win_rates_status':(preview.get('participants_observation') or {}).get('win_rates_status'),
        'participants':[hooks._participant(p) for p in (preview.get('participants_observation') or {}).get('participants',[])
                        if isinstance(p,dict)]} if preview else None
    result['training_candidates']=[hooks._score(s) for s in value.get('training_candidates',[]) if isinstance(s,dict)]
    return result


def _training(hooks, value, *, current_stats=None):
    larc=(value.get('scenario_mechanics') or {}).get('larc') or {}
    observed=larc.get('training_participants') or {}
    from core.auto_trainer.state import TrainingCandidate
    from core.auto_trainer.larc_candidate_quality import row_diagnostics
    diagnostic=(row_diagnostics(TrainingCandidate.from_dict(value), current_stats=current_stats)
        if value.get('training_type') in hooks.TABS else {'failure_rate_ocr':None,'gain_rows':[]})
    return {**hooks._pick(value.get('raw_data'),'visible_portrait_count','effective_support_count',
                    'non_support_npc_count','unresolved_portrait_count','unknown_fields'),
        **hooks._pick(value,'training_type','stats_gain','base_gain','bonus_gain','total_gain',
                    'failure_rate','support_count','visible_portrait_count','effective_support_count',
                    'non_support_npc_count','unresolved_portrait_count','friendship','hint_count',
                    'vitality_delta','confidence','unknown_fields'),
        'participants_status':observed.get('status','unknown'),
        'participants':[hooks._participant(p) for p in observed.get('participants',[]) if isinstance(p,dict)],
        'failure_rate_ocr':hooks._clean(diagnostic['failure_rate_ocr']),
        'gain_row_diagnostics':hooks._clean(diagnostic['gain_rows']),
        'numeric_evidence':hooks._pick(diagnostic,'usable','reasons','verified_gains','unverified_used_attributes',
            'primary_gain','primary_gain_occlusion','failure_rate_verified','basis'),
        'vitality_preview':hooks._pick(larc.get('vitality_preview'),'status','reason','delta_percent','before_percent','after_percent'),
        'training_effects':hooks._pick(larc.get('training_effects'),'status','certainty','vitality_delta','vitality_cost_reduction')}


def _ai_review(hooks, run):
    settings=hooks._read_run(run/'session/ai_decision.json',run)
    if settings.get('run_id')!=run.name:return None
    rows=[];path=run/'session/ai_decisions.jsonl'
    if hooks._owned_file(path,run) and path.is_file():
        try:
            with path.open(encoding='utf8') as stream:
                while True:
                    line=stream.readline(1024*1024+1)
                    if not line:break
                    if len(line)>1024*1024:break
                    try:record=hooks.json.loads(line)
                    except ValueError:continue
                    if not isinstance(record,dict):continue
                    request=record.get('request') or {};result=record.get('result') or {}
                    if not isinstance(request,dict) or not isinstance(result,dict):continue
                    if request.get('run_id')!=run.name:continue
                    context=request.get('context') or {}
                    if not isinstance(context,dict):continue
                    rows.append({'node':record.get('node'),
                        'turn':context.get('turn',(context.get('state') or {}).get('turn')),
                        **hooks._pick(result,'decision_id','action_id','reason','status','trigger_reasons',
                            'cached','elapsed_seconds','provider_error_code')})
                    if len(rows)>256:rows.pop(0)
        except (OSError, ValueError, TypeError):
            hooks._logger.debug("Returning the decision summaries read before the journal error", exc_info=True)
    return {'settings':hooks._pick(settings.get('options'),'mode','timeout_seconds','close_score_gap','fallback'),
        'decisions':rows,'scope':'decision summaries only; no request bodies, provider configuration or credentials'}


def _information_review(hooks, value):
    value=value if isinstance(value,dict) else {}
    return {**hooks._pick(value,'status','reason','returned_to_training','turn_consumed',
                    'turn_consuming_action_executed','same_training_hud','return_readiness','timings','navigation_recoveries'),
            'entry_precheck':hooks._pick(value.get('entry_precheck'),'accepted','reason','selected_tab'),
            'return_precheck':hooks._pick(value.get('return_precheck'),'accepted','reason','selected_tab'),
            'steps':[{**hooks._pick(s,'input_performed','input_error','reobserved','text_source','timings'),
                      'decision':hooks._pick(s.get('decision'),'action','reason'),
                      'safety_verdict':hooks._pick(s.get('safety_verdict'),'allowed','reason')}
                     for s in value.get('steps',[]) if isinstance(s,dict)],
            'observations':[{**hooks._pick(o.get('result'),'status','reason','errors'),**hooks._pick(o,'text_source','timings')}
                            for o in value.get('observations',[]) if isinstance(o,dict)]}


def _local_reference(value, run):
    """Rebind old absolute references after moving a portable folder."""
    parts=str(value).replace('\\','/').split('/')
    if run.name not in parts:return None
    tail=parts[parts.index(run.name)+1:]
    candidate=run.joinpath(*tail).resolve()
    return candidate if candidate.is_relative_to(run) else None
