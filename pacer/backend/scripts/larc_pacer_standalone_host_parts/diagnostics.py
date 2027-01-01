"""Read-only capture probes and saved run diagnostics."""
import json
from pathlib import Path


def capture_probe(config):
    """Read-only transport timing. No game navigation, login or saved images."""
    import time
    from statistics import mean
    from core.adb import ADB
    from core.portable_capture import reset_capture_probe
    from core.portable_adb_capture import reset_adb_frame_probe
    endpoint=f"127.0.0.1:{config['adb_port']}"
    reset_capture_probe(config['adb_path'], config['adb_port'])
    reset_adb_frame_probe((str(Path(config['adb_path']).resolve()),endpoint))
    device=ADB(port=config['adb_port'])
    try:
        if not device.connect():return {'ok':False,'connected':False,'endpoint':endpoint,'message':'ADB连接失败，请检查模拟器ADB开关和端口。'}
        started=time.perf_counter()
        frame=device.read_frame(deadline=time.monotonic()+10.)
        first_ms=round((time.perf_counter()-started)*1000,2)
        if frame is None:return {'ok':False,'connected':True,'endpoint':endpoint,'message':'ADB已连接，但未取得画面，请保持模拟器启动后重试。',**device.capture_diagnostics()}
        size=(frame.shape[1],frame.shape[0])
        samples=[]
        for _ in range(3):
            started=time.perf_counter();fresh=device.read_frame(deadline=time.monotonic()+3.)
            if fresh is None:break
            samples.append(round((time.perf_counter()-started)*1000,2))
        details=device.capture_diagnostics();backend=details['backend']
        fallback=backend.startswith('adb-') and (bool(details.get('fallback_reasons')) or details.get('native_available') is False)
        label=('雷电高速截图' if backend.startswith('ldplayer-opengl') else
               'MuMu高速截图' if backend=='mumu-ipc' else 'ADB直传截图' if backend=='adb-raw' else 'ADB兼容截图')
        average=round(mean(samples),2) if samples else None
        is_slow=bool(fallback or (average is not None and average>=250.0))
        supported=size==(720,1280)
        if supported:
            message=(f'连接成功 · {label}'
                     +(f' · 约{average:.0f}毫秒/张' if average is not None else '')
                     +(' · 原生高速通道未启用' if fallback else ' · 截图偏慢，建议切换高速截图通道' if is_slow else ''))
        else:
            message='已连接；刷切需要竖屏720×1280，请调整后再开始。'
        return {'ok':supported,'connected':True,'endpoint':endpoint,'size':list(size),'capture_label':label,
                'fallback':fallback,'is_slow':is_slow,
                'first_frame_ms':first_ms,'capture_ms':samples,'mean_capture_ms':average,
                'message':message,'read_only':True,'screenshots_saved':False,**details}
    finally:
        device.close()


def capture_parent_picker_slot(config, *, expected_source=None):
    """Read-only single-frame capture of the green-ring-selected parent card in the picker."""
    import time
    from core.adb import ADB
    from core.career_runtime.screen import Page, canonical
    from core.uaf_capture.cn_probe import analyze_frame, build_ocr
    from core.uaf_cn.opening import parse_selected_parent_from_picker

    device = ADB(port=config['adb_port'])
    try:
        if not device.connect():
            return {'ok': False, 'reason': 'adb_connect_failed', 'message': 'ADB 连接失败，请检查模拟器是否已启动。'}
        frame = device.read_frame(deadline=time.monotonic() + 10.)
        if frame is None or getattr(frame, 'size', 0) == 0:
            return {'ok': False, 'reason': 'capture_empty', 'message': '未能取得模拟器画面，请稍后重试。'}
        im = canonical(frame)
        info = analyze_frame(im, ocr=build_ocr())
        page = Page(im, info)
        return parse_selected_parent_from_picker(page, expected_source=expected_source)
    except Exception as exc:
        return {'ok': False, 'reason': 'capture_error', 'message': f'读取失败：{exc}'}
    finally:
        device.close()


