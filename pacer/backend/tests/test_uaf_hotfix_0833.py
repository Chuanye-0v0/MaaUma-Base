"""Portable offline regression tests for the 0.8.33 UAF & settlement hotfixes."""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest

BACKEND = Path(__file__).resolve().parents[1]
if str(BACKEND) not in sys.path:
    sys.path.insert(0, str(BACKEND))


def _tok(text: str, box: list[int], conf: float = 0.99) -> dict:
    return {"text": text, "bbox": list(box), "confidence": conf}


def test_settlement_worker_load_api_isolated_subprocess():
    """global_home_layout.py must load cleanly via spec_from_file_location."""
    env = {**os.environ, "UMA_PUBLIC_ENDPOINT": "127.0.0.1:65535"}
    worker = BACKEND / "scripts" / "larc_d1_settlement_worker.py"
    d1_root = BACKEND / "bridges" / "skills" / "backend"
    code = (
        "import importlib.util\n"
        "from pathlib import Path\n"
        f"spec = importlib.util.spec_from_file_location('w', Path(r'{worker}'))\n"
        "mod = importlib.util.module_from_spec(spec)\n"
        "spec.loader.exec_module(mod)\n"
        f"api = mod._load_api(Path(r'{d1_root}'), endpoint='127.0.0.1:65535')\n"
        "assert callable(api.is_global_home)\n"
        "print('ISOLATED_LOAD_OK')\n"
    )
    proc = subprocess.run(
        [sys.executable, "-I", "-B", "-c", code],
        capture_output=True,
        text=True,
        env=env,
        timeout=30,
    )
    assert proc.returncode == 0, f"stdout={proc.stdout}\nstderr={proc.stderr}"
    assert "ISOLATED_LOAD_OK" in proc.stdout


