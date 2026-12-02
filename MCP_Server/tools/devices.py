"""Devices, their parameters, and rack/drum-rack chains."""

import json
import re
from typing import Any

from mcp.server.mcpserver import Context

from ..addressing import TrackType, device_address
from ..app import mcp
from ..commands import CommandName
from ..connection import confirm_toggle as _confirm
from ..connection import logger, send


@mcp.tool()
def get_device_parameters(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    List all automatable parameters (knobs) of a device, with current/min/max values.

    Use this to discover parameter indices and names before calling
    set_device_parameter / set_device_parameter_by_name.

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device on that track (see get_track_info)
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    """
    try:
        result = send(
            CommandName.GET_DEVICE_PARAMETERS,
            {
                "track_index": track_index,
                "device_index": device_index,
                **device_address(track_type, device_path),
            },
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting device parameters: {e!s}")
        return f"Error getting device parameters: {e!s}"


@mcp.tool()
def set_device_parameter(
    ctx: Context,
    track_index: int,
    device_index: int,
    parameter_index: int,
    value: float,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Set a device parameter (knob) by its index.

    Values must be within the parameter's own min..max range (see
    get_device_parameters). For on/off style params, parameter index 0 is
    usually the device on/off switch (0 or 1).

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device on that track
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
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
                **device_address(track_type, device_path),
            },
        )
        return (
            f"Set '{result.get('name', 'parameter')}' to {result.get('value', value)} "
            f"({result.get('display_value', '')})"
        )
    except Exception as e:
        logger.error(f"Error setting device parameter: {e!s}")
        return f"Error setting device parameter: {e!s}"


def _device_parameters(
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> list[dict[str, Any]]:
    result = send(
        CommandName.GET_DEVICE_PARAMETERS,
        {
            "track_index": track_index,
            "device_index": device_index,
            **device_address(track_type, device_path),
        },
    )
    return result.get("parameters", [])


def _resolve_parameter_name(
    track_index: int,
    device_index: int,
    wanted: str,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """Map a human-typed parameter name onto the device's exact spelling.

    Live's factory devices include names with invisible padding ('Low Gain  ').
    Those spaces don't survive being read out of a listing and retyped, so an
    exact-match-only lookup rejected the very name it had just shown you. Exact
    match wins; then whitespace-insensitive; then case-insensitive.
    """
    try:
        params = _device_parameters(track_index, device_index, track_type, device_path)
    except Exception:
        return wanted  # let the Remote Script report the failure
    names = [p.get("name", "") for p in params]
    if wanted in names:
        return wanted
    for candidate in names:
        if candidate.strip() == wanted.strip():
            return candidate
    for candidate in names:
        if candidate.strip().casefold() == wanted.strip().casefold():
            return candidate
    return wanted


# Live changes the UNIT across a parameter's range — a filter reads "83.2 Hz"
# low and "20.0 kHz" high. Comparing the bare numbers made that range look like
# 20..20, so every target was rejected as out of range. Normalise to a base
# unit before comparing anything.
_UNIT_SCALE = {
    "khz": 1000.0,
    "hz": 1.0,
    "k": 1000.0,
    "ms": 0.001,
    "s": 1.0,
    "db": 1.0,
    "%": 1.0,
    "": 1.0,
}


def _display_number(display: str) -> float | None:
    """Numeric part of a display value, scaled to a base unit.

    '-7.60 dB' -> -7.6, '83.2 Hz' -> 83.2, '20.0 kHz' -> 20000.0, '600 ms' -> 0.6.
    Unknown units are left unscaled rather than rejected.
    """
    match = re.match(r"\s*(-?\d+(?:\.\d+)?)\s*([^\s]*)", display or "")
    if not match:
        return None
    value = float(match.group(1))
    unit = (match.group(2) or "").strip().lower()
    return value * _UNIT_SCALE.get(unit, 1.0)


@mcp.tool()
def set_device_parameter_by_name(
    ctx: Context,
    track_index: int,
    device_index: int,
    parameter_name: str,
    value: float,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Set a device parameter (knob) by its name (e.g. 'Filter Freq', 'Dry/Wet').

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device on that track
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    - parameter_name: The parameter name (see get_device_parameters). Leading/
      trailing whitespace is matched for you — several factory devices have
      names like 'Low Gain  ' whose padding is invisible in any listing.
    - value: The RAW value, within the parameter's min..max range. This is
      usually normalized 0..1 and maps non-linearly to the displayed unit (on
      EQ Three, 0.85 is 0 dB, not 0.5). If you want to set a real-world value,
      use set_device_parameter_display instead.
    """
    try:
        parameter_name = _resolve_parameter_name(
            track_index, device_index, parameter_name, track_type, device_path
        )
        result = send(
            CommandName.SET_DEVICE_PARAMETER_BY_NAME,
            {
                "track_index": track_index,
                "device_index": device_index,
                "parameter_name": parameter_name,
                "value": value,
                **device_address(track_type, device_path),
            },
        )
        return (
            f"Set '{result.get('name', parameter_name)}' to {result.get('value', value)} "
            f"({result.get('display_value', '')})"
        )
    except Exception as e:
        logger.error(f"Error setting device parameter by name: {e!s}")
        return f"Error setting device parameter by name: {e!s}"


@mcp.tool()
def set_device_parameter_display(
    ctx: Context,
    track_index: int,
    device_index: int,
    parameter_name: str,
    target: float,
    tolerance: float = 0.05,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Set a device parameter to a REAL-WORLD value (dB, Hz, %, ms) instead of a
    raw normalized number.

    Live exposes parameters as an opaque 0..1 value whose mapping to the
    displayed unit is non-linear and differs per device — on EQ Three, unity
    gain is 0.85, not 0.5, and 0.5 is actually -14 dB. Guessing gets you a large
    cut when you wanted a small boost. This searches for the raw value whose
    display matches ``target`` and reports what it achieved.

    Give ``target`` in whatever unit the parameter already displays: check
    get_device_parameters first, and match the unit it shows (if it reads
    '3.08 kHz', pass 3.08 — not 3080).

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device on that track
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    - parameter_name: The parameter name (whitespace-tolerant)
    - target: Desired value in the parameter's own displayed unit
    - tolerance: Accept once within this much of target (same unit)
    """
    try:
        name = _resolve_parameter_name(
            track_index, device_index, parameter_name, track_type, device_path
        )
        params = _device_parameters(track_index, device_index, track_type, device_path)
        match = next((p for p in params if p.get("name") == name), None)
        if match is None:
            return f"Error: parameter '{parameter_name}' not found on that device"

        lo, hi = float(match.get("min", 0.0)), float(match.get("max", 1.0))

        def probe(raw: float) -> tuple[float | None, str]:
            send(
                CommandName.SET_DEVICE_PARAMETER_BY_NAME,
                {
                    "track_index": track_index,
                    "device_index": device_index,
                    "parameter_name": name,
                    "value": raw,
                    **device_address(track_type, device_path),
                },
            )
            current = next(
                (
                    p
                    for p in _device_parameters(track_index, device_index, track_type, device_path)
                    if p.get("name") == name
                ),
                {},
            )
            display = current.get("display_value", "")
            return _display_number(display), display

        lo_val, _ = probe(lo)
        hi_val, _ = probe(hi)
        if lo_val is None or hi_val is None:
            return (
                f"Error: '{name}' has a non-numeric display value, so it cannot be "
                "searched by unit. Use set_device_parameter_by_name with a raw value."
            )
        # The mapping is monotonic but may run either way (a frequency knob can
        # be inverted); orient the search off the measured endpoints.
        ascending = hi_val >= lo_val
        if not (min(lo_val, hi_val) - tolerance <= target <= max(lo_val, hi_val) + tolerance):
            return (
                f"Error: {target} is outside '{name}' range "
                f"{min(lo_val, hi_val)}..{max(lo_val, hi_val)}"
            )

        best_raw, best_val, best_display = hi, hi_val, ""
        # ~14 halvings resolves the 0..1 range to well under a display step.
        for _ in range(14):
            mid = (lo + hi) / 2.0
            value, display = probe(mid)
            if value is None:
                break
            if abs(value - target) < abs(best_val - target):
                best_raw, best_val, best_display = mid, value, display
            if abs(value - target) <= tolerance:
                best_raw, best_val, best_display = mid, value, display
                break
            if (value < target) == ascending:
                lo = mid
            else:
                hi = mid

        final_value, final_display = probe(best_raw)
        hit = abs((final_value if final_value is not None else best_val) - target) <= tolerance
        verdict = "" if hit else f" (closest reachable; wanted {target})"
        return f"Set '{name}' to {final_display or best_display} [raw {best_raw:.4f}]{verdict}"
    except Exception as e:
        logger.error(f"Error setting device parameter by display value: {e!s}")
        return f"Error setting device parameter by display value: {e!s}"


@mcp.tool()
def delete_device(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Delete a device from a track.

    Parameters:
    - track_index: The index of the track containing the device
    - device_index: The index of the device to delete
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    """
    try:
        result = send(
            CommandName.DELETE_DEVICE,
            {
                "track_index": track_index,
                "device_index": device_index,
                **device_address(track_type, device_path),
            },
        )
        return f"Deleted device '{result.get('deleted_device', '')}' from track {track_index}"
    except Exception as e:
        logger.error(f"Error deleting device: {e!s}")
        return f"Error deleting device: {e!s}"


@mcp.tool()
def load_instrument_or_effect(
    ctx: Context, track_index: int, uri: str, track_type: TrackType = "track"
) -> str:
    """
    Load an instrument or effect onto a track using its URI.

    Parameters:
    - track_index: The index of the track to load the instrument on
    - uri: The URI of the instrument or effect to load (e.g., 'query:Synths#Instrument%20Rack:Bass:FileId_5116')
    - track_type: "track" (default), "return" (track_index counts return
      tracks) or "master" (track_index ignored), e.g. a Limiter on the master
    """
    try:
        result = send(
            CommandName.LOAD_BROWSER_ITEM,
            {"track_index": track_index, "item_uri": uri, **device_address(track_type)},
        )

        target = {"master": "the master track", "return": f"return track {track_index}"}.get(
            track_type, f"track {track_index}"
        )
        if result.get("loaded", False):
            new_devices = result.get("new_devices", [])
            if new_devices:
                return f"Loaded instrument with URI '{uri}' on {target}. New devices: {', '.join(new_devices)}"
            else:
                devices = result.get("devices_after", [])
                return f"Loaded instrument with URI '{uri}' on {target}. Devices on the track: {', '.join(devices)}"
        else:
            return f"Failed to load instrument with URI '{uri}'"
    except Exception as e:
        logger.error(f"Error loading instrument by URI: {e!s}")
        return f"Error loading instrument by URI: {e!s}"


@mcp.tool()
def get_rack_chains(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    List the chains of an Instrument/Audio/Drum Rack, with each chain's devices.

    This is how to reach any device, which every device tool addresses the
    same way:

    - track_type picks the track list: "track" (default; track_index counts
      regular tracks), "return" (track_index counts return tracks, see
      get_return_tracks) or "master" (track_index ignored; its devices are
      listed under master_track in get_session_info).
    - device_index picks a top-level device on that track.
    - device_path reaches into racks instead, alternating device and chain
      indices from the top level and ending on a device: [2] is the track's
      device 2, [2, 0, 1] is device 1 in chain 0 of that rack, [2, 0, 1, 3, 0]
      goes one rack deeper. It overrides device_index. Each chain listed here
      shows its devices with can_have_chains, so append [chain, device] to the
      rack's path to go down a level.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device on that track
    - track_type: "track" (default), "return" or "master"
    - device_path: Optional path to a nested rack; overrides device_index
    """
    try:
        result = send(
            CommandName.GET_RACK_CHAINS,
            {
                "track_index": track_index,
                "device_index": device_index,
                **device_address(track_type, device_path),
            },
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting rack chains: {e!s}")
        return f"Error getting rack chains: {e!s}"


@mcp.tool()
def get_drum_pads(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    List the active pads of a Drum Rack (MIDI note, name, mute, solo).

    Parameters:
    - track_index: The index of the track containing the drum rack
    - device_index: The index of the drum rack device on that track
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    """
    try:
        result = send(
            CommandName.GET_DRUM_PADS,
            {
                "track_index": track_index,
                "device_index": device_index,
                **device_address(track_type, device_path),
            },
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting drum pads: {e!s}")
        return f"Error getting drum pads: {e!s}"


@mcp.tool()
def set_chain_mute(
    ctx: Context,
    track_index: int,
    device_index: int,
    chain_index: int,
    mute: bool = True,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Mute/unmute a chain within a rack.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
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
                **device_address(track_type, device_path),
            },
        )
        return _confirm(result, "mute", mute, f"chain {chain_index}", "Muted", "Unmuted")
    except Exception as e:
        logger.error(f"Error setting chain mute: {e!s}")
        return f"Error setting chain mute: {e!s}"


@mcp.tool()
def set_chain_solo(
    ctx: Context,
    track_index: int,
    device_index: int,
    chain_index: int,
    solo: bool = True,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Solo/unsolo a chain within a rack.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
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
                **device_address(track_type, device_path),
            },
        )
        return _confirm(result, "solo", solo, f"chain {chain_index}", "Soloed", "Unsoloed")
    except Exception as e:
        logger.error(f"Error setting chain solo: {e!s}")
        return f"Error setting chain solo: {e!s}"


@mcp.tool()
def set_chain_name(
    ctx: Context,
    track_index: int,
    device_index: int,
    chain_index: int,
    name: str,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Rename a chain within a rack.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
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
                **device_address(track_type, device_path),
            },
        )
        return f"Renamed chain {chain_index} to '{name}'"
    except Exception as e:
        logger.error(f"Error setting chain name: {e!s}")
        return f"Error setting chain name: {e!s}"


@mcp.tool()
def set_chain_color(
    ctx: Context,
    track_index: int,
    device_index: int,
    chain_index: int,
    color: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Set a chain's color.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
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
                **device_address(track_type, device_path),
            },
        )
        return f"Set chain {chain_index} color"
    except Exception as e:
        logger.error(f"Error setting chain color: {e!s}")
        return f"Error setting chain color: {e!s}"


