"""Offline detail, consultation, outing and tournament screen readers."""

import re
from bisect import bisect_right

import numpy as np

from .color_classifier import COLORS
from .home_parser import hsv, pink
from .layout_profiles import TW_PC_1920X1080
from .ocr_backend import ScreenReader
from .training_parser import course_color


def reconcile_discipline_ledger(discipline_levels, color_totals, *, observed_levels=None):
    """Check independent sums and optional visible slots without repairing either input."""
    if len(color_totals) != 3 or len(discipline_levels) != 3 or any(
            len(row) != 5 for row in discipline_levels):
        raise ValueError("Expected three totals and a 3 x 5 discipline ledger")
    if observed_levels is not None and (len(observed_levels) != 3 or any(
            len(row) != 5 for row in observed_levels)):
        raise ValueError("Expected a 3 x 5 observation")
    issues, sums = [], []
    for i, (row, total) in enumerate(zip(discipline_levels, color_totals)):
        complete = all(type(n) is int and 1 <= n <= 100 for n in row)
        value = sum(row) if complete else None
        sums.append(value)
        if any(n is not None and (type(n) is not int or not 1 <= n <= 100) for n in row):
            issues.append(f"discipline_levels[{i}] outside 1..100")
        if total is not None and (type(total) is not int or not 5 <= total <= 500):
            issues.append(f"color_totals[{i}] outside 5..500")
        elif value is not None and total is not None and value != total:
            issues.append(f"color_totals[{i}] observed {total}, ledger {value}")
        if observed_levels is not None:
            for j, (old, seen) in enumerate(zip(row, observed_levels[i])):
                if old is not None and seen is not None and old != seen:
                    issues.append(f"discipline_levels[{i}][{j}] observed {seen}, ledger {old}")
    complete = None not in sums and None not in color_totals
    return dict(consistent=False if issues else (True if complete else None),
                computed_totals=sums, discrepancies=issues)


def parse_uaf_info(frame, profile=TW_PC_1920X1080, *, ocr=None):
    r = ScreenReader(frame, profile, "uaf_info", ocr)
    boxes = r.boxes
    title = r.line("title", boxes["title"])
    present = profile.matches(title, "info")
    levels = [[r.num(f"discipline_levels[{i}][{j}]", box, r"""Lv\.?([0-9]{1,3})['"]?""", 1, 100)
               if present else None for j, box in enumerate(row)]
              for i, row in enumerate(boxes["levels"])]
    totals = [r.num(f"color_totals[{i}]", box, r"([0-9]{1,3})", 5, 500) if present else None
              for i, box in enumerate(boxes["totals"])]
    heat = []
    for i, box in enumerate(boxes["heat"]):
        label = r.line(f"heat_remaining[{i}]", box) if present else ""
        area = pink(r.crop(box)).sum()
        count = None
        if area > 180 and (m := re.fullmatch(r"[還还]?剩([1-5])次", label)):
            count = int(m[1])
        elif area < 45 and label.startswith("限定"):
            count = 0
        heat.append(count)
    return r.finish(dict(present=present, discipline_levels=levels, color_totals=totals,
                         heat_remaining=heat, ledger=reconcile_discipline_ledger(levels, totals)))


def parse_soudan_modal(frame, profile=TW_PC_1920X1080, *, ocr=None):
    r = ScreenReader(frame, profile, "soudan", ocr)
    b = r.boxes
    present = r.line("title", b["title"]) == profile.vocab["soudan"]
    current, preview = [[course_color(r.crop(box)) if present else None for box in b[key]]
                        for key in ("current", "preview")]
    label = r.line("remaining", b["remaining"]) if present else ""
    remaining = re.search(r"[次數数]([0-3])(?:[▶→>]?([0-3]))?$", label)
    count = int(remaining[1]) if remaining else None
    if present:
        # The current count and post-consult preview occupy separate fixed
        # locations. At reduced client size full-line OCR can turn 次數 or
        # the arrow into other glyphs (e.g. 可離量次3》2); don't let that
        # obscure the clearly visible *current* count to the left of it.
        x, y, _, bottom = b["remaining"]
        observed = r.num("remaining.current", (x+97, y+1, x+133, bottom), r"([0-3])", 0, 3)
        if observed is not None:
            count = observed
    options = None
    if present and count is not None and all(current):
        options = []
        pairs = [(source, target) for source in COLORS for target in COLORS if target != source]
        for pair, box in zip(pairs, b["options"]):
            _, _, v = hsv(r.crop(box))
            # Disabled source groups have dim gray buttons. A selected option
            # still carries the colored target swatch inside its selection frame.
            if count and pair[0] in current and np.mean(v > 208) > .13:
                options.append(pair)
    return r.finish(dict(present=present, current_colors=current, preview_colors=preview,
                         options=options, consultation_remaining=count))


