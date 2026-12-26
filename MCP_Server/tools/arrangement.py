"""The Arrangement timeline and its cue points."""

from typing import Any

from mcp.server.mcpserver import Context

from ..app import tool
from ..commands import CommandName
from ..connection import send
from ..schemas import AutomationLane


@tool()
def switch_to_arrangement_view(ctx: Context) -> str:
    """Switch Ableton's main window to the Arrangement view."""
    send(CommandName.SWITCH_TO_ARRANGEMENT_VIEW)
    return "Switched to Arrangement view"


@tool()
def set_arrangement_time(ctx: Context, time: float) -> str:
    """
    Move the arrangement playhead to a specific position.

    Parameters:
    - time: Position in beats from the start of the arrangement (e.g. 8.0 = bar 3 in 4/4)
    """
    result = send(CommandName.SET_CURRENT_SONG_TIME, {"time": time})
    return f"Playhead moved to beat {result.get('current_song_time', time)}"


@tool()
def get_arrangement_clips(ctx: Context, track_index: int) -> dict[str, Any]:
    """
    List all clips placed in the Arrangement timeline for a track.

    Returns each clip's name, start_time, end_time, length, and type.

    Parameters:
    - track_index: The index of the track to inspect
    """
    result = send(CommandName.GET_ARRANGEMENT_CLIPS, {"track_index": track_index})
    return result


@tool()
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


@tool()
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
    result = send(
        CommandName.CREATE_ARRANGEMENT_MIDI_CLIP,
        {"track_index": track_index, "start_time": start_time, "length": length},
    )
    return f"Created arrangement MIDI clip '{result.get('name', '')}' at beat {start_time}"


@tool()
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
    result = send(
        CommandName.CREATE_ARRANGEMENT_AUDIO_CLIP,
        {"track_index": track_index, "path": path, "position": position},
    )
    return f"Placed audio clip '{result.get('name', '')}' at beat {position}"


@tool()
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
    result = send(
        CommandName.DELETE_ARRANGEMENT_RANGE,
        {"track_index": track_index, "start_time": start_time, "end_time": end_time},
    )
    return (
        f"Deleted {result.get('deleted_count', 0)} arrangement clip(s) from "
        f"track {track_index} between beats {start_time} and {end_time}"
    )


@tool()
def write_arrangement_automation(
    ctx: Context,
    track_index: int,
    start_time: float,
    end_time: float,
    lanes: list[AutomationLane],
) -> dict[str, Any]:
    """
    Write a track's own automation lanes in the Arrangement, over a span.

    Inside the span each lane given is replaced; outside it nothing changes,
    and where the span ends the lane goes back to its old value. Clips in the
    span stay where they are (Live gives them new ids). Works for a regular
    track's volume, pan, sends and device parameters. Live offers no way to do
    this for return, group or Main tracks, tempo, or to erase a lane.

    Parameters:
    - track_index: The track
    - start_time, end_time: The span, in beats of the Arrangement
    - lanes: One per parameter: the parameter (mixer "volume", "pan" or
      "send:N"; or device_index with parameter_index or parameter_name;
      device_path inside racks), points and shape. A point is {time, value}
      with time in beats of the Arrangement, value in the parameter's raw
      range (get_device_parameters), and optionally curve [x1, y1, x2, y2]
      to bend the segment it starts. Two points at one time are a jump.
      shape "ramp" (default) moves between points; "step" holds each value.

    Fails, with the clips back in place, if Live's Options > Lock Envelopes
    is on. In the reply "written" is null when that couldn't be checked (the
    parameter was automated before).
    """
    return send(
        CommandName.WRITE_ARRANGEMENT_AUTOMATION,
        {
            "track_index": track_index,
            "start_time": start_time,
            "end_time": end_time,
            "lanes": lanes,
        },
    )


@tool()
def clear_arrangement_range(
    ctx: Context, track_index: int, start_time: float, end_time: float
) -> dict[str, Any]:
    """
    Empty a span of a track's Arrangement: clips inside it go, and clips that
    cross its edges are cut there. (delete_arrangement_range removes every
    clip that touches the range, whole.) Automation lanes stay.

    Parameters:
    - track_index: The track
    - start_time, end_time: The span, in beats
    """
    return send(
        CommandName.CLEAR_ARRANGEMENT_RANGE,
        {"track_index": track_index, "start_time": start_time, "end_time": end_time},
    )


