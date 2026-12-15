import json
import sys
from pathlib import Path
from types import SimpleNamespace

REPO_ROOT = Path(__file__).resolve().parents[1]
PACER_BACKEND = REPO_ROOT / "pacer" / "backend"
if str(PACER_BACKEND) not in sys.path:
    sys.path.insert(0, str(PACER_BACKEND))

from core.auto_trainer.cut_training_failure import (
    completed_training_failure,
    training_failure_should_restart,
)
from scripts.larc_autonomous_run import _training_failure_restart
from scripts.larc_run_adaptations import _partial_first_arc_race_ready
from scripts.larc_run_route_parts.races import handle_race_day


def _make_fallback_event_report(run_id: str, option_count: int = 2, training_type: str = "guts"):
    return {
        "step_reports": [
            {
                "result": {
                    "performed": True,
                    "frame_safety": {"source_image_sha256": "a" * 64},
                    "decision": {
                        "action": "tap",
                        "evidence": {
                            "screen_text": {
                                "normalized_text": "养成优俊少女事件\n保重身体!\n让她好好休养\n让她咬牙坚持"
                            },
                            "event_selection": {
                                "status": "fallback",
                                "choice_index": 1,
                                "expected_event": None,
                                "library_reference": {
                                    "candidates": [
                                        {"options": [{"index": i + 1} for i in range(option_count)]}
                                    ]
                                },
                                "last_training_action": {
                                    "status": "accepted",
                                    "run_session_id": run_id,
                                    "turn_index": 7,
                                    "training_type": training_type,
                                },
                            },
                        },
                    },
                }
            }
        ]
    }


def test_completed_training_failure_uses_library_reference_two_options():
    rep = _make_fallback_event_report("run_1", option_count=2, training_type="guts")
    out = completed_training_failure(rep, "run_1")
    assert out is not None
    assert out["family"] == "minor"
    assert out["training_type"] == "guts"
    assert out["action_turn"] == 7

    rep3 = _make_fallback_event_report("run_1", option_count=3, training_type="guts")
    assert completed_training_failure(rep3, "run_1") is None


def test_handle_race_day_triggers_training_failure_restart_before_adaptation(tmp_path):
    run_id = "run_race_tf"
    run_root = tmp_path / run_id
    (run_root / "session").mkdir(parents=True)
    (run_root / "session/ace_cycle_binding.json").write_text(
        json.dumps(
            {
                "run_session_id": run_id,
                "training_failure_restart": {
                    "enabled": True,
                    "ignore_wisdom": True,
                    "stop_at_senior_expedition": True,
                },
            }
        ),
        encoding="utf-8",
    )
    ev_path = tmp_path / "event_00.json"
    ev_path.write_text(json.dumps(_make_fallback_event_report(run_id)), encoding="utf-8")

    summary = {"route_reports": [{"path": str(ev_path)}], "consumed_turns_this_run": 1}

    def _save_summary():
        pass

    hooks = SimpleNamespace(
        _is_larc_exchange_hub=lambda ev: False,
        _cut_screening=lambda ctx: False,
        _manual_race_checkpoint=lambda ctx, rc, rep: rc,
        _ss_sieve_config=lambda ctx, name: None,
        _read=lambda p: json.loads(Path(p).read_text(encoding="utf-8")),
        read_larc_race_day_context=lambda *a, **kw: {
            "status": "verified",
            "target_id": "arc",
            "period": {"status": "verified", "value": {"year_index": 2, "month": 10, "half": "first"}},
        },
        _training_failure_restart=lambda ctx, prov, turn, sm, save_fn: _training_failure_restart(
            ctx, prov, turn, sm, save_fn
        ),
        _ensure_adaptation=lambda *a, **kw: (_ for _ in ()).throw(AssertionError("should restart before adaptation")),
    )
    ctx = SimpleNamespace(
        root=run_root,
        run_id=run_id,
        progress={"next_turn": 8, "device": "127.0.0.1:16384"},
        batch_limit=72,
        allow_adaptations=True,
    )
    routing = SimpleNamespace(hooks=hooks, ctx=ctx, output=tmp_path, summary=summary, save_summary=_save_summary)
    page = SimpleNamespace(
        reason="race_day_main_menu",
        index=1,
        decision={"evidence": {"screen_text": {"normalized_text": "凯旋门奖"}}},
        report={"step_reports": [{"screenshot_path": "", "result": {"decision": {"evidence": {"screen_text": {"normalized_text": "经典级10月上半月"}}}, "frame_safety": {}}}]},
    )

    nxt, reason = handle_race_day(routing, page)
    assert nxt is None
    assert reason == "training_failure_restart"
    assert (run_root / "session/ace_training_failure.json").is_file()

    # Senior Jul+ must NOT restart
    assert training_failure_should_restart(
        {"training_type": "guts"},
        ignore_wisdom=True,
        stop_at_senior_expedition=True,
        period={"year_index": 3, "month": 7},
    ) is False


def test_partial_first_arc_race_ready_supports_defer_language_and_zero_cost():
    rep_defer = {
        "stop_reason": "larc_adaptation_phase_incomplete",
        "phase": "first_arc_defer_language",
        "session": {
            "phase": "first_arc_defer_language",
            "stage": "complete",
            "returned": True,
            "plan": {
                "targets": [3, 2, 2, 3, 1, 3, 1, 3, 0, 0],
                "deferred_slots": [6],
            },
            "receipt": {
                "pending_cost": 0,
                "levels": [3, 2, 2, 3, 1, 3, 1, 3, 0, 0],
                "after_points": 130,
            },
        },
    }
    assert _partial_first_arc_race_ready(rep_defer) is True

    rep_zero_cost = {
        "stop_reason": "larc_adaptation_phase_incomplete",
        "phase": "first_arc_defer_language",
        "session": {
            "phase": "first_arc_defer_language",
            "stage": "selecting",
            "returned": True,
            "submitted_source_sha256": None,
            "receipt": None,
            "plan": {
                "cost": 0,
                "baseline_points": 130,
                "baseline_levels": [3, 2, 2, 3, 1, 3, 1, 3, 0, 0],
                "targets": [3, 2, 2, 3, 1, 3, 1, 3, 0, 0],
                "deferred_slots": [6],
            },
        },
    }
    assert _partial_first_arc_race_ready(rep_zero_cost) is True

    rep_bad_points = json.loads(json.dumps(rep_defer))
    rep_bad_points["session"]["receipt"]["after_points"] = 200
    assert _partial_first_arc_race_ready(rep_bad_points) is False

    rep_bad_slot = json.loads(json.dumps(rep_defer))
    rep_bad_slot["session"]["plan"]["deferred_slots"] = [2]
    assert _partial_first_arc_race_ready(rep_bad_slot) is False
