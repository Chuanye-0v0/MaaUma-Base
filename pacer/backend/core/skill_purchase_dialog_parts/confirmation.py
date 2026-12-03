"""Inspect single-row and batch purchase confirmation frames."""
from __future__ import annotations

from typing import Any, Mapping


def inspect_skill_purchase_confirmation_dialog(
    facade,
    image: Any, *, reviewed_rows: Mapping[str, Any]
) -> dict[str, Any]:
    rejected = facade._rejected_state()
    if not isinstance(image, facade.np.ndarray) or image.shape != (1280, 720, 3):
        return rejected
    if not isinstance(reviewed_rows, facade.Mapping) or len(reviewed_rows) != 1:
        return rejected
    review = next(iter(reviewed_rows.values()))
    if not facade._valid_review(review):
        return rejected
    header_ok = facade._bright_green_ratio(image[32:95, 8:713]) >= 0.75
    left_white = facade._white_ratio(image[1144:1222, 60:343])
    final_control = facade._final_green_control(image)
    if final_control is None:
        return rejected

    runtime = facade.resolve_tesseract_runtime()
    title_candidates = facade._ocr_variants(image[25:100, 120:610], runtime=runtime)
    name_candidates = facade._ocr_variants(image[125:180, 130:430], runtime=runtime)
    description_candidates = facade._ocr_variants(
        image[175:250, 125:675], runtime=runtime
    )
    right_candidates = facade._ocr_variants(image[1135:1225, 375:665], runtime=runtime)
    left_candidates = facade._ocr_variants(image[1135:1225, 55:350], runtime=runtime)
    full_text, _full_confidence = facade._ocr_data(
        facade.cv2.resize(image, None, fx=1.25, fy=1.25, interpolation=facade.cv2.INTER_CUBIC),
        psm=6,
        runtime=runtime,
    )

    title_ok = facade._supported_exact(title_candidates, "技能获取确认", minimum=0.90, count=2)
    observed_name = str(review["observed_name"])
    high_margin_review = facade._high_margin_review_enabled(review)
    direct_parser_review = facade._direct_parser_review_enabled(review)
    name_ok = facade._supported_direct_exact_name(
        name_candidates, observed_name
    ) or (
        high_margin_review
        and facade._supported_exact_across_variants(
            name_candidates,
            observed_name,
            minimum=0.65,
            distinct_variants=2,
        )
    ) or (
        facade._supported_catalog_alias_name(name_candidates, review)
    )
    description_token = str(review["required_description_token"])
    description_minimum = 0.75 if high_margin_review else 0.80
    matching_descriptions = [
        candidate
        for candidate in description_candidates
        if (
            facade._description_token_matches(description_token, candidate.get("text"))
            or facade._full_description_exact(
                description_token, candidate.get("text")
            )
        )
        and isinstance(candidate.get("confidence"), (int, float))
        and float(candidate["confidence"]) >= description_minimum
    ]
    description_ok = facade._description_token_supported(
        description_token, description_candidates
    )
    full_description_once_ok = facade._supported_full_description_once(
        description_token,
        description_candidates,
        minimum=description_minimum,
    )
    identity_ok = facade._dialog_identity_evidence_accepted(
        name_ok=name_ok,
        description_ok=description_ok,
        full_description_once_ok=full_description_once_ok,
        high_margin_review=high_margin_review,
        direct_parser_review=direct_parser_review,
    )
    best_description = max(
        matching_descriptions,
        key=lambda candidate: float(candidate["confidence"]),
        default={"text": "", "confidence": 0.0},
    )
    right_text_ok = facade._supported_exact(
        right_candidates, "技能获取", minimum=0.70, count=1
    )
    left_text_ok = facade._supported_exact(left_candidates, "取消", minimum=0.70, count=1)
    resource_text = " ".join(
        [full_text]
        + [str(candidate["text"]) for candidate in title_candidates]
        + [str(candidate["text"]) for candidate in name_candidates]
        + [str(candidate["text"]) for candidate in description_candidates]
        + [str(candidate["text"]) for candidate in right_candidates]
        + [str(candidate["text"]) for candidate in left_candidates]
    )
    danger_flags = (
        ["forbidden_resource_text"]
        if facade._contains_forbidden_resource_terms(resource_text)
        else []
    )
    accepted = bool(
        title_ok
        and identity_ok
        and right_text_ok
        and left_text_ok
        and final_control is not None
        and not danger_flags
    )
    if not accepted:
        return {
            **rejected,
            "dialog_title_candidates": title_candidates,
            "name_candidates": name_candidates,
            "description_candidates": description_candidates,
            "dangerous_resource_flags": danger_flags,
            "structural_evidence": {
                "title_ok": title_ok,
                "name_ok": name_ok,
                "description_ok": description_ok,
                "full_description_once_ok": full_description_once_ok,
                "identity_ok": identity_ok,
                "right_text_ok": right_text_ok,
                "left_text_ok": left_text_ok,
                "header_ok": header_ok,
                "left_white_ratio": round(left_white, 4),
                "final_control_found": final_control is not None,
            },
        }
    return {
        "accepted": True,
        "page_kind": "confirmation_dialog",
        "screen_kind": "confirmation_dialog",
        "dialog_title": "技能获取确认",
        "dialog_title_candidates": title_candidates,
        "confirmed_item_ids": [str(review["item_id"])],
        "observed_name": observed_name,
        "name_candidates": name_candidates,
        "description": facade.re.sub(r"\s+", " ", str(best_description["text"])).strip(),
        "description_confidence": round(float(best_description["confidence"]), 4),
        "cancel_control": {"x": 201, "y": 1183},
        "final_confirm_control": final_control,
        "dangerous_resource_flags": [],
        "currency_scope": "skill_points_only",
        "observed_currency": "skill_points",
    }


