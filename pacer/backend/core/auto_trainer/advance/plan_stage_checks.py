"""Shared page checks used at multiple ordered safe-advance stages."""
from __future__ import annotations


# A detector can explicitly return None. Only this sentinel advances to the next group.
_NO_DECISION = object()


def _verified_continue_training_point(planner, screen_text, image_perception, img):
    if not planner._continue_training_modal_text_verified(screen_text):
        return None
    return planner._continue_training_modal_button(image_perception, img)


def _support_deck_start_decision(self, img, evidence):
    return self._configured_decision("support_deck_start_training", img, evidence) or self._tap_decision(
        "support_deck_start_training",
        "safe_advance.support_deck_start",
        (int(img.shape[1] * 0.50), int(img.shape[0] * 0.844)),
        evidence,
    )
