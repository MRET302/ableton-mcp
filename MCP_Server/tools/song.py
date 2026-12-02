"""Song-level state: transport, tempo, metronome, loop, scale, meters."""

import json

from mcp.server.mcpserver import Context

from ..app import mcp
from ..commands import CommandName
from ..connection import logger, send
from ..provenance import remote_script_drift, server_provenance


@mcp.tool()
def get_session_info(ctx: Context) -> str:
    """Get detailed information about the current Ableton session"""
    try:
        result = send(CommandName.GET_SESSION_INFO)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting session info from Ableton: {e!s}")
        return f"Error getting session info: {e!s}"


@mcp.tool()
def set_tempo(ctx: Context, tempo: float) -> str:
    """
    Set the tempo of the Ableton session.

    Parameters:
    - tempo: The new tempo in BPM
    """
    try:
        send(CommandName.SET_TEMPO, {"tempo": tempo})
        return f"Set tempo to {tempo} BPM"
    except Exception as e:
        logger.error(f"Error setting tempo: {e!s}")
        return f"Error setting tempo: {e!s}"


@mcp.tool()
def set_time_signature(ctx: Context, numerator: int = 4, denominator: int = 4) -> str:
    """
    Set the song's time signature.

    Parameters:
    - numerator: Beats per bar (e.g. 4, 3, 6)
    - denominator: Beat unit (e.g. 4 = quarter, 8 = eighth)
    """
    try:
        send(CommandName.SET_TIME_SIGNATURE, {"numerator": numerator, "denominator": denominator})
        return f"Set time signature to {numerator}/{denominator}"
    except Exception as e:
        logger.error(f"Error setting time signature: {e!s}")
        return f"Error setting time signature: {e!s}"


@mcp.tool()
def undo(ctx: Context) -> str:
    """Undo the last action in Live."""
    try:
        send(CommandName.UNDO)
        return "Undid last action"
    except Exception as e:
        logger.error(f"Error undoing: {e!s}")
        return f"Error undoing: {e!s}"


@mcp.tool()
def redo(ctx: Context) -> str:
    """Redo the last undone action in Live."""
    try:
        send(CommandName.REDO)
        return "Redid last action"
    except Exception as e:
        logger.error(f"Error redoing: {e!s}")
        return f"Error redoing: {e!s}"


@mcp.tool()
def set_metronome(ctx: Context, on: bool = True) -> str:
    """
    Turn Live's metronome on or off.

    Parameters:
    - on: True to enable the metronome, False to disable
    """
    try:
        result = send(CommandName.SET_METRONOME, {"on": on})
        return f"Metronome {'on' if result.get('metronome') else 'off'}"
    except Exception as e:
        logger.error(f"Error setting metronome: {e!s}")
        return f"Error setting metronome: {e!s}"


@mcp.tool()
def set_loop(
    ctx: Context, loop_start: float = 0.0, loop_length: float = 4.0, enabled: bool = True
) -> str:
    """
    Set the arrangement loop region and enable/disable loop playback.

    Parameters:
    - loop_start: Loop start in beats from the arrangement start
    - loop_length: Loop length in beats
    - enabled: Whether arrangement looping is on
    """
    try:
        result = send(
            CommandName.SET_LOOP,
            {"loop_start": loop_start, "loop_length": loop_length, "enabled": enabled},
        )
        return (
            f"Loop {result.get('loop_start')}..+{result.get('loop_length')} beats, "
            f"enabled={result.get('loop')}"
        )
    except Exception as e:
        logger.error(f"Error setting loop: {e!s}")
        return f"Error setting loop: {e!s}"


@mcp.tool()
def stop_all_clips(ctx: Context) -> str:
    """Stop all currently playing Session clips."""
    try:
        send(CommandName.STOP_ALL_CLIPS)
        return "Stopped all clips"
    except Exception as e:
        logger.error(f"Error stopping all clips: {e!s}")
        return f"Error stopping all clips: {e!s}"


@mcp.tool()
def capture_midi(ctx: Context) -> str:
    """Capture recently played MIDI into a clip (Live's Capture MIDI feature)."""
    try:
        send(CommandName.CAPTURE_MIDI)
        return "Captured MIDI"
    except Exception as e:
        logger.error(f"Error capturing MIDI: {e!s}")
        return f"Error capturing MIDI: {e!s}"


@mcp.tool()
def start_playback(ctx: Context) -> str:
    """Start playing the Ableton session."""
    try:
        send(CommandName.START_PLAYBACK)
        return "Started playback"
    except Exception as e:
        logger.error(f"Error starting playback: {e!s}")
        return f"Error starting playback: {e!s}"