def inspect_skill_batch_purchase_confirmation_dialog(
    facade,
    image: Any, *, reviewed_rows: Mapping[str, Any]
) -> dict[str, Any]:
    rejected = facade._rejected_state()
    if not isinstance(image, facade.np.ndarray) or image.shape != (1280, 720, 3):
        return rejected
    if not isinstance(reviewed_rows, facade.Mapping) or len(reviewed_rows) != 2:
        return rejected
    reviews = list(reviewed_rows.values())
    if not facade._valid_batch_reviews(reviews):
        return rejected

    header_ok = facade._bright_green_ratio(image[32:95, 8:713]) >= 0.75
    left_white = facade._white_ratio(image[1144:1222, 60:343])
    empty_tail_white = facade._white_ratio(image[490:1040, 16:704])
    slot_states = [facade._confirmation_row_slot_state(image, y)
                   for y in (125, 307, 489, 670, 851)]
    final_control = facade._final_green_control(image)
    if (
        slot_states != [True, True, False, False, False]
        or final_control is None
    ):
        return rejected

    runtime = facade.resolve_tesseract_runtime()
    title_candidates = facade._ocr_variants(image[25:100, 120:610], runtime=runtime)
    right_candidates = facade._ocr_variants(
        image[1135:1225, 375:665], runtime=runtime
    )
    left_candidates = facade._ocr_variants(
        image[1135:1225, 55:350], runtime=runtime
    )
    row_crops = (
        (image[125:180, 130:675], image[175:250, 125:675]),
        (image[310:365, 130:675], image[355:435, 125:675]),
    )
    row_evidence: list[dict[str, Any]] = []
    for review, (name_crop, description_crop) in zip(reviews, row_crops):
        name_candidates = facade._ocr_variants(name_crop, runtime=runtime)
        description_candidates = facade._ocr_variants(
            description_crop, runtime=runtime
        )
        token = str(review["required_description_token"])
        matching = [
            candidate
            for candidate in description_candidates
            if facade._full_description_exact(token, candidate.get("text"))
            and isinstance(candidate.get("confidence"), (int, float))
            and not isinstance(candidate.get("confidence"), bool)
            and float(candidate["confidence"]) >= 0.80
        ]
        row_evidence.append(
            {
                "item_id": str(review["item_id"]),
                "name_candidates": name_candidates,
                "description_candidates": description_candidates,
                "description_ok": bool(matching),
                "description": (
                    facade.re.sub(
                        r"\s+",
                        " ",
                        str(
                            max(
                                matching,
                                key=lambda candidate: float(
                                    candidate["confidence"]
                                ),
                                default={"text": ""},
                            )["text"]
                        ),
                    ).strip()
                ),
            }
        )

    title_ok = facade._supported_exact(
        title_candidates, "技能获取确认", minimum=0.90, count=2
    )
    right_text_ok = facade._supported_exact(
        right_candidates, "技能获取", minimum=0.70, count=1
    )
    left_text_ok = facade._supported_exact(
        left_candidates, "取消", minimum=0.70, count=1
    )
    full_text, _full_confidence = facade._ocr_data(
        facade.cv2.resize(
            image, None, fx=1.25, fy=1.25, interpolation=facade.cv2.INTER_CUBIC
        ),
        psm=6,
        runtime=runtime,
    )
    danger_flags = (
        ["forbidden_resource_text"]
        if facade._contains_forbidden_resource_terms(full_text)
        else []
    )
    accepted = bool(
        title_ok
        and right_text_ok
        and left_text_ok
        and all(row["description_ok"] for row in row_evidence)
        and not danger_flags
    )
    if not accepted:
        return {
            **rejected,
            "dialog_title_candidates": title_candidates,
            "batch_row_evidence": row_evidence,
            "dangerous_resource_flags": danger_flags,
            "structural_evidence": {
                "title_ok": title_ok,
                "right_text_ok": right_text_ok,
                "left_text_ok": left_text_ok,
                "description_rows_ok": [
                    row["description_ok"] for row in row_evidence
                ],
                "header_ok": header_ok,
                "left_white_ratio": round(left_white, 4),
                "empty_tail_white_ratio": round(empty_tail_white, 4),
                "row_slot_states": slot_states,
                "final_control_found": final_control is not None,
            },
        }
    return {
        "accepted": True,
        "page_kind": "confirmation_dialog",
        "screen_kind": "confirmation_dialog",
        "dialog_title": "技能获取确认",
        "dialog_title_candidates": title_candidates,
        "confirmed_item_ids": [row["item_id"] for row in row_evidence],
        "observed_names": [str(review["observed_name"]) for review in reviews],
        "descriptions": [row["description"] for row in row_evidence],
        "batch_row_evidence": row_evidence,
        "observed_row_count": 2,
        "no_extra_rows": True,
        "cancel_control": {"x": 201, "y": 1183},
        "final_confirm_control": final_control,
        "dangerous_resource_flags": [],
        "currency_scope": "skill_points_only",
        "observed_currency": "skill_points",
    }
