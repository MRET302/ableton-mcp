"""Who this server process is, and whether it is running stale code.

The two halves of AbletonMCP version independently, and ``get_capabilities``
only ever proved the *Remote Script* half. A field test lost its first run to
the other half: the MCP server process had been started eight minutes before a
commit landed, so it went on serving the pre-fix tool signatures from memory
while the working tree on disk was already correct. Nothing in the tool surface
could reveal that.

A package version number would not have caught it either — both builds were
1.2.0. What actually distinguishes them is *time*: an editable install imports
from the working tree at process start, so source modified **after** the process
started is source this process is not running.
"""

from __future__ import annotations

import pathlib
import time
from typing import Any

from . import __version__

# Captured at import — i.e. when this server process loaded its code.
_STARTED_AT = time.time()

_PACKAGE_ROOT = pathlib.Path(__file__).parent


def _newest_source_mtime() -> float:
    """Most recent mtime across the package's own .py files."""
    newest = 0.0
    for path in _PACKAGE_ROOT.rglob("*.py"):
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:  # pragma: no cover - file vanished mid-scan
            continue
    return newest


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ts))


def server_provenance() -> dict[str, Any]:
    """Describe this process, and flag it if the source on disk has moved on.

    ``stale`` true means: edit-then-restart was skipped, and every signature,
    default and docstring you are seeing may be out of date. Treat results from
    a stale server as unreliable rather than as evidence about the code.
    """
    newest = _newest_source_mtime()
    stale = newest > _STARTED_AT
    provenance: dict[str, Any] = {
        "version": __version__,
        "process_started_at": _iso(_STARTED_AT),
        "source_modified_at": _iso(newest) if newest else None,
        "stale": stale,
    }
    if stale:
        provenance["warning"] = (
            f"This MCP server process started at {_iso(_STARTED_AT)} but its source was "
            f"modified at {_iso(newest)} — it is running code that is "
            f"{int(newest - _STARTED_AT)}s out of date. Restart the MCP server "
            "before trusting any result."
        )
    return provenance
