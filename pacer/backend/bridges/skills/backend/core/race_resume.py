"""A visible, already-entered race. This never authorizes entry or ticket use."""
import re

import cv2
import numpy as np


def resume_prompt(image, tokens, *, confidence=.95):
    """Read the detached game's identity and the right green 继续, never its siblings."""
    if image is None or image.shape[:2] != (1280, 720):
        return None
    if not any(''.join(t['text'].split()) == '继续比赛'
               and 240 <= t['bbox'][0] < t['bbox'][2] <= 480
               and 360 <= t['bbox'][1] < t['bbox'][3] <= 450 for t in tokens):
        return None

    def one(pattern, left, top, right, bottom, threshold=confidence):
        hits = []
        for t in tokens:
            x, y, r, b = t['bbox']
            text = ''.join(t['text'].split())
            if (t['confidence'] >= threshold and left <= x < r <= right and top <= y < b <= bottom
                    and re.fullmatch(pattern, text)):
                hits.append((text, [(x+r)//2, (y+b)//2]))
        return hits[0] if len(hits) == 1 else None

    # A partial modal must not fall through to a ticket/arena button behind it.
    partial = dict(page='race_resume', actions={})
    if not (one('继续比赛', 240, 360, 480, 450)
            and one('参赛中的优俊少女', 15, 510, 250, 580)):
        return partial
    course = one(r'.+(?:困难|简单|普通)|团队竞技场|团队赛事', 20, 450, 450, 525, .9)
    horse = one('.+', 250, 610, 510, 650)
    score = one(r'(?:[0-9]{1,3}(?:[,，][0-9]{3})+|[0-9]+)', 380, 650, 520, 720)
    button = one('继续', 390, 760, 680, 900)
    if not (course and horse and score and button):
        return partial
    if any(t['confidence'] >= .8 and re.search('使用道具|购买|支付|消耗|兑换|充值|是否|确认删除|确定删除', t['text'])
           for t in tokens):
        return partial
    x, y = button[1]
    hsv = cv2.cvtColor(image[y-18:y+18, x-70:x+70], cv2.COLOR_BGR2HSV)
    green = cv2.inRange(hsv, (29, 85, 145), (80, 255, 255))
    if np.mean(green > 0) < .45:
        return partial
    course, difficulty = re.fullmatch(r'(.+?)(困难|简单|普通)?', course[0]).groups()
    if course in ('特殊月光奖', '特殊木星杯'):
        course = course.removeprefix('特殊')
    return dict(page='race_resume', resume_course=course, difficulty=difficulty,
                resume_horse_name=horse[0], resume_horse_score=int(re.sub('[,，]', '', score[0])),
                actions={'resume_race': dict(point=button[1])})


def resume_identity(observed):
    """Bind two independent reads to the same race without inventing a ticket receipt."""
    button = observed.get('actions', {}).get('resume_race') or {}
    point = button.get('point') or []
    score = observed.get('resume_horse_score')
    if (observed.get('page') == 'race_resume' and observed.get('frame_sha256') and observed.get('endpoint')
            and observed.get('resume_course') and observed.get('resume_horse_name')
            and type(score) is int and score > 0 and set(button) == {'point'}
            and len(point) == 2 and 390 <= point[0] <= 680 and 760 <= point[1] <= 900):
        return dict(endpoint=observed['endpoint'], course=observed['resume_course'],
                    difficulty=observed.get('difficulty'), name=observed['resume_horse_name'], score=score)
    return None
