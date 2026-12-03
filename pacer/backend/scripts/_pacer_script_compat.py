"""Keep mutable bindings on the legacy script modules visible to their helpers."""
from types import ModuleType
import sys


class _ScriptModule(ModuleType):
    def __setattr__(self, name, value):
        super().__setattr__(name, value)
        for namespace in self._script_bindings.get(name, ()):
            namespace[name] = value

    def __delattr__(self, name):
        super().__delattr__(name)
        for namespace in self._script_bindings.get(name, ()):
            namespace.pop(name, None)


def preserve_script_bindings(namespace, package):
    """Remember the consumers of each re-export, including imported dependencies.

    Callers have always been able to replace a script attribute (for example,
    its capture function). Ordinary sibling imports take a copy of the binding.
    Forward subsequent replacements and restorations to those copies. Retaining
    the actual namespaces also works when tests temporarily isolate sys.modules.
    """
    script = sys.modules.get(namespace["__name__"])
    if script is None or vars(script) is not namespace:
        return
    modules = [
        vars(module) for module in vars(package).values()
        if isinstance(module, ModuleType) and module.__package__ == package.__name__
    ]
    bindings = {
        name: tuple(target for target in modules if name in target and target[name] is value)
        for name, value in namespace.items() if not name.startswith("__")
    }
    script._script_bindings = {name: targets for name, targets in bindings.items() if targets}
    script.__class__ = _ScriptModule
