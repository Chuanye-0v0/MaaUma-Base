# SPDX-License-Identifier: GPL-3.0-or-later
"""Opt-in UAF parent terminal scoring. Pure proposal; no UI or purchase access.

This module is also loaded by the isolated D1 worker, where the top-level
"core" package belongs to the bridge. Keep imports standard-library only.
"""
from collections import Counter, defaultdict
import copy
import hashlib
import json
from pathlib import Path
import re

VERSION = "parent-ue-v1"
GOAL = 28800
CUSHION = 30
# Same marginal stat table as UAF's GaugeUE. Convert displayed stats to
# pre-halving units before adding estimated end-of-career rewards.
_BANDS = (25,41,50,65,80,91,105,120,130,140,146,150,155,165,170,175,
          196,205,210,216,260,276,330,340,200,208,215,224,232,240,249,
          256,265,273,281,289,298,306,314,322,330,338,347,355,363,371,
          379,388,396,404,412,420,429,437,445,453)
_NAMES = ('speed','stamina','power','guts','wisdom')
_AXES = {'短距离':'short','英里':'mile','中距离':'middle','长距离':'long',
         '领跑':'leader','跟前':'front','居中':'betweener','后追':'chaser','草地':'turf','泥地':'dirt'}
_HIGH = ('SS','S','A')


