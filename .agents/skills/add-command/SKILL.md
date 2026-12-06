---
name: add-command
description: Use when adding or changing an ableton-mcp MCP tool or Remote Script command, from the Live API call through the wire contract, the tool, its tests and a live check.
---

# Add or change a command, end to end

1. **Find the Live API.** Check `typings/Live` (the stubs, corrected to 12.4.16) and
   `docs/live-api/`. If it's unknown or doubtful, probe it first (read `.agents/skills/audit-live-api/SKILL.md`), or
   use `lom_get` / `lom_invoke` on an empty set.
2. **Remote Script.** Implement `_<name>` in the module for that area of Live
   (`AbletonMCP_Remote_Script/_tracks.py`, `_devices.py`, …), on the shared helpers in
   `_base.py` / `_support.py`. Raise `Exception("<Live-style message>")` on bad input; never
   return an error-looking success. Keep it importable on Live's Python 3.11 (stdlib + `Live`
   only).
3. **Contract.** Add the name to `CommandName` in `MCP_Server/commands.py`, and mark it as
   modifying state if it does. `tests/test_command_parity.py` must pass.
4. **Tool.** Add an `@tool` function in `MCP_Server/tools/<area>.py`. The docstring is what
   the model reads: what it does, the units, and what it refuses. Set the annotations
   (`read_only_hint`, `destructive_hint`, `idempotent_hint`). Return Live's result; enums go
   through `live_enums.py` labels.
5. **Batch.** Commands that act on the undo history, replace the set, open dialogs or need
   several ticks must be in `NOT_BATCHABLE` (`_batch.py`). Check docs/batch.md if unsure.
6. **Tests.** Unit tests in `tests/` (the mocked Live is in the existing tests). Add the
   tool to its row in `docs/live-api/capability-map.toml` (or a new row) and run
   `just capability-matrix`; `tests/test_capability_matrix.py` fails on an unmapped tool.
   Then `just check`.
7. **Live check.** Bump `REMOTE_SCRIPT_VERSION`, run `just dev --once`, and exercise it on an
   empty set (read `.agents/skills/test-against-live/SKILL.md`). Add a case to `scripts/live_check.py` when it's
   cheap.
