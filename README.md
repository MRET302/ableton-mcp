# AbletonMCP - Ableton Live Model Context Protocol Integration
[![smithery badge](https://smithery.ai/badge/@ahujasid/ableton-mcp)](https://smithery.ai/server/@ahujasid/ableton-mcp)

AbletonMCP connects Ableton Live to Claude AI through the Model Context Protocol (MCP), allowing Claude to directly interact with and control Ableton Live. This integration enables prompt-assisted music production, end-to-end track creation, and Live session and arrangement manipulation.

### Join the Community

Give feedback, get inspired, and build on top of the MCP: [Discord](https://discord.gg/3ZrMyGKnaU). Made by [Siddharth](https://x.com/sidahuj)

## Features

- **Two-way communication**: Connect Claude AI to Ableton Live through a socket-based server
- **Track manipulation**: Create, modify, and manipulate MIDI and audio tracks
- **Instrument and effect selection**: Claude can access and load the right instruments, effects and sounds from Ableton's library
- **Clip creation**: Create and edit MIDI clips with notes
- **Arrangement view composition**: Build full songs autonomously in Arrangement View, including sections like intro, buildup, drop, breakdown, and outro
- **Session control**: Start and stop playback, fire clips, and control transport across Session View and Arrangement View
- **Listening / closing the loop**: Capture Live's own output via Resampling and analyze it (`capture_and_analyze` — phase-locked so repeated captures of a loop are directly comparable), measure any WAV, or AIFF/FLAC with the `audio` extra (`analyze_audio` — peak/RMS, crest factor, BS.1770-4 integrated/short-term LUFS, loudness range and true peak, spectral balance, coarse + fine frequency bands with absolute levels, octave bands and spectral tilt, tempo, onset timestamps, musical key with top-3 candidates, stereo width/correlation overall and per band, and, given the tempo, swing/timing and chords per bar), and render a spectrogram image the model can view (`get_spectrogram`). Rich analysis and spectrograms require the optional `audio` extra: `uv sync --extra audio`.
- **A/B comparison**: `compare_audio` diffs two WAVs and reports what actually changed — per-band level deltas, LUFS/crest/stereo-width deltas, key and tempo differences, warning flags (new clipping, silence, mono collapse, phase issues), and a ranked plain-language summary. Band deltas come **gain-matched** as well as raw, so a mix that is simply 3 dB louder doesn't masquerade as a tonal change. Use it before/after a mix move, or against a reference track.

## Components

The system consists of two processes:

1. **Ableton Remote Script** (`AbletonMCP_Remote_Script/`): A MIDI Remote Script for Ableton Live that creates a socket server to receive and execute commands. Live loads it as a standalone package (`__init__.py` plus one module per area of Live, such as `_tracks.py` or `_clips.py`, built on the shared `_base.py`), so it can import only its own modules, the standard library and Live's — not the MCP server package.
2. **MCP Server** (`MCP_Server/`): implements the Model Context Protocol and talks to the Remote Script over a socket:

   | Module | Role |
   |---|---|
   | `server.py` | Entry point; imports `tools` to register them, then runs |
   | `app.py` | The MCPServer instance (MCP SDK 2) and its lifespan |
   | `connection.py` | Socket lifecycle, per-command timeouts, `_send` |
   | `commands.py` | `CommandName` — the command vocabulary, and which commands modify state |
   | `live_enums.py` | Musical names for Live's integer enums (grids, warp modes, …) |
   | `schemas.py` | Typed shapes for the wire protocol and result payloads |
   | `tools/` | The 175 tools, split by area of Live (clips, tracks, devices, …) |
   | `audio/` | Capture (`sources.py`) and measurement (`analysis.py`) |

Because the two processes can't share code, the command vocabulary is a hand-maintained contract on both sides; `tests/test_command_parity.py` asserts they agree in both directions, and `tests/test_live_enums.py` checks every enum value against the Ableton API stubs.

## Installation

This fork is not published to PyPI. `uvx ableton-mcp` and the Smithery package
install the original upstream project instead, which differs from this fork and
collects telemetry. Run the server from a checkout.

### Prerequisites

- Ableton Live 12 (10.1.13 or newer for the User Library install path)
- [uv](https://docs.astral.sh/uv/getting-started/installation/) (`brew install uv` on macOS). The server needs Python 3.12 or newer, which uv installs if missing. The Remote Script runs on Live's own Python (3.11 in Live 12), not yours.
- [just](https://github.com/casey/just), for the install recipes
- Optional: `uv sync --extra audio` for the rich listening tools (capture analysis, spectrograms)

```bash
git clone https://github.com/davoclavo/ableton-mcp
cd ableton-mcp
uv sync
```

### Installing the Ableton Remote Script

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

### Claude Code

```bash
claude mcp add AbletonMCP -- uv run --directory /path/to/ableton-mcp ableton-mcp
```

### Claude Desktop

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

### Cursor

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

### Checking both halves

Call the `get_capabilities` tool first. It reports the Remote Script version
Live loaded, and flags `remote_script.stale` when that differs from this
checkout's. If so, run `just install-remote` and restart Live. It also flags
`server.stale` when the server process is older than the source on disk; if so,
restart the MCP client.

### Auditing the Live API after a Live update

`just api-audit` asks the running Live which classes, properties, methods
and listeners its Python API has. It saves them to `docs/live-api/` and
writes a coverage report, `coverage-<version>.md`. The report compares the
API with what the Remote Script uses, the installed stubs, Ableton's bundled
control-surface scripts, the Cycling '74 docs and AbletonOSC, and can list
what changed since an earlier snapshot (`just api-audit --previous
docs/live-api/live-<old>.json`). `just api-probe` tries the candidates in
`docs/live-api/probes.json` in the running Live. It changes the open set
while it runs, so open an empty one first.

## Usage

### Starting the Connection

1. Ensure the Ableton Remote Script is loaded in Ableton Live
2. Make sure the MCP server is configured in Claude Desktop or Cursor
3. The connection should be established automatically when you interact with Claude

### Using with Claude

Once the config file has been set on Claude, and the remote script is running in Ableton, you will see a hammer icon with tools for the Ableton MCP.

## Capabilities

Over 160 tools spanning:

- **Session & tracks**: get session/track info; create MIDI/audio/return tracks; delete and duplicate tracks; rename, recolor, route I/O, set monitoring, and fold groups
- **Mixer**: track volume, pan, sends, mute, solo, arm; master volume/pan; return volume/pan
- **Device control (knobs)**: list a device's parameters and set any by index or name; insert built-in devices by name (no browser), duplicate, move between tracks and rack chains, delete
- **Racks & drum racks**: list/mute/solo/rename/recolor and mix chains; add chains to a rack; set a Drum Rack chain's receive note, play note and choke group; mute/solo drum pads; randomize macros; store/recall macro variations
- **Clips**: create/delete/duplicate clips; add (basic and probabilistic), read, and clear MIDI notes; loop, quantize, crop, transpose, warp, color, gain, launch settings; write, read and clear clip automation envelopes; full clip info (scale, warp mode, launch settings); add/remove warp markers
- **Arrangement**: build full arrangements; create clips directly on the timeline; move the playhead; duplicate Session clips to the timeline; take lanes for comping (list, create, add clips)
- **Scenes**: list, create, delete, rename, retempo, and fire scenes; give a scene its own time signature; capture the playing clips into a new scene
- **Transport / recording**: play from the playhead or start marker, back to arrangement (un-latch tracks after a Session launch), stop, stop-all-clips, undo/redo, metronome, loop, capture MIDI, tempo, time signature, cue points, groove/swing, the groove pool (read and change grooves, apply one to a clip), global scale/key; session record, overdub, punch, and quantization
- **Selection / navigation**: select tracks/scenes/clips/devices, show/hide views, follow the playhead; read the current selection
- **Sampler (Simpler)**: load any audio file from disk (Live 12.4+), inspect, set playback mode and sample start/end range, warp, slice a sample (transient/beat/region/manual), add/remove/clear slices, set sample gain
- **Note editing**: read notes with their ids and per-note probability, velocity deviation and release velocity; edit notes in place by id (`modify_notes`, which keeps everything you don't change); add (basic and probabilistic), remove all or by pitch/time range (reporting how many), and transpose a subset
- **Observability**: per-track/master meters, CPU load, transport state, `get_changes` (what changed in Live, from its own listeners; can wait for a change instead of polling), `get_capabilities` (version handshake, Live version and edition), and a server-side `analyze_audio` (peak/RMS/dBFS/silence of a WAV)
- **Stored data**: keep JSON (analysis, section maps) inside the Live Set with `store_data` / `get_stored_data`
- **Plug-ins**: list a VST/AU plug-in's own presets, select one, open or close its window
- **Browser**: search by name (`search_browser`) or list a path with a size limit; load instruments/effects/drum kits/sounds; load a sample into an existing device (hotswap); preview items

## Example Commands

Here are some examples of what you can ask Claude to do:

- "Create an 80s synthwave track" [Demo](https://youtu.be/VH9g66e42XA)
- "Create a Metro Boomin style hip-hop beat"
- "Create a full arrangement with an intro, buildup, drop, breakdown, and outro"
- "Create a new MIDI track with a synth bass instrument"
- "Add reverb to my drums"
- "Create a 4-bar MIDI clip with a simple melody"
- "Get information about the current Ableton session"
- "Load a 808 drum rack into the selected track"
- "Add a jazz chord progression to the clip in track 1"
- "Set the tempo to 120 BPM"
- "Play the clip in track 2"


## Troubleshooting

- **Connection issues**: Make sure the Ableton Remote Script is loaded, and the MCP server is configured on Claude
- **Timeout errors**: Try simplifying your requests or breaking them into smaller steps
- **Have you tried turning it off and on again?**: If you're still having connection errors, try restarting both Claude and Ableton Live

## Technical Details

### Communication Protocol

The system uses a simple JSON-based protocol over TCP sockets:

- Commands are sent as JSON objects with a `type` and optional `params`
- Responses are JSON objects with a `status` and `result` or `message`
- Every command runs on Live's main thread, except `get_events`: it reads the
  Remote Script's listener journal on the socket thread and may wait up to 30 s
  for a change, so the server sends it on a second connection of its own

### Tool results

- A failure is an MCP error result (`isError`) carrying Live's own message
  ("Track index out of range", "Device EQ Eight not available"), never a
  success-looking string.
- Read tools return structured content (with an output schema) plus a JSON
  text copy. Enum settings read back by the label the setters take ("gate",
  "1/16", "complex pro"), not Live's integers.
- Every tool carries MCP hints: reads are `readOnlyHint`, deletions
  `destructiveHint`, `set_` tools idempotent, so a client can auto-approve
  reads and ask before deleting.
- Captures report progress (waiting for the bar line, seconds recorded).

### Events: listeners rather than polling

The Remote Script registers Live's listeners on the song (transport, tempo,
loop, scale, track/scene/cue lists, the Session latch), its view (selected
track, scene, parameter, detail clip) and every track (name, mute, solo, arm,
playing and fired slots, devices, arrangement clips, monitoring, volume, pan),
and rebinds the track listeners when tracks are added or removed. Each change
lands in a journal that keeps the latest value per property. `get_changes`
reads it: what the user changed since the last call, or, with `wait_seconds`,
the next change (playback stopping, a clip starting) instead of a sleep.

MCP can also push notifications (`notifications/resources/updated` on the
2025 protocols, `subscriptions/listen` on 2026-07-28), but a notification
only tells a client to re-read a resource; whether the model ever sees it is
up to the client. A tool works in every client, so events are exposed as one.

### Limitations & Security Considerations

- Creating complex musical arrangements might need to be broken down into smaller steps
- The tool is designed to work with Ableton's default devices and browser items
- Always save your work before extensive experimentation

## Contributing

Contributions are welcome! Please feel free to submit a Pull Request.

## Disclaimer

This is a third-party integration and not made by Ableton.
