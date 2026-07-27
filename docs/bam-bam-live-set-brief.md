# Delegation Brief: build an Ableton Live set that matches "Bam Bam"

**To:** the agent with hands on Ableton
**Goal:** from an empty Live set, produce a **full-length Live set whose
instrumental matches Sister Nancy's "Bam Bam"** — same tempo, same key, same
length, same sections, as close sonically as measurement can get you.

This document is self-contained. Everything you need is here or linked from §7.

**Companion documents** (read if you want the reasoning, not required):
`docs/bam-bam-audio-reference.md` (how the facts were measured),
`docs/tools-wishlist.md` (what previous sessions found painful).

---

## 0. The two hard constraints

Both are what make this a re-performance rather than a copy. Everything else is
open, and you should push it hard.

1. **Nothing is sampled from the original.** Not a drum hit, not a bass note,
   not a one-shot, not "just the kick". Every sound comes from a stock Live
   device driven by MIDI you wrote. The reference audio is for **listening and
   measuring only** — it never becomes source material. If you catch yourself
   wanting to slice it, that's the line.
2. **Instrumental only. Do not write the vocal line or reproduce any lyrics.**
   The vocal is the copyrighted performance and the part that is distinctly
   Sister Nancy's. The riddim is what you're rebuilding. If you want something
   in that register, use a dub delay throw or an instrumental stab.

This is a study reconstruction. Don't publish or distribute the result.

**Success looks like:** a listener recognises it immediately as this record, and
a producer can tell it was played rather than sampled.

---

## 1. Preconditions — check all four before touching anything

| Check | Requirement |
|---|---|
| `get_capabilities` → `version` | **2.7.0**. If lower: `just install-remote`, then **fully restart Live**. Toggling the Control Surface re-instantiates but does **not** re-import from disk. |
| `get_capabilities` → `missing_expected` | `[]` |
| `get_capabilities` → `server.stale` | **`false`**. If true, the MCP server process predates the code on disk and is serving stale signatures. Restart it. A previous session lost its whole first run to this. |
| Live set | **File → New Live Set.** Verify `get_session_info` → `track_count` ≈ 2. Do **not** work in a project containing the user's own material. |

---

## 2. Measured facts — authoritative, override everything else

Derived from the record itself (method in `docs/bam-bam-audio-reference.md`).
Earlier briefs said 87 BPM / C minor. **Both were wrong.**

| | Value | Confidence |
|---|---|---|
| **Tempo** | **83.25 BPM** (×2 = 166.5) | High |
| **Key** | **C major / mixolydian** | High |
| **Vamp** | **C ↔ B♭ = I–♭VII** | High |
| **Length** | **198.3 s (3:18)** ≈ 275 beats ≈ **69 bars** | High |
| Tuning | +8 cents (A4 ≈ 442 Hz) | — |
| Time signature | 4/4 | — |

**Tempo** comes from onset-envelope autocorrelation over a 105 s window — a long
baseline, so it's precise. Peak at 166.5 (strength 1.00), half-time 83.25 right
behind (0.87). Set Live to **83.25**.

**Key: build it major.** The decisive evidence is a *negative* — **E♭ is the
weakest of all twelve pitch classes** (0.27 normalised). A C minor tonality
cannot be missing its minor third. Strong classes over the body: C (1.00),
B♭ (0.96), G (0.81), B (0.75), E (0.55) — C7 / Cmaj7 territory. Root histogram:
C 43, F 15, G♯ 9.

Positive chord-*quality* estimates are noisy (~0.7 confidence, runners-up
disagree) because the vocal sits over the whole mix — but the E♭ absence is
robust regardless. `set_scale` to **C major**. An organ bubble voicing E♭ will
be audibly wrong against the record.

**Tuning** of +8 cents is 1982 analog tape variance, not a speed-shifted rip.
Don't compensate for it; it's within the noise of a played reconstruction.

---

## 3. Structure — full length, same sections

The deliverable is **the whole record, not a loop**. The arrangement is driven
almost entirely by **the bass dropping in and out** — that is the structural
signature.

| Time (s) | ≈ Bars | Section |
|---|---|---|
| 0.7–12.8 | 1–5 | Intro, **no bass** (6% → 2%), mid-heavy |
| 12.8–35 | 5–13 | Riddim builds, bass climbing 11% → 14% |
| **35–56.6** | 13–20 | **Full riddim** — bass 43%, RMS jumps to −12.6 dB |
| **56.6–63.8** | 20–23 | **Breakdown 1** — bass out (43% → 2.6%), high-mid to 15% |
| 63.8–152 | 23–54 | Main body, bass 45–51% |
| 152–156 | 54–55 | Brief bass dip (8%) |
| 156–172 | 55–61 | Bass partially back (26%) |
| **172.3–179.5** | 61–63 | **Breakdown 2** — bass 8.7%, high-mid 13.7% |
| 179.5–189.5 | 63–67 | Full again (35%) |
| 189.5–198.3 | 67+ | Fade out, −29 dB |

**Steal this:** the two breakdowns last **7.20 s and 7.22 s** — identical to
within a frame. A deliberate, reused arrangement device, and the cheapest single
thing you can do to make your version read as *this* riddim. **Use the same
length for both.**

