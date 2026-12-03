"""Merge rows across pages and build the offline review manifest."""
from __future__ import annotations

from pathlib import Path
from typing import Any, Iterable


def _dedupe_key(facade, entry: dict[str, Any]) -> tuple[str, str]:
    name = entry.get("name")
    if name:
        normalized_name = facade.re.sub(r"[^0-9A-Za-z\u3400-\u9fff]+", "", str(name)).lower()
        if normalized_name:
            return "name", normalized_name
    return "fingerprint", str(entry.get("row_fingerprint", ""))


def deduplicate_skill_entries(facade, entries: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    merged: dict[tuple[str, str], dict[str, Any]] = {}
    order: list[tuple[str, str]] = []
    complete_rows: set[tuple[str, str]] = set()
    for raw_entry in entries:
        entry = facade.copy.deepcopy(raw_entry)
        key = facade._dedupe_key(entry)
        if "row_partially_visible" not in entry.get("unknown_reason", []):
            complete_rows.add(key)
        if key not in merged:
            merged[key] = entry
            order.append(key)
            continue
        current = merged[key]
        current["source_pages"] = list(
            dict.fromkeys(current.get("source_pages", []) + entry.get("source_pages", []))
        )
        current["source_evidence"] = (
            current.get("source_evidence", []) + entry.get("source_evidence", [])
        )
        current["unknown_reason"] = list(
            dict.fromkeys(current.get("unknown_reason", []) + entry.get("unknown_reason", []))
        )
        if float(entry.get("confidence", 0.0)) > float(current.get("confidence", 0.0)):
            preserved_pages = current["source_pages"]
            preserved_evidence = current["source_evidence"]
            preserved_unknown = current["unknown_reason"]
            current.update(entry)
            current["source_pages"] = preserved_pages
            current["source_evidence"] = preserved_evidence
            current["unknown_reason"] = preserved_unknown
    for key in complete_rows:
        merged[key]["unknown_reason"] = [
            reason for reason in merged[key].get("unknown_reason", [])
            if reason != "row_partially_visible"
        ]
    return [merged[key] for key in order]


def _write_review_pack(facade, manifest: dict[str, Any], output_dir: Path) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    (output_dir / "manifest.json").write_text(
        facade.json.dumps(manifest, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    todo = {
        "schema_version": "uma.skill_acquisition_truth_todo.v1",
        "source_manifest": "manifest.json",
        "instructions": "Confirm or correct OCR fields. Do not infer unknown skills without visual evidence.",
        "items": [
            {
                "item_id": f"skill_{index:03d}",
                "review_status": "todo",
                "predicted": {
                    key: skill.get(key)
                    for key in (
                        "name",
                        "description",
                        "rarity",
                        "acquired",
                        "hint_level",
                        "discount_percent",
                        "cost",
                    )
                },
                "confirmed": None,
                "source_evidence": skill.get("source_evidence", []),
                "unknown_reason": skill.get("unknown_reason", []),
            }
            for index, skill in enumerate(manifest["skills"])
        ],
    }
    (output_dir / "truth.todo.json").write_text(
        facade.json.dumps(todo, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def parse_skill_acquisition_pages(
    facade,
    page_paths: Iterable[str | Path],
    *,
    output_dir: str | Path | None = None,
    ocr_backend: str = "auto",
    assume_continuous_scroll: bool = False,
    tessdata_dir: str | Path | None = None,
) -> dict[str, Any]:
    effective_backend, rapidocr_available = facade.resolve_ocr_backend(ocr_backend)
    paths = [facade.Path(path) for path in page_paths]
    if not paths:
        raise ValueError("at least one skill acquisition page is required")
    runtime = facade.resolve_tesseract_runtime(tessdata_dir=tessdata_dir)
    destination = facade.Path(output_dir) if output_dir is not None else None
    if destination is not None:
        destination.mkdir(parents=True, exist_ok=True)

    page_results: list[dict[str, Any]] = []
    all_entries: list[dict[str, Any]] = []
    point_values: list[int] = []
    warnings: list[str] = []
    continuation_pages: list[dict[str, Any]] = []
    for page_index, path in enumerate(paths):
        source = facade._read_image(path)
        normalized, source_scale = facade._normalize_image(source)
        current_points = facade.read_current_skill_points(normalized, runtime=runtime)
        if current_points is not None:
            point_values.append(current_points)
        else:
            warnings.append(f"current_skill_points_unreadable:{path}")
        layout = facade._detect_skill_row_layout(normalized)
        row_boxes = layout["usable_boxes"]
        page_entries = [
            facade._parse_row(
                normalized,
                bbox,
                source_page=path,
                page_index=page_index,
                row_index=row_index,
                source_scale=source_scale,
                output_dir=destination,
                ocr_backend=effective_backend,
                runtime=runtime,
            )
            for row_index, bbox in enumerate(row_boxes)
        ]
        all_entries.extend(page_entries)
        entry_by_bbox = {
            tuple(entry["source_evidence"][0]["normalized_row_bbox"]): entry
            for entry in page_entries
        }
        continuation_pages.append(
            {
                "path": path,
                "page_index": page_index,
                "scale": source_scale,
                "top_fragment": layout["top_fragment"],
                "bottom_fragment": layout["bottom_fragment"],
                "top_entry": entry_by_bbox.get(tuple(layout["top_fragment"]))
                if layout["top_fragment"]
                else None,
                "bottom_entry": entry_by_bbox.get(tuple(layout["bottom_fragment"]))
                if layout["bottom_fragment"]
                else None,
            }
        )
        page_results.append(
            {
                "source_page": str(path),
                "width": int(source.shape[1]),
                "height": int(source.shape[0]),
                "current_skill_points": current_points,
                "detected_usable_rows": len(page_entries),
                "row_bboxes": [facade._scaled_bbox(box, source_scale) for box in row_boxes],
                "continuation_fragments": {
                    key: facade._scaled_bbox(layout[key], source_scale) if layout[key] else None
                    for key in ("top_fragment", "bottom_fragment")
                },
            }
        )

    if assume_continuous_scroll:
        for previous, current in zip(continuation_pages, continuation_pages[1:]):
            previous_fragment = previous["bottom_fragment"]
            current_fragment = current["top_fragment"]
            if previous_fragment is None or current_fragment is None:
                continue
            previous_entry = previous["bottom_entry"]
            current_entry = current["top_entry"]
            fragment_evidence = {
                "source_page": str(current["path"]),
                "page_index": current["page_index"],
                "row_index": None,
                "row_bbox": facade._scaled_bbox(current_fragment, current["scale"]),
                "normalized_row_bbox": list(current_fragment),
                "icon_crop": None,
                "fragment_only": True,
                "continuation_position": "top",
            }
            if previous_entry is not None:
                previous_entry["source_pages"] = list(
                    dict.fromkeys(previous_entry["source_pages"] + [str(current["path"])])
                )
                previous_entry["source_evidence"].append(fragment_evidence)
            elif current_entry is not None:
                previous_evidence = {
                    "source_page": str(previous["path"]),
                    "page_index": previous["page_index"],
                    "row_index": None,
                    "row_bbox": facade._scaled_bbox(previous_fragment, previous["scale"]),
                    "normalized_row_bbox": list(previous_fragment),
                    "icon_crop": None,
                    "fragment_only": True,
                    "continuation_position": "bottom",
                }
                current_entry["source_pages"] = list(
                    dict.fromkeys(current_entry["source_pages"] + [str(previous["path"])])
                )
                current_entry["source_evidence"].insert(0, previous_evidence)

    point_counts = facade.Counter(point_values)
    current_skill_points = point_counts.most_common(1)[0][0] if point_counts else None
    if len(point_counts) > 1:
        warnings.append("current_skill_points_inconsistent_across_pages")
    skills = facade.deduplicate_skill_entries(all_entries)
    manifest = {
        "schema_version": facade.SCHEMA_VERSION,
        "parser_mode": "offline_review_only",
        "ocr_backend": effective_backend,
        "requested_ocr_backend": ocr_backend,
        "ocr_runtime": {
            "executable": str(runtime.executable),
            "tessdata_dir": str(runtime.tessdata_dir),
            "available_languages": sorted(runtime.available_languages),
            "missing_requested_languages": [
                language
                for language in ("chi_sim", "eng")
                if language not in runtime.available_languages
            ],
            "rapidocr": {
                "available": rapidocr_available,
                "used_for_names": effective_backend == "rapidocr",
            },
        },
        "assume_continuous_scroll": assume_continuous_scroll,
        "current_skill_points": current_skill_points,
        "pages": page_results,
        "skills": skills,
        "warnings": warnings,
        "planner_interface": {
            "available_skills_source": "skills",
            "adapter": "build_skill_planner_observation",
            "requires_manual_name_to_skill_id_mapping": True,
            "purchase_execution_allowed": False,
        },
    }
    if destination is not None:
        facade._write_review_pack(manifest, destination)
    return manifest
