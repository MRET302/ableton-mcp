"""Audio measurement, from stdlib-only up to spectral/rhythmic features.

Two tiers, so the server stays useful whether or not the optional analysis
dependencies are installed:

- **basic** (:func:`analyze_basic`): pure standard library. Peak/RMS in linear
  and dBFS, DC offset, duration, leading/trailing silence. Always available.
- **rich** (:func:`analyze_rich`): needs ``numpy`` + ``librosa`` (the ``audio``
  extra). Adds spectral balance (centroid/rolloff/bandwidth/flatness), coarse
  AND fine frequency bands (with absolute per-band levels), tempo, onset
  positions, musical key (Krumhansl-Schmuckler), stereo width/correlation, and
  integrated LUFS loudness (the last needs ``pyloudnorm``) — the stuff that lets
  an agent say "the low-mids are muddy in G minor and it's too mono" instead of
  just "it's -6 dBFS".

:func:`analyze` merges both, degrading gracefully to basic-only. Heavy imports
are done lazily inside functions so importing this module (and starting the MCP
server) stays fast.
"""

from __future__ import annotations

import array
import math
import wave
from typing import Any


def _rich_available() -> bool:
    try:
        import librosa  # noqa: F401
        import numpy  # noqa: F401
    except Exception:
        return False
    return True


# Probed once at import so callers/tools can advertise the capability cheaply.
RICH_AVAILABLE: bool = _rich_available()

# -60 dBFS: below this a frame counts as silence for leading/trailing trims.
_SILENCE_THRESH = 10 ** (-60.0 / 20.0)


def _dbfs(x: float) -> float:
    return 20.0 * math.log10(x) if x > 1e-12 else -120.0


def analyze_basic(path: str, *, max_seconds: float | None = None) -> dict[str, Any]:
    """Measure a WAV file with the standard library (streaming, no numpy).

    Returns peak/RMS in linear and dBFS, DC offset, duration, and leading/
    trailing silence. Supports 8/16/24/32-bit PCM WAV.

    ``max_seconds`` caps analysis to the first N seconds — used to trim a
    capture's realtime-recording overshoot so measurements reflect exactly the
    requested window (a captured clip runs slightly long, and that variable tail
    otherwise adds noise between otherwise-identical captures).
    """
    with wave.open(path, "rb") as wf:
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        fr = wf.getframerate()
        nframes = wf.getnframes()
        if fr <= 0 or nframes <= 0:
            return {"error": "Empty or invalid WAV", "path": path}
        if max_seconds is not None and max_seconds > 0:
            nframes = min(nframes, int(max_seconds * fr))
        full_scale = float(1 << (8 * sw - 1))

        def to_floats(raw: bytes) -> list[float]:
            if sw == 2:
                a = array.array("h")
                a.frombytes(raw)
                return [v / full_scale for v in a]
            if sw == 4:
                a = array.array("i")
                a.frombytes(raw)
                return [v / full_scale for v in a]
            if sw == 1:
                a = array.array("B")
                a.frombytes(raw)
                return [(v - 128) / full_scale for v in a]
            if sw == 3:
                return [
                    int.from_bytes(raw[k : k + 3], "little", signed=True) / full_scale
                    for k in range(0, len(raw) - 2, 3)
                ]
            raise ValueError(f"Unsupported sample width: {sw} bytes")

        peak = 0.0
        sum_sq = 0.0
        sum_val = 0.0
        count = 0
        leading = 0
        trailing = 0
        seen_sound = False
        remaining = nframes
        while remaining > 0:
            n = min(8192, remaining)
            raw = wf.readframes(n)
            if not raw:
                break
            vals = to_floats(raw)
            for v in vals:
                av = -v if v < 0 else v
                if av > peak:
                    peak = av
                sum_sq += v * v
                sum_val += v
                count += 1
            for f in range(0, len(vals), nch):
                env = 0.0
                for s in vals[f : f + nch]:
                    a2 = -s if s < 0 else s
                    if a2 > env:
                        env = a2
                if env < _SILENCE_THRESH:
                    if not seen_sound:
                        leading += 1
                    trailing += 1
                else:
                    seen_sound = True
                    trailing = 0
            remaining -= n

    if count == 0:
        return {"error": "No samples read", "path": path}
    rms = math.sqrt(sum_sq / count)

    return {
        "path": path,
        "sample_rate": fr,
        "channels": nch,
        "bit_depth": sw * 8,
        "duration_s": nframes / float(fr),
        "peak": peak,
        "peak_dbfs": _dbfs(peak),
        "rms": rms,
        "rms_dbfs": _dbfs(rms),
        # Peak-to-RMS in dB: high = spiky/transient-heavy, low = dense/limited.
        # Catches the "cut lows -> RMS drops but transients now clip" failure
        # that neither peak nor RMS shows on its own.
        "crest_factor_db": _dbfs(peak) - _dbfs(rms),
        "dc_offset": sum_val / count,
        "silent": peak < _SILENCE_THRESH,
        # A mix-listening tool should shout about clipping: peak within ~0.01 dB
        # of full scale means the signal hit the ceiling.
        "clipped": peak >= 0.999,
        "leading_silence_s": leading / float(fr),
        "trailing_silence_s": trailing / float(fr),
    }


