"""Event control takes priority over story playback. Never tap through a choice."""
from __future__ import annotations

from functools import lru_cache
from pathlib import Path
import hashlib
import json
import re

from ..career_runtime.choices import button_points, effects, _bar, _offset
from ..career_runtime.screen import one_glyph_noise, reread_label
from ..auto_trainer.larc_additional_training_event import (
    TITLES as TRAINING_TITLES, family_title, resolve_additional_training)
from ..auto_trainer.larc_scenario_events import (
    NEEDLE_REFUSE, NEEDLE_PROCEED, acupuncture_title, acupuncture_five_options,
    acupuncture_followup_options)
from .device import Hold, norm
from .event_routes import choice_reason, preferred_options, route_advice
from .vision import numeric_stats, vitality

_MEAL_STRATEGIES = {'uaf.r65.gauge_ue': 'R6.5', 'uaf.n1p0.gauge_ue': 'N1'}
_UNLOCK_OUTING = re.compile('一起外出|可以.*外出|开启外出|外出变得可')


@lru_cache(maxsize=2)
def _index(path):
    rows = json.loads(Path(path).read_bytes())['entries']
    result = {}
    for row in rows:
        titles = [row.get('name'), *(row.get('aliases') or [])]
        if (row.get('source') == 'tw' and row.get('character_ids') and not row.get('support_ids')
                and family_title(row.get('name_ja')) and family_title(row.get('name'))):
            titles.extend(TRAINING_TITLES)
        for text in dict.fromkeys(titles):
            if text:
                result.setdefault(_key(text), []).append(row)
    return result


def _key(text):
    return re.sub(r'[\W_]+','',norm(text))


