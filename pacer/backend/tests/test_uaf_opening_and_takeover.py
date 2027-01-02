"""Regression tests for UAF opening auto-tab, modal dismissal, deck lock, and in-career takeover."""
from __future__ import annotations

import os
from pathlib import Path
from types import SimpleNamespace
import sys

import cv2
import numpy as np
import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))

from core.career_runtime.flow import NEXT_HANDLER
from core.career_runtime.screen import Hold, Page
from core.uaf_cn.opening import final_trainee_matches, setup_action
from core.uaf_cn.pilot import Pilot, skip_button_state


def _env_path(name: str) -> Path:
    val = os.environ.get(name, "").strip()
    return Path(val) if val else Path("__missing_fixture__")


RUN_FRAMES = _env_path("UMA_UAF_FIXTURE_FRAMES")
QIBAO_FINAL = _env_path("UMA_UAF_QIBAO_FINAL")
DOUBLE_SKIP_FRAME = _env_path("UMA_UAF_DOUBLE_SKIP_FRAME")
BORROW_FINAL = _env_path("UMA_UAF_BORROW_FINAL")
AUTO_PLAN_HOLD = _env_path("UMA_UAF_AUTO_PLAN_HOLD")
RUN1_DIR = _env_path("UMA_UAF_RUN1_DIR")
EVENTS_JSON = _env_path("UMA_UAF_EVENTS_JSON")
CARD_DB = BACKEND / "data" / "uaf" / "cardDB.json"

LOCKED_DECK = [
    {"card_id": 30028, "limit_break": 4},
    {"card_id": 30016, "limit_break": 4},
    {"card_id": 30154, "limit_break": 0},
    {"card_id": 30141, "limit_break": 4},
    {"card_id": 30005, "limit_break": 4},
    {"card_id": 30188, "limit_break": 4},
]


class FakeLog:
    def __init__(self, tmp_path: Path):
        self.shots = tmp_path
        self.events = []

    def shot(self, im, name):
        return f"{name}.jpg"

    def event(self, kind, **payload):
        self.events.append((kind, payload))

    def wait(self, seconds):
        pass

    def check(self):
        pass

    def save(self, name, data):
        pass


class FakePolicy:
    def __init__(self):
        import json
        self.forecast = SimpleNamespace(cards=json.loads(CARD_DB.read_text(encoding="utf-8-sig")))


@pytest.fixture(scope="module")
def vision():
    pytest.importorskip("rapidocr_onnxruntime")
    from core.uaf_cn.vision import Vision
    return Vision([], CARD_DB)


def _make_pilot(tmp_path: Path, vision=None, *, plan=None, state=None):
    p = Pilot.__new__(Pilot)
    p.assets = CARD_DB.parent
    p.eyes = vision if vision is not None else SimpleNamespace(
        bind_deck=lambda *a, **k: None,
        scan=lambda im: {"tokens": []},
        engine=None,
    )
    p.log = FakeLog(tmp_path)
    p.policy = FakePolicy()
    p.plan = plan or {
        "uma_id": 103202,
        "name": "爱丽速子",
        "outfit": "Lunatic Lab",
        "select_variant": True,
        "borrow_card_id": 30188,
        "borrow_min_level": 1,
        "borrow_min_break": 0,
        "owned_ids": [],
        "tp_limit": 30,
        "deck": [],
    }
    p.state = state if state is not None else {
        "entered": False,
        "entry_pending": False,
        "turn": 0,
        "actions": [],
    }
    p.support = None
    p.prev = None
    p.repeats = 0
    p.unchanged_story = 0
    p.taps = []
    p.dev = SimpleNamespace(tap=lambda purpose, x, y: p.taps.append((purpose, (x, y))))
    p.save = lambda **updates: p.state.update(updates)
    return p


def _page(vision: Vision, path: Path) -> Page:
    im = cv2.imread(str(path))
    assert im is not None, f"missing fixture frame: {path}"
    return Page(im, vision.scan(im))


@pytest.mark.skipif(not (RUN_FRAMES / "000017-hold.jpg").is_file(), reason="fixture missing")
def test_auto_final_switches_to_normal_career(tmp_path, vision):
    pilot = _make_pilot(tmp_path, vision)
    page = _page(vision, RUN_FRAMES / "000017-hold.jpg")
    assert pilot.entry(page, allow_start=True) is True
    assert pilot.taps == [("setup-switch-normal-career", (190, 215))]


@pytest.mark.skipif(not (RUN_FRAMES / "000007-hold.jpg").is_file(), reason="fixture missing")
def test_race_plan_modal_closes_cleanly(tmp_path, vision):
    pilot = _make_pilot(tmp_path, vision)
    page = _page(vision, RUN_FRAMES / "000007-hold.jpg")
    assert pilot.entry(page, allow_start=True) is True
    assert len(pilot.taps) == 1
    assert pilot.taps[0][0] == "setup-close-auto-plan"


@pytest.mark.skipif(not (RUN_FRAMES / "000001-hold.jpg").is_file(), reason="fixture missing")
def test_deck_page_locks_without_retreating_to_trainee_select(tmp_path, vision):
    pilot = _make_pilot(tmp_path, vision)
    page = _page(vision, RUN_FRAMES / "000001-hold.jpg")
    action = pilot.verified_deck_action(page)
    assert action == ("review-deck", (386, 1080))
    assert len(pilot.state["locked_deck"]) == 6
    assert pilot.state["locked_deck"][5]["card_id"] == 30188


@pytest.mark.skipif(not QIBAO_FINAL.is_file(), reason="fixture missing")
def test_final_trainee_matches_and_sets_verified_variant(tmp_path, vision):
    page = _page(vision, QIBAO_FINAL)
    good_plan = {"uma_id": 110001, "name": "菱奇宝", "outfit": "奇迹装点！", "select_variant": True, "tp_limit": 30}
    wrong_outfit = {"uma_id": 110002, "name": "菱奇宝", "outfit": "其他衣装", "select_variant": True, "tp_limit": 30}
    wrong_name = {"uma_id": 103202, "name": "爱丽速子", "outfit": "Lunatic Lab", "select_variant": True, "tp_limit": 30}
    assert final_trainee_matches(page, good_plan) is True
    assert final_trainee_matches(page, wrong_outfit) is False
    assert final_trainee_matches(page, wrong_name) is False

    pilot = _make_pilot(
        tmp_path,
        vision,
        plan=good_plan,
        state={"entered": False, "entry_pending": False, "locked_deck": LOCKED_DECK, "checked_deck": True, "turn": 0, "actions": []},
    )
    # Without prior verified_variant, entry sets it on 最终确认 and stops at final confirmation (allow_start=False).
    with pytest.raises(Hold, match="等待开始本局"):
        pilot.entry(page, allow_start=False)
    assert pilot.state["verified_variant"] == 110001


@pytest.mark.skipif(not (RUN_FRAMES / "000018-hold.jpg").is_file(), reason="fixture missing")
def test_in_career_home_adopted_and_turn_synced(tmp_path, vision):
    pilot = _make_pilot(
        tmp_path,
        vision,
        state={"entered": False, "entry_pending": False, "locked_deck": LOCKED_DECK, "checked_deck": True, "turn": 0, "actions": []},
    )
    page = _page(vision, RUN_FRAMES / "000018-hold.jpg")
    assert pilot._opening(page) is NEXT_HANDLER
    assert pilot.state["entered"] is True
    assert pilot.state["verified_variant"] == 103202
    # Turn 0 stays 0, and mid-career sync at turn 5 succeeds without discontinuity error.
    pilot._settle_turn(0)
    assert pilot.state["turn"] == 0
    pilot._settle_turn(5)
    assert pilot.state["turn"] == 5


@pytest.mark.skipif(not (RUN_FRAMES / "000090-hold.jpg").is_file(), reason="fixture missing")
def test_skip_button_state_and_story_upgrade(tmp_path, vision):
    single_im = cv2.imread(str(RUN_FRAMES / "000090-hold.jpg"))
    assert skip_button_state(single_im) == "single"
    pilot = _make_pilot(tmp_path, vision)
    single_page = Page(single_im, vision.scan(single_im))
    assert pilot.story(single_page) is True
    assert pilot.taps == [("skip-to-double", (256, 1248))]

    if DOUBLE_SKIP_FRAME.is_file():
        double_im = cv2.imread(str(DOUBLE_SKIP_FRAME))
        assert skip_button_state(double_im) == "double"
        pilot.taps.clear()
        double_page = Page(double_im, vision.scan(double_im))
        assert pilot.story(double_page) is False
        assert pilot.taps == []


@pytest.mark.skipif(not (RUN_FRAMES / "000090-hold.jpg").is_file(), reason="fixture missing")
def test_consecutive_single_option_prompts_do_not_false_halt(tmp_path, vision):
    im = cv2.imread(str(RUN_FRAMES / "000090-hold.jpg"))
    base_info = vision.scan(im)
    pilot = _make_pilot(tmp_path, vision)
    for line in ("啊？！不行不行，不能给你", "嗯？都留岐小姐……？", "我在，那个，呃……"):
        info = dict(base_info)
        tokens = [t for t in base_info.get("tokens", []) if not (880 <= (t.get("bbox") or [0, 0, 0, 0])[1] <= 1140)]
        tokens.append({"text": line, "confidence": 0.99, "bbox": [80, 960, 420, 1000]})
        info["tokens"] = tokens
        page = Page(im, info)
        assert pilot.handle_options(page) is True
    assert len(pilot.taps) == 3
    assert len({p for p, _ in pilot.taps}) == 3


@pytest.mark.skipif(not (RUN_FRAMES / "000122-hold.jpg").is_file(), reason="fixture missing")
def test_single_button_debut_rank_next(tmp_path, vision):
    pilot = _make_pilot(
        tmp_path,
        vision,
        state={
            "entered": True,
            "turn": 11,
            "pending": {"turn": 11, "action": "race:goal"},
            "race": {"turn": 11, "name": None, "goal": True, "phase": "result", "scroll": 0},
        },
    )
    page = _page(vision, RUN_FRAMES / "000122-hold.jpg")
    assert pilot.race_screen(page) is True
    assert pilot.taps[0][0] == "rank-next"
    assert pilot.state["race"]["phase"] == "ranked"


def test_landscape_skip_action_concert_and_modals():
    import numpy as np
    from core.career_runtime.device import landscape_skip_action

    rng = np.random.default_rng(7)
    live_bg = rng.integers(40, 200, (720, 1280, 3), dtype=np.uint8)

    # 1. Hidden HUD -> wake overlay
    assert landscape_skip_action(live_bg, []) == ("landscape-wake-hud", (200, 180))

    # 2. Bottom-right [≡] disk visible -> open menu drawer
    hud_frame = live_bg.copy()
    cv2.circle(hud_frame, (1212, 658), 36, (250, 250, 250), -1)
    assert landscape_skip_action(hud_frame, []) == ("landscape-open-menu", (1212, 656))

    # 3. Tall white skip drawer open -> click top [跳过] slot
    drawer_frame = live_bg.copy()
    drawer_frame[339:640, 1177:1247] = (250, 250, 250)
    assert landscape_skip_action(drawer_frame, []) == ("landscape-menu-skip", (1212, 395))

    # 4. OCR menu tokens -> exact [跳过] token center
    menu_tokens = [
        {"text": "拍摄", "confidence": 0.99, "bbox": [1190, 62, 1235, 87]},
        {"text": "跳过", "confidence": 0.99, "bbox": [1195, 406, 1233, 428]},
        {"text": "旋转屏幕", "confidence": 0.99, "bbox": [1182, 497, 1245, 517]},
    ]
    assert landscape_skip_action(live_bg, menu_tokens) == ("landscape-menu-skip", (1214, 417))

    # 5. [跳过确认] dialog -> confirm button
    confirm_tokens = [
        {"text": "跳过确认", "confidence": 0.995, "bbox": [576, 114, 706, 152]},
        {"text": "即将跳过演出", "confidence": 0.991, "bbox": [567, 251, 713, 281]},
        {"text": "取消", "confidence": 0.997, "bbox": [441, 536, 522, 574]},
        {"text": "确定", "confidence": 0.999, "bbox": [754, 531, 847, 582]},
    ]
    assert landscape_skip_action(live_bg, confirm_tokens) == ("landscape-skip-confirm", (800, 556))

    # 6. [获得歌曲] dialog -> close button
    unlock_tokens = [
        {"text": "获得歌曲", "confidence": 0.99, "bbox": [576, 114, 706, 152]},
        {"text": "关闭", "confidence": 0.99, "bbox": [580, 530, 700, 580]},
    ]
    assert landscape_skip_action(live_bg, unlock_tokens) == ("landscape-close-unlock", (640, 555))

    # 7. Dark transition -> wait without tapping
    assert landscape_skip_action(np.zeros((720, 1280, 3), dtype=np.uint8), []) == ("landscape-wait", None)

    # 8. Unrecognized dialog with 确定 -> fail-closed
    assert landscape_skip_action(
        live_bg, [{"text": "确定", "confidence": 0.99, "bbox": [750, 530, 845, 580]}]
    ) == (None, None)


