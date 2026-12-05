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


# Modules other modules import from go first, so each module re-executes
# against already-reloaded dependencies; the package itself goes last.
_FIRST = ("_support", "_protocol", "_introspection", "_events", "_base", "_source")


def reload_package(package: str) -> list[str]:
    """Re-import every module of ``package`` from disk, in place.

    ``importlib.reload`` re-executes a module inside its existing namespace,
    so code already running (the socket server's thread) sees the new
    definitions the next time it looks a name up.
    """
    prefix = package + "."
    loaded = {name[len(prefix) :]: m for name, m in sys.modules.items() if name.startswith(prefix)}
    order = [n for n in _FIRST if n in loaded] + sorted(n for n in loaded if n not in _FIRST)
    for name in order:
        importlib.reload(loaded[name])
    root: ModuleType = sys.modules[package]
    importlib.reload(root)
    return [*order, "(package)"]
