# SPDX-License-Identifier: GPL-3.0-or-later
"""URA only. Test the actual capacity of the remaining exercises before quoting a paired color."""
def saturation(x):
    return min(1.,max(0.,x))
def paired(colors):
    return colors[0]>=400 and max(colors[1:])>=400
def close(o,idx,cap,mod,coef=.10,price=950.):
    t=o['turn']
    if t not in (72,74) or len(o['uaf_wins'])<5 or paired(o['colors']):return idx
    opts,mask=o['options'],o['mask']
    if not opts:return idx
    W=mod.W
    def after(i):
        return [sum(r)for r in W.aftermath(o,i)]
    if paired(after(idx)):return idx
    k=(76-t)//2
    if k<1 or k>2 or coef<=0:return idx
    if t==72 and o['vital']<=45 and idx>=50:return idx
    if o['vital']<36:return idx
    policy=mod.PP.for_board(o,cap)
    ev=mod.HomeUE(o,'Triangle',policy)
    def win(L,stock,n):
        c=[sum(r)for r in L]
        if paired(c):return 1.
        if not n:return 0.
        if c[0]>=400:return max(ev.chance(L[j],stock,n)for j in (1,2))
        if max(c[1:])>=400:return ev.chance(L[0],stock,n)
        if n<2:return 0.
        return max(ev.chance(L[0],x,1)*ev.chance(L[j],stock-x,1)
                   for x in range(stock+1)for j in (1,2))
    def chance(i):
        z=opts.get(i);risk=(z['fail']/100 if z else 0.)
        L=W.aftermath(o,i);stock=o['consults']-(z['cost']if z else 0)
        if paired([sum(r)for r in L]):return 1.-risk
        # A known remaining Ryoka outing can raise more than one color by one level per lane.
        # A workout itself only adds levels to a single color. Respect caps on each discipline.
        if mask[51] and o['friend']['used']+int(i==51)<5:
            next_out=[sum(min(x+1,100)for x in r)for r in L]
            if paired(next_out):return 1.-risk
        p=0.
        for h,prob in W.hp_paths(o,i):
            # With two free days we can typically take one lesson even after a recovery.
            safe=saturation((h-(39 if cap<=10 else 34))/9.)
            if k==1:p+=prob*safe*win(L,stock,1)
            else:
                twice=safe*saturation((h-15.5-(39 if cap<=10 else 34))/9.)
                p+=prob*(twice*win(L,stock,2)+(1-twice)*win(L,stock,1))
        return (1.-risk)*p
    ref=chance(idx)
    if ref>.94:return idx
    raw=ev.score(idx)
    best=idx;top=0.
    old=opts.get(idx)
    def settled(z):
        gain=z['gain'] if z else (0,)*5
        v=sorted(a+p+h for a,p,h in zip(o['stats'],ev.passive,gain))
        return min(600,v[0]),min(1100,v[2])
    low,three=settled(old)
    for i,z in opts.items():
        if i==idx or z['fail']>max(5,old['fail'] if old else 0):continue
        if t==74 and idx>=50 and o['vital']<47 and z['fail']>0:continue
        newfloor,newthird=settled(z)
        if newfloor<low or (newthird+10<three):continue
        advantage=chance(i)-ref
        if advantage<coef:continue
        extra=ev.score(i)-raw
        merit=extra+price*advantage
        if merit>top:best,top=i,merit
    return best
