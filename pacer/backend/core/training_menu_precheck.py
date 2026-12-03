"""Fail-closed training menu precheck for bounded live tab capture.

This detector is intentionally narrower than general screen perception.  It
accepts a page only when multiple training-menu structures agree: fixed
portrait layout, five whitelisted training tab ROIs, one selected tab marker,
attribute/failure-rate structure, and absence of known blocking screens.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from core.grand_masters_overlay import detect_grand_masters_crystal_reward_overlay
from core.main_menu_state import analyze_main_menu_state
from core.perception import Perception


def _load_parts():
    """Load sibling helpers even when a filename loader has selected a different core."""
    from importlib import import_module
    from pathlib import Path
    import sys
    from types import ModuleType

    directory = Path(__file__).resolve().parent
    root = __package__ or "core"
    if directory not in map(Path, getattr(sys.modules.get(root), "__path__", ())):
        root = f"_pacer_split_core_{hash(directory):x}"
        package = ModuleType(root)
        package.__path__ = [str(directory)]
        sys.modules.setdefault(root, package)
    return import_module(f"{root}.training_menu_precheck_parts")


_parts = _load_parts()
_facade = _parts.ModuleHooks(globals())


EXPECTED_SIZE = (1440, 2560)
NORMALIZABLE_SIZES = {(720, 1280)}
TRAINING_TABS = ("speed", "stamina", "power", "guts", "wisdom")


@dataclass(frozen=True)
class TrainingMenuPrecheckResult:
    accepted: bool
    reason: str
    selected_tab: str | None = None
    evidence: dict[str, Any] = field(default_factory=dict)
    failures: list[str] = field(default_factory=list)


class TrainingMenuPrechecker:
    """Validate training-menu structure without broadening general perception."""

    def __init__(
        self,
        *,
        extra_forbidden_regions: list[tuple[str, tuple[int, int, int, int]]] | None = None,
        scenario: str = "grand_masters",
    ) -> None:
        if scenario not in {"grand_masters", "larc"}:
            raise ValueError(f"unsupported_training_layout:{scenario}")
        self.scenario = scenario
        self.extra_forbidden_regions = extra_forbidden_regions or []

    def check(self, image_path: str | Path, *, expected_tab: str | None = None) -> TrainingMenuPrecheckResult:
        path = Path(image_path)
        img = cv2.imread(str(path))
        if img is None:
            return self._reject(["image_read"], {"image": str(path)}, "cannot read image")

        original_height, original_width = img.shape[:2]
        original_size = (original_width, original_height)
        is_normalizable = original_size in NORMALIZABLE_SIZES
        normalized_from = [original_width, original_height] if is_normalizable else None
        effective_size = EXPECTED_SIZE if (original_size == EXPECTED_SIZE or is_normalizable) else original_size
        height, width = effective_size[1], effective_size[0]
        failures: list[str] = []
        evidence: dict[str, Any] = {
            "image": str(path),
            "layout": {"size": [width, height], "expected_size": list(EXPECTED_SIZE)},
        }
        if normalized_from is not None:
            evidence["layout"]["normalized_from"] = normalized_from

        if effective_size != EXPECTED_SIZE:
            return self._reject(["layout"], evidence, "unsupported training layout size")

        canonical = img if original_size == (720, 1280) else cv2.resize(img, (720, 1280), interpolation=cv2.INTER_AREA)
        hsv = cv2.cvtColor(canonical, cv2.COLOR_BGR2HSV)
        header = hsv[42:126, 15:149]
        blue_header = float(np.mean(
            (header[:, :, 0] > 90) & (header[:, :, 0] < 125)
            & (header[:, :, 1] > 100) & (header[:, :, 2] > 120)
        )) >= 0.22 and float(np.mean(
            (header[:, :, 1] < 65) & (header[:, :, 2] > 175)
        )) >= 0.30
        evidence["scenario_layout"] = {"scenario": self.scenario, "blue_header": blue_header}
        if blue_header != (self.scenario == "larc"):
            return self._reject(["scenario_layout_mismatch"], evidence, "scenario layout mismatch")
        if self.scenario == "larc":
            return self._check_larc(canonical, hsv, expected_tab=expected_tab, evidence=evidence)

        if is_normalizable:
            img = cv2.resize(img, EXPECTED_SIZE)

        perception = Perception().analyze_image(img)
        evidence["perception"] = {
            "screen": perception.get("screen"),
            "confidence": perception.get("confidence"),
        }
        if perception.get("screen") in {"event_choice", "modal_confirm", "landscape_action"}:
            failures.append("blocking_screen")
        if width > height:
            failures.append("layout")

        main_menu_state = analyze_main_menu_state(path.read_bytes())
        screen_field = main_menu_state.get("fields", {}).get("screen", {})
        evidence["atomic_main_menu_state"] = {
            "value": screen_field.get("value"),
            "confidence": screen_field.get("confidence", 0.0),
            "abstained": screen_field.get("abstained", True),
            "valid_for_training": main_menu_state.get("valid_for_training", False),
        }
        if (
            screen_field.get("value") == "main_menu"
            and float(screen_field.get("confidence", 0.0)) >= 0.8
            and not bool(screen_field.get("abstained", True))
        ):
            failures.append("main_menu")

        option_evidence = self._check_training_option_rois(img)
        evidence["training_option_rois"] = option_evidence

        selected_detection = self._detect_selected_tab(img)
        selected, selected_detection, decisive_ribbon = _parts.selection.apply_ribbon_consensus(
            selected_detection, option_evidence
        )
        if not option_evidence["all_present"]:
            failures.append("tab_presence")
        if expected_tab is not None and selected != expected_tab:
            selected, selected_detection = _parts.selection.apply_expected_tab_override(
                self, selected_detection, option_evidence, selected, expected_tab, decisive_ribbon
            )
        evidence["selected_tab"] = selected
        evidence["selected_tab_detection"] = selected_detection
        if selected is None:
            failures.append("selected_tab")
        elif expected_tab is not None and selected != expected_tab:
            failures.append("selected_tab")

        attribute_evidence = self._check_attribute_panel(img)
        evidence["attribute_panel"] = attribute_evidence
        if not attribute_evidence["present"]:
            failures.append("attribute_panel")

        failure_evidence = self._check_failure_region(img)
        evidence["failure_rate_region"] = failure_evidence
        if not failure_evidence["present"]:
            failures.append("failure_rate_region")

        race_entry_evidence = self._check_race_entry_overlay(img)
        evidence["race_entry_overlay"] = race_entry_evidence
        if race_entry_evidence["present"]:
            failures.append("race_entry")

        race_hub_evidence = self._check_race_hub_overlay(img)
        evidence["race_hub_overlay"] = race_hub_evidence
        if race_hub_evidence["present"]:
            failures.append("race_hub")

        settings_evidence = self._check_settings_overlay(img)
        evidence["settings_overlay"] = settings_evidence
        if settings_evidence["present"]:
            failures.append("settings_overlay")

        crystal_reward_evidence = detect_grand_masters_crystal_reward_overlay(img)
        evidence["grand_masters_crystal_reward"] = crystal_reward_evidence
        if crystal_reward_evidence["present"] and failures:
            failures.append("grand_masters_crystal_reward")

        intersection_evidence = self._check_forbidden_intersections(option_evidence["rois"])
        evidence["forbidden_regions"] = intersection_evidence
        if intersection_evidence["intersections"]:
            failures.append("forbidden_intersection")

        blocking_override = self._blocking_screen_override_if_training_menu(
            perception_screen=str(perception.get("screen") or ""),
            option_evidence=option_evidence,
            selected=selected,
            expected_tab=expected_tab,
            attribute_evidence=attribute_evidence,
            failure_evidence=failure_evidence,
            race_entry_evidence=race_entry_evidence,
            race_hub_evidence=race_hub_evidence,
            settings_evidence=settings_evidence,
            crystal_reward_evidence=crystal_reward_evidence,
            intersection_evidence=intersection_evidence,
        )
        if blocking_override is not None and "blocking_screen" in failures:
            failures = [failure for failure in failures if failure != "blocking_screen"]
            evidence["blocking_screen_override"] = blocking_override

        failures = list(dict.fromkeys(failures))
        if failures:
            return TrainingMenuPrecheckResult(
                accepted=False,
                reason="; ".join(failures),
                selected_tab=selected,
                evidence=evidence,
                failures=failures,
            )

        return TrainingMenuPrecheckResult(
            accepted=True,
            reason="training_menu_precheck_passed",
            selected_tab=selected,
            evidence=evidence,
            failures=[],
        )

    def _check_larc(
        self, img: np.ndarray, hsv: np.ndarray, *,
        expected_tab: str | None, evidence: dict[str, Any],
    ) -> TrainingMenuPrecheckResult:
        return _parts.larc._check_larc(
            _facade, self, img, hsv, expected_tab=expected_tab, evidence=evidence,
        )

    def _check_training_option_rois(self, img: np.ndarray) -> dict[str, Any]:
        return _parts.panels._check_training_option_rois(_facade, img)

    def _detect_selected_tab(self, img: np.ndarray) -> dict[str, Any]:
        return _parts.tabs._detect_selected_tab(_facade, self, img)

    def _detect_title_icon_tab_scores(self, img: np.ndarray) -> dict[str, float]:
        return _parts.tabs._detect_title_icon_tab_scores(_facade, img)

    def _detect_selected_tab_marker_scores(self, hsv: np.ndarray) -> dict[str, float]:
        return _parts.tabs._detect_selected_tab_marker_scores(_facade, hsv)

    def _detect_decision_ribbon_scores(self, hsv: np.ndarray) -> dict[str, float]:
        return _parts.tabs._detect_decision_ribbon_scores(_facade, hsv)

    def _expected_tab_evidence_override(
        self,
        detection: dict[str, Any],
        *,
        expected_tab: str,
        selected_before_override: str | None,
        selected_score: float,
        option_rois_all_present: bool,
    ) -> dict[str, Any] | None:
        return _parts.selection._expected_tab_evidence_override(
            _facade, detection, expected_tab=expected_tab,
            selected_before_override=selected_before_override, selected_score=selected_score,
            option_rois_all_present=option_rois_all_present,
        )

    def _check_attribute_panel(
        self, img: np.ndarray, *, hsv: np.ndarray | None = None
    ) -> dict[str, Any]:
        return _parts.panels._check_attribute_panel(_facade, self, img, hsv=hsv)

    def _check_failure_region(
        self, img: np.ndarray, *, hsv: np.ndarray | None = None
    ) -> dict[str, Any]:
        return _parts.panels._check_failure_region(_facade, img, hsv=hsv)

    def _check_race_entry_overlay(
        self, img: np.ndarray, *, hsv: np.ndarray | None = None
    ) -> dict[str, Any]:
        return _parts.overlays._check_race_entry_overlay(_facade, img, hsv=hsv)

    def _check_race_hub_overlay(
        self, img: np.ndarray, *, hsv: np.ndarray | None = None
    ) -> dict[str, Any]:
        return _parts.overlays._check_race_hub_overlay(_facade, img, hsv=hsv)

    def _check_settings_overlay(
        self, img: np.ndarray, *, hsv: np.ndarray | None = None
    ) -> dict[str, Any]:
        return _parts.overlays._check_settings_overlay(_facade, img, hsv=hsv)

    def _check_forbidden_intersections(self, rois: dict[str, list[int]]) -> dict[str, Any]:
        forbidden = list(self.extra_forbidden_regions)
        intersections: list[dict[str, Any]] = []
        for tab, bbox in rois.items():
            for name, forbidden_bbox in forbidden:
                if _intersects(tuple(bbox), forbidden_bbox):
                    intersections.append({"tab": tab, "forbidden": name})
        return {"intersections": intersections}

    @staticmethod
    def _blocking_screen_override_if_training_menu(
        *,
        perception_screen: str,
        option_evidence: dict[str, Any],
        selected: str | None,
        expected_tab: str | None,
        attribute_evidence: dict[str, Any],
        failure_evidence: dict[str, Any],
        race_entry_evidence: dict[str, Any],
        race_hub_evidence: dict[str, Any],
        settings_evidence: dict[str, Any],
        crystal_reward_evidence: dict[str, Any],
        intersection_evidence: dict[str, Any],
    ) -> dict[str, Any] | None:
        if perception_screen not in {"event_choice"}:
            return None
        if not option_evidence.get("all_present"):
            return None
        if selected not in TRAINING_TABS:
            return None
        if expected_tab is not None and selected != expected_tab:
            return None
        if not attribute_evidence.get("present"):
            return None
        if not failure_evidence.get("present"):
            return None
        if race_entry_evidence.get("present"):
            return None
        if race_hub_evidence.get("present"):
            return None
        if settings_evidence.get("present"):
            return None
        if crystal_reward_evidence.get("present"):
            return None
        if intersection_evidence.get("intersections"):
            return None
        return {
            "mode": "strong_training_menu_structure_overrides_event_choice_perception",
            "perception_screen": perception_screen,
            "selected_tab": selected,
            "expected_tab": expected_tab,
        }

    @staticmethod
    def _reject(failures: list[str], evidence: dict[str, Any], reason: str) -> TrainingMenuPrecheckResult:
        return TrainingMenuPrecheckResult(
            accepted=False,
            reason=reason,
            selected_tab=None,
            evidence=evidence,
            failures=failures,
        )


def _tab_centers() -> dict[str, tuple[int, int]]:
    return {
        "speed": (205, 2138),
        "stamina": (432, 2178),
        "power": (668, 2178),
        "guts": (912, 2178),
        "wisdom": (1192, 2178),
    }


def _icon_feature(bgr: np.ndarray) -> np.ndarray:
    if bgr.size == 0:
        return np.zeros(34, dtype=np.float32)

    hsv = cv2.cvtColor(bgr, cv2.COLOR_BGR2HSV)
    saturated = (hsv[:, :, 1] > 70) & (hsv[:, :, 2] > 100)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 50, 120) > 0
    edge_neighborhood = cv2.dilate(
        edges.astype(np.uint8),
        np.ones((3, 3), np.uint8),
    ).astype(bool)
    mask = saturated & edge_neighborhood
    if int(np.sum(mask)) < 20:
        mask = saturated

    mask_u8 = mask.astype(np.uint8)
    hue_hist = cv2.calcHist([hsv], [0], mask_u8, [18], [0, 180]).ravel()
    sat_hist = cv2.calcHist([hsv], [1], mask_u8, [8], [0, 256]).ravel()
    val_hist = cv2.calcHist([hsv], [2], mask_u8, [8], [0, 256]).ravel()
    feature = np.concatenate([hue_hist, sat_hist * 0.25, val_hist * 0.15]).astype(np.float32)
    norm = float(np.linalg.norm(feature))
    if norm == 0.0:
        return feature
    return feature / norm


def _intersects(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    ax1, ay1, ax2, ay2 = a
    bx1, by1, bx2, by2 = b
    return ax1 < bx2 and ax2 > bx1 and ay1 < by2 and ay2 > by1
