"""CN finish sequence. No paid retry, factor selection, reroll, retirement or shop routes."""
from __future__ import annotations

from functools import lru_cache
import json
from pathlib import Path
import re

import cv2
import numpy as np

from bridges.skills.backend.core.autonomous_training.skill_evolution import resolve_skill_evolution_page
from .device import Hold
from ..career_runtime.finish import FreeFinish, free_finish_button, initial_factor_button
from .opening import bright_green
from .skills import Skills

_APTITUDE_KEYS = ('turf', 'dirt', 'short', 'mile', 'middle', 'long', 'leader', 'front', 'betweener', 'chaser')
_GRADE_SCORE = {'SS': 8, 'S': 7, 'A': 6, 'B': 5, 'C': 4, 'D': 3, 'E': 2, 'F': 1, 'G': 0}


def _norm_evo_text(text: object) -> str:
    return re.sub(r'[\s！!？?。,.，、·・:：]', '', str(text or ''))


def _resolve_uaf_data_dir(assets=None) -> Path:
    if assets is not None:
        cand = Path(assets).parent / 'cn_uaf_end'
        if cand.is_dir():
            return cand
    return Path(__file__).resolve().parents[2] / 'data' / 'cn_uaf_end'


@lru_cache(maxsize=2)
def _load_uaf_skill_descs(data_dir: str) -> dict[str, str]:
    path = Path(data_dir) / 'skills.json'
    if not path.is_file():
        return {}
    entries = json.loads(path.read_text(encoding='utf-8')).get('entries') or []
    result: dict[str, str] = {}
    for row in entries:
        desc = str(row.get('description') or '')
        if not desc:
            continue
        for key in (row.get('name'), row.get('name_tw'), *(row.get('aliases') or [])):
            nk = _norm_evo_text(key)
            if nk and nk not in result:
                result[nk] = desc
    return result


@lru_cache(maxsize=2)
def _load_uaf_roster_aptitudes(data_dir: str) -> dict[str, dict[str, str]]:
    path = Path(data_dir) / 'roster.json'
    if not path.is_file():
        return {}
    entries = json.loads(path.read_text(encoding='utf-8')).get('entries') or []
    out: dict[str, dict[str, str]] = {}
    for row in entries:
        cid = str(row.get('card_id') or '')
        apt = row.get('aptitude')
        if cid and isinstance(apt, list) and len(apt) == len(_APTITUDE_KEYS):
            out[cid] = dict(zip(_APTITUDE_KEYS, apt))
    return out


def parse_skill_restrictions(text: str) -> dict[str, set[str]]:
    """Parse distance/style/surface restrictions from `<...>` or `＜...＞` tags."""
    distances: set[str] = set()
    styles: set[str] = set()
    surfaces: set[str] = set()
    tags = re.findall(r'[<＜]([^<>＜＞]+)[>＞]', str(text or ''))
    for tag in tags:
        if '短距离' in tag or '短距離' in tag:
            distances.add('short')
        if '英里' in tag or '一哩' in tag:
            distances.add('mile')
        if '中距离' in tag or '中距離' in tag:
            distances.add('middle')
        if '长距离' in tag or '長距離' in tag:
            distances.add('long')
        if '领跑' in tag or '逃' in tag:
            styles.add('leader')
        if '跟前' in tag or '前列' in tag or '先行' in tag:
            styles.add('front')
        if '居中' in tag or '差' in tag:
            styles.add('betweener')
        if '后追' in tag or '追' in tag:
            styles.add('chaser')
        if '草地' in tag or '芝' in tag:
            surfaces.add('turf')
        if '泥地' in tag or '沙地' in tag:
            surfaces.add('dirt')
    return {'distances': distances, 'styles': styles, 'surfaces': surfaces}


