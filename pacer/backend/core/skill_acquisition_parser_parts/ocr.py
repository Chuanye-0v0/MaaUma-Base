"""Resolve OCR backends and read text and numbers from crops."""
from __future__ import annotations

from typing import Any, TYPE_CHECKING

import numpy as np

if TYPE_CHECKING:
    from ..skill_acquisition_parser import TesseractRuntime


def _tesseract_module(runtime: TesseractRuntime):
    try:
        import pytesseract
    except ImportError:
        return None
    pytesseract.pytesseract.tesseract_cmd = str(runtime.executable)
    return pytesseract


def rapidocr_available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except ImportError:
        return False
    return True


def resolve_ocr_backend(facade, requested: str) -> tuple[str, bool]:
    if requested not in facade.SUPPORTED_OCR_BACKENDS:
        raise ValueError(f"unsupported OCR backend: {requested}")
    if requested == "none":
        return "none", facade.rapidocr_available()
    if requested == "auto":
        return ("rapidocr" if facade.rapidocr_available() else "tesseract"), facade.rapidocr_available()
    return requested, facade.rapidocr_available()


def _rapidocr_ocr_data(
    facade,
    image: np.ndarray,
    *,
    upscale: int = 2,
) -> list[dict[str, Any]]:
    engine = facade._rapidocr_engine()
    prepared = image
    if upscale > 1:
        prepared = facade.cv2.resize(
            image,
            None,
            fx=upscale,
            fy=upscale,
            interpolation=facade.cv2.INTER_CUBIC,
        )
    try:
        result, _elapse = engine(prepared)
    except Exception as exc:
        raise facade.SkillAcquisitionOcrRuntimeError(
            f"rapidocr_ocr_failed:{exc}"
        ) from exc
    items: list[dict[str, Any]] = []
    if not result:
        return items
    for entry in result:
        text = str(entry[1]).strip()
        if not text:
            continue
        try:
            score = float(entry[2])
        except (TypeError, ValueError):
            score = 0.0
        box = entry[0] if len(entry) > 0 and entry[0] else None
        items.append({"text": text, "confidence": score, "box": box})
    return items


def _rapidocr_box_center(box: Any) -> tuple[float, float]:
    if not box:
        return (0.0, 0.0)
    try:
        points = [[float(coord) for coord in point] for point in box]
    except (TypeError, ValueError):
        return (0.0, 0.0)
    if not points:
        return (0.0, 0.0)
    x_values = [point[0] for point in points]
    y_values = [point[1] for point in points]
    return (sum(y_values) / len(y_values), sum(x_values) / len(x_values))


def _rapidocr_join_text(
    facade,
    items: list[dict[str, Any]],
    *,
    min_confidence: float = 0.5,
    multi_line: bool = False,
) -> tuple[str, float]:
    kept = [item for item in items if item["confidence"] >= min_confidence]
    if not kept:
        return "", 0.0
    if multi_line:
        kept.sort(
            key=lambda item: (
                round(facade._rapidocr_box_center(item["box"])[0] / 8.0),
                facade._rapidocr_box_center(item["box"])[1],
            )
        )
    else:
        kept.sort(key=lambda item: facade._rapidocr_box_center(item["box"])[1])
    text = " ".join(item["text"] for item in kept).strip()
    confidence = sum(item["confidence"] for item in kept) / len(kept)
    return text, confidence


def _read_name_rapidocr(facade, crop: np.ndarray) -> dict[str, Any]:
    candidates: list[dict[str, Any]] = []
    for upscale in (2, 3):
        items = facade._rapidocr_ocr_data(crop, upscale=upscale)
        text, confidence = facade._rapidocr_join_text(items)
        normalized = facade._normalize_ocr_text(text)
        if normalized:
            candidates.append(
                {
                    "variant": f"rapidocr_up{upscale}",
                    "text": normalized,
                    "confidence": round(min(1.0, confidence), 4),
                }
            )
    if not candidates:
        return {"text": None, "confidence": 0.0, "accepted": False, "candidates": []}
    groups = facade.Counter(item["text"] for item in candidates)
    candidates.sort(
        key=lambda item: (groups[item["text"]], item["confidence"], len(item["text"])),
        reverse=True,
    )
    best = candidates[0]
    support_count = groups[best["text"]]
    consensus = support_count / len(candidates)
    confidence = best["confidence"] * (0.65 + 0.35 * consensus)
    contains_cjk = bool(facade.re.search(r"[\u3400-\u9fff]", best["text"]))
    latin_length = len(facade.re.sub(r"[^0-9A-Za-z]", "", best["text"]))
    accepted = (
        (support_count >= 2 and (contains_cjk or latin_length >= 5))
        or (best["confidence"] >= 0.9 and contains_cjk and len(best["text"]) >= 2)
        or (best["confidence"] >= 0.9 and latin_length >= 5)
    )
    return {
        "text": best["text"] if accepted else None,
        "confidence": round(min(1.0, confidence), 4),
        "accepted": accepted,
        "candidates": candidates,
    }


