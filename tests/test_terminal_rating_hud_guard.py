import sys
from pathlib import Path

import numpy as np

REPO_ROOT = Path(__file__).resolve().parents[1]
PACER_BACKEND = REPO_ROOT / "pacer" / "backend"
if str(PACER_BACKEND) not in sys.path:
    sys.path.insert(0, str(PACER_BACKEND))

from core.auto_trainer.advance.handlers import settlement as settlement_mod
from core.auto_trainer.safe_advance import SafeAdvancePlanner


def _make_blank_frame() -> np.ndarray:
    return np.zeros((1280, 720, 3), dtype=np.uint8)


def test_looks_like_final_training_rating_rejects_classic_level_hud(monkeypatch):
    monkeypatch.setattr(SafeAdvancePlanner, "_looks_like_training_top_hud", staticmethod(lambda img: False))
    monkeypatch.setattr(settlement_mod._hooks, "rating_continue_point", lambda img: (360, 1180))
    import core.auto_trainer.event_options as eo
    monkeypatch.setattr(eo, "event_option_rows_ready", lambda img: False)

    screen_text = {
        "normalized_text": (
            "训练\n经典级5月下半月\n全国德比中进入前3\n比赛日\n目标\n详情\n"
            "参赛条件已达成!\n距离代表交流赛还剩\n极佳\n体力\n回合\n三\n缩短版\n跳过\n记录"
        )
    }
    assert SafeAdvancePlanner._looks_like_final_training_rating(
        screen_text, _make_blank_frame(), rating_layout_only=True
    ) is False


def test_looks_like_final_training_rating_rejects_senior_level_hud(monkeypatch):
    monkeypatch.setattr(SafeAdvancePlanner, "_looks_like_training_top_hud", staticmethod(lambda img: False))
    monkeypatch.setattr(settlement_mod._hooks, "rating_continue_point", lambda img: (360, 1180))
    import core.auto_trainer.event_options as eo
    monkeypatch.setattr(eo, "event_option_rows_ready", lambda img: False)

    screen_text = {
        "normalized_text": "资深级10月上半月\n体力\n还剩3回合\n目标"
    }
    assert SafeAdvancePlanner._looks_like_final_training_rating(
        screen_text, _make_blank_frame(), rating_layout_only=True
    ) is False


def test_looks_like_final_training_rating_rejects_dialogue_control_bar(monkeypatch):
    monkeypatch.setattr(SafeAdvancePlanner, "_looks_like_training_top_hud", staticmethod(lambda img: False))
    monkeypatch.setattr(settlement_mod._hooks, "rating_continue_point", lambda img: (360, 1180))
    import core.auto_trainer.event_options as eo
    monkeypatch.setattr(eo, "event_option_rows_ready", lambda img: False)

    screen_text = {
        "normalized_text": "缩短版 跳过 记录"
    }
    assert SafeAdvancePlanner._looks_like_final_training_rating(
        screen_text, _make_blank_frame(), rating_layout_only=True
    ) is False


def test_looks_like_final_training_rating_accepts_genuine_layout_only(monkeypatch):
    monkeypatch.setattr(SafeAdvancePlanner, "_looks_like_training_top_hud", staticmethod(lambda img: False))
    monkeypatch.setattr(settlement_mod._hooks, "rating_continue_point", lambda img: (360, 1180))
    import core.auto_trainer.event_options as eo
    monkeypatch.setattr(eo, "event_option_rows_ready", lambda img: False)

    screen_text = {
        "normalized_text": "养成完成\n下一步"
    }
    assert SafeAdvancePlanner._looks_like_final_training_rating(
        screen_text, _make_blank_frame(), rating_layout_only=True
    ) is True
