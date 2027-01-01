"""Read a CN factor sheet. No recommendation, price guessing or confirmation taps."""
from __future__ import annotations
import re
import subprocess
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


def price_lines(tokens,roi):
    """Read one price row at a time. The count and expiry banners are separate."""
    x0,y0,x1,y1=roi
    labels=[]
    for t in tokens:
        box=t.get('bbox') or ()
        if len(box)!=4 or t.get('confidence',0)<.85:
            continue
        x,y,r,h=box
        cx,cy=(x+r)/2,(y+h)/2
        if x0<=cx<=x1 and y0<=cy<=y1:
            value=re.sub(r'[\s:：,，]','',t.get('text',''))
            if value and not re.search(r'还可|还剩|剩余次数|天截止|通行证生效',value):
                labels.append((cy,x,value))
    rows=[]
    for cy,x,value in sorted(labels):
        if not rows or cy-rows[-1][0]>13:
            rows.append((cy,[]))
        rows[-1][1].append((x,value))
    return [''.join(v for _,v in sorted(row)) for _,row in rows]


def visible_cost(tokens,roi):
    lines=price_lines(tokens,roi)
    paid=any(re.search('宝石|萝卜|钻石',s) for s in lines)
    costs=set()
    for s in lines:
        if re.fullmatch(r'(?:本次)?免费(?:重新获得(?:因子)?)?',s):
            costs.add(('free',0))
        match=re.fullmatch(r'(训练值|体力|TP|宝石|萝卜|钻石)(?:消耗|使用)?([0-9]+)',s)
        if match:
            unit,n=match[1],int(match[2])
        else:
            match=re.fullmatch(r'(?:消耗|使用)([0-9]+)(训练值|体力|TP|宝石|萝卜|钻石)',s)
            if not match:continue
            unit,n=match[2],int(match[1])
        costs.add(('jewel' if unit in ('宝石','萝卜','钻石') else ('tp' if n else 'free'),n))
    if len(costs)!=1:return None
    resource,amount=costs.pop()
    if paid and resource!='jewel':return None
    return dict(resource=resource,amount=amount)


def verified_zero_cost(image,tokens,ocr=None):
    roi = (40,1120,360,1245)
    cost = visible_cost(tokens, roi)
    if cost is not None:
        return cost == dict(resource='free', amount=0)
    # The activity banner makes the small orange zero a low-confidence
    # separate token. Read the full label and number at two scales instead.
    if ocr is None or image.shape[:2] != (1280,720) or '训练值消耗' not in price_lines(tokens,roi):
        return False
    for token in tokens:
        box = token.get('bbox', ())
        if len(box) != 4 or not 40 <= box[0] < 360 or not 1120 <= box[1] < 1245:
            continue
        text = str(token.get('text', ''))
        if re.search('宝石|萝卜|钻石|购买|支付', text):
            return False
        if 1180 <= (box[1]+box[3])/2 <= 1209 and re.search('[1-9]', text):
            return False
    return exact_crop(ocr, image, (126,1184,290,1208), minimum=.94) == '训练值消耗0'


def picker_dots(image):
    """CN carousel: newest at the left, original at the right, both arrows can wrap."""
    if image.shape[:2] != (1280,720):
        return None
    h,s,v = cv2.split(cv2.cvtColor(image[176:189,302:419],cv2.COLOR_BGR2HSV))
    ink=(s>75)&(v>75)&(h<80)
    _,_,stats,centres=cv2.connectedComponentsWithStats(ink.astype('uint8'))
    dots=sorted(round(x) for i,(x,y) in enumerate(centres[1:],1)
                if 25<=stats[i,cv2.CC_STAT_AREA]<=115 and 4<=y<=8)
    n=len(dots)
    if not 2<=n<=6 or any(abs(x-(58+16*i-8*(n-1)))>2 for i,x in enumerate(dots)):
        return None
    selected=[i for i,x in enumerate(dots) if 25<int(h[6,x])<80]
    if len(selected)==1:
        return n-1, n-1-selected[0]
    return None


def card_controls(image, tokens, result):
    """Arrows on the all-results picker point from the newest roll to the original."""
    dots=picker_dots(image)
    labels=[]
    for token in tokens:
        if token.get('confidence', 0) < .85 or len(token.get('bbox', ())) != 4:
            continue
        x, y, r, b = token['bbox']
        if not (130 < x < r < 600 and 100 <= y < b <= 185):
            continue
        name = re.sub(r'[\s：:]', '', token['text'])
        if name in ('原因子','原来的因子','原本的因子','初次因子','最初的因子','初始因子','原始因子','初次获得的因子'):
            labels.append(0)
        elif name == '新因子' and dots == (1,1):
            labels.append(1)
        elif match := re.fullmatch(r'新因子([1-9][0-9]?)',name):
            labels.append(int(match[1]))
    if dots is not None:
        last,active=dots
        result['factor_last_card']=last
        labels.append(active)
    if len(set(labels))!=1:return
    result['factor_card']=labels[0]
    for action,x in (('factor_card_newer',59),('factor_card_older',661)):
        patch=image[114:187,x-28:x+29]
        h,s,v=cv2.split(cv2.cvtColor(patch,cv2.COLOR_BGR2HSV))
        if np.mean((h>27)&(h<80)&(s>80)&(v>118))>.02:
            result['actions'][action]={'point':[x,151]}


