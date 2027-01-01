"""Local career entry for registered portrait scenarios. Never accepts a module path."""
from __future__ import annotations

import argparse
import builtins
from copy import deepcopy
import json
import math
import os
from pathlib import Path
import re
import sys
from importlib import import_module
from traceback import walk_tb
from types import SimpleNamespace

BACKEND=Path(__file__).resolve().parents[1]
PACER=BACKEND.parent
if __package__ in (None,''):
    sys.path.insert(0,str(BACKEND))

# A registration declares a module providing compile, preflight and build.
SCENARIOS={'uaf':('core.uaf_cn.adapter','uaf-cn')}


_VECTOR_SIZES = dict.fromkeys(('growth_rates', 'blue_factors', 'target', 'floor', 'weights',
                               'stats_display_gain', 'discipline_gain', 'stats_display',
                               'stat_caps_display', 'discipline_levels'), 5)
_VECTOR_SIZES.update({'extra_factors': 6, 'color wins': 3})
_BOARD_FIELDS = set(_VECTOR_SIZES) | {
    'turn', 'slot', 'failure_rate', 'failure_rate_bias', 'confidence', 'skill_pt', 'skill_pt_gain',
    'motivation', 'mood', 'vital', 'max_vital', 'vital_delta', 'rainbow_count', 'consultation_remaining',
    'ryoka_outings_completed', 'fans', 'races_run', 'races_won', 'race_streak', 'bond', 'heat',
    'selected_level', 'discipline level', 'color total', 'training color', 'wins',
}
_VALUE_HINTS = {
    'six support descriptions required': '支援卡信息不足或数量异常，需要 6 个卡位',
    'five original training colors required': '需确认五项训练的原始颜色',
    'unknown support type': '支援卡类型未确认',
    'no legal action': '当前没有可用动作',
    'action mapping changed': '可用动作与评分结果不一致',
    'non-finite price': '动作评分出现非有限数值',
    'not a free date': '当前回合不能自由训练',
    'only a free training menu is supported': '需要自由训练菜单',
    'ordinary outing must be removed by host': '训练菜单含普通外出',
    'integer risk limit required in [0,100]': '失败率上限应为 0 到 100 的整数',
    'dynamic_risk must be a boolean': '动态风险选项格式错误',
    'requested role is not included in this package': '当前策略不支持该育成用途',
    'unsupported N1 variant': '当前 N1 策略分支不可用',
}


def _value_hint(text):
    # UAF contract exceptions can include the full repr of an input after ':'.
    field = text.partition(':')[0].removeprefix('invalid ')
    if text.startswith('invalid ') and field in _BOARD_FIELDS:
        return field + ' 取值无效'
    field = text.partition(' needs ')[0]
    size = _VECTOR_SIZES.get(field)
    if size and text == f'{field} needs {size} values':
        return f'{field} 需要 {size} 项'
    return _VALUE_HINTS.get(text, '')


def _pause_message(exc):
    kind = type(exc).__name__
    if kind in ('Hold', 'Halt', 'ManualHandoff'):
        return str(exc)[:200]
    if getattr(builtins, kind, None) is not type(exc) and type(exc) is not json.JSONDecodeError:
        kind = 'ValueError' if isinstance(exc, ValueError) else 'Exception'
    text = (exc.args[0] if isinstance(exc, ValueError) and len(exc.args) == 1
            and type(exc.args[0]) is str else '')
    site = ''
    for frame, line in walk_tb(exc.__traceback__):
        code = frame.f_code
        path = Path(code.co_filename)
        if not path.is_relative_to(BACKEND) or frame.f_globals.get('__file__') != code.co_filename:
            continue
        relative = path.relative_to(BACKEND).as_posix()
        if not re.fullmatch(r'(core|scripts|desktop|bridges)(/[a-zA-Z_]\w*)+\.py', relative, re.ASCII):
            continue
        # Only authored prompts are safe. Bad input and file paths can also contain Chinese.
        if re.search('[\u4e00-\u9fff]', text):
            if text in code.co_consts:
                return text[:200]
            # Retain the prompt but never append an untrusted filename or race ID.
            for prefix in ('UAF 资源校验失败，请修复安装 · ', '缺少国服比赛名称，不能执行赛程 '):
                if prefix in code.co_consts and text.startswith(prefix):
                    return prefix.rstrip(' ·')
            if relative == 'core/career_batch.py' and re.fullmatch('本轮育成次数请填1～[0-9]{1,4}的整数。', text):
                return text
        if code.co_name.isascii() and code.co_name.isidentifier():
            module = relative[:-3].removesuffix('/__init__').replace('/', '.')
            site = f'{module}.{code.co_name} 第 {line} 行'
    return ' · '.join(filter(None, (f'请检查本轮方案与当前界面（{kind}）', _value_hint(text), site)))


