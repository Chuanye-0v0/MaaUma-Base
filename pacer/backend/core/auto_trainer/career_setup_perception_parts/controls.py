"""Read localized setup text and recognize confirmation controls."""
from __future__ import annotations

from typing import TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..career_setup_perception import LocalizedOcrToken


def _read_tokens(self, png_bytes: bytes) -> tuple[LocalizedOcrToken, ...]:
    reader = self._token_reader
    values = reader(png_bytes) if callable(reader) else reader.read(png_bytes)
    return tuple(values)


def _read_screen_tokens(
    self,
    frame: np.ndarray,
) -> tuple[tuple[str, tuple[int, int, int, int]], ...]:
    reader = self._screen_text_reader
    try:
        regions = reader(frame) if callable(reader) else reader.read_regions(frame)
    except Exception:
        return ()
    tokens: list[tuple[str, tuple[int, int, int, int]]] = []
    for item in regions or ():
        try:
            box = item[0]
            text = str(item[1]).strip()
            confidence = float(item[2])
            xs = [float(point[0]) for point in box]
            ys = [float(point[1]) for point in box]
        except (IndexError, TypeError, ValueError):
            continue
        if not text or confidence < 0.9:
            continue
        tokens.append(
            (
                text,
                (
                    int(min(xs)),
                    int(min(ys)),
                    int(max(xs)) + 1,
                    int(max(ys)) + 1,
                ),
            )
        )
    return tuple(tokens)


def _modal_confirm_button(
    hooks,
    self,
    frame: np.ndarray,
    perception: dict[str, object],
    *,
    required_terms: tuple[str, ...],
) -> tuple[int, int, int, int] | None:
    buttons = perception.get("buttons", ())
    modal_buttons = [
        button
        for button in buttons
        if button.get("kind") == "primary_green"
        and button.get("score", 0.0) >= 0.8
        and 330 <= button["bbox"][0] <= 430
        and 740 <= button["bbox"][1] <= 880
        and 220 <= button["bbox"][2] <= 330
        and 50 <= button["bbox"][3] <= 110
    ]
    if len(modal_buttons) != 1:
        return None
    tokens = self._read_screen_tokens(frame)
    visible_text = hooks.re.sub(r"\s+", "", "".join(text for text, _bbox in tokens))
    if not all(term in visible_text for term in required_terms):
        return None
    cancel = next((bbox for text, bbox in tokens if text == "取消"), None)
    confirm = next((bbox for text, bbox in tokens if text == "确定"), None)
    if cancel is None or confirm is None:
        return None
    cancel_center = ((cancel[0] + cancel[2]) // 2, (cancel[1] + cancel[3]) // 2)
    confirm_center = ((confirm[0] + confirm[2]) // 2, (confirm[1] + confirm[3]) // 2)
    if not (cancel_center[0] < 360 < confirm_center[0]):
        return None
    button = modal_buttons[0]
    x, y, width, height = button["bbox"]
    if not (
        x <= confirm_center[0] < x + width
        and y <= confirm_center[1] < y + height
        and y <= cancel_center[1] < y + height
    ):
        return None
    return (x, y, x + width, y + height)


def _auto_select_confirm_button(
    hooks,
    self,
    frame: np.ndarray,
    perception: dict[str, object],
) -> tuple[int, int, int, int] | None:
    return self._modal_confirm_button(
        frame,
        perception,
        required_terms=hooks._AUTO_SELECT_CONFIRM_TERMS,
    )


def _support_auto_formation_confirm_button(
    self,
    frame: np.ndarray,
    perception: dict[str, object],
) -> tuple[int, int, int, int] | None:
    return self._modal_confirm_button(
        frame,
        perception,
        required_terms=(
            "自动编成确认",
            "是否重置当前卡组",
            "统一编成协助卡",
            "当前编成卡组会被覆盖",
        ),
    )
