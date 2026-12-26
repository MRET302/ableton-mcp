# How it works

There are two processes:

1. **Ableton Remote Script** (`AbletonMCP_Remote_Script/`): a control surface
   that Live loads. It serves a socket from Live's main thread
   (`_mainloop.py`) and runs each command there. It is a package (`__init__.py` plus one module per area of
   Live, such as `_tracks.py` or `_clips.py`, built on the shared `_base.py`),
   and can import only its own modules, the standard library and Live's.
2. **MCP server** (`MCP_Server/`): implements the Model Context Protocol and
   talks to the Remote Script over the socket.

   | Module | Role |
   |---|---|
   | `server.py` | Entry point; imports `tools` to register them, then runs |
   | `app.py` | The MCPServer instance (MCP SDK 2), its lifespan, and the `tool()` wrapper (errors, annotations, enum labels) |
   | `connection.py` | Socket lifecycle, per-command timeouts, `send` |
   | `commands.py` | `CommandName`: the command vocabulary, and which commands modify state |
   | `live_enums.py` | Musical names for Live's integer enums (grids, warp modes, …), both ways |
   | `schemas.py` | Typed shapes for the wire protocol and result payloads |
   | `tools/` | The 216 tools, split by area of Live (clips, tracks, devices, …) |
   | `library.py` | Read-only queries on the database behind Live's browser; sends nothing to Live |
   | `audio/` | Capture (`sources.py`) and measurement (`analysis.py`) |

Because the two processes can't share code, the command vocabulary is a
hand-maintained contract on both sides; `tests/test_command_parity.py` asserts
they agree in both directions, and `tests/test_live_enums.py` checks every enum
value against the Live stubs.

## Communication protocol

The full contract, with measurements, is in [batch.md](batch.md).

- Commands are JSON objects with a `type` and optional `params`, sent over TCP.
- Responses are JSON objects with a `status` and a `result` or `message` (and
  `detail` for a failed `batch`). A client may pipeline requests; replies come
  in order.
- The socket is polled from Live's main thread by a `Live.Base.Timer`
  (Remote Script 2.19). Live gives Python threads the interpreter only around
  its 100 ms ticks, so the old socket thread cost ~400 ms per command; the
  main loop answers in ~10 ms (100 commands/s sequentially).
- `batch` runs up to 5000 commands in one main-thread pass and one undo step,
  all-or-nothing by default (51,000 reads/s for a batch of 1000).
- `get_events` may wait up to 30 s for a change; it checks the journal on
  each tick instead of blocking Live, and the server sends it on a second
  connection of its own.

## Tool results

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

## Events: listeners rather than polling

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
