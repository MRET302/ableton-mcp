"""Downbeat grid + per-bar chord estimate + bar-indexed structure.

Usage: bars.py WAV [BPM] [BOUNDS_CSV]

Takes its BPM from refine.py's `tempo_autocorr.refined_half` and its section
boundaries from refine.py's `segmentation`, so run that first. Both default to
the values measured for Sister Nancy's "Bam Bam".
"""

import json
import sys

import librosa
import numpy as np

WAV = sys.argv[1]
BPM = float(sys.argv[2]) if len(sys.argv) > 2 else 83.251
y, sr = librosa.load(WAV, sr=22050, mono=True)
dur = len(y) / sr
beat_s = 60.0 / BPM
bar_s = beat_s * 4
out = {"bpm": BPM, "beat_s": round(beat_s, 4), "bar_s": round(bar_s, 4)}

# ---- 1. lock the bar phase ------------------------------------------------
# Reggae one-drop has no kick on beat 1, so an onset-peak grid search can lock
# to the beat-3 snare. Search phase over a whole bar and report the top two.
hop = 256
oe = librosa.onset.onset_strength(y=y, sr=sr, hop_length=hop, aggregate=np.median)
ot = librosa.frames_to_time(np.arange(len(oe)), sr=sr, hop_length=hop)
oe_n = (oe - oe.mean()) / (oe.std() + 1e-9)


def grid_score(phase, period, t_lo=12.0, t_hi=190.0):
    ticks = np.arange(t_lo + phase, t_hi, period)
    idx = np.searchsorted(ot, ticks)
    idx = idx[(idx > 0) & (idx < len(oe_n))]
    return float(oe_n[idx].mean())


phases = np.arange(0, beat_s, 0.005)
bscores = [grid_score(p, beat_s) for p in phases]
beat_phase = float(phases[int(np.argmax(bscores))])
out["beat_phase_s"] = round(beat_phase, 4)

# now the bar phase: which of the 4 beats is the downbeat?
bar_cands = []
for k in range(4):
    p = beat_phase + k * beat_s
    bar_cands.append(
        {
            "offset_beats": k,
            "phase_s": round(p % bar_s, 4),
            "score": round(grid_score(p % bar_s, bar_s), 4),
        }
    )
bar_cands.sort(key=lambda d: -d["score"])
out["bar_phase_candidates"] = bar_cands
bar_phase = bar_cands[0]["phase_s"]


def to_bar(t):
    return round((t - bar_phase) / bar_s + 1, 2)


# ---- 2. per-bar chord estimate over the body -----------------------------
tuning = librosa.estimate_tuning(y=y, sr=sr)
harm = librosa.effects.harmonic(y, margin=8)
chroma = librosa.feature.chroma_cqt(y=harm, sr=sr, bins_per_octave=36, tuning=tuning)
P = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]

TPL = {}
for i in range(12):
    for nm, iv in (
        ("maj", [0, 4, 7]),
        ("min", [0, 3, 7]),
        ("7", [0, 4, 7, 10]),
        ("min7", [0, 3, 7, 10]),
        ("maj7", [0, 4, 7, 11]),
        ("sus4", [0, 5, 7]),
    ):
        v = np.zeros(12)
        for s in iv:
            v[(i + s) % 12] = 1.0
        TPL[f"{P[i]}{nm}"] = v / np.linalg.norm(v)


def chord_of(cv):
    v = cv / (np.linalg.norm(cv) + 1e-9)
    sc = {k: float(np.dot(v, t)) for k, t in TPL.items()}
    r = sorted(sc.items(), key=lambda kv: -kv[1])
    return r[0], r[1]


# half-bar resolution: the reggae vamp usually moves every 2 beats or every bar
step = bar_s / 2
grid = np.arange(bar_phase, dur - step, step)
seq = []
for g in grid:
    fa = librosa.time_to_frames(g, sr=sr)
    fb = librosa.time_to_frames(g + step, sr=sr)
    if fb <= fa or fb > chroma.shape[1]:
        continue
    cv = chroma[:, fa:fb].mean(axis=1)
    (c1, s1), (c2, s2) = chord_of(cv)
    seq.append(
        {"t": round(float(g), 2), "bar": to_bar(g), "chord": c1, "conf": round(s1, 3), "alt": c2}
    )

# histogram of chords over the body only (65-170s), where the riddim is full
body = [d for d in seq if 65 <= d["t"] < 170]
hist = {}
for d in body:
    hist[d["chord"]] = hist.get(d["chord"], 0) + 1
out["chord_histogram_body"] = dict(sorted(hist.items(), key=lambda kv: -kv[1])[:10])
out["chord_seq_sample"] = seq[22:46]  # a readable stretch mid-track

# root-only histogram (chord quality is unreliable under a vocal; root is not)
rhist = {}
for d in body:
    root = d["chord"][:2] if len(d["chord"]) > 1 and d["chord"][1] == "#" else d["chord"][:1]
    rhist[root] = rhist.get(root, 0) + 1
out["root_histogram_body"] = dict(sorted(rhist.items(), key=lambda kv: -kv[1]))

# ---- 3. structure in bars -------------------------------------------------
BOUNDS = (
    [float(x) for x in sys.argv[3].split(",")]
    if len(sys.argv) > 3
    else [
        0.7,
        4.02,
        7.34,
        12.77,
        25.87,
        34.95,
        56.59,
        63.79,
        81.78,
        152.07,
        156.04,
        172.25,
        179.47,
        189.5,
    ]
)
S = np.abs(librosa.stft(y, n_fft=2048))
fq = librosa.fft_frequencies(sr=sr, n_fft=2048)
tt = librosa.frames_to_time(np.arange(S.shape[1]), sr=sr)
rms = librosa.feature.rms(y=y)[0]
rt = librosa.frames_to_time(np.arange(len(rms)), sr=sr)
rows = []
for i in range(len(BOUNDS)):
    t0 = BOUNDS[i]
    t1 = BOUNDS[i + 1] if i + 1 < len(BOUNDS) else dur
    m = (tt >= t0) & (tt < t1)
    if not m.any():
        continue
    sg = S[:, m]
    tot = (sg**2).sum() + 1e-12
    bands = {}
    for nm, (lo, hi) in {
        "sub": (20, 60),
        "bass": (60, 250),
        "low_mid": (250, 500),
        "mid": (500, 2000),
        "high_mid": (2000, 4000),
    }.items():
        fm = (fq >= lo) & (fq < hi)
        bands[nm] = round(float((sg[fm] ** 2).sum() / tot * 100), 1)
    rm = (rt >= t0) & (rt < t1)
    rows.append(
        {
            "start_s": round(t0, 2),
            "start_bar": to_bar(t0),
            "len_bars": round((t1 - t0) / bar_s, 2),
            "rms_db": round(float(20 * np.log10(rms[rm].mean() + 1e-9)), 1),
            "bands": bands,
        }
    )
out["structure"] = rows

print(json.dumps(out, indent=2, default=float))
