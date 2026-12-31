"""Shared support activation, pure and loadable inside the isolated D1 worker.

No ranking model, skill-page opening, account lookup or training gain injection.
"""
from copy import deepcopy
from decimal import Decimal
import math
import re

DEFAULTS={"max_cost":180,"min_discount":10.,"spend_fraction":.6,"pt_change_trigger":80,"min_check_gap":2,"uncertain_recheck_multiplier":2}
LEGACY_MODE="legacy_speed_startup"
GENERAL_MODE="allowlist_v1"
# Existing D1 preference contract: max_batch_size must be 1..48.
GENERAL_BATCH_LIMIT=48
# Do not rewrite old saved plans to include these optional fields.
MID_LIMITS={"max_skills":GENERAL_BATCH_LIMIT, "reserve_pt":0}
_OPTIONAL_TRIGGER_KEYS=("full_discount_trigger","support_unique_trigger")
MID_DEFAULTS={"mode":LEGACY_MODE,"enabled":False,"interval_enabled":False,"interval_turns":6,
    "dates":[],"min_discount":10.,"max_cost":180,"spend_percent":60.}


def _triggers_module():
    import importlib.util
    from pathlib import Path
    try:
        from core.auto_trainer import mid_skill_triggers
        return mid_skill_triggers
    except ImportError:
        path=Path(__file__).with_name("mid_skill_triggers.py")
        spec=importlib.util.spec_from_file_location("_mid_skill_triggers",path)
        mod=importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod


def validate_mid_limits(value):
    for key in MID_LIMITS:
        if key not in value:
            continue
        number = value[key]
        if type(number) is not int or number < 0 or (key == "max_skills" and number > GENERAL_BATCH_LIMIT):
            raise ValueError("mid_skill_learning_integer_invalid:" + key)


def normalize_mid_skill_learning(value=None, *, legacy_enabled=False):
    """Explicit per-slot settings; absent legacy intent is decided by caller."""
    result=deepcopy(MID_DEFAULTS)
    if value is None:
        result["enabled"]=legacy_enabled is True
        result["interval_enabled"]=result["enabled"]
        return result
    if not isinstance(value,dict) or set(value)-set(result)-{"before_race",*_OPTIONAL_TRIGGER_KEYS}-MID_LIMITS.keys():
        raise ValueError("mid_skill_learning_options_invalid")
    validate_mid_limits(value)
    result.update(deepcopy(value))
    # A dated list never opts into a second, periodic check. Older active
    # interval-only plans had no explicit checkbox in their saved settings.
    if ("interval_enabled" not in value and "interval_turns" in value
            and result["enabled"] is True and not result["dates"]
            and not (isinstance(value.get("before_race"),dict) and value["before_race"].get("enabled"))):
        result["interval_enabled"]=True
    if type(result["mode"]) is not str or result["mode"] not in {LEGACY_MODE,GENERAL_MODE}:raise ValueError("mid_skill_learning_mode_invalid")
    for key in ("enabled","interval_enabled"):
        if type(result[key]) is not bool:raise ValueError("mid_skill_learning_boolean_required:"+key)
    for key,minimum in (("interval_turns",1),("max_cost",0)):
        if type(result[key]) is not int or result[key]<minimum:
            raise ValueError("mid_skill_learning_integer_invalid:"+key)
    for key in ("min_discount","spend_percent"):
        number=result[key]
        if type(number) not in {int,float} or not math.isfinite(number) or not 0<=number<=100:
            raise ValueError("mid_skill_learning_percent_invalid:"+key)
    triggers=None
    if "full_discount_trigger" in value:
        triggers=_triggers_module()
        norm_fd=triggers.normalize_full_discount_trigger(value.get("full_discount_trigger"))
        if norm_fd is None:
            result.pop("full_discount_trigger",None)
        else:
            result["full_discount_trigger"]=norm_fd
    if "support_unique_trigger" in value:
        triggers=triggers or _triggers_module()
        norm_su=triggers.normalize_support_unique_trigger(value.get("support_unique_trigger"))
        if norm_su is None:
            result.pop("support_unique_trigger",None)
        else:
            result["support_unique_trigger"]=norm_su
    from core.auto_trainer.skill_schedule import normalize_nodes
    return normalize_nodes(result)


def new_mid_skill_learning(value):
    """Adopt general allowlist semantics for new runs unless caller explicitly chose a mode."""
    result=normalize_mid_skill_learning(value)
    if not (isinstance(value,dict) and value.get("mode") in {LEGACY_MODE,GENERAL_MODE}):
        result["mode"]=GENERAL_MODE
    return result


def learning_mode(timing):
    return normalize_mid_skill_learning(getattr(timing,"mid_skill_learning",None))["mode"]


