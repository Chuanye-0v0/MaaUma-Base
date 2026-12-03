"""Tutorial carousel and Racing Carnival hub navigation."""
import re


def tutorial(page, context, text, home, finish):
    # Must run BEFORE carnival_hub because page 1 embeds a miniature carnival_hub thumbnail!
    tutorial_btn = page.button(
        'continue_notice', ('继续', '关闭'), (180, 1130, 540, 1265),
        effect='navigation', resource_kind='free',
    )
    if tutorial_btn and not home and not page.has('活动任务', (480, 950, 715, 1180)) and (
        context.get('context_verified')
        or page.has('上一页', (0, 1130, 180, 1265))
        or any(s in text for s in ['嘉年华', '挑战槽', '迷你胡萝卜果冻'])
    ):
        return finish('carnival_notice', 'native_carnival_tutorial_carousel', tutorial_btn, requires_context=False)


def _add_track_actions(page, actions, ongoing, challenge_banner_active):
    # Track grid 1..4 inside the carnival_hub scroll container (x=15..705, y=472..940).
    heading = page.find('嘉年华赛事', (0, 220, 720, 820))
    track_keywords = ('草地', '泥地', '困难', '普通', '简单', '短距离', '英里', '中距离', '长距离')
    tracks_rendered = bool(
        heading
        or any(
            any(k in t['text'] for k in track_keywords)
            for t in page.rows((25, 472, 695, 940))
        )
    )
    challenge_section_toks = [
        tok
        for key in ('挑战赛事', '挑战槽', '距离出现', '参与嘉年华赛事')
        for tok in [page.find(key, (0, 420, 720, 760))]
        if tok
    ]
    if heading:
        grid_top = heading['bbox'][3] + 10
    elif challenge_section_toks:
        challenge_floor = max(t['bbox'][3] + 40 for t in challenge_section_toks)
        track_tok_tops = [
            t['bbox'][1] - 25
            for t in page.rows((25, 472, 695, 940))
            if t['bbox'][1] > challenge_floor - 40
            and any(k in t['text'] for k in track_keywords)
        ]
        grid_top = max(
            challenge_floor,
            min(track_tok_tops) if track_tok_tops else 743,
            565 if challenge_banner_active else 425,
        )
    else:
        grid_top = 565 if challenge_banner_active else 425
    row_h, row_gap = 134, 10
    grid_rows = (
        (grid_top, grid_top + row_h),
        (grid_top + row_h + row_gap, grid_top + row_h * 2 + row_gap),
    )
    grid_cols = ((25, 355), (365, 695))
    # Scroll container is bounded by y=472..940 (anything below y=940 is covered by 返回/养成/活动任务).
    view_top = 472 if heading and heading['bbox'][3] >= 460 else 0
    view_bottom = 940
    exchange_tok = page.find('兑换', (420, 200, 710, 430))
    cultivate_tok = page.find('养成', (180, 920, 540, 1200))
    for idx in (range(4) if (tracks_rendered and not ongoing) else []):
        r_i, c_i = divmod(idx, 2)
        x0, x1 = grid_cols[c_i]
        y0, y1 = grid_rows[r_i]
        vis_y0 = max(view_top, y0)
        vis_y1 = min(view_bottom, y1)
        if vis_y1 - vis_y0 < 90:
            continue
        cy = (vis_y0 + vis_y1) // 2
        cx = (x0 + x1) // 2
        if exchange_tok:
            ex0, ey0, ex1, ey1 = exchange_tok['bbox']
            if ex0 - 15 <= cx <= ex1 + 15 and ey0 - 15 <= cy <= ey1 + 15:
                continue
        if cultivate_tok:
            ux0, uy0, ux1, uy1 = cultivate_tok['bbox']
            if ux0 - 15 <= cx <= ux1 + 15 and uy0 - 15 <= cy <= uy1 + 15:
                continue
        actions[f'open_track_{idx + 1}'] = dict(
            point=[cx, cy],
            bbox=[x0, vis_y0, x1, vis_y1],
            effect='navigation',
            resource_kind='free',
            basis='anchored_carnival_track_card',
        )
    if not ongoing and page.has('活动任务', (480, 950, 715, 1180)) and (heading or page.has('挑战赛事', (0, 220, 720, 720))):
        actions['hub_scroll_down'] = dict(
            swipe=[360, 860, 360, 500, 400],
            effect='navigation',
            resource_kind='free',
            basis='anchored_carnival_hub_scroll',
        )
        actions['hub_scroll_up'] = dict(
            swipe=[360, 540, 360, 880, 400],
            effect='navigation',
            resource_kind='free',
            basis='anchored_carnival_hub_scroll',
        )


