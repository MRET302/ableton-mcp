# ableton-mcp: agent guide

An MCP server that lets an agent drive Ableton Live 12 through Live's own
Python API. It has two processes that can't share code:

| Part | Where | Runs in |
|---|---|---|
| Remote Script | `AbletonMCP_Remote_Script/` (`_mainloop.py` serves a socket on Live's main thread; one module per area: `_tracks.py`, `_clips.py`, `_devices.py`, `_batch.py`, …) | Live's Python 3.11; may import only itself, the stdlib and `Live` |
| MCP server | `MCP_Server/` (`server.py` entry, `commands.py` the command names, `connection.py` the socket, `tools/` the ~216 tools by area, `library.py` Live's sample database, `audio/` capture and analysis) | uv, Python 3.12+ |

The architecture is in [docs/architecture.md](docs/architecture.md). Read it before changing the protocol.

## Run and check

    devbox shell        # pins uv and just (optional if you have them)
    just setup          # uv sync --extra audio
    just check          # format check, ruff, pyright strict, pytest: must pass before every commit
    just dev            # install and hot-reload the Remote Script into the running Live
    just live-check     # end-to-end against a running Live: open an EMPTY set first
    just agent-check    # an agent does five jobs in Live, graded on the set (costs model usage)

## Rules that must not break

- **The command vocabulary is a contract on both sides.** Add or rename a command in both
  `MCP_Server/commands.py` and the Remote Script; `tests/test_command_parity.py` enforces it.
- **The `batch` wire format is stable.** liveform depends on it: request and result shapes,
  atomic rollback, `irreversible`. Read [docs/batch.md](docs/batch.md) before touching
  `_batch.py`; change the doc with the code.
- **`data/fidelity/` keeps `format_version` 1** ([docs/fidelity.md](docs/fidelity.md)). liveform
  reads it. Bump the version for any breaking change.
- **Never change a set you didn't create.**
  - `live-check`, `api-probe`, the full fidelity matrix and the demo all add and delete tracks
    in the OPEN set: run them on a new, empty, unsaved set.
  - Never save over a user's `.als`.
  - Don't click or answer Live's dialogs. Ask the user.
- **Version the Remote Script.** Bump `REMOTE_SCRIPT_VERSION` in
  `AbletonMCP_Remote_Script/__init__.py` when it changes. `get_capabilities` proves only
  the Remote Script's version: a stale MCP server process can still run old code.
- **Live API facts are measured, not assumed.** Note them in code comments or docs. Some that
  have already bitten:
  - `AudioClip.gain` is a position (0.4 = 0 dB).
  - Choosing a sidechain source doesn't switch the sidechain on ("S/C On").
  - Arrangement clips refuse automation envelopes.

## Commits

Conventional commits (`feat:`, `fix(area):`, `chore:`), small and focused. Stage files by
name, never `git commit -a`. Never commit `.env` files or other secrets.
Push only when the user asks.

## Skills

Before one of these tasks, read the matching `SKILL.md`. It has the steps and the traps:

- `.agents/skills/add-command/SKILL.md`: adding or changing a tool or Remote Script command,
  end to end
- `.agents/skills/test-against-live/SKILL.md`: running anything against Live without touching
  the user's sets
- `.agents/skills/reload-remote-script/SKILL.md`: installing and hot-reloading the Remote
  Script, and when Live needs a restart
- `.agents/skills/audit-live-api/SKILL.md`: after a Live update, or to probe an unknown API

Cross-repo workflows (building a song, changing the format liveform consumes) are in the
MRET302 monorepo's skills.
