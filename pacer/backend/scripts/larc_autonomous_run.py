"""Bounded L'Arc integration with opt-in fixed races and aptitude phases."""
from __future__ import annotations

import argparse
from collections import Counter
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import sys
import uuid
from types import SimpleNamespace
from time import monotonic, time_ns

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.config import load_goal_config
from core.auto_trainer.larc_ai_runtime import LarcAIPause
from core.auto_trainer.runtime_control import (
    RunStopped, ReplanTurn, ResumeFromCurrentPage, bind, current, controlled_sleep as sleep,
)
from core.auto_trainer.career_goal_ledger import CareerGoalLedger, CareerGoalLedgerStore
from core.auto_trainer.main_menu_state_provider import provide_main_menu_state
from core.auto_trainer.larc_adaptation import LarcAdaptationSession, PHASE_SLOT_COUNTS
from core.auto_trainer.larc_race_day_context import read_larc_race_day_context
from core.auto_trainer.pipeline_timing import timed_call
from core.auto_trainer.larc_supporter_goal import read_larc_supporter_goal
from core.auto_trainer.larc_policy import policy_version, policy_branch
from core.auto_trainer.larc_fan_goal import read_larc_fan_goal, fan_goal_due, plan_ss_before_fan_race
from core.auto_trainer.route_transition_session import RouteTransitionSession, POST_ACTION_ROUTE_SUCCESSORS
from core.auto_trainer.skip_session import RunSkipSession
from core.auto_trainer.route_handoff import is_route_handoff
from core.auto_trainer.transition_wait import (
    TransitionBudget, transient_observation, connecting_overlay_visible, pipeline_page_handoff,
    technical_wait_stop,
)
from core.auto_trainer.run_support_profile import load_profile
from core.training_parser import TrainingParser
from scripts.ug_parent_one_turn_pipeline import parse_args as pipeline_args, run_pipeline, _atomic_write_json
from scripts.ug_parent_safe_advance import parse_args as advance_args, run as advance
from scripts.ug_parent_event_choice_route import parse_args as event_args, run as event
from scripts.ug_parent_supervised_run import _record_training_route_receipt, _record_rest_route_receipt, _canonical_sha256
from scripts.larc_autonomy_race import (
    _fixed_race_entry_confirmed, _confirmed_result_repeat_resume, _catalog_read_error_resume,
    _fan_shortfall_list_resume, run_larc_race_route,
)
from scripts.larc_autonomy_adaptation import run_larc_adaptation, select_larc_adaptation_phase
from scripts.larc_autonomy_skills import run_larc_terminal_skills, run_larc_terminal_settlement
from scripts.larc_autonomy_deck import prepare_deck_inspection
from scripts.larc_autonomy_support_skills import prepare_support_skills, resume_support_skill_completion
from scripts.larc_autonomy_arc_skills import prepare_arc_skills, resume_arc_skill_learning
from scripts.larc_autonomy_outing import (observe_mei_unlock, prepare_mei_outing,
    MeiOutingEventHandoff, MeiOutingMenuHandoff, MeiOutingInspectionError,
    outing_replan_handoff, accept_outing_replan)
from scripts.larc_autonomy_growth import (growth_check_key, inspect_growth_adaptation,
    cached_growth_recommendation, return_from_growth_inspection, restore_training_menu)
from scripts.larc_autonomy_events import observe_event_report

# Keep historical entry-point imports and helper names. Stateful helpers
# forward the current module explicitly so existing patches still apply.
from scripts import larc_run_checkpoints as _larc_run_checkpoints
from scripts.larc_run_checkpoints import (
    _cut_screening,
    _continuation_enabled,
    _ss_sieve_config,
    _attach_continuation_runtime,
    _ss_sieve_dispatch,
    _notify_manual_handoff,
)
from scripts import larc_run_reporting as _larc_run_reporting
from scripts.larc_run_reporting import (
    _stop,
    _record_growth_failure,
    _pre_action_reading_retry_reason,
    _record_race_executor_error,
)
from scripts import larc_run_adaptations as _larc_run_adaptations
from scripts.larc_run_adaptations import (
    _resumable_adaptation_selection,
    _partial_first_arc_race_ready,
    _locked_hope_final_race_ready,
)
from scripts import larc_run_continuity as _larc_run_continuity
from scripts.larc_run_continuity import (
    _PHASE_MIN_ORDINALS,
    _valid_stats_snapshot,
)
from scripts import larc_run_route_owners as _larc_run_route_owners
from scripts import larc_run_navigation as _larc_run_navigation
from scripts.larc_run_navigation import (
    _is_larc_exchange_hub,
)
from scripts import larc_run_route as _larc_run_route
from scripts import larc_run_receipts as _larc_run_receipts
from scripts.larc_run_receipts import (
    _menu_identity,
    _valid_outing_receipt,
    _persisted_ss_freeze_budget_exhausted,
)

_hooks = _ModuleHooks(globals())

CONFIRM_TOKEN = "LARC_AUTONOMY_TEST"


