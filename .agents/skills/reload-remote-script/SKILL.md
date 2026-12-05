---
name: reload-remote-script
description: Use when the Remote Script changed and Live must run the new code: installing it into Ableton's User Library, hot-reloading it, or deciding whether Live needs a restart.
---

# Install and reload the Remote Script

- **First install:**
  1. `just install-remote` copies the package to
     `~/Music/Ableton/User Library/Remote Scripts/AbletonMCP/`. Pass the folder if the User
     Library moved.
  2. Restart Live.
  3. In Settings → Link, Tempo & MIDI, set Control Surface to AbletonMCP, Input/Output None.
- **After a change:**
  - `just dev --once` byte-compiles, installs, calls `reload_remote_script`, and prints the
    source hash Live runs and whether it matches the checkout.
  - `just dev` does the same on every save.
- **Needs a Live restart anyway:**
  - changes to `AbletonMCP.__init__` or `create_instance` in `__init__.py`
  - listener callbacks registered before the reload keep their old code until they re-register
- **Ports:** the main-loop server is on 9877. After a hot reload from a pre-2.19 script it
  moves to 9878, and clients try both.
- **Bump `REMOTE_SCRIPT_VERSION`** with any change, so `get_capabilities` shows which code is
  live.
- **Stale MCP server:** a long-running MCP server process (the client's) keeps the server-side
  code it started with. Restart the MCP client's connection to the server after server changes.
- On macOS, launch the server with `uv run python -m MCP_Server.server`, not
  `.venv/bin/ableton-mcp`: the OS can silently block the rewritten launcher.
