"""Offline per-device career extension envelope. No device or network probing.

Based on the UAF package format, with a distinct magic, contract, request
schema and issuer. Only an explicit enrollment creates a local DPAPI key.
"""
from __future__ import annotations

import base64
import ctypes
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import time

CONTRACT = "maauma.career.extension.v1"
PACKAGE_SUFFIX = ".maacareer"
MAX_ZIP_BYTES = 16 * 1024 * 1024
MAX_PACKAGE_BYTES = MAX_ZIP_BYTES + 16384
DEVICE_SCHEMA = "maauma.career.device.v1"
DEVICE_KEY_FILE = "device-key.dpapi"
RSA_BITS = 3072
MAGIC = b"MaaUma.Career.v1\x00"
SIGNATURE_SIZE = 64
CLAIMS = {"extension_id", "version", "contract", "device_id", "issued_at", "expires_at", "sha256"}
HEADER = CLAIMS | {"wrapped_key", "nonce", "ciphertext_sha256"}
HEX_ID = re.compile(r"[0-9a-f]{64}")
VERSION = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+-]{0,63}")


def _require_crypto():
    try:
        from Crypto.PublicKey import RSA
        from Crypto.Signature import eddsa
    except ImportError as exc:
        raise ValueError("内测扩展需要 PyCryptodome，请检查安装。") from exc
    return RSA, eddsa


def _dpapi(data: bytes, *, protect: bool) -> bytes:
    """Use the current Windows user only. Never display prompts or write plaintext."""
    if os.name != "nt":
        raise ValueError("此功能需要 Windows 当前用户的密钥保护。")

    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("data", ctypes.c_void_p)]

    pblob = ctypes.POINTER(Blob)
    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    call = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    call.argtypes = [pblob, ctypes.c_void_p, pblob, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32, pblob]
    call.restype = ctypes.c_int
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p
    buf = ctypes.create_string_buffer(data)
    src, dst = Blob(len(data), ctypes.addressof(buf)), Blob()
    # CRYPTPROTECT_UI_FORBIDDEN. Never use CRYPTPROTECT_LOCAL_MACHINE.
    if not call(ctypes.byref(src), None, None, None, None, 1, ctypes.byref(dst)):
        raise ValueError("无法访问本机密钥，请确认使用原 Windows 用户。")
    try:
        return ctypes.string_at(dst.data, dst.size)
    finally:
        kernel32.LocalFree(dst.data)