def parse_ryoka_screen(frame, profile=TW_PC_1920X1080, *, ocr=None):
    r = ScreenReader(frame, profile, "ryoka", ocr)
    b = r.boxes
    title = r.line("title", b["title"])
    name = r.line("name", b["name"])
    outing = profile.matches(title, "outing") and profile.matches(name, "ryoka", "都留岐淳花")
    event = r.line("event", b["event"])
    choice = r.line("choice", b["choice"])
    unlock = event.startswith("射穿的是") and re.search(r"都留岐[涼凉]花", choice) is not None
    markers = []
    for box in b["markers"]:
        h, s, v = hsv(r.crop(box))
        blue = (h >= 85) & (h <= 108) & (s > 110) & (v > 155)
        gray = (s < 20) & (v >= 140) & (v <= 235)
        outline = (s < 40) & (v < 165)
        state = None
        if outing:
            if blue.mean() > .40:
                state = True
            elif gray.mean() > .35 and outline.mean() > .05 and blue.mean() < .04:
                state = False
        markers.append(state)
    completed = None
    if all(m is not None for m in markers) and markers == sorted(markers, reverse=True):
        completed = sum(markers)
    return r.finish(dict(unlock_event=unlock, outing_selection=outing,
                         ryoka_unlocked=True if outing else None,
                         progress_markers=markers, outings_completed=completed))


_STAGES = ("TEST STAGE", "TRIALS 1st STAGE", "TRIALS 2nd STAGE", "TRIALS 3rd STAGE", "SHOW DOWN")


def _stage(text):
    for stage in _STAGES:
        if stage.upper().replace(" ", "") in text.upper():
            return stage
    return None


def parse_uaf_race_screen(frame, profile=TW_PC_1920X1080, *, ocr=None,
                          stage_context=None, prior_color_wins=None):
    """Optional stage from the pre-screen and cumulative receipts BEFORE this event.

    Detail and summary images of the same result are alternative views. Reuse
    the same prior receipt for either view. A partial tally cannot allocate wins.
    """
    r = ScreenReader(frame, profile, "tournament", ocr)
    b = r.boxes
    pre = _stage(r.line("live_stage", b["live_stage"]))
    title = r.line("result_title", b["result_title"])
    summary = r.line("summary_title", b["summary_title"])
    details = profile.matches(title, "result", "大會結果")
    victory = profile.matches(summary, "victory", "粽合優勝", "總合優勝")
    phase = "settlement" if details or victory else ("pre" if pre else None)
    stage = _stage(r.line("summary_stage", b["summary_stage"])) if victory else pre
    if stage_context is not None:
        if stage_context not in _STAGES or (stage and stage != stage_context):
            raise ValueError("Invalid or conflicting observed tournament stage")
        if phase is not None and stage is None:
            stage = stage_context
    tally = None
    if phase == "settlement":
        tally = r.num("win_tally", b["wins" if details else "summary_wins"], r"([0-9]{1,2})\.?", 0, 15)
    event_wins = [tally // 3]*3 if tally in (0, 15) else [None]*3
    prior = prior_color_wins
    if prior is None and stage == _STAGES[0]:
        prior = (0, 0, 0)
    if prior is not None:
        limit = 5*_STAGES.index(stage) if stage else 20
        if len(prior) != 3 or any(type(n) is not int or not 0 <= n <= limit for n in prior):
            raise ValueError("Invalid cumulative wins before this tournament")
    cumulative = [None]*3
    if prior is not None and phase == "pre":
        cumulative = list(prior)
    if prior is not None and phase == "settlement" and None not in event_wins:
        cumulative = [p+n for p,n in zip(prior, event_wins)]
    bonus = None
    if None not in cumulative:
        thresholds = (1, 5, 10, 15, 20)
        awards = (0, 1, 3, 7, 12, 17)
        bonus = sum(awards[bisect_right(thresholds, n)] for n in cumulative)
    return r.finish(dict(stage=stage, phase=phase, win_tally=tally, event_count=15 if phase else None,
                         event_color_wins=event_wins, cumulative_color_wins=cumulative,
                         permanent_training_bonus_pct=bonus))
