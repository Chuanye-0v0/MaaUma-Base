# SPDX-License-Identifier: GPL-3.0-or-later
"""Small explicit price formulas. Binary input consists solely of little-endian numbers."""
from pathlib import Path
from functools import lru_cache
import struct,math
from operator import mul
def read_terms(f):
    import json
    b=bytes.fromhex(json.loads(Path(f).read_bytes())['N1CF'])
    header=struct.Struct('<4sHHH')
    name,G,D,order=header.unpack_from(b)
    if name!=b'N1CF' or (G,D)!=(224,144)or order not in(1,2):
        raise ValueError('Unrecognized N1 coefficient block')
    pos=header.size
    def row(n):
        nonlocal pos
        vals=struct.unpack_from('<f'+str(n)+'h',b,pos)
        pos+=4+2*n
        if not math.isfinite(vals[0]) or vals[0]<0:raise ValueError('Invalid coefficient scale')
        return tuple(vals[0]*v for v in vals[1:])
    base=row(D)
    matrix=[row(D)for i in range(G)]
    pair=[row(i+1)for i in range(D)]if order>1 else []
    if pos!=len(b):raise ValueError('Wrong N1 coefficient count')
    if pair and sum(v!=0 for row in pair for v in row)<=1800:
        pair={i:tuple((j,v)for j,v in enumerate(row)if v)for i,row in enumerate(pair)if any(row)}
    return base,tuple(zip(*matrix)),pair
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
