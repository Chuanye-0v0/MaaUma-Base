"""Menu OCR, persisted turn state and downstream projections on synthetic observations."""
import hashlib
import json
from pathlib import Path
import sqlite3
from types import SimpleNamespace

import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.fixture(scope="module", autouse=True)
def pacer_backend():
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer" / "backend"):
        yield


def observe(tmp_path, monkeypatch, run, turn, value, day, *, cached=True, agreement=True, frame=0,
            bind_session=True, pre_debut=None):
    from core.auto_trainer.larc_calendar import period_at
    from core.auto_trainer.larc_training_forecast import growth_snapshot
    from core.auto_trainer.career_review_export import _state
    from scripts.one_turn_pipeline import provider

    session = tmp_path / "session"
    session.mkdir(exist_ok=True)
    route = session / "route.json"
    route.write_text(json.dumps({"run_session_id": run}), encoding="utf-8")
    source = tmp_path / "menu.png"
    source.write_bytes(f"{run}-{turn}-{value}-{frame}".encode())
    sha = hashlib.sha256(source.read_bytes()).hexdigest()
    date = period_at(day) if day is not None else {"year_index": 1, "stage": "junior"}
    if pre_debut is not None:
        date["pre_debut"] = pre_debut
    period = {"status": "verified", "value": date, "source_frame_sha256": sha}
    evidence = {"text": f"{value}%", "confidence": .99,
                "read_mode": "same_frame_agreement" if agreement else "original_field"}
    growth = {"status": "accepted", "turn_index": turn, "source_frame_sha256": sha,
              "expectation": value, "adaptation_points": 325, "evidence": {"expectation": evidence}}
    wrapper = {"schema_version": provider.MAIN_MENU_STATE_CONTEXT_SCHEMA_VERSION,
               "source": {"path": str(source), "sha256": sha}, "valid_for_training": True,
               "larc_period": period, "state_context": {"turn": turn, "scenario_state": {
                   "scenario": "larc", "larc_period": period, "larc_growth_observation": growth}}}

    def fresh(frame_path, provider_path, **kwargs):
        wrapper["source"]["path"] = str(frame_path)
        provider._atomic_write_json(provider_path, wrapper)
        return wrapper

    monkeypatch.setattr(provider, "load_goal_config", lambda _: SimpleNamespace(scenario="larc"))
    monkeypatch.setattr(provider, "provide_main_menu_state", fresh)
    root = tmp_path / f"{run}-{turn}-{value}-{int(cached)}-{frame}"
    args = SimpleNamespace(state_context_provider="main-menu-png", start_screen="main-menu",
                           main_menu_screenshot_path=source, main_menu_consensus_screenshot_path=[],
                           output_root=root, goal_config=None, turn_index=turn, run_session_id=run,
                           transition_session_json=route if bind_session else None, mode="live",
                           _main_menu_provider_report=wrapper if cached else None)
    stage = provider._prepare_provider_state_context(args)
    assert stage["is_valid"], stage
    state = json.loads(Path(stage["state_context_source_path"]).read_text(encoding="utf-8"))
    growth = state["scenario_state"]["larc_growth_observation"]
    assert growth["adaptation_points"] == 325 and growth["status"] == "accepted"
    projected = growth_snapshot(SimpleNamespace(**state, training_options=[]))
    assert projected.get("expectation") == _state(state)["growth"].get("expectation")
    return growth


