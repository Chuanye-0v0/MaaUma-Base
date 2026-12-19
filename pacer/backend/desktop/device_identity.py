"""Windows device identity bridge. Private keys never leave the DPAPI helper."""
import logging
import base64
import ctypes
from ctypes import wintypes
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import time
import uuid

_logger = logging.getLogger(__name__)

class DeviceIdentityError(RuntimeError):
    pass


def _safe_identity_diagnostic(value, *, returncode=None):
    diag = {}
    if isinstance(value, dict):
        stage = value.get('stage')
        if isinstance(stage, str) and re.fullmatch(r'[a-z][a-z0-9_]{0,47}', stage):
            diag['stage'] = stage
        error_type = value.get('error_type')
        if isinstance(error_type, str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{0,63}', error_type):
            diag['error_type'] = error_type
        for key in ('win32_error', 'hresult'):
            num = value.get(key)
            if type(num) is int and num != 0:
                diag[key] = num
    if type(returncode) is int and returncode != 0:
        diag['returncode'] = returncode
    return diag


def _identity_error(code, diag=None):
    error = DeviceIdentityError(code)
    if diag:
        error.identity_diagnostic = diag
    return error


_DOMAIN = 'MaaUma-Device-v1'
_ENTROPY = b'MaaUma/private-service/windows-user/v1'
_DESCRIPTION = 'MaaUma private service'
_PLACEHOLDERS = frozenset({
    'default string',
    'to be filled by o.e.m.',
    'none',
    'unknown',
    'n/a',
    '00000000',
    'ffffffff',
    'system serial number',
})


def _sha256_hex(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def _clean_token(raw):
    if not isinstance(raw, str):
        return None
    trimmed = raw.strip()
    if not trimmed or trimmed.lower() in _PLACEHOLDERS:
        return None
    if not trimmed.replace('0', '').replace('-', '').replace('{', '').replace('}', ''):
        return None
    return trimmed


def _try_guid_d(raw):
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if s.startswith('(') and s.endswith(')'):
        s = s[1:-1]
    try:
        return str(uuid.UUID(s))
    except (ValueError, AttributeError):
        return None


def _read_reg(view_flag, subkey, value_name):
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey, 0, winreg.KEY_READ | view_flag) as key:
            value, _ = winreg.QueryValueEx(key, value_name)
            return None if value is None else str(value)
    except OSError:
        return None


def _machine_digest():
    import winreg
    guid64 = _read_reg(winreg.KEY_WOW64_64KEY, r'SOFTWARE\Microsoft\Cryptography', 'MachineGuid')
    parsed64 = _try_guid_d(guid64)
    if parsed64:
        return _sha256_hex(_DOMAIN + '\n' + parsed64)
    guid32 = _read_reg(winreg.KEY_WOW64_32KEY, r'SOFTWARE\Microsoft\Cryptography', 'MachineGuid')
    parsed32 = _try_guid_d(guid32)
    if parsed32:
        return _sha256_hex(_DOMAIN + '\n' + parsed32)
    raw_guid = _clean_token(guid64) or _clean_token(guid32)
    if raw_guid and len(raw_guid) >= 6:
        return _sha256_hex(_DOMAIN + '\nmg-raw:' + raw_guid.lower())
    for prefix, subkey, value_name in (
        ('hwprofile:', r'SYSTEM\CurrentControlSet\Control\IDConfigDB\Hardware Profiles\0001', 'HwProfileGuid'),
        ('sqm:', r'SOFTWARE\Microsoft\SQMClient', 'MachineId'),
        ('hwconfig:', r'SYSTEM\HardwareConfig', 'LastConfig'),
    ):
        parsed = _try_guid_d(_read_reg(winreg.KEY_WOW64_64KEY, subkey, value_name))
        if parsed:
            return _sha256_hex(_DOMAIN + '\n' + prefix + parsed)
    composite = (
        ('sys_manufacturer', r'SYSTEM\CurrentControlSet\Control\SystemInformation', 'SystemManufacturer'),
        ('sys_product', r'SYSTEM\CurrentControlSet\Control\SystemInformation', 'SystemProductName'),
        ('bios_release', r'SYSTEM\CurrentControlSet\Control\SystemInformation', 'BIOSReleaseDate'),
        ('board_manufacturer', r'HARDWARE\DESCRIPTION\System\BIOS', 'BaseBoardManufacturer'),
        ('board_product', r'HARDWARE\DESCRIPTION\System\BIOS', 'BaseBoardProduct'),
        ('win_product_id', r'SOFTWARE\Microsoft\Windows NT\CurrentVersion', 'ProductId'),
        ('win_install_date', r'SOFTWARE\Microsoft\Windows NT\CurrentVersion', 'InstallDate'),
    )
    parts = []
    for name, subkey, value_name in composite:
        token = _clean_token(_read_reg(winreg.KEY_WOW64_64KEY, subkey, value_name))
        if token is not None:
            parts.append(f'{name}={token}')
    if len(parts) >= 2:
        return _sha256_hex(_DOMAIN + '\nhwreg:' + '|'.join(parts))
    raise _identity_error('device_identity_unavailable', {'stage': 'machine_digest'})


class _DataBlob(ctypes.Structure):
    _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_char))]


