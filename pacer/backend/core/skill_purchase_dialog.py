"""Same-frame parser and verifier for the final skill-purchase dialog."""

from __future__ import annotations

import re
from difflib import SequenceMatcher
from typing import Any, Mapping

import cv2
import numpy as np

from core.perception import Perception
from core.name_match import name_similarity
from core.skill_acquisition_parser import (
    _normalize_ocr_text,
    _ocr_data,
    _prepare_text_variants,
    resolve_tesseract_runtime,
)
from core.skill_purchase_executor import DialogVerification


def _load_parts():
    """Load sibling helpers even when a filename loader has selected a different core."""
    from importlib import import_module
    from pathlib import Path
    import sys
    from types import ModuleType

    directory = Path(__file__).resolve().parent
    root = __package__ or "core"
    if directory not in map(Path, getattr(sys.modules.get(root), "__path__", ())):
        root = f"_pacer_split_core_{hash(directory):x}"
        package = ModuleType(root)
        package.__path__ = [str(directory)]
        sys.modules.setdefault(root, package)
    return import_module(f"{root}.skill_purchase_dialog_parts")


_parts = _load_parts()
_facade = _parts.ModuleHooks(globals())


_FORBIDDEN_RESOURCE_TERMS = (
    "萝卜",
    "付费",
    "充值",
    "购买体力",
    "恢复体力",
    "闹钟",
    "复活",
)


def inspect_skill_purchase_confirmation_dialog(
    image: Any, *, reviewed_rows: Mapping[str, Any]
) -> dict[str, Any]:
    """Return a fail-closed current-run dialog state from one canonical frame."""
    return _parts.confirmation.inspect_skill_purchase_confirmation_dialog(
        _facade, image, reviewed_rows=reviewed_rows,
    )


def inspect_skill_batch_purchase_confirmation_dialog(
    image: Any, *, reviewed_rows: Mapping[str, Any]
) -> dict[str, Any]:
    """Verify the current two-row batch dialog without trusting row names alone."""
    return _parts.confirmation.inspect_skill_batch_purchase_confirmation_dialog(
        _facade, image, reviewed_rows=reviewed_rows,
    )


_ALLOWED_AUTO_INCLUDED_LOWER_SKILLS_V1 = {
    "arc_master": "corner_adept_circle",
    "ears_in_wind": "near_danger",
    "ura_db_200341": "ura_db_200342",
}
_ALLOWED_AUTO_INCLUDED_LOWER_SKILLS_V2 = {
    **_ALLOWED_AUTO_INCLUDED_LOWER_SKILLS_V1,
    "cn:耳边风": "cn:临危不乱",
}
_ALLOWED_AUTO_INCLUDED_LOWER_SKILLS = {
    **_ALLOWED_AUTO_INCLUDED_LOWER_SKILLS_V2,
    "cn:曲线行家": "cn:弯道加速○",
    "cn:永不言弃": "cn:坚定之心",
}


def inspect_skill_multi_page_purchase_confirmation_dialog(
    images: Any, *, expected_rows: Any
) -> dict[str, Any]:
    """Close a scrollable confirmation dialog over an exact ordered skill chain."""
    return _parts.multi_page.inspect_skill_multi_page_purchase_confirmation_dialog(
        _facade, images, expected_rows=expected_rows,
    )


def _valid_multi_page_expected_rows(value: Any) -> bool:
    return _parts.multi_page._valid_multi_page_expected_rows(_facade, value)


def _valid_batch_reviews(reviews: list[Any]) -> bool:
    return _parts.multi_page._valid_batch_reviews(_facade, reviews)


def _dialog_identity_evidence_accepted(
    *,
    name_ok: bool,
    description_ok: bool,
    full_description_once_ok: bool,
    high_margin_review: bool,
    direct_parser_review: bool = False,
) -> bool:
    """Require an exact identity anchor plus independently readable description."""
    return _parts.identity._dialog_identity_evidence_accepted(
        name_ok=name_ok, description_ok=description_ok,
        full_description_once_ok=full_description_once_ok, high_margin_review=high_margin_review,
        direct_parser_review=direct_parser_review,
    )


