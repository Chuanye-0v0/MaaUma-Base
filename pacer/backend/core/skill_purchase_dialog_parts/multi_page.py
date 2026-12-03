"""Verify multi-page confirmation coverage and reviewed rows."""
from __future__ import annotations

from typing import Any


def inspect_skill_multi_page_purchase_confirmation_dialog(
    facade,
    images: Any, *, expected_rows: Any
) -> dict[str, Any]:
    rejected = facade._rejected_state()
    if (
        not isinstance(images, list)
        or len(images) < 2
        or not all(
            isinstance(image, facade.np.ndarray) and image.shape == (1280, 720, 3)
            for image in images
        )
        or not facade._valid_multi_page_expected_rows(expected_rows)
    ):
        return rejected

    runtime = facade.resolve_tesseract_runtime()
    page_row_indexes: list[list[int]] = []
    page_evidence: list[dict[str, Any]] = []
    all_resource_text: list[str] = []
    all_row_y_positions = (125, 307, 489, 670, 851)
    single_page_batch = len(expected_rows) <= len(all_row_y_positions)
    page_images = [images[-1]] if single_page_batch else images
    row_y_positions = (
        all_row_y_positions[: len(expected_rows)]
        if single_page_batch
        else all_row_y_positions
    )
    read_text = (
        facade._multi_page_rapidocr_variants
        if "chi_sim" not in getattr(runtime, "available_languages", {"chi_sim"})
        else facade._ocr_variants
    )
    for image in page_images:
        header_ok = facade._bright_green_ratio(image[32:95, 8:713]) >= 0.75
        left_white = facade._white_ratio(image[1144:1222, 60:343])
        final_control = facade._final_green_control(image)
        if final_control is None:
            return rejected

        title_candidates = read_text(
            image[25:100, 120:610], runtime=runtime
        )
        right_candidates = read_text(
            image[1135:1225, 375:665], runtime=runtime
        )
        left_candidates = read_text(
            image[1135:1225, 55:350], runtime=runtime
        )
        if not (
            facade._supported_exact(
                title_candidates, "技能获取确认", minimum=0.90, count=2
            )
            and facade._supported_exact(
                right_candidates, "技能获取", minimum=0.70, count=1
            )
            and facade._supported_exact(
                left_candidates, "取消", minimum=0.70, count=1
            )
        ):
            return rejected

        indexes: list[int] = []
        rows: list[dict[str, Any]] = []
        for y in row_y_positions:
            name_candidates = read_text(
                image[y : y + 55, 125:680], runtime=runtime
            )
            description_candidates = read_text(
                image[y + 50 : y + 130, 125:680], runtime=runtime
            )
            matches = facade._matching_multi_page_expected_indexes(
                expected_rows,
                name_candidates=name_candidates,
                description_candidates=description_candidates,
            )
            if len(matches) != 1:
                return {
                    **rejected,
                    "page_row_indexes": page_row_indexes,
                    "page_evidence": page_evidence,
                    "failed_row": {
                        "y": y,
                        "matching_expected_indexes": matches,
                        "name_candidates": name_candidates,
                        "description_candidates": description_candidates,
                    },
                }
            index = matches[0]
            indexes.append(index)
            rows.append(
                {
                    "expected_index": index,
                    "item_id": str(expected_rows[index]["item_id"]),
                    "name_candidates": name_candidates,
                    "description_candidates": description_candidates,
                }
            )
            all_resource_text.extend(
                str(candidate.get("raw_text", candidate.get("text", "")))
                for candidate in name_candidates + description_candidates
            )
        if indexes != list(range(indexes[0], indexes[0] + len(indexes))):
            return rejected
        page_row_indexes.append(indexes)
        page_evidence.append(
            {
                "row_indexes": indexes,
                "rows": rows,
                "title_candidates": title_candidates,
            }
        )
        all_resource_text.extend(
            str(candidate.get("raw_text", candidate.get("text", "")))
            for candidate in title_candidates + right_candidates + left_candidates
        )

    if (
        page_row_indexes[0][0] != 0
        or page_row_indexes[-1][-1] != len(expected_rows) - 1
        or any(
            current[0] <= previous[0] or current[0] > previous[-1]
            for previous, current in zip(
                page_row_indexes, page_row_indexes[1:]
            )
        )
        or sorted({index for page in page_row_indexes for index in page})
        != list(range(len(expected_rows)))
    ):
        return rejected

    danger_flags = (
        ["forbidden_resource_text"]
        if facade._contains_forbidden_resource_terms(" ".join(all_resource_text))
        else []
    )
    if danger_flags:
        return {**rejected, "dangerous_resource_flags": danger_flags}
    planned_item_ids = [
        str(row["item_id"])
        for row in expected_rows
        if row["kind"] == "planned"
    ]
    auto_included_item_ids = [
        str(row["item_id"])
        for row in expected_rows
        if row["kind"] == "auto_included_lower"
    ]
    return {
        "accepted": True,
        "page_kind": "confirmation_dialog",
        "screen_kind": "confirmation_dialog",
        "dialog_title": "技能获取确认",
        "confirmed_item_ids": [
            str(row["item_id"]) for row in expected_rows
        ],
        "planned_item_ids": planned_item_ids,
        "auto_included_item_ids": auto_included_item_ids,
        "page_row_indexes": page_row_indexes,
        "page_evidence": page_evidence,
        "cancel_control": {"x": 201, "y": 1183},
        "final_confirm_control": facade._final_green_control(images[-1]),
        "dangerous_resource_flags": [],
        "currency_scope": "skill_points_only",
        "observed_currency": "skill_points",
    }