@mcp.tool()
def set_chain_volume(
    ctx: Context,
    track_index: int,
    device_index: int,
    chain_index: int,
    value: float,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Set a chain's volume (its internal mixer level).

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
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
                **device_address(track_type, device_path),
            },
        )
        return f"Set chain {chain_index} volume to {result.get('volume', value):.3f}"
    except Exception as e:
        logger.error(f"Error setting chain volume: {e!s}")
        return f"Error setting chain volume: {e!s}"


@mcp.tool()
def set_chain_pan(
    ctx: Context,
    track_index: int,
    device_index: int,
    chain_index: int,
    pan: float,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Set a chain's pan.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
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
                **device_address(track_type, device_path),
            },
        )
        return f"Set chain {chain_index} pan to {result.get('panning', pan):.3f}"
    except Exception as e:
        logger.error(f"Error setting chain pan: {e!s}")
        return f"Error setting chain pan: {e!s}"


@mcp.tool()
def set_drum_pad_mute(
    ctx: Context,
    track_index: int,
    device_index: int,
    pad_note: int,
    mute: bool = True,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Mute/unmute a Drum Rack pad by its MIDI note.

    Parameters:
    - track_index: The index of the track containing the drum rack
    - device_index: The index of the drum rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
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
                **device_address(track_type, device_path),
            },
        )
        subject = f"pad '{result.get('name', pad_note)}'"
        return _confirm(result, "mute", mute, subject, "Muted", "Unmuted")
    except Exception as e:
        logger.error(f"Error setting drum pad mute: {e!s}")
        return f"Error setting drum pad mute: {e!s}"