def _dpapi_crypt(data, *, protect):
    if not data:
        raise OSError(0, 'empty_dpapi_input')
    crypt32 = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel32 = ctypes.WinDLL('kernel32', use_last_error=True)
    crypt32.CryptProtectData.argtypes = [
        ctypes.POINTER(_DataBlob), wintypes.LPCWSTR, ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptProtectData.restype = wintypes.BOOL
    crypt32.CryptUnprotectData.argtypes = [
        ctypes.POINTER(_DataBlob), ctypes.c_void_p, ctypes.POINTER(_DataBlob),
        ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(_DataBlob),
    ]
    crypt32.CryptUnprotectData.restype = wintypes.BOOL
    kernel32.LocalFree.argtypes = [ctypes.c_void_p]
    kernel32.LocalFree.restype = ctypes.c_void_p

    in_buf = ctypes.create_string_buffer(data, len(data))
    ent_buf = ctypes.create_string_buffer(_ENTROPY, len(_ENTROPY))
    in_blob = _DataBlob(len(data), ctypes.cast(in_buf, ctypes.POINTER(ctypes.c_char)))
    ent_blob = _DataBlob(len(_ENTROPY), ctypes.cast(ent_buf, ctypes.POINTER(ctypes.c_char)))
    out_blob = _DataBlob()
    try:
        if protect:
            ok = crypt32.CryptProtectData(
                ctypes.byref(in_blob), _DESCRIPTION, ctypes.byref(ent_blob),
                None, None, 1, ctypes.byref(out_blob),
            )
        else:
            ok = crypt32.CryptUnprotectData(
                ctypes.byref(in_blob), None, ctypes.byref(ent_blob),
                None, None, 1, ctypes.byref(out_blob),
            )
        if not ok:
            raise OSError(ctypes.get_last_error(), 'dpapi_failed')
        return ctypes.string_at(out_blob.pbData, out_blob.cbData)
    finally:
        ctypes.memset(in_buf, 0, len(data))
        if out_blob.pbData:
            ctypes.memset(out_blob.pbData, 0, out_blob.cbData)
            kernel32.LocalFree(ctypes.cast(out_blob.pbData, ctypes.c_void_p))


def _native_dpapi_helper(action, **fields):
    device_id = _machine_digest()
    if action == 'unseal':
        try:
            cipher = base64.b64decode((fields.get('encrypted') or '').encode('ascii'), validate=True)
            decrypted = _dpapi_crypt(cipher, protect=False)
            opened = json.loads(decrypted.decode('utf-8'))
        except OSError as exc:
            raise _identity_error('device_credentials_unreadable', _safe_identity_diagnostic({'stage': 'unseal_dpapi', 'error_type': 'CryptographicException', 'win32_error': exc.errno or 0})) from None
        except Exception as exc:
            raise _identity_error('device_credentials_unreadable', _safe_identity_diagnostic({'stage': 'unseal_parse', 'error_type': type(exc).__name__})) from None
        if not isinstance(opened, dict) or opened.get('device_id') != device_id:
            raise _identity_error('device_changed', {'stage': 'unseal_device_changed'})
        payload_b64 = opened.get('payload_base64')
        if not isinstance(payload_b64, str):
            raise _identity_error('device_credentials_unreadable', {'stage': 'unseal_parse'})
        return {'ok': True, 'payload_base64': payload_b64}
    payload = fields.get('payload_base64') or ''
    try:
        raw_payload = base64.b64decode(payload, validate=True)
    except Exception as exc:
        raise _identity_error('device_credentials_unreadable', _safe_identity_diagnostic({'stage': 'seal_decode', 'error_type': type(exc).__name__})) from None
    if len(raw_payload) > 512 * 1024:
        raise _identity_error('device_credentials_unreadable', {'stage': 'seal_too_large'})
    plaintext = json.dumps({'device_id': device_id, 'payload_base64': payload}, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    try:
        encrypted = _dpapi_crypt(plaintext, protect=True)
    except OSError as exc:
        raise _identity_error('device_identity_unavailable', _safe_identity_diagnostic({'stage': 'seal_dpapi', 'error_type': 'CryptographicException', 'win32_error': exc.errno or 0})) from None
    return {'ok': True, 'encrypted': base64.b64encode(encrypted).decode('ascii')}


def helper(root, action, **fields):
    root = _maauma_authorization_root(root)
    executable = Path(root) / ('MaaUmaIdentity.exe' if (Path(root) / 'MaaUmaIdentity.exe').is_file() else 'UmaCutPanel.exe')
    if os.name == 'nt' and not executable.is_file() and action in {'seal', 'unseal'}:
        return _native_dpapi_helper(action, **fields)
    if os.name != 'nt' or not executable.is_file():
        raise _identity_error('device_identity_unavailable', {'stage': 'helper_missing'})
    try:
        completed = subprocess.run([str(executable), '--device-identity'], cwd=str(root), input=json.dumps({'action': action, **fields}, ensure_ascii=False), encoding='utf-8', stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=8, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0), env=dict(os.environ, DOTNET_ROOT=str(Path(root) / 'dotnet'), DOTNET_MULTILEVEL_LOOKUP='0'))
    except subprocess.TimeoutExpired:
        raise _identity_error('device_identity_unavailable', {'stage': 'helper_timeout'}) from None
    except OSError:
        raise _identity_error('device_identity_unavailable', {'stage': 'helper_exec'}) from None
    if len(completed.stdout) > 4 * 1024 ** 2:
        raise _identity_error('device_identity_unavailable', {'stage': 'helper_output_too_large', 'returncode': completed.returncode} if completed.returncode else {'stage': 'helper_output_too_large'})
    try:
        response = json.loads(completed.stdout.lstrip('\ufeff').strip())
    except ValueError:
        raise _identity_error('device_identity_unavailable', _safe_identity_diagnostic({'stage': 'helper_output'}, returncode=completed.returncode)) from None
    if not isinstance(response, dict) or response.get('ok') is not True:
        code = response.get('code') if isinstance(response, dict) else None
        resolved = code if code in {'device_identity_unavailable', 'device_credentials_unreadable', 'device_key_unreadable', 'device_changed'} else 'device_identity_unavailable'
        raise _identity_error(resolved, _safe_identity_diagnostic(response, returncode=completed.returncode))
    if completed.returncode:
        raise _identity_error('device_identity_unavailable', _safe_identity_diagnostic({'stage': 'helper_exit'}, returncode=completed.returncode))
    return response

def identity(root):
    response = helper(root, 'identity')
    if not re.fullmatch('[a-f0-9]{64}', str(response.get('device_id', ''))) or not isinstance(response.get('public_key'), str):
        raise DeviceIdentityError('device_identity_unavailable')
    return {key: response[key] for key in ('device_id', 'public_key')}

def signed_headers(root, method, path, data=b'', access_token=''):
    if method not in {'GET', 'POST'} or not path.startswith('/v1/') or '\n' in path or ('\r' in path):
        raise DeviceIdentityError('device_identity_unavailable')
    timestamp = str(int(time.time()))
    nonce = uuid.uuid4().hex
    canonical = '\n'.join(('MaaUma-Device-v1', timestamp, nonce, method, path, hashlib.sha256(data or b'').hexdigest(), hashlib.sha256(access_token.encode('utf8')).hexdigest()))
    response = helper(root, 'sign', message_base64=base64.b64encode(canonical.encode('utf8')).decode('ascii'))
    signature = response.get('signature')
    try:
        if len(base64.b64decode(signature, validate=True)) != 64:
            raise ValueError()
    except (ValueError, TypeError):
        raise DeviceIdentityError('device_identity_unavailable') from None
    return {'X-MaaUma-Time': timestamp, 'X-MaaUma-Nonce': nonce, 'X-MaaUma-Signature': signature}

def seal_credentials(root, value):
    raw = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf8')
    response = helper(root, 'seal', payload_base64=base64.b64encode(raw).decode('ascii'))
    return {'schema_version': 'uma.private_service_auth.v2', 'protection': 'windows-user-dpapi-v1', 'encrypted': response['encrypted']}

def open_credentials(root, value):
    if value.get('schema_version') != 'uma.private_service_auth.v2' or value.get('protection') != 'windows-user-dpapi-v1':
        raise DeviceIdentityError('device_credentials_unreadable')
    response = helper(root, 'unseal', encrypted=value.get('encrypted'))
    try:
        opened = json.loads(base64.b64decode(response['payload_base64'], validate=True).decode('utf8'))
        if not isinstance(opened, dict):
            raise ValueError()
    except (KeyError, ValueError, TypeError):
        raise DeviceIdentityError('device_credentials_unreadable') from None
    return opened

def _maauma_authorization_root(value):
    root = Path(value).resolve()
    if root.name.lower() == 'pacer':
        marker = root.parent / 'maauma-suite.json'
        if marker.is_file():
            try:
                if json.loads(marker.read_text(encoding='utf-8-sig')).get('schema_version') == 'maauma.suite.v1':
                    return root.parent
            except (OSError, ValueError, AttributeError) as diagnostic_error:
                _logger.debug("Suite marker unreadable, using the local installation root (%s)", type(diagnostic_error).__name__)
    return root
