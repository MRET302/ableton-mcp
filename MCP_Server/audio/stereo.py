"""Stereo image per band: L/R correlation and side-vs-mid energy.

Ported from the upstream ``MCP_Server/ears/stereo.py``. These sit alongside
the broadband ``stereo_correlation`` / ``stereo_width`` (side/mid RMS ratio)
that :mod:`.analysis` already reports; the point of the port is the per-band
split, because a mix can be fine overall and still have a wide, phasey low end
that collapses on a mono club system.

``width_db = 10*log10(E_side / E_mid)`` with ``mid = (L+R)/2`` and
``side = (L-R)/2``. 0 dB means as much side as mid energy (very wide).
About -10 dB is a typically wide mix, below -20 dB is narrow, and identical
channels sit at the -100 dB floor. Inverted channels give +100.

Band splits use 4th-order Butterworth filters (``sosfilt``). The phase shift
is identical on both channels, so correlation and width are unaffected.
"""

from __future__ import annotations

from typing import Any

import numpy as np
from scipy import signal

from .dsp import FloatArray, num

LOW_SPLIT_HZ = 150.0
HIGH_SPLIT_HZ = 5000.0
_WIDTH_FLOOR = 1e-10  # relative floor -> width clamps to +/-100 dB


def correlation(left: FloatArray, right: FloatArray) -> float | None:
    """Pearson correlation of L and R; ``None`` when either channel is silent."""
    lc = left - left.mean()
    rc = right - right.mean()
    denom = np.sqrt(np.dot(lc, lc) * np.dot(rc, rc))
    if denom <= 1e-20 * max(lc.size, 1):
        return None
    return float(np.dot(lc, rc) / denom)


def width_db(left: FloatArray, right: FloatArray) -> float | None:
    """Side energy minus mid energy, in dB (clamped to +/-100)."""
    m = 0.5 * (left + right)
    s = 0.5 * (left - right)
    em, es = float(np.dot(m, m)), float(np.dot(s, s))
    total = em + es
    if total <= 1e-20 * max(left.size, 1):
        return None
    floor = _WIDTH_FLOOR * total
    return float(10.0 * np.log10((es + floor) / (em + floor)))


def analyze_stereo(x: FloatArray, sr: float) -> dict[str, Any]:
    """Per-band stereo metrics for a 2-channel ``(n, 2)`` signal.

    Returns ``stereo_width_db`` (broadband side-vs-mid energy), ``stereo_bands``
    (``low`` <150 Hz, ``mid`` 150 Hz-5 kHz, ``high`` >5 kHz, each with
    ``correlation`` and ``width_db``; ``high`` is ``None`` when 5 kHz is too
    close to Nyquist) and ``low_end_mono_compatible``.
    """
    left, right = x[:, 0], x[:, 1]

    def band(y: FloatArray, label: str) -> dict[str, Any]:
        return {
            "range": label,
            "correlation": num(correlation(y[:, 0], y[:, 1]), 3),
            "width_db": num(width_db(y[:, 0], y[:, 1]), 2),
        }

    lp = signal.butter(4, LOW_SPLIT_HZ, btype="low", fs=sr, output="sos")
    low = np.asarray(signal.sosfilt(lp, x, axis=0))
    low_corr = correlation(low[:, 0], low[:, 1])

    hi_edge = min(HIGH_SPLIT_HZ, 0.45 * sr)
    bp = signal.butter(4, [LOW_SPLIT_HZ, hi_edge], btype="band", fs=sr, output="sos")
    mid_band = np.asarray(signal.sosfilt(bp, x, axis=0))

    high: dict[str, Any] | None = None
    if HIGH_SPLIT_HZ < 0.45 * sr:
        hp = signal.butter(4, HIGH_SPLIT_HZ, btype="high", fs=sr, output="sos")
        high = band(np.asarray(signal.sosfilt(hp, x, axis=0)), ">5 kHz")

    return {
        "stereo_width_db": num(width_db(left, right), 2),
        "stereo_bands": {
            "low": band(low, "<150 Hz"),
            "mid": band(mid_band, "150 Hz-5 kHz"),
            "high": high,
        },
        # Low-end correlation above 0.7 survives mono summing. No low end at
        # all cannot cancel in mono, so that counts as compatible too.
        "low_end_mono_compatible": bool(low_corr is None or low_corr > 0.7),
    }
