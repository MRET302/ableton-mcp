"""Tracks: creation, naming, the mixer strip, routing and grouping."""

import json

from mcp.server.mcpserver import Context

from ..app import mcp
from ..commands import CommandName
from ..connection import confirm_toggle as _confirm
from ..connection import logger, send
from ..live_enums import MonitoringState, coerce


@mcp.tool()
def get_track_info(ctx: Context, track_index: int) -> str:
    """
    Get detailed information about a specific track in Ableton.

    Parameters:
    - track_index: The index of the track to get information about
    """
    try:
        result = send(CommandName.GET_TRACK_INFO, {"track_index": track_index})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting track info from Ableton: {e!s}")
        return f"Error getting track info: {e!s}"


@mcp.tool()
def create_midi_track(ctx: Context, index: int = -1) -> str:
    """
    Create a new MIDI track in the Ableton session.

    Parameters:
    - index: The index to insert the track at (-1 = end of list)
    """
    try:
        result = send(CommandName.CREATE_MIDI_TRACK, {"index": index})
        return f"Created new MIDI track: {result.get('name', 'unknown')}"
    except Exception as e:
        logger.error(f"Error creating MIDI track: {e!s}")
        return f"Error creating MIDI track: {e!s}"


@mcp.tool()
def create_audio_track(ctx: Context, index: int = -1) -> str:
    """
    Create a new audio track.

    Parameters:
    - index: The index to insert the track at (-1 = end of list)
    """
    try:
        result = send(CommandName.CREATE_AUDIO_TRACK, {"index": index})
        return f"Created audio track: {result.get('name', 'unknown')}"
    except Exception as e:
        logger.error(f"Error creating audio track: {e!s}")
        return f"Error creating audio track: {e!s}"


@mcp.tool()
def create_return_track(ctx: Context) -> str:
    """Create a new return track."""
    try:
        result = send(CommandName.CREATE_RETURN_TRACK)
        return f"Created return track: {result.get('name', 'unknown')}"
    except Exception as e:
        logger.error(f"Error creating return track: {e!s}")
        return f"Error creating return track: {e!s}"


@mcp.tool()
def set_track_name(ctx: Context, track_index: int, name: str) -> str:
    """
    Set the name of a track.

    Parameters:
    - track_index: The index of the track to rename
    - name: The new name for the track
    """
    try:
        result = send(CommandName.SET_TRACK_NAME, {"track_index": track_index, "name": name})
        return f"Renamed track to: {result.get('name', name)}"
    except Exception as e:
        logger.error(f"Error setting track name: {e!s}")
        return f"Error setting track name: {e!s}"


@mcp.tool()
def delete_track(ctx: Context, track_index: int) -> str:
    """
    Delete a track.

    Parameters:
    - track_index: The index of the track to delete
    """
    try:
        result = send(CommandName.DELETE_TRACK, {"track_index": track_index})
        return f"Deleted track '{result.get('deleted_track', '')}'"
    except Exception as e:
        logger.error(f"Error deleting track: {e!s}")
        return f"Error deleting track: {e!s}"


@mcp.tool()
def duplicate_track(ctx: Context, track_index: int) -> str:
    """
    Duplicate a track (including its clips and devices).

    Parameters:
    - track_index: The index of the track to duplicate
    """
    try:
        result = send(CommandName.DUPLICATE_TRACK, {"track_index": track_index})
        return f"Duplicated track {track_index} -> '{result.get('name', '')}' at index {result.get('new_index')}"
    except Exception as e:
        logger.error(f"Error duplicating track: {e!s}")
        return f"Error duplicating track: {e!s}"


@mcp.tool()
def set_track_volume(ctx: Context, track_index: int, value: float) -> str:
    """
    Set a track's volume fader.

    Parameters:
    - track_index: The index of the track
    - value: Normalized volume 0.0-1.0 (0.85 ~= 0 dB, 1.0 = +6 dB)
    """
    try:
        result = send(CommandName.SET_TRACK_VOLUME, {"track_index": track_index, "value": value})
        return f"Set track {track_index} volume to {result.get('volume', value):.3f}"
    except Exception as e:
        logger.error(f"Error setting track volume: {e!s}")
        return f"Error setting track volume: {e!s}"


@mcp.tool()
def set_track_pan(ctx: Context, track_index: int, pan: float) -> str:
    """
    Set a track's pan.

    Parameters:
    - track_index: The index of the track
    - pan: Pan position from -1.0 (hard left) to 1.0 (hard right); 0.0 = center
    """
    try:
        result = send(CommandName.SET_TRACK_PAN, {"track_index": track_index, "pan": pan})
        return f"Set track {track_index} pan to {result.get('panning', pan):.3f}"
    except Exception as e:
        logger.error(f"Error setting track pan: {e!s}")
        return f"Error setting track pan: {e!s}"