At 83.25 BPM, 7.20 s = **9.99 beats**. That is almost certainly a **2-bar**
breakdown plus boundary slop (boundaries carry ±0.5 s) — 10 beats is not an
idiomatic section length. Trust the music over the decimal, decide once, apply
twice.

**Phase caveat — bar numbers are ±2 beats.** Downbeat detection is genuinely
ambiguous here: offset-0 scored 0.863, offset-2 scored 0.836. That's the
one-drop doing exactly what it should — with no kick on beat 1 and kick+snare
together on beat 3, an onset detector can't reliably tell bar-start from
mid-bar. **Section durations are solid; absolute bar positions may be off by
half a bar.** Establish your own downbeat by ear against the organ and skank,
then lay the measured durations onto it.

---

## 4. The parts

**Lineage:** the riddim is "Stalag 17" — Ansel Collins, 1973, Winston Riley /
Techniques. Sister Nancy voiced it at Channel One in 1982 with The
Revolutionaries backing. Original players: Collins (organ), George Fullwood
(bass), Earl "Chinna" Smith & Tony "Valentine" Chin (guitar), Bobby Ellis
(trumpet), Tommy McCook (tenor sax).

**Drums — one drop.** The defining move: **no kick on beat 1.** Kick and snare
land together on **beat 3**. Hats on 8ths, open hat on the offbeat. That hole on
beat 1 is the genre — get it wrong and nothing else rescues it.

**Bass — the hook.** Syncopated, round, plenty of space; it should breathe, not
run. Sit it low, lean on root and ♭7, land the strongest note off the downbeat.
Almost pure fundamental — roll the top off hard. **This is the loudest element
in the mix.** (A previous build had it as the *quietest* melodic element, which
is backwards and no EQ move fixes it.)

**Organ bubble.** The second most identifying element. Pairs of 16ths pushed off
the beat, short and percussive — a rhythm instrument, not a pad. Voice it
major/mixolydian (§2).

**Skank guitar.** Offbeat 8ths, clipped and bright — the "chank".

**Horns.** Punctuation at phrase ends only. Restraint is the trick.

**Dub space — non-negotiable.** Spring-ish reverb and tape-ish delay. A previous
build had **zero effects on any track** and sounded like a MIDI mockup of the
riddim. Create returns, confirm with `get_return_tracks`, feed them with
`set_track_send`. Filter the delay repeats so they darken as they decay — that
darkening is what reads as dub.

---

## 5. Method

### 5a. Transcribe before you program

Write the transcription into your report so the next person doesn't redo it.

- `analyze_audio` on the 44.1 kHz reference WAV (§7) cross-checks §2 from inside
  the MCP toolchain.
- `onset_times_s` is your rhythmic skeleton — convert with
  `beats = seconds × 83.25 / 60` to find where the bass actually lands relative
  to the beat and whether the hats shuffle.
- `get_spectrogram` shows the arrangement visually: organ entries, horn
  punctuation, the bass drop-outs.
- Per-section band energies (§3) are your target mix before you've mixed
  anything.

### 5b. Build

Session view first — one scene per distinct section (intro / build / full /
breakdown / body / fade), then `duplicate_to_arrangement` to lay out the ~69
bars. `set_scale` to C major, tempo 83.25, 4/4.

Order: drums → bass → organ → skank → horns → returns & FX → balance.

Match in this priority order:

1. **Rhythmic placement** — the beat-1 hole, where bass notes fall, offbeat
   skank. Wrong placement reads as wrong instantly; wrong timbre just reads as a
   different production.
2. **Bassline contour** — actual note choices and rests, not a plausible
   substitute. It's the hook.
3. **The organ figure.**
4. **Timbre** — fundamental-heavy bass, clipped bright skank, percussive organ,
   spring-and-echo space.

Get the balance right *before* §5c: bass loudest, drums just under, organ and
skank supporting, horns quietest.

**The fade.** The record ends on a fade, not a cut. Use `set_clip_envelope` or a
volume ride across the last bars — envelopes are written as **steps, not
curves**, so use enough points that it sounds smooth.

**Expect this to be call-heavy.** A previous session found song structure alone
cost ~39 calls, and this arrangement is longer. Log the real cost.

### 5c. Converge by measurement

Run this as a loop and **log every iteration**.

1. **Baseline.** Fire a scene, then confirm clips actually launched:
   `get_transport_state` → `playing_slot_index` must be **≥ 0**. `-2` means
   fired-but-never-started and you will record silence. Then
   `capture_and_analyze` with `start_quantum_bars` set to your **loop length**.
2. **Measure the gap.** `compare_audio(REFERENCE_WAV, your_capture,
   label_a="reference", label_b="mine")`. Act on the **gain-matched**
   `relative_delta_db` per band — that's tonal difference with level removed.
   `summary` ranks them.
3. **Make ONE change** aimed at the largest delta, and **write down your
   predicted direction and magnitude first.**
