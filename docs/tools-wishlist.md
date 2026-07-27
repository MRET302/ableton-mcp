# Tools wishlist — from building the Stalag riddim and its jungle flip

**Date:** 2026-07-26
**Session:** built an 8-bar Stalag-style reggae riddim and a drum & bass flip
of it, from an empty Live set, entirely through the MCP surface.
**Remote Script:** 2.6.0 · **MCP server:** 1.2.0 · `stale: false` ·
`missing_expected: []`
**Live edition:** 12 Intro
**Scale of the work:** 7 instrument tracks, 12 Session clips, ~600 MIDI notes,
a 64-point automation envelope, a 56-bar arrangement, 6 resample captures.

This is a log kept **while working**, not reconstructed afterwards. Findings
are ranked by time actually lost.

---

## The headline

> **The single tool whose absence hurt most: a way to place a cue point at an
> explicit time.**

Not because cue points are important — because `set_or_delete_cue` taking no
arguments is the clearest instance of a pattern that runs through this whole
API: **tools that act on "wherever Live currently is" instead of on a value
you pass.** From a networked agent that is not a convenience, it is a race
condition. See finding #1.

If you only fix one *ergonomic* thing instead, fix #2 — it costs the most
time on every single session.

---

## 1. `set_or_delete_cue` silently places cues in the wrong place — BUG

**Severity: correctness. Time lost: ~12 min including diagnosis.**

I placed 5 cues at beats 0 / 32 / 96 / 128 / 192. They landed at
**4 / 36 / 104 / 132 / 196** — every one displaced, and inconsistently
(+4, +4, **+8**, +4, +4).

Every call returned success. `set_arrangement_time` cheerfully echoed
`"Playhead moved to beat 96.0"` while the cue it enabled went to 104.

**Cause.** `get_transport_state` showed `is_playing: true`. The transport was
still rolling — `stop_all_clips` stops Session clips but does *not* stop the
transport, and `capture_and_analyze` had started it earlier. So:

1. `set_arrangement_time(96)` moves the playhead to 96.
2. The playhead **keeps moving**, because the transport is running.
3. `set_or_delete_cue()` takes no arguments and can only act on "wherever the
   playhead is *now*" — which is 104 by the time the second call arrives.

At 87 BPM, 4 beats is ~2.8 s, which is exactly one MCP round trip. The +8
outlier is simply the call pair that took twice as long. **The error is a
direct function of network latency**, so it is unreproducible, silent, and
gets worse on a slower link.

```
NAME:       set_cue
SIGNATURE:  set_cue(time_beats: float, name: str | None = None)
            delete_cue(time_beats: float)
INSTEAD OF: set_arrangement_time(t) + set_or_delete_cue()  — 2 calls, racy,
            and a *toggle*, so it silently deletes if a cue already exists
            there (3 calls if you check with get_cue_points first)
WHY:        a playhead-relative-only API is unusable from an agent, because
            the playhead moves while the network is in flight. Also: cues
            currently cannot be NAMED — get_cue_points returns "1".."5".
            §7 asks me to "mark sections"; the marks can't say what they mark.
            "DROP" vs "4" is the entire value of a locator.
TIME LOST:  ~12 min
```

**Generalise this.** Audit every tool that reads implicit transport/selection
state instead of taking an argument. The same latent bug lives anywhere the
answer to "where does this apply?" is "wherever Live happens to be."

---

## 2. Notes are absolute floats; music is bars, chords and repeats

**Severity: ergonomics, every session. Time lost: ~20 min + the whole
generator.**

First, credit where it's due: **the brief's own strawman in §6 is wrong.**
It claims `add_drum_pattern` would replace "34 separate `add_notes_to_clip`
calls". Not true — `notes` is a *list*, so each clip took exactly **one**
call. 87 drum notes, 160 organ notes: one call each. Batching is already
there and `add_drum_pattern` as specced would save **zero** round trips.

The real cost is three other things:

**(a) Absolute beat positions.** Every `start_time` is a float from clip
start, so an 8-bar organ bubble means computing `bar*4 + beat + 0.5` and
`+0.75`, 160 times. I did not hand-write those — I wrote a **72-line Python
generator**, because hand-computing ~600 floats is precisely where
off-by-one errors live. That the generator was the *obviously correct move*
is the finding.

**(b) A chord is not a first-class object.** The organ bubble is 4 chord-hits
per bar; I emitted it as 3 separate note dicts per hit sharing a `start_time`.
160 dicts for what is musically "Cm and Bb, bubbled". Same for the skank
(96 notes = 32 chank chords) and horns (8 notes = 4 octave stabs).

