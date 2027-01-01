"""Search local event sources and apply explicit per-event user choices."""
from functools import lru_cache
import json
import re
from pathlib import Path

from core.event_knowledge_lookup import (
    load_character_cn_overlay,
    load_reviewed_events,
    PERSONAL_PATH,
)
from core.support_card_knowledge import default_library
from core.auto_trainer.larc_event_library import support_cn_alias_titles, title_key


def _titles(raw):
    values=[]
    for key,value in raw.items():
        if isinstance(value,str) and value:values.append(value)
        elif key=='aliases':values.extend(v['text'] for v in value if isinstance(v,dict) and v.get('text'))
    from core.auto_trainer.larc_additional_training_event import TITLES,family_title
    if any(family_title(value) for value in values):values.extend(TITLES)
    return list(dict.fromkeys(values))


def _position(index,count):
    if index==1:return '上'
    if index==count:return '下'
    if count==3:return '中'
    return f'第{index}项'


def _number(value):
    if type(value) in (int,float):return f'{value:+g}'
    if isinstance(value,dict) and 'min' in value and 'max' in value:return f"{value['min']}～{value['max']}"
    return '（数值未整理）'


def _effects(effects):
    names={'speed':'速度','stamina':'耐力','power':'力量','guts':'根性','wit':'智力','wisdom':'智力',
        'skill_points':'技能Pt','skill_pt':'技能Pt','energy':'体力','mood':'干劲','bond':'羁绊',
        'max_energy':'体力上限','max_vitality':'体力上限'}
    result=[]
    for effect in effects:
        kind=effect.get('kind');value=effect.get('value',effect.get('base_value'))
        if kind in names:result.append(names[kind]+_number(value))
        elif kind=='skill_hint':
            label=effect.get('name_zh_cn')
            if not label:
                try:label=default_library().skills.get(effect.get('skill_id') or effect.get('db_id'))['name_zh_cn']
                except ValueError:label='技能'
            result.append(f'{label}启发Lv{_number(value)}')
        elif kind=='chain_end':result.append('结束连续事件')
        elif kind=='outing_unlock':result.append('解锁外出')
        else:result.append('其他效果（参考资料未整理）')
    return '；'.join(result) or '收益资料未整理'


def _raw_effects(text):
    def skill(match):
        try:return '「'+default_library().skills.get(match[1])['name_zh_cn']+'」'
        except ValueError:return match[0]
    text=re.sub(r'『([^』]+)』',skill,text)
    for ja,cn in [('スキルPt','技能Pt'),('スピード','速度'),('スタミナ','耐力'),('パワー','力量'),
        ('やる気','干劲'),('賢さ','智力'),('絆ゲージ','羁绊'),('ヒントLv','启发Lv'),
        ('ランダムで','随机'),('切れ者','才能出众'),
        ('注目株','万众瞩目'),('愛嬌○','讨人喜欢○'),('練習上手○','擅长练习○'),('練習上手','擅长练习○')]:text=text.replace(ja,cn)
    return text[:1600]


def _additional_effects(event):
    from core.auto_trainer.larc_additional_training_event import family_title,reference_effects
    return reference_effects(event['options']) if any(family_title(value) for value in _titles(event['titles'])) else None


