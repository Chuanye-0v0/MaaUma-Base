"""Interruptions, RP recovery, mission claims and race settlement dialogs."""
import re

import cv2


def interruptions(page, text, home, finish):
    # Account conflict / network error
    if any(s in text for s in ['账号在其他地方登录', '账号已在其他设备', '帐号在其他地方']):
        return finish('connection_conflict', 'racing_carnival_account_conflict')
    if all(s in text for s in ['网络错误', '重试']):
        return finish(
            'carnival_network',
            'native_network_error',
            page.button('retry_network', '重试', (350, 600, 720, 1150)),
        )

    # Foreign event screens (LOH / Special Transfer / Strongest Team)
    if (
        page.has('英杰集结战', (0, 0, 250, 80))
        and page.has('特别赛事', (0, 700, 720, 850))
        and page.find('比赛一览', (0, 850, 720, 1050))
    ) or (
        page.find('特殊转队', (0, 0, 250, 80)) and home
    ) or (
        (page.has('目标!最强团队', (0, 0, 350, 80)) or page.has('目标！最强团队', (0, 0, 350, 80))) and home
    ):
        return finish('foreign_event', 'explicit_foreign_event_page', home, requires_context=False)

    # Playback confirmation modal
    if (
        page.has('比赛播放确认', (200, 340, 550, 480))
        and page.has('画面设置', (0, 420, 320, 540))
        and page.has('横屏', (0, 480, 360, 610))
        and page.has('竖屏', (340, 480, 720, 610))
    ):
        actions = page.button('cancel', '取消', (0, 730, 355, 930), effect='navigation', resource_kind='free')
        actions.update(
            page.button('confirm_playback', '确定', (355, 730, 700, 930), effect='navigation', resource_kind='free')
        )
        return finish('carnival_playback_confirm', 'native_race_playback_confirmation', actions)


