"""Artifacts for the one-turn UG parent pipeline."""
from __future__ import annotations

import hashlib
import json
import math
import os
import tempfile
from pathlib import Path
from time import sleep
from typing import Any
from core.auto_trainer.pacer_storage import _io


def _canonical_json_equal(left: Any, right: Any) -> bool:
    try:
        left_json = json.dumps(
            left,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
        right_json = json.dumps(
            right,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        )
    except (TypeError, ValueError):
        return False
    return left_json == right_json


def _json_file_canonically_matches(path: Path, expected: Any) -> bool:
    try:
        actual = json.loads(path.read_text(encoding="utf-8-sig"))
    except (FileNotFoundError, OSError, json.JSONDecodeError):
        return False
    return _canonical_json_equal(expected, actual)


def _atomic_write_json(path: Path, data: dict[str, Any], *, buffered_diagnostic=False) -> None:
    path = _io(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, delete=False, suffix=".tmp"
    )
    try:
        with temporary:
            if buffered_diagnostic:
                encoded=None
                try:
                    encoded=json.dumps(data,ensure_ascii=False)
                    temporary.write(encoded)
                except MemoryError:
                    # Large diagnostics can retain the original streaming path.
                    # A failed UTF-8 write may already have emitted a prefix.
                    encoded=None
                    temporary.seek(0);temporary.truncate(0)
                    json.dump(data,temporary,ensure_ascii=False)
            else:json.dump(data, temporary, ensure_ascii=False)
            temporary.flush()
        # Windows readers/virus scanners can briefly deny replacement even
        # after our own temporary handle is closed. Retry publication, never
        # the game action or the serialization, and retain the old complete file.
        for delay in (0.02, 0.05, 0.1, 0.2, 0.4, None):
            try:
                os.replace(temporary.name, path)
                break
            except OSError as exc:
                if getattr(exc, "winerror", None) not in {5, 32, 33} or delay is None:
                    raise
                sleep(delay)
    finally:
        Path(temporary.name).unlink(missing_ok=True)


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(_io(path).read_bytes()).hexdigest()


def _validate_live_min_sidecar_confidence(value: float) -> None:
    if not math.isfinite(value) or not 0.0 <= value <= 1.0:
        raise ValueError(
            "min_live_sidecar_confidence_must_be_finite_between_0_and_1:"
            f"{value}"
        )


def _record_state_context_paths(manifest_path: Path, paths: dict[str, str]) -> None:
    try:
        manifest = json.loads(_io(manifest_path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise ValueError(f"capture_manifest_missing:{manifest_path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"capture_manifest_invalid:{manifest_path}:{exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError(f"capture_manifest_root_not_object:{manifest_path}")
    manifest["state_context"] = dict(paths)
    _atomic_write_json(manifest_path, manifest)


def _record_condition_context(manifest_path: Path, metadata: dict[str, Any]) -> None:
    try:
        manifest = json.loads(_io(manifest_path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise ValueError(f"capture_manifest_missing:{manifest_path}") from exc
    except json.JSONDecodeError as exc:
        raise ValueError(f"capture_manifest_invalid:{manifest_path}:{exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError(f"capture_manifest_root_not_object:{manifest_path}")
    manifest["condition_context"] = metadata
    _atomic_write_json(manifest_path, manifest)
