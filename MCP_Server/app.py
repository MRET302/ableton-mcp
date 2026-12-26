"""The MCPServer application instance.

Its own module so every tool module can import ``mcp`` to register against
without importing ``server`` (which imports them). The lifespan lives here
because it is part of constructing the app.
"""

import functools
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from typing import Any, cast

import anyio.from_thread
from mcp.server.mcpserver import Context, MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .connection import (
    get_ableton_connection,
    log_capability_handshake,
    logger,
    reset_connection,
)
from .events import reset_events
from .live_enums import name_enums


@asynccontextmanager
async def server_lifespan(server: MCPServer) -> AsyncGenerator[dict[str, Any]]:
    """Manage server startup and shutdown lifecycle"""
    try:
        logger.info("AbletonMCP server starting up")

        try:
            get_ableton_connection()
            logger.info("Successfully connected to Ableton on startup")
            log_capability_handshake()
        except Exception as e:
            logger.warning(f"Could not connect to Ableton on startup: {e!s}")
            logger.warning("Make sure the Ableton Remote Script is running")

        yield {}
    finally:
        reset_events()
        reset_connection()
        logger.info("AbletonMCP server shut down")


mcp = MCPServer("AbletonMCP", lifespan=server_lifespan)


_READ_PREFIXES = ("get_", "analyze_", "compare_", "search_", "list_", "find_")
_DESTRUCTIVE_PREFIXES = ("delete_", "remove_", "clear_", "crop_")


def annotations_for(name: str) -> ToolAnnotations:
    """MCP hints from the tool's name, so clients can auto-approve reads.

    Reads change nothing in Live; deletions lose material (undo brings it
    back, but a client should still ask); a ``set_`` repeated with the same
    arguments has the same effect. Every tool acts only on the running Live
    or on files of this machine.
    """
    read_only = name.startswith(_READ_PREFIXES)
    return ToolAnnotations(
        read_only_hint=read_only,
        destructive_hint=not read_only and name.startswith(_DESTRUCTIVE_PREFIXES),
        idempotent_hint=read_only or name.startswith("set_"),
        open_world_hint=False,
    )


def tool[**P, R](
    **options: Any,
) -> Callable[[Callable[P, R]], Callable[P, R]]:
    """Register a tool whose failures reach the model as errors.

    The SDK shows the model only "Error executing tool <name>" for an
    exception other than ``ToolError``, and logs it as a crash. Live's
    refusals (a bad index, a device Intro lacks, a lost connection) are
    expected and their text is what the model needs, so each becomes a
    ``ToolError`` carrying it: the result is flagged ``isError`` with the
    message. A dict result has Live's enum integers replaced by their labels
    (``name_enums``). ``options`` go to ``mcp.tool``.
    """

    def register(fn: Callable[P, R]) -> Callable[P, R]:
        @functools.wraps(fn)
        def run(*args: P.args, **kwargs: P.kwargs) -> R:
            try:
                result = fn(*args, **kwargs)
            except ToolError:
                raise
            except Exception as e:
                logger.info("%s failed: %s", fn.__name__, e)
                raise ToolError(str(e) or type(e).__name__) from e
            # Reads report enum settings by the label the setters take.
            return cast(R, name_enums(result)) if isinstance(result, dict) else result

        options.setdefault("annotations", annotations_for(fn.__name__))
        mcp.tool(**options)(run)
        return run

    return register


def progress_reporter(ctx: Context | None) -> Callable[[float, float | None, str], None]:
    """A callback that sends progress notifications for this tool call.

    Tools are sync and run on a worker thread, while ``report_progress`` is
    async; this hops back to the event loop for each report. It does nothing
    when the client gave no progress token, and never fails the tool: a lost
    progress message is not worth an error.
    """

    def report(done: float, total: float | None, message: str) -> None:
        if ctx is None:
            return
        try:
            anyio.from_thread.run(ctx.report_progress, done, total, message)
        except Exception as e:
            logger.debug("Progress not sent: %s", e)

    return report
