"""Fit current UAF observations to the bundled W2 recommendation API."""
from __future__ import annotations

import json
from collections import Counter
from copy import deepcopy
from pathlib import Path
from time import perf_counter

from ..career_runtime.timing import timed
from ..uaf.feature_encoder import build_legal_mask
from . import final_ue, advanced_settings
from .assets import DIGESTS, is_versioned_strategy, load_strategy, uses_frozen_n1
from .projection import Forecast, BASE_CAPS, cumulative_wins
from .vision import COLORS, CLOCKS, in_summer_camp


def ryoka_unlocked(state, hud=None):
    """This career's unlock choice or a completed outing survives a missing badge."""
    used = state.get('outings', 0)
    return (type(used) is int and 0 <= used <= 5
            and (used > 0 or state.get('unlocked') is True or (hud or {}).get('friend_badge') is True))


def ryoka_available(state, hud):
    turn = hud['turn']
    return (ryoka_unlocked(state, hud) and state.get('outings', 0) < 5
            and state.get('no_friend_outing_turn') != turn and not in_summer_camp(turn))


def _consensus(candidates):
    values = Counter(v for v in candidates if v is not None)
    if not values:
        return None
    value, hits = values.most_common(1)[0]
    return value if hits*2 > sum(values.values()) else None


def pending_conversion(state, turn):
    """A persisted pre-confirmation marker only owns its original turn."""
    record = state.get('conversion')
    return bool(record) and record.get('turn', turn) == turn


