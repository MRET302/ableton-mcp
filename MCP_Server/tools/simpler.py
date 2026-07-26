"""Simpler: sample loading, slicing, playback range and warping."""

import json

from mcp.server.fastmcp import Context

from ..app import mcp
from ..commands import CommandName
from ..connection import _send, logger
from ..live_enums import SimplerPlaybackMode, SlicingStyle, WarpMode


@mcp.tool()
def get_simpler_info(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Get info about a Simpler device: sample path/length, playback mode, and slices.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device on that track
    """
    try:
        result = _send(
            CommandName.GET_SIMPLER_INFO, {"track_index": track_index, "device_index": device_index}
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting Simpler info: {str(e)}")
        return f"Error getting Simpler info: {str(e)}"


@mcp.tool()
def set_simpler_playback_mode(
    ctx: Context, track_index: int, device_index: int, mode: SimplerPlaybackMode
) -> str:
    """
    Set a Simpler's playback mode.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - mode: 'classic' (sustain/loop), 'one-shot' (play to end), or 'slicing'
    """
    try:
        _send(
            CommandName.SET_SIMPLER_PLAYBACK_MODE,
            {"track_index": track_index, "device_index": device_index, "mode": mode.live_value},
        )
        return f"Set Simpler playback mode to {mode}"
    except Exception as e:
        logger.error(f"Error setting Simpler playback mode: {str(e)}")
        return f"Error setting Simpler playback mode: {str(e)}"


@mcp.tool()
def slice_sample(
    ctx: Context,
    track_index: int,
    device_index: int,
    style: SlicingStyle = SlicingStyle.TRANSIENT,
    region_count: int | None = None,
    sensitivity: float | None = None,
) -> str:
    """
    Put a Simpler into Slicing mode and configure how its sample is sliced.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - style: 'transient' (at detected onsets), 'beat' (on the grid),
      'region' (equal divisions), or 'manual' (only slices you add)
    - region_count: Number of regions (for 'region' style)
    - sensitivity: Transient sensitivity 0.0-1.0 (for 'transient' style)
    """
    try:
        result = _send(
            CommandName.SLICE_SAMPLE,
            {
                "track_index": track_index,
                "device_index": device_index,
                "style": style.live_value,
                "region_count": region_count,
                "sensitivity": sensitivity,
            },
        )
        return f"Sliced sample into {result.get('slice_count', '?')} slices"
    except Exception as e:
        logger.error(f"Error slicing sample: {str(e)}")
        return f"Error slicing sample: {str(e)}"


@mcp.tool()
def add_slice(ctx: Context, track_index: int, device_index: int, slice_time: int) -> str:
    """
    Add a manual slice marker to a Simpler's sample.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - slice_time: Slice position in sample time (samples from the start)
    """
    try:
        result = _send(
            CommandName.ADD_SLICE,
            {"track_index": track_index, "device_index": device_index, "slice_time": slice_time},
        )
        return f"Added slice; now {result.get('slice_count', '?')} slices"
    except Exception as e:
        logger.error(f"Error adding slice: {str(e)}")
        return f"Error adding slice: {str(e)}"


@mcp.tool()
def remove_slice(ctx: Context, track_index: int, device_index: int, slice_time: int) -> str:
    """
    Remove a slice marker from a Simpler's sample.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - slice_time: The sample-time position of the slice to remove
    """
    try:
        result = _send(
            CommandName.REMOVE_SLICE,
            {"track_index": track_index, "device_index": device_index, "slice_time": slice_time},
        )
        return f"Removed slice; now {result.get('slice_count', '?')} slices"
    except Exception as e:
        logger.error(f"Error removing slice: {str(e)}")
        return f"Error removing slice: {str(e)}"


@mcp.tool()
def clear_slices(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Clear all slice markers from a Simpler's sample.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    """
    try:
        _send(CommandName.CLEAR_SLICES, {"track_index": track_index, "device_index": device_index})
        return "Cleared all slices"
    except Exception as e:
        logger.error(f"Error clearing slices: {str(e)}")
        return f"Error clearing slices: {str(e)}"


@mcp.tool()
def set_sample_gain(ctx: Context, track_index: int, device_index: int, gain: float) -> str:
    """
    Set the gain of a Simpler's sample.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - gain: Normalized gain 0.0-1.0
    """
    try:
        result = _send(
            CommandName.SET_SAMPLE_GAIN,
            {"track_index": track_index, "device_index": device_index, "gain": gain},
        )
        return f"Set sample gain to {result.get('gain', gain):.3f}"
    except Exception as e:
        logger.error(f"Error setting sample gain: {str(e)}")
        return f"Error setting sample gain: {str(e)}"


@mcp.tool()
def set_simpler_sample_range(
    ctx: Context, track_index: int, device_index: int, start: int, end: int
) -> str:
    """
    Set a Simpler's sample start/end markers (in sample frames) so playback uses
    only the good part of the sample — avoids leading silence in Classic mode.

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - start: Start marker in sample frames
    - end: End marker in sample frames
    """
    try:
        result = _send(
            CommandName.SET_SIMPLER_SAMPLE_RANGE,
            {"track_index": track_index, "device_index": device_index, "start": start, "end": end},
        )
        return f"Set sample range to {result.get('start_marker', start)}-{result.get('end_marker', end)}"
    except Exception as e:
        logger.error(f"Error setting simpler sample range: {str(e)}")
        return f"Error setting simpler sample range: {str(e)}"


@mcp.tool()
def set_simpler_warp(
    ctx: Context,
    track_index: int,
    device_index: int,
    warping: bool = True,
    warp_mode: WarpMode | None = None,
) -> str:
    """
    Enable/disable warping on a Simpler's sample (and optionally set warp mode).

    Parameters:
    - track_index: The index of the track containing the Simpler
    - device_index: The index of the Simpler device
    - warping: True to warp, False for un-warped playback
    - warp_mode: Stretching algorithm — 'beats' for drums/rhythmic, 'tones' for
      monophonic pitched, 'texture' for pads, 'repitch' for tape-style pitch
      change, 'complex'/'complex pro' for full mixes. Omit to leave unchanged.
    """
    try:
        result = _send(
            CommandName.SET_SIMPLER_WARP,
            {
                "track_index": track_index,
                "device_index": device_index,
                "warping": warping,
                "warp_mode": None if warp_mode is None else warp_mode.live_value,
            },
        )
        return f"Set Simpler warping to {result.get('warping', warping)}"
    except Exception as e:
        logger.error(f"Error setting simpler warp: {str(e)}")
        return f"Error setting simpler warp: {str(e)}"


@mcp.tool()
def load_sample_to_device(
    ctx: Context, track_index: int, device_index: int, sample_uri: str
) -> str:
    """
    Load a sample from the browser into an existing device (e.g. into a Simpler),
    using Live's hotswap. Find sample URIs with get_browser_items_at_path (e.g.
    path 'samples/...').

    Parameters:
    - track_index: The index of the track containing the target device
    - device_index: The index of the device to load the sample into
    - sample_uri: The browser URI of the sample to load
    """
    try:
        result = _send(
            CommandName.LOAD_SAMPLE_TO_DEVICE,
            {"track_index": track_index, "device_index": device_index, "sample_uri": sample_uri},
        )
        return f"Loaded '{result.get('item_name', 'sample')}' into device {device_index}"
    except Exception as e:
        logger.error(f"Error loading sample to device: {str(e)}")
        return f"Error loading sample to device: {str(e)}"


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
        result = _send(
            CommandName.LOAD_BROWSER_ITEM, {"track_index": track_index, "item_uri": rack_uri}
        )

        if not result.get("loaded", False):
            return f"Failed to load drum rack with URI '{rack_uri}'"

        # Step 2: Get the drum kit items at the specified path
        kit_result = _send(CommandName.GET_BROWSER_ITEMS_AT_PATH, {"path": kit_path})

        if "error" in kit_result:
            return f"Loaded drum rack but failed to find drum kit: {kit_result.get('error')}"

        # Step 3: Find a loadable drum kit
        kit_items = kit_result.get("items", [])
        loadable_kits = [item for item in kit_items if item.get("is_loadable", False)]

        if not loadable_kits:
            return f"Loaded drum rack but no loadable drum kits found at '{kit_path}'"

        # Step 4: Load the first loadable kit
        kit_uri = loadable_kits[0].get("uri")
        _send(CommandName.LOAD_BROWSER_ITEM, {"track_index": track_index, "item_uri": kit_uri})

        return f"Loaded drum rack and kit '{loadable_kits[0].get('name')}' on track {track_index}"
    except Exception as e:
        logger.error(f"Error loading drum kit: {str(e)}")
        return f"Error loading drum kit: {str(e)}"
