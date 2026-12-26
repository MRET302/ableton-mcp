<picture>
  <source media="(prefers-color-scheme: light)" srcset="assets/mret302-banner-light.svg">
  <img alt="MRET302" src="assets/mret302-banner.svg" width="1280">
</picture>

# AbletonMCP

AbletonMCP lets an AI assistant (Claude Code, Claude Desktop, Cursor or any
other MCP client) read and change an Ableton Live Set through Live's own Python
API, and record and measure what the set sounds like. It is two parts: a Remote
Script that Live loads, and an MCP server with 216 tools that talks to it. It
targets Live 12 and is tested against Live 12.4.16 (Intro and Suite). Part of
[MRET302](https://github.com/MRET302), alongside
[liveform](https://github.com/MRET302/liveform), which drives Live through this
repo's `batch` command and reads its fidelity data, and
[teardown](https://github.com/MRET302/teardown), whose analysis plugin's
readings `just teardown` and `just survey` print.

## What it does

- Reads and changes tracks, the mixer, routing, clips, MIDI notes, automation, scenes, the Arrangement, recording and transport.
- Inserts any built-in device by name and sets parameters by real values ("3.08 kHz", "-6 dB"), including inside rack chains.
- Records Live's output and measures LUFS, true peak, spectrum, key, tempo, stereo width, swing and chords per bar.
- Compares two renders gain-matched, so a louder mix does not read as a tonal change.
- Searches Live's sample library by name, tag and folder, and finds samples that sound alike or are duplicates.
- Reports what changed in Live from Live's own listeners, or waits for the next change (`get_changes`).
- Runs up to 5000 commands in one `batch`: one main-thread pass, one undo step, all-or-nothing by default.
- Returns Live's own error messages as MCP errors, and marks every tool read-only, destructive or idempotent.
- Saves the set, starts a new one, and hot-reloads the Remote Script into a running Live during development.

## Get started

This fork is not on PyPI. `uvx ableton-mcp` and the Smithery package install
the original upstream project, which differs from this fork and collects
telemetry. Run the server from a checkout.

You need Ableton Live 12, [uv](https://docs.astral.sh/uv/getting-started/installation/)
(it installs Python 3.12 if missing) and [just](https://github.com/casey/just).

```bash
git clone https://github.com/MRET302/ableton-mcp
cd ableton-mcp
uv sync --extra audio   # the extra adds the rich listening tools
just install-remote     # copies the Remote Script into your User Library
```

Restart Live, open Settings → Link, Tempo & MIDI, pick **AbletonMCP** as a
Control Surface, and set its Input and Output to None. Then add the server to
your client, for example Claude Code:

```bash
claude mcp add AbletonMCP -- uv run --directory /path/to/ableton-mcp ableton-mcp
```

Call `get_capabilities` first: it reports whether the Remote Script in Live or
the server process is stale. Run one MCP server instance at a time. Claude
Desktop, Cursor, a moved User Library, remote access and a macOS launcher fix
are in [docs/installation.md](docs/installation.md).

**The tools change the set that is open in Live.** `just live-check`,
`just api-probe`, `just demo` and a full `scripts/fidelity_matrix.py` run add
and delete tracks in the open set: open a new, empty set first. The Remote
Script listens on localhost only by default; anyone who can reach its port can
drive Live.

## Docs

- [docs/capabilities.md](docs/capabilities.md): every tool by area, example requests, and limitations
- [docs/installation.md](docs/installation.md): full install, client setup, and troubleshooting
- [docs/architecture.md](docs/architecture.md): the two processes, the socket protocol, tool results, and events
- [docs/development.md](docs/development.md): `just` recipes, hot reload, the end-to-end check, and the Live API audit
- [docs/batch.md](docs/batch.md): the socket transport and `batch` wire contract
- [docs/fidelity.md](docs/fidelity.md): the fidelity matrix and its `data/fidelity/` format
- [docs/live-api/](docs/live-api/): Live 12.4.16 API snapshots, coverage report, findings, and the
  [capability matrix](docs/live-api/capability-matrix-12.4.16.md) (every Live feature × tool)
- [typings/Live/README.md](typings/Live/README.md): the vendored Live API stubs and what was changed
- [AGENTS.md](AGENTS.md) and [.agents/skills/](.agents/skills/): rules and step-by-step guides for coding agents
- [MRET302 monorepo](https://github.com/MRET302/monorepo): every MRET302 repo in one checkout

## Credits

- Forked from [ahujasid/ableton-mcp](https://github.com/ahujasid/ableton-mcp) by Siddharth Ahuja (MIT), and since substantially rewritten and extended. Thanks to Siddharth and to the upstream contributors, among them Jeremy John, Ron Balter, OttoRotter03, Henry Mao, Parker Rex, mateogon, lukegimza and Kalam Ali.
- The loudness, stereo, groove, tonal, octave-band and audio-loading code in `MCP_Server/audio/` is ported from upstream's `MCP_Server/ears` package.
- The K-weighting filters use Brecht De Man's fit of the BS.1770 filters, the constants also used by [libebur128](https://github.com/jiixyj/libebur128) and [pyloudnorm](https://github.com/csteinmetz1/pyloudnorm).
- `typings/Live` is a vendored copy of [ableton-live-stubs](https://github.com/PhotonicVelocity/LiveAPI) (MIT), extended to Live 12.4.16.
- The Live API audit compares against the [Cycling '74 Live Object Model docs](https://docs.cycling74.com/apiref/lom/) and [AbletonOSC](https://github.com/ideoforms/AbletonOSC).
- The sample-library search (`MCP_Server/library.py`) is adapted from [Producer Pal](https://github.com/adamjmurray/producer-pal) by Adam Murray (MIT; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).
- Built on the [MCP Python SDK](https://github.com/modelcontextprotocol/python-sdk); the audio extra uses [librosa](https://librosa.org/), [NumPy](https://numpy.org/), [SciPy](https://scipy.org/), [python-soundfile](https://github.com/bastibe/python-soundfile) and [Matplotlib](https://matplotlib.org/).

## License

MIT License. See [LICENSE](LICENSE): copyright 2025 Siddharth Ahuja (the
upstream project) and 2025-2026 David Gomez Urquiza. This is a third-party
integration and is not made by Ableton.