def parse_args(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--run-root", required=True, type=Path)
    parser.add_argument("--adb-port", required=True, type=int)
    parser.add_argument("--max-actions", required=True, type=int, choices=range(1, 73))
    parser.add_argument("--training-records", choices=("keep", "discard"), default=None,
                        help="Optional per-turn review archive, or discard completed working training images when stopped")
    parser.add_argument("--stop-after-year", type=int, choices=(1, 2),
                        help="Pause on the next year's observed home before taking another action")
    parser.add_argument("--execute", action="store_true")
    parser.add_argument("--allow-fixed-races", action="store_true")
    parser.add_argument("--allow-adaptations", action="store_true")
    parser.add_argument("--ordinary-career-opening", action="store_true",
        help="Normal career page ownership, configured opening and existing-career recovery (not cut farming)")
    parser.add_argument("--same-account-reconnect", action="store_true",
        help="Allow one cached same-account reconnect; never switch accounts or start a replacement career")
    parser.add_argument("--allow-incomplete-first-arc-turn", type=int)
    parser.add_argument("--d1-skill-root", type=Path)
    parser.add_argument("--startup-skill-catalog-dir",type=Path)
    parser.add_argument("--d1-startup-only",action="store_true",help="Use configured D1 driver only for mid-career support activation, not terminal learning")
    parser.add_argument("--external-skill-db-path", type=Path)
    parser.add_argument("--resume-recorded-ss", action="store_true")
    parser.add_argument("--confirm-token")
    parser.add_argument("--expected-main-menu-state-json", type=Path)
    return parser.parse_args(argv)


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def _context(args):
    if bool(args.d1_skill_root) != bool(args.external_skill_db_path):
        raise ValueError("d1_skill_root_and_external_db_required_together")
    root = args.run_root.resolve(strict=True)
    goal_config = load_goal_config(root / "goal.json")
    from core.auto_trainer.larc_skill_driver import load_driver
    driver=load_driver(root)
    if getattr(args,"startup_skill_catalog_dir",None) is None and driver and driver.get("startup_skill_catalog_dir"):
        args.startup_skill_catalog_dir=Path(driver["startup_skill_catalog_dir"])
    if args.d1_skill_root is None and args.external_skill_db_path is None:
        if driver:
            args.d1_skill_root=Path(driver["d1_root"])
            args.external_skill_db_path=Path(driver["external_skill_db_path"])
            args.d1_startup_only = getattr(args, "d1_startup_only", False) or not goal_config.skill_timing.arc_policy.get("enabled")
    progress = _read(root / "progress.json")
    run_id = progress.get("run_session_id")
    if (root / "session/joint_trial_owner.json").exists():
        raise ValueError("joint_trial_owns_run_no_automatic_actions")
    if run_id != root.name or progress.get("device") != f"127.0.0.1:{args.adb_port}":
        raise ValueError("run_or_device_mismatch")
    if (type(progress.get("actions_completed")) is not int or progress["actions_completed"] < 0
            or type(progress.get("next_turn")) is not int
            or progress["next_turn"] != progress["actions_completed"] + 1):
        raise ValueError("progress_invalid")
    if goal_config.scenario != "larc":
        raise ValueError("goal_scenario_not_larc")
    route, skip, roster = (root / "session" / name for name in (
        "transition_session.json", "skip_session.json", "larc_member_roster.json"))
    if not all(path.is_file() for path in (route, skip, roster)):
        raise ValueError("required_session_missing")
    RouteTransitionSession.load(route, expected_run_session_id=run_id)
    RunSkipSession.load(skip, expected_run_session_id=run_id)
    ledger = root / "session/career_goal_ledger.json"
    if ledger.exists():
        CareerGoalLedgerStore().load(ledger, expected_run_session_id=run_id)
    roster_data = _read(roster)
    if (roster_data.get("run_session_id") != run_id
            or roster_data.get("schema_version") != "larc_member_roster.v1"):
        raise ValueError("roster_run_or_schema_mismatch")
    pending = root / "session/larc_autonomous_pending.json"
    fan_pending = _read(pending) if pending.exists() else None
    if fan_pending is not None and fan_pending.get("kind") != "fan_race":
        fan_pending = None
    if pending.exists() and not args.resume_recorded_ss and not (
            fan_pending is not None and args.execute):
        raise ValueError(f"pending_action_requires_review:{pending}")
    if args.execute and args.confirm_token != CONFIRM_TOKEN:
        raise ValueError("confirm_token_required")
    if args.allow_incomplete_first_arc_turn is not None and (
            args.allow_incomplete_first_arc_turn != progress["next_turn"]
            or not args.allow_fixed_races or not args.allow_adaptations):
        raise ValueError("first_arc_exception_turn_mismatch_or_permissions_missing")
    if args.resume_recorded_ss and (not args.execute or not pending.is_file()):
        raise ValueError("resume_recorded_ss_requires_execute_and_pending")
    expected = _read(args.expected_main_menu_state_json) if args.expected_main_menu_state_json else None
    if expected is not None and (expected.get("valid_for_training") is not True
            or expected.get("state_context", {}).get("turn") != progress["next_turn"]):
        raise ValueError("expected_main_menu_state_invalid")
    ctx = SimpleNamespace(root=root, run_id=run_id, goal=goal_config, progress=progress, route=route, skip=skip,
                          roster=roster, ledger=ledger, pending=pending, expected=expected,
                          port=args.adb_port, allow_fixed_races=args.allow_fixed_races,
                          allow_adaptations=args.allow_adaptations, ready_adaptations={},
                          incomplete_first_arc_turn=args.allow_incomplete_first_arc_turn,
                          incomplete_first_arc_accepted=False,
                          growth_checks=set(), growth_recollections={},
                          d1_skill_root=args.d1_skill_root, external_skill_db_path=args.external_skill_db_path,
                          startup_skill_catalog_dir=getattr(args,"startup_skill_catalog_dir",None),
                          terminal_skill_enabled=args.d1_skill_root is not None and not getattr(args,"d1_startup_only",False),
                          ordinary_career_opening=getattr(args,"ordinary_career_opening",False) is True,
                          same_account_reconnect=getattr(args,"same_account_reconnect",False) is True,
                          reconnect_attempted=False)
    ctx.recovery = _recorded_ss_recovery(ctx) if args.resume_recorded_ss else None
    ctx.fan_pending = fan_pending
    ctx.support_profile = load_profile(root, run_id)
    ctx.cut_farming_hook = getattr(args, '_cut_farming_hook', None)
    if ctx.cut_farming_hook is not None:
        ctx.terminal_skill_enabled = False
        # Ordinary cut farming ends before this preparation is useful.
        # Explicit continuation restores the already-authorized normal
        # adaptation route; it does not grant a new purchase permission.
        config = getattr(getattr(ctx.cut_farming_hook, 'session', None), 'config', None)
        continuation = getattr(config, 'continuation', None)
        ctx.allow_adaptations = bool(ctx.allow_adaptations and isinstance(continuation, dict)
                                     and continuation.get('enabled') is True)
    return ctx


def _ss_sieve_before_debut(ctx, race_context, summary):
    return _larc_run_checkpoints._ss_sieve_before_debut(_hooks, ctx, race_context, summary)


def _ss_sieve_year1_home(ctx, source, provider):
    return _larc_run_checkpoints._ss_sieve_year1_home(_hooks, ctx, source, provider)


def _record_missed_sieve_checkpoints(ctx, source, provider, summary):
    return _larc_run_checkpoints._record_missed_sieve_checkpoints(
        _hooks, ctx, source, provider, summary,
    )


def _ss_sieve_from_capture(ctx, args, capture, config, evidence, summary):
    return _larc_run_checkpoints._ss_sieve_from_capture(
        _hooks, ctx, args, capture, config, evidence, summary,
    )


def _ss_sieve_return_home(ctx, turn_root, old_evidence, summary, save_summary):
    return _larc_run_checkpoints._ss_sieve_return_home(
        _hooks, ctx, turn_root, old_evidence, summary, save_summary,
    )


def _manual_home_checkpoint(ctx, provider):
    """Use the current provider's game calendar, never the script turn count."""
    return _larc_run_checkpoints._manual_home_checkpoint(_hooks, ctx, provider)


def _manual_race_checkpoint(ctx, context, report):
    return _larc_run_checkpoints._manual_race_checkpoint(_hooks, ctx, context, report)


def _notify_career_outcome(ctx, summary):
    """Report confirmed outcomes once; notifications never change game results."""
    return _larc_run_reporting._notify_career_outcome(_hooks, ctx, summary)


def _sanitize_error_message(exc: BaseException, ctx, backend_root: Path = ROOT) -> str:
    """Rewrite ctx.root / backend_root prefixes so redaction keeps relative filenames."""
    return _larc_run_reporting._sanitize_error_message(_hooks, exc, ctx, backend_root)


def _record_outing_inspection_failure(summary, error):
    """Keep this failed inspection's frame, never a previous pipeline image."""
    return _larc_run_reporting._record_outing_inspection_failure(_hooks, summary, error)


def _wait_stop_counts(records):
    """Count exhausted waits, not routine unknown probe frames or game losses."""
    return _larc_run_reporting._wait_stop_counts(_hooks, records)


def _adopt_wait_stops(summary, records, source_report):
    """A nested/resumed report retains the same source/index identity."""
    return _larc_run_reporting._adopt_wait_stops(_hooks, summary, records, source_report)


def _record_wait_stop(ctx, summary, budget, reason, source_report, *, surface=None, owner='career', **extra):
    return _larc_run_reporting._record_wait_stop(
        _hooks, ctx, summary, budget, reason, source_report,
        surface=surface,
        owner=owner,
        **extra,
    )


def _await_late_career_page(ctx, frame_path):
    """A read-only wait after a proved page change, retaining this career owner."""
    return _larc_run_navigation._await_late_career_page(_hooks, ctx, frame_path)


def _adaptation_resume_candidates(ctx):
    """Read this run's purchase owners, excluding transaction-free inspections."""
    return _larc_run_adaptations._adaptation_resume_candidates(_hooks, ctx)


def _return_unowned_adaptation_grid(ctx, output):
    """Only inspect and return from a currently proved zero-pending grid."""
    return _larc_run_adaptations._return_unowned_adaptation_grid(_hooks, ctx, output)


def _record_pipeline_growth_failure(summary, row, report, turn):
    return _larc_run_reporting._record_pipeline_growth_failure(
        _hooks, summary, row, report, turn,
    )


def _record_terminal_pipeline_failure(summary, row, report, code):
    """Keep short child-stage diagnostics when that pipeline really stops.

    Preserve the original stop/resume decision. Raw exception strings may
    contain paths or credentials, so only exception classes and code-like
    values are copied into the automatically submitted stop summary.
    """
    return _larc_run_reporting._record_terminal_pipeline_failure(
        _hooks, summary, row, report, code,
    )


def _resume_submitted_adaptation(ctx, output, summary, save_summary):
    """Restore an owned selection or unfinished purchase before generic routing."""
    return _larc_run_adaptations._resume_submitted_adaptation(
        _hooks, ctx, output, summary, save_summary,
    )


def _phase_min_ordinal(phase: str) -> int:
    return _larc_run_continuity._phase_min_ordinal(_hooks, phase)


def _clear_stale_adaptations_for_year1_takeover(ctx, summary, save_summary, *, phases=None):
    """Invalidate stale cached adaptation completions once after a live takeover."""
    return _larc_run_continuity._clear_stale_adaptations_for_year1_takeover(
        _hooks, ctx, summary, save_summary,
        phases=phases,
    )


def _load_prior_career_fingerprint(ctx):
    return _larc_run_continuity._load_prior_career_fingerprint(_hooks, ctx)


def _record_career_fingerprint(ctx, provider):
    return _larc_run_continuity._record_career_fingerprint(_hooks, ctx, provider)


def _detect_career_discontinuity(ctx, provider, prior):
    return _larc_run_continuity._detect_career_discontinuity(_hooks, ctx, provider, prior)


def _reconcile_live_takeover_career_continuity(ctx, provider, summary, save_summary):
    """Invalidate stale adaptation and outing ledgers when live-takeover detects another career or Year-1 state."""
    return _larc_run_continuity._reconcile_live_takeover_career_continuity(
        _hooks, ctx, provider, summary, save_summary,
    )


def _ensure_adaptation(ctx, phase, output, summary, save_summary):
    """Reuse a proven report, or delegate one bounded phase without replacing its session."""
    return _larc_run_adaptations._ensure_adaptation(
        _hooks, ctx, phase, output, summary, save_summary,
    )


def _safe_recover_optional_growth(ctx, result, output, turn, key, phase, race_day, from_training, summary, save_summary):
    """For non-mandatory training-turn growth checks, safely exit an unsubmitted grid instead of killing the run."""
    return _larc_run_adaptations._safe_recover_optional_growth(
        _hooks, ctx, result, output, turn, key, phase, race_day, from_training, summary, save_summary,
    )


def _prepare_growth(ctx, period, text, output, summary, save_summary,
                    *, preferred_training=None, race_day=False, from_training=False, state=None, goal=None):
    return _larc_run_adaptations._prepare_growth(
        _hooks, ctx, period, text, output, summary, save_summary,
        preferred_training=preferred_training,
        race_day=race_day,
        from_training=from_training,
        state=state,
        goal=goal,
    )


def _training_growth(ctx, state, text, output, summary, save_summary):
    return _larc_run_adaptations._training_growth(
        _hooks, ctx, state, text, output, summary, save_summary,
    )


def _terminal_finish_verified(ctx):
    return _larc_run_route_owners._terminal_finish_verified(_hooks, ctx)


def _finish_terminal(ctx, output, summary, save_summary):
    return _larc_run_route_owners._finish_terminal(_hooks, ctx, output, summary, save_summary)


def _run_fixed_race(ctx, race_root, summary, save_summary, *, resume=False,
                    new_exchange_after_race=False, first_win_rescue=False, live_source=None):
    return _larc_run_route_owners._run_fixed_race(
        _hooks, ctx, race_root, summary, save_summary,
        resume=resume,
        new_exchange_after_race=new_exchange_after_race,
        first_win_rescue=first_win_rescue,
        live_source=live_source,
    )


def _observe_events(ctx, report, path, summary, *, post_action):
    return _larc_run_navigation._observe_events(
        _hooks, ctx, report, path, summary,
        post_action=post_action,
    )


def _make_transition_probe(ctx):
    return _larc_run_navigation._make_transition_probe(_hooks, ctx)


def _drain_passive_events(ctx, summary, *, settle_cut=False):
    return _larc_run_navigation._drain_passive_events(
        _hooks, ctx, summary,
        settle_cut=settle_cut,
    )


def _record_career_outcome(ctx, report, report_path, summary):
    """Reuse existing page evidence for reporting; never authorizes an input."""
    return _larc_run_reporting._record_career_outcome(
        _hooks, ctx, report, report_path, summary,
    )


def _handoff_ready_home(ctx, frame, root):
    """Observe a ready home without dispatching the generic action planner.

    Read only the goal/expectation area; numerical state is read by the caller
    from this same saved frame. This observation never authorizes a tap.
    """
    return _larc_run_navigation._handoff_ready_home(_hooks, ctx, frame, root)


def _settle_finished_career(ctx, output, summary, save_summary):
    return _larc_run_route_owners._settle_finished_career(
        _hooks, ctx, output, summary, save_summary,
    )


def _current_free_race_preview(ctx, scene):
    """A current same-run free preview may wake its existing race owner."""
    return _larc_run_navigation._current_free_race_preview(_hooks, ctx, scene)


def _current_owned_result_overlay(ctx, result):
    """Recognize a current free result page; this never proves a race outcome."""
    return _larc_run_navigation._current_owned_result_overlay(_hooks, ctx, result)


def _career_transition_budget():
    return _larc_run_navigation._career_transition_budget(_hooks)


def _try_return_cold_start_skill_page(ctx, report, output_dir, *, navigation_factory=None):
    return _larc_run_navigation._try_return_cold_start_skill_page(
        _hooks, ctx, report, output_dir,
        navigation_factory=navigation_factory,
    )


def _route_to_menu(ctx, output, summary, save_summary, *, observe_only=False, post_action=False):
    return _larc_run_route._route_to_menu(
        _hooks, ctx, output, summary, save_summary,
        observe_only=observe_only,
        post_action=post_action,
    )


def _fan_race_receipt(ctx, value, turn):
    return _larc_run_receipts._fan_race_receipt(_hooks, ctx, value, turn)


def _run_fan_race(ctx, pending, race_output, summary, save_summary, commit_consumption, *, resume=False):
    return _larc_run_route_owners._run_fan_race(
        _hooks, ctx, pending, race_output, summary, save_summary, commit_consumption,
        resume=resume,
    )


def _valid_ss_receipt(receipt, ctx, turn):
    return _larc_run_receipts._valid_ss_receipt(_hooks, receipt, ctx, turn)


def _new_persisted_outing(ctx, turn, previous):
    return _larc_run_receipts._new_persisted_outing(_hooks, ctx, turn, previous)


def _action_result(report, ctx, turn):
    return _larc_run_receipts._action_result(_hooks, report, ctx, turn)


def _recorded_ss_recovery(ctx):
    """Validate an already-accounted SS whose following observation was delayed."""
    return _larc_run_receipts._recorded_ss_recovery(_hooks, ctx)


def run(args):
    from core.auto_trainer.larc_ai_nodes import run_ai_scope
    with run_ai_scope(args):
        return _run_with_control(args)


def _run_with_control(args):
    control = getattr(args, "_run_control", None)
    if control is None:
        return _run(args)
    with bind(control, f"127.0.0.1:{args.adb_port}"):
        try:
            return _run(args)
        finally:
            if not getattr(args, '_keep_run_control', False):
                control.finish()


def _reobserved_turn_root(turn_root, observation_restart):
    """Keep an interrupted attempt's captures when the control epoch is unchanged."""
    turn_root = Path(turn_root)
    return (turn_root.with_name(turn_root.name + f"_reobserve_{observation_restart}")
            if observation_restart else turn_root)


def _run(args):
    started_at = monotonic()
    from scripts.larc_live_takeover import enabled as live_takeover_enabled, reset_live_contexts
    live_takeover = live_takeover_enabled(args)
    attachment = (reset_live_contexts(args.run_root, f'127.0.0.1:{args.adb_port}')
                  if live_takeover else None)
    ctx = _context(args)
    if args.execute and getattr(args, "training_records", None) in {"keep", "discard"}:
        try:
            from core.auto_trainer.pacer_storage import record_retention
            record_retention(ctx.root, ctx.progress["device"], args.training_records)
        except Exception as error:
            import logging
            logging.getLogger(__name__).warning("截图保留设置未记录：%s", type(error).__name__)
    ctx.notify_manual_handoff = _notify_manual_handoff
    _attach_continuation_runtime(ctx, args)
    ctx.live_takeover = live_takeover
    ctx.live_takeover_year1_adapt_recheck = bool(live_takeover)
    ctx.ss_sieve_player_takeover = getattr(args, '_player_live_takeover', False) is True
    output = ctx.root / ("autonomous_" + datetime.now().strftime("%y%m%d%H%M%S_") + uuid.uuid4().hex[:4])
    output.mkdir()
    ctx.segment_root = output
    summary = {"run_session_id": ctx.run_id, "device": ctx.progress["device"], "output": str(output),
               "policy_version": policy_version(load_goal_config(ctx.root / "goal.json")),
                   "policy_branch": policy_branch(load_goal_config(ctx.root / "goal.json")),
               "status": "running" if args.execute else "dry_run", "career_complete": False,
               "max_actions": args.max_actions, "actions_completed_this_run": 0,
               "consumed_turns_this_run": 0, "fixed_races_consumed_this_run": 0,
               "start_progress": deepcopy(ctx.progress), "turns": [], "route_reports": [], "race_reports": [],
               "adaptation_reports": []}
    if getattr(args, '_panel_player_resume_history', None):
        summary['player_resume_history'] = deepcopy(args._panel_player_resume_history)

    pause_baseline = current().snapshot()['paused_seconds'] if current() is not None else 0.

    def save_summary(*, final=False):
        summary["elapsed_seconds"] = monotonic() - started_at
        if current() is not None:
            summary["control_timing"] = current().snapshot()
            if getattr(ctx, 'continuation_runtime', None) is not None:
                summary['wall_elapsed_seconds'] = summary['elapsed_seconds']
                summary['human_wait_seconds'] = max(0., summary['control_timing']['paused_seconds'] - pause_baseline)
                summary['elapsed_seconds'] = max(0., summary['elapsed_seconds'] - summary['human_wait_seconds'])
        summary["final_progress"] = deepcopy(ctx.progress)
        from core.auto_trainer.larc_manual_handoff import snapshot as manual_handoff_snapshot
        summary['manual_handoff'] = manual_handoff_snapshot(ctx.root)
        summary['technical_wait_stop_counts'] = _wait_stop_counts(summary.get('technical_wait_stops', []))
        try:
            _atomic_write_json(output / "summary.json", summary, buffered_diagnostic=True)
        except OSError as exc:
            if getattr(exc, "winerror", None) not in {5, 32, 33}:
                raise
            # This is display telemetry, not an action receipt or progress
            # ledger. A busy reader must not terminate or replay game actions.
            summary["summary_write_failures"] = summary.get("summary_write_failures", 0) + 1
            summary["summary_write_warning"] = f"{type(exc).__name__}:{exc}"
            if summary["summary_write_failures"] == 1:
                print("[pacer] summary file busy; continuing with persisted action progress", file=sys.stderr)
            if final:
                _atomic_write_json(output / "summary.final.json", summary, buffered_diagnostic=True)

    def commit_consumption(row, receipt):
        _atomic_write_json(Path(row["output"]) / "action_receipt.json", receipt)
        updated = dict(ctx.progress, next_turn=ctx.progress["next_turn"] + 1,
                       actions_completed=ctx.progress["actions_completed"] + 1)
        _atomic_write_json(ctx.root / "progress.json", updated)
        ctx.progress = updated
        row["turn_consumed"] = True
        try:
            from core.auto_trainer.larc_strategy_params import unified_larc_enabled
            if (unified_larc_enabled(load_goal_config(ctx.root/'goal.json'))
                    or _ss_sieve_config(ctx, 'year1_end') is not None
                    or _ss_sieve_config(ctx, 'pre_debut_end') is not None):
                from core.auto_trainer.larc_action_history import record_confirmed_action
                record_confirmed_action(ctx.root/'session', ctx.run_id, row['turn_index'],
                                        row.get('kind'), Path(row['output'])/'action_receipt.json')
        except (OSError, ValueError, TypeError, KeyError) as error:
            row['strategy_history_note'] = type(error).__name__
        target = receipt.get('target')
        ctx.event_training_action = ({
            'status':'accepted', 'run_session_id':ctx.run_id,
            'turn_index':row['turn_index'], 'training_type':target,
            'basis':'executed_training_action',
        } if row.get('kind') == 'train' and target in {'speed','stamina','power','guts','wisdom'} else None)
        if ctx.event_training_action is not None:
            from core.auto_trainer.larc_mei_contact import record_contact
            try:
                contact=record_contact(ctx.root/'session',ctx.run_id,row['turn_index'],
                    Path(row['output'])/'decision/turns/turn_000/state.json',receipt)
                if contact is not None:row['mei_contact']=contact
            except (OSError,ValueError,TypeError) as error:
                row['mei_contact_note']=type(error).__name__  # Optional strategy history, not an action retry.
        summary["actions_completed_this_run"] += 1
        summary["consumed_turns_this_run"] += 1
        save_summary()

    save_summary()
    ctx.batch_limit = args.max_actions
    if not args.execute:
        return summary, 0
    continuation = getattr(ctx, 'continuation_runtime', None)
    if continuation is not None:
        resumed = continuation._resume_pending()
        if resumed and resumed.get('stop_reason') == 'continuation_handoff':
            summary.update(status='handoff', stop_reason='continuation_handoff',
                           within_scope_complete=True, normal_settlement_complete=False)
            save_summary(final=True)
            return summary, 0
    from core.auto_trainer.stop_frame_observer import StopFrameObserver
    stop_frames = StopFrameObserver(ctx).bind() if getattr(ctx,'cut_farming_hook',None) is None else None
    try:
        if current() is not None:
            current().checkpoint("starting")
        from core.auto_trainer.larc_manual_handoff import checkpoint as manual_handoff_checkpoint
        if not _cut_screening(ctx):
            manual_handoff_checkpoint(ctx)
        ctx.transition_probe = _make_transition_probe(ctx)
        if live_takeover and not _terminal_finish_verified(ctx):
            from scripts.larc_live_takeover import observe_current
            if getattr(args, '_player_live_takeover', False):
                from core.auto_trainer.cut_pause_resume import return_from_inspection
                inspection = return_from_inspection(ctx, None, output/'player_inspection',
                    allow_handoff=True)
                summary['player_inspection'] = inspection
                if not inspection.get('ok'):
                    _stop(summary, inspection['reason'])
                    return summary, 2
            scene = observe_current(ctx, output/'live_takeover',
                adb=ctx.transition_probe.adb if ctx.transition_probe is not None else None)
            if scene.get('received_login_reward') is True:
                from scripts.larc_same_account_reconnect import reconnect_existing_career
                recovery = reconnect_existing_career(ctx, output/'live_takeover_reward_continue',
                    title_start_submitted=True, require_existing_career=True,
                    adb=ctx.transition_probe.adb if ctx.transition_probe is not None else None)
                summary.setdefault('date_change_recoveries', []).append(recovery)
                save_summary()
                if not recovery.get('ok'):
                    _stop(summary,recovery.get('reason','date_change_resume_failed'))
                    return summary,2
                scene = observe_current(ctx, output/'live_takeover_reward_resumed',
                    adb=ctx.transition_probe.adb if ctx.transition_probe is not None else None)
            if (ctx.root/'session/ordinary_setup.json').is_file() and scene.get('source'):
                from scripts.larc_ordinary_entry import prepare_ordinary_entry
                entry=prepare_ordinary_entry(ctx,scene,output/'ordinary_entry')
                summary['ordinary_entry']=entry
                save_summary()
                if not entry.get('ok'):
                    if entry.get('normal_stop') is True:
                        summary.update(normal_stop=True,resource_status=entry.get('resource_status'),stop_message=entry.get('message'))
                        _stop(summary,entry['reason']);return summary,0
                    _stop(summary,entry['reason']);return summary,2
                if entry.get('changed'):
                    ctx.ordinary_career_opening = (ctx.ordinary_career_opening
                        or entry.get('new_career_started') is True)
                    scene=observe_current(ctx,output/'ordinary_entry_takeover',
                        adb=ctx.transition_probe.adb if ctx.transition_probe is not None else None)
            if (scene.get('cut_debut_race') or scene.get('ordinary_clock_retry')) and attachment.get('clock_retry_state'):
                scene['clock_retry_state'] = attachment['clock_retry_state']
            summary['live_takeover'] = dict(attachment, current_scene=scene)
            save_summary()
            if getattr(args,'_new_cycle_live_takeover',False) and scene.get('owner')=='unknown':
                summary['entry_message']='当前页面不能安全接手。请先进入与配置角色一致的凯旋门育成；资源确认页面请自行处理后再开始新一轮。'
                _stop(summary,'new_cycle_current_scene_unverified')
                save_summary()
                return summary,2
            if scene['owner'] == 'race' and ctx.allow_fixed_races:
                ready, reason = _run_fixed_race(ctx, output/'live_race', summary, save_summary,
                                               live_source=scene)
                if not ready:
                    _stop(summary, reason)
                    return summary, 2
        ledger_store = CareerGoalLedgerStore()
        if not ctx.ledger.exists():
            ledger_store.write_atomic(ctx.ledger, CareerGoalLedger.empty(ctx.run_id))
        ledger_store.load(ctx.ledger, expected_run_session_id=ctx.run_id)
        if ctx.recovery is not None:
            _atomic_write_json(output / "recovery.json", ctx.recovery)
            ctx.pending.unlink()
            summary["recovery_path"] = str(output / "recovery.json")
            save_summary()
        if ctx.fan_pending is not None:
            checkpoint_path=ctx.root/'session/larc_race_checkpoint.json'
            old_checkpoint=_read(checkpoint_path) if checkpoint_path.is_file() else {}
            receipt=_fan_race_receipt(ctx,old_checkpoint,ctx.fan_pending.get('turn_index'))
            if receipt is not None:
                ready, reason = _run_fan_race(ctx, ctx.fan_pending, output / "fan_race_resume",
                    summary, save_summary, commit_consumption, resume=True)
                if not ready:
                    _stop(summary, reason)
                    return summary, 2
            else:
                if old_checkpoint.get('entry_consumed') is True:
                    _stop(summary,'fan_race_confirmed_receipt_missing');return summary,2
                if (ctx.fan_pending.get('run_session_id')!=ctx.run_id or ctx.fan_pending.get('device')!=ctx.progress['device']
                        or ctx.fan_pending.get('turn_index')!=ctx.progress['next_turn']):
                    _stop(summary,'fan_race_pending_context_mismatch');return summary,2
                source,reason=_route_to_menu(ctx,output/'unsubmitted_fan_observation',summary,save_summary,observe_only=True)
                if reason!='ready_main_menu' or source is None:
                    _stop(summary,'fan_race_unsubmitted_handoff');return summary,2
                # Fresh main menu proves no supplemental race owns the page.
                # Retain the old checkpoint/report as evidence; remove only the intent.
                summary['unsubmitted_fan_pending']={'status':'cancelled_at_main_menu','pending':ctx.fan_pending,'source':source}
                ctx.pending.unlink();ctx.fan_pending=None;save_summary()
        checkpoint_path = ctx.root / "session/larc_race_checkpoint.json"
        checkpoint = _read(checkpoint_path) if checkpoint_path.exists() else None
        dialogue_race_resume=False
        if (checkpoint is not None and checkpoint.get('status')=='handed_off'
                and checkpoint.get('stop_reason')=='post_race_dialogue' and ctx.transition_probe is not None):
            from core.auto_trainer.race_route import RaceRoutePlanner
            try:
                image=ctx.transition_probe.adb.read_frame(deadline=monotonic()+1.)
                dialogue_race_resume=image is not None and RaceRoutePlanner._race_preview_action_points(image) is not None
            except (OSError,RuntimeError,AttributeError,TypeError):
                pass
        if checkpoint and checkpoint.get("fan_goal") is None and (checkpoint.get("status") != "handed_off" or dialogue_race_resume):
            exchange_entry_recovery=(checkpoint.get('status')=='blocked'
                and checkpoint.get('stop_reason')=='race_day_entry_postcondition_failed')
            checkpoint_steps = checkpoint.get("steps") or []
            catalog_error_resume = _catalog_read_error_resume(checkpoint,
                checkpoint_steps[-1].get("result", {}) if checkpoint_steps else {})
            fan_list_resume = _fan_shortfall_list_resume(checkpoint,
                checkpoint_steps[-1].get("result", {}) if checkpoint_steps else {})
            if (not ctx.allow_fixed_races or ctx.expected is not None
                    or not (fan_list_resume or catalog_error_resume or exchange_entry_recovery or dialogue_race_resume or _confirmed_result_repeat_resume(checkpoint) or (checkpoint.get("status") == "stopped"
                    and checkpoint.get("stop_reason") in {"max_steps_reached", "race_transition_no_progress_timeout", "no_progress_timeout", "action_safety_gate", "modal_confirm:unsupported",
                        "larc_adaptation_warning:confirmation_not_allowed", "race_list:selected_grade_not_g1",
                        "resource_prompt", "unsupported_screen:training_menu", "unsupported_screen:portrait_ui", "unsupported_screen:game_home", "race_list:enter_not_allowed", "race_day:enter_not_allowed", "wbc_hub:enter_not_allowed", "gur_race:enter_not_allowed", "goal_achievement_unverified"}))):
                _stop(summary, "race_checkpoint_requires_review")
                return summary, 2
            ready, reason = _run_fixed_race(ctx, output / "fixed_race_resume", summary, save_summary, resume=True)
            if not ready:
                _stop(summary, reason)
                return summary, 2
        adaptation_resume = _resume_submitted_adaptation(
            ctx, output / "submitted_adaptation_resume", summary, save_summary)
        if adaptation_resume is not None:
            ready, reason = adaptation_resume
            if not ready:
                _stop(summary, reason)
                return summary, 2
        parser = TrainingParser(use_mimo=False, recognition_mode="lightweight", larc_roster_path=ctx.roster)
        page_retries, handoff_budgets = {}, {}
        control_reobservations = {}  # Naming only; never an action or retry budget.
        recovered_arc = resume_arc_skill_learning(ctx, output / "arc_skill_completion_resume")
        if recovered_arc is not None:
            summary.setdefault("prerace_skills", []).append(recovered_arc)
            save_summary()
            if not recovered_arc.get("ok"):
                _stop(summary, recovered_arc.get("reason", recovered_arc.get("status", "arc_skills_stopped")))
                return summary, 2
        # An unsettled purchase remains owned even if a future preset disables
        # learning. Recover it before entering either career or cut navigation.
        completed_skills=resume_support_skill_completion(ctx,output/"support_skill_completion_resume")
        if completed_skills is not None:
            summary['support_skill_completion_recovery'],source,_=completed_skills
            reason='ready_main_menu'
            save_summary()
        else:
            source, reason = _route_to_menu(ctx, output / "entry", summary, save_summary,
                                            observe_only=ctx.expected is not None)
        home_preparation_pending = {}
        while source is not None:
            turn = ctx.progress["next_turn"]
            if current() is not None:
                current().turn = turn
                epoch = current().epoch
                current().checkpoint("turn_start")
                if current().epoch != epoch:
                    ctx.ss_sieve_player_takeover = True
                    source, reason = _route_to_menu(ctx, output / f"resume_{current().epoch}", summary, save_summary)
                    if source is None:
                        break
            home_preparation_started = monotonic()
            home_timing = home_preparation_pending.pop(turn, {
                "provider_seconds": 0., "cut_check_seconds": 0., "outing_prepare_seconds": 0.})
            home_preparation_carried = home_timing.pop("total_seconds", 0.)
            for attempt in range(2):
                suffix = (f"_page{page_retries[turn]}" if page_retries.get(turn) else "") + ("_retry" if attempt else "")
                provider_started = monotonic()
                provider = provide_main_menu_state(source, output / f"menu_{turn:03d}{suffix}.json",
                                                   turn_index=turn, scenario="larc")
                home_timing["provider_seconds"] += monotonic() - provider_started
                state = provider.get("state_context", {})
                if (provider.get("valid_for_training") is True
                        and state.get("scenario_state", {}).get("scenario") == "larc"
                        and provider.get("larc_period", {}).get("status") == "verified"):
                    break
                if attempt == 0:
                    # A newly entered home can still be fading in. Preserve the
                    # failed provider report and re-read one fresh frame, no tap.
                    sleep(1.0)
                    from core.auto_trainer.transition_wait import entry_page_handoff
                    import cv2
                    image = cv2.imread(str(source)) if Path(source).is_file() else None
                    changed_page = image is not None and entry_page_handoff(image, source) is not None
                    if changed_page and ctx.expected is None:
                        _await_late_career_page(ctx, source)
                    source, reason = _route_to_menu(ctx, output / f"menu_{turn:03d}{suffix}_retry",
                        summary, save_summary, observe_only=ctx.expected is not None or not changed_page, post_action=True)
                    if (source is None and reason == "race_day_main_menu"
                            and ctx.expected is None and ctx.allow_fixed_races):
                        # A fresh read-only retry can reveal the next forced
                        # race day. Resume its existing authorized owner rather
                        # than treating that ordinary page handoff as terminal.
                        source, reason = _route_to_menu(ctx,
                            output / f"menu_{turn:03d}{suffix}_race_handoff",
                            summary, save_summary, post_action=True)
                    if source is None:
                        break
            if source is None:
                break
            if (provider.get("valid_for_training") is not True
                    or state.get("scenario_state", {}).get("scenario") != "larc"
                    or provider.get("larc_period", {}).get("status") != "verified"):
                reason = "main_menu_state_unverified"
                summary['recognition_failure_source'] = {
                    'report_path': str(output / f"menu_{turn:03d}{suffix}.json"),
                    'turn_index': turn}
                break
            if ctx.expected is not None:
                if _menu_identity(state) != _menu_identity(ctx.expected["state_context"]):
                    reason = "expected_main_menu_state_mismatch"
                    break
                ctx.expected = None
            ctx.event_state = deepcopy(state)
            if getattr(ctx, "live_takeover_year1_adapt_recheck", False):
                _reconcile_live_takeover_career_continuity(ctx, provider, summary, save_summary)
            _record_career_fingerprint(ctx, provider)
            _manual_home_checkpoint(ctx, provider)
            if getattr(ctx,'cut_farming_hook',None) is not None:
                cut_check_started = monotonic()
                _drain_passive_events(ctx, summary,settle_cut=True)
                cut_report = ctx.cut_farming_hook.before_training(ctx, source, provider,
                    output / f'cut_status_{turn:03d}')
                home_timing["cut_check_seconds"] += monotonic() - cut_check_started
                summary.setdefault('cut_farming_checks', []).append(cut_report)
                if cut_report.get('stop_reason'):
                    summary.update(status='cut_farming_checkpoint', stop_reason=cut_report['stop_reason'])
                    reason = cut_report['stop_reason']
                    break
                if cut_report.get('status') == 'probed':
                    source = cut_report['source']
                    home_timing["total_seconds"] = home_preparation_carried + monotonic() - home_preparation_started
                    home_preparation_pending[turn] = home_timing
                    save_summary()
                    continue
                if cut_report.get('status') == 'continuation_cutoff_ready':
                    source = cut_report['source']
            else:
                from core.auto_trainer.larc_mei_unlock_policy import failed_mei_gamble, observe_mei_gamble_menu
                menu_check = observe_mei_gamble_menu(ctx, source, provider)
                if menu_check is not None:
                    summary['mei_unlock_result_check'] = menu_check
                    save_summary()
                mei_failure = failed_mei_gamble(ctx)
                if mei_failure is not None:
                    summary.update(
                        status='mei_unlock_failed',
                        stop_reason='mei_unlock_failed',
                        mei_unlock_failure=mei_failure,
                    )
                    reason = 'mei_unlock_failed'
                    save_summary()
                    break
                binding_path = ctx.root / 'session/ace_cycle_binding.json'
                binding_cfg = _read(binding_path) if binding_path.is_file() else None
                tf_cfg = binding_cfg.get('training_failure_restart') if isinstance(binding_cfg, dict) else None
                if (isinstance(binding_cfg, dict)
                        and binding_cfg.get('run_session_id') == ctx.run_id
                        and isinstance(tf_cfg, dict)
                        and tf_cfg.get('enabled') is True):
                    from core.auto_trainer.cut_training_failure import completed_training_failure, training_failure_should_restart
                    observed_tf = None
                    for nav in reversed(summary.get('route_reports', [])):
                        nav_path = nav.get('path') if isinstance(nav, dict) else None
                        if nav_path and Path(nav_path).is_file():
                            cand_tf = completed_training_failure(_read(nav_path), ctx.run_id)
                            if cand_tf is not None:
                                observed_tf = cand_tf
                                break
                    current_period = provider.get('larc_period', {}).get('value')
                    if observed_tf is not None and training_failure_should_restart(
                        observed_tf,
                        ignore_wisdom=bool(tf_cfg.get('ignore_wisdom', True)),
                        stop_at_senior_expedition=bool(tf_cfg.get('stop_at_senior_expedition', True)),
                        period=current_period,
                    ):
                        _write_json(ctx.root / 'session/ace_training_failure.json', {
                            'schema_version': 'larc.ace_training_failure.v1',
                            'run_id': ctx.run_id,
                            'endpoint': ctx.progress.get('device'),
                            'turn': turn,
                            'period': current_period,
                            'failure': observed_tf,
                        })
                        summary.update(
                            status='training_failure_restart',
                            stop_reason='training_failure_restart',
                            training_failure_event=observed_tf,
                        )
                        reason = 'training_failure_restart'
                        save_summary()
                        break
            continuation = getattr(ctx, 'continuation_runtime', None)
            if continuation is not None:
                ctx.continuation_return_menu = lambda folder: _route_to_menu(ctx, folder, summary, save_summary)
                for navigation in summary['route_reports']:
                    path = navigation.get('path')
                    if path and Path(path).is_file():
                        continuation.observe_report(_read(path))
                for race_rec in summary.get('race_reports') or []:
                    path = race_rec.get('path')
                    if path and Path(path).is_file():
                        continuation.observe_report(_read(path))
                continuation_result = continuation.before_home(source, provider,
                    output / f'continuation_{turn:03d}')
                summary.setdefault('continuation_checks', []).append(continuation_result)
                save_summary()
                if continuation_result.get('stop_reason'):
                    summary.update(status='handoff' if continuation_result['stop_reason']=='continuation_handoff' else 'continuation_checkpoint',
                        stop_reason=continuation_result['stop_reason'])
                    reason = continuation_result['stop_reason']
                    break
                if continuation_result.get('status') in {'recollected', 'reobserve'}:
                    if continuation_result.get('source'):
                        source = continuation_result['source']
                    else:
                        source, reason = _route_to_menu(ctx, output / f'continuation_return_{turn}', summary, save_summary)
                    continue
            stop_year = getattr(args, "stop_after_year", None)
            observed_year = provider["larc_period"].get("value", {}).get("year_index")
            if stop_year is not None and type(observed_year) is int and observed_year > stop_year:
                summary.update(status="year_checkpoint", stop_reason="year_checkpoint",
                               checkpoint_period=provider["larc_period"]["value"],
                               checkpoint_state_path=str(output / f"menu_{turn:03d}{suffix}.json"))
                break
            if summary["consumed_turns_this_run"] >= args.max_actions:
                summary.update(status="batch_limit_reached", stop_reason="batch_limit_reached")
                break
            _record_missed_sieve_checkpoints(ctx, source, provider, summary)
            sieve_config = _ss_sieve_config(ctx, 'year1_end')
            sieve_ready_evidence = None
            if sieve_config is not None:
                sieve_evidence = _ss_sieve_year1_home(ctx, source, provider)
                if sieve_evidence is not None:
                    from core.auto_trainer.larc_ss_sieve import needs_ready_count
                    if needs_ready_count('year1_end', sieve_evidence['full5_ss'], sieve_config):
                        sieve_ready_evidence = sieve_evidence
                    else:
                        sieve_stop = _ss_sieve_dispatch(ctx, sieve_evidence, summary)
                        if sieve_stop:
                            summary.update(status='continuation_checkpoint', stop_reason=sieve_stop)
                            reason = sieve_stop
                            break
            from core.auto_trainer.larc_ai_nodes import expedition_checkpoint
            ai_checkpoint=expedition_checkpoint(ctx,provider)
            if ai_checkpoint is not None and not ai_checkpoint.get('cached'):
                summary.setdefault('ai_checkpoints',[]).append(ai_checkpoint);save_summary()
            _manual_home_checkpoint(ctx, provider)
            deck_started = monotonic()
            deck_report, source, provider = prepare_deck_inspection(ctx, source, provider,
                output / f"deck_inspect_{turn:03d}", cut_mode=(_cut_screening(ctx) and not _continuation_enabled(ctx)))
            if deck_report is not None:
                home_timing["deck_inspect_seconds"] = home_timing.get("deck_inspect_seconds", 0.) + (monotonic() - deck_started)
                summary.setdefault("deck_inspections", []).append({"turn_index": turn, **deck_report})
                save_summary()
                if source is None:
                    source, reason = _route_to_menu(ctx, output / f"deck_inspect_{turn:03d}_recover", summary, save_summary)
                    continue
                if deck_report.get("visited"):
                    state = provider["state_context"]
                    ctx.event_state = deepcopy(state)
            startup, source, provider = prepare_support_skills(ctx,source,provider,
                output/f"support_skills_{turn:03d}",cut_mode=_cut_screening(ctx))
            if startup is not None:
                summary.setdefault("support_skill_startup",[]).append({"turn_index":turn,**startup})
                save_summary()
                if startup.get("visited"):
                    continue # New skill Pt and actual training previews; no turn consumed.
            if ctx.allow_adaptations:
                if getattr(ctx, "live_takeover_year1_adapt_recheck", False):
                    observed_period = provider.get("larc_period") or {}
                    observed_value = observed_period.get("value") or {}
                    if observed_period.get("status") == "verified":
                        if observed_value.get("year_index") == 1:
                            _clear_stale_adaptations_for_year1_takeover(ctx, summary, save_summary)
                        else:
                            ctx.live_takeover_year1_adapt_recheck = False
                phase = select_larc_adaptation_phase(provider["larc_period"],
                    goal=load_goal_config(ctx.root / "goal.json"))
                if phase:
                    _manual_home_checkpoint(ctx, provider)
                    ready, executed, reason = _ensure_adaptation(
                        ctx, phase, output / f"adaptation_{phase}", summary, save_summary)
                    if not ready:
                        break
                    if executed:
                        source, reason = _route_to_menu(ctx, output / f"adaptation_{phase}_after", summary, save_summary)
                        continue  # The pre-upgrade provider state is no longer current.
            if ctx.allow_fixed_races and not _cut_screening(ctx):
                from core.auto_trainer.larc_custom_race import due_custom_race, record_custom_race_outcome
                current_goal = load_goal_config(ctx.root / "goal.json")
                custom_spec = due_custom_race(ctx.root, current_goal, provider["larc_period"])
                if custom_spec is not None:
                    _manual_home_checkpoint(ctx, provider)
                    custom_race_id = str(custom_spec.get("race_id") or custom_spec.get("id"))
                    safe_race_tag = re.sub(r"[^A-Za-z0-9_.-]+", "_", custom_race_id)
                    custom_idx = len(summary.setdefault("custom_race_attempts", []))
                    custom_out = output / f"custom_race_{turn:03d}_{safe_race_tag}_{custom_idx}"
                    race_report, race_code = run_larc_race_route(
                        run_root=ctx.root, output_dir=custom_out, adb_port=ctx.port, max_steps=24,
                        custom_race=custom_spec, safety_analyzer=getattr(ctx, "screen_reader", None))
                    from scripts.larc_race_transport import race_timing_summary
                    summary["race_reports"].append({
                        "path": str(custom_out / "report.json"), "code": race_code,
                        "reason": str(race_report.get("stop_reason", "custom_race_stopped")),
                        "custom_race": custom_spec, "custom_race_outcome": race_report.get("custom_race_outcome"),
                        "timing": race_timing_summary(race_report),
                    })
                    summary["custom_race_attempts"].append({
                        "turn_index": turn, "race_id": custom_race_id,
                        "larc_ordinal": custom_spec["larc_ordinal"],
                        "outcome": race_report.get("custom_race_outcome"),
                        "code": race_code,
                    })
                    _record_race_executor_error(summary, race_report, race_code)
                    save_summary()
                    if race_code == 0 and race_report.get("custom_race_outcome") == "completed":
                        record_custom_race_outcome(
                            ctx.root, ordinal=custom_spec["larc_ordinal"], race_id=custom_race_id,
                            status="completed", reason=str(race_report.get("stop_reason")), turn_index=turn,
                            extra={"report_path": str(custom_out / "report.json")})
                        row = {
                            "turn_index": turn, "output": str(custom_out), "kind": "custom_race",
                            "custom_race": custom_spec, "policy_version": policy_version(current_goal),
                            "policy_branch": policy_branch(current_goal), "before": _menu_identity(state),
                            "turn_consumed": False,
                        }
                        summary["turns"].append(row)
                        commit_consumption(row, {
                            "kind": "custom_race", "race_id": custom_race_id,
                            "larc_ordinal": custom_spec["larc_ordinal"],
                            "report_path": str(custom_out / "report.json"),
                        })
                        source, reason = _route_to_menu(
                            ctx, output / f"custom_race_{turn:03d}_after", summary, save_summary, post_action=True)
                        continue
                    if race_code == 0 and race_report.get("custom_race_outcome") == "skipped_unavailable":
                        record_custom_race_outcome(
                            ctx.root, ordinal=custom_spec["larc_ordinal"], race_id=custom_race_id,
                            status="skipped_unavailable", reason="race_unavailable_or_locked_on_list", turn_index=turn,
                            extra={"report_path": str(custom_out / "report.json")})
                        source, reason = _route_to_menu(
                            ctx, output / f"custom_race_{turn:03d}_reobserve", summary, save_summary, observe_only=True)
                        continue
                    reason = str(race_report.get("stop_reason", "custom_race_stopped"))
                    _stop(summary, reason)
                    break
            retry = ctx.growth_recollections.get(turn, 0)
            resume_suffix = f"_resume_{current().epoch}" if current() is not None and current().epoch else ""
            page_suffix = f"_page{page_retries[turn]}" if page_retries.get(turn) else ""
            turn_root = output / (f"turn_{turn:03d}" + (f"_growth_{retry}" if retry else "") + resume_suffix + page_suffix)
            turn_root = _reobserved_turn_root(turn_root, control_reobservations.get(turn, 0))
            observation = ctx.menu_observation
            observed = observation.get("result", {})
            source_sha = observed.get("frame_safety", {}).get("source_image_sha256")
            fan_goal = None
            fan_ss_plan = None
            menu_text = observed.get("decision", {}).get("evidence", {}).get("screen_text", {}).get("normalized_text", "")
            if (observation.get("screenshot_path") == source and source_sha
                    and source_sha == provider.get("source", {}).get("sha256")
                    and provider.get("source", {}).get("path") == source):
                fan_goal = read_larc_fan_goal(
                    menu_text,
                    remaining_turns=state.get("remaining_turns"), source_path=source,
                    source_sha256=source_sha, run_session_id=ctx.run_id, turn_index=turn)
            if fan_goal is not None:
                fan_ss_plan = plan_ss_before_fan_race(fan_goal, menu_text, provider["larc_period"],
                    growth_observation=state.get('scenario_state',{}).get('larc_growth_observation'))
            outing_started = monotonic()
            _manual_home_checkpoint(ctx, provider)
            try:
                outing, source, provider = prepare_mei_outing(ctx, source, provider, turn_root / "outing_inspection")
            except MeiOutingMenuHandoff as handoff:
                home_timing['outing_prepare_seconds']+=monotonic()-outing_started
                home_timing['total_seconds']=home_preparation_carried+monotonic()-home_preparation_started
                home_preparation_pending[turn]=home_timing
                summary.setdefault('outing_inspection_handoffs',[]).append({
                    'turn_index':turn,'report_path':handoff.report_path,
                    'execution_reason':handoff.report['execution_reason'],'screen':'main_menu'})
                save_summary()
                source,reason=_route_to_menu(ctx,turn_root/'outing_inspection_replan',summary,save_summary)
                control_reobservations[turn]=control_reobservations.get(turn,0)+1
                continue
            except MeiOutingEventHandoff as handoff:
                home_timing["outing_prepare_seconds"] += monotonic() - outing_started
                home_timing["total_seconds"] = home_preparation_carried + monotonic() - home_preparation_started
                home_preparation_pending[turn] = home_timing
                summary.setdefault("outing_inspection_handoffs", []).append({
                    "turn_index": turn, "report_path": handoff.report_path,
                    "stage": handoff.report.get("handoff_stage"), "screen": "event_choice"})
                save_summary()
                # The ordinary route/event owner chooses the event. Re-enter
                # this same turn from its returned home, without reusing the
                # inspection directory or a pre-event training decision.
                source, reason = _route_to_menu(ctx, turn_root / "outing_event_after",
                    summary, save_summary, post_action=True)
                control_reobservations[turn] = control_reobservations.get(turn, 0) + 1
                continue
            home_timing["outing_prepare_seconds"] += monotonic() - outing_started
            state = provider["state_context"]
            # Outing inspection can return a new menu frame. Rebuild this
            # same-turn plan from that existing observation, without recapture.
            if fan_ss_plan is not None and fan_ss_plan["source"]["path"] != source:
                fresh = ctx.menu_observation.get("result", {})
                menu_text = fresh.get("decision", {}).get("evidence", {}).get("screen_text", {}).get("normalized_text", "")
                fresh_sha = fresh.get("frame_safety", {}).get("source_image_sha256")
                fan_goal = (read_larc_fan_goal(menu_text, remaining_turns=state.get("remaining_turns"),
                    source_path=source, source_sha256=fresh_sha, run_session_id=ctx.run_id, turn_index=turn)
                    if ctx.menu_observation.get("screenshot_path") == source
                    and fresh_sha == provider.get("source", {}).get("sha256") else None)
                fan_ss_plan = plan_ss_before_fan_race(fan_goal, menu_text, provider["larc_period"],
                    growth_observation=state.get('scenario_state',{}).get('larc_growth_observation'))
            row = {"turn_index": turn, "output": str(turn_root),
                   "policy_version": policy_version(load_goal_config(ctx.root / "goal.json")),
                   "policy_branch": policy_branch(load_goal_config(ctx.root / "goal.json")), "before": _menu_identity(state),
                   "turn_consumed": False}
            row["home_preparation"] = {
                **{key: round(value, 4) for key, value in home_timing.items()},
                "total_seconds": round(home_preparation_carried + monotonic() - home_preparation_started, 4),
                "scope": "after_home_handoff_before_training_pipeline; includes_retries_and_navigation",
            }
            if fan_ss_plan is not None:
                row.update(fan_goal=fan_goal, fan_ss_plan=fan_ss_plan)
            observation = ctx.menu_observation
            result = observation.get("result", {})
            source_sha = result.get("frame_safety", {}).get("source_image_sha256")
            supporter_goal = None
            if (observation.get("screenshot_path") == source and source_sha
                    and source_sha == provider.get("source", {}).get("sha256")):
                supporter_goal = read_larc_supporter_goal(
                    result.get("decision", {}).get("evidence", {}).get("screen_text", {}).get("normalized_text", ""),
                    remaining_turns=state.get("remaining_turns"), source_path=source,
                    source_sha256=source_sha, run_session_id=ctx.run_id, turn_index=turn)
            if supporter_goal is not None:
                row["supporter_goal"] = supporter_goal
            summary["turns"].append(row)
            before_ss = set(_read(ctx.roster).get("ss_executions", []))
            outing_session_path = ctx.root / "session/larc_friend_outing.json"
            before_outing = _read(outing_session_path).get("receipts", []) if outing_session_path.is_file() else []
            _manual_home_checkpoint(ctx, provider)
            _atomic_write_json(ctx.pending, {"run_session_id": ctx.run_id, "turn_index": turn,
                                             "output": str(turn_root)})
            save_summary()
            argv = ["--goal-config", str(ctx.root / "goal.json"), "--output-root", str(turn_root / "capture"),
                    "--actual-group-id", f"t{turn:03d}_{uuid.uuid4().hex[:6]}", "--run-session-id", ctx.run_id,
                    "--turn-index", str(turn), "--source-state-key", f"{ctx.run_id}_turn{turn:03d}",
                    "--operator-id", "larc-autonomy", "--state-context-provider", "main-menu-png",
                    "--main-menu-screenshot-path", str(source), "--start-screen", "main-menu",
                    "--settle-seconds", "0.25",
                    "--adb-port", str(ctx.port), "--transition-session-json", str(ctx.route),
                    "--skip-session-json", str(ctx.skip), "--capture-live", "--capture-execute",
                    "--capture-confirm-token", "CAPTURE_UG_PARENT_LIVE_TABS",
                    "--prefer-larc-ss", "--allow-partial-live-sidecar",
                    "--initialize-larc-reward-cycles",
                    "--run-dir", str(turn_root / "decision"), "--mode", "live",
                    "--max-turns", "1", "--execute-training-confirm", "--training-confirm-token", "UG_PARENT_AUTOTRAINER_SANDBOX"]
            try:
                turn_args = pipeline_args(argv)
                turn_args._main_menu_provider_report = provider
                turn_args._larc_history_owner = 'autonomous'
                turn_args._safety_analyzer = ctx.screen_reader
                last_purchase = getattr(ctx, "last_training_purchase", None)
                if isinstance(last_purchase, dict) and last_purchase.get("turn") == turn:
                    turn_args._larc_last_training_purchase = dict(last_purchase)
                from core.auto_trainer.larc_joint_career.session import current_marker
                career_main = current_marker(ctx, turn)
                if career_main is not None:
                    turn_args._larc_career_joint_main = career_main
                sieve_capture = {}
                if sieve_ready_evidence is not None:
                    sieve_capture['larc_ss_sieve_pre_action'] = lambda capture: _ss_sieve_from_capture(
                        ctx, turn_args, capture, sieve_config, sieve_ready_evidence, summary)
                report, code = run_pipeline(turn_args, training_parser=parser,
                    **sieve_capture,
                    **({"larc_fan_plan": fan_ss_plan} if fan_ss_plan is not None else {}),
                    **({"larc_friend_outing": outing} if outing is not None else {}),
                    **({"larc_supporter_goal": supporter_goal} if supporter_goal is not None else {}),
                    **({"larc_pre_action": lambda captured: _training_growth(ctx, captured, menu_text,
                        turn_root / "growth", summary, save_summary)} if ctx.allow_adaptations else {}))
            except ReplanTurn:
                # The action executor has sent no consuming input. Discard its
                # old choice and re-enter normal capture/decision from the UI.
                row["control_interrupted_before_action"] = True
                control_reobservations[turn] = control_reobservations.get(turn, 0) + 1
                ctx.pending.unlink(missing_ok=True)
                source, reason = _route_to_menu(ctx, turn_root / "control_resume", summary, save_summary)
                continue
            except Exception as exc:
                _atomic_write_json(turn_root / "pipeline_exception.json", {
                    "error": f"{type(exc).__name__}:{exc}", "turn_index": turn,
                    "run_session_id": ctx.run_id,
                })
                # SS is persisted immediately by its executor, before later route work.
                # Recover only that explicit receipt; never infer a training action.
                new_ss = [entry["receipt"] for entry in _read(ctx.roster).get("ss_execution_participants", [])
                          if entry.get("source_sha256") not in before_ss
                          and _valid_ss_receipt(entry.get("receipt", {}), ctx, turn)]
                recovered_outing = _new_persisted_outing(ctx, turn, before_outing)
                if new_ss and recovered_outing is not None:
                    raise ValueError("multiple_consuming_action_receipts") from exc
                if recovered_outing is not None:
                    row.update(kind="outing", execution=recovered_outing)
                    commit_consumption(row, recovered_outing)
                elif len(new_ss) == 1:
                    row["kind"] = "ss"
                    commit_consumption(row, new_ss[0])
                if recovered_outing is not None or len(new_ss) == 1:
                    row["post_action_exception_warning"] = f"{type(exc).__name__}:{exc}"
                    ctx.pending.unlink(missing_ok=True)
                    save_summary()
                    source, reason = _route_to_menu(ctx, turn_root / "after_observation_error",
                        summary, save_summary, post_action=True)
                    continue
                raise
            _atomic_write_json(turn_root / "pipeline_report.json", {"code": code, "report": report}, buffered_diagnostic=True)
            row.update(pipeline_status=report.get("status"), pipeline_code=code)
            _record_pipeline_growth_failure(summary, row, report, turn)
            if code == 0 and report.get('status') == 'ss_sieve_return_home' and report.get('turn_consumed') is False:
                source, reason = _ss_sieve_return_home(ctx, turn_root, report['ss_sieve_evidence'],
                    summary, save_summary)
                if source is None:
                    break
                continue
            if (report.get('control_boundary')=='larc_ai_pause'
                    or (report.get('stages',{}).get('live_loop') or {}).get('control_boundary')=='larc_ai_pause'):
                raise LarcAIPause({'reason':'training_ai_unavailable'})
            if code == 0 and report.get("status") in {"larc_growth_recollect", "larc_ss_information_recollect"}:
                ctx.pending.unlink()
                if report.get("status") == "larc_growth_recollect":
                    ctx.growth_recollections[turn] = retry + 1
                    recollect_dir = "growth_after"
                else:
                    row["ss_information_recollect"] = True
                    recollect_dir = "ss_information_after"
                source, reason = _route_to_menu(ctx, turn_root / recollect_dir, summary, save_summary)
                continue  # Collect fresh previews after purchases or page recovery.
            kind, receipt, failure = _action_result(report, ctx, turn)
            if kind is None:
                recovered_outing = _new_persisted_outing(ctx, turn, before_outing)
                if recovered_outing is not None:
                    kind, receipt, failure = "outing", recovered_outing, "mei_outing_post_action_failed"
            if kind is None:
                cut_hook=getattr(ctx,'cut_farming_hook',None)
                if (cut_hook is not None and code==0
                        and callable(getattr(cut_hook,'observe_supporter_deadline',None))
                        and cut_hook.observe_supporter_deadline(ctx,report)):
                    # No consuming action was selected. Return through the
                    # normal page owner, then check cut before authorizing the
                    # existing discard route; never abandon on the SS preview.
                    row['supporter_deadline']=report['goal_deadline']
                    ctx.pending.unlink(missing_ok=True)
                    save_summary()
                    source,reason=_route_to_menu(ctx,turn_root/'supporter_deadline_home',summary,save_summary)
                    continue
                handoff = pipeline_page_handoff(report)
                if handoff is not None:
                    if outing_replan_handoff(report):
                        replan=accept_outing_replan(ctx,report)
                        if replan is None:
                            reason='mei_outing_replan_unverified'
                            _record_terminal_pipeline_failure(summary,row,report,code)
                            break
                        row['execution_reason']=replan
                        ctx.pending.unlink(missing_ok=True)
                        save_summary()
                        # Re-enter the original home/identity owner. This is not
                        # a training-entry attempt and spends no 30s page budget.
                        source,reason=_route_to_menu(ctx,turn_root/'outing_replan',summary,save_summary)
                        control_reobservations[turn]=control_reobservations.get(turn,0)+1
                        continue
                    import cv2
                    row["page_handoff"] = handoff
                    ctx.pending.unlink(missing_ok=True)
                    budget = handoff_budgets.setdefault(turn, _career_transition_budget())
                    frame_path = handoff.get("source_path")
                    frame = cv2.imread(str(frame_path)) if frame_path and Path(frame_path).is_file() else None
                    budget.observe(image=frame)
                    budget_exhausted = budget.expired
                    if budget_exhausted or page_retries.get(turn, 0) >= 30:
                        reason = "training_entry_no_progress_timeout"
                        _record_wait_stop(ctx, summary, budget, reason, turn_root / 'pipeline.json',
                            surface=handoff.get('surface'), owner='training_entry',
                            trigger='budget_expired' if budget_exhausted else 'retry_limit',
                            retry_count=page_retries.get(turn, 0))
                        break
                    page_retries[turn] = page_retries.get(turn, 0) + 1
                    if frame_path and Path(frame_path).is_file():
                        _await_late_career_page(ctx, frame_path)
                    source, reason = _route_to_menu(ctx, turn_root / "page_changed", summary, save_summary, post_action=True)
                    continue  # Discard the old state and training choice; read the actual home again.
                ctx.pending.unlink()
                execution = report.get("stages", {}).get("live_loop", {}).get("execution", {})
                retry_reason = _pre_action_reading_retry_reason(report, page_retries.get(turn, 0))
                if retry_reason is not None:
                    # These stages precede every consuming action. A single
                    # bad capture/reading does not terminate the whole career;
                    # return through the normal UI owner and try a fresh read.
                    page_retries[turn] = page_retries.get(turn, 0) + 1
                    row["pre_action_reading_retry"] = retry_reason
                    source, reason = _route_to_menu(ctx, turn_root / "reading_retry",
                        summary, save_summary)
                    continue
                reason = str(execution.get("reason") or report.get("status", "pipeline_did_not_execute"))
                _record_terminal_pipeline_failure(summary, row, report, code)
                break
            row.update(kind=kind, execution=receipt)
            # Keep the raw execution even if persisting its route receipt fails.
            _atomic_write_json(turn_root / "execution.json", receipt)
            if kind in {"train", "rest", "normal_outing"}:
                recorder = _record_training_route_receipt if kind == "train" else _record_rest_route_receipt
                route_receipt = recorder(args=SimpleNamespace(route_transition_json=str(ctx.route),
                                                              run_session_id=ctx.run_id), execution=receipt)
                _atomic_write_json(turn_root / "route_receipt.json", route_receipt)
            commit_consumption(row, receipt)
            if getattr(args, "training_records", None) == "keep":
                from core.auto_trainer.training_review import archive_training_turn
                try:
                    row["training_review"] = archive_training_turn(ctx.root, row, report)
                except (OSError, ValueError, KeyError) as exc:
                    row["training_review_warning"] = str(exc)
            if failure and failure not in {"ss_post_action_failed", "mei_outing_post_action_failed"}:
                reason = failure
                break
            ctx.pending.unlink()
            if failure or code or report.get("is_valid") is not True:
                # The confirmed consuming receipt is already persisted above.
                # A failed post-animation observation is not permission to
                # replay it, nor a reason to kill the whole run. Observe the
                # next actual page through the existing bounded route owner.
                row["post_action_observation_warning"] = failure or str(report.get("status"))
                save_summary()
            source, reason = _route_to_menu(ctx, turn_root / "after", summary, save_summary,
                                            post_action=kind in {"train", "rest", "ss", "outing", "normal_outing"})
            if args.training_records == "discard" and source is not None and reason == "ready_main_menu":
                try:
                    from core.auto_trainer.training_review import discard_consumed_training_images
                    row["training_image_cleanup"]=discard_consumed_training_images(ctx.root,row)
                    if row["training_image_cleanup"].get("removed",0)>0:
                        parser.refresh_larc_roster(ctx.run_id)
                except Exception as exc:
                    row["training_image_cleanup_warning"]=type(exc).__name__
                save_summary()
            if (summary["status"] == "running" and summary["consumed_turns_this_run"] >= args.max_actions
                    and reason in {"race_day_main_menu", "batch_limit_reached"}):
                summary.update(status="batch_limit_reached", stop_reason="batch_limit_reached")
                break
        if summary["status"] == "running":
            _stop(summary, reason)
    except LarcAIPause as exc:
        from core.auto_trainer.larc_ai_nodes import pause_summary
        ctx.pending.unlink(missing_ok=True)
        pause_summary(current(),summary,exc,save_summary)
    except ResumeFromCurrentPage:
        summary.update(status="reattach", stop_reason="player_resume_current_page")
    except RunStopped as exc:
        summary.update(status="stopped", stop_reason=exc.reason, stopped_by_control=True)
        if exc.reason == "manual_final_arc_finish_handoff":
            from core.auto_trainer.larc_manual_handoff import snapshot as manual_handoff_snapshot
            handoff = manual_handoff_snapshot(ctx.root)
            if (handoff.get("status") == "handed_off" and handoff.get("terminal") is True
                    and handoff.get("reason") == exc.reason):
                # The configured final-Arc handoff ends script ownership, not
                # the career itself. Keep actual control stops as failures.
                summary.update(status="handoff", handoff="manual", stopped_by_control=False)
    except MeiOutingInspectionError as exc:
        _record_outing_inspection_failure(summary, exc)
    except Exception as exc:
        from core.auto_trainer.stop_screenshot_evidence import safe_capture_failure
        failure=safe_capture_failure(getattr(exc,'capture_failure',None)or getattr(ctx,'capture_failure',None))
        stop_reason = (
            "capture_failed"
            if failure and str(exc) in {"live_takeover_capture_failed", "live_takeover_adb_connect_failed"}
            else "execution_exception"
        )
        _stop(summary, stop_reason)
        err_payload = None
        try:
            from core.auto_trainer.runner_error_diagnostics import record_runner_error
            err_payload = record_runner_error(
                ctx.root,
                exc,
                reason=stop_reason,
                mode="career" if getattr(ctx, "cut_farming_hook", None) is None else "cut",
                run_id=ctx.run_id,
            )
        except Exception:
            err_payload = None
        safe_msg = _sanitize_error_message(exc, ctx)
        if err_payload and err_payload.get("location") and err_payload.get("line"):
            summary["error"] = f"{type(exc).__name__}@{err_payload['location']}:{err_payload['line']}:{safe_msg}"
        else:
            summary["error"] = f"{type(exc).__name__}:{safe_msg}"
        if failure:summary['capture_failure']=failure
    finally:
        # Freeze the already observed frame before closing probes/journals.
        # Submission never captures the user's later game state.
        stopped_frame = stop_frames.freeze() if stop_frames is not None else None
        if stop_frames is not None:
            stop_frames.close()
        probe = getattr(ctx, "transition_probe", None)
        if probe is not None:
            probe.close()
        journal = getattr(ctx, "passive_events", None)
        if journal is not None:
            journal.close()
            _drain_passive_events(ctx, summary)
        # Keep the failed reader's bound frame before disposable images go.
        # Reporting never alters this segment's stop/resume/abandon decision.
        if (args.execute and getattr(ctx, 'cut_farming_hook', None) is None
                and summary.get('stop_reason') != 'ss_sieve_confirmed_failure'
                and not (summary.get('stop_reason') == 'continuation_gate_failed'
                         and (ctx.root / 'session/ace_continuation_failure.json').is_file())):
            summary['stop_diagnostic']={'status':'unavailable','run_id':ctx.run_id,
                'segment_id':output.name,'reason':summary.get('stop_reason'),
                'stop_recorded_at':datetime.now(timezone.utc).isoformat()}
            try:
                from core.auto_trainer.cut_stop_diagnostic import save_ordinary_stop_diagnostic
                from core.auto_trainer.recognition_failure_archive import archive_abnormal_stop
                summary['stop_diagnostic']=save_ordinary_stop_diagnostic(ctx.root,ctx.port,summary,
                    last_game_frame=stopped_frame or getattr(ctx,'last_game_frame',None),
                    capture_failure=summary.get('capture_failure')or getattr(ctx,'capture_failure',None))
                if summary['stop_diagnostic'].get('status')in {'ready','unavailable'}:
                    summary['abnormal_stop_archive']=archive_abnormal_stop(ctx.root,
                        {'status':'route_failed','stop':{'reason':summary.get('stop_reason'),'run_id':ctx.run_id}},summary=summary)
            except Exception as error:
                summary['stop_diagnostic'].update(status='unavailable',error=type(error).__name__,
                    capture_error_reason='diagnostic_save_failed')
        try:
            from core.auto_trainer.recognition_failure_archive import archive_segment_failure, complete_run_feedback
            summary['final_progress'] = deepcopy(ctx.progress)
            summary['recognition_failure_archive'] = archive_segment_failure(ctx.root, summary)
            if (summary.get('status') == 'completed' and summary.get('career_complete') is True
                    and summary.get('completion_scope') == 'normal_settlement'):
                complete_run_feedback(ctx.root, 'completed')
            elif summary.get('stopped_by_control') is True:
                complete_run_feedback(ctx.root, 'operator_stop')
        except Exception as error:
            summary['recognition_failure_archive'] = {'status': 'archive_unavailable', 'error': type(error).__name__}
        if (getattr(args, 'ordinary_career_opening', False) is True and args.execute
                and summary.get('stop_reason') == 'career_transition_no_progress_timeout'):
            try:
                from scripts.larc_career_freeze_recovery import friendship_freeze_candidate, save_friendship_freeze_proof
                # The ordinary SieveCycle consumes this lightweight receipt
                # after the segment exits; working PNG retention is unchanged.
                if friendship_freeze_candidate(ctx.root, summary):
                    summary['friendship_freeze_candidate'] = True
                    freeze_proof = save_friendship_freeze_proof(ctx.root, summary)
                    if freeze_proof is not None:
                        summary['friendship_freeze_proof'] = freeze_proof
            except Exception as error:
                summary['friendship_freeze_proof_warning'] = type(error).__name__
        if getattr(args, "training_records", "keep") == "discard":
            from core.auto_trainer.training_review import discard_completed_training_images
            try:
                summary["working_training_images_removed"] = discard_completed_training_images(ctx.root, summary["turns"])
            except (OSError, ValueError, KeyError) as exc:
                summary["training_cleanup_warning"] = str(exc)
        if (getattr(args,"training_records",None)=="discard"
                and summary.get("status")=="completed" and summary.get("career_complete") is True
                and summary.get("completion_scope")=="normal_settlement"):
            try:
                from core.auto_trainer.pacer_storage import maintain
                summary["completed_image_retention"]=maintain(
                    Path(__file__).resolve().parents[1],_completed_run=ctx.root)
            except Exception as error:
                summary["completed_image_retention"]={"errors":1,"warning":type(error).__name__}
        if current() is not None and not getattr(args,'_keep_run_control',False):
            current().finish()
        _notify_career_outcome(ctx, summary)
        save_summary(final=True)
    return summary, 0 if summary["status"] in {"batch_limit_reached", "completed", "year_checkpoint", "handoff"} else 2


def main(argv=None):
    summary, code = run(parse_args(argv))
    print(json.dumps(summary, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
