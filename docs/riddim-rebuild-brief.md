# Build Brief: rebuild the Stalag riddim from an empty set, and measure it

**To:** the agent with hands on Ableton
**Mission:** starting from `File → New Live Set`, **re-perform the instrumental
of "Bam Bam" — the 1973 Stalag 17 riddim — as accurately as you can**, every
part played from scratch into stock Live devices, and drive it as close to the
reference as the measurements allow.

**Accuracy is the goal, not a stylistic impression.** Transcribe the actual
parts: the real bassline contour, the real organ figure, the real drum
placement, the real arrangement. Then use capture → compare → correct to close
the remaining gap until the numbers stop improving.

Two hard constraints, and they are what make this a re-performance rather than
a copy:

- **Nothing is sampled from the original recording.** Not a drum hit, not a
  bass note, not a one-shot. Every sound comes from Live's own devices,
  triggered by MIDI you wrote.
- **Instrumental only — no lyrics, no vocal line.** See §2.

Within those, get as close as you possibly can.

---

## 0. Preconditions — check all four before touching anything

| Check | Requirement |
|---|---|
| `get_capabilities` → `version` | **2.7.0**. If lower: `just install-remote`, then **fully restart Live** (toggling the Control Surface re-instantiates but does not re-import from disk). |
| `get_capabilities` → `missing_expected` | `[]` |
| `get_capabilities` → `server.stale` | **`false`**. If true the MCP server process predates the code on disk — restart it. A previous session lost its entire first run to this. |
| Live set | **New Live Set.** `get_session_info` → `track_count` ≈ 2. Do not work in a project with the user's material in it. |

---

## 1. The reference

The measurement loop needs a target. **Ask the operator for a path to a
reference WAV from a copy of the track they own** (purchased download, vinyl
rip, CD). Set it as `REFERENCE_WAV` and use it throughout §5.

`analyze_audio` is WAV-only; if they hand you another format, convert it first
— the error message tells you the `afconvert` incantation.

**If no reference is available, the experiment still runs**, just with a
different target: build to the genre characteristics in §3, then use §5's loop
to make the mix *internally* consistent (bass-led, presence audible, no
clipping) and report the numbers you converged on. Say clearly in the report
which mode you ran in. Do not substitute a rip for a reference — a measurement
against an unlicensed copy is not a result anyone can use.

---

## 2. Scope — re-performance, not extraction

**Everything is played. Nothing is lifted.**

- Every sound comes from a stock Live device driven by MIDI you wrote. No audio
  from the original enters the project — no chopped break, no sampled bass
  note, no lifted organ stab, not even "just the kick". If you catch yourself
  wanting to slice the reference, that's the line.
- The reference is for **listening and measuring only**: transcribe from it,
  compare against it, and that's it. It never becomes source material.
- **Instrumental only. Do not write the vocal line or reproduce any lyrics.**
  The vocal is the copyrighted performance and the part that is distinctly
  Sister Nancy's; the riddim is what's being rebuilt. If you want something in
  that register, use a dub delay throw or an instrumental stab.

Everything within those bounds is fair game, and you should push it hard —
match the parts, the timbres, the arrangement, the mix balance. Versioning
Stalag is the tradition; 300+ releases have done it. You're doing one more,
played by you.

Target: **a listener should recognise it immediately as the Stalag riddim, and
a producer should be able to tell it was played, not sampled.**

---

## 3. What the riddim is

| | |
|---|---|
| Riddim | "Stalag 17" — Ansel Collins, 1973, Winston Riley / Techniques |
| Used by | Sister Nancy, "Bam Bam", 1982, Channel One, backing by The Revolutionaries |
| Original players | Ansel Collins (organ), George Fullwood (bass), Earl "Chinna" Smith & Tony "Valentine" Chin (guitar), Bobby Ellis (trumpet), Tommy McCook (tenor sax) |
| Tempo | Sources disagree: **83–90 BPM** (some report the double-time ~166). Start at **87**; if you have a reference, take the measured value instead. |
| Key | Reported as C minor; chord sources converge on a **Cm → B♭ vamp** (i–♭VII). Verify against the reference if you have one. |

