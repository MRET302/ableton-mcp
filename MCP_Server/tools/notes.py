"""Reading and editing the MIDI notes inside a clip."""

import json

from mcp.server.fastmcp import Context

from ..app import mcp
from ..commands import CommandName
from ..connection import _send, logger
from ..schemas import ExtendedNoteDict, NoteDict


@mcp.tool()
def get_clip_notes(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Read the MIDI notes in a clip (pitch, start_time, duration, velocity, mute).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        result = _send(
            CommandName.GET_CLIP_NOTES, {"track_index": track_index, "clip_index": clip_index}
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting clip notes: {str(e)}")
        return f"Error getting clip notes: {str(e)}"


@mcp.tool()
def remove_clip_notes(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Remove all MIDI notes from a clip (leaving the clip in place).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        _send(CommandName.REMOVE_CLIP_NOTES, {"track_index": track_index, "clip_index": clip_index})
        return f"Cleared notes in clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error removing clip notes: {str(e)}")
        return f"Error removing clip notes: {str(e)}"


@mcp.tool()
def add_notes_to_clip(
    ctx: Context, track_index: int, clip_index: int, notes: list[NoteDict]
) -> str:
    """
    Add MIDI notes to a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    - notes: List of note dictionaries, each with pitch, start_time, duration, velocity, and mute
    """
    try:
        _send(
            CommandName.ADD_NOTES_TO_CLIP,
            {"track_index": track_index, "clip_index": clip_index, "notes": notes},
        )
        return f"Added {len(notes)} notes to clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error adding notes to clip: {str(e)}")
        return f"Error adding notes to clip: {str(e)}"


@mcp.tool()
def add_notes_extended(
    ctx: Context, track_index: int, clip_index: int, notes: list[ExtendedNoteDict]
) -> str:
    """
    Add MIDI notes with per-note probability and humanization.

    Unlike add_notes_to_clip, each note may include probability (0.0-1.0),
    velocity_deviation, and release_velocity. Notes are added to the existing
    clip content (not replaced).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - notes: List of notes with pitch, start_time, duration, velocity, and
      optional mute/probability/velocity_deviation/release_velocity
    """
    try:
        result = _send(
            CommandName.ADD_NOTES_EXTENDED,
            {"track_index": track_index, "clip_index": clip_index, "notes": notes},
        )
        return f"Added {result.get('note_count', len(notes))} notes (extended)"
    except Exception as e:
        logger.error(f"Error adding extended notes: {str(e)}")
        return f"Error adding extended notes: {str(e)}"


@mcp.tool()
def remove_notes_range(
    ctx: Context,
    track_index: int,
    clip_index: int,
    from_pitch: int = 0,
    pitch_span: int = 128,
    from_time: float = 0.0,
    time_span: float | None = None,
) -> str:
    """
    Remove MIDI notes within a pitch and time range (not the whole clip).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - from_pitch: Lowest MIDI pitch in the range (0-127)
    - pitch_span: Number of pitches from from_pitch (128 = all)
    - from_time: Start of the time range in beats
    - time_span: Length of the time range in beats (omit = to end of clip)
    """
    try:
        _send(
            CommandName.REMOVE_NOTES_RANGE,
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "from_pitch": from_pitch,
                "pitch_span": pitch_span,
                "from_time": from_time,
                "time_span": time_span,
            },
        )
        return f"Removed notes in range on clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error removing notes range: {str(e)}")
        return f"Error removing notes range: {str(e)}"


@mcp.tool()
def transpose_clip_notes(
    ctx: Context,
    track_index: int,
    clip_index: int,
    semitones: int,
    from_pitch: int = 0,
    pitch_span: int = 128,
    from_time: float = 0.0,
    time_span: float | None = None,
) -> str:
    """
    Transpose MIDI notes in a clip by a number of semitones. Restrict to a pitch
    and time range to transpose only a subset (e.g. fix one wrong note).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - semitones: Amount to transpose (negative = down)
    - from_pitch: Lowest MIDI pitch in the range to transpose (0-127)
    - pitch_span: Number of pitches from from_pitch (128 = all)
    - from_time: Start of the time range in beats
    - time_span: Length of the time range in beats (omit = to end of clip)
    """
    try:
        result = _send(
            CommandName.TRANSPOSE_CLIP_NOTES,
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "semitones": semitones,
                "from_pitch": from_pitch,
                "pitch_span": pitch_span,
                "from_time": from_time,
                "time_span": time_span,
            },
        )
        return f"Transposed {result.get('transposed', '?')} notes by {semitones:+d} semitones"
    except Exception as e:
        logger.error(f"Error transposing clip notes: {str(e)}")
        return f"Error transposing clip notes: {str(e)}"
