"""Ordinary single-career setup route (no cut checks, no auto-abandon)."""
from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
from pathlib import Path
import re
import time

import cv2
import numpy as np

from core.auto_trainer.ability_ocr_probe import ocr_tokens
from core.auto_trainer.atomic_io import atomic_json
from core.auto_trainer.career_character_identity import expected_character_name
from core.auto_trainer.career_setup_perception import CareerSetupPerceptor
from core.auto_trainer.career_start_perception import _home_layout_anchors
from core.auto_trainer.condition_probe import analyze_ability_details_button_anchor
from core.auto_trainer.friend_support_selection import (
    choose_friend_support, empty_friend_slot, target_from_profile,
)
from core.auto_trainer.global_home_layout import global_home_portal_point
from core.auto_trainer.runtime_control import Reobserve, input_guard
from core.auto_trainer.safe_advance import SafeAdvancePlanner
from core.auto_trainer.setup_observation import selected_mode_label, support_slot_observation
from core.auto_trainer.setup_ui_controls import (
    button_boxes, detect_dismissible_home_popup, home_hud_verified,
    retained_reference_matches, setup_ocr, visible_control,
)
from core.auto_trainer.tp_refill import (
    _green_enabled, analyze_tp_controls, analyze_tp_refill,
    refill_entry_allowed, tp_resource_shortage,
)
from core.auto_trainer.transition_wait import (
    TransitionBudget, career_comic_loading_visible, connecting_overlay_visible,
)
from core.execution_frames import ExecutionFrames
from core.native_capture_adb import adb_for_capture
from core.perception import Perception

SETUP_UNREADABLE_REASONS = frozenset({
    'final_confirm_character_unreadable',
    'final_confirm_scenario_unreadable',
    'ordinary_mode_unreadable',
    'support_self_cards_unreadable',
})
SETUP_UNREADABLE_READ_LIMIT = 3


def _explicit_missing_own_support(text):
    return any(term in text for term in ('请选择协助卡', '请选择辅助卡', '请选择支援卡', '自有卡未编成', '未编成协助卡'))


@dataclass(frozen=True)
class OrdinaryStartConfig:
    character_id: str
    character_name: str
    device_port: int = 16384
    max_tp_items: int = 0
    max_carrots: int | None = 0
    refill_operation_limit: int | None = None
    setup_reference_dir: str | None = None
    support_deck: int = 0
    borrow_card_id: int = 0
    borrow_min_level: int = 1
    borrow_min_break: int = 0
    parent_selection: dict | None = None

    @classmethod
    def from_dict(cls, value):
        if not isinstance(value, dict):
            raise ValueError('普通开局配置应为对象。')
        name = str(value.get('character_name') or value.get('validation_character_name') or '').strip()
        if not name:
            raise ValueError('普通开局需要当前所选角色的确切中文名。')
        char_id = str(value.get('character_id') or '').strip()
        if not char_id:
            raise ValueError('普通开局缺少角色ID。')
        parent_selection = value.get('parent_selection')
        if parent_selection is not None:
            from core.auto_trainer.parent_identity import normalize_parent_selection
            parent_selection = normalize_parent_selection(parent_selection)
        from core.portable_runtime import device_ports
        port = value.get('device_port', 16384)
        if type(port) is not int or port not in device_ports():
            raise ValueError('请选择支持的设备端口。')
        max_tp_items = value.get('max_tp_items', 0)
        max_carrots = value.get('max_carrots', 0)
        if type(max_tp_items) is not int or max_tp_items < 0:
            raise ValueError('TP药上限必须是非负整数。')
        if max_carrots is not None and (type(max_carrots) is not int or max_carrots < 0):
            raise ValueError('萝卜上限必须是非负整数或留空。')
        refill_limit = value.get('refill_operation_limit')
        if refill_limit is not None and (type(refill_limit) is not int or refill_limit < 0):
            raise ValueError('补TP次数限制应为非负整数或留空。')
        deck = value.get('support_deck', 0)
        borrow_id = value.get('borrow_card_id', 0)
        borrow_lvl = value.get('borrow_min_level', 1)
        borrow_brk = value.get('borrow_min_break', 0)
        for val, low, high in ((deck, 0, 10), (borrow_id, 0, 999999), (borrow_lvl, 1, 50), (borrow_brk, 0, 4)):
            if type(val) is not int or not low <= val <= high:
                raise ValueError('卡组、借卡ID、最低等级或突破范围不正确。')
        config = cls(
            character_id=char_id,
            character_name=name,
            device_port=port,
            max_tp_items=max_tp_items,
            max_carrots=max_carrots,
            refill_operation_limit=refill_limit,
            setup_reference_dir=value.get('setup_reference_dir'),
            support_deck=deck,
            borrow_card_id=borrow_id,
            borrow_min_level=borrow_lvl,
            borrow_min_break=borrow_brk,
            parent_selection=parent_selection,
        )
        if config.support_deck or config.borrow_card_id:
            from core.auto_trainer.support_selection import support_options
            support_options(config)
        return config

    @property
    def validation_mode(self):
        return True

    @property
    def validation_character_name(self):
        return self.character_name

    def public_dict(self):
        result = {'schema_version': 'uma.ordinary_start_config.v1', **asdict(self)}
        if self.parent_selection is None:
            result.pop('parent_selection', None)
        return result


