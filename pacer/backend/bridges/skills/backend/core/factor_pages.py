"""Read a CN factor sheet. No recommendation, price guessing or confirmation taps."""
from __future__ import annotations
import re
import time
import cv2
import numpy as np


def exact_crop(ocr,im,rect,*,minimum=.95):
    if ocr is None:
        return None
    x,y,r,b=rect
    patch=im[y:b,x:r]
    if patch.size==0:
        return None
    texts=[]
    for scale in (2,3):
        rows,_=ocr(cv2.resize(patch,None,fx=scale,fy=scale),use_det=False,use_cls=False)
        if not rows or len(rows)!=1 or float(rows[0][1])<minimum:
            return None
        texts.append(re.sub(r'\s','',rows[0][0]))
    return texts[0] if texts[0] and texts[0]==texts[1] else None


def verified_zero_cost(image,tokens,ocr):
    """A pass banner or isolated '0' is never sufficient for a free attempt."""
    compact=lambda s:re.sub(r'\s','',s)
    prices=[]
    for t in tokens:
        x,y,r,b=t['bbox']
        if not (40<=x<r<=360 and 1135<=y<b<=1240):
            continue
        raw=compact(t['text'])
        if re.search('宝石|萝卜|消耗|训练值|体力|TP|免费|[0-9]',raw):
            prices.append(t)
    if len(prices)!=1:
        return False
    row=prices[0]
    if compact(row['text']) not in ('训练值消耗0','体力消耗0','TP消耗0') or row['confidence']<.90:
        return False
    x,y,r,b=row['bbox']
    if r-x<95 or x<72 or r>332:
        return False
    return exact_crop(ocr,image,(x-3,y-2,r+4,b+1))==compact(row['text'])


