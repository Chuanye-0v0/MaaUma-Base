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
    log=device=None
    try:
        mod,folder=SCENARIOS[args.scenario]
        port=target(args.serial)
        root=run_path(args.run,port,PACER/'runs'/folder)
        os.environ.update(UMA_ADB_PORT=str(port),UMA_PUBLIC_ENDPOINT=args.serial,
                          UMA_CUT_PORTABLE_ROOT=str(BACKEND),UMA_CUT_CAPTURE_BACKEND='adb')
        from core.career_runtime.series import PortraitSeries,drive_series,unfinished
        from core.career_runtime.device import Log,Device
        from core.career_runtime.screen import Hold,Halt,home_portal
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
            nonlocal log
            log=Log(directory)
            log.request=root/'pause.flag'
            device.log=log
            log.check()
            runner=scenario.build(frozen,log,device,fresh=fresh)
            from core.career_runtime.tp import remaining
            runner.tp_left=remaining(owner,index)
            device.ensure_connected()
            if fresh and index>1:
                page=runner.page()
                if not home_portal(page) or page.has('^继续养成$|养成中断|养成中$'):
                    raise Hold('上局结束后未确认游戏主页，不会自动开下一局')
            runner.run(allow_start=True)
            return runner.state
        with device.owner(),hold(root.parent,args.serial,'pacer'):
            if not args.resume:
                for other in root.parent.glob(str(port)+'-*'):
                    if other!=root and other.is_dir() and unfinished(other):
                        (other/'discarded.flag').write_text('superseded',encoding='utf-8')
            owner=PortraitSeries(log,args.serial,plan,play,resume=args.resume)
            report,code=drive_series(owner)
            if code==0:
                log.cleanup_scratch()
            log.event('return',count=device.action_count,batch_count=report['career_batch']['completed'])
            return code
    except Exception as exc:
        safe=type(exc).__name__ in ('Hold','Halt') or isinstance(exc,ValueError) and any('\u4e00'<=v<='\u9fff' for v in str(exc))
        msg=str(exc)[:200] if safe else '请检查本轮方案与当前界面（'+type(exc).__name__+'）'
        if log is not None:
            frame=log.shot(device.last_frame,'hold') if (device is not None and device.last_frame is not None
                        and type(exc).__name__!='Halt') else None
            log.event('pause',message=msg,frame=frame)
        else:
            print(msg,flush=True)
        return 2


if __name__=='__main__':
    raise SystemExit(main())
