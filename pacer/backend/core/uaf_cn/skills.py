"""Use only the selected terminal skill list for this career."""
from __future__ import annotations

from copy import deepcopy
from functools import lru_cache
import json
from pathlib import Path
import re

from ..career_runtime.screen import Hold
from ..auto_trainer.larc_target_skills import scenario_skill_catalog
from ..career_runtime.skills import TerminalSkills, terminal_identity

_APTITUDE_KEYS = ('turf', 'dirt', 'short', 'mile', 'middle', 'long', 'leader', 'front', 'betweener', 'chaser')
_GRADE_RANK = {'SS': 8, 'S': 7, 'A': 6, 'B': 5, 'C': 4, 'D': 3, 'E': 2, 'F': 1, 'G': 0}
_STYLE_MAP = {'领跑': 'leader', '跟前': 'front', '居中': 'betweener', '后追': 'chaser'}
_DISTANCE_KEYS = frozenset(('short', 'mile', 'middle', 'long'))
_STYLE_KEYS = frozenset(('leader', 'front', 'betweener', 'chaser'))


def _backend_root() -> Path:
    return Path(__file__).resolve().parents[2]


@lru_cache(maxsize=2)
def _roster_aptitudes(data_dir: str) -> dict[str, dict[str, str]]:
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


@lru_cache(maxsize=2)
def _planner_skill_restrictions(backend_root: str) -> dict[str, dict[str, frozenset[str]]]:
    path = scenario_skill_catalog(backend_root, 'uaf') / 'cn_skill_planner_catalog.json'
    if not path.is_file():
        return {}
    rows = json.loads(path.read_text(encoding='utf-8')).get('skills') or []
    index: dict[str, dict[str, frozenset[str]]] = {}
    for row in rows:
        cond = row.get('conditions') or {}
        distances = frozenset(d for d in (cond.get('distance') or ()) if d in _DISTANCE_KEYS)
        styles = frozenset(s for s in (cond.get('style') or ()) if s in _STYLE_KEYS)
        surfaces: set[str] = set()
        kb = row.get('knowledge') or {}
        desc = str(kb.get('description') or '')
        for tag in re.findall(r'[<＜]([^<>＜＞]+)[>＞]', desc):
            if '草地' in tag or '芝' in tag:
                surfaces.add('turf')
            if '泥地' in tag or '沙地' in tag:
                surfaces.add('dirt')
        if not surfaces:
            branches = kb.get('activation_branches') or []
            if branches and all('ground_type==2' in str(br.get('condition_code') or '') for br in branches):
                surfaces.add('dirt')
            elif branches and all('ground_type==1' in str(br.get('condition_code') or '') for br in branches):
                surfaces.add('turf')
        meta = {
            'distances': distances,
            'styles': styles,
            'surfaces': frozenset(surfaces),
        }
        ext = row.get('external_truth') or {}
        for key in (
            row.get('skill_id'),
            row.get('name_zh_cn'),
            ext.get('db_id'),
            kb.get('db_id'),
        ):
            if key:
                skey = str(key).strip()
                if skey and skey not in index:
                    index[skey] = meta
    return index


def _grade_from_tokens(tokens, x_lo, x_hi, y_lo, y_hi) -> str | None:
    hits = []
    for t in tokens or ():
        if not isinstance(t, dict):
            continue
        box = t.get('bbox')
        if not (isinstance(box, list) and len(box) == 4):
            continue
        txt = str(t.get('text') or '').strip().upper()
        if txt not in _GRADE_RANK:
            continue
        cx = (box[0] + box[2]) / 2.0
        cy = (box[1] + box[3]) / 2.0
        if x_lo <= cx <= x_hi and y_lo <= cy <= y_hi:
            hits.append((float(t.get('confidence', 0)), txt))
    if not hits:
        return None
    hits.sort(reverse=True)
    return hits[0][1]


