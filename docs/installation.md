# Installation

This fork is not published to PyPI. `uvx ableton-mcp` and the Smithery package
install the original upstream project instead, which differs from this fork and
collects telemetry. Run the server from a checkout.

## Prerequisites

- Ableton Live 12 (10.1.13 or newer for the User Library install path)
- [uv](https://docs.astral.sh/uv/getting-started/installation/) (`brew install uv` on macOS). The server needs Python 3.12 or newer, which uv installs if missing. The Remote Script runs on Live's own Python (3.11 in Live 12), not yours.
- [just](https://github.com/casey/just), for the install recipes
- Optional: `uv sync --extra audio` for the rich listening tools (capture analysis, spectrograms)

```bash
git clone https://github.com/MRET302/ableton-mcp
cd ableton-mcp
uv sync --extra audio
```

## Installing the Ableton Remote Script

```bash
just install-remote
```

This copies every module of `AbletonMCP_Remote_Script/` to
`~/Music/Ableton/User Library/Remote Scripts/AbletonMCP/` (and removes modules
there that the package no longer has). Live loads Python
control surfaces only from the User Library's `Remote Scripts` folder; the older
`Preferences/.../User Remote Scripts` folder is not scanned for them. If you
moved your User Library (Settings → Library), pass its `Remote Scripts` folder:
`just install-remote "/path/to/User Library/Remote Scripts"`.

Then restart Live (toggling the control surface does not re-import the script
from disk), open Settings → Link, Tempo & MIDI, pick **AbletonMCP** as a Control
Surface, and set its Input and Output to None.

The script listens on `127.0.0.1:9877` only. To reach it from another machine,
set `ABLETON_MCP_HOST=0.0.0.0` in Live's environment (on macOS,
`launchctl setenv ABLETON_MCP_HOST 0.0.0.0`, then start Live). Anyone who can
reach the port can then drive Live.

## Claude Code

```bash
claude mcp add AbletonMCP -- uv run --directory /path/to/ableton-mcp ableton-mcp
```

## Claude Desktop

In Claude → Settings → Developer → Edit Config (`claude_desktop_config.json`):

```json
{
    "mcpServers": {
        "AbletonMCP": {
            "command": "uv",
            "args": ["run", "--directory", "/path/to/ableton-mcp", "ableton-mcp"]
        }
    }
}
```

## Cursor

In Cursor Settings → MCP, use the command:

```
uv run --directory /path/to/ableton-mcp ableton-mcp
```

Run only one MCP server instance at a time (one client), not several.

If the client times out connecting on macOS, check
`log show --last 5m --predicate 'eventMessage CONTAINS "ableton-mcp"'` for
`Security policy would not allow process`. macOS can refuse to run the
`.venv/bin/ableton-mcp` launcher after `uv sync` rewrites it, and the process
hangs without logging anything. Starting the module through the venv's Python
avoids the launcher entirely:

```bash
claude mcp add AbletonMCP -- /path/to/ableton-mcp/.venv/bin/python -m MCP_Server.server
```

## Checking both halves

Call the `get_capabilities` tool first. It reports the Remote Script version
Live loaded, and flags `remote_script.stale` when that differs from this
checkout's. If so, run `just dev --once` (install, then hot-reload it into the
running Live; see [development.md](development.md)). It also flags
`server.stale` when the server process is older than the source on disk; if so,
restart the MCP client.

## Troubleshooting

- **No connection.** Check that AbletonMCP is selected as a Control Surface in
  Live's settings, then call `get_capabilities`.
- **New tools missing, or errors about unknown commands.** One half is stale.
  `get_capabilities` says which: reinstall the Remote Script and restart Live,
  or restart the MCP client.
- **The client times out on macOS.** See the launcher note under
  [Cursor](#cursor).
