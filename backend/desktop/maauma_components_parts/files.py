"""Component file operations, process cleanup, and update diagnostics."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
import hashlib
import os
from pathlib import Path
import stat
import time
import uuid
from desktop import product_updates as updates


_logger = logging.getLogger(__package__.rsplit(".", 1)[0] + ".maauma_components")

MANIFEST='maauma-component-manifest.json'
STATE='config/maauma-modules.json'
TRANSACTION='updates/maauma-suite-state.json'
LAST_RESULT='updates/last-result.json'
MAX_ARCHIVE=updates.MAX_ARCHIVE
MUTABLE={'local_backend.json','pacer/portable_config.json'}
PUBLIC_DOWNLOAD_HOST='maauma-downloads-1508966578.cos.ap-guangzhou.myqcloud.com'

# Original downloads and immutable prefixes produced by the updater itself.
_STAGED_ARCHIVE_MANIFESTS={
    'base.zip':'public-package-manifest.json',
    'pacer.zip':'maauma-component-manifest.json',
    'base-patch.zip':'maauma-file-patch.json',
    'pacer-patch.zip':'maauma-file-patch.json',
    'pacer-base.zip':'maauma-component-manifest.json',
    'pacer-patch-prefix.zip':'maauma-file-patch.json',
}


def _error(code):raise updates.UpdateError(code)


def _utc_now():return datetime.now(timezone.utc).isoformat()


def _stage_logger(stage):
    log_path=Path(stage)/'update.log'
    def log(message):
        try:
            log_path.parent.mkdir(parents=True,exist_ok=True)
            with log_path.open('a',encoding='utf-8') as stream:
                stream.write(f'[{_utc_now()}] {message}\n')
        except OSError as diagnostic_error:
            _logger.debug("Could not append to the update log (%s)", type(diagnostic_error).__name__)
    return log


def _write_last_result(root,payload):
    try:updates.write_json(updates.contained(root,LAST_RESULT),payload)
    except (OSError,updates.UpdateError,ValueError) as diagnostic_error:
        _logger.debug("Could not save the last update result (%s)", type(diagnostic_error).__name__)


def _is_transient_lock_error(exc):
    return isinstance(exc,PermissionError) or getattr(exc,'winerror',None) in {5,32}


def _clear_readonly(path):
    try:
        p=Path(path)
        if p.exists():
            os.chmod(p,stat.S_IWRITE|stat.S_IREAD)
    except OSError as diagnostic_error:
        _logger.debug("Could not clear the read-only attribute before replacement (%s)", type(diagnostic_error).__name__)


def _try_in_place_verified_overwrite(src,dst_path,*,log=None):
    if not (dst_path.is_file() and not dst_path.is_symlink()):
        return False
    try:
        payload=Path(src).read_bytes()
        src_sha=hashlib.sha256(payload).hexdigest()
        _clear_readonly(dst_path)
        with dst_path.open('r+b') as stream:
            stream.write(payload)
            stream.truncate()
            stream.flush()
            os.fsync(stream.fileno())
        if _digest(dst_path)==src_sha:
            try:Path(src).unlink(missing_ok=True)
            except OSError as diagnostic_error:
                _logger.debug("Verified overwrite completed but source cleanup failed (%s)", type(diagnostic_error).__name__)
            if log:log(f'replace in-place verified overwrite succeeded for {dst_path}')
            return True
    except OSError as diagnostic_error:
        _logger.debug("In-place overwrite could not be verified (%s)", type(diagnostic_error).__name__)
    return False


def _replace_with_retry(src,dst,*,attempts=8,log=None):
    delays=(0.1,0.25,0.5,1.0,1.5,2.0,2.0)
    dst_path=Path(dst)
    for index in range(max(1,attempts)):
        _clear_readonly(src)
        _clear_readonly(dst_path)
        try:
            os.replace(src,dst)
            return
        except OSError as exc:
            if not _is_transient_lock_error(exc):raise
            if getattr(exc,'winerror',None)==5 and index>=1 and _try_in_place_verified_overwrite(src,dst_path,log=log):
                return
            if index<attempts-1:
                delay=delays[min(index,len(delays)-1)]
                if log:log(f'retryable replace error on {dst} (attempt {index+1}/{attempts}): {exc}; sleeping {delay}s')
                time.sleep(delay)
                continue
            if dst_path.exists():
                aside=dst_path.with_name(f'.{dst_path.name}.{uuid.uuid4().hex[:8]}.old')
                moved_aside=False
                try:
                    os.replace(dst,aside)
                    moved_aside=True
                    os.replace(src,dst)
                    try:aside.unlink(missing_ok=True)
                    except OSError as diagnostic_error:
                        _logger.debug("Could not remove the previous file after replacement (%s)", type(diagnostic_error).__name__)
                    if log:log(f'replace rename-aside succeeded for {dst}')
                    return
                except OSError:
                    if moved_aside and aside.exists() and not dst_path.exists():
                        try:os.replace(aside,dst)
                        except OSError as diagnostic_error:
                            _logger.debug("Could not restore the original name before retrying replacement (%s)", type(diagnostic_error).__name__)
                if _try_in_place_verified_overwrite(src,dst_path,log=log):
                    return
            raise


def _terminate_installation_pacer_processes(root,log=None):
    """Best-effort termination of lingering pacer/runtime processes inside *root*."""
    if os.name!='nt':return []
    try:
        import ctypes
        from ctypes import wintypes as w
        class Entry(ctypes.Structure):
            _fields_=[('size',w.DWORD),('usage',w.DWORD),('pid',w.DWORD),('heap',ctypes.c_size_t),
                      ('module',w.DWORD),('threads',w.DWORD),('parent',w.DWORD),('priority',w.LONG),
                      ('flags',w.DWORD),('name',w.WCHAR*260)]
        k=ctypes.WinDLL('kernel32',use_last_error=True)
        k.CreateToolhelp32Snapshot.argtypes=[w.DWORD,w.DWORD];k.CreateToolhelp32Snapshot.restype=w.HANDLE
        k.Process32FirstW.argtypes=[w.HANDLE,ctypes.POINTER(Entry)]
        k.Process32NextW.argtypes=[w.HANDLE,ctypes.POINTER(Entry)]
        k.OpenProcess.argtypes=[w.DWORD,w.BOOL,w.DWORD];k.OpenProcess.restype=w.HANDLE
        k.CloseHandle.argtypes=[w.HANDLE]
        k.QueryFullProcessImageNameW.argtypes=[w.HANDLE,w.DWORD,w.LPWSTR,ctypes.POINTER(w.DWORD)]
        k.TerminateProcess.argtypes=[w.HANDLE,w.UINT];k.TerminateProcess.restype=w.BOOL
        k.WaitForSingleObject.argtypes=[w.HANDLE,w.DWORD];k.WaitForSingleObject.restype=w.DWORD
        resolved_root=Path(root).resolve()
        pacer_dir=resolved_root/'pacer'
        runtime_dir=resolved_root/'runtime'
        self_pids={os.getpid(),os.getppid()}
        snapshot=k.CreateToolhelp32Snapshot(2,0)
        if snapshot==ctypes.c_void_p(-1).value:return []
        targets=[];entry=Entry();entry.size=ctypes.sizeof(entry)
        try:
            ok=k.Process32FirstW(snapshot,ctypes.byref(entry))
            while ok:
                pid=int(entry.pid)
                if pid>0 and pid not in self_pids:
                    proc=k.OpenProcess(0x1000,False,pid)
                    if proc:
                        try:
                            buf=ctypes.create_unicode_buffer(32768);size=w.DWORD(len(buf))
                            if k.QueryFullProcessImageNameW(proc,0,buf,ctypes.byref(size)):
                                try:
                                    exe=Path(buf.value).resolve()
                                    if (exe.is_relative_to(pacer_dir) or exe.is_relative_to(runtime_dir)
                                            or (exe.parent==resolved_root and (exe.name.lower()=='mfaavalonia.exe' or exe.name.lower().startswith('maauma')))):
                                        targets.append((pid,exe))
                                except (OSError,RuntimeError) as diagnostic_error:
                                    _logger.debug("Could not resolve a process image while checking installation ownership (%s)", type(diagnostic_error).__name__)
                        finally:
                            k.CloseHandle(proc)
                ok=k.Process32NextW(snapshot,ctypes.byref(entry))
        finally:
            k.CloseHandle(snapshot)
        terminated=[];handles=[]
        deadline=time.monotonic()+5.0
        for pid,exe in targets:
            proc=k.OpenProcess(0x0001|0x00100000|0x1000,False,pid)
            if not proc:
                if log:log(f'failed opening stale installation process pid={pid} exe={exe} err={ctypes.get_last_error()}')
                continue
            if log:log(f'terminating lingering installation process pid={pid} exe={exe}')
            k.TerminateProcess(proc,1)
            handles.append((pid,proc))
        try:
            for pid,proc in handles:
                rem_ms=max(0,int((deadline-time.monotonic())*1000))
                wait_rc=k.WaitForSingleObject(proc,rem_ms)
                terminated.append(pid)
                if log:log(f'terminated pid={pid} wait_rc={wait_rc}')
        finally:
            for _,proc in handles:
                k.CloseHandle(proc)
        return terminated
    except Exception as exc:
        if log:log(f'process cleanup warning: {type(exc).__name__}: {exc}')
        return []


def _digest(path,*,progress=None,verification_step='archive_integrity'):
    with Path(path).open('rb') as stream:
        if progress is None:return hashlib.file_digest(stream,'sha256').hexdigest()
        total=Path(path).stat().st_size;processed=0;digest=hashlib.sha256()
        progress.verification(verification_step,0,total)
        while block:=stream.read(1024**2):
            digest.update(block);processed+=len(block)
            progress.verification(verification_step,processed,total)
        return digest.hexdigest()
