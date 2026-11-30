"""Groove (swing / timing) of band-limited onsets against a known tempo grid.

Ported from the upstream ``MCP_Server/ears/rhythm.py`` (grid analysis only;
tempo and broadband onsets stay on librosa in :mod:`.analysis`). Only runs
when the tempo is known, e.g. from a beat-locked capture.

Onset detection
---------------
1. **Spectral flux** on a 5 ms hop. Each band (low <150 Hz, high
   >5 kHz) has its own STFT window: about 40 ms for the low band, so it
   resolves bass frequencies, and about 10 ms for the high band. Magnitudes
   are log-compressed (``log1p(1000*|X|)``, full-scale sine = 1) and the
   positive frame-to-frame increase is averaged over the band's bins.
2. **Peak picking**: local maxima above a moving-average threshold (+/-100
   ms), at least 45 ms apart.
3. **Refinement**: a flux peak is only accurate to about half a window. Each
   onset is re-timed on the Hilbert envelope of the zero-phase band-filtered
   signal: within the window around the coarse time, find the envelope peak
   and the minimum before it. The onset is where the envelope first rises
   halfway from that minimum to the peak, interpolated to sub-sample
   precision.

Grid conventions
----------------
``beat_offset_s`` is the time of a downbeat (beat 0), in seconds from the
start of the analysed audio. Every onset is assigned to its nearest 16th.
Even 16ths (positions 0 and 0.5 of a beat) are **on-16ths**, odd ones (0.25
and 0.75) are **off-16ths**. Onsets more than 0.45 of a 16th from any grid
line are ignored as ambiguous (triplets, 32nds). The tolerance still catches
off-16ths swung up to about 72 %.

* ``*_mean_ms`` / ``*_std_ms``: signed offset from the supplied grid
  (positive = late). ``on16_mean_ms`` therefore exposes render latency or a
  misplaced downbeat. ``kick_grid_offset_ms`` is the same figure for
  low-band onsets on quarter-note beats.
* ``swing_percent = 50 + delay / (2 * sixteenth) * 100``, where ``delay`` is
  the mean lateness of off-16ths, *including late ones*, relative to the
  straight-grid position. That straight grid is anchored on the band's own
  on-16ths (their mean offset) when there are at least
  ``MIN_ANCHOR_ONSETS`` of them. Swing is then the musical long/short ratio
  inside each 8th pair: 50 is straight, 58 a typical MPC/Ableton swing. It
  is immune to render latency and to a downbeat guessed a few ms off.
  ``swing_percent_raw_grid`` is the same formula against the unanchored
  supplied grid. Both are null with fewer than ``MIN_SWING_ONSETS``
  off-16ths: there is nothing to measure swing from.
* ``timing_spread_ms``: pooled standard deviation of on- and off-16th
  offsets around their own means. It measures looseness independently of
  swing.
"""

from __future__ import annotations

import math
from typing import TypedDict

import numpy as np
from scipy import fft as sp_fft
from scipy import signal
from scipy.ndimage import uniform_filter1d

from .dsp import FloatArray, IntArray, n_stft_frames, next_pow2, num, stft_chunks

HOP_S = 0.005
LOW_BAND_HZ = 150.0
HIGH_BAND_HZ = 5000.0
GRID_TOLERANCE_16THS = 0.45
MIN_ONSET_GAP_S = 0.045
MIN_ANCHOR_ONSETS = 3  # on-16ths needed before swing is measured relative to them
MIN_SWING_ONSETS = 3  # off-16ths needed before swing is reported at all

_LOG_GAIN = 1000.0
_NOVELTY_FLOOR = 0.02  # mean per-bin log increase; below this a band counts as silent


def _hop(sr: float) -> int:
    return max(1, round(HOP_S * sr))