def hub(page, text, rp, home, finish):
    if page.has('竞速嘉年华', (0, 0, 400, 260)) or (
        page.has('嘉年华赛事', (0, 220, 720, 820)) and page.has('嘉年华积分', (0, 100, 720, 460))
    ):
        if any(s in text for s in ['活动已结束', '尚未开放', '举办期间已结束']):
            return finish('carnival_closed', 'native_carnival_closed', home, event_verified=True, requires_context=False)
        hub_body_ready = any(
            page.has(tok)
            for tok in ('嘉年华赛事', '挑战赛事', '正在参加的比赛', '嘉年华积分', '兑换', '活动任务')
        )
        hub_footer_ready = bool(
            page.has('正在参加的比赛', (0, 440, 400, 620))
            or page.has('活动任务', (480, 950, 715, 1180))
            or page.has('返回', (0, 950, 220, 1180))
        )
        if not (hub_body_ready and hub_footer_ready):
            return finish('loading', 'native_carnival_hub_rendering', {}, requires_context=False)
        actions = dict(home)
        # RP refill trigger (+ button or X/5 counter when rp < 5)
        if rp is not None and rp < 5:
            plus_tok = page.find('+', (580, 15, 718, 115))
            if plus_tok:
                px, py, pr, pb = plus_tok['bbox']
                actions['open_refill'] = dict(
                    point=[(px + pr) // 2, (py + pb) // 2],
                    bbox=plus_tok['bbox'],
                    effect='navigation',
                    resource_kind='free',
                    basis='named_hub_rp_plus',
                )
            else:
                counter_matches = [
                    t for t in page.rows((450, 0, 715, 115))
                    if re.search(r'(?:[:：]\d{2}|^|\D)([0-4])/5(?:\D|$)', t['text'])
                ]
                if counter_matches:
                    cx0, cy0, cx1, cy1 = counter_matches[0]['bbox']
                    actions['open_refill'] = dict(
                        point=[min(705, cx1 + 18), (cy0 + cy1) // 2 + 4],
                        bbox=counter_matches[0]['bbox'],
                        effect='navigation',
                        resource_kind='free',
                        basis='named_hub_rp_counter_plus',
                    )
        ongoing = page.has('正在参加的比赛', (0, 440, 400, 620))
        is_ongoing_challenge = bool(
            ongoing
            and (
                page.has('挑战赛事', (0, 460, 500, 620))
                or any(t['text'] in {'高难', '超高难'} for t in page.rows((0, 460, 500, 620)))
            )
        )
        # Challenge detection (max gauge OR active timed 高难/超高难 banner)
        challenge_full = bool(
            not ongoing
            and (
                page.has('最大', (120, 200, 620, 660))
                or page.has('挑战槽已满')
                or page.has('冲击挑战赛事')
            )
        )
        challenge_banner_active = bool(
            not ongoing
            and (
                page.has('重新挑战加成', (0, 220, 720, 660))
                or page.has('距离赛事结束剩余', (0, 220, 720, 660))
                or page.has('进入挑战', (0, 220, 720, 660))
                or any(t['text'] in {'高难', '超高难'} for t in page.rows((0, 220, 720, 660)))
            )
        )
        if ongoing:
            resume_btn = page.button(
                'resume_race', ('继续比赛', '进入比赛'), (180, 760, 540, 945),
                effect='navigation', resource_kind='free',
            )
            actions.update(resume_btn)
            if is_ongoing_challenge and 'resume_race' in actions:
                actions['enter_challenge'] = dict(actions['resume_race'], basis='named_carnival_ongoing_challenge')
        elif challenge_full or challenge_banner_active:
            enter_btn = page.find(('进入挑战', '挑战'), (250, 260, 700, 660))
            if enter_btn:
                ex, ey, er, eb = enter_btn['bbox']
                pt = [(ex + er) // 2, (ey + eb) // 2]
            elif challenge_banner_active:
                pt = [420, 560]
            else:
                max_tok = page.find('最大', (120, 200, 620, 660)) or page.find('挑战槽', (120, 200, 620, 660))
                pt = (
                    [(max_tok['bbox'][0] + max_tok['bbox'][2]) // 2, (max_tok['bbox'][1] + max_tok['bbox'][3]) // 2]
                    if max_tok else [360, 580]
                )
            actions['enter_challenge'] = dict(
                point=pt,
                effect='navigation',
                resource_kind='free',
                basis='named_carnival_challenge_entry',
            )
        _add_track_actions(page, actions, ongoing, challenge_banner_active)

        missions = [t for t in page.rows((480, 950, 715, 1180)) if t['text'].startswith('活动任')]
        if len(missions) == 1:
            mx, my, mr, mb = missions[0]['bbox']
            actions['open_missions'] = dict(
                point=[(mx + mr) // 2, max(920, my - 22)],
                bbox=missions[0]['bbox'],
                effect='navigation',
                resource_kind='free',
                basis='native_event_mission_icon_caption',
            )
        return finish(
            'carnival_hub',
            'named_racing_carnival_hub',
            actions,
            event_verified=True,
            requires_context=False,
            challenge_full=challenge_full,
            challenge_banner_active=challenge_banner_active,
            ongoing_is_challenge=is_ongoing_challenge,
        )
