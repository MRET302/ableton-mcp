# Field Test Report: 142 AbletonMCP tools against Live 12 Intro

**Date:** 2026-07-26
**Remote Script:** v2.6.0 (140 commands, `missing_expected: []`)
**MCP server:** working tree @ `7341bd4`, editable install, PID started 14:11
**Tests:** `uv run pytest -q` → 123 passed
**Coverage:** 141 / 142 tools called. Only `create_return_track` could not succeed.

---

## 0. Setup — one trap fired before testing began

The brief's §0.1 was already satisfied (Remote Script was 2.6.0, no reinstall
needed). **§0.2 was not.** The MCP server process had been started at 23:04:14,
eight minutes *before* commit `99142b7` ("name Live's integer enums, fixing a
wrong quantize grid") landed at 23:12. Because the editable install imports from
the working tree at process start, the running server was frozen four commits
behind and still served:

```
quantize_clip(quantization: integer = 5)
  "quantization: Live GridQuantization value (e.g. 3=1/8, 4=1/8T, 5=1/16, 7=1/32)"
```

That docstring *is* the bug the commit fixed. Had the run continued, §2.1, §2.4
and §2.5 would all have measured dead code and "reproduced" a bug that no longer
exists. Restarting the client fixed it.

**This is the single most important operational finding:** `get_capabilities`
proves only the Remote Script. Nothing in the tool surface reports the *server's*
own version, so a stale server is invisible from inside the tools. A
`server_version` field in `get_capabilities` output would have caught this in one
call.

---

## 1. Findings, ranked

### F1 — `compare_audio` summary reports key changes that did not happen
**Severity: medium-high** (false positive in the field a producer reads)

```
TOOL:       compare_audio
CALLED:     A = capture at master 0.85, B = same audio at master 0.925 (+3 dB)
RETURNED:   summary: ["master +3dB is 3.0 dB louder overall (gain-match: -3.0 dB)",
                      "Key differs: before F# minor vs master +3dB G minor"]
ACTUAL:     Identical audio. Only the master fader moved.
EXPECTED:   No tonal/key claim.
```

Fired **three times** in this session on three different pairs:
- pure +3 dB gain change: `F# minor` → `G minor`
- EQ low-cut: `F# minor` → `E major`
- real mix move on genuine A-minor material: `A minor` → `F# minor`

`analyze_audio` exposes `key_confidence` (0.567–0.605 on this material).
`compare_audio`'s `tonal` block drops it entirely, so nothing downweights a
meaningless estimate on percussive content. Suggest gating the "Key differs"
line on both files' confidence, and surfacing `key_confidence` in `tonal`.

### F2 — `compare_audio` summary ignores its own `spectral` block
**Severity: medium** (false negative — the mirror image of F1)

```
TOOL:       compare_audio
CALLED:     A = clip with a 5-point LP Freq filter sweep, B = same clip, envelope cleared
RETURNED:   summary: ["No notable differences (all deltas below ~1 dB)."]
BUT:        spectral.spectral_centroid_hz  3537.4 -> 3325.7  (-211.7)
            spectral.spectral_rolloff_hz   7411.6 -> 6873.2  (-538.4)
EXPECTED:   The summary to mention the tonal shift.
```

For scale: a pure gain change moved the centroid by 2.8 Hz, so -212 Hz is ~75×
the noise floor. The summary is computed from level/band/crest/clipping/key only.
A filter sweep — the most common automation move there is — is invisible to it.

### F3 — Six mute/solo setters structurally cannot report a refused change
**Severity: medium**

Every one of these Remote Script handlers deliberately reads back the post-set
value and returns it:

```python
# AbletonMCP_Remote_Script/__init__.py:1846
pad.mute = bool(mute)
return {"pad_note": pad_note, "name": pad.name, "mute": pad.mute}
```

Every one of the six corresponding MCP wrappers throws that away and formats the
message from the **request argument**:

```python
# MCP_Server/tools/devices.py:384
return f"{'Muted' if mute else 'Unmuted'} pad '{result.get('name', pad_note)}'"
```

Sites: `devices.py:210, 239, 384, 413`, `tracks.py:187, 204`.

The verification work is already done and paid for; the server discards it. Fix
is one line each — read `result['mute']` / `result['solo']`.

**Motivating observation (not reproduced):** early in the session
`set_drum_pad_mute(pad 42, mute=False)` returned `"Unmuted pad 'Closed Hi Hat'"`,
but ~10 minutes later both `get_drum_pads` and `get_rack_chains` still reported
that pad/chain muted. A later identical call worked. I could not reproduce it in
6 concurrent trials or in sequential solo/mute interleavings, so I am **not**
claiming a deterministic bug — but this is exactly the divergence class the
wrapper is incapable of surfacing.

### F4 — `set_track_arm(arm=False)` errors on tracks that cannot be armed
**Severity: low-medium**

```python
# AbletonMCP_Remote_Script/__init__.py:1410
if not track.can_be_armed:
    raise Exception("Track %d cannot be armed" % track_index)
track.arm = bool(arm)
```

The guard fires regardless of direction. *Disarming* a non-armable track should
be a no-op. Concretely: after `set_track_input_routing(track, 'No Input')`, a
"disarm everything" cleanup loop errors out. Guard should be `if arm and not
track.can_be_armed`.

### F5 — `set_device_parameter_by_name` requires invisible trailing whitespace
**Severity: medium (ergonomics)**

The 909 Core Kit's first macro is literally named `'Low Gain  '`.

```
set_device_parameter_by_name(..., 'Low Gain',   70) -> Error: Parameter 'Low Gain' not found
set_device_parameter_by_name(..., 'Low Gain  ', 70) -> Set 'Low Gain  ' to 70.0 (1.6 dB)
```

The trailing spaces are invisible in `get_device_parameters` output — the very
tool the docstring tells you to use to discover names. Matching should strip, or
fall back to a stripped comparison.

### F6 — `analyze_audio` cannot read `.aif`, and says so cryptically
**Severity: medium (ergonomics / chaining)**

```
analyze_audio('/…/Clapping Flamenco 120 bpm.aif')
  -> "Error analyzing audio: file does not start with RIFF id"
```

A raw `wave` module error. It matters because it breaks chaining: both
`get_simpler_info` and `get_clip_file_path` hand back `.aif` paths from Live's
own Core Library, and those are the documented ways to find a file to analyze.
Should say "only WAV is supported (got .aif)" — or decode AIFF.

For contrast, the other two path errors are excellent:
```
"Error: file not found: /Users/david/does-not-exist.wav"
"Error: path must be absolute (got: relative/path.wav)"
```

### F7 — `load_drum_kit` cannot load a specific drum kit
**Severity: low-medium (docstring mismatch)**

Docstring: *"Load a drum rack and then load a specific drum kit into it."*
Actual: `kit_path` must be a **folder**, and it loads `loadable_kits[0]` —
whichever happens to be first. There is no way to name the kit you want.

```
load_drum_kit(0, 'query:Drums#Drum%20Rack', 'drums/909 Core Kit.adg')
  -> "Loaded drum rack but no loadable drum kits found at 'drums/909 Core Kit.adg'"
```

Also: step 1 has already loaded a bare Drum Rack by the time step 3 fails, so a
failed call leaves a device behind. (It does *not* stack on retry — verified.)
`load_instrument_or_effect` with the kit URI directly works perfectly and is
what I used instead.

### F8 — `get_clip_notes` cannot read back what `add_notes_extended` writes
**Severity: low-medium (no read path)**

`add_notes_extended` accepts `probability`, `velocity_deviation`,
`release_velocity`. `get_clip_notes` returns only pitch/start/duration/velocity/
mute. Humanization can be written but never verified or round-tripped.

This also bit me as a *tester*: probabilistic ghost notes made my drum loop
non-deterministic, which silently contaminated my first capture-stability
measurements until I worked out why. With no read path there is no way to notice.

### F9 — `set_simpler_warp` never confirms `warp_mode`
**Severity: low**

`warp_mode` is sent (`simpler.py:223`) and applied (`__init__.py:2642`), but the
return is `f"Set Simpler warping to {result.get('warping', warping)}"` — the mode
is never echoed, and `get_simpler_info` doesn't expose it. Zero feedback.
(Invalid modes *are* honestly rejected: `'rex'` → "Invalid warp mode".)

### F10 — Setters take names, getters return raw integers
**Severity: low (consistency)**

The enum refactor covered the write path but not the read path:

| Setter takes | Getter returns |
|---|---|
| `set_clip_trigger_quantization('1 bar')` | `get_transport_state.clip_trigger_quantization: 4` |
| `set_simpler_playback_mode('slicing')` | `get_simpler_info.playback_mode: 2` |
| `set_track_monitoring('off')` | `get_track_routing.monitoring_state: 2` |

You must keep the enum table by hand to interpret your own reads.

### F11 — Validation errors are labelled as communication errors
**Severity: low (cosmetic, but misleading)**

```
"Error setting device parameter by name: Communication error with Ableton:
 Parameter 'Filter Cutoff' not found on device 'Drift'"
```

Nothing failed to communicate. The transport worked perfectly; Live rejected the
value. During debugging this actively points in the wrong direction.

### F12 — Minor
- `remove_notes_range` returns prose with no count, while `transpose_clip_notes`
  returns "Transposed 1 notes". You cannot tell whether a removal matched anything.
- `create_return_track` fails with bare "Couldn't create track." It's Live Intro's
  2-return limit; the message should say so.
- `get_browser_tree` returns a human string; `search_browser` and
  `get_browser_items_at_path` return JSON. Same domain, three shapes.

---

## 2. What passed, and passed well

**The money test (§2.1) — PASS.** `quantize_clip` with no argument:
`0.03→0.0, 0.27→0.25, 0.51→0.5, 0.76→0.75`. Exact 1/16 boundaries. The old
integer default would have collapsed all four onto 0.0/2.0.

**The subtle one — PASS.** `set_clip_trigger_quantization('1/4')` → Live raw `7`;
`('1 bar')` → raw `4`. Both correct on the `Quantization` scale. The per-clip
side sends `5` per `live_enums.py:104`, matching the documented offset — though
see coverage gaps, there is no read path to confirm it in Live.

**Rejection path — PASS.** `hide_view('Session'/'Arranger')` refused server-side
at `view.py:118`, before `send()`, with the hideable list. Never reaches Ableton.
Invalid enums are rejected by Pydantic with the full valid set enumerated.

**Phase-locked capture (§2.3) — PASS, decisively.** On a deterministic loop,
capturing 4 beats of a 2-bar loop:

| quantum | RMS dBFS | spread |
|---|---|---|
| 1 bar | -21.552, **-21.385**, -21.553 | **0.168 dB, clearly bimodal** |
| 2 bars | -21.554, -21.554, -21.552 | **0.0024 dB** |

~70× tightening. Note that the brief's suggested test (8 beats of a 2-bar loop)
*cannot* discriminate — a capture of exactly one loop period is phase-invariant
in RMS, and both settings looked equally tight until I shortened the capture.
Captures of ≥32 beats are stable for the same reason.

Capture length is exact: 8 beats @ 140 BPM → `duration_s: 3.4285714285714284`.
Key detection on the full mix correctly returned **A minor**, matching the
bassline I wrote.

**`compare_audio` core guarantee (§2.2) — PASS.** A pure +3.003 dB fader move:
`rms delta +3.0`, `lufs delta +3.0`, `gain_match_db -3.0`, and every band's
`relative_delta_db` within ±0.1 of zero. Gain-matching does exactly what it
claims. Self-comparison returns all-zero deltas and "No notable differences".
EQ Three low-cut produced `sub -66.7 dB` / `bass -9.0 dB` gain-matched with the
low band named first, and the 250 Hz crossover clearly visible. Clipping raises
`flags: ["slammed CLIPS and clean does not"]`, ranked first. `rich=False`
degrades cleanly to level metrics.

**The round trip — PASS.** Diagnosed a real problem from the numbers (sub 55.2%
+ bass 41.1% = **96.3% of all energy below 250 Hz**, high_mid 0.44%), confirmed
it visually with `get_spectrogram`, made a mix decision, and predicted the
result. Outcome: `sub` -2.53 dB ✅, `high_mid` +7.57 ✅, `high` +9.17 ✅,
centroid 1490→2330 Hz ✅, `bass` predicted negative but came back +1.57 ❌ — my
model was wrong (EQ Three's shelf pulled mostly sub, so gain-matching lifts
60–250 Hz relatively), the tool was right. **That is the strongest evidence in
this report that the measurement stack is trustworthy.**

**Everything destructive — PASS.** `delete_clip/device/track/scene`, `crop_clip`
all worked with named echoes. `undo` → `redo` → `undo` round-tripped a deleted
EQ Three exactly. No "Unknown command" anywhere.

**Variations — PASS.** store → 6, `randomize_macros` changed all 8 named macros,
`recall_variation` restored the pre-randomize state **exactly** (zero diff across
every parameter), delete → 5.

**Edge cases — all clean.** `track_index=999` → "Track index out of range".
Occupied slot → "Clip slot already has a clip". Capture into non-empty slot →
"Clip slot already has a clip; pick an empty slot to record into". Bad routing
name, bad parameter name, out-of-range value, non-group `set_group_fold` — every
one a specific error string. No hangs, no stack traces, no silent no-ops.
Setters are idempotent. `limit` bounds the browser properly (147 total → 20
returned, `truncated: true`); `search_browser` returns small structured results
with URIs, not the old 600 KB dumps.

**The `Ext. In` warning is honest.** `get_track_routing` confirms
`available_inputs` genuinely lacks "Ext. In", which is exactly why capture can't
restore it — and it says so in `warning` rather than failing silently.

---

## 3. Coverage gaps (per §5, reported as findings)

- **§2.4, the 65 s timeout — code-verified, NOT empirically triggered.** The fix
  is present and correctly wired: `connection.py:164` threads the per-command
  budget into `receive_full_response`, applied at line 89; both
  `CREATE_AUDIO_CLIP` and `CREATE_ARRANGEMENT_AUDIO_CLIP` get 65 s. But the
  largest audio on this machine is 36 MB and imports in **0.70 s** — three orders
  of magnitude below the old 15 s ceiling. I could not construct a real failure,
  and I am not claiming a pass I did not observe.
- **`create_return_track` — could not succeed.** Live 12 Intro caps return tracks
  at 2 and the set already had both. Untestable on this edition.
- **Per-clip launch quantization — verified by source, not by eye.** No getter
  exposes `Clip.launch_quantization` and `get_track_info`'s clip dict carries only
  `name/length/is_playing/is_recording`. The global half is confirmed against
  Live's raw value; the per-clip half rests on `live_enums.py:104`.
- **`probability` / `velocity_deviation` / `warp_mode`** — written, never readable
  (F8, F9).
- **I did not literally look at Live's UI.** I verified against Live's own API
  values via a direct socket, which is what the UI renders — but where the brief
  says "check Live's UI", that distinction is worth stating plainly.

---

## 4. Verdict

**Yes — with one caveat about the summary line.**

The measurement stack is the real product here and it earned its keep. The
gain-matching guarantee holds to ±0.1 dB, `start_quantum_bars` turns a 0.168 dB
bimodal mess into 0.0024 dB, captures are sample-exact in length, and the
analysis correctly overruled my own wrong prediction about what an EQ move would
do. Errors are consistently honest: in a full sweep of 141 tools plus deliberate
abuse, I found **no case of a tool returning a plainly wrong value while claiming
success** — the closest is F3, which is a structural inability to report a
refusal rather than an observed lie.

The caveat: `compare_audio`'s `summary` is the field a producer will actually
read, and it is currently the least trustworthy part of the output — it invents
key changes (F1) and stays silent on filter sweeps (F2). Both are in ranking
logic, not measurement; the underlying numbers are right in every case. Fix those
two and the headline matches the quality of what's underneath it.

Nothing here would lose a producer's work. F3, F4 and F5 would cost them an
afternoon of confusion, and all three are a few lines each.
