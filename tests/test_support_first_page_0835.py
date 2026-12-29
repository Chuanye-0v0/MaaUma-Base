"""Only a present, verified friend row can bypass setting the filter."""
import importlib.util
import json
from pathlib import Path
import sys
import time
from unittest.mock import Mock

import numpy as np
import pytest
from _backend_isolation import backend_imports


ROOT = Path(__file__).resolve().parents[1]
PACER = ROOT / "pacer/backend"
DAILY = [ROOT / "backend", PACER / "bridges/skills/backend"]
OPTIONS = dict(support_deck=3, borrow_card_id=30188, borrow_min_level=45, borrow_min_break=3)
TARGET = dict(card_id=30188, level=45, limit_break=3)
TITLE = dict(text="选择好友协助卡", confidence=1, bbox=[210, 36, 540, 83])
SETTINGS = dict(text="等级", confidence=1, bbox=[420, 1060, 470, 1108])


def friends(api, monkeypatch, *cards):
    frame = np.full((1280, 720, 3), 240, dtype=np.uint8)
    for i in range(len(cards)):
        y = 217 + i * 175
        frame[y:y+159, 25:679] = 255
    monkeypatch.setattr(api, "card_details", lambda image, box, *a, **kw: dict(cards[(box[1]-210)//175]))
    return frame


@pytest.fixture(scope="module", params=[PACER, *DAILY])
def support(request):
    # Pacer's package import can resolve the bridge first. Its career selector
    # loads its own leaf by path, so exercise all three sources independently.
    path = request.param / "core/autonomous_training/plant_support.py"
    spec = importlib.util.spec_from_file_location("_first_page_support", path)
    api = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(api)
    return api


def test_visible_target_wins_in_list_order_and_is_checked_on_return(support, monkeypatch):
    ctx = dict(mode="start", support_options=OPTIONS)
    image = friends(support, monkeypatch, TARGET, dict(TARGET, level=44), TARGET, dict(TARGET, level=50))
    duplicate = dict(text="协助卡重复", confidence=1, bbox=[48, 210, 155, 228])
    shown = {}
    support.enrich(shown, image, [TITLE, SETTINGS, duplicate], ctx)
    assert "support_settings" in shown["actions"]
    assert support.choose(shown, ctx) == "support_select_friend"
    assert shown["actions"]["support_select_friend"]["card"] == shown["support_rows"][2]
    support.authorize("support_select_friend", shown, ctx)
    with pytest.raises(RuntimeError, match="support_action_not_current"):
        support.authorize("support_settings", shown, ctx)
    after = dict(page="support_deck", support_deck_index=3, support_full=True, owned_support_full=True)
    with pytest.raises(RuntimeError, match="borrowed_support_unverified"):
        support.after_action("support_select_friend", shown, dict(after, borrowed_support=dict(TARGET, level=40)), dict(ctx))
    after["borrowed_support"] = TARGET
    support.after_action("support_select_friend", shown, after, ctx)
    assert support.choose(after, ctx) == "continue_support"
    assert "support_filters_applied" not in ctx


@pytest.mark.parametrize("changes", [
    {"card_id": 30173}, {"level": 44}, {"level": None}, {"limit_break": 2},
    {"limit_break": None}, {"selectable": False},
])
def test_nonmatching_or_disabled_row_retains_filter_path(support, changes):
    card = {**TARGET, "selectable": True, **changes}
    obs = dict(page="support_friend", actions={"support_settings": {}, "support_select_friend": {"card": card}})
    ctx = dict(mode="start", support_options=OPTIONS)
    assert support.choose(obs, ctx) == "support_settings"
    with pytest.raises(RuntimeError):
        support.authorize("support_select_friend", obs, ctx)
    obs["actions"].pop("support_select_friend")
    ctx["support_filters_applied"] = True
    obs.update(support_rows=[card], support_list_bottom=False)
    assert support.choose(obs, ctx) == "support_scroll"


def test_ordinary_career_rechecks_first_page_with_or_without_cache(monkeypatch):
    with backend_imports(PACER, ("core", "desktop", "scripts", "config", "_cut_d1_plant_support")):
        from core.auto_trainer import cut_support_selection as selector
        from core.career_runtime.support import SupportRequest, prepare_support, advance_support
        monkeypatch.setenv("UMA_CUT_PORTABLE_ROOT", str(PACER))
        api = selector.support_api()
        assert Path(api.__file__).resolve() == PACER / "core/autonomous_training/plant_support.py"
        monkeypatch.setattr(api, "catalog", lambda: {30188: dict(type="friend", rarity="SSR")})
        image = friends(api, monkeypatch, TARGET)
        for cache in ({}, dict(verified=True, signature=json.dumps(OPTIONS, sort_keys=True))):
            prep = prepare_support(SupportRequest(**OPTIONS), {"support_filter_cache": cache}, ocr=object())
            result = advance_support(prep, image, [TITLE])
            assert result["support_action"] == "support_select_friend"
            assert result["center"] == prep.last_observed["actions"]["support_select_friend"]["point"]
            prep.submitted(result["support_action"])
            assert advance_support(prep, image, [TITLE])["state"] == "wait"
            assert bool(cache) == prep.reused_filters
        unspecified = prepare_support(SupportRequest(support_deck=3), {}, ocr=object())
        assert advance_support(unspecified, image, [TITLE]) is None


@pytest.mark.parametrize("root", DAILY)
@pytest.mark.parametrize("appears", [True, False])
def test_daily_fresh_frame_changed_before_tap(root, appears, tmp_path, monkeypatch):
    with backend_imports(root):
        sys.path.insert(1, str(PACER))
        monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
        monkeypatch.setenv("UMA_ADB_PORT", "65535")
        from core.autonomous_training import live, runner
        d = live.AutonomousDevice.__new__(live.AutonomousDevice)
        d.context = dict(mode="start", support_options=OPTIONS)
        d.endpoint = "127.0.0.1:65535"
        d.output_dir = tmp_path
        d.command = Mock()
        fresh = dict(page="support_friend", actions={"support_settings": dict(point=[450, 1090])},
                     frame_sha256="a"*64, endpoint=d.endpoint, captured_monotonic=time.monotonic())
        if appears:
            fresh["actions"]["support_select_friend"] = dict(point=[89, 314], card=dict(TARGET, selectable=True))
        d.capture = Mock(return_value=fresh)
        old, new = "support_settings", "support_select_friend"
        if not appears:
            old, new = new, old
        receipt = d.step(old)
        assert receipt["performed"] is False and receipt["execution_status"] == "not_executed"
        assert runner.choose_action("start", receipt["observation"], d.context) == new
        assert not d.command.called and not d.context.get("support_filter_open")


@pytest.fixture
def card_art(support):
    root = Path(support.__file__).resolve().parents[2]
    with backend_imports(root, ("core", "desktop", "scripts", "config", "_main_core_support_library_art_matcher")):
        from core.support_library.art_matcher import CardArtMatcher
        rng = np.random.default_rng(835)
        yield CardArtMatcher, {k: rng.integers(60, 196, (128, 96, 3), dtype=np.uint8)
                               for k in (20015, 30241)}


@pytest.mark.parametrize("target", [20015, 30241])
def test_recover_ribbon_only_on_friend_slot(support, card_art, target, monkeypatch):
    cls, references = card_art
    art = cls(references)
    monkeypatch.setattr(support, "matcher", lambda: art)
    card = references[target]
    assert art.match_friend_slot(card) == art.match(card)
    crop = card.copy()
    crop[86:98] = 0
    # Obscure four extra rows outside the new band so Pacer's older,
    # stricter event-bonus matcher cannot satisfy this test by itself.
    crop[32:36] = 0
    box = (0, 0, 96, 128)
    assert support.card_details(crop, box, [])["card_id"] is None
    result = support.card_details(crop, box, [], friend_slot=True)
    assert result["card_id"] == target
    assert result["match"]["reason"] == "matched_friend_artwork_above_ribbon"
    assert result["level"] is None and not support.matches(result, dict(borrow_card_id=target))
    token = dict(text="等级50", confidence=.99, bbox=[60, 99, 94, 112])
    result = support.card_details(crop, box, [token], friend_slot=True)
    assert support.matches(result, dict(borrow_card_id=target, borrow_min_level=50))
    assert not support.matches(result, dict(borrow_card_id=30188))


def test_friend_slot_preserves_ambiguous_and_conflicting_candidates(card_art):
    cls, references = card_art
    image = references[20015]
    ambiguous = cls({20015: image, 30241: image.copy()})
    assert ambiguous.match_friend_slot(image).reason == "ambiguous_artwork"
    crop = image.copy()
    crop[86:98] = crop[32:36] = 0
    assert ambiguous.match_friend_slot(crop).card_id is None
    # A different card leads on the full band, but the unoccluded pixels
    # match 20015 perfectly. A change of leader must not authorize it.
    references[30241][86:94] = 0
    art = cls(references)
    original = art.match(crop)
    assert original.reason == "low_similarity" and original.candidates[0][0] == 30241
    assert art.match_friend_slot(crop) == original
    assert art.match_friend_slot(np.zeros_like(image)).reason == "no_artwork_detail"
