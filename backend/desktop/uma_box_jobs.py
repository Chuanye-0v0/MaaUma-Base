"""Local, cancellable owned-Uma library scan and toolbox box sync."""
from __future__ import annotations

import argparse
from contextlib import ExitStack, contextmanager
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import uuid

ROOT = Path(__file__).resolve().parents[1]


def _ensure_tools_root() -> None:
    candidates = []
    env_tools = os.environ.get('MAAUMA_KNOWLEDGE_TOOLS_DIR')
    if env_tools:
        candidates.append(Path(env_tools))
    candidates.extend([ROOT.parent / 'knowledge-tools', ROOT / 'knowledge-tools'])
    tools_root = next((str(p) for p in candidates if p.is_dir()), str(ROOT.parent / 'knowledge-tools'))
    if tools_root not in sys.path:
        sys.path.insert(0, tools_root)


def _store_base(root=None) -> Path:
    if root is not None:
        return Path(root)
    local = os.environ.get('LOCALAPPDATA')
    if local:
        return Path(local) / 'UmaSuite' / 'uma-box'
    return ROOT / 'runs' / 'uma-box'


def _read(path):
    try:
        return json.loads(Path(path).read_text(encoding='utf8'))
    except (OSError, ValueError):
        return {}


def _write(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf8')
    try:
        for attempt in range(15):
            try:
                temp.replace(path)
                return
            except PermissionError:
                if attempt == 14:
                    raise
                time.sleep(0.015 + 0.005 * min(attempt, 7))
    finally:
        if temp.exists():
            try:
                temp.unlink()
            except OSError:
                pass


def _alive(pid):
    import psutil
    return type(pid) is int and pid > 0 and psutil.pid_exists(pid)


@contextmanager
def _device_lease(directory, endpoint):
    """Single-byte lock protocol shared with local device owners."""
    import msvcrt
    path = Path(directory) / (endpoint.replace(':', '_') + '.lock')
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open('a+b') as stream:
        if path.stat().st_size == 0:
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        try:
            msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError('device_busy') from None
        try:
            _write(path.with_suffix('.json'), {
                'owner': 'uma_box_scan',
                'endpoint': endpoint,
                'pid': os.getpid(),
                'started_at': time.time(),
            })
            yield
        finally:
            stream.seek(0)
            msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)


def sync_scanned_umas_to_toolbox(umas, *, toolbox_storage_root=None, account_id=None) -> dict:
    """Sync scanned owned Umas to the toolbox via uma.box.bulk_sync."""
    if not isinstance(umas, list):
        return {
            'ok': False,
            'error': 'invalid_uma_box_payload',
            'message': 'umas 应为数组。',
            'synced': 0,
            'skipped': 0,
        }
    _ensure_tools_root()
    from hub import api as hub_api

    normalized_umas = []
    for item in umas:
        if isinstance(item, dict):
            entry = {**item, 'source': item.get('source') or 'scan'}
            if entry.get('awakening') is None and entry.get('awakening_level') is not None:
                entry['awakening'] = entry['awakening_level']
            normalized_umas.append(entry)
        else:
            normalized_umas.append(item)
    payload = {'action': 'uma.box.bulk_sync', 'umas': normalized_umas}
    if account_id is not None:
        payload['account_id'] = account_id
    res = hub_api.dispatch(payload, storage_root=toolbox_storage_root)
    result_body = res.get('result') if isinstance(res.get('result'), dict) else {}
    if not res.get('ok') or result_body.get('ok') is False:
        return {
            'ok': False,
            'error': result_body.get('error') or 'uma_box_sync_failed',
            'message': res.get('error') or result_body.get('message') or '写入优俊少女盒失败。',
            'synced': 0,
            'skipped': len(umas),
        }
    return {
        'ok': True,
        'synced': result_body.get('synced', len(umas)),
        'skipped': result_body.get('skipped', 0),
        'total': result_body.get('total', len(umas)),
        'result': result_body,
    }