def _read(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _required(test, reason):
    if not test:
        raise ValueError(reason)


def _valid_stats(values):
    return (isinstance(values,(list,tuple)) and len(values)==5 and
            all(type(x) is int and 0<x<=2000 for x in values))


def _internal(x):
    return x+max(0,x-1200)


def stat_rating(x):
    n,r=divmod(int(x),50)
    if n>=len(_BANDS):
        return sum(_BANDS)
    return sum(_BANDS[:n])+_BANDS[n]*r//50


def project_panel(st, context):
    """Estimates stay separate from the observed values and D1's cash ledger."""
    exact=context.get("current_stats") or {}
    now=[exact.get(k) for k in _NAMES]
    direct=st.get("ue_terminal_numeric") or {}
    if direct:
        _required(direct.get('turn')==77 and direct.get('key') and direct['key']==st.get('key')
                  and _valid_stats(direct.get('stats')),"terminal_panel_binding")
        _required(all(n is None or n==v for n,v in zip(now,direct['stats'])),"terminal_stats_disagree")
        last=st.get("ue_final_race") or {}
        if last.get("key")==st.get("key") and _valid_stats(last.get("stats")):
            _required(all(-30<=_internal(n)-_internal(b)<=300
                          for n,b in zip(direct['stats'],last['stats'])),"terminal_stats_conflict")
        return list(map(_internal,direct["stats"])), "terminal_numeric"
    if _valid_stats(now):
        return list(map(_internal,now)), "terminal_hud"
    saved=st.get("ue_final_race") or {}
    _required(saved.get("turn")==77 and saved.get("key") and
              saved["key"]==st.get("key") and _valid_stats(saved.get("stats")), "no_final_race_stats")
    xs=saved["stats"]
    wins=st.get("wins")
    _required(isinstance(wins,list) and len(wins)==5 and
              all(type(n) is int and 0<=n<=15 for n in wins),"missing_meet_history")
    # Proxies calibrated on race-day versus settlement receipts, not guaranteed
    # final stats. No reading of rating frames, future events or generated factors.
    reward=20+(55 if min(wins)==15 else 30 if min(wins)>=12 else 20)
    friend=0
    if st.get("outings",0)>0 and any(str(c.get("card_id")) in ("10104","30188") for c in st.get("locked_deck",())):
        friend=35 if st["outings"]>=5 else 25
    caps=st.get("stat_caps")
    if not _valid_stats(caps):caps=[2000]*5
    return [min(_internal(max(c,x)),_internal(x)+reward+(friend if i in (0,4) else 0))
            for i,(x,c) in enumerate(zip(xs,caps))], "race_day_projection"


def _axis_tags(entry):
    return {x.strip() for x in re.split('[,，]',str(entry.get('limit_raw') or '')) if x.strip() not in ('通用','')}


def _rate(entry, apts):
    raw=entry.get("evaluation_score")
    _required(type(raw) is int and raw>=0,"missing_skill_rating")
    axes=_axis_tags(entry)
    factor=1.
    for ax in sorted(axes):
        g=apts.get(_AXES.get(ax))
        factor*=1.1 if g in _HIGH else .9 if g in ('B','C') else .8 if g in ('D','E','F') else .7 if g=='G' else 1.
    return int(raw*factor+.5)


def _family(row):
    _required(row.get('group_id'),"missing_family")
    return str(row['group_id'])


def _aliases(row):
    return {str(v) for v in (row.get("skill_id"),row.get("db_id"),row.get("name_zh_cn"),
                             "cn-db:"+str(row["db_id"]) if row.get("db_id") else None) if v}


def index_master(master):
    rows={}
    for row in master["skills"]:
        for k in _aliases(row):
            if k in rows and (rows[k] is None or row["skill_id"]!=rows[k]["skill_id"]):
                if k.startswith("cn:") or k.startswith("cn-db:"):
                    rows[k]=None
                continue
            rows[k]=row
    return rows


def _get(db,key):
    row=db.get(key)
    _required(row and row.get("skill_id"),"unresolved_skill")
    return row


def _merge(db, purchase_ids):
    result={}
    for key in purchase_ids:
        v=_get(db,key)
        g=_family(v)
        if g in result:
            prior=result[g];rel=v.get('relations') or {}
            _required(_aliases(prior).intersection([*rel.get('supersedes',[]),*rel.get('lower',[])]),
                      "unknown_upgrade_chain")
        result[g]=v
    return result


def _evolution_map(plan, active, evo, db, st):
    opts=plan.get("evolution_policy") or {}
    if opts.get("enabled") is False or opts.get("default_branch") in ("skip","none","no_evolve"):
        return {},0,[]
    cid=str(plan.get("uma_id") or "")
    by_card=(opts.get("by_card") or {}).get(cid) or {}
    overrides=opts.get("overrides") or {}
    evolved={};rules=[];scenario=0
    for e in evo["entries"]+evo.get("scenario_entries",[]):
        is_scene=e.get("scenario_id")=="uaf"
        if not is_scene and str(e.get("card_id"))!=cid:continue
        slot=db.get(e.get("from_cn_key")) or db.get(str(e.get("from_skill_id")))
        if not slot or _family(slot) not in active or slot['skill_id']!=active[_family(slot)]['skill_id']:continue
        base=str(e.get("from_skill_id"))
        mode=by_card.get(base,overrides.get(base,overrides.get(e.get("from_name"),"original")))
        if str(mode) in ("skip","none","no_evolve"):continue
        if str(mode) not in ("original","default","auto",str(e.get("skill_id")),e.get("name")):continue
        rules.extend(c.get('description','') for c in e.get("conditions",()))
        if is_scene:
            # Treat the previously observed common offset as an estimate only.
            if min(st.get('wins') or [0])>=12 and slot['skill_id']=='cn:全神贯注':
                scenario=188
        else:
            up=db.get(e.get("cn_key")) or db.get(str(e.get("skill_id")))
            if up and up.get("rarity")=="evolved" and type(up.get("evaluation_score")) is int:
                evolved[_family(slot)]=up
    return evolved,scenario,rules


def _attributes(row):
    return _axis_tags(row)|{str(row.get("type")),str(row.get("icon_color"))}


def _requirements(descriptions):
    limits={}
    for desc in descriptions:
        if not desc:continue
        need=re.search(r'至少\s*([0-9]+)\s*个',desc)
        if not need:continue
        tags=[k for k in _AXES if k in desc]
        if not tags:
            tags=[val for word,val in (("回复","recovery"),("恢复","recovery"),
                   ("加速","acceleration"),("提升速度","speed"),("速度提升","speed"),("绿色","green"))
                  if word in desc]
        for tag in tags:limits[tag]=max(limits.get(tag,0),int(need[1]))
    return limits


def _constraints_safe(before,after,req):
    def count(group):
        return Counter(tok for row in group.values() for tok in _attributes(row))
    c0,c1=count(before),count(after)
    return all(c1[k]>=min(c0[k],limit) for k,limit in req.items())


def _session_batches(root, batch, device, *, ready):
    """Reconstruct the persisted journal. Never discover sibling batches by glob."""
    def read_bound(path):
        _required(path.resolve()==path and path.is_file(),"unbound_session_path")
        return _read(path)

    active=batch.parent
    state=read_bound(root/'session/terminal_skills.json')
    _required(active.parent==root and re.fullmatch(r's(?:[2-9]|[1-9][0-9])?',active.name)
              and state.get("status")==("ready" if ready else "pending")
              and state.get("run_session_id")==root.name and state.get("device")==device
              and state.get("turn_index")==77 and state.get("report_path")==str(active/"report.json")
              and state.get("worker_report_path")==str(batch/"worker_report.json"),"session_binding")

    def journal(stage, finished):
        path=stage/'report.json'
        data=read_bound(path)
        _required(data.get("schema_version")=="maauma.terminal-skills.v1" and data.get("scenario")=="uaf"
                  and data.get("run_session_id")==root.name and data.get("device")==device
                  and data.get("turn_index")==77 and data.get("report_path")==str(path)
                  and data.get("ready_to_finish") is finished,"journal_binding")
        return data

    report=journal(active,ready)
    paths=report["batches"]
    n=int(batch.name[6:])
    _required(isinstance(paths,list) and len(paths)==n-1+int(ready) and batch.name==f"batch_{n:03d}"
              and (not ready or report.get("final_worker_report_path")==paths[-1]),"journal_sequence")
    retries=report.get("readonly_prepare_recoveries",[])
    _required(isinstance(retries,list) and len(retries)<n and paths,"journal_sequence")
    stage=root/'s' if Path(paths[0]).parent.parent==root/'s' else root/'skills'
    batches=[]
    for index, retry in enumerate(retries):
        prior=journal(stage,False)
        stop=len(prior["batches"])
        _required(len(batches)<stop<n and prior["batches"]==paths[:stop]
                  and prior.get("readonly_prepare_recoveries",[])==retries[:index]
                  and retry.get("prior_report")==str(stage/'report.json')
                  and retry.get("prior_worker")==paths[stop-1] and retry.get("purchase_replayed") is False,
                  "interrupted_session_mismatch")
        for i in range(len(batches)+1,stop+1):
            batches.append((stage/f'batch_{i:03d}',i==stop))
        stage=root/f's{stop+1}'
    _required(stage==active,"journal_sequence")
    for i in range(len(batches)+1,len(paths)+1):
        batches.append((active/f'batch_{i:03d}',False))
    _required(paths==[str(p/'worker_report.json') for p,_ in batches],"journal_sequence")
    return batches


def _readonly_interruption(path, worker, identity):
    # D1 owns the 'scripts' package in the isolated worker. Load our existing
    # read-only admission check by trusted source path, never from run data.
    import importlib.util
    source=Path(__file__).resolve().parents[2]/"scripts/larc_d1_skill_worker.py"
    spec=importlib.util.spec_from_file_location("_ue_terminal_worker",source)
    module=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    output=path.parent
    capture=output/"capture"
    prepare=output/"transaction/prepare"
    _required(capture.resolve()==capture and prepare.resolve()==prepare and prepare.is_dir()
              and (prepare/'skill_prepare.report.json').resolve()==prepare/'skill_prepare.report.json'
              and all(p.resolve()==p for p in capture.glob('*-receipt.json'))
              and identity and worker.get("finish_identity")==identity
              and not any(worker.get(k) for k in ("selection_result","selected_skills","selected_action_ids",
                  "return_proof_path","purchase_executed","confirmation_opened","child_plan_path"))
              and module.readonly_prepare_failure_state(path,run_root=output.parent.parent,
                  endpoint=worker["endpoint"],turn_id=worker["turn_id"])==worker,"unverified_interruption")
    return worker["before"]["current_skill_points"]


def _history(root, folder, progress, context, current, *, ready=False):
    """Only earlier, successful purchases made by this same terminal session."""
    batch=folder.parent.parent
    _required(root.name=="learn" and batch.parent.parent==root and
              folder.name=="race_preference" and folder.parent.name=="transaction","bad_stage_path")
    match=re.fullmatch('batch_([0-9]{3,})',batch.name)
    _required(match and context.get('turn_id')==f'{root.name}_turn77_terminal_{batch.name}',"batch_binding")
    n=int(match[1]);_required(1<n<=99,"first_batch")
    recovered=batch.parent!=root/'skills'
    if recovered:
        _required(folder.resolve()==folder,"bad_stage_path")
        batches=_session_batches(root,batch,progress['device'],ready=ready)
    else:
        batches=[(root/'skills'/f'batch_{i:03d}',False) for i in range(1,n)]
    previous=[];balance=None;already=[]
    for prior,interrupted in batches:
        path=prior/'worker_report.json'
        _required(path.resolve().is_relative_to(root) and path.is_file(),"missing_prior_receipt")
        if recovered:_required(path.resolve()==path,"receipt_binding")
        r=_read(path)
        _required(r.get("run_session_id")==root.name and Path(r['run_root']).resolve()==root
                  and Path(r['output_dir']).resolve()==prior and r.get("turn_index")==77
                  and r.get("turn_id")==f'{root.name}_turn77_terminal_{prior.name}'
                  and r.get('endpoint')==progress['device'],"receipt_binding")
        if interrupted:
            cash=_readonly_interruption(path,r,context.get('finish_identity'))
            _required(balance is None or cash==balance,"wallet_changed")
            balance=cash
            continue
        if recovered:
            _required(r.get("ok") is True and r.get("stage")=="complete","ambiguous_earlier_batch")
        if r.get("ok") is not True:
            # An unconfirmed reset never counts as spending or a first purchase.
            if r.get('input_may_have_occurred') is False and r.get('stage')=='loading':continue
            _required(r.get("purchase_executed")is False and r.get('confirmation_opened') is False and
                      r.get('returned_after_unconfirmed_selection')is True and
                      r['after_return_points']==r['before']['current_skill_points'] and
                      (balance is None or r['after_return_points']==balance),"ambiguous_earlier_batch")
            continue
        _required(r.get("finish_identity")==context.get('finish_identity') and
                  r.get('reason')=='race_skill_learning_verified',"prior_identity_or_stage")
        receipt=Path(r['return_proof_path']).resolve()
        _required(receipt.is_relative_to(prior) and receipt.is_file() and
                  hashlib.sha256(receipt.read_bytes()).hexdigest()==r.get("return_proof_sha256"),"prior_proof")
        rows=r["selected_skills"]
        cash=r['before']['current_skill_points']
        _required(rows and (balance is None or balance==cash) and
                  cash-sum(s['display_cost'] for s in rows)==r['remaining_skill_points']==r['after']['current_skill_points'],
                  "receipt_balance")
        if not previous:
            # The first scan can contain mid-career purchases. Never infer them
            # from missing rows on the second scan.
            inv=prior/'transaction/race_preference/skill_inventory.packet.json'
            if inv.is_file() and inv.resolve().is_relative_to(prior):
                first=_read(inv)
                _required(first['capture_binding']['turn_id']==r['turn_id']
                          and first['current_skill_points']==cash,'prior_inventory_mismatch')
                already=list(first.get('owned_skill_ids') or [])
        balance=r['remaining_skill_points']
        previous.extend(x['skill_id'] for x in rows)
    if recovered:_required(balance==current,"wallet_changed")
    _required(previous,"first_purchase")
    _required(balance==current and len(previous)==len(set(previous)),"wallet_changed")
    return previous,already


def _white_goals(plan):
    """Exact target names, plus their ordinary white-factor forms."""
    factor=(plan.get("factor_plan") or {}).get("factor_profile") or {}
    rows=[x for x in factor.get("weights",()) if x.get("weight",0)>0]
    req=(factor.get('requirements') or {}).get('white') or {}
    rows.extend(x for group in req.get('groups',()) for x in group if isinstance(x,dict))
    if isinstance(factor.get('designated_factor'),str):
        rows.append(dict(key=factor['designated_factor']))
    return {x['key'][6:].strip() for x in rows if str(x.get('key','')).startswith('white:')}


def _white_needed(z,prior,goals):
    name=z['name_zh_cn']
    if name in goals:return True
    stem=name.rstrip('○◎〇')
    if stem not in goals:return False
    return not prior or prior['name_zh_cn'].rstrip('○◎〇')!=stem


def _constraints(plan,diag,context,pref):
    _required(plan.get("mode")=="parent" and plan.get("finish")=="list" and
              plan.get("uaf_parent_ue_finish") is True and plan.get("spend_down") is True,
              "disabled")
    _required(context.get("terminal_build")is True and context.get("larc_skill_purpose")=="arc_target"
              and diag.get('terminal_build')is True and diag.get('list_only')is True
              and diag.get("spend_down")is True and diag.get("mode")=="tiered_ladder","not_parent_fill")
    _required(not diag.get('groundwork_bundles') and not diag.get('exclusive_recovery_combos'),"linked_requirements")
    avoid=set(context.get('excluded_skill_ids')or())|set(plan.get('skill_list',{}).get('avoid')or())
    locks=set()
    for r in pref.get("rules",[]):
        sel=r.get("selector")or{}
        if sel.get("kind")!="skill_id":continue
        if r.get('mode')=='avoid':avoid.add(sel['value'])
        if r.get('mode')=='must_buy_if_safe':locks.add(sel['value'])
    for t in plan['skill_list'].get('tiers',[])[:2]:locks.update(t.get('skills',[]))
    for t in diag.get('ladder_resolution',{}).get('tiers',[])[:2]:
        for item in t.get("resolution",[]):locks.update(item.get('matches',[]))
    for item in diag.get('dynamic_promotions',[]):locks.add(item.get('skill_id'))
    for item in diag.get('skills',[]):
        if item.get('tier') in ('T0','T1'):locks.add(item.get('skill_id'))
    return locks,avoid


def _ranked_sets(mutable, choices, prices, increment, fit, limit, available, count, initial):
    """One member per family. Among purchases crossing the line prefer fewer edits."""
    pool=defaultdict(list)
    for key in sorted(choices):
        pool[choices[key]].append(key)
    dp={(0,0,0):(0,0,())}
    for labels in pool.values():
        prior=list(dp.items())
        for (spent,n,kept),(value,alignment,ids) in prior:
            if n>=count:continue
            for key in labels:
                cost=spent+prices[key]
                if cost>available:continue
                state=(cost,n+1,kept+int(key in mutable))
                alt=(value+increment[key],alignment+fit[key],ids+(key,))
                if state not in dp or dp[state][:2]<alt[:2]:dp[state]=alt
    need=limit-initial
    base=sum(increment[k] for k in mutable)
    for (spent,n,kept),(points,alignment,ids) in dp.items():
        diff=points-base
        if diff<need or available-spent>=60:continue
        drops=len(mutable)-kept
        yield (drops,-diff,abs(len(mutable)-n),spent,-alignment,ids),ids,diff


def optimize(plan,st,context,diagnostic,profile,report,prior,db,evo):
    """Return a suggestion that the existing D1 planner must reproduce exactly."""
    locked,ban=_constraints(plan,diagnostic,context,profile)
    inv=report['inventory_packet'];original=report['batch_plan']
    _required(report['verdict'].get('planner_verdict')=='PLANNER_READY' and
              not report.get('batch_plan_omitted_action_ids') and
              original.get('currency_scope')=='skill_points_only',"plan_not_ready")
    chosen=set(original['selected_action_ids'])
    cap=min(20,diagnostic['max_batch_size'],context['policy']['max_purchase_count'],profile['max_batch_size'])
    _required(0<len(chosen)<cap and len(chosen)==len(original['selected_action_ids']),"incomplete_batch")
    reserve=max(0,profile.get('reserve_skill_pt',0),diagnostic.get('reserve_skill_pt',0))
    budget=inv['current_skill_points']-reserve
    _required(0<=original['expected_remaining_skill_points']-reserve<60 and
              original['initial_skill_points']==inv['current_skill_points'],"not_last_batch")
    active=set(diagnostic["eligible_skill_ids"])&set(inv['allowed_action_ids'])
    active&=set(diagnostic.get('listed_skill_ids',()))|set(diagnostic.get('spend_down_skill_ids',()))
    slots={v['skill_id']:v for v in inv['candidates']}
    _required(chosen<=active and not chosen&ban and chosen<=slots.keys(),"original_not_eligible")
    prices={k:v['display_cost']for k,v in slots.items() if v.get("cost_basis")=="observed_final"
            and type(v.get('display_cost')) is int and v['display_cost']>0 and v.get('evidence')}
    _required(chosen<=prices.keys() and sum(prices[k]for k in chosen)==original['spent_skill_points']
              and inv['current_skill_points']==original['spent_skill_points']+original['expected_remaining_skill_points'],
              "original_cost")
    previous=_merge(db,prior)
    order=original['selected_action_ids']
    _required(len(set(_family(_get(db,k))for k in chosen))==len(chosen),"compound_cart")
    before=_merge(db,[*prior,*order])
    apts=st.get('ue_finish_aptitudes')or{}
    _required(apts,"missing_aptitudes")
    panel,source=project_panel(st,context)
    changed,offset,requirements=_evolution_map(plan,before,evo,db,st)
    def value(row):
        if not row:return 0
        return _rate(changed.get(_family(row),row),apts)
    skill_total=sum(value(v)for v in before.values())
    # Estimate level 5; never label this allowance, or the 188, as observed.
    intrinsic=5*170
    est=sum(map(stat_rating,panel))+intrinsic+offset+skill_total
    info=dict(version=VERSION,goal=GOAL,buffer=CUSHION,estimate=est,stats_source=source,
              stats_points=sum(map(stat_rating,panel)),estimated_unique=intrinsic,scenario_estimate=offset,
              projected_evolutions=sorted(v.get('name_zh_cn','')for v in changed.values()),
              raw_points=inv['current_skill_points'],reserve=reserve,before=order,after=order,
              delta=0,projected=est,applied=False)
    if est>=GOAL:
        return dict(info,reason="already_projected_ue")
    listed=set(diagnostic['listed_skill_ids'])
    guard=_requirements(requirements)
    white_goals=_white_goals(plan)
    protected=set(locked)
    for v in diagnostic.get('prerequisites_by_target',{}).values():protected.update(v)
    for key in chosen:
        z=db[key];g=_family(z)
        if (z.get('rarity')!='normal' or z.get('skill_kind')!='purchasable' or
                _white_needed(z,previous.get(g),white_goals) or g in changed or _aliases(z)&locked or
                (key in listed and not (g in previous and z['name_zh_cn'].endswith("◎"))) or
                (g not in previous and guard.keys()&_attributes(z))):
            protected.add(key)
    fixed=chosen&protected
    mutable=chosen-fixed
    if not mutable:return dict(info,reason="protected_cart")
    fixed_groups={_family(db[k])for k in fixed}
    free=budget-sum(prices[k] for k in fixed)
    base_inc={}
    candidates={}
    for k in sorted(active):
        z=db.get(k)
        if not z or not z.get('group_id') or k not in prices:continue
        family=_family(z)
        if family in fixed_groups:continue
        if k not in mutable:
            if (k not in diagnostic["spend_down_skill_ids"] or k in prior or
                 k in inv['owned_skill_ids'] or _aliases(z)&ban or
                 z.get('rarity')!='normal' or z.get('skill_kind')!='purchasable' or
                 z.get('relations',{}).get('lower') or family in previous or
                 slots[k].get('risk_flags') or slots[k].get('recognition_confidence',0)<.90 or
                 not isinstance(z.get('evaluation_score'),int) or not z.get('limit_raw') or
                 not all(apts.get(_AXES.get(a))in _HIGH for a in _axis_tags(z))):
                continue
        candidates[k]=family
        base_inc[k]=value(z)-value(previous.get(family))
    _required(mutable<=candidates.keys(),"unknown_original_row")
    # Do not consume time on a search which cannot possibly close this gap.
    ceiling=sum(sorted([max(0,base_inc[k])for k in candidates],reverse=True)[:cap-len(fixed)])
    if est+ceiling-sum(base_inc[k]for k in mutable)<GOAL+CUSHION:
        return dict(info,reason="outside_window")
    # In equal-scoring substitutions, favour the distances and styles the
    # user's top two tiers actually request, rather than catalog iteration order.
    axes=Counter(a for tier in plan["skill_list"].get("tiers",[])[:2] for key in tier.get("skills",[])
                 if db.get(key) for a in _axis_tags(db[key]))
    fit={k:sum(axes[a] for a in _axis_tags(db[k])) for k in candidates}
    frontier=_ranked_sets(mutable,candidates,prices,base_inc,fit,GOAL+CUSHION,free,cap-len(fixed),est)
    best_score=None;best=None
    for score,ids,delta in frontier:
        if best_score is not None and score>=best_score:continue
        picks=fixed|set(ids)
        if not _constraints_safe(before,_merge(db,[*prior,*sorted(picks)]),guard):continue
        # Also require the swap to work without any marginal aptitude bonus.
        raw_gap=sum(db[k]["evaluation_score"]-(previous.get(candidates[k]) or {}).get("evaluation_score",0)
                    for k in ids)-sum(db[k]["evaluation_score"]-(previous.get(candidates[k]) or {}).get("evaluation_score",0)
                    for k in mutable)
        if est+raw_gap<GOAL:continue
        remain=inv['current_skill_points']-sum(prices[k]for k in picks)
        best_score=score
        best=dict(info,reason="crossing_candidate",protected=sorted(fixed),projected=est+delta,
                  delta=delta,unadjusted_delta=raw_gap,remaining=remain,after=sorted(picks),
                  remove=sorted(chosen-picks),add=sorted(picks-chosen))
    return best or dict(info,reason="no_safe_crossing")


def narrowed(profile, eligible, picks):
    """Only remove candidates from the current preference. Never re-enable an avoided row."""
    new=copy.deepcopy(profile)
    omitted=set(eligible)-set(picks)
    keep=[r for r in new["rules"] if (r.get("selector")or{}).get('kind')!='skill_id'
          or r["selector"].get("value") not in omitted]
    keep.extend(dict(selector=dict(kind='skill_id',value=i),mode='avoid',priority=100,weight=0)
                for i in sorted(omitted))
    new["rules"]=keep
    return new


def _emit(p,value):
    p.parent.mkdir(parents=True,exist_ok=True)
    p.write_text(json.dumps(value,ensure_ascii=False,indent=2,allow_nan=False)+"\n",encoding="utf-8")


def merged_above_goal(root,plan,context,report):
    """Only skip the separate UE pass if the merged choice already clears it."""
    st=_read(root.parent/'state.json')
    local=Path(__file__).resolve().parents[2]
    folder=local/'data/skills/cn_uaf_end'
    if (Path(context['planner_catalog']).resolve()!=folder/'cn_skill_planner_catalog.json'
            or not st.get('ue_finish_aptitudes') or (plan.get('mid_skill_learning') or {}).get('enabled')
            or not st.get('skills_started') or st.get('skills_done') or st.get('turn')!=77
            or st.get('strategy_id')!=plan.get('strategy_id')):
        return False
    db=index_master(_read(folder/'cn_skill_master.json'))
    order=report['batch_plan']['selected_action_ids']
    active=_merge(db,order)
    if len(active)!=len(order):return False
    panel,_=project_panel(st,context)
    evo=_read(local/'data/cn_uaf_end/evolution.json')
    changed,offset,_=_evolution_map(plan,active,evo,db,st)
    total=sum(_rate(changed.get(group,row),st['ue_finish_aptitudes']) for group,row in active.items())
    return sum(map(stat_rating,panel))+5*170+offset+total>=GOAL+CUSHION


def recommend(api,root,plan,prepared,output,context,preference_path,diag,report,check_target):
    """Use the host dry-run, including its exclusions, before submitting any cart."""
    root=Path(root).resolve()
    output=Path(output).resolve()
    if not output.is_relative_to(root):return report
    log=output/"parent_ue.json"
    detail={}
    try:
        progress=_read(root/'progress.json')
        state=_read(root.parent/'state.json')
        _required(progress.get('scenario_id')=='uaf' and progress.get("next_turn")==77
                  and state.get('scenario')=='uaf' and state.get('turn')==77
                  and state.get('strategy_id') and state.get('strategy_id')==plan.get('strategy_id')
                  and state.get('skills_started') is True and not state.get('skills_done')
                  and context.get('finish_identity',{}).get('name')==plan.get('name'),"run_binding")
        local=Path(__file__).resolve().parents[2]
        profile=_read(preference_path)
        base=report["batch_plan"]
        _required(api.validate(base,report['inventory_packet'])[0],"base_cart_unverified")
        check_target(base['selected_action_ids'],diag,remaining_skill_points=base['expected_remaining_skill_points'])
        prior,already=_history(root,output,progress,context,report["inventory_packet"]["current_skill_points"])
        # Loaded by file inside D1. Resolve only the same trusted Pacer bundle
        # that provided the planner for this purchase.
        skills=local/'data/skills'
        uaf=skills/'cn_uaf_end'
        current=(uaf/'cn_skill_planner_catalog.json')
        catalog=uaf if current.is_file() and Path(context['planner_catalog']).resolve()==current else skills/'cn_larc_end'
        db=index_master(_read(catalog/'cn_skill_master.json'))
        evo=_read(local/'data/cn_uaf_end/evolution.json')
        earlier={}
        for k in already:
            row=_get(db,k)
            if row.get('rarity')=='unique' or row.get('skill_kind')=='native_unique':continue
            old=earlier.get(_family(row))
            if not old or _rate(row,{})>_rate(db[old],{}):earlier[_family(row)]=k
        if already:prior=[*earlier.values(),*prior]
        if (plan.get('mid_skill_learning') or {}).get('enabled') and not earlier:
            raise ValueError('unknown_mid_skill_inventory')
        detail=optimize(plan,state,context,diag,profile,report,prior,db,evo)
        if detail['reason']!="crossing_candidate":
            _emit(log,detail)
            return report
        scratch=output/"ue_replan"
        picks=detail["after"]
        alt=narrowed(profile,diag["eligible_skill_ids"],picks)
        _emit(scratch/"preference.json",alt)
        again=api.replan(source_report_path=Path(prepared["planner_report_path"]),
                  planner_catalog=Path(context["planner_catalog"]),output_dir=scratch,
                  build_context=context,preference_profile=api.load_preference(scratch/"preference.json"))
        batch=again['batch_plan'];inv=again['inventory_packet']
        ids=batch['selected_action_ids']
        _required(again['verdict'].get('planner_verdict')=='PLANNER_READY'
                  and not again.get('batch_plan_omitted_action_ids')
                  and again['source_report_sha256']==report['source_report_sha256']
                  and inv['capture_binding']==report['inventory_packet']['capture_binding']
                  and api.validate(batch,inv)[0] and sorted(ids)==picks
                  and batch['expected_remaining_skill_points']==detail['remaining']
                  and batch['initial_skill_points']==detail['raw_points'],"replan_mismatch")
        check_target(ids,diag,remaining_skill_points=detail['remaining'])
        # Replace only the pre-publish dry report after validating it. A failed
        # replan leaves the original plan and on-disk report in agreement.
        filename=Path("planner/fresh_skill_dry_run.report.json")
        _required(_read(scratch/filename)==again,"replan_file_mismatch")
        _emit(log,dict(detail,reason='crossed_estimate',applied=True))
        (scratch/filename).replace(output/filename)
        return again
    except Exception as exc:
        # No execution, capture, retry or purchase logic lives here.
        reason=str(exc) if isinstance(exc,ValueError) and re.fullmatch(r'[a-z_]{2,64}',str(exc)) else type(exc).__name__
        try:_emit(log,dict(detail,version=VERSION,reason=reason,applied=False))
        except OSError:pass
        return report
