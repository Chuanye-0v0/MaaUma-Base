from __future__ import annotations

import csv
import hashlib
import io
import re
import subprocess
from pathlib import Path

import cv2
import numpy as np

from core.auto_trainer.career_setup_allowlist import (
    CareerSetupAllowlist,
    IdentityEvidence,
)
from core.auto_trainer.career_setup_contracts import CareerSetupPagePacket
from core.auto_trainer.career_setup_friend_support import (
    analyze_friend_support_structure,
)
from core.auto_trainer.career_start_safety import (
    LocalizedOcrToken,
    TesseractTsvTokenReader,
)
from core.auto_trainer.frame_safety import LocalRapidOCRScreenTextReader
from core.auto_trainer.safe_advance import SafeAdvancePlanner
from core.perception import Perception
from core.character_names import character_candidates, match_character_name
from core.name_match import is_confident, match_character
from core.skill_acquisition_parser import _read_name_rapidocr, resolve_tesseract_runtime
from core.auto_trainer._split_hooks import ModuleHooks as _ModuleHooks
from core.auto_trainer.career_setup_perception_parts import (
    controls as _controls,
    identity as _identity,
    inheritance as _inheritance,
    progression as _progression,
    support as _support,
    trainee as _trainee,
)

# Keep dependency lookups bound to this facade, including isolated backend imports.
_hooks = _ModuleHooks(globals())


TRAINEE_SEARCH_BBOX = (15, 630, 705, 1030)
TRAINEE_NAME_BBOX = (35, 410, 170, 447)
TRAINEE_MATCH_THRESHOLD = 0.94
TRAINEE_MATCH_MARGIN = 0.10
PARENT_MATCH_THRESHOLD = 0.94
SUPPORT_MATCH_THRESHOLD = 0.94

_FORBIDDEN_START_TERMS = (
    "胡萝卜",
    "萝卜",
    "恢复TP",
    "恢复体力",
    "购买",
    "购入",
    "付费",
    "有偿",
    "充值",
    "支付",
    "商店",
    "商城",
)

_AUTO_SELECT_CONFIRM_TERMS = (
    "自动选择确认",
    "是否重置当前选择",
    "统一选择继承优俊少女",
    "包含借用",
    "借用会消耗金币",
)


def _decode_and_normalize(png_bytes: bytes) -> np.ndarray | None:
    return _identity._decode_and_normalize(_hooks, png_bytes)


def _load_identity_template(evidence: IdentityEvidence) -> np.ndarray:
    return _identity._load_identity_template(_hooks, evidence)


def _nms_two_scores(
    response: np.ndarray,
    template_size: tuple[int, int],
) -> tuple[float, tuple[int, int], float]:
    return _identity._nms_two_scores(_hooks, response, template_size)


def _trainee_green_selection_marker(
    frame: np.ndarray,
    *,
    x: int,
    y: int,
    width: int,
    height: int,
) -> tuple[bool, tuple[float, float, float, float]]:
    return _identity._trainee_green_selection_marker(_hooks, frame, x=x, y=y, width=width, height=height)


def _normalize_name(raw_text: str) -> str | None:
    return _identity._normalize_name(_hooks, raw_text)


def _read_trainee_name(frame: np.ndarray) -> tuple[str | None, str, str]:
    return _identity._read_trainee_name(_hooks, frame)