@lru_cache(maxsize=1)
def event_catalog():
    library=default_library();rows={};character_ids={};character_names={}
    for card in library.cards.values():
        name=re.sub(r'^\[[^\]]*\]','',card.get('name_ja','')).strip()
        character_ids[title_key(name)]=card['character_id']
        character_names[card['character_id']]=card.get('character_name_zh_cn') or name
    overlay=load_character_cn_overlay()
    for cid,info in (overlay.get('extra_characters') or {}).items():
        cid_str=str(cid)
        ja_name=info.get('name_ja') or ''
        cn_name=info.get('name_zh_cn') or ja_name
        if ja_name and title_key(ja_name) not in character_ids:
            character_ids[title_key(ja_name)]=cid_str
        if cid_str not in character_names and cn_name:
            character_names[cid_str]=cn_name
    def add(row):
        row['option_count']=len(row['options'])
        if not 2<=row['option_count']<=5:return
        row['search_text']=title_key(' '.join([row['title'],row['owner'],*row['titles'],*row.get('aliases',[]),
            str(row.get('story_id') or ''),row['key'],*[o['effects'] for o in row['options']]]))
        row['label']=row['owner']+' · '+row['title']
        for option in row['options']:option['position']=_position(option['index'],row['option_count'])
        rows[row['key']]=row
    for event in library.events.values():
        if len(event['options'])<2:continue
        card=library.cards[event['support_card_id']];options=[]
        for option in event['options']:
            branches=[]
            for branch in option['branches']:
                text=_effects(branch.get('effects',[]))
                if branch.get('unknown_rewards'):text+='；另有未整理收益'
                branches.append(text)
            effects=' / '.join(branches)
            if len(branches)>1:effects+='（分支结果，非全部同时获得）'
            if option.get('chain_transition')=='end' and '结束连续事件' not in effects:effects+='；结束连续事件'
            options.append({'index':option['index'],'text':option.get('texts',{}).get('zh_cn') or '', 'effects':effects})
        stage=event.get('stage');stage_text={1:'第一段',2:'第二段',3:'第三段',4:'第四段',5:'第五段'}.get(stage,'')
        types={'speed':'速度','stamina':'耐力','power':'力量','guts':'根性','intelligence':'智力','friend':'友人','group':'小组'}
        owner=f"{card.get('rarity','')} {types.get(card.get('type'),'')} {card['name_zh_cn']}".strip()
        row_titles=_titles(event['titles'])
        for alias in support_cn_alias_titles(row_titles):
            row_titles.append(alias)
        add({'key':event['event_id'],'source':'support_library','title':event['titles'].get('zh_cn') or event['titles']['ja'],
            'titles':row_titles,'owner':owner,'scope_kind':'support','support_card_id':event['support_card_id'],
            'character_id':event['owner_character_id'],'stage':stage,
            'is_chain':(stage is not None) or str(event['story_id']).startswith(('82','83','809')),
            'story_id':event['story_id'],
            'aliases':[*card.get('aliases',[]),stage_text,*(['根成'] if event['support_card_id']=='30153' else [])],
            'scope_label':'对应支援卡的同名事件','options':options,'reference_basis':event.get('selected_history_period')})
    from core.auto_trainer.career_character_identity import CHARACTER_EVENT_OWNERS as EVENT_OWNERS
    variants={title_key(v):k for k,v in EVENT_OWNERS.items()}
    overlay_events=overlay.get('events') or {}
    if PERSONAL_PATH.is_file():
        for event in json.loads(PERSONAL_PATH.read_text(encoding='utf8')).get('events',[]):
            if event.get('owner_type')!='character' or len(event.get('options',[]))<2:continue
            owner=event.get('owner_name_ja','');base=re.split(r'[（(]',owner)[0]
            character_id=character_ids.get(title_key(base))
            variant=variants.get(title_key(owner))
            if variant:character_id=variant[:4]
            ov=overlay_events.get(event.get('source_id'))
            raw_titles=event['titles']
            titles_dict={**raw_titles,'zh_cn':ov['zh_cn']} if (ov and ov.get('zh_cn') and not raw_titles.get('zh_cn')) else raw_titles
            ids=(event.get('cn_title_alignment') or {}).get('candidate_story_ids',[])
            if not ids and ov:ids=ov.get('candidate_story_ids',[])
            selected_ids=[v for v in ids if str(v).startswith('50'+str(character_id))] if character_id else []
            title=titles_dict.get('zh_cn') or titles_dict.get('zh_tw') or titles_dict.get('ja')
            if not title:continue
            ev_for_additional=event if titles_dict is raw_titles else {**event,'titles':titles_dict}
            add({'key':event['source_id'],'source':'character_reference','title':title,'titles':_titles(titles_dict),
                'owner':(character_names.get(character_id) or event.get('owner_name_zh_tw') or owner)+' · '+owner,
                'scope_kind':'character','character_id':character_id,'trainee_variant_id':variant,
                'scope_label':'对应服装的角色事件' if variant else '本角色的同名事件（服装差异请看参考效果）',
                'story_id':selected_ids[0] if len(selected_ids)==1 else None,
                'options':[{'index':o['index'],'text':o.get('texts',{}).get('zh_cn') or '',
                    'effects':_raw_effects(o.get('effect_text',''))} for o in event['options']],
                'selectable':bool(character_id),'reference_basis':'local_character_reference',
                'additional_training_effects':_additional_effects(ev_for_additional)})
    for event in load_reviewed_events():
        if len(event['options'])<2:continue
        owner=event.get('owner',{});namespace=owner.get('owner_id_namespace');oid=str(owner.get('owner_id',''))
        options=[]
        for option in event['options']:
            branches=option.get('conditional_branches') or [{}]
            effects=' / '.join(_effects(option.get('effects',[])+branch.get('effects',[])) for branch in branches)
            options.append({'index':option['index'],'text':option.get('texts',{}).get('zh_cn') or '', 'effects':effects})
        card=library.cards.get(oid,{})
        rev_titles=_titles(event['titles'])
        rev_scope='support' if namespace in {'support_card_id','support_chara_id'} else 'character' if namespace=='trainee_id' else 'scenario'
        if rev_scope=='support':
            for alias in support_cn_alias_titles(rev_titles):
                rev_titles.append(alias)
        add({'key':'reviewed:'+event['event_id'],'source':'reviewed','title':event['titles'].get('zh_cn') or event['titles'].get('ja'),
            'titles':rev_titles,'owner':card.get('name_zh_cn') or character_names.get(oid) or '已整理事件',
            'scope_kind':rev_scope,
            'support_card_id':oid if namespace=='support_card_id' else None,
            'character_id':oid if namespace in {'trainee_id','support_chara_id'} else card.get('character_id'),
            'story_id':str(event.get('story_id') or event['event_id'].split(':',1)[1]) if event['event_id'].startswith('jp.single_mode_story:') else event.get('story_id'),
            'scope_label':'已整理的事件及选项','options':options,'reference_basis':'reviewed_local_catalog'})
    uaf_supports, uaf_events, uaf_skills = _load_uaf_end_support_bundle()
    types = {'speed':'速度','stamina':'耐力','power':'力量','guts':'根性','intelligence':'智力','wit':'智力','friend':'友人','group':'小组'}
    for event in uaf_events:
        opts_raw = event.get('options') or []
        if len(opts_raw) < 2:
            continue
        sid = str(event.get('story_id') or '')
        if not sid:
            continue
        support_ids = [str(x) for x in (event.get('support_ids') or []) if str(x)]
        if not support_ids:
            continue
        title = event.get('name') or event.get('name_tw') or event.get('name_ja') or ''
        if not title:
            continue
        raw_titles = [t for t in (event.get('name'), event.get('name_tw'), event.get('name_ja'), *(event.get('aliases') or [])) if isinstance(t, str) and t]
        for alias in support_cn_alias_titles(raw_titles):
            raw_titles.append(alias)
        row_titles = list(dict.fromkeys(raw_titles))
        options = []
        for opt in opts_raw:
            idx = opt.get('index')
            if type(idx) is not int or idx <= 0:
                continue
            eff = _format_uaf_reference_effects(opt.get('reference_effects'), uaf_skills)
            txt = opt.get('text_zh_cn') or opt.get('text_ja') or ''
            options.append({'index': idx, 'text': txt, 'effects': eff})
        if len(options) < 2:
            continue
        for cid in support_ids:
            key = f'support:{cid}:story:{sid}'
            if key in rows:
                continue
            card = uaf_supports.get(cid)
            if not card:
                continue
            stage = None
            is_chain = False
            card_type = card.get('type') or ''
            for ch in (card.get('chains') or []):
                sids = [str(x) for x in (ch.get('story_ids') or [])]
                if sid in sids:
                    if ch.get('kind') == 'continuous':
                        stage = sids.index(sid) + 1
                        is_chain = True
                    elif ch.get('kind') == 'outings':
                        is_chain = True
                    break
            if not is_chain and ((card_type in ('friend', 'group') and sid.startswith('809')) or sid.startswith(('82', '83'))):
                is_chain = True
            stage_text = {1:'第一段',2:'第二段',3:'第三段',4:'第四段',5:'第五段'}.get(stage, '')
            card_name = card.get('name') or card.get('character_name') or cid
            owner = f"{card.get('rarity','')} {types.get(card_type,'')} {card_name}".strip()
            aliases = list(dict.fromkeys([*(card.get('aliases') or []), *( [stage_text] if stage_text else [] )]))
            add({
                'key': key,
                'source': 'support_library',
                'title': title,
                'titles': row_titles,
                'owner': owner,
                'scope_kind': 'support',
                'support_card_id': cid,
                'character_id': card.get('character_id'),
                'stage': stage,
                'is_chain': is_chain,
                'story_id': sid,
                'aliases': aliases,
                'scope_label': '对应支援卡的同名事件',
                'options': options,
                'reference_basis': 'cn_uaf_end',
            })
    return rows


