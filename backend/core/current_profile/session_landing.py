"""Read the current session's landing screen without authenticating or selecting a user."""
import re

import cv2

from core.page_identity import PageIdentity
from core.session_recovery import conflict_button, disconnect_button


def read_tokens(image, ocr):
    """Single OCR pass. Never refine, persist or compare identity fields."""
    rows, _ = ocr(image)
    return [
        dict(text=text, confidence=float(confidence), bbox=[
            int(min(p[0] for p in box)), int(min(p[1] for p in box)),
            int(max(p[0] for p in box)), int(max(p[1] for p in box)),
        ])
        for box, text, confidence in rows or []
    ]


def requires_user(tokens):
    # A daily sign-in reward is a game notice, not an SDK sign-in screen.
    for token in tokens:
        if token.get('confidence', 0) < .75 or token['bbox'][1] >= 1100:
            continue
        text = ''.join(token['text'].split())
        if text in {'登录', '立即登录', '快速登录', '开始登录', '点击屏幕开始', '账号密码', '选择账号', '重试登录'}:
            return True
        if any(label in text for label in (
                '登录记录', '登录失败', '切换账号', '切换其他账号', '切换帐号', '其他账号登录',
                '请输入账号', '请输入手机号', '密码登录', '账号登录', '手机登录', '验证码',
                '输入密码', '账号或密码', '密码错误', '实名认证', '用户协议与隐私政策',
                '人机验证', '安全验证', '返回标题页面？', '是否返回标题')):
            return True
    return False


