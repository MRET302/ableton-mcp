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
- Live has 362 observable properties. We register no listeners, so every tool
  polls.
- 14 probes ran on an empty set. Every candidate below that says "probed"
  worked, except where noted.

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
- **Saving the set:** `Licensing.PythonLicensingBridge.save_current_set` might be the missing save command. It writes the open set to disk, so try it only on a throwaway set, with the user's go-ahead.
- **Scenes:** `Song.capture_and_insert_scene`; and scene time signatures via `Scene.time_signature_numerator` and `time_signature_denominator`.
- **Drum Racks:** `DrumChain.in_note`, `out_note` and `choke_group`; and `RackDevice.insert_chain`.
- **Grooves:** `Song.groove_pool` and each `Groove`'s timing, random, velocity and quantization amounts.
- **Plug-ins:** `PluginDevice.presets`, `selected_preset_index` and `is_editor_open` (new in 12.4.3).
- **Transport:** `Song.continue_playing`. Our `start_playback` calls `start_playing`, which may explain the open "resumes from a stale position" bug.

## Where the references disagree with this Live

- **Cycling '74 docs:** they list `Clip.loop_jump`, `Clip.notes` and `Clip.playing_status`, which Live's Python API doesn't expose. They omit about 100 members it does, among them `Song.begin_undo_step`, `Track.duplicate_device`, `set_data`/`get_data` and `Application.get_variant`.
- **`ableton-live-stubs` 12.3.6:** they lack 17 members, including `SimplerDevice.replace_sample`, the clip scale properties, `Envelope.create_event` and `PluginDevice.is_editor_open`. Code that uses them will need `# type: ignore` or a stubs update.
- **Licensing class name:** Live 12.4 names one Licensing class
  `StartupDialog` with its docstring glued on, in `__name__` as well, and the
  class has no `__doc__` to strip. Snapshots record the name as Live reports
  it. The report leaves the whole `Licensing` module out.
