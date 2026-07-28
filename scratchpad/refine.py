"""Refinement: tuning check, precise tempo, per-section key, finer structure."""

import json
import sys

import librosa
import numpy as np

WAV = sys.argv[1]
y, sr = librosa.load(WAV, sr=22050, mono=True)
dur = len(y) / sr
out = {}

# ---- 1. tuning: is this upload pitch/speed shifted? -----------------------
tuning = librosa.estimate_tuning(y=y, sr=sr)
out["tuning"] = {
    "deviation_semitones": round(float(tuning), 4),
    "deviation_cents": round(float(tuning) * 100, 1),
    "implied_A4_hz": round(440.0 * 2 ** (float(tuning) / 12), 2),
    "note": "large |cents| => upload is pitch-shifted / speed-altered",
}

# ---- 2. precise tempo via long-baseline onset autocorrelation -------------
# Restrict to the steady body of the track; a tiny BPM error accumulates
# visibly over 100+ seconds, so this is far more precise than a local estimate.
t0, t1 = 65.0, 170.0
seg = y[int(t0 * sr) : int(t1 * sr)]
hop = 256
oe = librosa.onset.onset_strength(y=seg, sr=sr, hop_length=hop, aggregate=np.median)
oe = (oe - oe.mean()) / (oe.std() + 1e-9)
ac = np.correlate(oe, oe, mode="full")[len(oe) - 1 :]
frame_s = hop / sr


def bpm_of_lag(lag):
    return 60.0 / (lag * frame_s)


# search beat period in 60-200 BPM
lo_lag = int(round(60.0 / 200.0 / frame_s))
hi_lag = int(round(60.0 / 60.0 / frame_s))
cand = np.arange(lo_lag, hi_lag)
vals = ac[cand]
order = np.argsort(vals)[::-1]
peaks = []
for i in order:
    lag = cand[i]
    if any(abs(lag - p[0]) < 5 for p in peaks):
        continue
    peaks.append((int(lag), float(vals[i])))
    if len(peaks) >= 8:
        break
out["tempo_autocorr"] = {
    "window_s": [t0, t1],
    "peaks": [
        {"bpm": round(bpm_of_lag(l), 2), "strength": round(v / vals.max(), 3)} for l, v in peaks
    ],
}

# refine the strongest peak with parabolic interpolation
best_lag = peaks[0][0]
a, b, c = ac[best_lag - 1], ac[best_lag], ac[best_lag + 1]
delta = float(0.5 * (a - c) / (a - 2 * b + c + 1e-12))
out["tempo_autocorr"]["refined_bpm"] = round(bpm_of_lag(best_lag + delta), 3)
out["tempo_autocorr"]["refined_half"] = round(bpm_of_lag(best_lag + delta) / 2, 3)
out["tempo_autocorr"]["refined_double"] = round(bpm_of_lag(best_lag + delta) * 2, 3)

# ---- 3. key, per section, harmonic-only, with tuning correction ----------
KS_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KS_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
P = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def rank_keys(cv):
    v = cv - cv.mean()
    sc = {}
    for i in range(12):
        for nm, prof in (("major", KS_MAJ), ("minor", KS_MIN)):
            p = np.roll(prof, i) - np.roll(prof, i).mean()
            d = np.linalg.norm(v) * np.linalg.norm(p)
            sc[f"{P[i]} {nm}"] = float(np.dot(v, p) / d) if d else 0.0
    return sorted(sc.items(), key=lambda kv: -kv[1])


harm = librosa.effects.harmonic(y, margin=8)
chroma = librosa.feature.chroma_cqt(y=harm, sr=sr, bins_per_octave=36, tuning=tuning)

# whole track
r = rank_keys(chroma.mean(axis=1))
out["key_whole"] = [{"key": k, "corr": round(v, 4)} for k, v in r[:6]]

# the instrumental intro only (before the vocal enters) is the cleanest read
for label, (a_s, b_s) in {
    "intro_0_13": (0.7, 12.8),
    "intro_13_35": (12.8, 34.9),
    "body_65_170": (65.0, 170.0),
    "outro_180_198": (179.5, 198.0),
}.items():
    fa = librosa.time_to_frames(a_s, sr=sr)
    fb = librosa.time_to_frames(b_s, sr=sr)
    cv = chroma[:, fa:fb].mean(axis=1)
    rr = rank_keys(cv)
    out.setdefault("key_by_section", {})[label] = {
        "top3": [{"key": k, "corr": round(v, 4)} for k, v in rr[:3]],
        "chroma": {P[i]: round(float(cv[i] / cv.max()), 3) for i in range(12)},
    }

# ---- 4. finer structure over the whole track -----------------------------
_, beats = librosa.beat.beat_track(y=y, sr=sr, trim=False)
chroma_s = librosa.util.sync(chroma, beats, aggregate=np.median)
mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=20)
mfcc_s = librosa.util.sync(mfcc, beats, aggregate=np.median)
feat = np.vstack([librosa.util.normalize(chroma_s, axis=0), librosa.util.normalize(mfcc_s, axis=0)])
for k in (12, 16, 20):
    b = librosa.segment.agglomerative(feat, k)
    bt = librosa.frames_to_time(beats[np.clip(b, 0, len(beats) - 1)], sr=sr)
    out.setdefault("segmentation", {})[f"k={k}"] = [round(float(t), 2) for t in bt]

# ---- 5. where does the bass actually enter/leave? ------------------------
# The riddim's arrangement is legible from low-band energy over time.
S = np.abs(librosa.stft(y, n_fft=4096, hop_length=1024))
f = librosa.fft_frequencies(sr=sr, n_fft=4096)
t = librosa.frames_to_time(np.arange(S.shape[1]), sr=sr, hop_length=1024)
lowm = (f >= 40) & (f < 200)
low = 20 * np.log10((S[lowm] ** 2).sum(axis=0) ** 0.5 + 1e-9)
low_s = np.convolve(low, np.ones(20) / 20, mode="same")
thr = np.percentile(low_s, 55)
on = low_s > thr
edges = np.where(np.diff(on.astype(int)) != 0)[0]
evs = []
for e in edges:
    evs.append({"t": round(float(t[e]), 2), "dir": "in" if on[e + 1] else "out"})
# merge events closer than 2s
merged = []
for e in evs:
    if merged and e["t"] - merged[-1]["t"] < 2.0:
        continue
    merged.append(e)
out["bass_gate_events"] = merged

print(json.dumps(out, indent=2, default=float))
