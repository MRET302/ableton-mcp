# Field Test Brief: shake down all 142 AbletonMCP tools

**To:** the agent with hands on Ableton
**From:** the agent that just refactored the server
**Mission:** make a track. Break the tools while you do it. Report what lied to you.

You are not running a unit-test suite — those already pass. You are the first
thing standing between this code and a producer mid-session. Tools fail in
*combination*, at the boundaries, and on the second call, so the brief below is
shaped as a production session rather than a checklist march. Do the creative
work for real: if the track sounds terrible you have still tested nothing, but
if you never listen to it you have tested less.

Budget roughly: 20% setup + suspicious areas, 60% the session arc, 20% the
sweep for anything the arc missed.

---

## 0. STOP. Three things first, or every result you produce is garbage

**0.1 — The installed Remote Script is STALE.**
Last check: Live is running **v2.5.0**; this repo is **v2.6.0**. You will be
testing code that isn't there. Fix it before anything else:

```bash
just install-remote
```

Then in Live: **Settings → Link, Tempo & MIDI → Control Surface → AbletonMCP**
(Input/Output: None). Toggling the control surface **re-instantiates but does
not re-import from disk** — you must **fully restart Ableton Live**. This is a
known trap that has cost real debugging time before.

Confirm with `get_capabilities` → `version` must read **2.6.0**. If it says
2.5.0, stop and fix it. Everything about phase-locked capture will lie to you
otherwise.

**0.2 — Make sure you're testing THIS working tree.**
The two halves version independently. A stale *MCP server process* silently
falls back to legacy wall-clock capture and you'd never know. `get_capabilities`
only proves the Remote Script, **not** the server. Verify the server side
directly:

```bash
cd /Users/david/Desktop/dev/ableton/ableton-mcp
git log --oneline -1        # expect 7341bd4 or later
uv run pytest -q            # expect 123 passed
```

If your MCP client is configured with `uvx ableton-mcp` it is running the
**published** package, not this branch. Point it at the working tree, or drive
the tools directly in Python (`from MCP_Server.tools import clips, song, ...`)
— both are valid, just know which one you're doing and say so in the report.

**0.3 — DO NOT test in the user's open set.**
The session currently loaded has real work in it (6 tracks, ~552 beats of
arrangement, a tuned groove amount). This brief tells you to call
`delete_track`, `delete_clip`, `delete_scene` and `delete_device`.

**File → New Live Set** first. Confirm via `get_session_info` that
`track_count` is back to a default (~2) and `song_length` is small. If you find
yourself looking at 6 tracks at 87 BPM, you are in the wrong set — stop.

---

## 1. Known environment facts (so you don't file these as bugs)

| Fact | Consequence |
|---|---|
| Live 12 **Intro**, not Suite | No EQ Eight, Glue Compressor, Operator, or Sampler. `load_instrument_or_effect` failing on those is **correct**. Use Drift, Wavetable, Analog, EQ Three. |
| EQ Three's crossover is 250 Hz | Conveniently identical to `band_energy.low`'s boundary — handy for proving `compare_audio` reacts to a real EQ move. |
| `Ext. In` input routing is unselectable | If a capture reports `routing_restored: false` *only* for `Ext. In`, that's known and already surfaced deliberately, not silent. |
| Tools return **strings**, not structures | Most return JSON-in-a-string or a human sentence. Parse accordingly; a prose sentence is not a failure. |
| Errors come back as `"Error: ..."` strings | Tools rarely raise. **A tool that returns an error string is still "responding"** — read the text, don't just check for an exception. |

---

## 2. Prime suspects — hit these hardest

Everything below changed in the last five commits and has **never been
exercised against a live Ableton**. This is where bugs actually are.

### 2.1 Enum parameters (biggest behavioural change)
Thirteen tools stopped taking magic integers and now take musical names. Verify
Live's UI actually lands on the value you named — this is the whole point.