def read_terminal_aptitudes(plan, *, page=None, eyes=None, identity=None, assets=None) -> dict[str, str]:
    """Read 10 aptitudes from roster, overlaid with live finish-screen OCR when present."""
    if assets is not None:
        data_dir = Path(assets).parent / 'cn_uaf_end'
    else:
        data_dir = _backend_root() / 'data' / 'cn_uaf_end'
    apts = dict(_roster_aptitudes(str(data_dir)).get(str((plan or {}).get('uma_id') or ''), {}))
    if isinstance(identity, dict):
        rs = identity.get('run_styles') or {}
        for cn, en in _STYLE_MAP.items():
            g = rs.get(cn)
            if g in _GRADE_RANK:
                apts[en] = g
    if page is not None:
        tokens = (getattr(page, 'info', None) or {}).get('tokens') or []
        token_cells = (
            ('turf', 538, 582, 591, 626),
            ('dirt', 650, 696, 591, 626),
            ('short', 538, 582, 636, 670),
            ('mile', 650, 696, 636, 670),
            ('middle', 538, 582, 671, 705),
            ('long', 650, 696, 671, 705),
            ('leader', 538, 582, 723, 756),
            ('front', 650, 696, 723, 756),
            ('betweener', 538, 582, 756, 790),
            ('chaser', 650, 696, 755, 790),
        )
        missing_crop_cells = []
        for key, x0, x1, y0, y1 in token_cells:
            g = _grade_from_tokens(tokens, x0, x1, y0, y1)
            if g is not None:
                apts[key] = g
            elif key in ('turf', 'dirt', 'short', 'mile', 'middle', 'long'):
                missing_crop_cells.append((key, x0, x1, y0, y1))
        if missing_crop_cells and eyes is not None and getattr(page, 'im', None) is not None:
            crop_specs = (
                ('turf', '草地', (471, 591, 582, 626)),
                ('dirt', '泥地', (590, 591, 699, 626)),
                ('short', '短距离', (471, 636, 582, 670)),
                ('mile', '英里', (590, 636, 699, 670)),
                ('middle', '中距离', (471, 671, 582, 705)),
                ('long', '长距离', (590, 671, 699, 705)),
            )
            missing_keys = {k for k, *_ in missing_crop_cells}
            to_read = [item for item in crop_specs if item[0] in missing_keys]
            try:
                values = eyes.read(page.im, [item[2] for item in to_read], .77)
                for (key, label, _), val in zip(to_read, values):
                    m = re.fullmatch(re.escape(label) + r'(SS|[SABCDEFG])', str(val or ''))
                    if m:
                        apts[key] = m.group(1)
            except Exception:
                pass
    return apts


def _skill_aptitude_bucket(entry: str, meta_index: dict, aptitudes: dict[str, str]) -> str:
    meta = meta_index.get(str(entry).strip())
    if not meta:
        return 'universal'
    distances = meta['distances']
    styles = meta['styles']
    surfaces = meta['surfaces']
    if not distances and not styles and not surfaces:
        return 'universal'
    axis_ranks = []
    if distances:
        axis_ranks.append(max((_GRADE_RANK.get(aptitudes.get(d, ''), -1) for d in distances), default=-1))
    if styles:
        axis_ranks.append(max((_GRADE_RANK.get(aptitudes.get(s, ''), -1) for s in styles), default=-1))
    if surfaces:
        axis_ranks.append(max((_GRADE_RANK.get(aptitudes.get(sf, ''), -1) for sf in surfaces), default=-1))
    if any(r < 0 for r in axis_ranks):
        return 'universal'
    lo = min(axis_ranks)
    if lo >= 7:
        return 's_apt'
    if lo == 6:
        return 'a_apt'
    if lo in (4, 5):
        return 'bc_apt'
    return 'low_apt'


def _has_runnable_skills(snapshot) -> bool:
    if not isinstance(snapshot, dict):
        return False
    avoid_set = set(snapshot.get('avoid') or ())
    if 'tiers' in snapshot:
        tiers = snapshot.get('tiers') or ()
        through = snapshot.get('through', len(tiers))
        active = tiers[:through] if type(through) is int and through > 0 else ()
        return any(
            s not in avoid_set
            for t in active if isinstance(t, dict)
            for s in (t.get('skills') or ())
        )
    return any(s not in avoid_set for s in (snapshot.get('skill_ids') or ()))


