"""The rest of Live's API that matters for production: notes by id and by
region, automation housekeeping, scene and return-track management, split
stereo and the crossfader, rack macros and drum pads, Simpler's sample
tools, and Live's dialogs."""

from typing import Any, Literal

from mcp.server.mcpserver import Context
from mcp.types import ToolAnnotations

from ..addressing import TrackType, device_address
from ..app import tool
from ..commands import CommandName
from ..connection import send
from ..live_enums import GridQuantization, coerce

_DESTRUCTIVE = ToolAnnotations(
    read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False
)

# ── Notes ─────────────────────────────────────────────────────────────────


@tool()
def duplicate_notes(
    ctx: Context,
    track_index: int,
    clip_index: int,
    note_ids: list[int],
    destination_time: float | None = None,
    transpose: int = 0,
) -> dict[str, Any]:
    """
    Copy notes by id (from get_clip_notes), keeping every per-note setting.
    Returns the new notes' ids.

    - note_ids: The notes to copy
    - destination_time: Beat where the earliest copy starts; default right
      after the copied notes end
    - transpose: Semitones to shift the copies
    """
    return send(
        CommandName.DUPLICATE_NOTES,
        {
            "track_index": track_index,
            "clip_index": clip_index,
            "note_ids": note_ids,
            "destination_time": destination_time,
            "transpose": transpose,
        },
    )


@tool()
def remove_notes_by_id(
    ctx: Context, track_index: int, clip_index: int, note_ids: list[int]
) -> dict[str, Any]:
    """
    Delete specific notes by id (from get_clip_notes). Returns how many were
    removed and which ids were not in the clip.
    """
    return send(
        CommandName.REMOVE_NOTES_BY_ID,
        {"track_index": track_index, "clip_index": clip_index, "note_ids": note_ids},
    )


@tool()
def duplicate_clip_region(
    ctx: Context,
    track_index: int,
    clip_index: int,
    region_start: float,
    region_length: float,
    destination_time: float,
    pitch: int = -1,
    transpose: int = 0,
) -> dict[str, Any]:
    """
    Copy the notes in a time range of a MIDI clip to another time in it
    (Live's Duplicate Region), e.g. bar 1 onto bar 3. The clip grows if the
    copy lands past its end.

    - region_start, region_length: The range to copy, in beats
    - destination_time: Beat where the copy starts
    - pitch: Copy only this pitch; -1 copies all
    - transpose: Semitones to shift the copy
    """
    return send(
        CommandName.DUPLICATE_CLIP_REGION,
        {
            "track_index": track_index,
            "clip_index": clip_index,
            "region_start": region_start,
            "region_length": region_length,
            "destination_time": destination_time,
            "pitch": pitch,
            "transpose": transpose,
        },
    )


@tool()
def quantize_clip_pitch(
    ctx: Context,
    track_index: int,
    clip_index: int,
    pitch: int,
    quantization: GridQuantization = GridQuantization.SIXTEENTH,
    amount: float = 1.0,
) -> dict[str, Any]:
    """
    Quantize only the notes of one pitch (say, the hi-hat) to a grid, leaving
    the rest as played.

    - pitch: MIDI note to quantize
    - quantization: Grid: '1/16', '1/8', '1 bar', ...
    - amount: Strength 0.0-1.0
    """
    return send(
        CommandName.QUANTIZE_CLIP_PITCH,
        {
            "track_index": track_index,
            "clip_index": clip_index,
            "pitch": pitch,
            "grid": coerce(GridQuantization, quantization).live_value,
            "amount": amount,
        },
    )


# ── Automation ────────────────────────────────────────────────────────────


@tool()
def get_clip_envelopes(ctx: Context, track_index: int, clip_index: int) -> dict[str, Any]:
    """
    List which parameters a Session clip automates: each top-level device
    parameter (device_index, parameter_index, names) and the track's mixer
    (volume, pan, sends). Read one with get_clip_envelope.
    """
    return send(
        CommandName.GET_CLIP_ENVELOPES, {"track_index": track_index, "clip_index": clip_index}
    )


@tool()
def clear_all_clip_envelopes(ctx: Context, track_index: int, clip_index: int) -> dict[str, Any]:
    """Remove every automation envelope from a Session clip."""
    return send(
        CommandName.CLEAR_ALL_CLIP_ENVELOPES,
        {"track_index": track_index, "clip_index": clip_index},
    )


