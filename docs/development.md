# Development

```bash
just check        # format check, ruff, pyright strict, tests
just fix          # ruff fixes and formatting
just dev          # watch the Remote Script; install and hot-reload it on every change
just live-check   # end-to-end check against a running Live (open an empty set)
just agent-check  # give an agent a few jobs in Live and grade the set (costs model usage)
```

- `just dev` byte-compiles the Remote Script on every change (a syntax error
  stops there), installs it, calls `reload_remote_script`, and prints the
  source hash Live now runs and whether it matches the checkout (about 70 ms
  per change). What a reload does not pick up, and so still needs a Live
  restart: `AbletonMCP.__init__` and `create_instance` in `__init__.py`.
  Listener callbacks registered before a reload keep their old code until
  they are registered again (track listeners re-register when tracks are
  added or removed). A Live started with a script older than 2.19 keeps its
  slow socket-thread server on 9877 until it restarts; the reload starts the
  main-loop server on 9878 and the MCP server finds it there.
- `scripts/fidelity_matrix.py` checks, property by property, that writes do
  what they report: readable, writable, round trip, undoable
  ([fidelity.md](fidelity.md)). Its full run needs an empty set.

- `just live-check` creates scratch tracks in the open set, exercises the
  tools against the real Live (devices, racks, notes, envelopes, warp
  markers, take lanes, scenes, locators, transport, meters, events), checks
  what Live reports back, and removes what it made.
- The Live stubs in `typings/Live` are a vendored copy of
  [ableton-live-stubs](https://pypi.org/project/ableton-live-stubs/) (MIT),
  extended to Live 12.4.16 and corrected where the real API differs; see
  `typings/Live/README.md`.

## Auditing the Live API after a Live update

`just api-audit` asks the running Live which classes, properties, methods
and listeners its Python API has. It saves them to `docs/live-api/` and
writes a coverage report, `coverage-<version>.md`. The report compares the
API with what the Remote Script uses, the installed stubs, Ableton's bundled
control-surface scripts, the Cycling '74 docs and AbletonOSC, and can list
what changed since an earlier snapshot (`just api-audit --previous
docs/live-api/live-<old>.json`). `just api-probe` tries the candidates in
`docs/live-api/probes.json` in the running Live. It changes the open set
while it runs, so open an empty one first.
