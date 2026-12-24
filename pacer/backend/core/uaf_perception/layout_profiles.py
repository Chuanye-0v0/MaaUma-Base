"""Native client pixels, half-open BGR crops. No implicit viewport transforms."""

from dataclasses import dataclass
from types import MappingProxyType
from collections.abc import Mapping

import numpy as np

from .roi_spec import Box


# RapidOCR can emit mixed scripts even on one TW label. Normalize only the
# characters used in our vocabulary, preserving the original OCR in diagnostics.
_OCR_SCRIPT = str.maketrans("競類別詳情會結束綜優勝涼皮膚異常絕經資",
                            "竞类别详情会结束综优胜凉皮肤异常绝经资")


@dataclass(frozen=True)
class UafLayoutProfile:
    profile_id: str
    locale: str
    reference_size: tuple[int, int]
    content_rect: Box
    calibrated: bool
    vocab: Mapping
    rois: Mapping

    def matches(self, text, key, *aliases):
        recognized = text.translate(_OCR_SCRIPT)
        return any(recognized == word.translate(_OCR_SCRIPT)
                   for word in (self.vocab[key], *aliases))

    def supports_frame(self, frame):
        w, h = self.reference_size
        return (isinstance(frame, np.ndarray) and frame.dtype == np.uint8
                and frame.shape == (h, w, 3))

    def crop(self, frame, box):
        if not self.supports_frame(frame):
            raise ValueError(f"{self.profile_id} expects a native {self.reference_size} BGR frame")
        x, y, right, bottom = box
        w, h = self.reference_size
        if not (0 <= x < right <= w and 0 <= y < bottom <= h):
            raise ValueError(f"Invalid native ROI {box}")
        return frame[y:bottom, x:right]

    def screen(self, frame, name):
        if not self.calibrated or not self.supports_frame(frame):
            raise ValueError(f"No calibrated {name} geometry for this profile and frame")
        return self.rois[name]


def _columns(edges, left, top, right, bottom):
    return tuple((x + left, top, end - right, bottom) for x, end in zip(edges, edges[1:]))


def _centered(xs, left, y, right, end):
    return tuple((x - left, y, x + right, end) for x in xs)


_edges = (270, 367, 462, 557, 653, 750, 841)
_tabs = (337, 445, 552, 660, 767)
_events = (512, 578, 645, 710, 775)
_modal_slots = (343, 448, 553, 658, 763)

_hud = dict(
    vital=(442, 136, 798, 137),
    totals=tuple((180, y, 251, y + 23) for y in (328, 416, 504)),
    heat=tuple((177, y, 252, y + 23) for y in (290, 379, 468)),
)
_home = dict(
    **_hud, date=(390, 35, 566, 58), goal=(273, 55, 325, 102),
    competition=(280, 130, 309, 151), competition_title=(266, 111, 372, 134),
    competition_label=(274, 128, 361, 154), stats=_columns(_edges[:6], 37, 721, 4, 746),
    caps=_columns(_edges[:6], 44, 745, 3, 765), pt=(754, 721, 837, 761),
    badges=((647, 875, 688, 936), (587, 875, 628, 936)),
    buttons=((582, 957, 660, 989), (519, 951, 608, 992)),
    infirmary=((290, 960, 401, 991), (340, 950, 457, 991)), status=(270, 627, 411, 688),
    mood_label=(46, 121, 118, 153), mood_badge=(17, 119, 113, 155),
)
_training = dict(
    **_hud, banner=(312, 174, 342, 190), banner_icon=(148, 180, 226, 243),
    base=_columns(_edges, 5, 674, 5, 699), link=_columns(_edges, 5, 639, 5, 668),
    failure=_centered(_tabs, 60, 770, 64, 800), level=_centered(_tabs, 32, 829, 35, 849),
    gain=_centered(_tabs, 40, 807, -4, 827),
    card_headers=_centered(_tabs, 40, 851, 41, 892),
    ribbons=_centered(_tabs, 22, 940, 23, 971),
    delta=tuple((252, y, 317, y+34) for y in (320, 407, 496)),
    badges=((244, 553, 285, 609),), buttons=((166, 578, 271, 615),),
    portraits=tuple((849, y, 940, y+94) for y in range(155, 540, 96)),
)
_info = dict(
    title=(390, 31, 716, 73),
    totals=tuple((316, y, 390, y+37) for y in (235, 484, 733)),
    levels=tuple(_centered(_events, 31, y, 32, y+23) for y in (174, 423, 672)),
    icons=tuple(_centered(_events, 25, y, 25, y+39) for y in (133, 382, 631)),
    heat=tuple((477, y, 653, y+24) for y in (230, 479, 728)),
)
_soudan = dict(
    title=(440, 31, 662, 73), current=_centered(_modal_slots, 38, 303, 38, 378),
    preview=_centered(_modal_slots, 38, 508, 38, 583),
    options=_centered((318, 406, 509, 597, 699, 787), 33, 830, 33, 891),
    remaining=(443, 918, 643, 950),
)
_ryoka = dict(
    title=(440, 239, 662, 292), name=(372, 319, 538, 351),
    markers=_centered((628, 671, 714, 757, 800), 17, 383, 17, 423),
    event=(241, 201, 408, 238), choice=(318, 681, 551, 724),
)
_tournament = dict(
    live_stage=(661, 25, 957, 66), result_title=(378, 28, 750, 134),
    wins=(420, 211, 470, 252),
    summary_title=(349, 688, 766, 798), summary_wins=(512, 866, 569, 911),
    summary_stage=(285, 161, 828, 221),
)
_screens = dict(home=_home, training=_training, uaf_info=_info, soudan=_soudan,
                ryoka=_ryoka, tournament=_tournament)


def _vocabulary(moods, terms):
    return MappingProxyType(dict(moods=MappingProxyType(dict(zip(moods, range(1, 6)))),
                                 **terms))


TW_PC_1920X1080 = UafLayoutProfile(
    "tw_pc_1920x1080", "TW", (1920, 1080), (148, 0, 958, 1080), True,
    _vocabulary(("糟糕", "不佳", "普通", "良好", "絕佳"),
                dict(periods=("新手", "新秀", "經典", "資深"), info="競技類別詳情",
                     soudan="商量", ryoka="都留岐涼花", outing="外出",
                     infirmary="保健室", skin="皮膚異常", result="大會結束", victory="綜合優勝")),
    MappingProxyType({k: MappingProxyType(v) for k, v in _screens.items()}),
)
CN_MOBILE_720X1280 = UafLayoutProfile(
    "cn_mobile_720x1280", "CN", (720, 1280), (0, 0, 720, 1280), False,
    _vocabulary(("极差", "较差", "普通", "良好", "绝佳"),
                dict(periods=("新手", "经典", "资深"), info="竞技类别详情",
                     soudan="商量", ryoka="都留岐凉花", outing="外出",
                     infirmary="保健室", skin="皮肤异常", result="大会结束", victory="综合优胜")),
    MappingProxyType({k: MappingProxyType({}) for k in _screens}),
)
