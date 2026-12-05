"""Reward-cycle initialization across turns and roster reloads."""
import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import pytest

from _backend_isolation import backend_imports


BACKEND = Path(__file__).resolve().parents[1] / "pacer/backend"
RUN_ID = "test-ss-initialization"
INCOMPLETE = "scroll_coverage_incomplete"
CACHED = {"status": "cached", "reason": "reward_cycle_initialization_already_attempted"}


@pytest.fixture
def session(tmp_path, monkeypatch):
    with backend_imports(BACKEND):
        from core import native_capture_adb
        from core.auto_trainer import larc_ss_information_probe
        from core.larc_member_roster import LarcMemberRoster
        from scripts.one_turn_pipeline.ss_comparison import _collect_larc_ss_information

        path = tmp_path / "roster.json"

        def load(run_session_id=RUN_ID):
            if path.is_file():
                return LarcMemberRoster.from_dict(json.loads(path.read_text(encoding="utf-8")),
                                                  run_session_id=run_session_id)
            return LarcMemberRoster(run_session_id)

        parser = SimpleNamespace(get_larc_roster=load, larc_roster_path=path)
        probe = Mock()
        monkeypatch.setattr(native_capture_adb, "adb_for_capture", lambda port: object())
        monkeypatch.setattr(larc_ss_information_probe, "LarcSSInformationProbe", lambda adb: probe)

        def collect(turn, status="partial", reason=INCOMPLETE, *, safe=True, initialize_only=True):
            def scan(*, roster, **kwargs):
                source = {"run_session_id": RUN_ID, "turn_index": turn}
                if safe and reason == INCOMPLETE:
                    # The probe commits usable rows even when it misses the bottom.
                    portrait = BACKEND / "assets/larc_support/portrait_01_ss_information.png"
                    image = cv2.imread(str(portrait))
                    h, w = image.shape[:2]
                    reward = {"status": "accepted", "kind": "stat_gain"}
                    roster.observe_information(image, {"status": "accepted", "members": [
                        {"bbox": [0, 0, w, h], "current": reward, "upcoming": [reward, reward]}
                    ]}, source={**source, "absolute_path": str(portrait)})
                elif reason == "returned_after_collection":
                    roster.mark_information_scan_complete(source=source)
                roster.save(path)
                return {"status": status, "reason": reason, "returned_to_training": safe,
                        "turn_consumed": False, "turn_consuming_action_executed": False}

            probe.run.side_effect = scan
            args = SimpleNamespace(run_session_id=RUN_ID, turn_index=turn, adb_port=None,
                                   transition_session_json=tmp_path / "transition.json",
                                   initialize_larc_reward_cycles=initialize_only,
                                   collect_larc_ss_information=not initialize_only)
            return _collect_larc_ss_information(args, parser, {"output_root": tmp_path})

        yield SimpleNamespace(collect=collect, load=load, path=path, probe=probe)


def test_incomplete_t03_retries_t04_then_caches_t05(session):
    first = session.collect(3)
    assert (first["status"], first["probe_status"], first["reason"]) == ("optional_unavailable", "partial", INCOMPLETE)
    assert first["cycle_initialization_incomplete_attempts"] == 1
    partial = session.load()
    assert partial.to_dict()["members"][0]["reward_cycle"]["status"] == "observed"
    assert not partial.reward_cycles_initialized
    assert session.collect(4, "completed", "returned_after_collection")["status"] == "completed"
    assert session.load().cycle_initialization_incomplete_attempts == 1
    assert session.load().to_dict()["information_scan"]["cycle_initialization_attempted"]
    assert session.collect(5) == CACHED
    assert session.probe.run.call_count == 2


def test_three_incomplete_scans_stop_fourth_even_after_execution_refresh(session):
    for attempt, turn in enumerate((3, 4, 5), 1):
        report = session.collect(turn)
        assert report["status"] == "optional_unavailable"
        assert report["cycle_initialization_incomplete_attempts"] == attempt
        assert report["cycle_initialization_max_attempts"] == 3
        roster = session.load()
        assert roster.cycle_initialization_incomplete_attempts == attempt
        assert roster.reward_cycles_initialized == (attempt == 3)
        if turn == 3:
            roster.record_ss_execution({"run_session_id": RUN_ID, "turn_index": turn,
                                        "source_sha256": "a" * 64, "tap_performed": True,
                                        "action_id": "safe_advance.larc_ss_confirm"})
            roster.save(session.path)
    assert session.collect(6) == CACHED
    assert session.probe.run.call_count == 3


@pytest.mark.parametrize("status,reason", [
    ("optional_unavailable", "overseas_expedition_no_ss_information"),
    ("completed", "ss_not_unlocked"),
    ("partial", "information_open_deferred"),
])
def test_deferrals_preserve_pending_budget(session, status, reason):
    session.collect(3)
    assert session.collect(4, status, reason)["reason"] == reason
    assert session.load().cycle_initialization_incomplete_attempts == 1
    assert not session.load().reward_cycles_initialized
    assert session.collect(5)["cycle_initialization_incomplete_attempts"] == 2


def test_safe_terminal_failure_stops_initialization(session):
    result = session.collect(3, "stopped", "information_open_frozen")
    assert result["status"] == "optional_unavailable"
    assert session.load().cycle_initialization_incomplete_attempts == 0
    assert session.collect(4) == CACHED
    assert session.probe.run.call_count == 1


@pytest.mark.parametrize("safe,initialize_only", [(False, True), (True, False)])
def test_only_safe_initialization_consumes_budget(session, safe, initialize_only):
    result = session.collect(3, safe=safe, initialize_only=initialize_only)
    assert result["status"] == ("optional_unavailable" if safe else "partial")
    assert session.load().cycle_initialization_incomplete_attempts == 0
    assert not session.load().to_dict()["information_scan"].get("cycle_initialization_attempted")


def test_legacy_roster_preserves_attempted_flag(session):
    legacy = session.load().to_dict()
    legacy["information_scan"] = {"status": "never_scanned", "cycle_initialization_attempted": True}
    session.path.write_text(json.dumps(legacy), encoding="utf-8")
    assert session.load().cycle_initialization_incomplete_attempts == 0
    assert session.collect(3) == CACHED
    session.probe.run.assert_not_called()