class OrdinaryStartSession:
    """Minimal resource/receipt state for starting one ordinary career."""

    def __init__(self, root, config: OrdinaryStartConfig):
        self.root = Path(root)
        self.config = config
        self.path = self.root / 'ordinary_start.json'
        self.root.mkdir(parents=True, exist_ok=True)
        if self.path.is_file():
            self.data = json.loads(self.path.read_text(encoding='utf-8'))
        else:
            self.data = {
                'schema_version': 'uma.ordinary_start_session.v1',
                'config': config.public_dict(),
                'status': 'ready',
                'tp_items_reserved': 0,
                'carrots_reserved': 0,
                'pending_action': None,
            }
            self.save()

    def save(self):
        atomic_json(self.path, self.data)

    def reserve_resource(self, kind, amount):
        if kind not in {'tp_items', 'carrots'} or type(amount) is not int or amount < 1:
            raise ValueError('补体资源数量未读清。')
        key = kind + '_reserved'
        maximum = self.config.max_tp_items if kind == 'tp_items' else self.config.max_carrots
        if maximum is not None and self.data[key] + amount > maximum:
            raise ValueError('补体资源消耗达到上限。')
        if (self.config.refill_operation_limit is not None
                and self.data.get('refill_operations_reserved', 0) >= self.config.refill_operation_limit):
            raise ValueError('本次补TP次数达到限制。')
        self.data[key] += amount
        self.data['refill_operations_reserved'] = self.data.get('refill_operations_reserved', 0) + 1
        self.save()

    def remaining_resources(self):
        if (self.config.refill_operation_limit is not None
                and self.data.get('refill_operations_reserved', 0) >= self.config.refill_operation_limit):
            return {'tp_items': 0, 'carrots': 0}
        return {
            'tp_items': self.config.max_tp_items - self.data['tp_items_reserved'],
            'carrots': (float('inf') if self.config.max_carrots is None
                        else self.config.max_carrots - self.data['carrots_reserved']),
        }


