"""Self-contained, read-only skill/entity/card knowledge for every front end."""
from collections import defaultdict
from copy import deepcopy
from functools import lru_cache
from pathlib import Path
from hub.accounts import ACCOUNTS_LOCK as SUPPORT_BOX_LOCK
import importlib.util
import json
import math
import os
import re
import tempfile
import unicodedata

DATA=Path(__file__).resolve().parents[1]/'data/knowledge'
LOCALES={'cn':'zh_cn','tw':'zh_tw','jp':'ja'}
SERVER_ALIASES={'国服':'cn','简中':'cn','简中服':'cn','zh_cn':'cn','繁中':'tw','繁中服':'tw','台服':'tw','zh_tw':'tw','日服':'jp','ja':'jp','global':'global','国际服':'global'}
RARITIES={1:'normal',2:'gold',3:'unique',4:'unique',5:'unique',6:'evolved'}
REFERENCE_NOTICE='资料存在不表示该服当前已实装或本局必定可学；效果与费用保留各自快照来源。'
KEY_SUPPORT_EFFECTS={
    1:('friendship_bonus','友情加成','%'),
    2:('mood_effect','干劲效果','%'),
    8:('training_effectiveness','训练效果','%'),
    15:('race_bonus','赛后加成','%'),
    16:('fan_bonus','粉丝加成','%'),
    17:('hint_levels','启发等级','Lv'),
    18:('hint_frequency','启发发生率','%'),
    19:('specialty_priority','得意率',''),
    30:('skill_pt_bonus','技能Pt加成',''),
}
SUPPORT_BOX_SCHEMA='uma.support_box.v2'
SUPPORT_BOX_SCHEMA_V1='uma.support_box.v1'
SUPPORT_BOX_EXPORT_SCHEMA='uma.support_box.export.v1'
DEFAULT_ACCOUNT_ID='default'
DEFAULT_ACCOUNT_LABEL='默认账号'
RARITY_LB_CAPS={'R':[20,25,30,35,40],'SR':[25,30,35,40,45],'SSR':[30,35,40,45,50]}
EFFECT_BREAKPOINTS=[0,5,10,15,20,25,30,35,40,45,50]
KNOWN_UNCONDITIONAL_UNIQUE_TYPES={3,4,5,6,7,9,10,11,12,13,14,27,28}
CONDITIONAL_UNIQUE_DESCRIPTIONS={
    101:'羁绊达到条件后随训练同行人数或类型提升加成',
    102:'羁绊达到条件后提升友情或训练加成',
    103:'随卡组不同类型支援卡数量提升训练效果',
    104:'随粉丝数提升训练效果',
    105:'随队伍总羁绊或属性提升友情加成',
    106:'随卡组内不同类型支援卡数量提升属性加成',
    107:'随已消耗体力提升友情加成',
    108:'随当前体力比例提升训练效果',
    109:'随羁绊或出赛条件提升训练效果',
    110:'随累计训练或技能条件提升训练效果',
    111:'随合宿或训练次数条件提升训练效果',
    112:'随训练失败率或特殊条件提升效果',
    113:'随羁绊或训练等级条件提升训练效果',
    114:'随体力上限或当前体力条件提升训练效果',
    115:'随当前体力条件提升初期羁绊或训练效果',
    116:'随卡组内速度或其他类型卡数量提升属性加成',
    117:'随卡组或训练人数条件提升训练效果',
    118:'羁绊达到条件后提升友情或训练效果',
    9991:'特殊条件触发固有效果',
}

def _resolve_storage_root(storage_root=None):
    from hub.integration import storage_path
    return storage_path(storage_root)

def _box_file(storage_root=None):
    return _resolve_storage_root(storage_root)/'support_card_box.json'

def _default_box_data():
    return dict(
        schema_version=SUPPORT_BOX_SCHEMA,
        active_account=DEFAULT_ACCOUNT_ID,
        accounts={DEFAULT_ACCOUNT_ID:dict(id=DEFAULT_ACCOUNT_ID,label=DEFAULT_ACCOUNT_LABEL,cards={})},
        cards={},
    )

def _read_support_box(storage_root=None):
    from hub import accounts
    with SUPPORT_BOX_LOCK:
        result=_read_box_file(storage_root)
        if not result.get('ok') or not accounts._accounts_file(storage_root).exists():
            return result
        registry=accounts._read_registry(storage_root,persist_seed=False)
        if registry.get('ok') is False:
            return registry
        # Old releases could leave the card store pointing at a stale owner.
        data=result['data']
        for key,meta in registry['accounts'].items():
            account=data['accounts'].setdefault(key,dict(id=key,cards={}))
            account['label']=meta['label']
        active=data['active_account']=registry['active_account']
        data['cards']=deepcopy(data['accounts'][active]['cards'])
        return result

def _read_box_file(storage_root=None):
    path=_box_file(storage_root)
    with SUPPORT_BOX_LOCK:
        if not path.exists():
            return dict(ok=True,exists=False,data=_default_box_data())
        try:
            raw=json.loads(path.read_text('utf-8-sig'))
        except (OSError,UnicodeDecodeError,json.JSONDecodeError) as error:
            return dict(ok=False,error='support_box_corrupt',message=f'支援卡盒文件已损坏或无法读取，未覆盖原文件：{error}')
        if not isinstance(raw,dict):
            return dict(ok=False,error='support_box_corrupt',message='支援卡盒文件格式无效，未覆盖原文件。')
        if isinstance(raw.get('accounts'),dict):
            accounts={}
            for acc_id,acc_val in raw['accounts'].items():
                if not isinstance(acc_val,dict) or not isinstance(acc_val.get('cards'),dict):
                    return dict(ok=False,error='support_box_corrupt',message='支援卡盒账号数据格式无效，未覆盖原文件。')
                aid=_id(acc_id) or DEFAULT_ACCOUNT_ID
                label=str(acc_val.get('label') or (DEFAULT_ACCOUNT_LABEL if aid==DEFAULT_ACCOUNT_ID else aid)).strip() or aid
                accounts[aid]=dict(id=aid,label=label,cards=deepcopy(acc_val['cards']))
            if not accounts:
                accounts[DEFAULT_ACCOUNT_ID]=dict(id=DEFAULT_ACCOUNT_ID,label=DEFAULT_ACCOUNT_LABEL,cards={})
            active=_id(raw.get('active_account'))
            if active not in accounts:
                active=DEFAULT_ACCOUNT_ID if DEFAULT_ACCOUNT_ID in accounts else next(iter(accounts))
            return dict(
                ok=True,
                exists=True,
                data=dict(
                    schema_version=SUPPORT_BOX_SCHEMA,
                    active_account=active,
                    accounts=accounts,
                    cards=deepcopy(accounts[active]['cards']),
                ),
            )
        if isinstance(raw.get('cards'),dict):
            cards=deepcopy(raw['cards'])
            accounts={DEFAULT_ACCOUNT_ID:dict(id=DEFAULT_ACCOUNT_ID,label=DEFAULT_ACCOUNT_LABEL,cards=cards)}
            return dict(
                ok=True,
                exists=True,
                data=dict(
                    schema_version=SUPPORT_BOX_SCHEMA,
                    active_account=DEFAULT_ACCOUNT_ID,
                    accounts=accounts,
                    cards=deepcopy(cards),
                ),
            )
        return dict(ok=False,error='support_box_corrupt',message='支援卡盒文件格式无效，未覆盖原文件。')

