"""Shared UI control, home popup, and OCR helpers for ordinary career startup."""
from __future__ import annotations

from pathlib import Path
import re

import cv2
import numpy as np

from core.auto_trainer.ability_ocr_probe import ocr_tokens
from core.auto_trainer.career_start_perception import _home_layout_anchors
from core.coordinates import CoordinateConfig, CoordinateScaler
from core.perception import Perception


def button_boxes(image):
    boxes = [tuple(b['bbox']) for b in Perception().analyze_image(image)['buttons'] if b.get('score', 0) >= .8]
    gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    edges = cv2.Canny(gray, 40, 100)
    contours, _ = cv2.findContours(edges, cv2.RETR_LIST, cv2.CHAIN_APPROX_SIMPLE)
    for contour in contours:
        x, y, w, h = cv2.boundingRect(contour)
        if 70 <= w <= 650 and 30 <= h <= 120 and 1.5 <= w / h <= 12:
            boxes.append((x, y, w, h))
    return boxes


def visible_control(tokens, boxes, labels):
    matches = []
    for token in tokens:
        if token['text'].strip('！!。') not in labels:
            continue
        x0, y0, x1, y1 = token['bbox']
        x, y = (x0 + x1) / 2, (y0 + y1) / 2
        containing = [box for box in boxes if box[0] <= x < box[0] + box[2] and box[1] <= y < box[1] + box[3]]
        if containing:
            matches.append((round(x), round(y)))
    unique = set(matches)
    return list(unique)[0] if len(unique) == 1 else None


def detect_dismissible_home_popup(tokens, boxes):
    """Detect only real modal confirmation/notice dialogs, never floating badges."""
    modal_tokens = [
        t for t in tokens
        if 120 <= (t['bbox'][1] + t['bbox'][3]) / 2 <= 1120
        and not (t['bbox'][0] >= 540 and t['bbox'][1] >= 540)
    ]
    modal_text = ''.join(t['text'] for t in modal_tokens)
    if not modal_text:
        return None
    if any(t in modal_text for t in (
        '放弃', '最终确认', '协助卡编成', '选择育成优俊少女', '选择养成优俊少女',
    )):
        return None
    is_pass_renewal = (
        ('因子通行证' in modal_text or '训练通行证' in modal_text
         or ('通行证' in modal_text and any(k in modal_text for k in ('续费', '到期', '过期', '重置', '高级通行证', '特权'))))
        and ('取消' in modal_text or '关闭' in modal_text)
    )
    if is_pass_renewal:
        center = visible_control(modal_tokens, boxes, {'取消', '关闭'})
        if center is not None:
            return ('pass_renewal_cancel', center)
        return None
    if any(t in modal_text for t in (
        '训练值', 'TP', '萝卜', '宝石', '充值', '购买', '支付',
    )):
        return None
    has_activity_cue = ('活动确认' in modal_text) or ('要前往活动页面吗' in modal_text)
    has_activity_go = any(lbl in modal_text for lbl in ('前往活动首页', '前往活动页面', '前往活动'))
    if has_activity_cue and has_activity_go:
        center = visible_control(modal_tokens, boxes, {'取消'})
        if center is not None:
            return ('activity_confirm', center)
        return None
    if (any(t in modal_text for t in ('公告', '通知', '活动通知'))
            and not any(t in modal_text for t in (
                '选择剧本', '育成剧本', '剧本选择', '选择养成剧本', '选择育成剧本',
                '选择继承', '继承优俊少女', '强化编成',
            ))):
        center = visible_control(modal_tokens, boxes, {'取消', '关闭'})
        if center is not None:
            return ('notice_popup', center)
    return None


def resource_quantity(text, kind):
    if kind == 'tp_items':
        patterns = (r'(?:使用|消耗)(?:数量)?[:：]?(\d+)个', r'使用数量[:：]?(\d+)')
    else:
        patterns = (r'(?:消耗|使用)(?:胡萝卜|萝卜|宝石)[:：]?(\d+)', r'(\d+)(?:个)?(?:胡萝卜|萝卜|宝石)')
    values = {int(m) for pattern in patterns for m in re.findall(pattern, text)}
    return values.pop() if len(values) == 1 and next(iter(values)) > 0 else None


def home_hud_verified(image, tokens, text):
    anchors = _home_layout_anchors(image)
    if ('TP' in text and 'RP' in text) or anchors[0]:
        return True
    return all(anchors[1:]) and any(
        re.fullmatch(r'\d{1,3}/100', token['text'])
        and 205 < token['bbox'][0] < 400 and token['bbox'][1] < 80
        for token in tokens)


def menu_icon_center(image):
    coordinates = CoordinateConfig(Path(__file__).resolve().parents[2] / 'config/coordinates.json')
    center = CoordinateScaler(coordinates.reference_size, (720, 1280)).scale_point(*coordinates.point('training_menu', 'menu'))
    x, y = center
    crop = image[max(0, y - 40):min(1280, y + 40), max(0, x - 40):min(720, x + 40)]
    hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (0, 40, 40), (35, 255, 215))
    _, _, stats, _ = cv2.connectedComponentsWithStats(mask)
    bars = [(bx, by, w, h) for bx, by, w, h, area in stats[1:] if 15 <= w <= 60 and 2 <= h <= 12 and w / h >= 3 and area > w * h * .6]
    bars.sort(key=lambda b: b[1])
    for index in range(len(bars) - 2):
        group = bars[index:index + 3]
        if max(b[0] for b in group) - min(b[0] for b in group) <= 6 and all(5 <= group[i + 1][1] - group[i][1] <= 22 for i in (0, 1)):
            return (x - 40 + round(sum(b[0] + b[2] / 2 for b in group) / 3),
                    y - 40 + round(sum(b[1] + b[3] / 2 for b in group) / 3))
    return None


def setup_ocr(image, reader):
    """Keep lower-confidence safety labels for the guide, never for setup actions."""
    from core.auto_trainer.ability_ocr_probe import _default_ocr_reader
    from core.career_runtime.screen import boxed_ocr_rows

    rows = []

    def capture(frame):
        current = reader or _default_ocr_reader().read_regions
        rows.extend((current(frame) if callable(current) else current.read_regions(frame)) or ())
        return rows

    tokens = ocr_tokens(image, capture)
    guide_tokens = [dict(text=text, confidence=score, bbox=box)
                    for text, score, box in boxed_ocr_rows(image, rows)]
    return tokens, guide_tokens or tokens


def retained_reference_matches(image, key, references):
    """Only compare retained selected settings, never select/auto-form them."""
    if not references or key not in references:
        return False
    entry = references[key]
    reference = cv2.imread(str(entry['path']))
    if reference is None:
        return False
    reference = cv2.resize(reference, (720, 1280))
    x0, y0, x1, y1 = entry['roi']
    if not (0 <= x0 < x1 <= 720 and 0 <= y0 < y1 <= 1280):
        return False
    actual = image[y0:y1, x0:x1]
    expected = reference[y0:y1, x0:x1]
    return float(cv2.matchTemplate(actual, expected, cv2.TM_CCOEFF_NORMED)[0, 0]) >= .97
