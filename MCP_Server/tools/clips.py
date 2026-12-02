"""Clip lifecycle and properties (not their notes — see :mod:`notes`)."""

import json
from typing import Any

from mcp.server.mcpserver import Context

from ..app import mcp
from ..commands import CommandName
from ..connection import logger, send
from ..live_enums import ClipLaunchQuantization, GridQuantization, LaunchMode, coerce
from ..schemas import EnvelopePoint


@mcp.tool()
def create_clip(ctx: Context, track_index: int, clip_index: int, length: float = 4.0) -> str:
    """
    Create a new MIDI clip in the specified track and clip slot.

    Parameters:
    - track_index: The index of the track to create the clip in
    - clip_index: The index of the clip slot to create the clip in
    - length: The length of the clip in beats (default: 4.0)
    """
    try:
        send(
            CommandName.CREATE_CLIP,
            {"track_index": track_index, "clip_index": clip_index, "length": length},
        )
        return (
            f"Created new clip at track {track_index}, slot {clip_index} with length {length} beats"
        )
    except Exception as e:
        logger.error(f"Error creating clip: {e!s}")
        return f"Error creating clip: {e!s}"


@mcp.tool()
def create_audio_clip(ctx: Context, track_index: int, clip_index: int, path: str) -> str:
    """
    Create a new audio clip in an audio track's clip slot by importing a file.

    Requires Ableton Live 12.0.5 or newer — the underlying
    ClipSlot.create_audio_clip Live API was introduced in 12.0.5 and is not
    available in earlier 12.0.x releases.

    Parameters:
    - track_index: The index of the audio track to create the clip in
    - clip_index: The index of the clip slot to create the clip in
    - path: Absolute path to a supported audio file (e.g. a .wav). The target
      track must be an audio track and the clip slot must be empty.
    """
    try:
        result = send(
            CommandName.CREATE_AUDIO_CLIP,
            {"track_index": track_index, "clip_index": clip_index, "path": path},
        )
        return f"Created audio clip '{result.get('name', 'clip')}' at track {track_index}, slot {clip_index} (length {result.get('length', '?')} beats)"
    except Exception as e:
        logger.error(f"Error creating audio clip: {e!s}")
        return f"Error creating audio clip: {e!s}"


@mcp.tool()
def set_clip_name(ctx: Context, track_index: int, clip_index: int, name: str) -> str:
    """
    Set the name of a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    - name: The new name for the clip
    """
    try:
        send(
            CommandName.SET_CLIP_NAME,
            {"track_index": track_index, "clip_index": clip_index, "name": name},
        )
        return f"Renamed clip at track {track_index}, slot {clip_index} to '{name}'"
    except Exception as e:
        logger.error(f"Error setting clip name: {e!s}")
        return f"Error setting clip name: {e!s}"


@mcp.tool()
def fire_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Start playing a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    """
    try:
        send(CommandName.FIRE_CLIP, {"track_index": track_index, "clip_index": clip_index})
        return f"Started playing clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error firing clip: {e!s}")
        return f"Error firing clip: {e!s}"


@mcp.tool()
def stop_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Stop playing a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    """
    try:
        send(CommandName.STOP_CLIP, {"track_index": track_index, "clip_index": clip_index})
        return f"Stopped clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error stopping clip: {e!s}")
        return f"Error stopping clip: {e!s}"


@mcp.tool()
def set_clip_loop(
    ctx: Context,
    track_index: int,
    clip_index: int,
    loop_start: float = 0.0,
    loop_end: float = 4.0,
    looping: bool = True,
) -> str:
    """
    Set a clip's loop region and enable/disable looping.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - loop_start: Loop start in beats
    - loop_end: Loop end in beats
    - looping: Whether the clip loops
    """
    try:
        result = send(
            CommandName.SET_CLIP_LOOP,
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "loop_start": loop_start,
                "loop_end": loop_end,
                "looping": looping,
            },
        )
        return (
            f"Clip loop: {result.get('loop_start')}..{result.get('loop_end')} beats, "
            f"looping={result.get('looping')}"
        )
    except Exception as e:
        logger.error(f"Error setting clip loop: {e!s}")
        return f"Error setting clip loop: {e!s}"