_UAF_EFF_LABELS = {
    'sp':'速度', 'st':'耐力', 'po':'力量', 'gu':'根性', 'in':'智力',
    'en':'体力', 'me':'体力上限', 'mo':'干劲', 'bo':'羁绊', 'pt':'技能Pt',
    '5s':'全属性', 'all_disc':'全部竞技等级',
}
_UAF_STATUS_LABELS = {
    ('se', 1): '熬夜倾向',
    ('se', 10): '负面状态',
    ('he', 9): '好调/正面状态',
}


@lru_cache(maxsize=1)
def _load_uaf_end_support_bundle():
    root = Path(__file__).resolve().parents[2] / 'data' / 'cn_uaf_end'
    if not (root / 'supports.json').is_file() or not (root / 'events.json').is_file():
        return {}, [], {}
    try:
        supports_raw = json.loads((root / 'supports.json').read_bytes()).get('entries', [])
        events_raw = json.loads((root / 'events.json').read_bytes()).get('entries', [])
        skills_map = {}
        skills_path = root / 'skills.json'
        if skills_path.is_file():
            for sk in json.loads(skills_path.read_bytes()).get('entries', []):
                sid = str(sk.get('skill_id') or '')
                sname = sk.get('name') or sk.get('name_tw') or sk.get('name_ja') or ''
                if sid and sname:
                    skills_map[sid] = sname
        supports_map = {str(s['card_id']): s for s in supports_raw if s.get('card_id')}
        return supports_map, events_raw, skills_map
    except (OSError, ValueError, KeyError, TypeError):
        return {}, [], {}


