"""Simpler: sample loading, slicing, playback range and warping."""

import json

from mcp.server.mcpserver import Context

from ..addressing import TrackType, device_address
from ..app import mcp
from ..commands import CommandName
from ..connection import logger, send
from ..live_enums import SimplerPlaybackMode, SlicingStyle, WarpMode, coerce


@mcp.tool()
def get_simpler_info(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Get info about a Simpler device: sample path/length, playback mode, and slices.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device on that track
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    """
    try:
        result = send(
            CommandName.GET_SIMPLER_INFO,
            {
                "track_index": track_index,
                "device_index": device_index,
                **device_address(track_type, device_path),
            },
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting Simpler info: {e!s}")
        return f"Error getting Simpler info: {e!s}"


@mcp.tool()
def set_simpler_playback_mode(
    ctx: Context,
    track_index: int,
    device_index: int,
    mode: SimplerPlaybackMode,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Set a Simpler's playback mode.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    - mode: 'classic' (sustain/loop), 'one-shot' (play to end), or 'slicing'
    """
    try:
        send(
            CommandName.SET_SIMPLER_PLAYBACK_MODE,
            {
                "track_index": track_index,
                "device_index": device_index,
                "mode": coerce(SimplerPlaybackMode, mode).live_value,
                **device_address(track_type, device_path),
            },
        )
        return f"Set Simpler playback mode to {mode}"
    except Exception as e:
        logger.error(f"Error setting Simpler playback mode: {e!s}")
        return f"Error setting Simpler playback mode: {e!s}"


@mcp.tool()
def slice_sample(
    ctx: Context,
    track_index: int,
    device_index: int,
    style: SlicingStyle = SlicingStyle.TRANSIENT,
    region_count: int | None = None,
    sensitivity: float | None = None,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Put a Simpler into Slicing mode and configure how its sample is sliced.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    - style: 'transient' (at detected onsets), 'beat' (on the grid),
      'region' (equal divisions), or 'manual' (only slices you add)
    - region_count: Number of regions (for 'region' style)
    - sensitivity: Transient sensitivity 0.0-1.0 (for 'transient' style)
    """
    try:
        result = send(
            CommandName.SLICE_SAMPLE,
            {
                "track_index": track_index,
                "device_index": device_index,
                "style": coerce(SlicingStyle, style).live_value,
                "region_count": region_count,
                "sensitivity": sensitivity,
                **device_address(track_type, device_path),
            },
        )
        return f"Sliced sample into {result.get('slice_count', '?')} slices"
    except Exception as e:
        logger.error(f"Error slicing sample: {e!s}")
        return f"Error slicing sample: {e!s}"


@mcp.tool()
def add_slice(
    ctx: Context,
    track_index: int,
    device_index: int,
    slice_time: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Add a manual slice marker to a Simpler's sample.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    - slice_time: Slice position in sample time (samples from the start)
    """
    try:
        result = send(
            CommandName.ADD_SLICE,
            {
                "track_index": track_index,
                "device_index": device_index,
                "slice_time": slice_time,
                **device_address(track_type, device_path),
            },
        )
        return f"Added slice; now {result.get('slice_count', '?')} slices"
    except Exception as e:
        logger.error(f"Error adding slice: {e!s}")
        return f"Error adding slice: {e!s}"


@mcp.tool()
def remove_slice(
    ctx: Context,
    track_index: int,
    device_index: int,
    slice_time: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Remove a slice marker from a Simpler's sample.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    - slice_time: The sample-time position of the slice to remove
    """
    try:
        result = send(
            CommandName.REMOVE_SLICE,
            {
                "track_index": track_index,
                "device_index": device_index,
                "slice_time": slice_time,
                **device_address(track_type, device_path),
            },
        )
        return f"Removed slice; now {result.get('slice_count', '?')} slices"
    except Exception as e:
        logger.error(f"Error removing slice: {e!s}")
        return f"Error removing slice: {e!s}"


@mcp.tool()
def clear_slices(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Clear all slice markers from a Simpler's sample.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    """
    try:
        send(
            CommandName.CLEAR_SLICES,
            {
                "track_index": track_index,
                "device_index": device_index,
                **device_address(track_type, device_path),
            },
        )
        return "Cleared all slices"
    except Exception as e:
        logger.error(f"Error clearing slices: {e!s}")
        return f"Error clearing slices: {e!s}"


@mcp.tool()
def set_sample_gain(
    ctx: Context,
    track_index: int,
    device_index: int,
    gain: float,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Set the gain of a Simpler's sample.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    - gain: Normalized gain 0.0-1.0
    """
    try:
        result = send(
            CommandName.SET_SAMPLE_GAIN,
            {
                "track_index": track_index,
                "device_index": device_index,
                "gain": gain,
                **device_address(track_type, device_path),
            },
        )
        return f"Set sample gain to {result.get('gain', gain):.3f}"
    except Exception as e:
        logger.error(f"Error setting sample gain: {e!s}")
        return f"Error setting sample gain: {e!s}"


@mcp.tool()
def set_simpler_sample_range(
    ctx: Context,
    track_index: int,
    device_index: int,
    start: int,
    end: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Set a Simpler's sample start/end markers (in sample frames) so playback uses
    only the good part of the sample — avoids leading silence in Classic mode.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    - start: Start marker in sample frames
    - end: End marker in sample frames
    """
    try:
        result = send(
            CommandName.SET_SIMPLER_SAMPLE_RANGE,
            {
                "track_index": track_index,
                "device_index": device_index,
                "start": start,
                "end": end,
                **device_address(track_type, device_path),
            },
        )
        return f"Set sample range to {result.get('start_marker', start)}-{result.get('end_marker', end)}"
    except Exception as e:
        logger.error(f"Error setting simpler sample range: {e!s}")
        return f"Error setting simpler sample range: {e!s}"


@mcp.tool()
def set_simpler_warp(
    ctx: Context,
    track_index: int,
    device_index: int,
    warping: bool = True,
    warp_mode: WarpMode | None = None,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Enable/disable warping on a Simpler's sample (and optionally set warp mode).

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    - warping: True to warp, False for un-warped playback
    - warp_mode: Stretching algorithm — 'beats' for drums/rhythmic, 'tones' for
      monophonic pitched, 'texture' for pads, 'repitch' for tape-style pitch
      change, 'complex'/'complex pro' for full mixes. Omit to leave unchanged.
    """
    try:
        result = send(
            CommandName.SET_SIMPLER_WARP,
            {
                "track_index": track_index,
                "device_index": device_index,
                "warping": warping,
                "warp_mode": None if warp_mode is None else coerce(WarpMode, warp_mode).live_value,
                **device_address(track_type, device_path),
            },
        )
        return f"Set Simpler warping to {result.get('warping', warping)}"
    except Exception as e:
        logger.error(f"Error setting simpler warp: {e!s}")
        return f"Error setting simpler warp: {e!s}"


@mcp.tool()
def load_sample_to_device(
    ctx: Context,
    track_index: int,
    device_index: int,
    sample_uri: str,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Load a sample from the browser into an existing device (e.g. into a Simpler),
    using Live's hotswap. Find sample URIs with get_browser_items_at_path (e.g.
    path 'samples/...').

    Parameters:
    - track_index: The index of the track containing the target device
    - device_index: The index of the device to load the sample into
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    - sample_uri: The browser URI of the sample to load
    """
    try:
        result = send(
            CommandName.LOAD_SAMPLE_TO_DEVICE,
            {
                "track_index": track_index,
                "device_index": device_index,
                "sample_uri": sample_uri,
                **device_address(track_type, device_path),
            },
        )
        return f"Loaded '{result.get('item_name', 'sample')}' into device {device_index}"
    except Exception as e:
        logger.error(f"Error loading sample to device: {e!s}")
        return f"Error loading sample to device: {e!s}"


@mcp.tool()
def load_drum_kit(ctx: Context, track_index: int, rack_uri: str, kit_path: str) -> str:
    """
    Load a drum rack and then load a specific drum kit into it.

    Parameters:
    - track_index: The index of the track to load on
    - rack_uri: The URI of the drum rack to load (e.g., 'Drums/Drum Rack')
    - kit_path: Path to the drum kit inside the browser (e.g., 'drums/acoustic/kit1')
    """
    try:
        # Step 1: Load the drum rack
        result = send(
            CommandName.LOAD_BROWSER_ITEM, {"track_index": track_index, "item_uri": rack_uri}
        )

        if not result.get("loaded", False):
            return f"Failed to load drum rack with URI '{rack_uri}'"

        # Step 2: Get the drum kit items at the specified path
        kit_result = send(CommandName.GET_BROWSER_ITEMS_AT_PATH, {"path": kit_path})

        if "error" in kit_result:
            return f"Loaded drum rack but failed to find drum kit: {kit_result.get('error')}"

        # Step 3: Find a loadable drum kit
        kit_items = kit_result.get("items", [])
        loadable_kits = [item for item in kit_items if item.get("is_loadable", False)]

        if not loadable_kits:
            return f"Loaded drum rack but no loadable drum kits found at '{kit_path}'"

        # Step 4: Load the first loadable kit
        kit_uri = loadable_kits[0].get("uri")
        send(CommandName.LOAD_BROWSER_ITEM, {"track_index": track_index, "item_uri": kit_uri})

        return f"Loaded drum rack and kit '{loadable_kits[0].get('name')}' on track {track_index}"
    except Exception as e:
        logger.error(f"Error loading drum kit: {e!s}")
        return f"Error loading drum kit: {e!s}"


@mcp.tool()
def load_sample_file(
    ctx: Context,
    track_index: int,
    device_index: int,
    file_path: str,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Load an audio file from disk into a Simpler, replacing its sample. Unlike
    load_sample_to_device it needs no browser item: any WAV/AIFF/FLAC/MP3 path
    works, including a capture this server just recorded. Needs Live 12.4+.

    Parameters:
    - track_index: The track holding the Simpler
    - device_index: The Simpler's index (insert one with insert_device "Simpler")
    - file_path: Absolute path to the audio file
    - track_type: "track" (default), "return" or "master"
    - device_path: Optional nested device path; overrides device_index
    """
    try:
        result = send(
            CommandName.LOAD_SAMPLE_FILE,
            {
                "track_index": track_index,
                "device_index": device_index,
                "file_path": file_path,
                **device_address(track_type, device_path),
            },
        )
        return (
            f"Loaded {result.get('file_path')} into '{result.get('device')}' "
            f"({result.get('length')} samples at {result.get('sample_rate')} Hz)"
        )
    except Exception as e:
        logger.error(f"Error loading sample file: {e!s}")
        return f"Error loading sample file: {e!s}"
