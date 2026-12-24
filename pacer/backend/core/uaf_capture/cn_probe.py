"""Read-only CN UAF capture hints. Labels are for review, never for input.

Raw OCR boxes and evidence overlays always refer to the original BGR frame.
The scores below describe the strength of matching rules. The CN layout has
not been calibrated against live screenshots; no TW click geometry is used.
"""
from __future__ import annotations

from dataclasses import dataclass
from functools import cached_property
import math
import re
import unicodedata

import cv2
import numpy as np

from ..uaf_perception.color_classifier import classify_color
from ..uaf_perception.layout_profiles import CN_MOBILE_720X1280
from ..uaf_perception.modals_parser import _stage
from ..uaf_perception.roi_spec import DEFAULT_SPEC, TRAINING_SLOTS


def build_ocr():
    """Load the checkout's CPU-only, thread-local OCR engine on demand."""
    from ..local_ocr_runtime import default_rapidocr_engine

    return default_rapidocr_engine()


# Keep the raw transcript intact. Normalize only for comparisons.
_VARIANTS = str.maketrans("訓練體賽競類別詳會結綜優勝涼狀態數餘經級資熱發動驗談",
                           "训练体赛竞类别详会结综优胜凉状态数余经级资热发动验谈")
_STAT_NAMES = ("速度", "耐力", "力量", "毅力", "智力")
_SLOT = {label: i for i, label in enumerate(_STAT_NAMES)}
_SLOT.update({"根性": 3, "智慧": 4})
_STATS = "|".join(_SLOT)
_TRAINING = re.compile(
    rf"(?:当前|选择|已选)?(?:(?P<before>{_STATS})(?:训练|锻炼|练习)|"
    rf"(?:训练(?:项目|类型)?|锻炼|练习)[:·]?(?P<after>{_STATS}))(?:LV\.?\d+)?$")
_DATE = re.compile(r"(?:初级|新手|新秀|经典|高级|资深)级?(?:第?\d年)?(?:出道前|(?:1[0-2]|[1-9])月[上下](?:半月|旬)?)")
_OUTING = re.compile(r"^(?:(?:都留岐)?凉花[:·]?)?(?:第([1-5])次外出|外出(?:事件)?[·:#]?第?([1-5])(?:次|段|回)?)$")
_CONSULT = r"(?:商量|协商|商谈|相谈|咨询)"
_REMAINING = re.compile(rf"(?:可?{_CONSULT}(?:剩余|次数|剩余次数|剩)?|剩余{_CONSULT}(?:次数)?):?([0-3])(?:次|/3|$|[▶→>])")
_MODAL_COUNT = re.compile(r"^剩余(?:次数)?:?([0-3])(?:次|/3)?$")
_FAILURE = re.compile(r"(?:训练)?失败(?:率|概率|几率)[:]?(\d{1,3})?%?")
_CN_STAGE = re.compile(r"^(?:摸底测试|选拔赛第[123]轮|最终决赛)$")
# CN training banner, left to right by attribute. The title can change
# before the risk bubble during a tab switch, so check for both signals.
_CN_TRAINING = {
    name: (slot, color) for slot, names in enumerate((
        ("神速空手道", "机枪接球", "究极跳远"),
        ("猛推巨石", "魔鬼水球", "悬垂攀岩"),
        ("推掌击桩", "泰山扣篮", "动感链球"),
        ("巨力投掷", "无限颠球", "潜艇闭气"),
        ("音速击剑", "狙击掷球", "特技弓箭"),
    )) for name, color in zip(names, ("red", "blue", "yellow"))
}
_COLOR_NAMES = {"red": "红", "blue": "蓝", "yellow": "黄"}