**(c) No repeat.** An 8-bar part built from a 2-bar vamp has to be fully
unrolled by me.

```
NAME:       add_notes (extended)
SIGNATURE:  notes=[{"pitches": [60,63,67], "bar": 2, "beat": 1.5,
                    "duration": 0.2, "velocity": 80}],
            repeat_bars=2, times=4
INSTEAD OF: 600 hand-computed absolute floats across 7 clips
WHY:        chords and bar-relative positions are how music is written; flat
            absolute note lists are how it is stored. The tool exposes
            storage, not intent. `pitches` alone cuts my note count from
            ~600 to ~280.
TIME LOST:  ~20 min writing and validating the generator
```

---

## 3. Note lists round-trip through the context window

**Severity: cost. Largest single consumer of the session.**

To place ~600 notes I generated JSON to disk, **read it back into context**,
and pasted it into the tool call. The organ clip alone is a ~13 KB argument;
the break is ~15 KB. That data never needed to be *seen* by me, only moved.

```
NAME:       add_notes_from_file
SIGNATURE:  add_notes_from_file(track_index, clip_index, path: str)
INSTEAD OF: read a 13 KB JSON file into context purely to paste it straight
            back out as a tool argument
WHY:        the generator-script workaround is the natural way to write
            programmatic music, and it already produces a file. Every byte
            currently pays twice (read + write) for no reason.
TIME LOST:  no wall-clock, but by far the biggest context cost of the session
```

---

## 4. Nested devices are unaddressable — this one changed the record

**Severity: capability. Time lost: ~10 min + a compromised instrument.**

I wanted `Sliced Break.adg` for the jungle section — a sliced breakbeat is
*the* jungle instrument. It sits in the `drums` browser category, but:

- `get_drum_pads` → "not a drum rack"
- `get_track_info` → `class_name: InstrumentGroupDevice` (an Instrument Rack)
- `get_rack_chains` → one chain, `"Chopped Break"`
- and there the trail ends.

The Simpler holding the actual slices is *inside* that chain. `device_index`
only indexes **top-level** devices, so `get_simpler_info(5, 0)` returns "not a
Simpler" and **there is no index I can pass that reaches the nested device.**

I could see it, name its chain, and not touch it. I abandoned it and loaded
`Boom Bap Kit` instead — purely because it is a flat Drum Rack whose pads
`get_drum_pads` can read.

**A tool limitation changed what the track sounds like.** That is the most
serious category of finding in this report.

```
NAME:       (addressing scheme, not a tool)
SIGNATURE:  device_path="0.0.0"  — or get_rack_chains() recursing to list
            each chain's devices
INSTEAD OF: giving up on any instrument that lives inside a rack
WHY:        most interesting stock Live instruments ARE racks. Anything
            nested is currently invisible and untouchable.
TIME LOST:  ~10 min + a worse instrument on the record
```

---

## 5. Song structure costs 39 calls to express

**Severity: ergonomics. Time lost: ~8 min of pure transcription.**

A 56-bar arrangement out of 4 sections took **29 `duplicate_to_arrangement`
calls** (one per track × section, each with a hand-computed
`destination_time`) plus 10 more for cues.

The musical statement is five lines: *intro 8, riddim 16, build 8, drop 16,
outro 8.*

```
NAME:       arrange_scene
SIGNATURE:  arrange_scene(scene_index, at_bar, repeats=1)
INSTEAD OF: 29 duplicate_to_arrangement calls with hand-computed beat offsets
WHY:        a Session scene already IS the vertical slice you want to place.
            Placing it row-by-row is transcription, not decision-making.
            This one tool collapses 29 calls to 5.
TIME LOST:  ~8 min
```

---

## 6. Volume is an opaque 0–1 number with an undocumented curve

**Severity: ergonomics. Time lost: ~3 min of extra capture cycles.**

The docstring pins two points ("0.85 ~= 0 dB, 1.0 = +6 dB") and nothing
between. I wanted "cut the bass 3 dB" and had to **guess** 0.72. The setter
echoed back `0.720` — not a dB value — so I still didn't know what I'd done
until I re-captured and `compare_audio` told me: **−1.47 dB overall,
−1.73 dB sub.** Same again for the master: I guessed 0.68 to clear a clip and
only learned it was ~6.7 dB after the fact (LUFS −16.71 → −23.52).

