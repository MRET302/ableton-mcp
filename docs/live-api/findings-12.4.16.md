# Live API findings: Live 12.4.16 Intro

What the Live API offers that this project doesn't use yet, ranked by value to
production work. Evidence comes from three places:

- `live-12.4.16.json`: the API this Live exposes, read by reflection.
- `probes-12.4.16.json`: calls made in the running Live (plan in `probes.json`).
- `coverage-12.4.16.md`: the generated comparison with our code, the stubs,
  Ableton's bundled scripts, the Cycling '74 docs and AbletonOSC.

Regenerate the evidence after a Live update with `just api-audit` (reads only)
and `just api-probe` (changes the open set; use an empty one). This file is
written by hand from that evidence.

## Summary

- Live exposes 839 members of its own, not counting inherited members,
  listener methods, or the `Licensing` module. Our Remote Script references
  299 of them.
- Live has 362 observable properties. Before 2.13 we registered no
  listeners, so every tool polled.
- 14 probes ran on an empty set. Every candidate below that says "probed"
  worked, except where noted.

## What was built (Remote Script 2.13)

| # | Tool(s) |
|---|---|
| 1 | `back_to_arrangement`; `back_to_arranger` in `get_transport_state` and in `start_playback`'s reply |
| 2 | `get_clip_envelope` (values read with `value_at_time`, so they match `set_clip_envelope`) |
| 3 | `insert_device` (also into rack chains via `chain_path`) |
| 4 | `edition` and `live_version` in `get_capabilities` |
| 5 | `duplicate_device`, `move_device` |
| 6 | `load_sample_file` |
| 7 | `store_data`, `get_stored_data` (JSON, keys prefixed `ableton_mcp:`) |
| 8 | Listener journal and `get_changes` (see "Events: listeners rather than polling" in [architecture.md](../architecture.md)) |
| 9, 13 | `get_clip_info` (scale read-only, warp mode, launch settings, warp markers) |
| 10 | `undo`/`redo` name the action and say when there was nothing to do |
| 11 | `position` (bars.beats) and `start_marker` in `get_transport_state` |
| 12 | `get_performance` |
| 14 | `add_warp_marker` (builds a `Live.Clip.WarpMarker`), `remove_warp_marker` |
| 16 | Selected device, parameter, detail clip and focused view in `get_selection` |

