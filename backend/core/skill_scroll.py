"""One bounded, overlapping skill-list gesture shared by capture and selection."""
import cv2
import numpy as np
SKILL_LIST_VISIBLE_TOP = 468
SKILL_LIST_VISIBLE_BOTTOM = 956
SKILL_OVERLAP_TRAVEL_PX = 360
MAX_SKILL_OVERLAP_TRAVEL_PX = 490
MAX_SKILL_OVERLAP_SHIFT = 378
LEGACY_SKILL_OVERLAP_SWIPE = {'name': 'row-overlap-hold', 'start': [360, 980], 'end': [360, 980 - MAX_SKILL_OVERLAP_TRAVEL_PX], 'duration_ms': 120, 'hold_ms': 240, 'start_nudge_px': 12, 'release_settle_ms': 60}
LEGACY_SKILL_OVERLAP_SWIPE_460 = {**LEGACY_SKILL_OVERLAP_SWIPE, 'start': [360, 980], 'end': [360, 520]}
SKILL_OVERLAP_SWIPE = {**LEGACY_SKILL_OVERLAP_SWIPE, 'start': [360, 860], 'end': [360, 860 - SKILL_OVERLAP_TRAVEL_PX]}
_SCROLL_STEP_FRACTIONS = (0.22, 0.44, 0.64, 0.80, 0.92, 1.00)


def is_skill_overlap_swipe(profile):
    """New captures use 360px travel above the toolbar; retained manifests may use 460/490."""
    return profile in (SKILL_OVERLAP_SWIPE, LEGACY_SKILL_OVERLAP_SWIPE_460, LEGACY_SKILL_OVERLAP_SWIPE)


def skill_overlap_profile_for_points(start, end):
    """Bind observer-advertised points to a known held-gesture profile."""
    return next((p for p in (SKILL_OVERLAP_SWIPE, LEGACY_SKILL_OVERLAP_SWIPE_460, LEGACY_SKILL_OVERLAP_SWIPE)
                 if start == p['start'] and end == p['end']), None)

def skill_list_frames_match(source, current):
    """Keep rows stable; animated footer buttons and floating toolbar are not list identity.

    Callers separately require the skills page, current Pt and authorized
    controls/transaction evidence. Do not use this pixel comparison alone to
    authorize a purchase or a no-purchase return.
    """
    if source is None or current is None or source.shape != (1280, 720, 3) or (current.shape != source.shape):
        return False
    diff = cv2.absdiff(source[470:SKILL_LIST_VISIBLE_BOTTOM, 30:690], current[470:SKILL_LIST_VISIBLE_BOTTOM, 30:690])
    if int(diff.max()) <= 10:
        return True
    if int(diff[:, :450].max()) <= 10 and float((diff.max(axis=2) > 10).mean()) <= 0.01:
        return True
    # Gold scenario skill cards (e.g. UAF 爆热的闪耀！) sweep an additive shimmer
    # across the full card width. Confirm >=90% of the card region is static and
    # the dark printed text ink has zero vertical displacement.
    card_diff = cv2.absdiff(source[470:SKILL_LIST_VISIBLE_BOTTOM, 30:480], current[470:SKILL_LIST_VISIBLE_BOTTOM, 30:480])
    if float((card_diff.max(axis=2) <= 12).mean()) < 0.90:
        return False
    ga = cv2.cvtColor(source[470:SKILL_LIST_VISIBLE_BOTTOM, 145:464], cv2.COLOR_BGR2GRAY)
    gb = cv2.cvtColor(current[470:SKILL_LIST_VISIBLE_BOTTOM, 145:464], cv2.COLOR_BGR2GRAY)
    unlit = np.maximum(ga, gb) < 185
    ink_a = (ga < 120) & unlit
    ink_b = (gb < 120) & unlit
    if min(int(ink_a.sum()), int(ink_b.sum())) < 200:
        return False
    kernel = np.ones((3, 3), np.uint8)
    near_a = cv2.dilate((ga < 125).astype(np.uint8), kernel).astype(bool)
    near_b = cv2.dilate((gb < 125).astype(np.uint8), kernel).astype(bool)
    agree = min(float((ink_a & near_b).sum() / ink_a.sum()), float((ink_b & near_a).sum() / ink_b.sum()))
    if agree < 0.96:
        return False
    ea = cv2.Sobel(ga, cv2.CV_32F, 1, 1, ksize=3)
    eb = cv2.Sobel(gb, cv2.CV_32F, 1, 1, ksize=3)
    c0 = float(np.sum(ea * eb) / (np.linalg.norm(ea) * np.linalg.norm(eb) + 1e-6))
    if c0 < 0.72:
        return False
    for dy in (-3, -2, -1, 1, 2, 3):
        sa = ea[max(0, dy):ea.shape[0] + min(0, dy)]
        sb = eb[max(0, -dy):eb.shape[0] - max(0, dy)]
        c = float(np.sum(sa * sb) / (np.linalg.norm(sa) * np.linalg.norm(sb) + 1e-6))
        if c > c0 + 1e-4:
            return False
    return True

