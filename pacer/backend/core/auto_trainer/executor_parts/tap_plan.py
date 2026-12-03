"""Build device-scaled tap plans and resolve route planners."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def _tap_plan(hooks, self, target: str, post_action_skip_taps: int) -> list[dict[str, Any]]:
    section = self.training_coordinate_section
    tab_x, tab_y = self.coordinates.point(section, target)
    decide_x, decide_y = self.coordinates.point(section, f"{target}_decide")
    plan = [
        {
            "coordinate_name": f"training_menu.{target}",
            "coordinate_config_name": f"{section}.{target}",
            "x": tab_x,
            "y": tab_y,
            "scaled": True,
        },
        {
            "coordinate_name": f"training_menu.{target}_decide",
            "coordinate_config_name": f"{section}.{target}_decide",
            "x": decide_x,
            "y": decide_y,
            "scaled": True,
        },
    ]
    for index in range(max(0, int(post_action_skip_taps))):
        plan.append(
            {
                "coordinate_name": f"post_action.skip:{index + 1}",
                "x": hooks.SKIP_BUTTON_POINT[0],
                "y": hooks.SKIP_BUTTON_POINT[1],
                "scaled": True,
            }
        )
    return plan


def _rest_tap_plan(self, recovery_kind="rest") -> list[dict[str, Any]]:
    back_x, back_y = self.coordinates.point("training_menu", "back")
    if recovery_kind=='outing':
        # The existing outing reader locates the live orange button only
        # after returning home; there is no invented coordinate entry.
        return [{'coordinate_name':'training_menu.back','x':back_x,'y':back_y,'scaled':True}]
    rest_x, rest_y = self.coordinates.point("main_menu", recovery_kind)
    return [
        {
            "coordinate_name": "training_menu.back",
            "x": back_x,
            "y": back_y,
            "scaled": True,
        },
        {
            "coordinate_name": "main_menu."+recovery_kind,
            "x": rest_x,
            "y": rest_y,
            "scaled": True,
        },
    ]


def _clinic_tap_plan(self, *, verified: bool = False) -> list[dict[str, Any]]:
    back_x, back_y = self.coordinates.point("training_menu", "back")
    if verified:
        clinic_x, clinic_y = self.coordinates.verified_point(
            "main_menu", "clinic"
        )
    else:
        clinic_x, clinic_y = self.coordinates.point("main_menu", "clinic")
    return [
        {
            "coordinate_name": "training_menu.back",
            "x": back_x,
            "y": back_y,
            "scaled": True,
        },
        {
            "coordinate_name": "main_menu.clinic",
            "x": clinic_x,
            "y": clinic_y,
            "scaled": True,
        },
    ]


def _tap_plan_with_device_points(
    hooks,
    self,
    tap_plan: list[dict[str, Any]],
    screen_size: tuple[int, int],
) -> list[dict[str, Any]]:
    scaler = hooks.CoordinateScaler(self.coordinates.reference_size, screen_size)
    annotated: list[dict[str, Any]] = []
    for tap in tap_plan:
        reference_x = int(tap["x"])
        reference_y = int(tap["y"])
        if tap.get("scaled", False):
            device_x, device_y = scaler.scale_point(reference_x, reference_y)
        else:
            device_x, device_y = reference_x, reference_y
        annotated.append(
            {
                **tap,
                "reference_x": reference_x,
                "reference_y": reference_y,
                "device_x": device_x,
                "device_y": device_y,
                "device_size": self._size_record(screen_size),
                "reference_size": self._size_record(self.coordinates.reference_size),
            }
        )
    return annotated


def _execution_context(self, screen_size: tuple[int, int]) -> dict[str, Any]:
    return {
        "screen_size": self._size_record(screen_size),
        "coordinate_reference_size": self._size_record(self.coordinates.reference_size),
    }


def _size_record(size: tuple[int, int]) -> dict[str, int]:
    return {
        "width": int(size[0]) if size and size[0] is not None else 0,
        "height": int(size[1]) if size and size[1] is not None else 0,
    }


def _default_adb_factory() -> Any:
    from core.adb import ADB

    return ADB()


def _default_rest_confirm_planner(
    self,
    image_path: str | Path,
    *,
    visible_text: str | None = None,
) -> dict[str, Any]:
    from core.auto_trainer.safe_advance import SafeAdvancePlanner

    return SafeAdvancePlanner().plan(
        image_path,
        visible_text=visible_text,
        scenario=self.scenario,
    )


def _verified_clinic_confirm(
    self, image_path: Path
) -> tuple[bool, dict[str, Any] | None]:
    try:
        decision = self.clinic_confirm_verifier(image_path)
    except Exception:
        return False, None
    if not isinstance(decision, dict):
        return False, None
    accepted = decision.get("accepted") is True
    reason = decision.get("reason")
    return accepted and reason == "clinic_confirm_template_verified", decision