def _format_uaf_reference_effects(items, skill_names):
    if not isinstance(items, list) or not items:
        return '收益资料未整理'
    branches = [[]]
    for item in items:
        if not isinstance(item, list) or not item or not isinstance(item[0], str):
            continue
        if item[0] in ('di', 'di_s'):
            branches.append([])
            continue
        branches[-1].append(item)
    texts = []
    for branch in branches:
        parts = []
        for item in branch:
            code = item[0]
            if code in ('nl', 'brf'):
                continue
            if code == 'ee':
                parts.append('结束连续事件')
                continue
            if code == 'ds':
                parts.append('解锁外出')
                continue
            if code == 'no':
                parts.append('无数值收益')
                continue
            if code == 'sk' and len(item) >= 2:
                sid = str(item[2]) if len(item) >= 3 else ''
                sname = skill_names.get(sid, '技能')
                parts.append(f'{sname}启发Lv{item[1]}')
                continue
            if code == 'rs' and len(item) >= 3:
                parts.append(f'随机属性{item[1]}×{item[2]}')
                continue
            if code in ('he', 'se'):
                stat_code = item[2] if len(item) >= 3 else None
                label = _UAF_STATUS_LABELS.get((code, stat_code))
                if label:
                    parts.append(label)
                continue
            if code in _UAF_EFF_LABELS and len(item) >= 2:
                parts.append(f'{_UAF_EFF_LABELS[code]}{item[1]}')
                continue
        if parts:
            texts.append('；'.join(parts))
    result = ' / '.join(texts)
    if len(texts) > 1:
        result += '（分支结果，非全部同时获得）'
    return result or '收益资料未整理'