def scan_status(root=None) -> dict:
    base = _store_base(root)
    current = _read(base / 'uma-box-scan-status.json')
    if not current:
        return {
            'available': True,
            'state': 'idle',
            'running': False,
            'scan_id': None,
            'scanned': 0,
            'synced': 0,
            'complete': False,
            'scope': 'uma_library_read_only',
            'message': '请先连接模拟器，然后开始只读扫描已拥有优俊少女。',
        }
    if current.get('running') and (not _alive(current.get('pid'))):
        current.update(state='error', running=False, complete=False, message='优俊少女扫描进程已退出，已读取记录保留。')
    return {key: value for key, value in current.items() if key not in {'pid', 'adb_path', 'store_root'}}


def start_scan(request, root=None) -> dict:
    endpoint = request.get('endpoint', '')
    adb = Path(request.get('adb_path', ''))
    match = re.fullmatch(r'127\.0\.0\.1:(\d{1,5})', str(endpoint))
    if not match or not 1 <= int(match[1]) <= 65535:
        raise ValueError('请在面板中选择本机模拟器连接。')
    if not adb.is_file() or adb.name.lower() != 'adb.exe':
        raise ValueError('请先设置模拟器的 adb.exe。')
    limit = request.get('limit')
    if limit is not None and (type(limit) is not int or not 1 <= limit <= 2000):
        raise ValueError('扫描数量应为1～2000，留空扫描全部已拥有优俊少女。')
    owner_pid = request.get('owner_pid')
    if owner_pid is not None and (type(owner_pid) is not int or owner_pid <= 0 or (not _alive(owner_pid))):
        raise ValueError('发起扫描的面板已退出，请重新打开后再试。')

    base = _store_base(root)
    base.mkdir(parents=True, exist_ok=True)
    guard = base / 'uma-box-scan-start.lock'
    try:
        fd = os.open(guard, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 384)
    except FileExistsError:
        raise ValueError('另一个面板正在启动优俊少女扫描，请稍后刷新。') from None
    try:
        os.close(fd)
        if scan_status(base)['running']:
            raise ValueError('优俊少女列表正在扫描，请先停止当前扫描。')
        scan_id = uuid.uuid4().hex
        job = base / 'uma-box-scans' / scan_id
        job.mkdir(parents=True)
        config = {
            'scan_id': scan_id,
            'endpoint': endpoint,
            'adb_path': str(adb.resolve()),
            'limit': limit,
        }
        if owner_pid is not None:
            config['owner_pid'] = owner_pid
        if request.get('toolbox_storage_root'):
            config['toolbox_storage_root'] = str(request['toolbox_storage_root'])
        if request.get('account_id') is not None:
            config['account_id'] = request['account_id']
        _write(job / 'request.json', config)
        state = {
            'available': True,
            'state': 'starting',
            'running': True,
            'scan_id': scan_id,
            'endpoint': endpoint,
            'scanned': 0,
            'synced': 0,
            'complete': False,
            'scope': 'uma_library_read_only',
            'message': '正在检查养成优俊少女一览·解锁…',
        }
        args = [sys.executable, '-B', '-X', 'utf8', '-m', 'desktop.uma_box_jobs', '--worker', scan_id, '--store-root', str(base)]
        with (job / 'worker.log').open('w', encoding='utf8') as log:
            process = subprocess.Popen(
                args,
                cwd=ROOT,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
                creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
            )
        _write(base / 'uma-box-scan-status.json', {**state, 'pid': process.pid})
        return state
    finally:
        guard.unlink()


def stop_scan(request, root=None) -> dict:
    base = _store_base(root)
    state = scan_status(base)
    if request.get('scan_id') != state.get('scan_id') or not state.get('scan_id'):
        raise ValueError('扫描任务已变化，请刷新后再停止。')
    if state['running']:
        (base / 'uma-box-scans' / state['scan_id'] / 'stop').write_text('stop', encoding='ascii')
        state['message'] = '正在停止；已读取的优俊少女会保留。'
    return state