class CurrentRunSkillDialogVerifier:
    """Independently bind a parsed dialog to the one-purchase live plan."""

    def verify(
        self, dialog_state: Mapping[str, Any], plan: Mapping[str, Any]
    ) -> DialogVerification:
        if dialog_state.get("accepted") is not True:
            return DialogVerification(False, "skill_dialog_not_accepted")
        if (
            dialog_state.get("page_kind") != "confirmation_dialog"
            or dialog_state.get("screen_kind") != "confirmation_dialog"
            or dialog_state.get("dialog_title") != "技能获取确认"
        ):
            return DialogVerification(False, "skill_dialog_page_mismatch")
        purchases = plan.get("purchases")
        if not isinstance(purchases, list) or len(purchases) != 1:
            return DialogVerification(False, "skill_dialog_plan_not_unique")
        purchase = purchases[0]
        if not isinstance(purchase, Mapping):
            return DialogVerification(False, "skill_dialog_plan_invalid")
        expected_name = purchase.get("must_satisfy_ocr", {}).get("observed_name")
        if (
            dialog_state.get("confirmed_item_ids") != [purchase.get("item_id")]
            or name_similarity(dialog_state.get("observed_name"), expected_name) < 0.60
        ):
            return DialogVerification(False, "skill_dialog_identity_mismatch")
        if dialog_state.get("dangerous_resource_flags") != []:
            return DialogVerification(False, "skill_dialog_resource_signal")
        if not _valid_control(dialog_state.get("final_confirm_control")):
            return DialogVerification(False, "skill_dialog_final_control_invalid")
        return DialogVerification(True, "current_run_skill_dialog_verified")


class CurrentRunMultiPageSkillDialogVerifier:
    """Bind a closed multi-page dialog to the exact promoted purchase plan."""

    def __init__(self, expected_rows: Any) -> None:
        self.expected_rows = (
            [dict(row) for row in expected_rows]
            if _valid_multi_page_expected_rows(expected_rows)
            else []
        )

    def verify(
        self, dialog_state: Mapping[str, Any], plan: Mapping[str, Any]
    ) -> DialogVerification:
        if not self.expected_rows:
            return DialogVerification(False, "multi_page_expected_rows_invalid")
        if (
            dialog_state.get("accepted") is not True
            or dialog_state.get("page_kind") != "confirmation_dialog"
            or dialog_state.get("screen_kind") != "confirmation_dialog"
            or dialog_state.get("dialog_title") != "技能获取确认"
            or dialog_state.get("dangerous_resource_flags") != []
        ):
            return DialogVerification(False, "multi_page_skill_dialog_not_accepted")
        purchases = plan.get("purchases")
        if (
            not isinstance(purchases, list)
            or len(purchases) < 2
            or not all(isinstance(purchase, Mapping) for purchase in purchases)
        ):
            return DialogVerification(False, "multi_page_skill_plan_invalid")
        expected_all = [str(row["item_id"]) for row in self.expected_rows]
        expected_planned = [
            str(row["item_id"])
            for row in self.expected_rows
            if row["kind"] == "planned"
        ]
        expected_auto = [
            str(row["item_id"])
            for row in self.expected_rows
            if row["kind"] == "auto_included_lower"
        ]
        plan_ids = [str(purchase.get("item_id")) for purchase in purchases]
        if (
            plan_ids != expected_planned
            or dialog_state.get("confirmed_item_ids") != expected_all
            or dialog_state.get("planned_item_ids") != expected_planned
            or dialog_state.get("auto_included_item_ids") != expected_auto
        ):
            return DialogVerification(False, "multi_page_skill_identity_mismatch")
        page_indexes = dialog_state.get("page_row_indexes")
        if (
            not isinstance(page_indexes, list)
            or len(page_indexes) < 1
            or page_indexes[0][0] != 0
            or page_indexes[-1][-1] != len(expected_all) - 1
        ):
            return DialogVerification(False, "multi_page_skill_closure_missing")
        if not _valid_control(dialog_state.get("final_confirm_control")):
            return DialogVerification(
                False, "multi_page_skill_final_control_invalid"
            )
        return DialogVerification(
            True, "current_run_multi_page_skill_dialog_verified"
        )


def inspect_skill_purchase_success_dialog(
    image: Any, *, reviewed_rows: Mapping[str, Any]
) -> dict[str, Any]:
    """Verify the post-purchase success modal and expose only its close control."""
    return _parts.success.inspect_skill_purchase_success_dialog(
        _facade, image, reviewed_rows=reviewed_rows,
    )