def filter_parent_terminal_list(snapshot, aptitudes, *, backend_root=None) -> dict:
    """Demote low aptitude requests without treating explicit entries as bans."""
    if not isinstance(snapshot, dict) or not aptitudes:
        return snapshot
    if 'tiers' not in snapshot and isinstance(snapshot.get('skill_ids'), list):
        tiers = [{'id': 'T0', 'label': '必学', 'skills': deepcopy(snapshot['skill_ids'])}]
        through = 1
    else:
        tiers = deepcopy(snapshot.get('tiers') or [])
        through = snapshot.get('through', len(tiers))
    if not tiers or type(through) is not int or through < 1:
        return snapshot
    meta_index = _planner_skill_restrictions(str(backend_root or _backend_root()))
    if not meta_index:
        return snapshot

    avoid = list(dict.fromkeys(snapshot.get('avoid') or []))
    avoid_set = set(avoid)
    kept_active: list[dict] = []
    bc_skills: list[str] = []
    bc_seen: set[str] = set()
    low_skills: list[str] = []

    for tier in tiers[:through]:
        skills = [s for s in (tier.get('skills') or []) if s not in avoid_set]
        top_group: list[str] = []
        a_group: list[str] = []
        for sid in skills:
            bucket = _skill_aptitude_bucket(sid, meta_index, aptitudes)
            if bucket in ('universal', 's_apt'):
                top_group.append(sid)
            elif bucket == 'a_apt':
                a_group.append(sid)
            elif bucket == 'bc_apt':
                if sid not in bc_seen:
                    bc_seen.add(sid)
                    bc_skills.append(sid)
            else:
                low_skills.append(sid)
        merged = top_group + a_group
        if merged:
            kept_active.append({**tier, 'skills': merged})

    for sid in low_skills:
        if sid not in bc_seen:
            bc_seen.add(sid)
            bc_skills.append(sid)

    inactive = tiers[through:]
    if not kept_active and not bc_skills:
        empty_tier = {**tiers[0], 'skills': []}
        return {
            **{k: v for k, v in snapshot.items() if k != 'skill_ids'},
            'tiers': [empty_tier] + inactive,
            'through': 1,
            'avoid': avoid,
        }

    existing_ids = {t.get('id') for t in tiers}
    if bc_skills:
        if not kept_active:
            kept_active.append({'id': tiers[0].get('id', 'T0'), 'label': '低适性兜底', 'skills': bc_skills})
        elif len(kept_active) + len(inactive) < 8:
            fb_id = 'T_LOW_APT'
            idx = 1
            while fb_id in existing_ids:
                fb_id = f'T_LOW_APT_{idx}'
                idx += 1
            kept_active.append({'id': fb_id, 'label': '低适性兜底', 'skills': bc_skills})
        else:
            # Respect the 8-tier schema limit by appending to the last active tier.
            kept_active[-1]['skills'] = list(dict.fromkeys(kept_active[-1]['skills'] + bc_skills))

    new_tiers = kept_active + inactive
    return {
        **snapshot,
        'tiers': new_tiers,
        'through': len(kept_active),
        'avoid': avoid,
    }


def _norm_evo_key(text: object) -> str:
    return re.sub(r'[\s！!？?。,.，、·・:：]', '', str(text or ''))


@lru_cache(maxsize=2)
def _catalog_skill_id_index(backend_root: str) -> dict[str, str]:
    path = scenario_skill_catalog(backend_root, 'uaf') / 'cn_skill_planner_catalog.json'
    if not path.is_file():
        return {}
    rows = json.loads(path.read_text(encoding='utf-8')).get('skills') or []
    index: dict[str, str] = {}
    for row in rows:
        sid = str(row.get('skill_id') or '').strip()
        if not sid or row.get('base_cost') == 0:
            continue
        ext = row.get('external_truth') or {}
        kb = row.get('knowledge') or {}
        for key in (sid, ext.get('db_id'), kb.get('db_id'), row.get('name_zh_cn')):
            k = str(key or '').strip()
            if k and k not in index:
                index[k] = sid
    return index