def factor_tokens(image,tokens,ocr,library):
    """Re-read a leading badge merged into a red or blue name. Require an exact catalog hit."""
    from .harvest_factors import normalize,_row_kind
    names={normalize(q['name']) for q in library['factors'] if q['key'].startswith(('blue:','pink:'))}
    result=[]
    for row in tokens:
        if len(row.get('bbox',[]))!=4:
            continue
        x,y,right,b=row['bbox']
        text=normalize(row['text'])
        if (45<=x<=72 and 146<=y<b<440 and 87<=right<=380 and
                _row_kind(image,(y+b)//2) in {'blue','pink'} and text not in names):
            clean=exact_crop(ocr,image,(74,y-1,right+4,b+3))
            if clean and normalize(clean) in names and re.sub(r'^[O0QoD°•·\-_]+','',text)==normalize(clean):
                row=dict(row,text=clean,confidence=.95,bbox=[74,y,right,b],source='factor_label_recheck')
        result.append(row)
    return result


def rail(image):
    if image.shape[:2]!=(1280,720):
        return None
    lane=image[130:884,701:707].astype('int16')
    rows=(((lane.min(axis=2)>60)&(lane.max(axis=2)<185)&(np.ptp(lane,axis=2)<62)).sum(axis=1)>=4)
    positions=np.flatnonzero(rows)
    if not len(positions):
        return None
    groups=[g for g in np.split(positions,np.where(np.diff(positions)>1)[0]+1) if len(g)>=25]
    if len(groups)!=1:return None
    thumb=groups[0]
    return dict(top=int(thumb[0]+130),bottom=int(thumb[-1]+130))


def whole_view(image,rows):
    """Require a matching OCR row for each fully visible group of filled stars."""
    if not rows:return False
    panel=cv2.cvtColor(image[145:899,530:647],cv2.COLOR_BGR2HSV)
    mask=cv2.inRange(panel,(12,105,160),(34,255,255))
    _,_,parts,_=cv2.connectedComponentsWithStats(mask)
    centers=[]
    for x,y,w,h,area in parts[1:]:
        cy=int(y+h//2+145)
        if 70<=area<=900 and 8<=w<=34 and 8<=h<=40 and 172<=cy<=863:
            if all(abs(cy-v)>12 for v in centers):centers.append(cy)
    return len(centers)==len(rows) and all(any(abs(c-r['y'])<16 for r in rows) for c in centers)


def mark_view(image,parsed,profile):
    rows=sorted(parsed.get('rows',[]),key=lambda x:x['y'])
    thumb=rail(image)
    if not thumb or not rows:
        return
    parsed['rail']=thumb
    parsed['rows']=rows
    parsed['complete']=False
    parsed['coverage']=False
    relevant={str(q.get('key','')).split(':')[0] for q in profile.get('weights',[])}
    relevant.update((profile.get('requirements') or {}).keys())
    header={kind:[r for r in rows if r['key'].startswith(kind+':')] for kind in relevant}
    if (thumb['top']<=141 and relevant and relevant<={'blue','pink','green'}
            and all(len(v)==1 for v in header.values())
            and any(r['key'].startswith('blue:') and r['y']<320 for r in rows)
            and all(q[0]['y']<=490 for q in header.values())):
        # Each of these single-valued colours occurs once. A white row below
        # the fold cannot change the configured score or the requirements.
        parsed.update(complete=True,scope='required_colors',rows=[r for r in rows if r['key'].split(':')[0] in relevant])
        return
    if parsed.get('unknown') or len({r['key'] for r in rows})!=len(rows) or not whole_view(image,rows):
        return
    if any(not 66<=b['y']-a['y']<=92 for a,b in zip(rows,rows[1:])):
        return
    parsed['coverage']=True
    if thumb['top']<=141 and thumb['bottom']>=873:
        parsed.update(complete=True,scope='full')


def signature(parsed):
    return [(r['key'],r['stars']) for r in parsed.get('rows',[])]


def stitch(all_rows,following):
    first=signature({'rows':all_rows})
    second=signature(following)
    matches=[n for n in range(2,min(len(first),len(second))+1) if first[-n:]==second[:n]]
    if len(matches)!=1 or matches[0]==len(second):return None
    combined=all_rows+following['rows'][matches[0]:]
    if len({r['key'] for r in combined})!=len(combined):return None
    return combined


def whole_list(device,observed):
    """Read-only swipes in the sheet, matching overlap and returning to the same first page."""
    if observed.get('page')!='factor_result':
        return observed
    first=observed.get('factor_observation') or {}
    if (first.get('complete') or not first.get('coverage') or first['rail']['top']>141
            or 'confirm_factors' not in observed.get('actions',{})):
        return observed
    def move(current,down):
        if (current.get('page')!='factor_result' or current.get('endpoint')!=device.endpoint
                or 'confirm_factors' not in current.get('actions',{})
                or not (current.get('factor_observation') or {}).get('rail')
                or time.monotonic()-current.get('captured_monotonic',0)>4):
            raise ValueError('factor_scan_sheet_changed')
        a,b=('745','420') if down else ('420','745')
        device.command('-s',device.endpoint,'shell','input','swipe','365',a,'365',b,'630')
        time.sleep(.56)
        after=device.capture()
        if (after.get('page')!='factor_result' or after.get('endpoint')!=device.endpoint
                or not (after.get('factor_observation') or {}).get('rail')):
            raise ValueError('factor_scan_no_longer_on_sheet')
        return after
    current=observed
    rows=first['rows']
    complete=False
    for step in range(8):
        prior=current['factor_observation']
        current=move(current,True)
        data=current['factor_observation']
        if not data.get('coverage') or data['rail']['top']<=prior['rail']['top']+2:
            break
        rows=stitch(rows,data)
        if not rows:break
        if data['rail']['bottom']>=873:
            complete=True
            break
    for _ in range(step+2):
        if current['factor_observation']['rail']['top']<=141:break
        current=move(current,False)
    top=current['factor_observation']
    if (top['rail']['top']>141 or signature(top)!=signature(first)
            or current.get('factor_reroll_cost')!=observed.get('factor_reroll_cost')
            or set(current.get('actions',{}))!=set(observed['actions'])):
        raise ValueError('factor_scan_original_page_unverified')
    if complete and top.get('coverage'):
        top.update(rows=rows,complete=True,scope='all_pages',visible_signature=signature(first))
    return current