def learning_completion(target,held):
    if target.get("mode")==GENERAL_MODE:
        return {"completed":False,"safe_remaining":None}
    required=target.get("required",5)
    return {"completed":held["confirmed_count"]>=required,
        "safe_remaining":max(0,required-held["possible_count"])}


def waiting_status(ledger,target,*,run_id,turn,points,timing,period=None):
    mode=learning_mode(timing)
    result={"mode":mode,"status":"waiting","reason":"waiting_trigger","message":"等待中途技能检查时间"}
    if not target.get("enabled"):
        reason=target.get("reason","mid_skill_learning_disabled")
        return {**result,"status":"skipped" if reason=="early_skill_allowlist_empty" else "disabled",
            "reason":reason,"message":"中途学习已启用，请先选择允许学习的技能" if reason=="early_skill_allowlist_empty" else "中途技能学习已关闭"}
    if ledger.get("status")=="pending_purchase":
        return {**result,"status":"pending","reason":"pending_purchase","message":"正在收尾已确认的技能学习"}
    if ledger.get("completed") is True and mode!=GENERAL_MODE:
        return {**result,"status":"complete","reason":"legacy_speed_target_complete","message":"旧版高峰启动目标已完成：已持有足够速度技能"}
    if type(points) is not int:
        return {**result,"reason":"skill_pt_unknown","message":"等待识别当前技能Pt"}
    if points<timing.min_pt:
        return {**result,"reason":"below_min_pt","message":f"技能Pt不足{timing.min_pt}，等待下一回合"}
    settings=normalize_mid_skill_learning(getattr(timing,"mid_skill_learning",None))
    last=ledger.get("last_checked_turn")
    if settings["interval_enabled"] and type(last) is int:
        result.update(reason="interval_wait",next_check_turn=last+settings["interval_turns"],
            message=f"等待第{last+settings['interval_turns']}回合检查中途技能")
    elif not settings["interval_enabled"] and settings.get("before_race",{}).get("enabled"):
        result.update(reason="race_wait",message="等待指定日期或重要比赛前的学习机会")
    elif not settings["interval_enabled"] and not settings["dates"]:
        result.update(status="skipped",reason="no_triggers",message="尚未设置中途学习间隔或日期")
    elif not settings["interval_enabled"]:
        result.update(reason="date_wait",message="等待已设置的游戏日期检查中途技能")
    return result


def learning_status_snapshot(run_root):
    """Compact local status only; never capture or operate a device."""
    import json
    from pathlib import Path
    root=Path(run_root)
    try:
        ledger=json.loads((root/"session/larc_support_skill_startup.json").read_text(encoding="utf-8-sig"))
        if isinstance(ledger,dict) and ledger.get("run_session_id")==root.name and ledger.get("status")=="pending_purchase":
            return {"schema_version":"uma.mid_skill_learning_status.v1","run_session_id":root.name,
                "mode":ledger.get("target",{}).get("mode",LEGACY_MODE),"status":"pending",
                "reason":"pending_purchase","message":"等待已提交技能学习的确认回执","turn_index":None}
    except (OSError,ValueError,TypeError):pass
    try:
        data=json.loads((root/"session/mid_skill_learning_status.json").read_text(encoding="utf-8-sig"))
        if isinstance(data,dict) and data.get("run_session_id")==root.name:return data
    except (OSError,ValueError,TypeError):pass
    try:
        goal=json.loads((root/"goal.json").read_text(encoding="utf-8-sig"))
        timing=goal.get("skill_timing",{})
        settings=normalize_mid_skill_learning(timing.get("mid_skill_learning"))
        enabled=settings["enabled"] if timing.get("mid_skill_learning") is not None else bool(timing.get("early_skill_allowlist"))
        return {"schema_version":"uma.mid_skill_learning_status.v1","run_session_id":root.name,
            "mode":settings["mode"],"status":"waiting" if enabled else "disabled",
            "reason":"awaiting_main_menu" if enabled else "mid_skill_learning_disabled",
            "message":"等待主菜单检查中途技能" if enabled else "中途技能学习已关闭","turn_index":None}
    except (OSError,ValueError,TypeError):return None


def game_date(value):
    from core.auto_trainer import skill_schedule
    return skill_schedule.game_date(value)


def date_key(value):
    from core.auto_trainer import skill_schedule
    return skill_schedule.date_key(value)


