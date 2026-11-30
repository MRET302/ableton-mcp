"""Octave bands and spectral tilt from a Welch PSD of the mid signal.

Ported from the upstream ``MCP_Server/ears/spectrum.py`` (octave bands and
tilt only: our six mix bands and the librosa centroid/rolloff stay as they
are, so upstream's seven-band layout is not used).

Conventions
-----------
* Octave band values are **relative**: ``db = 10*log10(band_energy / total)``
  where ``total`` is the energy between 20 Hz and 20 kHz (or Nyquist), so
  comparisons between two files are inherently loudness-matched.
* ``tilt_db_per_oct`` is the slope of the **power spectral density** (energy
  per Hz) against octaves, fitted to the 63 Hz-8 kHz octave bands. White noise
  is 0 dB/oct, pink noise -3 dB/oct, and commercial mixes often land around
  -4 to -6 dB/oct. Negative means darker. This equals the slope of
  the ``octave_bands`` energy values minus 3.01 dB/oct, because each octave
  is twice as wide as the one below it.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np
from numpy.lib.stride_tricks import sliding_window_view
from scipy import fft as sp_fft
from scipy import signal

from .dsp import EPS, FloatArray, next_pow2, num, power_db

# Ten octave bands on exact base-2 centres (1 kHz * 2^k), nominal labels.
OCTAVE_BANDS: list[tuple[str, float]] = [
    (label, 1000.0 * 2.0**k)
    for k, label in zip(
        range(-5, 5), ["31.5", "63", "125", "250", "500", "1k", "2k", "4k", "8k", "16k"]
    )
]
TILT_RANGE_HZ = (60.0, 8500.0)  # selects the 63 Hz ... 8 kHz octave centres
TOTAL_RANGE_HZ = (20.0, 20000.0)


def welch_psd(
    x: FloatArray, sr: float, nperseg: int | None = None
) -> tuple[FloatArray, FloatArray]:
    """One-sided Welch PSD (Hann window, 50 % overlap, per-segment mean removed).

    Segments are processed in batches, so memory stays bounded on long files.
    The default segment length gives about 3 Hz resolution (16384 points at
    44.1/48 kHz) so the 20-60 Hz sub band spans more than ten bins.
    """
    x = np.asarray(x, dtype=np.float64)
    if nperseg is None:
        nperseg = next_pow2(sr / 3.0)
    nperseg = int(min(nperseg, x.size))
    nperseg = max(nperseg, 16)
    if x.size < nperseg:
        x = np.pad(x, (0, nperseg - x.size))
    hop = max(1, nperseg // 2)
    window = np.asarray(signal.get_window("hann", nperseg))
    frames = sliding_window_view(x, nperseg)[::hop]
    acc = np.zeros(nperseg // 2 + 1)
    for s in range(0, frames.shape[0], 64):
        block: FloatArray = frames[s : s + 64]
        block = (block - block.mean(axis=1, keepdims=True)) * window
        acc += np.sum(np.abs(np.asarray(sp_fft.rfft(block, axis=1))) ** 2, axis=0)
    psd: FloatArray = acc / (frames.shape[0] * sr * np.sum(window**2))
    psd[1:-1] *= 2.0  # one-sided
    freqs: FloatArray = np.arange(psd.size) * sr / nperseg
    return freqs, psd


def _overlap_weights(freqs: FloatArray, lo: float, hi: float) -> FloatArray:
    """Fraction of each PSD bin (bin k spans f_k +/- df/2) that lies inside [lo, hi)."""
    df = freqs[1] - freqs[0]
    left = np.maximum(freqs - df / 2.0, lo)
    right = np.minimum(freqs + df / 2.0, hi)
    return np.clip((right - left) / df, 0.0, 1.0)


def band_energy(freqs: FloatArray, psd: FloatArray, lo: float, hi: float) -> float:
    return float(np.sum(psd * _overlap_weights(freqs, lo, hi)))


def analyze_spectrum(mid: FloatArray, sr: float) -> dict[str, Any]:
    """Octave bands and spectral tilt of a mono (mid) signal.

    See the module docstring for conventions. Returns ``octave_bands`` (label ->
    ``{"centre_hz", "db"}``, ``db`` relative to the 20 Hz-20 kHz total, ``None``
    above Nyquist or for silence) and ``tilt_db_per_oct``.
    """
    freqs, psd = welch_psd(mid, sr)
    nyq = sr / 2.0
    t_lo, t_hi = TOTAL_RANGE_HZ[0], min(TOTAL_RANGE_HZ[1], nyq)
    total = band_energy(freqs, psd, t_lo, t_hi)
    silent = total <= EPS * 1e-6

    def rel_db(lo: float, hi: float) -> float | None:
        if lo >= nyq or silent:
            return None
        return power_db(band_energy(freqs, psd, lo, min(hi, nyq)) / total)

    octaves: dict[str, Any] = {}
    fit_x: list[float] = []
    fit_y: list[float] = []
    for label, fc in OCTAVE_BANDS:
        lo, hi = fc / math.sqrt(2.0), fc * math.sqrt(2.0)
        db = rel_db(lo, hi)
        octaves[label] = {"centre_hz": num(fc, 1), "db": num(db, 2)}
        if db is not None and TILT_RANGE_HZ[0] <= fc <= TILT_RANGE_HZ[1] and hi <= nyq:
            # Energy per Hz: subtract 10*log10(bandwidth) so the slope describes the PSD.
            fit_x.append(math.log2(fc))
            fit_y.append(db - 10.0 * math.log10(hi - lo))
    tilt = float(np.polyfit(fit_x, fit_y, 1)[0]) if len(fit_x) >= 3 and not silent else None
    return {"octave_bands": octaves, "tilt_db_per_oct": num(tilt, 2)}
