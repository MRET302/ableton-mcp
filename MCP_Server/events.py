"""Changes in Live, as its listeners report them.

The Remote Script registers listeners on the song, its view and every track,
and keeps the latest change per property in a journal (``get_events``). This
module reads that journal. A read may wait for the next change, so it uses
its own socket: a wait on the shared one would hold up every other tool.

The cursor is remembered between calls, so each read returns what changed
since the previous one. A Remote Script restart starts a new journal (a new
``epoch``); the next read then returns everything the new journal holds and
says ``reset``.
"""

import threading
import time
from typing import Any

from .commands import CommandName
from .connection import ABLETON_HOST, ABLETON_PORT, PROBE_MAIN_LOOP_PORT, AbletonConnection

# The Remote Script caps a wait at this many seconds.
MAX_WAIT_SECONDS = 30.0

_lock = threading.Lock()
_connection: AbletonConnection | None = None
_epoch: str | None = None
_cursor: int | None = None


def read_changes(
    since: int | None = None,
    wait_seconds: float = 0.0,
    kinds: list[str] | None = None,
) -> dict[str, Any]:
    """Events after ``since`` (default: after the previous read).

    The first read with no ``since`` returns everything the journal holds:
    the latest value of each property that changed since Live loaded the
    Remote Script. ``wait_seconds`` waits that long for a change when there
    is none yet. ``kinds`` keeps events whose kind starts with one of the
    given prefixes, e.g. ``["song.is_playing", "track."]``.
    """
    global _connection, _epoch, _cursor
    wait = max(0.0, min(float(wait_seconds), MAX_WAIT_SECONDS))
    with _lock:
        cursor = since if since is not None else (_cursor if _cursor is not None else 0)
        params: dict[str, Any] = {"since": cursor, "timeout": wait}
        if kinds:
            params["kinds"] = list(kinds)
        if _epoch is not None:
            params["epoch"] = _epoch
        if _connection is None:
            _connection = AbletonConnection(
                host=ABLETON_HOST, port=ABLETON_PORT, probe_main_loop=PROBE_MAIN_LOOP_PORT
            )
        result = _connection.send_command(CommandName.GET_EVENTS, params, timeout=wait + 5.0)
        _epoch = result.get("epoch")
        _cursor = result.get("cursor")
    now = time.time()
    events: list[dict[str, Any]] = []
    for event in result.get("events", []):
        event = dict(event)
        stamp = event.pop("time", None)
        if isinstance(stamp, int | float):
            event["seconds_ago"] = round(max(0.0, now - stamp), 2)
        events.append(event)
    return {
        "cursor": result.get("cursor"),
        "events": events,
        "missed_some": bool(result.get("missed_some")),
        "reset": bool(result.get("reset")),
    }


def reset_events() -> None:
    """Forget the cursor and close the events socket (server shutdown, tests)."""
    global _connection, _epoch, _cursor
    with _lock:
        if _connection is not None:
            _connection.disconnect()
        _connection = None
        _epoch = None
        _cursor = None
