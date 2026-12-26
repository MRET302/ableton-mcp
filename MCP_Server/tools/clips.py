"""Clip lifecycle and properties (not their notes — see :mod:`notes`)."""

from typing import Any, Literal

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

from ..app import tool
from ..commands import CommandName
from ..connection import send
from ..live_enums import (
    ClipLaunchQuantization,
    GridQuantization,
    LaunchMode,
    WarpMode,
    coerce,
    label_for,
)
from ..schemas import EnvelopePoint


@tool()
def create_clip(ctx: Context, track_index: int, clip_index: int, length: float = 4.0) -> str:
    """
    Create a new MIDI clip in the specified track and clip slot.

    Parameters:
    - track_index: The index of the track to create the clip in
    - clip_index: The index of the clip slot to create the clip in
    - length: The length of the clip in beats (default: 4.0)
    """
    send(
        CommandName.CREATE_CLIP,
        {"track_index": track_index, "clip_index": clip_index, "length": length},
    )
    return f"Created new clip at track {track_index}, slot {clip_index} with length {length} beats"


@tool()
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
    result = send(
        CommandName.CREATE_AUDIO_CLIP,
        {"track_index": track_index, "clip_index": clip_index, "path": path},
    )
    return f"Created audio clip '{result.get('name', 'clip')}' at track {track_index}, slot {clip_index} (length {result.get('length', '?')} beats)"


@tool()
def set_clip_name(ctx: Context, track_index: int, clip_index: int, name: str) -> str:
    """
    Set the name of a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    - name: The new name for the clip
    """
    send(
        CommandName.SET_CLIP_NAME,
        {"track_index": track_index, "clip_index": clip_index, "name": name},
    )
    return f"Renamed clip at track {track_index}, slot {clip_index} to '{name}'"


@tool()
def fire_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Start playing a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    """
    send(CommandName.FIRE_CLIP, {"track_index": track_index, "clip_index": clip_index})
    return f"Started playing clip at track {track_index}, slot {clip_index}"


@tool()
def stop_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Stop playing a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    """
    send(CommandName.STOP_CLIP, {"track_index": track_index, "clip_index": clip_index})
    return f"Stopped clip at track {track_index}, slot {clip_index}"


@tool()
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


@tool()
def duplicate_clip(ctx: Context, track_index: int, clip_index: int, target_clip_index: int) -> str:
    """
    Duplicate a Session clip into another clip slot on the same track.

    Parameters:
    - track_index: The index of the track
    - clip_index: The source clip slot index
    - target_clip_index: The destination clip slot index (will be overwritten)
    """
    send(
        CommandName.DUPLICATE_CLIP,
        {
            "track_index": track_index,
            "clip_index": clip_index,
            "target_clip_index": target_clip_index,
        },
    )
    return f"Duplicated clip {clip_index} -> {target_clip_index} on track {track_index}"


@tool()
def delete_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Delete the clip in a clip slot.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    send(CommandName.DELETE_CLIP, {"track_index": track_index, "clip_index": clip_index})
    return f"Deleted clip at track {track_index}, slot {clip_index}"


@tool()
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


@tool()
def set_clip_gain(ctx: Context, track_index: int, clip_index: int, gain: float) -> str:
    """
    Set an audio clip's gain.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - gain: Normalized gain 0.0-1.0
    """
    result = send(
        CommandName.SET_CLIP_GAIN,
        {"track_index": track_index, "clip_index": clip_index, "gain": gain},
    )
    return f"Set clip gain to {result.get('gain', gain):.3f}"


@tool()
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
    send(
        CommandName.SET_CLIP_PITCH,
        {"track_index": track_index, "clip_index": clip_index, "coarse": coarse, "fine": fine},
    )
    return f"Set clip pitch to {coarse:+d} st, {fine:+.0f} cents"


@tool()
def set_clip_warping(
    ctx: Context,
    track_index: int,
    clip_index: int,
    warping: bool = True,
    warp_mode: WarpMode | None = None,
) -> str:
    """
    Enable/disable warping on an audio clip, and optionally set its warp mode.

    Live doesn't play an unwarped clip's envelopes (it keeps them, and they
    play again once the clip is warped). To keep automation on a loop that
    is already at the song's tempo, warp it in 'repitch' mode: at a 1:1
    ratio that plays the file sample for sample.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - warping: True to warp, False for un-warped playback
    - warp_mode: 'beats' for drums/rhythmic, 'tones' for monophonic pitched,
      'texture' for pads, 'repitch' for tape-style (sample-exact at 1:1),
      'complex'/'complex pro' for full mixes. Omit to leave unchanged.
    """
    result = send(
        CommandName.SET_CLIP_WARPING,
        {
            "track_index": track_index,
            "clip_index": clip_index,
            "warping": warping,
            "warp_mode": None if warp_mode is None else coerce(WarpMode, warp_mode).live_value,
        },
    )
    mode = result.get("warp_mode")
    return f"Set clip warping to {result.get('warping', warping)}" + (
        f", warp mode {label_for(WarpMode, int(mode))}" if mode is not None else ""
    )


