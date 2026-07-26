"""Devices, their parameters, and rack/drum-rack chains."""

import json

from mcp.server.fastmcp import Context

from ..app import mcp
from ..commands import CommandName
from ..connection import confirm_toggle as _confirm
from ..connection import logger, send


@mcp.tool()
def get_device_parameters(ctx: Context, track_index: int, device_index: int) -> str:
    """
    List all automatable parameters (knobs) of a device, with current/min/max values.

    Use this to discover parameter indices and names before calling
    set_device_parameter / set_device_parameter_by_name.

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device on that track (see get_track_info)
    """
    try:
        result = send(
            CommandName.GET_DEVICE_PARAMETERS,
            {"track_index": track_index, "device_index": device_index},
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting device parameters: {str(e)}")
        return f"Error getting device parameters: {str(e)}"


@mcp.tool()
def set_device_parameter(
    ctx: Context, track_index: int, device_index: int, parameter_index: int, value: float
) -> str:
    """
    Set a device parameter (knob) by its index.

    Values must be within the parameter's own min..max range (see
    get_device_parameters). For on/off style params, parameter index 0 is
    usually the device on/off switch (0 or 1).

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device on that track
    - parameter_index: The index of the parameter (see get_device_parameters)
    - value: The new value, within the parameter's min..max range
    """
    try:
        result = send(
            CommandName.SET_DEVICE_PARAMETER,
            {
                "track_index": track_index,
                "device_index": device_index,
                "parameter_index": parameter_index,
                "value": value,
            },
        )
        return (
            f"Set '{result.get('name', 'parameter')}' to {result.get('value', value)} "
            f"({result.get('display_value', '')})"
        )
    except Exception as e:
        logger.error(f"Error setting device parameter: {str(e)}")
        return f"Error setting device parameter: {str(e)}"


@mcp.tool()
def set_device_parameter_by_name(
    ctx: Context, track_index: int, device_index: int, parameter_name: str, value: float
) -> str:
    """
    Set a device parameter (knob) by its name (e.g. 'Filter Freq', 'Dry/Wet').

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device on that track
    - parameter_name: The exact parameter name (see get_device_parameters)
    - value: The new value, within the parameter's min..max range
    """
    try:
        result = send(
            CommandName.SET_DEVICE_PARAMETER_BY_NAME,
            {
                "track_index": track_index,
                "device_index": device_index,
                "parameter_name": parameter_name,
                "value": value,
            },
        )
        return (
            f"Set '{result.get('name', parameter_name)}' to {result.get('value', value)} "
            f"({result.get('display_value', '')})"
        )
    except Exception as e:
        logger.error(f"Error setting device parameter by name: {str(e)}")
        return f"Error setting device parameter by name: {str(e)}"


@mcp.tool()
def delete_device(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Delete a device from a track.

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device to delete
    """
    try:
        result = send(
            CommandName.DELETE_DEVICE, {"track_index": track_index, "device_index": device_index}
        )
        return f"Deleted device '{result.get('deleted_device', '')}' from track {track_index}"
    except Exception as e:
        logger.error(f"Error deleting device: {str(e)}")
        return f"Error deleting device: {str(e)}"


@mcp.tool()
def load_instrument_or_effect(ctx: Context, track_index: int, uri: str) -> str:
    """
    Load an instrument or effect onto a track using its URI.

    Parameters:
    - track_index: The index of the track to load the instrument on
    - uri: The URI of the instrument or effect to load (e.g., 'query:Synths#Instrument%20Rack:Bass:FileId_5116')
    """
    try:
        result = send(CommandName.LOAD_BROWSER_ITEM, {"track_index": track_index, "item_uri": uri})

        # Check if the instrument was loaded successfully
        if result.get("loaded", False):
            new_devices = result.get("new_devices", [])
            if new_devices:
                return f"Loaded instrument with URI '{uri}' on track {track_index}. New devices: {', '.join(new_devices)}"
            else:
                devices = result.get("devices_after", [])
                return f"Loaded instrument with URI '{uri}' on track {track_index}. Devices on track: {', '.join(devices)}"
        else:
            return f"Failed to load instrument with URI '{uri}'"
    except Exception as e:
        logger.error(f"Error loading instrument by URI: {str(e)}")
        return f"Error loading instrument by URI: {str(e)}"


@mcp.tool()
def get_rack_chains(ctx: Context, track_index: int, device_index: int) -> str:
    """
    List the chains of an Instrument/Audio/Drum Rack (name, mute, solo, color).

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device on that track
    """
    try:
        result = send(
            CommandName.GET_RACK_CHAINS, {"track_index": track_index, "device_index": device_index}
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting rack chains: {str(e)}")
        return f"Error getting rack chains: {str(e)}"


@mcp.tool()
def get_drum_pads(ctx: Context, track_index: int, device_index: int) -> str:
    """
    List the active pads of a Drum Rack (MIDI note, name, mute, solo).

    Parameters:
    - track_index: The index of the track containing the drum rack
    - device_index: The index of the drum rack device on that track
    """
    try:
        result = send(
            CommandName.GET_DRUM_PADS, {"track_index": track_index, "device_index": device_index}
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting drum pads: {str(e)}")
        return f"Error getting drum pads: {str(e)}"


@mcp.tool()
def set_chain_mute(
    ctx: Context, track_index: int, device_index: int, chain_index: int, mute: bool = True
) -> str:
    """
    Mute/unmute a chain within a rack.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - chain_index: The index of the chain (see get_rack_chains)
    - mute: True to mute, False to unmute
    """
    try:
        result = send(
            CommandName.SET_CHAIN_MUTE,
            {
                "track_index": track_index,
                "device_index": device_index,
                "chain_index": chain_index,
                "mute": mute,
            },
        )
        return _confirm(result, "mute", mute, f"chain {chain_index}", "Muted", "Unmuted")
    except Exception as e:
        logger.error(f"Error setting chain mute: {str(e)}")
        return f"Error setting chain mute: {str(e)}"


@mcp.tool()
def set_chain_solo(
    ctx: Context, track_index: int, device_index: int, chain_index: int, solo: bool = True
) -> str:
    """
    Solo/unsolo a chain within a rack.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - chain_index: The index of the chain (see get_rack_chains)
    - solo: True to solo, False to unsolo
    """
    try:
        result = send(
            CommandName.SET_CHAIN_SOLO,
            {
                "track_index": track_index,
                "device_index": device_index,
                "chain_index": chain_index,
                "solo": solo,
            },
        )
        return _confirm(result, "solo", solo, f"chain {chain_index}", "Soloed", "Unsoloed")
    except Exception as e:
        logger.error(f"Error setting chain solo: {str(e)}")
        return f"Error setting chain solo: {str(e)}"


@mcp.tool()
def set_chain_name(
    ctx: Context, track_index: int, device_index: int, chain_index: int, name: str
) -> str:
    """
    Rename a chain within a rack.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - chain_index: The index of the chain
    - name: The new chain name
    """
    try:
        send(
            CommandName.SET_CHAIN_NAME,
            {
                "track_index": track_index,
                "device_index": device_index,
                "chain_index": chain_index,
                "name": name,
            },
        )
        return f"Renamed chain {chain_index} to '{name}'"
    except Exception as e:
        logger.error(f"Error setting chain name: {str(e)}")
        return f"Error setting chain name: {str(e)}"


@mcp.tool()
def set_chain_color(
    ctx: Context, track_index: int, device_index: int, chain_index: int, color: int
) -> str:
    """
    Set a chain's color.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - chain_index: The index of the chain
    - color: Color as a packed 0xRRGGBB integer
    """
    try:
        send(
            CommandName.SET_CHAIN_COLOR,
            {
                "track_index": track_index,
                "device_index": device_index,
                "chain_index": chain_index,
                "color": color,
            },
        )
        return f"Set chain {chain_index} color"
    except Exception as e:
        logger.error(f"Error setting chain color: {str(e)}")
        return f"Error setting chain color: {str(e)}"


@mcp.tool()
def set_chain_volume(
    ctx: Context, track_index: int, device_index: int, chain_index: int, value: float
) -> str:
    """
    Set a chain's volume (its internal mixer level).

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - chain_index: The index of the chain
    - value: Normalized volume 0.0-1.0
    """
    try:
        result = send(
            CommandName.SET_CHAIN_VOLUME,
            {
                "track_index": track_index,
                "device_index": device_index,
                "chain_index": chain_index,
                "value": value,
            },
        )
        return f"Set chain {chain_index} volume to {result.get('volume', value):.3f}"
    except Exception as e:
        logger.error(f"Error setting chain volume: {str(e)}")
        return f"Error setting chain volume: {str(e)}"


@mcp.tool()
def set_chain_pan(
    ctx: Context, track_index: int, device_index: int, chain_index: int, pan: float
) -> str:
    """
    Set a chain's pan.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - chain_index: The index of the chain
    - pan: Pan from -1.0 (left) to 1.0 (right)
    """
    try:
        result = send(
            CommandName.SET_CHAIN_PAN,
            {
                "track_index": track_index,
                "device_index": device_index,
                "chain_index": chain_index,
                "pan": pan,
            },
        )
        return f"Set chain {chain_index} pan to {result.get('panning', pan):.3f}"
    except Exception as e:
        logger.error(f"Error setting chain pan: {str(e)}")
        return f"Error setting chain pan: {str(e)}"


@mcp.tool()
def set_drum_pad_mute(
    ctx: Context, track_index: int, device_index: int, pad_note: int, mute: bool = True
) -> str:
    """
    Mute/unmute a Drum Rack pad by its MIDI note.

    Parameters:
    - track_index: The index of the track containing the drum rack
    - device_index: The index of the drum rack device
    - pad_note: The pad's MIDI note (e.g. 36 = C1, the classic kick pad)
    - mute: True to mute, False to unmute
    """
    try:
        result = send(
            CommandName.SET_DRUM_PAD_MUTE,
            {
                "track_index": track_index,
                "device_index": device_index,
                "pad_note": pad_note,
                "mute": mute,
            },
        )
        subject = f"pad '{result.get('name', pad_note)}'"
        return _confirm(result, "mute", mute, subject, "Muted", "Unmuted")
    except Exception as e:
        logger.error(f"Error setting drum pad mute: {str(e)}")
        return f"Error setting drum pad mute: {str(e)}"


@mcp.tool()
def set_drum_pad_solo(
    ctx: Context, track_index: int, device_index: int, pad_note: int, solo: bool = True
) -> str:
    """
    Solo/unsolo a Drum Rack pad by its MIDI note.

    Parameters:
    - track_index: The index of the track containing the drum rack
    - device_index: The index of the drum rack device
    - pad_note: The pad's MIDI note (e.g. 36 = C1)
    - solo: True to solo, False to unsolo
    """
    try:
        result = send(
            CommandName.SET_DRUM_PAD_SOLO,
            {
                "track_index": track_index,
                "device_index": device_index,
                "pad_note": pad_note,
                "solo": solo,
            },
        )
        subject = f"pad '{result.get('name', pad_note)}'"
        return _confirm(result, "solo", solo, subject, "Soloed", "Unsoloed")
    except Exception as e:
        logger.error(f"Error setting drum pad solo: {str(e)}")
        return f"Error setting drum pad solo: {str(e)}"


@mcp.tool()
def randomize_macros(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Randomize the macro knobs of a rack (great for quick sound-design variations).

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    """
    try:
        send(
            CommandName.RANDOMIZE_MACROS, {"track_index": track_index, "device_index": device_index}
        )
        return f"Randomized macros of device {device_index} on track {track_index}"
    except Exception as e:
        logger.error(f"Error randomizing macros: {str(e)}")
        return f"Error randomizing macros: {str(e)}"


@mcp.tool()
def get_variations(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Get a rack's macro-variation count and currently selected variation.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    """
    try:
        result = send(
            CommandName.GET_VARIATIONS, {"track_index": track_index, "device_index": device_index}
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting variations: {str(e)}")
        return f"Error getting variations: {str(e)}"


@mcp.tool()
def store_variation(ctx: Context, track_index: int, device_index: int) -> str:
    """
    Store the rack's current macro values as a new variation (snapshot).

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    """
    try:
        result = send(
            CommandName.STORE_VARIATION, {"track_index": track_index, "device_index": device_index}
        )
        return f"Stored variation; now {result.get('variation_count', '?')} variations"
    except Exception as e:
        logger.error(f"Error storing variation: {str(e)}")
        return f"Error storing variation: {str(e)}"


@mcp.tool()
def recall_variation(
    ctx: Context, track_index: int, device_index: int, variation_index: int
) -> str:
    """
    Recall a stored rack macro variation.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - variation_index: The variation to recall (see get_variations)
    """
    try:
        send(
            CommandName.RECALL_VARIATION,
            {
                "track_index": track_index,
                "device_index": device_index,
                "variation_index": variation_index,
            },
        )
        return f"Recalled variation {variation_index}"
    except Exception as e:
        logger.error(f"Error recalling variation: {str(e)}")
        return f"Error recalling variation: {str(e)}"


@mcp.tool()
def delete_variation(
    ctx: Context, track_index: int, device_index: int, variation_index: int
) -> str:
    """
    Delete a stored rack macro variation.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - variation_index: The variation to delete
    """
    try:
        send(
            CommandName.DELETE_VARIATION,
            {
                "track_index": track_index,
                "device_index": device_index,
                "variation_index": variation_index,
            },
        )
        return f"Deleted variation {variation_index}"
    except Exception as e:
        logger.error(f"Error deleting variation: {str(e)}")
        return f"Error deleting variation: {str(e)}"
