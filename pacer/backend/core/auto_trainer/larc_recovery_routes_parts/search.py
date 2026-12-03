"""Memoized finite-horizon search for one recovery comparison."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass


@dataclass
class RecoveryHorizon:
    steps: int
    calendar: list
    automatic_after: Sequence
    cost: float
    reserve: float
    expanded_limit: float
    wisdom_recovery: float
    terminal_weight: float
    rest_percent: Sequence
    period_cases: Sequence
    scenario_values: Sequence
    scenario_actions: Sequence
    charge_factors: Sequence
    v4: bool


@dataclass
class RecoveryResources:
    capacity: float
    held: dict
    held_available: bool
    held_fan_values: Sequence
    held_numeric_value: float
    held_numeric_value_after: float | None
    cycle_models: Sequence
    outings: Sequence
    mei_first: bool


def make_solver(hooks, state, goal, horizon, resources, risk_at_energy, future_mei_available):
    def readiness_at(energy):
        # A soft estimate of access to good future training, not its actual
        # failure probability. Avoid valuing a low-energy rainbow at zero.
        shortfall = min(1., max(0., (horizon.reserve - energy) / max(1., horizon.reserve)))
        return 1. - {"low": .45, "medium": .35, "high": .25}[goal.risk_tolerance] * shortfall

    def energy_key(energy, ss_left=resources.held_available):
        limit = horizon.expanded_limit if resources.held_available and not ss_left else 100.
        return round(min(limit, max(0., energy)), 1)

    # This cache is local to one finite-horizon comparison. Evicting states
    # mid-search makes the longer pre-expedition tree recompute recursively.
    # Keep each state once; this changes runtime, not scores or route rules.
    @hooks.lru_cache(maxsize=None)
    def solve(left, energy, wisdom_left, outing_index, ss_left, case_index, after_action=False,
              cycle_cells=(), generated_used=False,post_trainings=0,post_actions=0,resource_enabled=True):
        cycle=resources.cycle_models[case_index] if resource_enabled else None
        if left == 0:
            return horizon.terminal_weight * (2 * energy - .008 * energy * energy), ()
        elapsed = horizon.steps - left
        domestic = horizon.calendar[elapsed]["kind"] == "domestic"

        def continuation(change, *, wisdom=wisdom_left, outing=outing_index, ss=ss_left,
                         cells=cycle_cells, generated=generated_used,trainings=post_trainings,
                         actions=post_actions+int(cycle is not None and not ss_left)):
            # The fixed heal belongs after its own calendar action. It does
            # not fund that action's energy requirement and is not advanced
            # to an earlier November/December turn.
            next_energy = energy_key(energy + change, ss)
            next_energy = energy_key(next_energy + horizon.automatic_after[elapsed], ss)
            return solve(left - 1, next_energy, wisdom, outing, ss, case_index, after_action,cells,generated,trainings,actions,resource_enabled)

        consuming = None
        if energy >= horizon.cost:
            # Soft loss of access to useful consuming training at low energy.
            # This is a planning preference, never a new execution risk limit.
            readiness = readiness_at(energy)
            value, path = continuation(-horizon.cost,trainings=post_trainings+int(cycle is not None and domestic and not ss_left))
            consuming = (readiness, hooks.FUTURE_DISCOUNT * value, ("train",) + path)
        wisdom_option = None
        if wisdom_left and horizon.wisdom_recovery > 0:
            value, path = continuation(horizon.wisdom_recovery, wisdom=False,
                trainings=post_trainings+int(cycle is not None and domestic and not ss_left))
            wisdom_option = (hooks.FUTURE_DISCOUNT * value, ("wisdom",) + path)
        options = []
        # Overseas rest is a fixed 50-point recovery, not domestic 30/50/70.
        rest_here = horizon.rest_percent if domestic else ((hooks.points_to_percent(state, 50), 1.),)
        if not (resources.mei_first and future_mei_available(domestic, outing_index, resources.outings)):
            branches = [(weight, *continuation(amount)) for amount, weight in rest_here]
            options.append((hooks.FUTURE_DISCOUNT * sum(weight * value for weight, value, _ in branches),
                            ("rest",) + branches[len(branches)//2][2]))
        if domestic and outing_index < len(resources.outings):
            outing = resources.outings[outing_index]
            value, path = continuation(outing["recovery_percent"], outing=outing_index + 1)
            options.append((outing["numeric_value"] + hooks.FUTURE_DISCOUNT * value,
                            (f"outing:{outing['stage']}",) + path))
        if domestic and ss_left:
            recovered, _ = hooks.recover_points(energy * resources.capacity / 100, resources.capacity,
                                          resources.held["points"], resources.held["max_increase"])
            value, path = continuation(recovered * 100 / resources.capacity - energy, ss=False,
                cells=cycle.consume_held(cycle_cells) if cycle is not None else cycle_cells,trainings=0,actions=0)
            # One observed resource, one future action; no repeat rewards and
            # no overseas use. The common baseline also owns this resource.
            fan_value = resources.held_fan_values[elapsed] if elapsed < len(resources.held_fan_values) else 0.
            held_here = resources.held_numeric_value_after if after_action else resources.held_numeric_value
            options.append((held_here + fan_value + hooks.FUTURE_DISCOUNT * value,
                            ("held_ss" if resources.held_numeric_value else "held_ss_recovery",) + path))
        if cycle is not None and domestic and not ss_left and not generated_used and cycle.available(cycle_cells,post_trainings,post_actions):
            value, path = continuation(0., cells=cycle.consume_generated(cycle_cells), generated=True)
            options.append((cycle.numeric + hooks.FUTURE_DISCOUNT * value, ('regenerated_ss_conditional',) + path))
        # Choose after seeing each possible layout, then average its value.
        # Averaging layouts before choosing would erase the value of being
        # ready for a good rainbow and of recovering during a weak layout.
        scenario_results = []
        overseas_layouts, overseas_costs = horizon.period_cases[case_index][elapsed]
        if overseas_layouts:
            # All rows with the same cost reach exactly the same next state.
            # Calculate its continuation once per energy state, not once per
            # row in every forecast layout. Scores and representative routes
            # retain the original ordering and arithmetic.
            train_options = {}
            readiness = readiness_at(energy)
            for row_cost in overseas_costs:
                if energy >= row_cost:
                    value, path = continuation(-row_cost)
                    train_options[row_cost] = (hooks.FUTURE_DISCOUNT * value, ("train",) + path)
            base_option = max(options, key=lambda row: row[0])
            for layout in overseas_layouts:
                best = base_option
                for wisdom, numeric, row_cost, recovery, observed_friendship, risk_metadata in layout:
                    choice = None
                    if horizon.v4:
                        numeric = risk_at_energy(numeric, risk_metadata, energy)['value']
                    if wisdom:
                        if observed_friendship:
                            # Availability already comes from this sampled
                            # complete layout. Do not also replace its healing
                            # with today's weak wisdom or cap it at half a
                            # different tab. Repeated rainbows remain conditional
                            # on later layouts; ordinary weak wisdom stays capped.
                            value,path=continuation(recovery)
                            choice=(numeric*readiness + hooks.FUTURE_DISCOUNT*value, ('wisdom',)+path)
                        elif wisdom_option:
                            choice = (numeric * (readiness if horizon.v4 else 1.) + wisdom_option[0], wisdom_option[1])
                    elif row_cost in train_options:
                        value, path = train_options[row_cost]
                        choice = (numeric * readiness + value, path)
                    if choice is not None and choice[0] > best[0]:
                        best = choice
                scenario_results.append(best)
            representative = sorted(scenario_results, key=lambda row: row[0])[len(scenario_results)//2]
            return sum(row[0] for row in scenario_results) / len(scenario_results), representative[1]
        for index, (train, wisdom) in enumerate(horizon.scenario_values[elapsed]):
            choices = list(options)
            if (horizon.v4 or cycle is not None) and horizon.scenario_actions[elapsed][index]:
                train_cap=train
                if cycle is not None:
                    train_cap=max(value-row.get('charge',0.)*horizon.charge_factors[elapsed]
                        for tab,value,risk,row in horizon.scenario_actions[elapsed][index] if tab!='wisdom')
                for tab, value, risk_metadata, resource_row in horizon.scenario_actions[elapsed][index]:
                    if cycle is not None:
                        # Explicit matching replaces the old scalar charge proxy.
                        value -= resource_row.get('charge', 0.) * horizon.charge_factors[elapsed]
                    risk_adjusted = risk_at_energy(value, risk_metadata, energy)['value'] if horizon.v4 else value
                    if tab != 'wisdom' and consuming:
                        if cycle is not None:
                            cells = cycle.advance(cycle_cells,resource_row,domestic=domestic)
                            future,path = continuation(-horizon.cost,cells=cells,trainings=post_trainings+int(domestic and not ss_left))
                            choices.append((risk_adjusted * consuming[0] + hooks.FUTURE_DISCOUNT*future,('train',)+path))
                        else:
                            choices.append((risk_adjusted * consuming[0] + consuming[1], consuming[2]))
                    elif tab == 'wisdom' and wisdom_option:
                        if cycle is not None:
                            cells = cycle.advance(cycle_cells,resource_row,domestic=domestic)
                            future,path = continuation(horizon.wisdom_recovery,wisdom=False,cells=cells,
                                trainings=post_trainings+int(domestic and not ss_left))
                            choices.append((min(risk_adjusted,train_cap*hooks.FUTURE_WISDOM_VALUE_CREDIT)
                                * (readiness_at(energy) if horizon.v4 else 1.) + hooks.FUTURE_DISCOUNT*future,('wisdom',)+path))
                        else:
                            choices.append((min(risk_adjusted, train * hooks.FUTURE_WISDOM_VALUE_CREDIT)
                                            * readiness_at(energy) + wisdom_option[0], wisdom_option[1]))
                scenario_results.append(max(choices, key=lambda row: row[0]))
                continue
            if consuming:
                choices.append((train * consuming[0] + consuming[1], consuming[2]))
            if wisdom_option:
                choices.append((min(wisdom, train * hooks.FUTURE_WISDOM_VALUE_CREDIT)
                                * (readiness_at(energy) if horizon.v4 else 1.) + wisdom_option[0], wisdom_option[1]))
            scenario_results.append(max(choices, key=lambda row: row[0]))
        representative = sorted(scenario_results, key=lambda row: row[0])[len(scenario_results)//2]
        return sum(row[0] for row in scenario_results) / len(scenario_results), representative[1]

    return solve, energy_key
