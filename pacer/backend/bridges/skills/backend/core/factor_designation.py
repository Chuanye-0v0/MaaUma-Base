"""Single blue/red factor requested during settlement. Only a verified pass can submit."""
from __future__ import annotations

import re

PAGES = {
    'open_designation': 'designation_offer',
    'skip_designation': 'designation_offer',
    'change_designation': 'designation_pass',
    'pick_designation': 'designation_choices',
    'apply_designation': 'designation_choices',
    'use_designation': 'designation_pass',
}
NEXT = {
    'open_designation': {'designation_pass'},
    'skip_designation': {
        'skill_evolution_select',
        'skill_evolution_confirm',
        'skill_evolution_animation',
        'training_rating',
        'factor_result',
    },
    'change_designation': {'designation_choices'},
    'pick_designation': {'designation_choices'},
    'apply_designation': {'designation_pass'},
    'use_designation': {
        'skill_evolution_select',
        'skill_evolution_confirm',
        'skill_evolution_animation',
        'training_rating',
        'factor_result',
    },
}
BLUE = ('速度', '耐力', '力量', '毅力', '智力')
RED = ('草地', '泥地', '短距离', '英里', '中距离', '长距离', '领跑', '跟前', '居中', '后追')
KEY = {name: color + ':' + name for color, names in [('blue', BLUE), ('pink', RED)] for name in names}
TITLES = ('因子指定', '指定因子', '指定因子确认', '因子指定确认', '确认指定因子')
CHOICE_TITLES = (
    '因子选择',
    '更改指定因子',
    '变更指定因子',
    '选择指定因子',
    '指定因子变更',
    '指定因子选择',
    '选择要指定的因子',
)
PASS = re.compile(
    r'(?:因子指定|指定因子)(?:通行证|月卡|卡)(?:已生效|生效中|有效期内|有效期至|已开通|使用中|已购买|有效中)'
)
COST = re.compile(
    r'(?:消耗|扣除|使用)(?:[1-9]\d*)?(?:个)?(?:宝石|萝卜|因子指定券|指定因子券)'
    r'|(?:宝石|萝卜|指定券)(?:消耗|使用|×|x)?[1-9]\d*'
    r'|购买通行证|通行证已过期|未开通|未购买'
)


def target(context):
    return ((context.get('harvest_preset') or {}).get('factor_profile') or {}).get('designated_factor')


def _clean_token(text):
    return re.sub(r'[\s:：，。！!（）()▶▸►>]', '', str(text or ''))


def _parse_int(text):
    digits = re.sub(r'[,，]', '', text)
    return int(digits) if digits.isdigit() else None


def _zero_jewel_delta(labels):
    """If a '持有 N ▶ M' balance preview appears, require N == M (0 carrots spent)."""
    holders = [p for t, p in labels if t == '持有']
    if not holders:
        return True
    hy = holders[0][1]
    nums = []
    for t, p in labels:
        if abs(p[1] - hy) <= 28:
            val = _parse_int(t)
            if val is not None:
                nums.append((p[0], val))
    nums.sort()
    if len(nums) >= 2:
        return nums[0][1] == nums[-1][1]
    return False


def _has_paid_card_badge(labels):
    return any(t == '100' and p[0] <= 380 and 540 <= p[1] <= 700 for t, p in labels)


def _match_factor_label(text):
    cleaned = re.sub(r'^[^\u4e00-\u9fff]+', '', text).removesuffix('因子').removesuffix('指定')
    return KEY.get(cleaned)


