"""Route the current owned page to a ready home or a bounded handoff.

Functions with a hooks argument resolve dependencies through the calling
runner, preserving its patchable public and private attributes.
"""
from __future__ import annotations

if __package__:
    from . import larc_run_route_parts as _pages
else:
    import sys as _sys
    from pathlib import Path as _Path

    _scripts_dir = _Path(__file__).resolve().parent
    _sys.path[:0] = [str(_scripts_dir), str(_scripts_dir.parent)]
    try:
        import larc_run_route_parts as _pages
    finally:
        del _sys.path[:2]


def _route_to_menu(hooks, ctx, output, summary, save_summary, *, observe_only=False, post_action=False):
    from core.auto_trainer.frame_safety import FrameSafetyAnalyzer
    if not observe_only and hooks._terminal_finish_verified(ctx):
        # A confirmed finish hands off to the result-only owner, including
        # its first call before a settlement checkpoint has been created.
        return hooks._settle_finished_career(ctx, output, summary, save_summary)
    if getattr(ctx, "screen_reader", None) is None:
        ctx.screen_reader = FrameSafetyAnalyzer()
    probe = getattr(ctx, "transition_probe", None) if not observe_only else None
    routing = _pages.MenuRoute(hooks, ctx, output, summary, save_summary, observe_only, probe,
                        hooks._career_transition_budget(), post_action)
    return _pages.state.PageRoute(
        observe=lambda route,index: _pages.RoutePage(index, output / f"route_{index:02d}"),
        handlers=_pages.PAGE_HANDLERS,
        limit=240 if probe is not None else 60,
        on_limit=lambda route: (None, "route_iteration_limit"),
    ).run(routing)


if __name__ == "__main__":
    import argparse
    argparse.ArgumentParser(description=__doc__).parse_known_args()