```
NAME:       set_track_volume / set_master_volume
SIGNATURE:  set_track_volume(track_index, db=-3.0)   # or return dB
INSTEAD OF: guessing a normalized float, then spending a capture+analyze
            cycle to discover what the fader actually did
WHY:        mixing is done in dB. Every mix decision in this session was
            "cut this N dB" and had to be laundered through a guess.
TIME LOST:  ~3 min / two extra capture cycles
```

---

## 7. `set_clip_envelope` writes steps; a filter sweep is a curve

**Severity: musical. Time lost: ~5 min.**

The docstring is honest ("each point's value holds until the next point's
time"), but a Reese filter sweep is *the* smooth gesture in drum & bass — it
**is** the sound. To fake one I generated **64 points at 0.5-beat spacing** to
approximate a curve that is musically two instructions: *open across 8 bars,
undulate every 2, slam shut at the end.* A 4-point ramp would have been an
audible staircase.

```
NAME:       set_clip_envelope
SIGNATURE:  set_clip_envelope(..., curve="linear" | "step" | "exp")
            or a per-point {"time": t, "value": v, "ramp": true}
INSTEAD OF: 64 breakpoints to fake one 8-bar sweep
WHY:        clearest case in the session of exposing storage (breakpoints)
            instead of intent (a sweep).
TIME LOST:  ~5 min
```

**Related, and worse:** clip envelopes reach **device** parameters only
(`device_index` + `parameter_index`). There is **no way to automate track
volume / pan / sends**, and track volume is global across every scene. So
when the A/B told me the organ was −3.1 dB thinner in the drop (see §"What
the measurements said"), the natural fix — *organ up 3 dB in the drop only* —
was simply unavailable. The remaining routes are duplicating the track or
hunting for a gain macro inside the rack. "Make this element louder in this
section" is the most common mix move there is.

---

## 8. Write-only fields, and one undocumented determinism hazard

**Severity: correctness risk.**

`add_notes_extended` accepts `probability`, `velocity_deviation` and
`release_velocity`. `get_clip_notes` returns only pitch / start_time /
duration / velocity / mute. **Three fields in, zero out** — I cannot verify
from Live that my probabilities are actually 1.0.

More importantly: **`velocity_deviation` is a determinism trap the docs don't
warn about.** §3 of the brief correctly says to keep `probability` at 1.0 so
captures stay deterministic. But `velocity_deviation` is **re-rolled by Live
on every playback too** — it contaminates measurements in exactly the same
way. Nothing says so; "humanization" reads as write-time jitter.

I caught it only by reasoning about it *before* capturing. I dropped the field
entirely and baked seeded jitter into the written velocities instead
(`random.Random(1982)`), which sounds the same and measures the same.

```
NAME:       (docs + a guard)
WHY:        the docstring should state which fields are evaluated at PLAYBACK
            time. Better: capture_and_analyze should WARN when the clips it
            is about to record contain any non-deterministic field. That
            turns a silent measurement-corrupter into a caught mistake.
TIME LOST:  0 — but only because I happened to reason about it first. This
            would have quietly poisoned every A/B in §5.
```

---

## 9. Smaller things

- **`search_browser(category="all")` hard-fails.** "Communication error with
  Ableton: No data received" — no response at all. Narrowing to
  `category="drums"` worked instantly. **The default value of the parameter
  is the one value that breaks**, and the docstring reads like a
  recommendation (`'all' searches every section`). Either fix the timeout or
  drop `all` from the enum.
- **`compare_audio` only flags *new* clipping.** A and B were **both**
  clipped (`peak_dbfs: 0.0` each) and the `summary` never mentioned clipping
  at all — it happily reported tonal deltas of a mix that was destroyed at the
  top. Surface absolute `clipped` state for both sides, not just the delta.
- **Verifying an empty set took 7 calls** (`get_session_info`, 4×
  `get_track_info`, `get_arrangement_clips`, `get_scenes`) — and
  `get_session_info` actively misled, reporting `song_length: 232.0` and
  `loop_start: 8.0` on a *completely empty* default set. That reads as
  "58 bars of material here." Want a per-track summary (name / clip count /
  device count) so "is it safe to build here?" is one call.
- **No session lifecycle at all.** There is no `new_live_set`, no
  `open_live_set`, and **no `save_live_set`** — §7 asks me to save as
  `stalag-flip.als` and there is no tool for it. For an agent asked to "build
  a track from scratch", the first and last actions are both impossible.
  This alone blocks unattended operation.
- **Browser results carry no edition flag.** On Intro, half the browser is
  visible but unloadable. I relied on the brief telling me
  Operator/Sampler/EQ Eight don't exist rather than the tool telling me.
  (In the event, all 7 of my picks loaded — but that was luck plus a warning.)
- **Deleting N tracks requires reverse-order iteration** and there is no batch
  delete. Minor, but it's a footgun: forward iteration silently deletes the
  wrong tracks.

---

## Tools I expected to need and didn't — equally useful to know

- **`quantize_clip` — actively wrong here, and the brief recommended it.**
  §4 suggests `amount` 0.6–0.8 "rather than quantising it to death". But
  quantize only makes sense for *recorded* material drifting off-grid. My
  break is programmed: the chopped feel comes from a kick deliberately shoved
  a 32nd late (1.375 instead of 1.25). Running quantize at **any** amount
  would drag that displacement back toward the grid — i.e. actively delete
  the swing I wrote. **For MIDI written by an agent, quantize is a no-op at
  best and destructive at worst.**
- **`add_drum_pattern` as specced in the brief** — see §2. The batching it
  proposes already exists.
- **`set_scene_tempo`** — unnecessary. Writing the DnB section in double-time
  feel at 87 BPM meant one project tempo throughout, and the analyzer
  independently confirmed it reads as 172 BPM. A tempo jump would have been
  strictly worse: it would have invalidated the reggae clips.
- **`get_meters`** — useful as a cheap "is anything sounding?" check, and it
  caught that the mix was hot. But it **cannot tell you you're clipping**;
  its units are display-scale, and 0.91 looked alarming but interpretable.
  Only `capture_and_analyze` could say `clipped: true`. Keep it, but don't
  mistake it for measurement.

---

## What worked well — please don't regress these

The measurement half of this surface is genuinely excellent and is the reason
the track came out at all:

- **`capture_and_analyze` phase-lock holds.** With `start_quantum_bars=8` on
  an 8-bar loop, capturing 24 beats (less than a full loop), two captures of
  the same material returned sub fractions of **.2707 vs .2713**. Directly
  comparable, exactly as documented.
- **It caught a real defect I would otherwise have shipped:** `clipped: true`,
  `peak_dbfs: 0.0`. I *suspected* it from the meters but could not have
  confirmed it.
- **It recovered the music from the audio.** `key_name` independently
  returned **C minor** from my own riddim, and `estimated_tempo_bpm` returned
  **87.59** for the reggae and **172.27** for the DnB section. That second
  number is the flip *measured* — the double-time write reads as drum & bass
  tempo to an analyzer without the project tempo ever changing.
- **`compare_audio`'s gain-matched `relative_delta_db` earned itself.** Raw
  deltas said high-mid and high moved **0.0 dB**; gain-matched said
  **+1.47 dB**. The raw number would have told me my mix move did nothing.
- **It correctly refused to over-claim on key.** Both runs returned
  `key_reliable: false` and the `summary` never asserted a key change, even
  when `key_match: false` (C minor vs F minor). That is the fix from the last
  field test behaving properly.
- **`get_spectrogram` was worth it.** The solid low slab under 512 Hz and the
  black vertical gaps on beat 1 — the one drop *breathing* — told me things
  the scalar bands didn't.
- **`get_capabilities`' `stale` flag** is cheap and load-bearing. Clean on
  first call.
- **Setters that echo back what they set** (`set_scale` → `Scale: Minor
  root=0 on=True`) meant I never had to guess whether `root_note=0` was C.
  This is the shape everything should be.
- **`capture_and_analyze` told the truth about its own limits** — it warned
  it couldn't restore track 7's input routing off "Resampling" because Live
  doesn't offer "Ext. In" as selectable. Surfaced, not silent.

---

## Ranked summary

| # | Finding | Category | Time lost |
|---|---|---|---|
| 1 | `set_or_delete_cue` races the playhead — silent wrong placement | **bug** | ~12 min |
| 2 | Absolute floats / no chords / no repeat | ergonomics | ~20 min |
| 5 | 39 calls to express a song structure | ergonomics | ~8 min |
| 4 | Nested devices unaddressable — changed the record | **capability** | ~10 min |
| 7 | Step-only envelopes; no mixer automation | musical | ~5 min |
| 6 | Volume is an opaque 0–1 with unknown curve | ergonomics | ~3 min |
| 3 | Note lists round-trip through context | cost | context, not time |
| 8 | Write-only note fields + undocumented playback-time randomness | correctness risk | 0 (caught early) |
| 9 | `category="all"` fails; clipping under-reported; no save/new | assorted | — |

**Total ≈ 60 minutes lost to tool friction**, against a session that produced
a finished 56-bar arrangement.

---

## And once more, the one that matters

**A way to place a cue at an explicit time** — because the bug behind it is
not really about cues. It's about tools that act on implicit Live state
instead of on arguments. Every such tool is a silent race against network
latency, and this one lost that race five times out of five while reporting
success each time.

---

# Addendum — 2026-07-27 session (reference-matching the riddim)

A second session tried to move the built riddim closer to the original record
by measurement. Four more issues surfaced; all four are now **fixed**, and two
of them are the same disease as finding #6 above.

## What was fixed

### A. `capture_and_analyze` misdiagnosed silence — FIXED
Firing a scene while the Arrangement held the transport left every clip
`fired` but never `playing` (`playing_slot_index: -2`), so the master was
silent. The capture failed with *"is the slot empty and is audio playing?"* —
the slot **was** empty, and that message sent 20 minutes of debugging at the
wrong half of the sentence.

Now there are pre-flight checks that run **before** recording and name the
actual cause: an occupied slot reports which clip is in the way; a silent
master says so and points at the `playing_slot_index: -2` symptom. A capture
that times out mid-write also **cleans up its truncated clip** — previously it
left a partial WAV in the slot, so the *next* capture failed with a misleading
"slot not empty".

### B. Device parameters are opaque 0–1 values — FIXED (new tool)
The same complaint as #6, one layer down. On EQ Three, unity gain is **0.85**,
not 0.5 — and 0.5 is **−14 dB**. Guessing 0.5 as "neutral" applied a large cut
to three bands at once; the mix got measurably darker and it took a re-measure
to notice. There was no way to ask for "0 dB"; you had to probe values and read
`display_value` back until something looked right.

New **`set_device_parameter_display`** takes a real-world target in the
parameter's own displayed unit and binary-searches the raw range for it,
orienting off the measured endpoints so inverted mappings work too:

```
set_device_parameter_display(track, device, "GainHi", -12.0)
  -> Set 'GainHi' to -12.0 dB [raw 0.5563]
```

Track/return volume still has the raw-curve problem (#6). The same treatment
would apply.

### C. Return tracks were invisible — FIXED (needs reinstall)
Two returns existed and nothing could see them: `get_track_info(8)` reports
"out of range" because return indices are a separate space, and `get_track_info`
carried no `sends` field, so send levels were writable but never readable. The
session ended up loading effects directly onto tracks instead of using the
returns that were already there.

- New **`get_return_tracks`** — name, volume, pan, mute and devices per return.
- **`get_track_info` now includes `sends`**, built from the mixer device the
  Remote Script was already holding.

### D. Enum params crashed on plain strings — FIXED
`show_view("Session")` raised `'str' object has no attribute 'value'`. MCP
clients were fine (Pydantic coerces), but any direct Python call broke. All
eleven enum call sites now go through `live_enums.coerce`, which **validates**
rather than merely tolerating — an unknown value lists what is accepted.

### E. Trailing-space parameter names — FIXED (was finding #4 in the field report)
`'Low Gain  '` no longer has to be typed with its invisible padding; name
matching falls back to whitespace- then case-insensitive.

## Still open from this session

- **Stereo width collapsed** (0.234 → 0.176) across the mix changes and I could
  not attribute it to a specific device — there is no per-track width or phase
  readout, only a whole-mix figure from a capture. A `get_track_meters`-style
  per-track spectral/width probe would have localised it in one call.
- **No way to A/B a single track in isolation.** Diagnosing which device
  darkened the mix meant muting things by hand and re-capturing the whole
  master each time. Capturing a *track* rather than the master would turn a
  10-minute bisect into one call.
- **`compare_audio` has no reference-target mode.** It reports A-vs-B deltas,
  but the actual production question is "how far am I from this target, and
  which move closes the gap fastest?" A ranked list of suggested corrections
  (band, direction, dB) would be the natural next step.

## Deployment note

C changes the Remote Script (**2.6.0 → 2.7.0**). Run `just install-remote` and
then **fully restart Live** — toggling the Control Surface re-instantiates but
does not re-import from disk. A and B and D and E are server-side only; restart
the MCP server process to pick them up (and check `get_capabilities` →
`server.stale`).