def _outing_progress(frame, anchor):
    """Five equally spaced arrows on the CN outing picker, blue then grey.

    The picker shows a prospective outing. No receipt can be inferred from it.
    Require all five glyphs, including the inactive ones, in the same row.
    """
    if not DEFAULT_SPEC.supports_frame(frame):
        return None
    h, w = frame.shape[:2]
    if not (.32 < anchor.cx/w < .48 and .32 < anchor.cy/h < .42):
        return None
    x0, y0 = round(.58*w), round(anchor.cy-.026*h)
    band = frame[y0:round(anchor.cy+.026*h), x0:round(.96*w)]
    b, g, r = cv2.split(band.astype(np.int16))
    blue = (b-r > 65) & (g-r > 34) & (b > 180)
    grey = (np.ptp(band, axis=2) < 24) & (g >= 150) & (g < 240)
    arrows = []
    for filled, mask in ((True, blue), (False, grey)):
        for x, y, dx, dy, area in cv2.connectedComponentsWithStats(mask.astype(np.uint8))[2][1:]:
            if (.033*w < dx < .065*w and .021*h < dy < .039*h
                    and .48 < area/(dx*dy) < .96 and abs(y0+y+dy/2-anchor.cy) < .009*h):
                arrows.append((x+dx/2, filled))
    arrows.sort()
    if len(arrows) != 5:
        return None
    centers, states = zip(*arrows)
    spacing = np.diff(centers)/w
    if spacing.min() < .052 or spacing.max() > .085 or np.ptp(spacing) > .013:
        return None
    if list(states) != sorted(states, reverse=True):
        return None
    return sum(states), [x0, y0, round(.96*w), round(anchor.cy+.026*h)]


@dataclass(frozen=True)
class _Label:
    text: str
    confidence: float
    bbox: tuple[int, int, int, int]

    @cached_property
    def norm(self):
        return "".join(unicodedata.normalize("NFKC", self.text).translate(_VARIANTS).upper().split())

    @property
    def cx(self):
        return (self.bbox[0] + self.bbox[2]) / 2

    @property
    def cy(self):
        return (self.bbox[1] + self.bbox[3]) / 2

    def as_dict(self):
        return {"text": self.text, "confidence": self.confidence, "bbox": list(self.bbox)}


def _read_rows(frame, ocr):
    rows, _ = ocr(frame, use_cls=False)
    h, w = frame.shape[:2]
    for row in (() if rows is None else rows):
        try:
            polygon, text, score = row[:3]
            score = float(score)
            points = np.asarray(polygon, dtype=float).reshape(-1, 2)
            if (not isinstance(text, str) or not text.strip() or not 0 <= score <= 1
                    or len(points) < 2 or not np.isfinite(points).all()):
                continue
            x0, y0 = points.min(axis=0)
            x1, y1 = points.max(axis=0)
            left, top = max(0, math.floor(x0)), max(0, math.floor(y0))
            right, bottom = min(w, math.ceil(x1)), min(h, math.ceil(y1))
            if left < right and top < bottom:
                yield _Label(text, score, (left, top, right, bottom))
        except (TypeError, ValueError, OverflowError):
            continue


def _unique_value(labels, pattern, *, group=0):
    # Do not fuse two isolated digit tokens or disambiguate conflicting readings.
    by_value = {}
    for label in labels:
        if label.confidence >= .85 and (match := pattern.search(label.norm)):
            by_value[match[group]] = label
    return next(iter(by_value.items())) if len(by_value) == 1 else (None, None)


def _paired(labels, prefix, suffix):
    """Include a label plus its immediately adjacent value on the same line."""
    for left in labels:
        if not re.fullmatch(prefix, left.norm):
            continue
        x, y, right, bottom = left.bbox
        height = bottom - y
        nearby = [t for t in labels if t is not left and t.cx > left.cx
                  and abs(t.cy-left.cy) < height * .55
                  and -height * .35 <= t.bbox[0]-right < 2 * height]
        if nearby:
            value = min(nearby, key=lambda t: t.bbox[0])
            if re.fullmatch(suffix, value.norm):
                yield _Label(left.text + value.text, min(left.confidence, value.confidence),
                             (x, min(y, value.bbox[1]), value.bbox[2], max(bottom, value.bbox[3])))