def spectral_flux(
    x: FloatArray, sr: float, n_fft: int, hop: int, f_lo: float, f_hi: float
) -> FloatArray:
    """Log-magnitude spectral flux of ``x`` restricted to ``f_lo <= f < f_hi``.

    Frame ``i`` is centred at ``i * hop / sr`` seconds. Returns the mean
    positive log-magnitude increase per bin, one value per frame.
    """
    window = np.asarray(signal.get_window("hann", n_fft))
    scale = 2.0 / window.sum()
    k_lo = max(1, math.ceil(f_lo * n_fft / sr))
    k_hi = min(n_fft // 2, math.ceil(f_hi * n_fft / sr) - 1)
    n_frames = n_stft_frames(x.size, n_fft, hop)
    novelty = np.zeros(n_frames)
    if k_hi < k_lo:
        return novelty
    n_bins = k_hi - k_lo + 1
    prev = np.zeros((1, n_bins))  # the render is treated as preceded by silence
    for start, spec in stft_chunks(x, n_fft, hop, window):
        logm = np.log1p(_LOG_GAIN * scale * np.abs(spec[:, k_lo : k_hi + 1]))
        diff = np.diff(np.vstack([prev, logm]), axis=0)
        novelty[start : start + logm.shape[0]] = np.maximum(diff, 0.0).sum(axis=1) / n_bins
        prev = logm[-1:]
    return novelty


def pick_peaks(novelty: FloatArray, fps: float) -> IntArray:
    """Frame indices of onset peaks in a novelty curve (empty if the band is silent)."""
    if novelty.size < 3:
        return np.zeros(0, dtype=int)
    peak = float(novelty.max())
    if peak < _NOVELTY_FLOOR:
        return np.zeros(0, dtype=int)
    n = novelty / peak
    w = max(1, round(0.1 * fps))
    threshold = np.maximum(uniform_filter1d(n, 2 * w + 1, mode="nearest") + 0.05, 0.08)
    # Lead with a zero so an onset right at t=0 (frame 0) can register as a peak.
    padded = np.concatenate([[0.0], n])
    idx, _ = signal.find_peaks(
        padded,
        height=np.concatenate([[np.inf], threshold]),
        distance=max(1, round(MIN_ONSET_GAP_S * fps)),
    )
    return idx - 1


def _hilbert_envelope(y: FloatArray, sr: float, chunk: int = 1 << 18) -> FloatArray:
    """Amplitude envelope via the analytic signal, computed on overlapping chunks."""
    n = y.size
    pad = int(0.25 * sr)
    env = np.empty(n)
    for s in range(0, n, chunk):
        e = min(n, s + chunk)
        a, b = max(0, s - pad), min(n, e + pad)
        seg = y[a:b]
        analytic = signal.hilbert(seg, N=sp_fft.next_fast_len(seg.size))[: seg.size]
        env[s:e] = np.abs(analytic[s - a : e - a])
    return env


def band_envelope(x: FloatArray, sr: float, band: str) -> FloatArray:
    """Smoothed amplitude envelope of the low (<150 Hz) or high (>5 kHz) band, zero-phase."""
    if band == "low":
        sos = signal.butter(4, LOW_BAND_HZ, btype="low", fs=sr, output="sos")
        smooth_s = 0.002
    else:
        sos = signal.butter(4, min(HIGH_BAND_HZ, 0.45 * sr), btype="high", fs=sr, output="sos")
        smooth_s = 0.001
    y = signal.sosfiltfilt(sos, x)
    env = _hilbert_envelope(y, sr)
    size = max(1, round(smooth_s * sr))
    return uniform_filter1d(env, size, mode="nearest") if size > 1 else env


def refine_onsets(coarse_s: FloatArray, env: FloatArray, sr: float, n_fft: int) -> FloatArray:
    """Re-time coarse onsets on a band envelope (half-rise point, see module docstring)."""
    if coarse_s.size == 0:
        return coarse_s
    half = n_fft / 2.0 / sr + 0.010
    n = env.size
    out = np.empty(coarse_s.size)
    for i, c in enumerate(coarse_s):
        lo, hi = c - half, c + half
        if i > 0:
            lo = max(lo, 0.5 * (coarse_s[i - 1] + c))
        if i < coarse_s.size - 1:
            hi = min(hi, 0.5 * (c + coarse_s[i + 1]))
        a, b = max(0, int(lo * sr)), min(n, math.ceil(hi * sr) + 1)
        if b - a < 3:
            out[i] = c
            continue
        seg = env[a:b]
        p = int(np.argmax(seg))
        m = int(np.argmin(seg[: p + 1]))
        base, top = seg[m], seg[p]
        if top - base <= 1e-9 or top <= 0:
            out[i] = c
            continue
        thr = base + 0.5 * (top - base)
        j = m + int(np.argmax(seg[m : p + 1] >= thr))
        if j > 0 and seg[j] > seg[j - 1]:
            frac = (thr - seg[j - 1]) / (seg[j] - seg[j - 1])
            pos = (j - 1) + float(np.clip(frac, 0.0, 1.0))
        else:
            pos = float(j)
        out[i] = (a + pos) / sr
    out.sort()
    # Collapse double detections of one event.
    keep = np.concatenate([[True], np.diff(out) > 0.025])
    return out[keep]


class GridStats(TypedDict):
    onsets: int
    on16_count: int
    on16_mean_ms: float | None
    on16_std_ms: float | None
    off16_count: int
    off16_mean_ms: float | None
    off16_std_ms: float | None
    swing_percent: float | None
    swing_percent_raw_grid: float | None
    timing_spread_ms: float | None


class BandGroove(GridStats):
    range: str


class GrooveResult(TypedDict):
    bpm: float | None
    beat_offset_s: float | None
    low_band: BandGroove
    high_band: BandGroove
    kick_grid_offset_ms: float | None


def _grid_offsets(
    times_s: FloatArray, bpm: float, beat_offset_s: float
) -> tuple[FloatArray, FloatArray]:
    """Each onset's offset (ms) from its nearest 16th, and that 16th's index.

    Only onsets within ``GRID_TOLERANCE_16THS`` of a grid line are returned.
    """
    s16 = 60.0 / bpm / 4.0
    u = (np.asarray(times_s, dtype=np.float64) - beat_offset_s) / s16
    k = np.round(u)
    ok = np.abs(u - k) <= GRID_TOLERANCE_16THS
    return (u - k)[ok] * s16 * 1000.0, k[ok]


def _mean(v: FloatArray) -> float | None:
    return float(np.mean(v)) if v.size else None


def _std(v: FloatArray) -> float | None:
    return float(np.std(v)) if v.size else None


def grid_stats(times_s: FloatArray, bpm: float, beat_offset_s: float) -> GridStats:
    """Offsets of onsets from a straight 16th grid, swing and spread (see module docstring)."""
    dev_ms, k = _grid_offsets(times_s, bpm, beat_offset_s)
    parity = np.mod(k, 2)
    on, off = dev_ms[parity == 0], dev_ms[parity == 1]

    spread = None
    if on.size + off.size:
        ss = (np.sum((on - on.mean()) ** 2) if on.size else 0.0) + (
            np.sum((off - off.mean()) ** 2) if off.size else 0.0
        )
        spread = math.sqrt(ss / (on.size + off.size))
    eighth_ms = 2.0 * (60.0 / bpm / 4.0) * 1000.0
    swing = swing_raw = None
    # One stray off-16th (a flam, a detection artefact on straight hats) used
    # to come back as a confident 27 % or 70 % swing. Below this, say nothing.
    if off.size >= MIN_SWING_ONSETS:
        swing_raw = 50.0 + float(np.mean(off)) / eighth_ms * 100.0
        # Anchor the straight grid on this band's own on-16ths when there are enough of them.
        anchor = float(np.mean(on)) if on.size >= MIN_ANCHOR_ONSETS else 0.0
        swing = 50.0 + (float(np.mean(off)) - anchor) / eighth_ms * 100.0
    return {
        "onsets": int(np.size(times_s)),
        "on16_count": int(on.size),
        "on16_mean_ms": num(_mean(on), 2),
        "on16_std_ms": num(_std(on), 2),
        "off16_count": int(off.size),
        "off16_mean_ms": num(_mean(off), 2),
        "off16_std_ms": num(_std(off), 2),
        "swing_percent": num(swing, 1),
        "swing_percent_raw_grid": num(swing_raw, 1),
        "timing_spread_ms": num(spread, 2),
    }


def kick_beat_offset_ms(times_s: FloatArray, bpm: float, beat_offset_s: float) -> float | None:
    """Mean offset (ms) of onsets that land on quarter-note beats, if any do."""
    dev_ms, k = _grid_offsets(times_s, bpm, beat_offset_s)
    return _mean(dev_ms[np.mod(k, 4) == 0])


def detect_band_onsets(mid: FloatArray, sr: float, band: str) -> FloatArray:
    """Refined onset times (seconds) in the ``"low"`` or ``"high"`` band."""
    hop = _hop(sr)
    if band == "low":
        n_fft = next_pow2(0.040 * sr)
        f_lo, f_hi = 20.0, LOW_BAND_HZ
    else:
        n_fft = next_pow2(0.010 * sr)
        f_lo, f_hi = min(HIGH_BAND_HZ, 0.45 * sr), sr / 2.0 + 1.0
    nov = spectral_flux(mid, sr, n_fft, hop, f_lo, f_hi)
    coarse = pick_peaks(nov, sr / hop) * hop / sr
    if coarse.size == 0:
        return coarse
    return refine_onsets(coarse, band_envelope(mid, sr, band), sr, n_fft)


def analyze_groove(
    mid: FloatArray, sr: float, bpm: float, beat_offset_s: float = 0.0
) -> GrooveResult:
    """Groove against a known grid: swing, timing spread and kick offset per band."""
    bpm, beat_offset_s = float(bpm), float(beat_offset_s)
    low_onsets = detect_band_onsets(mid, sr, "low")
    high_onsets = detect_band_onsets(mid, sr, "high")
    low: BandGroove = {**grid_stats(low_onsets, bpm, beat_offset_s), "range": "<150 Hz (kick/bass)"}
    high: BandGroove = {
        **grid_stats(high_onsets, bpm, beat_offset_s),
        "range": ">5 kHz (hats/shakers)",
    }
    kick = kick_beat_offset_ms(low_onsets, bpm, beat_offset_s)
    return {
        "bpm": num(bpm, 3),
        "beat_offset_s": num(beat_offset_s, 4),
        "low_band": low,
        "high_band": high,
        "kick_grid_offset_ms": num(kick, 2) if kick is not None else low["on16_mean_ms"],
    }
