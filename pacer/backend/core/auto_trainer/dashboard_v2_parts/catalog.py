"""Resolve run directories and validate run manifests."""
from __future__ import annotations

from pathlib import Path
from typing import Any


def resolve_run_dir(hooks, runs_root: str | Path, run_id: str) -> Path:
    if not run_id or run_id in {".", ".."} or "/" in run_id or "\\" in run_id:
        raise hooks.DashboardLookupError("invalid_run_id")
    root = hooks.Path(runs_root).resolve()
    candidate = (root / run_id).resolve()
    if candidate.parent != root or not candidate.is_dir():
        raise hooks.DashboardLookupError("run_not_found")
    return candidate


def find_turn_dirs(hooks, run_dir: str | Path) -> list[Path]:
    path = hooks.Path(run_dir)
    candidates = list(path.iterdir()) if path.is_dir() else []
    nested = path / "turns"
    if nested.is_dir():
        candidates.extend(nested.iterdir())
    for source_root in hooks._supervised_turn_roots(path):
        candidates.extend(source_root.iterdir())
    unique = {
        child.resolve(): child
        for child in candidates
        if child.is_dir()
        and hooks._is_within(child, path)
        and ("_turn_" in child.name or child.name.startswith("turn_") or hooks._looks_like_turn_dir(child))
    }
    if path.is_dir() and not unique and hooks._looks_like_turn_dir(path):
        unique[path.resolve()] = path
    return sorted(unique.values(), key=hooks._turn_sort_key)


def _supervised_turn_roots(hooks, run_dir: Path) -> list[Path]:
    """Return only the run-local supervisor containers that hold turn packages."""
    roots = [run_dir / "supervisor_runs"]
    roots.extend(sorted(run_dir.glob("supervisor_continuation_*")))
    return [root for root in roots if root.is_dir() and hooks._is_within(root, run_dir)]


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
    except (OSError, ValueError):
        return False
    return True


def list_runs_v2(
    hooks,
    runs_root: str | Path,
    *,
    workspace_root: str | Path,
    full_limit: int = 2,
) -> dict[str, Any]:
    root = hooks.Path(runs_root)
    run_dirs = [
        item
        for item in root.iterdir()
        if item.is_dir() and hooks._canonical_run_manifest(item) is not None
    ] if root.is_dir() else []
    run_dirs.sort(key=lambda item: item.stat().st_mtime, reverse=True)
    limit = max(0, min(int(full_limit), 2))
    runs = []
    for position, run_dir in enumerate(run_dirs):
        manifest = hooks._canonical_run_manifest(run_dir)
        if manifest is None:
            continue
        display_title, display_subtitle = hooks._catalog_display_text(run_dir)
        runs.append(
            {
                "run_id": run_dir.name,
                "display_title": display_title,
                "display_subtitle": display_subtitle,
                "last_modified": run_dir.stat().st_mtime,
                "turn_count": len(hooks.find_turn_dirs(run_dir)),
                "detail_level": "full" if position < limit else "index",
                "status": manifest["status"],
                "phases": manifest["phases"],
            }
        )
    return {
        "schema_version": "ug_parent_dashboard.v2.runs",
        "full_limit": limit,
        "run_count": len(runs),
        "runs": runs,
    }


def _catalog_display_text(hooks, run_dir: Path) -> tuple[str, str]:
    manifest = hooks._canonical_run_manifest(run_dir)
    if manifest is None:
        raise hooks.DashboardLookupError("run_manifest_invalid")
    return str(manifest["display_title"]), str(manifest["display_subtitle"])


def _canonical_run_manifest(hooks, run_dir: Path) -> dict[str, Any] | None:
    manifest = hooks._load_json(run_dir / "run_manifest.json")
    if not isinstance(manifest, dict):
        return None
    if manifest.get("schema_version") != "ug_parent_dashboard.v2.run_manifest":
        return None
    if manifest.get("run_id") != run_dir.name:
        return None
    if not isinstance(manifest.get("display_title"), str) or not manifest["display_title"].strip():
        return None
    if not isinstance(manifest.get("display_subtitle"), str):
        return None
    if manifest.get("status") not in hooks._PHASE_STATUSES:
        return None
    phases = manifest.get("phases")
    if not isinstance(phases, list):
        return None
    for phase in phases:
        if not isinstance(phase, dict) or set(phase) != {"id", "label", "status"}:
            return None
        if not isinstance(phase["id"], str) or not isinstance(phase["label"], str):
            return None
        if phase["status"] not in hooks._PHASE_STATUSES:
            return None
    return manifest