class _Probe:
    def __init__(self, frame, labels):
        self.frame = frame
        self.height, self.width = frame.shape[:2]
        self.labels = [t for t in labels if t.confidence >= .72]
        self.fields = {}
        self.regions = []

    def mark(self, name, label):
        self.regions.append({"label": name, "bbox": list(label.bbox)})

    def find(self, pattern, top=0., bottom=1.):
        return next((t for t in self.labels if top * self.height <= t.cy < bottom * self.height
                     and re.search(pattern, t.norm)), None)

    def read_fields(self):
        upper = [t for t in self.labels if t.cy < self.height * .32]
        upper += list(_paired(upper, r"(?:初级|新手|新秀|经典|高级|资深)级?", r"(?:出道前|\d{1,2}月[上下](?:半月|旬)?)"))
        for key, pattern, group in (
            ("育成日期", _DATE, 0),
            ("剩余回合", re.compile(r"(?:还剩|剩余|剩下|剩)[:]?(\d{1,2})回合"), 1),
            ("心情", re.compile(r"^(?:心情[:])?(极差|较差|普通|良好|绝佳|上佳|极佳)$"), 1),
        ):
            text, label = _unique_value(upper, pattern, group=group)
            if label:
                self.fields[key] = text
                self.mark(key, label)
        # Match the top-left remaining-turn badge, never the UAF countdown below it.
        if ("剩余回合" not in self.fields and "育成日期" in self.fields
                and self.find(r"还剩$", bottom=.056)):
            badge = [t for t in upper if t.cx < .21*self.width and .054 < t.cy/self.height < .108]
            text, label = _unique_value(list(_paired(badge, r"\d{1,2}", "回合")),
                                        re.compile(r"^(\d{1,2})回合$"), group=1)
            if label:
                self.fields["剩余回合"] = text
                self.mark("剩余回合", label)
        counts = self.labels + list(_paired(self.labels, rf"(?:可?{_CONSULT}(?:剩余次数|次数)?|剩余次数):?", r"[0-3](?:次|/3)?"))
        remaining, label = _unique_value(counts, _REMAINING, group=1)
        if not any(_REMAINING.search(t.norm) for t in counts) and self.dialog_title(rf"^{_CONSULT}(?:确认)?$"):
            remaining, label = _unique_value(counts, _MODAL_COUNT, group=1)
        if label:
            self.fields["剩余商量次数"] = int(remaining)
            self.mark("商量次数", label)

    def dialog_title(self, pattern):
        return next((t for t in self.labels if .30*self.width < t.cx < .70*self.width
                     and t.cy < .53*self.height and re.fullmatch(pattern, t.norm)), None)

    def discipline_rows(self):
        """Accept five ordered levels only with a matching, separately read total."""
        if not DEFAULT_SPEC.supports_frame(self.frame):
            return
        for color, line_y in zip(("球类", "格斗", "自由"), (220, 514, 809)):
            values = []
            total = []
            for t in sorted(self.labels, key=lambda label: label.cx):
                if t.confidence < .85:
                    continue
                x, y = t.cx * 720 / self.width, t.cy * 1280 / self.height
                if abs(x-129) < 35 and abs(y-line_y-84) < 17 and re.fullmatch(r"\d{1,3}", t.norm):
                    total.append(int(t.norm))
                if abs(y-line_y) < 17 and re.fullmatch(r"(?:等级\d{1,2}){1,5}", t.norm):
                    # OCR sometimes concatenates two to five neighbouring cells.
                    group = [int(v) for v in re.findall(r"\d+", t.norm)]
                    expected = 312 + (len(values)+(len(group)-1)/2)*77
                    if abs(expected-x) > 30:
                        break
                    values.extend(group)
            if len(values) == 5 and min(values) > 0 and total == [sum(values)]:
                self.fields[color+"等级"] = values

    def training_tabs(self, selected):
        """Sample the shared part of linked/unlinked headers, outside the LV digits."""
        if not DEFAULT_SPEC.supports_frame(self.frame):
            return
        if not self.find(r"^LV\.?\d{1,2}$", top=.76, bottom=.83):
            return
        colors = []
        for slot in range(5):
            # The selected header is raised. Other headers are centred at
            # y=1018 or 1033 on 720x1280 and overlap around y=1026.
            left = 126 + 128*slot
            y = 994 if slot == selected else 1026
            reading = classify_color(DEFAULT_SPEC.crop(self.frame, (left, y-4, left+15, y+5)))
            if reading.confidence < .72:
                return
            colors.append(reading.color)
        if colors[selected] == _CN_TRAINING[self.fields["竞技项目"]][1]:
            self.fields["五项颜色候选"] = "".join(_COLOR_NAMES[c] for c in colors)

    def outing(self):
        if not (self.find(r"(?:都留岐)?凉花") and self.find("外出")):
            return None
        nodes = {a or b for t in self.labels for a, b in _OUTING.findall(t.norm)}
        if len(nodes) == 1:
            node = int(nodes.pop())
            self.fields["凉花外出节点"] = node
            return f"ryoka_outing_{node}", .85, "凉花和明确的外出序号"
        if not self.dialog_title("外出"):
            return None
        anchor = self.find("^事件进度$")
        if not nodes and anchor and self.find("^都留岐凉花$"):
            progress = _outing_progress(self.frame, anchor)
            if progress is not None:
                completed, box = progress
                self.regions.append({"label": "外出进度", "bbox": box})
                self.fields["凉花已完成次数"] = completed
                if completed < 5:
                    self.fields["凉花可选节点"] = completed + 1
                    return f"ryoka_outing_{completed+1}", .78, "外出列表的五段进度，仅表示可选节点"
        return "unknown", 0., "凉花外出页，没有明确的可选节点"

    def training(self):
        # The raised tab has a single failure bubble above it. All five
        # attributes also appear together in the HUD, so never use those alone.
        titles = {}
        training_page = self.find("^训练$", bottom=.06)
        for label in self.labels:
            if match := _TRAINING.fullmatch(label.norm):
                titles[_SLOT[match["before"] or match["after"]]] = label
            if (training_page and label.confidence >= .85 and label.norm in _CN_TRAINING
                    and .16 < label.cy/self.height < .23 and label.cx < .45*self.width):
                titles[_CN_TRAINING[label.norm][0]] = label
                self.fields["竞技项目"] = label.norm
        bubbles = [t for t in self.labels if _FAILURE.fullmatch(t.norm)]
        if len(bubbles) > 1 or len(titles) > 1:
            return "unknown", 0., "多个训练标题或失败率同时可见，可能在切换训练栏"
        selected = next(iter(titles)) if len(titles) == 1 else None
        hints = []
        if selected is not None:
            self.mark("训练标题", titles[selected])
            hints.append("单一训练标题")
        if len(bubbles) == 1:
            bubble = bubbles[0]
            paired = list(_paired(self.labels, _FAILURE, r"\d{1,3}%"))
            if paired and not _FAILURE.fullmatch(bubble.norm)[1]:
                bubble = paired[0]
            self.mark("失败率", bubble)
            amount = _FAILURE.fullmatch(bubble.norm)[1]
            if DEFAULT_SPEC.supports_frame(self.frame):
                # Uncalibrated 9:16 layout: only the center of a column is useful.
                slots = []
                for i, slot in enumerate(DEFAULT_SPEC.training.slots):
                    left, top, right, bottom = DEFAULT_SPEC.scale_box(slot.failure_rate, self.width, self.height)
                    if (abs(bubble.cx - (left + right) / 2) < .42 * (right - left)
                            and top - (bottom - top) <= bubble.cy <= bottom + (bottom - top)):
                        slots.append(i)
                if len(slots) == 1:
                    if selected is not None and selected != slots[0]:
                        return "unknown", 0., "训练标题和失败率所在栏不一致，请核对"
                    selected = slots[0]
                    hints.append("失败率所在栏推测")
            if amount and bubble.norm.endswith("%") and int(amount) <= 100 and bubble.confidence >= .85:
                self.fields["失败率"] = f"{amount}%"
        if selected is not None:
            self.fields["训练栏候选"] = _STAT_NAMES[selected]
            if "竞技项目" in self.fields:
                self.training_tabs(selected)
            return f"training_{TRAINING_SLOTS[selected]}", .86 if selected in titles else .66, "、".join(hints)
        if bubbles or titles:
            return "unknown", 0., "疑似训练页，无法确定选中的训练栏"
        return None

    def classify(self):
        self.read_fields()
        # Foreground detail dialogs can leave the underlying command bar visible.
        for category, pattern, label in (
            ("uaf_detail", r"^(?:U\.?A\.?F\.?)?竞技(?:类别|种类|项目|等级|项目等级)(?:详情|一览|详细信息)$", "竞技详情"),
            ("infirmary_status_popup", r"(?:保健室(?:确认)?|医务室确认|状态(?:详情|一览|确认|变化)|当前状态)", "状态弹窗"),
            ("consultation_modal", rf"(?:{_CONSULT}(?:内容确认|确认|详情|变更)?|确认{_CONSULT})", "商量窗口"),
        ):
            if title := self.dialog_title(pattern):
                self.mark(label, title)
                if category == "uaf_detail":
                    self.discipline_rows()
                return category, .88, f"识别到{label}标题"

        # CN uses a lower-third animation. Its help page also mentions the
        # effect, so require a standalone caption AND the discipline message.
        heat = self.find(r"^(?:热血|HEAT)(?:状态|模式|效果)?(?:发动|启动|开启|激活|UP|爆发)!?$")
        cn_heat = self.find(r"^热情[迸进]发!?$", top=.50, bottom=.80)
        discipline = self.find(r"对(球类|格斗|自由)项目的热情高涨", top=.63)
        if heat or (cn_heat and discipline):
            self.mark("热情迸发", heat or cn_heat)
            if discipline:
                self.fields["迸发项目"] = re.search(r"(球类|格斗|自由)项目", discipline.norm)[1]
            return "heat_activation", .88, "热情迸发提示"

        stage_labels = [(name, t) for t in self.labels if (name := _stage(t.norm))]
        if not stage_labels:
            stage_labels = [(t.norm, t) for t in self.labels if _CN_STAGE.fullmatch(t.norm)]
        if len({name for name, _ in stage_labels}) == 1:
            self.fields["大会阶段"] = stage_labels[0][0]
            self.mark("大会阶段", stage_labels[0][1])
        title = self.find(r"^(?:大[赛会](?:结束|结果|成绩|结算)|综合优胜|总合优胜)!?$")
        if not title and self.find(r"^优胜数\d{1,2}$") and self.find("^结果详情$"):
            title = self.find("^总冠军$")
        if title:
            self.mark("大会结果", title)
            wins, evidence = _unique_value(self.labels, re.compile(r"^(?:获胜|优胜数)(1[0-5]|[0-9])$"), group=1)
            if evidence:
                self.fields["大赛获胜项目"] = int(wins)
                self.mark("获胜项目", evidence)
            return "tournament_post", .9, "大会结算文字"
        if self.find("^大赛期待值$") and self.find("^实战$"):
            return "tournament_pre", .90, "大赛期待值与实战入口"
        if (self.find(r"^大会(?:开始|开幕|赛前|参赛确认)")
                or self.find(r"U\.?A\.?F\.?大会") and self.find(r"参加|参赛|开始比赛")):
            return "tournament_pre", .8, "大会阶段或参赛提示"

        if result := self.outing():
            return result
        result = self.training()
        if result:
            return result
        commands = {t.norm for t in self.labels if t.cy >= .53*self.height
                    and re.fullmatch(rf"(?:休息|训练|外出|医务室|保健室|比赛|赛事|技能|{_CONSULT})", t.norm)}
        if len(commands) >= 3 and ("训练" in commands or "休息" in commands):
            return "home_hud", .82, "育成菜单：" + "、".join(sorted(commands))
        if "大会阶段" in self.fields and self.find(r"^(?:参赛|参加|开始比赛|实战)$"):
            return "tournament_pre", .78, "大会阶段标题"
        if title := self.find(r"^(?:技能获取|技能获得|技能获取确认|成功获得技能|养成结束确认|因子选择|确认指定因子|"
                              r"觉醒技能进化选择|剧本技能进化选择|技能进化确认|养成等级|因子获取|确定因子确认|养成结果确认)$"):
            self.fields["收尾页面"] = title.norm
            self.mark("收尾页面", title)
            return "other", .85, "学技、进化或结算页面"
        if self.find(r"^(?:参赛确认|确认参赛|赛事详情|查看结果|前往赛事|选择赛事|赛事选择|比赛结果)[!！]?$"):
            return "race", .8, "赛事页面标题或操作"
        if self.find(r"^(?:事件|育成事件|养成事件|连续事件|外出事件|事件发生)$") or (
                self.find("跳过", top=.6) and self.find("缩短版|记录", top=.6)):
            return "event", .74, "事件标题或剧情控制栏"
        if self.find(r"^(?:技能获取|获得技能|选择养成优俊少女|养成结束确认|养成结果|选择好友协助卡)$"):
            return "other", .8, "开局、学技或结算页面"
        return "unknown", 0., "当前文字不足以确定页面，请手动标注"


