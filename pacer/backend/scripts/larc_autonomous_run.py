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

from scripts.larc_autonomous_run_parts.lifecycle import run_segment as _run_segment

_hooks = _ModuleHooks(globals())
_segment_bindings = _ModuleHooks(globals())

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
    parser.add_argument("--d1-startup-only",action="store_true",help="Use configured D1 driver only for mid-career support activation")
    parser.add_argument("--no-terminal-skills", action="store_true", help="Hand over the ending, keeping race-day skill settings")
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
                          prerace_skill_enabled=not getattr(args, "d1_startup_only", False),
                          terminal_skill_enabled=(args.d1_skill_root is not None and not getattr(args, "d1_startup_only", False)
                                                  and not getattr(args, "no_terminal_skills", False)),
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
    ctx.factor_plan = None
    panel_path = root / "session/umaa_panel_options.json"
    if ctx.terminal_skill_enabled and panel_path.is_file():
        from core.larc_factor_plan import automatic_factor_plan
        ctx.factor_plan = automatic_factor_plan(json.loads(panel_path.read_text(encoding="utf-8-sig")))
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
    if getattr(args, 'execute', False):
        from core.career_execution_guard import reject_unsupported, require_run
        if getattr(args, '_cut_farming_hook', None) is not None:
            reject_unsupported()
        require_run(args.run_root)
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
    return _run_segment(_segment_bindings, args)


def _training_failure_restart(ctx, provider, turn, summary, save_summary):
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
            _atomic_write_json(ctx.root / 'session/ace_training_failure.json', {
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
            return reason


def _classic_arc_loss_restart(ctx, provider, turn, summary, save_summary):
    binding_path = ctx.root / 'session/ace_cycle_binding.json'
    binding_cfg = _read(binding_path) if binding_path.is_file() else None
    if (not isinstance(binding_cfg, dict)
            or binding_cfg.get('run_session_id') != ctx.run_id
            or binding_cfg.get('abandon_on_classic_arc_loss') is not True):
        return None
    current_period = (provider.get('larc_period') or {}).get('value') or {}
    year, month = current_period.get('year_index'), current_period.get('month')
    if not (type(year) is int and type(month) is int
            and ((year == 2 and month >= 10) or (year == 3 and month == 1))):
        return None
    from core.auto_trainer.larc_classic_arc_result import extract_classic_arc_result, load_classic_arc_result
    arc_res = load_classic_arc_result(ctx.root, ctx.run_id)
    if arc_res is None:
        for collection in ('race_reports', 'route_reports'):
            for rec in reversed(summary.get(collection) or []):
                rec_path = rec.get('path') if isinstance(rec, dict) else None
                if rec_path and Path(rec_path).is_file():
                    cand = extract_classic_arc_result(_read(rec_path), read_roi=True, context_period=current_period)
                    if isinstance(cand, dict) and cand.get('race_id') == 'classic_arc':
                        arc_res = cand
                        break
            if arc_res is not None:
                break
    if isinstance(arc_res, dict) and arc_res.get('race_id') == 'classic_arc' and arc_res.get('won') is False:
        _atomic_write_json(ctx.root / 'session/ace_classic_arc_loss.json', {
            'schema_version': 'larc.ace_classic_arc_loss.v1',
            'run_id': ctx.run_id,
            'endpoint': ctx.progress.get('device'),
            'turn': turn,
            'period': current_period,
            'classic_arc_result': arc_res,
        })
        summary.update(
            status='classic_arc_loss_restart',
            stop_reason='classic_arc_loss_restart',
            classic_arc_loss=arc_res,
        )
        save_summary()
        return 'classic_arc_loss_restart'
    return None


def main(argv=None):
    summary, code = run(parse_args(argv))
    print(json.dumps(summary, ensure_ascii=False))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
