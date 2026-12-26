"""Tool modules. Importing this package registers every tool on ``mcp``.

Split by the part of Live each group touches, so a change to (say) clip editing
doesn't mean scrolling past drum racks. The modules are imported purely for
their registration side effect — ``@mcp.tool()`` runs at import time.
"""

from . import (
    arrangement,
    batch,
    browser,
    clips,
    devices,
    editing,
    events,
    library,
    listening,
    live_set,
    notes,
    production,
    recording,
    scenes,
    simpler,
    song,
    tracks,
    view,
)

__all__ = [
    "arrangement",
    "batch",
    "browser",
    "clips",
    "devices",
    "editing",
    "events",
    "library",
    "listening",
    "live_set",
    "notes",
    "production",
    "recording",
    "scenes",
    "simpler",
    "song",
    "tracks",
    "view",
]
