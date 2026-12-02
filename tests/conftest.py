"""Public-suite isolation for optional strategy packs and notification state."""

import importlib.util
import json
from pathlib import Path
import sys

import pytest

from _backend_isolation import backend_imports


REPO = Path(__file__).resolve().parents[1]
PACER = REPO / "pacer/backend"


def pytest_configure(config):
    # Set before collection: several test modules import policy code at module
    # scope. Synthetic SPI tests may still explicitly select their own packs.
    patcher = pytest.MonkeyPatch()
    patcher.setenv("MAAUMA_STRATEGY_PACK_DIR", "__NONE__")
    config.add_cleanup(patcher.undo)


@pytest.fixture(scope="session")
def notification_root(tmp_path_factory):
    root = tmp_path_factory.mktemp("notification-installation")
    config = root / "config"
    config.mkdir()
    (config / "notifications.json").write_text(
        json.dumps({"schema_version": "maauma.notifications.v1",
                    "pushplus": {"mode": "off"}}),
        encoding="utf-8",
    )
    return root


def redirect_default_notifications(monkeypatch, root):
    from desktop import notifications

    original = notifications.installation_root
    monkeypatch.setattr(
        notifications, "installation_root",
        lambda value=None: root if value is None else original(value),
    )


@pytest.fixture(autouse=True)
def isolated_notification_root(monkeypatch, notification_root):
    # Leave explicit installation paths intact; only implicit application
    # notifications from mocked career runs use a disabled temporary install.
    # An isolated source-only test may not have selected a backend at all.
    # Do not import a desktop package from an unrelated checkout.
    if "desktop" in sys.modules or importlib.util.find_spec("desktop") is not None:
        redirect_default_notifications(monkeypatch, notification_root)


@pytest.fixture
def pacer_desktop(monkeypatch, notification_root):
    # The public and Pacer desktop packages have the same import name but
    # different modules. Keep already-imported Pacer core classes intact.
    with backend_imports(PACER, ("desktop",)):
        with monkeypatch.context() as patcher:
            redirect_default_notifications(patcher, notification_root)
            yield