def skill_overlap_shell(*, reverse=False, travel_px=SKILL_OVERLAP_TRAVEL_PX):
    """Keep the touch down at the endpoint before releasing, in one ADB call."""
    x, y = SKILL_OVERLAP_SWIPE['start']
    end_x, end_y = SKILL_OVERLAP_SWIPE['end']
    if type(reverse) is not bool or type(travel_px) is not int or (not 12 <= travel_px <= MAX_SKILL_OVERLAP_TRAVEL_PX) or (not reverse and travel_px not in (SKILL_OVERLAP_TRAVEL_PX, 460, MAX_SKILL_OVERLAP_TRAVEL_PX) and (not 12 <= travel_px <= 45)):
        raise ValueError('skill_overlap_gesture_invalid')
    if reverse:
        x, y, end_x, end_y = (end_x, end_y, x, min(940, end_y + travel_px))
    else:
        end_y = y - travel_px
    return _held_scroll_shell(x, y, end_x, end_y)

MAX_SKILL_NUDGE_PX = 220


def reviewed_list_displacement(source, live):
    """Signed shift of printed text, for scroll direction only.

    Full-page swipes accumulate drift in long lists. Match only the shared
    band of text: the icon, discount, cart and controls may animate or repeat.
    No match here, including an exact match, can identify an item for purchase.
    """
    if source is None or live is None or source.shape != (1280,720,3) or live.shape != source.shape:
        return None
    def ink(im):
        mono = cv2.cvtColor(im[475:SKILL_LIST_VISIBLE_BOTTOM,145:464],cv2.COLOR_BGR2GRAY)
        return (mono<135).astype(np.float32)
    a,b = ink(source),ink(live)
    n = len(a)
    dots = cv2.matchTemplate(np.pad(b,((n-1,n-1),(0,0))),a,cv2.TM_CCORR).ravel()
    offsets = np.arange(1-n,n)
    left = np.r_[0,np.cumsum(a.sum(1))]
    right = np.r_[0,np.cumsum(b.sum(1))]
    na = left[np.minimum(n,n-offsets)]-left[np.maximum(0,-offsets)]
    nb = right[np.minimum(n,n+offsets)]-right[np.maximum(0,offsets)]
    usable = (np.minimum(na,nb)>=240) & (np.abs(offsets)<=460)
    score = np.where(usable,2*dots/(na+nb+1),0)
    best = int(np.argmax(score))
    dy = int(offsets[best])
    if score[best]<.76 or score[best]-np.max(score[np.abs(offsets-dy)>5])<.04:
        return None
    return dy


def skill_nudge_shell(*, reverse=False, travel_px=140):
    """Micro-nudge the list smoothly to uncover an edge-clipped row."""
    if type(reverse) is not bool or type(travel_px) is not int or (not 12 <= travel_px <= MAX_SKILL_NUDGE_PX):
        raise ValueError('skill_nudge_gesture_invalid')
    if reverse:
        return _held_scroll_shell(360, 520, 360, 520 + travel_px)
    return _held_scroll_shell(360, 940, 360, 940 - travel_px)


def skill_rewind_shell():
    """Rewind at the observer's existing coordinates, with a held release."""
    return _held_scroll_shell(360, 610, 360, 900)

def _held_scroll_shell(x, y, end_x, end_y):
    nudge = SKILL_OVERLAP_SWIPE['start_nudge_px'] * (1 if end_y > y else -1)
    release = f'input touchscreen motionevent UP {end_x} {end_y}'
    commands = ['set -e', f"trap '{release}' EXIT", f'input touchscreen motionevent DOWN {x} {y}', f'input touchscreen motionevent MOVE {x} {y + nudge}']
    step_sleep = SKILL_OVERLAP_SWIPE['duration_ms'] / (1000 * len(_SCROLL_STEP_FRACTIONS))
    for frac in _SCROLL_STEP_FRACTIONS:
        commands.append(f'sleep {step_sleep:.3f}')
        commands.append(f'input touchscreen motionevent MOVE {x} {round(y + (end_y - y) * frac)}')
    commands.extend([f"sleep {SKILL_OVERLAP_SWIPE['hold_ms'] / 1000:.3f}", f'input touchscreen motionevent MOVE {end_x} {end_y}', f"sleep {SKILL_OVERLAP_SWIPE['release_settle_ms'] / 1000:.3f}", release, 'trap - EXIT'])
    return '; '.join(commands)

