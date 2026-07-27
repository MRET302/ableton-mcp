# Build Brief: the Stalag riddim, and a jungle flip of it

**To:** the agent with hands on Ableton
**Mission:** play the riddim behind Sister Nancy's "Bam Bam" from scratch in
Live, then flip it into drum & bass — the way jungle producers actually did in
the 90s. Report which tools you wished existed.

Two deliverables, and the second one is the real product:

1. An 8-bar reggae riddim in the Stalag style, arranged into a short track with
   a drum & bass section.
2. **A tools report.** You are the first agent to use this MCP surface for
   sustained creative work rather than a test sweep. Every time you have to work
   around something, write it down. See §6 — that is what this exercise is for.

---

## 0. Scope: play it, don't copy it

You are **performing an interpretation**, not reproducing a recording. This
matters and it is also the only thing the tools can do — they write MIDI and
load stock Live instruments; there is no path to sampling the original record.

- **Write every part yourself as MIDI.** No ripping audio from the original.
- **Do not reproduce the lyrics.** Sister Nancy's vocal is the copyrighted
  performance and the thing that makes the record hers. Build the *riddim* —
  the instrumental — and leave the top line alone. If you want a vocal-ish
  element, use a rhythmic stab or a dub delay throw, not words.
- Versioning a riddim is the entire tradition here: 300+ reggae releases are
  built on Stalag. You are adding one more instrumental version, played by you.

If you find yourself trying to make something sound *identical* to the record,
you have drifted off-brief. Aim for "unmistakably that riddim, obviously not
that record."

---

## 1. Research findings — what the sources actually say

Assembled from the sources listed at the end. Treat the disputed rows as
hypotheses to test, not facts.

| | |
|---|---|
| **Track** | "Bam Bam" — Sister Nancy, 1982, Techniques |
| **Recorded** | Channel One Studios, Kingston |
| **Producer** | Winston Riley |
| **Backing band** | The Revolutionaries (studio house band) |
| **Length** | ~3:17 |
| **The riddim** | "Stalag 17" — Ansel Collins, 1973, Techniques/Winston Riley |
| **Named after** | the 1953 war film |
| **Origin players** | Ansel Collins (organ), George Fullwood (bass), Earl "Chinna" Smith & Tony "Valentine" Chin (guitar), Bobby Ellis (trumpet), Tommy McCook (tenor sax), Mark West (alto sax), Winston Riley (percussion) |
| **Lineage** | Sister Nancy reportedly freestyled her vocal over Riley's existing instrumental. Tenor Saw's "Ring the Alarm" (1985) is the other landmark version. |

**Disputed — verify these yourself:**

- **Tempo.** Aggregators say anywhere from **83 to ~90 BPM**; some report the
  double-time ~166–167 instead. They routinely halve or double reggae.
- **Key.** Reported variously as **C minor** and as F. Chord sources most often
  give a two-chord vamp on **C and B♭** — i.e. **i – ♭VII in C minor**, which is
  a very common reggae vamp shape and is the most plausible reading.

**Resolve it with your own tools, not a website.** If the user has any legally
obtained copy on disk, run `analyze_audio` on it: the rich tier returns
`estimated_tempo_bpm` and a Krumhansl-Schmuckler `key_name` with
`key_confidence`. That is ground truth from the audio and it beats a scraped
database. If there is no file available, say so and proceed with **87 BPM in C
minor** — it sits in the middle of the reported range and doubles cleanly (see
§4).

---

## 2. Before you start

1. **`get_capabilities` first.** Check three things:
   - Remote Script `version` is **2.6.0**
   - `missing_expected` is `[]`
   - **`server.stale` is `false`** — if true, the MCP server process is running
     code older than the files on disk. Restart it. A previous field test lost
     its entire first run to exactly this.
2. **File → New Live Set.** Confirm with `get_session_info` that you are not in
   the user's working project.
3. **Discover, don't assume.** This is **Live 12 Intro** — no Operator, Sampler,
   EQ Eight, or Glue Compressor. Use `search_browser` to find what actually
   exists before naming an instrument. Intro has plenty: Drum Rack, Simpler, and
   the stock effects are all you need.

### Known rough edges — don't rediscover these

From the 2026-07-26 field sweep (`docs/tool-test-report.md`):