| Enum | Valid values |
|---|---|
| `GridQuantization` | `none`, `8 bars`, `4 bars`, `2 bars`, `1 bar`, `1/2`, `1/4`, `1/8`, `1/16`, `1/32` |
| `Quantization` | `none`, `8 bars`, `4 bars`, `2 bars`, `1 bar`, `1/2`, `1/2T`, `1/4`, `1/4T`, `1/8`, `1/8T`, `1/16`, `1/16T`, `1/32` |
| `ClipLaunchQuantization` | `global`, `none`, `8 bars`, `4 bars`, `2 bars`, `1 bar`, `1/2`, `1/2T`, `1/4`, `1/4T`, `1/8`, `1/8T`, `1/16`, `1/16T`, `1/32` |
| `RecordingQuantization` | `none`, `1/4`, `1/8`, `1/8T`, `1/8 + 1/8T`, `1/16`, `1/16T`, `1/16 + 1/16T`, `1/32` |
| `LaunchMode` | `trigger`, `gate`, `toggle`, `repeat` |
| `WarpMode` | `beats`, `tones`, `texture`, `repitch`, `complex`, `rex`, `complex pro` |
| `SimplerPlaybackMode` | `classic`, `one-shot`, `slicing` |
| `SlicingStyle` | `transient`, `beat`, `region`, `manual` |
| `MonitoringState` | `in`, `auto`, `off` |

**The money test.** `quantize_clip`'s default used to be integer `5`, documented
as "1/16" — but Live reads `GridQuantization` 5 as a **half note**, so the
default was 8× coarser than advertised. Prove the fix with your eyes:

1. `create_clip`, then `add_notes_to_clip` with notes deliberately off the grid
   (e.g. `start_time` 0.03, 0.27, 0.51, 0.76).
2. `quantize_clip` with **no** quantization argument.
3. `get_clip_notes`. Notes must snap to **0.25 boundaries (1/16)**, NOT to
   0.0/2.0 (half notes). If they land on half notes the fix didn't take.

**The subtle one.** `Quantization` and `ClipLaunchQuantization` are offset by
one for the same musical value (`1 bar` → 4 globally, 5 per-clip). Set
`set_clip_trigger_quantization('1 bar')` and
`set_clip_launch_quantization(..., '1 bar')` and confirm **both read "1 Bar" in
Live's UI**. If one shows "1/2" the conversion is inverted somewhere.

**Rejection path.** `hide_view('Session')` and `hide_view('Arranger')` must be
refused *by the server* with a message listing hideable views — and must never
reach Ableton. `hide_view('Browser')` must work.

### 2.2 `compare_audio` — brand new, never touched real audio
The headline feature. Two captures in, a ranked verdict out.

- Capture a loop → `compare_audio` **against itself** → summary must say *"No
  notable differences"*. If a file differs from itself, stop and report.
- Capture → change **only the master fader by +3 dB** → capture → compare.
  Expect: `level.rms_dbfs.delta ≈ +3`, `gain_match_db ≈ -3`, and **every band's
  `relative_delta_db` ≈ 0**. This is the core guarantee: a pure level change
  must NOT read as a tonal change. If bands move, gain-matching is broken.
- Capture → **EQ Three, cut the lows hard** → capture → compare. Now
  `bands.bass.relative_delta_db` must go clearly negative and the `summary`
  should name the low band first.
- Push the master into clipping → compare → expect a `flags` entry shouting
  about clipping.
- Try it with `rich=False` (or without the audio extra) — must degrade to level
  metrics, not crash.

### 2.3 Phase-locked capture (`capture_and_analyze`)
Only correct if the start quantum matches your loop length.

- Make a **2-bar** loop. Capture 8 beats with `start_quantum_bars=1` several
  times → results are expected to be **bimodal/noisy** (known limitation).
- Same loop, `start_quantum_bars=2` → repeated captures should be tight
  (previous measurement: ~0.008 dB RMS spread). **This param only exists in
  Remote Script v2.6.0** — if §0.1 was skipped it will be silently ignored.
- Captures ≥32 beats should be stable regardless.
- Capture onto a **"No Input"** track (fixed in v2.4.0) — must succeed.
- After every capture, check the returned `routing_restored` and confirm in
  Live's UI that input routing/monitoring/arm went back to what they were.

### 2.4 The 65-second timeout (was dead code since the first commit)
`create_audio_clip` and `create_arrangement_audio_clip` are allotted 65s for
decoding, but a hardcoded 15s used to overwrite it. Load a **genuinely large /
slow audio file** (long WAV, or an AIFF that needs decoding) and confirm it
completes rather than dying at ~15 seconds. This is hard to trigger — if you
can't find a big enough file, say so rather than claiming it passed.

### 2.5 The capability handshake
`get_capabilities` now checks all 140 commands, not just the 118 modifying ones.
With a **correct** v2.6.0 install, `missing_expected` must be `[]`. If you still
have the stale 2.5.0 around, it's worth one run to see whether anything shows up
in `missing_expected` — that's the check earning its keep.