@tool()
def clear_clip_envelope_range(
    ctx: Context,
    track_index: int,
    clip_index: int,
    device_index: int,
    parameter_index: int,
    start_time: float,
    end_time: float,
) -> dict[str, Any]:
    """
    Delete the automation points of one parameter between two beats, keeping
    the rest of its envelope.
    """
    return send(
        CommandName.CLEAR_CLIP_ENVELOPE_RANGE,
        {
            "track_index": track_index,
            "clip_index": clip_index,
            "device_index": device_index,
            "parameter_index": parameter_index,
            "start_time": start_time,
            "end_time": end_time,
        },
    )


# ── Audio clips ───────────────────────────────────────────────────────────


@tool()
def set_clip_ram_mode(ctx: Context, track_index: int, clip_index: int, on: bool) -> dict[str, Any]:
    """Load an audio clip's sample into RAM (on) or stream it from disk (off)."""
    return send(
        CommandName.SET_CLIP_RAM_MODE,
        {"track_index": track_index, "clip_index": clip_index, "on": on},
    )


@tool()
def move_warp_marker(
    ctx: Context, track_index: int, clip_index: int, beat_time: float, distance: float
) -> dict[str, Any]:
    """
    Move the warp marker at beat_time by distance beats (negative is earlier),
    stretching the audio around it. get_clip_info lists the markers.
    """
    return send(
        CommandName.MOVE_WARP_MARKER,
        {
            "track_index": track_index,
            "clip_index": clip_index,
            "beat_time": beat_time,
            "distance": distance,
        },
    )


# ── Scenes and tracks ─────────────────────────────────────────────────────


@tool()
def duplicate_scene(ctx: Context, scene_index: int) -> dict[str, Any]:
    """Duplicate a scene with its clips; the copy goes right after it."""
    return send(CommandName.DUPLICATE_SCENE, {"scene_index": scene_index})


@tool()
def delete_return_track(ctx: Context, return_index: int) -> dict[str, Any]:
    """Delete a return track (its sends on every track go with it)."""
    return send(CommandName.DELETE_RETURN_TRACK, {"return_index": return_index})


@tool()
def set_track_panning(
    ctx: Context,
    track_index: int,
    mode: Literal["stereo", "split"] | None = None,
    left: float | None = None,
    right: float | None = None,
    track_type: TrackType = "track",
) -> dict[str, Any]:
    """
    Switch a track between normal and split-stereo panning, and set the two
    split pans. In split mode each channel has its own pan, -1 (left) to 1
    (right): left=-1, right=1 is full width, both 0 is mono.
    """
    return send(
        CommandName.SET_TRACK_PANNING,
        {
            "track_index": track_index,
            "mode": mode,
            "left": left,
            "right": right,
            "track_type": track_type,
        },
    )


@tool()
def set_crossfade_assign(
    ctx: Context,
    track_index: int,
    assign: Literal["A", "none", "B"],
    track_type: Literal["track", "return"] = "track",
) -> dict[str, Any]:
    """Assign a track to side A or B of the crossfader, or to neither."""
    return send(
        CommandName.SET_CROSSFADE_ASSIGN,
        {"track_index": track_index, "assign": assign, "track_type": track_type},
    )


@tool()
def set_master_mixer(
    ctx: Context, crossfader: float | None = None, cue_volume: float | None = None
) -> dict[str, Any]:
    """
    Set the crossfader (-1 = side A, 0 = center, 1 = side B) and/or the cue
    (preview) volume, 0.0-1.0 as the fader's own range. get_session_info
    reports both.
    """
    return send(CommandName.SET_MASTER_MIXER, {"crossfader": crossfader, "cue_volume": cue_volume})


# ── Racks ─────────────────────────────────────────────────────────────────


