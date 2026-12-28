"""Fixed UI anchors from our own captures; no identity or resource-value inference."""
import json
from functools import lru_cache
from pathlib import Path
import cv2
import numpy as np
ASSETS = Path(__file__).with_name('page_assets')

@lru_cache(maxsize=1)
def _manifest():
    return json.loads((ASSETS / 'anchors.json').read_text(encoding='utf8'))

@lru_cache(maxsize=128)
def _template(name, scale=1):
    image = cv2.imread(str(ASSETS / name))
    return cv2.resize(image, None, fx=scale, fy=scale) if image is not None and scale != 1 else image

def tp_rp_status_hud(hsv: np.ndarray) -> bool:
    """The fixed status controls also identify homes with a silver rank badge."""
    tp = hsv[27:66, 162:207]
    rp = hsv[27:66, 405:453]
    orange_tp = np.mean((tp[:, :, 0] >= 5) & (tp[:, :, 0] <= 38)
                       & (tp[:, :, 1] > 70) & (tp[:, :, 2] > 100))
    blue_rp = np.mean((rp[:, :, 0] >= 90) & (rp[:, :, 0] <= 125)
                     & (rp[:, :, 1] > 55) & (rp[:, :, 2] > 120))
    plus = [hsv[45:78, 365:395], hsv[44:78, 570:601]]
    green_plus = [np.mean((roi[:, :, 0] >= 38) & (roi[:, :, 0] <= 92)
                         & (roi[:, :, 1] > 70) & (roi[:, :, 2] > 80)) for roi in plus]
    return bool(orange_tp > .15 and blue_rp > .15 and min(green_plus) > .35)


