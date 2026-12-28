"""Anonymous 720x1280 home layouts, including a badge merged into 养成."""
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import cv2
import numpy as np
import pytest

from _backend_isolation import backend_imports


ROOT = Path(__file__).resolve().parents[1]
GREEN = (40, 215, 60)
BLUE = (215, 135, 35)


def word(text, box, confidence=.99):
    return dict(text=text, bbox=list(box), confidence=confidence)


WORDS = [
    word("团队等级", [45, 30, 128, 58]),
    word("价养成", [424, 1071, 620, 1132], .829),
    word("强化编成", [31, 1238, 120, 1261]),
    word("主页", [336, 1239, 383, 1263]),
    word("赛事", [499, 1240, 546, 1262]),
    word("招募", [618, 1236, 668, 1264]),
]


def home_image():
    image = np.random.default_rng(31).integers(20, 100, (1280,720,1), dtype=np.uint8).repeat(3, axis=2)
    image[20:100, 160:605] = 248
    image[27:66, 162:207] = (30, 140, 220)
    image[27:66, 405:453] = (210, 130, 40)
    image[45:78, 365:395] = image[44:78, 570:601] = GREEN
    image[10:120, 610:710] = GREEN
    image[1060:1140, 435:651] = GREEN
    image[1160:1265, :] = 240
    image[1160:1265, 255:465] = BLUE
    return image


@pytest.fixture(params=["backend", "pacer/backend/bridges/skills/backend"])
def daily(request, monkeypatch):
    monkeypatch.setenv("UMA_PUBLIC_ENDPOINT", "127.0.0.1:65535")
    with backend_imports(ROOT / request.param):
        from core import page_identity, task_entry
        from core.autonomous_training import observer as training
        from core.current_profile import observer as profile
        from core.story_event import banner, observer as story
        from core.racing_carnival import observer as carnival
        from core.strongest_team import observer as team

        # The distributed template images are not in the source checkout.
        templates = {"养成": [479, 1083, 606, 1126]}

        def find(self, text, box=(0,0,720,1280), *, group="hub"):
            if group == "hub" and text in templates:
                a,b,c,d = templates[text]
                if box[0] <= a < c <= box[2] and box[1] <= b < d <= box[3]:
                    return word(text, templates[text])

        monkeypatch.setattr(page_identity.PageIdentity, "find", find)
        yield SimpleNamespace(identity=page_identity.PageIdentity, training=training,
                              profile=profile, task_entry=task_entry, templates=templates,
                              story=story, banner=banner, carnival=carnival, team=team)


def test_hidden_menu_and_club_keep_harvest_and_navigation_in_sync(daily):
    image = home_image()
    raw = cv2.imencode(".png", image)[1].tobytes()
    main = daily.training.observe(raw, WORDS, image=image)
    assert main["page"] == "home"
    assert main["actions"]["open_training"]["point"] == [542, 1104]
    inventory = daily.profile.observe(raw, WORDS)
    assert inventory["page"] == "home" and "open_menu" not in inventory["actions"]
    device = Mock()
    device.capture.return_value = main
    stop = Mock()
    stop.is_set.return_value = False
    assert daily.task_entry.prepare_task_entry(device, stop, Mock(), task="harvest") is main
    device.capture.assert_called_once()
    device.step.assert_not_called()


def test_home_reuses_current_frame_text_in_event_routes(daily):
    image = home_image()
    raw = cv2.imencode(".png", image)[1].tobytes()
    assert daily.banner.observe_banner(raw)["page"] == "unknown"
    assert daily.banner.observe_banner(raw, WORDS)["page"] == "home"
    assert daily.story.observe(raw, WORDS)["page"] == "home"
    for obs in (daily.carnival, daily.team):
        seen = obs.observe(image, WORDS)
        assert seen["page"] == "home"
        assert "open_races" in seen["actions"]
        assert "open_event" not in seen["actions"]


def test_old_named_home_and_shared_tab_threshold(daily):
    image = home_image()
    image[1160:1265, :] = 240
    image[1230:1265, 320:360] = BLUE  # 23% of shared ROI, 19% of old secondary ROI.
    words = [*WORDS[:2], WORDS[3], WORDS[4], word("社团", [42,1116,88,1137])]
    raw = cv2.imencode(".png", image)[1].tobytes()
    assert daily.identity(image).home(words)
    assert daily.profile.observe(raw, words)["page"] == "home"


def test_full_visual_evidence_works_without_ocr_but_not_partial_footer(daily):
    image = home_image()
    daily.templates.update(强化编成=[30,1237,124,1261], 招募=[608,1239,662,1263])
    assert daily.identity(image).home()
    image[25:80, 162:601] = 245
    assert not daily.identity(image).home()
    assert daily.identity(image).home(WORDS)
    del daily.templates["强化编成"]
    assert not daily.identity(image).home(WORDS[3:])


def test_no_home_through_modal_or_missing_visual_portal(daily):
    image = home_image()
    for label in ("确定", "支付", "是否购买", "账号在其他设备登录", "确认", "重试", "删除数据"):
        assert not daily.identity(image).home([*WORDS, word(label, (265,725,450,780))])
    for region,color in [((slice(280,340),slice(10,710)),GREEN),
                         ((slice(0,100),slice(None)),30),
                         ((slice(1200,None),slice(None)),240)]:
        changed = image.copy()
        changed[region] = color
        assert not daily.identity(changed).home(WORDS)
    daily.templates.clear()
    assert not daily.identity(image).home(WORDS)


def test_uaf_inherits_larc_visual_portal_only_on_clear_home():
    with backend_imports(ROOT / "pacer/backend"):
        from core.auto_trainer.global_home_layout import global_home_portal_point
        from core.career_runtime.screen import Page, home_portal

        image = home_image()
        def portal(words, frame=image):
            return home_portal(Page(frame, dict(tokens=words)))

        assert portal(WORDS) == global_home_portal_point(image) == (543,1100)
        assert portal([*WORDS, word("养成", (471,1072,617,1124))]) == (544,1098)
        assert portal(WORDS[:2]) is None
        for label in ("是否", "购买", "确认", "继续养成", "登录", "领取确认", "选择剧本"):
            assert portal([*WORDS, word(label, (265,725,450,780))]) is None
        covered = image.copy()
        covered[300:950,70:650] = 255
        assert portal(WORDS, covered) is None
        image[1050:1150, 360:] = 80
        assert portal(WORDS) is None
