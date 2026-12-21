"""Pure offline perception for the autonomous-training settlement route."""
import hashlib
import re
from pathlib import Path

import cv2
import numpy as np
from core.page_identity import PageIdentity


_FRAME_SHAPE = (1280, 720)


def _norm_evo_text(text: object) -> str:
    return re.sub(r"[\s！!？?。,.，、·・]", "", str(text or ""))


def resolve_skill_evolution_page(
    image: np.ndarray,
    tokens: list[dict],
    evolution_policy: dict | None = None,
    *, evolution_anchor: tuple[str, str, bool] | None = None,
) -> dict | None:
    """Resolve `skill_evolution_select` with OCR + green-radio closed-loop support."""
    if image is None or image.ndim != 3:
        return None
    H, W = image.shape[:2]
    valid = [t for t in tokens if _valid_box(t)]
    good = [t for t in valid if t.get("confidence", 0) >= 0.80]

    def _find_tok(label: str, box: tuple[int, int, int, int], *, partial: bool = False):
        x0, y0, x1, y1 = box
        target = _norm_evo_text(label)
        hits = [
            t for t in good
            if x0 <= t["bbox"][0] and y0 <= t["bbox"][1]
            and t["bbox"][2] <= x1 and t["bbox"][3] <= y1
            and ((target in _norm_evo_text(t["text"])) if partial else (_norm_evo_text(t["text"]) == target))
        ]
        return hits[0] if hits else None

    title_tok = _find_tok("技能进化选择", (int(W * 0.22), 0, int(W * 0.78), int(H * 0.14)))
    prompt_tok = _find_tok("请选择进化技能", (int(W * 0.15), int(H * 0.70), int(W * 0.85), int(H * 0.94)), partial=True)
    if title_tok is None or prompt_tok is None:
        return None

    title_y1 = int(title_tok["bbox"][3])
    prompt_y0 = int(prompt_tok["bbox"][1])
    confirm_tok = _find_tok("确定", (int(W * 0.45), max(prompt_y0, int(H * 0.84)), int(W * 0.95), H))
    confirm_bright = False
    if confirm_tok is not None:
        if (H, W) == _FRAME_SHAPE:
            chsv = cv2.cvtColor(image[1142:1214, 376:658], cv2.COLOR_BGR2HSV)
        else:
            cl, ct, cr, cb = [int(v) for v in confirm_tok["bbox"]]
            chsv = cv2.cvtColor(
                image[max(0, ct - 15):min(H, cb + 15), max(0, cl - 60):min(W, cr + 60)],
                cv2.COLOR_BGR2HSV,
            )
        if chsv.size > 0:
            confirm_bright = float(
                ((chsv[:, :, 0] >= 35) & (chsv[:, :, 0] <= 85)
                 & (chsv[:, :, 1] >= 100) & (chsv[:, :, 2] >= 170)).mean()
            ) >= 0.45

    # An explicit opt-out must select 不进化, even if a pink option is already
    # highlighted. Only the absence of a preference uses the legacy auto path.
    if isinstance(evolution_policy, dict) and evolution_policy.get("enabled") is False:
        evolution_policy = {"enabled": True, "default_branch": "skip"}
    policy_active = (
        isinstance(evolution_policy, dict)
        and bool(evolution_policy.get("enabled"))
        and (
            bool(evolution_policy.get("overrides"))
            or str(evolution_policy.get("default_branch", "original")) not in {"original", "branch_1"}
        )
    )
    if not policy_active:
        return None

    overrides_norm = {
        _norm_evo_text(k): str(v).strip()
        for k, v in (evolution_policy.get("overrides") or {}).items()
        if _norm_evo_text(k) and isinstance(v, str) and v.strip()
    }
    default_branch = str(evolution_policy.get("default_branch", "original")).strip() or "original"

    body_top = max(title_y1 + 4, int(H * 0.08))
    body_bot = min(prompt_y0 - 4, int(H * 0.92))
    if body_bot <= body_top:
        return None

    card_roi = image[body_top:body_bot, 0:W]
    phsv = cv2.cvtColor(card_roi, cv2.COLOR_BGR2HSV)
    pink = (
        (phsv[:, :, 0] >= 140) & (phsv[:, :, 0] <= 179)
        & (phsv[:, :, 1] >= 40) & (phsv[:, :, 2] >= 150)
    ).astype(np.uint8)
    num, _lbl, stats, _cen = cv2.connectedComponentsWithStats(pink)
    min_w = max(200, int(W * 0.35))
    pink_rects = sorted(
        (
            (
                int(stats[i, cv2.CC_STAT_LEFT]),
                body_top + int(stats[i, cv2.CC_STAT_TOP]),
                int(stats[i, cv2.CC_STAT_WIDTH]),
                int(stats[i, cv2.CC_STAT_HEIGHT]),
            )
            for i in range(1, num)
            if stats[i, cv2.CC_STAT_WIDTH] >= min_w and stats[i, cv2.CC_STAT_HEIGHT] >= 40
        ),
        key=lambda r: r[1],
    )

    def _radio_green(rx0: int, rx1: int, radio_y: int) -> bool:
        patch = image[max(body_top, radio_y - 24):min(body_bot, radio_y + 24), rx0:rx1]
        if patch.size <= 0:
            return False
        rhsv = cv2.cvtColor(patch, cv2.COLOR_BGR2HSV)
        return float(
            ((rhsv[:, :, 0] >= 35) & (rhsv[:, :, 0] <= 85)
             & (rhsv[:, :, 1] >= 80) & (rhsv[:, :, 2] >= 120)).mean()
        ) >= 0.08

    pink_cards = []
    for x0, y0, w_px, h_px in pink_rects:
        y1 = y0 + h_px
        if (H, W) == _FRAME_SHAPE and 80 <= x0 <= 135:
            rx0, rx1, radio_x = 40, 90, 64
        else:
            rx0 = max(0, x0 - max(28, int(round(w_px * 0.14))))
            rx1 = max(rx0 + 4, x0 - 4)
            radio_x = (rx0 + rx1) // 2
        if (H, W) == _FRAME_SHAPE:
            if h_px >= 150:
                radio_y = y0 + h_px // 2
            elif y1 >= 1030:
                radio_y = min(y0 + 83, y1 - 18)
            elif y0 <= 295:
                radio_y = max(y0 + 18, y1 - 83)
            else:
                radio_y = y0 + h_px // 2
        else:
            radio_y = y0 + h_px // 2

        inside = sorted(
            (
                t for t in good
                if x0 <= (t["bbox"][0] + t["bbox"][2]) / 2 <= x0 + w_px
                and y0 <= (t["bbox"][1] + t["bbox"][3]) / 2 <= y1
                and not str(t["text"]).strip().startswith(("<", "〈"))
            ),
            key=lambda t: t["bbox"][1],
        )
        card_title = _norm_evo_text(inside[0]["text"]) if inside else ""
        pink_cards.append({
            "kind": "evolve",
            "title": card_title,
            "x0": x0, "y0": y0, "y1": y1,
            "rx0": rx0, "rx1": rx1,
            "radio_x": radio_x, "radio_y": radio_y,
            "selected": _radio_green(rx0, rx1, radio_y),
        })

    if pink_cards:
        default_rx0 = pink_cards[0]["rx0"]
        default_rx1 = pink_cards[0]["rx1"]
        default_radio_x = pink_cards[0]["radio_x"]
    elif (H, W) == _FRAME_SHAPE:
        default_rx0, default_rx1, default_radio_x = 40, 90, 64
    else:
        default_rx0, default_rx1, default_radio_x = int(W * 0.17), int(W * 0.25), int(W * 0.21)

    no_evolve_rows = []
    for t in good:
        if body_top <= t["bbox"][1] and t["bbox"][3] <= body_bot and _norm_evo_text(t["text"]) == "不进化":
            ry = int((t["bbox"][1] + t["bbox"][3]) // 2)
            no_evolve_rows.append({
                "kind": "skip",
                "title": "不进化",
                "y0": int(t["bbox"][1]), "y1": int(t["bbox"][3]),
                "radio_x": default_radio_x, "radio_y": ry,
                "selected": _radio_green(default_rx0, default_rx1, ry),
            })

    section_headers = sorted(
        (
            t for t in good
            if body_top <= t["bbox"][1] and t["bbox"][3] <= body_bot
            and t["bbox"][0] < W * 0.45
            and "技能进化" in _norm_evo_text(t["text"])
        ),
        key=lambda t: t["bbox"][1],
    )
    bounds: list[tuple[int, int]] = []
    if not section_headers:
        bounds.append((body_top, body_bot))
    else:
        if section_headers[0]["bbox"][1] > body_top + 40:
            bounds.append((body_top, int(section_headers[0]["bbox"][1])))
        for idx, hdr in enumerate(section_headers):
            s0 = int(hdr["bbox"][1])
            s1 = int(section_headers[idx + 1]["bbox"][1]) if idx + 1 < len(section_headers) else body_bot
            bounds.append((s0, s1))

    actions: dict = {}
    sections_report: list[dict] = []
    headers = {int(h["bbox"][1]): _norm_evo_text(h["text"]) for h in section_headers}
    skipped_tail = False

    def result(reason=None):
        value = {"page": "skill_evolution_select", "actions": actions,
                 "evolution_sections": sections_report}
        if reason:
            value["evolution_pending"] = reason
        return value

    def reveal(top, skill, *, rewind=False, advance=False):
        # Keep the section heading in view. If it is already at the top,
        # wait for a clean frame instead of swiping the heading off screen.
        distance = min(int(H * .36), top - body_top - int(H * .04))
        if rewind:
            start, end = int(H * .36), int(H * .62)
        elif advance:
            # The visible group is settled. A disabled confirmation may mean
            # another group is entirely below the viewport.
            start, end = int(H * .6875), int(H * .328125)
        elif distance >= int(H * .045):
            start = int(H * .6875)
            end = start - distance
        else:
            return result("incomplete_section")
        actions["scroll_skill_evolution"] = {
            "gesture": "swipe", "point": [W // 2, start], "end": [W // 2, end],
            "focus": None if rewind else (headers.get(top), skill, advance),
        }
        return result("recover_heading" if rewind else "reveal_options")

    for sec_y0, sec_y1 in bounds:
        sec_pink = [c for c in pink_cards if sec_y0 <= c["radio_y"] < sec_y1]
        sec_skip = [s for s in no_evolve_rows if sec_y0 <= s["radio_y"] < sec_y1]
        if sec_y0 not in headers:
            # A previous group can remain visible above the section we just
            # scrolled to. Never number the trailing cards as a new group.
            if not sec_pink and not sec_skip:
                continue
            if evolution_anchor and section_headers:
                skipped_tail = True
                continue
            return reveal(sec_y0, "", rewind=True)
        opt_tops = [c["y0"] for c in sec_pink] + [s["y0"] for s in sec_skip]
        first_opt_y = min(opt_tops) if opt_tops else sec_y1
        base_candidates = sorted(
            (
                t for t in good
                if sec_y0 <= t["bbox"][1] < first_opt_y
                and t["bbox"][0] < W * 0.65
                and "技能进化" not in _norm_evo_text(t["text"])
                and not str(t["text"]).strip().startswith(("<", "〈"))
            ),
            key=lambda t: t["bbox"][1],
        )
        base_skill = _norm_evo_text(base_candidates[0]["text"]) if base_candidates else ""
        if not base_skill:
            if not opt_tops and sec_y1 == body_bot:
                return reveal(sec_y0, "")
            return result("base_skill_unreadable")
        if skipped_tail:
            focus_heading, focus_skill, advanced = evolution_anchor
            if advanced:
                wrong_group = base_skill == focus_skill
            else:
                wrong_group = (focus_skill != base_skill if focus_skill
                               else focus_heading != headers[sec_y0])
            if wrong_group:
                return reveal(sec_y0, "", rewind=True)
            skipped_tail = False
        target = overrides_norm.get(base_skill, default_branch)
        target_norm = _norm_evo_text(target)
        report = {
            "base_skill": base_skill, "target": target,
            "options": [c["title"] for c in sec_pink] + (["不进化"] if sec_skip else []),
            "matched": None, "selected": None,
        }
        sections_report.append(report)
        if len(sec_skip) > 1 or (sec_skip and any(c["y0"] >= sec_skip[0]["y0"] for c in sec_pink)):
            return result("ambiguous_section")
        if any(c["y1"] >= body_bot - 2 for c in sec_pink):
            return reveal(sec_y0, base_skill)

        desired = None
        if target == "skip":
            desired = sec_skip[0] if sec_skip else None
        elif target in {"original", "branch_1", "scenario", "branch_2"}:
            if sec_pink:
                first = sec_pink[0]
                height = first["y1"] - first["y0"]
                if first["y0"] - base_candidates[0]["bbox"][3] > height * 1.8:
                    return result("missing_first_option")
                if target in {"original", "branch_1"}:
                    desired = first
                elif len(sec_pink) >= 2:
                    desired = sec_pink[1]
                elif sec_skip and 0 <= sec_skip[0]["y0"] - first["y1"] < height:
                    # One complete option immediately followed by 不进化 is
                    # a genuine single-choice layout, not a clipped list.
                    desired = first
        else:
            matches = [c for c in sec_pink if c["title"] == target_norm]
            if len(matches) == 1:
                desired = matches[0]
        if desired is None:
            if sec_y1 == body_bot and not sec_skip:
                return reveal(sec_y0, base_skill)
            return result("target_not_visible")
        report.update(matched=desired["title"], selected=desired["selected"])
        if not desired["selected"]:
            actions["select_skill_evolution"] = {
                "point": [desired["radio_x"], desired["radio_y"]],
                "base_skill": base_skill, "target_evolution": target,
            }
            return result()
        if sum(c["selected"] for c in sec_pink + sec_skip) != 1:
            return result("selection_animating")

    if not sections_report:
        return result("no_visible_section")
    if confirm_bright and confirm_tok is not None:
        left, top, right, bottom = confirm_tok["bbox"]
        actions["confirm_skill_evolution_selection"] = {
            "point": [int((left + right) // 2), int((top + bottom) // 2)],
        }
    else:
        return reveal(bounds[-1][0], sections_report[-1]["base_skill"], advance=True)
    return result()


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
    elif (exact("技能进化确认", (180, 20, 540, 480))
            and (contains("是否确定进化技能", (100, 420, 620, 1140))
                 or contains("进化后将覆盖", (100, 420, 620, 1140))
                 or contains("进化技能", (100, 420, 620, 1140)))):
        result["page"] = "skill_evolution_confirm"
        add_action("confirm_skill_evolution", "确定", (360, 740, 660, 1240))
    elif (exact("技能进化选择", (200, 10, 520, 120))
            and contains("请选择进化技能", (150, 960, 570, 1140))):
        result["page"] = "skill_evolution_select"
        policy_resolved = resolve_skill_evolution_page(
            image, tokens, evolution_policy=evolution_policy, evolution_anchor=evolution_anchor
        )
        if policy_resolved is not None:
            result["actions"].update(policy_resolved["actions"])
            result["evolution_sections"] = policy_resolved["evolution_sections"]
            if "evolution_pending" in policy_resolved:
                result["evolution_pending"] = policy_resolved["evolution_pending"]
        else:
            confirm_tok = exact("确定", (360, 1120, 660, 1240))
            confirm_bright = False
            if confirm_tok is not None:
                chsv = cv2.cvtColor(image[1142:1214, 376:658], cv2.COLOR_BGR2HSV)
                confirm_bright = float(
                    ((chsv[:, :, 0] >= 35) & (chsv[:, :, 0] <= 85)
                     & (chsv[:, :, 1] >= 100) & (chsv[:, :, 2] >= 170)).mean()
                ) >= 0.45
            if confirm_bright and confirm_tok is not None:
                left, top, right, bottom = confirm_tok["bbox"]
                result["actions"]["confirm_skill_evolution_selection"] = {
                    "point": [(left + right) // 2, (top + bottom) // 2],
                }
            else:
                card_roi = image[290:1060, 100:690]
                phsv = cv2.cvtColor(card_roi, cv2.COLOR_BGR2HSV)
                pink = (
                    (phsv[:, :, 0] >= 140) & (phsv[:, :, 0] <= 179)
                    & (phsv[:, :, 1] >= 40) & (phsv[:, :, 2] >= 150)
                ).astype(np.uint8)
                num, _lbl, stats, _cen = cv2.connectedComponentsWithStats(pink)
                pink_cards = sorted(
                    (
                        (int(stats[i, cv2.CC_STAT_TOP]), int(stats[i, cv2.CC_STAT_LEFT]),
                         int(stats[i, cv2.CC_STAT_WIDTH]), int(stats[i, cv2.CC_STAT_HEIGHT]))
                        for i in range(1, num)
                        if stats[i, cv2.CC_STAT_WIDTH] >= 250 and stats[i, cv2.CC_STAT_HEIGHT] >= 50
                    ),
                    key=lambda r: r[0],
                )
                selected_all_visible = False
                for top_y, _left_x, _width_w, height_h in pink_cards:
                    y0 = 290 + top_y
                    y1 = y0 + height_h
                    if height_h >= 150:
                        radio_y = y0 + height_h // 2
                    elif y1 >= 1030:
                        radio_y = min(y0 + 83, y1 - 18)
                    elif y0 <= 295:
                        radio_y = max(y0 + 18, y1 - 83)
                    else:
                        radio_y = y0 + height_h // 2
                    radio_patch = image[max(290, radio_y - 26):min(1060, radio_y + 26), 40:90]
                    if radio_patch.size > 0:
                        rhsv = cv2.cvtColor(radio_patch, cv2.COLOR_BGR2HSV)
                        already_selected = float(
                            ((rhsv[:, :, 0] >= 35) & (rhsv[:, :, 0] <= 85)
                             & (rhsv[:, :, 1] >= 80) & (rhsv[:, :, 2] >= 120)).mean()
                        ) >= 0.08
                    else:
                        already_selected = False
                    if not already_selected:
                        result["actions"]["select_skill_evolution"] = {
                            "point": [64, radio_y],
                        }
                        selected_all_visible = False
                        break
                    selected_all_visible = True
                if selected_all_visible and pink_cards:
                    result["actions"]["scroll_skill_evolution"] = {
                        "gesture": "swipe",
                        "point": [360, 880],
                        "end": [360, 420],
                    }
    elif (exact("技能进化", (0, 780, 380, 960))
            and exact("上一页", (20, 1140, 160, 1260)) is None):
        result["page"] = "skill_evolution_animation"
        if allow_animation_taps:
            result["actions"]["advance_skill_evolution"] = {"point": [360, 1180]}
    elif (exact("确定因子确认", (180, 0, 540, 120))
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
    elif (exact("养成结束确认", (180, 250, 540, 390))
            and contains("即将完成养成", (200, 580, 520, 720))
            and exact("剩余技能点数", (150, 700, 450, 820))):
        result["page"] = "finish_confirm"
        point_token = _unique_number(good, (390, 700, 520, 820))
        if point_token is not None:
            result["current_skill_points"] = int(normalized(point_token))
            add_action("complete_training", "完成", (400, 840, 650, 1000))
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
    elif exact("因子获取", (100, 0, 620, 130)) and exact("确定因子", (400, 1100, 650, 1240)):
        result["page"] = "factor_result"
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
    return result if result["page"] is not None else None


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