def refill(page, image, text, rp, cancel, finish):
    if any(s in text for s in ['竞技值', 'RP']) and any(
        s in text for s in ['今日回复次数已达上限', '今天的回复次数已达上限', '已达到今日回复上限', '今日可回复次数已用完']
    ):
        actions = page.button('close_refill_limit', ('关闭', '确定'), (200, 600, 650, 1200))
        return finish('carnival_refill_limit', 'native_daily_refill_limit', actions, recovery_maxed_verified=True)

    if any(s in text for s in ['消耗宝石', '使用宝石', '购买宝石', '充值']) and not page.has('迷你胡萝卜果冻'):
        return finish('carnival_paid', 'paid_resource_not_allowed', cancel or page.button('cancel', ('取消', '关闭'), (0, 650, 720, 1250)))

    if (
        page.has('回复完毕')
        and (page.has('已回复竞技值') or page.has('回复了竞技值') or page.has('竞技值') or page.has('迷你胡萝卜果冻'))
    ) or (
        page.has('回复竞技值')
        and re.search(r'使用\d+个迷你胡萝卜果冻', text)
        and re.search(r'回复\d+竞技值', text)
    ):
        counts = sorted(
            [
                (t['bbox'][0], int(m[1]))
                for t in page.rows((220, 560, 620, 780))
                for m in [re.search(r'(?:[:：]\d{2}|^|\D)([0-5])/5(?:\D|$)', t['text'])]
                if m
            ],
            key=lambda pair: pair[0],
        )
        return finish(
            'carnival_refill_done',
            'native_rp_refill_completed',
            page.button('close_refill_done', '关闭', (200, 740, 520, 1220)),
            rp=counts[-1][1] if counts else None,
        )

    if page.has('回复竞技值') and page.has('迷你胡萝卜果冻') and (
        page.has('获得1点竞技值')
        or page.has('使用后竞技值回复')
        or page.has('回复数量')
        or page.has('消耗数量')
        or page.has('回复后')
        or (page.has('持有数') and page.has('最小') and page.has('最大'))
    ):
        standalone_qty = [re.fullmatch(r'([1-5])', t['text']) for t in page.rows((250, 570, 470, 700))]
        rp_after_rows = [
            re.search(r'(?:[:：]\d{2}|^|\D)([1-5])/5(?:\D|$)', t['text'])
            for t in page.rows((230, 570, 495, 700))
        ]
        rp_after = next((int(m[1]) for m in rp_after_rows if m), None)
        before = page.number((300, 710, 465, 810))
        after = page.number((505, 710, 650, 810))
        quantity = next((int(m[1]) for m in standalone_qty if m), None)
        if quantity is None and rp_after is not None and before is not None and after is not None:
            delta = before - after
            if 1 <= delta <= 5 and delta <= rp_after:
                quantity = delta
        actions = dict(cancel)
        actions.update(page.button('minimum_refill', '最小', (20, 580, 165, 700)))
        actions.update(page.button('maximum_refill', '最大', (555, 580, 705, 700)))
        plus = page.find('+', (440, 580, 580, 700))
        if plus and quantity is not None and quantity < 5:
            x, y, r, b = plus['bbox']
            actions['increase_refill'] = dict(point=[(x + r) // 2, (y + b) // 2], effect='navigation', resource_kind='free')
        minus = page.find('-', (140, 580, 290, 700))
        if minus and quantity is not None and quantity > 1:
            x, y, r, b = minus['bbox']
            actions['decrease_refill'] = dict(point=[(x + r) // 2, (y + b) // 2], effect='navigation', resource_kind='free')
        circles = cv2.HoughCircles(
            cv2.cvtColor(image[585:710, 140:580], cv2.COLOR_BGR2GRAY),
            cv2.HOUGH_GRADIENT, 1, 100, param1=80, param2=22, minRadius=25, maxRadius=48,
        )
        if circles is not None and quantity is not None:
            measured = [(float(x) + 140, float(y) + 585) for x, y, _ in circles[0] if 610 <= float(y) + 585 <= 680]
            for key, left, right, allowed in [
                ('decrease_refill', 150, 280, quantity > 1),
                ('increase_refill', 440, 570, quantity < 5),
            ]:
                found = [(x, y) for x, y in measured if left <= x <= right]
                if len(found) == 1 and allowed and key not in actions:
                    actions[key] = dict(
                        point=[int(found[0][0]), int(found[0][1])],
                        effect='navigation',
                        resource_kind='free',
                        basis='named_refill_measured_circle',
                    )
        if quantity is not None and before is not None and after is not None and before - after == quantity:
            confirm = page.green(
                'confirm_refill',
                (350, 820, 710, 1000),
                effect='resource',
                resource_kind='mini_jelly',
                quantity=quantity,
                stock_before=before,
                stock_after=after,
            )
            if not confirm:
                confirm = page.button(
                    'confirm_refill',
                    ('确定', '使用', '回复'),
                    (350, 820, 710, 1000),
                    effect='resource',
                    resource_kind='mini_jelly',
                    quantity=quantity,
                    stock_before=before,
                    stock_after=after,
                )
            actions.update(confirm)
        return finish(
            'carnival_refill_qty',
            'native_mini_jelly_refill',
            actions,
            quantity=quantity,
            stock_before=before,
            stock_after=after,
            item='mini_jelly',
        )

    if page.has('回复竞技值') and page.has('迷你胡萝卜果冻'):
        # Item selection modal: NEVER expose 宝石 row; ONLY expose 迷你胡萝卜果冻's 使用 button.
        actions = page.button('close_refill_items', ('关闭', '取消'), (150, 840, 570, 1250))
        jelly_tok = page.find('迷你胡萝卜果冻', (40, 180, 500, 860))
        use_tokens = [t for t in page.rows((480, 120, 710, 860)) if t['text'] == '使用']
        if jelly_tok and use_tokens:
            jy = (jelly_tok['bbox'][1] + jelly_tok['bbox'][3]) // 2
            matching = [
                t for t in use_tokens
                if t['bbox'][1] >= jelly_tok['bbox'][1] - 20
                and abs((t['bbox'][1] + t['bbox'][3]) // 2 - jy) <= 75
            ]
            if len(matching) == 1 and page.enabled(matching[0]):
                ux, uy, ur, ub = matching[0]['bbox']
                actions['select_jelly'] = dict(
                    point=[(ux + ur) // 2, (uy + ub) // 2],
                    bbox=matching[0]['bbox'],
                    label='使用',
                    effect='navigation',
                    resource_kind='free',
                    basis='named_mini_jelly_row',
                )
        # Parse stock from jelly row next to 持有数 (exclude lower '竞技值回复 1' row).
        stock = None
        if jelly_tok:
            jy = (jelly_tok['bbox'][1] + jelly_tok['bbox'][3]) // 2
            hold = page.find('持有数', (100, max(0, jy - 5), 320, min(1280, jy + 65)))
            if hold:
                stock = page.number((hold['bbox'][2], hold['bbox'][1] - 8, 460, hold['bbox'][3] + 8))
            if stock is None:
                stock = page.number((120, max(0, jy + 15), 460, min(1280, jy + 58)))
        return finish(
            'carnival_refill_select',
            'native_existing_mini_jelly_selector',
            actions,
            item='mini_jelly',
            stock_before=stock,
        )

    if page.has('回复竞技值') and (page.has('竞技值不足') or page.has('是否回复竞技值')):
        actions = dict(cancel)
        actions.update(page.button('open_refill', ('确定', '回复'), (350, 730, 700, 950)))
        return finish(
            'carnival_refill_prompt',
            'native_insufficient_rp_recovery_prompt',
            actions,
            recovery_needed_verified=True,
            rp=0 if rp is None else rp,
        )


def missions(page, image, context, finish):
    if (
        (context.get('context_verified') or (context.get('pending_operation') or {}).get('resource') == 'claim')
        and page.has('领取成功')
        and page.has('已获得以上奖励')
    ):
        close = page.button('close_claimed', '关闭', (180, 750, 540, 1250))
        return finish('carnival_claimed', 'native_rewards_claimed', close)

    if (page.has('活动任务', (180, 0, 540, 150)) or page.has('限定任务', (180, 0, 540, 150))) and (
        page.has('日常', (0, 80, 360, 210)) or page.has('期间限定', (360, 80, 720, 210))
    ):
        daily_tok = page.find('日常', (0, 80, 360, 210))
        period_tok = page.find('期间限定', (360, 80, 720, 210))
        tab = None
        if daily_tok and period_tok:
            # Active tab has higher saturation / bright green vs gray, OR fallback to visible mission copy
            tab_scores = {}
            for k, tok in (('daily', daily_tok), ('period', period_tok)):
                x, y, r, b = tok['bbox']
                crop = image[max(0, y - 10):min(1280, b + 10), max(0, x - 35):min(720, r + 35)]
                hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
                tab_scores[k] = float(((hsv[:, :, 0] >= 25) & (hsv[:, :, 0] <= 90) & (hsv[:, :, 1] > 80) & (hsv[:, :, 2] > 140)).mean())
            if abs(tab_scores['daily'] - tab_scores['period']) > 0.08:
                tab = 'daily' if tab_scores['daily'] > tab_scores['period'] else 'period'
        if tab is None:
            if page.has('【日常】') or page.has('日常任务'):
                tab = 'daily'
            elif page.has('【期间限定') or page.has('期间限定任务') or page.has('嘉年华积分'):
                tab = 'period'
        actions = page.button('close_missions', '关闭', (0, 1080, 360, 1260))
        actions.update(page.button('tab_daily', '日常', (0, 80, 360, 210)))
        actions.update(page.button('tab_period', '期间限定', (360, 80, 720, 210)))
        claimable = len([t for t in page.rows((480, 180, 710, 1080)) if t['text'] == '领取'])
        if claimable or any(t['text'] == '一键领取' and page.enabled(t) for t in page.rows((340, 1080, 705, 1260))):
            claim_btn = page.button(
                'claim_all', '一键领取', (340, 1080, 705, 1260),
                effect='claim', resource_kind='earned_rewards',
            )
            if claim_btn:
                actions.update(claim_btn)
        return finish('carnival_missions', 'native_event_missions', actions, mission_tab=tab, claimable=claimable)


def settlement(page, context, finish):
    # 3.9 Challenge Race 10-minute expiration notice ("挑战赛事结束 / 距赛事出现已超过10分钟")
    # Must run BEFORE carnival_race_end because "挑战赛事结束" contains substring "赛事结束".
    if page.has('挑战赛事结束', (140, 300, 580, 580)) and (
        page.has('超过10分钟') or page.has('再次挑战') or not page.has('养成', (360, 700, 720, 960))
    ):
        close_exp = page.button(
            'continue_notice', '关闭', (150, 720, 570, 960),
            effect='navigation', resource_kind='free',
        )
        return finish(
            'carnival_notice', 'native_carnival_challenge_expired', close_exp,
            requires_context=False, event_verified=True,
        )

    # Settlement chain (Race End -> Factor -> Rewards -> Points -> Result)
    if page.has('赛事结束', (200, 350, 520, 560)) and not page.has('挑战赛事结束'):
        # STRICT RULE: expose ONLY left 关闭, NEVER right green 养成!
        close = page.button('close_race_end', '关闭', (0, 700, 370, 960), effect='settlement', resource_kind='free')
        return finish('carnival_race_end', 'native_carnival_race_end', close)

    if page.has('获得嘉年华加成因子', (100, 200, 640, 420)):
        btn = page.button('continue_factor', ('继续', '关闭'), (200, 1050, 540, 1260), effect='settlement', resource_kind='free')
        return finish('carnival_factor', 'native_carnival_factor_gained', btn)

    if page.has('获得奖励', (180, 160, 540, 330)):
        btn = page.button('continue_rewards', ('继续', '关闭'), (200, 1050, 540, 1260), effect='settlement', resource_kind='free')
        return finish('carnival_rewards', 'native_carnival_rewards', btn)

    if page.has('获得嘉年华积分', (80, 180, 640, 460)):
        btn = page.button('close_points', ('关闭', '继续'), (200, 680, 540, 1180), effect='settlement', resource_kind='free')
        pts = page.number((220, 560, 520, 740))
        return finish('carnival_points', 'native_carnival_points_gained', btn, points_gained=pts)

    # Race result banner (胜利 / 失败 + 继续)
    if (
        (page.has('胜利', (0, 650, 380, 1050)) or page.has('失败', (0, 650, 380, 1050)))
        and (
            page.has('继续', (300, 1100, 680, 1260))
            or page.has('排名表', (40, 1100, 360, 1260))
            or page.has('名单表', (40, 1100, 360, 1260))
        )
    ):
        outcome = 'win' if page.has('胜利', (0, 650, 380, 1050)) else 'loss'
        btn = page.button('continue_result', ('继续', '下一步'), (300, 1100, 680, 1260), effect='settlement', resource_kind='free')
        if not btn:
            btn = page.green('continue_result', (320, 1140, 680, 1250), min_height=18, effect='settlement', resource_kind='free')
        return finish('carnival_result', 'native_carnival_race_result', btn, outcome=outcome)

    # Quick-result placement reveal after 查看结果 ("第 2 名" + translucent "点击")
    if (
        context.get('context_verified')
        and context.get('pending_entry')
        and not page.has('前往赛事', (320, 1100, 690, 1260))
        and not page.has('养成', (360, 1000, 720, 1280))
    ):
        click_tok = page.find('点击', (200, 960, 520, 1180))
        has_place = (
            page.has('名', (220, 700, 560, 920))
            or any(t['text'].isdigit() for t in page.rows((220, 700, 520, 920)))
        )
        if click_tok and has_place:
            cx, cy, cr, cb = click_tok['bbox']
            return finish(
                'carnival_result',
                'native_carnival_quick_result_tap',
                {
                    'continue_result': dict(
                        point=[(cx + cr) // 2, (cy + cb) // 2],
                        bbox=click_tok['bbox'],
                        effect='settlement',
                        resource_kind='free',
                        basis='named_quick_result_tap',
                    )
                },
            )
