"""Shared, read-only global-home evidence; recognition never submits input."""
from __future__ import annotations

from typing import Sequence

import cv2
import numpy as np

def _tp_rp_status_hud(hsv: np.ndarray) -> bool:
    """The fixed status controls also identify homes with a silver rank badge."""
    tp = hsv[27:66, 162:207]
    rp = hsv[27:66, 405:453]
    orange_tp = np.mean((tp[:, :, 0] >= 5) & (tp[:, :, 0] <= 38)
                        & (tp[:, :, 1] > 70) & (tp[:, :, 2] > 100))
    blue_rp = np.mean((rp[:, :, 0] >= 90) & (rp[:, :, 0] <= 125)
                      & (rp[:, :, 1] > 55) & (rp[:, :, 2] > 120))
    plus = [hsv[45:78, 365:395], hsv[44:78, 570:601]]
    green_plus = [np.mean((roi[:, :, 0] >= 38) & (roi[:, :, 0] <= 92)
                          & (roi[:, :, 1] > 70) & (roi[:, :, 2] > 80)) for roi in plus]
    return bool(orange_tp > .15 and blue_rp > .15 and min(green_plus) > .35)


def _canonical(image: np.ndarray | None) -> np.ndarray | None:
    if image is None or image.ndim != 3 or image.shape[2] != 3:
        return None
    if image.shape[:2] == (1280, 720):
        return image
    if image.shape[:2] == (2560, 1440):
        return cv2.resize(image, (720, 1280), interpolation=cv2.INTER_AREA)
    return None


def _gold_rank_hud(hsv: np.ndarray) -> bool:
    """Rank wreath + red score ribbon in the fixed HUD, not home artwork."""
    badge = hsv[20:118, 0:155]
    gold = ((badge[:, :, 0] >= 12) & (badge[:, :, 0] <= 38)
            & (badge[:, :, 1] >= 90) & (badge[:, :, 2] >= 130))
    if float(np.mean(gold)) <= .20:
        return False
    _count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(gold.astype(np.uint8), 8)
    wreath = [(x, y, width, height) for x, y, width, height, area in stats[1:]
              if 30 <= width <= 80 and 40 <= height <= 95 and area >= 700]
    aligned_sides = any(left[0] < 55 and 75 <= right[0] <= 130
                        and abs(left[1] - right[1]) <= 20
                        for left in wreath for right in wreath)
    ribbon = hsv[116:150, 0:160]
    red = (((ribbon[:, :, 0] <= 10) | (ribbon[:, :, 0] >= 170))
           & (ribbon[:, :, 1] >= 100) & (ribbon[:, :, 2] >= 120))
    return bool(aligned_sides and float(np.mean(red)) > .25)


def home_layout_anchors(image: np.ndarray | None) -> tuple[bool, bool, bool]:
    image = _canonical(image)
    if image is None:
        return False, False, False
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)

    def ratio(y0: float, y1: float, x0: float, x1: float, kind: str) -> float:
        region = hsv[int(1280*y0):int(1280*y1), int(720*x0):int(720*x1)]
        if kind == "blue":
            mask = ((region[:, :, 0] >= 90) & (region[:, :, 0] <= 125)
                    & (region[:, :, 1] > 55) & (region[:, :, 2] > 120))
        elif kind == "white":
            mask = (region[:, :, 1] < 65) & (region[:, :, 2] > 175)
        else:
            mask = ((region[:, :, 0] >= 38) & (region[:, :, 0] <= 92)
                    & (region[:, :, 1] > 70) & (region[:, :, 2] > 80))
        return float(np.mean(mask))

    tp_rp_hud = _tp_rp_status_hud(hsv)
    white_hud = (
        ratio(0, .13, .20, .82, "white") > .35
        or (tp_rp_hud and ratio(.061, .097, .236, .743, "white") > .30)
    )
    hud = ((ratio(.02, .13, 0, .18, "blue") > .15 or _gold_rank_hud(hsv) or tp_rp_hud)
           and white_hud
           and ratio(0, .12, .80, 1, "green") > .10)
    selected = ratio(.90, .99, .35, .65, "blue") > .30
    # Home artwork overlaps the footer: .45 rejected the real decorated home.
    navigation = selected and ratio(.90, .99, 0, 1, "white") > .28
    return bool(hud), bool(navigation), bool(selected)


def has_large_low_texture_panel(image: np.ndarray) -> bool:
    image = _canonical(image)
    if image is None:
        return True
    gray = cv2.cvtColor(image[250:1160, 50:700], cv2.COLOR_BGR2GRAY).astype(np.float32)
    mean = cv2.boxFilter(gray, -1, (9, 9), normalize=True)
    square = cv2.boxFilter(gray * gray, -1, (9, 9), normalize=True)
    low_texture = (np.sqrt(np.maximum(square - mean * mean, 0.0)) <= 2).astype(np.uint8)
    _count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(low_texture, 8)
    return any(area >= 50_000 and width >= 180 and height >= 180
               for _x, _y, width, height, area in stats[1:])


