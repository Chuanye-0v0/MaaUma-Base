"""Race screens, story controls and title-screen fallback decisions."""
from __future__ import annotations

from .plan_stage_checks import _NO_DECISION


def _overlay_and_goal_controls(hooks, self, img, perception, evidence, atomic_ready_main_menu):
    announcement_close = self._announcement_close_button(img)
    if announcement_close is not None:
        return {
            "action": "tap",
            "reason": "close_announcement",
            "tap": {
                "coordinate_name": "safe_advance.announcement_close",
                "x": announcement_close[0],
                "y": announcement_close[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    race_playback_menu_close = self._race_playback_menu_close_button(img)
    if race_playback_menu_close is not None:
        return {
            "action": "tap",
            "reason": "close_menu_panel",
            "tap": {
                "coordinate_name": "safe_advance.menu_close",
                "x": race_playback_menu_close[0],
                "y": race_playback_menu_close[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    trophy_reward_close = self._trophy_reward_close_button(img)
    if trophy_reward_close is not None:
        return {
            "action": "tap",
            "reason": "close_trophy_reward",
            "tap": {
                "coordinate_name": "safe_advance.trophy_reward_close",
                "x": trophy_reward_close[0],
                "y": trophy_reward_close[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    continue_training = self._continue_training_modal_button(perception, img)
    if continue_training is not None:
        return {
            "action": "tap",
            "reason": "continue_training_modal",
            "tap": {
                "coordinate_name": "safe_advance.continue_training",
                "x": continue_training[0],
                "y": continue_training[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    goal_achieved_continue = self._goal_achieved_continue_button(perception, img)
    if goal_achieved_continue is not None:
        return {
            "action": "tap",
            "reason": "continue_goal_achievement_result",
            "tap": {
                "coordinate_name": "safe_advance.goal_achievement_continue",
                "x": goal_achieved_continue[0],
                "y": goal_achieved_continue[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    if self._looks_like_gur_race_entry(img) or (
        self._looks_like_race_list(img)
        and self._bottom_center_primary_green_button(perception, img) is not None
    ):
        return hooks.handoff("race_list", evidence=evidence)
    goal_remaining_skip = self._goal_remaining_result_skip_button(perception, img)
    if goal_remaining_skip is not None:
        if hooks.SpeedTogglePlanner._bottom_skip_level(img) in {"single", "double"}:
            return self._skip_bottom_dialogue(evidence, img)
        return {
            "action": "tap",
            "reason": "continue_goal_remaining_result",
            "tap": {
                "coordinate_name": "safe_advance.goal_remaining_continue",
                "x": goal_remaining_skip[0],
                "y": goal_remaining_skip[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    if (
        self._looks_like_training_top_hud(img)
        and self._looks_like_large_bottom_dialogue(img)
        and self._looks_like_dialogue_continue_arrow(img)
        and (
        self._looks_like_bottom_skip_toggle_off_control(img)
        or self._looks_like_bottom_skip_off_pill(img)
        )
    ):
        return self._enable_bottom_skip_toggle(evidence, img)
    cn_title_start = (
        None
        if atomic_ready_main_menu or self._looks_like_training_top_hud(img)
        else self._cn_title_start_point(img)
    )
    if cn_title_start is not None:
        return {
            "action": "tap",
            "reason": "tap_title_start",
            "tap": {
                "coordinate_name": "safe_advance.title_start",
                "x": cn_title_start[0],
                "y": cn_title_start[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    return _NO_DECISION


def _race_entry_and_story(
    hooks, self, img, perception, screen_text, screen, evidence, route_policy,
    atomic_ready_main_menu,
):
    race_story_dialogue = (
        self._looks_like_story_dialogue_with_record_controls(img)
        or self._looks_like_training_story_dialogue(img)
    )
    race_primary_entry = self._bottom_center_primary_green_button(perception, img)
    if (
        race_primary_entry is None
        and (self._looks_like_race_day_main_menu(img) or self._looks_like_race_list(img))
        and race_story_dialogue
    ):
        race_skip_state = hooks.SpeedTogglePlanner._bottom_skip_state(img)
        race_fast_forward = self._race_story_fast_forward_button(
            img,
            allow_with_bottom_skip=True,
        )
        if race_fast_forward is not None:
            return self._race_story_fast_forward_decision(evidence, race_fast_forward)
        if race_skip_state == "on":
            return self._skip_bottom_dialogue(evidence, img)
        if race_skip_state == "off" or self._looks_like_bottom_skip_toggle_off_control(img):
            return self._enable_bottom_skip_toggle(evidence, img)
        return self._advance_bottom_dialogue(evidence, img)
    if self._looks_like_race_day_main_menu(img):
        return hooks.handoff("race_day_main_menu", evidence=evidence)
    if screen == "race_participant_list":
        from core.auto_trainer.race_route import RaceRoutePlanner

        if RaceRoutePlanner._grand_masters_final_selected_list(evidence, img) is not None:
            return hooks.handoff("race_list", evidence=evidence)
        if {"查看结果", "前往赛事"}.issubset(
            set(str((screen_text or {}).get("normalized_text", "")).splitlines())
        ) and RaceRoutePlanner._race_preview_action_points(img) is not None:
            return self._stop("race_detail", evidence=evidence)
    if (
        self._looks_like_race_detail_action_page(perception, img)
        or self._looks_like_strong_portrait_race_detail(img)
    ):
        return self._stop("race_detail", evidence=evidence)
    if self._looks_like_race_list(img):
        return hooks.handoff("race_list", evidence=evidence)
    if self._looks_like_gur_race_entry(img) and not race_story_dialogue:
        return hooks.handoff("race_list", evidence=evidence)
    if self._looks_like_race_scene_controls(perception, img):
        if self._looks_like_training_story_dialogue(img):
            race_scene_skip_state = hooks.SpeedTogglePlanner._bottom_skip_state(img)
            if race_scene_skip_state == "on" and self._looks_like_active_bottom_skip_button(img):
                return self._skip_bottom_dialogue(evidence, img)
            if race_scene_skip_state == "off" or self._looks_like_bottom_skip_toggle_off_control(img):
                return self._enable_bottom_skip_toggle(evidence, img)
            return self._advance_bottom_dialogue(evidence, img)
        return self._stop("race_scene", evidence=evidence)
    honor_title_confirm = self._honor_title_confirm_button(perception, img)
    if honor_title_confirm is not None:
        return self._configured_decision("honor_title", img, evidence) or self._tap_decision(
            "close_honor_title",
            "safe_advance.honor_title_confirm",
            honor_title_confirm,
            evidence,
        )
    early_event_option_layout = hooks.detect_event_option_layout(img)
    race_story_dialogue = self._race_day_story_dialogue_action(evidence, img)
    race_story_single_option = self._single_green_event_option_button(img)
    if (
        race_story_single_option is not None
        and hooks.SpeedTogglePlanner._bottom_skip_level(img) in {"single", "double"}
    ):
        if route_policy is not None and route_policy.constrained:
            return hooks.handoff("event_choice", evidence=evidence)
        return {
            "action": "tap",
            "reason": "choose_single_event_option",
            "tap": {
                "coordinate_name": "safe_advance.single_event_option",
                "x": race_story_single_option[0],
                "y": race_story_single_option[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    if (
        race_story_dialogue is not None
        and not early_event_option_layout["points"]
        and self._looks_like_race_day_badge(img)
    ):
        return race_story_dialogue
    single_event_option = race_story_single_option
    if single_event_option is not None:
        if route_policy is not None and route_policy.constrained:
            return hooks.handoff("event_choice", evidence=evidence)
        return {
            "action": "tap",
            "reason": "choose_single_event_option",
            "tap": {
                "coordinate_name": "safe_advance.single_event_option",
                "x": single_event_option[0],
                "y": single_event_option[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    if (
        self._looks_like_blocking_bottom_dialogue(img)
        and self._looks_like_bottom_skip_toggle_off_control(img)
    ):
        return self._enable_bottom_skip_toggle(evidence, img)
    if (
        not atomic_ready_main_menu
        and self._looks_like_training_top_hud(img)
        and self._looks_like_training_result_dialogue(img)
        and not early_event_option_layout["points"]
        and hooks.SpeedTogglePlanner._bottom_skip_state(img) == "on"
        and self._looks_like_active_bottom_skip_button(img)
    ):
        return self._skip_bottom_dialogue(evidence, img)
    title_start = (
        None
        if atomic_ready_main_menu or self._looks_like_training_top_hud(img)
        else self._title_start_point(img)
    )
    if title_start is not None:
        return {
            "action": "tap",
            "reason": "tap_title_start",
            "tap": {
                "coordinate_name": "safe_advance.title_start",
                "x": title_start[0],
                "y": title_start[1],
                "scaled": False,
            },
            "evidence": evidence,
        }
    return None
