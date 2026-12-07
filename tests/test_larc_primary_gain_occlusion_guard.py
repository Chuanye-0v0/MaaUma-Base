"""Offline regressions for MF-6fbbe53f and its non-consuming stop."""
import json
import logging
import time
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module", autouse=True)
def pacer_backend():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer" / "backend"):
        yield


def candidate(tab, gains, *, explicit_zero=None):
    from core.auto_trainer.state import STAT_KEYS, TrainingCandidate

    columns = []
    for key in STAT_KEYS:
        rows = [{"row_index": i, "occupancy": "absent", "status": "absent"} for i in range(2)]
        value = gains.get(key)
        present = bool(value) or (key == tab and explicit_zero is not None)
        if present:
            rows[1].update(occupancy="present", status="accepted", value=value or 0,
                           raw_text=f"+{value}" if value else explicit_zero)
        columns.append({"attribute_id": key, "rows": rows,
                        "reason": "gain_rows_verified" if present else "gain_rows_not_found",
                        "canonical_value": value, "canonical_status": "accepted" if present else "abstained",
                        "status": "accepted" if present else "abstained"})
    return TrainingCandidate(tab, stats_gain=gains, failure_rate=0, confidence=.9, raw_data={
        "stats_gain_ocr": {"source": "own_template_v4", "reader": "own_template_v4", "columns": columns},
        "failure_rate_ocr": {"status": "accepted", "selected_tab": tab, "value": 0}})


def menu(turn, speed=None, current_speed=704):
    from core.auto_trainer.state import TrainingTurnState

    return TrainingTurnState("training", turn=turn, current_stats={"speed": current_speed},
                             training_options=[speed or candidate("speed", {"power": 46, "skill_pt": 65}),
                                               candidate("guts", {"guts": 12}), candidate("wisdom", {"wisdom": 10})])


@pytest.mark.parametrize("turn", [6, 30, 56])
def test_missing_primary_is_unknown_and_requested_for_reread(turn):
    from core.auto_trainer import larc_candidate_quality as quality
    from core.auto_trainer.larc_attribute_plan import history_sample

    state = menu(turn)
    speed = state.training_options[0]
    detection = quality.detect_primary_gain_occlusion(speed, state.current_stats, all_candidates=state.training_options)
    assert detection["suspected"] is True
    assert detection["corroborating_tabs"] == ["guts", "wisdom"]
    evidence = quality.row_diagnostics(speed, current_stats=state.current_stats)
    assert not evidence["usable"] and evidence["primary_gain"] is None
    assert {"primary_gain_unknown", "primary_gain_occluded_suspected"} <= set(evidence["reasons"])
    assert evidence["verified_gains"] == {"power": 46, "skill_pt": 65}
    assert "speed" not in history_sample(state)["raw_gains"]
    requests = quality.refresh_requests(state, SimpleNamespace(), [])
    assert [r["training_type"] for r in requests] == ["speed"]
    assert "primary_gain_occluded_suspected" in requests[0]["reasons"]


@pytest.mark.parametrize("current", [1150, 1300, None, "704", False, -1, float("nan"), float("inf")])
def test_capped_or_unreadable_stat_preserves_pt_only_preview(current):
    from core.auto_trainer import larc_candidate_quality as quality

    speed = candidate("speed", {"skill_pt": 65})
    stats = {"speed": current} if current is not None else None
    evidence = quality.numeric_evidence(speed, current_stats=stats)
    assert evidence["primary_gain_occlusion"] is None
    assert evidence["primary_gain"] == 0
    assert quality.usable_numeric_evidence(speed, require_complete_attributes=True, current_stats=stats)


@pytest.mark.parametrize("primary,raw_text", [(12, None), (0, "+0"), (None, "+00"), (0, "+000")])
def test_positive_primary_and_explicit_zero_accept_absent_secondary_columns(primary, raw_text):
    from core.auto_trainer import larc_candidate_quality as quality

    gains = {"skill_pt": 65}
    if primary is not None:
        gains["speed"] = primary
    speed = candidate("speed", gains, explicit_zero=raw_text)
    state = menu(6, speed)
    evidence = quality.numeric_evidence(speed, current_stats=state.current_stats)
    assert evidence["primary_gain"] == (primary or 0)
    assert evidence["primary_gain_occlusion"] is None
    assert quality.usable_numeric_evidence(speed, current_stats=state.current_stats, require_complete_attributes=True)
    assert not quality.refresh_requests(state, SimpleNamespace(), [])