def has_blocking_home_overlay(image: np.ndarray, buttons: Sequence[object] = ()) -> bool:
    image = _canonical(image)
    if image is None or has_large_low_texture_panel(image):
        return True
    hsv = cv2.cvtColor(image, cv2.COLOR_BGR2HSV)
    body = hsv[int(1280*.22):int(1280*.75), int(720*.08):int(720*.92)]
    light = np.mean((body[:, :, 1] < 55) & (body[:, :, 2] > 185))
    middle_green = any(
        isinstance(button, dict) and button.get("kind") == "primary_green"
        and 720*.25 <= button.get("center", (0, 0))[0] <= 720*.75
        and 1280*.55 <= button.get("center", (0, 0))[1] <= 1280*.75
        for button in buttons)
    if not middle_green and light > .35:
        # Settlement/reconnect don't have the entry perceptor's button list.
        middle = hsv[704:960, 180:541]
        green = cv2.inRange(middle, (38, 70, 80), (92, 255, 255))
        _count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(green, 8)
        middle_green = any(
            w >= 90 and h >= 30 and area >= 2000 and area >= 0.50 * w * h
            for _x, _y, w, h, area in stats[1:]
        )
    return bool(light > .35 and middle_green)


def has_completion_banner(image: np.ndarray, *, require_strip=False) -> bool:
    """Read the light card and pink completion stamp on a canonical portrait frame.

    Home already has navigation and artwork anchors. Elsewhere require the
    narrow, bordered strip too, so a pink icon on a light dialog isn't a toast.
    """
    if require_strip:
        # The blank margins stay light even when the reward text changes.
        # Most pages fail here, before allocating masks or converting colours.
        if (int(image[84, 570, 2]) < 170 or int(image[36, 42, 1]) < 170
                or int(image[84, 42, 0]) < 170 or int(image[36, 570, 2]) < 170
                or int(image[84, 570, 0]) < 170):
            return False
        # A few scanlines reject blank white panels before the full stamp test.
        stripe = image[44:86:10, 610:700]
        if cv2.countNonZero(cv2.inRange(stripe, (60, 0, 140), (230, 150, 255))) < 12:
            return False
    stamp = cv2.cvtColor(image[25:100, 610:700], cv2.COLOR_BGR2HSV)
    pink = cv2.inRange(stamp, (150, 101, 141), (179, 255, 255))
    if cv2.countNonZero(pink) < .12 * pink.size:
        return False
    banner = cv2.cvtColor(image[25:95, 30:700], cv2.COLOR_BGR2HSV)
    light = cv2.inRange(banner, (0, 0, 176), (179, 64, 255))
    if cv2.countNonZero(light) < .50 * light.size:
        return False
    if not require_strip:
        return True
    # Check two long, thin grey lines about 78 px apart. A white card
    # against a darker screen also has contrast, but no paired outline.
    edge = cv2.inRange(image[10:111, 48:580:8], (75, 45, 50), (185, 160, 165))
    rows = np.flatnonzero(np.count_nonzero(edge, axis=1) >= .85 * edge.shape[1])
    return bool(2 <= len(rows) <= 10 and rows[0] <= 20 and rows[-1] >= 78
                and 74 <= rows[-1] - rows[0] <= 84)


def global_home_portal_point(image: np.ndarray | None) -> tuple[int, int] | None:
    native = image
    image = _canonical(image)
    if image is None:
        return None
    hud, navigation, selected = home_layout_anchors(image)
    if not navigation or not selected:
        return None
    if not hud:
        # A login/mission-complete toast can cover TP/RP while the selected
        # home tab and career artwork remain fully visible. Its white banner
        # plus pink completion stamp is a distinct foreground, not a dialog.
        if not has_completion_banner(image):
            return None
    if has_blocking_home_overlay(image):
        return None
    # A HUD alone can survive a setup/modal transition. Require the actual
    # bottom-right career portal, not a central Continue/confirm button.
    hsv = cv2.cvtColor(image[990:1160, 360:720], cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, (38, 70, 80), (92, 255, 255))
    _count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(green, 8)
    candidates = [(x,y,w,h,area) for x,y,w,h,area in stats[1:]
        if x+360 >= 400 and y+990 >= 1020 and w >= 80 and 30 <= h <= 100 and area >= 1500]
    if not candidates:
        return None
    x,y,width,height,_area = max(candidates, key=lambda row: row[4])
    scale = native.shape[1]/720
    return round((x+360+width/2)*scale), round((y+990+height/2)*scale)


def is_global_home(image: np.ndarray | None) -> bool:
    return global_home_portal_point(image) is not None