@pytest.mark.parametrize(("values", "expected", "first_day"), [
    ([71.4, 2.5, 78.9], [71.4, None, 78.9], 26),
    ([93.2, 46.5, 97.9], [93.2, None, 97.9], 45),
    ([79.0, 52.0, 13.0, 94.9], [79.0, None, None, 94.9], 46),
    ([96.4, 12.6, 2.5, 1.5, 108.2], [96.4, None, None, None, 108.2], 55),
    ([103.9, 134.9, 105.3], [103.9, None, 105.3], 50),
    ([103.9, 134.9, 105.3], [103.9, None, 105.3], 60),
])
def test_replay_sequences(tmp_path, monkeypatch, values, expected, first_day):
    from core.auto_trainer.larc_calendar import period_at
    from core.auto_trainer.larc_expectation_history import ordinary_expectation_report

    layouts = []
    for turn, (raw, wanted) in enumerate(zip(values, expected), start=1):
        day = first_day + turn - 1
        result = observe(tmp_path, monkeypatch, "career", turn, raw, day,
                         cached=bool(turn % 2))
        assert result.get("expectation") == wanted
        if wanted is None:
            assert result["evidence"]["expectation"]["text"] == f"{raw}%"
            assert result["expectation_quarantine"]["high_water"] == expected[0]
        layouts.append([{"forecast_metadata": {"expectation": result.get("expectation"),
                         "period": period_at(day), "source_turn_index": turn, "run_session_id": "career"}}])
    slope = ordinary_expectation_report({"phase_layouts": layouts}, run_id="career")
    assert slope["credited_training_interval_count"] == 0
    assert slope["intervals"][0]["reason"] == "noncontiguous_or_phase_boundary"


def test_high_water_and_new_run(tmp_path, monkeypatch):
    for turn, (raw, expected) in enumerate([(68., 68.), (69.5, 69.5), (69.5, 69.5),
                                            (67., 67.), (64.5, None), (75., 75.)], start=1):
        assert observe(tmp_path, monkeypatch, "first", turn, raw, 24 + turn).get("expectation") == expected
    assert observe(tmp_path, monkeypatch, "second", 1, 1.5, 12)["expectation"] == 1.5


@pytest.mark.parametrize("dated", [False, True])
def test_pre_debut_false_high_cannot_seed_or_raise_high_water(tmp_path, monkeypatch, dated):
    def read(run, turn, raw, frame=0):
        return observe(tmp_path, monkeypatch, run, turn, raw, turn if dated else None,
                       pre_debut=None if dated else True, frame=frame)

    assert read("first", 11, 54.)["expectation_quarantine"]["high_water"] is None
    assert observe(tmp_path, monkeypatch, "first", 12, 17., 12)["expectation"] == 17.
    assert read("career", 9, 13.1)["expectation"] == 13.1
    for turn, frame in [(10, 0), (10, 1), (11, 0)]:
        rejected = read("career", turn, 54., frame)
        assert "expectation" not in rejected
        assert rejected["expectation_quarantine"]["high_water"] == 13.1
    assert observe(tmp_path, monkeypatch, "career", 12, 16., 12)["expectation"] == 16.
    # A 34-point jump would otherwise be eligible for next-turn confirmation.
    assert read("repeat", 9, 20.)["expectation"] == 20.
    for turn in (10, 11):
        assert read("repeat", turn, 54.)["expectation_quarantine"] == {
            "reason": "above_pre_debut_ceiling", "raw": 54., "high_water": 20.}


@pytest.mark.parametrize(("day", "special"), [(28, False), (34, True), (36, True)])
def test_forty_point_jump_requires_a_special_interval(tmp_path, monkeypatch, day, special):
    def read(turn, raw, date, frame=0):
        return observe(tmp_path, monkeypatch, "career", turn, raw, date, frame=frame)

    assert read(1, 41., day - 1)["expectation"] == 41.
    assert read(2, 81., day)["expectation_quarantine"]["high_water"] == 41.
    assert read(2, 81., day, 1).get("expectation") == (81. if special else None)
    if not special:
        assert read(3, 81., day + 1)["expectation_quarantine"]["high_water"] == 41.
        assert read(4, 45., day + 2)["expectation"] == 45.


