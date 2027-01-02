"""One fresh observed input. Only the monthly runner may authorize existing RP jelly."""
import hashlib
import time
from pathlib import Path

from core.action_recovery import action_boundary, require_fresh_observation, ReobserveRequired
from core.image_io import decode_screenshot
from core.passive_popup_runtime import without_passive_popup
from core.racing_carnival.live import same_candidate
from core.racing_carnival.journal import atomic_write
from core.support_library.live import SupportDevice
from .observer import observe


def tokens_for(image, ocr):
    rows,_=ocr(image,use_cls=False)
    return [dict(text=text,confidence=float(conf),bbox=[
        int(min(x)),int(min(y)),int(max(x)),int(max(y))])
        for corners,text,conf in rows or [] for x,y in [zip(*corners)]]


class MonthlyDevice(SupportDevice):
    pending=False

    def capture(self):
        raw=self.command('-s',self.endpoint,'exec-out','screencap','-p')
        stamp=time.monotonic()
        image=decode_screenshot(raw)
        if image is None or image.shape[:2]!=(1280,720):
            raise RuntimeError('monthly_match_portrait_720_required')
        tokens=tokens_for(image,self.ocr)
        observed=observe(image,tokens,raw=raw,ocr=self.ocr,pending=self.pending)
        # The common popup owner uses the original same-frame footer.
        path=self.output_dir/(str(time.time_ns())+'.png')
        path.write_bytes(raw)
        observed.update(endpoint=self.endpoint,frame_sha256=hashlib.sha256(raw).hexdigest(),
                        screen_size=[720,1280],captured_monotonic=stamp,screenshot_path=str(path),
                        tutorial_footer=[t for t in tokens if t['bbox'][1]>=1166])
        self._latest=observed
        return observed

    @action_boundary
    @without_passive_popup
    def step(self,action,stop,expected,authorize):
        if stop.is_set():
            raise RuntimeError('operator_stop')
        fresh=self.capture()
        candidate=fresh['actions'].get(action)
        if (fresh['page']!=expected['page'] or not candidate
                or not same_candidate(candidate,expected['actions'][action])):
            raise ReobserveRequired(action,fresh)
        swipe='swipe' in candidate
        values=candidate['swipe' if swipe else 'point']
        if (len(values)!=(5 if swipe else 2)
                or any(type(v) is not int or not 0<v<limit for v,limit in zip(values,(720,1280,720,1280,1501)))):
            raise RuntimeError('monthly_match_target_invalid')
        require_fresh_observation(fresh,action)
        if stop.is_set():
            raise RuntimeError('operator_stop')
        # Authorize from this exact frame, then persist the intent before input.
        authorize(fresh)
        self.command('-s',self.endpoint,'shell','input','swipe' if swipe else 'tap',*map(str,values))
        if stop.wait(.45 if swipe else .32):
            raise RuntimeError('operator_stop')
        after=self.capture()
        receipt=dict(action_id=action,performed=True,source_frame_sha256=fresh['frame_sha256'],
                     source_screenshot_path=fresh['screenshot_path'],observation=after)
        atomic_write(Path(self.output_dir)/(str(time.time_ns())+'-receipt.json'),receipt)
        return receipt