@lru_cache(maxsize=2)
def _evolution_tables(backend_root: str) -> tuple[dict[str, list[dict]], list[dict], dict[str, str]]:
    root = Path(backend_root)
    evo_path = root / 'data' / 'cn_uaf_end' / 'evolution.json'
    by_card: dict[str, list[dict]] = {}
    scenario_rows: list[dict] = []
    if evo_path.is_file():
        data = json.loads(evo_path.read_text(encoding='utf-8'))
        for row in data.get('entries') or ():
            cid = str(row.get('card_id') or '').strip()
            if cid:
                by_card.setdefault(cid, []).append(row)
        for row in data.get('scenario_entries') or ():
            if str(row.get('scenario_id') or '') == 'uaf':
                scenario_rows.append(row)
    descs: dict[str, str] = {}
    skills_path = root / 'data' / 'cn_uaf_end' / 'skills.json'
    if skills_path.is_file():
        for row in json.loads(skills_path.read_text(encoding='utf-8')).get('entries') or ():
            desc = str(row.get('description') or '')
            if not desc:
                continue
            for key in (row.get('name'), row.get('name_tw'), *(row.get('aliases') or [])):
                nk = _norm_evo_key(key)
                if nk and nk not in descs:
                    descs[nk] = desc
    return by_card, scenario_rows, descs


def _parse_evo_restrictions(text: str) -> dict[str, frozenset[str]]:
    distances: set[str] = set()
    styles: set[str] = set()
    surfaces: set[str] = set()
    for tag in re.findall(r'[<＜]([^<>＜＞]+)[>＞]', str(text or '')):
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
    return {
        'distances': frozenset(distances),
        'styles': frozenset(styles),
        'surfaces': frozenset(surfaces),
    }


def _evo_is_skipped(row: dict, evo_policy: dict, card_id: str) -> bool:
    skip_words = {'skip', 'none', 'no_evolve'}
    from_id = str(row.get('from_skill_id') or '').strip()
    by_card_map = (evo_policy.get('by_card') or {}).get(card_id) or {}
    if isinstance(by_card_map, dict) and str(by_card_map.get(from_id) or '').strip().lower() in skip_words:
        return True
    overrides = evo_policy.get('overrides') or {}
    if isinstance(overrides, dict):
        norm_overrides = {_norm_evo_key(k): str(v).strip().lower() for k, v in overrides.items() if k}
        for key in (row.get('from_name'), row.get('name'), from_id, row.get('skill_id')):
            nk = _norm_evo_key(key)
            if nk and norm_overrides.get(nk) in skip_words:
                return True
    return False


def _scenario_evo_compatible(row: dict, plan: dict, aptitudes: dict[str, str], descs: dict[str, str]) -> bool:
    desc = descs.get(_norm_evo_key(row.get('name')), '')
    restr = _parse_evo_restrictions(desc)
    distances = restr['distances']
    styles = restr['styles']
    surfaces = restr['surfaces']
    if not distances and not styles and not surfaces:
        return True
    mode = (plan or {}).get('mode') or 'regular'
    if mode == 'parent':
        if not aptitudes:
            return True
        axis_ranks = []
        if distances:
            axis_ranks.append(max((_GRADE_RANK.get(aptitudes.get(d, ''), -1) for d in distances), default=-1))
        if styles:
            axis_ranks.append(max((_GRADE_RANK.get(aptitudes.get(s, ''), -1) for s in styles), default=-1))
        if surfaces:
            axis_ranks.append(max((_GRADE_RANK.get(aptitudes.get(sf, ''), -1) for sf in surfaces), default=-1))
        if any(r < 0 for r in axis_ranks):
            return True
        return min(axis_ranks) >= 6
    st = (plan or {}).get('skill_target') or {}
    td = st.get('distance_type') or 'any'
    ts = st.get('style') or 'any'
    tf = st.get('surface') or 'any'
    t_sta = (((plan or {}).get('profile') or {}).get('target') or [1650, 1450, 1250, 1050, 1200])[1]
    if distances:
        if td in _DISTANCE_KEYS:
            dist_ok = td in distances
        else:
            if t_sta > 1280:
                inferred = {'long'}
            elif t_sta > 880:
                inferred = {'middle'}
            else:
                inferred = {d for d in ('short', 'mile') if aptitudes.get(d) in ('A', 'S', 'SS')} or {'short', 'mile'}
            dist_ok = bool(inferred) and (inferred <= distances)
    else:
        dist_ok = True
    if styles:
        style_ok = (ts in styles) if ts in _STYLE_KEYS else False
    else:
        style_ok = True
    if surfaces:
        surf_ok = (tf in surfaces) if tf in ('turf', 'dirt') else all(
            aptitudes.get(sf) in ('A', 'S', 'SS') for sf in surfaces
        )
    else:
        surf_ok = True
    return bool(dist_ok and style_ok and surf_ok)