def execution_options(timing,*,period=None,before_race=False):
    options=deepcopy(getattr(timing,"early_options",{}))
    configured=getattr(timing,"mid_skill_learning",None)
    if configured is not None:
        settings=normalize_mid_skill_learning(configured)
        from core.auto_trainer.skill_schedule import select_node
        entry = select_node(settings, period, before_race=before_race)
        for key in ("max_cost", "min_discount", *MID_LIMITS):
            if key in entry or key in settings:
                options[key] = entry.get(key, settings.get(key))
        options["spend_fraction"] = entry.get("spend_percent", settings["spend_percent"]) / 100
    return startup_options(options)

def startup_options(options):
    import math
    if not isinstance(options,dict) or set(options)-set(DEFAULTS)-MID_LIMITS.keys():raise ValueError("skill_timing.early_options_unknown")
    validate_mid_limits(options)
    settings={**DEFAULTS,**MID_LIMITS,**options}
    for key in ("max_cost","pt_change_trigger","min_check_gap","uncertain_recheck_multiplier"):
        value=settings[key]
        minimum=2 if key in {"min_check_gap","uncertain_recheck_multiplier"} else 0 if key=="max_cost" else 1
        if type(value) is not int or value<minimum:raise ValueError("skill_timing.early_options_invalid:"+key)
    for key,limit in (("min_discount",100),("spend_fraction",1)):
        value=settings[key]
        if type(value) not in {int,float} or not math.isfinite(value) or not 0<=value<=limit:raise ValueError("skill_timing.early_options_invalid:"+key)
    return settings


def startup_target(profile,run_id,timing):
    configured=getattr(timing,"mid_skill_learning",None)
    if configured is not None and not normalize_mid_skill_learning(configured)["enabled"]:
        return {"enabled":False,"reason":"mid_skill_learning_disabled"}
    if not getattr(timing,"early_skill_allowlist",[]):
        return {"enabled":False,"reason":"early_skill_allowlist_empty"}
    if configured is not None:
        mode=learning_mode(timing)
        return {"enabled":True,"required":len(timing.early_skill_allowlist) if mode==GENERAL_MODE else 5,"mode":mode,"basis":"explicit_mid_skill_learning"}
    explicit=getattr(timing,"early_required",{}).get("speed")
    if type(explicit) is int and explicit>0:
        return {"enabled":True,"required":explicit,"basis":"explicit_skill_timing.early_required.speed"}
    if not isinstance(profile,dict) or profile.get("schema_version")!="uma_run_support_profile.v1" or profile.get("run_session_id")!=run_id:
        return {"enabled":False,"reason":"run_support_profile_missing_or_mismatched"}
    for card in profile.get("cards",[]):
        rarity=card.get("rarity");kind=card.get("type") or card.get("card_type")
        if rarity not in {None,"SSR"} or kind not in {None,"wisdom","智力"}:continue
        if type(card.get("level")) is int and card["level"]<30:continue
        sid=str(card.get("card_id") or "")
        exact=re.search(r"(?:^|[:_/])30134$",sid) is not None
        title=card.get("title") or card.get("card_name") or card.get("name") or ""
        named=(card.get("character_id") in {"mejiro_ramonu","mejiro_ramone"} and rarity=="SSR" and kind in {"wisdom","智力"} and "燦爛" in title)
        if exact or named:return {"enabled":True,"required":5,"card_id":"30134","basis":"run_local_Ramonu_SSR_wisdom_unique"}
    return {"enabled":False,"reason":"no_matching_support_or_explicit_target"}

def speed_effect(row):
    if not isinstance(row,dict):return None
    if row.get("type")=="green":return False
    knowledge=row.get("knowledge")
    if not isinstance(knowledge,dict):knowledge={}
    all_effects=[]
    effects=knowledge.get("effects",row.get("effects"))
    if isinstance(effects,list):
        all_effects.extend(effects)
    branches=knowledge.get("activation_branches",row.get("activation_branches"))
    if isinstance(branches,list):
        for branch in branches:
            if isinstance(branch,dict) and isinstance(branch.get("effects"),list):
                all_effects.extend(branch["effects"])
    if all_effects:
        if any(
            isinstance(e,dict)
            and e.get("kind") in {"speed","instant_speed","current_speed","target_speed"}
            and not any(bad in str(e.get("type_raw","")) for bad in ("被动","减速","降低","目标速度降低"))
            and type(e.get("value")) in {int,float}
            and e["value"]>0
            for e in all_effects
        ):
            return True
        if any(not isinstance(e,dict) or e.get("kind") in {None,"unknown"} for e in all_effects):
            type_raw=str(knowledge.get("type_raw") or row.get("type_raw") or "")
            if "速度" in type_raw and not any(bad in type_raw for bad in ("被动","减速","降低","目标速度降低")):
                return True
            return None
        return False # acceleration/green/debuff/lateral-only are not speed
    if row.get("type")=="speed":return True
    type_raw=str(knowledge.get("type_raw") or row.get("type_raw") or "")
    if "速度" in type_raw and not any(bad in type_raw for bad in ("被动","减速","降低","目标速度降低")):
        return True
    if row.get("type") in {"acceleration","green","recovery","debuff"}:return False
    return None

