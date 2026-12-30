# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional UAF parent terminal panel. One display switch, no other inputs."""
from __future__ import annotations

import cv2

from ..career_runtime.screen import Hold

_SWITCH = (670, 354)
_CENTERS = (394,431,469,506,543)


def _ready(p):
    return (p.im.shape==(1280,720,3) and p.has('^养成结束确认$',0,89)
            and p.has('养成结束',954,1165,341,697)
            and not p.has('确认购买|取消|重新获得因子|指定因子确认|确定要结束'))


def _is_radar(frame):
    """Verify the active attribute tab, orange chart, white dial and brown arrows."""
    if frame.shape!=(1280,720,3):return False
    hsv=cv2.cvtColor(frame,cv2.COLOR_BGR2HSV)
    tab=hsv[297:315,365:481]
    if ((tab[:,:,0]>=28)&(tab[:,:,0]<=95)&(tab[:,:,1]>90)).mean()<.42:return False
    mid=hsv[436:520,482:564]
    if ((mid[:,:,0]<28)&(mid[:,:,0]>3)&(mid[:,:,1]>=55)&(mid[:,:,2]>184)).mean()<.32:return False
    x,y=_SWITCH
    icon=hsv[y-25:y+25,x-25:x+25]
    white=(icon[:,:,1]<48)&(icon[:,:,2]>198)
    brown=(icon[:,:,0]<27)&(icon[:,:,1]>=82)&(icon[:,:,2]>=80)
    return .28<float(white.mean())<.80 and .04<float(brown.mean())<.25


def _values(eyes,im):
    # Two slightly different crops of the same five rows. A half-translated,
    # clipped or conflicting row must not become a counted fact.
    boxes=[(x,y-top,r,y+bottom) for x,r,top,bottom in ((559,653,18,18),(557,649,15,16))
           for y in _CENTERS]
    try:
        got=eyes.read(im,boxes,.90)
    except Exception:
        return None
    if not isinstance(got,(list,tuple)) or len(got)!=10:return None
    result=[]
    for a,b in zip(got[:5],got[5:]):
        if a!=b or not isinstance(a,str) or not a.isascii() or not a.isdigit() or not 2<=len(a)<=4:
            return None
        if not 10<=int(a)<=2000:return None
        result.append(int(a))
    return result


def observe(runner,p):
    plan,state=runner.plan,runner.state
    if not (plan.get('mode')=='parent' and plan.get('finish')=='list' and plan.get('spend_down') is True
            and plan.get('uaf_parent_ue_finish') is True and state.get('turn')==77 and
            state.get('scenario')=='uaf' and state.get('key') and not state.get('exit_training')
            and not state.get('skills_started') and not state.get('skills_done') and _ready(p)):
        return p
    if state.get('ue_terminal_numeric'):return p
    switched=False
    if _is_radar(p.im):
        if state.get('ue_toggle_attempted'):return p
        # Persist before input: a resume must never toggle the page back.
        runner.save(ue_toggle_attempted=True)
        runner.tap('parent-ue-show-stats',_SWITCH,limit=1)
        switched=True
    stable=None
    for i in range(3 if switched else 1):
        if switched:
            p=runner.page(.33 if not i else .20)
        if not _ready(p):continue
        stable=p
        if _is_radar(p.im):continue
        values=_values(runner.eyes,p.im)
        if values is None:continue
        runner.save(ue_terminal_numeric={'stats':values,'turn':77,'key':state['key']})
        runner.log.event('parent-ue-panel',source='terminal_numeric',stats=values,
                         switched=switched,message='种马终局冲 UE · 读到终局五维 '+'／'.join(map(str,values)))
        return p
    if stable is None or not _ready(p):
        raise Hold('切换属性后未确认养成结束页，尚未开始学技')
    runner.log.event('parent-ue-panel',source='terminal_unreadable',switched=switched,
                     message='终局数字未读全，尝试用本局决赛日读数估分')
    return p


def receipt(learn):
    """Only describe a change if the completed worker confirmed the same cart."""
    import json
    import re
    from pathlib import Path
    try:
        def read(path):return json.loads(path.read_text(encoding="utf-8-sig"))
        root=learn.resolve()
        folder=root/"skills"
        session=root/"session/terminal_skills.json"
        if session.is_file():
            if session.resolve()!=session:return None
            active=Path(read(session)["report_path"])
            if active.parent.parent!=root or active.name!="report.json" or not re.fullmatch(
                    r'skills|s(?:[2-9]|[1-9][0-9])?',active.parent.name):return None
            folder=active.parent
        if (folder/'report.json').resolve()!=folder/'report.json':return None
        end=read(folder/'report.json')
        last=Path(end["final_worker_report_path"])
        if not (end.get('ready_to_finish') is True and last.parent.parent==folder
                and last.name=='worker_report.json' and last.resolve(strict=True)==last):return None
        record=read(last)
        pref=last.parent/'transaction/race_preference'
        if (pref/'parent_ue.json').resolve()!=pref/'parent_ue.json':return None
        data=read(pref/'parent_ue.json')
        if folder!=root/'skills':
            from .parent_ue import _history
            marker=root/'progress.json'
            if marker.resolve()!=marker:return None
            progress=read(marker)
            if (progress.get('scenario_id')!='uaf' or progress.get('next_turn')!=77
                    or progress.get('run_session_id')!=root.name):return None
            paid,_=_history(root,pref,progress,record,end['remaining_skill_points'],ready=True)
            if data.get('applied') and len(paid)<=len(record['selected_skills']):return None
        if not data.get('applied'):
            reason=data.get('reason')
            return dict(applied=False,reason=reason,estimate=data.get("estimate"),
                        message='种马终局冲 UE · '+{
                            'already_projected_ue':'预计已达标，保留原方案',
                            'outside_window':'补分空间不足，保留原方案',
                            'no_safe_crossing':'没有满足条件的过线方案，保留原方案',
                            'no_final_race_stats':'未读全五维，保留原方案',
                            'first_batch':'首批按原清单购买',
                            'first_purchase':'首批按原清单购买',
                        }.get(reason,'本次沿用原清单'))
        if not (record.get('ok') is True and record.get('reason')=='race_skill_learning_verified'
                and record.get("remaining_skill_points")==data["remaining"]==end.get("remaining_skill_points")
                and sorted(a["skill_id"] for a in record["selected_skills"])==data["after"]):return None
        return dict(applied=True,estimate=data["estimate"],projected=data["projected"],
                    remove=data["remove"],add=data["add"],remaining=data["remaining"],
                    stats_source=data["stats_source"],message=(
                     f"种马终局冲 UE · 已按新单学技，估分 {data['estimate']} → {data['projected']}，"
                     f"余 {data['remaining']} Pt，最终以评级页为准"))
    except (OSError,KeyError,TypeError,ValueError,AttributeError,ImportError,RuntimeError):
        return None