def analyze_frame(frame: np.ndarray, *, ocr=None, cached_tokens=None) -> dict:
    """Return tentative labels, raw OCR and original coordinates, with no I/O.

    Use cached_tokens only with the corresponding original image for offline
    replay. Otherwise passing no engine disables OCR. A broken OCR run still
    produces a reviewable unknown frame. Invalid image buffers are rejected.
    """
    if (not isinstance(frame, np.ndarray) or frame.dtype != np.uint8 or frame.ndim != 3
            or frame.shape[2] != 3 or not frame.size):
        raise ValueError("需要非空的 8 位 BGR 图像")
    labels, error = [], None
    if cached_tokens is not None:
        if ocr is not None:
            raise ValueError("离线回放和重新识别不能同时使用")
        h, w = frame.shape[:2]
        for token in cached_tokens:
            x, y, right, bottom = token["bbox"]
            confidence = float(token["confidence"])
            if (not 0 <= x < right <= w or not 0 <= y < bottom <= h
                    or not 0 <= confidence <= 1 or not isinstance(token["text"], str)):
                raise ValueError("缓存 OCR 证据与原始画面不匹配")
            labels.append(_Label(token["text"], confidence, (x, y, right, bottom)))
    elif ocr is not None:
        try:
            labels = list(_read_rows(frame, ocr))
        except Exception as exc:
            error = f"OCR 读取失败（{type(exc).__name__}），已保留画面"
    probe = _Probe(frame, labels)
    if labels:
        category, score, reason = probe.classify()
    else:
        disabled = ocr is None and cached_tokens is None
        category, score, reason = "unknown", 0., error or ("未启用 OCR" if disabled else "未读到文字")
    reasons = [reason, "国服样本规则尚未独立校准，结果仅作采样候选"]
    if not DEFAULT_SPEC.supports_frame(frame):
        reasons.append("非 9:16 画面，已停用训练栏位置推测")
    return {
        "category": category, "confidence": score, "reasons": reasons,
        "calibrated": CN_MOBILE_720X1280.calibrated, "tokens": [t.as_dict() for t in labels],
        "fields": probe.fields, "regions": probe.regions,
    }
