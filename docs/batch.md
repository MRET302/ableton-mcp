# Socket transport and the `batch` command

The wire contract for clients that talk to the Remote Script directly (the
MCP server, `scripts/`, the liveform tool). Remote Script 2.19.1. Changes to
anything below are breaking and need a version bump.

## Transport

- TCP on `127.0.0.1` (`ABLETON_MCP_HOST` in Live's environment overrides).
- A request is one JSON object: `{"type": <command>, "params": {...}}`, with
  an optional `"timing": true`. No delimiter between messages; a reader
  splits the stream with an incremental JSON decoder.
- A reply is one JSON object: `{"status": "success", "result": ...}` or
  `{"status": "error", "message": "...", "detail": {...}?}`. `detail` is
  present only when the error has structure (a failed `batch`).
- Replies come in request order on each connection. A client may send the
  next request before the previous reply arrives (pipelining).
- With `"timing": true` the reply carries `timing`: wall-clock
  (`time.time()`) seconds for `received`, `started`, `finished` and
  `replied`. Comparable with a client's `time.time()` on the same machine.

### Ports

Live 12.4.16 runs a Python thread only around its own 100 ms ticks, so a
socket thread pays about one tick per blocking call. From 2.19 the Remote
Script serves the socket from Live's main thread, polled by a
`Live.Base.Timer` (`_mainloop.py`):

| Live started with | Port 9877 | Port 9878 |
|---|---|---|
| Remote Script 2.19 or later | main loop | nothing |
| an older script, then hot-reloaded to 2.19 | old socket thread (slow) | main loop |

`get_capabilities` reports both under `transport`:
`{"main_loop": {"port", "poll_ms", "timer", "polls", "served", ...} | null,
"socket_thread": {"port"} | null}`. The MCP server's connection tries 9878
first and falls back to 9877 unless `ABLETON_PORT` is set.

### Measured (2026-12-04, Live 12.4.16 Suite, macOS, M3 Max, Remote Script 2.19.0)

Sequential means one request, wait for the reply, next request. Every op was a
read (`lom_get song.tempo`). The open set was a saved song and was not
modified, so no write throughput was measured.

| | socket thread (9877) | main loop (9878) |
|---|---|---|
| sequential round trip, median | 400 ms (200 ms while the main loop's timer also runs) | 10 ms |
| sequential throughput | 2.5 cmd/s (5 cmd/s) | 100 cmd/s |
| pipelined, 1000 requests | n/a | 21,364 cmd/s |
| `batch` of 100 / 1000 / 5000 ops | 1000 ops: 4,959 ops/s | 8,973 / 51,008 / 134,063 ops/s |
| Live main-thread time per batch of 1000 / 5000 | | 6.0 / 14.3 ms |

Writes, measured the same night on an empty unsaved set (Remote Script
2.19.1): a batch of 1000 `lom_invoke` writes to a track volume took 67-76 ms
round trip (13,000-15,000 writes/s); the same writes sent one by one ran at
100 writes/s.

The main loop polls about every 10 ms whatever interval it asks for (1 ms
asked: 99 polls/s; 5 ms: 97; 10 ms: 75), so a lone command waits 0-10 ms
for the next poll. A request runs in the poll that reads it, and its reply
is sent in the same poll.

## `batch`

One message carrying many commands, executed in one pass on Live's main
thread, as one undo step.

Request params:

```json
{"ops": [{"type": "set_track_name", "params": {"track_index": 0, "name": "Kick"}},
         {"type": "lom_invoke", "params": {"path": "song.tempo", "value": 98}},
         {"type": "lom_get", "params": {"path": "song.tempo"}}],
 "atomic": true}
```

- `ops`: 1 to 5000 commands. Each op's `type` and `params` are exactly what
  the command takes on its own. Ops run in order and later ops see earlier
  ops' effects (a read after a write reads the new value).
- `atomic` (default `true`).

Before running anything, the batch is checked: an unknown command, a
malformed op, or a refused command fails the whole batch with nothing applied.
Refused commands are `batch`, `undo`, `redo`, `reload_remote_script`, `new_live_set`,
`save_live_set`, `press_dialog_button`, `record_resample`, `stop_resample`,
`get_events`, `introspect_api` and `convert_audio_to_midi` (Live's analysis
may take seconds and finish on a later tick; its undo is unmeasured).

Success (atomic, or not atomic with no failures):

```json
{"ok": true, "count": 3, "results": [<op 0 result>, <op 1 result>, <op 2 result>]}
```

Atomic failure: the first failing op stops the batch, the ops before it are
undone, and the reply is an error:

```json
{"status": "error",
 "message": "batch op 1 (lom_invoke) failed: ... The 1 op(s) before it were undone.",
 "detail": {"failed": {"index": 1, "type": "lom_invoke", "error": "..."},
            "applied": 1,
            "rolled_back": true,
            "rollback": "undo",
            "irreversible": [],
            "results": [<op 0 result>]}}
```

- `rolled_back` is true only when the rollback was verified (see below), or
  when every op was a read (`"rollback": "none needed: read-only batch"`).
  When false, `rollback` says why, and the applied ops are still in the
  set.
- `irreversible`: indices of applied ops whose effect Live's undo does not
  revert (transport, view, selection: `fire_clip`, `start_playback`,
  `select_track`, ...).
- An op that needs more than one Live tick (a handler returning
  `Deferred`: `start_playback`, `back_to_arrangement`, `load_sample_file`,
  and `create_locator` / `delete_locator` when they must move the playhead)
  fails the batch: it cannot be waited for inside one pass.

Not atomic (`"atomic": false`): every op runs; the reply is a success with
`ok` false if any op failed, `null` in `results` for each failed op, and
`errors: [{"index", "type", "error"}]`. Nothing is rolled back. The ops are
still one undo step.

### How a rollback knows it undoes the batch

Live's API has no undo history to inspect, and an undo step in which nothing
undoable changed is probably not recorded. A plain `undo` after a batch whose
applied ops changed nothing undoable would then revert the user's previous
edit. So an atomic batch that contains a modifying op marks its own step:
inside the step, before the first op, it appends a marker to the first
scene's name. On failure the marker stays, the step closes, `undo` runs once,
and the scene's name coming back without the marker proves the batch's
step was the one undone. On success the marker is removed inside the same
step, so the set ends unchanged and the batch is still one undo step (Live
may name that step after the scene rename). A batch of reads only opens no
undo step and renames nothing.

The rollback is not run, and `rolled_back` is false, when the set has no
scene, or when an op renamed or deleted the first scene, since the step
could then not be verified.

### Properties Live keeps out of the step

Live records some property changes outside the step they were made in.
Measured on 12.4.16: a tempo change is its own undo entry, merged with an
adjacent tempo entry. Two consequences:

- Rollback: undoing the failed batch's step reverted its renames and the
  marker but left the tempo it set. So the rollback also remembers the old
  value of every property an op sets (`lom_invoke` with a `value`,
  `set_tempo`), reads each one back after the undo, and sets back any that
  didn't revert. `rollback` then reads `"undo, then set back song.tempo,
  which Live's undo did not revert"`. If one can't be set back, `rolled_back`
  is false and `rollback` names it. Setting it back adds its own undo entry.
- Success: a batch is one undo step for everything else, but its tempo
  change can merge with the user's tempo change just before it. Then one
  undo reverts the batch's other ops and a second one reverts the tempo.
  Other properties may behave the same way; only tempo was measured.

### Status

Unit-tested against a model of Live's undo (`tests/test_batch.py`), including
a model of the tempo behaviour above. Run live on 2026-12-04 against Live
12.4.16 Suite on an empty unsaved set (Remote Script 2.19.1), 16 checks, all
passing:

- a batch of writes (rename, tempo, create a clip, add notes) applies, a read
  inside it sees the earlier writes, and one undo reverts all of it;
- an atomic failure rolls back its earlier ops (tempo included) and keeps
  the user's previous edit;
- a failure after ops that changed nothing keeps the user's previous edit;
- not atomic: the good ops apply and the failure is listed;
- `undo` inside a batch is refused, and `start_playback` (multi-tick) fails
  the batch, with nothing applied either way;
- throughput as above.

## Design note: pushed change notifications (not built)

What exists: Live's listeners (song, view, every track and its mixer) feed
an event journal (`_events.py`) that keeps the newest value per key;
`get_events` (MCP tool `get_changes`) reads it after a cursor, or waits up
to 30 s for the next change. A client detects drift by long-polling.

Proposal, made cheap by the main loop (it owns every socket and runs on
Live's thread, where listeners fire):

- `subscribe {"kinds": ["track.", "song.tempo"], "since": <cursor>}` turns a
  connection into an event stream. The reply is `{"status": "success",
  "result": {"epoch", "cursor"}}`; after it, each journal record matching
  `kinds` is written to that socket as `{"event": {kind, key, value, seq,
  time, ...}}` in the poll after the listener fired (≤10 ms). Requests on a
  subscribed connection still work; a reader tells replies from events by
  the top-level `event` key.
- Coalescing as in the journal: a fader drag sends one event per poll, not
  one per listener call.
- A slow reader must not hold Live up: events wait in the connection's
  outbox, and past a cap (say 1 MB) the server drops them and sends
  `{"event": {"kind": "overflow", "cursor": n}}` so the client resyncs with
  `get_events since`.
- Gaps to fill before it's useful for drift detection: clip-level listeners
  (notes, loop, name, envelopes) and device parameter listeners are not
  registered today; per-parameter listeners on every device would be
  thousands, so they should be registered on demand
  (`subscribe {"parameters": [<lom paths>]}`).
