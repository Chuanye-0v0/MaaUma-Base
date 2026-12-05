"""Offline level-label regressions for the six-card formation screen."""
from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture
def deck():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from core.auto_trainer import larc_deck_inspect
        yield larc_deck_inspect


@pytest.fixture
def ocr_deck(deck):
    from core.skill_acquisition_parser import SkillAcquisitionOcrRuntimeError, resolve_tesseract_runtime

    try:
        resolve_tesseract_runtime()
    except SkillAcquisitionOcrRuntimeError as exc:
        pytest.skip(f"English Tesseract runtime unavailable: {exc}")
    return deck


def formation(levels, *, size=(720, 1280), borrowed_x=85, borrowed_dy=0, last_ink=70):
    # Draw at 4x, then sample at the native capture resolution. Coordinates
    # describe the fixture independently of the reader's search windows.
    scale = 4
    band_top = 732
    band = np.full((48 * scale, 720 * scale, 3), 245, np.uint8)
    frame = np.full((1280, 720, 3), 245, np.uint8)

    def label(text, x, baseline, ink):
        cv2.putText(band, text, (x * scale, baseline * scale),
                    cv2.FONT_HERSHEY_SIMPLEX, .43 * scale, (ink,) * 3,
                    5, cv2.LINE_AA)

    for slot, (x, level) in enumerate(zip((35, 144, 253, 362, 470, 579), levels)):
        borrowed = slot == 5
        baseline = (752 + borrowed_dy if borrowed else 770) - band_top
        start = borrowed_x if borrowed else 77
        label("Lv", x + start - 16, baseline, 70)
        for index, digit in enumerate(str(level) if level is not None else ""):
            ink = last_ink if borrowed and index == 1 else 70
            label(digit, x + start + index * 9, baseline, ink)
        # The plaque edge is close to the last digit.
        edge = (x + (106 if borrowed else 97)) * scale
        cv2.line(band, (edge, (baseline - 13) * scale),
                 (edge, (baseline + 4) * scale), (120,) * 3, scale)

        # Speed icon, SSR badge and four lit limit-break markers.
        frame[650:673, x + 76:x + 99] = (230, 110, 55)
        frame[657:666, x + 83:x + 92] = 245
        frame[647:665, x + 2:x + 32] = (240, 80, 220)
        cy = baseline - 4
        for dx in ((14, 25, 36, 47) if borrowed else (12, 21, 30, 39)):
            cv2.circle(band, ((x + dx) * scale, cy * scale), 4 * scale, (235, 200, 65), -1)

    width, height = size
    image = cv2.resize(frame, size, interpolation=cv2.INTER_NEAREST)
    top, bottom = round(band_top * height / 1280), round(780 * height / 1280)
    image[top:bottom] = cv2.resize(band, (width, bottom - top), interpolation=cv2.INTER_AREA)
    return image


@pytest.mark.parametrize("borrowed_level,borrowed_x,last_ink,size", [
    (50, 85, 70, (720, 1280)),   # trailing zero extends beyond the old right edge
    (50, 77, 185, (942, 1674)),  # trailing zero entirely above the old threshold
    (35, 84, 70, (942, 1674)),
    (40, 84, 185, (720, 1280)),
    (45, 83, 70, (720, 1280)),
    (5, 85, 70, (720, 1280)),
    (None, 85, 70, (720, 1280)),
])
def test_native_strip_reads_all_six_slots(ocr_deck, borrowed_level, borrowed_x, last_ink, size):
    levels = [40, 35, 50, 45, 35, borrowed_level]
    image = formation(levels, size=size, borrowed_x=borrowed_x, last_ink=last_ink)
    result = ocr_deck.parse_formation_info(image, catalog_path=Path(__file__).with_name("absent-catalog.json"))
    assert result["levels"] == levels
    assert result["slots"][5]["borrowed"]
    assert result["slots"][5]["limit_breaks"] == 4