def test_streak_requires_consecutive_distinct_turns_with_the_same_attribute(tmp_path):
    from core.auto_trainer import larc_candidate_quality as quality

    def record(state, run="career"):
        return quality.record_turn_primary_gain_occlusion(tmp_path, run, state.turn,
                                                          quality.assess_turn_primary_gain_occlusion(state))

    first = record(menu(6))
    assert not first["should_stop"] and first["streaks"]["speed"] == 1
    assert record(menu(6)) == first
    stopped = record(menu(7))
    assert stopped["should_stop"] and stopped["stop_attribute"] == "speed"
    assert stopped["streaks"]["speed"] == 2
    assert stopped["alert_message"] == (
        "检测到【速度】训练增益栏连续 2 回合未读出（当前速度 704，远未满上限），"
        "疑似被模拟器按键提示浮层（如 Q/W/E/1~5）遮挡，请在模拟器中关闭按键提示后继续。")
    assert record(menu(7)) == stopped
    clean = record(menu(7, candidate("speed", {"speed": 12})))
    assert not clean["should_stop"] and clean["streaks"]["speed"] == 0
    assert not record(menu(8))["should_stop"]
    assert not record(menu(10))["should_stop"]
    # An earlier replay cannot replace the newer observation on disk.
    assert not record(menu(6))["should_stop"]
    assert record(menu(11))["should_stop"]
    assert not record(menu(11), run="other-career")["should_stop"]
    assert json.loads((tmp_path / "larc_primary_gain_occlusion.json").read_text("utf8"))["run_session_id"] == "other-career"


def test_absent_declared_zero_and_corroboration_require_positive_evidence():
    from core.auto_trainer import larc_candidate_quality as quality

    speed = candidate("speed", {"speed": 0, "skill_pt": 65})
    options = [speed, candidate("guts", {}), candidate("wisdom", {"wisdom": 12, "speed": 3}),
               candidate("stamina", {"stamina": 20})]
    evidence = quality.numeric_evidence(speed, current_stats={"speed": 1149})
    assert not evidence["usable"] and evidence["primary_gain"] is None
    assert "speed" not in evidence["verified_gains"]
    assert quality.detect_primary_gain_occlusion(speed, {"speed": 1149}, all_candidates=options)["corroborating_tabs"] == []
    assert quality.detect_primary_gain_occlusion(candidate("speed", {}), {"speed": 400}) is None
    assert quality.detect_primary_gain_occlusion(speed, {"speed": 1149}, cap_threshold=1149) is None


def test_streak_does_not_transfer_between_attributes(tmp_path):
    from core.auto_trainer import larc_candidate_quality as quality
    from core.auto_trainer.state import TrainingTurnState

    for turn, tab in [(30, "speed"), (31, "power"), (32, "speed")]:
        state = TrainingTurnState("training", turn=turn, current_stats={"speed": 591, "power": 660},
                                  training_options=[candidate(tab, {"skill_pt": 21})])
        tracker = quality.record_turn_primary_gain_occlusion(tmp_path, "career", turn,
                                                             quality.assess_turn_primary_gain_occlusion(state))
        assert tracker["suspected_attributes"] == [tab] and tracker["streaks"][tab] == 1
        assert not tracker["should_stop"]


