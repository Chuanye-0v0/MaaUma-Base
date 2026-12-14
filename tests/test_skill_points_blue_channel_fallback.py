"""Regression tests for blue-channel skill point OCR fallback on orange digits."""
from __future__ import annotations

import importlib
import sys
from pathlib import Path

import numpy as np


REPO_ROOT = Path(__file__).resolve().parents[1]


def _import_fresh(module_path: str, sys_path_root: Path):
    for name in list(sys.modules):
        if name == "core" or name.startswith("core."):
            sys.modules.pop(name, None)
    root_str = str(sys_path_root)
    if root_str in sys.path:
        sys.path.remove(root_str)
    sys.path.insert(0, root_str)
    return importlib.import_module(module_path)


def test_page_fields_blue_channel_fallback_on_grayscale_tie(monkeypatch):
    page_fields = _import_fresh(
        "core.skill_acquisition_parser_parts.page_fields",
        REPO_ROOT / "pacer" / "backend",
    )
    facade = _import_fresh("core.skill_acquisition_parser", REPO_ROOT / "pacer" / "backend")

    image = np.full((1280, 720, 3), 255, dtype=np.uint8)

    # Case 1: Grayscale 1-1-1 tie (784, 7184, 184), raw=[784], blue=[784, 784, 784] -> 784
    seq = iter([
        ("784", 0.0), ("7184", 0.68), ("184", 0.93),
        ("784", 0.52), ("784", 0.61), ("784", 0.0),
    ])
    monkeypatch.setattr(facade, "_ocr_data", lambda *a, **k: next(seq))
    monkeypatch.setattr(facade, "_read_numeric_tokens", lambda *a, **k: [784])
    assert page_fields.read_current_skill_points(facade, image) == 784

    # Case 2: Fast-path grayscale agreement -> returns immediately without blue-channel OCR
    fast_calls = []

    def fast_ocr(*a, **k):
        fast_calls.append(1)
        return ("1200", 0.96)

    monkeypatch.setattr(facade, "_ocr_data", fast_ocr)
    monkeypatch.setattr(facade, "_read_numeric_tokens", lambda *a, **k: [])
    assert page_fields.read_current_skill_points(facade, image) == 1200
    assert len(fast_calls) == 3

    # Case 3: Conflict counterexample: raw=[784] vs blue=[888, 888, 888] -> None
    conflict = iter([
        ("784", 0.0), ("7184", 0.68), ("184", 0.93),
        ("888", 0.52), ("888", 0.61), ("888", 0.55),
    ])
    monkeypatch.setattr(facade, "_ocr_data", lambda *a, **k: next(conflict))
    monkeypatch.setattr(facade, "_read_numeric_tokens", lambda *a, **k: [784])
    assert page_fields.read_current_skill_points(facade, image) is None

    # Case 4: Noisy/non-skill frame where gray, raw, and blue all disagree or empty -> None
    noisy = iter([("", 0.0), ("12", 0.4), ("34", 0.4), ("56", 0.2), ("78", 0.2), ("", 0.0)])
    monkeypatch.setattr(facade, "_ocr_data", lambda *a, **k: next(noisy))
    monkeypatch.setattr(facade, "_read_numeric_tokens", lambda *a, **k: [])
    assert page_fields.read_current_skill_points(facade, image) is None


def test_fields_blue_channel_fallback_on_grayscale_tie(monkeypatch):
    fields = _import_fresh(
        "core.skill_acquisition_parser_parts.fields",
        REPO_ROOT / "backend",
    )
    parser = _import_fresh("core.skill_acquisition_parser", REPO_ROOT / "backend")

    image = np.full((1280, 720, 3), 255, dtype=np.uint8)

    # Case 1: Grayscale disagreement -> blue-channel 3/3 consensus returns 784
    seq = iter([
        ("784", 0.91), ("7184", 0.92), ("184", 0.93),
        ("784", 0.52), ("784", 0.61), ("784", 0.0),
    ])
    monkeypatch.setattr(parser, "_ocr_data", lambda *a, **k: next(seq))
    monkeypatch.setattr(parser, "_read_numeric_tokens", lambda *a, **k: [784])
    assert fields.read_current_skill_points(parser, image, backend="tesseract") == 784

    # Case 2: Conflict counterexample: raw=[784] vs blue=[888, 888, 888] -> None
    conflict = iter([
        ("784", 0.91), ("7184", 0.92), ("184", 0.93),
        ("888", 0.52), ("888", 0.61), ("888", 0.55),
    ])
    monkeypatch.setattr(parser, "_ocr_data", lambda *a, **k: next(conflict))
    monkeypatch.setattr(parser, "_read_numeric_tokens", lambda *a, **k: [784])
    assert fields.read_current_skill_points(parser, image, backend="tesseract") is None

    # Case 3: Disagreed noisy frame -> None
    noisy = iter([("", 0.0), ("12", 0.91), ("34", 0.92), ("56", 0.2), ("78", 0.2), ("", 0.0)])
    monkeypatch.setattr(parser, "_ocr_data", lambda *a, **k: next(noisy))
    monkeypatch.setattr(parser, "_read_numeric_tokens", lambda *a, **k: [])
    assert fields.read_current_skill_points(parser, image, backend="tesseract") is None


def test_d1_consensus_hook_blue_channel_and_conflict_guard(monkeypatch):
    parser = _import_fresh("core.skill_acquisition_parser", REPO_ROOT / "backend")
    pacer_scripts = str(REPO_ROOT / "pacer" / "backend")
    if pacer_scripts not in sys.path:
        sys.path.insert(0, pacer_scripts)
    consensus_mod = importlib.import_module("scripts.larc_d1_skill_points_consensus")
    consensus_mod.install_skill_points_consensus(parser)

    image = np.full((1280, 720, 3), 255, dtype=np.uint8)

    # Mounted hook: gray tie + raw=[784] + blue=[784, 784, 784] -> 784
    seq = iter([
        ("784", 0.91), ("7184", 0.92), ("184", 0.93),
        ("784", 0.52), ("784", 0.61), ("784", 0.01),
    ])
    monkeypatch.setattr(parser, "_ocr_data", lambda *a, **k: next(seq))
    monkeypatch.setattr(parser, "_read_numeric_tokens", lambda *a, **k: [784])
    assert parser.read_current_skill_points(image, backend="tesseract") == 784

    # Mounted hook: conflict raw=[784] vs blue=[888, 888, 888] -> None
    conflict = iter([
        ("784", 0.91), ("7184", 0.92), ("184", 0.93),
        ("888", 0.52), ("888", 0.61), ("888", 0.55),
    ])
    monkeypatch.setattr(parser, "_ocr_data", lambda *a, **k: next(conflict))
    monkeypatch.setattr(parser, "_read_numeric_tokens", lambda *a, **k: [784])
    assert parser.read_current_skill_points(image, backend="tesseract") is None
