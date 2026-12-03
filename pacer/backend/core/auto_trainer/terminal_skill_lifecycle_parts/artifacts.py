"""Read and validate canonical lifecycle artifacts inside the run root."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Mapping


def _canonical_json_bytes(hooks, value: Mapping[str, Any]) -> bytes:
    return hooks.json.dumps(
        value,
        ensure_ascii=False,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")


def _producer_canonical_sha(hooks, value: Mapping[str, Any]) -> str:
    return hooks.hashlib.sha256(
        hooks.json.dumps(
            value,
            ensure_ascii=True,
            sort_keys=True,
            separators=(",", ":"),
            allow_nan=False,
        ).encode("utf-8")
    ).hexdigest()


def _sha256_file(hooks, path: Path) -> str:
    return hooks.hashlib.sha256(path.read_bytes()).hexdigest()


def _is_reparse_stat(hooks, value: os.stat_result) -> bool:
    attributes = getattr(value, "st_file_attributes", 0)
    return hooks.stat.S_ISLNK(value.st_mode) or bool(
        attributes & getattr(hooks.stat, "FILE_ATTRIBUTE_REPARSE_POINT", 0x0400)
    )


def _reject_existing_reparse_points(hooks, path: Path) -> None:
    current = hooks.Path(path.anchor)
    for part in path.parts[1:]:
        current = current / part
        try:
            value = hooks.os.lstat(current)
        except FileNotFoundError:
            return
        except OSError as exc:
            raise hooks.TerminalSkillLifecycleError("path_inspection_failed") from exc
        if hooks._is_reparse_stat(value):
            raise hooks.TerminalSkillLifecycleError("reparse_point_rejected")


def _require_inside_root(
    hooks,
    path: Path,
    *,
    allowed_run_root: Path,
    code: str,
    allow_missing_tail: bool = False,
) -> Path:
    root_raw = allowed_run_root.absolute()
    hooks._reject_existing_reparse_points(root_raw)
    try:
        root = root_raw.resolve(strict=True)
    except OSError as exc:
        raise hooks.TerminalSkillLifecycleError("allowed_run_root_invalid") from exc
    if not root.is_dir():
        raise hooks.TerminalSkillLifecycleError("allowed_run_root_invalid")
    candidate_raw = path.absolute()
    hooks._reject_existing_reparse_points(candidate_raw)
    try:
        candidate = candidate_raw.resolve(strict=not allow_missing_tail)
    except OSError as exc:
        raise hooks.TerminalSkillLifecycleError(code) from exc
    try:
        candidate.relative_to(root)
    except ValueError as exc:
        raise hooks.TerminalSkillLifecycleError(code) from exc
    return candidate


def _require_sha256(hooks, value: str, *, code: str) -> None:
    if not isinstance(value, str) or not hooks._SHA256_RE.fullmatch(value):
        raise hooks.TerminalSkillLifecycleError(code)


def _load_canonical_json(hooks, path: Path, *, invalid_code: str) -> dict[str, Any]:
    try:
        raw = path.read_bytes()
        payload = hooks.json.loads(raw.decode("utf-8"), object_pairs_hook=hooks._json_object)
    except (OSError, UnicodeError, hooks.json.JSONDecodeError) as exc:
        raise hooks.TerminalSkillLifecycleError(invalid_code) from exc
    if not isinstance(payload, dict) or hooks._canonical_json_bytes(payload) != raw:
        raise hooks.TerminalSkillLifecycleError(invalid_code)
    return payload


def _json_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("duplicate_json_key")
        result[key] = value
    return result


def _load_strict_json(hooks, path: Path, *, invalid_code: str) -> dict[str, Any]:
    try:
        payload = hooks.json.loads(
            path.read_bytes().decode("utf-8-sig"), object_pairs_hook=hooks._json_object
        )
    except (OSError, UnicodeError, ValueError, hooks.json.JSONDecodeError) as exc:
        raise hooks.TerminalSkillLifecycleError(invalid_code) from exc
    if not isinstance(payload, dict):
        raise hooks.TerminalSkillLifecycleError(invalid_code)
    return payload


def _stored_file(
    hooks,
    value: Any,
    expected_sha: Any,
    *,
    allowed_run_root: Path,
    code: str,
) -> Path:
    if not isinstance(value, (str, hooks.Path)) or not str(value):
        raise hooks.TerminalSkillLifecycleError(code)
    hooks._require_sha256(expected_sha, code=code)
    candidate = hooks.Path(value)
    if not candidate.is_absolute():
        candidate = allowed_run_root.absolute() / candidate
    path = hooks._require_inside_root(candidate, allowed_run_root=allowed_run_root, code=code)
    if not path.is_file() or hooks._sha256_file(path) != expected_sha:
        raise hooks.TerminalSkillLifecycleError(code)
    return path


def _relative(path: Path, root: Path) -> str:
    return str(path.relative_to(root.absolute()))


def _write_exclusive(hooks, path: Path, payload: Mapping[str, Any]) -> None:
    data = hooks._canonical_json_bytes(payload)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as handle:
            handle.write(data)
    except FileExistsError as exc:
        raise hooks.TerminalSkillLifecycleError("lifecycle_already_exists") from exc
    except OSError as exc:
        raise hooks.TerminalSkillLifecycleError("lifecycle_write_failed") from exc
    try:
        if path.read_bytes() != data:
            raise hooks.TerminalSkillLifecycleError("lifecycle_write_verification_failed")
    except OSError as exc:
        raise hooks.TerminalSkillLifecycleError("lifecycle_write_verification_failed") from exc
