"""Fail-closed recognition of explicit trainee conditions from the details page."""

from __future__ import annotations

import hashlib
import json
import math
import re
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Sequence

import cv2
import numpy as np

from core.adb import resolve_screen_size
from core.coordinates import CoordinateConfig, CoordinateScaler
from core.main_menu_state import HIGH_CONFIDENCE, analyze_main_menu_state
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.condition_probe_parts import (
    button_anchors as _button_anchors,
    details as _details,
    execution as _execution,
    manifests as _manifests,
    templates as _templates,
    validation as _validation,
)

# Keep dependency lookups bound to this facade, including isolated backend imports.
_hooks = _ModuleHooks(globals())


CANONICAL_SIZE = (720, 1280)
SUPPORTED_SIZES = {CANONICAL_SIZE, (1440, 2560)}
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
PAGE_MATCH_THRESHOLD = 0.985
CONDITION_MATCH_THRESHOLD = 0.985

# Some game builds render the "no conditions" ability-details page without the
# older "暂无内容" placeholder.  When the page is verified, no registered
# condition matches, and the second condition row plus the old placeholder ROI
# are both completely blank, conclude no_conditions instead of abstaining.
BLANK_EMPTY_STATE_THRESHOLD = 0.995
BLANK_CONDITIONS_SECOND_ROW_ROI = (32, 813, 686, 918)
_BLANK_REGION_STD_LIMIT = 2.0
_BLANK_REGION_EDGE_LIMIT = 0.001
RETURN_VERIFY_MAX_ATTEMPTS = 3
RETURN_VERIFY_RETRY_SECONDS = 0.8
TEMPLATE_ROOT = (
    Path(__file__).resolve().parents[2]
    / "tests"
    / "fixtures"
    / "auto_trainer"
    / "condition_probe"
)
CONDITION_TEMPLATE_ROOT = (
    Path(__file__).resolve().parents[2]
    / "assets"
    / "main_menu_state_templates"
    / "condition_details"
)
ABILITY_DETAILS_SOURCE_SHA256 = "e63f222a025c24e8e92b670dbdfe81311b92a8692d9037fed9326401e72b5bb8"
ABILITY_BUTTON_TEMPLATE_ROOT = (
    Path(__file__).resolve().parents[2] / "assets" / "main_menu_state_templates"
)
ABILITY_BUTTON_BANK_MANIFEST = (
    ABILITY_BUTTON_TEMPLATE_ROOT / "condition_probe_ability_button_bank.json"
)
EMPTY_STATE_MANIFEST = (
    ABILITY_BUTTON_TEMPLATE_ROOT / "condition_probe_empty_state_manifest.json"
)
HINT_CARD_MANIFEST = (
    ABILITY_BUTTON_TEMPLATE_ROOT / "condition_probe_skill_hint_card_manifest.json"
)
CONDITION_PROBE_CONFIRM_TOKEN = "UG_PARENT_CONDITION_PROBE_SANDBOX"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True)
class ConditionTemplate:
    condition_id: str
    display_name: str
    effects: dict[str, bool]
    template_path: Path
    source_sha256: str
    roi: tuple[int, int, int, int]
    provenance: str


@dataclass(frozen=True)
class AbilityButtonTemplate:
    template_id: str
    template_path: Path
    template_sha256: str
    source_sha256: str
    provenance: str


@dataclass(frozen=True)
class EmptyStateTemplate:
    value: str
    template_path: Path
    template_sha256: str
    source_sha256: str
    roi: tuple[int, int, int, int]
    provenance: str


@dataclass(frozen=True)
class AbilityButtonBank:
    roi: tuple[int, int, int, int]
    threshold: float
    templates: tuple[AbilityButtonTemplate, ...]