# Krumhansl-Schmuckler key profiles (tonal hierarchy weights, tonic at index 0)
# and the 12 pitch classes starting at C — used for key estimation from chroma.
_KRUMHANSL_MAJOR = (6.35, 2.23, 3.48, 2.33, 4.38, 4.09, 2.52, 5.19, 2.39, 3.66, 2.29, 2.88)
_KRUMHANSL_MINOR = (6.33, 2.68, 3.52, 5.38, 2.60, 3.53, 2.54, 4.75, 3.98, 2.69, 3.34, 3.17)
_PITCH_CLASSES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")

# Mix-oriented frequency bands (Hz), finer than the coarse low/mid/high split so
# 250-500 "mud" is distinguishable from 2-6 kHz "harshness". None = open-ended.
_MIX_BANDS = (
    ("sub", 0.0, 60.0),
    ("bass", 60.0, 250.0),
    ("low_mid", 250.0, 500.0),
    ("mid", 500.0, 2000.0),
    ("high_mid", 2000.0, 6000.0),
    ("high", 6000.0, None),
)


def _estimate_key(chroma_mean: Any, np: Any) -> dict[str, Any]:
    """Krumhansl-Schmuckler key estimate from a 12-bin mean chroma vector."""
    best_r = -2.0
    best_shift = 0
    best_mode = "major"
    for mode, profile in (("major", _KRUMHANSL_MAJOR), ("minor", _KRUMHANSL_MINOR)):
        prof = np.asarray(profile, dtype=float)
        for shift in range(12):
            rotated = np.roll(prof, shift)  # tonic -> pitch class `shift`
            if np.std(chroma_mean) < 1e-9:
                continue
            r = float(np.corrcoef(chroma_mean, rotated)[0, 1])
            if r > best_r:
                best_r, best_shift, best_mode = r, shift, mode
    tonic = _PITCH_CLASSES[best_shift]
    return {
        "key": tonic,
        "mode": best_mode,
        "key_name": f"{tonic} {best_mode}",
        "key_confidence": round(best_r, 3),
    }


