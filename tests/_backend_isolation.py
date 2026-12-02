from contextlib import contextmanager
import sys


@contextmanager
def backend_imports(root, prefixes=("core", "desktop", "scripts", "config")):
    """Temporarily select a backend without leaking its same-named packages."""
    def belongs(name):
        return any(name == prefix or name.startswith(prefix + ".") for prefix in prefixes)

    saved = {name: module for name, module in sys.modules.items() if belongs(name)}
    saved_path = sys.path[:]
    try:
        for name in saved:
            del sys.modules[name]
        sys.path.insert(0, str(root))
        yield
    finally:
        for name in list(sys.modules):
            if belongs(name):
                del sys.modules[name]
        sys.modules.update(saved)
        sys.path[:] = saved_path