def test_migrated_false_high_recovers_after_two_agreeing_turns(tmp_path, monkeypatch):
    from contextlib import closing
    from core.auto_trainer.larc_expectation_history import EXPECTATION_FILE

    session = tmp_path / "session"
    session.mkdir()
    with closing(sqlite3.connect(session / EXPECTATION_FILE)) as db, db:
        db.execute("CREATE TABLE expectation (run TEXT PRIMARY KEY, turn INTEGER, day INTEGER, "
                   "frame TEXT, high_water REAL, pending REAL)")
        db.execute("INSERT INTO expectation VALUES ('career', 11, NULL, 'prior', 54.0, NULL)")
        db.execute("INSERT INTO expectation VALUES ('other', 11, 25, 'prior', 40.0, 72.0)")
    for frame in (0, 0, 1):
        low = observe(tmp_path, monkeypatch, "career", 12, 18.5, 12, frame=frame)
        assert low["expectation_quarantine"] == {"reason": "below_high_water", "raw": 18.5,
                                                 "high_water": 54.}
    assert observe(tmp_path, monkeypatch, "career", 13, 20., 13)["expectation"] == 20.
    assert observe(tmp_path, monkeypatch, "career", 14, 20.5, 14)["expectation"] == 20.5
    # The second career's pending jump survives the migration, too.
    assert observe(tmp_path, monkeypatch, "other", 12, 72., 26)["expectation"] == 72.


def test_recovery_needs_consecutive_turns_and_preserves_isolated_drop(tmp_path, monkeypatch):
    def read(turn, raw, agreement):
        return observe(tmp_path, monkeypatch, "career", turn, raw, 24 + turn, agreement=agreement)

    assert read(1, 67.1, True)["expectation"] == 67.1
    assert read(2, 7.1, True)["expectation_quarantine"]["reason"] == "below_high_water"
    assert read(3, 68., True)["expectation"] == 68.
    for turn, raw, agreement in [(4, 12., True), (6, 13., True), (7, 15., False)]:
        assert read(turn, raw, agreement)["expectation_quarantine"]["high_water"] == 68.
    assert read(8, 15., False)["expectation"] == 15.
    assert read(9, 8., True)["expectation_quarantine"]["high_water"] == 15.


def test_unbound_live_read_preserves_only_the_independent_balance(tmp_path, monkeypatch):
    result = observe(tmp_path, monkeypatch, "career", 3, 2.5, 31, bind_session=False)
    assert "expectation" not in result
    assert result["expectation_quarantine"]["reason"] == "run_session_unavailable"
    assert result["adaptation_points"] == 325


def test_confirmed_career_change_within_run_resets_checkpoint(tmp_path, monkeypatch):
    from core.auto_trainer.larc_calendar import period_at
    from scripts import larc_autonomous_run as career

    assert observe(tmp_path, monkeypatch, "career", 40, 103.9, 61)["expectation"] == 103.9
    ctx = SimpleNamespace(root=tmp_path, run_id="career", progress={"device": "fixture", "next_turn": 40})
    career._record_career_fingerprint(ctx, {"larc_period": {"status": "verified", "value": period_at(61)}})
    ctx.progress["next_turn"] = 41
    reset = career._reconcile_live_takeover_career_continuity(
        ctx, {"larc_period": {"status": "verified", "value": period_at(12)}}, {}, lambda: None)
    assert "date_regressed" in reset["reasons"]
    assert observe(tmp_path, monkeypatch, "career", 41, 1.5, 12)["expectation"] == 1.5


def test_jump_needs_a_later_turn_or_a_corroborated_special_interval(tmp_path, monkeypatch):
    def read(turn, raw, day, **kwargs):
        return observe(tmp_path, monkeypatch, "career", turn, raw, day, **kwargs).get("expectation")

    assert read(1, 32., 25) == 32.
    assert read(2, 64., 26) is None
    assert read(2, 64., 26, cached=False) is None
    assert read(3, 66., 27) == 66.
    assert read(4, 70., 35) == 70.
    assert read(5, 102., 36) is None
    assert read(5, 102., 36, cached=False) is None
    assert read(5, 102., 36, frame=1) == 102.
    assert read(6, 140., 37, agreement=False) is None
    assert read(7, 104., 38) == 104.
    assert read(8, 138., 43) is None  # First home after the classic Arc.
    assert read(8, 138., 43, frame=1) == 138.


