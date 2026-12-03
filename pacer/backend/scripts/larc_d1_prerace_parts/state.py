"""Inputs and per-invocation resources for the isolated skill worker."""

from __future__ import annotations

from contextlib import ExitStack
from dataclasses import dataclass
from pathlib import Path


class WorkerBindings:
    """Resolve dependencies on the calling worker without importing the Pacer backend."""

    def __init__(self, namespace):
        self.namespace = namespace

    def __getattr__(self, name):
        try:
            return self.namespace[name]
        except KeyError:
            raise AttributeError(name) from None


@dataclass
class BatchRequest:
    d1_root: str | Path
    run_root: str | Path
    output_dir: str | Path
    run_style: str | None
    year: int
    resolver_catalog: str | Path
    planner_catalog: str | Path
    external_skill_db_path: str | Path
    endpoint: str
    adb_path: str | Path | None
    max_purchase_count: int
    resume_confirmed_from: str | Path | None
    current_speed: int | None
    current_stamina: int | None
    purpose: str
    startup_required_count: int
    startup_owned_json: str | Path | None
    resume_unconfirmed_from: str | Path | None


@dataclass
class SkillBatch:
    hooks: WorkerBindings
    request: BatchRequest
    report: dict
    ocr_stack: ExitStack
    destination: Path | None = None
    ocr_metrics: dict | None = None
    device: object = None
    root: Path | None = None
    output: Path | None = None
    d1: Path | None = None
    progress: dict | None = None
    arc_policy: dict | None = None
    context: dict | None = None
    turn_id: str | None = None
    catalogs: dict | None = None
    preference_path: Path | None = None
    stage_budget: dict | None = None
    api: object = None
    max_purchase_count: int | None = None
    extra_owned: list | None = None
    native_known: bool = False
    startup_settings: dict | None = None
    startup_allowlist: list | None = None
    startup_mode: str | None = None

    def save(self):
        if self.destination is not None:
            (self.destination / "worker_report.json").write_text(
                self.hooks.json.dumps(self.report, ensure_ascii=False, indent=2), encoding="utf-8")
