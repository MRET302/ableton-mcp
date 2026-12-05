---
name: test-against-live
description: Use before running anything against the running Ableton Live (live-check, probes, the fidelity matrix, ad-hoc scripts that send commands), so the user's sets are never changed or lost.
---

# Testing against a running Live, safely

1. **Look before acting.**
   - Call `get_set_info`: a set with a `file_path` is a saved user set.
   - Don't run anything that adds, deletes or edits there.
   - Ask the user for a new, empty set, or call `new_live_set`. It refuses when there are
     unsaved changes, because Live would open a dialog, and nothing should answer Live's
     dialogs except the user.
2. **Check the script that's running.** `get_capabilities` reports the Remote Script's
   version and source hash. `just dev --once` installs and reloads the checkout.
3. **Run.**
   - `just live-check`: end to end; it makes scratch tracks and removes them.
   - Full `scripts/fidelity_matrix.py`: refuses a saved set unless `--allow-set`.
   - `--read-only` is safe anywhere.
   - Ad-hoc: `uv run python -c` with `MCP_Server.connection.send` and `CommandName`.
4. **Clean up what you made, and leave the transport as you found it.** Stop playback, and
   switch record mode off if you turned it on. Setting a parameter by hand puts it in override
   (automation_state 2) until `song.re_enable_automation`.
5. **Known traps.**
   - Seeking while stopped moves the start marker.
   - Locators move the playhead.
   - A batch that loads from the browser splits the undo step.
   - Sidechain routing inside a track-creating batch can crash Live (run it after the batch).
