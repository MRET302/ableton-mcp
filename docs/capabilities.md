# Capabilities

AbletonMCP has 216 tools. Live 12 is the target; it is tested against Live 12.4.16
(Intro edition, and Suite since 2026-12-04: the Python API is the same in
both, [`live-api/devices-12.4.16.json`](live-api/devices-12.4.16.json) lists the devices Suite adds).
What each Live feature maps to (a tool, `lom_get`/`lom_invoke` only, missing, or out of the
API's reach) is in the [capability matrix](live-api/capability-matrix-12.4.16.md).

## Overview

- **Full control of a Live Set.** Saving it, tracks, the mixer, routing, clips, MIDI notes
  with per-note probability and velocity deviation, automation envelopes,
  warp markers, devices and their parameters, racks and Drum Racks, Simpler
  slicing, scenes, the Arrangement, locators, take lanes, the groove pool,
  plug-in presets, recording and transport.
- **Listening.** `capture_and_analyze` records Live's output by resampling and
  measures it: LUFS, true peak, spectrum, key, tempo, onsets, stereo width,
  swing and chords per bar. `compare_audio` diffs two renders, gain-matched so
  a louder mix doesn't read as a tonal change. `get_spectrogram` renders an
  image the model can look at.
- **Events.** Live's own listeners record what changed (transport, tracks,
  devices, clips, selection), and `get_changes` reports it, or waits for the
  next change instead of polling.
- **Real errors and structured results.** A failed call is an MCP error with
  Live's message. Reads return structured data with an output schema, and
  enum settings come back as the names the setters take ("1/16",
  "complex pro"), not Live's integers.
- **Safe to automate.** Every tool carries MCP hints (read-only, destructive,
  idempotent), so a client can approve reads automatically and ask before a
  deletion.
- **Strictly typed.** The server, the scripts and the Remote Script pass
  pyright's strict mode against stubs for Live's Python API (`typings/Live`,
  extended to Live 12.4.16). Ruff and its formatter run on all of it.

## Tools by area

Tools are grouped by area. Every index is 0-based. Devices are addressed by
track and index, or by a path into racks (`device_path` = `[2, 0, 1]` is the
second device in the first chain of the third device); `track_type` picks
regular, return or master tracks.

### The Live Set as a file

- `get_set_info`: the set's file path and name, and whether it has unsaved
  changes
- `save_live_set`: save the set to its file, as Cmd-S does (a set that was
  never saved is refused, since Live would open a Save As dialog)
- `new_live_set`: start a new, empty set; refused while there are unsaved
  changes, since Live would stop to ask whether to save them

### Session, transport and song

- `get_session_info` (also the crossfader, cue volume, count-in and exclusive
  arm/solo settings), `get_transport_state` (beats and bars.beats.sixteenths),
  `get_capabilities` (versions of both halves, Live version and edition)
- `start_playback` (from the playhead or a given beat), `stop_playback`,
  `stop_all_clips`, `back_to_arrangement`