def _stereo_metrics(y_stereo: Any, np: Any) -> dict[str, Any]:
    """L/R correlation and mid/side width. Reports mono for single-channel audio."""
    if y_stereo.ndim == 1 or y_stereo.shape[0] < 2:
        return {
            "channels_analyzed": 1,
            "stereo_correlation": 1.0,
            "stereo_width": 0.0,
            "effectively_mono": True,
        }
    left, right = y_stereo[0], y_stereo[1]
    if np.std(left) < 1e-9 or np.std(right) < 1e-9:
        corr = 1.0
    else:
        corr = float(np.corrcoef(left, right)[0, 1])
    mid = (left + right) / 2.0
    side = (left - right) / 2.0
    mid_rms = float(np.sqrt(np.mean(mid**2)))
    side_rms = float(np.sqrt(np.mean(side**2)))
    width = (side_rms / mid_rms) if mid_rms > 1e-9 else 0.0
    return {
        "channels_analyzed": 2,
        # +1 fully correlated (mono-like), 0 uncorrelated, -1 out of phase.
        "stereo_correlation": round(corr, 3),
        # side/mid RMS ratio: 0 = mono, higher = wider.
        "stereo_width": round(width, 3),
        "effectively_mono": bool(corr > 0.99 and width < 0.02),
    }


def _loudness_lufs(data_for_lufs: Any, sr: int, np: Any) -> dict[str, Any]:
    """Integrated loudness (LUFS, ITU-R BS.1770) via pyloudnorm, if installed."""
    try:
        import pyloudnorm as pyln
    except Exception:
        return {"lufs_available": False}
    try:
        meter = pyln.Meter(sr)
        loud = meter.integrated_loudness(data_for_lufs)
        val = round(float(loud), 2) if np.isfinite(loud) else None
    except Exception:
        # Too short for a gating block, or otherwise unmeasurable.
        val = None
    return {"lufs_available": True, "lufs_integrated": val}


def analyze_rich(path: str, *, max_seconds: float | None = None) -> dict[str, Any]:
    """Spectral, rhythmic, tonal, loudness and stereo features via numpy/librosa.

    Returns ``{"rich_available": False}`` if the optional deps are missing so
    the caller can merge it in unconditionally. ``max_seconds`` trims analysis
    to the first N seconds (see :func:`analyze_basic`). LUFS additionally needs
    ``pyloudnorm``; without it the loudness field degrades gracefully.
    """
    if not RICH_AVAILABLE:
        return {"rich_available": False}

    import librosa
    import numpy as np

    # Load stereo (keeps channels for width/LUFS); derive mono for the rest.
    load_duration = max_seconds if (max_seconds and max_seconds > 0) else None
    y_stereo, sr = librosa.load(path, sr=None, mono=False, duration=load_duration)
    y = y_stereo if y_stereo.ndim == 1 else y_stereo.mean(axis=0)
    if y.size == 0:
        return {"rich_available": True, "error": "empty audio"}

    def f(x: Any) -> float:
        return float(np.asarray(x).mean())

    stft = np.abs(librosa.stft(y))
    centroid = f(librosa.feature.spectral_centroid(S=stft, sr=sr))
    rolloff = f(librosa.feature.spectral_rolloff(S=stft, sr=sr, roll_percent=0.85))
    bandwidth = f(librosa.feature.spectral_bandwidth(S=stft, sr=sr))
    flatness = f(librosa.feature.spectral_flatness(S=stft))
    zcr = f(librosa.feature.zero_crossing_rate(y))

    freqs = librosa.fft_frequencies(sr=sr)
    power = (stft**2).sum(axis=1)
    total = float(power.sum()) or 1.0

    # Coarse low/mid/high split (kept for continuity; boundaries match EQ Three).
    low = float(power[freqs < 250].sum()) / total
    mid = float(power[(freqs >= 250) & (freqs < 4000)].sum()) / total
    high = float(power[freqs >= 4000].sum()) / total

    # Finer mix bands with BOTH the energy fraction and an absolute level. The
    # absolute dBFS (overall RMS scaled by the band's energy share) distinguishes
    # "kick too loud" from "everything else too quiet" — the normalized fraction
    # alone cannot.
    overall_rms = float(np.sqrt(np.mean(y**2)))
    overall_rms_db = _dbfs(overall_rms)
    bands: dict[str, Any] = {}
    for name, lo, hi in _MIX_BANDS:
        mask = (freqs >= lo) if hi is None else ((freqs >= lo) & (freqs < hi))
        frac = float(power[mask].sum()) / total
        band_db = (overall_rms_db + 10.0 * math.log10(frac)) if frac > 1e-12 else -120.0
        bands[name] = {"fraction": round(frac, 4), "dbfs": round(band_db, 1)}

    tempo = librosa.beat.beat_track(y=y, sr=sr)[0]
    tempo_bpm = float(np.asarray(tempo).item()) if np.size(tempo) else 0.0

    onset_times = librosa.onset.onset_detect(y=y, sr=sr, units="time")
    duration = len(y) / float(sr)
    onset_rate = (len(onset_times) / duration) if duration > 0 else 0.0

    chroma_mean = librosa.feature.chroma_cqt(y=y, sr=sr).mean(axis=1)

    # pyloudnorm wants (samples,) mono or (samples, channels).
    data_for_lufs = y if y_stereo.ndim == 1 else y_stereo.T

    result: dict[str, Any] = {
        "rich_available": True,
        "spectral_centroid_hz": centroid,
        "spectral_rolloff_hz": rolloff,
        "spectral_bandwidth_hz": bandwidth,
        "spectral_flatness": flatness,
        "zero_crossing_rate": zcr,
        "band_energy": {"low": low, "mid": mid, "high": high},
        "bands": bands,
        "estimated_tempo_bpm": tempo_bpm,
        "onset_count": int(len(onset_times)),
        "onset_rate_per_s": onset_rate,
        # Actual onset positions (seconds), so an agent can place slices/chops
        # directly instead of re-guessing with Live's transient sensitivity.
        "onset_times_s": [round(float(t), 4) for t in onset_times],
    }
    result.update(_estimate_key(chroma_mean, np))
    result.update(_stereo_metrics(y_stereo, np))
    result.update(_loudness_lufs(data_for_lufs, int(sr), np))
    return result


