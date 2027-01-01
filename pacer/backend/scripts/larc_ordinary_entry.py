"""Current-career takeover first; configured ordinary setup from home/setup."""
import json
from pathlib import Path
import re

import cv2

from core.auto_trainer.global_home_layout import has_blocking_home_overlay, home_layout_anchors, is_global_home
from core.auto_trainer.safe_advance import SafeAdvancePlanner
from core.career_runtime.screen import Hold
from core.frame_io import read_image_with_retry
from core.perception import Perception
from scripts.larc_ordinary_setup import parse_ordinary_setup
from scripts.ug_parent_one_turn_pipeline import _atomic_write_json


SETUP_TITLES = ('育成剧本', '选择剧本', '剧本选择', '选择养成剧本', '选择育成剧本',
    '选择育成优俊少女', '育成优俊少女选择', '选择养成优俊少女', '养成优俊少女选择',
    '协助卡编成', '辅助卡编成', '支援卡编成', '协助卡牌编成', '选择好友协助卡', '最终确认')
CONSUMING_INPUTS = frozenset({'confirm_ordinary_start', 'request_tp_refill', 'confirm_tp_refill'})


def _looks_like_global_home_screen(image, text: str) -> bool:
    """Fallback home check when a transient toast or badge hides the portal button."""
    if home_layout_anchors(image)[1:] != (True, True) or has_blocking_home_overlay(image):
        return False
    if '主页' not in text:
        return False
    if any(k in text for k in ('体力', '回合', '失败率', '干劲', '技能点数')):
        return False
    nav_hits = sum(
        1 for k in ('强化编成', '剧情', '赛事', '招募', '特设商店', '社团', '演出剧场')
        if k in text
    )
    home_cues = any(k in text for k in ('养成', '育成', '公告', '活动确认'))
    return nav_hits >= 2 and home_cues


def _opening_already_submitted(ctx, owner):
    if owner.get('run_session_id') != ctx.run_id or owner.get('device') != ctx.progress['device']:
        raise ValueError('ordinary_opening_context_mismatch')
    if owner.get('new_career_started'):
        return True
    preparation = owner.get('preparation_root')
    if not preparation:
        # Old pending owner records had no input ledger. Do not infer a tap.
        return owner.get('status') == 'pending'
    path = Path(preparation).resolve()
    if not path.is_relative_to(ctx.root.resolve()):
        raise ValueError('ordinary_opening_path_outside_run')
    for name in ('ordinary_start.json', 'cut_farming.json'):
        ledger = path / name
        if not ledger.is_file():
            continue
        data = json.loads(ledger.read_text(encoding='utf-8'))
        if (data.get('ordinary_start_submitted') or data.get('tp_items_reserved')
                or data.get('carrots_reserved')
                or (data.get('pending_action') or {}).get('state') in CONSUMING_INPUTS):
            return True
    return False  # No consuming input was recorded in either ledger; navigation can resume.


