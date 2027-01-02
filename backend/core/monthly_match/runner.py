"""Regular Monthly Match loop. Record entry before dispatch, settle on the hub."""
from copy import deepcopy
import json
from pathlib import Path
import time

from core.action_recovery import ReobserveRequired
from core.event_menu import unavailable
from core.racing_carnival.journal import atomic_write, game_day
from .options import TRACKS, normalize_options, races_left, valid_counts
from . import supplies
from .selection import choose_selection

RESULTS = {'preview':'view_result', 'ranking':'next_ranking', 'points':'next_points',
           'promotion':'next_promotion', 'reward':'leave_reward'}
NAV = {'home':'open_races','races':'open_events','details':'open_selection',
       'matchup':'next_matchup','lineup':'continue_lineup'}
STATE = 'monthly-match-state.json'


def new_state(endpoint, options):
    return dict(endpoint=endpoint, options=options, day=game_day(), free_completed=0, rp_used=0,
                pending=None, phase='start', track=None, horse=None, races=[], skipped=False,
                jelly_used=0, refill=None, exhausted=False)


def choose(obs, state, memory):
    """Return an offered action or wait. No admission based on the hub counter alone."""
    page=obs['page']
    options=state['options']
    actions=obs.get('actions',{})
    pending=state['pending']
    if page=='connection_conflict':
        raise RuntimeError('account_connection_conflict')
    if page=='blocked':
        raise RuntimeError('monthly_match_protected_prompt')
    if page in ('unknown','loading'):
        return None
    if page=='home' and state['phase']=='returning' and not pending:
        return 'finished'
    left = races_left(state)
    if state.get('refill'):
        return supplies.choose_refill(obs,state)
    if state.get('exhausted') and not pending:
        if page=='home':
            return 'finished'
        if page in ('events', 'hub'):
            return 'return_home'
        if page=='items':
            return 'cancel_entry'
        if page in ('lineup','selection','details','matchup'):
            return 'back_monthly'
        return None
    if page in supplies.PAGES:
        if page=='refill_done':
            return None
        raise RuntimeError('monthly_match_refill_not_requested')
    if obs.get('track') and obs['track']!=state['track']:
        raise RuntimeError('monthly_match_course_changed')
    if pending:
        if page=='hub':
            if not pending.get('reward'):
                raise RuntimeError('monthly_match_entry_unconfirmed')
            return 'settled'
        # An old item screen can linger after admission. Never tap it again.
        if page not in RESULTS:
            return None
        return RESULTS[page] if RESULTS[page] in actions else None
    if page=='hub':
        if state['phase']=='returning' or left==0:
            return 'return_home' if 'return_home' in actions else None
        free=obs.get('free')
        if free is None:
            return None
        if state['free_completed']>=5 and free:
            return 'return_home' if 'return_home' in actions else None
        if free==0:
            if left is None and (state['rp_used']>=options['max_rp'] or obs.get('rp')==0):
                return 'return_home' if 'return_home' in actions else None
            if type(obs.get('rp')) is not int or not 0 <= obs['rp'] <= 5:
                return None
        track=obs.get('best') if options['track']=='highest' else options['track']
        if track not in TRACKS:
            return None
        if 'track_'+track in actions:
            return 'track_'+track
        visible=[code for code in TRACKS if 'track_'+code in actions]
        if not visible:
            return None
        order=list(TRACKS)
        direction='scroll_up' if order.index(track)<order.index(visible[0]) else 'scroll_down'
        return direction if direction in actions else None
    if page=='events':
        if unavailable(obs,'monthly_match',state['endpoint']):
            return 'return_home' if 'return_home' in actions else None
        if 'open_monthly_match' in actions:
            return 'open_monthly_match'
        return 'event_scroll_up' if state.get('menu_reads',0)>=2 else 'event_scroll_down'
    if page in ('home','races'):
        return NAV[page] if NAV[page] in actions else None
    if not state['track']:
        raise RuntimeError('monthly_match_open_from_hub')
    if page=='selection':
        if state['phase']=='selected':
            return None
        return choose_selection(obs,memory)
    if page=='items':
        if state['phase']!='lineup' or not state.get('horse'):
            raise RuntimeError('monthly_match_lineup_missing')
        if not obs.get('slots_empty'):
            raise RuntimeError('monthly_match_items_selected')
        if left is not None and left <= 0:
            raise RuntimeError('monthly_match_race_limit')
        # After the refill receipt, the old disabled 0/5 prompt can linger.
        # Wait for the replenished gauge. Never reopen the selector for that frame.
        if state.get('awaiting_rp') and (
                type(obs.get('rp')) is not int or obs['rp'] < state['awaiting_rp']):
            return None
        if 'open_refill' in actions:
            if left is None and 'cancel_entry' in actions:
                return 'cancel_entry'
            return supplies.begin(obs, state)
        if 'enter_race' not in actions:
            return None
        cost=obs.get('price')
        if (type(cost) is not int or cost not in (0,1) or type(obs.get('rp')) is not int
                or not 0<=obs['rp']<=5 or type(obs.get('rp_after')) is not int
                or obs['rp_after']<0 or obs['rp']-obs['rp_after']!=cost):
            raise RuntimeError('monthly_match_cost_unverified')
        if cost and (state.get('free_at_hub')!=0 or
                     (left is None and state['rp_used']>=options['max_rp'])):
            raise RuntimeError('monthly_match_rp_not_allowed')
        if not cost and state['free_completed']>=5:
            raise RuntimeError('monthly_match_free_limit')
        return 'enter_race'
    if page in ('matchup','lineup') and (not state.get('horse') or state['phase'] not in ('selected','lineup')):
        raise RuntimeError('monthly_match_selection_missing')
    if page in NAV and obs.get('track')==state['track'] and NAV[page] in actions:
        return NAV[page]
    return None