def test_resume_replays_legacy_observations_before_seeding(tmp_path, monkeypatch):
    from core.auto_trainer.larc_calendar import period_at

    session = tmp_path / "session"
    session.mkdir()
    samples = [{"turn_index": turn, "period": period_at(24 + turn),
                "forecast_metadata": {"speed": {"expectation": raw}}}
               for turn, raw in [(1, 71.4), (2, 2.5), (3, 78.9), (4, 134.9), (8, 180.)]]
    (session / "larc_attribute_history.json").write_text(
        json.dumps({"run_session_id": "career", "samples": samples}), encoding="utf-8")
    rejected = observe(tmp_path, monkeypatch, "career", 5, 12., 29)
    assert rejected["expectation_quarantine"]["high_water"] == 78.9
    assert observe(tmp_path, monkeypatch, "career", 6, 81., 30)["expectation"] == 81.
    assert observe(tmp_path, monkeypatch, "career", 2, 120., 26).get("expectation") is None
    assert observe(tmp_path, monkeypatch, "career", 7, 82., 31)["expectation"] == 82.


def test_fan_text_cannot_restore_quarantined_percentage(tmp_path, monkeypatch):
    from core.auto_trainer.larc_fan_goal import plan_ss_before_fan_race

    observe(tmp_path, monkeypatch, "career", 1, 71.4, 29)
    rejected = observe(tmp_path, monkeypatch, "career", 2, 2.5, 30)
    sha = rejected["source_frame_sha256"]
    goal = {"status": "accepted", "remaining_turns": 2, "remaining_fans": 200,
            "source": {"turn_index": 2, "run_session_id": "career", "sha256": sha, "path": "menu.png"}}
    period = {"status": "verified", "source_frame_sha256": sha,
              "value": {"stage": "classic", "month": 4, "half": "first"}}
    plan = plan_ss_before_fan_race(goal, "期待度2.5%", period, growth_observation=rejected)
    assert plan["expectation"] is None and plan["reward_status"] == "expectation_unknown"


@pytest.mark.parametrize(("primary", "reread", "expected"), [
    (("71.4%", .91), ("71.4％", .98), 71.4),
    (("x03.9%", .96), ("103.9%", .98), 103.9),
    (("x03.9%", .96), ("103.9%", .91), None),
    (("2.5%", .99), ("72.5%", .98), None),
    (("134.9%", .99), ("104.9%", .98), None),
    (("!", .99), ("203.9%", .99), None),
])
def test_same_frame_numeric_reread(primary, reread, expected):
    from core.larc_growth_reader import read_menu_growth

    image = np.zeros((1280, 720, 3), dtype=np.uint8)
    image[308:338, 36:46] = 220  # A leading glyph close to the primary crop's edge.
    image[308:338, 65:70] = 220
    calls = []

    def reader(crop):
        calls.append(crop)
        if len(calls) == 1:
            return primary
        if crop.shape[:2] == (38, 88):  # Independent AP field
            return "325", .97
        return reread

    result = read_menu_growth(image, 8, reader=reader, period={"year_index": 1})
    assert result.get("expectation") == expected
    assert result["adaptation_points"] == 325
    assert len(calls) == 3 and calls[0].shape != calls[1].shape
    assert calls[1].max() > 0


@pytest.mark.parametrize(("x", "label", "expected"), [(22, "103.9%", None), (24, "96.4%", 96.4)])
def test_rapidocr_on_clipped_synthetic_digits(x, label, expected):
    import cv2
    from core.larc_growth_reader import read_menu_growth

    image = np.full((1280, 720, 3), 245, dtype=np.uint8)
    cv2.rectangle(image, (22, 301), (180, 348), (125, 95, 70), 2)
    cv2.putText(image, label, (x, 336), cv2.FONT_HERSHEY_SIMPLEX, .93,
                (28, 25, 22), 2, cv2.LINE_AA)
    growth = read_menu_growth(image, 1, period={"year_index": 1})
    if expected is None:
        # A recognizer that reads both crops correctly is also safe.
        assert growth.get("expectation") in (None, float(label[:-1]))
        if growth.get("expectation") is None:
            assert growth["status"] == "unknown"
            assert growth["expectation_quarantine"]["reason"] == "same_frame_conflict"
    else:
        assert growth["expectation"] == expected