def worker(scan_id, root):
    if not re.fullmatch(r'[a-f0-9]{32}', scan_id):
        raise ValueError('scan_id_invalid')
    base = _store_base(root)
    job = base / 'uma-box-scans' / scan_id
    config = _read(job / 'request.json')
    state = {
        'available': True,
        'state': 'running',
        'running': True,
        'scan_id': scan_id,
        'pid': os.getpid(),
        'endpoint': config.get('endpoint'),
        'scanned': 0,
        'matched': 0,
        'unmatched': 0,
        'synced': 0,
        'complete': False,
        'scope': 'uma_library_read_only',
        'message': '正在只读扫描已拥有优俊少女…',
    }
    for _ in range(100):
        if _read(base / 'uma-box-scan-status.json').get('scan_id') == scan_id:
            break
        time.sleep(0.02)

    def progress(value):
        if isinstance(value, dict):
            if 'scanned' in value:
                state['scanned'] = value['scanned']
            if 'matched' in value:
                state['matched'] = value['matched']
            if 'unmatched' in value:
                state['unmatched'] = value['unmatched']
            state['message'] = f"已只读扫描 {state['scanned']} 位优俊少女…"
            try:
                _write(base / 'uma-box-scan-status.json', state)
            except OSError:
                pass

    def stop():
        return (job / 'stop').exists() or (config.get('owner_pid') is not None and (not _alive(config['owner_pid'])))

    driver = None
    umas = []
    try:
        os.environ.update(
            UMA_PUBLIC_ENDPOINT=config['endpoint'],
            UMA_ADB_PORT=config['endpoint'].rsplit(':', 1)[1],
            UMA_ADB_PATH=config['adb_path'],
        )
        with ExitStack() as stack:
            local = os.environ.get('LOCALAPPDATA')
            if not local:
                raise RuntimeError('无法确定本机设备占用目录。')
            stack.enter_context(_device_lease(Path(local) / 'UmaSuite/device-locks', config['endpoint']))
            stack.enter_context(_device_lease(ROOT / 'runs/device-occupancy', config['endpoint']))
            stack.enter_context(_device_lease(base / 'device-occupancy', config['endpoint']))
            from core.uma_library.scanner import UmaDevice, scan_uma_box

            driver = UmaDevice(config['endpoint'], config['adb_path'], job / 'frames')
            if not stop():
                driver.connect()
            result = scan_uma_box(driver, limit=config.get('limit'), stop=stop, emit=progress)

        umas = list(result.get('umas') or [])
        _write(job / 'scanned_umas.json', {'umas': umas})
        sync_res = sync_scanned_umas_to_toolbox(
            umas,
            toolbox_storage_root=config.get('toolbox_storage_root'),
            account_id=config.get('account_id'),
        )
        matched_count = sum(1 for item in umas if isinstance(item, dict) and item.get('uma_id'))
        unmatched_count = len(umas) - matched_count
        reason = result.get('reason')
        finished = result.get('ok') is True and reason in {'scan_limit', 'scan_complete', 'max_scrolls'}
        if not sync_res.get('ok'):
            state.update(
                state='error',
                running=False,
                complete=False,
                scanned=len(umas),
                matched=matched_count,
                unmatched=unmatched_count,
                synced=sync_res.get('synced', 0),
                reason=sync_res.get('error') or 'uma_box_sync_failed',
                message=sync_res.get('message') or '同步到本地优俊少女盒失败。',
            )
        else:
            state.update(
                state='stopped' if stop() else 'completed' if finished else 'error',
                running=False,
                complete=result.get('complete') is True,
                scanned=len(umas),
                matched=matched_count,
                unmatched=unmatched_count,
                synced=sync_res.get('synced', 0),
                skipped=sync_res.get('skipped', 0),
                reason=reason,
                message=f"已扫描 {len(umas)} 位优俊少女，同步 {sync_res.get('synced', 0)} 位到本地盒。",
            )
    except Exception as error:
        state.update(
            state='error',
            running=False,
            complete=False,
            scanned=len(umas),
            message='同设备正在执行其他任务，请先停止该任务。' if str(error) == 'device_busy' else '优俊少女扫描暂停：' + str(error)[:180],
        )
        _write(job / 'error.json', {'type': type(error).__name__, 'message': str(error)[:500]})
    _write(base / 'uma-box-scan-status.json', state)
    _write(job / 'result.json', {**state, 'umas': umas})


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--worker', required=True)
    parser.add_argument('--store-root', type=Path, required=True)
    args = parser.parse_args()
    worker(args.worker, args.store_root)
