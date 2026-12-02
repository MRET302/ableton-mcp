"""The Arrangement timeline and its cue points."""

import json

from mcp.server.mcpserver import Context

from ..app import mcp
from ..commands import CommandName
from ..connection import logger, send


@mcp.tool()
def switch_to_arrangement_view(ctx: Context) -> str:
    """Switch Ableton's main window to the Arrangement view."""
    try:
        send(CommandName.SWITCH_TO_ARRANGEMENT_VIEW)
        return "Switched to Arrangement view"
    except Exception as e:
        logger.error(f"Error switching to arrangement view: {e!s}")
        return f"Error switching to arrangement view: {e!s}"


@mcp.tool()
def set_arrangement_time(ctx: Context, time: float) -> str:
    """
    Move the arrangement playhead to a specific position.

    Parameters:
    - time: Position in beats from the start of the arrangement (e.g. 8.0 = bar 3 in 4/4)
    """
    try:
        result = send(CommandName.SET_CURRENT_SONG_TIME, {"time": time})
        return f"Playhead moved to beat {result.get('current_song_time', time)}"
    except Exception as e:
        logger.error(f"Error setting arrangement time: {e!s}")
        return f"Error setting arrangement time: {e!s}"


@mcp.tool()
def get_arrangement_clips(ctx: Context, track_index: int) -> str:
    """
    List all clips placed in the Arrangement timeline for a track.

    Returns each clip's name, start_time, end_time, length, and type.

    Parameters:
    - track_index: The index of the track to inspect
    """
    try:
        result = send(CommandName.GET_ARRANGEMENT_CLIPS, {"track_index": track_index})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting arrangement clips: {e!s}")
        return f"Error getting arrangement clips: {e!s}"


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
        result = send(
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
        logger.error(f"Error duplicating clip to arrangement: {e!s}")
        return f"Error duplicating clip to arrangement: {e!s}"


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
        result = send(
            CommandName.CREATE_ARRANGEMENT_MIDI_CLIP,
            {"track_index": track_index, "start_time": start_time, "length": length},
        )
        return f"Created arrangement MIDI clip '{result.get('name', '')}' at beat {start_time}"
    except Exception as e:
        logger.error(f"Error creating arrangement MIDI clip: {e!s}")
        return f"Error creating arrangement MIDI clip: {e!s}"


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
        result = send(
            CommandName.CREATE_ARRANGEMENT_AUDIO_CLIP,
            {"track_index": track_index, "path": path, "position": position},
        )
        return f"Placed audio clip '{result.get('name', '')}' at beat {position}"
    except Exception as e:
        logger.error(f"Error creating arrangement audio clip: {e!s}")
        return f"Error creating arrangement audio clip: {e!s}"


@mcp.tool()
def delete_arrangement_range(
    ctx: Context, track_index: int, start_time: float, end_time: float
) -> str:
    """
    Delete every arrangement clip overlapping a time range on one track.

    Arrangement editing used to be write-only — clips could be created and
    duplicated but never removed — so a mis-placed section was permanent
    without editing by hand in Live. This clears a range so you can re-lay it.

    Any clip that *overlaps* the range is removed, not just clips fully inside
    it, so a clip straddling the boundary doesn't leave a ragged edge. Re-lay
    the region afterwards with duplicate_to_arrangement.

    Parameters:
    - track_index: The index of the track to edit
    - start_time: Range start in beats from the arrangement start
    - end_time: Range end in beats
    """
    try:
        result = send(
            CommandName.DELETE_ARRANGEMENT_RANGE,
            {"track_index": track_index, "start_time": start_time, "end_time": end_time},
        )
        return (
            f"Deleted {result.get('deleted_count', 0)} arrangement clip(s) from "
            f"track {track_index} between beats {start_time} and {end_time}"
        )
    except Exception as e:
        logger.error(f"Error deleting arrangement range: {e!s}")
        return f"Error deleting arrangement range: {e!s}"


@mcp.tool()
def get_cue_points(ctx: Context) -> str:
    """List the arrangement's cue points (locators) with their name and beat time."""
    try:
        result = send(CommandName.GET_CUE_POINTS)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting cue points: {e!s}")
        return f"Error getting cue points: {e!s}"


@mcp.tool()
def jump_to_next_cue(ctx: Context) -> str:
    """Move the playhead to the next cue point (locator)."""
    try:
        send(CommandName.JUMP_TO_NEXT_CUE)
        return "Jumped to next cue point"
    except Exception as e:
        logger.error(f"Error jumping to next cue: {e!s}")
        return f"Error jumping to next cue: {e!s}"


@mcp.tool()
def jump_to_prev_cue(ctx: Context) -> str:
    """Move the playhead to the previous cue point (locator)."""
    try:
        send(CommandName.JUMP_TO_PREV_CUE)
        return "Jumped to previous cue point"
    except Exception as e:
        logger.error(f"Error jumping to previous cue: {e!s}")
        return f"Error jumping to previous cue: {e!s}"


@mcp.tool()
def set_or_delete_cue(ctx: Context) -> str:
    """Toggle a cue point at the current playhead: add one, or delete the one there.

    To place a locator at a specific beat, use `create_locator` instead. Moving
    the playhead with `set_arrangement_time` and then calling this races: Live
    can still act at the old playhead position, marking the wrong spot or
    deleting a locator that was there.
    """
    try:
        result = send(CommandName.SET_OR_DELETE_CUE)
        return f"Toggled cue; now {result.get('cue_count', '?')} cue points"
    except Exception as e:
        logger.error(f"Error setting/deleting cue: {e!s}")
        return f"Error setting/deleting cue: {e!s}"


@mcp.tool()
def create_locator(ctx: Context, time: float, name: str | None = None) -> str:
    """
    Place a named locator (Arrangement cue point) at a beat, safely.

    Moves the playhead to `time`, waits until Live reports it there, toggles the
    cue, waits for the new locator to appear, names it, and moves the playhead
    back. If a locator already sits at `time` it is renamed, never deleted.

    Transport must be stopped (the playhead moves while playing).

    Parameters:
    - time: Position in beats from the start of the Arrangement (0 = bar 1).
    - name: Locator name; omit to keep Live's default.
    """
    try:
        params: dict[str, object] = {"time": time}
        if name is not None:
            params["name"] = name
        result = send(CommandName.CREATE_LOCATOR, params)
        verb = "Created" if result.get("created") else "Renamed existing"
        return f"{verb} locator {result.get('name')!r} at beat {result.get('time')}"
    except Exception as e:
        logger.error(f"Error creating locator: {e!s}")
        return f"Error creating locator: {e!s}"


@mcp.tool()
def set_arrangement_clip_name(ctx: Context, track_index: int, clip_index: int, name: str) -> str:
    """
    Rename a clip in the Arrangement.

    Parameters:
    - track_index: The track holding the clip
    - clip_index: The clip's `index` in get_arrangement_clips (timeline order
      as Live reports it; re-read after adding or deleting Arrangement clips)
    - name: The new name
    """
    try:
        result = send(
            CommandName.SET_ARRANGEMENT_CLIP_NAME,
            {"track_index": track_index, "clip_index": clip_index, "name": name},
        )
        return (
            f"Renamed Arrangement clip {clip_index} on track {track_index} "
            f"(at beat {result.get('start_time')}) to {result.get('name')!r}"
        )
    except Exception as e:
        logger.error(f"Error renaming arrangement clip: {e!s}")
        return f"Error renaming arrangement clip: {e!s}"
