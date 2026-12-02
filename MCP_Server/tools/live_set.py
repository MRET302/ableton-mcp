"""The Live Set as a file: where it is, saving it, starting a new one."""

from typing import Any

from mcp.server.mcpserver import Context
from mcp.types import ToolAnnotations

from ..app import tool
from ..commands import CommandName
from ..connection import send


@tool()
def get_set_info(ctx: Context) -> dict[str, Any]:
    """
    The open Live Set as a file: file_path and name (None while it has never
    been saved), has_unsaved_changes, and can_save (whether save_live_set
    will work).
    """
    return send(CommandName.GET_SET_INFO)


@tool(
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
    )
)
def save_live_set(ctx: Context) -> dict[str, Any]:
    """
    Save the open Live Set to its file, as Cmd-S does. Save after a stretch
    of work, and before anything risky.

    Only a set that has been saved before can be saved this way: for an
    untitled set Live would open a Save As dialog, so this refuses and asks
    the user to save it once in Live. Returns file_path, written (the file
    changed on disk) and has_unsaved_changes.
    """
    return send(CommandName.SAVE_LIVE_SET)


@tool(
    annotations=ToolAnnotations(
        read_only_hint=False, destructive_hint=True, idempotent_hint=False, open_world_hint=False
    )
)
def new_live_set(ctx: Context, discard_unsaved: bool = False) -> dict[str, Any]:
    """
    Close the open Live Set and start a new, empty one (File > New Live Set).

    Refused while the set has unsaved changes, unless discard_unsaved is true;
    save_live_set first to keep them. Live loads the new set a moment after
    this replies and restarts the control surface, so the next call may need
    to reconnect.

    - discard_unsaved: Throw away unsaved changes in the open set
    """
    return send(CommandName.NEW_LIVE_SET, {"discard_unsaved": discard_unsaved})