@mcp.tool()
def set_drum_pad_solo(
    ctx: Context,
    track_index: int,
    device_index: int,
    pad_note: int,
    solo: bool = True,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Solo/unsolo a Drum Rack pad by its MIDI note.

    Parameters:
    - track_index: The index of the track containing the drum rack
    - device_index: The index of the drum rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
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
                **device_address(track_type, device_path),
            },
        )
        subject = f"pad '{result.get('name', pad_note)}'"
        return _confirm(result, "solo", solo, subject, "Soloed", "Unsoloed")
    except Exception as e:
        logger.error(f"Error setting drum pad solo: {e!s}")
        return f"Error setting drum pad solo: {e!s}"


@mcp.tool()
def randomize_macros(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Randomize the macro knobs of a rack (great for quick sound-design variations).

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    """
    try:
        send(
            CommandName.RANDOMIZE_MACROS,
            {
                "track_index": track_index,
                "device_index": device_index,
                **device_address(track_type, device_path),
            },
        )
        return f"Randomized macros of device {device_index} on track {track_index}"
    except Exception as e:
        logger.error(f"Error randomizing macros: {e!s}")
        return f"Error randomizing macros: {e!s}"


@mcp.tool()
def get_variations(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Get a rack's macro-variation count and currently selected variation.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    """
    try:
        result = send(
            CommandName.GET_VARIATIONS,
            {
                "track_index": track_index,
                "device_index": device_index,
                **device_address(track_type, device_path),
            },
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting variations: {e!s}")
        return f"Error getting variations: {e!s}"


@mcp.tool()
def store_variation(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Store the rack's current macro values as a new variation (snapshot).

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    """
    try:
        result = send(
            CommandName.STORE_VARIATION,
            {
                "track_index": track_index,
                "device_index": device_index,
                **device_address(track_type, device_path),
            },
        )
        return f"Stored variation; now {result.get('variation_count', '?')} variations"
    except Exception as e:
        logger.error(f"Error storing variation: {e!s}")
        return f"Error storing variation: {e!s}"


@mcp.tool()
def recall_variation(
    ctx: Context,
    track_index: int,
    device_index: int,
    variation_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Recall a stored rack macro variation.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    - variation_index: The variation to recall (see get_variations)
    """
    try:
        send(
            CommandName.RECALL_VARIATION,
            {
                "track_index": track_index,
                "device_index": device_index,
                "variation_index": variation_index,
                **device_address(track_type, device_path),
            },
        )
        return f"Recalled variation {variation_index}"
    except Exception as e:
        logger.error(f"Error recalling variation: {e!s}")
        return f"Error recalling variation: {e!s}"


@mcp.tool()
def delete_variation(
    ctx: Context,
    track_index: int,
    device_index: int,
    variation_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Delete a stored rack macro variation.

    Parameters:
    - track_index: The index of the track containing the rack
    - device_index: The index of the rack device
    - track_type: "track" (default), "return" or "master"; see get_rack_chains
    - device_path: Optional nested device path; overrides device_index
    - variation_index: The variation to delete
    """
    try:
        send(
            CommandName.DELETE_VARIATION,
            {
                "track_index": track_index,
                "device_index": device_index,
                "variation_index": variation_index,
                **device_address(track_type, device_path),
            },
        )
        return f"Deleted variation {variation_index}"
    except Exception as e:
        logger.error(f"Error deleting variation: {e!s}")
        return f"Error deleting variation: {e!s}"


@mcp.tool()
def insert_device(
    ctx: Context,
    track_index: int,
    device_name: str,
    index: int = -1,
    track_type: TrackType = "track",
    chain_path: list[int] | None = None,
) -> str:
    """
    Insert one of Live's built-in devices by name, without the browser:
    faster and exact. Plug-ins and presets still need load_instrument_or_effect.

    Parameters:
    - track_index: The track to insert on
    - device_name: The device's name as Live shows it, e.g. "Reverb", "Drift",
      "Simpler", "Auto Filter". Devices the Live edition lacks fail with
      "not available" (see get_capabilities' edition)
    - index: Position in the device chain; -1 (default) appends
    - track_type: "track" (default), "return" or "master"
    - chain_path: Insert inside a rack chain instead: device and chain indices
      ending on a chain, e.g. [2, 0] is the first chain of the third device
    """
    try:
        params: dict[str, Any] = {
            "track_index": track_index,
            "device_name": device_name,
            "index": index,
        }
        if track_type != "track":
            params["track_type"] = track_type
        if chain_path:
            params["chain_path"] = list(chain_path)
        result = send(CommandName.INSERT_DEVICE, params)
        names = [d["name"] for d in result.get("devices", [])]
        return (
            f"Inserted '{result.get('inserted')}' at index {result.get('device_index')}. "
            f"Devices: {names}"
        )
    except Exception as e:
        logger.error(f"Error inserting device: {e!s}")
        return f"Error inserting device: {e!s}"


@mcp.tool()
def duplicate_device(
    ctx: Context,
    track_index: int,
    device_index: int,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
) -> str:
    """
    Duplicate a device, with its settings, right after itself.

    Parameters:
    - track_index: The track holding the device
    - device_index: The device to duplicate
    - track_type: "track" (default), "return" or "master"
    - device_path: Optional nested device path; overrides device_index
    """
    try:
        result = send(
            CommandName.DUPLICATE_DEVICE,
            {
                "track_index": track_index,
                "device_index": device_index,
                **device_address(track_type, device_path),
            },
        )
        names = [d["name"] for d in result.get("devices", [])]
        return (
            f"Duplicated '{result.get('duplicated')}' to index "
            f"{result.get('new_device_index')}. Devices: {names}"
        )
    except Exception as e:
        logger.error(f"Error duplicating device: {e!s}")
        return f"Error duplicating device: {e!s}"


@mcp.tool()
def move_device(
    ctx: Context,
    track_index: int,
    device_index: int,
    target_track_index: int,
    target_position: int = -1,
    track_type: TrackType = "track",
    device_path: list[int] | None = None,
    target_track_type: TrackType = "track",
    target_chain_path: list[int] | None = None,
) -> str:
    """
    Move a device to another position, track or rack chain, keeping its
    settings.

    Parameters:
    - track_index, device_index, track_type, device_path: The device to move
    - target_track_index: The track to move it to (can be the same track)
    - target_position: Index in the target's devices; -1 (default) appends
    - target_track_type: "track" (default), "return" or "master"
    - target_chain_path: Move into a rack chain: device and chain indices
      ending on a chain, e.g. [2, 0]
    """
    try:
        params: dict[str, Any] = {
            "track_index": track_index,
            "device_index": device_index,
            "target_track_index": target_track_index,
            "target_position": target_position,
            **device_address(track_type, device_path),
        }
        if target_track_type != "track":
            params["target_track_type"] = target_track_type
        if target_chain_path:
            params["target_chain_path"] = list(target_chain_path)
        result = send(CommandName.MOVE_DEVICE, params)
        names = [d["name"] for d in result.get("devices", [])]
        return (
            f"Moved '{result.get('moved')}' to index {result.get('device_index')}. "
            f"Devices there: {names}"
        )
    except Exception as e:
        logger.error(f"Error moving device: {e!s}")
        return f"Error moving device: {e!s}"
