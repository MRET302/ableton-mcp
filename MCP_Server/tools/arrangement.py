"""The Arrangement timeline and its cue points."""

import json

from mcp.server.fastmcp import Context

from ..app import mcp
from ..commands import CommandName
from ..connection import _send, logger


@mcp.tool()
def switch_to_arrangement_view(ctx: Context) -> str:
    """Switch Ableton's main window to the Arrangement view."""
    try:
        _send(CommandName.SWITCH_TO_ARRANGEMENT_VIEW)
        return "Switched to Arrangement view"
    except Exception as e:
        logger.error(f"Error switching to arrangement view: {str(e)}")
        return f"Error switching to arrangement view: {str(e)}"


@mcp.tool()
def set_arrangement_time(ctx: Context, time: float) -> str:
    """
    Move the arrangement playhead to a specific position.

    Parameters:
    - time: Position in beats from the start of the arrangement (e.g. 8.0 = bar 3 in 4/4)
    """
    try:
        result = _send(CommandName.SET_CURRENT_SONG_TIME, {"time": time})
        return f"Playhead moved to beat {result.get('current_song_time', time)}"
    except Exception as e:
        logger.error(f"Error setting arrangement time: {str(e)}")
        return f"Error setting arrangement time: {str(e)}"


@mcp.tool()
def get_arrangement_clips(ctx: Context, track_index: int) -> str:
    """
    List all clips placed in the Arrangement timeline for a track.

    Returns each clip's name, start_time, end_time, length, and type.

    Parameters:
    - track_index: The index of the track to inspect
    """
    try:
        result = _send(CommandName.GET_ARRANGEMENT_CLIPS, {"track_index": track_index})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting arrangement clips: {str(e)}")
        return f"Error getting arrangement clips: {str(e)}"


@mcp.tool()
def duplicate_to_arrangement(
    ctx: Context, track_index: int, clip_index: int, destination_time: float
) -> str:
    """
    Copy a Session-view clip into the Arrangement timeline.

    Uses Live's track.duplicate_clip_to_arrangement() API (Live 11 / 12).
    The clip is placed at destination_time beats from the start of the
    arrangement on the same track it lives in.

    Typical workflow:
      1. create_clip / add_notes_to_clip to build a Session clip
      2. Call duplicate_to_arrangement once per bar/section you need
      3. Call switch_to_arrangement_view to confirm the result in Live

    Parameters:
    - track_index:       Index of the track that owns the Session clip
    - clip_index:        Index of the clip slot in that track (Session view)
    - destination_time:  Beat position in the arrangement to place the clip
                         (e.g. 0.0 = start, 8.0 = bar 3 in 4/4)
    """
    try:
        result = _send(
            CommandName.DUPLICATE_SESSION_CLIP_TO_ARRANGEMENT,
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "destination_time": destination_time,
            },
        )
        clip_name = result.get("clip_name", "clip")
        track_name = result.get("track_name", f"track {track_index}")
        return (
            f"Duplicated '{clip_name}' from Session slot {clip_index} "
            f"on '{track_name}' to arrangement at beat {destination_time}"
        )
    except Exception as e:
        logger.error(f"Error duplicating clip to arrangement: {str(e)}")
        return f"Error duplicating clip to arrangement: {str(e)}"


@mcp.tool()
def create_arrangement_midi_clip(
    ctx: Context, track_index: int, start_time: float, length: float = 4.0
) -> str:
    """
    Create a MIDI clip directly in the Arrangement timeline.

    Parameters:
    - track_index: The index of the (MIDI) track
    - start_time: Start position in beats from the arrangement start
    - length: Clip length in beats
    """
    try:
        result = _send(
            CommandName.CREATE_ARRANGEMENT_MIDI_CLIP,
            {"track_index": track_index, "start_time": start_time, "length": length},
        )
        return f"Created arrangement MIDI clip '{result.get('name', '')}' at beat {start_time}"
    except Exception as e:
        logger.error(f"Error creating arrangement MIDI clip: {str(e)}")
        return f"Error creating arrangement MIDI clip: {str(e)}"


@mcp.tool()
def create_arrangement_audio_clip(
    ctx: Context, track_index: int, path: str, position: float
) -> str:
    """
    Place an audio file directly in the Arrangement timeline.

    Parameters:
    - track_index: The index of the (audio) track
    - path: Absolute path to an audio file
    - position: Start position in beats from the arrangement start
    """
    try:
        result = _send(
            CommandName.CREATE_ARRANGEMENT_AUDIO_CLIP,
            {"track_index": track_index, "path": path, "position": position},
        )
        return f"Placed audio clip '{result.get('name', '')}' at beat {position}"
    except Exception as e:
        logger.error(f"Error creating arrangement audio clip: {str(e)}")
        return f"Error creating arrangement audio clip: {str(e)}"


@mcp.tool()
def get_cue_points(ctx: Context) -> str:
    """List the arrangement's cue points (locators) with their name and beat time."""
    try:
        result = _send(CommandName.GET_CUE_POINTS)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting cue points: {str(e)}")
        return f"Error getting cue points: {str(e)}"


@mcp.tool()
def jump_to_next_cue(ctx: Context) -> str:
    """Move the playhead to the next cue point (locator)."""
    try:
        _send(CommandName.JUMP_TO_NEXT_CUE)
        return "Jumped to next cue point"
    except Exception as e:
        logger.error(f"Error jumping to next cue: {str(e)}")
        return f"Error jumping to next cue: {str(e)}"


@mcp.tool()
def jump_to_prev_cue(ctx: Context) -> str:
    """Move the playhead to the previous cue point (locator)."""
    try:
        _send(CommandName.JUMP_TO_PREV_CUE)
        return "Jumped to previous cue point"
    except Exception as e:
        logger.error(f"Error jumping to previous cue: {str(e)}")
        return f"Error jumping to previous cue: {str(e)}"


@mcp.tool()
def set_or_delete_cue(ctx: Context) -> str:
    """Add a cue point at the current playhead position, or delete the one there."""
    try:
        result = _send(CommandName.SET_OR_DELETE_CUE)
        return f"Toggled cue; now {result.get('cue_count', '?')} cue points"
    except Exception as e:
        logger.error(f"Error setting/deleting cue: {str(e)}")
        return f"Error setting/deleting cue: {str(e)}"
