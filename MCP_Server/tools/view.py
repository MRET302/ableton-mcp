"""Selection and navigation — what Live is showing and focused on."""

import json

from mcp.server.mcpserver import Context

from ..addressing import TrackType, device_address
from ..app import mcp
from ..commands import CommandName
from ..connection import logger, send
from ..live_enums import HIDEABLE_VIEWS, ViewName, coerce


@mcp.tool()
def select_track(ctx: Context, track_index: int) -> str:
    """
    Select a track in Live's UI (focuses it in Session/Arrangement).

    Parameters:
    - track_index: The index of the track to select
    """
    try:
        result = send(CommandName.SELECT_TRACK, {"track_index": track_index})
        return f"Selected track '{result.get('selected_track', track_index)}'"
    except Exception as e:
        logger.error(f"Error selecting track: {e!s}")
        return f"Error selecting track: {e!s}"


@mcp.tool()
def select_scene(ctx: Context, scene_index: int) -> str:
    """
    Select a scene in Live's UI.

    Parameters:
    - scene_index: The index of the scene to select
    """
    try:
        result = send(CommandName.SELECT_SCENE, {"scene_index": scene_index})
        return f"Selected scene '{result.get('selected_scene', scene_index)}'"
    except Exception as e:
        logger.error(f"Error selecting scene: {e!s}")
        return f"Error selecting scene: {e!s}"


@mcp.tool()
def select_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Select/highlight a clip slot and show its clip in the Detail view.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        send(CommandName.SELECT_CLIP, {"track_index": track_index, "clip_index": clip_index})
        return f"Selected clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error selecting clip: {e!s}")
        return f"Error selecting clip: {e!s}"


@mcp.tool()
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
    try:
        result = send(
            CommandName.SELECT_DEVICE,
            {
                "track_index": track_index,
                "device_index": device_index,
                **device_address(track_type, device_path),
            },
        )
        return f"Selected device '{result.get('device_name', device_index)}'"
    except Exception as e:
        logger.error(f"Error selecting device: {e!s}")
        return f"Error selecting device: {e!s}"


@mcp.tool()
def get_selection(ctx: Context) -> str:
    """
    Get what is selected in Live: track and scene (indices and track name),
    the selected device on that track, the selected parameter (with its
    device and display value), the device the control surfaces follow
    (appointed_device), the clip in Detail View, and which main view has
    focus ("Session" or "Arranger").
    """
    try:
        result = send(CommandName.GET_SELECTION)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting selection: {e!s}")
        return f"Error getting selection: {e!s}"


@mcp.tool()
def show_view(ctx: Context, view_name: ViewName) -> str:
    """
    Show a Live view.

    Parameters:
    - view_name: The view to bring up
    """
    try:
        view_name = coerce(ViewName, view_name)
        send(CommandName.SHOW_VIEW, {"view_name": view_name.value})
        return f"Showed view '{view_name}'"
    except Exception as e:
        logger.error(f"Error showing view: {e!s}")
        return f"Error showing view: {e!s}"


@mcp.tool()
def hide_view(ctx: Context, view_name: ViewName) -> str:
    """
    Hide a Live view.

    Parameters:
    - view_name: The view to hide. Session and Arranger cannot be hidden —
      one of them is always showing — so those are rejected up front.
    """
    try:
        view_name = coerce(ViewName, view_name)
        if view_name not in HIDEABLE_VIEWS:
            return (
                f"Error: '{view_name}' cannot be hidden. Hideable views: "
                f"{', '.join(sorted(v.value for v in HIDEABLE_VIEWS))}"
            )
        send(CommandName.HIDE_VIEW, {"view_name": view_name.value})
        return f"Hid view '{view_name}'"
    except Exception as e:
        logger.error(f"Error hiding view: {e!s}")
        return f"Error hiding view: {e!s}"


@mcp.tool()
def set_follow_song(ctx: Context, on: bool = True) -> str:
    """
    Enable/disable 'Follow' (the view scrolls to track the playhead).

    Parameters:
    - on: True to follow the playhead, False to stop following
    """
    try:
        result = send(CommandName.SET_FOLLOW_SONG, {"on": on})
        return f"Follow {'on' if result.get('follow_song') else 'off'}"
    except Exception as e:
        logger.error(f"Error setting follow: {e!s}")
        return f"Error setting follow: {e!s}"