def analyze_ordinary_start_frame(
    path,
    *,
    config,
    phase='setup',
    references=None,
    reader=None,
    ordinary_start_verified=False,
    support_start_verified=False,
    remaining_resources=None,
    selected_resource_kind=None,
    borrow_target=None,
    check_start_tp=True,
    support_preparation=None,
    refill_selection=None,
    unavailable_resources=(),
    parent_picker=None,
):
    """Perceive a single ordinary-career setup screen. Never emits abandon actions."""
    image = cv2.imread(str(path))
    result = {'state': 'unknown', 'reason': 'ordinary_start_page_unrecognized', 'source': str(path)}
    if image is None or image.shape[1::-1] not in {(720, 1280), (1440, 2560)}:
        return result
    scale = image.shape[1] / 720
    image = cv2.resize(image, (720, 1280))
    result['source_sha256'] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    if connecting_overlay_visible(image):
        return {**result, 'state': 'wait', 'reason': 'ordinary_start_connecting', 'next_phase': phase}
    if career_comic_loading_visible(image):
        return {**result, 'state': 'wait', 'reason': 'ordinary_start_loading_comic', 'next_phase': phase}
    remaining = remaining_resources or {'tp_items': config.max_tp_items, 'carrots': config.max_carrots}
    refill_entry_verified = refill_entry_allowed(
        phase, support_start_verified=support_start_verified, ordinary_start_verified=ordinary_start_verified,
    )
    if refill_entry_verified:
        refill = analyze_tp_refill(
            image, remaining=remaining, selected_resource_kind=selected_resource_kind,
            returning=phase == 'refill_return' or (refill_selection or {}).get('stage') == 'confirmed',
            reader=reader,
            medicine_enabled=config.max_tp_items > 0,
            carrots_enabled=config.max_carrots is None or config.max_carrots > 0,
            refill_selection=refill_selection,
            unavailable_resources=unavailable_resources,
        )
        if refill is not None:
            if refill.get('center'):
                refill['center'] = [round(v * scale) for v in refill['center']]
            return {**result, **refill}
    guide_allowed = phase == 'setup' and not refill_entry_verified
    if guide_allowed:
        tokens, guide_tokens = setup_ocr(image, reader)
    else:
        tokens = ocr_tokens(image, reader)
    text = ''.join(t['text'] for t in tokens)
    boxes = button_boxes(image)
    result['ocr_text'] = text[:400]
    if SafeAdvancePlanner._is_account_login_conflict_text(text):
        return {**result, 'reason': 'account_login_conflict'}
    if '养成结束确认' in text and '养成结束' in text:
        return {**result, 'state': 'existing_career_handoff', 'reason': 'career_end_confirmation_visible'}
    if refill_entry_verified:
        shortage = tp_resource_shortage(tokens, boxes, selected_resource_kind=selected_resource_kind)
        if shortage is not None:
            if shortage.get('center'):
                shortage['center'] = [round(v * scale) for v in shortage['center']]
            return {**result, **shortage}
    dismissible_home = detect_dismissible_home_popup(tokens, boxes) if phase in {'setup', 'refill_return'} else None
    if (any(term in text for term in ('充值', '人民币', '支付', '购买商品', '购买宝石', '购买萝卜', '前往商城', '前往商店'))
            and not (dismissible_home is not None and dismissible_home[0] == 'pass_renewal_cancel')):
        return {**result, 'reason': 'resource_action_outside_setup_scope'}
    if ''.join(text.split()) in {'加载中', '连接中'}:
        return {**result, 'state': 'wait', 'reason': 'ordinary_start_loading', 'next_phase': phase}
    loading_caption = any(re.fullmatch(r'加载中[.．。…]*', t['text'])
                          and t['bbox'][0] > 400 and t['bbox'][1] > 1150 for t in tokens)
    if SafeAdvancePlanner._looks_like_white_loading_tips(image):
        if not loading_caption:
            from core.auto_trainer.main_menu_state_provider import _CALENDAR_REGION_READER
            caption, confidence = _CALENDAR_REGION_READER.read_line(image[1215:1260, 510:610])
            loading_caption = str(caption).replace(' ', '') == '加载中' and confidence >= .9
        if loading_caption:
            return {**result, 'state': 'wait', 'reason': 'ordinary_start_loading_tips', 'next_phase': phase}

    if guide_allowed:
        from core.career_runtime.modals import passive_guide
        guide = passive_guide(image, guide_tokens)
        if guide:
            return {
                **result, 'state': 'dismiss_passive_tutorial', 'reason': guide['content_key'],
                'guide': guide, 'center': [round(v * scale) for v in guide['point']],
                'next_phase': phase,
            }
        from bridges.skills.backend.core.passive_tutorial import pager_identity
        if pager_identity(image):
            return {**result, 'reason': 'tutorial_footer_unreadable'}

    def action(state, labels, next_phase, **extra):
        center = visible_control(tokens, boxes, set(labels))
        if center is None:
            return {**result, 'reason': state + '_control_unverified'}
        return {
            **result, 'state': state, 'reason': state,
            'center': [round(center[0] * scale), round(center[1] * scale)],
            'next_phase': next_phase, **extra,
        }

    tp = ('TP' in text or '训练值' in text or '训练点' in text)
    if refill_entry_verified and phase != 'refill_return' and tp:
        if (any(t in text for t in ('训练值不足', 'TP不足', '是否恢复训练值', '是否回复训练值', '是否进行回复', '是否进行恢复'))
                and not any(t in text for t in ('竞技值不足', 'RP不足'))):
            return action('open_tp_refill', ('恢复', '回复', '确定', 'OK'), 'refill')
        if any(t in text for t in ('恢复TP', '回复TP', '恢复训练值', '回复训练值')):
            refill = analyze_tp_controls(
                image,
                foreground={'tokens': tokens, 'bbox': [0, 0, 720, 1280], 'header_bottom': 0},
                boxes=boxes, remaining=remaining, selected_resource_kind=selected_resource_kind,
                returning=phase == 'refill_return' or (refill_selection or {}).get('stage') == 'confirmed',
                medicine_enabled=config.max_tp_items > 0,
                carrots_enabled=config.max_carrots is None or config.max_carrots > 0,
                refill_selection=refill_selection,
                unavailable_resources=unavailable_resources,
            )
            if refill.get('center'):
                refill['center'] = [round(v * scale) for v in refill['center']]
            return {**result, **refill}
    if phase == 'opening' and ordinary_start_verified and '最终确认' in text:
        top = ''.join(t['text'] for t in tokens if t['bbox'][1] < 500)
        autonomous = [t for t in tokens if t['text'] in {'自主训练养成', '自主训练育成', '自主育成', '自主训练'}]
        if len(autonomous) == 1 and selected_mode_label(image, autonomous[0]):
            return {**result, 'reason': 'ordinary_mode_not_selected'}
        if expected_character_name(config) in top and any(term in top for term in ('凯旋门', "ProjectL'Arc", 'ProjectL’Arc')):
            return {
                **result, 'state': 'wait', 'reason': 'ordinary_start_confirmation_transition',
                'next_phase': 'opening', 'mode_basis': 'previously_verified_ordinary_start',
            }
    if phase in {'setup', 'starting', 'refill', 'refill_return'}:
        if phase in {'setup', 'refill_return'}:
            home_popup = dismissible_home or detect_dismissible_home_popup(tokens, boxes)
            if home_popup is not None:
                popup_kind, center = home_popup
                return {
                    **result, 'state': 'dismiss_home_popup', 'reason': 'dismiss_home_popup',
                    'center': [round(center[0] * scale), round(center[1] * scale)],
                    'next_phase': phase, 'popup_kind': popup_kind,
                }
            if SafeAdvancePlanner._has_received_login_reward_text(text):
                login_skip = SafeAdvancePlanner._received_login_reward_skip_point(
                    image,
                    Perception().analyze_image(image),
                    {'normalized_text': '\n'.join(t['text'] for t in tokens), 'resource_terms': []},
                )
                if login_skip is not None:
                    return {
                        **result, 'state': 'dismiss_home_popup', 'reason': 'dismiss_home_popup',
                        'center': [round(login_skip[0] * scale), round(login_skip[1] * scale)],
                        'next_phase': phase, 'popup_kind': 'login_reward_skip',
                    }
        if parent_picker is not None and not parent_picker.complete:
            result_parent = parent_picker.analyze(image, tokens, scale=scale, source=path)
            if result_parent is not None:
                return {**result, **result_parent}
            if (any(label in text for label in ('协助卡编成', '辅助卡编成', '支援卡编成', '协助卡牌编成',
                                                '选择好友协助卡', '最终确认'))
                    or any(t['text'].startswith('卡组') and 180 < t['bbox'][1] < 260 for t in tokens)):
                return {
                    **result, 'reason': 'parent_selection_not_checked',
                    'message': '请返回继承选择页，确认指定的成品种马。',
                }
        if support_preparation is not None:
            prepared = support_preparation.analyze(image, tokens, scale=scale, source=path)
            if prepared is not None:
                if prepared['state'] == 'support_ready':
                    return action(
                        'continue_support', ('开始育成', '育成开始', '开始养成'), 'starting',
                        support_observation={**prepared['support_observation'], 'source_sha256': result['source_sha256']},
                    )
                return {**result, **prepared}
        if '选择好友协助卡' in text:
            friend = choose_friend_support(image, borrow_target)
            if friend.get('center'):
                friend['center'] = [round(value * scale) for value in friend['center']]
            if friend.get('gesture'):
                friend['gesture'] = [round(value * scale) for value in friend['gesture']]
            return {**result, **friend}
        if '最终确认' in text:
            if getattr(support_preparation, 'owned', None) is not None and not support_start_verified:
                return {
                    **result, 'reason': 'support_owned_deck_not_checked',
                    'message': '请返回协助卡编成页，按面板配卡后再开局。',
                }
            normal = [t for t in tokens if t['text'] in {'普通养成', '普通育成'}]
            autonomous = [t for t in tokens if t['text'] in {'自主训练养成', '自主训练育成', '自主育成', '自主训练'}]
            normal_selected = len(normal) == 1 and selected_mode_label(image, normal[0])
            autonomous_selected = len(autonomous) == 1 and selected_mode_label(image, autonomous[0])
            if autonomous_selected and not normal_selected:
                return {**result, 'reason': 'ordinary_mode_not_selected'}
            if visible_control(tokens, boxes, {'开始育成', '育成开始', '开始养成'}) is None:
                return {**result, 'state': 'wait', 'reason': 'final_confirm_content_loading', 'next_phase': phase}
            expected = expected_character_name(config)
            top = ''.join(t['text'] for t in tokens if t['bbox'][1] < 500)
            if expected not in top:
                names = [
                    t['text'] for t in tokens if 150 <= t['bbox'][0] < 510 and 365 <= t['bbox'][1] < 435
                    and re.fullmatch(r'[\u4e00-\u9fff·・]{2,20}', t['text'])
                ]
                if names:
                    return {**result, 'reason': 'final_confirm_character_mismatch', 'observed_character': names}
                return {**result, 'reason': 'final_confirm_character_unreadable'}
            if not any(term in top for term in ('凯旋门', "ProjectL'Arc", 'ProjectL’Arc')):
                if any(term in top for term in ('URA', '青春杯', '巅峰杯', '大师杯', '女神杯', 'U.A.F')):
                    return {**result, 'reason': 'final_confirm_scenario_not_larc'}
                return {**result, 'reason': 'final_confirm_scenario_unreadable'}
            if not normal_selected or autonomous_selected:
                return {**result, 'reason': 'ordinary_mode_unreadable'}
            if not check_start_tp:
                return action('confirm_ordinary_start', ('开始育成', '育成开始', '开始养成', '确定', 'OK'),
                              'opening', ordinary_start_verified=True)
            localized = tuple((t['text'], tuple(round(v) for v in t['bbox'])) for t in tokens)
            equation = re.search(r'(\d{1,3})[→>➡]+(\d{1,3})', text)
            cost_match = re.search(r'消耗(?:训练值|TP|训练点)?[:：]?(\d{1,3})', text)
            verified = CareerSetupPerceptor._training_points_equation(localized)
            cost = re.search(r'消耗(\d{1,3})(?:训练值|TP|训练点)', text)
            balance_tokens = sorted(
                (t for t in tokens if 1080 <= t['bbox'][1] <= 1140 and re.fullmatch(r'\d{1,3}', t['text'])),
                key=lambda t: t['bbox'][0],
            )
            balance_text = ''.join(t['text'] for t in tokens if 1080 <= t['bbox'][1] <= 1140)
            balance_equation = re.search(r'(\d{1,3})[→>➡]+(\d{1,3})', balance_text)
            before_tokens = [t for t in balance_tokens if (t['bbox'][0] + t['bbox'][2]) / 2 < 415]
            available = (int(balance_equation[1]) if balance_equation
                         else int(before_tokens[0]['text']) if len(before_tokens) == 1 else None)
            if cost and len(balance_tokens) == 1 and balance_tokens[0]['bbox'][2] - balance_tokens[0]['bbox'][0] >= 110:
                digits = balance_tokens[0]['text']
                splits = {
                    int(digits[:split]) for split in range(1, len(digits))
                    if digits[split:] == '0' and str(int(digits[:split])) == digits[:split]
                    and int(digits[:split]) < int(cost[1])
                }
                available = next(iter(splits)) if len(splits) == 1 else None
            if cost and available is not None and available < int(cost[1]):
                if not any(remaining.values()):
                    return {**result, 'reason': 'tp_refill_limit'}
                return action('request_tp_refill', ('开始育成', '育成开始', '开始养成'), 'refill',
                              ordinary_start_verified=True, observed_tp_before=available, observed_tp_cost=int(cost[1]))
            if not verified and (not equation or not cost_match or int(equation[1]) - int(equation[2]) != int(cost_match[1]) or int(equation[2]) < 0):
                return {**result, 'reason': 'ordinary_start_tp_equation_unverified'}
            return action('confirm_ordinary_start', ('开始育成', '育成开始', '开始养成', '确定', 'OK'),
                          'opening', ordinary_start_verified=True)
        if any(t in text for t in ('自主训练', '自主育成')) and '普通' not in text:
            return {**result, 'reason': 'autonomous_training_not_ordinary_career'}
        if any(t in text for t in ('再次育成', '沿用上次设置', '使用上次设置')):
            return action('reuse_previous_setup', ('再次育成', '沿用上次设置', '使用上次设置'), 'setup',
                          configuration_reused=True)
        if any(term in text for term in ('育成剧本', '选择剧本', '剧本选择', '选择养成剧本', '选择育成剧本')):
            if visible_control(tokens, boxes, {'下一步', '继续'}) is None:
                return {**result, 'state': 'wait', 'reason': 'scenario_select_content_loading', 'next_phase': phase}
            if not ('凯旋门' in text or 'ProjectL’Arc' in text or "ProjectL'Arc" in text):
                return {**result, 'reason': 'selected_scenario_not_larc'}
            if references and 'scenario' in references and not retained_reference_matches(image, 'scenario', references):
                return {**result, 'reason': 'selected_larc_scenario_unverified'}
            return action('continue_scenario', ('下一步', '继续'), 'setup')
        filled_parent_cards = (all(term in text for term in ('第1人', '第2人', '契合度', '继承技能'))
                               and sum(token['text'] == '更改' for token in tokens) == 2)
        if filled_parent_cards or '继承' in text and any(t in text for t in ('选择继承', '继承优俊少女')):
            if parent_picker is not None and not parent_picker.complete:
                return {**result, 'state': 'wait', 'reason': 'inheritance_select_content_loading', 'next_phase': phase}
            continued = SafeAdvancePlanner._inheritance_select_continue_button(Perception().analyze_image(image), image)
            missing = any(t in text for t in ('请选择继承', '请选择优俊少女'))
            if continued is None and not missing:
                point = visible_control(tokens, boxes, {'继续'})
                changes = [t for t in tokens if t['text'] == '更改' and t['bbox'][1] > 500]
                centers = sorted(((t['bbox'][0] + t['bbox'][2]) / 2, (t['bbox'][1] + t['bbox'][3]) / 2) for t in changes)
                selected = (len(centers) == 2 and centers[0][0] < 360 < centers[1][0]
                            and abs(centers[0][1] - centers[1][1]) <= 30
                            and all(label in text for label in ('第1人', '第2人')))
                if selected and point and _green_enabled(image, point, boxes):
                    continued = point
            if not missing and continued is None:
                return {**result, 'state': 'wait', 'reason': 'inheritance_select_content_loading', 'next_phase': phase}
            if missing or (parent_picker is None and references and 'inheritance' in references
                           and not retained_reference_matches(image, 'inheritance', references)):
                return {**result, 'reason': 'inheritance_missing_or_changed', 'needs_configuration': '种马'}
            return action('continue_inheritance', ('下一步', '继续'), 'setup')
        if any(t in text for t in ('选择育成优俊少女', '育成优俊少女选择', '选择养成优俊少女', '养成优俊少女选择')):
            if visible_control(tokens, boxes, {'下一步', '继续'}) is None:
                return {**result, 'state': 'wait', 'reason': 'trainee_select_content_loading', 'next_phase': phase}
            expected = expected_character_name(config)
            selected_name = any(expected in t['text'] and t['bbox'][1] < 600 for t in tokens)
            if not selected_name or (references and 'trainee' in references
                                     and not retained_reference_matches(image, 'trainee', references)):
                return {**result, 'reason': 'retained_character_version_unverified', 'needs_configuration': '角色及衣装'}
            return action('continue_trainee', ('下一步', '继续'), 'setup')
        support_header = any(t in text for t in ('协助卡编成', '辅助卡编成', '支援卡编成', '协助卡牌编成'))
        support_group = any(re.fullmatch(r'卡组\d+', t['text']) and 180 < t['bbox'][1] < 260 for t in tokens)
        if support_header or support_group:
            if _explicit_missing_own_support(text):
                return {**result, 'reason': 'support_self_cards_missing', 'needs_configuration': '自有卡组'}
            slots = support_slot_observation(image, tokens)
            result['support_slots'] = slots
            if not support_header and not slots['owned_full']:
                return {**result, 'state': 'wait', 'reason': 'support_select_content_loading', 'next_phase': phase}
            if '请选择好友' in text:
                return {**result, 'state': 'wait', 'reason': 'support_friend_toast_loading', 'next_phase': phase}
            empty = empty_friend_slot(image, tokens)
            if empty is not None:
                if borrow_target is None:
                    return {**result, 'reason': 'borrow_support_target_missing', 'needs_configuration': '已记录的借卡目标'}
                if not slots['owned_full']:
                    return {**result, 'reason': 'support_self_cards_unreadable'}
                return {
                    **result, 'state': 'open_friend_support', 'reason': 'open_friend_support',
                    'center': [round(value * scale) for value in empty],
                    'next_phase': 'setup', 'borrow_target': borrow_target,
                }
            if visible_control(tokens, boxes, {'开始育成', '育成开始', '开始养成'}) is None:
                return {**result, 'state': 'wait', 'reason': 'support_select_content_loading', 'next_phase': phase}
            occupied = slots['full']
            if (SafeAdvancePlanner._support_deck_empty_friend_slot_button(image) is not None
                    or (references and 'support' in references
                        and not retained_reference_matches(image, 'support', references))):
                return {**result, 'reason': 'support_deck_missing_or_changed', 'needs_configuration': '卡组'}
            if not occupied:
                return {**result, 'reason': 'support_self_cards_unreadable'}
            return action('continue_support', ('开始育成', '育成开始', '开始养成'), 'starting')
        if (phase in {'setup', 'refill_return'} and ('育成' in text or '养成' in text)
                and any(t in text for t in ('主页', '商店', '任务'))
                and not any(t in text for t in ('卡组', '自动编成', '效果一览', '开始养成', '开始育成', '育成开始'))):
            home_hud = home_hud_verified(image, tokens, text)
            if home_hud and any(t['text'] == '主页' and t['bbox'][1] > 1150 for t in tokens):
                labels = [t for t in tokens if t['text'] in {'育成', '养成'}
                          and t['bbox'][0] > 380 and 1000 < t['bbox'][1] < 1150
                          and t['bbox'][3] - t['bbox'][1] >= 35]
                if len(labels) == 1:
                    x0, y0, x1, y1 = map(round, labels[0]['bbox'])
                    crop = image[y0 - 10:y1 + 10, x0 - 10:x1 + 10]
                    green = cv2.inRange(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV), (30, 60, 90), (90, 255, 255))
                    if float(np.mean(green > 0)) > .18:
                        return {
                            **result, 'state': 'enter_ordinary_career',
                            'reason': 'verified_post_refill_home_career_artwork',
                            'center': [round((x0 + x1) / 2 * scale), round((y0 + y1) / 2 * scale)],
                            'next_phase': 'setup', 'global_home_verified': True,
                        }
            entry = action('enter_ordinary_career', ('育成', '养成'), 'setup',
                           global_home_verified=bool(home_hud and any(t['text'] == '主页' and t['bbox'][1] > 1150 for t in tokens)))
            if entry['state'] != 'unknown':
                return entry
        portal = global_home_portal_point(image) if phase in {'setup', 'refill_return'} else None
        if portal is not None:
            return {
                **result, 'state': 'enter_ordinary_career', 'reason': 'verified_global_home_portal',
                'center': [round(value * scale) for value in portal],
                'next_phase': 'setup', 'global_home_verified': True,
            }
        if (phase in {'setup', 'refill_return'} and home_hud_verified(image, tokens, text)
                and all(_home_layout_anchors(image)[1:])
                and any(t['text'] == '主页' and t['bbox'][1] > 1150 for t in tokens)):
            return {**result, 'state': 'wait', 'reason': 'home_career_entry_loading', 'next_phase': phase}
    return result