def _write_support_box(data_or_cards,storage_root=None):
    path=_box_file(storage_root)
    if isinstance(data_or_cards,dict) and isinstance(data_or_cards.get('accounts'),dict):
        accounts=deepcopy(data_or_cards['accounts'])
        if not accounts:
            accounts={DEFAULT_ACCOUNT_ID:dict(id=DEFAULT_ACCOUNT_ID,label=DEFAULT_ACCOUNT_LABEL,cards={})}
        active=_id(data_or_cards.get('active_account'))
        if active not in accounts:
            active=DEFAULT_ACCOUNT_ID if DEFAULT_ACCOUNT_ID in accounts else next(iter(accounts))
        payload=dict(
            schema_version=SUPPORT_BOX_SCHEMA,
            active_account=active,
            accounts=accounts,
            cards=deepcopy(accounts[active]['cards']),
        )
    else:
        cards=deepcopy(data_or_cards) if isinstance(data_or_cards,dict) else {}
        payload=dict(
            schema_version=SUPPORT_BOX_SCHEMA,
            active_account=DEFAULT_ACCOUNT_ID,
            accounts={DEFAULT_ACCOUNT_ID:dict(id=DEFAULT_ACCOUNT_ID,label=DEFAULT_ACCOUNT_LABEL,cards=cards)},
            cards=deepcopy(cards),
        )
    with SUPPORT_BOX_LOCK:
        path.parent.mkdir(parents=True,exist_ok=True)
        fd,tmp_name=tempfile.mkstemp(prefix='.support_box_',suffix='.tmp',dir=str(path.parent))
        try:
            with os.fdopen(fd,'w',encoding='utf-8') as handle:
                handle.write(json.dumps(payload,ensure_ascii=False,indent=2)+'\n')
            os.replace(tmp_name,path)
        except Exception:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    return payload

def _load(name):return json.loads((DATA/name).read_text('utf-8-sig'))
def normalize(value):return ''.join(unicodedata.normalize('NFKC',str(value or'')).split()).casefold()
def server_id(value):return SERVER_ALIASES.get(str(value),str(value or'cn').lower())
def _limit(value,default=30):
    try:return max(1,min(200,int(value)))
    except(ValueError,TypeError):return default
def _id(value):return str(value).strip()if value is not None else''
def _int(value,default=0):
    try:return int(value)
    except(ValueError,TypeError):return default

@lru_cache(maxsize=1)
def _conditions():
    path=DATA/'vendor/skill_conditions.py'
    spec=importlib.util.spec_from_file_location('_uma_hub_conditions',path)
    module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    return module