def _read_description_rapidocr(facade, crop: np.ndarray) -> dict[str, Any]:
    items = facade._rapidocr_ocr_data(crop, upscale=2)
    text, confidence = facade._rapidocr_join_text(items, multi_line=True)
    cleaned = facade.re.sub(r"\s+", " ", text).strip()
    return {
        "text": cleaned or None,
        "confidence": round(min(1.0, confidence), 4),
        "raw": text,
    }


def _ocr_data(
    facade,
    image: np.ndarray,
    *,
    lang: str = "chi_sim+eng",
    psm: int = 7,
    whitelist: str | None = None,
    runtime: TesseractRuntime | None = None,
) -> tuple[str, float]:
    runtime = runtime or facade.resolve_tesseract_runtime()
    requested_languages = lang.split("+")
    available_languages = [
        language for language in requested_languages if language in runtime.available_languages
    ]
    if not available_languages:
        raise facade.SkillAcquisitionOcrRuntimeError(
            f"ocr_language_missing:{lang}:available={','.join(sorted(runtime.available_languages))}"
        )
    pytesseract = facade._tesseract_module(runtime)
    if pytesseract is None:
        raise facade.SkillAcquisitionOcrRuntimeError("pytesseract_module_missing")
    safe_tessdata_dir = str(runtime.tessdata_dir).replace("\\", "/")
    # pytesseract's Windows shlex mode preserves quotes as literal path bytes.
    if facade.sys.platform == "win32" and facade.re.search(r"\s", safe_tessdata_dir):
        import ctypes

        buffer = ctypes.create_unicode_buffer(32768)
        length = ctypes.windll.kernel32.GetShortPathNameW(str(runtime.tessdata_dir), buffer, len(buffer))
        if (not 0 < length < len(buffer) or facade.re.search(r"\s", buffer.value)
                or not runtime.tessdata_dir.samefile(buffer.value)):
            raise facade.SkillAcquisitionOcrRuntimeError("tessdata_short_path_unavailable")
        safe_tessdata_dir = buffer.value.replace("\\", "/")
    if facade.sys.platform != "win32":
        safe_tessdata_dir = f'"{safe_tessdata_dir}"'
    config = f"--tessdata-dir {safe_tessdata_dir} --psm {psm}"
    if whitelist:
        config += f" -c tessedit_char_whitelist={whitelist}"
    try:
        data = pytesseract.image_to_data(
            image,
            lang="+".join(available_languages),
            config=config,
            output_type=pytesseract.Output.DICT,
        )
    except Exception as exc:
        raise facade.SkillAcquisitionOcrRuntimeError(f"tesseract_ocr_failed:{exc}") from exc
    tokens: list[str] = []
    confidences: list[float] = []
    for token, raw_confidence in zip(data["text"], data["conf"]):
        token = token.strip()
        if not token:
            continue
        tokens.append(token)
        try:
            confidence = float(raw_confidence)
        except (TypeError, ValueError):
            continue
        if confidence >= 0:
            confidences.append(confidence / 100.0)
    return " ".join(tokens).strip(), (
        sum(confidences) / len(confidences) if confidences else 0.0
    )


