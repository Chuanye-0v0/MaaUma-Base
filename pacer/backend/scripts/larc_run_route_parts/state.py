"""State shared across route probes and evidence for a single observed page."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


# Preserve the owner's return value verbatim. Only these instructions allow
# another handler to see this page or the route to acquire another frame.
if __package__ and __package__.startswith('pacer.backend.'):
    from ...core.career_runtime.flow import NEXT_HANDLER, REOBSERVE, PageRoute
else:
    from core.career_runtime.flow import NEXT_HANDLER, REOBSERVE, PageRoute


@dataclass
class MenuRoute:
    hooks: object
    ctx: object
    output: Path
    summary: dict
    save_summary: Callable
    observe_only: bool
    probe: object
    wait_budget: object
    post_action: bool
    last_event: str | None = None
    resync_main_menu: bool = False
    last_unknown_read: float | None = None
    preview_handoff_seen: bool = False
    skip_stall_nudges: int = 0
    last_skip_nudge_at: float | None = None
    race_list_return_attempts: int = 0
    skill_back_attempts: int = 0


@dataclass
class RoutePage:
    index: int
    root: Path
    observed_at: float | None = None
    initial_frame: object = None
    progress_frame: object = None
    direct_event: bool = False
    report: dict | None = None
    code: int | None = None
    reason: str | None = None
    last_result: dict | None = None
    observed_frame: object = None
    visible_text: str = ""
    has_frame: bool = False
    home_guess: bool = False
    rows: list | None = None
    decision: dict | None = None
