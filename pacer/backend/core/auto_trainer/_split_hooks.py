"""Live dependency lookups for the split runner and planner entry points."""


class ModuleHooks:
    """Read through a facade's actual globals, even when its import is detached.

    Backend isolation can temporarily replace or remove entries in sys.modules.
    Hold the original namespace instead, so existing patches on the original
    module remain visible just as they were to its unsplit function bodies.
    """

    def __init__(self, namespace):
        self._namespace = namespace

    def __getattr__(self, name):
        try:
            return self._namespace[name]
        except KeyError:
            raise AttributeError(name) from None