@mcp.tool()
def duplicate_clip(ctx: Context, track_index: int, clip_index: int, target_clip_index: int) -> str:
    """
    Duplicate a Session clip into another clip slot on the same track.

    Parameters:
    - track_index: The index of the track
    - clip_index: The source clip slot index
    - target_clip_index: The destination clip slot index (will be overwritten)
    """
    try:
        send(
            CommandName.DUPLICATE_CLIP,
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "target_clip_index": target_clip_index,
            },
        )
        return f"Duplicated clip {clip_index} -> {target_clip_index} on track {track_index}"
    except Exception as e:
        logger.error(f"Error duplicating clip: {e!s}")
        return f"Error duplicating clip: {e!s}"


@mcp.tool()
def delete_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Delete the clip in a clip slot.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        send(CommandName.DELETE_CLIP, {"track_index": track_index, "clip_index": clip_index})
        return f"Deleted clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error deleting clip: {e!s}")
        return f"Error deleting clip: {e!s}"


@mcp.tool()
def quantize_clip(
    ctx: Context,
    track_index: int,
    clip_index: int,
    quantization: GridQuantization = GridQuantization.SIXTEENTH,
    amount: float = 1.0,
) -> str:
    """
    Quantize the notes in a clip to a grid.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - quantization: Grid to snap to — '1/16', '1/8', '1 bar', ... (no triplets;
      Live's note grid has none)
    - amount: Quantize strength 0.0-1.0 (1.0 = full snap)
    """
    try:
        send(
            CommandName.QUANTIZE_CLIP,
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "quantization": coerce(GridQuantization, quantization).live_value,
                "amount": amount,
            },
        )
        return f"Quantized clip at track {track_index}, slot {clip_index} to {quantization}"
    except Exception as e:
        logger.error(f"Error quantizing clip: {e!s}")
        return f"Error quantizing clip: {e!s}"


@mcp.tool()
def set_clip_gain(ctx: Context, track_index: int, clip_index: int, gain: float) -> str:
    """
    Set an audio clip's gain.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - gain: Normalized gain 0.0-1.0
    """
    try:
        result = send(
            CommandName.SET_CLIP_GAIN,
            {"track_index": track_index, "clip_index": clip_index, "gain": gain},
        )
        return f"Set clip gain to {result.get('gain', gain):.3f}"
    except Exception as e:
        logger.error(f"Error setting clip gain: {e!s}")
        return f"Error setting clip gain: {e!s}"


@mcp.tool()
def set_clip_pitch(
    ctx: Context, track_index: int, clip_index: int, coarse: int = 0, fine: float = 0.0
) -> str:
    """
    Transpose a clip (audio clip pitch, or MIDI clip transposition).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - coarse: Semitones (e.g. -12 to +12)
    - fine: Cents fine-tune (-50.0 to 50.0)
    """
    try:
        send(
            CommandName.SET_CLIP_PITCH,
            {"track_index": track_index, "clip_index": clip_index, "coarse": coarse, "fine": fine},
        )
        return f"Set clip pitch to {coarse:+d} st, {fine:+.0f} cents"
    except Exception as e:
        logger.error(f"Error setting clip pitch: {e!s}")
        return f"Error setting clip pitch: {e!s}"


@mcp.tool()
def set_clip_warping(ctx: Context, track_index: int, clip_index: int, warping: bool = True) -> str:
    """
    Enable/disable warping on an audio clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - warping: True to warp, False for un-warped playback
    """
    try:
        send(
            CommandName.SET_CLIP_WARPING,
            {"track_index": track_index, "clip_index": clip_index, "warping": warping},
        )
        return f"Set clip warping to {warping}"
    except Exception as e:
        logger.error(f"Error setting clip warping: {e!s}")
        return f"Error setting clip warping: {e!s}"


@mcp.tool()
def crop_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Crop a clip to its loop/region (destructive on audio; trims MIDI).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        send(CommandName.CROP_CLIP, {"track_index": track_index, "clip_index": clip_index})
        return f"Cropped clip at track {track_index}, slot {clip_index}"
    except Exception as e:
        logger.error(f"Error cropping clip: {e!s}")
        return f"Error cropping clip: {e!s}"


@mcp.tool()
def duplicate_clip_loop(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Double a clip's loop length, copying its content (Live's "Duplicate Loop").

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    try:
        result = send(
            CommandName.DUPLICATE_CLIP_LOOP, {"track_index": track_index, "clip_index": clip_index}
        )
        return f"Duplicated loop; new length {result.get('length', '?')} beats"
    except Exception as e:
        logger.error(f"Error duplicating clip loop: {e!s}")
        return f"Error duplicating clip loop: {e!s}"


