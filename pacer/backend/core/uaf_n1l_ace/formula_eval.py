# SPDX-License-Identifier: GPL-3.0-or-later
"""JSON representation of integer coefficients, expressed without a numerical package."""
import json,math
from pathlib import Path
from functools import lru_cache
from operator import mul
def read_terms(f):
    data=json.loads(Path(f).read_bytes())
    if data.get('format')!='uaf.self.formula.v1' or data.get('shape')!=[224,144] or data.get('order') not in (1,2):
        raise ValueError('Unknown N1 coefficient set')
    rows=data['rows']
    sizes=[144]*225+(list(range(1,145)) if data['order']==2 else [])
    if len(rows)!=len(sizes):raise ValueError('N1 row count')
    res=[]
    for values,n in zip(rows,sizes):
        r=values[0]
        if len(values)!=n+1 or not math.isfinite(r) or not 0<=r<=1.e4:
            raise ValueError('Invalid coefficient scale or count')
        if any(type(v)is not int or abs(v)>32760 for v in values[1:]):
            raise ValueError('Invalid integer coefficient')
        res.append(tuple(r*v for v in values[1:]))
    pair=res[225:]
    if pair and sum(v!=0 for row in pair for v in row)<=1800:
        pair={i:tuple((j,v)for j,v in enumerate(row)if v)for i,row in enumerate(pair)if any(row)}
    return res[0],tuple(zip(*res[1:225])),pair

@lru_cache(maxsize=4)
def terms(path):return read_terms(path)
def price_terms(plan,global_values,choices):
    b,w,q=plan
    # A context-weighted score per descriptor, shared across the menu.
    prices=[sum(map(mul,global_values,col),offset)for offset,col in zip(b,w)]
    if not q:
        return {k:sum(map(mul,prices,y))for k,y in choices.items()}
    out={}
    if isinstance(q,dict):
        for k,y in choices.items():
            val=sum(map(mul,prices,y))
            for i,terms_ in q.items():
                v=y[i]
                if v:
                    adj=0.
                    for j,coef in terms_:adj+=coef*y[j]
                    val+=v*adj
            out[k]=val
        return out
    for k,y in choices.items():
        val=0.
        for i,v in enumerate(y):
            if v:val+=v*(prices[i]+sum(map(mul,q[i],y)))
        out[k]=val
    return out
