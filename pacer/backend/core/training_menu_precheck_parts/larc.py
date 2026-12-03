"""Check L'Arc training controls and the selected Decide ribbon."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..training_menu_precheck import TrainingMenuPrecheckResult


def _check_larc(
    facade,
    checker, img: np.ndarray, hsv: np.ndarray, *,
    expected_tab: str | None, evidence: dict[str, Any],
) -> TrainingMenuPrecheckResult:
    # Own L'Arc frame: five training controls plus a sixth locked/SS slot.
    # Only a unique two-chevron Decide ribbon establishes the selected tab.
    # Never infer the selection from background colour or the requested tab.
    checks: dict[str, Any] = {}
    rois: dict[str, list[int]] = {}
    selected_tabs: list[str] = []
    for tab, center in zip((*facade.TRAINING_TABS, "ss"), (67, 184, 302, 420, 538, 654)):
        control = hsv[995:1145, center - 48:center + 48]
        # Training level changes the button colour (level 2 is blue).
        saturated = float(facade.np.mean((control[:, :, 1] > 60) & (control[:, :, 2] > 100)))
        white = float(facade.np.mean((control[:, :, 1] < 65) & (control[:, :, 2] > 175)))
        ribbon = hsv[1090:1175, center - 48:center + 48]
        gold = (
            (ribbon[:, :, 0] >= 15) & (ribbon[:, :, 0] <= 38)
            & (ribbon[:, :, 1] > 100) & (ribbon[:, :, 2] > 150)
        ).astype(facade.np.uint8)
        _, labels, components, _ = facade.cv2.connectedComponentsWithStats(gold, connectivity=8)
        chevrons = []
        for label, row in enumerate(components[1:], start=1):
            x, y, width, height, area = row
            if width < 48 or not 12 <= height <= 35 or area < 250:
                continue
            component = labels[y:y+height, x:x+width] == label
            columns = component[:, [width//10, width//2, width*9//10]]
            tops = facade.np.argmax(columns, axis=0)
            # Both wings descend from the central apex; a sloping wooden
            # background can have the same colour and size, but not this shape.
            if columns.any(axis=0).all() and tops[1] + 3 <= min(tops[0], tops[2]):
                chevrons.append(row)
        decided = (
            any(row[facade.cv2.CC_STAT_TOP] < 28 for row in chevrons)
            and any(row[facade.cv2.CC_STAT_TOP] > 40 for row in chevrons)
        )
        if tab == "ss":
            # A retained SS preview is a valid navigation origin, not a
            # sixth training candidate. Check the shared blue star icon,
            # excluding the label (blue for SS, pink for SSS) and ribbon.
            # Locked sixth slots cannot qualify.
            star_icon = hsv[995:1060, center - 48:center + 48]
            decided = decided and float(facade.np.mean(
                (star_icon[:, :, 0] >= 90) & (star_icon[:, :, 0] <= 125)
                & (star_icon[:, :, 1] > 70) & (star_icon[:, :, 2] > 130)
            )) > 0.35
        if decided:
            selected_tabs.append(tab)
        checks[tab] = {"present": saturated > 0.10 and white > 0.07,
                       "saturated_bright_ratio": saturated, "white_ratio": white,
                       "decide_ribbon": decided}
        if tab in facade.TRAINING_TABS:
            rois[tab] = [2 * (center - 48), 1990, 2 * (center + 48), 2350]
    failures = []
    if not all(checks[tab]["present"] for tab in facade.TRAINING_TABS):
        failures.append("tab_presence")
    selected = selected_tabs[0] if len(selected_tabs) == 1 else None
    if selected is None or (expected_tab is not None and selected != expected_tab):
        failures.append("selected_tab")
    evidence["training_option_rois"] = {"rois": rois, "checks": checks}
    evidence["selected_tab"] = selected
    evidence["selected_tab_detection"] = {"selected_tab": selected, "mode": "larc_decide_ribbon"}
    for name, check in (
        ("attribute_panel", checker._check_attribute_panel),
        ("failure_rate_region", checker._check_failure_region),
    ):
        evidence[name] = check(img, hsv=hsv)
        if not evidence[name]["present"]:
            failures.append(name)
    for name, check in (
        ("race_entry", checker._check_race_entry_overlay),
        ("race_hub", checker._check_race_hub_overlay),
        ("settings_overlay", checker._check_settings_overlay),
    ):
        evidence[name] = check(img, hsv=hsv)
        if evidence[name]["present"]:
            failures.append(name)
    evidence["forbidden_regions"] = checker._check_forbidden_intersections(rois)
    if evidence["forbidden_regions"]["intersections"]:
        failures.append("forbidden_intersection")
    return facade.TrainingMenuPrecheckResult(
        accepted=not failures,
        reason="; ".join(failures) if failures else "training_menu_precheck_passed",
        selected_tab=selected, evidence=evidence, failures=failures,
    )
