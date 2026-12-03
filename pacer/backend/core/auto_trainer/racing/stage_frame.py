"""Inputs shared by the ordered checks for a single race screenshot."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from .models import RaceRoutePolicy, RaceRouteSession


# A check may itself return a caller-supplied decision (including None).
# Only this marker advances to the next check in the same stage.
NEXT_CHECK = object()


@dataclass(frozen=True)
class RaceFrame:
    hooks: Any
    img: np.ndarray
    perception: dict[str, Any]
    evidence: dict[str, Any]
    policy: RaceRoutePolicy
    session: RaceRouteSession | None
    path: Path | None = None
    screen_text: dict[str, Any] | None = None
    screen: str = ""
    current_text: str = ""
    landscape_kind: str | None = None
    can_handoff_dialogue: bool = False
    observed_free_control: bool = False
    result_owner: bool = False
