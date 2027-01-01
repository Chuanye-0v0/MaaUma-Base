# SPDX-License-Identifier: GPL-3.0-or-later
"""One frame per public decision. No IDs, RNG state, future cards or trainer-only labels."""
STATE=224
ACTION=18
NA=52
WIDTH=STATE+NA*ACTION
def pack(o,cap,parent):
    t=o['turn']; f=o.get('friend') or dict(stage=0,used=5,bond=0,at=-1,hp_scale=1,stat_scale=1)
    def at(x):return x if x is not None else -1
    buf=[0]*WIDTH
    buf[:20]=[t,o['vital'],o['max_vital'],o['mood'],f['stage'],f['used'],f['bond'],at(f['at']),
           round(100*f['hp_scale']),round(100*f['stat_scale']),cap,o['consults'],int(o['last_nontrain']),
           o.get('race_bonus',0),o.get('streak',0),int(o.get('bad_skin',False)),int(parent),o.get('skill_pt',0),len(o['uaf_wins']),o['free_left']]
    buf[20:50]=[*o['stats'],*o['caps'],*o['floor'],*o['target'],*o['growth'],*(round(x*100)for x in o['weights'])]
    buf[50:65]=[v for row in o['levels']for v in row]
    buf[65:68]=o['heat']
    buf[68:68+len(o['uaf_wins'])]=o['uaf_wins']
    buf[73:78]=o['training_colors']
    for j in o['goals']:buf[78+j]=1
    for j in o.get('elective',[]):buf[78+j]=2
    for j,p in enumerate(o['people'][:6]):
        off=156+j*11
        buf[off:off+11]=[p['typ']if p['kind']=='support'else 5,p['bond'],at(p['at']),int(p['hint']),int(p['link']),*p['hint_bonus']]
    for i,z in o['options'].items():
        if not o['mask'][int(i)]:continue
        k=STATE+int(i)*ACTION
        buf[k:k+18]=[1,z['color'],z['cost'],z['links'],z['fail'],z['hp'],z['pt'],z['rainbow'],*z['gain'],*z['disc']]
    for i in [50,51]:buf[STATE+i*ACTION]=int(o['mask'][i])
    assert len(buf)==WIDTH and any(buf[STATE::ACTION])
    return buf
