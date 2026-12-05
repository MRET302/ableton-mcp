"""Song-level state: transport, tempo, metronome, loop, scale, meters."""

from typing import Any, Literal

from mcp.server.mcpserver import Context

from ..app import tool
from ..commands import CommandName
from ..connection import send
from ..provenance import remote_script_drift, server_provenance


@tool()
def get_session_info(ctx: Context) -> dict[str, Any]:
    """Get detailed information about the current Ableton session"""
    result = send(CommandName.GET_SESSION_INFO)
    return result


@tool()
def set_tempo(ctx: Context, tempo: float) -> str:
    """
    Set the tempo of the Ableton session.

    Parameters:
    - tempo: The new tempo in BPM
    """
    send(CommandName.SET_TEMPO, {"tempo": tempo})
    return f"Set tempo to {tempo} BPM"


@tool()
def set_time_signature(ctx: Context, numerator: int = 4, denominator: int = 4) -> str:
    """
    Set the song's time signature.

    Parameters:
    - numerator: Beats per bar (e.g. 4, 3, 6)
    - denominator: Beat unit (e.g. 4 = quarter, 8 = eighth)
    """
    send(CommandName.SET_TIME_SIGNATURE, {"numerator": numerator, "denominator": denominator})
    return f"Set time signature to {numerator}/{denominator}"


def _undo_message(result: dict[str, Any], verb: str) -> str:
    done = result.get("undone", result.get("redone"))
    if not done:
        return result.get("reason", f"Nothing to {verb}")
    action = result.get("action")
    what = f" '{action}'" if action else ""
    return (
        f"{verb.capitalize()} done{what} (can undo: {result.get('can_undo')}, "
        f"can redo: {result.get('can_redo')})"
    )


@tool()
def undo(ctx: Context) -> str:
    """Undo the last action in Live. Says so when there is nothing to undo.

    Every modifying AbletonMCP command is one undo step.
    """
    return _undo_message(send(CommandName.UNDO), "undo")


@tool()
def redo(ctx: Context) -> str:
    """Redo the last undone action in Live. Says so when there is nothing to redo."""
    return _undo_message(send(CommandName.REDO), "redo")


@tool()
def set_metronome(ctx: Context, on: bool = True) -> str:
    """
    Turn Live's metronome on or off.

    Parameters:
    - on: True to enable the metronome, False to disable
    """
    result = send(CommandName.SET_METRONOME, {"on": on})
    return f"Metronome {'on' if result.get('metronome') else 'off'}"


@tool()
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
    result = send(
        CommandName.SET_LOOP,
        {"loop_start": loop_start, "loop_length": loop_length, "enabled": enabled},
    )
    return (
        f"Loop {result.get('loop_start')}..+{result.get('loop_length')} beats, "
        f"enabled={result.get('loop')}"
    )


@tool()
def stop_all_clips(ctx: Context) -> str:
    """Stop all currently playing Session clips."""
    send(CommandName.STOP_ALL_CLIPS)
    return "Stopped all clips"


@tool()
def capture_midi(ctx: Context) -> str:
    """Capture recently played MIDI into a clip (Live's Capture MIDI feature)."""
    send(CommandName.CAPTURE_MIDI)
    return "Captured MIDI"


@tool()
def start_playback(
    ctx: Context, position: float | None = None, from_start_marker: bool = False
) -> str:
    """
    Start the transport from the playhead.

    Parameters:
    - position: Optional beat to start from (moves the playhead first)
    - from_start_marker: Start from the start marker instead (Live's Play
      button), ignoring the playhead. Moving the playhead while stopped
      (set_current_song_time) also moves the start marker

    If the reply says back_to_arranger is on, Arrangement clips on latched
    tracks stay silent: call back_to_arrangement.
    """
    params: dict[str, Any] = {"from_start_marker": from_start_marker}
    if position is not None:
        params["position"] = position
    result = send(CommandName.START_PLAYBACK, params)
    message = f"Playing from beat {result.get('current_song_time', 0.0):g}"
    if result.get("back_to_arranger"):
        message += (
            ". back_to_arranger is on: a Session clip was launched, so Arrangement "
            "clips on those tracks stay silent until back_to_arrangement"
        )
    return message


@tool()
def back_to_arrangement(ctx: Context) -> str:
    """
    Make the Arrangement play again (Live's "Back to Arrangement" button).

    Launching a Session clip latches the tracks it plays on to the Session.
    While latched, a track's Arrangement clips stay silent, and stopping the
    clips or the transport does not unlatch it. get_transport_state shows the
    latch as back_to_arranger. This stops the Session clips on those tracks.
    """
    result = send(CommandName.BACK_TO_ARRANGEMENT)
    if not result.get("was_latched"):
        message = "The Arrangement was already in control"
    else:
        message = "Back to the Arrangement: Session clips released"
    still: list[str] = result.get("tracks_still_latched") or []
    if still:
        message += f". Tracks still latched: {still}"
    return message


@tool()
def get_performance(ctx: Context) -> dict[str, Any]:
    """
    Live's CPU load (average and peak, as its CPU meter reports them) and
    each track's performance impact.
    """
    return send(CommandName.GET_PERFORMANCE)


