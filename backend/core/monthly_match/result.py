"""Read the five post-entry screens of a monthly regular race, without input."""
import cv2
import numpy as np

from core.strongest_team.observer import Page
from .options import TRACKS


def _line(page, box):
    return ''.join(t['text'] for t in sorted(page.rows(box), key=lambda t: t['bbox'][0]))


def _coverage(page, box, low, high):
    x, y, r, b = box
    hsv = cv2.cvtColor(page.image[y:b, x:r], cv2.COLOR_BGR2HSV)
    return cv2.countNonZero(cv2.inRange(hsv, low, high)) / ((r - x) * (b - y))


def _green(page, box):
    return _coverage(page, box, (28, 95, 155), (55, 255, 255))


def _pink(page, box):
    return _coverage(page, box, (145, 95, 170), (179, 255, 255))


def _result(name, action, x, y, title=''):
    # Only the race title identifies the tab. A dirt race can be a mile long.
    tracks = [key for key, label in TRACKS.items() if label in title]
    return dict(page=name, actions={action: dict(point=[x, y])},
                track=tracks[0] if len(tracks) == 1 else None)


def _preview(page, title):
    # The middle white button opens results. Its adjacent green button starts
    # the race animation. OCR often misses one or two glyphs on the white one.
    result = _line(page, (145, 1125, 350, 1220))
    watch = _line(page, (360, 1125, 570, 1220))
    if ('查看' in result or '结果' in result or '前往赛事' in watch):
        if (page.has('返回', (0, 1125, 145, 1220))
                and (page.has('战术', (330, 605, 710, 775))
                     or page.has('基础能力', (325, 155, 700, 220)))
                and _coverage(page, (175, 1152, 325, 1196), (0, 0, 200), (179, 50, 255)) > .45
                and _green(page, (385, 1153, 540, 1195)) > .45):
            return _result('preview', 'view_result', 250, 1175, title)
    return None


def _table_or_reward(page, title):
    side = _line(page, (560, 430, 715, 500))
    middle = _line(page, (210, 1120, 500, 1230))
    if (('回放' in side or '下一页' in middle)
            and _green(page, (240, 1154, 475, 1202)) > .65
            and _green(page, (115, 635, 655, 649)) < .3):
        return _result('ranking', 'next_ranking', 358, 1178, title)

    # The rewards panel is also visible before the points overlay. Wait for
    # the pair of illustrated footer buttons. Never expose the pink rematch.
    if (('排名表' in side or page.has('参赛奖励', (10, 610, 245, 670)))
            and _green(page, (115, 635, 655, 649)) > .7
            and _green(page, (423, 1204, 597, 1228)) > .55
            and (_pink(page, (123, 1204, 279, 1224)) > .25
                 or page.has('下一步', (370, 1150, 680, 1255)))):
        return _result('reward', 'leave_reward', 520, 1213, title)
    return None


def _weekend_bonus(page):
    # A regular race can fill the weekend gauge and then reveal a gift.
    # Neither overlay completes the race. Wait for the single green Continue.
    if (not page.find('周末挑战', (185, 12, 555, 110))
            or not page.find('奖励', (245, 90, 505, 190))
            or any(page.has(s) for s in ('参赛', '消耗', '购买', '支付', '取消', '赛事详情'))
            or not page.find('继续', (285, 1145, 445, 1230))
            or _green(page, (240, 1155, 477, 1215)) <= .65):
        return None
    if (page.has('周末槽提升', (155, 485, 600, 610))
            or _coverage(page, (250, 910, 438, 980), (0, 140, 135), (8, 255, 255)) > .75):
        return _result('points', 'next_points', 360, 1185)
    return None


def observe_result(image, tokens):
    """Return at most one navigation target in the caller's 720x1280 frame."""
    if not isinstance(image, np.ndarray) or image.shape != (1280, 720, 3) or image.dtype != np.uint8:
        return None
    page = Page(image, tokens)
    if any(page.has(s) for s in ('连接中', '加载中', '最终战', '选择道具', '回复竞技值')):
        return None
    if page.has('周末挑战'):
        return _weekend_bonus(page)

    # Award animation covers the points overlay. Wait for the pink rewards
    # label and diagonal ribbon, even if the title was recognized earlier.
    banner = _line(page, (25, 150, 690, 280))
    if '位更新' in banner or '最高段位' in banner:
        if (_pink(page, (292, 586, 424, 604)) > .3
                and _coverage(page, (129, 845, 269, 872), (46, 105, 162), (90, 255, 255)) > .5):
            return _result('promotion', 'next_promotion', 360, 1130)
        return None

    # Promotion can start directly from the points breakdown, before the
    # usual green Continue button appears. Keep the target between both
    # reward buttons even when there is no Continue caption.
    if (page.has('对抗赛', (100, 25, 625, 265)) or page.has('月度', (170, 35, 560, 190))):
        details = _line(page, (120, 875, 590, 1045))
        if (('积分明细' in details or ('排名' in details and '比赛详情' in details))
                and _coverage(page, (159, 890, 550, 1016), (0, 0, 154), (179, 50, 210)) > .45):
            return _result('points', 'next_points', 360, 1185)

    preview = _line(page, (15, 5, 700, 75))
    if '常规赛' in preview:
        return _preview(page, preview)
    title = _line(page, (10, 495, 690, 545))
    if '常规赛' in title:
        return _table_or_reward(page, title)
    return None