@mcp.tool()
def set_clip_color(ctx: Context, track_index: int, clip_index: int, color: int) -> str:
    """
    Set a clip's color.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - color: Color as a packed 0xRRGGBB integer
    """
    try:
        send(
            CommandName.SET_CLIP_COLOR,
            {"track_index": track_index, "clip_index": clip_index, "color": color},
        )
        return f"Set clip color to #{color & 0xFFFFFF:06X}"
    except Exception as e:
        logger.error(f"Error setting clip color: {e!s}")
        return f"Error setting clip color: {e!s}"


@mcp.tool()
def set_clip_launch_quantization(
    ctx: Context,
    track_index: int,
    clip_index: int,
    value: ClipLaunchQuantization = ClipLaunchQuantization.GLOBAL,
) -> str:
    """
    Set one clip's launch quantization, overriding the global setting.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - value: Grid for this clip, or 'global' to follow the song setting.
      Note this scale is NOT interchangeable with set_clip_trigger_quantization's
      — use the names and the difference is handled for you.
    """
    try:
        send(
            CommandName.SET_CLIP_LAUNCH_QUANTIZATION,
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "value": coerce(ClipLaunchQuantization, value).live_value,
            },
        )
        return f"Set clip launch quantization to {value}"
    except Exception as e:
        logger.error(f"Error setting clip launch quantization: {e!s}")
        return f"Error setting clip launch quantization: {e!s}"


@mcp.tool()
def set_clip_launch_mode(ctx: Context, track_index: int, clip_index: int, value: LaunchMode) -> str:
    """
    Set how a clip responds to being launched.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - value: 'trigger' (play on press), 'gate' (play while held),
      'toggle' (press to start/stop), or 'repeat' (retrigger while held)
    """
    try:
        send(
            CommandName.SET_CLIP_LAUNCH_MODE,
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "value": coerce(LaunchMode, value).live_value,
            },
        )
        return f"Set clip launch mode to {value}"
    except Exception as e:
        logger.error(f"Error setting clip launch mode: {e!s}")
        return f"Error setting clip launch mode: {e!s}"


@mcp.tool()
def set_clip_legato(ctx: Context, track_index: int, clip_index: int, on: bool = True) -> str:
    """
    Enable/disable legato launch for a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - on: True to enable legato
    """
    try:
        send(
            CommandName.SET_CLIP_LEGATO,
            {"track_index": track_index, "clip_index": clip_index, "on": on},
        )
        return f"Set clip legato to {on}"
    except Exception as e:
        logger.error(f"Error setting clip legato: {e!s}")
        return f"Error setting clip legato: {e!s}"


@mcp.tool()
def set_clip_envelope(
    ctx: Context,
    track_index: int,
    clip_index: int,
    device_index: int,
    parameter_index: int,
    points: list[EnvelopePoint],
) -> str:
    """
    Write a clip automation envelope for a device parameter (step breakpoints).

    Replaces any existing envelope for that parameter in the clip. Points are
    step segments: each point's value holds until the next point's time.

    Parameters:
    - track_index: The index of the track containing the clip and device
    - clip_index: The index of the clip slot
    - device_index: The index of the device on that track
    - parameter_index: The parameter to automate (see get_device_parameters)
    - points: List of {time (beats), value} breakpoints
    """
    try:
        result = send(
            CommandName.SET_CLIP_ENVELOPE,
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "device_index": device_index,
                "parameter_index": parameter_index,
                "points": points,
            },
        )
        return f"Wrote {result.get('point_count', len(points))}-point envelope for '{result.get('parameter', '')}'"
    except Exception as e:
        logger.error(f"Error setting clip envelope: {e!s}")
        return f"Error setting clip envelope: {e!s}"


@mcp.tool()
def set_clip_tempo_envelope(
    ctx: Context, track_index: int, clip_index: int, points: list[EnvelopePoint]
) -> str:
    """
    Automate SONG TEMPO over the length of a clip.

    Tempo looks like a plain song property, but the Main track's mixer device
    also exposes it as a real automatable parameter — so it can carry a clip
    envelope like any knob. Put this on an arrangement clip spanning the region
    whose tempo should move, and the clip drives the song tempo while it plays.

    Values are BPM. Points are written as steps between successive times (the
    same shape set_clip_envelope uses), so use enough points that a ramp sounds
    smooth rather than stepped.

    Parameters:
    - track_index: Track holding the clip that will carry the automation
    - clip_index: The clip slot index
    - points: [{"time": beats_from_clip_start, "value": bpm}, ...]
    """
    try:
        result = send(
            CommandName.SET_CLIP_TEMPO_ENVELOPE,
            {"track_index": track_index, "clip_index": clip_index, "points": points},
        )
        return (
            f"Wrote {result.get('point_count', 0)} tempo points to clip "
            f"{clip_index} on track {track_index} "
            f"(range {result.get('min')}-{result.get('max')} BPM)"
        )
    except Exception as e:
        logger.error(f"Error setting clip tempo envelope: {e!s}")
        return f"Error setting clip tempo envelope: {e!s}"