def catalog_rows(catalog):
    return {r["skill_id"]:r for r in catalog.get("skills",[]) if isinstance(r,dict) and r.get("skill_id")}

def relations(row):
    r=row.get("relations",{})
    return set(r.get("lower",[]))|set(r.get("supersedes",[]))

def held_speed_skills(owned_ids,catalog,*,unknown_owned=0,native_known=False):
    rows=catalog_rows(catalog);owned=set(owned_ids);covered=set()
    for sid in owned:covered.update(relations(rows.get(sid,{})))
    active=owned-covered;confirmed=[];unknown=[]
    for sid in sorted(active):
        effect=speed_effect(rows.get(sid))
        if effect is True:confirmed.append(sid)
        elif effect is None:unknown.append(sid)
    # Missing a native observation must not be silently interpreted as zero.
    native_seen=native_known or any(rows.get(sid,{}).get("rarity")=="unique" and rows.get(sid,{}).get("base_cost")==0 for sid in owned)
    unresolved=max(0,unknown_owned)+len(unknown)+(0 if native_seen else 1)
    return {"confirmed_count":len(confirmed),"confirmed_skill_ids":confirmed,"owned_skill_ids":sorted(owned),
        "unknown_skill_ids":unknown,"unknown_count":unresolved,"native_observation_covered":bool(native_seen),
        "possible_count":len(confirmed)+unresolved,"basis":"observed_owned/verified_learning; no race-condition filter"}

def _norm_skill_name(text):
    if not isinstance(text, str):
        return ""
    return re.sub(r"[\s○◎◯×・·!！?？\.\-\*☆♪]+", "", text).casefold()


def owned_parser_observation(report,inventory,catalog,*,extra_owned=()):
    rows=catalog_rows(catalog);known=set(inventory.get("owned_skill_ids",[]))|set(extra_owned or ())
    owned_names={rows.get(sid,{}).get("name_zh_cn") for sid in known if rows.get(sid,{}).get("name_zh_cn")}
    owned_norm={_norm_skill_name(name) for name in owned_names if _norm_skill_name(name)}
    known_has_native=any(rows.get(sid,{}).get("rarity")=="unique" and rows.get(sid,{}).get("base_cost")==0 for sid in known)
    catalog_by_norm={}
    for sid,row in rows.items():
        n=_norm_skill_name(row.get("name_zh_cn"))
        if n:catalog_by_norm.setdefault(n,[]).append(sid)
    manifests=[report.get("parser_manifest",{})]
    for page in report.get("parsed_pages",[]):
        if isinstance(page,dict):manifests.append(page.get("manifest",page.get("parser_manifest",page)))
    unknown=set();native_covered=False;resolved_owned=set()
    for manifest in manifests:
        for row in manifest.get("skills",[]):
            if row.get("acquired") is not True:continue
            evidence=row.get("source_evidence",[])
            # First acquired row on first skill page covers the native slot;
            # this is coverage only, never a claim about its speed effect.
            is_native_slot=any(isinstance(e,dict) and e.get("page_index")==0 and e.get("row_index")==0 for e in evidence)
            if is_native_slot:native_covered=True
            if row.get("skill_id") in known or row.get("name") in owned_names:continue
            cand_texts=[row.get("name")]
            for e in evidence:
                if not isinstance(e,dict):continue
                for cand in (e.get("name_ocr_candidates") or ()):
                    if isinstance(cand,dict):cand_texts.append(cand.get("text"))
            cand_norms=[]
            for text in cand_texts:
                n=_norm_skill_name(text)
                if n and n not in cand_norms:cand_norms.append(n)
            if any(n in owned_norm for n in cand_norms):continue
            if is_native_slot and known_has_native:continue
            matched_sids=next((catalog_by_norm[n] for n in cand_norms if n in catalog_by_norm),None)
            if matched_sids:
                if all(speed_effect(rows.get(sid)) is False for sid in matched_sids):continue
                chosen_sid=None
                if len(matched_sids)==1:
                    chosen_sid=matched_sids[0]
                elif all(speed_effect(rows.get(sid)) is True for sid in matched_sids) and all(
                    any(other!=sid and (other in relations(rows.get(sid,{})) or sid in relations(rows.get(other,{}))) for other in matched_sids)
                    for sid in matched_sids
                ):
                    chosen_sid=min(matched_sids,key=lambda sid:(rows.get(sid,{}).get("base_cost") or 0,sid))
                if chosen_sid is not None:
                    resolved_owned.add(chosen_sid);known.add(chosen_sid)
                    cname=rows.get(chosen_sid,{}).get("name_zh_cn")
                    if cname:
                        owned_names.add(cname)
                        cnorm=_norm_skill_name(cname)
                        if cnorm:owned_norm.add(cnorm)
                    continue
            pos_key=tuple(sorted((e.get("page_index"),e.get("row_index")) for e in evidence if isinstance(e,dict)))
            key=cand_norms[0] if cand_norms else (row.get("row_fingerprint") or pos_key or str(evidence))
            unknown.add(key)
    return {"unknown_owned":len(unknown),"native_observation_covered":native_covered,"resolved_owned_ids":sorted(resolved_owned)}