@tool()
def set_visible_macros(
    ctx: Context,
    track_index: int,
    device_index: int,
    count: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> dict[str, Any]:
    """Show this many macro knobs on a rack, 1 to 16."""
    return send(
        CommandName.SET_VISIBLE_MACROS,
        {
            "track_index": track_index,
            "device_index": device_index,
            "count": count,
            **device_address(track_type, device_path),
        },
    )


@tool()
def copy_drum_pad(
    ctx: Context,
    track_index: int,
    device_index: int,
    source_note: int,
    destination_note: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> dict[str, Any]:
    """
    Copy a Drum Rack pad (its sample and devices) onto another pad, by MIDI
    note: say, a snare on 38 onto 40 to make a layered variant.
    """
    return send(
        CommandName.COPY_DRUM_PAD,
        {
            "track_index": track_index,
            "device_index": device_index,
            "source_note": source_note,
            "destination_note": destination_note,
            **device_address(track_type, device_path),
        },
    )


# ── Simpler ───────────────────────────────────────────────────────────────


@tool()
def set_simpler_options(
    ctx: Context,
    track_index: int,
    device_index: int,
    voices: int | None = None,
    retrigger: bool | None = None,
    pitch_bend_range: int | None = None,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> dict[str, Any]:
    """
    Set a Simpler's polyphony (voices; 1 for a mono bass), retrigger, and pitch
    bend range in semitones (0 to 24).
    """
    return send(
        CommandName.SET_SIMPLER_OPTIONS,
        {
            "track_index": track_index,
            "device_index": device_index,
            "voices": voices,
            "retrigger": retrigger,
            "pitch_bend_range": pitch_bend_range,
            **device_address(track_type, device_path),
        },
    )


@tool(annotations=_DESTRUCTIVE)
def simpler_sample_action(
    ctx: Context,
    track_index: int,
    device_index: int,
    action: Literal["reverse", "crop", "warp_double", "warp_half", "warp_as", "reset_slices"],
    beats: float | None = None,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> dict[str, Any]:
    """
    Edit a Simpler's sample:
    - reverse: play it backwards (writes a reversed copy)
    - crop: keep only the part between the start and end markers
    - warp_double / warp_half: double or halve the warped tempo
    - warp_as: warp the region between the markers to `beats` beats
    - reset_slices: put edited slices back where Live found them
    Returns the Simpler's info after the change.
    """
    return send(
        CommandName.SIMPLER_SAMPLE_ACTION,
        {
            "track_index": track_index,
            "device_index": device_index,
            "action": action,
            "beats": beats,
            **device_address(track_type, device_path),
        },
    )


@tool()
def move_slice(
    ctx: Context,
    track_index: int,
    device_index: int,
    old_time: int,
    new_time: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> dict[str, Any]:
    """Move a Simpler slice point, in sample frames (get_simpler_info lists them)."""
    return send(
        CommandName.MOVE_SLICE,
        {
            "track_index": track_index,
            "device_index": device_index,
            "old_time": old_time,
            "new_time": new_time,
            **device_address(track_type, device_path),
        },
    )


@tool()
def set_sample_warp_settings(
    ctx: Context,
    track_index: int,
    device_index: int,
    beats_granulation_resolution: int | None = None,
    beats_transient_envelope: float | None = None,
    beats_transient_loop_mode: int | None = None,
    tones_grain_size: float | None = None,
    texture_grain_size: float | None = None,
    texture_flux: float | None = None,
    complex_pro_formants: float | None = None,
    complex_pro_envelope: float | None = None,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> dict[str, Any]:
    """
    Set a Simpler sample's warp-mode settings; each applies in its own mode
    (see get_simpler_info's warp_settings):
    - Beats: granulation resolution 0-6 (0 = 1 bar ... 6 = transients),
      transient envelope 0-100, transient loop mode 0 off, 1 forward,
      2 back-and-forth
    - Tones: grain size 12-100
    - Texture: grain size 2-263, flux 0-100
    - Complex Pro: formants 0-100, envelope 8-256
    """
    settings = {
        name: value
        for name, value in (
            ("beats_granulation_resolution", beats_granulation_resolution),
            ("beats_transient_envelope", beats_transient_envelope),
            ("beats_transient_loop_mode", beats_transient_loop_mode),
            ("tones_grain_size", tones_grain_size),
            ("texture_grain_size", texture_grain_size),
            ("texture_flux", texture_flux),
            ("complex_pro_formants", complex_pro_formants),
            ("complex_pro_envelope", complex_pro_envelope),
        )
        if value is not None
    }
    return send(
        CommandName.SET_SAMPLE_WARP_SETTINGS,
        {
            "track_index": track_index,
            "device_index": device_index,
            "settings": settings,
            **device_address(track_type, device_path),
        },
    )


# ── Live's dialogs ────────────────────────────────────────────────────────


@tool()
def get_dialog(ctx: Context) -> dict[str, Any]:
    """
    Whether Live shows a dialog (an error, a missing-files notice, a question),
    its text, and how many buttons it has. Check this when Live stops
    responding as expected.
    """
    return send(CommandName.GET_DIALOG)


@tool(annotations=_DESTRUCTIVE)
def press_dialog_button(ctx: Context, button_index: int) -> dict[str, Any]:
    """
    Press a button on Live's current dialog, by index (0 is usually the first
    button). Read it with get_dialog first: some dialogs discard work (say,
    "Don't Save"), so ask the user before pressing anything but an OK on a
    notice.
    """
    return send(CommandName.PRESS_DIALOG_BUTTON, {"button_index": button_index})
