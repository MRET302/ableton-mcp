"""``batch``: many commands in one round trip, one Live main-thread pass, and
one undo step."""

import json
from typing import cast

from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError

from ..app import tool
from ..commands import CommandName
from ..connection import AbletonError, send
from ..schemas import BatchOp, BatchResult


@tool()
def batch(ctx: Context, ops: list[BatchOp], atomic: bool = True) -> BatchResult:
    """
    Run many commands at once: one message, one pass on Live's main thread,
    one undo step. Use it for anything beyond a couple of edits; each op costs
    microseconds inside a batch against ~10 ms as its own call.

    Parameters:
    - ops: [{"type": <command name>, "params": {...}}], in order, up to 5000.
      A command's params are what it takes on its own (the socket command, not
      the MCP tool: e.g. {"type": "set_track_name", "params": {"track_index":
      0, "name": "Kick"}} or {"type": "lom_invoke", "params": {"path":
      "song.tempo", "value": 98}}). Reads may be mixed in and see the earlier
      ops' writes.
    - atomic: true (default) stops at the first failing op and undoes the ops
      before it; the error names the op, its error, and whether the rollback
      was verified. false runs every op, keeps what succeeded, and lists the
      failures in "errors".

    Refused inside a batch: undo, redo, batch, saving or replacing the set,
    dialogs, reload_remote_script, resampling, get_events, introspect_api,
    and any command that needs more than one Live tick (it fails the batch).
    Transport, view and selection changes (fire_clip, select_track, ...) run
    but Live's undo can't revert them; a rollback lists them as irreversible.

    Returns {"ok", "count", "results": [one result per op]}.
    """
    try:
        result = send(CommandName.BATCH, {"ops": ops, "atomic": atomic})
    except AbletonError as e:
        if e.detail is None:
            raise
        raise ToolError(f"{e}\n{json.dumps(e.detail, default=str)}") from e
    return cast(BatchResult, result)