def free_reroll_balance(image, tokens, ocr, *, pending_free=False):
    """The CN pass modal shows the current and resulting TP, never their concatenated price."""
    if image.shape[:2] != (1280, 720):
        return False
    labels = [(re.sub(r'\s', '', t['text']), t['bbox']) for t in tokens
              if len(t.get('bbox', [])) == 4 and t.get('confidence', 0) >= .8]
    has_pass = any(re.fullmatch(r'重新(?:获得|获取)因子通行证生效中', s) for s, _ in labels)
    all_text = ''.join(s for s, _ in labels)
    bonus = pending_free and bool(re.search(r'不消耗训练值额外重新(?:获得|获取)[1-9][0-9]*次', all_text))
    if not (has_pass or bonus):
        return False
    if re.search(r'宝石|萝卜|钻石|支付|购买|(?:消耗|使用)[:：]?[1-9]', all_text):
        return False
    # A verified free preview, a current pass and the same free-roll prompt
    # are enough when the faded balance is absent. A visible debit overrides them.
    offered_free = has_pass and pending_free and bool(re.search(r'还可重新(?:获得|获取)[1-9]\d*次', all_text))
    anchors = [(t+b)//2 for s,(x,t,r,b) in labels
               if s in ('训练值', '体力', 'TP') and 180 < x < 320 and 520 < t < b < 810]
    if not anchors:
        return offered_free and not re.search(r'训练值|体力|TP|消耗', all_text)
    if len(anchors) != 1:
        return False
    y = anchors[0]
    values = sorted((x,s) for s,(x,t,r,b) in labels if abs((t+b)//2-y) <= 13 and x >= 330 and r < 520)
    line = ''.join(s for _,s in values)
    pair = re.fullmatch(r'(\d{1,3})[>▶▸→](\d{1,3})', line)
    if pair and pair[1] != pair[2]:
        return False
    if len(values)==2 and all(s.isdecimal() for _,s in values) and values[0][1]!=values[1][1]:
        return False
    marker = image[y-10:y+10,411:429]
    if .07 < (marker.max(axis=2)<150).mean() < .48:
        left = exact_crop(ocr,image,(337,y-18,407,y+18))
        right = exact_crop(ocr,image,(433,y-18,503,y+18))
        if left and right and left.isdecimal() and right.isdecimal():
            return left==right and len(left)<=3
    if bonus:
        # The banner alone does not authorize a roll. A concatenated 2929
        # needs independent 29 -> 29 crops, or two explicit equal values.
        return bool(pair or (len(values)==2 and all(s.isdecimal() for _,s in values)))
    # Never interpret an isolated nonzero number as a free price.
    return offered_free and (not line or bool(pair) or bool(re.fullmatch(r'(\d{1,3})\1',line)))


def reroll_card_enabled(image,box):
    """Use white space to either side of the dense ink, away from both banners."""
    cy=(box[1]+box[3])//2
    panel=image[max(0,cy-11):cy+27,76:337]
    if not panel.size:return False
    white=panel.min(axis=2)>215
    return bool(white.mean()>.44 and (white[:,:30].mean()+white[:,-30:].mean())*.5>.55)


def _recheck_factor_label(image, row, text, ocr, library):
    """A low-confidence name must already point to one factor of the observed kind."""
    from .harvest_factors import normalize, _row_kind, _stars, catalog_labels
    x,y,right,b = row['bbox']
    if not (45 <= x < right <= 510 and 145 <= y < b < 900 and 16 <= b-y <= 45
            and len(text) >= 2 and re.search(r'[\u3400-\u9fff]',text)):
        return row
    cy = (y+b)//2
    kind = _row_kind(image,cy)
    marked = kind == 'white' and row['text'].rstrip().endswith(('○','◎','〇'))
    if not marked and _stars(image,cy) is None:
        return row
    keys = {key for key in catalog_labels(library).get(text, ()) if key.startswith(kind+':')}
    if len(keys) != 1:
        return row
    # Circle suffixes are already ignored by normalize. For ordinary names
    # keep every glyph. Only the current frame can supply stars and colour.
    end = right-round((b-y)*2/3) if marked else right+1
    clean = exact_crop(ocr, image, (x-1,y-1,end,b+1)) if end > x else None
    if clean and normalize(clean) == text:
        return dict(row,confidence=.95,source='factor_label_recheck')
    return row


def factor_tokens(image,tokens,ocr,library):
    """Recheck uncertain marked labels against the catalog, never guess a name."""
    from .harvest_factors import normalize,_row_kind
    names={normalize(q['name']) for q in library['factors'] if q['key'].startswith(('blue:','pink:'))}
    result=[]
    for row in tokens:
        if len(row.get('bbox',[]))!=4:
            continue
        x,y,right,b=row['bbox']
        text=normalize(row['text'])
        if (38<=x<=72 and 146<=y<b<440 and 87<=right<=380 and
                _row_kind(image,(y+b)//2) in {'blue','pink'} and
                (x<45 or text not in names or row.get('confidence',0)<.85)):
            left=66 if x<45 else 74
            clean=exact_crop(ocr,image,(left,y-1,right+4,b+3))
            if clean and normalize(clean) in names and re.sub(r'^[O0QoD°•·()（）\-_]+','',text)==normalize(clean):
                row=dict(row,text=clean,confidence=.95,bbox=[left,y,right,b],source='factor_label_recheck')
        elif ocr is not None and row.get('confidence',0)<.85:
            row = _recheck_factor_label(image, row, text, ocr, library)
        result.append(row)
    return result


def rail(image):
    if image.shape[:2]!=(1280,720):
        return None
    lane=image[123:895,701:707].astype('int16')
    chroma=np.ptp(lane,axis=2)
    neutral=(lane.min(axis=2)>60)&(chroma<62)
    def spans(high,minimum):
        active=(neutral&(lane.max(axis=2)<high)).sum(axis=1)>=4
        pos=np.flatnonzero(active)
        return [g+123 for g in np.split(pos,np.where(np.diff(pos)>2)[0]+1) if len(g)>=minimum]
    thumbs=spans(185,25)
    if not thumbs:return None
    thumb=max(thumbs,key=len)
    top,bottom=int(thumb[0]),int(thumb[-1])
    # On the comparison screen the two tabs push down the entire track.
    # The light grey trough and the darker thumb have the same x coordinate.
    track=next((g for g in spans(237,25) if g[0]<=top and g[-1]>=bottom),thumb)
    start,end=int(track[0]),int(track[-1])
    if end<820:end=880
    return dict(top=top,bottom=bottom,start=start,end=end)


def _at_top(view):
    r=view['rail']
    return r['top']<=r.get('start',134)+7


def _at_bottom(view):
    r=view['rail']
    return r['bottom']>=r.get('end',880)-7


def whole_view(image,rows,limits=(172,863)):
    """Match complete star clusters to complete OCR rows, excluding cut edges."""
    if not rows:return False
    lo,hi=limits
    panel=cv2.cvtColor(image[lo-18:hi+19,530:647],cv2.COLOR_BGR2HSV)
    mask=cv2.inRange(panel,(12,105,160),(34,255,255))
    _,_,parts,_=cv2.connectedComponentsWithStats(mask)
    centers=[]
    for x,y,w,h,area in parts[1:]:
        cy=int(y+h//2+lo-18)
        if 70<=area<=900 and 8<=w<=34 and 8<=h<=40 and lo<=cy<=hi:
            if all(abs(cy-v)>12 for v in centers):centers.append(cy)
    return len(centers)==len(rows) and all(any(abs(c-r['y'])<16 for r in rows) for c in centers)


def mark_view(image,parsed,profile,*,goals=False):
    thumb=rail(image)
    if not thumb:
        # Nine rows can fill the whole sheet with only 32 px below the last
        # row. Verify the star bands and the blank margin, not a fixed gap.
        rows=parsed.get('rows') or []
        if (rows and not parsed.get('unknown') and not parsed.get('complete')
                and 185<=rows[0]['y']<=255 and rows[-1]['y']<=845
                and len({r['key'] for r in rows})==len(rows)
                and all(66<=b['y']-a['y']<=92 for a,b in zip(rows,rows[1:]))
                and whole_view(image,rows,(174,865))):
            tail=image[rows[-1]['y']+38:898,80:635]
            if tail.size and (tail.min(axis=2)>225).mean()>.90:
                parsed.update(complete=True,scope='full')
        return
    lo,hi=thumb['start']+25,thumb['end']-17
    rows=sorted((r for r in parsed.get('rows',[]) if lo<=r['y']<=hi),key=lambda r:r['y'])
    unknown=[r for r in parsed.get('unknown',[]) if lo<=r.get('y',lo)<=hi]
    parsed.update(rail=thumb,rows=rows,unknown=unknown,complete=False,coverage=False)
    if not rows:return
    # Even a colour-only target may carry a white-factor tie-breaker.
    # Keep all visible colours and scroll whenever the track continues.
    if unknown or len({r['key'] for r in rows})!=len(rows) or not whole_view(image,rows,(lo,hi)):
        return
    if any(not 66<=b['y']-a['y']<=92 for a,b in zip(rows,rows[1:])):return
    parsed['coverage']=True
    if _at_top(parsed) and _at_bottom(parsed):
        parsed.update(complete=True,scope='full')


def signature(parsed):
    return [(r['key'],r['stars']) for r in parsed.get('rows',[])]


def stitch(all_rows,following):
    first=signature({'rows':all_rows})
    second=signature(following)
    for n in range(min(len(first),len(second)),0,-1):
        if first[-n:]!=second[:n]:continue
        combined=all_rows+following['rows'][n:]
        if len({r['key'] for r in combined})!=len(combined):return None
        return combined
    return None


def whole_list(device,observed,*,picker=False):
    """Only swipe the sheet; return its freshest visible controls even on a partial read."""
    if not picker:
        from .harvest_factors import defer_to_picker
        if defer_to_picker(observed, getattr(device,'context',{}), before_scroll=True):
            return observed
    first=observed.get('factor_observation') or {}
    original_index = observed.get('factor_card')
    def sheet(frame):
        if picker and (frame.get('factor_sheet_kind') != 'picker' or
                       frame.get('factor_card') != original_index):
            return False
        controls=frame.get('actions') or {}
        return (frame.get('page')=='factor_result' and frame.get('endpoint')==device.endpoint
                and ('confirm_factors' in controls or 'select_original_factors' in controls or 'open_factor_choices' in controls)
                and (frame.get('factor_observation') or {}).get('rail'))
    if not picker and observed.get('factor_sheet_kind') in ('picker','picker_notice'):
        return observed  # prepare_picker owns carousel scrolling.
    if first.get('complete') or not sheet(observed) or (not picker and (not first.get('coverage') or not _at_top(first))):
        return observed

    current=observed
    def move(down):
        nonlocal current
        if not sheet(current) or time.monotonic()-current.get('captured_monotonic',0)>15:
            return False
        a,z=('745','420') if down else ('420','745')
        try:
            device.command('-s',device.endpoint,'shell','input','swipe','365',a,'365',z,'630')
            time.sleep(.56)
            after=device.capture()
        except (OSError, ValueError, RuntimeError, StopIteration, subprocess.SubprocessError, cv2.error) as error:
            if str(error)=='operator_stop':raise
            return False
        if not isinstance(after,dict) or after.get('endpoint')!=device.endpoint:return False
        current=after
        return bool(sheet(current))

    def settle_view(*, top_only=False):
        """Re-read a clipped picker viewport without repeating a gesture or splicing rows."""
        nonlocal current
        if not picker:
            return True
        for attempt in range(3):
            if (not sheet(current)
                    or current.get('factor_last_card') != observed.get('factor_last_card')
                    or current.get('factor_reroll_cost') != observed.get('factor_reroll_cost')
                    or set(current.get('actions',{})) != set(observed['actions'])):
                return False
            view=current['factor_observation']
            if view.get('coverage') or (top_only and not _at_top(view)) or attempt == 2:
                break
            time.sleep(.22)
            current=device.capture()
            if current.get('endpoint') != device.endpoint:
                raise RuntimeError('factor_source_device_changed')
        return True

    if picker:
        # A player may leave the card halfway down its white-factor list.
        for _ in range(8):
            first=current['factor_observation']
            if _at_top(first):break
            if not move(False):return current
        first=current['factor_observation']
        if first.get('complete') or not first.get('coverage') or not _at_top(first):
            return current
    rows=first.get('rows',[])
    complete=False
    for step in range(8):
        prior=current['factor_observation']
        if not move(True):break
        if not settle_view():return current
        data=current['factor_observation']
        if not data.get('coverage') or data['rail']['top']<=prior['rail']['top']+2:break
        rows=stitch(rows,data)
        if not rows:break
        if _at_bottom(data):
            complete=True
            break
    for _ in range(step+2):
        if not sheet(current) or _at_top(current['factor_observation']):break
        previous=current['factor_observation']['rail']['top']
        if not move(False) or current['factor_observation']['rail']['top']>=previous-2:break
    if current.get('page')!='factor_result':return current
    if complete and not settle_view(top_only=True):return current
    top=current.get('factor_observation') or {}
    if (complete and sheet(current) and top.get('coverage') and _at_top(top)
            and signature(top)==signature(first)
            and current.get('factor_reroll_cost')==observed.get('factor_reroll_cost')
            and set(current.get('actions',{}))==set(observed['actions'])):
        top.update(rows=rows,complete=True,scope='all_pages',visible_signature=signature(first))
    else:
        top.update(complete=False,scope='partial')
    current['factor_observation']=top
    return current
