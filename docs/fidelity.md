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
- The full run (writable, round trip, undoable, dedicated commands, known
  limits) has not been run yet: it needs an empty set.