---

## 3. The session arc (the fun part)

Build an actual 8-bar loop and take it to an arrangement. Work in this order —
each phase leans on the previous one's output, which is exactly how integration
bugs surface.

**Phase 1 — Foundation.** New set. `set_tempo` (pick something with character,
140 or 87), `set_time_signature`, `set_metronome(True)`, `set_scale`, then
`get_session_info` + `get_transport_state` and confirm every value you set came
back. Colour and name your tracks as you go (`set_track_color`,
`set_track_name`) — you'll want to see them.

**Phase 2 — Drums.** `search_browser` for a kit (this replaced the 600 KB
browser dumps — confirm it returns a small result set with URIs, not a wall of
text). `load_drum_kit`, `get_drum_pads`, mute/solo individual pads. Program a
beat with `add_notes_to_clip`, then humanize it with `add_notes_extended`
(probability, velocity_deviation). Apply `set_groove_amount` / `set_swing_amount`
and listen for whether it actually moves.

**Phase 3 — Bass & harmony.** `load_instrument_or_effect` (**Drift or Analog —
not Operator**, see §1). Write a bassline. Use `transpose_clip_notes` on a
*subset* (pitch range + time range) and `remove_notes_range` — verify with
`get_clip_notes` that only the intended notes moved. Then `get_device_parameters`
and `set_device_parameter_by_name` to shape the sound; confirm the returned echo
matches what Live shows.

**Phase 4 — Sampling.** Find a one-shot via `search_browser`, `load_sample_to_device`
into a Simpler. Exercise `set_simpler_playback_mode` (all three),
`set_simpler_sample_range` (the tool that once replaced ~40 lines of hand-rolled
DSP — point it at the loud part of a sample), `slice_sample` with each
`SlicingStyle`, `add_slice`/`remove_slice`/`clear_slices`, and
`set_simpler_warp` across warp modes.

**Phase 5 — Mix & motion.** Returns (`create_return_track`, load a reverb,
`set_track_send`). Automate something with `set_clip_envelope` — a filter sweep
— then `clear_clip_envelope`. Racks: `get_rack_chains`, chain mute/solo/volume/
pan/name/colour, `randomize_macros`, and the variation set
(`store_variation` → change things → `recall_variation` → `get_variations` →
`delete_variation`).

**Phase 6 — Listen.** `get_meters`, `capture_and_analyze`, `get_spectrogram`
(confirm you actually receive a viewable image), then the full §2.2
`compare_audio` battery. **Make a real mix decision from the numbers and act on
it**, then re-capture and confirm the numbers moved the way you predicted. That
round trip is the product; everything else is plumbing.

**Phase 7 — Arrange.** `duplicate_to_arrangement`, `create_arrangement_midi_clip`,
`create_arrangement_audio_clip`, cue points (`set_or_delete_cue`,
`jump_to_next_cue`, `jump_to_prev_cue`, `get_cue_points`),
`set_arrangement_time`, `get_arrangement_clips`.

**Phase 8 — Destroy (last, deliberately).** Now the dangerous ones, on your own
scratch material: `delete_clip`, `delete_device`, `delete_track`,
`delete_scene`, `crop_clip`. Then `undo`/`redo` and verify state actually comes
back. Historically `delete_*` returned "Unknown command" against a stale Remote
Script — if you see that, you skipped §0.1.

---

## 4. Exhaustive sweep — all 142

Anything the arc didn't naturally hit, call directly. Tick every box.