| Gotcha | Workaround |
|---|---|
| `load_drum_kit` wants a *folder* and loads whichever kit is first | Use `load_instrument_or_effect` with the kit's `.adg` URI directly |
| `set_device_parameter_by_name` needs **exact** names incl. invisible trailing spaces (`'Low Gain  '`) | Copy the name verbatim from `get_device_parameters`; names with `<` must be literal |
| `set_track_arm(arm=False)` errors on tracks that can't be armed | Don't blanket-disarm; only disarm what you armed |
| `analyze_audio` is WAV-only | Convert `.aif` first — the error message tells you how |
| No read path for `probability` / `velocity_deviation` / `warp_mode` / per-clip launch quantization | Keep your own notes on what you wrote |

---

## 3. Part 1 — the riddim (8 bars)

Set **87 BPM**, **4/4**, and `set_scale` to **C minor** so the tools know the
tonality. Name and colour tracks as you build.

The Stalag feel, in the terms you'll need to program it:

**Drums — one drop.** The defining move: **no kick on beat 1.** Kick and snare
land together on **beat 3**. Hats keep straight or shuffled 8ths, often with the
open hat on the offbeat. Leave beat 1 empty — that hole *is* the genre. Add a
rimshot/side-stick if the kit has one. Use `add_notes_extended` for
velocity humanisation, but keep `probability` at 1.0 for now: probabilistic
ghost notes make captures non-deterministic and will contaminate your §5
measurements (a previous tester lost time to exactly that).

**Bass — the hook.** The most recognisable element after the organ. Syncopated,
round, lots of space; it should breathe rather than run. Sit it low (E1–G2),
lean on the root and ♭7, and land the strongest note somewhere other than the
downbeat. Roll the filter/tone back — reggae bass is almost all fundamental,
very little upper harmonic. Aim for a part you could sing.

**Organ bubble.** Ansel Collins's part is the signature. The reggae organ
"bubble" is a fast offbeat pattern — think 16th-note pairs pushed off the beat,
short and percussive, not sustained pads. Two-chord vamp: **Cm → B♭**. Keep the
voicing tight and mid-range; it is a rhythm instrument here, not a lead.

**Skank guitar.** Offbeat 8ths — the "chank" on the *and* of every beat. Short,
clipped, high-passed. If there's no guitar you like in Intro, a bright plucky
preset or even a gated pad will do the job.

**Horns (optional).** Punctuation, not melody. Short unison stabs at the ends of
phrases — bars 4 and 8. Restraint is the whole trick.

Build it in Session view as one 8-bar scene, then use `duplicate_clip` /
`create_scene` for variations (drop the organ, drop the bass) so you have
sections to arrange with later.

---

## 4. Part 2 — the jungle flip

Here's the musically satisfying bit, and it's real history: jungle was built by
taking reggae and dancehall basslines and running breakbeats over them at double
speed. Your riddim at **87 BPM doubles to 174** — dead centre of the drum & bass
range. So you don't need a second project or a tempo change.

