"""Safely list or import external strategy-pack build_presets into career-workflow-library-v2.json."""
from __future__ import annotations

import argparse
from datetime import datetime
import json
from pathlib import Path
import shutil
import sys

BACKEND_ROOT = Path(__file__).resolve().parents[1]
if str(BACKEND_ROOT) not in sys.path:
    sys.path.insert(0, str(BACKEND_ROOT))

from core.auto_trainer.larc_strategy_extension import get_build_preset, strategy_pack_status
from core.career_workflow_library_v2 import (
    BuildLibraryStore,
    append_build_preset_to_store,
    create_build_from_preset,
    normalize_library_v2,
)


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconf = getattr(stream, "reconfigure", None)
        if callable(reconf):
            try:
                reconf(encoding="utf-8", errors="replace")
            except Exception:
                pass


def _backup_library(store: BuildLibraryStore) -> Path | None:
    if not store.path.is_file():
        return None
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    backup_dir = store.root / "backup" / f"pre-build-preset-{stamp}"
    backup_dir.mkdir(parents=True, exist_ok=True)
    dst = backup_dir / store.path.name
    shutil.copy2(store.path, dst)
    return dst


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = argparse.ArgumentParser(description="Import strategy-pack build_presets cleanly.")
    parser.add_argument("--root", type=Path, default=BACKEND_ROOT, help="Pacer backend root directory")
    parser.add_argument("--list", action="store_true", help="List available build presets and exit")
    parser.add_argument("--import", dest="preset_id", help="Import a single build preset by id")
    parser.add_argument("--import-all", action="store_true", help="Import all registered build presets")
    parser.add_argument("--name", help="Optional custom display name (only with --import)")
    parser.add_argument("--preserve-deck", action="store_true", help="Keep current build's support_deck slot")
    parser.add_argument("--no-select", action="store_true", help="Do not switch selected_build_id to imported build")
    parser.add_argument("--dry-run", action="store_true", help="Validate without modifying career-workflow-library-v2.json")
    args = parser.parse_args(argv)

    status = strategy_pack_status()
    presets = status.get("build_presets") or []
    if args.list or (not args.preset_id and not args.import_all):
        print(json.dumps({"build_preset_count": len(presets), "build_presets": presets}, ensure_ascii=False, indent=2))
        return 0

    if args.import_all and args.name:
        raise SystemExit("--name cannot be combined with --import-all")

    target_ids = [p["id"] for p in presets] if args.import_all else [args.preset_id]
    resolved: list[tuple[str, dict]] = []
    for pid in target_ids:
        tpl = get_build_preset(pid)
        if tpl is None:
            raise SystemExit(f"Unknown build preset id: {pid}")
        resolved.append((pid, tpl))

    store = BuildLibraryStore(args.root.resolve())
    if args.dry_run:
        lib = store.load()
        existing_names = {str(b.get("name") or "").strip() for b in lib.get("builds") or []}
        cur_id = lib.get("selected_build_id")
        cur_build = next((b for b in lib.get("builds") or [] if b.get("id") == cur_id), None)
        deck_slot = ((cur_build or {}).get("recipe") or {}).get("setup", {}).get("support_deck") if args.preserve_deck else None
        preview = []
        for pid, tpl in resolved:
            nb = create_build_from_preset(
                tpl,
                name=(args.name if not args.import_all else None),
                existing_names=existing_names,
                preserve_support_deck=deck_slot,
            )
            existing_names.add(nb["name"])
            lib["builds"].append(nb)
            if not args.no_select:
                lib["selected_build_id"] = nb["id"]
            preview.append({"preset_id": pid, "new_build_id": nb["id"], "name": nb["name"]})
        normalize_library_v2(lib)
        print(json.dumps({"dry_run": True, "would_import": preview, "total_builds_after": len(lib["builds"])}, ensure_ascii=False, indent=2))
        return 0

    backup_path = _backup_library(store)
    created_items = []
    for idx, (pid, tpl) in enumerate(resolved):
        select_this = (not args.no_select) and (idx == 0 if args.import_all else True)
        saved, created = append_build_preset_to_store(
            store,
            tpl,
            name=(args.name if not args.import_all else None),
            select=select_this,
            preserve_current_deck=args.preserve_deck,
        )
        created_items.append({"preset_id": pid, "build_id": created["id"], "name": created["name"], "selected": saved.get("selected_build_id") == created["id"]})

    print(
        json.dumps(
            {
                "ok": True,
                "library_path": str(store.path),
                "backup_path": str(backup_path) if backup_path else None,
                "imported": created_items,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
