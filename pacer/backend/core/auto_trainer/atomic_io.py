"""Atomic JSON persistence and event title normalization helpers."""
from __future__ import annotations

import json
import os
from pathlib import Path
from time import sleep
import uuid


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.parent / f"{path.name}.{os.getpid()}.{uuid.uuid4().hex[:8]}.tmp"
    # The native panel can have this file open for a snapshot on Windows.
    # Use a unique temp file per writer and retry atomic replacement briefly.
    try:
        with temporary.open('w', encoding='utf-8') as stream:
            json.dump(data, stream, ensure_ascii=False, indent=2)
            stream.flush()
            os.fsync(stream.fileno())
        for delay in (0.02, 0.05, 0.08, 0.12, 0.20, None):
            try:
                os.replace(temporary, path)
                break
            except (PermissionError, OSError) as exc:
                winerror = getattr(exc, 'winerror', None)
                retryable = isinstance(exc, PermissionError) or winerror in {5, 32, 33}
                if not retryable or delay is None:
                    raise
                sleep(delay)
    finally:
        temporary.unlink(missing_ok=True)


def normalize_title(value):
    from core.event_titles import title_key
    return title_key(value)