CHUBBY_TENDENCY = ConditionTemplate(
    condition_id="chubby_tendency",
    display_name="长胖倾向",
    effects={"speed_training_gain_blocked": True},
    template_path=CONDITION_TEMPLATE_ROOT / "chubby_tendency.png",
    source_sha256=ABILITY_DETAILS_SOURCE_SHA256,
    roi=(32, 690, 686, 795),
    provenance=(
        "runs/ug_parent_live/u1_condition_probe_turn016_20260711/"
        "ability_details.png"
    ),
)
INSOMNIA_TENDENCY = ConditionTemplate(
    condition_id="insomnia_tendency",
    display_name="熬夜倾向",
    effects={"random_vitality_loss_after_training": True},
    template_path=CONDITION_TEMPLATE_ROOT / "insomnia_tendency.png",
    source_sha256="3505155de9e69c2378d8c1c2dc7a0407a584c2ae53a85be2ec7576910c50f3a1",
    roi=(32, 690, 686, 795),
    provenance=(
        "runs/gm_third_acceptance_20260916/supervisor_retry/"
        "gm_third_acceptance_20260916_turn_025/condition_probe/ability_details.png"
    ),
)
ANCESTRAL_GUIDANCE_PASSION_ZONE = ConditionTemplate(
    condition_id="ancestral_guidance_passion_zone",
    display_name="热情领域：引领众人的始祖",
    effects={
        "group_card_friendship_training_enabled": True,
        "prevents_insomnia_and_slacker": True,
    },
    template_path=CONDITION_TEMPLATE_ROOT / "ancestral_guidance_passion_zone.png",
    source_sha256="459d26662f2359b8af958fce5df9885684efd87cf42a3466ad87bf56fb4e0b9c",
    roi=(32, 690, 686, 795),
    provenance=(
        "runs/ug_parent_live/u1_classic_turn025_20260712_turn_025/"
        "condition_probe/ability_details.png"
    ),
)
ANCESTRAL_GUIDANCE_PASSION_ZONE_SECOND_ROW = ConditionTemplate(
    condition_id="ancestral_guidance_passion_zone",
    display_name="热情领域：引领众人的始祖",
    effects={
        "group_card_friendship_training_enabled": True,
        "prevents_insomnia_and_slacker": True,
    },
    template_path=(
        CONDITION_TEMPLATE_ROOT / "ancestral_guidance_passion_zone_row2.png"
    ),
    source_sha256="1de0194e0dd6727f65ea4ba3fcd88927c5b189f2d164489971d8c4f11082501b",
    roi=(32, 813, 686, 918),
    provenance=(
        "runs/mission_20260808/supervised/pilot_batch56/"
        "mission_pilot_batch56_turn_061/condition_probe/ability_details.png"
    ),
)
CHARM_CIRCLE = ConditionTemplate(
    condition_id="charm_circle",
    display_name="惹人喜爱○",
    effects={"support_bond_gain_increased": True},
    template_path=CONDITION_TEMPLATE_ROOT / "charm_circle.png",
    source_sha256="4d9fd2ca16dc01f068903f95fffc39312bb4b517cc5d076b94dffb6767545df9",
    roi=(32, 690, 686, 795),
    provenance=(
        "runs/ug_parent_live/u1_script_only_truth_run_20260727/supervised_retry7/"
        "u1_script_only_truth_run_20260727_turn_011/race_condition_gate/"
        "condition_probe/ability_details.png"
    ),
)
MIGRAINE_AND_CHARM_SOURCE = (
    CONDITION_TEMPLATE_ROOT / "migraine_and_charm_circle.png"
)
MIGRAINE_AND_CHARM_SOURCE_SHA256 = (
    "dd51912a6d957203d2aa7b319aefa88c8db32717d835f25f083d29d7d149af7e"
)
MIGRAINE = ConditionTemplate(
    condition_id="migraine",
    display_name="偏头痛",
    effects={"mood_gain_blocked": True},
    template_path=MIGRAINE_AND_CHARM_SOURCE,
    source_sha256=MIGRAINE_AND_CHARM_SOURCE_SHA256,
    roi=(32, 690, 686, 795),
    provenance=(
        "runs/ug_parent_live/u1_script_only_truth_run_20260727/"
        "supervised_batch53_55_retry/u1_script_only_truth_run_20260727_turn_053/"
        "condition_probe/ability_details.png"
    ),
)
CHARM_CIRCLE_SECOND_ROW = ConditionTemplate(
    condition_id="charm_circle",
    display_name="惹人喜爱○",
    effects={"support_bond_gain_increased": True},
    template_path=MIGRAINE_AND_CHARM_SOURCE,
    source_sha256=MIGRAINE_AND_CHARM_SOURCE_SHA256,
    roi=(32, 813, 686, 918),
    provenance=(
        "runs/ug_parent_live/u1_script_only_truth_run_20260727/"
        "supervised_batch53_55_retry/u1_script_only_truth_run_20260727_turn_053/"
        "condition_probe/ability_details.png"
    ),
)
DEFAULT_CONDITION_REGISTRY: tuple[ConditionTemplate, ...] = (
    CHUBBY_TENDENCY,
    INSOMNIA_TENDENCY,
    ANCESTRAL_GUIDANCE_PASSION_ZONE,
    ANCESTRAL_GUIDANCE_PASSION_ZONE_SECOND_ROW,
    CHARM_CIRCLE,
    MIGRAINE,
    CHARM_CIRCLE_SECOND_ROW,
)


