"""Selection and navigation — what Live is showing and focused on."""

from typing import Any

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

from ..addressing import TrackType, device_address
from ..app import tool
from ..commands import CommandName
from ..connection import send
from ..live_enums import HIDEABLE_VIEWS, ViewName, coerce


@tool()
def select_track(ctx: Context, track_index: int) -> str:
    """
    Select a track in Live's UI (focuses it in Session/Arrangement).

    Parameters:
    - track_index: The index of the track to select
    """
    result = send(CommandName.SELECT_TRACK, {"track_index": track_index})
    return f"Selected track '{result.get('selected_track', track_index)}'"


@tool()
def select_scene(ctx: Context, scene_index: int) -> str:
    """
    Select a scene in Live's UI.

    Parameters:
    - scene_index: The index of the scene to select
    """
    result = send(CommandName.SELECT_SCENE, {"scene_index": scene_index})
    return f"Selected scene '{result.get('selected_scene', scene_index)}'"


@tool()
def select_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Select/highlight a clip slot and show its clip in the Detail view.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    send(CommandName.SELECT_CLIP, {"track_index": track_index, "clip_index": clip_index})
    return f"Selected clip at track {track_index}, slot {clip_index}"


@tool()
def select_device(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Select a device so it's focused in the Detail/Device view.

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    """
    result = send(
        CommandName.SELECT_DEVICE,
        {
            "track_index": track_index,
            "device_index": device_index,
            **device_address(track_type, device_path),
        },
    )
    return f"Selected device '{result.get('device_name', device_index)}'"


@tool()
def get_selection(ctx: Context) -> dict[str, Any]:
    """
    Get what is selected in Live: track and scene (indices and track name),
    the selected device on that track, the selected parameter (with its
    device and display value), the device the control surfaces follow
    (appointed_device), the clip in Detail View, and which main view has
    focus ("Session" or "Arranger").
    """
    result = send(CommandName.GET_SELECTION)
    return result


@tool()
def show_view(ctx: Context, view_name: ViewName) -> str:
    """
    Show a Live view.

    Parameters:
    - view_name: The view to bring up
    """
    view_name = coerce(ViewName, view_name)
    send(CommandName.SHOW_VIEW, {"view_name": view_name.value})
    return f"Showed view '{view_name}'"


@tool()
def hide_view(ctx: Context, view_name: ViewName) -> str:
    """
    Hide a Live view.

    Parameters:
    - view_name: The view to hide. Session and Arranger cannot be hidden —
      one of them is always showing — so those are rejected up front.
    """
    view_name = coerce(ViewName, view_name)
    if view_name not in HIDEABLE_VIEWS:
        raise ToolError(
            f"'{view_name}' cannot be hidden. Hideable views: "
            f"{', '.join(sorted(v.value for v in HIDEABLE_VIEWS))}"
        )
    send(CommandName.HIDE_VIEW, {"view_name": view_name.value})
    return f"Hid view '{view_name}'"


@tool()
def set_follow_song(ctx: Context, on: bool = True) -> str:
    """
    Enable/disable 'Follow' (the view scrolls to track the playhead).

    Parameters:
    - on: True to follow the playhead, False to stop following
    """
    result = send(CommandName.SET_FOLLOW_SONG, {"on": on})
    return f"Follow {'on' if result.get('follow_song') else 'off'}"
