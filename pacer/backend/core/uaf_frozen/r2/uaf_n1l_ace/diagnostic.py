# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional exact numerical decomposition. Use with the approved public observation only."""
from __future__ import annotations
from pathlib import Path
from math import isclose
from operator import mul
from . import guard,public,features,formula_eval,_v,decide
GROUPS=[
 ('动作类别',0,3),('体力与可用恢复',3,8),('失败风险',8,11),('相谈库存与费用',11,19),
 ('连携和彩圈',19,23),('支援、羁绊与友人',23,36),('项目等级、大会与爆发',36,63),
 ('当手技能点',63,64),('训练项目',64,69),('速度',69,77),('耐力',77,85),('力量',85,93),
 ('毅力',93,101),('智力',101,109),('合计增量、属性缺口与估分',109,126),('阶段与情景',126,144)]
def compare(obs,role,risk_limit,other=None,dynamic_risk=True):
    """Compare the choice with a legal alternative; analogous to a score ledger, not causal impact."""
    scored=decide(obs,role,risk_limit,dynamic_risk=dynamic_risk)
    sides=scored['choices'];win=scored['pick']
    if len(sides)<=1:
        return dict(pick=win,only=True,action=scored['action'],note='只有一个合法动作')
    if other is None:other=sides[1]['index']
    elif other==win or not any(q['index']==other for q in sides):raise ValueError('comparison requires another legal index')
    r=guard._normalize_role(role)
    q=_v(obs,r,risk_limit,dynamic_risk)
    if q.get('free_left')is None:q['free_left']=sum(day not in q['goals']for day in range(q['turn'],78))
    if q.get('skill_pt')is None:q['skill_pt']=0
    g,x=features.encode(public.pack(q,risk_limit,r=='parent'))
    b,m,pairs=formula_eval.terms(Path(__file__).with_name(r+'_terms.json'))
    amounts=[sum(map(mul,g,col),offset)for offset,col in zip(b,m)]
    totals={c['index']:c['total']for c in sides}
    def split(i):
        h=x[i]
        bill={name:sum(h[j]*amounts[j]for j in range(start,stop))for name,start,stop in GROUPS}
        if pairs:
            if isinstance(pairs,dict):
                bill['动作内交互']=sum(h[j]*sum(v*h[k]for k,v in vals)for j,vals in pairs.items())
            else:bill['动作内交互']=sum(h[j]*sum(map(mul,h,row))for j,row in enumerate(pairs))
        return bill
    lhs=split(win);rhs=split(other);delta={name:lhs[name]-rhs[name]for name in lhs}
    from . import CALIBRATION,TAIL
    if r in CALIBRATION:
        from .tree_eval import adjust
        base=formula_eval.price_terms((b,m,pairs),g,x)
        corrected=adjust(Path(__file__).with_name(r+'_adjust.json'),g,x,base)
        delta['规则校正']=(corrected[win]-base[win])-(corrected[other]-base[other])
    base_gap=sum(delta.values())
    gap=totals[win]-totals[other]
    final=r in TAIL and q['turn']==76 and not isclose(gap,base_gap,abs_tol=1e-7)
    if not final and not isclose(gap,base_gap,abs_tol=1e-7):raise ArithmeticError('formula mismatch')
    show=lambda i:dict(index=i,action=obs['actions'][i],offer=q['options'].get(i),value=totals[i])
    return dict(first=show(win),second=show(other),pick=win,only=False,gap=gap,
        formula_gap=base_gap,formula_components=dict(sorted(delta.items(),key=lambda e:-abs(e[1]))),
        final_override=final,note=('最终训练采用结算预估，原公式分仅供参照。' if final else '各项为当前上下文下的报价差。合计为动作分差，不能解释为成品评分的因果变化。'))