@tool()
def crop_clip(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Crop a clip to its loop/region (destructive on audio; trims MIDI).

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    send(CommandName.CROP_CLIP, {"track_index": track_index, "clip_index": clip_index})
    return f"Cropped clip at track {track_index}, slot {clip_index}"


@tool()
def duplicate_clip_loop(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Double a clip's loop length, copying its content (Live's "Duplicate Loop").

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    """
    result = send(
        CommandName.DUPLICATE_CLIP_LOOP, {"track_index": track_index, "clip_index": clip_index}
    )
    return f"Duplicated loop; new length {result.get('length', '?')} beats"


@tool()
def set_clip_color(ctx: Context, track_index: int, clip_index: int, color: int) -> str:
    """
    Set a clip's color.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - color: Color as a packed 0xRRGGBB integer
    """
    send(
        CommandName.SET_CLIP_COLOR,
        {"track_index": track_index, "clip_index": clip_index, "color": color},
    )
    return f"Set clip color to #{color & 0xFFFFFF:06X}"


@tool()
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
    send(
        CommandName.SET_CLIP_LAUNCH_QUANTIZATION,
        {
            "track_index": track_index,
            "clip_index": clip_index,
            "value": coerce(ClipLaunchQuantization, value).live_value,
        },
    )
    return f"Set clip launch quantization to {value}"


@tool()
def set_clip_launch_mode(ctx: Context, track_index: int, clip_index: int, value: LaunchMode) -> str:
    """
    Set how a clip responds to being launched.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - value: 'trigger' (play on press), 'gate' (play while held),
      'toggle' (press to start/stop), or 'repeat' (retrigger while held)
    """
    send(
        CommandName.SET_CLIP_LAUNCH_MODE,
        {
            "track_index": track_index,
            "clip_index": clip_index,
            "value": coerce(LaunchMode, value).live_value,
        },
    )
    return f"Set clip launch mode to {value}"


@tool()
def set_clip_legato(ctx: Context, track_index: int, clip_index: int, on: bool = True) -> str:
    """
    Enable/disable legato launch for a clip.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot
    - on: True to enable legato
    """
    send(
        CommandName.SET_CLIP_LEGATO,
        {"track_index": track_index, "clip_index": clip_index, "on": on},
    )
    return f"Set clip legato to {on}"


@tool()
def set_clip_envelope(
    ctx: Context,
    track_index: int,
    clip_index: int,
    points: list[EnvelopePoint],
    device_index: int | None = None,
    parameter_index: int | None = None,
    shape: Literal["step", "ramp"] = "step",
    mixer: str | None = None,
    parameter_name: str | None = None,
    device_path: list[int] | None = None,
) -> str:
    """
    Write a Session clip's automation envelope for a device or mixer parameter.

    Replaces any existing envelope for that parameter in the clip. With
    shape "step" each point's value holds until the next point's time; with
    "ramp" the value moves in a straight line between points (a sweep), or
    along a point's curve: [x1, y1, x2, y2], 0 to 1, a cubic Bezier over the
    segment that starts there ([0.36, 0, 0.64, 1] eases in and out). Two
    points at one time are a jump. Curves need Live 12.4.
    Values are the parameter's raw values (see get_device_parameters).

    Parameters:
    - track_index: The index of the track containing the clip and device
    - clip_index: The index of the clip slot
    - points: List of {time (beats), value, curve (optional)} breakpoints
    - device_index: The device on that track (top level)
    - parameter_index: The parameter to automate (see get_device_parameters)
    - shape: "step" (default) or "ramp"
    - mixer: "volume", "pan" or "send:N" instead of a device parameter
    - parameter_name: the parameter by name instead of parameter_index
    - device_path: a device inside racks, e.g. [0, 1, 2] (device, chain,
      device); replaces device_index
    """
    params: dict[str, object] = {
        "track_index": track_index,
        "clip_index": clip_index,
        "points": points,
        "shape": shape,
    }
    for key, value in (
        ("device_index", device_index),
        ("parameter_index", parameter_index),
        ("mixer", mixer),
        ("parameter_name", parameter_name),
        ("device_path", device_path),
    ):
        if value is not None:
            params[key] = value
    result = send(CommandName.SET_CLIP_ENVELOPE, params)
    said = f"Wrote {result.get('point_count', len(points))}-point envelope for '{result.get('parameter', '')}'"
    return f"{said}. {result['warning']}" if result.get("warning") else said


@tool()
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
    result = send(
        CommandName.SET_CLIP_TEMPO_ENVELOPE,
        {"track_index": track_index, "clip_index": clip_index, "points": points},
    )
    return (
        f"Wrote {result.get('point_count', 0)} tempo points to clip "
        f"{clip_index} on track {track_index} "
        f"(range {result.get('min')}-{result.get('max')} BPM)"
    )


@tool()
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


@tool()
def get_clip_info(ctx: Context, track_index: int, clip_index: int) -> dict[str, Any]:
    """
    Everything readable about one Session clip: length, loop and markers,
    launch mode and quantization, muted, color, the clip's scale (Live 12.4.15+;
    read-only here: writing it changes the Set's scale too, use set_scale), and
    for audio clips the file, warping, warp mode, gain, pitch and warp markers.

    Parameters:
    - track_index: The track
    - clip_index: The clip slot
    """
    result = send(CommandName.GET_CLIP_INFO, {"track_index": track_index, "clip_index": clip_index})
    return result


@tool()
def get_clip_envelope(
    ctx: Context, track_index: int, clip_index: int, device_index: int, parameter_index: int
) -> dict[str, Any]:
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
    result = send(
        CommandName.GET_CLIP_ENVELOPE,
        {
            "track_index": track_index,
            "clip_index": clip_index,
            "device_index": device_index,
            "parameter_index": parameter_index,
        },
    )
    return result


@tool()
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
    - sample_time: The position in the audio file to pin there, in seconds
      (the unit of the warp markers get_clip_info lists); omit to pin
      whatever currently plays at beat_time (warped clips only)
    """
    params: dict[str, Any] = {
        "track_index": track_index,
        "clip_index": clip_index,
        "beat_time": beat_time,
    }
    if sample_time is not None:
        params["sample_time"] = sample_time
    result = send(CommandName.ADD_WARP_MARKER, params)
    if not result.get("added"):
        raise ToolError(
            f"Live did not add a marker at beat {beat_time}. Markers: {result.get('warp_markers')}"
        )
    return f"Added a warp marker at beat {beat_time}. Markers: {result.get('warp_markers')}"


@tool()
def remove_warp_marker(ctx: Context, track_index: int, clip_index: int, beat_time: float) -> str:
    """
    Remove the warp marker at beat_time from an audio clip.

    Parameters:
    - track_index, clip_index: The audio clip
    - beat_time: The marker's beat time (see get_clip_info)
    """
    result = send(
        CommandName.REMOVE_WARP_MARKER,
        {"track_index": track_index, "clip_index": clip_index, "beat_time": beat_time},
    )
    if not result.get("removed"):
        raise ToolError(
            f"No warp marker removed at beat {beat_time}. Markers: {result.get('warp_markers')}"
        )
    return f"Removed the warp marker at beat {beat_time}. Markers: {result.get('warp_markers')}"


@tool()
def set_arrangement_clip_envelope(
    ctx: Context,
    track_index: int,
    clip_start: float,
    points: list[EnvelopePoint],
    device_index: int | None = None,
    parameter_index: int | None = None,
    mixer: str | None = None,
    shape: Literal["step", "ramp"] = "ramp",
) -> dict[str, Any]:
    """
    EXPERIMENTAL, DOES NOT WORK in Live 12.4.16. Kept for investigation;
    don't use it to make music. Live refuses automation envelopes on
    Arrangement clips ("Not a session clip or parameter belongs to another
    track"). Use write_arrangement_automation: it writes the track's lane.

    Intended behaviour: automate a clip already in the Arrangement.

    Parameters:
    - track_index: The track
    - clip_start: Where the Arrangement clip starts, in beats
    - points: {time, value} breakpoints; time is beats from the clip's
      start, value is in the parameter's own range
    - device_index, parameter_index: The device parameter to automate, or
    - mixer: "volume", "pan" or "send:N" instead
    - shape: "ramp" (default) or "step"
    """
    params: dict[str, Any] = {
        "track_index": track_index,
        "clip_start": clip_start,
        "points": points,
        "shape": shape,
    }
    if mixer is not None:
        params["mixer"] = mixer
    else:
        params["device_index"] = device_index
        params["parameter_index"] = parameter_index
    return send(CommandName.SET_ARRANGEMENT_CLIP_ENVELOPE, params)


@tool()
def convert_audio_to_midi(
    ctx: Context,
    track_index: int,
    clip_index: int,
    conversion: Literal["melody", "harmony", "drums"],
    arrangement: bool = False,
) -> dict[str, Any]:
    """
    Run Live's own Convert Melody / Harmony / Drums to New MIDI Track on an
    audio clip. Live analyses the audio and adds a new MIDI track holding a
    MIDI clip of the notes it found, with an instrument to play them. Each
    call adds another track.

    Parameters:
    - track_index: The audio track holding the clip
    - clip_index: The Session clip slot, or with arrangement=true the clip's
      `index` in get_arrangement_clips
    - conversion: "melody" (monophonic line, e.g. a vocal or lead), "harmony"
      (polyphonic, e.g. chords or piano) or "drums" (kick, snare and hats
      mapped to their pads)
    - arrangement: Address an Arrangement clip instead of a Session slot

    Returns the new track's index and name, where its clip is ("session"
    slot or "arrangement" index), the clip's notes_count, and the new track's
    devices. Refuses MIDI clips and audio Live can't convert. Not allowed
    inside a batch. Undo with undo (whether it is a single step is not yet
    verified).
    """
    return send(
        CommandName.CONVERT_AUDIO_TO_MIDI,
        {
            "track_index": track_index,
            "clip_index": clip_index,
            "conversion": conversion,
            "arrangement": arrangement,
        },
    )
