"""Offline, optional career modules. The public task paths do not need a key."""
from __future__ import annotations

import hashlib
from importlib.abc import Loader, MetaPathFinder
from importlib.util import spec_from_loader
from io import BytesIO
import os
from pathlib import Path, PurePosixPath
import stat
import sys
from tempfile import NamedTemporaryFile
from threading import RLock
import time
from zipfile import BadZipFile, ZipFile, ZIP_DEFLATED, ZIP_STORED

from . import career_extension_crypto as crypto
from .career_extension_files import extension_files


# Only the reviewed release build may embed the issuer's raw Ed25519 public key.
ISSUER_PUBLIC_KEY = b""
BACKEND = Path(__file__).resolve().parents[1]
_FILENAME = "advanced" + crypto.PACKAGE_SUFFIX
_lock = RLock()
_mounted = None


def _directory() -> Path:
    target = BACKEND.parent.parent / "config" / "career_extension"
    if target.resolve() != target or any((target / name).is_symlink()
                                        for name in (_FILENAME, crypto.DEVICE_KEY_FILE)):
        raise ValueError("扩展目录或文件不能使用链接。")
    return target


def _catalog() -> dict[str, tuple[str, bool]]:
    """Use only local compile-time paths. The ZIP cannot introduce another module."""
    names = set()
    paths = {}
    for filename in extension_files():
        path = PurePosixPath(filename)
        parts = path.with_suffix("").parts
        package = path.name == "__init__.py"
        dotted = ".".join(parts[:-1] if package else parts)
        if (path.suffix != ".py" or str(path) != filename
                or not (filename.startswith("scripts/") or filename.startswith("core/auto_trainer/"))
                or any(not part.isidentifier() for part in parts)
                or dotted in ("scripts", "core.auto_trainer") or dotted.casefold() in names):
            raise ValueError("扩展模块清单无效。")
        names.add(dotted.casefold())
        paths[filename] = (dotted, package)
    if not paths:
        raise ValueError("当前版本未配置可加载的扩展模块。")
    return paths


def _compile_archive(data: bytes, catalog):
    """Validate the complete archive before making any module importable."""
    modules = {}
    try:
        with ZipFile(BytesIO(data)) as z:
            members = z.infolist()
            if len(members) != len(catalog) or set(z.namelist()) != set(catalog):
                raise ValueError("扩展缺少必要模块或含清单之外的文件，请使用配套扩展。")
            if sum(entry.file_size for entry in members) > crypto.MAX_ZIP_BYTES:
                raise ValueError("扩展解包后超过大小限制。")
            for entry in members:
                if (entry.orig_filename != entry.filename or entry.flag_bits & 1
                        or entry.compress_type not in (ZIP_STORED, ZIP_DEFLATED)
                        or stat.S_IFMT(entry.external_attr >> 16) not in (0, stat.S_IFREG)):
                    raise ValueError("扩展仅允许清单内的普通 Python 文件。")
                name, package = catalog[entry.filename]
                code = compile(z.read(entry), str(BACKEND / entry.filename), "exec", dont_inherit=True)
                modules[name] = (code, package)
    except (BadZipFile, SyntaxError, EOFError, NotImplementedError) as exc:
        raise ValueError("扩展包损坏或模块无法读取。") from exc
    return modules


class _VerifiedModules(MetaPathFinder, Loader):
    """Exact imports, with logical source locations for existing relative asset lookup."""

    def __init__(self, stamp, claims, modules):
        self.stamp = stamp
        self.claims = claims
        self.modules = modules

    def find_spec(self, fullname, path=None, target=None):
        if fullname not in self.modules:
            return None
        code, package = self.modules[fullname]
        spec = spec_from_loader(fullname, self, origin=code.co_filename, is_package=package)
        spec.has_location = True
        return spec

    def get_code(self, fullname):
        if self is not _mounted or fullname not in self.modules:
            raise ImportError("扩展未加载。")
        return self.modules[fullname][0]

    def exec_module(self, module):
        exec(self.get_code(module.__name__), module.__dict__)