def _candidate_aptitude_score(restrictions: dict[str, set[str]], apt: dict[str, str]) -> float:
    axes = []
    if restrictions['distances']:
        axes.append(max((_GRADE_SCORE.get(apt.get(d, ''), -1) for d in restrictions['distances']), default=-1))
    if restrictions['styles']:
        axes.append(max((_GRADE_SCORE.get(apt.get(s, ''), -1) for s in restrictions['styles']), default=-1))
    if restrictions['surfaces']:
        axes.append(max((_GRADE_SCORE.get(apt.get(sf, ''), -1) for sf in restrictions['surfaces']), default=-1))
    if not axes:
        return 1.15
    lo = min(axes)
    if lo >= 7:
        return 1.12
    if lo == 6:
        return 1.10
    if lo in (4, 5):
        return 0.90
    if lo in (1, 2, 3):
        return 0.80
    return 0.70


def resolve_scenario_evolution_page(image, tokens, plan, *, assets=None, scroll_count=0) -> dict:
    """Resolve checkbox-based `剧本技能进化选择` modal for parent and regular runs."""
    if image is None or getattr(image, 'ndim', 0) != 3 or image.shape[:2] != (1280, 720):
        return {'error': 'invalid_frame'}
    good = [
        t for t in (tokens or ())
        if isinstance(t, dict)
        and isinstance(t.get('bbox'), list)
        and len(t['bbox']) == 4
        and all(isinstance(v, (int, float)) for v in t['bbox'])
        and t.get('confidence', 0) >= 0.80
    ]

    banner_tokens = sorted(
        (t for t in good if 35 <= t['bbox'][0] and 1010 <= t['bbox'][1] and t['bbox'][2] <= 590 and t['bbox'][3] <= 1098),
        key=lambda t: (t['bbox'][1], t['bbox'][0]),
    )
    banner_text = ''.join(_norm_evo_text(t.get('text')) for t in banner_tokens)
    m_rem = re.search(r'还可选择\s*(\d+)', banner_text)
    if m_rem:
        remaining_choices = int(m_rem.group(1))
    elif any(k in banner_text for k in ('已达', '上限', '0个', '无法选择更多')):
        remaining_choices = 0
    else:
        return {'error': 'banner_unreadable'}

    confirm_toks = [
        t for t in good
        if _norm_evo_text(t.get('text')) == '确定'
        and 360 <= t['bbox'][0] and 1120 <= t['bbox'][1]
        and t['bbox'][2] <= 670 and t['bbox'][3] <= 1245
    ]
    if confirm_toks:
        cb = confirm_toks[0]['bbox']
        confirm_point = (int((cb[0] + cb[2]) // 2), int((cb[1] + cb[3]) // 2))
    else:
        confirm_point = (519, 1183)
    confirm_ok = bool(bright_green(image, *confirm_point))

    card_roi = image[120:1010, 100:690]
    phsv = cv2.cvtColor(card_roi, cv2.COLOR_BGR2HSV)
    pink = (
        (phsv[:, :, 0] >= 140) & (phsv[:, :, 0] <= 179)
        & (phsv[:, :, 1] >= 40) & (phsv[:, :, 2] >= 150)
    ).astype(np.uint8)
    num, _lbl, stats, _cen = cv2.connectedComponentsWithStats(pink)
    pink_cards = sorted(
        (
            (120 + int(stats[i, cv2.CC_STAT_TOP]), int(stats[i, cv2.CC_STAT_HEIGHT]))
            for i in range(1, num)
            if stats[i, cv2.CC_STAT_WIDTH] >= 250 and stats[i, cv2.CC_STAT_HEIGHT] >= 50
        ),
        key=lambda r: r[0],
    )
    if not pink_cards:
        return {'error': 'no_pink_cards_detected'}

    cb_roi = cv2.cvtColor(image[120:1010, 25:98], cv2.COLOR_BGR2GRAY)
    cb_edges = cv2.Canny(cb_roi, 30, 90)
    cnts, _ = cv2.findContours(cb_edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    raw_cbs = []
    for c in cnts:
        x, y, w, h = cv2.boundingRect(c)
        if 32 <= w <= 68 and 32 <= h <= 68:
            raw_cbs.append((25 + x + w // 2, 120 + y + h // 2))
    raw_cbs.sort(key=lambda pt: pt[1])
    cb_centers: list[tuple[int, int]] = []
    for cx, cy in raw_cbs:
        if not cb_centers or abs(cy - cb_centers[-1][1]) > 20:
            cb_centers.append((cx, cy))

    data_dir = str(_resolve_uaf_data_dir(assets))
    skill_descs = _load_uaf_skill_descs(data_dir)
    apt = _load_uaf_roster_aptitudes(data_dir).get(str((plan or {}).get('uma_id') or ''), {})
    mode = (plan or {}).get('mode') or 'regular'
    evo_policy = (plan or {}).get('evolution_policy') or {}
    master_disabled = (evo_policy.get('enabled') is False)
    policy_disabled = (
        master_disabled
        or str(evo_policy.get('default_branch') or '').strip() in {'skip', 'none', 'no_evolve'}
    )
    overrides_norm = {} if master_disabled else {
        _norm_evo_text(k): str(v).strip()
        for k, v in (evo_policy.get('overrides') or {}).items()
        if _norm_evo_text(k) and isinstance(v, str) and v.strip()
    }
    st = (plan or {}).get('skill_target') or {}
    td = st.get('distance_type') or 'any'
    ts = st.get('style') or 'any'
    tf = st.get('surface') or 'any'
    t_sta = (((plan or {}).get('profile') or {}).get('target') or [1650, 1450, 1250, 1050, 1200])[1]

    cards: list[dict] = []
    clipped = False
    prev_y1 = 120
    for y0, height_h in pink_cards:
        y1 = y0 + height_h
        matched_cbs = [pt for pt in cb_centers if y0 - 80 <= pt[1] <= y0 + 35]
        if matched_cbs:
            cb_x, cb_y = min(matched_cbs, key=lambda pt: abs(pt[1] - (y0 - 20)))
        else:
            cb_x, cb_y = 64, max(140, y0 - 20)
        if not (140 <= cb_y <= 995):
            prev_y1 = y1
            continue

        cb_patch = image[max(120, cb_y - 26):min(1010, cb_y + 26), max(25, cb_x - 28):min(98, cb_x + 28)]
        checked = False
        if cb_patch.size > 0:
            chsv = cv2.cvtColor(cb_patch, cv2.COLOR_BGR2HSV)
            checked = float(
                ((chsv[:, :, 0] >= 35) & (chsv[:, :, 0] <= 85)
                 & (chsv[:, :, 1] >= 80) & (chsv[:, :, 2] >= 120)).mean()
            ) >= 0.08

        base_cands = sorted(
            (
                t for t in good
                if t['bbox'][0] >= 100 and prev_y1 <= t['bbox'][1] < cb_y
                and not str(t.get('text') or '').strip().startswith(('<', '＜', '〈'))
            ),
            key=lambda t: t['bbox'][1],
        )
        base_skill = _norm_evo_text(base_cands[0]['text']) if base_cands else ''

        inside_cands = sorted(
            (
                t for t in good
                if 100 <= t['bbox'][0] and t['bbox'][2] <= 695
                and y0 <= t['bbox'][1] and t['bbox'][3] <= y1 + 8
            ),
            key=lambda t: (t['bbox'][1], t['bbox'][0]),
        )
        name_cands = [
            t for t in inside_cands
            if not str(t.get('text') or '').strip().startswith(('<', '＜', '〈'))
        ]
        evolved_skill = _norm_evo_text(name_cands[0]['text']) if name_cands else ''
        prev_y1 = y1
        if not evolved_skill:
            if y1 >= 975:
                clipped = True
                break
            return {'error': 'evolved_skill_unreadable'}

        combined_text = ' '.join(str(t.get('text') or '') for t in inside_cands)
        db_desc = skill_descs.get(evolved_skill, '')
        restrictions = parse_skill_restrictions(f'{combined_text} {db_desc}')
        score = _candidate_aptitude_score(restrictions, apt)

        override_val = overrides_norm.get(base_skill) or overrides_norm.get(evolved_skill)
        explicit_want = None
        if override_val is not None:
            if override_val in {'skip', 'none', 'no_evolve'}:
                want = False
                explicit_want = False
            elif override_val in {'default', 'original', 'scenario', 'branch_1', 'branch_2'}:
                want = True
                explicit_want = True
            else:
                want = _norm_evo_text(override_val) == evolved_skill
                explicit_want = want
        elif policy_disabled:
            want = False
        elif mode == 'parent':
            want = True
        else:
            if not restrictions['distances']:
                dist_ok = True
            elif td in ('short', 'mile', 'middle', 'long'):
                dist_ok = td in restrictions['distances']
            else:
                if t_sta > 1280:
                    inferred = {'long'}
                elif t_sta > 880:
                    inferred = {'middle'}
                else:
                    inferred = {d for d in ('short', 'mile') if apt.get(d) in ('A', 'S', 'SS')} or {'short', 'mile'}
                dist_ok = bool(inferred) and (inferred <= restrictions['distances'])

            if not restrictions['styles']:
                style_ok = True
            elif ts in ('leader', 'front', 'betweener', 'chaser'):
                style_ok = ts in restrictions['styles']
            else:
                style_ok = False

            if not restrictions['surfaces']:
                surf_ok = True
            elif tf in ('turf', 'dirt'):
                surf_ok = tf in restrictions['surfaces']
            else:
                surf_ok = all(apt.get(sf) in ('A', 'S', 'SS') for sf in restrictions['surfaces'])

            want = bool(dist_ok and style_ok and surf_ok)

        cards.append({
            'base_skill': base_skill,
            'evolved_skill': evolved_skill,
            'point': (int(cb_x), int(cb_y)),
            'checked': checked,
            'want': want,
            'explicit_want': explicit_want,
            'score': score,
            'restrictions': {k: sorted(v) for k, v in restrictions.items()},
        })

    if not cards:
        return {'error': 'no_usable_cards'}

    if mode == 'parent' and not policy_disabled:
        total_quota = sum(1 for c in cards if c['checked']) + remaining_choices
        auto_cands = [c for c in cards if c['explicit_want'] is None and c['want']]
        fixed_used = sum(1 for c in cards if c['explicit_want'] is True)
        keep_n = max(0, total_quota - fixed_used)
        if len(auto_cands) > keep_n:
            ranked = sorted(range(len(auto_cands)), key=lambda i: (-auto_cands[i]['score'], i))
            for i in ranked[keep_n:]:
                auto_cands[i]['want'] = False

    for card in cards:
        if card['checked'] and not card['want']:
            return {'action': 'toggle', 'point': card['point'], 'cards': cards, 'remaining': remaining_choices}

    want_unchecked = [c for c in cards if c['want'] and not c['checked']]
    if want_unchecked and remaining_choices > 0:
        best = max(want_unchecked, key=lambda c: c['score'])
        return {'action': 'toggle', 'point': best['point'], 'cards': cards, 'remaining': remaining_choices}

    has_positive_override = any(v not in {'skip', 'none', 'no_evolve'} for v in overrides_norm.values())
    if remaining_choices > 0 and scroll_count < 3 and ((not policy_disabled) or has_positive_override):
        sb = cv2.cvtColor(image[125:1005, 688:706], cv2.COLOR_BGR2HSV)
        dark_rows = ((sb[:, :, 1] < 80) & (sb[:, :, 2] < 195)).mean(axis=1) >= 0.35
        idx = 0
        best_seg = None
        n_rows = len(dark_rows)
        while idx < n_rows:
            if not dark_rows[idx]:
                idx += 1
                continue
            start = idx
            while idx < n_rows and dark_rows[idx]:
                idx += 1
            if idx - start >= 40 and (best_seg is None or (idx - start) > (best_seg[1] - best_seg[0])):
                best_seg = (start, idx)
        if clipped or (best_seg is not None and best_seg[1] < (n_rows - 30)):
            return {'action': 'scroll', 'gesture': (360, 880, 360, 420, 520), 'cards': cards, 'remaining': remaining_choices}

    if confirm_ok:
        return {'action': 'confirm', 'point': confirm_point, 'cards': cards, 'remaining': remaining_choices}
    return {'error': 'confirm_not_ready'}


class Finish(Skills,FreeFinish):
    final_turn = 77

    def can_finish(self):
        return self.state['turn']==self.final_turn and bool(self.state.get('pending') or self.state.get('adopted_terminal'))

    def evolve(self,p):
        if p.has('^(?:觉醒)?技能进化选择$',0,115):
            from .plan import outfit_evolution
            policy=self.plan.get('evolution_policy') or dict(enabled=True,default_branch='original')
            # Older frozen plans still store the editor's per-outfit IDs.
            policy=outfit_evolution(policy,self.plan.get('uma_id'))
            decision=resolve_skill_evolution_page(p.im,p.info.get('tokens',[]),policy,
                evolution_anchor=self.state.get('evolution_anchor'),
                awakening=p.has('^觉醒技能进化选择$',0,115)) or {}
            actions=decision.get('actions',{})
            self.log.event('evolution-page',groups=decision.get('evolution_sections',[]),
                           pending=decision.get('evolution_pending'),actions=list(actions))
            if scroll:=actions.get('scroll_skill_evolution'):
                n=self.state.get('evolution_scrolls',0)
                if n>=4:
                    raise Hold('未能完整显示技能进化选项')
                self.log.shot(p.im,'reveal-evolution')
                self.save(evolution_anchor=scroll['focus'],evolution_scrolls=n+1)
                self.tap('reveal-awakening',(*scroll['point'],*scroll['end'],520),limit=2)
                self.log.wait(.51)
                return True
            if pick:=actions.get('select_skill_evolution'):
                self.log.shot(p.im,'choose-evolution')
                self.tap('pick-awakening',pick['point'],limit=3)
                self.log.wait(.35)
                return True
            confirm=actions.get('confirm_skill_evolution_selection')
            if confirm and bright_green(p.im,*confirm['point']):
                self.log.shot(p.im,'review-awakening')
                self.tap('review-awakening',confirm['point'],limit=1)
                return True
            raise Hold('觉醒进化分支未确认，已保留选择')
        if p.has('^剧本技能进化选择$',0,115):
            n=self.state.get('scenario_evolution_scrolls',0)
            res=resolve_scenario_evolution_page(p.im,p.info.get('tokens',[]),self.plan,
                assets=getattr(self,'assets',None),scroll_count=n)
            self.log.event('scenario-evolution-page',action=res.get('action'),
                           remaining=res.get('remaining'),error=res.get('error'),
                           cards=[{'base':c['base_skill'],'evolved':c['evolved_skill'],
                                   'checked':c['checked'],'want':c['want'],'score':c['score']}
                                  for c in res.get('cards',())])
            if res.get('action')=='toggle':
                self.log.shot(p.im,'choose-scenario-evolution')
                self.tap('pick-scenario-evolution',res['point'],limit=4)
                self.log.wait(.35)
                return True
            if res.get('action')=='scroll':
                self.log.shot(p.im,'reveal-scenario-evolution')
                self.save(scenario_evolution_scrolls=n+1)
                self.tap('reveal-scenario-evolution',res['gesture'],limit=3)
                self.log.wait(.51)
                return True
            if res.get('action')=='confirm':
                self.log.shot(p.im,'review-scenario-evolution')
                self.tap('review-scenario-evolution',res['point'],limit=2)
                return True
            raise Hold('剧本技能进化分支未确认，已保留当前页面请人工确认')
        if (p.has('^(?:剧本)?技能进化确认$', 0, 480)
                and p.has('是否确定进化技能|尚未选择进化剧本技能|进化后将覆盖|进化技能|未选择')):
            pos = p.point('^确定$', 740, 1255, 360, 670)
            if not pos and p.has('^取消$', 1080, 1255, 60, 340) and bright_green(p.im, 518, 1184):
                pos = (518, 1184)
            if pos and bright_green(p.im, *pos):
                self.log.shot(p.im, 'evolution')
                self.tap('evolution-submit', pos, limit=2)
                return True
        return False
