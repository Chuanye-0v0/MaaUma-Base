"""Legacy scalable portrait ROIs. Native calibrated layouts live in layout_profiles."""

from dataclasses import dataclass
from typing import ClassVar

import numpy as np


Box = tuple[int, int, int, int]
TRAINING_SLOTS = ("speed", "stamina", "power", "guts", "wisdom")
GAIN_COLUMNS = (*TRAINING_SLOTS, "skill_pt")


@dataclass(frozen=True)
class HomeRois:
    calibrated: bool = False
    infirmary_glow: Box = (144, 1118, 151, 1127)
    infirmary_face: Box = (88, 1107, 104, 1116)
    consultation_remaining: Box = (575, 915, 689, 954)
    ryoka_label: Box = (266, 1040, 449, 1082)
    ryoka_progress: Box = (280, 1084, 437, 1118)


@dataclass(frozen=True)
class HeatGaugeRois:
    swatch: Box
    remaining: Box
    calibrated: bool = False


@dataclass(frozen=True)
class PopupRois:
    calibrated: bool = False
    consultation_remaining: Box = (463, 353, 648, 398)
    status_conditions: Box = (80, 411, 645, 927)


@dataclass(frozen=True)
class OutingRois:
    calibrated: bool = False
    ryoka_label: Box = (132, 538, 402, 578)
    ryoka_progress: Box = (276, 602, 424, 642)
    nodes: tuple[Box, ...] = tuple((x - 15, 605, x + 15, 635) for x in (449, 500, 550, 601, 651))


@dataclass(frozen=True)
class TrainingSlotRois:
    color: Box
    rainbow_strip: Box
    discipline_level: Box
    discipline_gain: Box
    failure_rate: Box
    calibrated: bool = False


@dataclass(frozen=True)
class TrainingRois:
    calibrated: bool = False
    slots: tuple[TrainingSlotRois, ...] = tuple(
        TrainingSlotRois(
            color=(x - 36, 1055, x - 18, 1072),
            rainbow_strip=(x - 39, 1045, x + 39, 1051),
            discipline_level=(x - 54, 1090, x + 5, 1120),
            discipline_gain=(x + 6, 1090, x + 57, 1120),
            failure_rate=(x - 64, 938, x + 64, 993),
        )
        for x in (80, 220, 360, 500, 640)
    )
    # Columns correspond to GAIN_COLUMNS on the currently selected tab.
    gains: tuple[Box, ...] = tuple(
        (left, 745, right, 830)
        for left, right in ((15, 130), (130, 245), (245, 360),
                            (360, 475), (475, 575), (575, 705))
    )
    vital_delta: Box = (370, 145, 495, 185)
    partner_lane: Box = (597, 254, 718, 736)


@dataclass(frozen=True)
class UafRoiSpec:
    """Override individual groups when live crops are measured for a locale."""

    reference_size: ClassVar[tuple[int, int]] = (720, 1280)
    home: HomeRois = HomeRois()
    popup: PopupRois = PopupRois()
    outing: OutingRois = OutingRois()
    heat: tuple[HeatGaugeRois, ...] = tuple(
        HeatGaugeRois((x, 298, x + 20, 318), (x + 22, 291, x + 78, 325))
        for x in (32, 134, 236)
    )
    training: TrainingRois = TrainingRois()

    def supports_frame(self, image) -> bool:
        if not (isinstance(image, np.ndarray) and image.dtype == np.uint8
                and image.ndim == 3 and image.shape[2] == 3):
            return False
        height, width = image.shape[:2]
        return self._fits_viewport(width, height)

    def _fits_viewport(self, width: int, height: int) -> bool:
        ref_w, ref_h = self.reference_size
        # Allow one pixel of aspect rounding on either axis.
        return width > 0 and height > 0 and abs(width * ref_h - height * ref_w) <= ref_h

    def scale_box(self, box: Box, width: int, height: int) -> Box:
        """Map reference edges to native pixels, rounding outwards for OCR."""
        if not self._fits_viewport(width, height):
            raise ValueError("Expected an uncropped 9:16 portrait viewport")
        ref_w, ref_h = self.reference_size
        x0, y0, x1, y1 = box
        if not (0 <= x0 < x1 <= ref_w and 0 <= y0 < y1 <= ref_h):
            raise ValueError(f"Box outside reference frame: {box}")
        return (x0 * width // ref_w, y0 * height // ref_h,
                (x1 * width + ref_w - 1) // ref_w, (y1 * height + ref_h - 1) // ref_h)

    def crop(self, image, box: Box):
        """Return a native BGR view or None for an unsupported frame."""
        if not self.supports_frame(image):
            return None
        height, width = image.shape[:2]
        x0, y0, x1, y1 = self.scale_box(box, width, height)
        return image[y0:y1, x0:x1]


DEFAULT_SPEC = UafRoiSpec()


@dataclass(frozen=True)
class CaptureRequirement:
    screen: str
    record: tuple[str, ...]
    locales: tuple[str, ...] = ("TW", "JP")
    size: tuple[int, int] = UafRoiSpec.reference_size


# Each entry needs native frames and a manual transcript in BOTH locales.
UAF_CAPTURE_CHECKLIST = (
    CaptureRequirement("home_hud", ("Ryoka locked/unlocked", "consultation count 0..3",
                                    "three Heat colors and counts", "infirmary lit and unlit")),
    *(CaptureRequirement(f"training_{slot}", (
        "selected tab in blue, red and yellow across turns", "discipline level and gain",
        "plain and rainbow border", "five stat gains and skill Pt", "vital delta and failure %",
        "partner identities, bond bars and hint markers",
    )) for slot in TRAINING_SLOTS),
    CaptureRequirement("consultation_modal", ("remaining uses", "color choices before confirmation")),
    CaptureRequirement("heat_activation", ("trigger color", "HUD before and after activation",
                                           "each color at 0 and active counts 1..5")),
    CaptureRequirement("infirmary_status_popup", ("matching lit HUD", "bad_skin and empty list",
                                                   "practice buffs/debuff, charm and positive thinking")),
    CaptureRequirement("uaf_detail", ("before and after tournament", "discipline colors, levels and targets")),
    CaptureRequirement("tournament_pre", ("event name", "entry requirements and discipline levels")),
    CaptureRequirement("tournament_post", ("event name", "results and updated levels")),
    *(CaptureRequirement(f"ryoka_outing_{node}", (
        "Ryoka name and availability", f"node {node} before selection",
        f"progress after completing node {node}", "distinguish next node from completed count",
    )) for node in range(1, 6)),
)