def assemble_board(plan, state, hud, tabs, grid):
    """Keep raw observations immutable; attach all live approximations to the model copy."""
    if len(tabs) != 5 or [t['slot'] for t in tabs] != list(range(5)):
        raise ValueError('尚未取得五个训练预览')
    visible = [t for t in tabs if t.get('restricted') is not True]
    if len(visible) not in (1, 5):
        raise ValueError('训练限制状态未确认，需核对五个训练项目')
    turn = hud['turn']
    if not 0 <= turn < 78 or turn in state.get('uaf_fixed',plan['goals']):
        raise ValueError('当前回合不是自由训练日')
    if hud['vital'] is None or hud['max_vital'] is None:
        raise ValueError('体力条未确认')
    if not grid or len(grid) != 3 or any(not row or len(row) != 5 or None in row for row in grid):
        raise ValueError('竞技等级缺失，需重新查看详情')
    stats = [_consensus([o['stats'][i] for o in [hud, *visible]]) for i in range(6)]
    if None in stats:
        raise ValueError('未能读全五维与技能点数')
    estimates = {'vital': '按当前体力条宽度折算', 'max_vital': '由体力上限条估算',
                 'consult_previews': '基于同回合可见预览和项目等级估算转色后属性、Pt、体力及联动'}
    mood = hud.get('mood')
    if not mood:
        mood = state.get('mood') or 3
        estimates['mood'] = '上次心情或普通'
    consult = _consensus([hud.get('consultation_remaining')] + [t.get('consults') for t in visible])
    if consult is None:
        consult = 0
        estimates['consultation_remaining'] = '未见可用次数，本回合停用商量'
    heat = [v or 0 for v in hud['heat_remaining']]
    if None in hud['heat_remaining']:
        estimates['heat_remaining'] = '未见触发标志的颜色按未激活处理'
    risk_limit = plan.get('max_risk', 28)
    if type(risk_limit) is not int or not 0 <= risk_limit <= 100:
        raise ValueError('最大失败率须在 0 到 100 之间')
    trainings, safe = [], []
    cards = deepcopy(plan.get('deck') or [])
    for idx, card in enumerate(cards):
        card.update(trainings=[], shining_trainings=[], hint=False)
        cached = state.get('bonds', {}).get(str(card['card_id']))
        if cached is not None:
            card['bond'] = cached
            estimates[f'cards[{idx}].bond'] = '最近一次可见羁绊条的估值'
    for i, t in enumerate(tabs):
        restricted = t.get('restricted') is True
        if t['color'] not in COLORS or (not restricted and t['risk'] is None):
            raise ValueError('训练颜色或失败率无法确认')
        level = grid[COLORS.index(t['color'])][i]
        if restricted:
            # Linked disciplines still need their colour and level. A false train bit
            # removes this slot from both direct and consultation-assisted actions.
            safe.append(False)
            trainings.append(dict(color=t['color'], selected_level=level, restricted=True,
                                  failure_rate=None, gains=None, shining=None, level_gain=0))
            estimates[f'trainings[{i}].level_gain'] = '本回合训练受限，未见预览；仅估算联动等级增量'
            continue
        safe.append(t['risk'] <= risk_limit)
        # Unread values are explicit only in this NN input copy. They are never
        # written back to the HUD, the trajectory, or any confirmed receipt.
        gains = list(t['gain'])
        for k, value in enumerate(gains):
            if value is None:
                estimates[f'trainings[{i}].gains[{k}]'] = '本项未读清，模型不计此收益'
                gains[k] = 0
        if t['level_gain'] is None:
            estimates[f'trainings[{i}].level_gain'] = '本项增量未读清；转色估算使用卡组与上一手信息'
        row = dict(color=t['color'], gains=gains, failure_rate=t['risk'], selected_level=level,
                   level_gain=t['level_gain'] or 0, shining=any(p['shining'] for p in t['cards']))
        if isinstance(t.get('hp_delta'), int):
            row.update(vital_delta=t['hp_delta'], vital_delta_estimated=True)
        trainings.append(row)
        for p in t['cards']:
            n = p['card_slot']
            if n is None:
                continue
            card = cards[n]
            if card['card_id'] != p['card_id']:
                raise ValueError('预览头像与当前支援卡组不一致')
            card['trainings'].append(i)
            card['hint'] |= bool(p['hint'])
            card['bond'] = max(card.get('bond', 0), int(p['bond_estimate']))
            estimates[f'cards[{n}].bond'] = '可见羁绊条的估值'
            if p['shining']:
                card['shining_trainings'].append(i)
    uses = state.get('outings', 0)
    has_ryoka = any(c['card_id'] in (10104, 30188) for c in cards)
    # A badge alone cannot identify a friend during a deckless takeover.
    # Accept only this career's unlock choice or a completed outing in that case.
    observed_chain = (not cards and state.get('observed_only') is True
                      and not state.get('locked_deck')
                      and (ryoka_unlocked(state) if state.get('non_ryoka_friend') is True
                           else ryoka_unlocked(state, hud)))
    unlocked = observed_chain or (has_ryoka and ryoka_unlocked(state, hud))
    # The outing list still owns node selection and confirmation. A negative
    # list observation excludes this turn, not the rest of the chain.
    available = unlocked and ryoka_available(state, hud)
    board = dict(turn=turn, uma_id=plan['uma_id'], goal_turns=sorted(plan['goals']),
                 stats=stats[:5], skill_pt=stats[5], vital=hud['vital'], max_vital=hud['max_vital'],
                 mood=mood, race_streak=state.get('race_streak', 0),
                 bad_skin=bool(state.get('bad_skin') or hud.get('clinic_bright')), ryoka_unlocked=unlocked,
                 ryoka_outings_completed=uses, consultation_remaining=consult,
                 uaf_target_level=10*(1+sum(turn >= t for t in CLOCKS)),
                 discipline_levels=grid, heat_remaining=heat, trainings=trainings, cards=cards,
                 last_action=state.get('last_action'), estimated_fields=estimates,
                 legal_controls=dict(train=safe, consultation=consult > 0 and plan.get('consult', True)
                                     and turn!=state.get('converted_turn') and not pending_conversion(state, turn),
                                     rest=not available, outing=available,
                                     race=False, infirmary=False))
    if state.get('observed_only') is True and not cards:
        board['observed_only'] = True
        estimates['support'] = '未取得卡组，使用当前训练收益；支援卡分布和羁绊未知'
        if available:
            estimates['outing'] = '本局已解锁凉花外出，按基础收益估算，名单及段数以外出页为准'
    wins = state.get('wins', [])
    ceilings = []
    for i in range(5):
        values = [z.get('stat_caps',[None]*5)[i] for z in visible]
        reported = _consensus(values)
        if reported is not None and values.count(reported)>=2 and stats[i]<=reported<=2500:
            ceilings.append(reported)
        else:
            default=plan.get('cap_reference',BASE_CAPS)
            ceilings.append(max(stats[i],state.get('stat_caps',default)[i]))
            estimates[f'stat_caps[{i}]'] = '沿用上次可读上限或开局参考值'
    board['stat_caps'] = ceilings
    board['goal_turns'] = list(state.get('uaf_fixed',plan['goals']))
    board['scheduled'] = sorted(int(k) for k in state.get('uaf_schedule',plan['schedule']))
    if plan['mode']=='parent':
        board['uaf_fixed'] = list(state.get('uaf_fixed',plan['goals']))
        board['uaf_elective'] = sorted(int(k) for k in state.get('uaf_schedule',plan['schedule']))
    board['wins_by_color'] = cumulative_wins(state.get('wins_by_color',[]),grid,turn,wins)
    board['ryoka_contacted'] = bool(state.get('ryoka_contacted') or unlocked)
    if len(wins) == sum(turn >= t for t in CLOCKS) and all(n == 15 for n in wins):
        board['tournament_color_wins'] = [5*len(wins)]*3
    if turn == final_ue.TURN and final_ue.choice(plan) != final_ue.OFF:
        board['last_bet_info'] = final_ue.prep(plan, state, None)
    if ((plan.get('mode') == 'regular' and plan.get('strategy_id') == 'uaf.n1l.reserve')
            or advanced_settings.active(plan)):
        prof = plan.get('profile') or {}
        if not uses_frozen_n1(plan) and (prof.get('uaf_advanced') or {}).get('race'):
            # Count only Pt races settled by the existing host, never quotes or quota races.
            ran = state.get('pt_races_run', [])
            board['pt_confirmed_extra'] = (len(set(ran)) if isinstance(ran, list)
                and all(isinstance(x, str) and x for x in ran) else None)
        if advanced_settings.elective(prof, plan.get('strategy_id')):
            # Never convert a first-place reward into an entry threshold.
            # If a fresh HUD does not supply the count, this is a prefilter only.
            if not uses_frozen_n1(plan):
                if type(hud.get('fans')) is int and hud['fans'] >= 0:
                    board['fans'] = hud['fans']
                board['pt_fan_basis'] = 'current' if 'fans' in board else 'race_count_proxy'
            offers = _pt_available_races(plan, state, turn, board)
            board['pt_available_races'] = offers
            board['days_since_extra'] = turn - int(state.get('last_pt_extra_race_turn', -10))
    return board