@tool()
def store_data(
    ctx: Context,
    key: str,
    value: Any,
    scope: Literal["song", "track", "return", "master"] = "song",
    track_index: int = 0,
) -> str:
    """
    Store a JSON value inside the Live Set. It is saved with the set and comes
    back when the set is reopened: keep analysis results, section maps or
    notes about how the set was built next to it.

    Parameters:
    - key: Name to store it under
    - value: Any JSON value (object, list, string, number)
    - scope: "song" for the whole set, or the track it belongs to
    - track_index: Which track, return or master track when scope is not "song"
    """
    result = send(
        CommandName.SET_STORED_DATA,
        {"key": key, "value": value, "scope": scope, "track_index": track_index},
    )
    return f"Stored '{key}' ({result.get('bytes')} bytes) on the {scope}; save the set to keep it"


@tool()
def get_stored_data(
    ctx: Context,
    key: str,
    scope: Literal["song", "track", "return", "master"] = "song",
    track_index: int = 0,
) -> dict[str, Any]:
    """
    Read a value stored with store_data.

    Returns key, scope, found and value; with nothing stored under the key,
    found is false and value null.

    Parameters:
    - key: The name it was stored under
    - scope: "song", or the kind of track it was stored on
    - track_index: Which track, when scope is not "song"
    """
    return send(
        CommandName.GET_STORED_DATA,
        {"key": key, "scope": scope, "track_index": track_index},
    )


@tool()
def stop_playback(ctx: Context) -> str:
    """Stop playing the Ableton session."""
    send(CommandName.STOP_PLAYBACK)
    return "Stopped playback"


@tool()
def get_transport_state(ctx: Context) -> dict[str, Any]:
    """
    Get transport state: song position (beats, and bars.beats.sixteenths.ticks),
    start marker, tempo, signature, loop, record/session state, quantization,
    undo/redo availability, back_to_arranger (Arrangement clips silenced by a
    Session launch; see back_to_arrangement), and each track's playing/fired
    slot index and latch.
    """
    result = send(CommandName.GET_TRANSPORT_STATE)
    return result


@tool()
def get_capabilities(ctx: Context) -> dict[str, Any]:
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

    `live_version` and `edition` ("Intro", "Standard", "Suite") describe Live
    itself: Intro lacks devices such as EQ Eight and Glue Compressor.
    """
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
    result["remote_script"] = remote_script_drift(result.get("version"), result.get("source_hash"))
    return result


@tool()
def reload_remote_script(ctx: Context) -> dict[str, Any]:
    """
    Load the Remote Script's code again from disk, without restarting Live.

    Run `just install-remote` first: this reloads the copy installed in
    Live's User Library, not the checkout. Returns the modules reloaded and the
    source hash before and after, plus the drift check against this checkout
    (`remote_script.stale` false means Live now runs exactly the checkout's
    code). Needs a Remote Script that has this command (2.18.0 or later);
    older ones need one last restart.

    Listener callbacks registered before the reload keep their old code, and
    a change to the surface's __init__ or socket loop still needs a restart.
    """
    result = send(CommandName.RELOAD_REMOTE_SCRIPT)
    result["remote_script"] = remote_script_drift(
        send(CommandName.GET_CAPABILITIES).get("version"), result.get("source_hash")
    )
    return result


@tool()
def get_meters(ctx: Context) -> dict[str, Any]:
    """
    Get per-track and master meter levels, 0.0-1.0. A cheap loudness,
    balance and clipping check while audio plays (no render needed).

    - output_now: the level right now (max of left and right)
    - output_left / output_right: instantaneous, per side
    - output_level: Live's peak hold. It keeps the loudest recent value for
      about a second, so repeated reads can be identical while playing, and
      it stays up for ~1 s after the audio stops. Use output_now for "is it
      sounding now", output_level for "did it peak recently".
    - input_level: the track's input meter
    """
    result = send(CommandName.GET_METERS)
    return result


@tool()
def get_scale(ctx: Context) -> dict[str, Any]:
    """Get the song's global key/scale (Live 12): scale_name, root_note, scale_mode."""
    result = send(CommandName.GET_SCALE)
    return result


@tool()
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
    result = send(
        CommandName.SET_SCALE,
        {"scale_name": scale_name, "root_note": root_note, "scale_mode": scale_mode},
    )
    return f"Scale: {result.get('scale_name')} root={result.get('root_note')} on={result.get('scale_mode')}"


@tool()
def set_groove_amount(ctx: Context, amount: float) -> str:
    """
    Set the global groove amount (how strongly grooves affect timing/velocity).

    Parameters:
    - amount: Groove amount 0.0-1.0 (mapped to Live's 0-130% internally)
    """
    result = send(CommandName.SET_GROOVE_AMOUNT, {"amount": amount})
    return f"Set groove amount to {result.get('groove_amount', amount)}"


@tool()
def set_swing_amount(ctx: Context, amount: float) -> str:
    """
    Set the global swing amount used when quantizing/recording.

    Parameters:
    - amount: Swing amount 0.0-1.0
    """
    result = send(CommandName.SET_SWING_AMOUNT, {"amount": amount})
    return f"Set swing amount to {result.get('swing_amount', amount)}"