def applicable(row,race):
    conditions=row.get("conditions")
    if not isinstance(conditions,dict):return False
    for key,field in (("distance","distance_type"),("style","style"),("ground_condition","ground_condition"),("season","season")):
        values=conditions.get(key)
        if values is not None and (not isinstance(values,list) or ("any" not in values and race.get(field) not in values)):return False
    multiple=conditions.get("distance_m_multiple_of")
    if multiple is not None and (type(multiple) is not int or multiple<=0 or type(race.get("distance_m")) is not int or race["distance_m"]%multiple):return False
    # Other unhandled constraints are not magically universal.
    if set(conditions)-{"distance","style","ground_condition","season","distance_m_multiple_of","phase_hint"}:return False
    return True

def resolve_allowlist(allowlist,catalog):
    """Exact existing U3/D1 catalog names or IDs; no custom aliases/fuzzy match."""
    rows=catalog_rows(catalog);allowed=set();diagnostics=[]
    for text in allowlist or []:
        if not isinstance(text,str):continue
        text=text.strip()
        if text in rows and pt_learnable(rows[text]):
            allowed.add(text);diagnostics.append({"entry":text,"skill_id":text,"status":"exact_id"});continue
        matches=[sid for sid,row in rows.items() if row.get("name_zh_cn")==text
            and pt_learnable(row)]
        if len(matches)==1:
            allowed.add(matches[0]);diagnostics.append({"entry":text,"skill_id":matches[0],"status":"exact_name"})
        else:diagnostics.append({"entry":text,"status":"ambiguous_name_use_id" if matches else "unknown_name_or_id"})
    return allowed,diagnostics


def pt_learnable(row):
    kind=row.get("knowledge",{}).get("skill_kind")
    return row.get("base_cost")!=0 and (kind is None or kind in {"purchasable","inherited_unique"})


def available_mid_pt(points, settings):
    """Both caps apply to this visit's opening balance. Round down once."""
    fraction = Decimal(str(settings["spend_fraction"]))
    return max(0, min(int(points * fraction), points - settings["reserve_pt"]))