def _pt_available_races(plan, state, turn, board):
    """Filter today's eligible G1/G2/G3 races for optional N1 Pt extra-race quoting."""
    from .plan import race_map
    # Keep the original host filtering as well as the original scorer for
    # an in-progress plan. New requests never select this branch.
    legacy = uses_frozen_n1(plan)
    if not legacy:
        from ..uaf_n1l_ace.pt_layer import load_races
        limits = load_races()
    aptitude = plan.get('aptitude') or ()
    surface_idx = {'turf': 0, 'dirt': 1}
    dist_idx = {'sprint': 2, 'mile': 3, 'medium': 4, 'long': 5}
    fixed = {int(d) for d in (state.get('uaf_fixed') if 'uaf_fixed' in state else (plan.get('goals') or ()))}
    sched_src = state.get('uaf_schedule') if 'uaf_schedule' in state else (plan.get('schedule') or {})
    scheduled = {int(k) for k in sched_src if type(k) is int or str(k).isdecimal()}
    if turn in fixed or turn in scheduled:
        return []
    already_run = set(state.get('pt_races_run') or ())
    raw_fans = board.get('fans')
    if type(raw_fans) is int and raw_fans >= 0:
        est_fans = raw_fans
    else:
        prior_races = sum(
            1 for a in (state.get('actions') or ())
            if isinstance(a, dict) and str(a.get('action') or '').startswith('race:')
        )
        est_fans = 700 if prior_races == 0 else (1000 + 3500 * prior_races)
    offers = []
    for rid, (day, row) in race_map().items():
        if day != turn or rid in already_run:
            continue
        grade = row.get('grade')
        if grade not in ('G1', 'G2', 'G3'):
            continue
        if isinstance(aptitude, (list, tuple)) and len(aptitude) >= 6:
            si = surface_idx.get(row.get('surface'))
            di = dist_idx.get(row.get('distance_category'))
            if si is None or di is None:
                continue
            s_fit = str(aptitude[si]).upper()
            d_fit = str(aptitude[di]).upper()
            if s_fit not in ('S', 'A', 'B') or d_fit not in ('S', 'A', 'B'):
                continue
        elif legacy:
            s_fit, d_fit = 'A', 'A'
        else:
            # An incomplete aptitude table cannot establish eligibility for an elective race.
            continue
        if legacy:
            fan_req = int(row.get('fan_requirement') or 0)
        else:
            rule = limits.get(rid)
            if not rule or rule['turn'] != turn or rule['grade'] != grade:
                continue
            fan_req = rule.get('min_fans')
            if type(fan_req) is not int or fan_req < 0:
                continue
        if fan_req > 0 and fan_req > est_fans:
            continue
        offers.append({
            'id': rid,
            'turn': turn,
            'grade': grade,
            'surface_fit': s_fit,
            'distance_fit': d_fit,
            'eligible': True,
        })
    return offers



