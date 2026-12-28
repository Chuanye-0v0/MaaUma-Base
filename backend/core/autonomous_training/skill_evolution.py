"""Pure OCR and radio selection shared by both career hosts."""
import re

import cv2
import numpy as np

_FRAME_SHAPE = (1280, 720)


def _valid_box(token):
    box = token.get("bbox")
    return isinstance(box, list) and len(box) == 4 and all(isinstance(value, (int, float)) for value in box)


def _norm_evo_text(text: object) -> str:
    return re.sub(r"[\s！!？?。,.，、·・]", "", str(text or ""))


def resolve_skill_evolution_page(
    image: np.ndarray,
    tokens: list[dict],
    evolution_policy: dict | None = None,
    *, evolution_anchor: tuple[str, str, bool] | None = None, awakening=False,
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

    title = "觉醒技能进化选择" if awakening else "技能进化选择"
    title_tok = _find_tok(title, (int(W * 0.22), 0, int(W * 0.78), int(H * 0.14)))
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
            awakening or bool(evolution_policy.get("overrides"))
            or str(evolution_policy.get("default_branch", "original")) not in {"original", "branch_1"}
        )
    )
    # A legacy harvest with no policy may already have the original option
    # selected. Verify it with the same group and radio checks as a named
    # choice. Never use this fallback to select a different option.
    confirm_only = evolution_policy is None and not awakening and confirm_bright
    if confirm_only:
        evolution_policy = {}
    elif not policy_active:
        return None

    overrides_norm = {
        _norm_evo_text(k): str(v).strip()
        for k, v in (evolution_policy.get("overrides") or {}).items()
        if _norm_evo_text(k) and isinstance(v, str) and v.strip()
    }
    default_branch = str(evolution_policy.get("default_branch", "original")).strip() or "original"

    body_top = max(title_y1 + 4, int(H * 0.08))
    body_bot = min(prompt_y0 - 4, int(H * 0.92))
    if awakening:
        # The UAF footer starts above its text and masks the second group.
        body_bot = min(body_bot,round(H*.81))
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
        if confirm_only and "confirm_skill_evolution_selection" not in actions:
            return None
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
        if confirm_only and not sec_skip:
            return None  # the bottom of this group is not visible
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