def test_ura_manual_handoff_dates_map_to_turns_72_to_77():
    from core.career_runtime.services import date_for_turn, freeze_services

    frozen = freeze_services({
        "manual_handoff": {
            "dates": [
                {"year_index": 4, "month": 1, "half": "first", "enabled": True},
                {"year_index": 4, "month": 3, "half": "second", "enabled": True},
            ]
        }
    })
    assert frozen["pause_turns"] == [72, 77]
    assert date_for_turn(72) == {"year_index": 4, "month": 1, "half": "first"}
    assert date_for_turn(77) == {"year_index": 4, "month": 3, "half": "second"}


def test_discarded_flag_marks_run_finished(tmp_path):
    import json
    from core.career_runtime.series import unfinished

    run = tmp_path / "16384-20261225-000000-000"
    run.mkdir()
    (run / "state.json").write_text(json.dumps({"done": False}), encoding="utf-8")
    assert unfinished(run) is True
    (run / "discarded.flag").write_text("2026-12-25T19:50:00", encoding="utf-8")
    assert unfinished(run) is False


BORROW_FINAL = _env_path("UMA_UAF_BORROW_FINAL")


@pytest.mark.skipif(not BORROW_FINAL.is_file(), reason="fixture missing")
def test_borrowed_parent_final_confirmation_ready_to_spend(vision):
    from core.career_runtime.portrait import opening_tp_cost
    from core.uaf_cn.opening import ready_to_spend

    page = _page(vision, BORROW_FINAL)
    assert opening_tp_cost(page) == 15
    assert ready_to_spend(page, {"name": "爱丽速子", "tp_limit": 30}) is True


def _synth_page(tokens, *, fill=None):
    import numpy as np
    im = np.zeros((1280, 720, 3), dtype=np.uint8)
    if fill:
        for (x0, y0, x1, y1), bgr in fill:
            im[y0:y1, x0:x1] = bgr
    return Page(im, {"tokens": tokens})


def _tok(text, x0, y0, x1, y1, conf=0.99):
    return {"text": text, "confidence": conf, "bbox": [x0, y0, x1, y1]}


@pytest.mark.skipif(not AUTO_PLAN_HOLD.is_file(), reason="fixture missing")
def test_auto_plan_modal_dismissed_in_route_and_entry_pending(tmp_path, vision):
    page = _page(vision, AUTO_PLAN_HOLD)
    pilot_route = _make_pilot(
        tmp_path,
        vision,
        state={"entered": True, "entry_pending": False, "locked_deck": LOCKED_DECK, "turn": 0, "actions": []},
    )
    assert pilot_route.route(page) is True
    assert len(pilot_route.taps) == 1
    assert pilot_route.taps[0][0] == "cancel-auto-plan"

    pilot_entry = _make_pilot(
        tmp_path,
        vision,
        state={"entered": False, "entry_pending": True, "locked_deck": LOCKED_DECK, "turn": 0, "actions": []},
    )
    assert pilot_entry.entry(page, allow_start=True) is True
    assert pilot_entry.state["entered"] is True
    assert pilot_entry.state["entry_pending"] is False
    assert pilot_entry.taps[0][0] == "setup-cancel-auto-plan"


def test_adopt_active_career_recovers_sibling_deck(tmp_path):
    import json

    runs = tmp_path / "runs"
    old_run = runs / "16384-20261225-190000-001"
    cur_run = runs / "16384-20261225-200000-002"
    old_run.mkdir(parents=True)
    cur_run.mkdir(parents=True)
    (old_run / "state.json").write_text(
        json.dumps({
            "scenario": "uaf",
            "entered": True,
            "done": False,
            "verified_variant": 103202,
            "locked_deck": LOCKED_DECK,
            "turn": 77, "manual_handoff": True, "finishing": True,
            "wins": [15, 14, 14, 13, 13], "wins_by_color": [[5, 5, 5]],
            "outings": 5, "unlocked": True, "ryoka_contacted": True,
            "bonds": {"30188":100}, "stats": [1200]*5, "stat_caps":[1700]*5,
            "tracked_grid": [[90]*5 for _ in range(3)], "race_streak": 6,
        }),
        encoding="utf-8",
    )
    pilot = _make_pilot(tmp_path)
    pilot.log.root = cur_run
    pilot.dev = SimpleNamespace(serial="127.0.0.1:16384", tap=lambda p, x, y: pilot.taps.append((p, (x, y))))
    pilot.plan = dict(pilot.plan, borrow_card_id=0, owned_ids=[])
    assert pilot.adopt_active_career(_synth_page([])) is True
    assert pilot.state["entered"] is True
    assert pilot.state["locked_deck"] == LOCKED_DECK
    assert not pilot.state.get("wins") and not pilot.state.get("outings")
    for key in ("unlocked","ryoka_contacted","wins_by_color","bonds","stat_caps","tracked_grid","stats","race_streak"):
        assert not pilot.state.get(key)


def test_current_resume_preserves_only_current_observations(tmp_path):
    pilot=_make_pilot(tmp_path)
    pilot.state.update(locked_deck=LOCKED_DECK, turn=40, entered=False,
                       wins=[15,13], outings=2, unlocked=True, bonds={"30188":59})
    assert pilot.adopt_active_career(_synth_page([]))
    assert pilot.state["wins"]==[15,13] and pilot.state["outings"]==2
    assert pilot.state["bonds"]=={"30188":59} and pilot.state["turn"]==40
    assert not pilot.taps


def test_ryoka_outing_and_consecutive_race_sync_from_game(tmp_path):
    pilot = _make_pilot(
        tmp_path,
        state={"entered": True, "turn": 15, "outings": 1, "outing_requested": 15, "actions": []},
    )
    outing_page = Page(
        _synth_page([]).im,
        {
            "tokens": [
                _tok("外出", 270, 300, 390, 350),
                _tok("事件进度", 120, 420, 260, 455),
                _tok("都留岐凉花", 150, 440, 320, 475),
            ],
            "fields": {"凉花已完成次数": 2, "凉花可选节点": 3},
        },
    )
    assert pilot.route(outing_page) is True
    assert pilot.state["outings"] == 2
    assert pilot.state["outing_next"] == 3
    assert pilot.taps[0][0] == "select-ryoka"

    race_plan = {
        "uma_id": 103202,
        "name": "爱丽速子",
        "outfit": "Lunatic Lab",
        "goals": [11],
        "schedule": {"22": "race.1022.junior.12.first"},
        "deck": [],
    }
    pilot_race = _make_pilot(
        tmp_path,
        plan=race_plan,
        state={
            "entered": True,
            "turn": 22,
            "race_streak": 0,
            "race": {"turn": 22, "name": "朝日杯未来锦标赛", "goal": False, "phase": "menu", "scroll": 0},
            "actions": [],
        },
    )
    consec_page = _synth_page(
        [
            _tok("连续参赛", 280, 360, 440, 410),
            _tok("连续参赛次数将达到3次", 140, 560, 560, 610),
            _tok("可能导致干劲低下", 180, 630, 520, 680),
            _tok("取消", 140, 810, 260, 860),
            _tok("确定", 460, 810, 580, 860),
        ],
        fill=[((440, 800, 600, 870), (40, 220, 120))],
    )
    assert pilot_race.race_screen(consec_page) is True
    assert pilot_race.state["race_streak"] == 2
    assert pilot_race.state["race"]["streak_ack"] is True
    assert pilot_race.taps[0][0] == "planned-consecutive"


@pytest.mark.skipif(not (RUN_FRAMES / "000122-hold.jpg").is_file(), reason="fixture missing")
def test_post_race_rank_next_works_when_ranked_or_race_none(tmp_path, vision):
    page = _page(vision, RUN_FRAMES / "000122-hold.jpg")
    for race_state in (
        None,
        {"turn": 11, "name": None, "goal": True, "phase": "ranked", "scroll": 0},
    ):
        pilot = _make_pilot(
            tmp_path,
            vision,
            state={"entered": True, "turn": 11, "race": race_state, "actions": []},
        )
        assert pilot.race_screen(page) is True
        assert pilot.taps[0][0] == "rank-next"

    retry_modal = _synth_page([
        _tok("取消", 140, 810, 260, 860),
        _tok("使用闹钟", 440, 600, 580, 650),
        _tok("重新挑战", 440, 810, 580, 860),
    ])
    pilot_retry = _make_pilot(tmp_path, vision, state={"entered": True, "turn": 11, "race": None, "actions": []})
    with pytest.raises(Hold, match="比赛重试页面"):
        pilot_retry.race_screen(retry_modal)


def test_block_regex_story_recharge_vs_store_and_network_hold(tmp_path):
    from core.career_runtime.portrait import Halt

    def _check_page(tokens):
        pilot = _make_pilot(
            tmp_path,
            state={"entered": True, "entry_pending": False, "locked_deck": LOCKED_DECK, "turn": 0, "actions": []},
        )
        pilot.dev = SimpleNamespace(capture=lambda wait=0.35: _synth_page([]).im)
        pilot.eyes = SimpleNamespace(scan=lambda im: {"tokens": tokens})
        return pilot.page()

    # Story bubble saying "给身体充值" must NOT Halt.
    p = _check_page([
        _tok("给身体充值一下!", 120, 960, 420, 1000),
        _tok("跳过", 180, 1220, 290, 1265),
    ])
    assert p is not None

    # Store dialog with "充值" (no story bar) MUST Halt.
    with pytest.raises(Halt):
        _check_page([_tok("充值", 280, 400, 440, 450)])

    # Network error raises screenshot-preserving Hold (not Halt).
    with pytest.raises(Hold, match="网络连接异常") as exc_info:
        _check_page([_tok("网络连接错误", 220, 520, 500, 580)])
    assert type(exc_info.value) is Hold


def test_finish_follow_trainer_and_centered_evolution_confirm(tmp_path):
    pilot = _make_pilot(
        tmp_path,
        state={
            "entered": True,
            "turn": 77,
            "finishing": True,
            "exit_training": True,
            "rating_seen": True,
            "factor_submitted": True,
            "actions": [],
        },
    )
    follow_page = _synth_page([
        _tok("关注训练员", 260, 390, 460, 440),
        _tok("取消", 140, 810, 260, 860),
    ])
    assert pilot.terminal(follow_page) is True
    assert pilot.taps[0][0] == "dismiss-follow-trainer"

    pilot_evo = _make_pilot(
        tmp_path,
        state={"entered": True, "turn": 77, "finishing": True, "exit_training": True, "actions": []},
    )
    evo_confirm = _synth_page(
        [
            _tok("技能进化确认", 240, 380, 480, 430),
            _tok("是否确定进化技能", 200, 620, 520, 670),
            _tok("确定", 460, 810, 580, 860),
        ],
        fill=[((440, 800, 600, 870), (40, 220, 120))],
    )
    assert pilot_evo.evolve(evo_confirm) is True
    assert pilot_evo.taps[0][0] == "evolution-submit"


