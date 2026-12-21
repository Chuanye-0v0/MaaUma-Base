"""Own the worker report and close the OCR session on every exit path."""

from .planning import prepare_and_purchase
from .preparation import open_or_resume, prepare_context
from .state import SkillBatch


def run_batch(hooks, request, execute):
    report = {"schema_version": "larc_prerace_skill_batch.v1", "ok": False,
              "reason": "dry_run_no_device_actions", "stage": "not_started",
              "endpoint": request.endpoint, "returned": False, "purchase_may_have_occurred": False}
    if execute is not True:
        return report
    batch = SkillBatch(hooks, request, report, hooks.ExitStack())
    try:
        result = prepare_context(batch)
        if result is not None:
            return result
        result = open_or_resume(batch)
        if result is not None:
            return result
        if request.resume_confirmed_from is not None or request.resume_unconfirmed_from is not None:
            raise ValueError("prerace_receipt_recovery_incomplete")
        result = prepare_and_purchase(batch)
        if result is not None:
            return result
    except Exception as exc:
        report.update(ok=False, reason=f"{type(exc).__name__}:{exc}")
    finally:
        finish_batch(batch)
    batch.save()
    return report


def finish_batch(batch):
    hooks = batch.hooks
    report = batch.report
    ocr_metrics = batch.ocr_metrics
    device = batch.device

    if isinstance(ocr_metrics, dict):
        report["ocr_metrics"] = {key: ocr_metrics.get(key, 0)
            for key in ("rapid_calls", "cache_hits", "tesseract_calls")}
    if device is not None:
        report["completion_frame_waits"] = getattr(device, "completion_frame_waits", [])
    batch.ocr_stack.close()
    if report.get("ok") is True and report.get("stage") == "complete":
        try:
            import importlib.util
            cache_path = hooks.Path(hooks.__file__).resolve().parents[1] / "core/auto_trainer/larc_policy.py"
            spec = importlib.util.spec_from_file_location("_larc_skill_opportunity_cache", cache_path)
            cache = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(cache)
            report["opportunity_cache"] = cache.cache_worker_skill_opportunities(batch.root, report)
            batch.save()
        except Exception as exc:
            report["opportunity_cache"] = {"status": "unknown", "reason": type(exc).__name__}
    batch.save()