@pytest.mark.parametrize("level,size,start,dy", [
    (35, (942, 1674), 82, 2),
    (1, (1080, 1920), 78, 0),
])
def test_only_borrowed_level_pending(ocr_deck, level, size, start, dy):
    image = formation([40, 35, 50, 45, 35, level], size=size,
                      borrowed_x=start, borrowed_dy=dy, last_ink=175)
    assert ocr_deck._read_levels_tesseract(image, [5]) == {5: level}


@pytest.mark.parametrize("borrowed_x,last_ink", [(85, 70), (77, 185)])
def test_borrowed_digit_mask_keeps_the_closed_zero(deck, borrowed_x, last_ink):
    image = formation([40, 35, 50, 45, 35, 50], borrowed_x=borrowed_x, last_ink=last_ink)
    mask = deck._level_digit_mask(image, deck.BORROWED_SLOT)
    # Two glyphs, with the enclosed counter of the zero on the right.
    assert cv2.connectedComponents(mask)[0] - 1 == 2
    contours, hierarchy = cv2.findContours(mask, cv2.RETR_CCOMP, cv2.CHAIN_APPROX_SIMPLE)
    holes = [c for c, entry in zip(contours, hierarchy[0]) if entry[3] >= 0]
    assert len(holes) == 1
    assert cv2.boundingRect(holes[0])[0] > mask.shape[1] // 2


def test_custom_line_reader_receives_full_borrowed_label(deck):
    image = formation([40, 35, 50, 45, 35, 50])
    crops = []

    def line_reader(crop):
        crops.append(crop)
        return "", 0

    deck._read_levels([], frame=image, slots=[{"slot": 5, "type": "speed"}], line_reader=line_reader)
    (crop,) = crops
    label = image[740:755, 647:683]  # Lv and both digits at their fixture coordinates
    assert cv2.matchTemplate(crop, label, cv2.TM_SQDIFF_NORMED).min() < 1e-6


def test_partial_ocr_word_does_not_become_a_level(deck, monkeypatch):
    from core import skill_acquisition_parser

    runtime = SimpleNamespace(executable="tesseract", tessdata_dir="tessdata")
    monkeypatch.setattr(skill_acquisition_parser, "resolve_tesseract_runtime", lambda: runtime)
    word = b"header\n5\t1\t1\t1\t1\t1\t10\t10\t30\t40\t95\t5\n"
    monkeypatch.setattr(deck.subprocess, "run", lambda *a, **kw: SimpleNamespace(returncode=0, stdout=word))
    for level, expected in [(50, {}), (5, {5: 5})]:
        image = formation([40, 35, 50, 45, 35, level])
        assert deck._read_levels_tesseract(image, [5]) == expected


@pytest.mark.parametrize("line_reader,reason,roi", [
    (None, "no_digit_components", [544, 755, 570, 777]),
    (lambda crop: ("50", .74), "low_confidence", [508, 755, 570, 777]),
])
def test_slot_four_level_miss_persists_diagnostic(deck, tmp_path, line_reader, reason, roi):
    levels = [40, 35, 50, 45, None, 50]
    image = formation(levels)
    tokens = [
        {"text": f"等级{level}", "bbox": [x + 40, 745, x + 96, 755]}
        for x, level in zip((35, 144, 253, 362, 470, 579), levels) if level is not None
    ]
    parsed = deck.parse_formation_info(image, tokens=tokens, line_reader=line_reader,
                                       catalog_path=tmp_path / "absent-catalog.json")
    assert parsed["levels"] == levels
    assert parsed["limit_breaks"][4:] == [4, 4]
    assert parsed["level_diagnostics"] == [
        {"slot": 4, "reader": "tesseract" if line_reader is None else "line_reader",
         "reason": reason, "roi_720x1280": roi}
    ]
    saved = deck.record_inspection(tmp_path, "test-deck", parsed, turn_index=3, source_sha256="a" * 64)
    assert saved["deck_inspect"]["level_diagnostics"] == parsed["level_diagnostics"]
