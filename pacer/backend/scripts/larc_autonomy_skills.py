"""Own isolated D1 skill batches; finishing remains the L'Arc route's job."""
import json
import os
from pathlib import Path
import sys
import time

from core.skill_acquisition_parser import resolve_tesseract_runtime
from scripts.ug_parent_one_turn_pipeline import _atomic_write_json
from scripts.larc_d1_prerace_skill_worker import skill_ocr_environment, valid_endpoint
from core.auto_trainer.controlled_process import run_controlled_process
from scripts.skill_learning_session import run_terminal_skills, _selection_retry_exclusions


def _has_settlement_output(output_dir: Path) -> bool:
    if (output_dir / "report.json").is_file():
        return True
    if not output_dir.is_dir():
        return False
    for entry in output_dir.iterdir():
        name = entry.name
        if (
            name in {"process.json", "worker_hang_diagnostics.json"}
            or name.startswith("process.before_resume_")
            or name.startswith("process.attempt1")
            or name.endswith(".stdout.log")
            or name.endswith(".stderr.log")
        ):
            continue
        return True
    return False


def run_larc_terminal_skills(*, run_root, output_dir, d1_root, external_skill_db_path, adb_port):
    """Retain the public L'Arc entry point and the existing receipt format."""
    return run_terminal_skills(
        scenario="larc", run_root=run_root, output_dir=output_dir, d1_root=d1_root,
        external_skill_db_path=external_skill_db_path, adb_port=adb_port,
        process_runner=run_controlled_process, resolve_runtime=resolve_tesseract_runtime,
        ocr_environment=skill_ocr_environment,
    )


def run_larc_terminal_settlement(*, run_root, output_dir, d1_root, adb_port):
    return run_settlement_stage(run_root=run_root, output_dir=output_dir, d1_root=d1_root, adb_port=adb_port)


def run_settlement_stage(*, run_root, output_dir, d1_root, adb_port, factors_only=False, adb_path=None):
    """Use D1's verified settlement owner; a factor stage hands control back after selection."""
    destination="factors_committed" if factors_only else "home"
    root, output = Path(run_root).resolve(), Path(output_dir).resolve()
    if os.name=='nt' and len(str(output))>180:
        output=root/'z'
    progress = json.loads((root / "progress.json").read_text(encoding="utf-8"))
    endpoint = f"127.0.0.1:{adb_port}"
    if type(adb_port) is not int or not valid_endpoint(f"127.0.0.1:{adb_port}") or progress.get("device") != endpoint or progress.get("run_session_id") != root.name:
        return {"ok":False,"reason":"terminal_settlement_device_mismatch"}, 2
    state_path = root / "session/larc_terminal_settlement.json"
    if state_path.exists():
        state = json.loads(state_path.read_text(encoding="utf-8"))
        original = Path(state["report_path"]).resolve()
        if (state.get("run_session_id") != root.name or state.get("device") != endpoint
                or state.get("turn_index") != progress["next_turn"] or not original.is_relative_to(root)):
            return {"ok":False,"reason":"terminal_settlement_context_mismatch"}, 2
        output = original.parent
        if state.get("status") == "complete":
            saved = json.loads(original.read_text(encoding="utf-8"))
            if (saved.get("ok") is True and saved.get("final_page") == destination
                    and saved.get("run_session_id") == root.name and saved.get("endpoint") == endpoint
                    and saved.get("turn_index") == progress["next_turn"]):
                return {**saved,"report_path":str(original)}, 0
            return {"ok":False,"reason":"terminal_settlement_completed_report_mismatch"}, 2
    runtime = resolve_tesseract_runtime()
    env = skill_ocr_environment(os.environ, executable=runtime.executable)
    env["PYTHONDONTWRITEBYTECODE"] = "1"
    argv = [sys.executable, "-B", str(Path(__file__).with_name("larc_d1_settlement_worker.py")),
        "--d1-root", str(d1_root), "--run-root", str(root), "--output-dir", str(output),
        "--endpoint", f"127.0.0.1:{adb_port}", "--execute"]
    if factors_only:
        argv.append("--factors-only")
    if adb_path:
        argv.extend(["--adb-path",str(adb_path)])
    process_path = output / "process.json"
    if state_path.exists() and process_path.is_file():
        _atomic_write_json(output / f"process.before_resume_{time.time_ns()}.json",
            json.loads(process_path.read_text(encoding="utf-8")))
    child_kwargs = dict(
        cwd=str(root),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        env=env,
        startup_timeout=35.0,
        startup_probe=lambda: _has_settlement_output(output),
        total_timeout=240.0,
        diagnostics_dir=output,
    )
    child = run_controlled_process(argv, **child_kwargs)
    proc_payload = {
        "returncode": child.returncode,
        "stdout": child.stdout,
        "stderr": child.stderr,
        "startup_stalled": bool(getattr(child, "startup_stalled", False)),
        "timed_out": bool(getattr(child, "timed_out", False)),
        "diagnostics_path": getattr(child, "diagnostics_path", None),
    }
    _atomic_write_json(output / "process.json", proc_payload)
    path = output / "report.json"
    if not path.is_file() and not _has_settlement_output(output) and not state_path.exists():
        _atomic_write_json(output / "process.attempt1.json", proc_payload)
        child = run_controlled_process(argv, **child_kwargs)
        proc_payload = {
            "returncode": child.returncode,
            "stdout": child.stdout,
            "stderr": child.stderr,
            "startup_stalled": bool(getattr(child, "startup_stalled", False)),
            "timed_out": bool(getattr(child, "timed_out", False)),
            "diagnostics_path": getattr(child, "diagnostics_path", None),
        }
        _atomic_write_json(output / "process.json", proc_payload)
    if not path.is_file():
        stalled = bool(getattr(child, "startup_stalled", False))
        return {
            "ok": False,
            "reason": "terminal_settlement_worker_startup_stalled" if stalled else "terminal_settlement_report_missing",
            "returncode": child.returncode,
            "startup_stalled": stalled,
            "diagnostics_path": getattr(child, "diagnostics_path", None),
        }, 2
    report = json.loads(path.read_text(encoding="utf-8"))
    report["report_path"] = str(path)
    valid = (child.returncode == 0 and report.get("ok") is True
        and report.get("run_session_id") == root.name
        and report.get("endpoint") == f"127.0.0.1:{adb_port}"
        and report.get("final_page") == destination)
    return report, 0 if valid else 2