def deck_main_events(card_ids):
    """Return chain/main branching events for up to 6 deck support card IDs in slot order."""
    seen = set()
    ordered = []
    for raw in (card_ids or []):
        s = str(raw).strip()
        if not s.isdigit() or int(s) <= 0 or s in seen:
            continue
        seen.add(s)
        ordered.append(s)
        if len(ordered) >= 6:
            break
    uaf_supports, _, _ = _load_uaf_end_support_bundle()
    lib_cards = default_library().cards
    cat = event_catalog()
    by_card = {}
    for row in cat.values():
        if row.get('scope_kind') == 'support' and row.get('is_chain') is True:
            cid = str(row.get('support_card_id') or '')
            if cid in seen:
                by_card.setdefault(cid, []).append({k: v for k, v in row.items() if k != 'search_text'})
    result_cards = []
    for cid in ordered:
        uaf_card = uaf_supports.get(cid)
        lib_card = lib_cards.get(cid)
        if uaf_card:
            label = uaf_card.get('name') or uaf_card.get('character_name') or f'支援卡 #{cid}'
        elif lib_card:
            label = lib_card.get('name_zh_cn') or lib_card.get('name_ja') or f'支援卡 #{cid}'
        else:
            label = f'支援卡 #{cid}'
        evs = by_card.get(cid, [])
        evs.sort(key=lambda r: (r.get('stage') is None, r.get('stage') or 99, str(r.get('story_id') or ''), r.get('title') or ''))
        result_cards.append({'card_id': cid, 'label': label, 'events': evs})
    return {'cards': result_cards}


@lru_cache(maxsize=1)
def _panel_character_labels():
    """Use the same outfit id as the picker. These labels are never OCR aliases."""
    display=load_character_cn_overlay().get('panel_display',{})
    path=Path(__file__).resolve().parents[2]/'bridges/skills/backend/core/autonomous_training/plant_roster.json'
    try:
        records=json.loads(path.read_text(encoding='utf-8-sig'))['records']
    except (OSError,ValueError,KeyError):
        records=[]
    roster={str(record['id']):record for record in records}
    owners={}
    for jp,variant in display.get('owner_ids',{}).items():
        record=roster.get(variant)
        if record and record.get('outfit'):
            label=record['name']+' · '+record['outfit']
            aliases=[*record.get('aliases',[]),*record.get('outfit_aliases',[]),
                     *display.get('outfit_aliases',{}).get(variant,[])]
            owners[jp]=(label,title_key(' '.join([label,variant,*aliases])))
    races={}
    for key,label in display.get('race_labels',{}).items():
        # Compact UI labels read “赛后 · 全国杯”. Also accept the in-game “全国杯赛后”.
        alias=label.removeprefix('赛后 · ')+'赛后' if label.startswith('赛后 · ') else ''
        races[key]=(label,title_key(label)+' '+title_key(alias))
    return owners,races


def _panel_event(row):
    # A generic race heading can describe several stories. Do not replace their
    # titles, rule keys, scope or story ids in the shared decision catalog.
    if row['source']!='character_reference':
        return row
    owners,races=_panel_character_labels()
    jp=row['owner'].partition(' · ')[2]
    if jp not in owners:
        return row
    owner,owner_search=owners[jp]
    title,race_search=races.get(row['title'],(row['title'],''))
    return dict(row,owner=owner,title=title,label=owner+' · '+title,
                search_text=row['search_text']+' '+owner_search+race_search)