@mcp.tool()
def set_track_send(ctx: Context, track_index: int, send_index: int, value: float) -> str:
    """
    Set a track's send level to a return track.

    Parameters:
    - track_index: The index of the track
    - send_index: The index of the send (0 = Send A, 1 = Send B, ...)
    - value: Normalized send amount 0.0-1.0
    """
    try:
        result = send(
            CommandName.SET_TRACK_SEND,
            {"track_index": track_index, "send_index": send_index, "value": value},
        )
        return f"Set track {track_index} send {send_index} to {result.get('value', value):.3f}"
    except Exception as e:
        logger.error(f"Error setting track send: {e!s}")
        return f"Error setting track send: {e!s}"


@mcp.tool()
def set_track_mute(ctx: Context, track_index: int, mute: bool = True) -> str:
    """
    Mute or unmute a track.

    Parameters:
    - track_index: The index of the track
    - mute: True to mute, False to unmute
    """
    try:
        result = send(CommandName.SET_TRACK_MUTE, {"track_index": track_index, "mute": mute})
        return _confirm(result, "mute", mute, f"track {track_index}", "Muted", "Unmuted")
    except Exception as e:
        logger.error(f"Error setting track mute: {e!s}")
        return f"Error setting track mute: {e!s}"


@mcp.tool()
def set_track_solo(ctx: Context, track_index: int, solo: bool = True) -> str:
    """
    Solo or unsolo a track.

    Parameters:
    - track_index: The index of the track
    - solo: True to solo, False to unsolo
    """
    try:
        result = send(CommandName.SET_TRACK_SOLO, {"track_index": track_index, "solo": solo})
        return _confirm(result, "solo", solo, f"track {track_index}", "Soloed", "Unsoloed")
    except Exception as e:
        logger.error(f"Error setting track solo: {e!s}")
        return f"Error setting track solo: {e!s}"


@mcp.tool()
def set_track_arm(ctx: Context, track_index: int, arm: bool = True) -> str:
    """
    Arm or disarm a track for recording.

    Parameters:
    - track_index: The index of the track
    - arm: True to arm, False to disarm
    """
    try:
        send(CommandName.SET_TRACK_ARM, {"track_index": track_index, "arm": arm})
        return f"{'Armed' if arm else 'Disarmed'} track {track_index}"
    except Exception as e:
        logger.error(f"Error setting track arm: {e!s}")
        return f"Error setting track arm: {e!s}"


@mcp.tool()
def set_track_color(ctx: Context, track_index: int, color: int) -> str:
    """
    Set a track's color.

    Parameters:
    - track_index: The index of the track
    - color: Color as a packed 0xRRGGBB integer (e.g. 0xFF0000 = red)
    """
    try:
        send(CommandName.SET_TRACK_COLOR, {"track_index": track_index, "color": color})
        return f"Set track {track_index} color to #{color & 0xFFFFFF:06X}"
    except Exception as e:
        logger.error(f"Error setting track color: {e!s}")
        return f"Error setting track color: {e!s}"


@mcp.tool()
def get_return_tracks(ctx: Context) -> str:
    """
    List the return tracks: name, volume, pan, mute and the devices on each.

    Return tracks are not addressable through get_track_info — their indices are
    a separate space, so get_track_info(8) reports "out of range" even when two
    returns exist. Use this to see what reverb/delay a send actually feeds, then
    set_track_send to feed it and set_return_volume / set_return_pan to trim it.
    """
    try:
        return json.dumps(send(CommandName.GET_RETURN_TRACKS), indent=2)
    except Exception as e:
        logger.error(f"Error getting return tracks: {e!s}")
        return f"Error getting return tracks: {e!s}"


@mcp.tool()
def get_track_routing(ctx: Context, track_index: int) -> str:
    """
    Get a track's current input/output routing, the available options, and its
    monitoring state.

    Parameters:
    - track_index: The index of the track
    """
    try:
        result = send(CommandName.GET_TRACK_ROUTING, {"track_index": track_index})
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting track routing: {e!s}")
        return f"Error getting track routing: {e!s}"


