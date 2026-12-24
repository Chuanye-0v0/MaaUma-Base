"""Scenario-neutral control flow for Pacer. No GUI, OCR or device imports.

A page may be inspected by several owners but only NEXT_HANDLER yields it to
another owner. REOBSERVE invalidates the page, including after a non-consuming
action; any other value ends the route verbatim. A screen transition alone
never increments the career clock.
"""
from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path

NEXT_HANDLER = object()
REOBSERVE = object()


def first_result(context, observation, handlers: Iterable[Callable], *, skip=None):
    """Run an ordered chain without conflating false, zero, None, and sentinels."""
    for handle in handlers:
        outcome = handle(context, observation)
        if outcome is not skip:
            return outcome
    return skip


@dataclass(frozen=True)
class PageRoute:
    observe: Callable
    handlers: tuple[Callable, ...]
    limit: int
    on_limit: Callable
    on_unknown: Callable | None = None
    checkpoint: Callable | None = None

    def __post_init__(self):
        if type(self.limit) is not int or self.limit <= 0:
            raise ValueError('page budget must be positive')
        if not self.handlers or not all(callable(fn) for fn in (self.observe,*self.handlers,self.on_limit)):
            raise ValueError('a route requires an observer and ordered handlers')

    def run(self, context):
        for index in range(self.limit):
            if self.checkpoint:
                self.checkpoint(context)
            page = self.observe(context,index)
            outcome = first_result(context,page,self.handlers,skip=NEXT_HANDLER)
            if outcome is NEXT_HANDLER:
                if self.on_unknown is None:
                    continue
                outcome = self.on_unknown(context,page)
            if outcome is REOBSERVE:
                continue
            return outcome
        return self.on_limit(context)


def run_attempts(career, *, ready, new_attempt, handlers, stop):
    """One caller-owned turn attempt at a time, with no hidden clock updates."""
    while ready(career):
        attempt = new_attempt(career)
        outcome = first_result(career, attempt, handlers)
        if outcome is stop:
            return


def save_consumption(*, turn, receipt, receipt_path, progress, progress_path, write,
                     turn_key='next_turn', count_key='actions_completed'):
    """Write the action receipt before the successor checkpoint.

    The scenario must first confirm the action. Existing ledgers and paths
    belong to each scenario. A failed write cannot mutate in-memory state.
    """
    if type(turn) is not int or progress[turn_key] != turn:
        raise ValueError('consumption_turn_mismatch')
    if Path(receipt_path).resolve()==Path(progress_path).resolve():
        raise ValueError('receipt_is_progress')
    updated = dict(progress)
    updated[turn_key] = turn+1
    if count_key is not None:
        updated[count_key] = progress[count_key]+1
    write(Path(receipt_path), receipt)
    write(Path(progress_path), updated)
    return updated
