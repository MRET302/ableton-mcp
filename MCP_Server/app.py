"""The MCPServer application instance.

Its own module so every tool module can import ``mcp`` to register against
without importing ``server`` (which imports them). The lifespan lives here
because it is part of constructing the app.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from mcp.server.mcpserver import MCPServer

from .connection import (
    get_ableton_connection,
    log_capability_handshake,
    logger,
    reset_connection,
)
from .events import reset_events


@asynccontextmanager
async def server_lifespan(server: MCPServer) -> AsyncIterator[dict[str, Any]]:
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