def startup_preference(inventory,catalog,*,required,race_profile=None,extra_owned=(),unknown_owned=0,native_known=False,options=None,allowlist=None,mode=LEGACY_MODE,shared_avoid=None,trigger_plan=None):
    general=mode==GENERAL_MODE
    settings=startup_options(options or {});rows=catalog_rows(catalog)
    allowed,allowlist_status=resolve_allowlist(allowlist,catalog)
    owned=set(inventory.get("owned_skill_ids",[]))|set(extra_owned)
    if shared_avoid is not None:
        # The target may include an unowned lower step at the game's combined
        # price. A banned lower step blocks that purchase, not a later upgrade
        # of a skill that has already been learned.
        banned, _ = resolve_allowlist(shared_avoid, catalog)
        pending_bans = banned - owned
        allowed = {sid for sid in allowed if sid not in banned and not (relations(rows[sid]) & pending_bans)}
    held=held_speed_skills(owned,catalog,unknown_owned=unknown_owned,native_known=native_known)
    # Conservatively reserve possible already-owned speed skills. Unknown
    # does not imply completed, but must not cause five needless purchases.
    missing=len(allowed-owned) if general else max(0,required-held["possible_count"])
    points=inventory.get("current_skill_points",0)
    points=points if type(points) is int and points>=0 else 0
    budget=available_mid_pt(points, settings)
    count_limit=min(settings["max_skills"],GENERAL_BATCH_LIMIT if general else 5)
    selected=[];covered=set();spent=0;eligible=[]
    extra_diag={}
    if isinstance(trigger_plan, dict):
        triggers=_triggers_module()
        obs_candidates={}
        for item in inventory.get("candidates",[]):
            sid=item.get("skill_id")
            if not sid:continue
            row=rows.get(sid,{})
            cost=item.get("display_cost")
            disc=item.get("observed_discount_percent")
            if item.get("cost_basis")=="observed_final" and item.get("recognition_confidence",0)>=.8:
                obs_candidates[sid]={
                    "display_cost":cost if type(cost) is int else None,
                    "observed_discount_percent":float(disc) if type(disc) in {int,float} else None,
                    "name_zh_cn":row.get("name_zh_cn",""),
                }
        held_speed=triggers.held_category_skills(owned,catalog,"speed",unknown_owned=unknown_owned,native_known=native_known)
        held_rec=triggers.held_category_skills(owned,catalog,"recovery",unknown_owned=unknown_owned,native_known=native_known)
        held_by_cat={"speed":held_speed,"recovery":held_rec}
        extra_diag={
            "observed_candidates":obs_candidates,
            "held_by_category":held_by_cat,
            "hint_revision":trigger_plan.get("hint_revision"),
            "observed_hint_snapshot":deepcopy(trigger_plan.get("observed_hint_snapshot") or {}),
        }
        def _safe_candidate(item, sid, allowed_set, banned_pending, min_disc, max_cost):
            row=rows.get(sid,{})
            if sid not in allowed_set or sid in owned or not pt_learnable(row) or row.get("requires_manual_verification") is True:
                return None
            if relations(row)&banned_pending:
                return None
            if set(row.get("relations",{}).get("upper",[]))&owned:
                return None
            if set(row.get("relations",{}).get("exclusive",[]))&owned:
                return None
            cost=item.get("display_cost");disc=item.get("observed_discount_percent")
            flags=item.get("risk_flags",[])
            if type(cost) is not int or cost<=0 or cost>max_cost or item.get("cost_basis")!="observed_final" or item.get("recognition_confidence",0)<.8 or any(str(f).startswith("negative_") for f in flags):
                return None
            if type(disc) not in {int,float} or not math.isfinite(disc) or not 0<=disc<=100 or disc<min_disc:
                return None
            return {"skill_id":sid,"cost":cost,"discount":float(disc),"row":row}
        def _pick(cand, limit_count, limit_budget):
            nonlocal spent
            if len(selected)>=limit_count:return False
            sid=cand["skill_id"]
            if sid in selected or sid in covered or relations(cand["row"])&set(selected):return False
            if spent+cand["cost"]>limit_budget:return False
            selected.append(sid);spent+=cand["cost"]
            covered.update(relations(cand["row"]))
            covered.update(cand["row"].get("relations",{}).get("exclusive",[]))
            return True
        # 1) Support unique priority (30134 speedx5 / 30154 recoveryx3)
        su_cfg=trigger_plan.get("support_unique")
        if isinstance(su_cfg,dict) and su_cfg.get("enabled") is True:
            su_allow,_=resolve_allowlist(su_cfg.get("allowlist"),catalog)
            su_ban,_=resolve_allowlist(su_cfg.get("avoid"),catalog)
            su_pending_ban=su_ban-owned
            su_allow-=su_ban
            su_min_disc=float(su_cfg.get("min_discount",settings["min_discount"]))
            su_max_cost=min(settings["max_cost"],int(su_cfg.get("max_cost",settings["max_cost"])))
            su_count_cap=min(count_limit,int(su_cfg.get("max_skills",count_limit)))
            su_budget=min(budget,available_mid_pt(points,{"spend_fraction":su_cfg.get("spend_fraction",settings["spend_fraction"]),"reserve_pt":int(su_cfg.get("reserve_pt",settings["reserve_pt"]))}))
            su_picks=[]
            for rule in su_cfg.get("rules",[]):
                cat=rule.get("category")
                req=int(rule.get("required",0))
                if cat not in held_by_cat or req<=0:continue
                cat_held=held_by_cat[cat]
                deficit=max(0,req-max(cat_held["confirmed_count"],cat_held["possible_count"]))
                if cat_held["confirmed_count"]>=req or deficit==0:continue
                cat_cands=[]
                for item in inventory.get("candidates",[]):
                    sid=item.get("skill_id")
                    c=_safe_candidate(item,sid,su_allow,su_pending_ban,su_min_disc,su_max_cost)
                    if c is None:continue
                    if triggers.skill_matches_category(c["row"],cat) is not True:continue
                    if relations(c["row"])&set(cat_held["confirmed_skill_ids"]):continue
                    cat_cands.append(c)
                cat_cands.sort(key=lambda r:(-r["discount"],r["cost"],r["skill_id"]))
                got=0
                for c in cat_cands:
                    if got>=deficit:break
                    if _pick(c,su_count_cap,su_budget):
                        got+=1;su_picks.append(c["skill_id"])
            extra_diag["support_unique_selected"]=su_picks
        # 2) Full-discount trigger (strictly requires verified discount >= min_discount)
        fd_cfg=trigger_plan.get("full_discount")
        if isinstance(fd_cfg,dict) and fd_cfg.get("enabled") is True:
            fd_allow,_=resolve_allowlist(fd_cfg.get("allowlist"),catalog)
            fd_ban,_=resolve_allowlist(fd_cfg.get("avoid"),catalog)
            fd_pending_ban=fd_ban-owned
            fd_allow-=fd_ban
            fd_min_disc=float(fd_cfg.get("min_discount",40))
            fd_max_cost=min(settings["max_cost"],int(fd_cfg.get("max_cost",settings["max_cost"])))
            fd_count_cap=min(count_limit,int(fd_cfg.get("max_skills",count_limit)))
            fd_budget=min(budget,available_mid_pt(points,{"spend_fraction":fd_cfg.get("spend_fraction",settings["spend_fraction"]),"reserve_pt":int(fd_cfg.get("reserve_pt",settings["reserve_pt"]))}))
            fd_cands=[]
            for item in inventory.get("candidates",[]):
                sid=item.get("skill_id")
                c=_safe_candidate(item,sid,fd_allow,fd_pending_ban,fd_min_disc,fd_max_cost)
                if c is not None:
                    fd_cands.append(c)
            fd_cands.sort(key=lambda r:(-r["discount"],r["cost"],r["skill_id"]))
            fd_picks=[]
            for c in fd_cands:
                if _pick(c,fd_count_cap,fd_budget):
                    fd_picks.append(c["skill_id"])
            extra_diag["full_discount_selected"]=fd_picks
        # 3) Scheduled regular allowlist (only when a dated/interval trigger also fired)
        if trigger_plan.get("include_scheduled"):
            for item in inventory.get("candidates",[]):
                sid=item.get("skill_id");row=rows.get(sid,{})
                if sid not in allowed or not pt_learnable(row) or sid in owned or (not general and speed_effect(row) is not True) or row.get("requires_manual_verification") is True:continue
                if not general and relations(row)&set(held["confirmed_skill_ids"]):continue
                if set(row.get("relations",{}).get("upper",[]))&owned:continue
                if set(row.get("relations",{}).get("exclusive",[]))&owned:continue
                cost=item.get("display_cost");discount=item.get("observed_discount_percent")
                flags=item.get("risk_flags",[])
                if type(cost) is not int or cost<=0 or cost>settings["max_cost"] or item.get("cost_basis")!="observed_final" or item.get("recognition_confidence",0)<.8 or any(str(f).startswith("negative_") for f in flags):continue
                if general and discount is None and settings["min_discount"]==0:discount=0
                if type(discount) not in {int,float} or not math.isfinite(discount) or (discount<0 if general else discount<=0) or discount<settings["min_discount"]:continue
                eligible.append({"skill_id":sid,"cost":cost,"discount":discount,"row":row})
            if shared_avoid is not None:
                position={};
                for entry in allowlist_status:
                    if entry.get("skill_id") in allowed:position.setdefault(entry["skill_id"],len(position))
                eligible.sort(key=lambda r:position[r["skill_id"]])
            else:
                eligible.sort(key=lambda r:(r["cost"],-r["discount"],r["skill_id"]))
            for c in eligible:
                _pick(c,count_limit,budget)
    else:
        for item in inventory.get("candidates",[]):
            sid=item.get("skill_id");row=rows.get(sid,{})
            if sid not in allowed or not pt_learnable(row) or sid in owned or (not general and speed_effect(row) is not True) or row.get("requires_manual_verification") is True:continue
            if not general and relations(row)&set(held["confirmed_skill_ids"]):continue # replacing a speed lower gives no extra count
            if set(row.get("relations",{}).get("upper",[]))&owned:continue
            if set(row.get("relations",{}).get("exclusive",[]))&owned:continue
            cost=item.get("display_cost");discount=item.get("observed_discount_percent")
            flags=item.get("risk_flags",[])
            if type(cost) is not int or cost<=0 or cost>settings["max_cost"] or item.get("cost_basis")!="observed_final" or item.get("recognition_confidence",0)<.8 or any(str(f).startswith("negative_") for f in flags):continue
            if general:
                # A displayed price alone does not establish a discount, especially
                # for upgrades with prerequisites. Only a zero threshold waives it.
                if discount is None and settings["min_discount"] == 0:
                    discount = 0
                if type(discount) not in {int,float} or not 0 <= discount <= 100:
                    continue
            elif type(discount) not in {int,float}:
                base=row.get("base_cost")
                discount=max(0.,100*(1-cost/base)) if type(base) in {int,float} and base>0 and not relations(row) else None
            if discount is None or not math.isfinite(discount) or (discount<0 if general else discount<=0) or discount<settings["min_discount"]:continue
            eligible.append({"skill_id":sid,"cost":cost,"discount":discount,"row":row})
        if shared_avoid is not None:
            position = {}
            for entry in allowlist_status:
                if entry.get("skill_id") in allowed:
                    position.setdefault(entry["skill_id"], len(position))
            eligible.sort(key=lambda r: position[r["skill_id"]])
        else:
            eligible.sort(key=lambda r:(r["cost"],-r["discount"],r["skill_id"]))
        for item in eligible:
            if len(selected)>=min(count_limit,missing):break
            if item["skill_id"] in selected or item["skill_id"] in covered or relations(item["row"])&set(selected):continue
            if spent+item["cost"]>budget:continue
            selected.append(item["skill_id"]);spent+=item["cost"]
            covered.update(relations(item["row"]));covered.update(item["row"].get("relations",{}).get("exclusive",[]))
    rules=[]
    for item in inventory.get("candidates",[]):
        sid=item.get("skill_id")
        if sid:rules.append({"selector":{"kind":"skill_id","value":sid},"mode":"must_buy_if_safe" if sid in selected else "avoid","priority":0,"weight":0.})
    profile={"schema_version":"uma.skill_preference_profile.v1","profile_id":"larc-support-speed-startup",
        "base_profile":"parent","reserve_skill_pt":points-spent,"filler_policy":"safe_useful_only",
        "max_batch_size":max(1,len(selected)),"rules":rules}
    return profile,{"held":held,"required":required,"safe_remaining":missing,"selected_skill_ids":selected,
        "spending_budget":spent,"spend_limit_pt":budget,"options":settings,"allowlist_resolution":allowlist_status,
        "authorized_skill_ids":sorted(allowed),"mode":mode,
        "deferred_by_batch_limit":max(0,len(eligible)-len(selected)) if general and len(selected)>=count_limit else 0,
        "status":"partial_or_no_candidate" if general else "confirmed_complete" if held["confirmed_count"]>=required else "uncertain_owned" if not missing else "partial_or_no_candidate",
        **extra_diag}

