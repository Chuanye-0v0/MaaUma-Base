"""Community edition DPAPI fallback tests for PushPlus tokens and AI keys."""
from __future__ import annotations

import base64
import json
import os
from pathlib import Path
import subprocess

import pytest

from _backend_isolation import backend_imports

REPO = Path(__file__).resolve().parents[1]
LEGACY_IDENTITY_EXE = Path(r"E:\uma-release-workspace\release-0.7.17\stage-base\MaaUmaIdentity.exe")
DOTNET_ROOT = Path(r"E:\uma-release-workspace\tools\dotnet")


class _FakeResponse:
    def __init__(self, body: bytes):
        self._body = body

    def read(self, _limit: int = -1) -> bytes:
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


def test_pushplus_and_ai_credentials_roundtrip_without_identity_exe(tmp_path):
    """PushPlus and AI credentials work via native Win32 DPAPI when MaaUmaIdentity.exe is absent."""
    assert (REPO / "backend/desktop/device_identity.py").read_bytes() == (
        REPO / "pacer/backend/desktop/device_identity.py"
    ).read_bytes()

    for rel in ("backend", "pacer/backend"):
        install_root = tmp_path / rel.replace("/", "_")
        install_root.mkdir(parents=True)
        with backend_imports(REPO / rel):
            from desktop import notifications, notifications_cli, larc_ai_client

            st0 = notifications_cli.dispatch({"action": "status"}, root=install_root)
            assert st0["ok"] is True
            assert st0["mode"] == "legacy"

            saved = notifications_cli.dispatch({"action": "save", "token": "pp_test_token_123456"}, root=install_root)
            assert saved["ok"] is True
            assert saved["mode"] == "token"
            assert saved["configured"] is True

            st1 = notifications_cli.dispatch({"action": "status"}, root=install_root)
            assert st1["ok"] is True
            assert st1["mode"] == "token"
            assert notifications.configured_token(install_root) == "pp_test_token_123456"

            ev = notifications_cli.dispatch(
                {"action": "set_events", "events": {"task_completed": False}},
                root=install_root,
            )
            assert ev["ok"] is True
            assert ev["events"]["task_completed"] is False

            sent = notifications.test_notification(
                install_root,
                opener=lambda req, timeout=10: _FakeResponse(json.dumps({"code": 200}).encode("utf-8")),
            )
            assert sent["ok"] is True
            assert sent["status"] == "accepted"

            disabled = notifications_cli.dispatch({"action": "disable"}, root=install_root)
            assert disabled["ok"] is True
            assert disabled["mode"] == "off"
            assert notifications.configured_token(install_root) == ""

            # AI key sealing/unsealing also succeeds without MaaUmaIdentity.exe.
            larc_ai_client.configure(install_root, "https://api.example.com/v1", "gpt-test", "sk-test-123456")
            ai_status = larc_ai_client.provider_status(install_root)
            assert ai_status["configured"] is True
            assert ai_status["model"] == "gpt-test"


@pytest.mark.skipif(not LEGACY_IDENTITY_EXE.is_file(), reason="0.7.17 MaaUmaIdentity.exe not present")
def test_native_dpapi_cross_compatible_with_0717_identity_exe(tmp_path):
    """Ciphertexts sealed by 0.7.17 MaaUmaIdentity.exe and Python DPAPI fallback are mutually readable."""
    env = dict(os.environ, DOTNET_ROOT=str(DOTNET_ROOT), DOTNET_MULTILEVEL_LOOKUP="0")

    def run_exe(payload: dict) -> dict:
        proc = subprocess.run(
            [str(LEGACY_IDENTITY_EXE), "--device-identity"],
            cwd=str(tmp_path),
            input=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=15,
            env=env,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert proc.returncode == 0, proc.stderr.decode("utf-8", errors="replace")
        return json.loads(proc.stdout.decode("utf-8-sig").strip())

    with backend_imports(REPO / "backend"):
        from desktop import device_identity

        exe_id = run_exe({"action": "identity"})["device_id"]
        py_id = device_identity._machine_digest()
        assert py_id == exe_id

        sample = {"token": "pp_cross_compat_987654"}
        sample_b64 = base64.b64encode(json.dumps(sample, separators=(",", ":")).encode("utf-8")).decode("ascii")

        exe_sealed = run_exe({"action": "seal", "payload_base64": sample_b64})["encrypted"]
        py_unsealed = device_identity._native_dpapi_helper("unseal", encrypted=exe_sealed)
        assert json.loads(base64.b64decode(py_unsealed["payload_base64"]).decode("utf-8")) == sample

        py_sealed = device_identity._native_dpapi_helper("seal", payload_base64=sample_b64)["encrypted"]
        exe_unsealed = run_exe({"action": "unseal", "encrypted": py_sealed})
        assert json.loads(base64.b64decode(exe_unsealed["payload_base64"]).decode("utf-8")) == sample
