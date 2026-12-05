# pyright: strict
"""A fingerprint of this Remote Script's source, and its hot reload.

The fingerprint lets the MCP server tell whether the code Live is running is
the code in the checkout: the version string alone can't, because it only
changes when someone remembers to bump it. The MCP server computes the same
hash over the checkout (MCP_Server/provenance.py; keep the two in step).
"""

from __future__ import annotations

import hashlib
import importlib
import os
import re
import sys
from types import ModuleType


def source_hash(directory: str) -> str:
    """sha256 over every ``*.py`` file in ``directory``, by name, sorted."""
    digest = hashlib.sha256()
    for name in sorted(os.listdir(directory)):
        if not name.endswith(".py"):
            continue
        digest.update(name.encode() + b"\0")
        with open(os.path.join(directory, name), "rb") as f:
            digest.update(f.read() + b"\0")
    return digest.hexdigest()[:16]


_RELATIVE_IMPORT = re.compile(r"^\s*from \.(\w+) import", re.MULTILINE)


def reload_order(sources: dict[str, str]) -> list[str]:
    """Module names in an order where each comes after every module it
    imports from (``from .x import ...``), ties broken by name.

    A class must be re-created after the classes it subclasses: reloading
    ``_mainloop`` before ``_server`` made ``MainLoopMixin`` subclass the old
    ``ServerMixin``, whose old ``SurfaceBase`` then came ahead of the real
    mixins in the surface's MRO.
    """
    deps = {
        name: {d for d in _RELATIVE_IMPORT.findall(text) if d in sources and d != name}
        for name, text in sources.items()
    }
    order: list[str] = []
    done: set[str] = set()
    visiting: set[str] = set()

    def visit(name: str) -> None:
        if name in done or name in visiting:
            return  # a cycle: Python's own import order already copes with it
        visiting.add(name)
        for dep in sorted(deps[name]):
            visit(dep)
        visiting.discard(name)
        done.add(name)
        order.append(name)

    for name in sorted(sources):
        visit(name)
    return order


def reload_package(package: str) -> list[str]:
    """Re-import every module of ``package`` from disk, in place.

    ``importlib.reload`` re-executes a module inside its existing namespace,
    so code already running (the socket server's thread) sees the new
    definitions the next time it looks a name up. Modules go in dependency
    order (``reload_order``); the package itself goes last.
    """
    prefix = package + "."
    loaded = {name[len(prefix) :]: m for name, m in sys.modules.items() if name.startswith(prefix)}
    sources: dict[str, str] = {}
    for name, module in loaded.items():
        path = getattr(module, "__file__", None)
        try:
            with open(str(path), encoding="utf-8") as f:
                sources[name] = f.read()
        except OSError:
            sources[name] = ""
    order = reload_order(sources)
    for name in order:
        importlib.reload(loaded[name])
    root: ModuleType = sys.modules[package]
    importlib.reload(root)
    return [*order, "(package)"]
