"""Fixed races and current-game first-win/fan rescue through the same executor."""
from dataclasses import asdict, replace
import hashlib
import json
import re
from pathlib import Path
from types import SimpleNamespace
from time import monotonic

import sys as _sys

_backend_root = str(Path(__file__).resolve().parents[1])
if _backend_root not in _sys.path:
    _sys.path.insert(0, _backend_root)
if not __package__:
    __package__ = "scripts"

from core.adb import ADB
from core.frame_io import io_path
from core.auto_trainer.runtime_control import guarded_input
from core.auto_trainer.config import load_goal_config
from core.auto_trainer.larc_adaptation import LarcAdaptationSession
from core.auto_trainer.race_route import (
    RACE_ROUTE_CONFIRM_TOKEN, RaceRouteExecutor, RaceRoutePlanner, RaceRoutePolicy, RaceRouteSession,
    larc_exchange_entry_released,
)
from core.auto_trainer.route_transition_session import RouteTransitionSession
from core.auto_trainer.skip_session import RunSkipSession
from core.auto_trainer.transition_wait import TransitionBudget, technical_wait_stop, transient_observation
from scripts.ug_parent_one_turn_pipeline import _atomic_write_json
from scripts.ug_parent_race_route import MAX_CONSECUTIVE_IDENTICAL_TAPS
from scripts.ug_parent_safe_advance import parse_args as advance_args, run as advance
from scripts.larc_autonomy_adaptation import _verified_ready_reason
from scripts.ug_parent_supervised_run import (
    _canonical_sha256, _fan_shortfall_entry_progress, _load_race_owner_session, _record_race_owner_handoff,
    _settle_race_day_owner_preflight,
)


from core.auto_trainer.route_handoff import is_route_handoff, is_route_handoff_result

from .larc_race.adaptation import (
    _adaptation_reentry_evidence,
    _niel_hazard_count_from_ready,
    _prepared_race_optional_upgrade,
    _revalidate_exchange_entry,
)
from .larc_race.fan_goal import (
    _FanReceiptPlanner,
    _catalog_read_error_resume,
    _date_change_safety_resume,
    _fan_receipt_from_input,
    _record_fan_list_home_observation,
)
from .larc_race.handoff import (
    HANDOFF_STOPS,
    _completed_live_result_handoff,
    _dialogue_handoff_owner,
    _fresh_entry_preflight_safe,
    _fresh_exchange_preflight,
    _fresh_race_day_preflight,
    _goal_achievement_terminal_text,
)
from .larc_race.route import _run_larc_race_route, run_larc_race_route
from .larc_race.startup import _ReceiptADB
from .larc_race.tactics import (
    _file_sha256,
    _load_race_tactic_state,
    _race_tactic_state_path,
    _save_race_tactic_state,
)
from .larc_race.transitions import (
    _clock_retry_unavailable_recheck,
    _clock_usage,
    _confirmed_race_warning_pending,
    _confirmed_result_repeat_resume,
    _cumulative_clock_usage,
    _debut_retry_scope,
    _fan_shortfall_list_resume,
    _fixed_race_entry_confirmed,
    _is_niel_warning_context,
    _live_clock_session,
    _post_result_unreadable_recheck,
    _race_text_transition,
    _restore_larc_exchange_pending,
    _stopped_exchange_confirmation_resume,
)

from . import larc_race as _implementation
from ._pacer_script_compat import preserve_script_bindings as _preserve_script_bindings

_preserve_script_bindings(globals(), _implementation)


if __name__ == "__main__":
    import argparse

    argparse.ArgumentParser(description=__doc__).parse_args()
