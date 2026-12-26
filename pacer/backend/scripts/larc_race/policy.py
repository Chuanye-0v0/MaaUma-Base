"""Policy for the L'Arc race route."""

import json
from dataclasses import replace
from core.auto_trainer.race_route import RaceRoutePolicy
from .run_state import RaceRun
from .tactics import _load_race_tactic_state
from .transitions import _debut_retry_scope


def _configure_race_policy(race: RaceRun):
    fan_goal = race.fan_goal
    goal = race.goal
    live_source = race.live_source
    report = race.report
    run_root = race.run_root
    steps = race.steps
    skill_context_path = run_root / "skill_policy/race_build_context.json"
    from core.auto_trainer.larc_race_tactics import STYLE_LABELS
    from core.auto_trainer.larc_custom_race_catalog import resolve_configured_running_style
    cut_debut=bool((race.saved or {}).get('cut_debut_race') or (live_source or {}).get('cut_debut_race') is True or _debut_retry_scope((race.preflight.get('step_reports',[]) if isinstance(race.preflight, dict) else [])+steps))
    visible_chunks = []
    for row in ((race.preflight.get('step_reports', []) if isinstance(race.preflight, dict) else []) + steps):
        vt = str(row.get('result', {}).get('frame_safety', {}).get('visible_text', '') or '')
        if vt:
            visible_chunks.append(vt)
    configured_style, style_source = resolve_configured_running_style(
        goal,
        custom_race=race.custom_race,
        visible_text="\n".join(visible_chunks),
        cut_debut=cut_debut,
    )
    desired_style = None
    if configured_style == "keep":
        desired_style = None
    elif isinstance(configured_style, str) and configured_style in STYLE_LABELS:
        desired_style = configured_style
    elif skill_context_path.is_file():
        desired_style = json.loads(skill_context_path.read_text(encoding="utf-8")).get("race_profile", {}).get("style")
        if isinstance(desired_style, str):
            desired_style = {'betweener': 'middle', 'chaser': 'back'}.get(desired_style, desired_style)
        if desired_style in (None, "any", "keep"):
            desired_style = None
        elif not isinstance(desired_style, str) or desired_style not in STYLE_LABELS:
            return race.finish("race_tactic_style_invalid")
    report["desired_run_style"] = desired_style
    report["desired_run_style_source"] = style_source
    race.tactic_state = _load_race_tactic_state(run_root, race.run_id)
    solo_leader_enabled = bool(
        not (isinstance(goal.larc_policy, dict) and goal.larc_policy.get("solo_leader_to_front") is False)
        and not cut_debut
        and configured_style not in {"front", "middle", "back"}
        and not str(style_source or "").startswith(("race_running_styles:", "custom_race_inline:"))
    )
    report["solo_leader_to_front"] = solo_leader_enabled
    if race.debut_clock_retry is not None:
        report.update(cut_debut_race=cut_debut,debut_clock_retry=race.debut_clock_retry)
    else:
        report['ordinary_clock_retry'] = True
    race.policy = RaceRoutePolicy(scenario="larc", desired_run_style=desired_style,
                             solo_leader_to_front=solo_leader_enabled,
                             solo_leader_restore_style=race.tactic_state.get("solo_leader_restore_style"),
                             solo_leader_front_aptitude_rejected=bool(race.tactic_state.get("front_aptitude_rejected")),
                             is_debut_race=cut_debut,
                             allow_enter_race=not bool(report.get("entry_postcondition_revalidation")), allow_locked_race_entry=(fan_goal is None and race.custom_race is None),
                             allow_enter_race_from_main_menu=(fan_goal is not None or race.custom_race is not None),
                             allow_fan_goal_recommended_race=fan_goal is not None,
                             allow_larc_custom_scheduled_race=race.custom_race is not None,
                             custom_target_race=dict(race.custom_race) if race.custom_race is not None else None,
                             allow_leave_race_list=race.custom_race is not None or (
                                 live_source is not None
                                 and not live_source.get("entered")
                                 and live_source.get("state") == "race_list"
                             ),
                             allow_leave_race_detail=race.custom_race is not None or (
                                 live_source is not None
                                 and not live_source.get("entered")
                                 and live_source.get("state") in {"modal", "race_detail"}
                             ),
                             return_fan_shortfall_to_home=(fan_goal is None and race.custom_race is None),
                             allow_first_win_rescue=race.first_win_rescue,
                             allow_confirm_race=True, allow_quick_result=True,
                             allow_skip_race_scene=True, allow_result_continue=True,
                             allow_clock_retry=True if race.debut_clock_retry is None else race.debut_clock_retry and cut_debut,
                             allow_debut_retry_entry=race.debut_clock_retry is True and cut_debut,
                             allow_result_retry_entry=race.debut_clock_retry is None)
    if live_source is not None and live_source.get('entered') is True:
        # The player has already entered this race. Only finish its current UI;
        # never select another race, confirm another entry, or change tactics.
        race.policy = replace(race.policy, post_entry_only=True, allow_enter_race=False,
            allow_locked_race_entry=True, allow_confirm_race=False,
            desired_run_style=None, solo_leader_to_front=False)
    if report.get("goal_catalog_read_error_resume"):
        # Observe the real current page and hand off the existing completion;
        # this read-only failure cannot grant entry or clock-retry authority.
        race.policy = replace(race.policy, post_entry_only=True, allow_enter_race=False,
            allow_enter_race_from_main_menu=False, allow_confirm_race=False,
            allow_clock_retry=False, allow_debut_retry_entry=False,
            desired_run_style=None, solo_leader_to_front=False)
    if goal.race_retry is not None:
        from core.auto_trainer.race_retry_budget import larc_race_kind
        kind = larc_race_kind('\n'.join(visible_chunks), debut=cut_debut,
                              maiden=race.first_win_rescue, arc=race.incomplete_first_arc_turn is not None,
                              custom=race.custom_race, fan=fan_goal is not None)
        mode = race.clock_budget.for_race(kind)
        report.update(retry_kind=kind, retry_mode=mode)
        retry_enabled=mode!='off' and not report.get('goal_catalog_read_error_resume')
        race.policy=replace(race.policy,allow_clock_retry=retry_enabled,
            allow_debut_retry_entry=retry_enabled and cut_debut,allow_result_retry_entry=retry_enabled)