def _return_from_outside(ctx, image, output):
    """Offer a fresh opening's unowned frame to the shared non-consuming route."""
    from core.auto_trainer.ability_ocr_probe import _default_ocr_reader
    from core.auto_trainer.runtime_control import controlled_sleep, current
    from core.career_runtime.home_entry import return_to_home
    from core.current_profile.observer import read_tokens
    from core.native_capture_adb import adb_for_capture
    from scripts.larc_live_takeover import observe_current
    from scripts.larc_transition_probe import normalized_frame

    endpoint = ctx.progress['device']
    adb = getattr(getattr(ctx, 'transition_probe', None), 'adb', None)
    created = None
    scale = None
    engine = _default_ocr_reader()._get_engine()

    def checkpoint():
        control = current()
        if control is not None:
            control.checkpoint('ordinary_return_home')

    def capture():
        nonlocal adb, created, scale
        # A non-match must not open a connection. Reuse the run's own probe
        # where available, including its native-to-ADB capture fallback.
        if adb is None:
            created = adb = adb_for_capture(ctx.port)
            if not adb.supports_in_memory_capture and not adb.connect():
                raise Hold('ordinary_home_connect_failed')
        if adb.address != endpoint:
            raise Hold('ordinary_home_device_mismatch')
        output.mkdir(parents=True, exist_ok=True)
        raw = adb.screenshot(str(output/'navigation.png'))
        frame = normalized_frame(raw)
        if frame is None:
            raise Hold('ordinary_home_frame_unreadable')
        scale = raw.shape[1] // 720
        return frame, read_tokens(frame, engine)

    def tap(action, point):
        nonlocal scale
        if scale is None or adb.address != endpoint:
            raise Hold('ordinary_home_capture_required')
        # Only the route's fresh recheck supplies a usable scale. A tap
        # consumes it even when the transport cannot acknowledge the input.
        x, y = (round(value * scale) for value in point)
        scale = None
        if not adb.tap(x, y, scaled=False):
            raise Hold('ordinary_home_input_unverified')

    try:
        if not return_to_home(image, read_tokens(image, engine), capture=capture, tap=tap,
                              wait=controlled_sleep, checkpoint=checkpoint, endpoint=endpoint):
            return None
        return observe_current(ctx, output/'arrival', adb=adb, persist_route=False)
    finally:
        if created is not None and hasattr(created, 'close'):
            created.close()


def _classify_entry_frame(scene, *, arrived=False):
    # Known in-career pages belong to the existing owners. No extra screenshot
    # or setup OCR is needed, even when the configured character is different.
    if scene.get('owner') == 'race' or scene.get('state') in {
            'training_menu', 'dialogue', 'event_choice', 'skill_acquisition'}:
        return 'takeover', None
    # The live classifier also calls the global lobby "main_menu". Verify
    # that specific arrival visually, without taking over the career menu.
    if scene.get('state') == 'main_menu' and not (
            arrived and scene.get('safe_reason') in {'global_home','enter_training_from_home'}):
        return 'takeover', None
    source=Path(scene['source'])
    image=read_image_with_retry(source)
    if image is None or image.shape[:2] not in {(1280,720),(2560,1440)}:
        return 'ordinary_entry_frame_unreadable', None
    image=cv2.resize(image,(720,1280))
    modal=SafeAdvancePlanner._continue_training_modal_button(Perception().analyze_image(image),image)
    from core.auto_trainer.frame_safety import FrameSafetyAnalyzer
    text=FrameSafetyAnalyzer().analyze(source).visible_text
    home = is_global_home(image) or _looks_like_global_home_screen(image, text)
    setup_page=any(title in text for title in SETUP_TITLES) or all(
        label in text for label in ('第1人','第2人','契合度','继承技能'))
    outside_scope = any(term in text for term in ('充值','人民币','支付','购买商品','购买宝石',
                                    '购买萝卜','选择账号','更换账号','输入密码','手机号登录'))
    if not home and modal is None and not setup_page:
        if (arrived or scene.get('owner') != 'unknown' or scene.get('state')
                or outside_scope or SafeAdvancePlanner._is_account_login_conflict_text(text)
                or scene.get('safe_reason') in {'account_login_conflict', 'connection_conflict'}):
            return 'takeover', None
        return 'unowned', image
    if outside_scope:
        return 'ordinary_entry_outside_scope', None
    if modal is not None or home and re.search(r'(?:初级|经典级|高级)[\s\S]*?(?:出道前|月|远征)',text):
        return 'existing', None
    return 'start', None