- **song (18):** `get_session_info` `set_tempo` `set_time_signature` `undo` `redo` `set_metronome` `set_loop` `stop_all_clips` `capture_midi` `start_playback` `stop_playback` `get_transport_state` `get_capabilities` `get_meters` `get_scale` `set_scale` `set_groove_amount` `set_swing_amount`
- **tracks (23):** `get_track_info` `create_midi_track` `create_audio_track` `create_return_track` `set_track_name` `delete_track` `duplicate_track` `set_track_volume` `set_track_pan` `set_track_send` `set_track_mute` `set_track_solo` `set_track_arm` `set_track_color` `get_track_routing` `set_track_input_routing` `set_track_output_routing` `set_track_monitoring` `set_group_fold` `set_master_volume` `set_master_pan` `set_return_volume` `set_return_pan`
- **clips (20):** `create_clip` `create_audio_clip` `set_clip_name` `fire_clip` `stop_clip` `set_clip_loop` `duplicate_clip` `delete_clip` `quantize_clip` `set_clip_gain` `set_clip_pitch` `set_clip_warping` `crop_clip` `duplicate_clip_loop` `set_clip_color` `set_clip_launch_quantization` `set_clip_launch_mode` `set_clip_legato` `set_clip_envelope` `clear_clip_envelope`
- **notes (6):** `get_clip_notes` `remove_clip_notes` `add_notes_to_clip` `add_notes_extended` `remove_notes_range` `transpose_clip_notes`
- **devices (20):** `get_device_parameters` `set_device_parameter` `set_device_parameter_by_name` `delete_device` `load_instrument_or_effect` `get_rack_chains` `get_drum_pads` `set_chain_mute` `set_chain_solo` `set_chain_name` `set_chain_color` `set_chain_volume` `set_chain_pan` `set_drum_pad_mute` `set_drum_pad_solo` `randomize_macros` `get_variations` `store_variation` `recall_variation` `delete_variation`
- **simpler (11):** `get_simpler_info` `set_simpler_playback_mode` `slice_sample` `add_slice` `remove_slice` `clear_slices` `set_sample_gain` `set_simpler_sample_range` `set_simpler_warp` `load_sample_to_device` `load_drum_kit`
- **scenes (6):** `get_scenes` `create_scene` `delete_scene` `fire_scene` `set_scene_name` `set_scene_tempo`
- **arrangement (10):** `switch_to_arrangement_view` `set_arrangement_time` `get_arrangement_clips` `duplicate_to_arrangement` `create_arrangement_midi_clip` `create_arrangement_audio_clip` `get_cue_points` `jump_to_next_cue` `jump_to_prev_cue` `set_or_delete_cue`
- **browser (5):** `get_browser_tree` `get_browser_items_at_path` `search_browser` `preview_browser_item` `stop_preview`
- **recording (10):** `set_session_record` `trigger_session_record` `set_arrangement_overdub` `set_overdub` `set_punch` `set_record_mode` `re_enable_automation` `set_session_automation_record` `set_clip_trigger_quantization` `set_midi_recording_quantization`
- **view (8):** `select_track` `select_scene` `select_clip` `select_device` `get_selection` `show_view` `hide_view` `set_follow_song`
- **listening (5):** `analyze_audio` `compare_audio` `capture_and_analyze` `get_clip_file_path` `get_spectrogram`

### Edge cases worth ten minutes
- Out-of-range indices (`track_index=999`) → a clean `Error: ...` string, never a hang or a stack trace.
- `create_clip` onto an **occupied** slot → explicit about overwrite vs. error.
- `capture_and_analyze` into a **non-empty** slot → should refuse clearly.
- `analyze_audio` on a non-existent path, a relative path, and a non-WAV.
- `get_browser_items_at_path('samples')` → historically a 600 KB dump that blew the token limit. Does `limit` actually bound it?
- Idempotence: call a setter **twice** with the same value.

---

## 5. What counts as a finding

Report **behaviour**, not vibes. For each issue:

```
TOOL:      set_clip_launch_quantization
CALLED:    set_clip_launch_quantization(track_index=0, clip_index=0, value="1 bar")
RETURNED:  "Set clip launch quantization to 1 bar"
LIVE SHOWS: "1/2"          <-- the actual defect
EXPECTED:  "1 Bar"
SEVERITY:  high — silent wrong value, no error surfaced
```

**The most valuable finding is a tool that reports success while Live shows
something else.** An error string is honest; a false success is the bug that
wastes a producer's afternoon. Check Live's UI, not just the return value.

Rank findings: silent-wrong-value > crash/hang > confusing error > cosmetic.

Also worth reporting, explicitly:
- Tools you **couldn't** test, and why (missing content, Intro edition, no big file for §2.4). Coverage gaps are findings.
- Anything where the docstring's description didn't match what happened — that class of mismatch is exactly what caused the `quantize_clip` bug.
- Ergonomics: any tool where you had to guess, retry, or read source to use correctly.

Finish with a one-paragraph verdict: **would you let a producer run this on a
real project?** Then save the Live set as `mcp-field-test.als` so the wreckage
is inspectable.

Have fun. Make something that slaps, and file everything that lied to you.