def test_incremental_discipline_grid_skips_detail_and_catches_mismatch():
    import json
    from core.uaf_cn.training import candidate_discipline_grid, predict_next_grid, tabs_match_grid

    # Turn 0 initializes uniquely from [5, 5, 5].
    init = candidate_discipline_grid({"actions": []}, {"turn": 0, "totals": [5, 5, 5]})
    assert init == [[1, 1, 1, 1, 1]] * 3

    # Training step updates the right color row.
    after_train = predict_next_grid(init, {"index": 0, "option": {"color": 0, "disc": [6, 0, 4, 0, 4]}})
    assert after_train == [[7, 1, 5, 1, 5], [1, 1, 1, 1, 1], [1, 1, 1, 1, 1]]
    assert candidate_discipline_grid({"tracked_grid": after_train}, {"turn": 1, "totals": [19, 5, 5]}) == after_train

    # All-discipline +1 event (diffs == [5, 5, 5]) is handled cleanly.
    bumped = candidate_discipline_grid({"tracked_grid": after_train}, {"turn": 2, "totals": [24, 10, 10]})
    assert bumped == [[8, 2, 6, 2, 6], [2, 2, 2, 2, 2], [2, 2, 2, 2, 2]]

    # Mismatched HUD totals or tab level falls back to opening detail.
    assert candidate_discipline_grid({"tracked_grid": after_train}, {"turn": 1, "totals": [20, 5, 5]}) is None
    bad_tabs = [
        {"color": "blue", "level": 99},
        {"color": "yellow", "level": 1},
        {"color": "blue", "level": 5},
        {"color": "yellow", "level": 1},
        {"color": "blue", "level": 5},
    ]
    assert tabs_match_grid(bad_tabs, after_train) is False

    if RUN1_DIR.is_dir():
        boards = [json.loads(bp.read_bytes()) for bp in sorted(RUN1_DIR.glob("board-*.json"))]
        actions = {json.loads(ap.read_bytes())["turn"]: json.loads(ap.read_bytes())["action"] for ap in sorted(RUN1_DIR.glob("action-*.json"))}
        st = {"actions": [], "wins": []}
        skipped = 0
        last_b = None
        for b in boards:
            turn = b["board"]["turn"]
            real_grid = b["board"]["discipline_levels"]
            if last_b is not None:
                lturn = last_b["board"]["turn"]
                grid = st.get("tracked_grid")
                for tt in range(lturn, turn):
                    if actions.get(tt) == "ryoka_outing" and grid is not None:
                        grid = [[min(100, v + 1) for v in row] for row in grid]
                    elif tt == lturn and "train:" in actions.get(tt, "") and grid is not None:
                        grid = predict_next_grid(grid, last_b["decision"])
                st["tracked_grid"] = grid
            cand = candidate_discipline_grid(st, b["hud"])
            if cand is not None and tabs_match_grid(b["tabs"], cand):
                assert cand == real_grid, f"False match at T{turn}: {cand} != {real_grid}"
                skipped += 1
            st["tracked_grid"] = real_grid
            last_b = b
        assert skipped >= 49 and skipped <= len(boards)


def test_universal_post_race_branch_reward_and_event_cache(tmp_path):
    from core.uaf_cn.events import (
        _load_cached_event,
        _reward_text,
        _store_cached_event,
        local_effects,
        rank_effect,
        universal_event_effects,
    )

    assets = BACKEND / "data" / "uaf"
    # Universal post-race and fixed events
    assert universal_event_effects({"story_id": "501032708"}, "比赛胜利!", 2)[1] == "通用赛后事件"
    assert universal_event_effects({"story_id": "501032709"}, "赛事入围", 2)[1] == "通用赛后事件"
    assert universal_event_effects({"story_id": "501032710"}, "比赛落败", 2)[1] == "通用赛后事件"
    assert universal_event_effects({"story_id": "501032104"}, "夏季集训(第2年)期间", 2)[1] == "通用固定事件"
    assert universal_event_effects({"story_id": "501032102"}, "新年祈福", 3)[1] == "通用固定事件"

    # Multi-branch `di`, Ryoka `all_disc`, and `brf` resolve from local events.json when available
    import json
    events_json = BACKEND / "data" / "cn_uaf_end" / "events.json"
    if not events_json.is_file() and EVENTS_JSON.is_file():
        events_json = EVENTS_JSON
    if events_json.is_file():
        ev_rows = {
            str(r["story_id"]): r
            for r in json.loads(events_json.read_bytes())["entries"]
        }
        plan = {"uma_id": 103202, "deck": [{"card_id": 30161}, {"card_id": 30188}]}
        assets = events_json.parents[1] / "uaf"
        assert len(local_effects(assets, ev_rows["830161001"], plan, 2)) == 2
        assert len(local_effects(assets, ev_rows["809044007"], plan, 2)) == 2
        assert len(local_effects(assets, ev_rows["501032801"], plan, 2)) == 2
        # `se` (status effect) still returns empty so it safely inspects in-game on first encounter
        assert _reward_text(ev_rows["501032800"]["options"][0]["reference_effects"]) == ""

    assert rank_effect("全部竞技等级+1 体力+50", 4, 50, [1.0] * 5) > rank_effect("体力+50", 4, 50, [1.0] * 5)

    # Learned cache persists and reloads cleanly
    _store_cached_event(tmp_path, "103202:501032800:2", ["速度+10", "体力+10"])
    assert _load_cached_event({}, tmp_path, "103202:501032800:2", 2) == ["速度+10", "体力+10"]


def _opening_screen(*labels, selected=None):
    import numpy as np
    im=np.zeros((1280,720,3),dtype=np.uint8)
    if selected:
        left=10 if selected=="normal" else 365
        im[192:240,left:left+337]=(21,210,103)
    return Page(im,dict(tokens=[dict(text=label,confidence=.99,bbox=[x-20,y-12,x+20,y+12])
                                for label,x,y in labels]))


def _auto_confirmation():
    return _opening_screen(("最终确认",361,68),("U.A.F. Ready GO!",255,134),
                           ("普通养成",187,220),("自主训练养成",536,221),
                           ("自主训练养成开始！",524,1211),selected="auto")


def test_plan_prompt_before_uaf_final_does_not_adopt_a_career(tmp_path):
    from core.career_runtime.flow import REOBSERVE
    from core.uaf_cn.opening import ready_to_spend
    pilot=_make_pilot(tmp_path)
    pilot.state.update(locked_deck=LOCKED_DECK,checked_deck=True,verified_variant=103202)
    pilot.allow_start=True
    prompt=_opening_screen(("读取确认",357,356),("我的参赛计划",345,516),("取消",204,839))
    plan=_opening_screen(("参赛计划",365,66),("我的参赛计划",341,1068),("关闭",358,1201))
    for page in (prompt,plan,_auto_confirmation()):
        assert pilot._opening(page) is REOBSERVE
        assert not pilot.state["entered"] and not pilot.state["entry_pending"]
    assert [a[0] for a in pilot.taps]==["setup-cancel-auto-plan","setup-close-auto-plan","setup-switch-normal-career"]
    assert not ready_to_spend(_auto_confirmation(),pilot.plan)


def test_restore_only_unspent_turn_zero_from_auto_confirmation(tmp_path):
    from core.career_runtime.flow import REOBSERVE
    pilot=_make_pilot(tmp_path)
    pilot.allow_start=True
    pilot.state.update(entered=True,locked_deck=LOCKED_DECK,checked_deck=True,verified_variant=103202)
    assert pilot._opening(_auto_confirmation()) is REOBSERVE
    assert pilot.taps==[("setup-switch-normal-career",(190,215))]
    assert not pilot.state["entered"] and not pilot.state.get("verified_variant")
    for marker in ({"turn":1},{"spent_tp":15},{"opening":"confirmed"},{"entry_pending":True},
                   {"pending":{"action":"train"}},{"actions":[1]},{"done":True}):
        old=_make_pilot(tmp_path)
        old.state.update(entered=True,**marker)
        assert old._opening(_auto_confirmation()) is NEXT_HANDLER
        assert old.state["entered"] and not old.taps


def test_normal_and_other_scenario_are_not_switched():
    from core.uaf_cn.opening import normal_tab_action
    assert not normal_tab_action(_opening_screen(("最终确认",361,68),("运动员闪耀",235,135),
        ("普通养成",187,220),("自主训练养成",536,221),selected="normal"))
    assert not normal_tab_action(_opening_screen(("最终确认",361,68),("凯旋门",235,135),
        ("普通养成",187,220),("自主训练养成开始！",524,1211),selected="auto"))


@pytest.mark.parametrize('option,expected', [(None,True),(1,True),(2,False)])
def test_ryoka_unlock_persists_actual_event_choice(tmp_path,monkeypatch,option,expected):
    from core.uaf_cn import events, policy
    p=_make_pilot(tmp_path)
    sid='809044004'
    if option:
        p.plan['event_choices']={sid:option}
    page=_opening_screen(('射中的是……',200,256),('攻击BOSS!',304,718),
                         ('去帮都留岐凉花恢复',304,818),('选项效果',281,990))
    monkeypatch.setattr(events,'button_points',lambda _: [(360,718),(360,818)])
    monkeypatch.setattr(events,'lookup',lambda *a: {'story_id':sid})
    assert p.handle_options(page)
    assert p.taps[-1][1]==(360,718 if expected else 818)
    assert policy.ryoka_available(p.state,dict(turn=34,friend_badge=False)) is expected
    assert not p.state.get('outings')
    p.state.clear()
    def failed(*args,**kwargs):
        raise Hold('input failed')
    p.tap=failed
    with pytest.raises(Hold):
        p.handle_options(page)
    assert not p.state.get('unlocked')


@pytest.mark.parametrize('turn', [34,35,40])
@pytest.mark.parametrize('card_id', [10104,30188])
def test_ryoka_history_beats_missing_badge_but_not_the_actual_list(turn,card_id):
    from core.uaf_cn.policy import assemble_board,ryoka_available
    plan=dict(uma_id=103202,mode='parent',goals=[],schedule={},deck=[dict(card_id=card_id)])
    hud=dict(turn=turn,vital=12,max_vital=113,stats=[620,500,450,399,480,500],
             mood=5,consultation_remaining=1,heat_remaining=[0,0,1],friend_badge=False)
    tabs=[dict(slot=i,color='blue',risk=65,gain=[0]*6,level_gain=2,stats=hud['stats'],
               cards=[],consults=1) for i in range(5)]
    def board(**state):
        return assemble_board(plan,state,hud,tabs,[[40]*5 for _ in range(3)])
    for state in [dict(unlocked=True),dict(outings=1),dict(outings=4,unlocked=False)]:
        b=board(**state)
        assert b['ryoka_unlocked'] and b['legal_controls']['outing']
        assert not b['legal_controls']['rest'] and not hud['friend_badge']
    assert not board(ryoka_contacted=True)['legal_controls']['outing']
    assert not board(outings=1,no_friend_outing_turn=turn)['legal_controls']['outing']
    assert board(outings=1,no_friend_outing_turn=turn-1)['legal_controls']['outing']
    assert not board(outings=5,unlocked=True)['legal_controls']['outing']
    for camp in (36,37,38,39,60,61,62,63):
        assert not ryoka_available(dict(outings=2),dict(turn=camp,friend_badge=True))
    hud['friend_badge']=True
    assert board()['legal_controls']['outing']
    plan['deck']=[dict(card_id=30001)]
    assert not board(outings=1)['legal_controls']['outing']