def due_reasons(ledger,target,*,run_id,turn,points,timing,information_revision=None,period=None,
                race_id=None,race_day=False,hint_tracker=None,deck_profile=None,catalog=None,
                default_allowlist=(),default_avoid=()):
    if not target.get("enabled"):return []
    if (type(points) is not int and not race_day) or (type(points) is int and points<timing.min_pt):return []
    if ledger.get("run_session_id") not in {None,run_id}:return []
    if (ledger.get("completed") is True and target.get("mode")!=GENERAL_MODE) or ledger.get("status")=="pending_purchase":return []
    last=ledger.get("last_checked_turn")
    if last==turn:return []
    configured=getattr(timing,"mid_skill_learning",None)
    if configured is not None:
        settings=normalize_mid_skill_learning(configured)
        from core.auto_trainer.skill_schedule import has_event_triggers, trigger_reasons
        scheduled=trigger_reasons(settings,ledger,turn,period,race_id=race_id,race_day=race_day)
        if has_event_triggers(settings):
            ev_reasons,_=_triggers_module().evaluate_event_triggers(
                settings,ledger,turn=turn,points=points,hint_tracker=hint_tracker,
                deck_profile=deck_profile,catalog=catalog,
                default_allowlist=default_allowlist or getattr(timing,"early_skill_allowlist",()),
                default_avoid=default_avoid,race_day=race_day,scheduled_firing=bool(scheduled))
            return list(dict.fromkeys([*scheduled,*ev_reasons]))
        return scheduled
    if race_day:return []
    settings=startup_options(getattr(timing,"early_options",{}))
    if ledger.get("safe_remaining")==0 and ledger.get("completed") is not True:
        due=(information_revision is not None and information_revision!=ledger.get("information_revision")) or (type(last) is int and turn-last>=max(settings["min_check_gap"],timing.interval_turns*settings["uncertain_recheck_multiplier"]))
        return ["legacy_interval"] if due else []
    if type(last) is not int:return ["legacy_interval"]
    gap=turn-last
    due=gap>=max(settings["min_check_gap"],timing.interval_turns) or (gap>=settings["min_check_gap"] and (points-ledger.get("last_checked_pt",points)>=settings["pt_change_trigger"] or information_revision is not None and information_revision!=ledger.get("information_revision")))
    return ["legacy_interval"] if due else []


def check_due(ledger,target,*,run_id,turn,points,timing,information_revision=None,period=None):
    return bool(due_reasons(ledger,target,run_id=run_id,turn=turn,points=points,timing=timing,
        information_revision=information_revision,period=period))
