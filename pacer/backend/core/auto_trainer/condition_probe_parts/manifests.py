"""Read and validate the provenance and geometry in template manifests."""
from __future__ import annotations

from pathlib import Path
from typing import Any, TYPE_CHECKING

if TYPE_CHECKING:
    from ..condition_probe import AbilityButtonBank, AbilityButtonTemplate, EmptyStateTemplate


def _load_json_manifest(hooks, path: Path) -> dict[str, Any] | None:
    try:
        raw = hooks.json.loads(path.read_text(encoding="utf-8"))
    except (OSError, hooks.json.JSONDecodeError):
        return None
    return raw if isinstance(raw, dict) else None


def _manifest_sha256(hooks, value: Any) -> str | None:
    return value if isinstance(value, str) and hooks._SHA256_RE.fullmatch(value) else None


def _manifest_roi(value: Any) -> tuple[int, int, int, int] | None:
    if (
        not isinstance(value, list)
        or len(value) != 4
        or any(not isinstance(item, int) or isinstance(item, bool) for item in value)
    ):
        return None
    x0, y0, x1, y1 = value
    if x0 < 0 or y0 < 0 or x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1, y1


def _manifest_threshold(hooks, value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    threshold = float(value)
    return threshold if hooks.math.isfinite(threshold) and 0.0 < threshold <= 1.0 else None


def _manifest_asset_path(hooks, value: Any) -> Path | None:
    if not isinstance(value, str) or not value:
        return None
    path = hooks.Path(value)
    if path.is_absolute() or ".." in path.parts:
        return None
    return hooks.ABILITY_BUTTON_TEMPLATE_ROOT / path


def _load_ability_button_bank(hooks) -> AbilityButtonBank | None:
    manifest = hooks._load_json_manifest(hooks.ABILITY_BUTTON_BANK_MANIFEST)
    if manifest is None or manifest.get("schema_version") != "condition_probe.ability_button_bank.v1":
        return None
    roi = hooks._manifest_roi(manifest.get("roi"))
    threshold = hooks._manifest_threshold(manifest.get("threshold"))
    entries = manifest.get("templates")
    if roi is None or threshold is None or not isinstance(entries, list) or not entries:
        return None
    definitions: list[AbilityButtonTemplate] = []
    seen_ids: set[str] = set()
    for entry in entries:
        if not isinstance(entry, dict):
            return None
        template_id = entry.get("template_id")
        path = hooks._manifest_asset_path(entry.get("path"))
        asset_sha256 = hooks._manifest_sha256(entry.get("asset_sha256"))
        source_sha256 = hooks._manifest_sha256(entry.get("source_sha256"))
        provenance = entry.get("source_path")
        if (
            not isinstance(template_id, str)
            or not template_id
            or template_id in seen_ids
            or path is None
            or asset_sha256 is None
            or source_sha256 is None
            or not isinstance(provenance, str)
            or not provenance
        ):
            return None
        seen_ids.add(template_id)
        definitions.append(
            hooks.AbilityButtonTemplate(template_id, path, asset_sha256, source_sha256, provenance)
        )
    return hooks.AbilityButtonBank(roi, threshold, tuple(definitions))


def _load_empty_state_template(hooks) -> tuple[EmptyStateTemplate, float] | None:
    manifest = hooks._load_json_manifest(hooks.EMPTY_STATE_MANIFEST)
    if manifest is None or manifest.get("schema_version") != "condition_probe.empty_state.v1":
        return None
    value = manifest.get("value")
    roi = hooks._manifest_roi(manifest.get("roi"))
    threshold = hooks._manifest_threshold(manifest.get("threshold"))
    template = manifest.get("template")
    if not isinstance(value, str) or not value or roi is None or threshold is None or not isinstance(template, dict):
        return None
    path = hooks._manifest_asset_path(template.get("path"))
    asset_sha256 = hooks._manifest_sha256(template.get("asset_sha256"))
    source_sha256 = hooks._manifest_sha256(template.get("source_sha256"))
    provenance = template.get("source_path")
    if (
        path is None
        or asset_sha256 is None
        or source_sha256 is None
        or not isinstance(provenance, str)
        or not provenance
    ):
        return None
    return hooks.EmptyStateTemplate(value, path, asset_sha256, source_sha256, roi, provenance), threshold