class OrdinaryStartRoute:
    """Walk ordinary-career setup pages from home/setup into career opening."""

    def __init__(self, session, *, adb_factory=None, perceptor=analyze_ordinary_start_frame,
                 sleep=time.sleep, clock=time.monotonic, on_submitted=None):
        self.session = session
        self.adb_factory = adb_factory or (lambda ctx: adb_for_capture(ctx.port))
        self.perceptor = perceptor
        self.sleep = sleep
        self.clock = clock
        self.on_submitted = on_submitted
        self.references = None
        if session.config.setup_reference_dir:
            directory = Path(session.config.setup_reference_dir)
            self.references = json.loads((directory / 'selected_settings.json').read_text(encoding='utf-8'))
            self.references = {
                key: {**value, 'path': str(directory / value['path'])}
                for key, value in self.references.items()
            }

    def __call__(self, ctx, output, *, start_phase='setup', support_start_verified=False):
        if start_phase != 'setup':
            raise ValueError('ordinary_start_phase_invalid')
        if (self.session.data['status'] in {'found', 'unknown', 'stopped'}
                or self.session.data.get('pending_action')
                or self.session.data.get('tp_refill_pending')):
            return {'ok': False, 'reason': 'ordinary_start_not_authorized_by_session'}
        output = Path(output)
        if output.exists() and any(output.iterdir()):
            return {'ok': False, 'reason': 'ordinary_start_output_already_exists'}
        output.mkdir(parents=True, exist_ok=True)
        frames = ExecutionFrames(self.adb_factory(ctx))
        if not frames.connect():
            return {'ok': False, 'reason': 'ordinary_start_connect_failed'}
        phase = start_phase
        last_action_sha = None
        last_action_state = None
        ordinary_verified = False
        waiting_until = None
        selected_resource_kind = None
        refill_selection = None
        unavailable_resources = set()
        borrow_target = self.session.data.get('legacy_borrow_target') or target_from_profile(ctx)
        if borrow_target and not self.session.config.borrow_card_id and 'legacy_borrow_target' not in self.session.data:
            self.session.data['legacy_borrow_target'] = borrow_target
            self.session.save()
        parent_picker = None
        parent_selection = getattr(self.session.config, 'parent_selection', None)
        if parent_selection:
            from core.auto_trainer.parent_picker import ParentPicker
            parent_picker = ParentPicker(parent_selection)
        from core.career_runtime.support import prepare_support
        support_preparation = prepare_support(self.session.config, self.session.data)
        friend_scans = 0
        home_entry_retries = 0
        home_popup_dismissals = 0
        transition_budget = TransitionBudget(clock=self.clock)
        ordinary_reads = 0
        setup_navigation_states = {'continue_scenario', 'continue_trainee', 'continue_inheritance'}
        navigation_budget = TransitionBudget(clock=self.clock, idle_seconds=30., total_seconds=30.)
        navigation_reads = 0
        setup_unreadable_reads = 0
        last_guide = None
        guide_deadline = None
        for step in range(512):
            source = output / f'frame_{step:02d}.png'
            image = frames.screenshot(str(source))
            if image is None:
                return {'ok': False, 'reason': 'ordinary_start_capture_failed'}
            captured_at = self.clock()
            navigation_pending = phase == 'setup' and last_action_state in setup_navigation_states
            navigation_frame_in_budget = not navigation_budget.expired if navigation_pending else False
            sha = hashlib.sha256(source.read_bytes()).hexdigest()
            trainee_swipe_pending = (phase == 'setup' and self.on_submitted is not None
                                     and last_action_state == 'scroll_trainees')
            if (sha == last_action_sha and not trainee_swipe_pending and not navigation_pending
                    and last_action_state not in {'inspect_trainee', 'minimize_tp_refill', 'select_one_tp_refill', 'support_refresh'}
                    and not (phase == 'opening' and ordinary_verified)
                    and not (support_preparation and support_preparation.pending_action)
                    and not (parent_picker and parent_picker.pending_action)):
                if waiting_until and self.clock() < waiting_until:
                    self.sleep(.25)
                    continue
                if last_action_state != 'enter_ordinary_career' or home_entry_retries:
                    return {'ok': False, 'reason': 'ordinary_start_action_no_progress'}
            if navigation_pending and sha == last_action_sha:
                observed = {'state': 'wait', 'reason': 'setup_navigation_unchanged_frame',
                            'source': str(source), 'source_sha256': sha}
            else:
                observed = self.perceptor(
                    source, config=self.session.config, phase=phase, references=self.references,
                    ordinary_start_verified=ordinary_verified, support_start_verified=support_start_verified,
                    remaining_resources=self.session.remaining_resources(),
                    selected_resource_kind=selected_resource_kind,
                    borrow_target=borrow_target, check_start_tp=False,
                    **({'parent_picker': parent_picker} if parent_picker is not None else {}),
                    **({'support_preparation': support_preparation} if support_preparation is not None else {}),
                    refill_selection=refill_selection, unavailable_resources=unavailable_resources,
                )
            guide = observed.get('guide') if observed.get('state') == 'dismiss_passive_tutorial' else None
            if last_guide and captured_at < guide_deadline and (
                    guide and guide['content_key'] == last_guide['content_key']
                    or not navigation_pending and observed.get('reason') == 'ordinary_start_page_unrecognized'):
                atomic_json(source.with_suffix('.json'), {**observed, 'state': 'wait',
                            'reason': 'passive_tutorial_transition'})
                self.sleep(.25)
                continue
            if guide:
                atomic_json(source.with_suffix('.json'), observed)
                if last_guide and (guide['page_count'] != last_guide['page_count']
                                   or guide['page_index'] != last_guide['page_index'] + 1):
                    return {'ok': False, 'reason': 'passive_tutorial_progress_unverified',
                            'observation': observed}
                try:
                    with input_guard(frames.adb):
                        succeeded = frames.tap(*observed['center'], scaled=False)
                except Reobserve:
                    continue
                if succeeded is not True:
                    return {'ok': False, 'reason': 'ordinary_start_input_unconfirmed', 'observation': observed}
                last_guide, guide_deadline = guide, self.clock() + 5
                self.sleep(.5)
                continue
            if observed.get('state') not in {'wait', 'unknown'}:
                last_guide = None
            if (phase in {'setup', 'starting'} and observed.get('state') == 'unknown'
                    and observed.get('reason') in SETUP_UNREADABLE_REASONS
                    and last_action_state not in {'confirm_tp_refill', 'confirm_ordinary_start', 'confirm_career_start'}):
                setup_unreadable_reads += 1
                observed['read_only_retry'] = setup_unreadable_reads < SETUP_UNREADABLE_READ_LIMIT
                observed['read_count'] = setup_unreadable_reads
                atomic_json(source.with_suffix('.json'), observed)
                if setup_unreadable_reads >= SETUP_UNREADABLE_READ_LIMIT:
                    return {'ok': False, 'reason': observed['reason'], 'observation': observed, 'readiness_timeout': True}
                self.sleep(.25)
                continue
            if navigation_pending:
                transient = (observed.get('state') in {'wait', last_action_state}
                             or observed.get('state') == 'unknown' and (
                                 observed.get('reason') in {
                                     'ordinary_start_page_unrecognized',
                                     'continue_scenario_control_unverified',
                                     'continue_trainee_control_unverified',
                                     'continue_inheritance_control_unverified',
                                 }
                                 or last_action_state == 'continue_scenario'
                                 and observed.get('reason') == 'selected_scenario_not_larc'))
                if transient:
                    navigation_reads += 1
                    waiting = {
                        **observed, 'state': 'wait', 'reason': 'setup_navigation_transition',
                        'pending_navigation': last_action_state, 'observed_state': observed.get('state'),
                        'observed_reason': observed.get('reason'),
                        'support_pending_action': support_preparation.pending_action if support_preparation else None,
                        'frame_in_wait_budget': navigation_frame_in_budget,
                        'recognition_seconds': round(self.clock() - captured_at, 4),
                    }
                    atomic_json(source.with_suffix('.json'), waiting)
                    if navigation_reads >= 2 and not navigation_frame_in_budget:
                        return {'ok': False, 'reason': 'ordinary_start_navigation_timeout', 'observation': waiting}
                    self.sleep(.25)
                    continue
                navigation_budget.reset()
                navigation_reads = 0
            if observed.get('normal_stop') is True and not self.session.data.get('tp_refill_pending'):
                atomic_json(source.with_suffix('.json'), observed)
                return {
                    'ok': False,
                    **{key: observed[key] for key in ('reason', 'normal_stop', 'resource_status', 'message') if key in observed},
                    'observation': observed,
                }
            if observed.get('state') == 'existing_career_handoff':
                return {'ok': True, 'reason': 'existing_career_handoff', 'source': str(source), 'new_career_started': False}
            if observed.get('state') == 'wait':
                transition_budget.observe(key='ordinary_start_opening' if phase == 'opening' and ordinary_verified else 'ordinary_start_loading')
                atomic_json(source.with_suffix('.json'), observed)
                if transition_budget.expired:
                    return {'ok': False, 'reason': 'ordinary_start_transition_timeout', 'observation': observed}
                waiting_until = self.clock() + 5
                self.sleep(.25)
                continue
            if (phase == 'starting' and last_action_state == 'continue_support'
                    and observed.get('state') == 'unknown' and observed.get('reason') == 'ordinary_start_tp_equation_unverified'):
                transition_budget.observe(key='ordinary_start_equation_ready')
                atomic_json(source.with_suffix('.json'), observed)
                if transition_budget.expired:
                    return {'ok': False, 'reason': observed['reason'], 'observation': observed, 'readiness_timeout': True}
                self.sleep(.25)
                continue
            opening_unrecognized = (phase == 'opening' and ordinary_verified and observed.get('state') == 'unknown'
                                    and observed.get('reason') == 'ordinary_start_page_unrecognized')
            if not opening_unrecognized:
                transition_budget.reset()
            if not observed.get('support_action') and not observed.get('trainee_action') and not observed.get('parent_action'):
                ordinary_reads += 1
            if ordinary_reads > 64:
                return {'ok': False, 'reason': 'ordinary_start_step_limit'}
            if self.session.data.get('tp_refill_pending'):
                receipt = (observed.get('state') in {'close_tp_result', 'close_tp_menu', 'dismiss_tp_unavailable'}
                           or observed.get('state') == 'enter_ordinary_career' and observed.get('global_home_verified') is True)
                if not receipt:
                    if waiting_until and self.clock() < waiting_until:
                        self.sleep(.25)
                        continue
                    return {'ok': False, 'reason': 'tp_refill_result_unverified', 'observation': observed}
                self.session.data['tp_refill_pending']['receipt'] = observed.get('refill_receipt') or observed['state']
                self.session.data.setdefault('tp_refill_receipts', []).append(self.session.data.pop('tp_refill_pending'))
                self.session.save()
                refill_selection = None
            if phase == 'opening' and observed.get('state') == 'unknown':
                if observed.get('reason') != 'ordinary_start_page_unrecognized':
                    return {'ok': False, 'reason': observed['reason'], 'observation': observed}
                opening = object.__new__(CareerSetupPerceptor)
                opening._screen_text_reader = __import__('core.auto_trainer.frame_safety', fromlist=['LocalRapidOCRScreenTextReader']).LocalRapidOCRScreenTextReader().read_regions
                packet = opening.analyze_career_opening(source.read_bytes())
                if packet.errors:
                    settings = opening.analyze_shorten_settings(source.read_bytes())
                    if not settings.errors:
                        packet = settings
                if packet.errors and analyze_ability_details_button_anchor(source.read_bytes())['abstained']:
                    transition_budget.observe(key='ordinary_start_opening')
                    atomic_json(source.with_suffix('.json'), {**observed, 'state': 'wait', 'reason': 'ordinary_start_destination_loading'})
                    if transition_budget.expired:
                        return {'ok': False, 'reason': 'ordinary_start_transition_timeout', 'source': str(source), 'observation': observed}
                    self.sleep(.25)
                    continue
                self.session.data['pending_action'] = None
                self.session.save()
                return {'ok': True, 'reason': 'ordinary_start_confirmed', 'source': str(source)}
            atomic_json(source.with_suffix('.json'), observed)
            if observed.get('state') == 'unknown':
                scenario_departing = (last_action_state == 'continue_scenario'
                                      and observed['reason'] == 'selected_scenario_not_larc')
                if waiting_until and self.clock() < waiting_until and (
                        scenario_departing
                        or observed['reason'] in {
                            'ordinary_start_page_unrecognized',
                            'refill_page_unrecognized',
                            'refill_foreground_boundary_unknown',
                            'refill_confirm_disabled_or_unverified',
                        }
                        or observed['reason'].endswith('_control_unverified')):
                    self.sleep(.25)
                    continue
                return {
                    'ok': False, 'reason': observed['reason'], 'observation': observed,
                    **({'message': observed['message']} if observed.get('message') else {}),
                }
            if observed['state'] == 'dismiss_home_popup':
                if home_popup_dismissals >= 3:
                    return {'ok': False, 'reason': 'ordinary_start_action_repeated_surface', 'observation': observed}
                home_popup_dismissals += 1
            elif (observed['state'] == last_action_state
                  and observed['state'] != 'scroll_friend_support'
                  and not observed.get('support_action')
                  and not observed.get('trainee_action')
                  and not observed.get('parent_action')):
                if waiting_until and self.clock() < waiting_until:
                    self.sleep(.25)
                    continue
                if (phase == 'setup' and observed['state'] == 'enter_ordinary_career'
                        and observed.get('global_home_verified') is True and not home_entry_retries
                        and not observed.get('resource_kind') and observed.get('center')):
                    home_entry_retries = 1
                    observed['navigation_retry'] = 1
                    atomic_json(source.with_suffix('.json'), observed)
                else:
                    return {'ok': False, 'reason': 'ordinary_start_action_repeated_surface', 'observation': observed}
            try:
                with input_guard(frames.adb):
                    self.session.data['pending_action'] = None
                    self.session.save()
                    if observed.get('support_observation'):
                        self.session.data['support_setup_observation'] = observed['support_observation']
                        self.session.save()
                    if observed.get('resource_kind'):
                        self.session.reserve_resource(observed['resource_kind'], observed['resource_amount'])
                        self.session.data['tp_refill_pending'] = {
                            'kind': observed['resource_kind'],
                            'amount': observed['resource_amount'],
                            'source_sha256': sha,
                            'selected_units': 1,
                        }
                    self.session.data['pending_action'] = {'state': observed['state'], 'source_sha256': sha, 'source': str(source)}
                    if observed.get('ordinary_start_verified'):
                        self.session.data['ordinary_start_submitted'] = True
                    self.session.save()
                    if (observed.get('support_action') or observed.get('trainee_action') or observed.get('parent_action')) and observed.get('gesture'):
                        succeeded = frames.swipe(*observed['gesture'], observed.get('duration_ms', 1100), scaled=False)
                    elif observed['state'] == 'scroll_friend_support':
                        if friend_scans >= 12:
                            return {'ok': False, 'reason': 'borrow_support_not_visible_after_bounded_scan'}
                        friend_scans += 1
                        succeeded = frames.swipe(*observed['gesture'], observed.get('duration_ms', 400), scaled=False)
                    else:
                        succeeded = frames.tap(*observed['center'], scaled=False)
            except Reobserve:
                if support_preparation is not None:
                    support_preparation.reset_pending(clear_selection_state=True)
                transition_budget.reset()
                navigation_budget.reset()
                navigation_reads = 0
                waiting_until = None
                continue
            if succeeded is not True:
                return {'ok': False, 'reason': 'ordinary_start_input_unconfirmed', 'observation': observed}
            if parent_picker is not None:
                if observed.get('parent_action'):
                    parent_picker.submitted(observed['parent_action'])
                elif observed['state'] in {'ordinary_back_to_trainee', 'continue_trainee', 'reuse_previous_setup'}:
                    parent_picker = ParentPicker(parent_selection)
            if support_preparation is not None:
                if observed.get('support_action'):
                    support_preparation.submitted(observed['support_action'])
                else:
                    left_support_flow = observed.get('state') in {
                        'enter_ordinary_career', 'reuse_previous_setup',
                        'continue_scenario', 'next_scenario',
                        'continue_trainee', 'inspect_trainee', 'scroll_trainees', 'ordinary_back_to_trainee',
                        'continue_inheritance',
                        'open_tp_refill', 'close_tp_result', 'close_tp_menu',
                    }
                    support_preparation.reset_pending(clear_selection_state=left_support_flow)
            if self.on_submitted is not None:
                self.on_submitted(observed)
            last_action_sha = sha
            last_action_state = observed['state']
            phase = observed['next_phase']
            setup_unreadable_reads = 0
            waiting_until = self.clock() + 5
            navigation_budget.reset()
            navigation_reads = 0
            if phase == 'setup' and last_action_state in setup_navigation_states:
                navigation_budget.observe(key='setup_navigation')
            ordinary_verified = ordinary_verified or observed.get('ordinary_start_verified', False)
            support_start_verified = support_start_verified or observed['state'] == 'continue_support'
            if phase == 'opening' and ordinary_verified:
                transition_budget.observe(key='ordinary_start_opening')
            if observed['state'] in {'choose_tp_item', 'choose_tp_carrots'}:
                selected_resource_kind = 'tp_items' if observed['state'] == 'choose_tp_item' else 'carrots'
                refill_selection = {'kind': selected_resource_kind, 'stage': 'opened'}
            elif observed['state'] == 'minimize_tp_refill':
                selected_resource_kind = observed['selected_resource_kind']
                refill_selection = {'kind': selected_resource_kind, 'stage': 'minimum'}
            elif observed['state'] == 'select_one_tp_refill':
                selected_resource_kind = observed['selected_resource_kind']
                refill_selection = {'kind': selected_resource_kind, 'stage': 'one'}
            elif observed['state'] == 'confirm_tp_refill':
                selected_resource_kind = observed['resource_kind']
                refill_selection = {'kind': selected_resource_kind, 'stage': 'confirmed'}
            elif observed['state'] == 'dismiss_tp_unavailable':
                unavailable_resources.add(observed['unavailable_resource_kind'])
                refill_selection = None
                selected_resource_kind = None
            elif observed.get('selected_resource_kind'):
                selected_resource_kind = observed['selected_resource_kind']
            self.sleep(1.5 if last_action_state in {'parent_scroll', 'support_owned_scroll'} else .5)
        return {'ok': False, 'reason': 'ordinary_start_step_limit'}