def test_ryoka_complete_list_closes_and_persists_fifth(tmp_path):
    pilot=_make_pilot(tmp_path, state={"entered":True,"turn":35,"outings":4,"outing_requested":35,"actions":[]})
    menu=_opening_screen(("外出",360,310),("都留岐凉花",220,401),("事件进度",237,449),("取消",360,1100))
    menu.info["fields"]={"凉花已完成次数":5}
    assert pilot.route(menu)
    assert pilot.state['outings']==5 and pilot.state['outing_requested'] is None
    assert pilot.taps==[('outing-list-cancel',(360,1100))]


@pytest.mark.parametrize('cid', [10104, 30188])
@pytest.mark.parametrize('slot', [0, 5])
def test_ryoka_normal_lock_and_unlock_after_missed_option_word(tmp_path, monkeypatch, cid, slot):
    from core.uaf_cn import events, policy
    from core.uaf_cn.presets import confirmed_team
    from core.uaf_cn.vision import Vision
    pilot = _make_pilot(tmp_path)
    ids = [c['card_id'] for c in LOCKED_DECK[:5]]
    ids.insert(slot, cid)
    pilot.plan.update(owned_ids=ids[:5], borrow_card_id=ids[5], mode='regular')
    rows = [dict(slot=i, card_id=n, level=30, limit_break=4, match={'status':'matched'})
            for i,n in enumerate(ids)]
    team = confirmed_team(rows, pilot.plan, pilot.policy.forecast.cards)
    pilot.eyes = Vision.__new__(Vision)
    pilot.bind_team(team)
    pilot.state.update(locked_deck=team, turn=26, mood=5, hp=100)
    assert pilot.eyes.matcher.gallery.cards[slot].char_ids == (9044,)
    # Supply a matched portrait in the selected preview. The first contact
    # is distinct from unlocking the outing chain.
    pilot.plan.update(goals=[], schedule={})
    hud = dict(turn=26,vital=100,max_vital=100,mood=5,stats=[620,515,405,300,470,920],
               heat_remaining=[0]*3,consultation_remaining=2)
    tabs = [dict(slot=i,color='blue',risk=0,consults=2,gain=[2]*6,level_gain=6,
                 stats=hud['stats'],cards=[]) for i in range(5)]
    tabs[0]['cards'] = [dict(card_id=cid,card_slot=slot,bond_estimate=62,hint=False,shining=False)]
    board = policy.assemble_board(pilot.plan,pilot.state,hud,tabs,[[19]*5 for _ in range(3)])
    pilot.wait_preview = lambda *a,**k: (None, tabs[0])
    pilot.execute_choice(dict(board=board,tabs=tabs,decision=dict(index=0,action='train:0')), tabs[0])
    assert pilot.state['ryoka_contacted'] and not board['legal_controls']['outing']
    assert not policy.ryoka_available(pilot.state, dict(turn=26))
    pilot.policy.profile = {}
    pilot.log.root = tmp_path/'run'
    monkeypatch.setattr(events, 'button_points', lambda _: [(360,718),(360,818)])
    monkeypatch.setattr(events, 'vitality', lambda _: (100,100,None))
    def event(story):
        monkeypatch.setattr(events, 'lookup', lambda *_: dict(story_id=story, options=['体力+15','速度+40']))
        return pilot.handle_options(_opening_screen(('攻击B0SS!',302,718),('去帮都留岐凉花恢复',302,818),
                                                    ('选项效果',281,990)))
    assert event('809044001') and not pilot.state.get('unlocked')
    assert event('809044004') and pilot.taps[-1][1] == (360,718)
    assert policy.ryoka_available(pilot.state, dict(turn=27,friend_badge=False))


@pytest.mark.parametrize('name', ['都留岐凉花','都留岐涼花'])
def test_ryoka_takeover_resyncs_live_five_arrows(tmp_path, name):
    from core.uaf_capture.cn_probe import analyze_frame
    pilot = _make_pilot(tmp_path)
    pilot.state.update(entered=True, turn=26, observed_only=True, unlocked=True, outing_requested=26)
    menu = _opening_screen(('外出',360,310),(name,220,401),('事件进度',261,449),('取消',360,1100))
    for i in range(5):
        arrow = np.array([[0,-17],[22,-17],[35,0],[22,17],[0,17],[10,0]], np.int32)
        cv2.fillPoly(menu.im,[arrow+[430+i*48,449]],(255,153,63) if i<2 else (195,195,195))
    parsed = analyze_frame(menu.im, cached_tokens=menu.info['tokens'])
    assert parsed['fields']['凉花已完成次数'] == 2
    assert pilot.route(Page(menu.im,parsed))
    assert pilot.state['outings'] == 2 and pilot.state['outing_next'] == 3
    assert pilot.taps == [('select-ryoka',(311,450))]


@pytest.mark.parametrize('defect', ['wrong_name','wrong_row','missing_fields','bad_arrow',
                                    'boolean_arrow','ordinary_confirm'])
def test_ryoka_rejection_blocks_only_this_turn(tmp_path, defect):
    from core.uaf_cn.policy import ryoka_available
    pilot = _make_pilot(tmp_path)
    pilot.state.update(entered=True,turn=26,observed_only=True,unlocked=True,outing_requested=26)
    menu = _opening_screen(('外出',360,310),('其他友人' if defect=='wrong_name' else '都留岐凉花',
                            220,675 if defect=='wrong_row' else 401),('事件进度',261,449),('取消',360,1100))
    if defect != 'missing_fields':
        node = True if defect=='boolean_arrow' else 2 if defect=='bad_arrow' else 1
        menu.info['fields'] = {'凉花已完成次数':0, '凉花可选节点':node}
    if defect=='ordinary_confirm':
        menu = _opening_screen(('外出确认',360,310),('是否外出',330,520),
                               ('消耗回合数',300,585),('取消',202,835))
        menu.im[800:865,431:611] = (20,219,112)
    assert pilot.route(menu)
    assert [t[0] for t in pilot.taps] == ['outing-cancel' if defect=='ordinary_confirm' else 'outing-list-cancel']
    assert not pilot.state.get('pending') and pilot.state['outing_requested'] is None
    assert not ryoka_available(pilot.state, dict(turn=26, friend_badge=True))
    assert ryoka_available(pilot.state, dict(turn=27, friend_badge=False))


@pytest.mark.parametrize('change', [dict(outing_requested=25), dict(no_friend_outing_turn=26),
                                    dict(pending=dict(turn=26,action='rest'))])
def test_ryoka_stale_or_unowned_list_never_selects(tmp_path, change):
    pilot = _make_pilot(tmp_path)
    pilot.state.update(entered=True,turn=26,observed_only=True,unlocked=True,outing_requested=26)
    pilot.state.update(change)
    menu = _opening_screen(('外出',360,310),('都留岐凉花',220,401),('事件进度',261,449))
    menu.info['fields'] = {'凉花已完成次数':0, '凉花可选节点':1}
    with pytest.raises(Hold):
        pilot.route(menu)
    assert not pilot.taps and not pilot.state.get('outing_next')


def test_ryoka_partial_confirmation_never_picks_underlying_row(tmp_path):
    pilot = _make_pilot(tmp_path)
    pilot.state.update(entered=True,turn=26,observed_only=True,unlocked=True,outing_requested=26)
    page = _opening_screen(('外出确认',360,310),('外出',360,330),('都留岐凉花',220,401),('事件进度',261,449))
    page.info['fields'] = {'凉花已完成次数':0, '凉花可选节点':1}
    assert pilot.route(page)
    assert not pilot.taps and not pilot.state.get('pending')


def test_ryoka_badge_alone_is_not_an_outing_request(tmp_path):
    from core.uaf_cn.vision import _friend_badge, _pink_blobs
    pilot = _make_pilot(tmp_path)
    pilot.state.update(entered=True,turn=26,observed_only=True)
    page = _opening_screen(('养成',55,26),('训练',355,1000),('技能',585,1000),
                           ('外出',275,1155),('比赛',615,1140))
    cv2.circle(page.im,(330,1080),19,(100,10,235),-1)
    cv2.circle(page.im,(330,1080),10,(255,255,255),-1)
    assert _friend_badge(page.im, _pink_blobs(page.im))
    with pytest.raises(Hold):
        pilot.rest_or_out(page,26,'outing')
    assert not pilot.taps


@pytest.mark.parametrize('change', [dict(outing_requested=25), dict(outing_next=2),
                                    dict(pending=dict(turn=25,action='ryoka_outing')),
                                    dict(pending=dict(turn=26,action='rest'))])
def test_ryoka_confirm_requires_owned_node_and_turn(tmp_path, change):
    pilot = _make_pilot(tmp_path)
    pilot.state.update(entered=True,turn=26,outing_requested=26,outing_next=1,
                       pending=dict(turn=26,action='ryoka_outing'))
    pilot.state.update(change)
    confirm = _opening_screen(('外出确认',360,310),('是否外出',330,520),('消耗回合数',300,585))
    confirm.im[800:865,431:611] = (20,219,112)
    with pytest.raises(Hold):
        pilot.route(confirm)
    assert not pilot.taps


def test_ryoka_button_labels_honor_override_even_when_title_missing(tmp_path,monkeypatch):
    from core.uaf_cn import events
    pilot = _make_pilot(tmp_path)
    pilot.plan['event_choices'] = {'809044004':2}
    monkeypatch.setattr(events, 'lookup', lambda *_:None)
    monkeypatch.setattr(events, 'button_points', lambda _: [(360,718),(360,818)])
    page = _opening_screen(('攻击BOSS!',302,718),('去帮都留岐凉花恢复',302,818),('选项效果',281,990))
    assert pilot.handle_options(page)
    assert pilot.taps[-1][1] == (360,818) and not pilot.state.get('unlocked')


@pytest.mark.parametrize('confirmed', [True,False])
def test_ryoka_observe_cannot_erase_unlock_or_persist_badge(tmp_path, confirmed):
    pilot = _make_pilot(tmp_path)
    pilot.plan.update(deck=LOCKED_DECK, mode='regular', goals=[], schedule={})
    pilot.state.update(entered=True, turn=26, unlocked=confirmed, no_friend_outing_turn=26)
    stats=[620,515,405,300,470,920]
    hud=dict(turn=26,date='test',stats=stats,vital=24,max_vital=100,mood=5,
             friend_badge=True,heat_remaining=[0]*3,consultation_remaining=2)
    pilot.read_detail=lambda _: [[19]*5 for _ in range(3)]
    pilot.gather=lambda *a,**k: ([dict(slot=i,color='blue',risk=39,gain=[2]*6,
                                      level_gain=6,cards=[],stats=stats) for i in range(5)],None)
    def decide(board, wins):
        key='ryoka_outing' if board['legal_controls']['outing'] else 'rest'
        return dict(raw_action=key, action=key)
    pilot.policy.decide=decide
    assert pilot.observe(hud)[0]['decision']['action']=='rest'
    assert pilot.state['unlocked'] is confirmed
    pilot.state.update(turn=27)
    action=pilot.observe(dict(hud,turn=27,friend_badge=False))[0]['decision']['action']
    assert action == ('ryoka_outing' if confirmed else 'rest')


def test_ryoka_transient_list_after_confirm_never_repeats_turn(tmp_path):
    pilot=_make_pilot(tmp_path, state={"entered":True,"turn":35,"outings":0,"outing_requested":35,"actions":[]})
    menu=_opening_screen(("外出",360,310),("都留岐凉花",220,401),("事件进度",237,449))
    menu.info["fields"]={"凉花已完成次数":0,"凉花可选节点":1}
    confirm=_opening_screen(("外出确认",345,318),("是否外出",276,520),("消耗回合数",277,585))
    confirm.im[800:865,431:611]=(20,219,112)
    for frame in (menu,menu,confirm,confirm,menu,menu):
        assert pilot.route(frame) is True
    assert pilot.state["pending"]=={"turn":35,"action":"ryoka_outing"}
    assert [item[0] for item in pilot.taps]==["select-ryoka","outing-confirm"]
    again=_make_pilot(tmp_path,state=dict(pilot.state))
    for frame in (menu,confirm,menu):
        assert again.route(frame)
    assert not again.taps
    again.log.root=tmp_path
    again._settle_turn(36)
    again._settle_turn(36)
    assert again.state['outings']==1 and len(again.state['actions'])==1
    assert again.state['pending'] is None and 'outing_confirmed_turn' not in again.state


