"""Keep assignments through legacy imports visible to the split implementation."""

import sys
from types import ModuleType


class _Facade(ModuleType):
    _bindings: dict[str, list[ModuleType]]

    def __setattr__(self, name: str, value: object) -> None:
        super().__setattr__(name, value)
        for part in self._bindings.get(name, ()):
            setattr(part, name, value)

    def __delattr__(self, name: str) -> None:
        super().__delattr__(name)
        for part in self._bindings.get(name, ()):
            delattr(part, name)


def link_exports(module_name: str, *parts: ModuleType) -> None:
    """Link only explicitly re-exported bindings, including shared collaborators.

    A normal re-export preserves identity but rebinding it (e.g. patching a
    session factory) leaves each importing module holding the original object.
    Track all such local references once, without modifying upstream modules.
    """
    facade = sys.modules[module_name]
    bindings: dict[str, list[ModuleType]] = {}
    for part in parts:
        annotations = vars(part).get("__annotations__", {})
        for name, value in vars(part).items():
            if not name.startswith("__") and name in vars(facade) and vars(facade)[name] is value:
                bindings.setdefault(name, []).append(part)
                if name in annotations:
                    facade.__annotations__[name] = annotations[name]
    facade._bindings = bindings
    facade.__class__ = _Facade
