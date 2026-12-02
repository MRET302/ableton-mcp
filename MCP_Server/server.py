"""Entry point for the AbletonMCP server.

The pieces live in focused modules; this one wires them together and runs:

- :mod:`.connection` — the socket link to Live's Remote Script
- :mod:`.app` — the MCPServer instance
- :mod:`.tools` — the tool implementations, split by area of Live
- :mod:`.commands`, :mod:`.live_enums`, :mod:`.schemas` — the typed protocol
- :mod:`.audio` — capture and measurement

Importing :mod:`.tools` is what registers all 163 tools: ``@mcp.tool()`` runs at
import time, so the package import is load-bearing rather than decorative.

The names re-exported below are kept for existing importers (tests and the audio
package) that predate the split.
"""

# Importing `tools` is load-bearing, not decorative: @mcp.tool() runs at import
# time, so this is what registers all 163 tools on the MCPServer instance.
from . import (
    audio,
    tools,  # noqa: F401  # pyright: ignore[reportUnusedImport]
)
from .app import mcp, server_lifespan
from .commands import MODIFYING_COMMANDS, CommandName
from .connection import (
    ABLETON_HOST,
    ABLETON_PORT,
    DEFAULT_TIMEOUT,
    LONG_RUNNING_COMMAND_TIMEOUTS,
    MODIFYING_TIMEOUT,
    AbletonConnection,
    get_ableton_connection,
    logger,
)

# Kept as a module-level alias so existing imports/tests (test_analyze_audio)
# keep working after the implementation moved into the audio package.
_analyze_wav = audio.analyze_basic

__all__ = [
    "ABLETON_HOST",
    "ABLETON_PORT",
    "DEFAULT_TIMEOUT",
    "LONG_RUNNING_COMMAND_TIMEOUTS",
    "MODIFYING_COMMANDS",
    "MODIFYING_TIMEOUT",
    "AbletonConnection",
    "CommandName",
    "get_ableton_connection",
    "logger",
    "main",
    "mcp",
    "server_lifespan",
]


def main() -> None:
    """Run the MCP server"""
    mcp.run()


if __name__ == "__main__":
    main()
