"""One explicit skill purchase on the selected emulator. Never runs settlement."""
from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

from core.shared_skill_list import resolve_skill_list
from desktop.umaa_public_context import backend_root, bind, endpoint, lock_root


def _fail(reason):
    messages = {
        'device_busy': '设备正被其他任务占用，请等待任务结束。',
        'public_connection_invalid': '请先在面板选择并连接模拟器。',
        'public_device_not_selected': '请先在面板选择并连接模拟器。',
        'skill_once_confirmation_required': '请先确认单次学技使用的清单和设备。',
        'skill_once_page_required': '请在游戏中打开技能获取页或养成结束确认页，再试一次。',
        'skill_once_entry_failed': '未能确认已进入技能获取页，请手动打开后重试。',
        'skill_once_cart_not_empty': '请先在游戏里处理已选技能，保持技能获取页未勾选再试。',
        'skill_once_daily_pending': '此设备还有待处理的日活记录，请先查看日活占用。',
        'harvest_skill_list_invalid': '该清单有当前技能库无法识别的技能，请检查清单。',
        'skill_list_through_invalid': '所选截止档已失效，请重新选择。',
        'affordable_skill_rows_unresolved': '有清单内的技能无法识别，请检查游戏页面。',
        'skill_prepare_not_ready': '未能生成购买计划，请核对技能获取页面和可用 Pt。',
        'operator_stop': '已停止单次学技，请查看游戏当前状态。',
        'stop_requested': '已停止单次学技，请查看游戏当前状态。',
        'selection_confirmation_not_opened': '未确认技能选择结果，请在游戏中查看当前勾选项。',
    }
    safe = str(reason)[:100]
    if not safe or not safe.isascii() or not safe.replace('_', '').isalnum():
        safe = 'skill_once_failed'
    message = messages.get(safe, '单次学技未完成，请先核对游戏中的购买结果。')
    return dict(ok=False, error=f'{message}（{safe}）', reason=safe)


def _empty_cart(observed):
    """Check the same disabled confirmation button used in Pacer's skill takeover."""
    if 'open_skill_confirmation' in observed.get('actions', {}):
        return False
    if 'skill_cart_disabled' in observed:
        return observed['skill_cart_disabled'] is True
    from core.image_io import read_image
    import cv2
    import numpy as np
    image = read_image(observed['screenshot_path'])
    if image is None or image.shape[:2] != (1280, 720):
        return False
    h, s, v = cv2.split(cv2.cvtColor(image[1050:1115, 230:490], cv2.COLOR_BGR2HSV))
    return bool(np.mean((h >= 35) & (h <= 85) & (s >= 130) & (v >= 90) & (v < 165)) > .7)


def learn_once(device, selection, root, stop, database, *, spend_down=True):
    """Leave both the user's ending and any pre-existing cart untouched."""
    from core.autonomous_training.harvest_skills import learn_harvest_skills
    from core.skill_ocr_performance import harvest_skill_ocr
    if stop.is_set():
        raise RuntimeError('operator_stop')
    observed = device.capture()
    if observed.get('endpoint') != device.endpoint or observed.get('page') not in {'skills', 'finish_ready'}:
        raise RuntimeError('skill_once_page_required')
    if observed['page'] == 'finish_ready':
        if 'open_skills' not in observed.get('actions', {}):
            raise RuntimeError('skill_once_page_required')
        device.context['harvest_summary'] = observed.get('finish_summary')
        receipt = device.step('open_skills', stop)
        if receipt.get('performed') is not True or receipt.get('action_id') != 'open_skills':
            raise RuntimeError('skill_once_entry_failed')
        observed = receipt.get('observation') or {}
    if (observed.get('endpoint') != device.endpoint or observed.get('page') != 'skills'
            or type(observed.get('current_skill_points')) is not int
            or observed['current_skill_points'] < 0):
        raise RuntimeError('skill_once_entry_failed')
    if not _empty_cart(observed):
        raise RuntimeError('skill_once_cart_not_empty')
    context = dict(turn_id=root.name, target_mode='race', single_skill_learning=True,
                   race_profile=dict(distance_type='harvest_unbound', style='any'),
                   policy=dict(harvest_only=True, spend_down=spend_down is True),
                   harvest_summary=observed.get('finish_summary') or device.context.get('harvest_summary'),
                   harvest_skill_list=selection,
                   external_skill_db_path=str(database))
    with harvest_skill_ocr():
        return learn_harvest_skills(device, root / 'batch', context, stop_event=stop,
                                    execute=True, expected_endpoint=device.endpoint)


