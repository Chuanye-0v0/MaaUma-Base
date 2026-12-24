"""Shared, session-scoped support selection for ordinary career starts.

No controller access. The caller submits the observed gesture and calls
submitted() only after it was sent. Postconditions are checked on the next frame.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class SupportRequest:
    support_deck: int = 0
    borrow_card_id: int = 0
    borrow_min_level: int = 1
    borrow_min_break: int = 0


def prepare_support(config, session_data, *, ocr=None):
    if not (config.support_deck or config.borrow_card_id):
        return None
    from core.auto_trainer.cut_support_selection import SupportPreparation
    return SupportPreparation(config, ocr=ocr,
                              filter_cache=session_data.setdefault('support_filter_cache', {}),
                              plan=session_data.get('owned_support_plan'))


def advance_support(preparation, image, tokens, *, source=None):
    """Map a recognised support control to a local intent, never a start or refill."""
    observed = preparation.analyze(image, tokens, source=source)
    if not observed or observed.get('state') in ('support_ready', 'wait', 'unknown'):
        return observed
    action = observed.get('support_action')
    if not action or not action.startswith('support_') or action != observed['state']:
        raise ValueError('unexpected_support_action')
    gesture = observed.get('gesture')
    point = observed.get('center')
    if (gesture is not None and len(gesture) != 4) or (gesture is None and (not point or len(point)!=2)):
        raise ValueError('support_control_not_observed')
    return observed
