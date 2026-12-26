# SPDX-License-Identifier: GPL-3.0-or-later
"""UAF competition and consultation stock prices from the calendar and current levels only."""
def bound(x):return min(1.,max(0.,x))
def clear(o,values,weight=1.,look=5):
    t=o['turn']
    stop=next(d for d in (23,35,47,59,71)if d>=t)
    dates=[d for d in range(t+1,stop+1)if d not in o['goals']]
    n=len(dates)
    if n>look:return
    cutoff=10*(stop//12)
    layout=o['levels'];gaps=[[max(0,cutoff-u)for u in row]for row in layout]
    if not any(any(row)for row in gaps):return
    H=o['vital'];s=o['consults']
    next_boost=bool(dates and dates[0]>t+1)
    rate=5.9 if t>=24 else 5.35
    history=min(o.get('uaf_wins')or[15])
    urgent=1. if history==15 else .73
    def burden(remaining):
        missing=sum(1 for v in remaining if v>0)
        if not missing:return (0,0.,0)
        high=max(remaining)
        need=max(.58,high/rate)+sum(remaining)*.014
        return (missing,need,high)
    raw=[burden(row) for row in gaps]
    def penalty(i):
        v=raw
        z=o['options'].get(i)
        after=H
        stock=s
        if z is not None:
            after=H+z['hp']
            if o['friend']['at']==z['slot'] and o['friend']['stage']>=1:after+=3
            c=z['color']
            v=raw[:];v[c]=burden([max(0,u-g)for u,g in zip(gaps[c],z['disc'])])
            stock-=z['cost']
        elif i==51:
            v=[burden([max(0,u-1)for u in row])for row in gaps]
            after=min(o['max_vital'],H+45)
        else:after=min(o['max_vital'],H+45)
        missing=sum(row[0]for row in v)
        if not missing:return 0
        if n==0:
            # A meet reward can still be protected by a recovery outing that raises all levels.
            return 38*(missing>3)+urgent*(19+3*missing)
        colors=sum(h>0 for _,_,h in v)
        work=sum(need for _,need,_ in v)
        maximum=max(h for _,_,h in v)
        more=0. if n<=1 else min(1.,max(0.,(43+(n-1)*15-after)/50))
        free=n-more
        bonus=1 if next_boost or z is None else 0
        # Cost of preserving enough training slots and at least one flexible recoloring.
        lack=max(0.,work-.74*free-.35*bonus)
        term=max(0.,colors-free)*3.8+max(0.,maximum-rate*free-3*bonus)*.50
        term+=lack*1.55+min(colors,max(0,colors-stock))*(1.17 if n<3 else .42)
        term+=.16*missing+.23*work
        if not stock and n<=2:term+=.8+.17*missing
        return urgent*term
    # A hard veto is unnecessary for an already completed meeting. Preserve baseline order beyond need.
    strength=weight*min(1.,3.2/(n+1))
    for i in values:values[i]-=strength*penalty(i)
def protect(o,rank,config):
    t=o['turn'];mode=config.get('rebate',0)
    boost=config.get('strength',0)
    if mode or boost:
        for i,z in o['options'].items():
            rank[i]+=mode*(z['pt']-(22 if t<24 else 34))/12
            rank[i]+=boost*(sum(z['gain'])-(38 if t<24 else 70))/25
    if config.get('meet'):clear(o,rank,config['meet'],config.get('depth',5))
    if config.get('colors') and t>=config.get('color_start',12):
        # Equal treatment for the two secondary colors, with a preference for invested progress.
        c=o['colors'];after=sum(j not in o['goals']for j in range(t+1,78))
        b=min(c[0],400);s=min(400,max(c[1:]))
        k=min(1,max(.2,(t-10)/26))*(.35+.65*bound((800-b-s-11*after)/110.))
        q=config['colors']*k
        for i,z in o['options'].items():
            col=z['color'];lv=z['net']
            if col==0:
                extra=min(lv,max(0,400-b))*(1.+.32*bound((s-b)/65))
            else:
                alt=c[3-col]
                active=.55+.45*bound(.5+(c[col]-alt)/32)
                extra=min(max(0,400-s),max(0,c[col]+lv-s))*active
            rank[i]+=q*(extra-.55*lv)/20
    if config.get('add_link'):
        for i,z in o['options'].items():rank[i]+=config['add_link']*(z['net']-(13 if t<24 else 19))/15.