def _device(address, adb_path, output, stop):
    from core.autonomous_training.live import AutonomousDevice, SKILL_SCROLL_BOUNDARIES

    class SkillOnlyDevice(AutonomousDevice):
        def step(self, action_id, stop_event=None):
            if action_id != 'open_skills' and action_id not in SKILL_SCROLL_BOUNDARIES:
                raise RuntimeError('skill_once_action_forbidden')
            return super().step(action_id, stop_event or stop)

    device = SkillOnlyDevice(address, adb_path, output)
    device.context.update(mode='harvest', harvest_active=True, harvest_learn_skills=True)
    device.connect()
    return device


def _execute(request, selection):
    from contextlib import ExitStack
    from core.device_occupancy import hold
    from desktop.mfa_attempt_review import same_endpoint
    from scripts.mfa_worker import FileStop
    address, backend = endpoint(), backend_root()
    database = backend / 'data/skill_database.json'
    if not database.is_file():
        raise RuntimeError('harvest_external_skill_db_missing')
    with ExitStack() as stack:
        # Public tasks use lock_root, while the local dual installation and the
        # scanner also advertise per-backend occupancy. Take every relevant lease.
        for directory in (lock_root(), backend / 'runs/device-occupancy',
                          backend.parent / 'pacer/backend/runs/device-occupancy'):
            stack.enter_context(hold(directory, address, 'skill_once'))
        for folder in ('public-tasks', 'mfa-live'):
            marker = backend / 'runs' / folder / 'active.json'
            if marker.is_file():
                active = json.loads(marker.read_text(encoding='utf-8-sig'))
                if same_endpoint(active.get('endpoint'), address):
                    raise RuntimeError('skill_once_daily_pending')
        root = backend / 'runs/skill-once' / f'skill-{time.time_ns()}'
        root.mkdir(parents=True)
        stop = FileStop(root / 'stop', request.get('parent_pid'))
        stack.callback(stop.close)
        if stop.is_set():
            raise RuntimeError('operator_stop')
        device = _device(address, os.environ['UMA_ADB_PATH'], root / 'capture', stop)
        report = learn_once(device, selection, root, stop, database, spend_down=request.get("spend_down", True))
        (root / 'result.json').write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding='utf8')
        if report.get('ok') is not True:
            return _fail(report.get('reason'))
        count = report.get('learned_count', 0)
        remain = report.get('remaining_skill_points')
        message = '已按清单购买。' if count else '本次没有可购买的清单项。'
        return dict(ok=True, results=[dict(message=message + '未执行育成结算。', reason=report['reason'],
                                           learned_count=count, remaining_skill_points=remain,
                                           output_dir=str(root))])


def request(value):
    if not isinstance(value, dict) or value.get('action') != 'learn_once' or value.get('confirm') is not True:
        return _fail('skill_once_confirmation_required')
    try:
        selected = value.get('skill_list')
        if not resolve_skill_list(selected)['skill_ids']:
            return dict(ok=True, results=[dict(message='清单没有可购买的技能，已跳过。', reason='skill_list_empty',
                                               learned_count=0, remaining_skill_points=None)])
        # Several D1 modules snapshot the selected endpoint while importing.
        # Bind this worker before importing the planner, transport or device.
        bind(value.get('connection'))
        ocr = backend_root().parent / 'ocr'
        os.environ['PATH'] = str(ocr) + os.pathsep + os.environ.get('PATH', '')
        os.environ['TESSDATA_PREFIX'] = str(ocr / 'tessdata')
        from core.harvest_presets import validate_snapshot
        snapshot = validate_snapshot(dict(version=1, skill_list=selected, factor_profile=None,
                                          rerolls=0, tp_budget=0, jewel_budget=0))
        return _execute(value, snapshot['skill_list'])
    except (ValueError, OSError, RuntimeError, KeyError, TypeError) as error:
        return _fail(str(error))


def main():
    try:
        result = request(json.load(sys.stdin))
    except Exception as error:
        result = _fail(type(error).__name__)
    print(json.dumps(result, ensure_ascii=False))


if __name__ == '__main__':
    main()
