"""Production features from Live 12's API: editing notes in place, take lanes,
scene capture and time signatures, Drum Rack chains, rack chains, the groove
pool and plug-in presets."""

from typing import Any

from mcp.server.mcpserver import Context

from ..addressing import TrackType, device_address
from ..app import tool
from ..commands import CommandName
from ..connection import send
from ..schemas import NoteChange

# ── Notes ─────────────────────────────────────────────────────────────────


@tool()
def modify_notes(
    ctx: Context, track_index: int, clip_index: int, changes: list[NoteChange]
) -> dict[str, Any]:
    """
    Change existing notes in place, keeping their ids and every setting you
    don't change. Removing and re-adding notes (remove_notes_range then
    add_notes_to_clip) loses probability, velocity deviation and release
    velocity; this doesn't.

    Get the note_id of each note from get_clip_notes first.

    Parameters:
    - track_index: The track containing the clip
    - clip_index: The clip's slot
    - changes: One entry per note: {"note_id": 12, "velocity": 90,
      "probability": 0.5, ...}. Any of pitch, start_time, duration, velocity,
      mute, probability, velocity_deviation, release_velocity.

    Returns how many notes changed and the ids Live did not find.
    """
    return send(
        CommandName.MODIFY_NOTES,
        {"track_index": track_index, "clip_index": clip_index, "changes": changes},
    )


# ── Take lanes ────────────────────────────────────────────────────────────


@tool()
def get_take_lanes(ctx: Context, track_index: int) -> dict[str, Any]:
    """
    List a track's take lanes (for comping) and the Arrangement clips on each.

    Parameters:
    - track_index: The track
    """
    return send(CommandName.GET_TAKE_LANES, {"track_index": track_index})


@tool()
def create_take_lane(ctx: Context, track_index: int, name: str | None = None) -> dict[str, Any]:
    """
    Add a take lane to a track, optionally naming it.

    Parameters:
    - track_index: The track
    - name: Optional name for the new lane
    """
    params: dict[str, Any] = {"track_index": track_index}
    if name is not None:
        params["name"] = name
    return send(CommandName.CREATE_TAKE_LANE, params)


@tool()
def create_take_lane_clip(
    ctx: Context,
    track_index: int,
    lane_index: int,
    start_time: float,
    length: float = 4.0,
    file_path: str | None = None,
) -> dict[str, Any]:
    """
    Create a clip on a take lane: an empty MIDI clip on a MIDI track, or an
    audio clip from a file on an audio track.

    Parameters:
    - track_index: The track
    - lane_index: The take lane (see get_take_lanes)
    - start_time: Where the clip starts, in beats
    - length: MIDI clip length in beats (ignored for audio)
    - file_path: Absolute path of an audio file, for an audio track
    """
    params: dict[str, Any] = {
        "track_index": track_index,
        "lane_index": lane_index,
        "start_time": start_time,
        "length": length,
    }
    if file_path is not None:
        params["file_path"] = file_path
    return send(CommandName.CREATE_TAKE_LANE_CLIP, params)


# ── Scenes ────────────────────────────────────────────────────────────────


@tool()
def capture_scene(ctx: Context) -> dict[str, Any]:
    """
    Capture the clips playing now into a new scene, inserted after the
    selected one (Live's Capture and Insert Scene).
    """
    return send(CommandName.CAPTURE_SCENE)


@tool()
def set_scene_time_signature(
    ctx: Context, scene_index: int, numerator: int | None = None, denominator: int = 4
) -> dict[str, Any]:
    """
    Give a scene its own time signature, applied when the scene launches, or
    remove it.

    Parameters:
    - scene_index: The scene
    - numerator: Beats per bar (1-99); None removes the scene's signature
    - denominator: Beat unit: 1, 2, 4, 8 or 16
    """
    return send(
        CommandName.SET_SCENE_TIME_SIGNATURE,
        {"scene_index": scene_index, "numerator": numerator, "denominator": denominator},
    )


# ── Racks ─────────────────────────────────────────────────────────────────