def lookup(assets, page, plan, size):
    path = assets.parent/'cn_uaf_end/events.json'
    if not path.exists():
        return None
    index = _index(path)
    options = {}
    for s,_,y in page.labels:
        if 173<y<316 and len(_key(s))>=2:
            for row in index.get(_key(s),[]):
                if row['trainee_ids'] and str(plan['uma_id']) not in row['trainee_ids']:
                    continue
                owners = row.get('character_ids',[])
                if not row.get('support_ids') and not row.get('trainee_ids') and owners and str(plan['uma_id']//100) not in owners:
                    continue
                if not row['options'] or len(row['options']) == size:
                    options[row['story_id']] = row
    if len(options)>1:
        linked = {k:v for k,v in options.items() if set(map(str,v.get('support_ids',[]))).intersection(
                  str(c['card_id']) for c in plan.get('deck',[]))}
        if len(linked)==1:
            return next(iter(linked.values()))
    return next(iter(options.values())) if len(options)==1 else None


_EFFECT_LABELS = {
    'speed':'速度', 'stamina':'耐力', 'power':'力量', 'guts':'毅力', 'wit':'智力',
    'energy':'体力', 'max_energy':'体力最大值', 'mood':'干劲', 'bond':'友情槽',
    'skill_points':'技能点数', 'skill_hint':'启发等级',
}


_REWARD_CODES = {
    'sp':'speed', 'st':'stamina', 'po':'power', 'gu':'guts', 'in':'wit',
    'en':'energy', 'me':'max_energy', 'mo':'mood', 'bo':'bond',
    'pt':'skill_points', 'sk':'skill_hint',
}


def _reward_text(items):
    # These are estimates for scoring visible buttons, never control IDs or tap positions.
    if not isinstance(items,list) or not items:
        return ''
    branches=[[]]
    for item in items:
        if not isinstance(item,list) or not item or not isinstance(item[0],str):
            return ''
        if item[0] in ('di','di_s'):
            branches.append([])
            continue
        branches[-1].append(item)
    branch_texts=[]
    for branch in branches:
        parts=[]
        for item in branch:
            code=item[0]
            if code in ('nl','ds','brf'):
                continue
            if code in ('ee','no') and len(item)==1:
                parts.append('事件结束' if code=='ee' else '无数值收益')
                continue
            if code in ('he','se'):
                extra=_unknown_reward_labels([item])
                if extra is None:
                    return ''
                parts.extend(extra)
                continue
            if code=='all_disc' and len(item)==2 and re.fullmatch(r'[+-][0-9]{1,2}',str(item[1])):
                parts.append('全部竞技等级'+str(item[1]))
                continue
            if (code=='rs' and len(item)==3 and re.fullmatch(r'[+-][0-9]{1,3}',str(item[1]))
                    and type(item[2]) is int and 1<=item[2]<=5):
                parts.append(f"随机属性{item[1]}×{item[2]}")
                continue
            if (len(item) not in (2,3) or (len(item)==3 and code not in ('bo','sk'))
                    or not re.fullmatch(r'[+-][0-9]{1,3}',str(item[1]))):
                return ''
            if code=='5s':
                parts.extend(_EFFECT_LABELS[key]+item[1] for key in ('speed','stamina','power','guts','wit'))
            elif code in _REWARD_CODES:
                parts.append(_EFFECT_LABELS[_REWARD_CODES[code]]+item[1])
            else:
                # Unknown/conditional rewards must not be partially summed.
                return ''
        if not parts:
            parts.append('无数值收益')
        branch_texts.append(' '.join(parts))
    return ' '.join(f'分歧{i} {text}' for i,text in enumerate(branch_texts,1)) if len(branch_texts)>1 else branch_texts[0]


def universal_event_effects(known, title, count):
    """Built-in scoring text for universal post-race and fixed seasonal events."""
    sid=str((known or {}).get('story_id') or '')
    tkey=_key(title)
    if count==2 and (re.fullmatch(r'50\d{4}708',sid) or tkey in ('比赛胜利','赛事胜利','竞赛获胜')):
        return ['体力-15','分歧1 体力-5 分歧2 体力-20'],'通用赛后事件'
    if count==2 and (re.fullmatch(r'50\d{4}709',sid) or tkey in ('赛事入围','比赛入围','赛事入着','比赛入着','竞赛上榜')):
        return ['体力-20','分歧1 体力-10 分歧2 体力-30'],'通用赛后事件'
    if count==2 and (re.fullmatch(r'50\d{4}710',sid) or tkey in ('比赛落败','赛事落败','比赛败北','赛事败北','赛事战败','比赛战败','竞赛败北')):
        return ['体力-25','分歧1 体力-15 分歧2 体力-35'],'通用赛后事件'
    if count==2 and (re.fullmatch(r'50\d{4}104',sid) or '夏季集训第2年期间' in tkey or '夏季集训第二年途中' in tkey):
        return ['力量+10','毅力+10'],'通用固定事件'
    if count==3 and (re.fullmatch(r'50\d{4}102',sid) or tkey=='新年祈福'):
        return ['体力+30','速度+5 耐力+5 力量+5 毅力+5 智力+5','技能点数+35'],'通用固定事件'
    if count==2 and (sid=='400000036' or tkey in ('乙名史记者的深度采访','乙名史記者の徹底取材')):
        return ['分歧1 体力-15 干劲+1 技能点数+15 友情槽+15 分歧2 体力-25 干劲-1 技能点数+15','体力-20 毅力+4 技能点数+30 友情槽+10'],'通用记者事件'
    return [],''


def _cache_key(plan, known, count):
    if known and known.get('story_id'):
        return f"{plan.get('uma_id')}:{known['story_id']}:{count}"
    return None


def _load_cached_event(state, root_parent, key, count):
    if not key:
        return []
    val=(state.get('learned_events') or {}).get(key)
    if not (isinstance(val,list) and len(val)==count and all(isinstance(x,str) and x.strip() for x in val)):
        path=root_parent/'learned_event_effects.json'
        val=None
        if path.is_file():
            try:
                data=json.loads(path.read_bytes())
                cand=data.get(key) if isinstance(data,dict) else None
                if isinstance(cand,list) and len(cand)==count and all(isinstance(x,str) and x.strip() for x in cand):
                    val=cand
            except Exception:
                val=None
    return list(val) if val else []


def _store_cached_event(root_parent, key, opts):
    if not key:
        return
    try:
        from ..career_runtime.device import atomic_write, dumps
        path=root_parent/'learned_event_effects.json'
        data={}
        if path.is_file():
            try:
                loaded=json.loads(path.read_bytes())
                if isinstance(loaded,dict):
                    data=loaded
            except Exception:
                data={}
        data[key]=list(opts)
        atomic_write(path, dumps(data).encode('utf-8'))
    except OSError:
        pass


_KNOWN_STATUS_EFFECTS = {
    8: '讨人喜欢○',
    9: '注目株○',
    10: '练习上手○',
}


def _unknown_reward_labels(items):
    """Map only verified positive status/heal codes; any other code stays unknown."""
    labels=[]
    for u in items or ():
        if not isinstance(u,(list,tuple)) or not u:
            return None
        code=u[0]
        if code=='he':
            labels.append('清除负面状态')
        elif code=='se' and len(u)>=3 and u[1] is None and u[2] in _KNOWN_STATUS_EFFECTS:
            label=_KNOWN_STATUS_EFFECTS[u[2]]
            labels.append(f'{label}(随机)' if len(u)>=4 and u[3] is True else label)
        else:
            return None
    return labels


def _support_effects(option):
    outcomes=[]
    for branch in option.get('branches',[]):
        if branch.get('effect_basis')=='outcome_unknown':
            return ''
        parts=[]
        for effect in branch.get('effects',[]):
            kind=effect.get('kind')
            value=effect.get('value')
            if kind in _EFFECT_LABELS and effect.get('op')=='add' and type(value) is int:
                parts.append(f"{_EFFECT_LABELS[kind]}{value:+d}")
            elif kind=='outing_unlock' and value:
                parts.append('开启外出')
            elif kind=='chain_end' and value:
                parts.append('事件结束')
            else:
                return ''
        if branch.get('unknown_rewards'):
            extra=_unknown_reward_labels(branch.get('unknown_rewards'))
            if extra is None:
                return ''
            parts.extend(extra)
        if not parts:
            return ''
        outcomes.append(' '.join(parts))
    return ' '.join(f'分支{i} {text}' for i,text in enumerate(outcomes,1)) if len(outcomes)>1 else ''.join(outcomes)


@lru_cache(maxsize=2)
def _support_index(path):
    if not path.is_file():
        return {}
    rows=json.loads(path.read_bytes())['events']
    return {(str(r['story_id']),str(r['support_card_id'])):r['options']
            for r in rows if r.get('is_choice') and r.get('usable_for_action') is not False}


def local_effects(assets, known, plan, count):
    if not known or len(known.get('options') or [])!=count:
        return []
    # The CN catalogue is a title/estimate index. A lookup alone cannot pick
    # a button. Only score a complete set aligned with this frame's options.
    texts=[]
    for idx,option in enumerate(known['options'],1):
        if isinstance(option,dict):
            if option.get('index',idx)!=idx:
                return []
            text=option.get('effect_text') or option.get('effects')
            if not isinstance(text,str) or not text.strip():
                text=_reward_text(option.get('reference_effects'))
        else:
            text=option
        if not isinstance(text,str) or not text.strip():
            break
        texts.append(norm(text))
    if len(texts)==count:
        return texts
    # The UAF title index also links into the local structured support-event library.
    cards=set(map(str,known.get('support_ids') or []))
    matches=cards.intersection(str(c['card_id']) for c in plan.get('deck',[]))
    if len(matches)!=1:
        return []
    index=_support_index(assets.parent/'support_knowledge/cn_larc_end/support_library.json')
    options=index.get((str(known['story_id']),matches.pop()),[])
    if [o.get('index') for o in options]!=list(range(1,count+1)):
        return []
    texts=[_support_effects(o) for o in options]
    return texts if all(texts) else []


def _energy_coeff(hp, eff_cap, conserve=True, *, turn=None, race_turns=()):
    hp_ratio = hp / eff_cap
    if not conserve:
        return 2.0 if hp_ratio < 0.63 else 1.3 if hp_ratio < 0.82 else .65
    if hp_ratio < 0.78:
        w = 2.45
        if type(turn) is int and ((turn + 1) in race_turns or 0 <= 36 - turn <= 2 or 0 <= 60 - turn <= 2):
            w += 0.30
        return w
    return 1.65 if hp_ratio < 0.92 else .65


# story_id -> (universal_skill_id, narrow_skill_id, narrow_styles, narrow_distances, bonus)
_UNIVERSAL_GOLD_SKILL_PREFS = {
    '830161003': ('200331', '202711', frozenset(('front', 'betweener')), frozenset(('middle', 'long')), 4.0),
}


def _skill_preference_bonuses(known, plan, count):
    bonuses = [0.0] * count
    if not known or count < 2:
        return bonuses
    sid = str(known.get('story_id') or '')
    rule = _UNIVERSAL_GOLD_SKILL_PREFS.get(sid)
    if not rule:
        return bonuses
    uni_skill, _narrow_skill, req_styles, req_dists, bonus = rule
    plan = plan or {}
    if plan.get('mode') != 'parent':
        st = plan.get('skill_target') or {}
        style = st.get('style') or 'any'
        dist = st.get('distance_type') or 'any'
        if style in req_styles and dist in req_dists:
            return bonuses
    opts = known.get('options') or []
    target_idx = None
    for idx, opt in enumerate(opts[:count]):
        if isinstance(opt, dict) and uni_skill in [str(x) for x in (opt.get('skill_ids') or [])]:
            target_idx = idx
            break
    if target_idx is None and sid == '830161003' and count == 2:
        target_idx = 1
    if target_idx is not None:
        bonuses[target_idx] = round(bonuses[target_idx] + bonus, 2)
    return bonuses


# Exact 50-internal-stat block deltas of `stat_score_lut_internal` (len=56, covers 0..2800 internal).
_STAT_BLOCK_50 = (
    25, 41, 50, 65, 80, 91, 105, 120, 130, 140, 146, 150, 155, 165, 170, 175,
    196, 205, 210, 216, 260, 276, 330, 340, 200, 208, 215, 224, 232, 240, 249,
    256, 265, 273, 281, 289, 298, 306, 314, 322, 330, 338, 347, 355, 363, 371,
    379, 388, 396, 404, 412, 420, 429, 437, 445, 453,
)
_STAT_PREFIX = [0]
for _d in _STAT_BLOCK_50:
    _STAT_PREFIX.append(_STAT_PREFIX[-1] + _d)
_STAT_PREFIX = tuple(_STAT_PREFIX)


def _internal_stat(s: float) -> float:
    return s + max(0.0, s - 1200.0)


def _stat_rating(internal_x: float) -> int:
    x = int(internal_x)
    if x <= 0:
        return 0
    if x >= 2800:
        return _STAT_PREFIX[56]
    b = x // 50
    return _STAT_PREFIX[b] + (_STAT_BLOCK_50[b] * (x % 50)) // 50


def parent_event_stat_weights(stats, caps=None, base_weights=None) -> list[float]:
    """Compute normalized 5-stat event weights from `stat_score_lut` marginal slopes."""
    if not isinstance(stats, (list, tuple)) or len(stats) < 5 or any(type(v) not in (int, float) for v in stats[:5]):
        return [float(w) for w in base_weights] if (isinstance(base_weights, (list, tuple)) and len(base_weights) == 5) else [1.0] * 5
    eff_caps = (
        [int(c) for c in caps[:5]]
        if isinstance(caps, (list, tuple)) and len(caps) >= 5 and all(type(c) in (int, float) and c > 0 for c in caps[:5])
        else [1700, 1500, 1500, 1500, 1350]
    )
    use_base = isinstance(base_weights, (list, tuple)) and len(base_weights) == 5
    raw = []
    for j in range(5):
        lim = max(1200, eff_caps[j])
        cur = max(0, int(stats[j]))
        s0 = min(lim, cur)
        s1 = min(lim, cur + 20)
        if s1 <= s0:
            slope = 0.35
        else:
            slope = max(0.35, (_stat_rating(_internal_stat(s1)) - _stat_rating(_internal_stat(s0))) / float(s1 - s0))
        if use_base:
            slope *= float(base_weights[j])
        raw.append(slope)
    total_w = sum(raw)
    if total_w <= 0:
        return [1.0] * 5
    return [round(w * 5.0 / total_w, 4) for w in raw]


def _bond_coeff(turn) -> float:
    if type(turn) is not int or turn < 32:
        return 1.45
    if turn < 48:
        return 0.65
    return 0.15


def choose_additional_training_option(hp, cap=None) -> tuple[int, str]:
    """Only forgo the recovery when the current event gauge is verifiably full."""
    if type(hp) is not int or type(cap) is not int or cap < 100 or not 0 <= hp <= cap:
        return 1, '追加的自主训练 · 体力未读清，保留体力'
    if hp == cap:
        return 0, f'追加的自主训练 · 体力已满 {hp}/{cap}，自主训练'
    return 1, f'追加的自主训练 · 体力 {hp}/{cap}，保留体力'


def _new_year_choice(known, title, opts, hp, cap, cost=0):
    """Apply fixed 体力 > Pt > 属性 priority for New Year 3-choice events."""
    if not isinstance(opts, (list, tuple)) or len(opts) != 3:
        return None
    sid = str((known or {}).get('story_id') or '')
    tkey = _key(title)
    if re.fullmatch(r'50\d{4}102', sid) or tkey == '新年祈福':
        label, threshold, energy_fallback, pt_fallback = '新年祈福', 15, 0, 2
    elif re.fullmatch(r'50\d{4}101', sid) or tkey == '新年的抱负':
        label, threshold, energy_fallback, pt_fallback = '新年的抱负', 10, 1, 2
    else:
        return None
    energy_idx = next((i for i, t in enumerate(opts) if '体力+' in str(t) and '体力-' not in str(t)), energy_fallback)
    pt_idx = next((i for i, t in enumerate(opts) if '技能点数+' in str(t)), pt_fallback)
    if cost == 0 and type(hp) is int and type(cap) is int and cap >= 100 and 0 <= hp <= cap:
        if cap - hp >= threshold:
            return energy_idx, f'{label} · 体力 {hp}/{cap}，优先体力'
        return pt_idx, f'{label} · 体力较满 {hp}/{cap}，优先技能点数'
    return energy_idx, f'{label} · 体力未读清，默认优先体力'


def rank_effect(text, mood, hp, weights, cap=100, conserve=True, *, turn=None, race_turns=(), distance_type='any',
                hint_weights=None, pt_weight=0.0):
    """Score local effect descriptions and visible OCR with the same weights."""
    if _UNLOCK_OUTING.search(text):
        return 500.
    if not text.strip():
        return 0.0
    eff_cap = max(100, int(cap or 100))
    outcomes = [v.strip() for v in re.split(r'分[歧岐支]\s*[1-9]',text) if v.strip()]
    if len(outcomes)>1:
        values=[rank_effect(v,mood,hp,weights,eff_cap,conserve,turn=turn,race_turns=race_turns,
                            distance_type=distance_type,hint_weights=hint_weights,pt_weight=pt_weight) for v in outcomes]
        return round(.5*min(values)+.5*sum(values)/len(values),2)
    total=0.
    coeff = dict(zip(('速度','耐力','力量','毅力','智力'), weights))
    pt_scale = 1.0 + 0.45 * min(max(float(pt_weight or 0.0), 0.0), 2.0)
    coeff.update({'体力':_energy_coeff(hp, eff_cap, conserve, turn=turn, race_turns=race_turns),
                  '体力最大值':2., '干劲':22. if mood<5 else 0.,
                  '友情槽':_bond_coeff(turn), '技能点数':.54*pt_scale, '启发等级':4.5})
    for word,sign,value in re.findall(r'(体力最大值|体力|速度|耐力|力量|毅力|智力|技能点数|干劲|友情槽|启发等级)([+\-])(\d{1,3})',text):
        number = min(int(value),100)
        if word=='体力' and sign=='+':
            number=min(number,max(0,eff_cap-hp))
        if word=='体力' and sign=='-':
            total -= 2.8*number
            continue
        if word=='友情槽' and ('未编入卡组'in text or '理事长'in text):
            continue
        unit = next(hint_weights,4.5) if hint_weights is not None and word=='启发等级' and sign=='+' else coeff[word]
        total += (1 if sign=='+' else -1)*number*unit
    for sign,value in re.findall(r'全部竞技等级([+\-])(\d{1,2})',text):
        total += (1 if sign=='+' else -1)*min(int(value),10)*15.0
    for sign,value,cnt in re.findall(r'随机属性([+\-])(\d{1,3})×([1-5])',text):
        total += (1 if sign=='+' else -1)*min(int(value),100)*(sum(weights)/5.0)*int(cnt)
    if '长距离' in text and distance_type == 'long':
        total+=6
    if '讨人喜欢○' in text:
        total += 18. if '(随机)' not in text else 9.
    if '练习上手○' in text:
        total += 14. if '(随机)' not in text else 7.
    if '注目株○' in text:
        total += 10. if '(随机)' not in text else 5.
    if '清除负面状态' in text:
        total += 6.
    if re.search('长胖|皮肤异常|不擅长训练|懒惰|夜不能寐|中断|事件结束|事件终止|失败时',text):
        total-=66
    return round(total,2)


def select_effects(opts, mood, hp, weights, cap=100, conserve=True, *, turn=None, race_turns=(), bonuses=None,
                   distance_type='any', advice=None, observed_hp=None, pt_weight=0.0):
    scores=[rank_effect(t,mood,hp,weights,cap,conserve,turn=turn,race_turns=race_turns,distance_type=distance_type,
                        hint_weights=iter(advice['rows'][i]['weights']) if advice else None,
                        pt_weight=pt_weight) for i,t in enumerate(opts)]
    if bonuses and len(bonuses)==len(scores):
        scores=[round(s+b,2) for s,b in zip(scores,bonuses)]
    allowed=list(range(len(scores)))
    if conserve:
        safe=[i for i,t in enumerate(opts) if not re.search(r'体力[-−ー]\d+',t)
              and not re.search('长胖|事件终止|事件中断|不擅长训练',t)]
        if safe:
            allowed=safe
    if advice and not any(_UNLOCK_OUTING.search(t) for t in opts):
        allowed=preferred_options(advice,allowed,opts,observed_hp,cap)
    return max(allowed,key=scores.__getitem__),scores


_GENERIC_TITLES = {'事件', '协助卡事件', '养成优俊少女事件', '育成优俊少女事件', '剧情事件'}


def _event_title(labels, known):
    for text, x, y in labels:
        if 239 <= y <= 282 and 74 <= x < 542 and text.strip():
            return text
    for text, x, y in labels:
        if 185 <= y <= 310 and 74 <= x < 560:
            key = _key(text)
            if key and key not in _GENERIC_TITLES:
                return text
    return str((known or {}).get('name') or '')


def _option_row_matches(a: str, b: str) -> bool:
    return bool(a and b and (a == b or (min(len(a), len(b)) >= 3 and (a in b or b in a))))


def _ryoka_unlock(known, names):
    if len(names) != 2:
        return False
    if known:
        return str(known.get('story_id')) == '809044004'
    return '攻击BOSS' in names[0] and bool(re.search('都留岐[凉涼]花', names[1]))


def _row_names(page, points):
    return [''.join(s for s,_,yy in page.labels if abs(yy-y)<39) for _,y in points]


def _recheck_option(eyes, before, after, points, fresh, old_names, fresh_names):
    """One disagreeing line on a stable event. Re-read both sides of the modal."""
    if (not callable(getattr(eyes,'read',None)) or len(old_names) < 2
            or not all(old_names) or not all(fresh_names)
            or len(old_names) != len(fresh_names)
            or not after.has('选项效果',790,1185)
            or after.has('取消|关闭|购买|支付|确认',650,1250)):
        return None
    changed = [i for i,(a,b) in enumerate(zip(old_names, fresh_names)) if a != b]
    if len(changed) != 1:
        return None
    i = changed[0]
    a,b = old_names[i],fresh_names[i]
    if not one_glyph_noise(a,b) or a in fresh_names or b in old_names:
        return None
    y0,y1 = points[i][1],fresh[i][1]
    old = reread_label(eyes,before,a,(0,y0-38,720,y0+39),_key)
    if not old or _key(old) not in (a,b):
        return None
    new = reread_label(eyes,after,b,(0,y1-38,720,y1+39),_key)
    if new and _key(old) == _key(new):
        return i,new
    return None


def _meal_by_gap(plan,known,opts,hp,cap):
    gap=plan.get('meal_gap')
    if (type(gap) is not int or not 0<=gap<=120 or type(hp) is not int
            or type(cap) is not int or not 0<=hp<=cap or cap<=0):
        return None
    from ..uaf_n1p0_parent.meal import standard_meal
    if not standard_meal((known or {}).get('story_id'),opts):
        return None
    return int(cap-hp>=gap)


def _manual_option(plan, known, names):
    key = str(known['story_id']) if known else ('809044004' if _ryoka_unlock(known, names) else None)
    if not key:
        return None
    forced = plan.get('event_choices',{}).get(key)
    if forced is not None:
        expected = plan.get('personal_event_option_counts',{}).get(key)
        if expected is not None and expected != len(names):
            raise Hold('角色事件选项数量与方案不一致，未按序号点击')
        if type(forced) is not int or not 1 <= forced <= len(names):
            raise Hold('指定事件选项不在当前可选范围')
    return forced


def _uaf_acupuncture_choice(p, plan, state):
    """Resolve user-configured acupuncture_policy for the 5-option CN event."""
    from ..auto_trainer.larc_acupuncture_policy import configured_policy, decide, observe_date
    policy = configured_policy(plan or {})
    day = None
    date_basis = None
    pct = None
    vit_basis = None
    if policy['mode'] == 'rules':
        obs = observe_date(getattr(p, 'im', None), getattr(p, 'text', '') or '')
        day = obs.get('day')
        date_basis = obs.get('basis')
        if day is None:
            turn = (state or {}).get('turn')
            if type(turn) is int and 0 <= turn < 72:
                day = -1 if turn < 12 else turn
                date_basis = 'state_turn'
        im = getattr(p, 'im', None)
        if im is not None:
            hp, cap, _ = vitality(im)
            if cap and cap > 0:
                pct = round(100.0 * hp / cap, 1)
                vit_basis = 'vitality_bar'
    decision = decide(policy, day=day, vitality=pct, date_basis=date_basis, vitality_basis=vit_basis)
    reason = decision.get('reason')
    if reason == 'acupuncture_fixed_choice':
        label = '针灸 · 固定选项'
    elif reason == 'acupuncture_condition_matched':
        label = '针灸 · 命中规则'
    else:
        label = '针灸 · 默认拒绝'
    return decision['choice_index'], label


class Events:
    def handle_options(self,p):
        if p.has('^选项$') and (pos:=p.point('^关闭$',670)):
            self.tap('effects-return',pos)
            return True
        if not (p.has('选项效果') or p.has('记录|跳过|缩短版',1180)):
            return False
        points = button_points(p)
        if (not points or (len(points) == 1 and callable(getattr(self, 'page', None)))) and p.has('选项效果'):
            p=self.page(.43)
            points=button_points(p) or points
        if not points:
            if p.has('选项效果'):
                raise Hold('有事件选项但按钮位置尚未确认，已禁止跳过')
            return False
        if not p.has('选项效果',790,1185) and p.has('确定|取消|关闭|是否|商量次数|购物|支付',820,1208):
            return False
        known = lookup(self.assets,p,self.plan,len(points))
        title = _event_title(p.labels, known)
        extra=resolve_additional_training(title,len(points),{})
        names = _row_names(p,points)
        source='仅一个可选项'
        identity_source = None
        forced = _manual_option(self.plan,known,names)
        acu_source = None
        needle_pair = acupuncture_followup_options(names) if len(points) == 2 else None
        if len(points)==2 and (acupuncture_title([title]) or needle_pair in (NEEDLE_REFUSE,NEEDLE_PROCEED)):
            pair=needle_pair
            if pair not in (NEEDLE_REFUSE,NEEDLE_PROCEED):
                raise Hold('针灸确认文字未读全，不按位置猜测')
            pending = self.state.get('acupuncture_pending_choice')
            if pair == NEEDLE_REFUSE:
                choice = 0
                purpose = 'needle-decline'
            else:
                choice = 0 if (type(pending) is int and 1 <= pending <= 4) else 1
                purpose = 'needle-proceed' if choice == 0 else 'needle-decline'
            self.save(acupuncture_pending_choice=None)
            self.log.event('event',title=title,story_id=known and known['story_id'],options=names,
                           visible_effects=[],scores=[],chosen=choice+1,source='针灸确认',
                           message='针灸确认 · '+pair[choice])
            self.tap(purpose,points[choice],limit=3)
            self.log.wait(.47)
            return True
        if len(points)==5 and (acupuncture_title([title]) or acupuncture_five_options(names)) and forced is None:
            forced, acu_source = _uaf_acupuncture_choice(p, self.plan, self.state)
            self.save(acupuncture_pending_choice=forced)
        evaluate=(len(points)>1 and forced is None and not extra
                  and not _ryoka_unlock(known,names) and not any('攻击BOSS' in s for s in names))
        from_library=local_effects(self.assets,known,self.plan,len(points)) if evaluate else []
        opts=from_library
        resolved_source='本地事件库' if from_library else ''
        if evaluate and not opts:
            uni_opts,uni_src=universal_event_effects(known,title,len(points))
            if uni_opts:
                opts,resolved_source=uni_opts,uni_src
        ckey=_cache_key(self.plan,known,len(points)) if evaluate else None
        if evaluate and not opts and ckey:
            cached_opts=_load_cached_event(self.state,self.log.root.parent,ckey,len(points))
            if cached_opts:
                opts,resolved_source=cached_opts,'已缓存选项效果'
        if evaluate and not opts and not p.point('选项效果',790,1185):
            p=self.page(.35)
            points=button_points(p) or points
        if evaluate and not opts and (button:=p.point('选项效果',790,1185)):
            self.tap('event-effects',button)
            for attempt in range(8):
                detail=self.page(.5 if not attempt else .22)
                if detail.has('^选项$') and (back:=detail.point('^关闭$',680)):
                    if attempt < 7 and not _bar(detail) and len(effects(detail)) < len(points):
                        continue
                    break
            else:
                raise Hold('未打开选项效果，停止推进')
            self.log.shot(detail.im,'effects')
            more=[]
            while bar:=_bar(more[-1] if more else detail):
                if bar[1]>=447:
                    break
                if len(more)>=5:
                    raise Hold('选项效果未完整显示，禁止按半页内容选项')
                self.dev.swipe('scroll-effects',473,757,473,540,500)
                tail=self.page(.60)
                for _ in range(2):
                    if tail.has('^选项$') and tail.has('^关闭$'):
                        break
                    tail=self.page(.20)
                if not tail.has('^选项$') or not tail.has('^关闭$'):
                    raise Hold('滚动后未能确认选项效果框')
                self.log.shot(tail.im,'effects-more')
                prev_page = more[-1] if more else detail
                try:
                    shift = _offset(prev_page, tail)
                except Hold:
                    retry_tail = self.page(.35)
                    if not retry_tail.has('^选项$') or not retry_tail.has('^关闭$'):
                        raise
                    tail = retry_tail
                    shift = _offset(prev_page, tail)
                if shift == 0:
                    break
                more.append(tail)
            opts=effects(detail,more)
            if not more and len(opts) < len(points):
                for _ in range(2):
                    settled = self.page(.28)
                    if not (settled.has('^选项$') and (settled_back := settled.point('^关闭$', 680))):
                        break
                    detail, back = settled, settled_back
                    more = []
                    while bar := _bar(more[-1] if more else detail):
                        if bar[1] >= 447:
                            break
                        if len(more) >= 5:
                            raise Hold('选项效果未完整显示，禁止按半页内容选项')
                        self.dev.swipe('scroll-effects', 473, 757, 473, 540, 500)
                        tail = self.page(.60)
                        for _ in range(2):
                            if tail.has('^选项$') and tail.has('^关闭$'):
                                break
                            tail = self.page(.20)
                        if not tail.has('^选项$') or not tail.has('^关闭$'):
                            raise Hold('滚动后未能确认选项效果框')
                        self.log.shot(tail.im, 'effects-more')
                        prev_page = more[-1] if more else detail
                        try:
                            shift = _offset(prev_page, tail)
                        except Hold:
                            retry_tail = self.page(.35)
                            if not retry_tail.has('^选项$') or not retry_tail.has('^关闭$'):
                                raise
                            tail = retry_tail
                            shift = _offset(prev_page, tail)
                        if shift == 0:
                            break
                        more.append(tail)
                    opts = effects(detail, more)
                    if len(opts) >= len(points):
                        break
            self.tap('hide-effects',back)
            # Do not let the override list choose its own identity. Require
            # an exact, unique match across all ordered effect rows.
            inferred = None
            if not known and len(opts)==len(points):
                from .event_identity import from_effects
                inferred=from_effects(self.assets,opts,self.state)
            # Use the live row positions. A fading title can disappear while
            # the same options slide together by more than one text height.
            previous = None
            unrelated = 0
            corrected_row = None
            tried_recheck = False
            old_names = [_key(s) for s in names]
            # The first capture and the first frame after closing can both
            # omit the same row. Wait for all rows seen in the effects panel.
            expected_count = max(len(points), len(opts))
            expanded = expected_count > len(points)
            for attempt in range(12):
                current = self.page(.42 if not attempt else .28)
                fresh = button_points(current)
                if current.has('^选项$') or len(fresh) != expected_count:
                    if current.has('^选项$') and attempt in (4, 8) and (retry_back := current.point('^关闭$', 680)):
                        self.tap('hide-effects', retry_back, limit=3)
                    previous = None
                    unrelated = 0
                    mismatch = '返回事件后选项布局变化'
                    continue
                current_title = _key(_event_title(current.labels, None))
                original_title = _key(title)
                if current_title in _GENERIC_TITLES:
                    current_title = ''
                if original_title in _GENERIC_TITLES:
                    original_title = ''
                fresh_names = list(map(_key,_row_names(current,fresh)))
                if expanded and not all(fresh_names):
                    mismatch = '返回事件后选项文字未读全，未点击'
                    continue
                same_title = bool(original_title and original_title == current_title)
                title_conflict = bool(current_title and original_title and current_title != original_title)
                if title_conflict and (known or inferred) and all(old_names) and old_names == fresh_names:
                    # An alias is valid only for the same independently resolved
                    # event with the entire ordered list still visible.
                    rebound=lookup(self.assets,current,self.plan,len(fresh))
                    if rebound and rebound['story_id'] == (known or inferred)['story_id']:
                        if known:
                            titles = {_key(t) for t in (known.get('name'), *(known.get('aliases') or [])) if t}
                            title_conflict = not {original_title, current_title} <= titles
                        else:
                            title_conflict = False
                if expanded:
                    old_non_empty = [a for a in old_names if a]
                    pos = 0
                    matched_old = True
                    for a in old_non_empty:
                        found = next((j for j in range(pos, len(fresh_names)) if _option_row_matches(a, fresh_names[j])), None)
                        if found is None:
                            matched_old = False
                            break
                        pos = found + 1
                    same_rows = bool(old_non_empty) and matched_old
                    moved = bool(old_non_empty) and not matched_old
                else:
                    same_rows = any(_option_row_matches(a, b) for a, b in zip(old_names, fresh_names))
                    moved = any(a and b and not _option_row_matches(a,b) for a,b in zip(old_names,fresh_names))
                    if moved and same_title and same_rows and unrelated and not tried_recheck:
                        tried_recheck = True
                        corrected_row = _recheck_option(getattr(self,'eyes',None), p, current,
                                                        points, fresh, old_names, fresh_names)
                        if corrected_row:
                            moved = False
                if not title_conflict and not moved and (same_title or same_rows):
                    if (not known and not current_title and not inferred and attempt == 0
                            and self.plan.get('event_choices')):
                        continue  # Allow a fading header one more observation.
                    p, points = current, fresh
                    break
                mismatch = '返回事件后标题或选项变化'
                changed = moved or title_conflict
                unrelated = unrelated+1 if changed else 0
                # A single blurred line can outlast the close animation. It
                # earns two more reads, never a tap on mismatched text.
                settling = (same_title and not expanded and len(old_names) >= 2
                            and all(old_names) and all(fresh_names)
                            and sum(a != b for a, b in zip(old_names, fresh_names)) == 1)
                if unrelated >= (5 if settling else 3):
                    raise Hold(mismatch)
                # No readable identity yet. Two stable, unobscured sets of
                # option buttons are enough when no text contradicts them.
                if (not expanded and not changed and current.has('选项效果',790,1185)
                        and not any(a and b for a,b in zip(old_names,fresh_names))
                        and not current.has('取消|关闭|购买|支付|确认',650,1250)):
                    if previous and all(abs(x-y)<=6 for (_,x),(_,y) in zip(previous,fresh)):
                        p, points = current, fresh
                        break
                    previous = fresh
                else:
                    previous = None
            else:
                raise Hold(mismatch)
            # Refresh on same-size returns too. The effect panel may have
            # obscured the title, or the first capture had too few buttons.
            names = _row_names(p,points)
            if corrected_row:
                index, corrected = corrected_row
                names[index] = corrected
            rebound = lookup(self.assets,p,self.plan,len(points))
            if rebound and (known or inferred) and rebound['story_id'] != (known or inferred)['story_id']:
                raise Hold('返回事件后标题与选项效果不一致，未点击')
            if rebound and not known:
                identity_source='返回后识别标题'
            known = rebound or known
            if not known and inferred and all(old_names) and old_names==list(map(_key,names)):
                known=inferred
                identity_source='各项效果唯一匹配'
            title = (known['name'] if identity_source=='各项效果唯一匹配'
                     else _event_title(p.labels,known) or title)
            extra = resolve_additional_training(title,len(points),{})
            forced = _manual_option(self.plan,known,names)
            if len(points)==5 and (acupuncture_title([title]) or acupuncture_five_options(names)) and forced is None:
                forced, acu_source = _uaf_acupuncture_choice(p, self.plan, self.state)
                self.save(acupuncture_pending_choice=forced)
            ckey = _cache_key(self.plan,known,len(points)) if identity_source is None else None
            if ckey and len(opts)==len(points) and all(s.strip() for s in opts):
                learned=dict(self.state.get('learned_events') or {})
                learned[ckey]=list(opts)
                self.save(learned_events=learned)
                _store_cached_event(self.log.root.parent,ckey,opts)
        scores=[]
        meal=None
        advice=None
        idx=0
        if forced:
            idx,source=forced-1,acu_source or ('针灸 · 默认拒绝' if forced==5 and acupuncture_title([title]) else '方案指定')
        elif (extra and len(points)==2 and self.plan.get('uaf_extra_practice') in (1,2)):
            idx,source=self.plan['uaf_extra_practice']-1,'追加的自主训练 · 方案指定'
        elif extra:
            # The cached value predates this training. A dark, unsettled cost
            # segment can also make the previous full bar look current.
            hp,cap,cost=vitality(p.im)
            idx,source=choose_additional_training_option(hp if cost == 0 else None, cap)
        elif _ryoka_unlock(known,names):
            # On this two-choice event the first option is the unlock. A missed
            # BOSS glyph must not send the choice to generic stat scoring.
            idx,source=0,'解锁凉花外出'
        elif any('攻击BOSS' in s for s in names):
            idx=next(i for i,s in enumerate(names) if '攻击BOSS' in s)
            source='解锁凉花外出'
        elif len(opts)==len(points) and opts:
            hp,cap,cost=vitality(p.im)
            ny = _new_year_choice(known, title, opts, hp, cap, cost) if len(points) == 3 else None
            if ny is not None:
                idx, source = ny
            else:
                fixed_turns = self.state.get('uaf_fixed', self.plan.get('goals') or ())
                sched_turns = self.state.get('uaf_schedule', self.plan.get('schedule') or {})
                race_turns = frozenset(int(x) for x in fixed_turns) | frozenset(int(k) for k in sched_turns)
                bonuses = _skill_preference_bonuses(known, self.plan, len(opts))
                prefs=self.plan.get('event_skill_preferences')
                if prefs:
                    advice=route_advice(known,opts,prefs,self.state,self.log.root.name)
                    if advice:
                        # The old 830161003 bonus must not reward a disabled hint.
                        bonuses=[0. if row['ignored'] else b for row,b in zip(advice['rows'],bonuses)]
                base_weights = self.policy.profile.get('weights', [1., 1.25, 1., .85, 1.])
                if self.plan.get('mode') == 'parent':
                    cur_stats = None
                    if p.im is not None:
                        try:
                            ns = numeric_stats(p.im)[:5]
                            if len(ns) == 5 and all(type(v) is int for v in ns):
                                cur_stats = ns
                        except Exception:
                            cur_stats = None
                    if cur_stats is None:
                        cur_stats = self.state.get('stats')
                    eff_weights = parent_event_stat_weights(cur_stats, self.state.get('stat_caps'), base_weights)
                    distance_type = 'any'
                else:
                    eff_weights = base_weights
                    distance_type = ((self.plan.get('skill_target') or {}).get('distance_type') or 'any')
                idx,scores=select_effects(opts,self.state.get('mood',3),self.state.get('hp',70) if hp is None else hp,
                                          eff_weights,cap or 100,
                                          self.plan.get('conserve_energy',True),
                                          turn=self.state.get('turn'),race_turns=race_turns,
                                          bonuses=bonuses,distance_type=distance_type,
                                          advice=advice,observed_hp=hp if cap else None,
                                          pt_weight=float((self.plan.get('profile') or {}).get('pt_weight',0.0)) if self.plan.get('mode')=='regular' else 0.0)
                source=resolved_source or '游戏内选项效果'
                if advice:
                    source+=' · '+choice_reason(advice,idx)
                # A forced choice, extra training and unlock events take precedence above.
                meal_strategy = _MEAL_STRATEGIES.get(self.plan.get('strategy_id'))
                override=_meal_by_gap(self.plan,known,opts,hp,cap)
                if override is not None:
                    idx=override
                    source='吃饭 · 按方案体力缺口'
                elif self.plan.get('mode')=='parent' and meal_strategy:
                    meal=self.policy.engine.choose_meal(
                        story_id=(known or {}).get('story_id'), effects=opts, vitality=hp, capacity=cap,
                        turn=self.state.get('turn'), pending=self.state.get('pending'), race_turns=race_turns,
                        tracked_grid=self.state.get('tracked_grid'), pending_grid=self.state.get('pending_grid'),
                        mood=self.state.get('mood'))
                    if meal and meal['choice'] in (1,2):
                        meal['previous_choice']=idx+1
                        idx=meal['choice']-1
                        source=meal_strategy+' 吃饭 · '+source
        elif len(points)>1:
            raise Hold('选项和收益没有逐项对应，已停止跳过')
        if not known and not forced and not extra and len(points)>1 and self.plan.get('event_choices'):
            frame=self.log.shot(p.im,'unknown-event-title')
            self.log.event('event-unmatched',frame=frame if isinstance(frame,str) else None,
                           message='未能唯一识别事件，无法核对方案指定，本次按可见效果选择。')
        self.log.event('event',title=title,story_id=known and known['story_id'],options=names,
                       visible_effects=[] if resolved_source else opts,local_effects=opts if resolved_source else from_library,
                       scores=scores,chosen=idx+1,source=source,
                       message=f'事件 {title[:19]} · 第 {idx+1} 项 · {source}',
                       **({'identity_source':identity_source} if identity_source else {}),
                       **({'skill_route':advice['rows']} if advice else {}),
                       **({'meal':meal} if meal is not None else {}))
        dialog_lines = [s for s, _, yy in p.labels if 880 <= yy <= 1140]
        sig = hashlib.blake2s('|'.join([title, *names, *dialog_lines]).encode('utf-8'), digest_size=3).hexdigest()
        self.tap(f'event-{points[idx][1]}-{sig}', points[idx], limit=3)
        # CN support 10104 / 30188, 射中的是……: option 1 opens the chain.
        # Record the actual selection (including overrides), never just seeing
        # the event or an intended tap that failed.
        if source == '解锁凉花外出' or (idx == 0 and _ryoka_unlock(known,names)):
            self.save(unlocked=True)
        self.log.wait(.37)
        return True
