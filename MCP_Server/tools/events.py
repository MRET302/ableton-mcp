"""What changed in Live: the Remote Script's listener journal."""

import json

from mcp.server.mcpserver import Context

from ..app import mcp
from ..connection import logger
from ..events import MAX_WAIT_SECONDS, read_changes


@mcp.tool()
def get_changes(
    ctx: Context,
    wait_seconds: float = 0.0,
    kinds: list[str] | None = None,
    since: int | None = None,
) -> str:
    """
    What changed in Live since the last call, as Live's own listeners reported
    it, including changes the user made by hand. Each event has a kind (e.g.
    "song.tempo", "song.is_playing", "song.back_to_arranger", "view.selected_track",
    "track.mute", "track.volume", "track.playing_slot_index", "track.devices"),
    the new value (Live objects by name, lists by length), track_index and
    track_name for track events, and seconds_ago. Repeated changes to one
    property are merged into the latest.

    Use it instead of polling: to see what the user did between turns, or with
    wait_seconds to wait for something (playback to stop, a clip to start)
    rather than sleeping.

    The first call returns the latest value of everything that changed since
    Live loaded the Remote Script. reset: true means the Remote Script
    restarted; missed_some: true means older changes were dropped.

    Parameters:
    - wait_seconds: If nothing changed yet, wait up to this long (max 30) for a change
    - kinds: Only events whose kind starts with one of these, e.g. ["song.is_playing"]
      or ["track."]
    - since: Start after this cursor instead of after the previous call
    """
    try:
        result = read_changes(since, min(wait_seconds, MAX_WAIT_SECONDS), kinds)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error reading changes: {e!s}")
        return f"Error reading changes: {e!s}"
