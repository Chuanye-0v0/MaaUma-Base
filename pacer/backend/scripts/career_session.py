"""Local career entry for registered portrait scenarios. Never accepts a module path."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sys
from importlib import import_module

BACKEND=Path(__file__).resolve().parents[1]
PACER=BACKEND.parent
if __package__ in (None,''):
    sys.path.insert(0,str(BACKEND))

# A registration declares a module providing compile, preflight and build.
SCENARIOS={'uaf':('core.uaf_cn.adapter','uaf-cn')}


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


def _verify_next_round_home(runner,index):
    """An empty state file is created before the first frame, even on a failed connection."""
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
    if not home_portal(page) and runner.return_from_lobby(page):
        page=runner.page()
    if not home_portal(page) or page.has('^继续养成$|养成中断|养成中$'):
        raise Hold('上局结束后未确认游戏主页，不会自动开下一局')
    runner.save(batch_home_verified=True)


def main(argv=None):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--scenario',choices=SCENARIOS,required=True)
    parser.add_argument('--serial',required=True)
    parser.add_argument('--adb',type=Path)
    parser.add_argument('--run',required=True)
    mode=parser.add_mutually_exclusive_group(required=True)
    for option in ('start','resume','check'):
        mode.add_argument('--'+option,action='store_true')
    args=parser.parse_args(argv)
    log=device=owner=runner=None
    try:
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
        def play(directory,frozen,fresh,index):
            nonlocal log,runner
            runner=None
            log=Log(directory)
            log.request=root/'pause.flag'
            device.log=log
            with profile(log,resume=not fresh) as timing:
                log.check()
                runner=scenario.build(frozen,log,device,fresh=fresh)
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
                return runner.state
        with device.owner(),hold(root.parent,args.serial,'pacer'):
            # Retire previous runs only once the new plan and series exist,
            # under the same controller lock used to perform the handoff.
            owner=PortraitSeries(log,args.serial,plan,play,resume=args.resume)
            if not args.resume:
                for other in root.parent.glob(str(port)+'-*'):
                    if other!=root and other.is_dir() and unfinished(other):
                        (other/'discarded.flag').write_text('superseded',encoding='utf-8')
            report,code=drive_series(owner)
            if code==0:
                log.cleanup_scratch()
            log.event('return',count=device.action_count,batch_count=report['career_batch']['completed'])
            return code
    except Exception as exc:
        safe=type(exc).__name__ in ('Hold','Halt','ManualHandoff') or isinstance(exc,ValueError) and any('\u4e00'<=v<='\u9fff' for v in str(exc))
        msg=str(exc)[:200] if safe else '请检查本轮方案与当前界面（'+type(exc).__name__+'）'
        if log is not None:
            frame=log.shot(device.last_frame,'hold') if (device is not None and device.last_frame is not None
                        and type(exc).__name__!='Halt') else None
            log.event('pause',message=msg,frame=frame)
            if owner is not None:
                from core.career_runtime.notices import notify_paused
                notify_paused(owner,exc,runner)
        else:
            print(msg,flush=True)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
