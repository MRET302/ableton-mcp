"""Audio measurement, from stdlib-only up to spectral/rhythmic features.

Two tiers, so the server stays useful whether or not the optional analysis
dependencies are installed:

- **basic** (:func:`analyze_basic`): pure standard library. Peak/RMS in linear
  and dBFS, DC offset, duration, leading/trailing silence. Always available.
- **rich** (:func:`analyze_rich`): needs ``numpy`` + ``librosa`` (the ``audio``
  extra). Adds loudness, spectral balance (centroid/rolloff/bandwidth/flatness),
  low/mid/high band energy, tempo estimate, and onset density — the stuff that
  lets an agent say "the low-mids are muddy" instead of just "it's -6 dBFS".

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


def analyze_rich(path: str, *, max_seconds: float | None = None) -> dict[str, Any]:
    """Spectral + rhythmic features via numpy/librosa.

    Returns ``{"rich_available": False}`` if the optional deps are missing so
    the caller can merge it in unconditionally. ``max_seconds`` trims analysis
    to the first N seconds (see :func:`analyze_basic`).
    """
    if not RICH_AVAILABLE:
        return {"rich_available": False}

    import librosa
    import numpy as np

    # mono for analysis; keep native sample rate.
    load_duration = max_seconds if (max_seconds and max_seconds > 0) else None
    y, sr = librosa.load(path, sr=None, mono=True, duration=load_duration)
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

    # Coarse low/mid/high energy split (fractions of total spectral energy).
    freqs = librosa.fft_frequencies(sr=sr)
    power = (stft**2).sum(axis=1)
    total = float(power.sum()) or 1.0
    low = float(power[freqs < 250].sum()) / total
    mid = float(power[(freqs >= 250) & (freqs < 4000)].sum()) / total
    high = float(power[freqs >= 4000].sum()) / total

    tempo = librosa.beat.beat_track(y=y, sr=sr)[0]
    tempo_bpm = float(np.asarray(tempo).item()) if np.size(tempo) else 0.0

    onset_times = librosa.onset.onset_detect(y=y, sr=sr, units="time")
    duration = len(y) / float(sr)
    onset_rate = (len(onset_times) / duration) if duration > 0 else 0.0

    return {
        "rich_available": True,
        "spectral_centroid_hz": centroid,
        "spectral_rolloff_hz": rolloff,
        "spectral_bandwidth_hz": bandwidth,
        "spectral_flatness": flatness,
        "zero_crossing_rate": zcr,
        "band_energy": {"low": low, "mid": mid, "high": high},
        "estimated_tempo_bpm": tempo_bpm,
        "onset_count": int(len(onset_times)),
        "onset_rate_per_s": onset_rate,
        # Actual onset positions (seconds), so an agent can place slices/chops
        # directly instead of re-guessing with Live's transient sensitivity.
        "onset_times_s": [round(float(t), 4) for t in onset_times],
    }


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