Verified in Live 12.4.16 Intro on an empty set (2.13.1, 30 checks); the EQ
Eight insert fails as expected with a clear error. Take lanes (#15) were left
out.

Behaviour found while building these, which the tools now handle:

- **Playhead while stopped:** setting `current_song_time` while the transport
  is stopped moves the start marker (`song.start_time`). `start_playing` (the
  Play button) starts there; `continue_playing` resumes where the transport
  last stopped, ignoring the new value. That was the "resumes from a stale
  position" bug. `start_playback` now starts the transport, then moves the
  playhead once Live is rolling (asked 16, 8: played from 16.2, 8.2).
- **Envelope values:** `events_in_range` reports a step as two events at the
  same time, in another unit than the parameter (Track Volume as linear
  gain). `value_at_time` uses the parameter's scale but, at a jump, returns
  the value before it. `get_clip_envelope` reads the first event of a jump
  just before it and the second just after. Live keeps the parameter's
  previous value as an event at time 0; it is left out.
- **Warp markers:** `Live.Clip.WarpMarker(sample_time=..., beat_time=...)`
  takes `sample_time` in seconds of audio, while `Clip.beat_to_sample_time`
  returns sample frames: divide by `clip.sample_rate`. Frames are refused as
  "sample time is out of range".
- **Instrument placement:** `Track.insert_device` puts an instrument before
  the audio effects whatever index is asked, so `insert_device` finds the new
  device in the list instead of trusting the index.

## Ranked candidates

| # | Capability | API | Evidence | Proposed tool |
|---|---|---|---|---|
| 1 | Make the Arrangement play again after a Session clip was launched (open bug in our memory notes) | `Song.back_to_arranger` (set False), `Track.back_to_arranger` | Probed: firing a clip set both to True; setting the Song's to False cleared it and the clip stopped (`playing_slot_index` -1) | `back_to_arrangement()`; report `back_to_arranger` in `get_transport_state` |
| 2 | Read automation, not only write it | `Clip.automation_envelope(param)`, `Envelope.events_in_range`, `value_at_time` | Probed. `events_in_range` returns values in a different unit than the parameter: an `insert_step` of 0.5 on Track Volume read back as 0.1995 at the step and 1.0 around it, while `value_at_time` returned 0.5. Needs a conversion check before exposing | `get_clip_envelope(track, clip, parameter)` returning events |
| 3 | Insert a native device by name, without the browser | `Track.insert_device(name, index)`, `Chain.insert_device` | Probed: Drift and Reverb load; EQ Eight and Glue Compressor fail with "Device ... not available." on Intro | `insert_device(track, name, index)`; faster and deterministic, with a clear error for missing devices |
| 4 | Know the Live edition | `Application.get_variant()` | Probed: returns "Intro". `unavailable_features` returned an empty list, so it doesn't help | Add `edition` to `get_capabilities` |
| 5 | Duplicate and move devices | `Track.duplicate_device(i)`, `Song.move_device(device, target, position)` | Probed: duplicated Reverb in place; moved it to another track | `duplicate_device`, `move_device` (including across tracks) |
| 6 | Load any audio file into Simpler | `SimplerDevice.replace_sample(path)` (new in 12.4) | Probed: loaded a generated WAV; `sample.file_path` and `length` match | `load_sample_file(track, device, path)`; pairs with captures |
| 7 | Store data inside the Live Set | `Song/Track.set_data(key, value)`, `get_data(key, default)` | Probed on a track: a dict round-trips; a missing key returns the default | Keep analysis results, section maps or provenance with the set |
| 8 | Push updates instead of polling | `add_*_listener` on 362 properties | Not probed: needs a design for sending events over the socket | A subscribe/poll-events command; may fix stale meter peaks and playhead |
| 9 | Per-clip scale (new in 12.4.15) | `Clip.root_note`, `scale_name`, `scale_mode`, `scale_intervals` | Probed. Reads work. Writing a clip's root or scale also changes the Set's scale, sometimes at once and sometimes later | Read-only in clip info; keep `set_scale` as the way to change it |
| 10 | Say whether undo or redo did anything | `Song.can_undo`, `can_redo` | Probed: correct before and after an undo | Add to the `undo`/`redo` results |
| 11 | Bars.beats position and SMPTE time as Live formats them | `Song.get_current_beats_song_time()`, `get_current_smpte_song_time(format)` | Probed | Add to `get_transport_state` |
| 12 | CPU load | `Application.average_process_usage`, `peak_process_usage`, `Track.performance_impact` | Probed | `get_performance`, or add to `get_meters` |
| 13 | Read warp markers | `Clip.warp_markers` | Probed: returns beat and sample times | Add to clip info for audio clips |
| 14 | Add warp markers | `Clip.add_warp_marker(marker)` | Probed and failed: a dict is refused; it needs a `Live.Clip.WarpMarker` object. Not yet tried | Follow-up probe, then `add_warp_marker` |
| 15 | Take lanes for comping | `Track.create_take_lane()`, `TakeLane.create_midi_clip(start, length)` | Probed: lane and clip created | Low priority |
| 16 | Focused view and selected parameter | `Application.View.focused_document_view`, `Song.View.selected_parameter`, `Song.appointed_device` | Probed (nothing was selected, so null) | Add to `get_selection` |

## Not probed yet, worth a look

- **Edit notes in place:** `Clip.apply_note_modifications` (with `get_all_notes_extended`) keeps note IDs, velocity and probability. Our tools remove and re-add notes instead.
- **Scenes:** `Song.capture_and_insert_scene`; and scene time signatures via `Scene.time_signature_numerator` and `time_signature_denominator`.
- **Drum Racks:** `DrumChain.in_note`, `out_note` and `choke_group`; and `RackDevice.insert_chain`.
- **Grooves:** `Song.groove_pool` and each `Groove`'s timing, random, velocity and quantization amounts.
- **Plug-ins:** `PluginDevice.presets`, `selected_preset_index` and `is_editor_open` (new in 12.4.3).

## Built and verified later (Remote Script 2.14 to 2.16)

Everything in "Not probed yet" above was built in 2.14 to 2.16 (200 tools)
and passed the live check on Live 12.4.16 Intro (2.16.2, 118 of 118 checks).
What the live runs showed:

- **Saving:** `save_live_set` works. The save lives on
  `Live.Licensing.PythonLicensingBridge` (inside the `Live` module, not a
  top-level `Licensing` module). Live keeps one instance; the script finds it
  among the objects Python's garbage collector tracks. `save_current_set`
  writes the file within a few ticks and clears `has_unsaved_changes`. An
  untitled set is refused, since saving it would open the Save As dialog.
  `new_live_set` uses the same object and is not run by the live check,
  because it throws the open set away.
- **Meters:** `output_meter_level` holds its peak for about a second;
  `output_meter_left` and `output_meter_right` are instantaneous. `get_meters`
  reports both (`output_now`).
- **Intro limits:** only two return tracks. Asking for a third opens a modal
  dialog, so the live check skips that step on Intro.
- **Plug-ins:** plug-in browser items have `is_device` false. In this Live,
  Audio Units appear to be off; the VST3 Valhalla Supermassive worked for
  presets and its editor window (open right after loading).
- **Read-only:** `count_in_duration`, `exclusive_arm`, `exclusive_solo` and
  `select_on_launch` can't be set from a script; `get_session_info` reports
  them under `options`.
- **Grooves:** amounts are percentages, as Live shows them.

## Awaiting a live check: `convert_audio_to_midi` (Remote Script 2.21.0)

Built on `Live.Conversions.audio_to_midi_clip(song, audio_clip,
audio_to_midi_type) -> None` (signature and doc from `live-12.4.16.json`;
`AudioToMidiType`: harmony 0, melody 1, drums 2) after
`is_convertible_to_midi(song, audio_clip)`. Unit-tested only. To verify, in a
**new, empty, unsaved Set** (`.agents/skills/test-against-live/SKILL.md`):

1. `get_set_info` shows no `file_path`; otherwise ask the user for an empty
   set (or `new_live_set`, which refuses unsaved changes). `just dev --once`,
   then `get_capabilities` reports 2.21.0 and this checkout's source hash.
   Restart the MCP server too (a running one may predate the tool), or send
   ad hoc with `uv run python -c` through `MCP_Server.connection.send`.
2. Material with a known answer: an audio track, and with `create_audio_clip`
   in slots 0 to 2 a monophonic line of known pitches (melody), a few block
   chords (harmony) and a kick/snare/hat loop (drums). `scripts/live_check.py`'s
   `tone()` writes the simplest: a 220 Hz sine, one A3 (pitch 57) as melody.
3. `convert_audio_to_midi` each with its conversion. Record: the new track's
   index relative to the source (next to it, or at the end?), its name and
   devices, which slot holds the clip (the source's slot?), `notes_count`
   against `get_clip_notes` and the known notes, the wall time, and whether
   the reply came in the same tick or through the Deferred wait.
4. Arrangement: put a clip there (`duplicate_to_arrangement`), convert with
   `arrangement=true`; record where the MIDI clip lands (`clip.view`,
   `start_time` against the source's).
5. Undo: note `track_count`, convert once, `undo` once. One step if the track
   count and every other track are back as before; otherwise count the undos.
6. Limits: a long clip (a minute or more) for the time Live blocks; a MIDI
   clip (refused "not an audio clip"); a silent or very short clip, to see
   what `is_convertible_to_midi` refuses; a `batch` holding the command
   (refused).
7. Write the measured facts into `_convert_audio_to_midi`'s docstring, the
   tool's docstring and `docs/capabilities.md` (dropping "not yet
   verified"), add a case to `scripts/live_check.py`, re-render the
   capability matrix, then delete the scratch tracks and don't save.

## Where the references disagree with this Live

- **Cycling '74 docs:** they list `Clip.loop_jump`, `Clip.notes` and `Clip.playing_status`, which Live's Python API doesn't expose. They omit about 100 members it does, among them `Song.begin_undo_step`, `Track.duplicate_device`, `set_data`/`get_data` and `Application.get_variant`.
- **`ableton-live-stubs` 12.3.6:** they lack 17 members, including `SimplerDevice.replace_sample`, the clip scale properties, `Envelope.create_event` and `PluginDevice.is_editor_open`. Code that uses them will need `# type: ignore` or a stubs update.
- **Licensing class name:** Live 12.4 names one Licensing class
  `StartupDialog` with its docstring glued on, in `__name__` as well, and the
  class has no `__doc__` to strip. Snapshots record the name as Live reports
  it. The report leaves the whole `Licensing` module out.
