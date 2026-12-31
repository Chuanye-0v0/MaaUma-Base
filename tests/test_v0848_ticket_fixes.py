"""Regression tests for the 6 ticket fixes queued for v0.8.48."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from types import SimpleNamespace
import threading

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports

ROOT = Path(__file__).resolve().parents[1]
PACER = ROOT / "pacer/backend"
BACKEND = ROOT / "backend"


def test_new_year_events_prefer_energy_then_pt_over_stats():
    with backend_imports(PACER):
        from core.uaf_cn.events import _new_year_choice

        blessing_opts = ["体力+30", "速度+5 耐力+5 力量+5 毅力+5 智力+5", "技能点数+35"]
        idx, reason = _new_year_choice({"story_id": "501020102"}, "新年祈福", blessing_opts, 70, 100, 0)
        assert idx == 0 and "优先体力" in reason
        idx, reason = _new_year_choice({"story_id": "501020102"}, "新年祈福", blessing_opts, 90, 100, 0)
        assert idx == 2 and "优先技能点数" in reason
        idx, reason = _new_year_choice(None, "新年祈福", blessing_opts, None, None, 0)
        assert idx == 0 and "体力未读清" in reason

        res_opts = ["速度+10", "体力+20", "技能点数+20"]
        idx, reason = _new_year_choice({"story_id": "501020101"}, "新年的抱负", res_opts, 85, 100, 0)
        assert idx == 1 and "优先体力" in reason
        idx, reason = _new_year_choice({"story_id": "501020101"}, "新年的抱负", res_opts, 95, 100, 0)
        assert idx == 2 and "优先技能点数" in reason
        assert _new_year_choice({"story_id": "501020999"}, "普通事件", res_opts, 95, 100, 0) is None


def test_ryoka_unlock_saves_when_boss_matched_and_non_ryoka_marks_flag(tmp_path, monkeypatch):
    with backend_imports(PACER):
        from core.uaf_cn import events, policy
        from core.uaf_cn.pilot import Pilot
        from core.career_runtime.screen import Page

        # 1. events.py: OCR garbles option 2 name, option 1 still matches 攻击BOSS -> MUST persist unlocked=True
        pilot = Pilot.__new__(Pilot)
        pilot.state = {"entered": True, "turn": 20, "actions": []}
        pilot.plan = {"uma_id": 103202, "mode": "parent", "goals": [], "schedule": {}, "event_choices": {}}
        pilot.assets = PACER / "data/uaf"
        pilot.taps = []
        pilot.events_logged = []
        pilot.save = lambda **kw: pilot.state.update(kw)
        pilot.tap = lambda name, pt, limit=3: pilot.taps.append((name, pt))
        pilot.log = SimpleNamespace(
            root=tmp_path / "run",
            event=lambda *a, **kw: pilot.events_logged.append((a, kw)),
            shot=lambda *a, **kw: None,
            wait=lambda *a, **kw: None,
        )
        pilot.policy = SimpleNamespace(profile={})
        im = np.full((1280, 720, 3), 240, np.uint8)
        tokens = [
            ("射中的是", 200, 250),
            ("攻击BOSS!", 300, 718),
            ("去帮某友人恢复", 300, 818),
            ("选项效果", 280, 990),
        ]
        page = Page(im, {"tokens": [{"text": t, "bbox": [x - 40, y - 10, x + 40, y + 10], "confidence": 0.99} for t, x, y in tokens]})
        monkeypatch.setattr(events, "button_points", lambda _: [(360, 718), (360, 818)])
        monkeypatch.setattr(events, "lookup", lambda *a: None)
        assert pilot.handle_options(page) is True
        assert pilot.state.get("unlocked") is True

        # 2. policy.py: observed_only + friend_badge=True probes unless non_ryoka_friend=True
        plan = {"uma_id": 103202, "mode": "parent", "goals": [], "schedule": {}, "deck": []}
        hud = dict(turn=26, vital=12, max_vital=100, stats=[600, 500, 450, 400, 480, 500],
                   mood=3, consultation_remaining=1, heat_remaining=[0, 0, 0], friend_badge=True)
        tabs = [dict(slot=i, color="blue", risk=10, gain=[0] * 6, level_gain=1, stats=hud["stats"], cards=[], consults=1) for i in range(5)]
        b_probe = policy.assemble_board(plan, {"observed_only": True}, hud, tabs, [[10] * 5 for _ in range(3)])
        assert b_probe["ryoka_unlocked"] is True and b_probe["legal_controls"]["outing"] is True
        b_blocked = policy.assemble_board(plan, {"observed_only": True, "non_ryoka_friend": True}, hud, tabs, [[10] * 5 for _ in range(3)])
        assert b_blocked["ryoka_unlocked"] is False and b_blocked["legal_controls"]["outing"] is False


def test_non_720_resolution_reported_explicitly(tmp_path, monkeypatch):
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:16384")
    with backend_imports(BACKEND):
        from core.current_profile import observer as cp_obs
        from core.jjc import observer as jjc_obs
        from core.task_entry import prepare_task_entry

        ok, buf = cv2.imencode(".jpg", np.zeros((1600, 900, 3), np.uint8))
        assert ok
        raw = buf.tobytes()
        expected_res = "900x1600"

        r1 = cp_obs.observe(raw, [])
        assert r1["page"] == "unknown"
        assert r1["reason"] == "portrait_720_required"
        assert r1["resolution"] == expected_res

        r2 = jjc_obs.observe(raw, [])
        assert r2["page"] == "unknown"
        assert r2["reason"] == "portrait_720_required"
        assert r2["resolution"] == expected_res

        class FakeDevice:
            endpoint = "127.0.0.1:16384"
            adb = "adb"
            output_dir = tmp_path

            def capture(self):
                return r2

        with pytest.raises(RuntimeError, match=r"unsupported_resolution:900x1600:请将模拟器分辨率调整为竖屏 720×1280"):
            prepare_task_entry(FakeDevice(), threading.Event(), lambda *a, **kw: None, task="jjc")


def test_skill_diagnostics_error_detail_and_latest_worker_frame(tmp_path):
    with backend_imports(PACER):
        from scripts.skill_learning_session import build_safe_selection_diagnostics
        from core.career_runtime.skills import _latest_worker_frame

        batch_dir = tmp_path / "learn/skills/batch_004"
        cap_dir = batch_dir / "capture"
        cap_dir.mkdir(parents=True)
        worker_report = batch_dir / "worker_report.json"
        worker_report.write_text("{}", encoding="utf-8")

        diag = build_safe_selection_diagnostics(
            {"selection_retry_batches": []},
            {"selection_result": {"stop_reason": "fresh_page_capture_failed:adb_timeout", "failure_diagnostics": {"stage": "capture"}}},
            worker_report,
            excluded_skill_ids=[],
        )
        assert diag["code"] == "fresh_page_capture_failed"
        assert diag["error_detail"] == "adb_timeout"

        png = cap_dir / "frame_latest.png"
        ok, buf = cv2.imencode(".png", np.full((1280, 720, 3), 220, np.uint8))
        assert ok
        png.write_bytes(buf.tobytes())

        runner = SimpleNamespace(
            log=SimpleNamespace(root=tmp_path),
            eyes=SimpleNamespace(scan=lambda _im: {"tokens": []}),
        )
        frame = _latest_worker_frame(runner, {"final_worker_report_path": str(worker_report)}, 0)
        assert frame is not None and frame.shape == (1280, 720, 3)

        # Sensitive screen text must be rejected.
        runner_sensitive = SimpleNamespace(
            log=SimpleNamespace(root=tmp_path),
            eyes=SimpleNamespace(scan=lambda _im: {"tokens": [{"text": "账号登录", "box": [[10, 10], [100, 10], [100, 40], [10, 40]], "score": 0.99}]}),
        )
        assert _latest_worker_frame(runner_sensitive, {"final_worker_report_path": str(worker_report)}, 0) is None


def test_choices_offset_handles_bottom_bounce_and_small_shift():
    with backend_imports(PACER):
        from core.career_runtime import choices

        im = np.full((1280, 720, 3), 245, np.uint8)
        im[386:831, 695:698] = (120, 120, 120)
        cv2.rectangle(im, (60, 440), (620, 560), (60, 180, 80), 4)
        cv2.rectangle(im, (60, 620), (620, 740), (80, 120, 200), 4)
        cv2.line(im, (80, 480), (580, 480), (30, 30, 30), 3)
        cv2.line(im, (80, 520), (420, 520), (140, 80, 40), 3)
        cv2.line(im, (80, 660), (540, 660), (40, 120, 40), 3)
        cv2.line(im, (80, 700), (480, 700), (200, 80, 40), 3)

        p1 = SimpleNamespace(im=im, labels=[])
        bar = choices._bar(p1)
        assert bar is not None and bar[1] >= 447

        # Identical bottom frame -> shift 0 (already at bottom)
        assert choices._offset(p1, p1) == 0

        # Small synthetic shift (18px) with scrollbar moving slightly past narrow hint -> wider template match aligns to 18px
        shifted = im.copy()
        content = shifted[380:845, 26:688].copy()
        shifted[380:845 - 18, 26:688] = content[18:]
        shifted[845 - 18:845, 26:688] = content[-18:]
        # Simulate scrollbar thumb shifted downward by 50px (farther than expected for 18px content shift)
        p1_top = im.copy()
        p1_top[378:851, 694:699] = 245
        p1_top[386:680, 694:699] = 120
        shifted[378:851, 694:699] = 245
        shifted[436:730, 694:699] = 120
        assert abs(choices._offset(SimpleNamespace(im=p1_top, labels=[]), SimpleNamespace(im=shifted, labels=[])) - 18) <= 2

        # effects() must not duplicate image slice when shift == 0
        p1_eff = SimpleNamespace(im=im, labels=[("测试选项", 100, 500)])
        p1_eff.has = lambda pat, *a, **kw: pat in ("^选项$", "^关闭$")
        assert isinstance(choices.effects(p1_eff, [p1_eff]), list)