def measure_skill_overlap(before, after):
    """Verify actual text translation, not the distance of the input gesture."""
    if before is None or after is None or before.shape != (1280, 720, 3) or (after.shape != before.shape):
        return dict(verified=False, reason='skill_scroll_image_invalid')
    span = SKILL_LIST_VISIBLE_BOTTOM - SKILL_LIST_VISIBLE_TOP
    before = cv2.cvtColor(before[SKILL_LIST_VISIBLE_TOP:SKILL_LIST_VISIBLE_BOTTOM, 40:520], cv2.COLOR_BGR2GRAY)
    after = cv2.cvtColor(after[SKILL_LIST_VISIBLE_TOP:SKILL_LIST_VISIBLE_BOTTOM, 40:520], cv2.COLOR_BGR2GRAY)
    before_ink, after_ink = (before[:, 110:] < 125, after[:, 110:] < 125)

    def agreement(shift):
        shift = round(float(shift))
        if shift <= 0 or shift >= before_ink.shape[0]:
            return 0.0
        pad = 6
        if before_ink.shape[0] - shift > 2 * pad + 32:
            a, b = (before_ink[shift + pad:-pad], after_ink[pad:-shift - pad])
            if min(a.sum(), b.sum()) < 100:
                a, b = (before_ink[shift:], after_ink[:-shift])
        else:
            a, b = (before_ink[shift:], after_ink[:-shift])
        if min(a.sum(), b.sum()) < 100:
            return 0.0
        kernel = np.ones((3, 3), np.uint8)
        near_a = cv2.dilate(a.astype(np.uint8), kernel).astype(bool)
        near_b = cv2.dilate(b.astype(np.uint8), kernel).astype(bool)
        return min(float((a & near_b).sum() / a.sum()), float((b & near_a).sum() / b.sum()))

    search_band = before[:, 110:]
    template_band = after[:, 110:]
    proposals: list[tuple[int, float]] = []
    for y0 in (20, 120, 220, 320):
        if y0 + 100 > template_band.shape[0] or after_ink[y0:y0 + 100].sum() < 50:
            continue
        res = cv2.matchTemplate(search_band, template_band[y0:y0 + 100], cv2.TM_CCOEFF_NORMED)
        _, max_val, _, max_loc = cv2.minMaxLoc(res)
        cand_shift = int(max_loc[1]) - y0
        if max_val >= 0.75 and 1 <= cand_shift <= MAX_SKILL_OVERLAP_SHIFT:
            proposals.append((cand_shift, float(max_val)))
    if proposals:
        candidate_shifts = sorted({
            cand + delta
            for cand, _ in proposals
            for delta in (-1, 0, 1)
            if 1 <= cand + delta <= MAX_SKILL_OVERLAP_SHIFT
        })
        if candidate_shifts:
            winner = max(candidate_shifts, key=agreement)
            score = agreement(winner)
            strong_support = (
                any(val >= 0.85 and abs(cand - winner) <= 2 for cand, val in proposals)
                or sum(1 for cand, _ in proposals if abs(cand - winner) <= 2) >= 2
            )
            if score >= 0.95 and strong_support:
                max_corr = max(val for cand, val in proposals if abs(cand - winner) <= 2)
                return dict(
                    verified=True,
                    shift=round(float(winner), 2),
                    overlap=round(span - float(winner), 2),
                    inliers=max(10, int(round(max_corr * 100))),
                    text_agreement=round(score, 4),
                )

    detector = cv2.SIFT_create(nfeatures=1800)
    key_before, desc_before = detector.detectAndCompute(before, None)
    key_after, desc_after = detector.detectAndCompute(after, None)
    if desc_before is None or desc_after is None:
        return dict(verified=False, reason='skill_scroll_features_missing')
    matches = cv2.BFMatcher().knnMatch(desc_before, desc_after, k=2)
    offsets = [np.array(key_before[a.queryIdx].pt) - np.array(key_after[a.trainIdx].pt) for pair in matches if len(pair) == 2 for a, b in [pair] if a.distance < 0.65 * b.distance]
    shifts = np.array([dy for dx, dy in offsets if abs(dx) < 2 and 1 <= dy < span])
    if not len(shifts):
        return dict(verified=False, reason='skill_scroll_translation_missing')
    candidates = sorted({round(float(value)) for value in shifts})
    winner = max(candidates, key=agreement)
    inliers = shifts[abs(shifts - winner) < 2]
    shift = float(np.median(inliers))
    score = agreement(shift)
    verified = 1 <= shift <= MAX_SKILL_OVERLAP_SHIFT and len(inliers) >= 10 and (score >= 0.95)
    return dict(verified=verified, shift=round(shift, 2), overlap=round(span - shift, 2), inliers=len(inliers), text_agreement=round(score, 4))