def _require_issuer():
    if not isinstance(ISSUER_PUBLIC_KEY, bytes) or len(ISSUER_PUBLIC_KEY) != 32:
        raise ValueError("当前版本不支持此操作。请使用常规育成或历战种马。")


def _read(path):
    try:
        with path.open("rb") as stream:
            raw = stream.read(crypto.MAX_PACKAGE_BYTES + 1)
    except OSError as error:
        raise ValueError("无法读取扩展包。") from error
    if not raw or len(raw) > crypto.MAX_PACKAGE_BYTES:
        raise ValueError("扩展包为空或超过大小限制。")
    return raw


def _check(data, folder):
    catalog = _catalog()
    if any((BACKEND / filename).exists() for filename in catalog):
        raise ValueError("检测到同名扩展源码，请恢复干净的公版后再导入。")
    device = folder / crypto.DEVICE_KEY_FILE
    stamp = (BACKEND, ISSUER_PUBLIC_KEY, crypto.CONTRACT, tuple(catalog), hashlib.sha256(data).digest(),
             device.stat().st_mtime_ns if device.is_file() else None)
    if (_mounted and _mounted.stamp == stamp
            and _mounted.claims["issued_at"] <= time.time() < _mounted.claims["expires_at"]):
        return _mounted
    claims, archive = crypto.open_package(data, device_dir=folder, issuer_public_key=ISSUER_PUBLIC_KEY)
    return _VerifiedModules(stamp, claims, _compile_archive(archive, catalog))


def _unmount():
    global _mounted
    if _mounted in sys.meta_path:
        sys.meta_path.remove(_mounted)
    _mounted = None


def status() -> dict:
    """No network, ADB, identity generation or enrollment when inspecting the public app."""
    global _mounted
    with _lock:
        result = dict(available=False, configured=False, installed=False, device_registered=False,
                      version="", expires_at=None, reason="", restart_required=False)
        try:
            _require_issuer()
            result["configured"] = True
            folder = _directory()
            path = folder / _FILENAME
            result["device_registered"] = (folder / crypto.DEVICE_KEY_FILE).is_file()
            if not path.is_file():
                raise ValueError("未安装育成扩展，普通育成可用。")
            result["installed"] = True
            verified = _check(_read(path), folder)
            result.update(version=verified.claims["version"], expires_at=verified.claims["expires_at"])
            if verified is not _mounted:
                if any(name in sys.modules for name in verified.modules):
                    result["restart_required"] = True
                    raise ValueError("扩展已更换，请重开面板后启用。")
                _unmount()
                sys.meta_path.insert(0, verified)
                _mounted = verified
            result["available"] = True
        except (ValueError, OSError, ImportError) as exc:
            _unmount()
            result["reason"] = str(exc) if isinstance(exc, ValueError) else "无法读取本地扩展，普通育成可用。"
        return result


def advanced_mounted() -> bool:
    """Cached display status only. New tasks must revalidate via advanced_available()."""
    with _lock:
        return (_mounted is not None and _mounted in sys.meta_path
                and _mounted.claims["issued_at"] <= time.time() < _mounted.claims["expires_at"])


def advanced_available() -> bool:
    """Call before importing extension modules and before every new advanced task."""
    return status()["available"]


def device_request() -> dict:
    """Explicit registration creates a key, exporting only its public part."""
    with _lock:
        _require_issuer()
        return crypto.enroll(_directory())


def install_extension(source: Path) -> dict:
    """Validate before replacing only the dedicated encrypted package."""
    source = Path(source)
    if source.suffix.lower() != crypto.PACKAGE_SUFFIX:
        raise ValueError("请选择官方签发的 .maacareer 扩展包。")
    with _lock:
        _require_issuer()
        folder = _directory()
        data = _read(source)
        _check(data, folder)
        # A valid device-bound package requires an already enrolled local directory.
        tmp = NamedTemporaryFile(dir=folder, delete=False, suffix=".part")
        try:
            with tmp:
                tmp.write(data)
                tmp.flush()
                os.fsync(tmp.fileno())
            os.replace(tmp.name, folder / _FILENAME)
        finally:
            Path(tmp.name).unlink(missing_ok=True)
        return status()
