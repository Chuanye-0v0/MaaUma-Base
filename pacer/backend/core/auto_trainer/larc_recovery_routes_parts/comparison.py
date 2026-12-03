"""Evaluate the same resource and layout cases before and after the current action."""

def compare_cases(solve, energy_key, horizon, resources, cases, *, before, after, scheduled,
                  consumed_outing, consumed_held_ss, consumed_training_type, cycle, cycle_info, followup):
    initial = 1 if consumed_outing else 0
    branches = []
    cycle_before_states=[model.initial if model is not None else ()for model in resources.cycle_models]
    cycle_after_states=[(model.consume_held(model.initial) if consumed_held_ss else
        model.after_current(model.initial,consumed_training_type)) if model is not None else ()for model in resources.cycle_models]
    if cycle_info is not None:
        represented_net=represented_full=0;represented_members=[]
        if cycle is not None and (not cycle.empirical_lags or followup) and consumed_training_type is not None and not consumed_held_ss:
            updated=cycle.after_current(cycle.initial,consumed_training_type)
            represented_net=sum(b-a for a,b in zip(cycle.initial,updated))
            represented_full=sum(a<3 and b==3 for a,b in zip(cycle.initial,updated))
            represented_members=[{'member_id':mid,'before':a,'after':b,'net_cells':b-a,'newly_full':a<3 and b==3}
                for mid,a,b in zip(cycle.ids,cycle.initial,updated)if b>a]
        cycle_info={**cycle_info,'current_training_charge_coverage':{
            'training_type':consumed_training_type,'identified_net_cells':represented_net,'identified_newly_full_members':represented_full,
            'members':represented_members,
            'fraction':1. if represented_net else 0.,
            'basis':'same current stable IDs and accepted net preview only; empirical release-lag does not cover current held training'}}
    for index, case in enumerate(cases):
        before_value, before_route = solve(horizon.steps, energy_key(before + scheduled), True, 0, resources.held_available, index,
            cycle_cells=cycle_before_states[index])
        ss_after = resources.held_available and not consumed_held_ss
        after_value, after_route = solve(horizon.steps, energy_key(after + scheduled, ss_after), True, initial, ss_after, index,
            resources.held_numeric_value_after is not None,cycle_after_states[index])
        used='regenerated_ss_conditional' in before_route or 'regenerated_ss_conditional' in after_route
        selection={}
        if followup and resources.cycle_models[index] is not None:
            from core.auto_trainer.larc_ss_resource_cycle import select_cycle_side
            explicit_before=(before_value,before_route);explicit_after=(after_value,after_route)
            proxy_before=solve(horizon.steps,energy_key(before+scheduled),True,0,resources.held_available,index,resource_enabled=False)
            proxy_after=solve(horizon.steps,energy_key(after+scheduled,ss_after),True,initial,ss_after,index,
                resources.held_numeric_value_after is not None,resource_enabled=False)
            (before_value,before_route),before_selected=select_cycle_side(proxy_before,explicit_before)
            (after_value,after_route),after_selected=select_cycle_side(proxy_after,explicit_after)
            used=before_selected or after_selected
            selection={'before_cycle_model_selected':before_selected,'after_cycle_model_selected':after_selected,
                'before_proxy_value':proxy_before[0],'before_cycle_value':explicit_before[0],
                'after_proxy_value':proxy_after[0],'after_cycle_value':explicit_after[0],
                'before_model_selection_basis':'unchanged state-only max(proxy,resource), ties keep proxy',
                'after_model_selection_basis':'same non-additive max on this conditional after state',
                'before_original_charge_proxy_retained':not before_selected,
                'after_original_charge_proxy_retained':not after_selected,
                'regeneration_in_representative_path':'regenerated_ss_conditional' in before_route or 'regenerated_ss_conditional' in after_route}
            if after_selected and represented_net>0 and not consumed_held_ss:
                uncharged=solve(horizon.steps,energy_key(after+scheduled,ss_after),True,initial,ss_after,index,
                    resources.held_numeric_value_after is not None,cycle_before_states[index])
                selection['current_identified_charge_repriced']=explicit_after[0]>uncharged[0]+1e-9
            else:selection['current_identified_charge_repriced']=False
        elif resources.cycle_models[index] is not None and not used:
            # An unused explicit cycle must not erase the old beyond-window
            # charging proxy or claim it replaced the separate release credit.
            before_value,before_route=solve(horizon.steps,energy_key(before+scheduled),True,0,resources.held_available,index,
                resource_enabled=False)
            after_value,after_route=solve(horizon.steps,energy_key(after+scheduled,ss_after),True,initial,ss_after,index,
                resources.held_numeric_value_after is not None,resource_enabled=False)
        branches.append({"name": case["name"], "weight": case["weight"],
                         "future_value_before": before_value, "future_value_after": after_value,
                         "future_route_before": list(before_route), "future_route_after": list(after_route),
                         **({'ss_cycle_used':used,'original_charge_proxy_retained':
                             not selection.get('after_cycle_model_selected',used),**selection} if resources.cycle_models[index] is not None else {})})
    return branches, cycle_info, cycle_before_states, cycle_after_states