class PageIdentity:
    """Per-frame, lazy visual fallback. A match never authorizes a click itself."""

    def __init__(self, image):
        self.image = image
        self.cache = {}

    def find(self, text, box=(0, 0, 720, 1280), *, group='hub'):
        key = (text, tuple(box), group)
        if key in self.cache:
            return self.cache[key]
        found = []
        if self.image is not None and self.image.shape[:2] == (1280, 720):
            for anchor in _manifest():
                if anchor['text'] != text or anchor['group'] != group:
                    continue
                a, b, c, d = anchor['search']
                a, b, c, d = (max(a, box[0]), max(b, box[1]), min(c, box[2]), min(d, box[3]))
                scales = (1, 0.99, 1.01) if text == '养成' and group == 'hub' else (1,)
                for scale in scales:
                    source = _template(anchor['file'], scale)
                    if source is None or c - a < source.shape[1] or d - b < source.shape[0]:
                        continue
                    region = self.image[b:d, a:c]
                    _, score, _, point = cv2.minMaxLoc(cv2.matchTemplate(region, source, cv2.TM_CCOEFF_NORMED))
                    x, y = point
                    h, w = source.shape[:2]
                    error = float(np.abs(region[y:y + h, x:x + w].astype(np.float32) - source).mean())
                    if score >= 0.94 and error <= 18:
                        found.append(dict(text=text, confidence=float(score), bbox=[a + x, b + y, a + x + w, b + y + h], source='local_ui_template'))
                        break
        unique = []
        for token in found:
            a, b, c, d = token['bbox']
            if not any((abs(a + c - (t['bbox'][0] + t['bbox'][2])) <= 24 and abs(b + d - (t['bbox'][1] + t['bbox'][3])) <= 24 for t in unique)):
                unique.append(token)
        result = unique[0] if len(unique) == 1 else None
        self.cache[key] = result
        return result

    def home(self, tokens=()):
        image = self.image
        if image is None or image.shape[:2] != (1280, 720):
            return False
        hsv = cv2.cvtColor(image[1230:1265, 285:460], cv2.COLOR_BGR2HSV)
        selected = ((hsv[:, :, 0] >= 80) & (hsv[:, :, 0] <= 115) & (hsv[:, :, 1] > 80) & (hsv[:, :, 2] > 150)).mean() > 0.2

        def control(text, box):
            visual = self.find(text, box)
            if visual:
                return True
            labels = [t for t in tokens if t.get('confidence', 0) >= 0.9 and t['text'].replace(' ', '') == text and (box[0] <= t['bbox'][0] < t['bbox'][2] <= box[2]) and (box[1] <= t['bbox'][1] < t['bbox'][3] <= box[3])]
            if len(labels) != 1:
                return False
            a, b, c, d = labels[0]['bbox']
            patch = cv2.cvtColor(image[b:d, a:c], cv2.COLOR_BGR2HSV)
            green = (patch[:, :, 0] >= 25) & (patch[:, :, 0] <= 85) & (patch[:, :, 1] > 80)
            return bool(green.any() and np.median(patch[:, :, 2][green]) > 180 and (((patch[:, :, 1] < 60) & (patch[:, :, 2] > 220)).mean() > 0.08))
        if not (selected and control('养成', (380, 1000, 720, 1170))):
            return False
        if control('菜单', (580, 25, 715, 105)):
            return True
        # Top-right floating widgets can occlude the menu button on an undimmed Home screen.
        if self.dialog_above(1050) or self.story_surface():
            return False
        if float(np.percentile(image[28:68, 190:390], 90)) < 210.0:
            return False
        good = []
        for t in tokens:
            if t.get('confidence', 0) >= 0.9:
                txt = t.get('text', '').replace(' ', '')
                box = t.get('bbox')
                if isinstance(box, (list, tuple)) and len(box) == 4:
                    good.append((txt, box))

        def has_box(text, box):
            x0, y0, x1, y1 = box
            return any(txt == text and x0 <= b[0] < b[2] <= x1 and y0 <= b[1] < b[3] <= y1 for txt, b in good)

        modal_words = {'取消', '关闭', '确定', '确认', '继续', '跳过', '购买', '支付', '前往养成',
                       '登录', '重试', '验证码', '密码', '充值', '消耗', '返回标题页面'}
        if any(40 <= b[0] < b[2] <= 680 and 480 <= b[1] < b[3] <= 1020
               and (txt in modal_words or '删除数据' in txt or '其他设备' in txt
                    or txt.startswith('是否') or '确认购买' in txt) for txt, b in good):
            return False
        # The club shortcut and menu can both be covered. Preserve the original
        # OCR route; otherwise require evidence on both sides of the active tab.
        siblings = ('强化编成', '剧情', '赛事', '招募')
        tabs = {tab for tab in siblings if has_box(tab, (0, 1215, 720, 1278))}
        named_home = has_box('团队等级', (5, 15, 190, 80)) and has_box('主页', (280, 1215, 440, 1278))
        if named_home and tabs and has_box('社团', (5, 1080, 145, 1165)):
            return True

        if not self.find('养成', (380, 1000, 720, 1170)):
            return False
        left = bool(tabs.intersection(('强化编成', '剧情')) or self.find('强化编成', (0, 1180, 160, 1280)))
        right = bool(tabs.intersection(('赛事', '招募')) or self.find('赛事', (460, 1180, 580, 1280))
                     or self.find('招募', (580, 1180, 710, 1280)))
        # The event carousel also checks fresh frames without running OCR.
        return left and right and (named_home or tp_rp_status_hud(cv2.cvtColor(image[:80], cv2.COLOR_BGR2HSV)))

    def races(self):
        return bool(self.find('赛事', (0, 130, 300, 230)) and (self.find('日常安排', (70, 1010, 360, 1140)) or self.find('团队竞技场', (70, 850, 360, 990))))

    def story_surface(self):
        return any((self.find(text, group='event') for text in ('活动剧情', '剧情播放确认', '播放确认', '跳过确认', '轮盘德比', '轮盘设置')))

    def dialog_above(self, button_y):
        """A modal header, not merely a white patch beneath an OCR label."""
        hsv = cv2.cvtColor(self.image[20:button_y - 40, 30:690], cv2.COLOR_BGR2HSV)
        green = (hsv[:, :, 0] >= 25) & (hsv[:, :, 0] <= 85) & (hsv[:, :, 1] > 100) & (hsv[:, :, 2] > 190)
        rows = (green.mean(axis=1) > 0.8).astype(np.uint8)
        return bool(np.any(np.convolve(rows, np.ones(15), mode='valid') == 15) or self.find('兑换积分到期通知', (150, 300, 600, button_y - 40), group='notice'))