def inspect_skill_batch_purchase_success_dialog(
    image: Any, *, reviewed_rows: Mapping[str, Any]
) -> dict[str, Any]:
    """Verify a two-skill success modal after the exact batch confirmation."""
    return _parts.success.inspect_skill_batch_purchase_success_dialog(
        _facade, image, reviewed_rows=reviewed_rows,
    )


def inspect_skill_multi_purchase_success_dialog(
    image: Any, *, confirmed_item_ids: Any
) -> dict[str, Any]:
    """Verify a closed 2-6 icon success grid before exposing close."""
    return _parts.success.inspect_skill_multi_purchase_success_dialog(
        _facade, image, confirmed_item_ids=confirmed_item_ids,
    )


def _icon_chroma_ratio(image: np.ndarray) -> float:
    return _parts.success._icon_chroma_ratio(_facade, image)


def _inspect_skill_purchase_success_layout(
    image: Any,
    *,
    confirmed_item_ids: list[str],
    expected_icon_count: int,
) -> dict[str, Any]:
    return _parts.success._inspect_skill_purchase_success_layout(
        _facade, image, confirmed_item_ids=confirmed_item_ids, expected_icon_count=expected_icon_count,
    )


def _multi_page_rapidocr_variants(image: np.ndarray, *, runtime: Any) -> list[dict[str, Any]]:
    """Use the already installed skill-page reader when Tesseract lacks Chinese."""
    return _parts.controls._multi_page_rapidocr_variants(_facade, image, runtime=runtime)


def _confirmation_row_slot_state(image: np.ndarray, y: int) -> bool | None:
    """Locate a complete card outline, never infer count from white fill."""
    return _parts.controls._confirmation_row_slot_state(_facade, image, y)


def _outlined_enabled_control(
    image: np.ndarray, region: tuple[int, int, int, int]
) -> dict[str, int] | None:
    """One outlined control with enabled label ink; caller reads exact text."""
    return _parts.controls._outlined_enabled_control(_facade, image, region)


def _multi_success_rapidocr_variants(image: np.ndarray, *, runtime: Any) -> list[dict[str, Any]]:
    """Keep four actual preprocessing reads for the success-status evidence gate."""
    return _parts.controls._multi_success_rapidocr_variants(_facade, image, runtime=runtime)


def _ocr_variants(image: np.ndarray, *, runtime: Any) -> list[dict[str, Any]]:
    return _parts.controls._ocr_variants(_facade, image, runtime=runtime)


def _supported_exact(
    candidates: list[dict[str, Any]], expected: str, *, minimum: float, count: int
) -> bool:
    return _parts.identity._supported_exact(candidates, expected, minimum=minimum, count=count)


def _supported_contains(
    candidates: list[dict[str, Any]], expected: str, *, minimum: float, count: int
) -> bool:
    return _parts.identity._supported_contains(candidates, expected, minimum=minimum, count=count)


def _supported_direct_exact_name(
    candidates: list[dict[str, Any]], expected: str
) -> bool:
    return _parts.identity._supported_direct_exact_name(_facade, candidates, expected)


def _supported_exact_across_variants(
    candidates: list[dict[str, Any]],
    expected: str,
    *,
    minimum: float,
    distinct_variants: int,
) -> bool:
    return _parts.identity._supported_exact_across_variants(
        candidates, expected, minimum=minimum, distinct_variants=distinct_variants,
    )


def _supported_full_description_once(
    expected: str,
    candidates: list[dict[str, Any]],
    *,
    minimum: float,
) -> bool:
    return _parts.identity._supported_full_description_once(
        _facade, expected, candidates, minimum=minimum,
    )


def _supported_multi_page_expected_row(
    expected: Mapping[str, Any],
    *,
    name_candidates: list[dict[str, Any]],
    description_candidates: list[dict[str, Any]],
) -> bool:
    return _parts.identity._supported_multi_page_expected_row(
        _facade, expected, name_candidates=name_candidates,
        description_candidates=description_candidates,
    )


def _matching_multi_page_expected_indexes(
    expected_rows: list[Mapping[str, Any]],
    *,
    name_candidates: list[dict[str, Any]],
    description_candidates: list[dict[str, Any]],
) -> list[int]:
    return _parts.identity._matching_multi_page_expected_indexes(
        _facade, expected_rows, name_candidates=name_candidates,
        description_candidates=description_candidates,
    )


