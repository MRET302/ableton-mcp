# Fidelity matrix

`scripts/fidelity_matrix.py` checks, property by property, whether Live does
what a write reports. Results are in `data/fidelity/`. The format below is
stable (`format_version` 1); the liveform tool reads it.

## Running it

```bash
uv run python scripts/fidelity_matrix.py              # full run: needs a new, empty set
uv run python scripts/fidelity_matrix.py --read-only  # reads only: safe on any set
```

A full run adds two tracks (MIDI with a clip, audio with a 4 s test tone and
EQ Eight), two scenes and an Arrangement clip, fuzzes every settable
property, and deletes what it made. It refuses a saved set unless
`--allow-set <name>` names it. `--trials` (default 3) values per property,
`--seed` (default 12416) makes a run reproducible, `--max-parameters`
(default 40) caps the device parameters examined.

## What it measures

For each `(class, property)` on each examined object (`path`, a `lom_get`
path):

| column | values | meaning |
|---|---|---|
| `readable` | true/false | `lom_get` returned a value; `read_error` has Live's refusal (often by kind: "Gain is only available for Audio Clips") |
| `settable` | true/false | the API dump marks it settable |
| `writable` | `yes` / `no` / `skipped` / `n/a` | a generated value was accepted by `lom_invoke`; `skipped` has a `note` (starts recording, object-valued, ...) |
| `roundtrip` | `exact` / `close` / `clamped` / `quantized` / `differs` / `refused` / `n/a` | the worst outcome over the trials, comparing the value written with a read ~150 ms later |
| `settles_later` | true/false | the read-back in the write's own reply differs from the later read |
| `undoable` | `yes` / `no` / `unclear` / `n/a` | after the write, `undo` restored the old value (`yes`), or reverted the step before it instead (`no`) |

How undoability is told apart: before each write, a scratch scene is renamed
in a step of its own. After the write, one `undo` runs. If the property is
back at its old value and the scene keeps its new name, the write was the
undone step (`yes`). If the property keeps the written value and the scene
name reverted, the write was not recorded (`no`). Anything else is
`unclear`. The property is then put back explicitly.

Values come from a small model (`propose`): booleans flip; names get
`fz-<hex>`; device parameter values are drawn inside `min`..`max` (whole
steps when quantized); enums come from a known choice list; other floats are
drawn from a known range or perturbed. Object-valued properties (routings,
`groove`) are not fuzzed.

Besides properties, `dedicated` exercises the dedicated setter commands
(`set_tempo`, `set_track_volume`, `set_clip_loop`, ...) and sets
`success_but_wrong` when a command reported success but a read-back
disagrees. `known_limits` checks the documented limits: Arrangement clips
refuse envelopes; parameters with `value_items` need raw values; the
Vocoder's carrier source is not a parameter. "Unwarped audio clips don't
play envelopes" needs playback and listening, so the script does not re-test it.

## File format

`fidelity-<live version>-<edition>[-readonly].json`:

```text
{format_version, live_version, edition, remote_script_version, source_hash,
 set: {saved_before}, read_only, seed, trials, taken,
 counts: {properties, readable, settable, writable{...}, roundtrip{...},
          undoable{...}, settles_later, dedicated_success_but_wrong},
 rows: [{cls, prop, path, readable, value, read_error, settable, writable,
         roundtrip, settles_later, undoable, note,
         trials: [{value, accepted, error, reply_value, readback,
                   readback_later, outcome, undo}]}],
 dedicated: [{command, params, accepted, error?, reply?,
              checks: [{path, expected, readback, outcome}], success_but_wrong}],
 known_limits: [{limit, expected, observed, error}]}
```

The `.csv` has one row per property: class, property, path, readable,
settable, writable, roundtrip, settles_later, undoable, note (or the read
error). A read-only run writes no string values (they would be the open
set's names and paths), only `<str>`.

## Results so far

- `fidelity-12.4.16-suite-readonly.json` (2026-12-04, Remote Script 2.19.0):
  578 properties on 28 objects of the open song, 532 readable. Each of the 46
  unreadable ones is a refusal by kind: audio-clip-only properties on a MIDI
  clip, main-track-only mixer properties, `value_items` on a continuous
  parameter, `default_value` on a quantized one, input meters on a MIDI
  track, `fold_state` on a non-group track. 171 are settable; 35 of those are
  skipped by design.
- `fidelity-12.4.16-suite.json` (2026-12-04, Remote Script 2.19.0, empty
  unsaved set, 5 trials, at most 400 parameters): 1320 properties, 1185
  readable, 277 settable.
  - Writable: 163 yes, 71 refused, 8 n/a, 35 skipped by design. 69 of the
    71 refusals are display strings written to `DeviceParameter.value`,
    which takes only floats (a known limit, below). The other 2 are mixer
    properties on a track without chains.
  - Round trip: 94 exact, 61 close, 8 differ. Close means Live stores
    float32, e.g. tempo 83.8 reads back 83.80000305.
  - The 8 that differ:
    - `back_to_arranger` (song and track) is accepted and reads back
      false; it is a trigger, not a setting.
    - `scale_name` (song and clip) accepts any string and keeps "Major":
      only Live's own scale names are taken.
    - `color` (track and clip) snaps to Live's palette: 0x123456 reads back
      0x3C3C3C. Palette colors read back exact.
  - Settles later (the read right after the write is stale, a later read is
    right): `current_song_time`, `loop`, `overdub`, `punch_in`, `punch_out`,
    `session_automation_record`.
  - Not undoable: transport and recording state (`current_song_time`,
    `loop`, `loop_start`, `loop_length`, `start_time`, `metronome`,
    `overdub`, `arrangement_overdub`, `punch_in`/`punch_out`,
    `session_automation_record`, `midi_recording_quantization`), the song's
    scale (`root_note`, `scale_mode`, `scale_name`), `back_to_arranger`, and
    `Track.solo`. `DeviceParameter.value` is unclear: some parameters undo,
    some don't.
  - Dedicated commands: 2 succeed with a wrong result. `set_track_color` and
    `set_clip_color` report success for 0x123456 but store the nearest
    palette color. Their reply does carry the stored color (3947580), so a
    client that reads the reply can tell.
  - Known limits re-confirmed:
    - Arrangement clips refuse envelopes.
    - `value_items` parameters take raw values, not display strings.
    - The Vocoder's carrier source is not a parameter.
    - Not re-tested: unwarped audio clips don't play envelopes (it needs
      playback and listening).