def inject_evolvable_base_skills(snapshot, plan, *, aptitudes=None, backend_root=None) -> dict:
    """When auto-evolution is enabled, include unbanned character & compatible UAF
    scenario evolution base gold skills in the terminal list so they can be bought and evolved."""
    if not isinstance(snapshot, dict) or not isinstance(plan, dict):
        return snapshot
    evo_policy = plan.get('evolution_policy')
    if not isinstance(evo_policy, dict):
        return snapshot
    if evo_policy.get('enabled') is False:
        return snapshot
    if str(evo_policy.get('default_branch') or '').strip().lower() in {'skip', 'none', 'no_evolve'}:
        return snapshot

    root_str = str(backend_root or _backend_root())
    id_index = _catalog_skill_id_index(root_str)
    if not id_index:
        return snapshot
    by_card, scenario_rows, descs = _evolution_tables(root_str)
    card_id = str(plan.get('uma_id') or '').strip()

    if 'tiers' not in snapshot and isinstance(snapshot.get('skill_ids'), list):
        tiers = [{'id': 'T0', 'label': '必学', 'skills': deepcopy(snapshot['skill_ids'])}]
        through = 1
    else:
        tiers = deepcopy(snapshot.get('tiers') or [])
        through = snapshot.get('through', len(tiers))
    if not tiers or type(through) is not int or through < 1:
        return snapshot

    avoid_raw = set(snapshot.get('avoid') or ())
    avoid_canon = {id_index.get(str(x).strip(), str(x).strip()) for x in avoid_raw}
    seen_canon: set[str] = set()
    for tier in tiers[:through]:
        for s in tier.get('skills') or ():
            raw = str(s).strip()
            seen_canon.add(raw)
            seen_canon.add(id_index.get(raw, raw))

    def _resolve_base(row: dict) -> str | None:
        for key in (row.get('from_skill_id'), row.get('from_name')):
            k = str(key or '').strip()
            if k and k in id_index:
                return id_index[k]
        return None

    char_adds: list[str] = []
    for row in by_card.get(card_id, ()):
        if _evo_is_skipped(row, evo_policy, card_id):
            continue
        base_sid = _resolve_base(row)
        if not base_sid:
            continue
        from_name = str(row.get('from_name') or '').strip()
        if base_sid in avoid_canon or from_name in avoid_raw:
            continue
        if base_sid in seen_canon:
            continue
        seen_canon.add(base_sid)
        char_adds.append(base_sid)

    apts = aptitudes if isinstance(aptitudes, dict) else {}
    scen_adds: list[str] = []
    for row in scenario_rows:
        if _evo_is_skipped(row, evo_policy, card_id):
            continue
        if not _scenario_evo_compatible(row, plan, apts, descs):
            continue
        base_sid = _resolve_base(row)
        if not base_sid:
            continue
        from_name = str(row.get('from_name') or '').strip()
        if base_sid in avoid_canon or from_name in avoid_raw:
            continue
        if base_sid in seen_canon:
            continue
        seen_canon.add(base_sid)
        scen_adds.append(base_sid)

    if not char_adds and not scen_adds:
        return snapshot

    result = {**snapshot, 'tiers': tiers, 'through': through}
    if char_adds:
        tiers[0]['skills'] = list(dict.fromkeys(list(tiers[0].get('skills') or []) + char_adds))
    if scen_adds:
        target_idx = min(1, through - 1)
        tiers[target_idx]['skills'] = list(dict.fromkeys(list(tiers[target_idx].get('skills') or []) + scen_adds))
    return result


def terminal_list(plan, *, aptitudes=None, backend_root=None):
    if not isinstance(plan, dict) or plan.get('finish') != 'list':
        return None
    snap = deepcopy(plan.get('skill_list'))
    if snap is None:
        return None
    return inject_evolvable_base_skills(snap, plan, aptitudes=aptitudes, backend_root=backend_root)


