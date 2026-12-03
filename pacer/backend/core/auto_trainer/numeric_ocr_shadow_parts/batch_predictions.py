"""Batch recognizer results, variant membership and timing."""
from __future__ import annotations

from typing import Any, Iterable, TYPE_CHECKING

if TYPE_CHECKING:
    from ..numeric_ocr_shadow import _GainBatchItem


def _normalize_batch_prediction(result: Any) -> str | None:
    first: Any = result
    if hasattr(first, "json"):
        first = first.json
    if callable(first):
        first = first()
    if isinstance(first, dict) and isinstance(first.get("res"), dict):
        first = first["res"]
    if not isinstance(first, dict):
        return None
    direct_text = first.get("rec_text")
    if isinstance(direct_text, str):
        return direct_text
    texts = first.get("rec_texts")
    if not isinstance(texts, list):
        return None
    return "".join(str(text) for text in texts if isinstance(text, str))


def _predict_batch(hooks, engine: Any, items: list[_GainBatchItem]) -> dict[int, str]:
    if not items:
        return {}
    results = list(
        engine.predict(
            input=[item.crop for item in items],
            batch_size=len(items),
        )
    )
    if len(results) != len(items):
        return {}
    texts: dict[int, str] = {}
    for item, result in zip(items, results):
        text = hooks._normalize_batch_prediction(result)
        if text is None:
            return {}
        texts[item.batch_index] = text
    return texts


def _predict_dynamic_variants(
    hooks,
    engine: Any,
    rows: list[dict[str, Any]],
    variants: tuple[str, ...],
    *,
    extra_items: Iterable[tuple[dict[str, Any], str]] = (),
    metrics: dict[str, Any] | None = None,
) -> None:
    build_started = hooks.perf_counter()
    pending: list[tuple[dict[str, Any], _GainBatchItem]] = []
    entries = ((row, variant) for row in rows for variant in variants)
    for row, variant in (*entries, *extra_items):
        crop = row["crops"].get(variant)
        if crop is None:
            continue
        item = hooks._GainBatchItem(
            len(pending), row["field"], row["row_index"], variant, crop
        )
        pending.append((row, item))
    if metrics is not None:
        metrics["batch_build_ms"] += (hooks.perf_counter() - build_started) * 1000.0
        if pending:
            metrics["batch_count"] += 1
            metrics["batch_item_count"] += len(pending)
    if not pending:
        return
    ocr_started = hooks.perf_counter()
    results = hooks._predict_batch(engine, [item for _, item in pending])
    if metrics is not None:
        metrics["ocr_ms"] += (hooks.perf_counter() - ocr_started) * 1000.0
    expected_indexes = {item.batch_index for _, item in pending}
    mapping_ok = (
        isinstance(results, dict)
        and len(results) == len(pending)
        and set(results) == expected_indexes
    )
    batch_signature = (
        metrics.get("batch_signature")
        if metrics is not None
        else None
    )
    if isinstance(batch_signature, list):
        batch_signature.append(
            {
                "batch_index": len(batch_signature),
                "expected_items": [
                    [str(item.field), int(item.row_index), str(item.variant)]
                    for _, item in pending
                ],
                "mapped_item_count": (
                    len(results) if isinstance(results, dict) else 0
                ),
                "status": "ok" if mapping_ok else "mapping_failed",
            }
        )
    if not mapping_ok:
        for row, _ in pending:
            row["batch_failed"] = True
        return
    for row, item in pending:
        row["texts"][item.variant] = results.get(item.batch_index, "")


def _predict_dynamic_variant(
    hooks,
    engine: Any,
    rows: list[dict[str, Any]],
    variant: str,
    *,
    metrics: dict[str, Any] | None = None,
) -> None:
    hooks.PpOcrV5NumericReader._predict_dynamic_variants(
        engine, rows, (variant,), metrics=metrics
    )
