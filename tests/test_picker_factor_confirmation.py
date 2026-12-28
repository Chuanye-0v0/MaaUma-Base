"""The picker and initial result have different final confirmation titles."""
from pathlib import Path

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


@pytest.mark.parametrize("backend", ["backend", "pacer/backend/bridges/skills/backend"])
@pytest.mark.parametrize("title,question,approved", [
    ("确定因子确认", "是否确定获得该因子", True),
    ("选择因子确认", "是否确定获得该因子", True),
    ("选择因子", "是否确定获得该因子", False),
    ("选择因子确认", "是否重新获得因子", False),
    ("指定因子确认", "是否确定获得该因子", False),
])
def test_final_factor_confirmation(backend, title, question, approved, monkeypatch):
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
    with backend_imports(Path(__file__).resolve().parents[1] / backend):
        from core.autonomous_training.harvest_observer import observe_harvest, PageIdentity
        monkeypatch.setattr(PageIdentity, 'find', lambda *_args, **_kwargs: None)
        im = np.full((1280, 720, 3), 248, np.uint8)
        im[1145:1220, 376:659] = (30, 215, 114)
        tokens = [
            dict(text=text, bbox=box, confidence=.99)
            for text, box in [(title, [265, 50, 456, 83]), (question, [252, 1048, 469, 1074]),
                              ("取消", [162, 1164, 242, 1202]), ("确定", [477, 1164, 559, 1202])]
        ]
        result = observe_harvest(cv2.imencode(".png", im)[1].tobytes(), tokens, allow_navigation=True)
        if approved:
            assert result["page"] == "factor_confirm"
            assert result["actions"]["confirm_factor_choice"]["point"] == [518, 1183]
        else:
            assert "confirm_factor_choice" not in (result or {}).get("actions", {})