- `set_tempo`, `set_time_signature`, `set_loop`, `set_metronome`
- `get_scale`, `set_scale` (Live 12 global key and scale)
- `set_groove_amount`, `set_swing_amount`
- `undo`, `redo` (they name the action undone)
- `capture_midi` (Live's Capture MIDI)
- `get_meters` (per track and master: the level now, and Live's peak hold),
  `get_performance` (CPU load, per-track impact)
- `store_data`, `get_stored_data`: keep JSON (analysis results, section maps)
  inside the Live Set or on a track, saved with the set

### Tracks and mixer

- `get_track_info` (also frozen, grouped, muted by another solo, panning
  mode, crossfade side), `get_return_tracks`
- `create_midi_track`, `create_audio_track`, `create_return_track`,
  `duplicate_track`, `delete_track`
- `set_track_name`, `set_track_color`, `set_group_fold`
- `set_track_volume`, `set_track_pan`, `set_track_send`, `set_track_mute`,
  `set_track_solo`, `set_track_arm`
- `set_master_volume`, `set_master_pan`, `set_return_volume`,
  `set_return_pan`, `delete_return_track`
- `set_track_panning` (split-stereo, with a pan per channel),
  `set_crossfade_assign`, `set_master_mixer` (crossfader, cue volume)
- `get_track_routing`, `set_track_input_routing`, `set_track_output_routing`
  (by the names Live shows), `set_track_monitoring`

### Session clips

- `create_clip`, `create_audio_clip` (from a file), `duplicate_clip`,
  `delete_clip`, `fire_clip`, `stop_clip`
- `get_clip_info`: length, loop and markers, signature, warp mode and
  markers, launch settings, the clip's scale, gain, pitch, color
- `set_clip_name`, `set_clip_color`, `set_clip_loop`, `duplicate_clip_loop`,
  `crop_clip`, `quantize_clip`
- `set_clip_gain`, `set_clip_pitch`, `set_clip_warping`, `set_clip_ram_mode`,
  `add_warp_marker`, `move_warp_marker`, `remove_warp_marker`
- `set_clip_launch_mode`, `set_clip_launch_quantization`, `set_clip_legato`
- `set_clip_envelope`, `get_clip_envelope`, `clear_clip_envelope` (clip
  automation for any device parameter, as steps or ramps), `set_clip_tempo_envelope`
- `get_clip_envelopes` (which parameters a clip automates),
  `clear_clip_envelope_range`, `clear_all_clip_envelopes`
- `set_arrangement_clip_envelope`: **experimental, does not work in Live
  12.4.16**, which refuses automation on Arrangement clips. It is kept for
  investigation. To automate one section, automate a Session clip and copy
  it into the Arrangement; the copy keeps its envelopes.
- `convert_audio_to_midi`: Live's own Convert Melody / Harmony / Drums to New
  MIDI Track, on a Session or Arrangement audio clip; reports the new track
  and how many notes Live found. **Not yet verified against Live.**

### MIDI notes

- `get_clip_notes`: each note with its id, probability, velocity deviation and
  release velocity
- `add_notes_to_clip`, `add_notes_extended` (probability and humanization)
- `modify_notes`: change notes in place by id, keeping everything not given
- `duplicate_notes` (by id, to a time and/or transposed), `remove_notes_by_id`
- `duplicate_clip_region` (copy a beat range onto another, optionally one
  pitch), `quantize_clip_pitch` (quantize one pitch only)
- `transpose_clip_notes` (all notes or a pitch/time subset)
- `remove_notes_range` (reports how many it removed), `remove_clip_notes`

### Arrangement

- `switch_to_arrangement_view`, `set_arrangement_time`
- `get_arrangement_clips`, `set_arrangement_clip_name`
- `create_arrangement_midi_clip`, `create_arrangement_audio_clip`,
  `duplicate_to_arrangement`, `delete_arrangement_range` (whole clips)
- `clear_arrangement_range` (cuts at the edges), `split_arrangement_clip`,
  `trim_arrangement_clip`, `move_arrangement_clip`
- `write_arrangement_automation`: a track's own volume, pan, send and device
  lanes over a span, with straight, stepped or curved segments. Not for
  return, group or Main tracks, tempo, or erasing a lane; Live's Options >
  Lock Envelopes must be off
- `get_cue_points`, `create_locator` (named, at a beat), `delete_locator`,
  `jump_to_next_cue`,
  `jump_to_prev_cue`, `set_or_delete_cue`
- Take lanes for comping: `get_take_lanes`, `create_take_lane`,
  `create_take_lane_clip`

### Scenes

- `get_scenes` (name, tempo, time signature, empty or not), `create_scene`,
  `delete_scene`, `fire_scene`, `set_scene_name`
- `set_scene_tempo`, `set_scene_time_signature` (applied when the scene
  launches)
- `capture_scene`: the clips playing now into a new scene; `duplicate_scene`

### Devices and parameters

- `insert_device`: any built-in device by name, no browser needed, at a
  position or inside a rack chain; it says when the edition lacks a device
- `load_instrument_or_effect` (by browser URI), `duplicate_device`,
  `move_device` (to another position, track or rack chain), `delete_device`
- `get_device_parameters` (with each switch's choices, automation state, and
  the device's latency and whether it is active), `set_device_parameter` (by index),
  `set_device_parameter_by_name`, `set_device_parameter_display` (by a real
  value: "3.08 kHz", "600 ms", "-6 dB")
- Works on master and return track devices as well as regular tracks

### Racks and Drum Racks

- `get_rack_chains` (each chain's devices; Drum Rack chains also report their
  receive note, play note and choke group), `insert_rack_chain`
- `set_chain_mute`, `set_chain_solo`, `set_chain_name`, `set_chain_color`,
  `set_chain_volume`, `set_chain_pan`
- `get_drum_pads`, `set_drum_pad_mute`, `set_drum_pad_solo`,
  `set_drum_chain` (receive note, play note, choke group)
- `copy_drum_pad` (a pad's sample and devices onto another pad)
- `set_visible_macros`, `randomize_macros`, `get_variations`,
  `store_variation`, `recall_variation`, `delete_variation`; `get_rack_chains`
  also reports mapped macros and return chains

### Simpler and samples

- `get_simpler_info`, `set_simpler_playback_mode`,
  `set_simpler_sample_range`, `set_simpler_warp`, `set_sample_gain`
- `set_simpler_options` (voices, retrigger, pitch bend range)
- `simpler_sample_action`: reverse, crop, double or halve the warp tempo,
  warp as N beats, reset slices
- `set_sample_warp_settings` (grain size, flux, formants, transient settings
  per warp mode)
- `slice_sample` (transient, beat, region or manual), `add_slice`,
  `move_slice`, `remove_slice`, `clear_slices`
- `load_sample_file` (any audio file on disk into a Simpler, Live 12.4+),
  `load_sample_to_device` (from the browser), `load_drum_kit`

### Groove pool

- `get_grooves`, `set_groove` (timing, random, velocity and quantization
  amounts, in percent), `set_clip_groove` (apply or remove a groove)

### Sidechain

- `get_device_sidechain`, `set_device_sidechain` (key a Compressor from
  another track, e.g. the kick). Only Compressor exposes its sidechain
  routing to the API; Gate, Glue Compressor, Auto Filter, Multiband Dynamics
  and Roar are set by hand in Live

### Plug-ins

- `get_plugin_presets`, `set_plugin_preset` (a VST or AU plug-in's own
  presets, and opening or closing its window)

### Recording

- `set_record_mode`, `set_session_record`, `trigger_session_record`,
  `set_arrangement_overdub`, `set_overdub`, `set_punch`
- `set_session_automation_record`, `re_enable_automation`
- `set_clip_trigger_quantization`, `set_midi_recording_quantization`

### Live's dialogs

- `get_dialog`: whether Live shows a dialog, its text and buttons
- `press_dialog_button` (meant for dismissing notices; ask before anything
  that could discard work)

### Selection and views

- `get_selection`, `select_track`, `select_scene`, `select_clip`,
  `select_device`
- `show_view`, `hide_view`, `set_follow_song`

### Browser

- `search_browser` (by name, in one category or all), `get_browser_tree`,
  `get_browser_items_at_path`
- `preview_browser_item`, `stop_preview`

### Sample library

These read the database behind Live's browser (read-only) in the MCP server.
They send nothing to Live, so they work while it is closed, and return file
paths that `load_sample_file` and `create_audio_clip` take.

- `search_samples`: by words in the name, tags, kind (audio, MIDI, clips,
  presets, racks, grooves, …) and folder
- `list_sample_tags`: the tags samples carry, with counts
- `find_similar_samples`: samples that sound like a given one, nearest first,
  from the sound analysis Live stores, optionally within tags or a folder
- `find_duplicate_samples`: groups of samples Live's analysis can't tell
  apart, and whether the files are identical

Live keeps recent changes in a log these tools can't read; the result then has
a `staleness_note`. The database is looked for in
`~/Library/Application Support/Ableton/Live Database` (macOS) or
`%LOCALAPPDATA%\Ableton\Live Database` (Windows); set
`ABLETON_LIVE_DATABASE_DIR` in the MCP server's environment for another folder.

### Listening and analysis

These run in the MCP server. The rich measurements need the `audio` extra
(`uv sync --extra audio`); without it, `analyze_audio` reports peak, RMS and
silence of a WAV.

- `capture_and_analyze`: record Live's output by resampling and measure it.
  Captures start on a bar line (`start_quantum_bars`), so repeated captures of
  a loop line up and compare directly. It reports progress while it records.
- `capture_track_and_analyze`: the same for one track, soloed around the
  capture
- `analyze_audio` (WAV, or AIFF and FLAC with the extra): peak and RMS, crest
  factor, BS.1770-4 integrated and short-term LUFS, loudness range, true
  peak, spectral balance, coarse and fine bands with absolute levels, octave
  bands and spectral tilt, tempo, onsets, key with the top three candidates,
  stereo width and correlation overall and per band, and, given the tempo,
  swing and timing and chords per bar. It warns about clipping, silence, DC
  offset and phase problems.
- `compare_audio`: what changed between two files. Per-band deltas raw and
  gain-matched; LUFS, crest and stereo-width deltas; key and tempo
  differences; flags for clipping (new, or in both), silence, mono collapse
  and phase; a ranked summary in plain language.
- `get_spectrogram`: an image of a file's spectrum over time
- `get_clip_file_path`: where a recorded or resampled clip's audio is on disk

### Events

- `get_changes`: what changed in Live since the last call, from Live's own
  listeners, or with `wait_seconds` the next change (playback stopping, a
  clip starting)

## Using it

With the Remote Script loaded in Live and the server configured in your
client, ask for what you want. Some examples:

- "Make a four-bar drum loop at 92 BPM with a Drum Rack, then listen to it and
  tell me whether the kick and bass fight."
- "Build an arrangement from these scenes: intro, verse, chorus, breakdown,
  outro, with locators at each section."
- "Lower the probability of every other hi-hat to 60% and add a little
  velocity deviation."
- "Give scene 3 a 7/8 time signature."
- "Put a Reverb in a new chain of the Audio Effect Rack on track 2."
- "Capture the master for eight bars, then capture again after you cut 200 Hz
  on the pad, and compare the two."
- "Set the hi-hat pads to choke each other."
- "Which grooves are in the pool? Apply the swing groove to the bass clip."

## Limitations

- `save_live_set` saves only a set that already has a file. Save a new set
  once in Live; from then on the tools can save it.
- Live 12 Intro lacks some devices (EQ Eight, Glue Compressor, Operator,
  Sampler and others). `insert_device` says so rather than failing silently.
- The Remote Script listens on localhost only by default. Anyone who can reach
  its port can drive Live.
- Plug-in presets cover only what a plug-in exposes to Live; many plug-ins
  manage presets in their own window instead.