class Catalog:
    def __init__(self):
        self.reference=_load('skills-reference.json');self.rich=_load('skills-rich.json')
        self.support=_load('support-library.json');self.wiki=_load('wiki-skills.json')
        self.entities=_load('entities.json');self.jp_names=_load('jp-skillnames.json');self.umas=_load('jp-umas.json')
        self.engine_skills=_load('jp-engine-skills.json');self.engine_meta=_load('jp-engine-meta.json')
        self.manifest=_load('manifest.json')
        self.ref={str(r['db_id']):r for r in self.reference['skills']}
        self.rich_by_db={str(r['db_id']):r for r in self.rich['skills']}
        self.internal={r['skill_id']:str(r['db_id'])for r in self.rich['skills']}
        self.internal.update({r['skill_id']:str(r['db_id'])for r in self.reference['skills']})
        self.characters={r['character_id']:r for r in self.entities['characters']}
        self.costumes={r['costume_id']:r for e in self.characters.values()for r in e['costumes']}
        self.ids=set(self.ref)|set(self.rich_by_db)|set(self.jp_names)
        for row in self.wiki.values():self.ids|=set(row['data'])|set(row['names'])
        self.effect_kinds={}
        for row in self.rich_by_db.values():
            for branch in row.get('activation_branches',[]):
                for effect in branch['effects']:self.effect_kinds[effect['ability_type']]=effect['kind']
        self.holders=defaultdict(list);self.relations=defaultdict(lambda:defaultdict(set))
        for sid,row in self.rich_by_db.items():
            for kind,targets in row.get('relations',{}).items():
                self.relations[sid][kind].update(self.internal.get(v,v)for v in targets)
            for source in row.get('character_sources',[]):
                self.holders[sid].append(dict(character_id=str(source['chara_id']),costume_id=str(source['card_id']),source_kind=source.get('source_kind','awakening'),source='historical_skill_character_sources'))
        for cid,uma in self.umas.items():
            for oid in uma.get('outfits',{}):
                # This exact ID mapping is used by the cited external project's actual setUma caller.
                index,variant=int(oid[1:-2]),int(oid[-2:]);sid=str(100000+10000*(variant-1)+index*10+1)
                if sid in self.ids:self.holders[sid].append(dict(character_id=cid,costume_id=oid,source_kind='native_unique_formula_reference',source='https://github.com/kachi-dev/uma-tools/blob/4401e25987d9c78707f2d3f8a9dcd02c1c56529c/components/HorseDef.tsx#L256'))
        for server,row in self.wiki.items():
            for sid,raw in row['data'].items():
                for key in ('unique_skill_id_1','unique_skill_id_2'):
                    native=raw.get(key)
                    if native and native!='0'and native in self.ids:
                        self.relations[sid]['inherits_from'].add(native);self.relations[native]['inherited_as'].add(sid)
        for sid,rels in list(self.relations.items()):
            for native in rels.get('inherits_from',[]):
                for holder in self.holders.get(native,[]):self.holders[sid].append(dict(holder,source_kind='inherited_unique_relation',relation_source=native))
        for sid,rows in list(self.holders.items()):
            self.holders[sid]=list({(r['character_id'],r['costume_id'],r['source_kind']):r for r in rows}.values())
        self.cards={str(r['card_id']):r for r in self.support['cards']}
        for server,names in self.entities.get('support_names',{}).items():
            for cid in names:self.cards.setdefault(cid,dict(card_id=cid,training_hint_skills=[],event_reward_skills=[],sources=[],coverage='names_only'))
        self.opportunities=defaultdict(list)
        for cid,card in self.cards.items():
            for skill in card.get('training_hint_skills',[]):
                self.opportunities[str(skill['db_id'])].append(dict(card_id=cid,source_kind='training_hint_pool',event_occurrence_probability=None,guaranteed=False))
        for event in self.support['events']:
            for option in event['options']:
                for branch in option['branches']:
                    for skill in branch.get('skills',[]):
                        if skill.get('db_id')and skill.get('operation')in{'hint','grant_skill','random_hint','random_hint_related'}:
                            self.opportunities[str(skill['db_id'])].append(dict(card_id=str(event['support_card_id']),source_kind='event_reward',event_id=event['event_id'],event_title=event.get('titles',{}),option_index=option['index'],branch_id=branch['branch_id'],branch_probability_if_event_and_option=branch.get('probability'),event_occurrence_probability=None,guaranteed=False,operation=skill['operation'],hint_level_gain=skill.get('hint_level_gain'),effect_region=event.get('effect_region'),sources=event.get('sources',[])))
        self.card_skill_ids=defaultdict(set)
        for sid,rows in self.opportunities.items():
            for row in rows:self.card_skill_ids[row['card_id']].add(sid)

    def metadata(self):
        return dict(kind='versioned_local_knowledge',notice=REFERENCE_NOTICE,
            frozen_reference_version=self.reference.get('dataset_version'),historical_boundary=self.rich.get('boundary'),
            wiki_snapshots={k:deepcopy(v['source'])for k,v in self.wiki.items()},
            jp_name_source=dict(project='kachi-dev/uma-tools',commit='4401e25987d9c78707f2d3f8a9dcd02c1c56529c',includes_obsolete_and_variants=True))

    def resolve_skills(self,value):
        key=_id(value)
        if key in self.ids:return[key]
        if key in self.internal:return[self.internal[key]]
        wanted=normalize(key)
        return[sid for sid in self.ids if wanted and wanted in{normalize(v)for v in[*self.skill_names(sid).values(),*self.skill_aliases(sid)]if v}]

    def skill_aliases(self,sid):
        return sorted({name for row in self.wiki.values()for name in row.get('aliases',{}).get(sid,[])})

    def skill_names(self,sid):
        old=self.rich_by_db.get(sid)or self.ref.get(sid)or{}
        ja=self.jp_names.get(sid,[None])[0]if sid in self.jp_names else old.get('name_ja')
        return dict(zh_cn=self.wiki['cn']['names'].get(sid)or old.get('name_zh_cn'),zh_tw=self.wiki['tw']['names'].get(sid),ja=ja)

    def skill_kind(self,sid,server='cn'):
        old=self.rich_by_db.get(sid)
        if self.relations[sid].get('inherits_from'):return'inherited_unique'
        raw=self.wiki.get(server,{}).get('data',{}).get(sid)or next((r['data'][sid]for r in self.wiki.values()if sid in r['data']),{})
        if old:return old['skill_kind']
        if sid in self.engine_skills:
            if sid.startswith('9'):return'inherited_unique'
            rarity=RARITIES.get(self.engine_skills[sid].get('rarity'))
            if rarity=='unique':return'native_unique'
            if rarity=='evolved':return'evolved'
        if _int(raw.get('group_rate'))<0:return'negative'
        rarity=RARITIES.get(_int(raw.get('rarity')))
        if rarity=='unique':return'native_unique'
        if rarity=='evolved':return'evolved'
        if rarity in{'normal','gold'}:return'purchasable'
        return'unknown'

    def skill_item(self,sid,server='cn'):
        names=self.skill_names(sid);locale=LOCALES.get(server,'zh_cn')
        name=names.get(locale)or names.get('zh_cn')or names.get('ja')or names.get('zh_tw')or('技能 '+sid)
        display_locale=next((key for key in(locale,'zh_cn','ja','zh_tw')if names.get(key)),None)
        raw=self.wiki.get(server,{}).get('data',{}).get(sid)
        return dict(id=sid,db_id=sid,skill_id=(self.rich_by_db.get(sid)or self.ref.get(sid)or{}).get('skill_id',sid),name=name,names=names,
            kind=self.skill_kind(sid,server),server=server,display_locale=display_locale,selected_locale_name_available=bool(names.get(locale)),mechanics_in_selected_snapshot=raw is not None,aliases=self.skill_aliases(sid),
            description=self.wiki.get(server,{}).get('descriptions',{}).get(sid)or((self.ref.get(sid)or{}).get('description','')if server=='cn'else''),
            name_sources=dict(zh_cn='bwiki_cn_text_data_47 / existing_cn_reference',zh_tw='bwiki_tw_text_data_47',ja='kachi_jp_skillnames / historical_master'),
            holders=deepcopy(self.holders.get(sid,[])))

    def holder_ids(self,query):
        key=normalize(query)
        found=[cid for cid,e in self.characters.items()if key and key in{normalize(v)for v in[e['character_id'],*e['names'].values(),*e['aliases']]}]
        if found:return found
        return [oid for oid,o in self.costumes.items() if key and
                (key in (oid,o.get('legacy_costume_id')) or self._outfit_matches(key,o,exact=True))]

    def _outfit_matches(self,key,outfit,exact=False):
        owner=self.characters[outfit['character_id']]
        names={normalize(name) for name in (*owner['names'].values(),*owner['aliases'])}
        key=key.translate(str.maketrans('', '', '[]【】'))
        for title in [*outfit['names'].values(),*outfit.get('aliases',[])]:
            bare=normalize(title).strip('[]【】')
            if key and (key==bare or (not exact and key in bare)):return True
            if any(key in (bare+name,name+bare) for name in names):return True
        return False

    def skill_search(self,request):
        server=server_id(request.get('server'));query=str(request.get('query',request.get('q',''))or'').strip()
        holder=_id(request.get('holder_id')or request.get('character_id'));holders=[holder]if holder else[]
        unique_query=any(word in query for word in('固有','unique'))
        holder_query=re.sub(r'固有(?:技能)?|unique','',query,flags=re.I).strip()
        if not holders and unique_query:holders=self.holder_ids(holder_query)
        if not holders and not unique_query:holders=self.holder_ids(query)
        if holders:
            selected=[sid for sid in self.ids if any(h['character_id']in holders or h['costume_id']in holders for h in self.holders.get(sid,[]))]
            if unique_query or request.get('unique_only',False):selected=[sid for sid in selected if self.skill_kind(sid,server)in{'native_unique','inherited_unique'}]
        else:
            terms=[normalize(t)for t in query.split()if normalize(t)]
            selected=[]
            for sid in self.ids:
                item=self.skill_item(sid,server)
                haystack=normalize(' '.join([sid,item['skill_id'],*filter(None,item['names'].values()),*item['aliases'],item['description']]))
                if all(term in haystack for term in terms):selected.append(sid)
        kind=request.get('kind')
        if kind:selected=[sid for sid in selected if self.skill_kind(sid,server)==kind]
        selected.sort(key=lambda sid:(normalize(query)not in{normalize(v)for v in self.skill_names(sid).values()if v},sid not in self.wiki.get(server,{}).get('data',{}),int(sid)if sid.isdigit()else sid))
        warning=[]
        if holders and not selected:warning.append('该角色的技能归属关系尚未收录，不能仅按名字或相近编号猜其固有。')
        missing_relations=[dict(native_skill_id=sid,relation='inherited_as')for sid in selected if self.skill_kind(sid,server)=='native_unique'and not self.relations[sid].get('inherited_as')]
        if holders and missing_relations:warning.append('部分原生固有的继承对应关系尚未收录，未按相似名称或编号猜配。')
        return dict(ok=True,items=[self.skill_item(sid,server)for sid in selected[:_limit(request.get('limit'))]],total=len(selected),holder_ids=holders,missing_relations=missing_relations if holders else[],warnings=warning,dataset=self.metadata())

    def skill_detail(self,sid,server='cn',target=None):
        item=self.skill_item(sid,server);raw=self.wiki.get(server,{}).get('data',{}).get(sid)
        old=self.rich_by_db.get(sid)or self.ref.get(sid)or{}
        branches=[]
        if raw:
            for b in(1,2):
                code=raw.get(f'condition_{b}','');effects=[]
                for slot in(1,2,3):
                    kind=_int(raw.get(f'ability_type_{b}_{slot}'))
                    if not kind:continue
                    value=raw.get(f'float_ability_value_{b}_{slot}')
                    effects.append(dict(ability_type=kind,kind=self.effect_kinds.get(kind,'unknown'),raw_value=value,value=_int(value)/10000 if value is not None else None,value_usage=raw.get(f'ability_value_usage_{b}_{slot}'),target_type=raw.get(f'target_type_{b}_{slot}')))
                if b==2 and not code and not effects:continue
                ast=_conditions().parse_condition(code)
                branches.append(dict(branch=b,condition_code=code,precondition_code=raw.get(f'precondition_{b}',''),condition_ast=ast,
                    condition_explanation=_conditions().describe_condition(ast,(target or{}).get('distance_m')),
                    effects=effects,duration=dict(base_seconds=_int(raw.get(f'float_ability_time_{b}'))/10000,usage=raw.get(f'ability_time_usage_{b}'),race_distance_scaling_evaluated=False),
                    cooldown_seconds=_int(raw.get(f'float_cooldown_time_{b}'))/10000))
        elif server=='jp'and sid in self.engine_skills:
            for index,b in enumerate(self.engine_skills[sid].get('alternatives',[]),1):
                ast=_conditions().parse_condition(b.get('condition',''))
                branches.append(dict(branch=index,condition_code=b.get('condition',''),precondition_code=b.get('precondition',''),condition_ast=ast,
                    condition_explanation=_conditions().describe_condition(ast,(target or{}).get('distance_m')),
                    effects=[dict(ability_type=e['type'],kind=self.effect_kinds.get(e['type'],'unknown'),raw_value=e['modifier'],value=e['modifier']/10000,target_type=e.get('target'))for e in b.get('effects',[])],
                    duration=dict(base_seconds=b.get('baseDuration',0)/10000,usage=None,race_distance_scaling_evaluated=False)))
        elif server=='cn'and old.get('activation_branches'):branches=deepcopy(old['activation_branches'])
        item.update(activation_branches=branches,effects=[e for b in branches for e in b.get('effects',[])],
            mechanics_status='selected_wiki_snapshot'if raw else'external_jp_engine_reference'if server=='jp'and branches else'historical_cn_reference'if branches else'missing_for_selected_server',
            relations={k:sorted(v)for k,v in self.relations[sid].items()},
            historical_cost=deepcopy(old.get('cost')),source_urls=list(dict.fromkeys([self.wiki[server]['source']['url']]if server in self.wiki and raw else old.get('source_urls',[]))),
            simulation_supported_here=False,activation_probability=None)
        if server=='jp'and branches and not raw:
            item['source_urls'].append('https://github.com/kachi-dev/uma-tools/blob/4401e25987d9c78707f2d3f8a9dcd02c1c56529c/uma-skill-tools/data/skill_data.json')
        item['holder_relation_status']='recorded_reference'if item['holders']else'not_recorded'
        if target:item['target_inputs']=deepcopy(target)
        return item

    def entity_items(self,request):
        server=server_id(request.get('server'));locale=LOCALES.get(server,'zh_cn')
        query=normalize(request.get('query',request.get('q',request.get('character_id',request.get('id','')))))
        kind=request.get('kind');rows=[]
        for e in self.characters.values():
            name=e['names'].get(locale)or e['names'].get('zh_cn')or e['names'].get('ja')or e['character_id']
            base=dict(id=e['character_id'],character_id=e['character_id'],kind='character',name=name,names=deepcopy(e['names']),name_sources=deepcopy(e['name_sources']),aliases=deepcopy(e['aliases']),costumes=deepcopy(e['costumes']),server=server,live_availability_verified=False)
            haystack=normalize(' '.join([e['character_id'],*e['names'].values(),*e['aliases']]))
            if kind!='costume'and(not query or query in haystack):rows.append(base)
            if kind!='character':
                for outfit in e['costumes']:
                    if (not query or query in haystack or query in outfit['costume_id']
                            or query==outfit.get('legacy_costume_id') or self._outfit_matches(query,outfit)):
                        title=outfit['names'].get(locale)or outfit['names'].get('ja')or outfit['names'].get('zh_cn')or''
                        rows.append(dict(id=outfit['costume_id'],character_id=e['character_id'],costume_id=outfit['costume_id'],kind='costume',name=(title+' '+name).strip(),names=deepcopy(e['names']),costume_names=deepcopy(outfit['names']),name_sources=deepcopy(e['name_sources']),costume_name_sources=deepcopy(outfit['name_sources']),server=server,live_availability_verified=False))
        return dict(ok=True,items=rows[:_limit(request.get('limit'))],total=len(rows),dataset=self.metadata())

    def card_effects_max_reference(self,cid):
        row=self.cards.get(cid)or{}
        rows=row.get('support_effects_reference')
        if row.get('coverage')=='names_only'or not isinstance(rows,list)or not rows:
            return None
        out={}
        for eff in rows:
            if not isinstance(eff,list)or len(eff)<2:
                continue
            eid=_int(eff[0])
            if eid not in KEY_SUPPORT_EFFECTS:
                continue
            vals=[v for v in eff[1:]if isinstance(v,(int,float))and v>=0]
            if vals:
                out[KEY_SUPPORT_EFFECTS[eid][0]]=int(vals[-1])
        return out

    def card_max_level(self,cid,limit_breaks=None):
        row=self.cards.get(cid)or{}
        rarity=str(row.get('rarity')or'').upper()
        caps=RARITY_LB_CAPS.get(rarity,[30,35,40,45,50])
        if limit_breaks is None:
            return caps[4]
        return caps[max(0,min(4,int(limit_breaks)))]

    def card_effects_at_level(self,cid,level=None,limit_breaks=None):
        row=self.cards.get(cid)or{}
        rows=row.get('support_effects_reference')
        if row.get('coverage')=='names_only'or not isinstance(rows,list)or not rows:
            return None,'unknown',None
        if level is None and limit_breaks is None:
            return None,'level_unknown',None
        cap=self.card_max_level(cid,limit_breaks)
        lv=max(1,min(cap,int(level)))if level is not None else cap
        out={};interpolated=False
        for eff in rows:
            if not isinstance(eff,list)or len(eff)<2:
                continue
            eid=_int(eff[0])
            if eid not in KEY_SUPPORT_EFFECTS:
                continue
            valid=[(EFFECT_BREAKPOINTS[i],int(eff[1+i]))for i in range(min(len(EFFECT_BREAKPOINTS),len(eff)-1))if isinstance(eff[1+i],(int,float))and eff[1+i]>=0]
            if not valid:
                continue
            if lv<valid[0][0]:
                continue
            exact=next((val for bp,val in valid if bp==lv),None)
            if exact is not None:
                val=exact
            elif lv>=valid[-1][0]:
                val=valid[-1][1]
            else:
                prev_bp,prev_val=valid[0];next_bp,next_val=valid[-1]
                for idx in range(len(valid)-1):
                    if valid[idx][0]<lv<valid[idx+1][0]:
                        prev_bp,prev_val=valid[idx];next_bp,next_val=valid[idx+1];break
                val=math.floor(prev_val+(next_val-prev_val)*(lv-prev_bp)/(next_bp-prev_bp))
                interpolated=True
            out[KEY_SUPPORT_EFFECTS[eid][0]]=int(val)
        return out,('interpolated_reference'if interpolated else'exact'),lv

    def card_unique_effect_summary(self,cid,level=None):
        u=(self.cards.get(cid)or{}).get('unique_effect_reference')
        if not isinstance(u,dict):
            return None
        unconditional=[];conditional_descriptions=[]
        has_cond=False
        for eff in u.get('effects')or[]:
            if not isinstance(eff,dict):
                continue
            eid=_int(eff.get('type'))
            val=eff.get('value')
            if eid in KEY_SUPPORT_EFFECTS and isinstance(val,(int,float))and val>=0 and not any(k.startswith('value_')for k in eff):
                key,label,unit=KEY_SUPPORT_EFFECTS[eid]
                unconditional.append(dict(effect_id=eid,key=key,label=label,value=int(val),unit=unit))
            else:
                has_cond=True
                if eid in CONDITIONAL_UNIQUE_DESCRIPTIONS:
                    desc=CONDITIONAL_UNIQUE_DESCRIPTIONS[eid]
                elif eid in KNOWN_UNCONDITIONAL_UNIQUE_TYPES and not any(k.startswith('value_')for k in eff):
                    desc=None
                else:
                    desc=f'条件触发固有(类型 {eid})'
                if desc and desc not in conditional_descriptions:
                    conditional_descriptions.append(desc)
        unlock_lv=u.get('level')
        if level is None or unlock_lv is None:
            active_status='unknown'
        elif level>=unlock_lv:
            active_status='active'
        else:
            active_status='locked'
        return dict(level=unlock_lv,unconditional_effects=unconditional,has_conditional_unique=has_cond,
            conditional_descriptions=conditional_descriptions,active_status=active_status)

    def card_item(self,cid,server='cn'):
        row=self.cards[cid];names=dict(zh_cn=self.entities['support_names'].get('cn',{}).get(cid)or row.get('name_zh_cn'),zh_tw=self.entities['support_names'].get('tw',{}).get(cid),ja=row.get('name_ja'))
        name=names.get(LOCALES.get(server,'zh_cn'))or names.get('zh_cn')or names.get('ja')or names.get('zh_tw')or('支援卡 '+cid)
        return dict(id=cid,card_id=cid,character_id=row.get('character_id'),name=name,names=names,rarity=row.get('rarity'),type=row.get('type'),coverage=row.get('coverage','historical_opportunities'),cn_release_status=row.get('cn_release_status','unknown'),sources=row.get('sources',[]),skill_opportunities=None if row.get('coverage')=='names_only'else len(self.card_skill_ids[cid]),guaranteed_skills=False,
            effects_max_reference=self.card_effects_max_reference(cid),
            unique_effect_summary=self.card_unique_effect_summary(cid),
            effects_reference_note='满破基础效果参考（不含固有合并，实际按持有突破为准）'if row.get('support_effects_reference')else None)

    def support_search(self,request):
        server=server_id(request.get('server'));query=normalize(request.get('query',request.get('q','')));rows=[]
        for cid in self.cards:
            item=self.card_item(cid,server)
            if not query or query in normalize(' '.join([cid,*filter(None,item['names'].values())])):rows.append(item)
        rows.sort(key=lambda r:(r['coverage']=='names_only',r['card_id']))
        return dict(ok=True,items=rows[:_limit(request.get('limit'))],total=len(rows),dataset=self.metadata())

    def support_recommend(self,request,storage_root=None):
        server=server_id(request.get('server'))
        raw_skills=request.get('skills',request.get('target_skills',[]))
        if not isinstance(raw_skills,list) or not raw_skills:
            return dict(ok=False,error='skills_must_be_nonempty_list',message='请至少提供 1 个目标技能。')
        try:
            max_cards=max(1,min(6,int(request.get('max_cards',6))))
        except (ValueError,TypeError):
            max_cards=6
        deck_purpose=str(request.get('deck_purpose') or 'parent').lower()
        if deck_purpose not in {'parent','race'}:
            deck_purpose='parent'
        prefer_hint=request.get('prefer_hint_pool')
        if type(prefer_hint) is not bool:
            prefer_hint=(deck_purpose=='parent')
        prefer_race_bonus=request.get('prefer_race_bonus')is True
        use_saved_box=request.get('use_saved_box')is True
        allow_one_borrow=request.get('allow_one_borrow')is True

        box_cards={}
        if use_saved_box:
            box_res=_read_support_box(storage_root)
            if not box_res['ok']:
                return box_res
            aid,err=_resolve_box_account(box_res['data'],request.get('account_id'))
            if err:
                return err
            box_cards=box_res['data']['accounts'][aid]['cards']

        resolved_targets=[];unresolved_skills=[];seen_target_ids=set()
        for entry in raw_skills:
            identity=entry.get('skill_id',entry.get('db_id',entry.get('id',entry.get('name','')))) if isinstance(entry,dict) else entry
            ids=self.resolve_skills(identity)
            if len(ids)==1:
                sid=ids[0]
                if sid not in seen_target_ids:
                    seen_target_ids.add(sid)
                    resolved_targets.append(self.skill_item(sid,server))
            else:
                unresolved_skills.append(dict(input=identity,status='ambiguous' if ids else 'not_found',candidates=[self.skill_item(sid,server) for sid in ids[:5]]))

        if not seen_target_ids:
            return dict(ok=True,deck_purpose=deck_purpose,prefer_race_bonus=prefer_race_bonus,server=server,ownership_known=False,
                target_skills=[],unresolved_skills=unresolved_skills,recommended_cards=[],
                covered_skills=[],uncovered_skills=[],coverage_ratio=0.0,
                deck_effects_summary=None,
                same_character_constraint_enforced=True,
                warnings=['目标技能未能唯一匹配本地目录，未生成配卡推荐。'],dataset=self.metadata())

        owned_raw=request.get('owned_card_ids')
        if isinstance(owned_raw,list):
            ownership_known=True
            owned_set={_id(x) for x in owned_raw if _id(x)}
        elif use_saved_box:
            ownership_known=True
            owned_set=set(box_cards.keys())
        else:
            ownership_known=False
            owned_set=set()
        owned_only=request.get('owned_only') is True and ownership_known
        exclude_cards={_id(x) for x in (request.get('exclude_card_ids') or []) if _id(x)}
        exclude_chars={_id(x) for x in (request.get('exclude_character_ids') or []) if _id(x)}
        locked_raw=[_id(x) for x in (request.get('locked_card_ids') or []) if _id(x)]

        # Build per-card target coverage: card_id -> {sid: set(source_kind)}
        card_targets=defaultdict(lambda:defaultdict(set))
        for sid in seen_target_ids:
            for opp in self.opportunities.get(sid,[]):
                cid=str(opp['card_id'])
                if cid in self.cards:
                    card_targets[cid][sid].add(opp.get('source_kind','training_hint_pool'))

        def _ownership(cid):
            if not ownership_known:
                return 'unknown'
            return 'owned' if cid in owned_set else 'not_owned'

        def _rarity_rank(cid):
            return {'SSR':3,'SR':2,'R':1}.get(str(self.cards[cid].get('rarity','')).upper(),0)

        def _effective_effects(cid,ownership):
            if ownership=='owned':
                meta=box_cards.get(cid)
                if isinstance(meta,dict):
                    eff,eff_status,lv=self.card_effects_at_level(cid,level=meta.get('level'),limit_breaks=meta.get('limit_breaks'))
                    if eff_status=='exact':
                        return eff,'owned_lb_reference',lv,meta.get('limit_breaks'),meta.get('level')
                    if eff_status=='interpolated_reference':
                        return eff,'owned_lb_interpolated',lv,meta.get('limit_breaks'),meta.get('level')
                    return None,'owned_lb_unknown',None,meta.get('limit_breaks'),meta.get('level')
                return None,'owned_lb_unknown',None,None,None
            if ownership=='borrow_candidate':
                max_lv=self.card_max_level(cid,4)
                return self.card_effects_max_reference(cid),'borrow_max_reference',max_lv,4,max_lv
            max_lv=self.card_max_level(cid,4)
            return self.card_effects_max_reference(cid),'max_reference',max_lv,None,None

        def _card_entry(cid,marginal_ids,ownership):
            tmap=card_targets.get(cid,{})
            def _skill_rows(ids_iter):
                out=[]
                for sid in sorted(ids_iter):
                    item=self.skill_item(sid,server)
                    kinds=sorted(tmap.get(sid,()))
                    out.append(dict(db_id=sid,name=item['name'],source_kinds=kinds))
                return out
            all_ids=set(tmap.keys())
            hint_cnt=sum(1 for sid in all_ids if 'training_hint_pool' in tmap[sid])
            event_cnt=sum(1 for sid in all_ids if 'training_hint_pool' not in tmap[sid])
            eff_eff,eff_src,eff_lv,rec_lb,rec_lv=_effective_effects(cid,ownership)
            return dict(
                card=self.card_item(cid,server),
                ownership=ownership,
                recorded_limit_breaks=rec_lb,
                recorded_level=rec_lv,
                effective_level=eff_lv,
                effects_effective=eff_eff,
                effects_source=eff_src,
                unique_effect_effective=self.card_unique_effect_summary(cid,level=eff_lv),
                marginal_covered=_skill_rows(marginal_ids),
                all_target_covered=_skill_rows(all_ids),
                hint_count=hint_cnt,
                event_count=event_cnt,
            )

        selected=[];used_cards=set();used_chars=set(exclude_chars);remaining=set(seen_target_ids)
        borrow_remaining=1 if (owned_only and allow_one_borrow) else 0
        for cid in locked_raw:
            if len(selected)>=max_cards:
                break
            if cid not in self.cards or cid in used_cards or cid in exclude_cards:
                continue
            char_id=_id(self.cards[cid].get('character_id'))
            if char_id and char_id in used_chars:
                continue
            if owned_only and cid not in owned_set:
                if borrow_remaining<=0:
                    continue
                borrow_remaining-=1
                card_own='borrow_candidate'
            else:
                card_own=_ownership(cid)
            marginal=set(card_targets.get(cid,{}).keys()) & remaining
            selected.append(_card_entry(cid,marginal,card_own))
            used_cards.add(cid)
            if char_id:
                used_chars.add(char_id)
            remaining-=marginal

        eligible=[]
        for cid,card in self.cards.items():
            if cid in used_cards or cid in exclude_cards or card.get('coverage')=='names_only':
                continue
            if owned_only and not allow_one_borrow and cid not in owned_set:
                continue
            if not (set(card_targets.get(cid,{}).keys()) & seen_target_ids):
                continue
            eligible.append(cid)

        while len(selected)<max_cards and remaining:
            best_cid=None;best_score=None;best_marginal=set()
            for cid in eligible:
                if cid in used_cards:
                    continue
                if owned_only and cid not in owned_set and borrow_remaining<=0:
                    continue
                char_id=_id(self.cards[cid].get('character_id'))
                if char_id and char_id in used_chars:
                    continue
                tmap=card_targets[cid]
                marginal=set(tmap.keys()) & remaining
                if not marginal:
                    continue
                new_hint=sum(1 for sid in marginal if 'training_hint_pool' in tmap[sid])
                total_hits=len(tmap)
                cand_own='owned' if cid in owned_set else ('borrow_candidate' if owned_only else _ownership(cid))
                eff=_effective_effects(cid,cand_own)[0] or {}
                max_eff=self.card_effects_max_reference(cid)or{}
                race_b=eff.get('race_bonus',0)
                hint_freq=eff.get('hint_frequency',max_eff.get('hint_frequency',0))
                hint_lv=eff.get('hint_levels',max_eff.get('hint_levels',0))
                try:
                    cid_num=int(cid)
                except ValueError:
                    cid_num=999999
                score=(len(marginal),new_hint if prefer_hint else len(marginal),total_hits,race_b if prefer_race_bonus else 0,1 if cid in owned_set else 0,_rarity_rank(cid),hint_freq if prefer_hint else 0,hint_lv if prefer_hint else 0,-cid_num)
                if best_score is None or score>best_score:
                    best_score=score;best_cid=cid;best_marginal=marginal
            if best_cid is None:
                break
            if owned_only and best_cid not in owned_set:
                borrow_remaining-=1
                best_own='borrow_candidate'
            else:
                best_own=_ownership(best_cid)
            selected.append(_card_entry(best_cid,best_marginal,best_own))
            used_cards.add(best_cid)
            char_id=_id(self.cards[best_cid].get('character_id'))
            if char_id:
                used_chars.add(char_id)
            remaining-=best_marginal

        covered_ids=seen_target_ids-remaining
        covered_skills=[self.skill_item(sid,server) for sid in sorted(covered_ids)]
        uncovered_skills=[self.skill_item(sid,server) for sid in sorted(remaining)]
        warnings=[
            '仅按目标技能的训练启发池与事件机会做集合覆盖排序，不代表训练属性强度最高或必定触发。',
            '训练启发（training_hint_pool）与事件技能（event_reward）已分开标注；实际获取仍受局内事件与随机池影响。',
        ]
        if not ownership_known:
            warnings.append('未传入持有卡库，所有推荐卡片的持有状态保留为 unknown。')
        known_effects=[e['card']['effects_max_reference']for e in selected if isinstance(e['card'].get('effects_max_reference'),dict)]
        eff_known=[e['effects_effective']for e in selected if isinstance(e.get('effects_effective'),dict)]
        deck_effects_summary=dict(
            base_race_bonus_max_sum=sum(ef.get('race_bonus',0)for ef in known_effects)if known_effects else None,
            effective_race_bonus_sum=sum(ef.get('race_bonus',0)for ef in eff_known)if eff_known else None,
            owned_count=sum(1 for e in selected if e.get('ownership')=='owned'),
            borrow_count=sum(1 for e in selected if e.get('ownership')=='borrow_candidate'),
            cards_with_known_effects=len(known_effects),
            cards_with_unique_effects=sum(1 for e in selected if e['card'].get('unique_effect_summary')),
            note='满破基础赛后加成参考合计（未合并固有效果；实际按持有突破等级为准）',
        )
        return dict(
            ok=True,
            deck_purpose=deck_purpose,
            prefer_race_bonus=prefer_race_bonus,
            use_saved_box=use_saved_box,
            allow_one_borrow=allow_one_borrow,
            server=server,
            ownership_known=ownership_known,
            target_skills=resolved_targets,
            unresolved_skills=unresolved_skills,
            recommended_cards=selected,
            covered_skills=covered_skills,
            uncovered_skills=uncovered_skills,
            coverage_ratio=round(len(covered_ids)/len(seen_target_ids),4),
            deck_effects_summary=deck_effects_summary,
            same_character_constraint_enforced=True,
            warnings=warnings,
            dataset=self.metadata(),
        )

    def support_sources(self,request):
        server=server_id(request.get('server'));selection=request.get('card_ids',request.get('cards'))
        selected=None;unresolved=[]
        if selection is not None:
            if not isinstance(selection,list):return dict(ok=False,error='cards_must_be_list',message='卡组应为支援卡编号列表。')
            selected=set()
            for value in selection:
                cid=_id(value.get('card_id',value.get('id'))if isinstance(value,dict)else value)
                if cid in self.cards:selected.add(cid)
                else:unresolved.append(cid)
        identity=request.get('skill_id',request.get('db_id'));skills=self.resolve_skills(identity)if identity is not None else sorted(self.opportunities)
        rows=[]
        for sid in skills:
            found=[deepcopy(r)for r in self.opportunities.get(sid,[])if selected is None or r['card_id']in selected]
            if not found:continue
            for row in found:row['card']=self.card_item(row['card_id'],server)
            rows.append(dict(**self.skill_item(sid,server),sources=found,opportunity=True,guaranteed=False))
        return dict(ok=True,items=rows[:_limit(request.get('limit'),200)],total=len(rows),selected_cards=None if selected is None else sorted(selected),unresolved_cards=unresolved,
            unconfirmed_card_ids=[]if selected is None else sorted(cid for cid in selected if self.cards[cid].get('coverage')=='names_only'),
            coverage='partial'if unresolved or selected is not None and any(self.cards[cid].get('coverage')=='names_only'for cid in selected)else'known_historical_snapshot',
            full_six_card_deck=selected is not None and len(selected)==6 and not unresolved,
            message='列出提示池和事件技能机会；实际提示、事件发生及分支选择未确认，不能当作必得清单。',dataset=self.metadata())

