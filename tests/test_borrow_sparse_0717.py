"""Offline sparse support-list searches, including the final allowed refresh."""
from unittest.mock import patch

import cv2
import numpy as np
import pytest


@pytest.fixture(scope="module", params=["backend", "pacer/backend/bridges/skills/backend", "pacer/backend"])
def api(request):
    from importlib.util import module_from_spec, spec_from_file_location
    from pathlib import Path
    module_path = Path(__file__).resolve().parents[1] / request.param / "core/autonomous_training/plant_support.py"
    spec = spec_from_file_location("borrow_sparse_fixture", module_path)
    module = module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


OPTIONS = dict(support_deck=1, borrow_card_id=30114, borrow_min_level=50, borrow_min_break=4)
HEADER = dict(text="选择好友协助卡", confidence=1, bbox=[210, 36, 540, 83])
EMPTY = [HEADER, dict(text="无符合筛选", confidence=.99, bbox=[130, 415, 540, 450]),
         dict(text="条件的协助卡，请刷新或更改筛选条件", confidence=.99, bbox=[80, 450, 615, 501])]


def frame(size=0, ready=True):
    image = np.full((1280, 720, 3), 240, dtype=np.uint8)
    for index in range(size):
        y = 217 + index * 175
        image[y:y+159, 25:679] = 255
    if ready:
        cv2.circle(image, (652, 1005), 19, (40, 145, 230), 2 if not size else 5)
    return image


def context(**kwargs):
    return dict(mode="start", support_options=dict(OPTIONS), support_filters_applied=True, **kwargs)


def read_list(api, count, *, ready=True, card=None, tokens=None):
    observed = dict(page="unknown", actions={})
    image = frame(count, ready)
    fallback = dict(card_id=30114, level=45, limit_break=3)
    with patch.object(api, "card_details", side_effect=lambda *args, **kw: dict(card or fallback)):
        api.enrich(observed, image, tokens or ([HEADER] if count else EMPTY), context())
    return observed


@pytest.mark.parametrize("count,cap", [(0, 16), (1, 16), (2, 16), (3, 12), (4, 12)])
def test_search_budget(api, count, cap):
    shown = read_list(api, count)
    assert shown["actions"]["support_refresh"]["point"] == [652, 1005]
    assert api.SEARCH_ACTION_LIMITS["support_refresh"] >= cap
    ctx = context()
    for _ in range(cap):
        assert api.choose(shown, ctx) == "support_refresh"
        api.authorize("support_refresh", shown, ctx)
        api.after_action("support_refresh", shown, shown, ctx)
    with pytest.raises(RuntimeError, match="requested_borrow_card_not_found"):
        api.choose(shown, ctx)
    assert ctx["support_refreshes"] == cap


def test_empty_and_cooling_preserve_filters_and_budget(api):
    ctx = context(support_refreshes=12)
    with pytest.raises(RuntimeError, match="support_friend_list_not_ready"):
        api.choose(read_list(api, 0, tokens=[HEADER]), ctx)
    with pytest.raises(RuntimeError, match="support_refresh_not_ready"):
        api.choose(read_list(api, 0, ready=False), ctx)
    assert ctx["support_refreshes"] == 12
    blank = read_list(api, 0)
    api.after_action("support_refresh", blank, blank, ctx)
    assert api.choose(read_list(api, 3), ctx) == "support_refresh"
    assert ctx["support_refreshes"] == 13


@pytest.mark.parametrize("card", [dict(card_id=30114, level=50, limit_break=3),
                                  dict(card_id=30114, level=45, limit_break=4),
                                  dict(card_id=30134, level=50, limit_break=4)])
def test_late_target_must_match_id_level_and_breaks(api, card):
    ctx = context(support_refreshes=15)
    shown = read_list(api, 1, card=card)
    assert api.choose(shown, ctx) == "support_refresh"
    api.after_action("support_refresh", shown, shown, ctx)
    found = read_list(api, 1, card=dict(card_id=30114, level=50, limit_break=4))
    assert api.choose(found, ctx) == "support_select_friend"
    api.authorize("support_select_friend", found, ctx)


