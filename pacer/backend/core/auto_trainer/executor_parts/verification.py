"""Check execution authorization, selected training tabs and clinic confirmation images."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def validate_training_execution_gate(
    hooks,
    *,
    mode: str,
    execute_training_confirm: bool,
    confirm_token: str | None,
    max_turns: int | None,
) -> tuple[bool, str]:
    if mode == "dry-run":
        return True, "dry_run"
    if mode != "live":
        return False, "mode"
    if not execute_training_confirm:
        return False, "execute_training_confirm"
    if confirm_token != hooks.REQUIRED_EXECUTION_TOKEN:
        return False, "confirm_token"
    if max_turns is None or max_turns <= 0:
        return False, "max_turns"
    return True, "live_gate_ok"


def analyze_clinic_confirm_modal(hooks, image_path: str | Path) -> dict[str, Any]:
    """Accept only the provenance-bound medical-room confirmation modal."""

    try:
        template_bytes = hooks.CLINIC_CONFIRM_TEMPLATE_PATH.read_bytes()
        if hooks.hashlib.sha256(template_bytes).hexdigest() != hooks.CLINIC_CONFIRM_TEMPLATE_SHA256:
            return {
                "accepted": False,
                "reason": "clinic_confirm_template_provenance_mismatch",
            }
        image_bytes = hooks.Path(image_path).read_bytes()
    except OSError:
        return {"accepted": False, "reason": "clinic_confirm_image_unreadable"}

    try:
        import cv2
        import numpy as np

        template = cv2.imdecode(
            np.frombuffer(template_bytes, dtype=np.uint8), cv2.IMREAD_COLOR
        )
        image = cv2.imdecode(
            np.frombuffer(image_bytes, dtype=np.uint8), cv2.IMREAD_COLOR
        )
    except (ImportError, ValueError):
        return {"accepted": False, "reason": "clinic_confirm_image_decode_failed"}

    if template is None or image is None:
        return {"accepted": False, "reason": "clinic_confirm_image_decode_failed"}
    if (template.shape[1], template.shape[0]) != hooks.CLINIC_CONFIRM_TEMPLATE_SIZE:
        return {
            "accepted": False,
            "reason": "clinic_confirm_template_size_mismatch",
        }
    image_size = (image.shape[1], image.shape[0])
    if image_size == (1440, 2560):
        image = cv2.resize(image, hooks.CLINIC_CONFIRM_TEMPLATE_SIZE)
    elif image_size != hooks.CLINIC_CONFIRM_TEMPLATE_SIZE:
        return {
            "accepted": False,
            "reason": "clinic_confirm_unsupported_image_size",
            "image_size": {"width": image_size[0], "height": image_size[1]},
        }

    anchors: dict[str, dict[str, float | bool]] = {}
    for name, (left, top, right, bottom), minimum_score in hooks.CLINIC_CONFIRM_TEMPLATE_ANCHORS:
        template_anchor = template[top:bottom, left:right]
        image_anchor = image[top:bottom, left:right]
        score = float(
            cv2.matchTemplate(
                image_anchor,
                template_anchor,
                cv2.TM_CCOEFF_NORMED,
            )[0, 0]
        )
        anchors[name] = {
            "score": score,
            "minimum_score": minimum_score,
            "accepted": score >= minimum_score,
        }

    accepted = all(anchor["accepted"] for anchor in anchors.values())
    return {
        "accepted": accepted,
        "reason": (
            "clinic_confirm_template_verified"
            if accepted
            else "clinic_confirm_template_mismatch"
        ),
        "template": {
            "path": str(hooks.CLINIC_CONFIRM_TEMPLATE_PATH),
            "sha256": hooks.CLINIC_CONFIRM_TEMPLATE_SHA256,
            "source_size": {"width": 720, "height": 1280},
        },
        "anchors": anchors,
    }


def _precheck_requires_target_tab_normalization(
    precheck: Any,
    *,
    target: str,
) -> bool:
    """Repeat the harmless tab tap when independent selectors disagree."""
    evidence = getattr(precheck, "evidence", {})
    if not isinstance(evidence, dict):
        return False
    detection = evidence.get("selected_tab_detection", {})
    if not isinstance(detection, dict):
        return False
    ribbon_tab = detection.get("decision_ribbon_best_tab")
    try:
        ribbon_score = float(detection.get("decision_ribbon_best_score", 0.0))
        ribbon_margin = float(detection.get("decision_ribbon_margin", 0.0))
    except (TypeError, ValueError):
        return False
    return (
        ribbon_tab in {"speed", "stamina", "power", "guts", "wisdom"}
        and ribbon_tab != target
        and ribbon_score >= 0.15
        and ribbon_margin >= 0.035
    )


def _ordinary_larc_training_visual_check(hooks, check, *, expected_tab=None):
    if (not isinstance(check, hooks.TrainingMenuPrecheckResult)
            or not check.failures
            or not set(check.failures) <= {'failure_rate_region'}
            or check.selected_tab not in (*hooks.TRAINING_TYPES, 'ss')
            or expected_tab is not None and check.selected_tab != expected_tab
            or check.evidence.get('selected_tab_detection', {}).get('mode') != 'larc_decide_ribbon'):
        return check
    return hooks.replace(check, accepted=True, reason='training_menu_without_failure_region',
                   evidence={**check.evidence, 'visual_warning': 'failure_rate_region'}, failures=[])
