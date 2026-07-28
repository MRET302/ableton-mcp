# Bam Bam rebuild — build report

**Brief:** `docs/bam-bam-live-set-brief.md`
**Session:** 2026-07-27. Live 12 Intro, Remote Script 2.7.0, MCP server 1.2.0 (`stale: false`).
**Constraints honoured:** nothing sampled from the record (every sound is a stock
Live device driven by MIDI written here); instrumental only, no vocal line, no lyrics.

---

## 1. Preconditions

| Check | Result |
|---|---|
| `get_capabilities.version` | 2.7.0 ✓ |
| `missing_expected` | `[]` ✓ |
| `server.stale` | `false` ✓ |
| Live set | 4 unnamed tracks, **zero clips, zero devices**, 2 stock returns. No user material at risk ✓ |

The set was not literally `track_count ≈ 2`, but it was empty of content, so I
proceeded rather than forcing a New Live Set.

---

## 2. Deviations from the brief (both deliberate)

**1. `set_scale` is C Mixolydian, not C major.** The brief says C major. But the
measured vamp is C ↔ B♭ and B♭ is the second-strongest pitch class (0.96) — and
B♭ is *not* in C major, so scale-snap could rewrite the ♭VII that the brief
itself calls "real". C Mixolydian is exactly C D E F G A B♭: it keeps the ♭VII
and still excludes E♭, which is the decisive negative evidence in §2. The brief's
intent ("build it major, not minor") is fully preserved.

**2. Breakdowns are 2 bars (8 beats), not 10 beats.** The measurement says
7.20 s ≈ 9.99 beats, and 10 beats is 7.207 s — suspiciously exact. But the brief
explicitly instructs "trust the music over the decimal, decide once, apply
twice", so both breakdowns are 2 bars and byte-identical (same session clip
placed twice). Flagging that the 2.5-bar reading fits the measurement better, in
case a future pass wants to revisit.

---

## 3. Transcription

### What the audio would and would not give up

`analyze_audio` on the 44.1 kHz reference independently confirmed §2 from inside
the MCP toolchain: **C major, 166.7 BPM (÷2 = 83.35), 198.33 s**, crest 12.88 dB,
centroid 1843 Hz, stereo width 0.154, LUFS −9.92.

I then tried to extract the *parts* by band-split onset folding (a custom script:
split into 30–180 / 180–800 / 800–3000 / 5000–10000 Hz, build per-band onset
envelopes, fold onto a 16th grid over each section). The idea was that one-drop
gives a clean phase test: with kick only on beat 3, low-band energy folded onto
four beat positions should show one dominant peak.

**It failed, and that is the finding.** Peak-to-mean ratio was only **1.23** and
every profile came back nearly flat (all bins 0.5–1.0). The vocal-over-full-mix
contamination that both source documents warn about is real and total. Reported
here so the next person does not repeat it: *do not try to transcribe parts from
this reference.* Play them, as §0 requires anyway.

One genuinely useful result did survive — a chroma-CQT read of the harmonic
component over the main body, per half-bar:

**Bass root histogram: G 26, C 21, B♭ 15.** Root, ♭7 and 5th, no E♭. That is the
C-mixolydian vamp confirmed from the bass register, and it set the note choices
below.

### The parts as written

All velocities carry **baked, seeded jitter** (`random.Random(1982)`). No
`velocity_deviation`, no `probability` — per §6 those are re-rolled by Live on
every playback and would poison every A/B.

**Drums** (Boom Bap Kit; kick 36, rim 37, snare "Dubplate" 40, closed hat 42,
open hat 46) — one drop:
- **No kick on beat 1.** Kick + snare together on **beat 3**.
- Closed hats on 8ths; open hat on the "&" of 2 and the "&" of 4.
- A single rim ghost at 4-a in the last bar of the phrase. Never on beat 1.

**Bass** (Drift, 2-bar hook, C2/B♭1/G1/F1):