def _load_json_manifest(path: Path) -> dict[str, Any] | None:
    return _manifests._load_json_manifest(_hooks, path)


def _manifest_sha256(value: Any) -> str | None:
    return _manifests._manifest_sha256(_hooks, value)


def _manifest_roi(value: Any) -> tuple[int, int, int, int] | None:
    return _manifests._manifest_roi(value)


def _manifest_threshold(value: Any) -> float | None:
    return _manifests._manifest_threshold(_hooks, value)


def _manifest_asset_path(value: Any) -> Path | None:
    return _manifests._manifest_asset_path(_hooks, value)


def _load_ability_button_bank() -> AbilityButtonBank | None:
    return _manifests._load_ability_button_bank(_hooks)


def _load_empty_state_template() -> tuple[EmptyStateTemplate, float] | None:
    return _manifests._load_empty_state_template(_hooks)


# Compatibility exports are derived from the manifests; recognition reloads them per call.
_INITIAL_ABILITY_BUTTON_BANK = _load_ability_button_bank()
_INITIAL_EMPTY_STATE = _load_empty_state_template()
ABILITY_BUTTON_TEMPLATE_BANK = (
    _INITIAL_ABILITY_BUTTON_BANK.templates if _INITIAL_ABILITY_BUTTON_BANK is not None else ()
)
ABILITY_BUTTON_ROI = (
    _INITIAL_ABILITY_BUTTON_BANK.roi if _INITIAL_ABILITY_BUTTON_BANK is not None else (0, 0, 0, 0)
)
ABILITY_BUTTON_MATCH_THRESHOLD = (
    _INITIAL_ABILITY_BUTTON_BANK.threshold if _INITIAL_ABILITY_BUTTON_BANK is not None else 1.0
)
ABILITY_BUTTON_INK_MATCH_THRESHOLD = 0.99
EMPTY_STATE_NO_CONDITIONS = (
    _INITIAL_EMPTY_STATE[0]
    if _INITIAL_EMPTY_STATE is not None
    else EmptyStateTemplate("", Path(), "", "", (0, 0, 0, 0), "")
)
EMPTY_STATE_MATCH_THRESHOLD = _INITIAL_EMPTY_STATE[1] if _INITIAL_EMPTY_STATE is not None else 1.0


def analyze_condition_details(
    png_bytes: bytes,
    *,
    registry: Sequence[ConditionTemplate] | None = None,
) -> dict[str, Any]:
    """Recognize only registered conditions on a verified details/status page."""
    return _details.analyze_condition_details(_hooks, png_bytes, registry=registry)


def analyze_condition_details_file(
    image_path: str | Path,
    *,
    registry: Sequence[ConditionTemplate] | None = None,
) -> dict[str, Any]:
    """Load an offline PNG and return the fail-closed condition report."""
    return _details.analyze_condition_details_file(_hooks, image_path, registry=registry)