def _frozen_parent_list(learn: Path, planned: dict) -> dict:
    """Restore only this run's filtered subset. The shared session verifies the
    complete goal, device, turn and transaction receipts before it can finish.
    """
    from ..shared_skill_list import normalize_skill_list, selected_skills

    goal = learn / 'goal.json'
    try:
        if goal.resolve(strict=True) != learn.parent.resolve() / 'learn' / 'goal.json':
            raise ValueError('terminal_goal_outside_run')
        timing = json.loads(goal.read_text(encoding='utf-8-sig'))['skill_timing']
        frozen = normalize_skill_list(timing['shared_skill_lists']['terminal'])
        source = selected_skills(planned)
        active = selected_skills(frozen)['skill_ids']
        if (frozen['id'] != source['id'] or frozen['name'] != source['name'] or not active
                or not set(active).issubset(source['skill_ids'])
                or not set(source['avoid']).issubset(frozen['avoid'])):
            raise ValueError('terminal_goal_list_changed')
        return frozen
    except (OSError, ValueError, TypeError, KeyError, RuntimeError) as exc:
        raise Hold('终局学技清单与本局记录不符，已保留现场和购买回执') from exc


class Skills(TerminalSkills):
    def skill_rules(self):
        rules = deepcopy(self.plan.get('skill_rules') or {})
        if self.plan.get('mode') == 'parent' and 'groundwork_gate' not in rules:
            rules['groundwork_gate'] = {'enabled': False}
        return rules

    def run_terminal_session(self, p, *, resume_from_skills=False):
        learn = self.log.root / 'learn'
        resuming = bool(self.state.get('skills_started')) or learn.exists()
        self._terminal_page = p
        try:
            if not resuming:
                filtered = self.terminal_list()
                if not _has_runnable_skills(filtered):
                    self.log.event('skill-skip', message='终局学技 · 清单内没有允许购买的技能，跳过购买')
                    self.save(skills_done=True)
                    return True
                # Apply the same aptitude reading to the first purchase and its saved goal.
                self._terminal_snapshot = filtered
                if self.plan.get('uaf_parent_ue_finish') is True and self.plan.get('mode')=='parent':
                    from .ue_panel import observe
                    p=observe(self,p)
                    self._terminal_page=p
            done=super().run_terminal_session(p, resume_from_skills=resume_from_skills)
            if done and self.plan.get('uaf_parent_ue_finish') is True and self.plan.get('mode')=='parent':
                from .ue_panel import receipt
                audit=receipt(learn)
                if audit:self.log.event('parent-ue-result',**audit)
            return done
        finally:
            self._terminal_page = None
            self._terminal_snapshot = None

    def terminal_list(self):
        if getattr(self, '_terminal_snapshot', None) is not None:
            return self._terminal_snapshot
        base_apts = read_terminal_aptitudes(self.plan, assets=getattr(self, 'assets', None))
        snap = terminal_list(self.plan, aptitudes=base_apts)
        if snap is not None and self.plan.get('mode') == 'parent':
            page = getattr(self, '_terminal_page', None)
            if page is not None:
                learn = self.log.root / 'learn'
                if (learn / 'goal.json').exists():
                    return _frozen_parent_list(learn, snap)
                if self.state.get('skills_started') or learn.exists():
                    raise Hold('终局学技已启动，未找到本局冻结清单，请核对购买回执')
            eyes = getattr(self, 'eyes', None)
            identity = None
            if page is not None and eyes is not None and self.plan.get('name'):
                try:
                    identity = terminal_identity(eyes, page, self.plan['name'])
                except Exception:
                    identity = None
            apts = read_terminal_aptitudes(
                self.plan, page=page, eyes=eyes, identity=identity,
                assets=getattr(self, 'assets', None),
            )
            if page is not None and self.plan.get('uaf_parent_ue_finish') is True:
                self.save(ue_finish_aptitudes=apts)
            return filter_parent_terminal_list(snap, apts)
        return snap

    def skill_target(self):
        return self.plan.get('skill_target') or {}