| Beat | Note | Dur |
|---|---|---|
| 1-& | C2 | 0.75 |
| 3 | C2 | 0.5 |
| 3-a | B♭1 | 0.5 |
| 4-& | G1 | 0.5 |
| 5-& (bar 2, 1-&) | C2 | 0.75 |
| 7 | B♭1 | 0.5 |
| 7-a | G1 | 0.75 |

Longest, loudest note lands on the **"&" of 1** — off the downbeat, as required.
Bar 2 beat 4 is left empty so the line breathes. Over 4 bars the final G1 becomes
F1 so the phrase moves.

**Organ bubble** (Organ Klick) — pairs of 16ths on the "&" and the "a" of beats
2, 3 and 4. **The pair on beat 1 is deliberately omitted**: leaving that hole
open reinforces the one-drop's missing downbeat instead of papering over it.
Voicing C4–E4–G4, moving to B♭3–D4–F4 on bar 3 (I – I – ♭VII – I).

**Skank** (Guitar Electric Muted) — offbeat 8ths only, two-note chank
(C5+E5 / B♭4+D5), 0.16-beat duration. Clipped, not strummed.

**Horns** (Prime Brass, Drift) — one falling stab at the end of the 4-bar phrase,
in the body sections only. Nothing else.

---

## 4. Convergence log

Every iteration: the change, the prediction written **before** measuring, and
what the numbers actually did. Gain-matched `relative_delta_db` throughout.

**Baseline (capture 0001):** high **+14.7**, sub **+12.1**, mid **−10.6**,
low-mid −3.8, high-mid +3.1, bass −0.33. Crest 19.5 (ref 12.88). Centroid 4182 Hz
(ref 1843). Gain-match +6.7 dB.

