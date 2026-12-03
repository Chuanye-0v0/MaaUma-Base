"""Behavioral contracts shared by the desktop, skill worker and race planner."""
import importlib
import inspect
import logging
from pathlib import Path

import numpy as np
import pytest

from _backend_isolation import backend_imports


REPO = Path(__file__).resolve().parents[1]
PUBLIC = REPO / "backend"
PACER = REPO / "pacer/backend"
BRIDGE = PACER / "bridges/skills/backend"


def token(text, x, y):
    return {"text": text, "bbox": [x, y, x + 60, y + 20], "confidence": 1.0}


@pytest.mark.parametrize("root", [PUBLIC, BRIDGE], ids=["desktop", "worker"])
def test_observer_precedence_and_measured_actions(root, monkeypatch):
    with backend_imports(root):
        observer = importlib.import_module("core.racing_carnival.observer")
        assert str(inspect.signature(observer.observe)) == "(image, tokens, context=None, *, raw=None)"
        frame = np.zeros((1280, 720, 3), dtype=np.uint8)
        assert observer.observe(frame[:720], []) == {
            "page": "unknown", "actions": {}, "reason": "portrait_720_required",
        }

        # The expiration notice overlays a hub, and its title contains the race-end caption.
        tokens = [token("挑战赛事结束", 250, 400), token("竞速嘉年华", 20, 50),
                  token("关闭", 300, 800), token("3/5", 500, 40)]
        frame[780:840, 280:380] = [0, 245, 0]
        assert observer.observe(frame, tokens) == {
            "page": "carnival_notice", "reason": "native_carnival_challenge_expired",
            "tokens": tokens, "rp": 3, "native_busy": False, "requires_context": False,
            "event_verified": True,
            "actions": {"continue_notice": {"point": [330, 810], "bbox": [300, 800, 360, 820],
                                            "label": "关闭", "effect": "navigation", "resource_kind": "free"}},
        }

        calls = []

        def observe_selection(raw, tokens, *, daily):
            calls.append((raw, tokens, daily))
            return {"page": "sort", "actions": {"exchange": {}, "apply_sort": {}}}

        monkeypatch.setattr(observer, "observe_selection", observe_selection)
        result = observer.observe(frame, [], {"context_verified": True}, raw=b"original frame")
        assert calls == [(b"original frame", [], True)]
        assert result == {"page": "sort", "actions": {}, "reason": "shared_legend_selection_sort",
                          "rp": None, "tokens": [], "requires_context": False, "native_busy": False,
                          "evaluation_selected": None}


def test_classifier_facade_and_planner_agree(monkeypatch):
    with backend_imports(PACER):
        facade = importlib.import_module("core.auto_trainer.racing.classifier")
        racing = importlib.import_module("core.auto_trainer.racing")
        assert racing.RaceClassifierMixin is facade.RaceClassifierMixin
        assert issubclass(racing.RaceRoutePlanner, facade.RaceClassifierMixin)
        frame = np.zeros((1280, 720, 3), dtype=np.uint8)
        button = {"kind": "primary_green", "center": [360, 1152], "bbox": [260, 1120, 200, 64]}
        for cls in (facade.RaceClassifierMixin, racing.RaceRoutePlanner):
            assert cls._bottom_center_green_button({"buttons": [button]}, frame, min_y_ratio=.85) == (360, 1152)
            assert cls._bottom_center_green_button({"buttons": [button]}, frame, min_y_ratio=.92) is None
            assert cls._race_result_continue_button({"buttons": [button]}, frame, {}) == (360, 1152)
            assert cls._screen_text_has_race_list_title({"screen_text": {"normalized_text": "赛事 一览"}})
            assert cls._portrait_race_title_skip_button(frame) == (558, 1228)
        seen = []
        monkeypatch.setattr(facade, "orange_wipe_visible", lambda img: seen.append(img) or True)
        assert racing.RaceRoutePlanner._looks_like_transition_wipe({}, frame)
        assert seen == [frame]


@pytest.mark.parametrize("locked", [False, True], ids=["view-result", "locked"])
def test_carnival_and_trainer_preview_geometry(locked):
    frame = np.zeros((1280, 720, 3), dtype=np.uint8)
    # Separate white/brown and green buttons, or a grey locked result button.
    frame[1120:1222, 130:335] = 150 if locked else 245
    if not locked:
        frame[1150:1170, 145:255] = (30, 90, 160)
    frame[1120:1222, 385:590] = (30, 220, 30)
    expected = {"view_result": (252, 1176), "go_to_race": (487, 1171), "view_result_locked": locked}
    for root in (PUBLIC, BRIDGE):
        with backend_imports(root):
            observer = importlib.import_module("core.racing_carnival.observer")
            assert observer._race_preview_action_points(frame) == expected
    with backend_imports(PACER):
        racing = importlib.import_module("core.auto_trainer.racing")
        assert racing.RaceRoutePlanner._race_preview_action_points(frame) == expected


@pytest.mark.parametrize("root", [PUBLIC, PACER], ids=["desktop", "pacer"])
def test_malformed_suite_marker_keeps_local_identity_root(root, tmp_path):
    with backend_imports(root):
        identity = importlib.import_module("desktop.device_identity")
        install = tmp_path / "pacer"
        install.mkdir()
        (tmp_path / "maauma-suite.json").write_text("{", encoding="utf8")
        assert identity._maauma_authorization_root(install) == install


def test_unreadable_portrait_is_cached_and_diagnosed(tmp_path, caplog):
    with backend_imports(PUBLIC):
        images = importlib.import_module("desktop.parent_library_images")
        cache = {}
        with caplog.at_level(logging.DEBUG, logger=images.__name__):
            assert images._image("missing.png", tmp_path, cache) is None
        assert cache == {"missing.png": None}
        assert any(record.name == images.__name__ for record in caplog.records)


@pytest.mark.parametrize("root", [PUBLIC, BRIDGE], ids=["desktop", "worker"])
def test_disappeared_capture_releases_tracking_without_counting_removal(root, tmp_path):
    with backend_imports(root):
        retention = importlib.import_module("core.screenshot_retention")
        store = retention.CaptureStore(tmp_path)
        frame = tmp_path / "frame.png"
        frame.write_bytes(b"saved")
        store.record({"screenshot_path": str(frame)})
        frame.unlink()
        store._remove(frame)
        assert frame not in store.frames
        assert (store.removed, store.remove_errors) == (0, 0)
