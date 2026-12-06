---
name: audit-live-api
description: Use after a Live update, or when a Live API class, property or method is unknown, undocumented or behaves unexpectedly: snapshot and diff the API, probe candidates, and record what was measured.
---

# Audit or probe the Live API

1. **Snapshot what this Live exposes.** Run `just api-audit`. It writes `docs/live-api/`
   (classes, properties, methods, and what changed since `--previous
   docs/live-api/live-<old>.json`).
2. **Probe candidates.**
   - `just api-probe` runs `docs/live-api/probes.json` against the running Live.
   - It CHANGES THE OPEN SET: use an empty set (read `.agents/skills/test-against-live/SKILL.md`).
   - `--only <probe-id>` runs one probe.
3. **Check writes really happen.**
   - `scripts/fidelity_matrix.py` checks each property is readable, writable, round-trips and
     can be undone (docs/fidelity.md).
   - Keep `format_version` stable: liveform reads it.
4. **Ad hoc.** `lom_get` / `lom_invoke` (paths like `song.tracks[0].devices[1].parameters[3]`)
   answer most questions in one call.
5. **Record it.**
   - Put the measured facts in the stubs (`typings/Live`, with a note) or the docs.
   - A fact that bites agents goes in AGENTS.md's rules.
   - Say which Live version you measured, e.g. "measured on 12.4.16".
6. **Update the capability matrix** after a new snapshot: set `live_version` in
   `docs/live-api/capability-map.toml`, run
   `uv run python scripts/capability_matrix.py scan-presets`, then `just capability-matrix`.
   It lists every new API member without a row; add rows (or ignores with a reason) until
   it passes.