@pytest.mark.parametrize("root", ["backend", "pacer/backend/bridges/skills/backend"])
def test_explicit_empty_list_finishes_loading_even_during_refresh_cooldown(root, monkeypatch):
    from pathlib import Path
    from _backend_isolation import backend_imports

    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
    with backend_imports(Path(__file__).resolve().parents[1] / root):
        from core.autonomous_training import live, plant_support

        loading = read_list(plant_support, 0, tokens=[HEADER])
        ready = read_list(plant_support, 0)
        cooling = read_list(plant_support, 0, ready=False)
        for action in ("support_open_friend", "support_filter_apply", "support_refresh"):
            before = {"page": plant_support.ACTION_PAGES[action]}
            assert live.transition_pending(action, before, loading)
            assert not live.transition_pending(action, before, ready)
            assert not live.transition_pending(action, before, cooling)
        assert plant_support.choose(ready, context()) == "support_refresh"
        with pytest.raises(RuntimeError, match="support_refresh_not_ready"):
            plant_support.choose(cooling, context())


@pytest.mark.parametrize("root", ["backend", "pacer/backend/bridges/skills/backend"])
def test_autonomous_runner_reaches_the_sparse_budget(root, tmp_path, monkeypatch):
    from pathlib import Path
    from unittest.mock import Mock
    from _backend_isolation import backend_imports

    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
    with backend_imports(Path(__file__).resolve().parents[1] / root):
        from core.autonomous_training import plant_support, runner

        shown = read_list(plant_support, 0)
        device = Mock()
        device.context = context()
        device.capture.return_value = shown
        stop = Mock()
        stop.wait.return_value = stop.is_set.return_value = False

        def step(action, signal):
            assert action == "support_refresh"
            plant_support.after_action(action, shown, shown, device.context)
            return dict(action_id=action, performed=True, observation=shown)

        device.step.side_effect = step
        result = runner.AutonomousRunner(device, lambda m: None, stop).run("start")
        assert result["reason"] == "requested_borrow_card_not_found"
        assert device.step.call_count == 16


def test_restart_identical_empty_after_cooldown_keeps_one_budget(tmp_path, monkeypatch):
    import json
    from contextlib import nullcontext
    from pathlib import Path
    from types import SimpleNamespace
    from unittest.mock import Mock
    from _backend_isolation import backend_imports

    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
    with backend_imports(Path(__file__).resolve().parents[1] / "pacer/backend"):
        from core.auto_trainer import ordinary_career_start as route
        from core.auto_trainer import support_selection as selection
        from core.autonomous_training import plant_support

        cache = dict(verified=True, signature=json.dumps(OPTIONS, sort_keys=True))
        config = SimpleNamespace(**OPTIONS, setup_reference_dir=None)
        session = SimpleNamespace(config=config, data=dict(status="running", support_filter_cache=cache),
                                  remaining_resources=lambda: {}, save=lambda: None)
        with patch.object(plant_support, "validate", return_value=dict(OPTIONS)):
            prep = selection.SupportPreparation(config, api=plant_support, ocr=object(), filter_cache=cache)
        ready = frame()
        cooling = frame(ready=False)
        frames = Mock()
        frames.connect.return_value = frames.tap.return_value = True

        def screenshot(path):
            # A successful refresh can return the identical empty page.
            frames.image = ready if frames.screenshot.call_count % 2 else cooling
            Path(path).write_bytes(cv2.imencode(".png", frames.image)[1].tobytes())
            return frames.image

        def perceptor(path, support_preparation, **kwargs):
            return support_preparation.analyze(frames.image, EMPTY, source=path)

        frames.screenshot.side_effect = screenshot
        clock = [0.]

        def sleep(seconds):
            clock[0] += seconds

        with patch.object(route, "ExecutionFrames", return_value=frames), \
                patch.object(route, "target_from_profile", return_value=None), \
                patch.object(route, "input_guard", return_value=nullcontext()), \
                patch.object(selection, "SupportPreparation", return_value=prep):
            restart = route.OrdinaryStartRoute(session, adb_factory=lambda _: None,
                                            perceptor=perceptor, clock=lambda: clock[0], sleep=sleep)
            result = restart(SimpleNamespace(), tmp_path / "setup", start_phase="setup")
        assert result["reason"] == "requested_borrow_card_not_found"
        assert prep.context["support_refreshes"] == 16
        assert frames.tap.call_count == 16
        assert all(call.args == (652, 1005) for call in frames.tap.call_args_list)
        frames.swipe.assert_not_called()
