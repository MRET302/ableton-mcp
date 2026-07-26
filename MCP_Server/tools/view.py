"""Selection and navigation — what Live is showing and focused on."""

import json

from mcp.server.fastmcp import Context

from ..app import mcp
from ..commands import CommandName
from ..connection import _send, logger
from ..live_enums import HIDEABLE_VIEWS, ViewName


@mcp.tool()
def select_track(ctx: Context, track_index: int) -> str:
    """
    Select a track in Live's UI (focuses it in Session/Arrangement).

    Parameters:
    - track_index: The index of the track to select
    """
    try:
        result = _send(CommandName.SELECT_TRACK, {"track_index": track_index})
        return f"Selected track '{result.get('selected_track', track_index)}'"
    except Exception as e:
        logger.error(f"Error selecting track: {str(e)}")
        return f"Error selecting track: {str(e)}"


@mcp.tool()
def select_scene(ctx: Context, scene_index: int) -> str:
    """
    Select a scene in Live's UI.

    Parameters:
    - scene_index: The index of the scene to select
    """
    try:
        result = _send(CommandName.SELECT_SCENE, {"scene_index": scene_index})
        return f"Selected scene '{result.get('selected_scene', scene_index)}'"
    except Exception as e:
        logger.error(f"Error selecting scene: {str(e)}")
        return f"Error selecting scene: {str(e)}"


@mcp.tool()
def select_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Select/highlight a clip slot and show its clip in the Detail view.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        _send(CommandName.SELECT_CLIP, {"track_index": track_index, "clip_index": clip_index})
        return f"Selected clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error selecting clip: {str(e)}")
        return f"Error selecting clip: {str(e)}"


@mcp.tool()
def select_device(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Select a device so it's focused in the Detail/Device view.

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device
    """
    try:
        result = _send(
            CommandName.SELECT_DEVICE, {"track_index": track_index, "device_index": device_index}
        )
        return f"Selected device '{result.get('device_name', device_index)}'"
    except Exception as e:
        logger.error(f"Error selecting device: {str(e)}")
        return f"Error selecting device: {str(e)}"


@mcp.tool()
def get_selection(ctx: Context) -> str:
    """Get the currently selected track and scene (indices and track name)."""
    try:
        result = _send(CommandName.GET_SELECTION)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting selection: {str(e)}")
        return f"Error getting selection: {str(e)}"


@mcp.tool()
def show_view(ctx: Context, view_name: ViewName) -> str:
    """
    Show a Live view.

    Parameters:
    - view_name: The view to bring up
    """
    try:
        _send(CommandName.SHOW_VIEW, {"view_name": view_name.value})
        return f"Showed view '{view_name}'"
    except Exception as e:
        logger.error(f"Error showing view: {str(e)}")
        return f"Error showing view: {str(e)}"


@mcp.tool()
def hide_view(ctx: Context, view_name: ViewName) -> str:
    """
    Hide a Live view.

    Parameters:
    - view_name: The view to hide. Session and Arranger cannot be hidden —
      one of them is always showing — so those are rejected up front.
    """
    try:
        if view_name not in HIDEABLE_VIEWS:
            return (
                f"Error: '{view_name}' cannot be hidden. Hideable views: "
                f"{', '.join(sorted(v.value for v in HIDEABLE_VIEWS))}"
            )
        _send(CommandName.HIDE_VIEW, {"view_name": view_name.value})
        return f"Hid view '{view_name}'"
    except Exception as e:
        logger.error(f"Error hiding view: {str(e)}")
        return f"Error hiding view: {str(e)}"


@mcp.tool()
def set_follow_song(ctx: Context, on: bool = True) -> str:
    """
    Enable/disable 'Follow' (the view scrolls to track the playhead).

    Parameters:
    - on: True to follow the playhead, False to stop following
    """
    try:
        result = _send(CommandName.SET_FOLLOW_SONG, {"on": on})
        return f"Follow {'on' if result.get('follow_song') else 'off'}"
    except Exception as e:
        logger.error(f"Error setting follow: {str(e)}")
        return f"Error setting follow: {str(e)}"