def store_private_key(path: Path, der: bytes) -> None:
    """Windows rename publishes a complete protected key without replacing an existing one."""
    blob = _dpapi(der, protect=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(blob)
    try:
        os.rename(tmp.name, path)
    finally:
        Path(tmp.name).unlink(missing_ok=True)


def read_private_key(path: Path) -> bytes:
    try:
        return _dpapi(path.read_bytes(), protect=False)
    except OSError as exc:
        raise ValueError("无法读取本机密钥。") from exc


def _device_key(path: Path):
    RSA, _ = _require_crypto()
    if not path.is_file():
        raise ValueError("请先登记本机，再向管理者申请内测扩展。")
    der = read_private_key(path)
    try:
        key = RSA.import_key(der)
        if key.has_private() and key.size_in_bits() == RSA_BITS:
            return key
    except (IndexError, TypeError, ValueError):
        pass
    raise ValueError("本机登记密钥无效，请重新核实。")


def _public_request(key) -> dict:
    der = key.public_key().export_key(format="DER")
    return {"schema": DEVICE_SCHEMA, "device_id": hashlib.sha256(der).hexdigest(),
            "public_key": base64.b64encode(der).decode("ascii")}


def enroll(device_dir: Path) -> dict:
    """Called only on explicit request. Export the public key, never an OS identifier."""
    path = Path(device_dir) / DEVICE_KEY_FILE
    if not path.exists():
        RSA, _ = _require_crypto()
        try:
            store_private_key(path, RSA.generate(RSA_BITS).export_key(format="DER", pkcs=8))
        except FileExistsError:
            pass  # A concurrent enrollment completed first. Use the same identity.
        except OSError as exc:
            raise ValueError("无法保存登记密钥，请检查目录权限。") from exc
    return _public_request(_device_key(path))


def device_id(device_dir: Path) -> str | None:
    path = Path(device_dir) / DEVICE_KEY_FILE
    return _public_request(_device_key(path))["device_id"] if path.exists() else None


def _verify(data: bytes, public_key: bytes):
    _, eddsa = _require_crypto()
    if not isinstance(public_key, bytes) or len(public_key) != 32:
        raise ValueError("当前版本尚未配置内测扩展签发公钥。")
    if not isinstance(data, bytes) or len(data) > MAX_PACKAGE_BYTES or not data.startswith(MAGIC):
        raise ValueError("请选择官方签发的 .maacareer 文件。")
    start = len(MAGIC) + 4
    size = int.from_bytes(data[len(MAGIC):start], "big")
    end = start + size
    payload = memoryview(data)[end + SIGNATURE_SIZE:]
    if not 0 < size <= 8192 or not 16 < len(payload) <= MAX_ZIP_BYTES + 16:
        raise ValueError("内测扩展包格式不完整。")
    try:
        key = eddsa.import_public_key(public_key)
        eddsa.new(key, "rfc8032").verify(data[:end], data[end:end + SIGNATURE_SIZE])
    except (TypeError, ValueError) as exc:
        raise ValueError("内测扩展签名无效。") from exc
    try:
        header = json.loads(data[start:end])
        if not isinstance(header, dict) or set(header) != HEADER:
            raise ValueError()
        for field in HEADER - {"issued_at", "expires_at"}:
            if not isinstance(header[field], str):
                raise ValueError()
        if not VERSION.fullmatch(header["version"]) or not HEX_ID.fullmatch(header["device_id"]):
            raise ValueError()
        if not HEX_ID.fullmatch(header["sha256"]) or hashlib.sha256(payload).hexdigest() != header["ciphertext_sha256"]:
            raise ValueError()
        issued, expires = header["issued_at"], header["expires_at"]
        if type(issued) is not int or type(expires) is not int or not 0 < issued < expires:
            raise ValueError()
    except (TypeError, ValueError) as exc:
        raise ValueError("内测扩展包数据损坏。") from exc
    if header["extension_id"] != "advanced" or header["contract"] != CONTRACT:
        raise ValueError("此内测扩展与当前育成接口不兼容。")
    now = int(time.time())
    if now < issued:
        raise ValueError("内测扩展尚未生效，请检查系统时间。")
    if now >= expires:
        raise ValueError("内测扩展已到期，请向管理者申请新包。")
    return header, payload


def open_package(data: bytes, *, device_dir: Path, issuer_public_key: bytes) -> tuple[dict, bytes]:
    """Verify on import and every subsequent load, then return the authenticated ZIP in memory."""
    header, payload = _verify(data, issuer_public_key)
    key = _device_key(Path(device_dir) / DEVICE_KEY_FILE)
    if _public_request(key)["device_id"] != header["device_id"]:
        raise ValueError("内测扩展未签发给本机，请使用本机登记请求。")
    try:
        from Crypto.Cipher import AES, PKCS1_OAEP
        from Crypto.Hash import SHA256

        wrapped = base64.b64decode(header["wrapped_key"], validate=True)
        nonce = base64.b64decode(header["nonce"], validate=True)
        content_key = PKCS1_OAEP.new(key, hashAlgo=SHA256).decrypt(wrapped)
        if len(content_key) != 32 or len(nonce) != 12:
            raise ValueError()
        cipher = AES.new(content_key, AES.MODE_GCM, nonce=nonce)
        archive = cipher.decrypt_and_verify(payload[:-16], bytes(payload[-16:]))
    except (TypeError, ValueError, ImportError) as exc:
        raise ValueError("内测扩展无法在本机解包。") from exc
    if hashlib.sha256(archive).hexdigest() != header["sha256"]:
        raise ValueError("扩展内容校验失败。")
    return {k: header[k] for k in CLAIMS}, archive