def _supported_high_similarity_description(
    expected: str, candidates: list[dict[str, Any]]
) -> bool:
    return _parts.identity._supported_high_similarity_description(_facade, expected, candidates)


def _common_suffix_length(left: str, right: str) -> int:
    return _parts.identity._common_suffix_length(left, right)


def _full_description_exact(expected: Any, observed: Any) -> bool:
    return _parts.identity._full_description_exact(_facade, expected, observed)


def _high_margin_review_enabled(review: Mapping[str, Any]) -> bool:
    return _parts.identity._high_margin_review_enabled(review)


def _direct_parser_review_enabled(review: Mapping[str, Any]) -> bool:
    return _parts.identity._direct_parser_review_enabled(_facade, review)


def _supported_catalog_alias_name(
    candidates: list[dict[str, Any]],
    review: Mapping[str, Any],
) -> bool:
    return _parts.identity._supported_catalog_alias_name(_facade, candidates, review)


def _final_green_control(image: np.ndarray) -> dict[str, int] | None:
    return _parts.controls._final_green_control(_facade, image)


def _bright_green_ratio(image: np.ndarray) -> float:
    return _parts.controls._bright_green_ratio(_facade, image)


def _white_ratio(image: np.ndarray) -> float:
    return _parts.controls._white_ratio(_facade, image)


def _contains_forbidden_resource_terms(text: str) -> bool:
    compact = _compact(text)
    return any(term in compact for term in _FORBIDDEN_RESOURCE_TERMS)


def _valid_review(review: Any) -> bool:
    return (
        isinstance(review, Mapping)
        and review.get("current_run_scope_only") is True
        and isinstance(review.get("item_id"), str)
        and isinstance(review.get("observed_name"), str)
        and isinstance(review.get("required_description_token"), str)
        and isinstance(review.get("source_report_sha256"), str)
        and bool(re.fullmatch(r"[0-9a-f]{64}", review["source_report_sha256"]))
    )


def _valid_control(value: Any) -> bool:
    return (
        isinstance(value, Mapping)
        and isinstance(value.get("x"), int)
        and not isinstance(value.get("x"), bool)
        and isinstance(value.get("y"), int)
        and not isinstance(value.get("y"), bool)
    )


def _valid_bbox(value: Any) -> bool:
    return (
        isinstance(value, list)
        and len(value) == 4
        and all(isinstance(item, int) and not isinstance(item, bool) for item in value)
        and value[0] < value[2]
        and value[1] < value[3]
    )


def _compact(text: Any) -> str:
    return _parts.identity._compact(_facade, text)


def _description_token_matches(expected: Any, observed: Any) -> bool:
    return _parts.identity._description_token_matches(_facade, expected, observed)


def _description_token_supported(
    expected: Any, candidates: Any, *, minimum: float = 0.80
) -> bool:
    return _parts.identity._description_token_supported(_facade, expected, candidates, minimum=minimum)


def _rejected_state() -> dict[str, Any]:
    return {
        "accepted": False,
        "page_kind": "unknown",
        "screen_kind": "unknown",
        "dialog_title": None,
        "confirmed_item_ids": [],
        "observed_name": None,
        "description": None,
        "cancel_control": None,
        "final_confirm_control": None,
        "dangerous_resource_flags": [],
        "currency_scope": "unknown",
        "observed_currency": "unknown",
    }


def _rejected_success_state() -> dict[str, Any]:
    return {
        "accepted": False,
        "page_kind": "unknown",
        "screen_kind": "unknown",
        "dialog_title": None,
        "status_text": None,
        "confirmed_item_ids": [],
        "close_control": None,
        "dangerous_resource_flags": [],
        "currency_scope": "unknown",
        "observed_currency": "unknown",
    }


__all__ = [
    "CurrentRunMultiPageSkillDialogVerifier",
    "CurrentRunSkillDialogVerifier",
    "inspect_skill_batch_purchase_confirmation_dialog",
    "inspect_skill_multi_page_purchase_confirmation_dialog",
    "inspect_skill_multi_purchase_success_dialog",
    "inspect_skill_batch_purchase_success_dialog",
    "inspect_skill_purchase_confirmation_dialog",
    "inspect_skill_purchase_success_dialog",
]
