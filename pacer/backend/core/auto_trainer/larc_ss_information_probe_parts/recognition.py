"""Frame recognition for the SS information probe."""
import re

import cv2
import numpy as np


def verify_information_close(image, reader, template_loader):
    """Verify only this frame's exact information title and Close control.

    Unreadable reward rows stay unknown. This is not an information scan and
    does not establish participant rewards, numeric values or a completed scan.
    """
    from core.auto_trainer.larc_preview_text import _frame, _reader, _line
    from core.auto_trainer.transition_wait import connecting_overlay_visible
    from core.auto_trainer.larc_control_wait import modal_content_pending
    from core.auto_trainer.safe_advance import SafeAdvancePlanner
    frame = _frame(image)
    if (frame is None or connecting_overlay_visible(frame) or modal_content_pending(frame)
            or SafeAdvancePlanner._looks_like_confirm_modal_panel(frame)):
        return None
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    if ((hsv[40:85,120:580,1]>100)&(hsv[40:85,120:580,2]>190)).mean()<.55:
        return None
    try:
        read = _reader(reader)
        title = _line(frame, (170,30,550,97), read)
        if title != "群星赛信息":
            return None
        # These are the established navigation ROI/template, not desktop
        # coordinates and not a general modal-close heuristic.
        grey = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
        template = template_loader("close")
        x1,y1,x2,y2 = 215,1138,510,1234
        _,score,_,loc = cv2.minMaxLoc(cv2.matchTemplate(
            grey[y1:y2,x1:x2], template, cv2.TM_CCOEFF_NORMED))
        if score < .85:
            return None
        label = frame[1148:1228,250:470]
        colors = cv2.cvtColor(label, cv2.COLOR_BGR2HSV)
        points = cv2.findNonZero(((colors[:,:,0]>=8)&(colors[:,:,0]<40)
            &(colors[:,:,1]>45)&(colors[:,:,2]<200)).astype('uint8'))
        if points is None:
            return None
        x,y,w,h = cv2.boundingRect(points)
        if w<25 or h<15:
            return None
        close = _line(label, (max(0,x-2),max(0,y-2),
            min(label.shape[1],x+w+2),min(label.shape[0],y+h+2)), read)
        if close != "关闭":
            return None
        width,height = image.shape[1],image.shape[0]
        point = [round((x1+loc[0]+template.shape[1]/2)*width/720),
                 round((y1+loc[1]+template.shape[0]/2)*height/1280)]
        return {"page_verified":True, "close":point,
                "verified_text":title+"\n"+close,
                "verification_scope":"current_frame_title_and_close_only"}
    except (OSError,RuntimeError,ValueError,TypeError,cv2.error):
        return None


def _training_hud_comparison(before, after):
    """Preserve the pixel fast path; supplement only already verified tabs.

    Navigation can alter a stat panel's shading without changing its numbers.
    The existing numeric glyph reader supplies a second description of those
    same fixed slots. A complete matching countdown, five stats and Pt plus
    the unchanged calendar header can establish the same neutral-navigation
    return. Unreadable or changed values never turn into invented rewards.
    """
    old=cv2.resize(before,(720,1280));new=cv2.resize(after,(720,1280))
    rois=[(35,67,119,120),(165,44,370,70)]
    rois.extend((x1,856,x2,906) for x1,x2 in
                ((74,137),(187,249),(299,363),(411,477),(525,589),(612,695)))
    names=('remaining_turns','calendar','speed','stamina','power','guts','wisdom','skill_pt')
    scores={name:float(cv2.matchTemplate(old[y1:y2,x1:x2],new[y1:y2,x1:x2],
        cv2.TM_CCOEFF_NORMED).item()) for name,(x1,y1,x2,y2) in zip(names,rois)}
    result={"same":all(score>=.985 for score in scores.values()),
            "method":"pixels", "pixel_scores":scores, "semantic_fields":{},
            "conflict_fields":[]}
    if result["same"]:
        return result
    try:
        from core.main_menu_state import NUMERIC_FIELDS, _analyze_numeric_field, numeric_field_accepted
        for name in NUMERIC_FIELDS:
            left=_analyze_numeric_field(name,old,scenario="larc")
            right=_analyze_numeric_field(name,new,scenario="larc")
            accepted_left=numeric_field_accepted(left)
            accepted_right=numeric_field_accepted(right)
            result["semantic_fields"][name]={"before":left.get("value"),"after":right.get("value"),
                "before_accepted":accepted_left,"after_accepted":accepted_right}
            if accepted_left and accepted_right and left["value"]!=right["value"]:
                result["conflict_fields"].append(name)
        complete=all(row["before_accepted"] and row["after_accepted"]
                     for row in result["semantic_fields"].values())
        result["same"]=(complete and not result["conflict_fields"] and scores["calendar"]>=.985)
        result["method"]="numeric_semantics" if result["same"] else "unconfirmed"
    except (ValueError,OSError,RuntimeError,cv2.error):
        # This supplements an old pixel rejection, never weakens its fast path
        # or creates a new failure condition when a local template is absent.
        result["method"]="semantic_reader_unavailable"
    return result