@pytest.mark.parametrize("clears_on_reread", [False, True])
def test_pipeline_rereads_once_then_uses_refreshed_state(tmp_path, monkeypatch, caplog, clears_on_reread):
    from core.auto_trainer import capture_adapter, larc_opening
    from scripts.one_turn_pipeline import capture, ss_action

    run = tmp_path / "career"
    session = run / "session"
    args = SimpleNamespace(prefer_larc_ss=True, run_session_id=run.name, turn_index=6,
                           goal_config=None, actual_group_id="group", pretty=False, mode="live",
                           capture_live=True, capture_execute=True, capture_confirm_token="CAPTURE_UG_PARENT_LIVE_TABS",
                           transition_session_json=str(session / "route.json"), capture_manifest=None,
                           execution_root=None)
    comparison = Mock(return_value=({"is_valid": True, "stop_reason": "ready_training_menu", "step_reports": []}, 0))
    monkeypatch.setattr(ss_action, "_run_larc_ss_comparison", comparison)
    monkeypatch.setattr(ss_action, "load_goal_config", lambda _: SimpleNamespace())
    decision = SimpleNamespace(action="train", target="guts", scored_candidates=[])
    monkeypatch.setattr(larc_opening.LarcOpeningStrategy, "evaluate", lambda self, state: decision)
    monkeypatch.setattr(capture, "_capture_argv", lambda args: [])
    reread = Mock(side_effect=lambda cli, argv: ({"is_valid": True}, 0))
    monkeypatch.setattr(capture, "_invoke_json_cli", reread)
    monkeypatch.setattr(ss_action, "_restore_refreshed_context", Mock())
    monkeypatch.setattr(ss_action, "build_training_options_sidecar", Mock(return_value={"is_valid": True}))
    monkeypatch.setattr(ss_action, "build_training_page_observation",
                        Mock(return_value={"is_valid": True, "consensus_complete": True}))

    for index in (6, 7):
        args.turn_index = index
        initial = menu(index)
        refreshed = menu(index, candidate("speed", {"speed": 14})) if clears_on_reread and index == 7 else initial
        monkeypatch.setattr(capture_adapter, "build_state_from_capture_artifacts", lambda **kw: refreshed)
        root = run / "autonomous_test" / f"turn_{index:03d}" / "capture"
        root.mkdir(parents=True)
        manifest = root / "manifest.json"
        capture_report = {"manifest_path": str(manifest), "output_root": str(root),
                          "state_context_path": str(root / "context.json")}
        turn = SimpleNamespace(args=args, capture_report=capture_report, execution_root=root,
                               manifest_path=manifest, state_context={"scenario_state": {}}, state_context_paths={},
                               training_parser=None, attribute_state=initial, attribute_session=session,
                               larc_pre_action=None, deadline_ss_only=False, larc_fan_ss_only=False,
                               condition_context=None, sidecar_path=None, training_page_observation_path=None,
                               observation_reads=[], remember_stats=None, growth_reader=None, provider_stage=None)
        with caplog.at_level(logging.WARNING):
            result = ss_action._compare_ss_action(turn)
        assert reread.call_count == index - 5
        assert reread.call_args.args[1][:2] == ["--refresh-tabs", "speed"]
        refresh = capture_report["candidate_quality_refresh"]
        assert refresh["rounds"] == 1 and refresh["turn_consumed"] is False
        assert refresh["after"][0]["usable"] == (clears_on_reread and index == 7)
        if index == 6:
            assert result is None and comparison.call_count == 1
            assert capture_report["primary_gain_occlusion"]["streaks"]["speed"] == 1
            assert "速度" in caplog.text and "按键提示浮层" in caplog.text
        elif clears_on_reread:
            assert result is None and comparison.call_count == 2
            assert "primary_gain_occlusion" not in capture_report
            assert json.loads((session / "larc_primary_gain_occlusion.json").read_text("utf8"))["streaks"]["speed"] == 0
        else:
            report, code = result
            assert code == 2 and report["is_valid"] is False and report["turn_consumed"] is False
            assert report["status"] == report["stop_reason"] == "primary_gain_occluded_suspected"
            assert report["primary_gain_occlusion"] == report["stages"]["capture"]["primary_gain_occlusion"]
            assert report["operator_alert"] == report["primary_gain_occlusion"]["alert_message"]
            assert comparison.call_count == 1