def analyze_ability_details_button_anchor(png_bytes: bytes) -> dict[str, Any]:
    """Verify the explicit ability-details button on an otherwise verified main menu."""
    return _button_anchors.analyze_ability_details_button_anchor(_hooks, png_bytes)


def analyze_race_day_ability_details_button_anchor(
    png_bytes: bytes,
    *,
    require_primary_action: bool = True,
) -> dict[str, Any]:
    """Verify the shifted ability-details control on a mandatory race-day frame."""
    return _button_anchors.analyze_race_day_ability_details_button_anchor(
        _hooks, png_bytes, require_primary_action=require_primary_action,
    )


def _new_result(source_sha256: str | None) -> dict[str, Any]:
    return _details._new_result(_hooks, source_sha256)


def _abstained_field(evidence: dict[str, Any] | None = None) -> dict[str, Any]:
    return _details._abstained_field(evidence)


def _field(value: str, confidence: float, evidence: dict[str, Any]) -> dict[str, Any]:
    return _details._field(value, confidence, evidence)


def _decode_png(png_bytes: bytes) -> np.ndarray | None:
    return _templates._decode_png(_hooks, png_bytes)


def _to_canonical(image: np.ndarray, width: int, height: int) -> np.ndarray:
    return _templates._to_canonical(_hooks, image, width, height)


def _load_verified_template(path: Path, source_sha256: str) -> np.ndarray | None:
    return _templates._load_verified_template(_hooks, path, source_sha256)


def _load_verified_ability_button_template(
    definition: AbilityButtonTemplate,
    roi: tuple[int, int, int, int],
) -> np.ndarray | None:
    return _templates._load_verified_ability_button_template(_hooks, definition, roi)


def _load_verified_roi_template(
    path: Path,
    template_sha256: str,
    roi: tuple[int, int, int, int],
) -> np.ndarray | None:
    return _templates._load_verified_roi_template(_hooks, path, template_sha256, roi)


def _analyze_details_page(image: np.ndarray, template: np.ndarray) -> dict[str, Any]:
    return _details._analyze_details_page(_hooks, image, template)


def _match_empty_state(image: np.ndarray) -> dict[str, Any]:
    return _details._match_empty_state(_hooks, image)


def _load_hint_card_template() -> tuple[np.ndarray, tuple[int, int, int, int], float] | None:
    """Load the verified skill-hint card template used by the blank fallback."""
    return _templates._load_hint_card_template(_hooks)


def _blank_region_verified(image: np.ndarray, roi: tuple[int, int, int, int]) -> bool:
    """Return whether an ROI is uniformly near-white with no visible edges."""
    return _details._blank_region_verified(_hooks, image, roi)


def _match_registered_conditions(
    image: np.ndarray,
    template: np.ndarray,
    registry: Sequence[ConditionTemplate],
    source_sha256: str,
) -> list[dict[str, Any]]:
    return _details._match_registered_conditions(_hooks, image, template, registry, source_sha256)


def _roi_score(image: np.ndarray, template: np.ndarray, roi: tuple[int, int, int, int]) -> float:
    return _templates._roi_score(_hooks, image, template, roi)


def _roi_template_score(
    image: np.ndarray,
    reference: np.ndarray,
    roi: tuple[int, int, int, int],
) -> float:
    return _templates._roi_template_score(_hooks, image, reference, roi)


def _ability_button_ink_mask(crop: np.ndarray) -> np.ndarray:
    """Keep the stable brown label/outline ink, excluding character/background colours."""
    return _button_anchors._ability_button_ink_mask(_hooks, crop)


def _binary_dice(left: np.ndarray, right: np.ndarray) -> float:
    return _button_anchors._binary_dice(_hooks, left, right)


def _ability_button_circle(crop: np.ndarray) -> dict[str, Any]:
    return _button_anchors._ability_button_circle(_hooks, crop)