@mcp.tool()
def clear_clip_envelope(
    ctx: Context, track_index: int, clip_index: int, device_index: int, parameter_index: int
) -> str:
    """
    Clear a clip's automation envelope for a device parameter.

    Parameters:
    - track_index: The index of the track containing the clip and device
    - clip_index: The index of the clip slot
    - device_index: The index of the device
    - parameter_index: The parameter whose envelope to clear
    """
    try:
        send(
            CommandName.CLEAR_CLIP_ENVELOPE,
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "device_index": device_index,
                "parameter_index": parameter_index,
            },
        )
        return "Cleared clip envelope"
    except Exception as e:
        logger.error(f"Error clearing clip envelope: {e!s}")
        return f"Error clearing clip envelope: {e!s}"


@mcp.tool()
def get_clip_info(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Everything readable about one Session clip: length, loop and markers,
    launch mode and quantization, muted, color, the clip's scale (Live 12.4.15+;
    read-only here: writing it changes the Set's scale too, use set_scale), and
    for audio clips the file, warping, warp mode, gain, pitch and warp markers.

    Parameters:
    - track_index: The track
    - clip_index: The clip slot
    """
    try:
        result = send(
            CommandName.GET_CLIP_INFO, {"track_index": track_index, "clip_index": clip_index}
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting clip info: {e!s}")
        return f"Error getting clip info: {e!s}"


@mcp.tool()
def get_clip_envelope(
    ctx: Context, track_index: int, clip_index: int, device_index: int, parameter_index: int
) -> str:
    """
    Read a clip's automation for one device parameter as breakpoints (time in
    beats, value in the parameter's own range, and its display value). The
    reading counterpart of set_clip_envelope; two breakpoints at the same time
    are a jump.

    Parameters:
    - track_index, clip_index: The clip
    - device_index: The device on the track (see get_track_info)
    - parameter_index: The parameter (see get_device_parameters)
    """
    try:
        result = send(
            CommandName.GET_CLIP_ENVELOPE,
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "device_index": device_index,
                "parameter_index": parameter_index,
            },
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error reading clip envelope: {e!s}")
        return f"Error reading clip envelope: {e!s}"


@mcp.tool()
def add_warp_marker(
    ctx: Context,
    track_index: int,
    clip_index: int,
    beat_time: float,
    sample_time: float | None = None,
) -> str:
    """
    Add a warp marker to an audio clip (see get_clip_info for existing ones).

    Parameters:
    - track_index, clip_index: The audio clip
    - beat_time: Where the marker sits, in beats from the clip start
    - sample_time: The position in the audio to pin there, in Live's sample
      time (the unit of the warp markers get_clip_info lists); omit to pin
      whatever currently plays at beat_time (warped clips only)
    """
    try:
        params: dict[str, Any] = {
            "track_index": track_index,
            "clip_index": clip_index,
            "beat_time": beat_time,
        }
        if sample_time is not None:
            params["sample_time"] = sample_time
        result = send(CommandName.ADD_WARP_MARKER, params)
        if not result.get("added"):
            return f"Live did not add a marker at beat {beat_time}. Markers: {result.get('warp_markers')}"
        return f"Added a warp marker at beat {beat_time}. Markers: {result.get('warp_markers')}"
    except Exception as e:
        logger.error(f"Error adding warp marker: {e!s}")
        return f"Error adding warp marker: {e!s}"


@mcp.tool()
def remove_warp_marker(ctx: Context, track_index: int, clip_index: int, beat_time: float) -> str:
    """
    Remove the warp marker at beat_time from an audio clip.

    Parameters:
    - track_index, clip_index: The audio clip
    - beat_time: The marker's beat time (see get_clip_info)
    """
    try:
        result = send(
            CommandName.REMOVE_WARP_MARKER,
            {"track_index": track_index, "clip_index": clip_index, "beat_time": beat_time},
        )
        if not result.get("removed"):
            return (
                f"No warp marker removed at beat {beat_time}. Markers: {result.get('warp_markers')}"
            )
        return f"Removed the warp marker at beat {beat_time}. Markers: {result.get('warp_markers')}"
    except Exception as e:
        logger.error(f"Error removing warp marker: {e!s}")
        return f"Error removing warp marker: {e!s}"