def test_turn_41_can_go_out_before_header_finishes_fading(tmp_path):
    from core.uaf_cn.pilot import home_visible
    pilot=_make_pilot(tmp_path)
    pilot.state.update(entered=True,turn=40)
    menu=[("还剩",81,53),("经典级9月上半月",241,54),("休息",119,1016),
          ("训练",360,1017),("技能",603,1018),("医务室",98,1157),("外出",276,1156),
          ("商量",442,1156),("比赛",605,1159)]
    assert home_visible(_opening_screen(*menu))
    assert not home_visible(_opening_screen(*menu,("取消",360,900)))
    assert not home_visible(_opening_screen(*menu[:6]))
    pilot.page=lambda *_:_opening_screen(*menu)
    pilot.rest_or_out(_opening_screen(*menu[:2]),40,"outing")
    assert pilot.taps==[("outing-menu",(279,1122))]
    assert pilot.state["outing_requested"]==40 and not pilot.state.get("pending")
    with pytest.raises(Hold):
        pilot.rest_or_out(_opening_screen(*menu,("外出确认",350,560)),40,"outing")
    assert len(pilot.taps)==1


def test_race_menu_transition_does_not_read_training_hud_or_reconfirm(tmp_path):
    from core.career_runtime.flow import REOBSERVE
    pilot=_make_pilot(tmp_path,state={"turn":45,"entered":True,"actions":[],
        "race":{"turn":45,"name":"英里冠军赛","streak_ack":True,"phase":"menu","scroll":0}})
    pilot.idle=0
    pilot.until_home=False
    menu=_opening_screen(("养成",66,33),("训练",360,1017),("技能",603,1018),("比赛",605,1159))
    warning=_opening_screen(("连续参赛",360,407))
    races=_opening_screen(("赛事一览",86,28),("参赛",360,1082),("英里冠军赛",136,943))
    for frame in (warning,menu,menu):
        assert pilot._active_turn(frame) is REOBSERVE
    assert pilot._active_turn(races) is NEXT_HANDLER
    assert not pilot.taps
    assert pilot.race_screen(races)
    assert pilot.taps==[("select-planned",(136,943))]
    assert not pilot.state.get("pending")


def _consult_panels(tmp_path,monkeypatch):
    from core.uaf_cn import training
    pilot=_make_pilot(tmp_path)
    pilot.state.update(entered=True,turn=49)
    before=["yellow","blue","yellow","blue","blue"]
    after=["yellow"]*5
    train=_opening_screen(("训练",46,22),("返回",88,1232),("失败率",584,932))
    train.im[680:728,18:140]=(12,163,251)
    menu=_opening_screen(("商量",360,55),("更换",320,992))
    preview=_opening_screen(("商量",360,55),("更换",320,992),("确定",520,1183))
    confirm=_opening_screen(("商量内容确认",353,409),("进行商量",511,923))
    pilot.eyes.hud=lambda im,**k:{"turn":49}
    pilot.eyes.preview=lambda im,slot,**k:{"colors":before,"consults":3}
    monkeypatch.setattr(training,"selected_slot",lambda *a:4)
    monkeypatch.setattr(training,"bright_green",lambda im,x,y:im is preview.im or im is confirm.im)
    monkeypatch.setattr(training,"dialog_colors",lambda im,y:before if y in (370,475) else after)
    return pilot,before,after,train,menu,preview,confirm


@pytest.mark.parametrize("old_frames,opens",[(0,1),(1,1),(2,2)])
def test_consult_waits_for_navigation_and_never_resends_confirmation(tmp_path,monkeypatch,old_frames,opens):
    pilot,before,after,train,menu,preview,confirm=_consult_panels(tmp_path,monkeypatch)
    pages=iter([train]*old_frames+[menu,menu,preview,preview,confirm])
    pilot.page=lambda *_:next(pages)
    pilot.dev.capture=lambda *_:train.im
    pilot.wait_preview=lambda *a,**k:(train.im,{"colors":after,"consults":2})
    changed=pilot.change_once(49,before,after,3,"blue","yellow")
    assert changed["consults"]==2 and pilot.state["converted_turn"]==49
    assert [x for x,_ in pilot.taps]==(["consult-open","consult-open-retry"][:opens]+
        ["convert-blue","consult-review","consult-confirm"])


def test_consult_never_reopens_on_different_turn_count_colors_or_modal(tmp_path,monkeypatch):
    pilot,before,after,train,menu,preview,confirm=_consult_panels(tmp_path,monkeypatch)
    assert pilot._same_consult_entry(train,49,before,3)
    assert not pilot._same_consult_entry(train,49,before,2)
    assert not pilot._same_consult_entry(train,49,after,3)
    assert not pilot._same_consult_entry(train,48,before,3)
    pilot.eyes.hud=lambda *a,**k:{"turn":50}
    assert not pilot._same_consult_entry(train,49,before,3)
    for screen in (train,confirm,menu,_opening_screen(("取消",365,996))):
        pilot.taps.clear()
        pilot.prev=None
        pilot.page=lambda *_:screen
        with pytest.raises(Hold):
            pilot.change_once(49,after,before,3,"blue","yellow")
        assert pilot.taps==[("consult-open",(86,709))]
        assert not pilot.state.get("conversion")


def test_consult_never_submits_changed_colors_after_preview(tmp_path,monkeypatch):
    from core.uaf_cn import training
    pilot,before,after,train,menu,preview,confirm=_consult_panels(tmp_path,monkeypatch)
    pages=iter([menu,preview])
    pilot.page=lambda *_:next(pages,confirm)
    monkeypatch.setattr(training,"dialog_colors",lambda im,y:after if y==612 else before)
    with pytest.raises(Hold,match="确认页"):
        pilot.change_once(49,before,after,3,"blue","yellow")
    assert [x for x,_ in pilot.taps]==["consult-open","convert-blue","consult-review"]
    assert not pilot.state.get("conversion")


def test_consult_level_sparkle_uses_verified_peer_labels_only():
    from core.uaf_cn.training import peer_level_evidence, tabs_match_grid
    colors=["yellow","blue","yellow","blue","blue"]
    tabs=[dict(slot=i,color=c,level=None) for i,c in enumerate(colors)]
    current=dict(tabs[4],selected=True,colors=colors)
    grid=[[1,65,1,54,34],[1]*5,[36,1,24,1,1]]
    def read(im,boxes,threshold):
        assert [b[1] for b in boxes]==[1020,1004,1020,1004]
        assert threshold>=.8
        return ["LV36","LV65","LV24","LV54"]
    peers=peer_level_evidence(SimpleNamespace(read=read),None,tabs,current)
    assert peers=={0:36,1:65,2:24,3:54} and all(t["level"] is None for t in tabs)
    check=[dict(t,level=peers.get(i)) for i,t in enumerate(tabs)]
    assert tabs_match_grid(check,grid)
    check[2]["level"]=33
    assert not tabs_match_grid(check,grid)
    eyes=SimpleNamespace(read=lambda *a:["LV00","LV101","LV2X","54"])
    assert peer_level_evidence(eyes,None,tabs,current)=={}
    tabs[0]["level"]=44
    assert peer_level_evidence(SimpleNamespace(read=lambda *a:["LV65","LV24","LV54"]),
                               None,tabs,current)=={1:65,2:24,3:54}
    assert tabs[0]["level"]==44
    assert peer_level_evidence(eyes,None,tabs,dict(current,selected=False))=={}


def test_mile_south_cup_review_checks_grade_and_unique_course(tmp_path):
    pilot=_make_pilot(tmp_path)
    pilot.state.update(turn=66,entered=True)
    race=dict(turn=66,phase='ready',name='英里冠军南部杯')
    pilot.plan.update(schedule={"66":"race.1110.senior.10.first"})
    logo=[("GI",65,390),("英里冠军",363,496),("南都杯",394,571)]
    screen=_opening_screen(*logo,("盛冈泥地1600米",180,686))
    def readings(values):
        results=iter(values)
        def read(im,boxes,confidence):
            if boxes[0][0]==195:
                assert confidence>=.90
                return [next(results)]*len(boxes)
            return [""]*len(boxes)
        return read
    pilot.eyes.read=readings(["南部杯","南都杯","南部杯"])
    assert pilot.confirmed_race_title(screen,race)
    pilot.eyes.read=readings(["南部杯","南都杯","","南都杯"])
    assert pilot.confirmed_race_title(screen,race)
    ambiguous=_opening_screen(*logo,("盛冈泥地1600米",180,686),("中山草地1600米",188,702))
    assert not pilot.confirmed_race_title(ambiguous,race)
    pilot.eyes.read=readings([])
    for wrong in ("盛冈草地1600米","盛冈泥地1800米","中山泥地1600米"):
        assert not pilot.confirmed_race_title(_opening_screen(*logo,(wrong,180,686)),race)
    assert not pilot.confirmed_race_title(screen,dict(race,turn=65))
    assert not pilot.confirmed_race_title(screen,dict(race,phase='submitted'))
    assert not pilot.confirmed_race_title(screen,dict(race,name='英里冠军赛'))

def test_after_start_fade_waits_without_another_tp_or_setup_input(tmp_path):
    from core.career_runtime.flow import REOBSERVE
    pilot = _make_pilot(tmp_path)
    pilot.idle = 0
    pilot.allow_start = True
    pilot.state.update(checked_deck=True, spent_tp=15, entry_pending=True, locked_deck=LOCKED_DECK)
    fade = _opening_screen(("币、训练值开始养成？",360,1017),("主页",360,1250),("返回",96,1082))
    assert pilot._opening(fade) is REOBSERVE
    assert pilot.idle == 1 and pilot.state["entry_pending"] and pilot.state["spent_tp"] == 15
    pilot.idle = 5
    with pytest.raises(Hold, match="已经提交"):
        pilot._opening(fade)
    pilot.idle = 0
    problem = _opening_screen(("购买",310,555),("主页",360,1250))
    with pytest.raises(Hold, match="已经提交"):
        pilot._opening(problem)
    assert not pilot.taps


def test_intro_double_triangle_skip_and_no_blind_tap(tmp_path):
    import numpy as np
    from core.career_runtime.flow import REOBSERVE
    pilot = _make_pilot(tmp_path)
    pilot.idle = 0
    pilot.allow_start = True
    pilot.state.update(entry_pending=True,checked_deck=True,locked_deck=LOCKED_DECK,spent_tp=15)
    page = _opening_screen(("@Sonon Elfie",200,885),("都留岐凉花",201,1006))
    cv2.circle(page.im,(650,1215),37,(255,255,255),-1)
    assert not pilot.movie_skip(page)
    for dx in (634,646):
        cv2.fillConvexPoly(page.im,np.array([[dx,1200],[dx+12,1215],[dx,1230]],np.int32),(22,71,141))
    cv2.rectangle(page.im,(658,1200),(665,1230),(22,71,141),-1)
    assert pilot._opening(page) is REOBSERVE
    assert pilot._opening(page) is REOBSERVE
    assert pilot.taps == [("film-control",(650,1215))]
    assert pilot.state["entry_pending"] and pilot.state["spent_tp"] == 15
    for extra in ("取消","购买","主页","选项效果"):
        blocked = _opening_screen((extra,315,780))
        blocked.im[:] = page.im
        fresh = _make_pilot(tmp_path)
        fresh.state.update(entry_pending=True,spent_tp=15,checked_deck=True)
        assert not fresh.movie_skip(blocked)
        assert not fresh.taps
    assert not _make_pilot(tmp_path).movie_skip(page)