def runtime_capture_info(snapshot, root):
    """Show the last completed capture, using its text report without device I/O."""
    last=(snapshot.get('record') or {}).get('last_turn') or {}
    attempt=((snapshot.get('cut') or {}).get('current_attempt_root')
        or (snapshot.get('run_root') if snapshot.get('mode')=='career' else None))
    if not attempt or not last.get('output'):return None
    attempt=Path(attempt).resolve();turn=Path(last['output']).resolve()
    if not attempt.is_relative_to((Path(root)/'runs').resolve()) or not turn.is_relative_to(attempt):return None
    try:
        report=json.loads((turn/'pipeline_report.json').read_text(encoding='utf-8-sig'))
        capture=report.get('report',{}).get('stages',{}).get('capture',{})
        details=capture.get('capture_backend_details') or {}
        backend=details.get('backend') or capture.get('capture_transport')
        if not backend:return None
        label=('雷电高速截图' if backend.startswith('ldplayer-opengl') else
            'MuMu高速截图' if backend=='mumu-ipc' else 'ADB直传截图' if backend=='adb-raw' else 'ADB兼容截图')
        fallback=backend.startswith('adb-') and (bool(details.get('fallback_reasons')) or details.get('native_available') is False)
        timings=capture.get('capture_timings') or []
        total_cap_s=0.0;total_frames=0;valid_tabs=0
        if isinstance(timings,list):
            for entry in timings:
                if not isinstance(entry,dict):continue
                cs=entry.get('capture_seconds')
                fr=entry.get('frames')
                if isinstance(cs,(int,float)) and cs>=0:
                    valid_tabs+=1
                    if isinstance(fr,int) and fr>0:
                        total_cap_s+=float(cs)
                        total_frames+=fr
                    elif fr is None:
                        total_cap_s+=float(cs)
                        total_frames+=1
        mean_frame_ms=round((total_cap_s/total_frames)*1000.0,1) if total_frames>0 else None
        mean_tab_ms=round((total_cap_s/valid_tabs)*1000.0,1) if valid_tabs>0 and total_frames>0 else None
        is_slow=bool(fallback or (mean_frame_ms is not None and mean_frame_ms>=250.0))
        message=f'最近训练截图：{label}'
        if mean_frame_ms is not None:
            message+=f' · 约{mean_frame_ms:.0f}毫秒/张'
        if fallback:
            message+=' · 原生高速通道未启用'
        elif is_slow:
            message+=' · 截图偏慢'
        return {'backend':backend,'label':label,'fallback':fallback,'is_slow':is_slow,
            'native_available':details.get('native_available'),
            'mean_frame_ms':mean_frame_ms,'mean_tab_ms':mean_tab_ms,
            'turn_index':last.get('turn_index'),'basis':'last_completed_training_capture',
            'dimensions':details.get('dimensions'),
            'message':message}
    except (OSError,ValueError,AttributeError,TypeError):
        return None


def runtime_race_error(snapshot, root):
    """Recover the concrete exception omitted by older summary writers."""
    record=snapshot.get('record') or {}
    if record.get('error') or record.get('stop_reason')!='race_executor_error':return None
    attempt=((snapshot.get('cut') or {}).get('current_attempt_root')
        or (snapshot.get('run_root') if snapshot.get('mode')=='career' else None))
    if not attempt:return None
    attempt=Path(attempt).resolve()
    if not attempt.is_relative_to((Path(root)/'runs').resolve()):return None
    try:
        saved=json.loads((attempt/'session/larc_race_checkpoint.json').read_text(encoding='utf-8-sig'))
        if (saved.get('run_session_id')!=attempt.name or saved.get('device')!=snapshot.get('endpoint')
                or saved.get('stop_reason')!='race_executor_error'):return None
        last=(saved.get('steps') or [{}])[-1].get('result') or {}
        error=last.get('error')
        return error[:1000] if isinstance(error,str) and error else None
    except (OSError,ValueError,AttributeError,TypeError):
        return None