class CareerSetupPerceptor:
    def __init__(
        self,
        allowlist: CareerSetupAllowlist,
        token_reader: object | None = None,
        screen_text_reader: object | None = None,
    ) -> None:
        self.allowlist = allowlist
        self._token_reader = token_reader or TesseractTsvTokenReader().read
        self._screen_text_reader = (
            screen_text_reader or LocalRapidOCRScreenTextReader().read_regions
        )
        self._trainee_template = _load_identity_template(allowlist.trainee)
        self._parent_templates = tuple(
            _load_identity_template(parent) for parent in allowlist.inheritance_parents
        )
        self._support_templates = tuple(
            _load_identity_template(card) for card in allowlist.support_cards
        )

    def _read_tokens(self, png_bytes: bytes) -> tuple[LocalizedOcrToken, ...]:
        return _controls._read_tokens(self, png_bytes)

    def _read_screen_tokens(
        self,
        frame: np.ndarray,
    ) -> tuple[tuple[str, tuple[int, int, int, int]], ...]:
        return _controls._read_screen_tokens(self, frame)

    def _modal_confirm_button(
        self,
        frame: np.ndarray,
        perception: dict[str, object],
        *,
        required_terms: tuple[str, ...],
    ) -> tuple[int, int, int, int] | None:
        return _controls._modal_confirm_button(
            _hooks, self, frame, perception, required_terms=required_terms,
        )

    def _auto_select_confirm_button(
        self,
        frame: np.ndarray,
        perception: dict[str, object],
    ) -> tuple[int, int, int, int] | None:
        return _controls._auto_select_confirm_button(_hooks, self, frame, perception)

    def _support_auto_formation_confirm_button(
        self,
        frame: np.ndarray,
        perception: dict[str, object],
    ) -> tuple[int, int, int, int] | None:
        return _controls._support_auto_formation_confirm_button(self, frame, perception)

    def _auto_selected_inheritance_page(
        self,
        frame: np.ndarray,
        continue_button: tuple[int, int],
    ) -> bool:
        return _inheritance._auto_selected_inheritance_page(_hooks, self, frame, continue_button)

    def _filled_inheritance_auto_select_button(
        self,
        frame: np.ndarray,
        continue_button: tuple[int, int],
    ) -> tuple[int, int, int, int] | None:
        return _inheritance._filled_inheritance_auto_select_button(_hooks, self, frame, continue_button)

    def _support_auto_formation_button(
        self,
        frame: np.ndarray,
        *,
        page_match: bool,
        empty_friend: tuple[int, int] | None,
    ) -> tuple[int, int, int, int] | None:
        return _support._support_auto_formation_button(
            _hooks, self, frame, page_match=page_match, empty_friend=empty_friend,
        )

    def _auto_formed_support_deck(
        self,
        frame: np.ndarray,
        *,
        page_match: bool,
        empty_friend: tuple[int, int] | None,
    ) -> bool:
        return _support._auto_formed_support_deck(
            _hooks, self, frame, page_match=page_match, empty_friend=empty_friend,
        )

    @staticmethod
    def _training_points_equation(
        tokens: tuple[tuple[str, tuple[int, int, int, int]], ...],
    ) -> bool:
        return _progression._training_points_equation(_hooks, tokens)

    @staticmethod
    def _invalid_packet(png_bytes: bytes, family: str) -> CareerSetupPagePacket:
        return _progression._invalid_packet(_hooks, png_bytes, family)

    def analyze_trainee(self, png_bytes: bytes) -> CareerSetupPagePacket:
        return _trainee.analyze_trainee(_hooks, self, png_bytes)

    def analyze_inheritance(
        self,
        png_bytes: bytes,
        *,
        allow_auto_selected: bool = False,
        allow_filled_auto_select: bool = False,
    ) -> CareerSetupPagePacket:
        return _inheritance.analyze_inheritance(
            _hooks, self, png_bytes, allow_auto_selected=allow_auto_selected,
            allow_filled_auto_select=allow_filled_auto_select,
        )

    def analyze_support(
        self,
        png_bytes: bytes,
        *,
        allow_auto_formed: bool = False,
    ) -> CareerSetupPagePacket:
        return _support.analyze_support(_hooks, self, png_bytes, allow_auto_formed=allow_auto_formed)

    def analyze_start_confirm(self, png_bytes: bytes) -> CareerSetupPagePacket:
        return _progression.analyze_start_confirm(_hooks, self, png_bytes)

    def analyze_friend_support(self, png_bytes: bytes) -> CareerSetupPagePacket:
        return _support.analyze_friend_support(_hooks, self, png_bytes)

    def analyze_shorten_settings(self, png_bytes: bytes) -> CareerSetupPagePacket:
        return _progression.analyze_shorten_settings(_hooks, self, png_bytes)

    def analyze_career_opening(self, png_bytes: bytes) -> CareerSetupPagePacket:
        return _progression.analyze_career_opening(_hooks, self, png_bytes)

    def analyze_expected(self, png_bytes: bytes, status: str) -> CareerSetupPagePacket:
        return _progression.analyze_expected(self, png_bytes, status)


__all__ = ["CareerSetupPerceptor"]