@pytest.mark.parametrize("x,y", [(650,1215),(656,1216),(643,1208),(665,1220)])
def test_intro_icon_tracks_visible_glyph_after_slow_start(tmp_path,x,y):
    from core.career_runtime.flow import REOBSERVE
    actor=_make_pilot(tmp_path)
    actor.idle=0
    actor.allow_start=True
    actor.state.update(checked_deck=True, spent_tp=15, entry_pending=True, locked_deck=LOCKED_DECK)
    video=_opening_screen(("@Sonon Elfie",214,886),("【U.A.F.】终于开赛啦!!!!",234,938))
    for _ in range(8):
        assert actor._opening(video) is REOBSERVE
    assert actor.taps==[]
    cv2.circle(video.im, (x,y), 37, (255,255,255), -1)
    for dx in (x-16,x-4):
        cv2.fillConvexPoly(video.im,np.array([[dx,y-15],[dx+12,y],[dx,y+15]],np.int32),(22,71,141))
    cv2.rectangle(video.im,(x+8,y-15),(x+15,y+15),(22,71,141),-1)
    for _ in range(8):
        assert actor._opening(video) is REOBSERVE
    assert actor.taps==[("film-control",(x,y))]
    dialog=_opening_screen(("缩短事件设置",360,327),("缩短所有事件",239,573),("确定",361,902))
    dialog.im[540:602,43:91]=(78,211,88)
    dialog.im[874:946,231:482]=(78,211,88)
    assert actor._opening(dialog) is NEXT_HANDLER and actor.story(dialog)
    assert actor.taps==[("film-control",(x,y)),("shorten-ok",(360,920))]
    assert actor.state["entered"] and not actor.state["entry_pending"] and actor.state["spent_tp"]==15


def test_first_intro_skip_after_initial_wait_uses_actual_offset(tmp_path):
    actor=_make_pilot(tmp_path)
    actor.idle=5
    actor.allow_start=True
    actor.state.update(checked_deck=True,spent_tp=15,entry_pending=True,locked_deck=LOCKED_DECK)
    video=_opening_screen(("艾尔菲",618,49),("@Sonon Elfie",214,886))
    cv2.circle(video.im,(656,1216),37,(255,255,255),-1)
    for dx in (640,652):
        cv2.fillConvexPoly(video.im,np.array([[dx,1201],[dx+12,1216],[dx,1231]],np.int32),(22,71,141))
    cv2.rectangle(video.im,(664,1201),(671,1231),(22,71,141),-1)
    actor._opening(video)
    assert actor.taps==[('film-control',(656,1216))]


@pytest.mark.parametrize("accept_y,skip_y", [(717,829),(829,717)])
def test_uaf_tutorial_uses_decline_label_before_reward_scoring(tmp_path,accept_y,skip_y):
    from core.career_runtime.flow import REOBSERVE
    pilot=_make_pilot(tmp_path)
    pilot.state.update(checked_deck=True,locked_deck=LOCKED_DECK,spent_tp=15,entry_pending=True)
    pilot.idle=5
    pilot.allow_start=True
    page=_opening_screen(("新手教程",174,222),("U.A.F. Ready GO!",245,260),
                         ("听取说明",180,accept_y),("不听取说明",192,skip_y),("跳过",244,1243))
    # Reaching the offer is sufficient to finish the introduction.
    assert pilot._opening(page) is NEXT_HANDLER
    assert pilot.state["entered"] and not pilot.state["entry_pending"]
    assert pilot.route(page)
    assert pilot.taps==[("tutorial-decline",(192,skip_y))]
    assert pilot.route(page)
    assert len(pilot.taps)==1 and pilot.state["spent_tp"]==15
    assert not pilot.state.get("pending")


def test_tutorial_handoff_without_top_title_and_after_topic_selection(tmp_path):
    pilot=_make_pilot(tmp_path)
    pilot.state.update(entered=True)
    pair=_opening_screen(("听取说明",182,717),("不听取说明",196,829),("记录",552,1224))
    assert pilot.route(pair)
    topic=_opening_screen(("新手教程",163,215),("了解养成目标",189,491),
                          ("了解竞技项目",171,607),("不需要了",176,838),("跳过",238,1245))
    assert pilot.route(topic)
    assert pilot.taps==[("tutorial-decline",(196,829)),("tutorial-end",(176,838))]


def test_tutorial_cannot_select_unrelated_dialog_or_text(tmp_path):
    from core.career_runtime.choices import tutorial_navigation
    for labels in [
        [("不需要了",182,829),("跳过",211,1247)],
        [("是否听取说明？",142,933),("记录",571,1247)],
        [("不听取说明",180,831),("选项效果",632,920),("记录",551,1245)],
        [("新手教程",171,217),("听取说明",188,716),("不听取说明",194,828),("购买",507,1065)],
        [("新手教程",171,217),("听取说明",188,716),("不听取说明",194,828),("取消",100,1080)],
    ]:
        assert tutorial_navigation(_opening_screen(*labels)) is None


def test_missing_cards_can_continue_from_home_without_start_or_tp(tmp_path,monkeypatch):
    pilot=_make_pilot(tmp_path)
    pilot.allow_start=True
    monkeypatch.setattr(pilot, "_recover_sibling_deck",lambda:(None,None))
    page=_opening_screen(("养成",51,27),("经典级",221,53),("7月上半月",292,53),
                         ("训练",352,1014),("技能",601,1017),("比赛",574,1154))
    assert pilot._opening(page) is NEXT_HANDLER
    assert pilot.state["entered"] and not pilot.state["entry_pending"]
    assert pilot.state["observed_only"] and pilot.plan["deck"]==[]
    assert not pilot.state.get("locked_deck") and not pilot.taps
    pilot._settle_turn(36)
    assert pilot.state["turn"]==36 and not pilot.state["actions"]


def test_adopt_final_confirmation_keeps_manual_end(tmp_path,monkeypatch):
    pilot=_make_pilot(tmp_path)
    pilot.allow_start=True
    pilot.plan["finish"]="manual"
    monkeypatch.setattr(pilot, "_recover_sibling_deck",lambda:(None,None))
    page=_opening_screen(("养成结束确认",320,48),("养成结束",505,1050))
    assert pilot._opening(page) is NEXT_HANDLER
    assert pilot.state["turn"]==77 and pilot.can_finish()
    with pytest.raises(Hold,match="手动学技"):
        pilot.terminal(page)
    assert not pilot.taps and not pilot.state.get("pending")


def test_real_south_cup_title_stroke_and_course_match(tmp_path):
    pilot=_make_pilot(tmp_path)
    pilot.state.update(turn=66,entered=True)
    race=dict(turn=66,phase="ready",name="英里冠军南部杯")
    pilot.plan.update(schedule={"66":"race.1110.senior.10.first"})
    pilot.eyes.read=lambda im,crops,threshold:[""]*len(crops)
    for label in ("一南部杯","图案不清"):
        q=_opening_screen(("GI",70,387),("英里冠军",364,491),(label,348,565),("盛冈泥地1600米(英里)逆",188,682))
        assert pilot.confirmed_race_title(q,race)
    badge=_opening_screen(("盛冈泥地1600米",188,682))
    assert not pilot.confirmed_race_title(badge,race)
    badge.im[368:415,8:133]=(219,123,57)
    assert pilot.confirmed_race_title(badge,race)
    badge.labels.append(("GII",70,387))
    assert not pilot.confirmed_race_title(badge,race)
    wrong=_opening_screen(("GI",70,387),("英里冠军",364,491),("一南部杯",348,565),("京都泥地1600米(英里)逆",188,682))
    assert not pilot.confirmed_race_title(wrong,race)


def test_resumed_advanced_day_does_not_invent_settlements(tmp_path):
    from core.career_runtime.takeover import align_resume_day
    h=_make_pilot(tmp_path)
    h.state.update(turn=14,entered=True,actions=[{"turn":13,"action":"rest"}],tracked_grid=[[5]*5]*3,
                   pending={"turn":14,"action":"train:4"})
    h._align_resume=True
    align_resume_day(h,17,77)
    assert h.state["turn"]==17 and not h.state.get("pending")
    assert len(h.state["actions"])==1 and not h.state.get("tracked_grid")
    assert h.state["manual_intervals"][0]["previous_pending"]["turn"]==14
    align_resume_day(h,18,77)
    assert h.state["turn"]==17 and not h.taps


def test_resumed_single_step_confirmation_uses_regular_receipt(tmp_path):
    from core.career_runtime.takeover import align_resume_day
    h=_make_pilot(tmp_path)
    h.state.update(turn=14,entered=True,pending={"turn":14,"action":"rest"})
    h._align_resume=True
    align_resume_day(h,15,77)
    assert h.state["turn"]==14 and h.state.get("pending") and not h.taps



@pytest.mark.parametrize("serial",["127.0.0.1:16384","emulator-5554"])
def test_silent_state_confirms_same_transport_with_shell_probe(serial):
    from core.career_runtime.device import Device
    from unittest.mock import Mock
    dev=Device.__new__(Device)
    dev.serial=serial
    dev._run=Mock(side_effect=[b"",b""])
    dev.ensure_connected()
    assert [v.args for v in dev._run.call_args_list]==[("get-state",),("shell","true")]


def test_offline_never_accepted_and_silent_after_connect_is_checked():
    from core.career_runtime.device import Device
    from unittest.mock import Mock
    dev=Device.__new__(Device)
    dev.serial="127.0.0.1:16384"
    dev._run=Mock(side_effect=[b"offline", b"", b"  ", b""])
    dev.ensure_connected()
    assert [v.args for v in dev._run.call_args_list]==[("get-state",),("connect",dev.serial),("get-state",),("shell","true")]
    for state in [b"offline",b"unauthorized",b"recovery",b"not-device"]:
        dev._run=Mock(side_effect=[state,b"",state])
        with pytest.raises(Hold):dev.ensure_connected()
        assert dev._run.call_count==3
    dev.serial="emulator-5554"
    dev._run=Mock(side_effect=[b"",Hold("failed")])
    with pytest.raises(Hold):dev.ensure_connected()
    assert dev._run.call_count==2


def test_delayed_consult_tolerates_preview_and_confirm_lag(tmp_path,monkeypatch):
    pilot,before,after,train,menu,preview,confirm=_consult_panels(tmp_path,monkeypatch)
    pages=iter([menu]*7+[preview]*6+[confirm])
    pilot.page=lambda *_:next(pages)
    pilot.dev.capture=lambda *_:train.im
    pilot.wait_preview=lambda *a,**kw:(train.im,{"colors":after,"consults":2})
    assert pilot.change_once(49,before,after,3,"blue","yellow")["consults"]==2
    assert [x for x,_ in pilot.taps]==["consult-open","convert-blue","consult-review","consult-confirm"]



def test_uaf_takeover_from_free_factor_carousel_is_picker_only(tmp_path,monkeypatch):
    from core.career_runtime import factors
    from core.career_runtime.flow import NEXT_HANDLER
    pilot=_make_pilot(tmp_path)
    pilot.plan["factor_plan"]={"factor_profile":{"name":"白因子"},"rerolls":0}
    p=_opening_screen(("选择因子",354,55),("新因子2",350,148),("请选择希望获得的因子",362,1072),("确定因子",361,1176))
    records=[]
    monkeypatch.setattr(factors,"execute_factors",lambda runner:records.append(runner.state.copy()) or True)
    assert pilot._opening(p) is NEXT_HANDLER
    assert pilot.terminal(p)
    assert len(records)==1 and records[0]["picker_only"] and records[0]["finishing"]
    assert not pilot.taps and not records[0].get("rating_seen") and not records[0].get("exit_training")

