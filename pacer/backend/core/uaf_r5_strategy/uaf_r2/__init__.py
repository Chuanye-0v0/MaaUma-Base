# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 MaaUma contributors
"""Frozen UAF R2 research baseline. Host supplies a risk-filtered menu for an unscheduled day."""
from . import uaf_pair
from .ace import incumbent as _cash, candidate as _vote
from .parent import incumbent as _triangle, candidate as _route
VERSION = 'UAF-R2-Vote-Route'

def choose(board, role, risk_limit):
    """Return one suggestion only. No interaction, execution, loading of external models, or purchases."""
    i = uaf_pair.choose(board, role, risk_limit)
    if role == 'ace':
        if 24 <= board['turn'] < 72:
            old = _cash.choose(board, risk_limit, 'CashIn', i)
            i = _vote.choose(board, risk_limit, 'Vote', old)
    elif role == 'parent':
        old = _triangle.choose(board, risk_limit, 'Triangle', i)
        i = _route.choose(board, risk_limit, 'Route', old)
    else:
        raise ValueError('expected ace or parent')
    if type(i) is not int or not 0 <= i < 52 or not board['mask'][i]:
        raise ValueError('illegal R2 action')
    return i