def _read_locked_ss_slot(canonical, width, height):
    """Own pre-debut layout: disabled grey sixth button plus gold padlock/keyhole."""
    hsv = cv2.cvtColor(canonical, cv2.COLOR_BGR2HSV)
    body = hsv[1055:1105, 627:681]
    disabled = float(((body[:, :, 1] < 55) & (body[:, :, 2] >= 60)
                      & (body[:, :, 2] <= 185)).mean())
    lock = hsv[1022:1052, 599:624]
    gold = float(((lock[:, :, 0] >= 12) & (lock[:, :, 0] <= 35)
                  & (lock[:, :, 1] > 100) & (lock[:, :, 2] > 160)).mean())
    key = hsv[1036:1048, 605:620]
    dark = ((key[:, :, 0] >= 8) & (key[:, :, 0] <= 35)
            & (key[:, :, 1] > 90) & (key[:, :, 2] < 150)).astype(np.uint8)
    components = cv2.connectedComponentsWithStats(dark, 8)[2][1:]
    keyhole = any(5 <= w <= 9 and 9 <= h <= 12 and 35 <= area <= 75
                  for _, _, w, h, area in components)
    if disabled < .90 or gold < .55 or not keyhole:
        return None
    return {"status": "accepted", "reason": "gold_padlock_on_disabled_ss_slot",
            "bbox": [round(598*width/720), round(1020*height/1280),
                     round(709*width/720), round(1135*height/1280)],
            "disabled_ratio": round(disabled, 4), "gold_ratio": round(gold, 4)}


def _read_overseas_ss_unavailable(canonical, width, height, *, line_reader=None):
    """Detect active overseas expedition training screen where SS is unavailable."""
    from core.auto_trainer.larc_preview_text import _line, _reader

    slot = cv2.cvtColor(canonical[1035:1115, 610:698], cv2.COLOR_BGR2HSV)
    if slot.size == 0:
        return None
    dim_blue = float(
        ((slot[:, :, 0] >= 90) & (slot[:, :, 0] <= 125)
         & (slot[:, :, 1] >= 40) & (slot[:, :, 2] <= 185)).mean()
    )
    if dim_blue < 0.55:
        return None
    try:
        read = _reader(line_reader)
        cal_text = _line(canonical, (155, 35, 420, 76), read, minimum=0.80) or ""
        header_text = _line(canonical, (20, 120, 320, 180), read, minimum=0.80) or ""
    except Exception:
        return None
    if not (re.search(r"(?:经典级|高级).*[789]月", cal_text) or "海外远征" in cal_text or "海外远征" in header_text):
        return None
    return {
        "status": "accepted",
        "reason": "overseas_expedition_ss_unavailable",
        "bbox": [round(610 * width / 720), round(1035 * height / 1280),
                 round(698 * width / 720), round(1115 * height / 1280)],
        "dim_blue_ratio": round(dim_blue, 4),
        "calendar_text": cal_text,
    }