def _delayed_preview_host(monkeypatch, page, sequence, *, failed_reads=0):
    from unittest.mock import Mock
    from core.uaf_cn import training
    host=Pilot.__new__(Pilot)
    host.state=dict(turn=49,pending=None)
    host.tap=Mock()
    host.log=Mock()
    host.page=Mock(return_value=page)
    host.dev=SimpleNamespace(capture=Mock(return_value=page.im))
    ready=dict(slot=1,risk=0,gain=[20,0,0,0,0],level_gain=3)
    host.eyes=SimpleNamespace(preview=Mock(side_effect=[None]*failed_reads+[ready]*12))
    monkeypatch.setattr(training,"selected_slot",Mock(side_effect=sequence))
    return host


def _preview_home(*extra):
    labels=[("养成",48,24),("训练",359,1016),("技能",602,1016),("比赛",605,1158),
            ("休息",119,1017),("外出",275,1154),("商量",443,1156),*extra]
    return Page(np.zeros((1280,720,3),np.uint8),dict(tokens=[
        dict(text=t,bbox=[x-12,y-9,x+12,y+9],confidence=.99) for t,x,y in labels]))


def test_preview_retry_only_reopens_unchanged_uaf_home(monkeypatch):
    h=_delayed_preview_host(monkeypatch,_preview_home(),[None]*4+[1]*6)
    _,tab=h.wait_preview(wait=.44)
    assert tab['risk']==0
    assert h.tap.call_count==1 and h.tap.call_args.args==('train-menu-retry',(359,1016))
    assert not h.state['pending']


def test_preview_retry_waits_on_transition_without_tapping(monkeypatch):
    h=_delayed_preview_host(monkeypatch,_preview_home(('取消',206,918)),[None]*5+[1]*4)
    assert h.wait_preview()[1]['slot']==1 and not h.tap.called
    h=_delayed_preview_host(monkeypatch,_preview_home(),[None]*14)
    with pytest.raises(Hold):
        h.wait_preview()
    assert h.tap.call_count==1
    h=_delayed_preview_host(monkeypatch,_preview_home(),[None]*14)
    h.state['pending']=dict(turn=49,action='train:1')
    with pytest.raises(Hold):
        h.wait_preview()
    assert not h.tap.called


def test_preview_retry_never_repeats_slot_or_submits_missing_risk(monkeypatch):
    h=_delayed_preview_host(monkeypatch,_preview_home(),[],failed_reads=5)
    assert h.wait_preview(1)[1]['risk']==0
    assert not h.tap.called and not h.page.called
    h=_delayed_preview_host(monkeypatch,_preview_home(),[],failed_reads=20)
    with pytest.raises(Hold):
        h.wait_preview(1)
    assert not h.tap.called and not h.page.called


def test_date_rollover_runs_before_uaf_opening(tmp_path):
    from core.career_runtime.modals import dismiss_date_change
    labels=[('日期变化',360,413),('日期发生了变化',360,641),('确定',360,834)]
    page=_opening_screen(*labels)
    page.im[796:872,220:502]=(30,215,118)
    h=_make_pilot(tmp_path)
    h.run_label=lambda:'test'
    h.page=lambda:page
    with pytest.raises(Hold,match='步数上限'):
        h.run(allow_start=True,max_steps=1)
    assert h.taps==[('resume-date-rollover',(360,834))]
    assert not h.state.get('entered') and not h.state.get('entry_pending')
    for extra in [('是否购买',320,695),('取消',230,820),('重新登录',360,534)]:
        wrong=_opening_screen(*labels,extra)
        wrong.im[:]=page.im
        assert not dismiss_date_change(h,wrong)
    assert not dismiss_date_change(h,_opening_screen(*labels))
    assert len(h.taps)==1


def test_rollover_route_only_owns_a_verified_transition(tmp_path,monkeypatch):
    from core.career_runtime.modals import dismiss_date_change
    from bridges.skills.backend.core import title_screen
    h=_make_pilot(tmp_path)
    title=_opening_screen(('Ver.2.6',100,35))
    monkeypatch.setattr(title_screen,'title_page',lambda im,tokens: {'point':[360,1080]} if im is title.im else None)
    assert not dismiss_date_change(h,title)
    date=_opening_screen(('日期变化',357,410),('日期发生了变化',362,620),('确定',360,836))
    date.im[793:868,220:502]=(30,215,118)
    assert dismiss_date_change(h,date)
    assert dismiss_date_change(h,_opening_screen(('健康游戏忠告',340,530)))
    assert dismiss_date_change(h,title)
    assert dismiss_date_change(h,title)
    for label in ['切换账号','选择账号','重新登录','请输入验证码','是否使用道具','购买确认']:
        assert not dismiss_date_change(h,_opening_screen((label,356,546),('确定',510,830)))
    assert dismiss_date_change(h,_opening_screen(('优俊月享',358,410),('取消',203,830),('购买',510,830)))
    assert dismiss_date_change(h,_opening_screen(('兑换积分到期通知',358,410),('关闭',201,833),('前往招募',510,830)))
    assert h.taps==[('resume-date-rollover',(360,836)),('rollover-title',(360,1080)),
                    ('rollover-cancel-offer',(203,830)),('rollover-close-expiry',(201,833))]
    assert not dismiss_date_change(h,_opening_screen(('选择剧本',368,52)))
    assert not dismiss_date_change(h,title)
    assert not h.state.get('entry_pending')


def test_story_nudge_never_targets_camp_rest(tmp_path, monkeypatch):
    from core.uaf_cn import pilot as module
    actor = _make_pilot(tmp_path)
    monkeypatch.setattr(module, 'skip_button_state', lambda _: 'double')
    story = _opening_screen(('养成', 50, 26), ('体力回复', 350, 703), ('跳过', 233, 1244))
    for _ in range(7):
        assert actor.story(story)
    assert actor.taps == [('story-nudge-3', (360, 600)), ('story-nudge-6', (360, 600))]
    actor.taps.clear()
    fading = _opening_screen(('养成', 50, 26), ('休息＆', 110, 991), ('外出', 107, 1020),
                             ('跳过', 233, 1244))
    for _ in range(7):
        assert actor.story(fading)
    assert actor.taps == []


def test_camp_rest_confirmation_bound_to_pending_turn(tmp_path):
    from core.career_runtime.modals import dismiss_unowned_reversible_modal
    actor = _make_pilot(tmp_path)
    actor.state.update(turn=61, pending={'turn': 61, 'action': 'rest'})
    dialog = _opening_screen(('休息确认', 360, 410), ('是否休息', 360, 570),
                             ('取消', 202, 835), ('确定', 518, 835))
    dialog.im[775:895,380:660] = (20,210,100)
    assert actor.route(dialog)
    assert actor.state['pending']['rest_confirmed']
    assert actor.route(dialog)  # fading original
    assert actor.taps == [('rest-confirm', (518, 835))]
    actor.prev = 'story-nudge-3'
    assert not actor.route(dialog)
    assert dismiss_unowned_reversible_modal(actor, dialog)
    assert actor.taps[-1] == ('rest-cancel', (202, 835))
    resumed = _make_pilot(tmp_path, state=actor.state.copy())
    assert not resumed.route(dialog)
    assert dismiss_unowned_reversible_modal(resumed, dialog)
    assert resumed.taps == [('rest-cancel', (202, 835))]
    resumed.state.update(turn=62, pending={'turn': 62, 'action': 'rest'})
    assert resumed.route(dialog)
    assert resumed.taps[-1] == ('rest-confirm', (518, 835))


def _current_deck_scene(tmp_path, monkeypatch):
    from core.auto_trainer import larc_deck_inspect as reader
    pilot = _make_pilot(tmp_path)
    pilot.state.update(entered=True, turn=1, observed_only=True)
    pilot.plan.update(goals=[], branch_days=[])
    pilot.idle = 0
    pilot.eyes.hud = lambda im, expected: dict(turn=1, race_day=False, vital=100, totals=[5,5,5])
    pilot.eyes.matcher=None
    pilot.eyes.ocr=lambda crop: ("",0.)
    pilot.before_action = lambda *_: pytest.fail('must refresh home before using it')
    pilot.inspect_home = lambda p:(p,pilot.eyes.hud(p.im,1))
    def page(*labels):
        return _synth_page([_tok(s,x-14,y-6,x+14,y+6) for s,x,y in labels])
    home=page(('养成',55,26),('训练',355,1000),('技能',585,1000),('比赛',615,1140))
    home.im[1190:1272,608:686]=255
    for top in (1200,1211,1222):
        home.im[top:top+4,627:667]=(40,80,110)
    assert reader.home_menu_point(home.im)
    menu=page(('菜单',355,332),('编成信息',194,696),('放弃养成',522,706),('关闭',359,917))
    info=page(('编成信息',355,62),('协助卡',400,602),('关闭',359,1183))
    rows=[dict(slot=i, card_id=str(card['card_id']), borrowed=i==5,
               level=30 if card['limit_break']==0 else 50,
               art_match={'status':'matched'}, limit_breaks=card['limit_break'])
          for i,card in enumerate(LOCKED_DECK)]
    def read(im,*,tokens,line_reader):
        assert im is info.im and tokens==info.info['tokens'] and callable(line_reader)
        return dict(complete=True,slots=rows)
    monkeypatch.setattr(reader,'parse_formation_info',read)
    return pilot,home,menu,info,rows


@pytest.mark.parametrize('via_menu',[False,True])
def test_actual_deck_returns_to_same_turn_before_binding(tmp_path,monkeypatch,via_menu):
    c,home,menu,info,_=_current_deck_scene(tmp_path,monkeypatch)
    c.state.update(locked_deck=list(reversed(LOCKED_DECK)),check_active_deck='history',observed_only=False)
    assert c.home(home)
    c._opening(menu)
    c._opening(info)
    assert c.state['locked_deck']!=LOCKED_DECK
    if via_menu:
        c._opening(menu)
    c._opening(home)
    assert c.state['locked_deck']==c.plan['deck']==LOCKED_DECK
    assert not c.state['observed_only'] and c.state['turn']==1 and not c.state.get('pending')
    assert not c.start_deck_inspection(home,1)
    assert c.taps[1:]==[('inspect-deck-formation',(194,696)),('inspect-deck-close',(359,1183))]+(
        [('inspect-deck-close-menu',(359,917))] if via_menu else [])


def test_reattach_reopens_failed_deck_only_once_per_visit(tmp_path,monkeypatch):
    c,home,menu,info,rows=_current_deck_scene(tmp_path,monkeypatch)
    c.state.update(deck_inspected=True,locked_deck=[],checked_deck=False)
    c.restore_active_deck()
    assert c.start_deck_inspection(home,1)
    c._opening(menu)
    rows[1]['card_id']=None
    c._opening(info)
    rows[1]['card_id']=str(LOCKED_DECK[1]['card_id'])
    rows[4]['limit_breaks']=None
    c._opening(info)
    assert not c.state.get('locked_deck')
    c._opening(home)
    assert c.state['locked_deck']==c.plan['deck']==LOCKED_DECK
    assert not c.state['observed_only'] and not c.start_deck_inspection(home,1)
    c.restore_active_deck()
    assert not c.start_deck_inspection(home,1)


def test_conflicting_deck_frames_keep_preview_mode_and_do_not_loop(tmp_path,monkeypatch):
    from core.career_runtime.device import _is_error_shot_tag
    c,home,menu,info,rows=_current_deck_scene(tmp_path,monkeypatch)
    assert c.start_deck_inspection(home,1)
    c._opening(menu)
    rows[0]['limit_breaks']=None
    c._opening(info)
    rows[0]['limit_breaks']=4
    rows[2]['limit_breaks']=4
    c._opening(info)
    c._opening(home)
    assert c.state['observed_only'] and not c.state.get('locked_deck')
    assert not c.start_deck_inspection(home,1)
    assert c.log.events[-1][1]['verified'] is False
    _, report = next(row for row in c.log.events if row[0]=='deck-incomplete')
    assert _is_error_shot_tag(report['frame'])