def prepare_ordinary_entry(ctx, scene, output, *, starter=None, reconnect=None):
    config_path=ctx.root/'session/ordinary_setup.json'
    if not config_path.is_file():
        return {'ok':True,'reason':'current_career_only','changed':False}
    data=json.loads(config_path.read_text(encoding='utf-8'))
    if (data.get('run_session_id')!=ctx.run_id or data.get('device')!=ctx.progress['device']):
        raise ValueError('ordinary_setup_context_mismatch')
    owner_path=ctx.root/'session/ordinary_opening_owner.json'
    page, image = _classify_entry_frame(scene)
    arrived = False
    # Only a new configured ordinary record can initiate navigation. Never
    # leave a pending opening, a cut attempt or an existing run to start over.
    if (page == 'unowned' and not ctx.progress.get('actions_completed', 0)
            and not owner_path.is_file() and getattr(ctx, 'cut_farming_hook', None) is None
            and parse_ordinary_setup(data.get('setup'))['character_id'] not in {'current','validation'}):
        try:
            fresh = _return_from_outside(ctx, image, Path(output))
        except Hold as error:
            return {'ok':False,'reason':'ordinary_home_navigation_failed','message':str(error),'changed':False}
        if fresh is not None:
            arrived = True
            page, _ = _classify_entry_frame(fresh, arrived=True)
    if page in {'unowned','takeover'}:
        return {'ok':True,'reason':'current_career_takeover','changed':arrived}
    if page not in {'start','existing'}:
        return {'ok':False,'reason':page,'changed':False}
    output=Path(output)
    output.mkdir(parents=True,exist_ok=True)
    if reconnect is None:
        from scripts.larc_same_account_reconnect import reconnect_existing_career
        reconnect=reconnect_existing_career
    if page == 'existing':
        result=reconnect(ctx,output/'existing',title_start_submitted=True,require_existing_career=True)
        result={**result,'changed':result.get('ok') is True,'new_career_started':False}
    else:
        if owner_path.is_file():
            owner=json.loads(owner_path.read_text(encoding='utf-8'))
            if _opening_already_submitted(ctx,owner):
                return {'ok':False,'reason':'ordinary_opening_input_unknown_not_replayed','changed':False}
        if ctx.progress.get('actions_completed',0)>0:
            return {'ok':False,'reason':'ordinary_opening_requires_new_local_record','changed':False}
        setup=parse_ordinary_setup(data.get('setup'))
        if setup['character_id'] in {'current','validation'}:
            return {'ok':False,'reason':'ordinary_opening_requires_selected_costume','changed':False}
        d1_root=getattr(ctx,'d1_skill_root',None)
        if starter is None and (not d1_root or not (Path(d1_root)/'core/autonomous_training/trainee.py').is_file()):
            return {'ok':False,'reason':'ordinary_trainee_library_missing','changed':False}
        owner={'run_session_id':ctx.run_id,'device':ctx.progress['device'],'status':'pending',
            'preparation_root':str(output/'new/preparation')}
        _atomic_write_json(owner_path,owner)
        if starter is None:
            from scripts.larc_ordinary_start import start_preselected_ordinary_career
            starter=start_preselected_ordinary_career
        result=starter(ctx,output/'new',trainee_name=setup['character_name'],
            trainee_variant=setup['character_id'],setup=setup,d1_root=d1_root,max_tp_items=0)
        if result.get('reason')=='existing_career_handoff':
            result=reconnect(ctx,output/'existing',title_start_submitted=True,require_existing_career=True)
            result={**result,'new_career_started':False}
        else:
            result={**result,'new_career_started':result.get('ok') is True}
        if result.get('ok'):
            owner.update(status='complete',new_career_started=result.get('new_career_started',False))
            if result.get('new_career_started'):
                owner['trainee_identity']={'variant_id':setup['character_id'],
                    'character_id':setup['character_id'][:4],
                    'basis':'ordinary_start_confirmed_with_selected_costume'}
            _atomic_write_json(owner_path,owner)
            if result.get('new_career_started'):
                from scripts.larc_ordinary_setup import save_opening_support_observation
                save_opening_support_observation(ctx,setup,result.get('support_setup_observation'))
        result['changed']=result.get('ok') is True
    _atomic_write_json(output/'report.json',result)
    return result