class Runner:
    def __init__(self,device,emit,stop,state,*,clock=time.monotonic):
        self.device,self.emit,self.stop=device,emit,stop
        self.state,self.clock=state,clock
        self.path=Path(device.output_dir)/STATE
        self.memory={}
        self.last={}

    def save(self):
        atomic_write(self.path,self.state)
        self.device.pending=self.state['pending'] is not None

    def record(self,action,fresh):
        s=self.state
        if action in supplies.ACTIONS:
            if s['day']!=game_day():
                raise RuntimeError('monthly_match_day_changed')
            supplies.record_refill(s,action,fresh)
        elif action=='cancel_entry':
            s.update(exhausted=True)
        elif action=='return_home':
            s.update(phase='returning',skipped=fresh['page']=='events' and not s.get('exhausted'))
        elif action.startswith('event_scroll_'):
            s['menu_reads']=s.get('menu_reads',0)+1
        elif action.startswith('track_'):
            s.update(phase='details',track=action[6:],free_at_hub=fresh['free'],horse=None)
            self.memory.clear()
        elif action=='open_selection':
            s['phase']='selection'
            self.memory.clear()
        elif action=='confirm_selected':
            s.update(phase='selected',horse=fresh['horse'])
        elif action=='continue_lineup':
            s['phase']='lineup'
        elif action=='enter_race':
            if s['pending'] or s.get('refill') or s['day']!=game_day() or races_left(s)==0:
                raise RuntimeError('monthly_match_admission_invalid')
            s.pop('awaiting_rp',None)
            s['pending']=dict(track=s['track'],price=fresh['price'],rp_before=fresh['rp'],
                              horse=s['horse'],frame=fresh['frame_sha256'],reward=False)
        elif action=='leave_reward':
            s['pending']['reward']=True
        self.save()

    def settle(self):
        s=self.state
        race=s['pending']
        s['races'].append(race)
        s['rp_used' if race['price'] else 'free_completed']+=1
        s.update(pending=None,track=None,horse=None,phase='hub')
        self.memory.clear()
        self.save()
        self.emit(dict(type='progress',phase='settled',message=(
            f"月度对抗赛 · {TRACKS[race['track']]}已结算 · 共 {len(s['races'])} 场"
            f" · 免费 {s['free_completed']} 场 · RP {s['rp_used']} · 果冻 {s.get('jelly_used',0)} 个")))

    def result(self,status,reason):
        s=self.state
        return dict(kind='monthly_match',status=status,reason=reason,ok=status in ('done','skipped'),
                    pending=s['pending'] is not None or bool(s.get('refill')),
                    free_completed=s['free_completed'],rp_used=s['rp_used'],
                    jelly_used=s.get('jelly_used',0),refill_pending=bool(s.get('refill')),
                    exhausted=s.get('exhausted',False),races_completed=len(s['races']),
                    skipped=status=='skipped',skip_reason='event_unavailable' if status=='skipped' else None,
                    game_task_complete=status=='done',skip_verified=status=='skipped',
                    account_conflict=reason=='account_connection_conflict',last_observation=self.last,
                    output_dir=str(self.path.parent),state_path=str(self.path))

    def run(self):
        self.save()
        prev=None
        repeats=0
        deadline=self.clock()+90
        for _ in range(600 + 100*self.state['options'].get('max_races',0)):
            if self.stop.is_set():
                return self.result('cancelled','operator_stop')
            if self.clock()>deadline:
                raise RuntimeError('monthly_match_transition_timeout:'+self.last.get('page','unknown'))
            self.last=obs=self.device.capture()
            if obs.get('endpoint')!=self.state['endpoint']:
                raise RuntimeError('monthly_match_device_changed')
            draft=deepcopy(self.memory)
            action=choose(obs,self.state,draft)
            if not action and obs['page']=='selection':
                # Remember a rejected horse without committing a pending tap.
                self.memory=draft
            if action=='settled':
                self.settle()
                # This is already the post-reward hub. Its counters can guide
                # navigation; step() still reobserves before sending any input.
                action=choose(obs,self.state,{})
            if action=='finished':
                return self.result('skipped' if self.state['skipped'] else 'done','monthly_match_home_verified')
            if not action or action not in obs['actions']:
                self.stop.wait(.3)
                continue
            key=(obs['page'],action,obs.get('track'))
            if prev==key and repeats>=4 and action not in ('scroll_next','scroll_top'):
                raise RuntimeError('monthly_match_navigation_stalled:'+action)
            if action.startswith('event_scroll_') and self.state.get('menu_reads',0)>=4:
                raise RuntimeError('monthly_match_event_not_found')

            def authorize(fresh):
                next_memory=deepcopy(self.memory)
                if (fresh.get('endpoint')!=self.state['endpoint']
                        or choose(fresh,self.state,next_memory)!=action
                        or (action=='enter_race' and any(fresh.get(k)!=obs.get(k)
                            for k in ('price','rp','rp_after')))
                        or (action in supplies.ACTIONS and any(fresh.get(k)!=obs.get(k)
                            for k in ('item','stock_before','stock_after','quantity','rp_after')))
                        or (action=='confirm_selected' and fresh.get('horse')!=obs.get('horse'))):
                    raise ReobserveRequired(action,fresh)
                self.memory=next_memory
                self.record(action,fresh)

            try:
                self.device.step(action,self.stop,obs,authorize)
            except ReobserveRequired:
                self.stop.wait(.2)
                continue
            repeats=repeats+1 if key==prev else 1
            prev=key
            deadline=self.clock()+90
            if action=='enter_race':
                cost=obs['price']
                self.emit(dict(type='progress',phase='enter_race',
                               message='月度对抗赛 · '+TRACKS[self.state['track']]+(' · 消耗 1 RP' if cost else ' · 免费参赛')))
            elif action=='close_refill_done':
                self.emit(dict(type='progress',phase='refill_done',
                               message=f"月度对抗赛 · 已用 {obs['quantity']} 个迷你胡萝卜果冻回复 RP"))
        raise RuntimeError('monthly_match_step_limit')


