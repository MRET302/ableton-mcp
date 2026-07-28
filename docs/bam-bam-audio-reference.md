# Bam Bam — audio reference: assets, scripts, and measured facts

**To:** the agent with hands on Ableton
**Companion to:** `docs/bam-bam-build-brief.md`

§1 of the build brief lists tempo and key as *disputed* and tells you to resolve
them from audio rather than a scraped database. That has now been done. This
file says where the audio and the analysis scripts live, and what they measured.

---

## 1. Measured facts — these override the brief

The brief's §1 fallback ("87 BPM in C minor") is wrong on both counts.

| | Brief assumed | **Audio says** | Confidence |
|---|---|---|---|
| Tempo | 87 BPM | **83.25 BPM** (×2 = 166.5) | High |
| Key | C minor | **C major / mixolydian** | High |
| Tuning | — | +8 cents (A4 ≈ 442 Hz) | — |

**Tempo.** Onset-envelope autocorrelation over a 105-second window, so the long
baseline makes it precise: peak at 166.5 BPM (strength 1.00) with the half-time
83.25 right behind it (0.87). 83.25 sits at the *bottom* of the 83–90 range the
brief quotes.

> **This changes §4.** The brief says 87 "doubles cleanly to 174 — dead centre of
> the drum & bass range." It doesn't. 83.25 doubles to **166.5**, which is slow
> for DnB. Either accept 166.5, or push to 174 knowing that is a deliberate 4.5%
> departure from the source, not a free doubling.

**Key.** E♭ is the **weakest of all twelve pitch classes** (0.27 normalised).
C minor cannot be missing its minor third, so the minor reading is out. The
strong classes over the body are C (1.00), B♭ (0.96), G (0.81), B (0.75),
E (0.55) — C7 / Cmaj7 territory. Root histogram across the main body: C 43,
F 15, G♯ 9.

So the brief's **♭VII is real** and the **two-chord C↔B♭ vamp is real** — but
the tonic is major, not minor. Set `set_scale` to **C major**, not C minor.

Chord *quality* estimates are noisy (~0.7 confidence, runners-up often
disagree) because Nancy's vocal sits over the whole mix. The E♭ absence is
robust regardless of that noise — trust it.

**Tuning** of +8 cents is normal 1982 analog tape variance, not a Content-ID
speed-up (those run 2–6%). The file is trustworthy as evidence.

---

## 2. Structure

Bar numbers at 83.25 BPM. Boundaries carry roughly ±0.5 s of error.

| Time (s) | Bars | What the band energies show |
|---|---|---|
| 0.7–12.8 | 1–5 | Intro, **no bass** (6% → 2%), mid-heavy |
| 12.8–35 | 5–13 | Riddim builds, bass climbing 11% → 14% |
| **35–56.6** | 13–20 | **Full riddim** — bass 43%, RMS jumps to −12.6 dB |
| **56.6–63.8** | 20–23 | **Bass drops out** — 43% → 2.6%, high-mid up to 15% |
| 63.8–152 | 23–54 | Main body, bass 45–51% |
| 152–156 | 54–55 | Brief bass dip (8%) |
| 156–172 | 55–61 | Bass partially back (26%) |
| **172.3–179.5** | 61–63 | **Second bass drop** — 8.7%, high-mid 13.7% |
| 179.5–189.5 | 63–67 | Full again (35%) |
| 189.5–198.3 | 67+ | Fade out, −29 dB |

**The most transplantable finding:** the two bass-drop breakdowns last
**7.20 s and 7.22 s** — identical to within a frame. That is a deliberate,
reused arrangement device, and it is the cheapest way to make your version read
as *this* riddim. Steal it.

**Caveat on bar numbers.** Downbeat phase is genuinely ambiguous: offset-0
scored 0.863, offset-2 scored 0.836. That is the one-drop doing exactly what
brief §3 describes — with no kick on beat 1 and kick+snare together on beat 3,
onset detection cannot confidently tell bar-start from mid-bar. **Bar numbers
may be off by two beats; the durations are solid.**

---

## 3. Where things live

### Assets — `./assets/` (gitignored)

| File | What |
|---|---|
| `bambam_22k_mono.wav` | 22.05 kHz mono — what all three scripts expect |
| `bambam_44k.wav` | 44.1 kHz stereo — for `analyze_audio` / listening |

Source is `sister_nancy-bam_bam.webm` in the repo root (AV1 + Opus, 198.3 s).

`.gitignore` blocks `*.wav` and `*.webm` — *"never commit recordings."* Keep it
that way. If the assets are missing, regenerate from the `.webm`:

```bash
ffmpeg -v error -y -i sister_nancy-bam_bam.webm -ac 1 -ar 22050 \
  -c:a pcm_s16le assets/bambam_22k_mono.wav
ffmpeg -v error -y -i sister_nancy-bam_bam.webm -ac 2 -ar 44100 \
  -c:a pcm_s16le assets/bambam_44k.wav
```

The 44.1 kHz stereo file is also what you feed the MCP's `analyze_audio`, which
is WAV-only (brief §2) — use it to cross-check the numbers above from inside
Live's toolchain.

### Scripts — `./scratchpad/` (tracked)

Run them in order; each feeds the next.

| Script | Produces |
|---|---|
| `analyze.py` | First pass: global tempo, KS key, k=6/8/10 segmentation, per-section band energy |
| `refine.py` | Tuning check, long-baseline tempo autocorrelation, per-section key, k=12/16/20 segmentation, bass in/out events |
| `bars.py` | Bar grid + phase, per-half-bar chord estimates, bar-indexed structure |

All three print JSON to stdout and take the WAV as argv[1]:

```bash
python scratchpad/analyze.py assets/bambam_22k_mono.wav
python scratchpad/refine.py  assets/bambam_22k_mono.wav
python scratchpad/bars.py    assets/bambam_22k_mono.wav [BPM] [BOUNDS_CSV]
```

`bars.py` takes its BPM from `refine.py`'s `tempo_autocorr.refined_half` and its
boundaries from `refine.py`'s `segmentation`, defaulting to the Bam Bam values.
**Run `refine.py` first if you point these at any other track.**

### Environment

There is no committed venv — build one (needs `uv` and `ffmpeg`, both installed):

```bash
uv venv --python 3.12 .venv
uv pip install --python .venv/bin/python librosa numpy scipy
.venv/bin/python scratchpad/analyze.py assets/bambam_22k_mono.wav
```

`.venv` is gitignored.

---

## 4. What this audio can and cannot do for you

**Can:** settle tempo and key, give you section boundaries with timestamps, and
show what the arrangement drops in and out. That is all structural evidence, and
it is what the tables above are made of.

**Cannot:** give you parts. It is the finished record — the vocal sits over the
riddim throughout, so everything spectral is vocal-contaminated in the mids and
there is no clean instrument separation available.

That limit is aligned with brief §0 anyway: **play it, don't copy it.** Use this
to get the tempo, the key, and the shape right. Write every part yourself, and
leave the vocal alone.