def _ability_button_structure_evidence(
    image: np.ndarray,
    roi: tuple[int, int, int, int],
    references: Sequence[tuple[AbilityButtonTemplate, np.ndarray]],
) -> dict[str, Any]:
    return _button_anchors._ability_button_structure_evidence(_hooks, image, roi, references)


class ConditionProbeExecutor:
    """Perform the two-tap details probe only through explicit fail-closed gates."""

    def __init__(
        self,
        *,
        adb_factory: Callable[[], Any] | None = None,
        main_menu_analyzer: Callable[[bytes], dict[str, Any]] = analyze_main_menu_state,
        condition_analyzer: Callable[[str | Path], dict[str, Any]] = analyze_condition_details_file,
    ) -> None:
        self.adb_factory = adb_factory or self._default_adb_factory
        self.main_menu_analyzer = main_menu_analyzer
        self.condition_analyzer = condition_analyzer
        self.coordinates = CoordinateConfig()

    def run_once(
        self,
        *,
        execute: bool,
        confirm_token: str | None,
        screenshot_dir: str | Path | None = None,
        settle_seconds: float = 0.3,
    ) -> dict[str, Any]:
        return _execution.run_once(
            _hooks, self, execute=execute, confirm_token=confirm_token, screenshot_dir=screenshot_dir,
            settle_seconds=settle_seconds,
        )

    @staticmethod
    def _capture(adb: Any, path: Path) -> dict[str, Any]:
        return _execution._capture(adb, path)

    @staticmethod
    def _read_capture(path: Path) -> bytes | None:
        return _execution._read_capture(path)

    def _recover_close(
        self, adb: Any, screen_size: tuple[int, int], settle_seconds: float
    ) -> dict[str, Any]:
        return _execution._recover_close(_hooks, self, adb, screen_size, settle_seconds)

    def _stop_after_open(
        self,
        reason: str,
        *,
        adb: Any,
        screen_size: tuple[int, int],
        settle_seconds: float,
        **extra: Any,
    ) -> dict[str, Any]:
        return _execution._stop_after_open(
            self, reason, adb=adb, screen_size=screen_size, settle_seconds=settle_seconds, **extra,
        )

    @staticmethod
    def _validate_condition_report(
        report: Any, details_sha256: str
    ) -> tuple[dict[str, Any], float]:
        return _validation._validate_condition_report(_hooks, report, details_sha256)

    @staticmethod
    def _validate_page_evidence(evidence: Any) -> None:
        return _validation._validate_page_evidence(_hooks, evidence)

    @staticmethod
    def _validate_condition_entry(condition: Any, source_sha256: str) -> None:
        return _validation._validate_condition_entry(_hooks, condition, source_sha256)

    @staticmethod
    def _validate_empty_state(empty_state: Any, page_confidence: float) -> None:
        return _validation._validate_empty_state(_hooks, empty_state, page_confidence)

    @staticmethod
    def _validate_nonempty_conditions_empty_state(empty_state: Any) -> None:
        return _validation._validate_nonempty_conditions_empty_state(_hooks, empty_state)

    @staticmethod
    def _validate_abstained_empty_state(empty_state: Any) -> None:
        return _validation._validate_abstained_empty_state(_hooks, empty_state)

    @staticmethod
    def _finite_number(value: Any, name: str) -> float:
        return _validation._finite_number(_hooks, value, name)

    @staticmethod
    def _is_high_confidence_main_menu(observation: dict[str, Any]) -> bool:
        return _execution._is_high_confidence_main_menu(_hooks, observation)

    def _scaled_tap(
        self, section: str, name: str, screen_size: tuple[int, int]
    ) -> dict[str, Any]:
        return _execution._scaled_tap(_hooks, self, section, name, screen_size)

    @staticmethod
    def _stop(reason: str, **extra: Any) -> dict[str, Any]:
        return _execution._stop(reason, **extra)

    @staticmethod
    def _default_adb_factory() -> Any:
        return _execution._default_adb_factory()
