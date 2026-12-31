"""Current-screen takeover shared by L'Arc and portrait career adapters.

Page routing never submits entry, spends TP, or infers old actions. Each
scenario contributes its observed page facts and any scenario-only controls.
"""
from __future__ import annotations


def scene_from_facts(safe, race, *, fallback=None):
    """Route a verified home page ahead of broad race and story matches."""
    if (safe.get('route_state') == 'main_menu'
            and safe.get('reason') in {'ready_main_menu', 'enable_bottom_skip_toggle'}):
        # Verified current home controls outrank a generic portrait race-scene
        # match. This does not turn an unknown page or race preview into home.
        return {'owner':'common', 'state':'main_menu', 'entered':False}
    reason = race.get('reason', '')
    state = race.get('route_state', '')
    text = str(race.get('evidence', {}).get('screen_text', {}).get('normalized_text', ''))
    narration = '实况' in text and '人气' in text
    if (reason in {'view_race_result', 'go_to_race_from_detail', 'race_preview:view_result_locked',
                   'race_scene_running', 'race_result_continue',
                   'landscape_race_skip_enabled', 'landscape_race_result'}
            or state in {'race_scene','race_result','race_detail_view_result'}
            or reason == 'race_list:no_goal_race_candidate' and narration):
        return {'owner':'race', 'state':'race_scene', 'entered':True}
    reason = safe.get('reason', '')
    if race.get('route_state') == 'race_detail_confirm':
        return {'owner':'race', 'state':'modal', 'entered':False}
    if reason == 'race_day_main_menu':
        return {'owner':'common', 'state':'main_menu', 'entered':False}
    if reason == 'race_list':
        return {'owner':'race', 'state':'race_list', 'entered':False}
    if fallback is not None:
        state = fallback(safe)
    else:
        state = safe.get('route_state')
    if state in {'main_menu','training_menu','dialogue','event_choice','loading','modal','skill_acquisition'}:
        return {'owner':'common', 'state':state, 'entered':False}
    return {'owner':'unknown', 'state':None, 'entered':False}


def picker_page(page):
    return ((page.has('^选择因子$',0,115) and page.has('^确定因子$',1120,1255))
            or (page.has('^因子选择$',315,503) and page.has('^继续$',755,915))) and page.has('请选择希望获得的因子')


def portrait_scene(runner, page):
    from .races import race_home, post_race_visible, fan_list_visible
    if (getattr(runner,'plan',{}) or {}).get('factor_plan') and picker_page(page):
        return dict(owner='common',state='finish',entered=False)
    if page.has('^养成结束确认$',0,89) and page.has('养成结束',954,1165,323,697):
        return dict(owner='common',state='finish',entered=False)
    if runner.home_visible(page):
        safe = dict(route_state='main_menu', reason='ready_main_menu')
    elif race_home(page):
        safe = dict(route_state='main_menu', reason='race_day_main_menu')
    elif fan_list_visible(page):
        safe = dict(route_state='main_menu', reason='race_list')
    elif page.has('选项效果|^选项$'):
        safe = dict(route_state='event_choice')
    elif page.has(r'缩短事件设置|参加初级新人战|初级出道前|继承完毕|养成优俊少女事件|跳过确认|初级新人战|觉醒等级提升'):
        safe = dict(route_state='dialogue')
    else:
        safe = {}
    if post_race_visible(page):
        race = dict(route_state='race_result')
    elif page.has('^参赛确认$|^出赛确认$') and page.has('参加比赛|是否参赛|要参赛') and page.has('^取消$'):
        race = dict(route_state='race_detail_confirm')
    else:
        race = {}
    return scene_from_facts(safe, race)


def align_resume_day(runner, day, last_day):
    """Align once to an already-read home date after a manual interruption."""
    if not getattr(runner, '_align_resume', False):
        return
    st=runner.state
    if type(day) is not int or day < st['turn'] or day > last_day:
        return
    runner._align_resume=False
    previous=st.get('pending')
    if (day==st['turn'] or (day==st['turn']+1 and isinstance(previous, dict) and previous.get('turn')==st['turn'])
            or st.get('mid_pending') or st.get('finishing') or st.get('entry_pending')):
        return
    interval=dict(from_turn=st['turn'],to_turn=day,previous_pending=previous)
    runner.save(turn=day, pending=None, pending_grid=None, race=None, outing_requested=None,
                manual_intervals=[*st.get('manual_intervals',[]),interval], last_action=None,
                race_streak=0, tracked_grid=None, conversion=None, outing_next=None,
                outing_confirmed_turn=None, bonds={})
    runner.log.event('resume-date',turn=day,previous=interval['from_turn'],
                     message=f'已按游戏日期接回第 {day+1} 回合，手动推进期间不补做旧动作')