class Policy:
    def __init__(self,assets,plan):
        self.assets=Path(assets)
        self.branch=plan['mode']
        self.strategy_id=plan['strategy_id']
        self.frozen_n1=uses_frozen_n1(plan)
        self.engine,rule,self.digest=load_strategy(self.branch,self.strategy_id,
                                                   frozen_version=plan.get('strategy_version'))
        self.purpose=rule['purpose']
        self.variant=rule['variant']
        self.local_version=rule.get('version') if is_versioned_strategy(self.strategy_id) else None
        if self.local_version and plan.get('strategy_version', self.local_version)!=self.local_version:
            raise ValueError('UAF 方案中的权重版本不匹配')
        self.dynamic_risk=plan.get('dynamic_risk',True) if self.local_version else True
        self.version=rule['name']
        r3_alias = {'R3', 'R3-Local'}
        name_ok = plan['strategy'] == self.version or (plan['strategy'] in r3_alias and self.version in r3_alias)
        if not name_ok or plan['variant'] != self.variant:
            raise ValueError('策略名称或分支与运行记录不一致')
        self.parent=self.branch=='parent'
        self.max_risk=plan['max_risk']
        self.last_mode = final_ue.choice(plan)
        self.profile=dict(plan['profile'],name=self.strategy_id,mode='parent' if self.parent else 'cm')
        self.rule=self.version+'/'+self.variant
        self.parent_goals=sorted(plan['goals'])
        self.parent_races=sorted(map(int,plan['schedule']))
        self.initial_unique=1
        self.forecast=Forecast(self.assets)

    def snapshot(self):
        identity = dict(strategy_version=self.local_version,dynamic_risk=self.dynamic_risk,
                        module=self.engine.__name__.rsplit('.',1)[-1]) if self.local_version else {}
        if self.last_mode != final_ue.OFF:
            identity.update(uaf_parent_last_bet=self.last_mode, last_bet_turn=final_ue.TURN,
                            last_bet_cap=final_ue.MAX_RISK)
        return dict(**identity,model=self.version,strategy_id=self.strategy_id,variant=self.variant,
                    sha256=self.digest,rule=self.rule,branch=self.branch,max_risk=self.max_risk,
                    profile=deepcopy(self.profile),inputs=dict(DIGESTS),
                    fixed=self.parent_goals,elective=self.parent_races,extra_races=False)

    def current_menu(self, board, wins):
        controls = dict(board,training_colors=[x['color'] for x in board['trainings']])
        # Parent races are owned by the scenario host. The general legality
        # checker only needs the race-vs-training purpose, not a model head.
        mask,names = build_legal_mask(controls,self.profile)
        mask = mask.tolist()
        if mask[52] or mask[53]:
            raise ValueError('尚未开放自主加赛和保健室')
        caps = board.get('stat_caps',BASE_CAPS)
        obs = self.forecast.offers(board,mask,wins,caps)
        turn = board['turn']
        goals = set(board['goal_turns']) | set(board.get('scheduled',self.parent_races))
        if turn in goals:
            raise ValueError('已排赛日无自由行动')
        if self.parent:
            fixed=set(board.get('uaf_fixed',self.parent_goals))
            elective=set(board.get('uaf_elective',self.parent_races))
            goals=fixed|elective
            if fixed & elective or turn in goals:
                raise ValueError('已排赛日不能送入自由行动评分器')
            # Estimate only. Never treat the projected rating as a result.
            level=self.initial_unique+sum(turn>day for day in (49,53,70))
            obs.update(fixed=sorted(fixed),elective=sorted(elective),skill_pt=board['skill_pt'],
                       unique=170*level)
        elif self.local_version or self.version in ('R3','R3-Local'):
            level=self.initial_unique+sum(turn>day for day in (49,53,70))
            obs.update(skill_pt=board['skill_pt'],unique=170*level)
        levels = board['discipline_levels']
        obs.update(turn=turn, goals=sorted(goals), stats=board['stats'], caps=caps[:],
                   vital=board['vital'], max_vital=board['max_vital'], mood=board['mood'],
                   bad_skin=board['bad_skin'], heat=board['heat_remaining'], levels=levels,
                   colors=list(map(sum,levels)), consults=board['consultation_remaining'],
                   uaf_wins=list(wins), free_left=sum(i not in goals for i in range(turn,78)),
                   races_left=0, mask=mask, actions=names, races=[], streak=board['race_streak'],
                   **{k:self.profile[k] for k in ('target','floor','weights')})
        if not self.parent and self.strategy_id == 'uaf.n1l.reserve':
            obs['pt_weight'] = float(self.profile.get('pt_weight', 0.0))
            obs['pt_target'] = self.profile.get('pt_target')
            obs['extra_races'] = bool(self.profile.get('extra_races', False))
        return obs

    def _select_menu(self, obs, board, args):
        settings = self.profile.get('uaf_advanced')
        high = (self.strategy_id == advanced_settings.STRATEGY and obs.get('pt_weight', 0.0) > 2.0)
        if self.frozen_n1 or self.strategy_id not in advanced_settings.PUBLIC or not (settings or high):
            return self.engine.decide(obs, **args)
        return advanced_settings.decide(
            self.engine, obs, settings, strategy=self.strategy_id,
            confirmed_extra=board.get('pt_confirmed_extra'), offers=board.get('pt_available_races'),
            gap=board.get('days_since_extra'), **args)

    @timed('strategy.uaf')
    def decide(self,board,wins=()):
        # The scorer recommends an index only. The host still owns the visible menu,
        # action budget, race routing, control recognition and dispatch.
        start=perf_counter()
        obs=self.current_menu(board,wins)
        if self.local_version or self.version in ('R3','R3-Local'):
            scoring = obs
            if (self.strategy_id in ('uaf.n1l.reserve', 'uaf.n1p0.gauge_ue')
                    and board.get('observed_only') is True
                    and board.get('cards') == [] and obs.get('people') == []):
                # N1 packs six slots. A zero-filled slot means speed support on speed;
                # a non-support kind encodes type 5, skipped by both N1 encoders.
                # Keep these placeholders out of the observed menu and decision log.
                scoring = dict(obs, people=[
                    dict(kind='unknown', typ=None, at=None, bond=0, hint=False,
                         link=False, hint_bonus=[0]*6) for _ in range(6)
                ])
            args = dict(role='parent' if self.parent else 'ace',
                        risk_limit=self.max_risk, variant=self.variant, dynamic_risk=self.dynamic_risk)
            if self.strategy_id == advanced_settings.STRATEGY:
                args.update(available_races=board.get('pt_available_races'),
                            days_since_extra=board.get('days_since_extra'),
                            allow_extra_races=bool(self.profile.get('extra_races', False)))
            scores = self._select_menu(scoring, board, args)
            if scores.get('variant')!=self.variant:
                raise ValueError('UAF 本地策略变体不匹配')
            if self.local_version and (scores.get('version')!=self.local_version
                    or scores.get('role')!=self.purpose or scores.get('risk_limit')!=self.max_risk
                    or scores.get('dynamic_risk') is not self.dynamic_risk):
                raise ValueError('UAF 本地策略、用途或失败率上限不符')
        else:
            scores = self._select_menu(obs, board, dict(purpose=self.purpose,
                                        risk_limit=self.max_risk, variant=self.variant, detail=True))
            if scores.get('execution_allowed') is not False or scores.get('variant')!=self.variant:
                raise ValueError('UAF 策略返回格式不匹配')
        i = scores['pick']
        if type(i) is not int or not 0<=i<52 or not obs['mask'][i] or scores.get('action')!=obs['actions'][i]:
            raise ValueError('UAF 策略返回了不可用的动作')
        if self.local_version and i<50:
            z=obs['options'].get(i)
            if (not z or z.get('fail',101)>self.max_risk or z.get('cost',0)>obs['consults']):
                raise ValueError('UAF 动作超过本回合风险上限或商量余量')
        # Keep the original board, recommendation and its risk mask intact.
        # Only a forced rest can open a second, turn-local menu.
        original = i
        bet = {}
        if (self.last_mode != final_ue.OFF and i == 50 and sum(obs['mask']) == 1
                and (slots := final_ue.extra_slots(board, self.max_risk))):
            alternate = dict(board, legal_controls=dict(board['legal_controls'], train=slots))
            menu = self.current_menu(alternate, wins)
            if self.strategy_id == advanced_settings.PARENT and self.profile.get('uaf_advanced'):
                menu, _ = advanced_settings.constrain(menu, self.profile['uaf_advanced'])
            info = board.get('last_bet_info')
            review = final_ue.pick(menu, self.max_risk, self.last_mode, info)
            bet['last_bet_review'] = review
            if review['selected'] is not None:
                i = review['selected']
                obs = menu
                bet.update(final_bet=True, regular_limit=self.max_risk, risk_limit=final_ue.MAX_RISK,
                           final_bet_reason=review['reason'],
                           last_bet_basis={'plan': final_ue.forecast(menu, info)})
                scores = dict(scores, pick=i, action=obs['actions'][i], choices=review.pop('choices'),
                              final_bet=True, regular_limit=self.max_risk, risk_limit=final_ue.MAX_RISK,
                              reason=review['reason'])
        names = obs['actions']
        estimates = dict(board['estimated_fields'],training_cost='按卡片效果及联动数推算，失败率使用画面值')
        if 'stat_caps' not in board:
            estimates['caps']='开局参考上限'
        if self.parent or self.local_version:
            estimates['unique']=f"固有技能按每级 170 分估算，当前估算 {obs['unique']} 分"
        detail={}
        if self.local_version:
            detail=dict(strategy_version=self.local_version, strategy_module=self.engine.__name__.rsplit('.',1)[-1],
                        risk_limit=self.max_risk,dynamic_risk=self.dynamic_risk,
                        link_flags=[v['link'] for v in obs['people']],
                        friend_link=next((v['link'] for v in obs['people'] if v['kind']=='ryoka'), None),
                        support_types=[v['typ'] for v in obs['people']],
                        link_source='cardDB.charaId + scenario_link_chara_ids',
                        consults_before=obs['consults'],vital_before=obs['vital'],skill_pt_before=obs['skill_pt'])
        if (self.strategy_id == 'uaf.n1l.reserve' and not self.frozen_n1
                and self.profile.get('extra_races') is True):
            pm = scores.get('pt_meta') or {}
            reason = pm.get('race_reason') or pm.get('skipped_reason')
            if not reason:
                if not (self.profile.get('pt_weight') or self.profile.get('pt_target')):
                    reason = 'pt_not_configured'
                elif board['turn'] >= 72:
                    reason = 'finale'
                else:
                    reason = 'no_quote'
            detail['pt_extra_audit'] = dict(reason=reason,
                estimated_fans=board.get('pt_fan_basis')=='race_count_proxy',
                offers=len(board.get('pt_available_races') or []),
                eff_w=pm.get('eff_w'))
        if scores.get('pt_meta') is not None:
            detail['pt_meta']=scores['pt_meta']
        if scores.get('race') is not None:
            detail['pt_race']=scores['race']
        detail.update(bet)
        changes = scores.get('advanced') or {}
        blocked = changes.get('consultation', {}).get('blocked', ())
        if changes:
            if i in blocked:
                raise ValueError('商量超出高级设置限制')
            original = changes['original_pick']
            if bet.get('final_bet'):
                changes.update(selected=i, selected_action=names[i], terminal_override=True)
        return dict(**detail,turn=board['turn'],index=i,action=names[i],raw_index=original,raw_action=names[original],
                    strategy_id=self.strategy_id,variant=self.variant,applied_rule=self.rule,
                    legal=[j for j,ok in enumerate(obs['mask']) if ok and j not in blocked],
                    top3=[(x['action'],x['total']) for x in scores['choices'][:3]],
                    estimated_fields=estimates,inference_ms=round((perf_counter()-start)*1000,3),
                    sha256=self.digest,option=obs['options'].get(i),scores=scores,
                    forecast_options=obs['options'])