def test_trainee_lobby_question_is_not_a_confirmation(tmp_path,monkeypatch):
    from core.career_runtime import screen
    monkeypatch.setattr(screen,'home_layout_anchors',lambda im:(True,True,True))
    monkeypatch.setattr(screen,'has_blocking_home_overlay',lambda im:False)
    def page(*extra):
        labels=[('菜单',656,63),('养成',523,1101),('主页',360,1251),('剧情',192,1245),
                ('是否做到了完美，是否有所遗漏',242,789),('是否无愧于我身体里这份血脉。',237,814)]
        return _synth_page([_tok(s,x-14,y-6,x+14,y+6) for s,x,y in labels+list(extra)])
    assert screen.home_portal(page())==(523,1101)
    for label,x,y in [('是否回复',356,646),('确认',360,415),('支付',200,810),('取消',180,912)]:
        assert screen.home_portal(page((label,x,y))) is None
    monkeypatch.setattr(screen,'has_blocking_home_overlay',lambda im:True)
    assert screen.home_portal(page()) is None


@pytest.mark.parametrize('offset', [0, 70, 97, 109])
def test_formation_tracks_the_support_strip_without_moving_controls(offset):
    from core.uaf_cn.presets import _formation_region
    labels=[_tok('协助卡',31,606+offset,110,630+offset),
            _tok('等级50',80,757+offset,118,775+offset),
            _tok('关闭',320,1168,400,1198)]
    p=_synth_page(labels,fill=[((31,606+offset,568,630+offset),(8,196,110)),
                               ((38,646+offset,125,733+offset),(100,40,31))])
    view,tokens=_formation_region(p)
    assert view[646,38].tolist()==[100,40,31]
    assert tokens[1]['bbox']==[80,757,118,775]
    assert labels[1]['bbox'][1]==757+offset
    assert p.point('^关闭$',1100,1250,195,525)==(360,1183)
    if offset:
        assert p.im[646,38].tolist()!=[100,40,31]
    # A text-only hit without the section stripe cannot move the card reader.
    other=_synth_page(labels)
    assert _formation_region(other)[0] is other.im


def test_formation_open_at_takeover_uses_current_six_before_home(tmp_path,monkeypatch):
    c,home,menu,info,rows=_current_deck_scene(tmp_path,monkeypatch)
    c.state.update(entered=False,turn=0)
    info.labels.extend([('U.A.F.READYGO!',256,129),(c.plan['name'],203,330)])
    info.text='|'.join(s for s,_,_ in info.labels)
    c._opening(info)
    assert not c.state.get('entered') and not c.state.get('locked_deck')
    c._opening(menu)
    c._opening(home)
    assert c.state['locked_deck']==LOCKED_DECK and not c.state['entered']
    assert c.adopt_active_career(home)
    assert c.state['entered'] and c.plan['deck']==LOCKED_DECK
    assert [k for k,_ in c.taps]==['inspect-deck-close','inspect-deck-close-menu']


@pytest.mark.parametrize('block',['different_character','different_scenario','pending','entry_pending','refill_flow','confirm'])
def test_manual_formation_never_accepts_unbound_context(tmp_path,monkeypatch,block):
    c,home,menu,info,_=_current_deck_scene(tmp_path,monkeypatch)
    c.state.update(entered=False,turn=0)
    info.labels.extend([('凯旋门' if block=='different_scenario' else 'U.A.F.READYGO!',256,129),
                        ('其他角色' if block=='different_character' else c.plan['name'],230,332)])
    if block=='confirm':info.labels.append(('确认',360,300))
    if block in ('pending','entry_pending','refill_flow'):c.state[block]=True
    assert not c.resume_open_formation(info)
    assert not c.taps and not c.state.get('deck_inspection')


@pytest.mark.parametrize('bad',[dict(card_id='30028'),dict(card_id=None),dict(limit_breaks=None),
                               dict(art_match={'status':'unmatched'}),dict(card_id='99881')])
def test_partial_current_deck_falls_back_to_previews_not_another_run(tmp_path,monkeypatch,bad):
    c,home,menu,info,rows=_current_deck_scene(tmp_path,monkeypatch)
    c.state.update(locked_deck=list(reversed(LOCKED_DECK)),check_active_deck='history')
    rows[-1].update(bad)
    assert c.home(home)
    c._opening(menu)
    c._opening(info)
    c._opening(info)
    c._opening(home)
    assert c.state['observed_only'] and not c.state.get('locked_deck') and not c.plan['deck']
    assert c.eyes.matcher is None and not c.start_deck_inspection(home,1)
    assert [name for name,_ in c.taps]==['inspect-deck-menu','inspect-deck-formation','inspect-deck-close']


@pytest.mark.parametrize('block',[dict(pending={'turn':1}),dict(entry_pending=True),dict(finishing=True),
                                 dict(mid_pending={'turn':1}),dict(race={'turn':1}),dict(done=True),
                                 dict(observed_only=False,locked_deck=LOCKED_DECK)])
def test_no_deck_navigation_for_protected_actions_or_known_deck(tmp_path,monkeypatch,block):
    c,home,menu,info,_=_current_deck_scene(tmp_path,monkeypatch)
    c.state.update(**block)
    assert not c.start_deck_inspection(home,1)
    assert not c.taps


def test_formation_never_hits_neighbor_and_rechecks_turn(tmp_path,monkeypatch):
    c,home,menu,info,_=_current_deck_scene(tmp_path,monkeypatch)
    assert not c.start_deck_inspection(info,1)
    assert c.home(home)
    bad=_synth_page([_tok('确认放弃',200,300,500,346)])
    with pytest.raises(Hold):
        c._opening(bad)
    assert len(c.taps)==1
    c._opening(menu)
    c._opening(info)
    c.eyes.hud=lambda im,expected:dict(turn=2,vital=90)
    with pytest.raises(Hold,match='日期变化'):
        c._opening(home)
    assert not c.state.get('locked_deck')
    assert c.state['turn']==1 and len(c.taps)==3


@pytest.mark.parametrize('result', [True, False])
@pytest.mark.parametrize('outcome', ['ready', 'wrong_color', 'wrong_count', 'permanent'])
def test_consult_milestone_hides_title_wait_only(tmp_path, monkeypatch, result, outcome):
    from core.uaf_cn import training
    pilot = _make_pilot(tmp_path)
    after = ['yellow', 'yellow', 'yellow', 'red', 'yellow']
    record = dict(turn=10, before=['blue', 'yellow', 'yellow', 'red', 'blue'],
                  after=after, count=1, cost=1)
    pilot.state.update(entered=True, turn=10, conversion=record)
    toast = _opening_screen(('完成！', 654, 73), ('失败率', 600, 923),
                            ('决定', 604, 1134), ('返回', 81, 1230))
    result_page = _opening_screen(('已更换竞技训练项目', 300, 485))
    clear = _opening_screen(('训练', 43, 22))
    seen = []

    def capture(wait):
        seen.append(wait)
        if result and len(seen) == 2:
            return result_page.im
        return toast.im if len(seen) < 8 or outcome == 'permanent' else clear.im

    pilot.dev.capture = capture
    pilot.eyes.scan = lambda im: result_page.info if im is result_page.im else toast.info
    monkeypatch.setattr(training, 'selected_slot', lambda eyes, im: 4 if im is clear.im else None)
    tab = dict(colors=record['before'] if outcome == 'wrong_color' else after,
               consults=1 if outcome == 'wrong_count' else None)
    pilot.wait_preview = lambda slot, **kw: (clear.im, tab)
    if outcome == 'ready':
        assert pilot._wait_consult_result(10, after, 1) == tab
        assert pilot.state['converted_turn'] == 10 and not pilot.state.get('conversion')
    else:
        with pytest.raises(Hold, match='不重复发送'):
            pilot._wait_consult_result(10, after, 1)
        assert pilot.state.get('conversion') == record
    assert len(seen) <= 14
    assert [a for a, _ in pilot.taps] == (['consult-result'] if result else [])


def test_consult_unidentified_page_does_not_extend_or_resubmit(tmp_path, monkeypatch):
    from core.uaf_cn import training
    pilot = _make_pilot(tmp_path)
    frame = _opening_screen(('购买', 363, 475))
    seen = []
    pilot.dev.capture = lambda wait: seen.append(wait) or frame.im
    pilot.eyes.scan = lambda im: frame.info
    monkeypatch.setattr(training, 'selected_slot', lambda *args: None)
    with pytest.raises(Hold, match='不重复发送'):
        pilot._wait_consult_result(10, ['yellow'] * 5, 1)
    assert len(seen) == 6 and not pilot.taps

@pytest.mark.parametrize('outcome', ['fast', 'slow', 'stuck', 'stop', 'disconnect'])
def test_consult_network_wait_preserves_submitted_conversion(tmp_path, monkeypatch, outcome):
    from core.uaf_cn import training
    from core.career_runtime.screen import Halt
    pilot = _make_pilot(tmp_path)
    after = ['red'] * 5
    record = dict(turn=28, after=after, count=3, cost=1)
    pilot.state.update(entered=True, turn=28, conversion=record)
    overlay = _opening_screen(('连接中',597,81), ('商量内容确认',360,330), ('进行商量',518,919))
    result = _opening_screen(('已更换竞技训练项目',300,485))
    failure = _opening_screen(('网络连接错误',360,385))
    clear = _opening_screen(('训练',43,22))
    seen, scans = [], []

    def capture(wait):
        seen.append(wait)
        if outcome == 'fast':
            return clear.im
        if outcome == 'disconnect' and len(seen) > 3:
            return failure.im
        if outcome == 'stuck' or len(seen) < 12:
            return overlay.im
        return result.im if len(seen) == 12 else clear.im

    def scan(im):
        scans.append(id(im))
        return next(p.info for p in [overlay, result, failure, clear] if im is p.im)

    if outcome == 'stop':
        def stop(seconds):
            raise Halt('operator_stop')
        pilot.log.wait = stop
    pilot.dev.capture = capture
    pilot.eyes.scan = scan
    monkeypatch.setattr(training, 'selected_slot', lambda eyes, im: 4 if im is clear.im else None)
    tab = dict(colors=after, consults=2)
    pilot.wait_preview = lambda slot, **kw: (clear.im,tab)
    if outcome in ('fast', 'slow'):
        assert pilot._wait_consult_result(28, after, 3) == tab
        assert pilot.state['conversion'] is None and pilot.state['converted_turn']==28
        if outcome == 'fast':
            assert not scans and len(seen)==1 and not pilot.taps
        else:
            assert len(seen)==13
            assert [a for a,_ in pilot.taps] == ['consult-result']
    else:
        expected = {'stuck':'连接等待超时','stop':'operator_stop','disconnect':'网络连接'}[outcome]
        with pytest.raises(Hold, match=expected):
            pilot._wait_consult_result(28, after, 3)
        assert not pilot.taps and pilot.state['conversion'] == record
        assert len(seen)<=34


def test_peer_fallback_color_recovers_clipped_yellow_and_abstains_on_conflict():
    import numpy as np
    from core.uaf_cn.vision import _peer_fallback_color
    im = np.zeros((1280, 720, 3), dtype=np.uint8)
    cx = 104
    # Clean yellow BGR (70, 215, 250) on right-side swatch cx+30..cx+45 at both y=1026 and y=1042
    im[1022:1031, cx+30:cx+45] = (70, 215, 250)
    im[1038:1047, cx+30:cx+45] = (70, 215, 250)
    assert _peer_fallback_color(im, cx) == 'yellow'
    # Conflict: bottom swatch blue BGR (245, 180, 105) -> must abstain
    im[1038:1047, cx+30:cx+45] = (245, 180, 105)
    assert _peer_fallback_color(im, cx) is None