@mcp.tool()
def set_track_input_routing(ctx: Context, track_index: int, routing_name: str) -> str:
    """
    Set a track's input routing by its display name (see get_track_routing).

    Parameters:
    - track_index: The index of the track
    - routing_name: The exact input routing display name (e.g. 'Ext. In', 'Resampling')
    """
    try:
        result = send(
            CommandName.SET_TRACK_INPUT_ROUTING,
            {"track_index": track_index, "routing_name": routing_name},
        )
        return f"Set track {track_index} input to '{result.get('input_routing', routing_name)}'"
    except Exception as e:
        logger.error(f"Error setting track input routing: {e!s}")
        return f"Error setting track input routing: {e!s}"


@mcp.tool()
def set_track_output_routing(ctx: Context, track_index: int, routing_name: str) -> str:
    """
    Set a track's output routing by its display name (see get_track_routing).

    Parameters:
    - track_index: The index of the track
    - routing_name: The exact output routing display name (e.g. 'Master', 'Send Only')
    """
    try:
        result = send(
            CommandName.SET_TRACK_OUTPUT_ROUTING,
            {"track_index": track_index, "routing_name": routing_name},
        )
        return f"Set track {track_index} output to '{result.get('output_routing', routing_name)}'"
    except Exception as e:
        logger.error(f"Error setting track output routing: {e!s}")
        return f"Error setting track output routing: {e!s}"


@mcp.tool()
def set_track_monitoring(
    ctx: Context, track_index: int, state: MonitoringState = MonitoringState.AUTO
) -> str:
    """
    Set a track's input monitoring state.

    Parameters:
    - track_index: The index of the track
    - state: 'in' (always monitor input), 'auto' (monitor when armed),
      or 'off' (never monitor input)
    """
    try:
        send(
            CommandName.SET_TRACK_MONITORING,
            {"track_index": track_index, "state": coerce(MonitoringState, state).live_value},
        )
        return f"Set track {track_index} monitoring to {state}"
    except Exception as e:
        logger.error(f"Error setting track monitoring: {e!s}")
        return f"Error setting track monitoring: {e!s}"


@mcp.tool()
def set_group_fold(ctx: Context, track_index: int, folded: bool = True) -> str:
    """
    Fold or unfold a group track.

    Parameters:
    - track_index: The index of the group track
    - folded: True to collapse the group, False to expand it
    """
    try:
        send(CommandName.SET_GROUP_FOLD, {"track_index": track_index, "folded": folded})
        return f"{'Folded' if folded else 'Unfolded'} group track {track_index}"
    except Exception as e:
        logger.error(f"Error setting group fold: {e!s}")
        return f"Error setting group fold: {e!s}"


@mcp.tool()
def set_master_volume(ctx: Context, value: float) -> str:
    """
    Set the master track volume.

    Parameters:
    - value: Normalized volume 0.0-1.0 (0.85 ~= 0 dB)
    """
    try:
        result = send(CommandName.SET_MASTER_VOLUME, {"value": value})
        return f"Set master volume to {result.get('volume', value):.3f}"
    except Exception as e:
        logger.error(f"Error setting master volume: {e!s}")
        return f"Error setting master volume: {e!s}"


@mcp.tool()
def set_master_pan(ctx: Context, pan: float) -> str:
    """
    Set the master track pan.

    Parameters:
    - pan: Pan from -1.0 (left) to 1.0 (right)
    """
    try:
        result = send(CommandName.SET_MASTER_PAN, {"pan": pan})
        return f"Set master pan to {result.get('panning', pan):.3f}"
    except Exception as e:
        logger.error(f"Error setting master pan: {e!s}")
        return f"Error setting master pan: {e!s}"


@mcp.tool()
def set_return_volume(ctx: Context, return_index: int, value: float) -> str:
    """
    Set a return track's volume.

    Parameters:
    - return_index: The index of the return track (0 = Return A, ...)
    - value: Normalized volume 0.0-1.0
    """
    try:
        result = send(CommandName.SET_RETURN_VOLUME, {"return_index": return_index, "value": value})
        return f"Set return {return_index} volume to {result.get('volume', value):.3f}"
    except Exception as e:
        logger.error(f"Error setting return volume: {e!s}")
        return f"Error setting return volume: {e!s}"


@mcp.tool()
def set_return_pan(ctx: Context, return_index: int, pan: float) -> str:
    """
    Set a return track's pan.

    Parameters:
    - return_index: The index of the return track (0 = Return A, ...)
    - pan: Pan from -1.0 (left) to 1.0 (right)
    """
    try:
        result = send(CommandName.SET_RETURN_PAN, {"return_index": return_index, "pan": pan})
        return f"Set return {return_index} pan to {result.get('panning', pan):.3f}"
    except Exception as e:
        logger.error(f"Error setting return pan: {e!s}")
        return f"Error setting return pan: {e!s}"