@mcp.tool()
def stop_playback(ctx: Context) -> str:
    """Stop playing the Ableton session."""
    try:
        send(CommandName.STOP_PLAYBACK)
        return "Stopped playback"
    except Exception as e:
        logger.error(f"Error stopping playback: {e!s}")
        return f"Error stopping playback: {e!s}"


@mcp.tool()
def get_transport_state(ctx: Context) -> str:
    """
    Get transport state: song position, tempo, signature, loop, record/session
    state, quantization, and each track's playing/fired slot index.
    """
    try:
        result = send(CommandName.GET_TRANSPORT_STATE)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting transport state: {e!s}")
        return f"Error getting transport state: {e!s}"


@mcp.tool()
def get_capabilities(ctx: Context) -> str:
    """
    Report what BOTH halves of AbletonMCP are actually running. Call this first
    in any debugging or test session.

    Returns the command set the *installed* Remote Script handles plus its
    version (if a command is missing, reinstall with `just install-remote` and
    restart Live — toggling the Control Surface does not re-import from disk),
    and a `server` block describing this MCP server process.

    `server.stale: true` means this process started before the source on disk
    was last modified, so it is serving out-of-date signatures and defaults from
    memory. Restart the MCP server before trusting anything you measure.
    `server.git_revision` is the checkout revision the process loaded.

    `remote_script.stale: true` means the Remote Script Live loaded has a
    different version from the one in this checkout: reinstall and restart Live.
    """
    try:
        result = send(CommandName.GET_CAPABILITIES)
        remote = set(result.get("commands", []))
        # Compare against the whole vocabulary, not just the modifying subset:
        # a Remote Script missing a read-only command (get_meters, say) used to
        # pass this check silently and fail at the call site instead.
        result["missing_expected"] = sorted(c.value for c in CommandName if c.value not in remote)
        # The other half. This tool proved only the Remote Script's version,
        # which made a stale *server* process undetectable from the tools.
        result["server"] = server_provenance()
        # And the reverse: a Remote Script in Live older (or newer) than the one
        # in this checkout, which a complete command list does not reveal.
        result["remote_script"] = remote_script_drift(result.get("version"))
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting capabilities: {e!s}")
        return f"Error getting capabilities: {e!s}"


@mcp.tool()
def get_meters(ctx: Context) -> str:
    """
    Get per-track and master output/input meter levels (peak, 0.0-1.0). A cheap
    loudness/balance/clip check while audio is playing (no render needed).
    """
    try:
        result = send(CommandName.GET_METERS)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting meters: {e!s}")
        return f"Error getting meters: {e!s}"


@mcp.tool()
def get_scale(ctx: Context) -> str:
    """Get the song's global key/scale (Live 12): scale_name, root_note, scale_mode."""
    try:
        result = send(CommandName.GET_SCALE)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting scale: {e!s}")
        return f"Error getting scale: {e!s}"


@mcp.tool()
def set_scale(
    ctx: Context,
    scale_name: str | None = None,
    root_note: int | None = None,
    scale_mode: bool | None = None,
) -> str:
    """
    Set the song's global key/scale (Live 12). Any omitted field is left unchanged.

    Parameters:
    - scale_name: Scale name, e.g. 'Major', 'Minor', 'Dorian', 'Phrygian'
    - root_note: Root pitch class 0-11 (0=C, 1=C#, ... 11=B)
    - scale_mode: True to enable scale highlighting/snap
    """
    try:
        result = send(
            CommandName.SET_SCALE,
            {"scale_name": scale_name, "root_note": root_note, "scale_mode": scale_mode},
        )
        return f"Scale: {result.get('scale_name')} root={result.get('root_note')} on={result.get('scale_mode')}"
    except Exception as e:
        logger.error(f"Error setting scale: {e!s}")
        return f"Error setting scale: {e!s}"


@mcp.tool()
def set_groove_amount(ctx: Context, amount: float) -> str:
    """
    Set the global groove amount (how strongly grooves affect timing/velocity).

    Parameters:
    - amount: Groove amount 0.0-1.0 (mapped to Live's 0-130% internally)
    """
    try:
        result = send(CommandName.SET_GROOVE_AMOUNT, {"amount": amount})
        return f"Set groove amount to {result.get('groove_amount', amount)}"
    except Exception as e:
        logger.error(f"Error setting groove amount: {e!s}")
        return f"Error setting groove amount: {e!s}"


@mcp.tool()
def set_swing_amount(ctx: Context, amount: float) -> str:
    """
    Set the global swing amount used when quantizing/recording.

    Parameters:
    - amount: Swing amount 0.0-1.0
    """
    try:
        result = send(CommandName.SET_SWING_AMOUNT, {"amount": amount})
        return f"Set swing amount to {result.get('swing_amount', amount)}"
    except Exception as e:
        logger.error(f"Error setting swing amount: {e!s}")
        return f"Error setting swing amount: {e!s}"
