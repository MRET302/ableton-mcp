"""Recording, overdub, punch and record quantization."""

from mcp.server.mcpserver import Context

from ..app import tool
from ..commands import CommandName
from ..connection import send
from ..live_enums import Quantization, RecordingQuantization, coerce


@tool()
def set_session_record(ctx: Context, on: bool = True) -> str:
    """
    Enable/disable Session record (arms Session-view clip recording).

    Parameters:
    - on: True to enable, False to disable
    """
    result = send(CommandName.SET_SESSION_RECORD, {"on": on})
    return f"Session record {'on' if result.get('session_record') else 'off'}"


@tool()
def trigger_session_record(ctx: Context, record_length: float = 0.0) -> str:
    """
    Trigger Session recording on armed tracks.

    Parameters:
    - record_length: Fixed record length in beats; 0 = record until stopped
    """
    send(CommandName.TRIGGER_SESSION_RECORD, {"record_length": record_length})
    return "Triggered session record"


@tool()
def set_arrangement_overdub(ctx: Context, on: bool = True) -> str:
    """
    Enable/disable Arrangement overdub.

    Parameters:
    - on: True to enable, False to disable
    """
    result = send(CommandName.SET_ARRANGEMENT_OVERDUB, {"on": on})
    return f"Arrangement overdub {'on' if result.get('arrangement_overdub') else 'off'}"


@tool()
def set_overdub(ctx: Context, on: bool = True) -> str:
    """
    Enable/disable MIDI overdub (add to existing notes when recording).

    Parameters:
    - on: True to enable, False to disable
    """
    result = send(CommandName.SET_OVERDUB, {"on": on})
    return f"Overdub {'on' if result.get('overdub') else 'off'}"


@tool()
def set_punch(ctx: Context, punch_in: bool = True, punch_out: bool = True) -> str:
    """
    Set Arrangement punch-in / punch-out recording around the loop region.

    Parameters:
    - punch_in: Enable punch-in
    - punch_out: Enable punch-out
    """
    send(CommandName.SET_PUNCH, {"punch_in": punch_in, "punch_out": punch_out})
    return f"Punch in={punch_in}, out={punch_out}"


@tool()
def set_record_mode(ctx: Context, on: bool = True) -> str:
    """
    Set the global record-enable (transport record button).

    Parameters:
    - on: True to arm recording, False to disarm
    """
    result = send(CommandName.SET_RECORD_MODE, {"on": on})
    return f"Record mode {'on' if result.get('record_mode') else 'off'}"


@tool()
def re_enable_automation(ctx: Context) -> str:
    """Re-enable automation that was overridden by manual parameter changes."""
    send(CommandName.RE_ENABLE_AUTOMATION)
    return "Re-enabled automation"


@tool()
def set_session_automation_record(ctx: Context, on: bool = True) -> str:
    """
    Enable/disable recording automation into Session clips.

    Parameters:
    - on: True to enable, False to disable
    """
    result = send(CommandName.SET_SESSION_AUTOMATION_RECORD, {"on": on})
    state = "on" if result.get("session_automation_record") else "off"
    return f"Session automation record {state}"


@tool()
def set_clip_trigger_quantization(ctx: Context, value: Quantization) -> str:
    """
    Set the global clip launch quantization — the grid clips wait for when fired.

    Parameters:
    - value: Grid to snap launches to, e.g. '1 bar', '1/4', '1/8T', or 'none'
    """
    send(
        CommandName.SET_CLIP_TRIGGER_QUANTIZATION,
        {"value": coerce(Quantization, value).live_value},
    )
    return f"Set clip trigger quantization to {value}"


@tool()
def set_midi_recording_quantization(ctx: Context, value: RecordingQuantization) -> str:
    """
    Set the global MIDI recording quantization — notes snap to this as recorded.

    Parameters:
    - value: Grid to record onto, e.g. '1/16', '1/8T', '1/16 + 1/16T', or 'none'
    """
    send(
        CommandName.SET_MIDI_RECORDING_QUANTIZATION,
        {"value": coerce(RecordingQuantization, value).live_value},
    )
    return f"Set MIDI recording quantization to {value}"
