"""State shared by the stages of one run."""

from contextlib import ExitStack
from dataclasses import asdict, dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from core.auto_trainer.race_route import RaceRouteExecutor, RaceRoutePolicy, RaceRouteSession
from core.auto_trainer.route_transition_session import RouteTransitionSession
from core.auto_trainer.transition_wait import TransitionBudget
from scripts.ug_parent_one_turn_pipeline import _atomic_write_json
from .fan_goal import _fan_receipt_from_input
from .transitions import _cumulative_clock_usage


@dataclass(eq=False, repr=False)
class RaceRun:
    """Run-bound race owner, checkpoint, executor, and segment progress."""

    run_root: Path
    output_dir: Path
    adb_port: int
    max_steps: int
    resume: bool
    fan_goal: dict | None
    incomplete_first_arc_turn: int | None
    resume_after_adaptation: Any
    optional_upgrade_readiness_report: Any
    new_exchange_after_race: bool
    resources: ExitStack
    safety_analyzer: Any
    debut_clock_retry: bool | None
    first_win_rescue: bool
    live_source: dict | None
    custom_race: dict | None

    checkpoint: Path = field(init=False)
    clock_budget: Any = field(init=False)
    clock_retry_reobserve_count: int = field(init=False)
    clock_retry_reobserve_pending: bool = field(init=False)
    clock_usage_baseline: dict = field(init=False)
    cold_result_handoff: dict | None = field(init=False)
    executor: RaceRouteExecutor = field(init=False)
    fan_list_resume: bool = field(init=False)
    goal: Any = field(init=False)
    initial_retries: int = field(init=False)
    iteration: int = field(init=False)
    last_tap: tuple | None = field(init=False)
    managed_capture: bool = field(init=False)
    native_capture: bool = field(init=False)
    owner: RouteTransitionSession = field(init=False)
    owner_args: SimpleNamespace = field(init=False)
    policy: RaceRoutePolicy = field(init=False)
    preflight: dict = field(init=False)
    progress: dict = field(init=False)
    reason: str = field(init=False)
    receipts: list = field(init=False)
    repeated: int = field(init=False)
    report: dict = field(init=False)
    result: dict = field(init=False)
    result_prompt_wait_started: float | None = field(init=False)
    route_path: Path = field(init=False)
    run_id: str = field(init=False)
    saved: dict | None = field(init=False)
    session: RaceRouteSession = field(init=False)
    skip_path: Path = field(init=False)
    status: str = field(init=False)
    step_policy: RaceRoutePolicy = field(init=False)
    steps: list = field(init=False)
    superseded: dict | None = field(init=False)
    tactic_state: dict = field(init=False)
    technical_wait_history: list = field(init=False)
    transport: Any = field(init=False)
    turn: int = field(init=False)
    wait_budget: TransitionBudget = field(init=False)

    def finish(self, reason, code=2):
        report = self.report
        report["stop_reason"] = reason
        _atomic_write_json(self.output_dir / "report.json", report)
        return report, code

    def save(self, status, reason):
        fan_goal = self.fan_goal
        report = self.report
        steps = self.steps
        value = {"schema_version": "larc_race_checkpoint.v1", "run_session_id": self.run_id,
                 "device": self.progress["device"], "turn_index": self.turn,
                 "status": status, "stop_reason": reason, "owner_before": self.owner.to_dict(),
                 "session": asdict(self.session), "steps": steps, "current_input_receipts": self.receipts}
        value["career_clock_budget"]=self.clock_budget.snapshot()
        value.update(clock_usage_baseline=self.clock_usage_baseline,
                     **_cumulative_clock_usage(steps, self.clock_usage_baseline))
        if 'cut_debut_race' in report:value['cut_debut_race']=report['cut_debut_race']
        if 'ordinary_clock_retry' in report:value['ordinary_clock_retry']=report['ordinary_clock_retry']
        if self.first_win_rescue:value['first_win_rescue']=True
        if report.get("entry_postcondition_revalidation"):
            value["entry_postcondition_revalidation"] = report["entry_postcondition_revalidation"]
        if report.get("adaptation_reentry"):
            value["adaptation_reentry"] = report["adaptation_reentry"]
        if report.get("consecutive_exchange"):
            value["consecutive_exchange"] = report["consecutive_exchange"]
        if report.get("prior_live_result_handoff"):
            value["prior_live_result_handoff"] = report["prior_live_result_handoff"]
        if fan_goal is not None:
            value["fan_goal"] = fan_goal
        if self.custom_race is not None:
            value["custom_race"] = dict(self.custom_race)
        if report.get("fan_race_receipt"):
            value["fan_race_receipt"] = report["fan_race_receipt"]
        if self.incomplete_first_arc_turn is not None:
            value["incomplete_first_arc_turn"] = self.incomplete_first_arc_turn
        if self.technical_wait_history or report.get("technical_wait_stops"):
            value["technical_wait_stops"] = self.technical_wait_history + report.get("technical_wait_stops", [])
        _atomic_write_json(self.checkpoint, value)
        _atomic_write_json(self.output_dir / "checkpoint.json", value)

    def record_input(self, receipt):
        executor = self.executor
        fan_goal = self.fan_goal
        report = self.report
        self.clock_budget.observe(receipt, executor.planner.last_decision)
        if self.receipts and self.receipts[-1]["outcome"] == "pending":
            self.receipts[-1] = dict(receipt)
        else:
            self.receipts.append(dict(receipt))
        if fan_goal is not None and receipt["outcome"] == "confirmed":
            consumed = _fan_receipt_from_input(self.run_root, self.progress["device"], fan_goal,
                len(self.steps)+1, executor.planner.last_decision, receipt)
            if consumed is not None:
                if report.get("fan_race_receipt") is not None:
                    raise ValueError("fan_race_duplicate_confirmation")
                report["fan_race_receipt"] = consumed
        self.save("in_flight", "input_outcome_pending")