@lru_cache(maxsize=1)
def catalog():return Catalog()

def _validate_box_entry(c,cid,limit_breaks,level):
    cid=_id(cid)
    if not cid or cid not in c.cards:
        return None,dict(ok=False,error='invalid_support_card_id',message=f'未收录的支援卡编号：{cid or "空"}')
    if limit_breaks is not None and (type(limit_breaks) is not int or limit_breaks not in {0,1,2,3,4}):
        return None,dict(ok=False,error='invalid_limit_breaks',message='突破数必须为 0~4 或 null。')
    if level is not None and (type(level) is not int or not (1<=level<=50)):
        return None,dict(ok=False,error='invalid_level',message='等级必须为 1~50 的整数或 null。')
    return dict(card_id=cid,limit_breaks=limit_breaks,level=level),None

def _resolve_box_account(data,account_id=None,expected_active=None):
    aid=_id(account_id) or data['active_account']
    if expected_active is not None and (expected_active!=data['active_account'] or aid!=expected_active):
        return None,dict(ok=False,error='box_account_changed',message='账号已切换，未写入本次修改。请刷新后重试。')
    if aid not in data['accounts']:
        return None,dict(ok=False,error='account_not_found',message=f'未找到支援卡库账号：{aid}')
    return aid,None

def _sync_external_account_stores(data,storage_root=None,deleted_id=None):
    from hub import accounts,uma_box
    accounts.sync_registry_from_external(data['accounts'],data['active_account'],storage_root=storage_root)
    with uma_box.UMA_BOX_LOCK:
        res=uma_box._read_uma_box(storage_root)
        if res.get('ok'):
            u_data=res['data']
            u_accounts=u_data['accounts']
            if deleted_id and deleted_id in u_accounts:
                del u_accounts[deleted_id]
            for aid,meta in data['accounts'].items():
                if aid in u_accounts:
                    u_accounts[aid]['label']=meta['label']
                else:
                    u_accounts[aid]=dict(id=aid,label=meta['label'],umas={})
            u_data['active_account']=data['active_account']
            if res.get('exists') or len(data['accounts'])>1 or data['active_account']!=DEFAULT_ACCOUNT_ID or deleted_id:
                uma_box._write_uma_box(u_data,storage_root)