**Keep Live at 87 and write the DnB section in double-time feel** (place the
break on 16ths where you'd have used 8ths), *or* set the project to 174 and
re-feel the reggae section as half-time. The first keeps your existing clips
valid, so prefer it — but if you want to exercise `set_scene_tempo`, a
per-scene tempo jump between the two sections is a legitimate alternative and
worth testing.

**The break.** Program a chopped breakbeat rather than a straight kick-snare: 
kick on 1, snare on the "3" of the double-time grid, then chop, displace and
ghost the rest. The one-drop and the DnB two-step share a skeleton — that's why
the flip works. Let it swing rather than quantising it to death (`quantize_clip`
with `amount` around 0.6–0.8 rather than 1.0).

**The bass.** Two options, both period-correct:
- **Sub** — a clean sine-ish low end following your reggae bassline at half the
  rhythmic density. The reggae part often works unchanged.
- **Reese** — two detuned saws beating against each other, filtered and moving.
  Use `set_clip_envelope` to automate the filter across 8 bars; that motion is
  the sound.

**Keep the riddim audible.** Bring the organ bubble and the skank through into
the DnB section — that's what makes it a flip rather than a different track.

Then arrange it: reggae intro → riddim full → drop into DnB → back down. Use
`duplicate_to_arrangement`, and mark sections with `set_or_delete_cue`.

---

## 5. Listen to it

You have measurement tools; use them as a producer would, not as a test.

- `capture_and_analyze` the riddim. **Set `start_quantum_bars` to your loop
  length** (2 or 4), and capture *less* than a full loop — a whole-loop capture
  is phase-invariant and will make the setting look like it does nothing.
- Reggae is bass-heavy by design, so expect `sub` + `bass` to dominate. The
  question is whether the organ and skank still have room. Check `low_mid`
  (mud) and `high_mid` (presence).
- Make one real mix decision from the numbers, apply it, re-capture, and
  `compare_audio` the two. Read the `summary` — it now reports gain-matched
  band moves and brightness shifts, and it will only claim a key change if both
  estimates are confident.
- A/B the reggae section against the DnB section with `compare_audio`. The
  `crest_factor_db` delta should tell a clear story about density.
- `get_spectrogram` at least once and actually look at it.

---

## 6. The tools report — the real deliverable

Keep a running log **as you work**, not reconstructed at the end. Every time you
hit one of these, write it down:

- **"I had to do N calls for one musical idea."** Anywhere you looped over
  something the tool should have taken as a batch. Note the count.
- **"I couldn't read back what I wrote."** Every asymmetry where a setter exists
  but no getter does.
- **"I had to hold this in my head."** State the tools wouldn't tell you, so you
  had to track it manually across the session.
- **"I guessed."** Anywhere the docstring didn't tell you enough and you had to
  experiment, read source, or retry.
- **"This was musical, and the tool made it clerical."** The most valuable
  category: places where the API shape fought the musical intent.

For each proposed tool, give:

```
NAME:      add_drum_pattern
SIGNATURE: add_drum_pattern(track, clip, pattern: dict[str, str], bars=1)
           e.g. {"kick": "....x.......x...", "snare": "....x..........."}
INSTEAD OF: 34 separate add_notes_to_clip calls with hand-computed start_times
WHY:       step-sequencer grids are how drums are actually written; MIDI note
           lists are how they are stored. The tool exposes storage, not intent.
TIME LOST: ~15 minutes and two off-by-one errors on the hi-hat
```

Rank by time actually lost. **Be concrete and be honest** — "it would be nice
if" is worth nothing; "I made 34 calls to program one bar of drums" is worth a
lot. If a tool you expected to need turned out to be unnecessary, say that too;
it's equally useful.

Finish with: **what is the single tool whose absence hurt most?**

---

## 7. Wrap up

- Save as `stalag-flip.als`.
- Bounce or capture 8 bars of each section so there's something to listen to.
- Write the tools report to `docs/tools-wishlist.md`.
- One paragraph: did the riddim come out recognisable, and did the flip work?

Have fun with it. This riddim has carried 300+ versions across 50 years — yours
just has to be the 301st, and it only has to be honest about how it got made.

---

**Sources**
- [Bam Bam (Sister Nancy song) — Wikipedia](https://en.wikipedia.org/wiki/Bam_Bam_(Sister_Nancy_song))
- [Stalag riddim — Wikipedia](https://en.wikipedia.org/wiki/Stalag_riddim)
- [Riddim Breakdown: Stalag — Reggae Roast](https://reggaeroast.co.uk/blogs/news/riddim-breakdown-stalag-17)
- [Stalag 17: The Riddim That Rewired Reggae — Dubmatix / Bass Culture](https://bassculture.substack.com/p/stalag-17-the-riddim-that-rewired)
- [Sister Nancy "Bam Bam" sampling Ansel Collins "Stalag 17" — WhoSampled](https://www.whosampled.com/sample/34687/Sister-Nancy-Bam-Bam-Ansel-Collins-Stalag-17/)
- [Stalag Riddims in Honor of the Late Winston Riley — Uncommon Caribbean](https://www.uncommoncaribbean.com/jamaica/stalag-riddims-in-honor-of-the-late-winston-riley/)
- [BPM and key for Bam Bam — SongBPM](https://songbpm.com/@sister-nancy/bam-bam)
- [Drum & Bass BPM: 160–180, sweet spot 174 — Vibes](https://vibesdj.io/dj-tools/what-bpm-is-drum-and-bass)
- [Amen break — Wikipedia](https://en.wikipedia.org/wiki/Amen_break)