def test_settlement_worker_allows_existing_empty_output_dir(tmp_path):
    """Existing logs/process.json must not brick retry with FileExistsError."""
    worker_path = BACKEND / "scripts" / "larc_d1_settlement_worker.py"
    spec = importlib.util.spec_from_file_location("test_settle_w_0833", worker_path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    run_root = tmp_path / "round-0001"
    (run_root / "session").mkdir(parents=True)
    out = run_root / "f"
    out.mkdir(parents=True)
    (out / "process.json").write_text("{}", encoding="utf-8")
    (out / "worker.stdout.log").write_text("", encoding="utf-8")

    (run_root / "progress.json").write_text(
        json.dumps({"run_session_id": "round-0001", "device": "127.0.0.1:65535", "next_turn": 77, "owner_plan_key": "k"}),
        encoding="utf-8",
    )
    (run_root / "session" / "larc_terminal_finish.json").write_text(
        json.dumps({
            "run_session_id": "round-0001", "device": "127.0.0.1:65535",
            "turn_index": 77, "status": "submitted", "scope": "factors",
            "owner_plan_key": "k", "factor_plan": {"rerolls": 0},
        }),
        encoding="utf-8",
    )

    class StopAfterMkdir(RuntimeError):
        pass

    orig_load = mod._load_api
    mod._load_api = lambda *a, **kw: (_ for _ in ()).throw(StopAfterMkdir("reached_load_api"))
    try:
        report = mod.run_settlement(
            d1_root=BACKEND / "bridges" / "skills" / "backend",
            run_root=run_root,
            output_dir=out,
            endpoint="127.0.0.1:65535",
            execute=True,
            factors_only=True,
        )
        assert "reached_load_api" in report["reason"]
        assert "FileExistsError" not in report["reason"]

        (run_root / "session" / "larc_terminal_settlement.json").unlink(missing_ok=True)
        (out / "capture").mkdir(parents=True)
        (out / "capture" / "tap.receipt.json").write_text("{}", encoding="utf-8")
        report2 = mod.run_settlement(
            d1_root=BACKEND / "bridges" / "skills" / "backend",
            run_root=run_root,
            output_dir=out,
            endpoint="127.0.0.1:65535",
            execute=True,
            factors_only=True,
        )
        assert "settlement_untracked_output_exists" in report2["reason"]
    finally:
        mod._load_api = orig_load


def test_factors_hold_message_distinguishes_zero_input_from_dispatched(tmp_path):
    from core.career_runtime.factors import execute_factors
    from core.career_runtime.screen import Hold

    class DummyLog:
        def __init__(self, root: Path):
            self.root = root
            self.events = []

        def check(self):
            pass

        def save(self, name: str, data: dict):
            p = self.root / name
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

        def event(self, kind: str, **kw):
            self.events.append((kind, kw))

    def make_runner(sub: str):
        rdir = tmp_path / sub
        rdir.mkdir(parents=True)
        state = {"turn": 77, "rating_seen": True, "exit_training": True, "finishing": True}
        return SimpleNamespace(
            log=DummyLog(rdir),
            plan={"factor_plan": {"rerolls": 3}},
            dev=SimpleNamespace(serial="127.0.0.1:65535", adb="adb.exe"),
            state=state,
            owner_plan_key="owner1",
            save=lambda **kw: state.update(kw),
        )

    r1 = make_runner("zero")
    with pytest.raises(Hold) as exc1:
        execute_factors(r1, worker=lambda **kw: ({"ok": False, "reason": "ImportError:boom", "records": []}, 2))
    assert "尚未点击或扣费" in str(exc1.value)

    r2 = make_runner("dispatched")
    with pytest.raises(Hold) as exc2:
        execute_factors(
            r2,
            worker=lambda **kw: ({"ok": False, "reason": "timeout", "records": [{"action_id": "factor_reroll", "status": "completed"}]}, 2),
        )
    assert "因子结果或扣费回执未确认" in str(exc2.value)


def test_victoria_mile_synthetic_marked_unique_course():
    """Synthetic green-bracketed row matches unique course without ornamental banner."""
    from core.career_runtime.screen import Page
    from core.uaf_cn.races import Races

    im = np.full((1280, 720, 3), 240, dtype=np.uint8)
    # Place vivid green corner brackets around y=742 (y-23=719, y+101=843; x=36, 683).
    for cy in (719, 843):
        for cx in (36, 683):
            im[cy - 12:cy + 12, cx - 12:cx + 12] = (30, 210, 50)

    tokens = [
        _tok("高级5月上半月", [239, 633, 480, 668]),
        _tok("推荐！", [596, 702, 674, 734]),
        _tok("GI", [277, 733, 310, 751]),
        _tok("东京草地1600米（英里）逆", [322, 730, 619, 755]),
        _tok("维多利亚英里费", [46, 762, 241, 791]),
        _tok("+10,500人", [332, 787, 446, 811]),
    ]
    p = Page(im, {"tokens": tokens})
    r = Races()
    r.state = {"turn": 56, "uaf_schedule": {"56": "race:race.1008.senior.05.first"}}
    r.plan = {"schedule": {"56": "race:race.1008.senior.05.first"}}
    assert r.selected_race_visible(p, "维多利亚英里赛") is True


def test_verify_next_round_home_advances_free_tail_and_fade():
    import core.career_runtime.screen as scr_mod
    from core.career_runtime.screen import Hold, Page
    from scripts.career_session import _verify_next_round_home

    green_im = np.zeros((1280, 720, 3), dtype=np.uint8)
    green_im[1120:1240, 200:520] = (30, 220, 50)
    seq = [
        Page(green_im, {"tokens": [_tok("获得誉名", [260, 50, 460, 100]), _tok("确定", [310, 1150, 410, 1200])]}),
        Page(np.zeros((1280, 720, 3), dtype=np.uint8), {"tokens": []}),
        Page(green_im, {"tokens": [_tok("关注训练员", [260, 380, 460, 440]), _tok("取消", [150, 810, 260, 860])]}),
        Page(green_im, {"tokens": [_tok("HOME_MARKER", [300, 500, 400, 550])]}),
    ]
    idx = {"i": 0}
    taps = []
    saved = {}

    class DummyRunner:
        def __init__(self):
            self.state = {}

        def page(self, wait=0.35):
            p = seq[min(idx["i"], len(seq) - 1)]
            idx["i"] += 1
            return p

        def return_from_lobby(self, p):
            return False

        def tap(self, purpose, pos, limit=3):
            taps.append((purpose, pos))

        def save(self, **kw):
            self.state.update(kw)
            saved.update(kw)

    orig_hp = scr_mod.home_portal
    scr_mod.home_portal = lambda p: p.has("HOME_MARKER")
    try:
        _verify_next_round_home(DummyRunner(), index=2)
        assert saved.get("batch_home_verified") is True
        assert [t[0] for t in taps] == ["accept-title", "dismiss-follow-trainer"]

        seq[:] = [Page(green_im, {"tokens": [_tok("获得誉名", [260, 50, 460, 100]), _tok("购买", [300, 500, 400, 560]), _tok("确定", [310, 1150, 410, 1200])]})]
        idx["i"] = 0
        taps.clear()
        with pytest.raises(Hold, match="上局结束后未确认游戏主页"):
            _verify_next_round_home(DummyRunner(), index=2)
        assert taps == []
    finally:
        scr_mod.home_portal = orig_hp


def test_events_retries_hide_effects_when_modal_lingers():
    src = (BACKEND / "core" / "uaf_cn" / "events.py").read_text(encoding="utf-8")
    assert "for attempt in range(12):" in src
    assert "attempt in (4, 8)" in src
    assert "self.tap('hide-effects', retry_back, limit=3)" in src


def test_finish_scenario_evolution_confirm_and_sparkle_fallback():
    from core.career_runtime.screen import Page
    from core.uaf_cn.finish import Finish

    im = np.zeros((1280, 720, 3), dtype=np.uint8)
    im[1145:1220, 400:640] = (30, 220, 50)
    p = Page(
        im,
        {
            "tokens": [
                _tok("剧本技能进化确认", [220, 200, 500, 260]),
                _tok("尚未选择进化剧本技能", [180, 620, 540, 680]),
                _tok("取消", [150, 1155, 250, 1205]),
            ]
        },
    )
    taps = []
    f = Finish()
    f.plan = {}
    f.state = {}
    f.log = SimpleNamespace(shot=lambda *a, **kw: None)
    f.tap = lambda purpose, pos, limit=3: taps.append((purpose, pos))
    assert f.evolve(p) is True
    assert taps == [("evolution-submit", (518, 1184))]


def test_career_runtime_finish_accepts_select_factor_confirm():
    src = (BACKEND / "core" / "career_runtime" / "finish.py").read_text(encoding="utf-8")
    assert "^确定因子确认$|^选择因子确认$" in src
    assert "确定获得该因子|将无法重新获得因子|将无法变更因子" in src