def run(options, *, endpoint, adb_path, output, emit, stop, resume_from=None):
    from .live import MonthlyDevice
    from core.task_entry import prepare_task_entry
    output=Path(output).resolve()
    state_file=output/STATE
    options=normalize_options(options)
    if resume_from is not None:
        if Path(resume_from).resolve()!=output or not state_file.is_file() or state_file.resolve()!=state_file:
            raise RuntimeError('monthly_match_active_source_mismatch')
        s=json.loads(state_file.read_bytes())
        if (s.get('endpoint')!=endpoint or s.get('options')!=options or s.get('day')!=game_day()
                or not valid_counts(s,options) or not supplies.valid_pending(s)
                or not isinstance(s.get('races'),list) or len(s['races'])!=s['rp_used']+s['free_completed']):
            raise RuntimeError('monthly_match_active_source_mismatch')
    else:
        if state_file.exists():
            raise RuntimeError('monthly_match_resume_required')
        s=new_state(endpoint,options)
    device=MonthlyDevice(endpoint,adb_path,output)
    driver=Runner(device,emit,stop,s)
    driver.save()
    try:
        device.connect()
        if resume_from is None:
            prepare_task_entry(device,stop,emit,task='monthly_match')
        return driver.run()
    except (RuntimeError,OSError,ValueError) as exc:
        reason=str(exc) if isinstance(exc,RuntimeError) else 'monthly_match_observation_failed'
        return driver.result('cancelled' if stop.is_set() else 'failed', reason)
