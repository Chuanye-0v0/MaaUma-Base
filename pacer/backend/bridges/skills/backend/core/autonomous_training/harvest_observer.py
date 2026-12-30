"""Pure offline perception for the autonomous-training settlement route."""
from __future__ import annotations

import hashlib
import re
from pathlib import Path

import cv2
import numpy as np
from core.page_identity import PageIdentity


_FRAME_SHAPE = (1280, 720)


def _strict_expired_actions(good):
    """The only deletion this route accepts is a maintenance-invalidated save."""
    def text(t):
        return re.sub(r'[\s，。！!,.：:？?「」“”]','',str(t['text']))
    def inside(t,l,u,r,b):
        x,y,m,n=t['bbox']
        return l<=x<m<=r and u<=y<n<=b
    def single(names,box):
        candidates=[t for t in good if text(t) in names and inside(t,*box)]
        if len(candidates)!=1:
            return None
        l,u,r,b=candidates[0]['bbox']
        return [int((l+r)//2),int((u+b)//2)]
    title_box=(110,190,610,543)
    deleting=single(('养成数据删除确认',),title_box)
    done=single(('养成数据删除完成','已删除养成数据','养成数据已删除','删除完成'),title_box)
    if not deleting and not done:
        # A partial deletion dialog must not fall through to the controls behind it.
        # The ordinary training-status card also has a Delete link at the top.
        # Only the lower modal button is evidence of a partial deletion prompt.
        if any((text(t)=='删除数据' and t['bbox'][1]>=650)
               or text(t)=='养成数据删除确认' or '养成功能维护前' in text(t) for t in good):
            return dict(page='maintenance_unverified',actions={})
        return None
    content=''.join(text(t) for t in sorted(good,key=lambda a:(a['bbox'][1],a['bbox'][0]))
                    if inside(t,15,305,705,840) and text(t) not in
                    ('养成数据删除确认','养成数据删除完成','删除完成','取消','删除数据','确定','关闭'))
    if any(k in content for k in ('账号','帐号','支付','购买','花费','消耗','萝卜','宝石','无法恢复','删除其他','重新开始养成')):
        return dict(page='maintenance_unverified',actions={})
    if deleting:
        cancel=single(('取消',),(25,650,360,1030))
        remove=single(('删除数据',),(400,650,700,1030))
        if (re.fullmatch(r'养成功能维护前的养成数据无法继续使用请删除该养成数据',content)
                and cancel and remove and abs(cancel[1]-remove[1])<=26):
            return dict(page='maintenance_expired',maintenance_invalidated=True,
                        actions={'delete_expired_training':{'point':remove}})
    if (done or deleting) and re.fullmatch(r'(?:已删除(?:该)?养成数据|养成数据已删除|养成数据删除成功|已成功删除养成数据)',content):
        close=single(('关闭','确定'),(182,650,536,1024))
        if close:
            return dict(page='maintenance_cleared',maintenance_cleared=True,
                        actions={'close_expired_training':{'point':close}})
    return dict(page='maintenance_unverified',actions={})


def verify_free_completion(observed):
    # Recheck the captured target just before dispatch; an old/stale point is not safe.
    point=(observed.get('actions',{}).get('complete_training') or {}).get('point')
    bounds={'cards': (720,840,670), 'legacy': (840,1000,650)}.get(observed.get('finish_layout'))
    if (not bounds or observed.get('page')!='finish_confirm' or not isinstance(point,list)
            or len(point)!=2 or any(type(v)is not int for v in point)
            or not (400<=point[0]<=bounds[2] and bounds[0]<=point[1]<=bounds[1])):
        raise RuntimeError('free_finish_control_unverified')


def _finish_dialog(good,exact,contains,within,normalized,image):
    """Resolve a free completion from either layout. Never use the pink card."""
    if not exact('养成结束确认',(180,250,540,390)):
        return None
    modern=contains('确定要结束养成吗',(135,379,585,490))
    old=contains('即将完成养成',(160,550,560,728))
    answer={'page':'finish_confirm','current_skill_points':None,'actions':{}}
    if modern==old:
        return answer
    label_box=(96,446,625,561) if modern else (90,676,630,836)
    pts=[]
    seen=False
    for t in good:
        if not within(t,label_box):
            continue
        value=normalized(t)
        if value=='剩余技能点数':
            seen=True
        amount=re.fullmatch(r'(剩余技能点数)?([0-9Oo]{1,5})(?:pt)?',value,re.I)
        if amount and (amount[1] or t['bbox'][0]>=350):
            seen=seen or bool(amount[1])
            pts.append(int(re.sub(r'[Oo]','0',amount[2])))
    if not seen or len(set(pts))!=1:
        return answer
    answer['current_skill_points']=pts[0]
    if modern:
        button=exact('完成',(400,720,670,840))
    else:
        # An unrecognised mixed layout must not fall through to the old button.
        if any('指定因子' in normalized(t) for t in good):
            return answer
        button=exact('完成',(400,840,650,1000))
        if button and not _control_enabled(image,button):
            return answer
    if button:
        l,u,r,b=button['bbox']
        if l<r and u<b:
            answer['actions']['complete_training']={'point':[int((l+r)//2),int((u+b)//2)]}
            answer['finish_layout']='cards' if modern else 'legacy'
    return answer


def _observe_scenario_skill_evolution(
    image: np.ndarray,
    good: list[dict],
    within,
    normalized,
    exact,
    evolution_policy: dict | None = None,
) -> dict:
    """Handle the checkbox-based scenario skill evolution selection modal."""
    from core.autonomous_training.skill_evolution import _norm_evo_text

    result: dict = {"page": "skill_evolution_select", "actions": {}}
    banner_tokens = sorted(
        (t for t in good if within(t, (40, 1020, 580, 1095))),
        key=lambda t: (t["bbox"][1], t["bbox"][0]),
    )
    orange_text = "".join(normalized(t) for t in banner_tokens)
    m_rem = re.search(r"还可选择(\d+)", orange_text)
    remaining_choices = int(m_rem.group(1)) if m_rem else 0

    default_want = True
    overrides_norm: dict[str, str] = {}
    if isinstance(evolution_policy, dict):
        master_disabled = evolution_policy.get("enabled") is False
        if (
            master_disabled
            or str(evolution_policy.get("default_branch", "")).strip() in {"skip", "none", "no_evolve"}
        ):
            default_want = False
        overrides_norm = {} if master_disabled else {
            _norm_evo_text(k): str(v).strip()
            for k, v in (evolution_policy.get("overrides") or {}).items()
            if _norm_evo_text(k) and isinstance(v, str) and v.strip()
        }

    card_roi = image[120:1010, 100:690]
    phsv = cv2.cvtColor(card_roi, cv2.COLOR_BGR2HSV)
    pink = (
        (phsv[:, :, 0] >= 140) & (phsv[:, :, 0] <= 179)
        & (phsv[:, :, 1] >= 40) & (phsv[:, :, 2] >= 150)
    ).astype(np.uint8)
    num, _lbl, stats, _cen = cv2.connectedComponentsWithStats(pink)
    pink_cards = sorted(
        (
            (120 + int(stats[i, cv2.CC_STAT_TOP]), int(stats[i, cv2.CC_STAT_HEIGHT]))
            for i in range(1, num)
            if stats[i, cv2.CC_STAT_WIDTH] >= 250 and stats[i, cv2.CC_STAT_HEIGHT] >= 50
        ),
        key=lambda r: r[0],
    )

    cb_roi = cv2.cvtColor(image[120:1010, 25:98], cv2.COLOR_BGR2GRAY)
    cb_edges = cv2.Canny(cb_roi, 30, 90)
    cnts, _ = cv2.findContours(cb_edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    raw_cbs = []
    for c in cnts:
        x, y, w, h = cv2.boundingRect(c)
        if 32 <= w <= 68 and 32 <= h <= 68:
            raw_cbs.append((25 + x + w // 2, 120 + y + h // 2))
    raw_cbs.sort(key=lambda pt: pt[1])
    cb_centers: list[tuple[int, int]] = []
    for cx, cy in raw_cbs:
        if not cb_centers or abs(cy - cb_centers[-1][1]) > 20:
            cb_centers.append((cx, cy))

    prev_y1 = 120
    for y0, height_h in pink_cards:
        y1 = y0 + height_h
        matched_cbs = [pt for pt in cb_centers if y0 - 75 <= pt[1] <= y0 + 25]
        if matched_cbs:
            cb_x, cb_y = min(matched_cbs, key=lambda pt: abs(pt[1] - (y0 - 20)))
        else:
            cb_x, cb_y = 64, max(140, y0 - 20)
        if not (145 <= cb_y <= 995):
            prev_y1 = y1
            continue

        cb_patch = image[max(120, cb_y - 26):min(1010, cb_y + 26), max(25, cb_x - 28):min(98, cb_x + 28)]
        already_checked = False
        if cb_patch.size > 0:
            chsv = cv2.cvtColor(cb_patch, cv2.COLOR_BGR2HSV)
            already_checked = float(
                ((chsv[:, :, 0] >= 35) & (chsv[:, :, 0] <= 85)
                 & (chsv[:, :, 1] >= 80) & (chsv[:, :, 2] >= 120)).mean()
            ) >= 0.08

        base_candidates = sorted(
            (
                t for t in good
                if t["bbox"][0] >= 100 and prev_y1 <= t["bbox"][1] < cb_y
                and not str(t["text"]).strip().startswith(("<", "〈"))
            ),
            key=lambda t: t["bbox"][1],
        )
        base_skill = _norm_evo_text(base_candidates[0]["text"]) if base_candidates else ""
        evolved_candidates = sorted(
            (
                t for t in good
                if 100 <= t["bbox"][0] and t["bbox"][2] <= 690
                and y0 <= t["bbox"][1] and t["bbox"][3] <= y1
                and not str(t["text"]).strip().startswith(("<", "〈"))
            ),
            key=lambda t: t["bbox"][1],
        )
        evolved_skill = _norm_evo_text(evolved_candidates[0]["text"]) if evolved_candidates else ""

        if base_skill in overrides_norm:
            target = overrides_norm[base_skill]
            if target in {"skip", "none", "no_evolve"}:
                want = False
            elif target in {"default", "original", "branch_1", "scenario", "branch_2"}:
                want = True
            else:
                want = (_norm_evo_text(target) == evolved_skill) if evolved_skill else default_want
        else:
            want = default_want

        prev_y1 = y1
        if (not want) and already_checked:
            result["actions"]["select_skill_evolution"] = {"point": [int(cb_x), int(cb_y)]}
            break
        if want and (not already_checked) and remaining_choices > 0:
            result["actions"]["select_skill_evolution"] = {"point": [int(cb_x), int(cb_y)]}
            break

    has_positive_override = any(v not in {"skip", "none", "no_evolve"} for v in overrides_norm.values())
    if "select_skill_evolution" not in result["actions"] and remaining_choices > 0 and (default_want or has_positive_override):
        sb = cv2.cvtColor(image[125:1005, 688:706], cv2.COLOR_BGR2HSV)
        dark_rows = ((sb[:, :, 1] < 80) & (sb[:, :, 2] < 195)).mean(axis=1) >= 0.35
        idx = 0
        best_seg: tuple[int, int] | None = None
        n_rows = len(dark_rows)
        while idx < n_rows:
            if not dark_rows[idx]:
                idx += 1
                continue
            start = idx
            while idx < n_rows and dark_rows[idx]:
                idx += 1
            if idx - start >= 40 and (best_seg is None or (idx - start) > (best_seg[1] - best_seg[0])):
                best_seg = (start, idx)
        if best_seg is not None and best_seg[1] < (n_rows - 30):
            result["actions"]["scroll_skill_evolution"] = {
                "gesture": "swipe",
                "point": [360, 880],
                "end": [360, 420],
            }

    if "select_skill_evolution" not in result["actions"] and "scroll_skill_evolution" not in result["actions"]:
        confirm_tok = exact("确定", (360, 1120, 660, 1240))
        if confirm_tok is not None and _control_enabled(image, confirm_tok):
            left, top, right, bottom = confirm_tok["bbox"]
            result["actions"]["confirm_skill_evolution_selection"] = {
                "point": [(left + right) // 2, (top + bottom) // 2],
            }
    return result


def _bind_evolution_dialog(result, image, good, normalized, exact):
    """Only strong, foreground confirmations may participate in a bounded retry."""
    page = result.get('page')
    action = {'skill_evolution_select': 'confirm_skill_evolution_selection',
              'skill_evolution_confirm': 'confirm_skill_evolution'}.get(page)
    if not action or set(result['actions']) != {action}:
        return
    labels = [s for s in ('觉醒技能进化选择', '技能进化选择', '剧本技能进化选择',
                          '技能进化确认', '剧本技能进化确认') if exact(s, (160, 12, 560, 472))]
    if len(labels) != 1 or any(re.search('消耗|购买|支付|充值|闹钟|重试|删除|密码|验证码', normalized(t)) for t in good):
        return
    title = labels[0]
    x, y = result['actions'][action]['point']
    if not (448 <= x <= 585 and (778 <= y <= 897 or 1132 <= y <= 1220)):
        return
    hsv = cv2.cvtColor(image[y-21:y+21, x-94:x+94], cv2.COLOR_BGR2HSV)
    if np.mean(cv2.inRange(hsv, (32, 90, 130), (86, 255, 255)) > 0) < .45:
        return
    # Bind the text of the dialog, not the animated background or the tap position.
    words = sorted((t['bbox'][1], normalized(t)) for t in good if 105 <= t['bbox'][1] < y-35)
    def digest(parts):
        return hashlib.sha256('\n'.join(parts).encode('utf8')).hexdigest()
    binding = dict(title=title, body=digest([word for _, word in words]))
    if page == 'skill_evolution_select':
        # Checkbox changes can leave all the text unchanged.
        controls = cv2.cvtColor(image[120:1020, 38:91], cv2.COLOR_BGR2HSV)
        checked = cv2.inRange(controls, (35, 80, 120), (85, 255, 255))
        # While a radio fills, its exact area changes. Bind the positions
        # of checked controls instead of hashing an intermediate animation.
        binding['checks'] = [round((y+h/2)/12) for x,y,w,h,area in
                             cv2.connectedComponentsWithStats(checked)[2][1:]
                             if area >= 100 and w < 50 and 12 <= h <= 50]
    if title == '剧本技能进化确认' and y < 900:
        binding['empty'] = (any('尚未选择进化剧本技能' in s for _,s in words)
                            and any('确定要完成养成' in s for _,s in words))
    # A scenario opt-out can reveal the original awakening decision underneath.
    # Match both names, and bind only the explicitly selected, visible single pair.
    if title in ('觉醒技能进化选择', '技能进化选择', '技能进化确认') and y > 1100:
        base = [s for top,s in words if 148 <= top < 191]
        evolved = [s for top,s in words if 380 <= top < 425]
        selected = cv2.cvtColor(image[446:490,40:90], cv2.COLOR_BGR2HSV)
        if (len(base) == len(evolved) == 1 and all(base + evolved)
                and not any(640 <= top <= 1020 for top,_ in words)
                and (title == '技能进化确认' or np.mean(cv2.inRange(selected, (35,80,120), (85,255,255)) > 0) >= .08)):
            binding['pair'] = digest(base + evolved)
    result['evolution_dialog'] = binding


def observe_harvest(raw: bytes, tokens: list[dict], *, allow_navigation=False,
                    allow_animation_taps=True, evolution_policy: dict | None = None,
                    evolution_anchor: tuple[str, str, bool] | None = None) -> dict | None:
    """Return a single recognized settlement page and its safe local actions."""
    image = cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)
    if image is None or image.shape[:2] != _FRAME_SHAPE:
        return None

    result = {
        "page": None,
        "actions": {},
        "frame_sha256": hashlib.sha256(raw).hexdigest(),
        "history_rewards_visible": None,
        "carrot_reward": None,
        "current_skill_points": None,
    }
    good = [token for token in tokens if token.get("confidence", 0) >= 0.9 and _valid_box(token)]

    def normalized(token):
        return re.sub(r"[\s！!。,.，、]", "", str(token["text"]))

    def within(token, box):
        x0, y0, x1, y1 = box
        left, top, right, bottom = token["bbox"]
        return x0 <= left and y0 <= top and right <= x1 and bottom <= y1

    def exact(text, box=(0, 0, 720, 1280)):
        matches = [token for token in good if normalized(token) == text and within(token, box)]
        return matches[0] if len(matches) == 1 else None

    def contains(text, box=(0, 0, 720, 1280)):
        return any(text in normalized(token) and within(token, box) for token in good)

    def add_action(name, text, box, *, enabled=True):
        token = exact(text, box)
        if token is None or (enabled and not _control_enabled(image, token)):
            return
        left, top, right, bottom = token["bbox"]
        result["actions"][name] = {"point": [(left + right) // 2, (top + bottom) // 2]}

    repair = _strict_expired_actions(good)
    if repair is not None:
        return {**result,**repair}
    finish = _finish_dialog(good,exact,contains,within,normalized,image)
    if finish is not None:
        return {**result,**finish}

    # Dialogs are ordered before full pages so a foreground modal always wins.
    if (exact('领取成功', (220, 350, 500, 470))
            and exact('已获得以上奖励', (180, 650, 540, 770))):
        result['page'] = 'activity_points_claim'
        add_action('close_activity_points_claim', '关闭', (220, 780, 500, 900))
    elif ((exact("活动剧情解锁", (180, 350, 540, 960))
         or exact("活动剧情解锁", (180, 0, 540, 120)))
            and (contains("现可解锁", (100, 600, 620, 1140))
                 or exact("活动剧情已解锁", (100, 600, 620, 1140)))):
        result['page'] = 'activity_story_unlock'
        add_action('close_activity_story_unlock', '关闭', (220, 760, 500, 1240))
    elif (exact("获得嘉年华加成技能", (180, 350, 540, 500))
            and exact("优俊少女已获得嘉年华加成技能", (100, 600, 540, 760))):
        result['page'] = 'activity_story_unlock'
        add_action('close_activity_story_unlock', '关闭', (80, 760, 340, 920))
    elif (exact('活动奖励', (160, 0, 590, 220))
          or PageIdentity(image).find('活动奖励', (160, 0, 590, 220), group='event')):
        result['page'] = 'activity_reward_animation'
        add_action('advance_activity_reward', '继续', (220, 1120, 500, 1240))
        if not result['actions'] and allow_animation_taps:
            # Advance the animation at the footer, where Continue appears, not on the chest.
            result['actions']['advance_activity_reward'] = {'point': [360, 1180]}
    elif (contains('获得的活动积分', (0, 180, 600, 800))
          and contains('活动加成总计', (0, 200, 600, 820))):
        result['page'] = 'activity_points_result'
        add_action('next_activity_points', '下一页', (220, 1100, 500, 1270))
        if not result['actions'] and allow_animation_taps:
            # Tap the empty footer to advance the points-counting animation, not the reward list.
            result['actions']['next_activity_points'] = {'point': [360, 1180]}
    elif (contains('已获得以上奖励', (180, 1000, 540, 1200))
          and exact('关闭', (220, 1100, 500, 1270))):
        result['page'] = 'activity_points_claim'
        add_action('close_activity_points_claim', '关闭', (220, 1100, 500, 1270))
    elif (exact("解锁角色剧情", (180, 350, 540, 960))
            and exact("现可解锁角色剧情", (180, 660, 540, 1140))):
        result["page"] = "character_story_unlock"
        add_action("close_character_story_unlock", "关闭", (220, 760, 500, 1240))
        if not result['actions']:
            add_action('close_character_story_unlock', '前往主页', (220, 760, 500, 1240))
    elif (exact("选择因子确认", (160, 320, 570, 490))
          and contains("可额外重新获得因子", (100, 490, 620, 670))
          and contains("直接开始选择因子", (80, 570, 640, 760))):
        # Before the picker, not the final "是否确定获得该因子" dialog.
        result.update(page="factor_result", factor_sheet_kind="extra_roll_notice")
        add_action("return_to_factor_rolls", "取消", (65, 750, 340, 950))
        add_action("enter_factor_picker", "确定", (390, 750, 660, 950))
    elif ((exact("确定因子确认", (180, 0, 540, 120))
           or exact("选择因子确认", (180, 0, 540, 120)))
            and contains("是否确定获得该因子", (150, 1000, 570, 1140))):
        result["page"] = "factor_confirm"
        add_action("confirm_factor_choice", "确定", (400, 1120, 650, 1240))
        if "confirm_factor_choice" not in result["actions"] and exact("取消", (70, 1120, 320, 1240)) is not None:
            patch = image[1140:1228, 390:640]
            if patch.size > 0:
                hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
                green_ratio = float(
                    ((hsv[:, :, 0] >= 32) & (hsv[:, :, 0] <= 85)
                     & (hsv[:, :, 1] >= 90) & (hsv[:, :, 2] >= 110)).mean()
                )
                if green_ratio >= 0.45:
                    result["actions"]["confirm_factor_choice"] = {"point": [515, 1184], "visual_fallback": True}
    elif (exact("关注训练员", (180, 350, 540, 500))
            and exact("对方的被关注数已达上限", (100, 620, 620, 750))
            and exact("无法关注", (200, 650, 520, 760))):
        result["page"] = "follow_trainer"
        add_action("cancel_follow_trainer", "关闭", (220, 760, 500, 920))
    elif (exact("关注训练员", (180, 350, 540, 500))
            and contains("是否关注提供了协助卡的训练员", (100, 620, 620, 750))):
        result["page"] = "follow_trainer"
        add_action("cancel_follow_trainer", "取消", (80, 760, 340, 920))
    elif (exact("完成养成", (200, 340, 520, 480))
            and contains("将完成养成的优俊少女编入队伍吧", (80, 550, 650, 720))):
        result["page"] = "training_complete"
        add_action("open_completed_formation", "团队编成", (400, 760, 650, 920))
        add_action("close_completed_training", "关闭", (80, 760, 340, 920))
        if "close_completed_training" not in result["actions"]:
            add_action("close_completed_training", "前往主页", (80, 760, 340, 920))
        if "close_completed_training" not in result["actions"]:
            relaxed_close = next(
                (
                    t for t in tokens
                    if _valid_box(t)
                    and t.get("confidence", 0) >= 0.55
                    and re.sub(r"\s+", "", str(t.get("text", ""))) in ("关闭", "前往主页")
                    and within(t, (80, 760, 340, 920))
                ),
                None,
            )
            if relaxed_close is not None:
                l, u, r, b = relaxed_close["bbox"]
                result["actions"]["close_completed_training"] = {
                    "point": [int((l + r) // 2), int((u + b) // 2)],
                    "confidence": float(relaxed_close["confidence"]),
                }
    elif (contains("今后不再弹出该提示", (180, 980, 560, 1100))
            and (contains("自主训练优俊少女", (0, 90, 350, 260))
                 or exact("获得誉名", (220, 20, 500, 110)))):
        result["page"] = "title_notice"
        add_action("confirm_title_notice", "确定", (220, 1120, 500, 1240))
    elif (_history_page_evidence(exact) and exact("主题", (250, 100, 480, 210))):
        result["page"] = "history_summary"
        arrow_point = _unique_history_next_arrow(image)
        if arrow_point is not None:
            result["actions"]["history_next"] = {"point": arrow_point}
    elif _history_page_evidence(exact) and exact("战绩", (250, 100, 480, 210)):
        result["page"] = "history_races"
        result["carrot_reward"] = {"status": "unknown", "amount": None}
        # The rewards heading moves upward when several item rows fill the list.
        result["history_rewards_visible"] = contains("合计获得道具", (0, 240, 300, 930))
        if result["history_rewards_visible"]:
            box = carrot_quantity_box(image)
            quantities = [t for t in good if box is not None and within(t, box)
                          and t.get('source') == 'history_carrot_quantity'
                          and re.fullmatch(r'[xX×]\d+', normalized(t))]
            if len(quantities) == 1:
                result['carrot_reward'] = {'status': 'recognized', 'amount': int(normalized(quantities[0])[1:])}
            add_action("confirm_history", "确定", (220, 1120, 500, 1240))
        else:
            result["actions"]["history_scroll"] = {
                "gesture": "swipe", "point": [360, 940], "end": [360, 560],
            }
    elif (exact("技能", (250, 760, 500, 900))
            and contains("消耗技能点数即可获得", (0, 930, 400, 1060))) or (
            exact("启发等级", (300, 780, 620, 910))
            and contains("启发等级会影响所需技能点数折扣", (20, 1000, 650, 1140))
            and exact("上一页", (20, 1140, 160, 1260))) or (
            exact("固有技能和稀有技能", (100, 760, 630, 910))
            and contains("技能大致分为以下3种", (20, 970, 650, 1040))
            and exact("上一页", (20, 1140, 160, 1260))):
        result["page"] = "skill_tutorial"
        add_action("continue_skill_tutorial", "继续", (220, 1140, 500, 1260))
    elif (exact("技能进化", (20, 600, 350, 760))
            and contains("将可进化为强力的进化技能", (20, 1040, 650, 1140))
            and exact("上一页", (20, 1140, 160, 1260))):
        result["page"] = "skill_tutorial"
        # The fourth and final tutorial advances with Close, not Continue.
        add_action("continue_skill_tutorial", "关闭", (220, 1140, 500, 1260))
    elif (exact("技能进化确认", (180, 20, 540, 480)) or exact("剧本技能进化确认", (180, 20, 540, 480))) and (
        contains("是否确定进化技能", (100, 420, 620, 1140))
        or contains("尚未选择进化剧本技能", (100, 420, 620, 1140))
        or contains("进化后将覆盖", (100, 420, 620, 1140))
        or contains("进化技能", (100, 420, 620, 1140))
        or contains("未选择", (100, 420, 620, 1140))
    ):
        result["page"] = "skill_evolution_confirm"
        add_action("confirm_skill_evolution", "确定", (360, 740, 660, 1240))
        if "confirm_skill_evolution" not in result["actions"] and exact("取消", (70, 1120, 320, 1240)) is not None:
            patch = image[1140:1228, 390:640]
            if patch.size > 0:
                hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
                green_ratio = float(
                    ((hsv[:, :, 0] >= 32) & (hsv[:, :, 0] <= 85)
                     & (hsv[:, :, 1] >= 90) & (hsv[:, :, 2] >= 110)).mean()
                )
                if green_ratio >= 0.45:
                    result["actions"]["confirm_skill_evolution"] = {"point": [515, 1184], "visual_fallback": True}
    elif exact("剧本技能进化选择", (180, 10, 540, 120)) and contains("请选择进化技能", (150, 960, 570, 1140)):
        result.update(
            _observe_scenario_skill_evolution(
                image, good, within, normalized, exact, evolution_policy=evolution_policy
            )
        )
    elif (exact("技能进化选择", (200, 10, 520, 120)) or exact("觉醒技能进化选择", (180, 10, 540, 120))) and contains("请选择进化技能", (150, 960, 570, 1140)):
        from core.autonomous_training.skill_evolution import resolve_skill_evolution_page
        awakening = exact("觉醒技能进化选择", (180, 10, 540, 120)) is not None
        policy_result = resolve_skill_evolution_page(image, tokens, evolution_policy, evolution_anchor=evolution_anchor, awakening=awakening)
        if policy_result is not None:
            result.update(policy_result)
        else:
            result["page"] = "skill_evolution_select"
            add_action("select_skill_evolution", "进化", (80, 180, 660, 940))
            if not result["actions"]:
                result["actions"]["scroll_skill_evolution"] = {"gesture": "swipe", "point": [360, 880], "end": [360, 420]}
    elif exact("技能进化", (0, 780, 380, 960)) and exact("上一页", (20, 1140, 160, 1260)) is None:
        result["page"] = "skill_evolution_animation"
        if allow_animation_taps:
            result["actions"]["advance_skill_evolution"] = {"point": [360, 1180]}
    elif exact("养成等级", (120, 0, 600, 140)):
        # The supplied frame is an animation: identify it but never invent a click.
        result["page"] = "training_rating"
        score = _unique_score_number(good, (280, 540, 560, 720))
        result['training_rating_score'] = score
        result['training_rating_score_status'] = 'recognized' if score is not None else 'unreadable_or_ambiguous'
        rating_controls = [token for text in ("确定", "确认", "下一页")
                           if (token := exact(text, (220, 1120, 500, 1240))) is not None]
        if len(rating_controls) == 1 and _control_enabled(image, rating_controls[0]):
            left, top, right, bottom = rating_controls[0]["bbox"]
            result["actions"]["confirm_training_rating"] = {
                "point": [(left + right) // 2, (top + bottom) // 2],
            }
    # The same unlock notice is also shown during setup. Only a verified
    # post-factor navigation pass may interpret it as a settlement step.
    elif allow_navigation and exact("考试解锁", (180, 340, 540, 480)) and contains("已解锁新的考试项目", (100, 680, 620, 810)):
        result["page"] = "settlement_navigation"
        add_action("advance_settlement", "关闭", (200, 760, 520, 920))
    elif allow_navigation and (
        splash_pt := _exam_score_splash_action(
            tokens, within, lambda t: re.sub(r"\s+", "", str(t.get("text", "")))
        )
    ) is not None:
        result["page"] = "settlement_navigation"
        result["actions"]["advance_settlement"] = {"point": splash_pt, "confidence": 0.85}
    elif exact("完成养成", (180, 300, 540, 480)) and contains("是否跳转至活动首页", (80, 480, 640, 790)):
        result["page"] = "exam_complete_notice"
        add_action("cancel_exam_complete_notice", "取消", (50, 580, 360, 910))
    elif (exact("因子选择", (195, 315, 525, 503))
          and exact("请选择希望获得的因子", (128, 510, 592, 755))
          and exact("继续", (206, 755, 514, 915))):
        result.update(page="factor_result", factor_sheet_kind="picker_notice")
        add_action("continue_factor_choices", "继续", (206, 755, 514, 915))
    elif (exact("选择因子", (85, 0, 653, 115))
          and exact("请选择希望获得的因子", (140, 1000, 586, 1135))
          and exact("确定因子", (214, 1120, 506, 1255))):
        result.update(page="factor_result", factor_sheet_kind="picker")
        from core.factor_pages import card_controls
        card_controls(image, [t for t in tokens if _valid_box(t)], result)
        if "factor_card" in result:
            add_action("confirm_factors", "确定因子", (214, 1120, 506, 1255))
    elif (exact("重新获得因子", (60, 0, 666, 130)) and exact("因子一览", (412, 890, 704, 980))
          and exact("继续", (230, 1100, 510, 1240))):
        result.update(page="factor_result", factor_sheet_kind="last_reroll")
        add_action("open_factor_choices", "继续", (230, 1100, 510, 1240))
    elif ((exact("因子获取", (100, 0, 620, 130)) or exact("重新获得因子", (60, 0, 666, 130)))
            and exact("确定因子", (400, 1100, 650, 1240))):
        result["page"] = "factor_result"
        if exact("重新获得因子", (60, 0, 666, 130)):
            result["factor_sheet_kind"] = "rerolled"
            add_action("open_factor_choices", "确定因子", (400, 1100, 650, 1240))
        else:
            add_action("confirm_factors", "确定因子", (400, 1100, 650, 1240))
    elif ((contains("自主训练优俊少女", (250, 160, 620, 260))
           or (exact("优俊少女详情", (220, 20, 500, 110))
               and exact("场地适应性", (20, 380, 160, 450))
               and exact("跑法适应性", (20, 470, 160, 530))))
            and exact("关闭", (220, 1120, 500, 1240))
            and exact("养成信息", (480, 500, 690, 620))):
        result["page"] = "trained_detail"
        add_action("close_trained_detail", "关闭", (220, 1120, 500, 1240))
    elif contains("历代评分", (100, 180, 620, 450)) and contains("第1位更新", (50, 250, 650, 450)):
        result["page"] = "score_record"
        add_action("continue_score_record", "继续", (220, 1040, 500, 1180))
    elif any(contains(text, (40, 180, 680, 450)) for text in ("剧本评分纪录已刷新", "剧本评分记录已刷新")):
        result["page"] = "scenario_record"
        add_action("continue_scenario_record", "继续", (220, 1040, 500, 1180))
    elif contains("总成绩", (250, 540, 500, 660)) and exact("下一页", (220, 1120, 500, 1240)):
        result["page"] = "training_summary"
        add_action("next_training_summary", "下一页", (220, 1120, 500, 1240))
    elif exact("亲密度等级", (0, 100, 250, 220)) and exact("下一页", (220, 1120, 500, 1240)):
        result["page"] = "affinity_result"
        add_action("next_affinity_result", "下一页", (220, 1120, 500, 1240))
    elif exact("获得奖励", (100, 0, 620, 140)) and exact("下一页", (220, 1120, 500, 1240)):
        result["page"] = "training_rewards"
        add_action("next_training_rewards", "下一页", (220, 1120, 500, 1240))

    if result['page'] is None and allow_navigation:
        labels = [text for text in ('继续', '关闭', '下一页') if exact(text, (220, 1040, 500, 1240))]
        if len(labels) == 1:
            add_action('advance_settlement', labels[0], (220, 1040, 500, 1240))
            if result['actions']:
                result['page'] = 'settlement_navigation'
    if result['page'] in ('skill_evolution_confirm', 'skill_evolution_select'):
        _bind_evolution_dialog(result, image, good, normalized, exact)
    return result if result["page"] is not None else None



def _exam_score_splash_action(tokens, within, normalized):
    relaxed = [t for t in tokens if _valid_box(t) and t.get('confidence', 0) >= 0.7]
    click_tok = next((t for t in relaxed if normalized(t) == '点击' and within(t, (240, 1135, 480, 1255))), None)
    has_done = any('完成' in normalized(t) and within(t, (80, 680, 640, 995)) for t in relaxed)
    has_score_label = any('得分' in normalized(t) and within(t, (330, 960, 610, 1070)) for t in relaxed)
    has_score_num = any(re.fullmatch(r'\d{1,2},\d{3}', normalized(t)) and within(t, (270, 1020, 660, 1155)) for t in relaxed)
    if click_tok is not None and (has_done or has_score_label or has_score_num):
        l, u, r, b = click_tok['bbox']
        return [int((l + r) // 2), int((u + b) // 2)]
    if has_done and has_score_label:
        return [361, 1197]
    return None

def _valid_box(token):
    box = token.get("bbox")
    return isinstance(box, list) and len(box) == 4 and all(isinstance(value, (int, float)) for value in box)


def _unique_number(tokens, box):
    values = [token for token in tokens if re.fullmatch(r"\d+", re.sub(r"\s", "", str(token["text"])))
              and box[0] <= token["bbox"][0] and box[1] <= token["bbox"][1]
              and token["bbox"][2] <= box[2] and token["bbox"][3] <= box[3]]
    return values[0] if len(values) == 1 else None


def _unique_score_number(tokens, box):
    values = [token for token in tokens
              if re.fullmatch(r"\d[\d,，]*", str(token["text"]))
              and box[0] <= token["bbox"][0] and box[1] <= token["bbox"][1]
              and token["bbox"][2] <= box[2] and token["bbox"][3] <= box[3]]
    return values[0] if len(values) == 1 else None


def _history_page_evidence(exact):
    if exact("自主训练养成履历", (50, 0, 670, 120)) is not None:
        return True
    if exact("自主训练养成结果", (0, 180, 260, 250)) is None:
        return False
    # Achievement banners can cover the title throughout the first harvest.
    # The selected tab, race/reward body and footer must still agree.
    if (exact("战绩", (250, 100, 480, 210)) is not None
            and exact("确定", (220, 1120, 500, 1240)) is not None
            and (exact("参赛记录", (0, 240, 200, 290)) is not None
                 or exact("合计获得道具", (0, 240, 300, 930)) is not None)):
        return True
    return all((
        exact("养成优俊少女", (0, 240, 240, 320)) is not None,
        exact("基础能力", (0, 430, 180, 520)) is not None,
        exact("适应性", (0, 560, 180, 640)) is not None,
        exact("跑法适应性", (0, 660, 230, 760)) is not None,
    ))


def carrot_quantity_box(image):
    """Locate a carrot reward icon, excluding its variable quantity from matching."""
    template = cv2.imread(str(Path(__file__).with_name('assets') / 'history_carrot_icon.png'))
    if template is None:
        return None
    scores = cv2.matchTemplate(image[240:950, 20:690], template, cv2.TM_CCOEFF_NORMED)
    _, score, _, (x, y) = cv2.minMaxLoc(scores)
    if score < .94:
        return None
    # Keep the multiplication prefix: a clipped number must not become a smaller count.
    x, y = x + 20, y + 240
    return [x + 15, y + 57, x + 83, y + 80] if y + 80 <= 950 else None


def _unique_history_next_arrow(image):
    """Locate the one green outlined > control, rather than clicking a fixed point."""
    x0, y0, x1, y1 = 600, 100, 710, 200
    hsv = cv2.cvtColor(image[y0:y1, x0:x1], cv2.COLOR_BGR2HSV)
    mask = (((hsv[:, :, 0] >= 35) & (hsv[:, :, 0] <= 85)
             & (hsv[:, :, 1] >= 80) & (hsv[:, :, 2] >= 80)).astype(np.uint8))
    count, labels, stats, _ = cv2.connectedComponentsWithStats(mask)
    arrows = []
    for index in range(1, count):
        left, top, width, height, area = stats[index]
        if not (20 <= width <= 50 and 40 <= height <= 80 and 120 <= area <= 500):
            continue
        component = labels[top:top + height, left:left + width] == index
        third = height // 3
        if third == 0:
            continue
        sections = [np.where(component[start:end])[1] for start, end in
                    ((0, third), (third, third * 2), (third * 2, height))]
        if any(len(section) == 0 for section in sections):
            continue
        top_x, middle_x, bottom_x = [float(section.mean()) for section in sections]
        if middle_x <= top_x + width * .15 or middle_x <= bottom_x + width * .15:
            continue
        arrows.append([x0 + int(left + width // 2), y0 + int(top + height // 2)])
    return arrows[0] if len(arrows) == 1 else None


def _control_enabled(image, token):
    left, top, right, bottom = map(int, token["bbox"])
    center_x, center_y = (left + right) // 2, (top + bottom) // 2
    patch = image[max(0, center_y - 45):min(1280, center_y + 45),
                  max(0, center_x - 150):min(720, center_x + 150)]
    if patch.size == 0:
        return False
    hsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
    colorful = ((hsv[:, :, 0] >= 10) & (hsv[:, :, 0] <= 85)
                & (hsv[:, :, 1] >= 70) & (hsv[:, :, 2] >= 100)).mean()
    white = ((hsv[:, :, 1] < 40) & (hsv[:, :, 2] > 230)).mean()
    label_patch = image[max(0, top):min(1280, bottom), max(0, left):min(720, right)]
    pink = 0.0
    if label_patch.size:
        # The native finish control is pink, with a large illustration above
        # the label. Its label-area fill is evidence, not the surrounding art.
        label_hsv = cv2.cvtColor(label_patch, cv2.COLOR_BGR2HSV)
        pink = ((label_hsv[:, :, 0] >= 140) & (label_hsv[:, :, 0] <= 179)
                & (label_hsv[:, :, 1] >= 70) & (label_hsv[:, :, 2] >= 100)).mean()
    return bool(colorful >= 0.5 or white >= 0.7 or pink >= 0.5)