def _box_payload(c,data,server,account_id=None):
    aid=_id(account_id) or data['active_account']
    acc=data['accounts'][aid]
    cards=acc['cards']
    items=[]
    for cid in sorted(cards.keys()):
        entry=cards[cid]
        if cid not in c.cards:
            continue
        card=c.card_item(cid,server)
        eff,eff_status,eff_lv=c.card_effects_at_level(cid,level=entry.get('level'),limit_breaks=entry.get('limit_breaks'))
        items.append(dict(
            card_id=cid,
            limit_breaks=entry.get('limit_breaks'),
            level=entry.get('level'),
            effective_level=eff_lv,
            effects_effective=eff,
            effects_status=eff_status,
            unique_effect_effective=c.card_unique_effect_summary(cid,level=eff_lv),
            card=card,
        ))
    accounts_list=[dict(id=k,label=v['label'],count=len(v['cards'])) for k,v in data['accounts'].items()]
    return dict(
        ok=True,
        schema_version=SUPPORT_BOX_SCHEMA,
        active_account=data['active_account'],
        account_id=aid,
        account_label=acc['label'],
        accounts=accounts_list,
        cards=cards,
        items=items,
        count=len(cards),
    )

def dispatch(request,*,storage_root=None):
    if not isinstance(request,dict):return dict(ok=False,error='request_must_be_object')
    action=request.get('action','knowledge.summary');c=catalog();server=server_id(request.get('server'))
    if action=='knowledge.summary':
        return dict(ok=True,counts=dict(skills=len(c.ids),rich_skills=len(c.rich_by_db),reference_skills=len(c.ref),characters=len(c.characters),costumes=len(c.costumes),support_cards=len(c.cards),support_with_opportunities=len(c.support['cards']),events=len(c.support['events'])),
            snapshots={k:dict(mechanics=len(v['data']),names=len(v['names']),source=v['source'])for k,v in c.wiki.items()},
            dataset=c.metadata(),actions=['skill.search','skill.detail','entity.search','entity.names','support.search','support.skill_sources','support.deck','support.recommend','support.box.get','support.box.save','support.box.upsert','support.box.remove','support.box.accounts.switch','support.box.accounts.delete','support.box.export','support.box.import'])
    if action in{'skill.search','skill.by_holder'}:return c.skill_search(request)
    if action in{'skill.detail','skill.names'}:
        identity=request.get('skill_id',request.get('db_id',request.get('id',request.get('query',''))));ids=c.resolve_skills(identity)
        if len(ids)!=1:return dict(ok=True,status='ambiguous'if ids else'not_found',items=[c.skill_item(sid,server)for sid in ids],total=len(ids),message='同名的原生固有、继承与其他版本按编号分别选择。',dataset=c.metadata())
        skill=c.skill_detail(ids[0],server,request.get('target'))
        return dict(ok=True,skill=skill,items=[skill],total=1,dataset=c.metadata())
    if action in{'entity.search','entity.names'}:return c.entity_items(request)
    if action=='support.search':return c.support_search(request)
    if action=='support.detail':
        cid=_id(request.get('card_id',request.get('id')))
        if cid not in c.cards:return dict(ok=True,status='not_found',items=[],total=0)
        result=c.support_sources(dict(request,card_ids=[cid]));result['support']=c.card_item(cid,server);return result
    if action in{'support.skill_sources','support.deck','support.opportunities','support.skills'}:return c.support_sources(request)
    if action in{'support.recommend','support.cover'}:return c.support_recommend(request,storage_root=storage_root)
    if action=='support.box.get':
        res=_read_support_box(storage_root)
        if not res['ok']:return res
        aid,err=_resolve_box_account(res['data'],request.get('account_id'))
        if err:return err
        return _box_payload(c,res['data'],server,account_id=aid)
    if action=='support.box.save':
        raw_cards=request.get('cards',{})
        if isinstance(raw_cards,list):
            iter_entries=[(e.get('card_id',e.get('id'))if isinstance(e,dict)else e,e if isinstance(e,dict)else{})for e in raw_cards]
        elif isinstance(raw_cards,dict):
            iter_entries=[(k,v if isinstance(v,dict)else{})for k,v in raw_cards.items()]
        else:
            return dict(ok=False,error='invalid_support_box_payload',message='cards 应为字典或列表。')
        normalized={}
        for raw_cid,meta in iter_entries:
            entry,err=_validate_box_entry(c,meta.get('card_id',raw_cid),meta.get('limit_breaks'),meta.get('level'))
            if err:return err
            normalized[entry['card_id']]=entry
        with SUPPORT_BOX_LOCK:
            existing=_read_support_box(storage_root)
            if not existing['ok']:return existing
            data=existing['data']
            aid,err=_resolve_box_account(data,request.get('account_id'),request.get('expected_active_account_id'))
            if err:return err
            data['accounts'][aid]['cards']=normalized
            _write_support_box(data,storage_root)
        return _box_payload(c,data,server,account_id=aid)
    if action=='support.box.upsert':
        cid=_id(request.get('card_id',request.get('id')))
        with SUPPORT_BOX_LOCK:
            existing=_read_support_box(storage_root)
            if not existing['ok']:return existing
            data=existing['data']
            aid,err=_resolve_box_account(data,request.get('account_id'),request.get('expected_active_account_id'))
            if err:return err
            cards=data['accounts'][aid]['cards']
            prev=cards.get(cid)or{}
            lb=request['limit_breaks']if 'limit_breaks' in request else prev.get('limit_breaks')
            lv=request['level']if 'level' in request else prev.get('level')
            entry,err=_validate_box_entry(c,cid,lb,lv)
            if err:return err
            cards[entry['card_id']]=entry
            _write_support_box(data,storage_root)
        payload=_box_payload(c,data,server,account_id=aid)
        payload['card']=entry
        return payload
    if action=='support.box.remove':
        cid=_id(request.get('card_id',request.get('id')))
        with SUPPORT_BOX_LOCK:
            existing=_read_support_box(storage_root)
            if not existing['ok']:return existing
            data=existing['data']
            aid,err=_resolve_box_account(data,request.get('account_id'),request.get('expected_active_account_id'))
            if err:return err
            cards=data['accounts'][aid]['cards']
            removed=cards.pop(cid,None) is not None
            if removed or existing['exists']:
                _write_support_box(data,storage_root)
        payload=_box_payload(c,data,server,account_id=aid)
        payload['removed']=removed
        return payload
    if action=='support.box.accounts.switch':
        req_aid=_id(request.get('account_id'))
        req_label=str(request.get('label')or'').strip()
        create=request.get('create',True) is not False
        with SUPPORT_BOX_LOCK:
            existing=_read_support_box(storage_root)
            if not existing['ok']:return existing
            data=existing['data']
            accounts=data['accounts']
            aid=req_aid
            if not aid and req_label:
                for k,v in accounts.items():
                    if k==req_label or v['label']==req_label:
                        aid=k
                        break
                if not aid:
                    if not create:
                        return dict(ok=False,error='account_not_found',message=f'未找到支援卡库账号：{req_label}')
                    slug=re.sub(r'[^a-zA-Z0-9_-]+','_',req_label).strip('_')
                    base=slug or 'acc'
                    candidate=base
                    idx=2
                    while candidate in accounts:
                        candidate=f'{base}_{idx}';idx+=1
                    aid=candidate
            if not aid:
                return dict(ok=False,error='invalid_account_id',message='请提供账号 ID 或名称。')
            if aid in accounts:
                if req_label:
                    accounts[aid]['label']=req_label
            else:
                if not create:
                    return dict(ok=False,error='account_not_found',message=f'未找到支援卡库账号：{aid}')
                accounts[aid]=dict(id=aid,label=req_label or aid,cards={})
            data['active_account']=aid
            _write_support_box(data,storage_root)
            _sync_external_account_stores(data,storage_root)
        return _box_payload(c,data,server,account_id=aid)
    if action=='support.box.accounts.delete':
        aid=_id(request.get('account_id'))
        if not aid:
            return dict(ok=False,error='invalid_account_id',message='请提供要删除的账号 ID。')
        if aid==DEFAULT_ACCOUNT_ID:
            return dict(ok=False,error='cannot_delete_default_account',message='默认账号不可删除。')
        with SUPPORT_BOX_LOCK:
            existing=_read_support_box(storage_root)
            if not existing['ok']:return existing
            data=existing['data']
            accounts=data['accounts']
            if aid not in accounts:
                return dict(ok=False,error='account_not_found',message=f'未找到支援卡库账号：{aid}')
            if len(accounts)<=1:
                return dict(ok=False,error='cannot_delete_last_account',message='至少保留一个支援卡库账号。')
            del accounts[aid]
            if data['active_account']==aid:
                data['active_account']=DEFAULT_ACCOUNT_ID if DEFAULT_ACCOUNT_ID in accounts else next(iter(accounts))
            _write_support_box(data,storage_root)
            _sync_external_account_stores(data,storage_root,deleted_id=aid)
        return _box_payload(c,data,server)
    if action=='support.box.export':
        res=_read_support_box(storage_root)
        if not res['ok']:return res
        data=res['data']
        aid,err=_resolve_box_account(data,request.get('account_id'),request.get('expected_active_account_id'))
        if err:return err
        acc=data['accounts'][aid]
        cards_list=[dict(card_id=cid,limit_breaks=entry.get('limit_breaks'),level=entry.get('level'))for cid,entry in sorted(acc['cards'].items())]
        return dict(ok=True,export=dict(schema_version=SUPPORT_BOX_EXPORT_SCHEMA,account_id=aid,label=acc['label'],cards=cards_list))
    if action=='support.box.import':
        raw_import=request.get('data')if 'data' in request else request.get('payload')
        if not isinstance(raw_import,dict):
            return dict(ok=False,error='invalid_import_payload',message='导入数据必须是 JSON 对象。')
        raw_cards=raw_import.get('cards')
        if isinstance(raw_cards,list):
            iter_entries=[(e.get('card_id',e.get('id'))if isinstance(e,dict)else e,e if isinstance(e,dict)else{})for e in raw_cards]
        elif isinstance(raw_cards,dict):
            iter_entries=[(k,v if isinstance(v,dict)else{})for k,v in raw_cards.items()]
        else:
            return dict(ok=False,error='invalid_import_payload',message='导入数据缺少有效的 cards 字段。')
        replace=request.get('replace')is True
        valid_entries={};skipped_unknown=0
        for raw_cid,meta in iter_entries:
            cid=_id(meta.get('card_id',raw_cid)if isinstance(meta,dict)else raw_cid)
            if not cid or cid not in c.cards:
                skipped_unknown+=1
                continue
            entry,err=_validate_box_entry(c,cid,meta.get('limit_breaks')if isinstance(meta,dict)else None,meta.get('level')if isinstance(meta,dict)else None)
            if err:return err
            valid_entries[entry['card_id']]=entry
        with SUPPORT_BOX_LOCK:
            existing=_read_support_box(storage_root)
            if not existing['ok']:return existing
            data=existing['data']
            aid,err=_resolve_box_account(data,request.get('account_id'),request.get('expected_active_account_id'))
            if err:return err
            target_cards={} if replace else dict(data['accounts'][aid]['cards'])
            target_cards.update(valid_entries)
            data['accounts'][aid]['cards']=target_cards
            _write_support_box(data,storage_root)
        payload=_box_payload(c,data,server,account_id=aid)
        payload['imported_count']=len(valid_entries)
        payload['skipped_unknown']=skipped_unknown
        return payload
    return dict(ok=False,error='unknown_knowledge_action',message='不支持的知识查询动作。')
