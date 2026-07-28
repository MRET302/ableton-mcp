"""Structural analysis of Bam Bam: tempo, key, section boundaries, band energy."""

import json
import sys

import librosa
import numpy as np

WAV = sys.argv[1]
y, sr = librosa.load(WAV, sr=22050, mono=True)
dur = len(y) / sr
out = {"duration_s": round(dur, 2)}

# ---- tempo ----------------------------------------------------------------
onset_env = librosa.onset.onset_strength(y=y, sr=sr, aggregate=np.median)
tempo_global = float(librosa.feature.tempo(onset_envelope=onset_env, sr=sr)[0])
# tempogram ridge: what the candidates actually look like
tg = librosa.feature.fourier_tempogram(onset_envelope=onset_env, sr=sr)
freqs = librosa.fourier_tempo_frequencies(sr=sr, hop_length=512)
mag = np.abs(tg).mean(axis=1)
band = (freqs > 40) & (freqs < 220)
top = np.argsort(mag[band])[::-1][:5]
out["tempo"] = {
    "librosa_global_bpm": round(tempo_global, 2),
    "tempogram_peaks_bpm": [round(float(freqs[band][i]), 2) for i in top],
}

# beat tracking at the global tempo
tempo_bt, beats = librosa.beat.beat_track(onset_envelope=onset_env, sr=sr, trim=False)
beat_times = librosa.frames_to_time(beats, sr=sr)
if len(beat_times) > 2:
    ibi = np.diff(beat_times)
    out["tempo"]["beat_track_bpm"] = round(float(np.atleast_1d(tempo_bt)[0]), 2)
    out["tempo"]["beat_count"] = len(beat_times)
    out["tempo"]["ibi_median_s"] = round(float(np.median(ibi)), 4)
    out["tempo"]["ibi_std_s"] = round(float(np.std(ibi)), 4)
    out["tempo"]["implied_bpm_from_median_ibi"] = round(60.0 / float(np.median(ibi)), 2)

# ---- key (Krumhansl-Schmuckler) -------------------------------------------
KS_MAJ = np.array([6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88])
KS_MIN = np.array([6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17])
PITCHES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def estimate_key(chroma_mean):
    v = chroma_mean - chroma_mean.mean()
    scores = {}
    for i in range(12):
        for name, prof in (("major", KS_MAJ), ("minor", KS_MIN)):
            p = np.roll(prof, i)
            p = p - p.mean()
            denom = np.linalg.norm(v) * np.linalg.norm(p)
            scores[f"{PITCHES[i]} {name}"] = float(np.dot(v, p) / denom) if denom else 0.0
    ranked = sorted(scores.items(), key=lambda kv: -kv[1])
    return ranked


harm = librosa.effects.harmonic(y, margin=3)
chroma = librosa.feature.chroma_cqt(y=harm, sr=sr, bins_per_octave=36)
ranked = estimate_key(chroma.mean(axis=1))
out["key"] = {
    "top5": [{"key": k, "corr": round(v, 4)} for k, v in ranked[:5]],
    "confidence_margin": round(ranked[0][1] - ranked[1][1], 4),
}
cm = chroma.mean(axis=1)
out["key"]["chroma_mean_normalized"] = {
    PITCHES[i]: round(float(cm[i] / cm.max()), 3) for i in range(12)
}

# ---- structure: self-similarity + agglomerative segmentation --------------
BPM = out["tempo"]["implied_bpm_from_median_ibi"]
mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=20)
mfcc_sync_hop = 512
# beat-synchronous features for a cleaner SSM
_, beats2 = librosa.beat.beat_track(y=y, sr=sr, trim=False)
chroma_s = librosa.util.sync(chroma, beats2, aggregate=np.median)
mfcc_s = librosa.util.sync(mfcc, beats2, aggregate=np.median)
feat = np.vstack([librosa.util.normalize(chroma_s, axis=0), librosa.util.normalize(mfcc_s, axis=0)])

for k in (6, 8, 10):
    bounds = librosa.segment.agglomerative(feat, k)
    bt = librosa.frames_to_time(beats2[np.clip(bounds, 0, len(beats2) - 1)], sr=sr)
    out.setdefault("segmentation", {})[f"k={k}"] = [round(float(t), 2) for t in bt]

# ---- per-section energy on the k=8 boundaries -----------------------------
bounds_t = out["segmentation"]["k=8"] + [dur]
S = np.abs(librosa.stft(y, n_fft=2048))
freqs_hz = librosa.fft_frequencies(sr=sr, n_fft=2048)
BANDS = {
    "sub": (20, 60),
    "bass": (60, 250),
    "low_mid": (250, 500),
    "mid": (500, 2000),
    "high_mid": (2000, 4000),
    "high": (4000, 11000),
}
times = librosa.frames_to_time(np.arange(S.shape[1]), sr=sr)
rms = librosa.feature.rms(y=y)[0]
rms_t = librosa.frames_to_time(np.arange(len(rms)), sr=sr)

sections = []
for i in range(len(bounds_t) - 1):
    t0, t1 = bounds_t[i], bounds_t[i + 1]
    m = (times >= t0) & (times < t1)
    if not m.any():
        continue
    seg = S[:, m]
    total = (seg**2).sum() + 1e-12
    bandpct = {}
    for name, (lo, hi) in BANDS.items():
        fm = (freqs_hz >= lo) & (freqs_hz < hi)
        bandpct[name] = round(float((seg[fm] ** 2).sum() / total * 100), 1)
    rm = (rms_t >= t0) & (rms_t < t1)
    seg_rms = rms[rm]
    sections.append(
        {
            "start_s": round(t0, 2),
            "end_s": round(t1, 2),
            "start_bar": round(t0 * BPM / 60 / 4 + 1, 2),
            "len_bars": round((t1 - t0) * BPM / 60 / 4, 2),
            "rms_db": round(float(20 * np.log10(seg_rms.mean() + 1e-9)), 2),
            "crest_db": round(float(20 * np.log10(seg_rms.max() / (seg_rms.mean() + 1e-9))), 2),
            "bands_pct": bandpct,
        }
    )
out["sections_k8"] = sections

print(json.dumps(out, indent=2))