def test_safe_stop_survives_finalization_and_review(tmp_path, monkeypatch):
    import numpy as np
    from core import cut_portable_runtime
    from core.auto_trainer import career_review_export, cut_stop_diagnostic, larc_candidate_quality as quality
    from core.auto_trainer import recognition_failure_archive as archive
    from desktop import pacer_stop_context
    from scripts import larc_run_reporting
    from scripts.larc_autonomous_run_parts import finalization, pipeline
    from scripts.larc_autonomous_run_parts.state import CareerRun, TurnAttempt, TurnFlow
    from scripts.one_turn_pipeline.artifacts import _atomic_write_json

    run = tmp_path / "runs" / "career"
    session = run / "session"
    segment = run / "autonomous_test"
    turn_root = segment / "turn_007"
    state = menu(7)
    assessment = quality.assess_turn_primary_gain_occlusion(state)
    for turn in (6, 7):
        tracker = quality.record_turn_primary_gain_occlusion(session, run.name, turn, assessment)
    reason = "primary_gain_occluded_suspected"
    capture = {"primary_gain_occlusion": {**tracker, "source_path": "omit-me"}}
    report = {"status": reason, "stop_reason": reason, "is_valid": False, "turn_consumed": False,
              "primary_gain_occlusion": tracker, "operator_alert": tracker["alert_message"],
              "stages": {"capture": capture, "training_page_observation": {
                  "is_valid": True, "consensus_complete": True, "turn_index": 7, "current_stats": state.current_stats}}}
    row = {"turn_index": 7, "turn_consumed": False, "output": str(turn_root)}
    ctx = SimpleNamespace(root=run, pending=session / "pending.json", run_id=run.name, progress={}, port=0)
    ctx.pending.touch()
    summary = {"status": "running", "turns": [row], "output": str(segment), "run_session_id": run.name}
    def save_summary(final=False):
        _atomic_write_json(segment / ("summary.final.json" if final else "summary.json"), summary)

    hooks = SimpleNamespace(_atomic_write_json=_atomic_write_json, _record_pipeline_growth_failure=Mock(),
                            _action_result=Mock(), _pre_action_reading_retry_reason=Mock(), _stop=larc_run_reporting._stop,
                            datetime=datetime, timezone=timezone, deepcopy=deepcopy,
                            current=lambda: None, _notify_career_outcome=Mock())
    args = SimpleNamespace(execute=True)
    career = CareerRun(hooks, args, ctx, segment, summary, save_summary, Mock())
    assert pipeline.resolve_pipeline(career, TurnAttempt(7, row=row, report=report, code=2,
                                                         turn_root=turn_root)) is TurnFlow.STOP
    assert not ctx.pending.exists() and not career.page_retries
    hooks._action_result.assert_not_called()
    hooks._pre_action_reading_retry_reason.assert_not_called()
    career.commit_consumption.assert_not_called()
    assert career.reason == reason and row["primary_gain_occlusion"] == tracker

    monkeypatch.setattr(cut_portable_runtime, "portable_root", lambda: tmp_path)
    monkeypatch.setattr(archive, "archive_abnormal_stop", lambda *args, **kwargs: {})
    monkeypatch.setattr(archive, "archive_segment_failure", lambda *args: {})
    # Exercise the real saved-frame and manifest writer without an emulator.
    ctx.last_game_frame = {"frame": np.zeros((640, 360, 3), dtype=np.uint8),
                           "path": str(turn_root / "screen.png"), "run_session_id": run.name,
                           "segment_id": segment.name, "captured_at_unix": time.time()}
    finalization.finish(hooks, args, ctx, segment, summary, save_summary, None)
    final = json.loads((segment / "summary.final.json").read_text("utf8"))
    assert final["status"] == "stopped" and final["stop_reason"] == reason
    assert final["primary_gain_occlusion"] == tracker and final["error"] == tracker["alert_message"]
    manifest = json.loads((session / "stop_diagnostic/manifest.json").read_text("utf8"))
    assert manifest["status"] == "ready" and manifest["primary_gain_occlusion"] == tracker
    assert final["stop_diagnostic"] == manifest

    snapshot = {"mode": "career", "run_root": str(run), "control": {"state": "stopped", "last_error": reason},
                "record": {"summary_status": "stopped", "stop_reason": reason, "error": final["error"]}}
    view = pacer_stop_context.annotate(snapshot, tmp_path)["current_stop_context"]
    assert view["reportable_failure"] and view["message"] == final["error"]
    del snapshot["record"]["error"]
    fallback = pacer_stop_context.annotate(snapshot, tmp_path)["current_stop_context"]
    assert fallback["reportable_failure"] and "Q/W/E/1~5" in fallback["message"]

    _atomic_write_json(run / "progress.json", {"run_session_id": run.name})
    _atomic_write_json(turn_root / "capture/training_options.generated.json",
                       {"training_options": [c.to_dict() for c in state.training_options]})
    review = career_review_export.build_career_review(run, package_root=tmp_path)
    obs, = review["observations"]
    assert obs["consumed"] is False and obs["capture"]["primary_gain_occlusion"] == tracker
    assert review["primary_gain_occlusion"]["confirmed_occlusions"] == tracker["confirmed_occlusions"]
    assert review["stop_diagnostic"]["primary_gain_occlusion"] == tracker
    numeric = obs["trainings"][0]["numeric_evidence"]
    assert numeric["primary_gain_occlusion"]["suspected"] and not numeric["usable"] and numeric["primary_gain"] is None

    _atomic_write_json(session / quality.OCCLUSION_FILE, {"run_session_id": "foreign", **tracker})
    foreign = cut_stop_diagnostic.save_ordinary_stop_diagnostic(run, ctx.port, final)
    assert "primary_gain_occlusion" not in foreign