def analyze(path: str, *, rich: bool = True, max_seconds: float | None = None) -> dict[str, Any]:
    """Full analysis: always the basic tier, plus the rich tier when available.

    ``max_seconds`` trims both tiers to the first N seconds so a capture's
    realtime-recording overshoot doesn't skew the measurements.
    """
    result = analyze_basic(path, max_seconds=max_seconds)
    if "error" in result:
        return result
    if rich:
        result.update(analyze_rich(path, max_seconds=max_seconds))
    return result


def spectrogram_png(path: str, *, mel: bool = True, max_seconds: float = 30.0) -> bytes:
    """Render a (mel) spectrogram of ``path`` to PNG bytes for the model to view.

    Requires the ``audio`` extra (numpy/librosa/matplotlib). Raises
    ``RuntimeError`` if those aren't installed.
    """
    try:
        import io

        import librosa
        import librosa.display
        import matplotlib

        matplotlib.use("Agg")  # headless: no display needed
        import matplotlib.pyplot as plt
        import numpy as np
    except Exception as e:  # pragma: no cover - depends on optional deps
        raise RuntimeError(
            "spectrogram_png requires the 'audio' extra (numpy, librosa, matplotlib). "
            "Install with: uv sync --extra audio"
        ) from e

    y, sr = librosa.load(path, sr=None, mono=True, duration=max_seconds)
    fig, ax = plt.subplots(figsize=(10, 4))
    if mel:
        s = librosa.feature.melspectrogram(y=y, sr=sr, n_mels=128)
        s_db = librosa.power_to_db(s, ref=np.max)
        librosa.display.specshow(s_db, sr=sr, x_axis="time", y_axis="mel", ax=ax)
        ax.set(title="Mel spectrogram (dB)")
    else:
        s_db = librosa.amplitude_to_db(np.abs(librosa.stft(y)), ref=np.max)
        librosa.display.specshow(s_db, sr=sr, x_axis="time", y_axis="log", ax=ax)
        ax.set(title="Spectrogram (dB)")
    fig.colorbar(ax.collections[0], ax=ax, format="%+2.0f dB")
    fig.tight_layout()

    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=90)
    plt.close(fig)
    return buf.getvalue()