def search_events(query='',*,keys=None,limit=40):
    from core.auto_trainer.larc_event_library import ALIASES
    query=str(query)
    for alias,canonical in ALIASES.items():query=query.replace(alias,canonical)
    # Multiple words should narrow the list; title_key itself removes spaces.
    terms=[title_key(word) for word in str(query).split() if title_key(word)]
    allowed=set(keys) if isinstance(keys,list) else None
    candidates=(_panel_event(r) for r in event_catalog().values() if allowed is None or r['key'] in allowed)
    rows=[r for r in candidates if all(term in r['search_text'] for term in terms)]
    rows.sort(key=lambda r:(r['source']!='support_library',r['owner'],r['title']))
    return {'total':len(rows),'events':[{k:v for k,v in row.items() if k!='search_text'} for row in rows[:max(1,min(100,int(limit)))]]}


def _scope_matches(row,context,*,require_costume=False):
    if row.get('selectable') is False:return False
    if row['scope_kind']=='character':
        variant=str(context.get('trainee_variant_id') or '')
        base=str(context.get('trainee_id') or '')
        if variant and base and variant[:4]!=base:return False
        if row.get('trainee_variant_id'):return variant==row['trainee_variant_id']
        return bool(row.get('character_id')) and str(row['character_id']) in {base,variant[:4]}
    if row['scope_kind']=='support':
        from core.auto_trainer.larc_event_library import _card_confirmed_wild,deck_support_scope
        library=default_library()
        scope=deck_support_scope(context.get('screen_text') or context.get('ocr_text') or '',context,library=library)
        if not row.get('support_card_id'):
            owner=str(row.get('character_id') or '')
            if owner and owner in scope['deck_chars']:return True
            if owner and owner in scope['trainee_chars']:return False
            return not scope['complete']
        if str(row['support_card_id']) in scope['card_set']:return True
        owner=str(row.get('character_id') or (library.cards.get(str(row['support_card_id'])) or {}).get('character_id') or '')
        if owner and owner in scope['excluded_chars']:return False
        if _card_confirmed_wild(row,scope,library=library):return False
    return True


def _manual_scope_allows_wild(row,text,context):
    if row.get('selectable') is False or row.get('scope_kind')!='support':return False
    from core.auto_trainer.larc_event_library import _card_confirmed_wild,deck_support_scope
    library=default_library()
    scope=deck_support_scope(text,context,library=library)
    if not scope['has_support_header'] or not _card_confirmed_wild(row,scope,library=library):return False
    owner=str(row.get('character_id') or (library.cards.get(str(row.get('support_card_id') or '')) or {}).get('character_id') or '')
    if scope['wild_speaker'] is not None and owner!=scope['wild_speaker']:return False
    return True


def _ordered_option_text_match(row, visible_compact_lines):
    from core.auto_trainer.larc_event_choice import _compact
    opt_texts = [_compact(opt.get('text', '')) for opt in row.get('options', [])]
    if len(opt_texts) < 2 or any(len(t) < 4 for t in opt_texts) or len(set(opt_texts)) != len(opt_texts):
        return None
    if not all(visible_compact_lines.count(t) == 1 for t in opt_texts):
        return None
    start = visible_compact_lines.index(opt_texts[0])
    if visible_compact_lines[start:start + len(opt_texts)] != opt_texts:
        return None
    return tuple(opt_texts)


