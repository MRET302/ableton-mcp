"""How a tool names a device anywhere in the set.

Devices used to be reachable only as (regular track index, top-level device
index). That left return-track and master devices (the usual home of a dub
delay and the master limiter) and anything inside a rack chain unaddressable.
Every device tool now also takes ``track_type`` and ``device_path``; this turns
them into the extra request fields the Remote Script understands.
"""

from typing import Any, Literal

TrackType = Literal["track", "return", "master"]


def device_address(
    track_type: TrackType = "track", device_path: list[int] | None = None
) -> dict[str, Any]:
    """Request fields for a non-default device address (empty for the default)."""
    fields: dict[str, Any] = {}
    if track_type != "track":
        fields["track_type"] = track_type
    if device_path is not None:
        fields["device_path"] = list(device_path)
    return fields