def _valid_multi_page_expected_rows(facade, value: Any) -> bool:
    if not isinstance(value, list) or len(value) < 2:
        return False
    item_ids: set[str] = set()
    descriptions: set[str] = set()
    for index, row in enumerate(value):
        if (
            not isinstance(row, facade.Mapping)
            or not isinstance(row.get("item_id"), str)
            or not row["item_id"]
            or not isinstance(row.get("name"), str)
            or not row["name"]
            or not isinstance(row.get("description"), str)
            or not row["description"]
            or row.get("kind") not in {"planned", "auto_included_lower"}
            or row["item_id"] in item_ids
            or row["description"] in descriptions
        ):
            return False
        item_ids.add(row["item_id"])
        descriptions.add(row["description"])
        if row["kind"] == "planned":
            if "parent_item_id" in row:
                return False
            continue
        parent = row.get("parent_item_id")
        if (
            not isinstance(parent, str)
            or index == 0
            or value[index - 1].get("item_id") != parent
            or facade._ALLOWED_AUTO_INCLUDED_LOWER_SKILLS.get(parent)
            != row["item_id"]
        ):
            return False
    return True


def _valid_batch_reviews(facade, reviews: list[Any]) -> bool:
    if len(reviews) != 2 or not all(facade._valid_review(review) for review in reviews):
        return False
    source_reports = {review.get("source_report_sha256") for review in reviews}
    initial_points = {review.get("expected_initial_skill_points") for review in reviews}
    if len(source_reports) != 1 or len(initial_points) != 1:
        return False
    initial = reviews[0].get("expected_initial_skill_points")
    if not isinstance(initial, int) or isinstance(initial, bool):
        return False
    required_evidence = {"name", "description", "cost", "rarity", "icon_color"}
    cumulative = 0
    source_pages: set[str] = set()
    row_indexes: list[int] = []
    for review in reviews:
        source_binding = review.get("source_binding")
        evidence = review.get("name_resolution_evidence")
        cost = review.get("observed_final_cost")
        if (
            review.get("name_binding_source")
            not in {
                "catalog_corroborated_ocr_alias",
                "strong_identity_binding_fallback",
            }
            or not isinstance(review.get("name_resolution_confidence"), (int, float))
            or isinstance(review.get("name_resolution_confidence"), bool)
            or float(review["name_resolution_confidence"]) < 0.95
            or not isinstance(review.get("name_resolution_margin"), (int, float))
            or isinstance(review.get("name_resolution_margin"), bool)
            or float(review["name_resolution_margin"]) < 0.25
            or review.get("name_resolution_evidence_dimensions") != 5
            or not isinstance(evidence, facade.Mapping)
            or any(
                not isinstance(evidence.get(key), (int, float))
                or isinstance(evidence.get(key), bool)
                or float(evidence[key]) < 0.90
                for key in required_evidence
            )
            or not isinstance(cost, int)
            or isinstance(cost, bool)
            or cost <= 0
            or not isinstance(source_binding, facade.Mapping)
            or not isinstance(source_binding.get("source_page"), str)
            or not isinstance(source_binding.get("row_index"), int)
            or isinstance(source_binding.get("row_index"), bool)
            or not facade._valid_bbox(source_binding.get("row_bbox"))
            or not isinstance(review.get("source_row_fingerprint"), str)
            or not review.get("source_row_fingerprint")
        ):
            return False
        cumulative += cost
        if (
            review.get("expected_selected_total") != cumulative
            or review.get("expected_remaining_skill_points")
            != initial - cumulative
        ):
            return False
        source_pages.add(source_binding["source_page"])
        row_indexes.append(source_binding["row_index"])
    return len(source_pages) == 1 and row_indexes == sorted(row_indexes)