**Drums — one drop.** The defining move: **no kick on beat 1.** Kick and snare
together on **beat 3**. Hats on 8ths, open hat on the offbeat. That hole on
beat 1 is the genre.

**Bass — the hook.** Syncopated, round, lots of space; it should breathe, not
run. Sit it low, lean on root and ♭7, land the strongest note off the downbeat.
Almost pure fundamental — roll the top off hard. This is the loudest element in
a reggae mix.

**Organ bubble.** The signature. Pairs of 16ths pushed off the beat, short and
percussive — a rhythm instrument, not a pad.

**Skank guitar.** Offbeat 8ths, clipped, high-passed — the "chank".

**Horns.** Punctuation at phrase ends only. Restraint is the trick.

**Dub.** Non-negotiable and previously forgotten: spring-ish reverb and tape-ish
delay. A previous build had *zero effects on any track* and sounded like a MIDI
mockup. Set up returns (`create_return_track`, then `get_return_tracks` to
confirm what landed) and feed them with `set_track_send`. For the delay, filter
the repeats so they darken as they decay — that darkening is what reads as dub.

---

## 4. Transcribe first, then build

The difference between "a reggae track" and "that riddim" is in the details of
the actual parts. §3 gives the shapes; transcription gives the specifics. Do
this before programming, and write the transcription down in the report.

**If you have a reference**, use the tools to read it rather than guessing:

- `analyze_audio` → `estimated_tempo_bpm` settles the tempo, `key_name` +
  `key_confidence` the tonality. Trust a confident key estimate over the
  aggregator sites, which disagree with each other.
- `onset_times_s` is a transcription aid: those are the actual attack
  positions. Convert to beats (`beats = seconds × BPM / 60`) and you have the
  rhythmic skeleton of the whole loop, including where the bass lands off the
  downbeat and whether the hats shuffle.
- `get_spectrogram` shows you the arrangement visually — where the organ enters,
  where horns punctuate, where things drop out.
- Band balance tells you the target mix before you've mixed anything.

**Then build**, Session view, one 8-bar scene plus variations (organ out; bass
out) so §5 has sections to compare. `set_scale` to the key.

Drums → bass → organ → skank → horns → returns/FX → balance.

Match, in this order of importance:

1. **Rhythmic placement** — the one-drop hole on beat 1, where the bass notes
   fall relative to the beat, the offbeat skank. Wrong placement reads as wrong
   immediately; wrong timbre just reads as a different production.
2. **The bassline contour** — it's the hook. Get the actual note choices and
   the rests, not a plausible substitute.
3. **The organ figure** — the second most identifying element.
4. **Timbre** — round fundamental-heavy bass, clipped bright skank, percussive
   organ, spring-and-echo dub space.

Get the balance right *before* §5: **bass loudest**, drums just under, organ
and skank supporting, horns quietest. A previous build had the bass as the
*quietest* melodic element, which is backwards and no EQ move fixes it.

---

## 5. The experiment — converge on the target

This is the point of the exercise. Run it as a loop and **log every iteration**.

1. **Baseline.** Fire the scene, confirm clips actually launched
   (`get_transport_state` → `playing_slot_index` must be **≥ 0**; `-2` means
   fired-but-never-started and you will record silence). Then
   `capture_and_analyze` with `start_quantum_bars` set to your **loop length**.
2. **Measure the gap.** `compare_audio(REFERENCE_WAV, your_capture,
   label_a="reference", label_b="mine")`. Read the **gain-matched**
   `relative_delta_db` per band — that is the tonal difference with level
   removed, and it's the number to act on. `summary` ranks them for you.
3. **Make ONE change** aimed at the largest delta. One. Predict the direction
   and magnitude *in writing* before you apply it.