@tool()
def split_arrangement_clip(
    ctx: Context, track_index: int, clip_start: float, at: list[float]
) -> dict[str, Any]:
    """
    Split an Arrangement clip at one or more positions. The pieces keep the
    clip's content and loop, and play as the whole did.

    Parameters:
    - track_index: The track
    - clip_start: Where the clip starts, in beats (get_arrangement_clips)
    - at: Where to cut, in beats of the Arrangement
    """
    return send(
        CommandName.SPLIT_ARRANGEMENT_CLIP,
        {"track_index": track_index, "clip_start": clip_start, "at": at},
    )


@tool()
def trim_arrangement_clip(
    ctx: Context,
    track_index: int,
    clip_start: float,
    start_time: float | None = None,
    end_time: float | None = None,
) -> dict[str, Any]:
    """
    Shorten an Arrangement clip from its start, its end or both. What is left
    stays in time.

    Parameters:
    - track_index: The track
    - clip_start: Where the clip starts now, in beats
    - start_time: The new start, in beats (default: unchanged)
    - end_time: The new end, in beats (default: unchanged)
    """
    return send(
        CommandName.TRIM_ARRANGEMENT_CLIP,
        {
            "track_index": track_index,
            "clip_start": clip_start,
            "start_time": start_time,
            "end_time": end_time,
        },
    )


@tool()
def move_arrangement_clip(
    ctx: Context,
    track_index: int,
    clip_start: float,
    to: float,
    to_track_index: int | None = None,
    overwrite: bool = False,
) -> dict[str, Any]:
    """
    Move an Arrangement clip in time, or to another track of its kind. The
    track's automation doesn't move with it.

    Parameters:
    - track_index: The track the clip is on
    - clip_start: Where the clip starts now, in beats
    - to: Where it should start, in beats
    - to_track_index: The track to move it to (default: its own)
    - overwrite: Cut other clips that are there (default: refuse)
    """
    return send(
        CommandName.MOVE_ARRANGEMENT_CLIP,
        {
            "track_index": track_index,
            "clip_start": clip_start,
            "to": to,
            "to_track_index": to_track_index,
            "overwrite": overwrite,
        },
    )


@tool()
def get_cue_points(ctx: Context) -> dict[str, Any]:
    """List the arrangement's cue points (locators) with their name and beat time."""
    result = send(CommandName.GET_CUE_POINTS)
    return result


@tool()
def jump_to_next_cue(ctx: Context) -> str:
    """Move the playhead to the next cue point (locator)."""
    send(CommandName.JUMP_TO_NEXT_CUE)
    return "Jumped to next cue point"


@tool()
def jump_to_prev_cue(ctx: Context) -> str:
    """Move the playhead to the previous cue point (locator)."""
    send(CommandName.JUMP_TO_PREV_CUE)
    return "Jumped to previous cue point"


@tool()
def set_or_delete_cue(ctx: Context) -> str:
    """Toggle a cue point at the current playhead: add one, or delete the one there.

    To place a locator at a specific beat, use `create_locator` instead. Moving
    the playhead with `set_arrangement_time` and then calling this races: Live
    can still act at the old playhead position, marking the wrong spot or
    deleting a locator that was there.
    """
    result = send(CommandName.SET_OR_DELETE_CUE)
    return f"Toggled cue; now {result.get('cue_count', '?')} cue points"


@tool()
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
    params: dict[str, object] = {"time": time}
    if name is not None:
        params["name"] = name
    result = send(CommandName.CREATE_LOCATOR, params)
    verb = "Created" if result.get("created") else "Renamed existing"
    return f"{verb} locator {result.get('name')!r} at beat {result.get('time')}"


@tool()
def delete_locator(ctx: Context, time: float) -> str:
    """
    Delete the Arrangement locator at a beat (see get_cue_points). Refused
    when there is none there, and while playing, since the playhead moves.

    Parameters:
    - time: The locator's position in beats
    """
    result = send(CommandName.DELETE_LOCATOR, {"time": time})
    return f"Deleted locator {result.get('name')!r} at beat {result.get('time')}"


@tool()
def set_arrangement_clip_name(ctx: Context, track_index: int, clip_index: int, name: str) -> str:
    """
    Rename a clip in the Arrangement.

    Parameters:
    - track_index: The track holding the clip
    - clip_index: The clip's `index` in get_arrangement_clips (timeline order
      as Live reports it; re-read after adding or deleting Arrangement clips)
    - name: The new name
    """
    result = send(
        CommandName.SET_ARRANGEMENT_CLIP_NAME,
        {"track_index": track_index, "clip_index": clip_index, "name": name},
    )
    return (
        f"Renamed Arrangement clip {clip_index} on track {track_index} "
        f"(at beat {result.get('start_time')}) to {result.get('name')!r}"
    )