def _prepare_text_variants(facade, crop: np.ndarray) -> list[tuple[str, np.ndarray]]:
    enlarged = facade.cv2.resize(crop, None, fx=3, fy=3, interpolation=facade.cv2.INTER_CUBIC)
    gray = facade.cv2.cvtColor(crop, facade.cv2.COLOR_BGR2GRAY)
    variants = [("raw", enlarged)]
    for threshold in (130, 150, 170):
        _value, binary = facade.cv2.threshold(gray, threshold, 255, facade.cv2.THRESH_BINARY)
        variants.append(
            (
                f"binary_{threshold}",
                facade.cv2.resize(binary, None, fx=3, fy=3, interpolation=facade.cv2.INTER_NEAREST),
            )
        )
    return variants


def _strip_evolution_badge_noise(facade, text: str) -> str:
    cleaned = text
    while cleaned:
        updated = facade.re.sub(
            r"^(?:达成)?进化条件|^可进化|^考试加成|(?:达成)?进化条件$|可进化$|考试加成$",
            "",
            cleaned,
        )
        if updated == cleaned:
            break
        cleaned = updated
    return cleaned


def _normalize_ocr_text(facade, text: str) -> str:
    compact = facade.re.sub(r"\s+", "", text).strip("|_-")
    stripped = facade.re.sub(
        r"[\u3007\u25cb\u25ce，,。．.!！?？:：;；<>（）()]+$",
        "",
        compact,
    )
    return _strip_evolution_badge_noise(facade, stripped)


def _read_name(
    facade,
    crop: np.ndarray, backend: str, runtime: TesseractRuntime | None = None
) -> dict[str, Any]:
    if backend == "none":
        return {"text": None, "confidence": 0.0, "accepted": False, "candidates": []}
    if backend == "rapidocr":
        return facade._read_name_rapidocr(crop)
    candidates: list[dict[str, Any]] = []
    for variant_name, variant in facade._prepare_text_variants(crop):
        text, confidence = facade._ocr_data(variant, psm=7, runtime=runtime)
        normalized = facade._normalize_ocr_text(text)
        if normalized:
            candidates.append(
                {
                    "variant": variant_name,
                    "text": normalized,
                    "confidence": round(confidence, 4),
                }
            )
    if not candidates:
        return {"text": None, "confidence": 0.0, "accepted": False, "candidates": []}
    groups = facade.Counter(item["text"] for item in candidates)
    candidates.sort(
        key=lambda item: (groups[item["text"]], item["confidence"], len(item["text"])),
        reverse=True,
    )
    best = candidates[0]
    support_count = groups[best["text"]]
    consensus = support_count / len(candidates)
    confidence = best["confidence"] * (0.65 + 0.35 * consensus)
    contains_cjk = bool(facade.re.search(r"[\u3400-\u9fff]", best["text"]))
    latin_length = len(facade.re.sub(r"[^0-9A-Za-z]", "", best["text"]))
    accepted = (
        (support_count >= 2 and (contains_cjk or latin_length >= 5))
        or (best["confidence"] >= 0.9 and contains_cjk and len(best["text"]) >= 2)
    )
    return {
        "text": best["text"] if accepted else None,
        "confidence": round(min(1.0, confidence), 4),
        "accepted": accepted,
        "candidates": candidates,
    }


def _read_description(
    facade,
    crop: np.ndarray, backend: str, runtime: TesseractRuntime | None = None
) -> dict[str, Any]:
    if backend == "none":
        return {"text": None, "confidence": 0.0, "raw": ""}
    if backend == "rapidocr":
        return facade._read_description_rapidocr(crop)
    enlarged = facade.cv2.resize(crop, None, fx=2, fy=2, interpolation=facade.cv2.INTER_CUBIC)
    text, confidence = facade._ocr_data(enlarged, psm=6, runtime=runtime)
    cleaned = facade.re.sub(r"\s*\n\s*", " ", text).strip()
    return {
        "text": cleaned or None,
        "confidence": round(confidence, 4),
        "raw": text,
    }


def _read_numeric_tokens(
    facade,
    crop: np.ndarray,
    psm: int = 6,
    runtime: TesseractRuntime | None = None,
) -> list[int]:
    enlarged = facade.cv2.resize(crop, None, fx=3, fy=3, interpolation=facade.cv2.INTER_CUBIC)
    text, _confidence = facade._ocr_data(
        enlarged,
        lang="eng",
        psm=psm,
        whitelist="0123456789",
        runtime=runtime,
    )
    return [int(token) for token in facade.re.findall(r"\d+", text)]
