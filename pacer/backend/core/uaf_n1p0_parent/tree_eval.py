# SPDX-License-Identifier: GPL-3.0-or-later
"""Optional calibration pass limited to five leading choices. Lists of comparisons only."""
import json
from functools import lru_cache
@lru_cache(maxsize=2)
def load(path):
    data=json.loads(path.read_bytes())
    return data['scale'],data['trees']
def adjust(path,context,actions,scores):
    scale,trees=load(path)
    result=dict(scores)
    order=sorted(scores,key=scores.get,reverse=True)[:5]
    peak=scores[order[0]]
    for k in order:
        v=[round(x,4)for x in context+actions[k]+[max(-40,scores[k]-peak)]]
        bump=0.
        for tests,adds in trees:
            branch=0
            while branch>=0:
                col,split,low,high=tests[branch]
                branch=low if v[col]<=split else high
            bump+=adds[-1-branch]
        result[k]+=scale*bump
    return result