def manual_event_choice(text,count,context,preferences):
    rules=preferences.get('manual_choices') or {}
    if not isinstance(rules,dict) or not rules:return None
    from core.auto_trainer.larc_additional_training_event import additional_training_identity
    identity=additional_training_identity(text,count,context)
    if identity is not None and identity['status']=='owner_conflict':return None
    scoped_context=context if 'screen_text' in context else {**context,'screen_text':text}
    lines=[line.strip() for line in text.splitlines() if line.strip()]
    hits=[];wild_hits=[];has_wild_rules=False;scoped_rules=[]
    for key,index in rules.items():
        row=event_catalog().get(key)
        if not row or type(index) is not int or not 1<=index<=count or row['option_count']!=count:continue
        in_scope=_scope_matches(row,scoped_context,require_costume=True)
        wild_allowed=(not in_scope) and _manual_scope_allows_wild(row,text,scoped_context)
        if not in_scope and not wild_allowed:continue
        if wild_allowed:has_wild_rules=True
        scoped_rules.append((row,index,in_scope))
        titles={title_key(v) for v in row['titles']}
        visible=[line for line in lines if title_key(line) in titles]
        if len(visible)==1:(hits if in_scope else wild_hits).append((row,index,visible[0]))
    from core.auto_trainer.larc_event_matching import catalog_title_match,title_resolution,title_diagnostic
    resolved=title_resolution(text,count,scoped_context)
    # Equal normalized titles/indexes cannot collapse distinct story IDs.
    effective_resolved=resolved;used_hits=[]
    if resolved['status']=='matched':
        applicable={hit['row']['key'] for hit in resolved['matches']}
        used_hits=[hit for hit in hits if hit[0]['key'] in applicable]
        if not used_hits:
            for hit in resolved['matches']:
                row=hit['row'];index=rules.get(row['key'])
                if (hit['title_match']['mode']=='one_edit' and type(index) is int and 1<=index<=count):
                    used_hits.append((row,index,hit['title_match']['observed_title']))
    elif resolved['status']=='unmatched' and has_wild_rules:
        wild_resolved=catalog_title_match(text,count,scoped_context,allow_wild_support=True)
        if wild_resolved['status']=='matched':
            effective_resolved=wild_resolved
            applicable={hit['row']['key'] for hit in wild_resolved['matches']}
            used_hits=[hit for hit in wild_hits if hit[0]['key'] in applicable]
            if not used_hits:
                for hit in wild_resolved['matches']:
                    row=hit['row'];index=rules.get(row['key'])
                    if (hit['title_match']['mode']=='one_edit' and type(index) is int and 1<=index<=count
                            and _manual_scope_allows_wild(row,text,scoped_context)):
                        used_hits.append((row,index,hit['title_match']['observed_title']))
    if not used_hits:
        from core.auto_trainer.larc_event_choice import _compact
        visible_compact=[_compact(line) for line in lines if _compact(line)]
        option_hits=[]
        for row,index,_in_scope in scoped_rules:
            matched_opts=_ordered_option_text_match(row,visible_compact)
            if matched_opts is not None:
                option_hits.append((row,index,matched_opts))
        if len({r['key'] for r,_,_ in option_hits})==1 and len({(idx,opts) for _,idx,opts in option_hits})==1:
            row,index,matched_opts=option_hits[0]
            return {'status':'selected','reason':'user_event_choice','choice_index':index,
                'expected_event':(_compact(row['title']),*matched_opts),
                'event_id':row['key'],'story_id':row.get('story_id'),'event_policy_version':'larc_events_v4',
                'matched_rule_ids':[row['key']],'position':_position(index,count),
                'scope':row['scope_label'],'effect_basis':'explicit_user_preference; matched_by_ordered_option_texts',
                'non_deck_wild_support':_manual_scope_allows_wild(row,text,scoped_context),
                'title_match':{'mode':'option_text_fallback','observed_title':None,'canonical_title':row['title']},
                'title_resolution':title_diagnostic(resolved),
                'candidates':[],'learned_skills_written':False}
        return None
    if len({(index,title_key(title)) for _,index,title in used_hits})!=1:return None
    row,index,title=used_hits[0]
    from core.auto_trainer.larc_event_choice import _compact
    from core.event_titles import compare_title
    matched=next((hit['title_match'] for hit in effective_resolved['matches'] if hit['row']['key']==row['key']),None)
    if matched is None:
        matched=next(compare_title(title,value) for value in row['titles'] if title_key(title)==title_key(value))
    return {'status':'selected','reason':'user_event_choice','choice_index':index,
        'expected_event':(_compact(title),*[f'option:{i}' for i in range(1,count+1)]),
        'event_id':row['key'],'story_id':row.get('story_id'),'event_policy_version':'larc_events_v4',
        'matched_rule_ids':[r['key'] for r,_,_ in used_hits],'position':_position(index,count),
        'scope':row['scope_label'],'effect_basis':'explicit_user_preference; reference_rewards_not_observed',
        'non_deck_wild_support':_manual_scope_allows_wild(row,text,scoped_context),
        'title_match':matched,'title_resolution':title_diagnostic(effective_resolved),
        'candidates':[],'learned_skills_written':False}
