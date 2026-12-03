"""Resolve package-qualified imports through the standalone worker's backend."""
from importlib import import_module
from pathlib import Path
import sys


class ModuleBindings:
    """Resolve worker-installed readers even after a filename-loaded facade is detached."""

    def __init__(self, namespace):
        self._namespace = namespace

    def __getattr__(self, name):
        try:
            return self._namespace[name]
        except KeyError:
            raise AttributeError(name) from None


def load_worker_module(qualified_name, filename):
    # Other bundled modules import core, desktop and config by their short names.
    # Keep the bridge's launch directory at sys.path[0].
    backend = str(Path(filename).resolve().parents[1])
    if backend not in sys.path:
        sys.path.insert(1, backend)
    sys.modules[qualified_name] = import_module(qualified_name.removeprefix("backend."))
