"""Page readers and ordered handoffs for the L'Arc menu route."""

from . import events, handoffs, observation, races, transitions
from .state import MenuRoute, NEXT_HANDLER, REOBSERVE, RoutePage


PAGE_HANDLERS = (
    observation.observe_page,
    handoffs.handle_reconnect,
    handoffs.handle_page_handoff,
    transitions.resume_race_result,
    transitions.wait_for_transition,
    races.resume_adaptation,
    races.handle_race_day,
    races.handle_race_list,
    events.handle_event_or_terminal,
)