def observe(tokens, observed, context):
    """Read live OCR labels. Never infer a designation purchase from reroll permissions."""
    ready = bool(
        context.get('completion_submitted')
        or context.get('finish_entry_verified')
        or context.get('finish_submitted')
    )
    if (
        context.get('mode') != 'harvest'
        or not context.get('harvest_active')
        or not ready
        or context.get('factors_requested')
        or context.get('factor_choice_submitted')
        or context.get('factor_selection')
    ):
        return
    labels = []
    for token in tokens:
        if token.get('confidence', 0) < 0.80 or len(token.get('bbox', [])) != 4:
            continue
        word = _clean_token(token.get('text', ''))
        if not word:
            continue
        x, y, right, bottom = token['bbox']
        labels.append((word, [(x + right) // 2, (y + bottom) // 2]))
    if not any('因子指定' in t or '指定因子' in t or t in CHOICE_TITLES for t, _ in labels):
        return

    def one(*words):
        points = [p for t, p in labels if t in words]
        return points[0] if len(points) == 1 else None

    def one_factor(wanted_name):
        points = [
            p for t, p in labels
            if _match_factor_label(t) == KEY.get(wanted_name)
        ]
        return points[0] if len(points) == 1 else None

    wanted = target(context)
    actions = {}

    def add(action, point):
        if point:
            actions[action] = dict(point=point)

    state = context.get('designation_action')
    text = ''.join(t for t, _ in labels)

    # 1. Dual-card finish confirmation modal (`养成结束确认`):
    #    Left pink card: `指定因子后结束` (pass valid -> open_designation)
    #    Right green card: `完成`
    modern_offer = one('指定因子后结束', '指定因子并完成', '指定因子后完成', '指定因子并结束', '指定因子完成育成', '指定因子后结束育成')
    modern_skip = one('完成', '不指定因子并完成', '不指定因子直接完成', '不指定因子并结束', '不指定因子完成育成', '不指定因子直接结束育成')
    if modern_offer and modern_skip and not state:
        if not wanted:
            # Leave ordinary `finish_confirm` untouched unless a designation is requested.
            if observed.get('page') == 'finish_confirm':
                return
            add('skip_designation', modern_skip)
            observed.update(page='designation_offer', actions=actions, designation_target=wanted)
            return
        # Older offers only navigate to a second confirmation. The modern
        # finish card itself can cost 100 jewels and must show an active pass.
        modern = one('指定因子后结束') is not None or observed.get('page') == 'finish_confirm'
        cost_visible = bool(COST.search(text)) or _has_paid_card_badge(labels)
        covered = not cost_visible and (not modern or bool(PASS.search(text)))
        if covered:
            add('open_designation', modern_offer)
        observed.update(
            page='designation_offer',
            actions=actions,
            designation_target=wanted,
            designation_pass_valid=covered,
            designation_pass_unread=not covered and not cost_visible,
        )
        return

    if not wanted or wanted not in KEY.values():
        return

    cancel = one('取消', '返回')
    confirm = one('确定', '决定', '确认')

    # 2. Factor selection modal (`因子选择` / `更改指定因子`)
    if one(*CHOICE_TITLES) and cancel and confirm and state in ('change_designation', 'pick_designation'):
        name = wanted.partition(':')[2]
        if state == 'change_designation':
            add('pick_designation', one_factor(name))
        else:
            if one_factor(name):
                add('apply_designation', confirm)
        observed.update(page='designation_choices', actions=actions, designation_target=wanted)
        return

    # 3. Designation pass confirmation modal (`确认指定因子`)
    change = one('变更', '更改', '更换', '修改')
    use = one('使用', '使用通行证', '免费使用', '确定使用', '确定')
    if not one(*TITLES) or not change or not cancel or not use:
        return
    has_balance = one('持有') is not None
    covered = (bool(PASS.search(text)) and not COST.search(text)
               and (one('确认指定因子') is None or has_balance) and _zero_jewel_delta(labels))
    matches = [
        _match_factor_label(t) for t, p in labels
        if _match_factor_label(t) is not None and abs(p[1] - change[1]) <= 60
    ]
    current = matches[0] if len(matches) == 1 else None
    if covered:
        if current == wanted:
            add('use_designation', use)
        elif state != 'apply_designation':
            add('change_designation', change)
    observed.update(
        page='designation_pass',
        actions=actions,
        designation_target=wanted,
        designation_current=current,
        designation_pass_valid=covered,
    )


def choose(observed, context):
    """Re-evaluated on the fresh pre-tap frame by the D1 dispatcher."""
    page = observed.get('page')
    if page not in PAGES.values():
        return None
    wanted = target(context)
    last = context.get('designation_action')
    if observed.get('designation_target') != wanted or (wanted and wanted not in KEY.values()):
        raise RuntimeError('因子指定目标已变化，请核对本局方案。')
    if page == 'designation_offer' and not last:
        if wanted and observed.get('designation_pass_valid') is False:
            raise RuntimeError('未确认因子指定通行证免费有效，已保留现场，不会使用萝卜或指定券。')
        action = 'open_designation' if wanted else 'skip_designation'
    elif page == 'designation_pass' and wanted and last in (None, 'open_designation', 'apply_designation'):
        if observed.get('designation_pass_valid') is not True:
            raise RuntimeError('未确认因子指定通行证免费有效，已保留现场，不会使用萝卜或指定券。')
        if observed.get('designation_current') == wanted:
            action = 'use_designation'
        elif last == 'apply_designation':
            raise RuntimeError('指定因子与方案不符，请手动核对。')
        else:
            action = 'change_designation'
    elif page == 'designation_choices' and wanted and last in ('change_designation', 'pick_designation'):
        action = 'pick_designation' if last == 'change_designation' else 'apply_designation'
    else:
        raise RuntimeError('因子指定步骤未确认，不重复操作。')
    if action not in observed.get('actions', {}):
        raise RuntimeError('未找到指定因子，请核对目标及最终适性。')
    return action