4. **Recapture and compare.** Did it move as predicted? Record the answer
   honestly — a wrong prediction the tool catches is the most valuable line in
   your report. (This has already happened: an agent predicted delay and reverb
   would brighten a mix; measurement showed −3.1 dB in both top bands. The tool
   was right.)
5. Repeat until the summary goes quiet or you stop converging. If it stops
   converging, say so and diagnose why.

**Compare section by section, not just one loop.** A whole-track average can
look converged while every section is wrong in a different direction. Capture
the intro, the full riddim, and a breakdown separately.

> **Tool gap you will hit:** `analyze_audio` has `max_seconds` but **no
> offset** — it always measures from the start. There's no supported way to
> analyze "56.6 s to 63.8 s". Use the `scratchpad/` scripts (§7) for windowed
> work, and **log the cost** — `offset_seconds` is an obvious missing feature.

**Use `set_device_parameter_display` for anything with a real unit** (dB, Hz,
%, ms). It takes the real-world value and searches for the raw one. Do **not**
guess raw 0–1 numbers: on EQ Three unity is **0.85**, and 0.5 is **−14 dB** —
guessing 0.5 as "neutral" once silently cut three bands at once.

### 5d. Fidelity targets

"As close as possible" is a number, not an impression.

| Target | Good |
|---|---|
| Tempo | within 0.5 BPM of 83.25 |
| Key | C major, both estimates confident |
| Every band, gain-matched | within **±2 dB** |
| Spectral centroid | within ~5% |
| Crest factor | within ~2 dB |
| Total length | within ~1 s of 198.3 s |
| Section boundaries | within ~1 bar |
| Both breakdowns | identical to each other |
| Stereo width | same ballpark |

Ignore raw level — `gain_match_db` accounts for it and a quieter render is not a
fidelity failure. **If a band won't close, name it and explain why.** A band you
can't match because Live Intro lacks the instrument is a *finding*, not a
failure. Don't fudge the log.

---

## 6. Traps — every one of these has already cost someone time

| Trap | What to do |
|---|---|
| **`velocity_deviation` and `probability` are re-rolled by Live on every playback** | Leave both out — they silently poison every A/B. Bake seeded jitter into written velocities (`random.Random(1982)`); sounds the same, measures the same. |
| **`set_or_delete_cue` places cues at the wrong time** | Known bug: displaced +4, sometimes +8 beats. Verify with `get_cue_points`; don't trust placement. |
| **Nested devices are unaddressable** | `device_index` reaches only *top-level* devices. Anything inside a rack chain can't be touched. Prefer flat Drum Racks. This already forced a worse instrument choice once — if it happens again, **report it**. |
| **Track volume is an opaque 0–1 with an undocumented curve** | ~0.85 is unity. No display-unit setter for volume yet — set, then verify by capture. |
| **`load_drum_kit` wants a folder and loads whichever kit is first** | Use `load_instrument_or_effect` with the kit's `.adg` URI. |
| **Live 12 Intro** | No Operator, Sampler, EQ Eight, Glue Compressor. Discover with `search_browser`; don't assume. |
| **Arrangement playback stops Session clips** | If clips won't launch, stop the transport fully first, then fire. |
| **`analyze_audio` is WAV-only** | Use the 44.1 kHz WAV (§7). The error message gives you the `afconvert` line if you need another conversion. |
| **Capture needs an EMPTY slot and an audible master** | It now pre-flights both and tells you which is wrong — believe it. |

---

## 7. Reference assets

**Do not commit audio.** `.gitignore` blocks `*.wav` / `*.webm` — keep it that
way.

| File | Use |
|---|---|
| `assets/bambam_44k.wav` | 44.1 kHz stereo — **this is `REFERENCE_WAV`** for `analyze_audio` / `compare_audio` |
| `assets/bambam_22k_mono.wav` | 22.05 kHz mono — what the `scratchpad/` scripts expect |

If the assets are missing, `docs/bam-bam-audio-reference.md` §3 has the `ffmpeg`
commands to regenerate them, the three analysis scripts (`analyze.py`,
`refine.py`, `bars.py` — run in that order), and the venv setup.

**What the reference can and cannot give you.** It settles tempo, key, section
boundaries and what drops in and out — all structural evidence, and that's what
§2 and §3 are made of. It **cannot give you parts**: it's the finished record
with the vocal over the riddim throughout, so everything spectral is
vocal-contaminated in the mids and there's no clean instrument separation. Which
is fine, because §0 says play it yourself anyway.

---

## 8. Report — `docs/bam-bam-live-set-report.md`

- **The convergence log.** Every iteration: what you changed, what you
  predicted, what the numbers did. This is the primary result.
- **Final fidelity table** against §5d, with anything you couldn't close and
  why.
- **Structure table**: your section boundaries next to the reference's, in bars,
  with discrepancies. Plus final length vs 198.3 s.
- **Your transcription** of the parts.
- **Where the tools fought you** — same format as `docs/tools-wishlist.md`,
  ranked by time lost, flagging anything that forced a *musical* compromise.
- Save the set as `bam-bam-rebuild.als`.

Close with one honest paragraph: **is capture → compare → correct actually a
useful way to work, or does it just generate numbers?** A negative result is a
result.