@tool()
def set_drum_chain(
    ctx: Context,
    track_index: int,
    device_index: int,
    chain_index: int,
    in_note: int | None = None,
    out_note: int | None = None,
    choke_group: int | None = None,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> dict[str, Any]:
    """
    Set a Drum Rack chain's receive note, play note or choke group. Choke
    groups make one sound cut another (an open hi-hat choked by the closed
    one).

    Parameters:
    - track_index: The track containing the Drum Rack
    - device_index: The Drum Rack
    - chain_index: The chain (see get_rack_chains)
    - in_note: MIDI note the chain responds to (0-127), or -1 for all notes
    - out_note: MIDI note it sends to its devices (0-127)
    - choke_group: 0 for none, 1-16 for a group
    - track_type: "track" (default), "return" or "master"
    - device_path: Optional nested device path; overrides device_index
    """
    params: dict[str, Any] = {
        "track_index": track_index,
        "device_index": device_index,
        "chain_index": chain_index,
        **device_address(track_type, device_path),
    }
    for key, value in (("in_note", in_note), ("out_note", out_note), ("choke_group", choke_group)):
        if value is not None:
            params[key] = value
    return send(CommandName.SET_DRUM_CHAIN, params)


@tool()
def insert_rack_chain(
    ctx: Context,
    track_index: int,
    device_index: int,
    index: int = -1,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> dict[str, Any]:
    """
    Add an empty chain to an Instrument, Audio Effect or MIDI Effect Rack.
    Then put devices in it with insert_device(chain_path=[rack, chain]).

    Parameters:
    - track_index: The track containing the rack
    - device_index: The rack
    - index: Where to insert the chain; -1 appends
    - track_type: "track" (default), "return" or "master"
    - device_path: Optional nested device path; overrides device_index
    """
    return send(
        CommandName.INSERT_RACK_CHAIN,
        {
            "track_index": track_index,
            "device_index": device_index,
            "index": index,
            **device_address(track_type, device_path),
        },
    )


# ── Groove pool ───────────────────────────────────────────────────────────


@tool()
def get_grooves(ctx: Context) -> dict[str, Any]:
    """
    List the grooves in the Set's groove pool with their amounts (timing,
    random, velocity, quantization), plus the global groove amount.
    """
    return send(CommandName.GET_GROOVES)


@tool()
def set_groove(
    ctx: Context,
    groove_index: int,
    timing_amount: float | None = None,
    random_amount: float | None = None,
    velocity_amount: float | None = None,
    quantization_amount: float | None = None,
) -> dict[str, Any]:
    """
    Change a groove in the groove pool. Amounts are percentages, as Live
    shows them: timing, random and quantization 0 to 100, velocity -100 to
    100. The reply has the values Live kept.

    Parameters:
    - groove_index: The groove (see get_grooves)
    - timing_amount, random_amount, velocity_amount, quantization_amount:
      The amounts to change; leave out the ones to keep
    """
    params: dict[str, Any] = {"groove_index": groove_index}
    for key, value in (
        ("timing_amount", timing_amount),
        ("random_amount", random_amount),
        ("velocity_amount", velocity_amount),
        ("quantization_amount", quantization_amount),
    ):
        if value is not None:
            params[key] = value
    return send(CommandName.SET_GROOVE, params)


@tool()
def set_clip_groove(
    ctx: Context, track_index: int, clip_index: int, groove_index: int | None
) -> dict[str, Any]:
    """
    Apply a groove from the groove pool to a Session clip, or remove it.

    Parameters:
    - track_index: The track containing the clip
    - clip_index: The clip's slot
    - groove_index: The groove (see get_grooves); None removes the clip's groove
    """
    return send(
        CommandName.SET_CLIP_GROOVE,
        {"track_index": track_index, "clip_index": clip_index, "groove_index": groove_index},
    )


# ── Sidechain ─────────────────────────────────────────────────────────────


@tool()
def get_device_sidechain(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> dict[str, Any]:
    """
    Show where a Compressor's sidechain listens, and the sources and channels
    it offers. Only Compressor exposes its sidechain routing to Live's API
    (12.4.16): Gate, Glue Compressor, Auto Filter, Multiband Dynamics and
    Roar are set by hand in Live, or keyed through a Compressor.

    Parameters:
    - track_index: The track containing the device
    - device_index: The device
    - track_type: "track" (default), "return" or "master"
    - device_path: Optional nested device path; overrides device_index
    """
    return send(
        CommandName.GET_DEVICE_SIDECHAIN,
        {
            "track_index": track_index,
            "device_index": device_index,
            **device_address(track_type, device_path),
        },
    )


@tool()
def set_device_sidechain(
    ctx: Context,
    track_index: int,
    device_index: int,
    source: str,
    channel: str | None = None,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> dict[str, Any]:
    """
    Feed a Compressor's sidechain from another track: the classic pumping
    compressor keyed by the kick. Only Compressor exposes its sidechain
    routing to Live's API (12.4.16); other devices answer "has no sidechain
    input". Choosing a source doesn't switch the sidechain on: also set the
    Compressor's "S/C On" parameter to 1.

    Parameters:
    - track_index: The track containing the device
    - device_index: The device
    - source: The source as Live names it, e.g. "1-Kick" or just "Kick"
      (a unique part of the name is enough), or "No Input"
    - channel: Optional tap point, e.g. "Post FX" or "Pre FX"
    - track_type: "track" (default), "return" or "master"
    - device_path: Optional nested device path; overrides device_index
    """
    params: dict[str, Any] = {
        "track_index": track_index,
        "device_index": device_index,
        "source": source,
        **device_address(track_type, device_path),
    }
    if channel is not None:
        params["channel"] = channel
    return send(CommandName.SET_DEVICE_SIDECHAIN, params)


# ── Plug-ins ──────────────────────────────────────────────────────────────


@tool()
def get_plugin_presets(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> dict[str, Any]:
    """
    List a VST/AU plug-in's own presets, the selected one, and whether its
    editor window is open.

    Parameters:
    - track_index: The track containing the plug-in
    - device_index: The plug-in device
    - track_type: "track" (default), "return" or "master"
    - device_path: Optional nested device path; overrides device_index
    """
    return send(
        CommandName.GET_PLUGIN_PRESETS,
        {
            "track_index": track_index,
            "device_index": device_index,
            **device_address(track_type, device_path),
        },
    )


@tool()
def set_plugin_preset(
    ctx: Context,
    track_index: int,
    device_index: int,
    preset_index: int | None = None,
    editor_open: bool | None = None,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> dict[str, Any]:
    """
    Select one of a plug-in's presets, and/or open or close its editor window.

    Parameters:
    - track_index: The track containing the plug-in
    - device_index: The plug-in device
    - preset_index: The preset (see get_plugin_presets)
    - editor_open: True opens the plug-in's window, False closes it
    - track_type: "track" (default), "return" or "master"
    - device_path: Optional nested device path; overrides device_index
    """
    params: dict[str, Any] = {
        "track_index": track_index,
        "device_index": device_index,
        **device_address(track_type, device_path),
    }
    if preset_index is not None:
        params["preset_index"] = preset_index
    if editor_open is not None:
        params["editor_open"] = editor_open
    return send(CommandName.SET_PLUGIN_PRESET, params)
