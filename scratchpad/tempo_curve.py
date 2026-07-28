"""Windowed tempo + spectral scan of a reference recording.

Emits JSON on stdout:
  tempo_curve  — local BPM per window, so a drifting live-band record can be
                 mapped rather than assumed constant
  drift        — summary of how far the tempo actually moves
  spectra      — per-window band energies, for spotting what a rebuild lacks

Usage:
    .venv/bin/python scratchpad/tempo_curve.py assets/bambam_22k_mono.wav [WINDOW_S]

Why this exists: section boundaries converted to beats at a single fixed BPM
drift progressively across a 3-minute record. If the source tempo moves, every
boundary after the first is wrong by a compounding amount.
"""

import json
import sys

import librosa
import numpy as np

BANDS = [
    ("sub", 0, 60),
    ("bass", 60, 250),
    ("low_mid", 250, 500),
    ("mid", 500, 2000),
    ("high_mid", 2000, 6000),
    ("high", 6000, None),
]


def band_energies(y, sr):
    stft = np.abs(librosa.stft(y))
    freqs = librosa.fft_frequencies(sr=sr)
    power = (stft**2).sum(axis=1)
    total = float(power.sum()) or 1.0
    out = {}
    for name, lo, hi in BANDS:
        mask = (freqs >= lo) if hi is None else ((freqs >= lo) & (freqs < hi))
        out[name] = round(float(power[mask].sum()) / total * 100, 2)
    return out


def main():
    path = sys.argv[1]
    window = float(sys.argv[2]) if len(sys.argv) > 2 else 10.0

    y, sr = librosa.load(path, sr=None, mono=True)
    duration = len(y) / sr

    # Global reference tempo, for context.
    onset_env = librosa.onset.onset_strength(y=y, sr=sr)
    global_tempo = float(
        np.atleast_1d(librosa.beat.tempo(onset_envelope=onset_env, sr=sr, aggregate=None)).mean()
    )

    curve = []
    spectra = []
    step = window
    t = 0.0
    while t + window <= duration:
        seg = y[int(t * sr) : int((t + window) * sr)]
        env = librosa.onset.onset_strength(y=seg, sr=sr)
        # aggregate=None keeps the per-frame estimates so we can take a median,
        # which is far more stable than a single windowed guess.
        est = np.atleast_1d(
            librosa.beat.tempo(onset_envelope=env, sr=sr, aggregate=None)
        )
        local = float(np.median(est))
        # Fold to the half-time reading a reggae one-drop implies.
        folded = local / 2.0 if local > 120 else local
        curve.append({"start_s": round(t, 2), "bpm": round(local, 2), "bpm_folded": round(folded, 2)})
        spectra.append({"start_s": round(t, 2), "bands": band_energies(seg, sr)})
        t += step

    folded_vals = [c["bpm_folded"] for c in curve]
    drift = {
        "min": round(min(folded_vals), 2),
        "max": round(max(folded_vals), 2),
        "spread_bpm": round(max(folded_vals) - min(folded_vals), 2),
        "median": round(float(np.median(folded_vals)), 2),
        "first": folded_vals[0],
        "last": folded_vals[-1],
    }
    # How far a fixed-tempo grid slips against a drifting source. End-slip alone
    # is misleading: a record that speeds up then slows down finishes aligned
    # while being badly out in the middle, which is where you'd hear it. Report
    # the worst cumulative error, and where it happens.
    med = drift["median"]
    cumulative = 0.0
    worst, worst_at = 0.0, 0.0
    for c in curve:
        cumulative += (c["bpm_folded"] - med) / 60.0 * window
        if abs(cumulative) > abs(worst):
            worst, worst_at = cumulative, c["start_s"]
    drift["fixed_grid_slip_beats_at_end"] = round(cumulative, 2)
    drift["fixed_grid_worst_slip_beats"] = round(worst, 2)
    drift["fixed_grid_worst_slip_at_s"] = worst_at
    drift["verdict"] = (
        "constant enough for a fixed grid"
        if abs(worst) < 0.5
        else "drifts — a fixed grid will audibly slip; map the curve"
    )

    json.dump(
        {
            "path": path,
            "duration_s": round(duration, 2),
            "window_s": window,
            "global_tempo_raw": round(global_tempo, 2),
            "drift": drift,
            "tempo_curve": curve,
            "spectra": spectra,
        },
        sys.stdout,
        indent=2,
    )
    print()


if __name__ == "__main__":
    main()