def observe(image, tokens, *, raw=None):
    result = dict(page='unknown', actions={})
    if image is None or image.shape[:2] != (1280, 720):
        return result
    good = [t for t in tokens if t['confidence'] >= .9]
    if conflict_button(image, tokens):
        return dict(page='connection_conflict', actions={})
    if disconnect_button(image, tokens):
        return dict(page='connection_interrupted', actions={})
    if requires_user(tokens):
        return dict(page='auth_blocked', reason='login_required', actions={})
    result['game_header_detected'] = any((t['text'].startswith('Ver.') for t in good))

    def within(t, box):
        a, b, c, d = t['bbox']
        x0, y0, x1, y1 = box
        return x0 <= a and y0 <= b and (c <= x1) and (d <= y1)

    def find(text, box=(0, 0, 720, 1280)):
        matches = [t for t in good if t['text'].replace(' ', '') == text and within(t, box)]
        return matches[0] if len(matches) == 1 else None

    def action(name, token):
        if token:
            x0, y0, x1, y1 = token['bbox']
            result['actions'][name] = dict(point=[(x0 + x1) // 2, (y0 + y1) // 2])

    footer_loading = [t for t in tokens if t.get('confidence', 0) >= 0.75 and within(t, (470, 1180, 715, 1280)) and re.fullmatch('(?:加载中|正在加载(?:中)?)[.．。…⋯·•]*', re.sub('\\s+', '', t['text']))]
    if len(footer_loading) == 1:
        result.update(page='loading', game_loading=True, loading_phase='home_overlay')
        return result
    from core.passive_tutorial import detect as detect_tutorial, pager_identity
    pager = pager_identity(image)
    if pager:
        tutorial = detect_tutorial(image, tokens)
        result.update(page='loading', tutorial=pager)
        if tutorial:
            result.update(page='notice', tutorial=tutorial, actions={'close_notice': dict(point=tutorial['point'], text=tutorial['button'])})
        return result
    if find('解锁角色剧情', (180, 20, 540, 120)) and len([t for t in good if t['text'] in {'现可解锁角色剧情', '现可解锁多个剧情', '角色剧情已解锁'} and within(t, (180, 1040, 540, 1140))]) == 1 and find('关闭', (200, 1140, 520, 1250)):
        result['page'] = 'story_unlock'
        action('close_story', find('关闭', (200, 1140, 520, 1250)))
    elif find('解锁剧情', (180, 20, 540, 120)) and find('特别剧情已解锁', (180, 1040, 540, 1140)) and find('关闭', (200, 1140, 520, 1250)):
        result['page'] = 'story_unlock'
        action('close_story', find('关闭', (200, 1140, 520, 1250)))
    elif find('解锁角色剧情', (180, 300, 540, 500)) and find('现可解锁角色剧情', (180, 650, 540, 760)) and find('关闭', (200, 780, 520, 900)):
        result['page'] = 'story_unlock'
        action('close_story', find('关闭', (200, 780, 520, 900)))
    elif find('解锁主线剧情', (180, 300, 540, 500)) and find('主线剧情已解锁', (180, 650, 540, 760)) and find('关闭', (200, 780, 520, 900)):
        result['page'] = 'story_unlock'
        action('close_story', find('关闭', (200, 780, 520, 900)))
    elif find('公告', (200, 20, 520, 120)) and find('关闭', (200, 1100, 520, 1250)):
        result['page'] = 'notice'
        action('close_notice', find('关闭', (200, 1100, 520, 1250)))
    elif len([t for t in good if t['text'].endswith('通知') and within(t, (150, 300, 600, 500))]) == 1 and find('关闭', (100, 780, 280, 900)) and (len([t for t in good if t['text'].startswith('前往') and within(t, (400, 780, 640, 900))]) == 1):
        result['page'] = 'notice'
        action('close_notice', find('关闭', (100, 780, 280, 900)))
    elif (ui := PageIdentity(image)).home(tokens):
        result['page'] = 'home'
        action('open_menu', find('菜单', (580, 25, 715, 105)) or ui.find('菜单'))
    elif find('手纲小姐的建议', (200, 500, 520, 600)) and len([t for t in good if re.fullmatch('(?:加载中|正在加载(?:中)?)[.．。…⋯·•]*', re.sub('\\s+', '', t['text'])) and within(t, (470, 1180, 690, 1270))]) == 1:
        result.update(page='loading', game_loading=True)
    elif any((t['text'] == '连接中' or '正在启动游戏' in t['text'] for t in good)):
        result['page'] = 'loading'

    if result['page'] in {'unknown', 'loading'}:
        from core.title_screen import title_page, title_logo
        if title_page(image, tokens) or title_logo(image, tokens):
            return dict(page='auth_blocked', reason='login_required', actions={})
    task_surface = PageIdentity(image).story_surface()
    harvest_modal = None
    if result['page'] == 'unknown' and (not task_surface):
        from core.autonomous_training.harvest_observer import observe_harvest
        if raw is None:
            raw = cv2.imencode('.png', image)[1].tobytes()
        harvest_modal = observe_harvest(raw, tokens, allow_animation_taps=False)
    if result['page'] == 'unknown' and (not task_surface) and (harvest_modal is None):
        from core.passive_popup import detect
        passive = detect(image, tokens)
        if passive:
            result.update(page='notice', passive_popup=passive['kind'])
            result['actions']['close_notice'] = dict(point=passive['point'], text=passive['button'])
    if result['page'] == 'unknown' and (not task_surface) and (harvest_modal is None):
        dismiss = [t for t in good if re.sub('\\s+', '', t['text']) in {'关闭', '取消'} and within(t, (60, 500, 660, 1250))]
        if len(dismiss) == 1:
            token = dismiss[0]
            x0, y0, x1, y1 = token['bbox']
            cx, cy = ((x0 + x1) // 2, (y0 + y1) // 2)
            patch = cv2.cvtColor(image[cy - 20:cy + 20, cx - 80:cx + 80], cv2.COLOR_BGR2HSV)
            if patch.size and float(((patch[:, :, 1] < 65) & (patch[:, :, 2] > 175)).mean()) > 0.65 and PageIdentity(image).dialog_above(cy):
                result['page'] = 'notice'
                action('close_notice', token)
    return result