def target(serial):
    match=re.fullmatch(r'127\.0\.0\.1:([1-9][0-9]{0,4})',serial)
    if not match or not 1<=int(match[1])<=65535:
        raise ValueError('请选择面板中的本机模拟器连接')
    return int(match[1])


def run_path(value,port,runs):
    if not re.fullmatch(str(port)+r'-[0-9]{8}-[0-9]{6}-[0-9]{3}',value):
        raise ValueError('运行目录与当前控制器不匹配')
    folder=runs/value
    if folder.resolve()!=folder or not folder.is_dir():
        raise ValueError('运行目录不在本次安装内')
    return folder


def _advance_post_career_tail(runner, page):
    """Advance only free, read-only post-career settlement tail notices to reach Home."""
    from core.career_runtime.screen import bright_green
    if page.has('购买|支付|充值|宝石|消耗|确定因子|重新获得因子|技能获取|继续养成|养成中断'):
        return False
    if page.has('^关注训练员$', 300, 530) and (pos := page.point('^取消$|^关闭$', 730, 950, 60, 530)):
        runner.tap('dismiss-follow-trainer', pos)
        return True
    if (page.has('领取成功|活动剧情解锁|解锁角色剧情|获得嘉年华加成技能', 0, 960)
            and not page.has('取消')
            and (pos := page.point('^关闭$', 740, 1255, 75, 540))):
        runner.tap('close-finish-unlock', pos)
        return True
    if (page.has('活动奖励|获得的活动积分|活动加成总计', 0, 840)
            and (pos := page.point('^下一页$|^继续$|^确定$', 1080, 1273, 210, 510))
            and bright_green(page.im, *pos)):
        runner.tap('next-activity-points', pos, limit=3)
        return True
    if page.has('^完成养成$') and page.has('活动首页|团队编成|编入队伍') and (pos := page.point('^取消$|^关闭$|^前往主页$', 580, 1002, 55, 355)):
        runner.tap('dismiss-post-career-offer', pos)
        return True
    if (page.has('^获得誉名$|^获得称号$', 0, 150) and (pos := page.point('^确定!?$', 1070, 1260, 211, 509))
            and bright_green(page.im, *pos)):
        runner.tap('accept-title', pos)
        return True
    if page.has('^关闭$', 1065) and page.has('养成信息|继承|场地适应性|育成信息'):
        runner.tap('close-summary', page.point('^关闭$', 1065))
        return True
    if (page.has('评分|总战绩|总成绩|主要获胜经历|战[0-9]+胜|获得奖励|获得道具')
            and (pos := page.point('^下一页$|^继续$|^确定$', 1080, 1273, 232, 491))
            and bright_green(page.im, *pos)):
        runner.tap('next-career-tail', pos, limit=3)
        return True
    return False


