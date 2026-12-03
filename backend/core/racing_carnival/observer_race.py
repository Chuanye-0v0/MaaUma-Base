"""Lineup, race preview, participant grid and challenge details."""
import re


def lineup(page, image, rp, finish, items_slots_empty):
    if page.has('选择道具', (180, 120, 540, 380)) and (page.has('选中道具') or page.has('请选择道具')):
        modal_settled = (
            page.find('选中道具', (0, 480, 400, 760)) is not None
            or page.find(('参赛!', '参赛'), (350, 790, 680, 960)) is not None
        )
        items_empty = items_slots_empty(image, page) if modal_settled else None
        actions = page.button('cancel', '取消', (40, 790, 360, 960), effect='navigation', resource_kind='free')
        # Parse RP from inside dialog row (e.g., 5/5 -> 4/5 or 0/5; OCR may glue timer '剩余0:00:005/5')
        dialog_rp_tokens = sorted(
            page.rows((200, 740, 640, 870)), key=lambda t: t['bbox'][0]
        )
        dialog_rp_vals = [
            int(m[1])
            for t in dialog_rp_tokens
            for m in [re.search(r'([0-5])/5', t['text'])]
            if m
        ]
        rp_before = dialog_rp_vals[0] if dialog_rp_vals else rp
        # Check cost tokens
        cost_matches = [re.search(r'消耗[:：]?([0-9]+)', t['text']) for t in page.rows((340, 820, 680, 960))]
        known_costs = [int(m[1]) for m in cost_matches if m]
        cost_ok = not any(c != 1 for c in known_costs)
        if rp_before == 0:
            plus = page.find('+', (480, 740, 680, 885))
            if plus:
                px, py, pr, pb = plus['bbox']
                actions['open_refill'] = dict(point=[(px + pr) // 2, (py + pb) // 2], effect='navigation', resource_kind='free')
            else:
                zero_matches = [t for t in dialog_rp_tokens if '0/5' in t['text']]
                if zero_matches:
                    zx, zy, zr, zb = zero_matches[-1]['bbox']
                    actions['open_refill'] = dict(
                        point=[min(700, zr + 24), min(880, zb + 6)],
                        effect='navigation',
                        resource_kind='free',
                    )
        elif items_empty and cost_ok:
            enter = page.green(
                'enter_race',
                (350, 790, 680, 960),
                effect='admission',
                resource_kind='carnival_rp',
                cost=1,
            )
            if not enter:
                enter = page.button(
                    'enter_race', ('参赛!', '参赛'), (350, 790, 680, 960),
                    effect='admission', resource_kind='carnival_rp', cost=1,
                )
            actions.update(enter)
        return finish(
            'carnival_lineup',
            'native_carnival_items_confirm',
            actions,
            items_empty=items_empty,
            rp=rp_before,
        )


def preview(page, image, context, finish, preview_action_points):
    go_tok = page.find('前往赛事', (320, 1100, 690, 1260))
    view_tok = page.find('查看结果', (140, 1100, 405, 1260))
    preview_pts = preview_action_points(image)
    if (go_tok and page.enabled(go_tok)) or (
        view_tok and view_tok.get('enabled') is not False and preview_pts and not preview_pts.get('view_result_locked')
    ):
        actions = page.button('cancel_preview', '返回', (0, 1100, 210, 1260), effect='navigation', resource_kind='free')
        if (
            view_tok
            and view_tok.get('enabled') is not False
            and preview_pts
            and not preview_pts.get('view_result_locked')
        ):
            vx, vy, vr, vb = view_tok['bbox']
            actions['view_result'] = dict(
                point=[(vx + vr) // 2, (vy + vb) // 2],
                bbox=view_tok['bbox'],
                effect='progress',
                resource_kind='free',
                basis='named_carnival_view_result',
            )
        if go_tok and page.enabled(go_tok):
            x, y, r, b = go_tok['bbox']
            actions['continue_race'] = dict(
                point=[(x + r) // 2, (y + b) // 2],
                bbox=go_tok['bbox'],
                effect='progress',
                resource_kind='free',
                basis='named_carnival_go_to_race',
            )
        elif preview_pts:
            actions['continue_race'] = dict(
                point=list(preview_pts['go_to_race']),
                effect='progress',
                resource_kind='free',
                basis='shared_race_preview_geometry',
            )
        return finish(
            'carnival_race_ready',
            'owned_carnival_race_preview',
            actions,
            view_result_locked=bool(preview_pts.get('view_result_locked')) if preview_pts else True,
        )

    if (
        (page.has('嘉年华赛事', (0, 0, 520, 120)) or page.has('挑战赛事', (0, 0, 520, 120)))
        and len([t for t in page.rows((480, 120, 710, 1120)) if '人气第' in t['text']]) >= 2
        and (page.find('继续', (200, 1110, 540, 1260)) or page.find(('参赛!', '参赛'), (200, 1110, 540, 1260)))
    ):
        actions = page.button('open_items', ('继续', '参赛!', '参赛'), (200, 1110, 540, 1260), effect='navigation', resource_kind='free')
        actions.update(page.button('start_race', ('参赛!', '参赛'), (200, 1110, 540, 1260), effect='progress', resource_kind='free'))
        if not context.get('pending_entry'):
            actions.update(page.button('cancel_grid', '返回', (0, 1110, 210, 1260), effect='navigation', resource_kind='free'))
        return finish('carnival_race_grid', 'native_carnival_participant_grid', actions)


def track_detail(page, image, finish, pill_difficulty):
    if (
        page.has('初获第1名奖励', (0, 620, 720, 1080))
        or (
            (page.has('挑战赛事', (100, 100, 620, 460)) or page.has('对手优俊少女信息', (0, 300, 400, 680)))
            and (page.find(('参赛!', '参赛', '选择参赛马娘'), (250, 1020, 700, 1260)) is not None)
        )
    ):
        is_challenge = page.has('挑战赛事') or page.has('高难') or page.has('超高难')
        first_win_claimed = (
            page.has('已完成', (0, 680, 720, 1100)) if page.has('初获第1名奖励', (0, 620, 720, 1080)) else None
        )
        selected_diff, diff_pills = pill_difficulty(image, page)
        actions = page.button('close_detail', ('取消', '关闭', '返回'), (0, 1020, 370, 1260))
        actions.update(
            page.button(
                'open_selection',
                ('选择参赛马娘', '参赛!', '参赛'),
                (250, 1020, 700, 1260),
                effect='navigation',
                resource_kind='free',
            )
        )
        for diff, tok in diff_pills.items():
            x, y, r, b = tok['bbox']
            actions['select_difficulty_' + diff] = dict(
                point=[(x + r) // 2, (y + b) // 2],
                bbox=tok['bbox'],
                effect='navigation',
                resource_kind='free',
            )
        return finish(
            'carnival_detail',
            'native_carnival_track_detail',
            actions,
            event_verified=True,
            requires_context=False,
            is_challenge=is_challenge,
            first_win_claimed=first_win_claimed,
            selected_difficulty=selected_diff,
        )