4. **Recapture and compare again.** Did it move as predicted? Record the answer
   honestly — a wrong prediction that the tool caught is the most valuable line
   in your report. (In a previous session the analysis correctly overruled the
   agent's own prediction about an EQ move; that's the result that shows the
   stack is trustworthy.)
5. Repeat until the summary goes quiet or you stop converging. If it stops
   converging, say so and diagnose why.

**What "as close as possible" means, concretely.** Fidelity here is a number,
not an impression. Targets, in descending order of how much they matter:

| Target | Good | Notes |
|---|---|---|
| Tempo | within 0.5 BPM | set it from the reference, don't drift |
| Key | same `key_name`, both confident | if either `key_confidence` < 0.7 the estimate is unreliable — say so rather than chasing it |
| Every band, gain-matched | within **±2 dB** | this is the real fidelity measure; `relative_delta_db` per band |
| Spectral centroid | within ~5% | overall brightness match |
| Crest factor | within ~2 dB | density/compression match |
| Stereo width | same ballpark | a mono-ish original shouldn't come back wide |

Ignore raw level entirely — `gain_match_db` tells you the offset and it is not
a fidelity failure. If a band refuses to close, **name it and explain why**: a
band you cannot match because Live Intro lacks the instrument is a finding, not
a failure.

**Use `set_device_parameter_display` for anything with a real-world unit.** It
takes dB/Hz/% directly and searches for the raw value. Do **not** guess raw
0–1 numbers: on EQ Three, unity is 0.85 and 0.5 is −14 dB, and guessing 0.5 as
"neutral" once silently cut three bands at once.

Also worth doing once: `get_spectrogram` on both reference and yours, and
actually look at them.

---

## 6. Traps — all of these have already cost someone time

| Trap | What to do |
|---|---|
| **`velocity_deviation` and `probability` are re-rolled by Live on every playback** | Leave both out. They silently poison every A/B. Bake seeded jitter into written velocities instead (`random.Random(1982)`) — sounds the same, measures the same. |
| **`set_or_delete_cue` places cues at the wrong time** | Known bug: cues land displaced (+4, sometimes +8 beats). Verify with `get_cue_points` and don't trust the placement. |
| **Nested devices are unaddressable** | `device_index` only reaches *top-level* devices. Anything inside a rack chain (e.g. the Simpler inside `Sliced Break.adg`) cannot be touched. Prefer flat Drum Racks. This has already changed what a track sounded like — if it forces an instrument choice, **report it**. |
| **Track volume is an opaque 0–1 with an undocumented curve** | ~0.85 is unity. Unlike device params there's no display-unit setter yet — set, then verify by capture. |
| **`load_drum_kit` wants a folder and loads whichever kit is first** | Use `load_instrument_or_effect` with the kit's `.adg` URI. |
| **Live 12 Intro** | No Operator, Sampler, EQ Eight, Glue Compressor. Discover with `search_browser`; don't assume. |
| **Arrangement playback stops Session clips** | If clips won't launch, stop the transport fully first. |
| **`capture_and_analyze` needs an EMPTY slot and audible master** | It now pre-flights both and tells you which is wrong — believe it. |

---

## 7. Report

Write `docs/riddim-rebuild-report.md`:

- **The convergence log.** Every iteration: what you changed, what you
  predicted, what the numbers did. This is the primary result.
- **Did it converge?** How close did you get, in gain-matched dB per band, and
  what was left over that you couldn't fix?
- **Where the tools fought you** — same format as `docs/tools-wishlist.md`,
  ranked by time lost. Especially anything that forced a *musical* compromise.
- **Which mode you ran in** (with reference / without) and the reference's
  measured tempo, key and band balance if you had one.
- Save the set as `stalag-rebuild.als`.

One paragraph at the end: is the measure-and-correct loop actually a useful way
to work, or does it just produce numbers? Be honest — a negative result is a
result.
