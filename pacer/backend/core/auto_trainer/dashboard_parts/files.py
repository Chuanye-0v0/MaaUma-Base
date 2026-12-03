"""Read run artifacts and resolve turn indices and paths."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def _load_json(hooks, path: Path) -> Any:
    if not path.exists():
        return None
    try:
        return hooks.json.loads(path.read_text(encoding="utf-8"))
    except UnicodeDecodeError:
        return hooks.json.loads(path.read_text(encoding="utf-16"))
    except (hooks.json.JSONDecodeError, OSError):
        return None


def _load_first_json(hooks, *paths: Path) -> Any:
    for path in paths:
        data = hooks._load_json(path)
        if data is not None:
            return data
    return None


def _first_manifest_group(manifest: dict[str, Any]) -> dict[str, Any]:
    groups = manifest.get("groups")
    if isinstance(groups, list) and groups and isinstance(groups[0], dict):
        return groups[0]
    return {}


def _turn_sort_key(path: Path) -> tuple[int, str]:
    marker = "_turn_"
    if marker in path.name:
        tail = path.name.rsplit(marker, 1)[-1]
        if tail.isdigit():
            return int(tail), path.name
    if path.name.startswith("turn_"):
        tail = path.name.rsplit("_", 1)[-1]
        if tail.isdigit():
            return int(tail), path.name
    return 999999, path.name


def _turn_index_from_name(name: str) -> int | None:
    if name.startswith("turn_"):
        tail = name.rsplit("_", 1)[-1]
        return int(tail) if tail.isdigit() else None
    marker = "_turn_"
    if marker in name:
        tail = name.rsplit(marker, 1)[-1]
        return int(tail) if tail.isdigit() else None
    return None


def _looks_like_turn_dir(path: Path) -> bool:
    return (
        (path / "capture").is_dir()
        or (path / "decision" / "turns").is_dir()
        or (path / "decision.json").is_file()
        or (path / "execution.json").is_file()
    )


def _rel(path: Path, workspace: Path) -> str:
    try:
        return str(path.resolve().relative_to(workspace.resolve()))
    except ValueError:
        return str(path)


def _get(data: dict[str, Any], *keys: str) -> Any:
    current: Any = data
    for key in keys:
        if not isinstance(current, dict):
            return None
        current = current.get(key)
    return current


def _int_or_none(value: Any) -> int | None:
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return int(value)
    return None