def _verify_next_round_home(runner,index):
    """An empty state file is created before the first frame, even on a failed connection."""
    from core.career_runtime.finish import guard_gallery
    from core.career_runtime.screen import Hold,home_portal
    state=runner.state
    if index==1 or state.get('batch_home_verified') is True:
        return
    # Older sessions have no marker. Preserve setup and in-career progress,
    # especially when an opening input or a refill already has a receipt.
    if any(state.get(k) for k in ('entered','entry_pending','spent_tp','entry_refill',
            'refill_flow','pending','turn','actions','finishing','checked_deck','locked_deck',
            'verified_variant','trainee_scans','support_settings')):
        return
    page=runner.page()
    fade_waits=0
    for _ in range(8):
        if page.has('^继续养成$|养成中断|养成中$'):
            break
        guard_gallery(page, returning=True)
        if home_portal(page):
            runner.save(batch_home_verified=True)
            return
        if runner.return_from_lobby(page):
            for _poll in range(3):
                page=runner.page(.45)
                if home_portal(page) or page.labels:
                    break
            continue
        if _advance_post_career_tail(runner, page):
            page=runner.page(.55)
            continue
        if not page.labels and fade_waits < 2:
            fade_waits += 1
            page=runner.page(.40)
            continue
        break
    if not home_portal(page) or page.has('^继续养成$|养成中断|养成中$'):
        raise Hold('上局结束后未确认游戏主页，不会自动开下一局')
    runner.save(batch_home_verified=True)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scenario',choices=SCENARIOS,required=True)
    parser.add_argument('--serial',required=True)
    parser.add_argument('--adb',type=Path)
    parser.add_argument('--run',required=True)
    parser.add_argument('--manual-finish-round',type=int)
    parser.add_argument('--manual-finish-key')
    parser.add_argument('--auto-refresh-wake',action='store_true')
    parser.add_argument('--expected-refresh-until',type=float)
    parser.add_argument('--expected-plan-key')
    mode=parser.add_mutually_exclusive_group(required=True)
    for option in ('start','resume','check'):
        mode.add_argument('--'+option,action='store_true')
    args=parser.parse_args(argv)
    log=device=owner=runner=None
    checking_manual=args.manual_finish_round is not None or args.manual_finish_key is not None
    try:
        if checking_manual and (not args.resume or args.scenario!='uaf'
                or not args.manual_finish_round or args.manual_finish_round<1
                or not re.fullmatch('[0-9a-f]{64}',args.manual_finish_key or '')):
            raise ValueError('已手动收尾仅可在继续本轮时使用，请同时确认局号和本局记录')
        if args.auto_refresh_wake and (not args.resume or checking_manual
                or args.expected_refresh_until is None
                or not math.isfinite(args.expected_refresh_until)
                or not 1577836800<=args.expected_refresh_until<=4102444800
                or not re.fullmatch('[0-9a-f]{64}',args.expected_plan_key or '')):
            raise ValueError('自动刷新续跑参数无效，已取消唤醒')
        mod,folder=SCENARIOS[args.scenario]
        port=target(args.serial)
        root=run_path(args.run,port,PACER/'runs'/folder)
        os.environ.update(UMA_ADB_PORT=str(port),UMA_PUBLIC_ENDPOINT=args.serial,
                          UMA_CUT_PORTABLE_ROOT=str(BACKEND),UMA_CUT_CAPTURE_BACKEND='adb')
        from core.career_runtime.series import PortraitSeries,drive_series,unfinished
        from core.career_runtime.device import Log,Device
        from core.career_runtime.timing import profile
        from core.career_runtime.screen import Hold,Halt
        from core.cut_portable_lease import hold
        import cv2
        cv2.setNumThreads(1)
        scenario=import_module(mod)
        if args.resume:
            plan=json.loads((root/'plan.json').read_bytes())
            if not unfinished(root):
                raise Hold('当前没有未完成的育成记录')
        else:
            request=json.loads((root/'request.json').read_bytes())
            if request.get('endpoint')!=args.serial:
                raise Hold('确认后控制器已改变，请重新打开运行窗口')
            plan=scenario.compile_request(request)
        summary=scenario.preflight(plan)
        if args.check:
            print(json.dumps(dict(ok=True,actions=0,**summary),ensure_ascii=False))
            return 0
        if not args.adb or not args.adb.is_absolute() or not args.adb.is_file():
            raise Hold('请先在面板选择有效的 ADB')
        log=Log(root)
        device=Device(args.adb,args.serial,log)
        def verify_manual_home(directory,frozen,state):
            from core.career_runtime.finish import manual_finish_home
            # Binding a legacy snapshot may normalize deck fields. Neither
            # that normalization nor a landscape skip belongs to this check.
            # page() checks the series pause flag after capture and OCR, even in round-N.
            snapshot=SimpleNamespace(root=directory,load=lambda name:dict(state),
                                     save=lambda *args:None,check=owner.log.check)
            readonly=SimpleNamespace(serial=device.serial,
                                     capture=lambda delay:device.capture(delay,allow_landscape_skip=False))
            check=scenario.build(frozen,snapshot,readonly,fresh=False)
            if (check.owner_plan_key!=owner.key or check.state.get('key')!=args.manual_finish_key
                    or type(state.get('turn')) is not int or state['turn']!=check.final_turn):
                raise Hold('本局不在最后回合或绑定已变化，请重新核对')
            device.ensure_connected()
            device.foreground()
            page=check.page()
            if not manual_finish_home(page):
                raise Hold('未确认干净的游戏主页。请先完成本局收尾并关闭弹窗，再点「已手动收尾」')
            device.foreground()

        def play(directory,frozen,fresh,index):
            nonlocal log,runner
            runner=None
            log=Log(directory)
            log.request=root/'pause.flag'
            device.log=log
            with profile(log,resume=not fresh) as timing:
                log.check()
                runner=scenario.build(frozen,log,device,fresh=fresh)
                filter_cache_file=root.parent/f'.support-filter-cache-{port}.json'
                if fresh and not runner.state.get('support_filter_cache'):
                    seed_cache=owner.support_filter_cache
                    if not (isinstance(seed_cache,dict) and seed_cache.get('verified') is True) and filter_cache_file.is_file():
                        try:
                            loaded_cache=json.loads(filter_cache_file.read_bytes())
                            if isinstance(loaded_cache,dict) and loaded_cache.get('verified') is True:
                                seed_cache=loaded_cache
                        except Exception:
                            seed_cache=None
                    if isinstance(seed_cache,dict) and seed_cache.get('verified') is True:
                        runner.save(support_filter_cache=deepcopy(seed_cache))
                if (owner.parent_rotation is not None and not runner.state.get('entered')
                        and not runner.state.get('entry_pending')):
                    owner.resolve_parent_rotation()
                    cur_rot=runner.state.get('parent_rotation_state') or {}
                    if (fresh or not cur_rot
                            or cur_rot.get('waiting_refresh_until')!=owner.parent_rotation.get('waiting_refresh_until')):
                        extra_reset={}
                        if cur_rot.get('waiting_refresh_until') and not owner.parent_rotation.get('waiting_refresh_until'):
                            extra_reset=dict(
                                parent_borrow_probed=False,
                                parent_picking_slot=None,
                                parent_borrow_tried_points=[],
                                parent_borrow_card_tapped=False,
                                parent_fallback_card_tapped=False,
                                parent_list_scrolls=0,
                                parent_list_last_sig=None,
                                parent_rotation_match=None,
                                observed_parents=None,
                                active_parent_selection=None,
                                parent_borrow_outcome=None,
                            )
                        runner.save(parent_rotation_state=deepcopy(owner.parent_rotation),**extra_reset)
                runner.retry_unconfirmed = bool(args.resume and not fresh and runner.state.get('skills_started')
                                                and not runner.state.get('skills_done'))
                if timing is not None and runner.state.get('entered'):
                    timing.switch('finish' if runner.state.get('finishing') else 'career',
                                  runner.state.get('turn',0))
                from core.career_runtime.tp import remaining
                runner.tp_left=remaining(owner,index)
                device.ensure_connected()
                _verify_next_round_home(runner,index)
                runner.run(allow_start=True)
                sfc=runner.state.get('support_filter_cache')
                if isinstance(sfc,dict) and sfc.get('verified') is True:
                    owner.support_filter_cache=deepcopy(sfc)
                    try:
                        from core.career_runtime.device import atomic_write,dumps
                        atomic_write(filter_cache_file,dumps(sfc).encode('utf-8'))
                    except Exception:
                        pass
                return runner.state
        def _refresh_ready_check():
            if any((root/name).is_file() for name in ('pause.flag','stop-after.flag','discarded.flag')):
                return False
            device.ensure_connected()
            return not any((root/name).is_file() for name in ('pause.flag','stop-after.flag','discarded.flag'))

        with device.owner(),hold(root.parent,args.serial,'pacer'):
            if args.auto_refresh_wake and any((root/name).is_file() for name in ('pause.flag','stop-after.flag','discarded.flag')):
                log.event('auto-wake-skipped',reason='operator_flag',message='检测到暂停/停止/归档标记，已跳过自动唤醒续跑。')
                return 0
            # Retire previous runs only once the new plan and series exist,
            # under the same controller lock used to perform the handoff.
            if args.resume and not unfinished(root):
                raise Hold('本轮已完成或被替代，请刷新本轮记录')
            owner=PortraitSeries(log,args.serial,plan,play,resume=args.resume,
                                 ready_check=_refresh_ready_check,
                                 action_counter=lambda:device.action_count)
            if args.auto_refresh_wake:
                actual_wait=(owner.parent_rotation or {}).get('waiting_refresh_until')
                if (not isinstance(actual_wait,(int,float)) or isinstance(actual_wait,bool)
                        or not math.isfinite(actual_wait)
                        or actual_wait!=args.expected_refresh_until
                        or owner.key!=args.expected_plan_key
                        or owner.batch['completed']>=owner.batch['max_careers']
                        or owner.batch.get('stopped_after') is not None):
                    log.event('auto-wake-skipped',reason='target_mismatch',message='等待刷新记录已变化，已跳过本次自动唤醒。')
                    return 0
            if checking_manual:
                owner.confirm_manual_finish(args.manual_finish_round,args.manual_finish_key,verify_manual_home)
                checking_manual=False
            if not args.resume:
                for other in root.parent.glob(str(port)+'-*'):
                    if other!=root and other.is_dir() and unfinished(other):
                        (other/'discarded.flag').write_text('superseded',encoding='utf-8')
            report,code=drive_series(owner)
            if report.get('status')=='waiting_refresh':
                log.event('waiting-refresh',message=report.get('message') or '今日借用次数已用完，已释放设备并等待北京时间 05:00 刷新后检查续跑。')
            if code==0:
                log.cleanup_scratch()
            log.event('return',count=device.action_count,batch_count=report['career_batch']['completed'])
            return code
    except Exception as exc:
        msg=_pause_message(exc)
        if log is not None:
            from core.career_runtime.notices import ManualHandoff
            if isinstance(exc, ManualHandoff) and exc.point == 'finish_return':
                # The user is browsing the gallery. Preserve the stopped round
                # without capturing their gallery or offering a crash report.
                log.event('waiting-home',message=msg)
                return 2
            frame=log.shot(device.last_frame,'hold') if (device is not None and device.last_frame is not None
                        and type(exc).__name__!='Halt') else None
            log.event('pause',message=msg,frame=frame)
            if owner is not None and not checking_manual:
                from core.career_runtime.notices import notify_paused
                notify_paused(owner,exc,runner)
        else:
            print(msg,flush=True)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