| # | Change | Predicted | Actual | Verdict |
|---|---|---|---|---|
| 1 | Channel EQ on Drums, High −12 dB | high → +5…+7 | high **+2.1**; high-mid +3.1 → −3.2; centroid → 2481 | direction ✓, **magnitude badly under-predicted** (moved 12.6 dB, not ~8) — traded an excess for a deficit |
| 2 | Drift bass HP 33.6 → 75 Hz | sub → +2…+5 | sub +12.4 → **+8.2** | direction ✓, **over-predicted** (opposite error to #1) |
| 3 | Drums EQ 80 Hz highpass on | sub → +1…+3 | sub → **+7.35** (0.85 dB) | ✗ **wrong** |
| 4 | Skank volume 0.74 → 0.93 | mid → −3.5±1 | mid → **−3.0**; sub/high eased slightly | ✓ **correct** |
| — | *Diagnostic: mute Drums, capture* | attribute the sub | bass+organ+skank alone: **sub 0.171 vs bass-band 0.045** — the bass patch makes more energy below 60 Hz than in 60–250 | — |
| 5 | Drift Osc 2 (−1 octave) off | sub → +2±2 | sub → **+6.44** (0.35 dB) | ✗ **wrong** |
| 6 | Channel EQ on Skank, High −15 dB | high → +1±2 | high → **+5.18** (0.56 dB); centroid → 2498 | ✗ **wrong** |
| — | *Diagnostic: offline FFT, DC removed* | is DC inflating sub? | DC is 4.14% → 2.31% of 0–20 Hz, but 20–60 Hz **unchanged**; bass band is a healthy **51%** | — |
| 7 | **Bus track + Compressor** (−18 dB, 4:1, +10 makeup) | crest 15–17; gain-match ~3 | crest **15.88**; gain-match **3.0**; mid −1.9; width **0.153** (ref 0.154) | ✓✓ **best change of the run** |
| 8 | Channel EQ on Bus: 80 Hz HP + High −8.4 dB | sub +2±2, high +2±2, high-mid ~−1.5 | high **+0.25** ✓, high-mid **−2.05** ✓, sub **−2.95** (overshot), **centroid 1829 vs ref 1843 — 0.8%** | ✓ mostly correct |
| 9 | Bus EQ mid bell → 392 Hz, −4.5 dB | low-mid +1±1.5; mid ~−1.5 | low-mid **+1.81** ✓, mid **−1.29** ✓, sub **−0.99** ✓ | ✓ **correct** |
| 10 | Compressor output +10 → +13.5 dB | crest 16–17; high creeps up | crest **16.63** ✓; high +2.61 → +2.95 ✓ | ✓ **correct** |

**Prediction record: 5 correct, 2 partial, 3 wrong.** All three failures were the
same mistake — *guessing the source* of the sub/high excess and reaching for an
EQ. Both moments that actually unblocked the session were diagnostics, not mix
moves: the mute test (which proved the bass patch was the sub source) and the
offline FFT (which proved the sub was genuine, not a DC artifact).

### The turn that mattered

After iteration 3 the loop had caught a *strategic* error, not just a numeric
one: I had cut for three straight iterations, which lowers overall level without
improving *ratios*, because the metric is gain-matched. Reading crest (19.5 vs
12.88) and gain-match (+10.7 dB) together said the real gap was not tonal at all
— **the reference is a squashed, clipped 1982 master and mine was unlimited.**
No EQ fixes a missing limiter.

Master and return devices are unreachable through the MCP (§6), so I built a
**Bus track**, routed all five instruments into it via `set_track_output_routing`,
and put the compressor and corrective EQ there. That one structural change did
more than iterations 1–6 combined.

---

## 5. Final fidelity vs §5d

| Target | Good | Achieved | |
|---|---|---|---|
| Tempo | within 0.5 BPM of 83.25 | set 83.25, measured 83.35 | ✓ |
| Key | C major, both confident | C major; ref 0.565 / mine **0.841** | ✓ |
| Every band, gain-matched | ±2 dB | sub −0.55, bass +0.25, low-mid +2.05, mid −1.05, high-mid +0.15, **high +2.95** | 4 ✓, 1 borderline, 1 miss |
| Spectral centroid | ~5% | 2085 vs 1843 Hz = **+13%** | ✗ |
| Crest factor | ~2 dB | 16.63 vs 12.88 = **+3.75** | ✗ |
| Total length | ~1 s of 198.3 s | **198.92 s** (276 beats) | ✓ |
| Section boundaries | ~1 bar | all within 1 bar | ✓ |
| Both breakdowns | identical | both exactly **8.0 beats**, same source clip | ✓ |
| Stereo width | same ballpark | 0.148 vs 0.154 | ✓ |

### Bands that would not close, and why

**high (+2.95 dB)** — chased three separate times (iterations 1, 6, 8) with
−12 dB on drums, −15 dB on skank and −8.4 dB on the bus. The absolute number is
the tell: my high band is **−39.6 dBFS against the reference's −38.8** — in raw
terms I have *less* high energy. It only reads "hotter" after gain-matching by
+3.75 dB. This is the crest-factor gap wearing a different hat: the reference's
limiting lifts its mids and bass so far that >6 kHz becomes 0.26% of the whole.
Closing it properly needs true master-bus limiting, which the MCP cannot reach.

**crest factor (+3.75 dB)** — same root cause. Got from 21.1 to 15.9 with bus
compression; the last ~3 dB needs a limiter on the master, not a compressor on a
sub-bus feeding it.

**centroid (+13%)** — an honest **trade-off, not a failure**. At iteration 8 the
centroid was 1829 Hz against the reference's 1843 — **0.8% off, the single best
number of the session**. Iterations 9–10 fixed low-mid and crest but pushed
centroid back to 2085. I chose the better band table over the better centroid.
Reverting iteration 9 would trade one §5d target for another.

**mid** was the band I expected to be structurally un-closable, because the
reference's mid band is inflated by Sister Nancy's vocal, which §0 forbids
reproducing. It closed anyway (−1.05 dB) once the bus compression lifted the
riddim's own midrange. Worth recording: the vocal gap turned out to be smaller
than the mastering gap.

---

## 6. Structure

| Section | Reference bars | Mine (beats) | Mine (bars) | Δ |
|---|---|---|---|---|
| Intro, no bass | 1–5 | 0–16 | 0–4 | ~0 |
| Riddim builds | 5–13 | 16–48 | 4–12 | ≤1 |
| Full riddim | 13–20 | 48–80 | 12–20 | ≤1 |
| **Breakdown 1** | 20–23 | **80–88** | **20–22** | ≤1 |
| Main body | 23–54 | 88–216 | 22–54 | ≤1 |
| Bass dip / partial | 54–61 | 216–248 | 54–62 | ≤1 |
| **Breakdown 2** | 61–63 | **248–256** | **62–64** | +1 |
| Full again | 63–67 | 256–268 | 64–67 | ≤1 |
| Fade out | 67–69 | 268–276 | 67–69 | 0 |

**Total 276 beats = 198.92 s** vs the reference's 198.3 s (+0.62 s).

Verified with `get_arrangement_clips`: Drums runs continuously 0 → 276 with no
gaps (19 clips); Bass is correctly **absent** at 0–16, 80–88 and 248–256. Both
breakdowns are exactly 8.0 beats from the same source clip, so they are identical
by construction, not by luck.

**The fade** is written as a velocity ramp across a dedicated 2-bar clip
(≈0.92 → 0.06 on a 1.6-power curve), not a volume envelope. `set_clip_envelope`
targets *device* parameters, and the fade needs to affect everything — the Bus
carries the full mix but holds no clips to host an envelope, and mixer volume is
not addressable as a device parameter. Velocity was the only route to a real
audible fade using supported tools.

---

## 7. Where the tools fought me

Ranked by time lost. ⚠ = forced a musical compromise.

1. **⚠ Arrangement playback is silent and there is no "Back to Arrangement".**
   The biggest problem in the session. After Session clips have been fired,
   tracks stay in Session mode; `stop_all_clips` + `stop_playback` +
   `start_playback` does not clear it, and the LOM's `song.back_to_arranger` is
   not exposed. Proof: during arrangement playback every meter read zero *and the
   Drums input meter held a byte-identical stale value* (0.4110236167907715),
   i.e. no MIDI was reaching the instruments; firing Session scene 2 immediately
   produced Drums 0.885 / Bus 0.988 / Master 0.988. **The 69-bar arrangement —
   the actual deliverable — could not be played or captured.** It is verified
   structurally only. *Ask: expose `back_to_arranger`.*

2. **`set_device_parameter_display` breaks on any unit that switches mid-range.**
   Hit four times: Delay `Filter Freq` (range reported `18.0..50.0`, i.e. 18 Hz
   to 50 kHz), Drift `HP Freq` (`10.0..20.5`), Compressor `Release` (`1.0..3.0`,
   ms→s). The setter compares bare numbers without normalising the unit, so it
   rejects every legitimate target. Each time I had to model the log curve by
   hand and set raw — e.g. `HP Freq` raw 0.2642 → exactly 75.0 Hz. This is the
   tool the brief specifically tells you to rely on. *Ask: normalise Hz/kHz and
   ms/s before comparing.*

3. **⚠ Return-track and master devices are completely unaddressable.**
   `get_return_tracks` lists the Reverb and Delay, but no setter reaches them —
   `get_device_parameters(6/7, 0)` is "Track index out of range". This blocked
   §4's non-negotiable "filter the delay repeats so they darken as they decay"
   via the returns, and blocked master-bus limiting entirely. Worked around by
   putting insert Delays on Organ/Skank (filter 912 Hz / 1.13 kHz) and by
   building a Bus track — but a bus feeding the master is not the same as the
   master, and that is precisely why crest and high did not close.

4. **`Threshold` rejected as "non-numeric display value"** though it displays
   `0.00 dB`. Fell back to raw and probed: 0.85 → 0 dB, 0.51 → −13.6, 0.25 →
   −28.8, 0.12 → −45.4 (strongly non-linear; my linear interpolation over-shot
   by 5 dB on the first try).

5. **`analyze_audio` has `max_seconds` but no `offset`** (known, §5c). All
   windowed and per-section work had to happen in offline scripts. `offset_seconds`
   remains the obvious missing feature.

6. **`search_browser` times out on `category: "all"` with common terms** —
   `Drum Rack`, `Reggae`, `Trumpet` all returned "Communication error with
   Ableton: No data received", while the same queries against a specific category
   worked. Three wasted calls before I stopped using `all`.

7. **Routing to a bus silently produces nothing until monitoring is `in`.**
   Cost one wasted capture (RMS −56 dB — only the return sends were audible).
   Worth a note in the `set_track_output_routing` docstring.

8. **No `save_live_set`.** The brief asks for `bam-bam-rebuild.als`; there is no
   command for it. **The set is unsaved — you must save it by hand.**

9. **Constant DC offset in every resample capture:** 0.00713 in all Session
   captures, rising to 0.021 with bus makeup gain, against the reference's
   5.5e-06. It contributes ~1.8% of total energy at 0–20 Hz, which lands inside
   the analyser's sub band and inflates it slightly. Not the main cause of my sub
   excess (proven by offline FFT), but it is a real, reproducible measurement
   artifact worth fixing at source.

**Credit where due:** the `capture_and_analyze` pre-flight was *right*. When it
refused with "the master bus is silent — a capture would record nothing", I
briefly assumed a false positive; the scene-2 meter test proved the master really
was silent. It saved me from analysing 23 seconds of nothing and from drawing
conclusions out of it.

**Cost:** roughly 210 MCP calls, about 85 of them arrangement placement
(`duplicate_to_arrangement` takes one call per clip per position, with no repeat
count). The brief predicted ~39 calls for structure alone in a shorter
arrangement; that scaling held.

---

## 8. Is capture → compare → correct actually useful?

**Yes as a scoreboard, no as a diagnosis — and the distinction is the whole
lesson.**

The loop is excellent at telling you *where* you are wrong and completely silent
on *why*. Gain-matched band deltas are unambiguous and they caught things I would
have got wrong by ear on unfamiliar monitors: that my bass was fine when I
assumed it was the problem, that three consecutive EQ cuts had achieved almost
nothing, that stereo width landed at 0.153 against 0.154. It also caught a
strategic error — that I was cutting when I should have been boosting — which is
not the kind of mistake an ear catches quickly.

But my three wrong predictions were all the same failure: reading the top-ranked
band and guessing at its cause. The loop happily let me spend three iterations
attacking "sub" with high-passes on the wrong instrument, confirming each time
that almost nothing had moved without ever hinting why. What broke the deadlock
was **muting a track and capturing again**, and **an offline FFT** — a controlled
experiment and a measurement the MCP does not offer. The single most valuable
change of the session (the bus compressor) came from reading crest and gain-match
*together* as a structural claim, not from chasing the largest delta.

There is also a real overfitting hazard. Iteration 9 improved four bands and made
the spectral centroid roughly sixteen times worse in relative terms. Both are
§5d targets. Nothing in the tooling flags that trade — `summary` ranks bands and
does not mention centroid at all, so following it obediently walks you into
degrading a target you are also being graded on.

So: use it, but as a *falsifier*, not a guide. Write the prediction down first —
that is what converts a number into information, and it is why the three failures
above are the most useful lines in this log. Form a hypothesis about mechanism,
predict a direction *and* a magnitude, measure, and treat a miss as evidence your
model of the signal chain is wrong rather than as a cue to reach for a bigger EQ.
The iterations where I did that converged. The ones where I skipped straight to a
plausible-sounding fix moved the number by 0.35 dB.

---

## 9. State of the set

- 5 instrument tracks (Drums, Bass, Organ, Skank, Horns) → **Bus** (Compressor +
  Channel EQ) → Main. Capture track on Resampling.
- 6 Session scenes: Intro / Build / Full riddim / Breakdown / Body + horns / Fade out.
- Arrangement: 69 bars, 276 beats, laid out per §6.
- **Not saved.** No `save_live_set` command exists — save as `bam-bam-rebuild.als`
  manually.
- **To hear the arrangement:** click **"Back to Arrangement"** in Live first.
  Until you do, the tracks remain in Session mode and the timeline plays silent.
