"""Audio measurement, from stdlib-only up to spectral/rhythmic features.

Two tiers, so the server stays useful whether or not the optional analysis
dependencies are installed:

- **basic** (:func:`analyze_basic`): pure standard library. Peak/RMS in linear
  and dBFS, DC offset, duration, leading/trailing silence. Always available
  for PCM WAV; with soundfile installed the same fields are also computed for
  AIFF, FLAC and float WAV.
- **rich** (:func:`analyze_rich`): needs the ``audio`` extra (numpy, scipy,
  soundfile, librosa). Adds spectral balance (centroid/rolloff/bandwidth/
  flatness), coarse AND fine frequency bands (with absolute per-band levels),
  octave bands and spectral tilt, tempo, onset positions, musical key
  (Krumhansl-Schmuckler, plus top-3 candidates), stereo width/correlation
  overall and per band, and BS.1770-4 loudness (integrated, short-term max,
  LRA, true peak) — the stuff that lets an agent say "the low-mids are muddy
  in G minor and it's too mono" instead of just "it's -6 dBFS". Given the
  tempo, it also measures groove (swing, timing spread) and chords per bar.

The BS.1770 loudness, per-band stereo, groove, key-candidate/chord, octave
band and loading code is ported from the upstream ``MCP_Server/ears``
package, into :mod:`.loudness`, :mod:`.stereo`, :mod:`.groove`,
:mod:`.tonal`, :mod:`.spectrum` and :mod:`.loading`.

:func:`analyze` merges both, degrading gracefully to basic-only. Heavy imports
are done lazily inside functions so importing this module (and starting the MCP
server) stays fast.

:func:`compare` diffs two measurements, which is how mix decisions actually get
made — before/after a change, or your mix against a reference.
"""

from __future__ import annotations

import array
import math
import wave
from collections.abc import Callable
from typing import IO, TYPE_CHECKING, Any, Protocol, cast

if TYPE_CHECKING:
    from .dsp import FloatArray


def _importable(*modules: str) -> bool:
    """Probe for optional deps by importing them (the import is the test)."""
    import importlib

    try:
        for name in modules:
            importlib.import_module(name)
    except Exception:
        return False
    return True


# Probed once at import so callers/tools can advertise the capability cheaply.
# scipy and soundfile come with librosa, but the ported BS.1770 / stereo /
# groove / tonal modules import them directly, so they are probed explicitly.
RICH_AVAILABLE: bool = _importable("numpy", "scipy", "soundfile", "librosa")
# Enough to decode non-WAV files (AIFF, FLAC, float WAV) for the basic tier.
SOUNDFILE_AVAILABLE: bool = _importable("numpy", "soundfile")

# -60 dBFS: below this a frame counts as silence for leading/trailing trims.
_SILENCE_THRESH = 10 ** (-60.0 / 20.0)


def _dbfs(x: float) -> float:
    return 20.0 * math.log10(x) if x > 1e-12 else -120.0


def analyze_basic(
    path: str, *, max_seconds: float | None = None, offset_seconds: float = 0.0
) -> dict[str, Any]:
    """Measure a WAV file with the standard library (streaming, no numpy).

    Returns peak/RMS in linear and dBFS, DC offset, duration, and leading/
    trailing silence. Supports 8/16/24/32-bit PCM WAV.

    ``max_seconds`` caps analysis to the first N seconds — used to trim a
    capture's realtime-recording overshoot so measurements reflect exactly the
    requested window (a captured clip runs slightly long, and that variable tail
    otherwise adds noise between otherwise-identical captures).
    """
    try:
        # SIM115 is suppressed below: the handle *is* context-managed, by the
        # `with wf:` further down. It cannot be opened inside that `with`,
        # because the except clause here turns a non-WAV path into a friendly
        # result rather than an exception.
        wf = wave.open(path, "rb")  # noqa: SIM115
    except (wave.Error, EOFError) as e:
        # The stdlib message is "file does not start with RIFF id", which reads
        # as corruption. It is nearly always just a non-WAV file: Live's own
        # Core Library is full of .aif, and get_simpler_info / get_clip_file_path
        # hand those paths straight back — the documented way to find a file to
        # analyze produces files this cannot open.
        suffix = path.rsplit(".", 1)[-1].lower() if "." in path else ""
        if suffix and suffix != "wav":
            return {
                "error": (
                    f"Only WAV is supported without the 'audio' extra, got .{suffix}. "
                    "Install it (uv sync --extra audio) or convert the file first "
                    f"(e.g. `afconvert -f WAVE -d LEI16 in.{suffix} out.wav`)."
                ),
                "path": path,
            }
        return {"error": f"Not a readable WAV file: {e}", "path": path}

    with wf:
        nch = wf.getnchannels()
        sw = wf.getsampwidth()
        fr = wf.getframerate()
        nframes = wf.getnframes()
        if fr <= 0 or nframes <= 0:
            return {"error": "Empty or invalid WAV", "path": path}
        # Seek first, then cap: measuring an arbitrary passage (a breakdown, a
        # chorus) is how you compare structure section by section, and without
        # this every measurement had to start at the top of the file.
        if offset_seconds > 0:
            start_frame = min(int(offset_seconds * fr), nframes)
            wf.setpos(start_frame)
            nframes -= start_frame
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
                peak = max(peak, av)
                sum_sq += v * v
                sum_val += v
                count += 1
            for f in range(0, len(vals), nch):
                env = 0.0
                for s in vals[f : f + nch]:
                    a2 = -s if s < 0 else s
                    env = max(env, a2)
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
        "offset_s": offset_seconds,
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


def _basic_from_frames(
    x: FloatArray, sr: int, path: str, *, offset_seconds: float, bit_depth: int | None
) -> dict[str, Any]:
    """The :func:`analyze_basic` fields, computed from decoded ``(n, channels)`` samples.

    Used when the stdlib ``wave`` reader cannot open the file (AIFF, FLAC,
    float WAV) but soundfile can, so the basic tier is not WAV-only whenever
    the ``audio`` extra is installed.
    """
    import numpy as np

    n, nch = x.shape
    env = np.max(np.abs(x), axis=1)
    peak = float(env.max())
    rms = float(np.sqrt(np.mean(np.square(x))))
    loud = np.flatnonzero(env >= _SILENCE_THRESH)
    leading = int(loud[0]) if loud.size else n
    trailing = int(n - 1 - loud[-1]) if loud.size else n
    return {
        "path": path,
        "sample_rate": sr,
        "channels": nch,
        "bit_depth": bit_depth,
        "duration_s": n / float(sr),
        "offset_s": offset_seconds,
        "peak": peak,
        "peak_dbfs": _dbfs(peak),
        "rms": rms,
        "rms_dbfs": _dbfs(rms),
        "crest_factor_db": _dbfs(peak) - _dbfs(rms),
        "dc_offset": float(np.mean(x)),
        "silent": peak < _SILENCE_THRESH,
        "clipped": peak >= 0.999,
        "leading_silence_s": leading / float(sr),
        "trailing_silence_s": trailing / float(sr),
    }


def _window(offset_seconds: float, max_seconds: float | None) -> tuple[float | None, float | None]:
    """``(start_s, end_s)`` for :func:`.loading.load_audio` from offset/length."""
    start = offset_seconds if offset_seconds > 0 else None
    end = (offset_seconds + max_seconds) if (max_seconds and max_seconds > 0) else None
    return start, end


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


def _loudness(x: Any, sr: int) -> dict[str, Any]:
    """BS.1770-4 loudness, true peak and loudness range (see :mod:`.loudness`).

    ``lufs_integrated`` keeps the name and meaning it had when pyloudnorm
    computed it (gated integrated loudness, ``None`` for silence). A file
    shorter than one 400 ms gating block is now measured as a single block
    instead of coming back ``None``.
    """
    from . import loudness

    m = loudness.measure(x, sr)
    return {
        "lufs_available": True,
        "lufs_integrated": m["integrated_lufs"],
        "lufs_short_term_max": m["short_term_max_lufs"],
        "loudness_range_lu": m["loudness_range_lu"],
        "true_peak_dbtp": m["true_peak_dbtp"],
    }


def _validate_bpm(bpm: object, beat_offset_seconds: object) -> None:
    # ``object``, not ``float``: the values arrive from JSON tool arguments, so
    # this is the runtime guard against bools, strings and NaN.
    if bpm is not None and (
        isinstance(bpm, bool)
        or not isinstance(bpm, (int, float))
        or not math.isfinite(bpm)
        or not 20 <= bpm <= 400
    ):
        raise ValueError("bpm must be finite and within 20..400")
    if not isinstance(beat_offset_seconds, (int, float)) or not math.isfinite(beat_offset_seconds):
        raise ValueError("beat_offset_seconds must be finite")


def analyze_rich(
    path: str,
    *,
    max_seconds: float | None = None,
    offset_seconds: float = 0.0,
    bpm: float | None = None,
    beat_offset_seconds: float = 0.0,
    frames: tuple[FloatArray, int] | None = None,
) -> dict[str, Any]:
    """Spectral, rhythmic, tonal, loudness and stereo features via numpy/scipy/librosa.

    Returns ``{"rich_available": False}`` if the optional deps are missing so
    the caller can merge it in unconditionally. ``max_seconds`` trims analysis
    to the first N seconds (see :func:`analyze_basic`). The file is decoded
    with soundfile, so AIFF and FLAC work as well as WAV. A file this tier
    cannot decode gives ``rich_error`` instead of failing the basic tier.

    ``bpm`` (the song tempo) enables the ``groove`` section (swing, timing
    spread, kick grid offset) and ``chords_per_bar``; ``beat_offset_seconds``
    is the time of a downbeat from the start of the analysed window (0 for a
    beat-locked capture). ``frames`` passes already-decoded ``(samples, sr)``
    to skip a second read.
    """
    if not RICH_AVAILABLE:
        return {"rich_available": False}
    _validate_bpm(bpm, beat_offset_seconds)

    import librosa
    import numpy as np

    from . import groove, spectrum, stereo, tonal
    from .loading import load_audio

    if frames is None:
        try:
            frames = load_audio(path, *_window(offset_seconds, max_seconds))
        except ValueError as e:
            return {"rich_available": True, "rich_error": str(e)}
    x, sr = frames
    # librosa's layout: (channels, samples), or 1-D for mono.
    y_stereo = x[:, 0] if x.shape[1] == 1 else x.T
    y = x.mean(axis=1)
    if y.size == 0:
        return {"rich_available": True, "rich_error": "empty audio"}
    # A DC offset (Live's resample captures carry ~0.007) lands in the 0 Hz
    # bin and would count as sub energy; the spectral measures are of the
    # audio around it. dc_offset in the basic measures still reports it.
    y = y - y.mean()

    def f(v: Any) -> float:
        return float(np.asarray(v).mean())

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
        "onset_count": len(onset_times),
        "onset_rate_per_s": onset_rate,
        # Actual onset positions (seconds), so an agent can place slices/chops
        # directly instead of re-guessing with Live's transient sensitivity.
        "onset_times_s": [round(float(t), 4) for t in onset_times],
    }
    # Octave bands (31.5 Hz-16 kHz, relative to the 20 Hz-20 kHz total) and the
    # PSD slope in dB/octave: one brightness number that, unlike the centroid,
    # is not dragged around by a single loud element.
    result.update(spectrum.analyze_spectrum(y, sr))
    result.update(_estimate_key(chroma_mean, np))
    result.update(tonal.analyze_tonal(y, sr, bpm, beat_offset_seconds))
    result.update(_stereo_metrics(y_stereo, np))
    if x.shape[1] >= 2:
        result.update(stereo.analyze_stereo(x[:, :2], sr))
    result.update(_loudness(x, int(sr)))
    if bpm:
        result["groove"] = groove.analyze_groove(y, sr, float(bpm), float(beat_offset_seconds))
    return result


# A DC offset worth mentioning: -46 dBFS. Clean audio sits near 1e-5.
_DC_WARN = 0.005


def build_warnings(result: dict[str, Any]) -> list[str]:
    """Plain-language red flags for one :func:`analyze` result (ported from upstream).

    True peak above the streaming ceiling, a crest factor that says the
    material is heavily limited, and a low end that will not survive mono.
    """
    out: list[str] = []
    integrated = result.get("lufs_integrated")
    tp = result.get("true_peak_dbtp")
    if isinstance(tp, (int, float)):
        # Loud masters lose more to lossy encoding, hence the stricter ceiling.
        loud_master = isinstance(integrated, (int, float)) and integrated > -14.0
        limit = -2.0 if loud_master else -1.0
        if tp > limit:
            why = " (the safe ceiling for masters louder than -14 LUFS)" if loud_master else ""
            out.append(
                f"True peak {tp:+.1f} dBTP is above {limit:.0f} dBTP{why}: risk of "
                "inter-sample clipping after encoding; lower the limiter ceiling."
            )
    dc = result.get("dc_offset")
    if isinstance(dc, (int, float)) and abs(dc) >= _DC_WARN:
        out.append(
            f"DC offset {dc:+.4f}: the waveform sits off zero, which costs headroom; "
            "a high-pass filter (or Utility's DC button) removes it."
        )
    crest = result.get("crest_factor_db")
    if isinstance(crest, (int, float)) and not result.get("silent") and crest < 6.0:
        out.append(f"Heavily limited, little transient punch (crest factor {crest:.1f} dB).")
    stereo_bands: dict[str, Any] = result.get("stereo_bands") or {}
    low: dict[str, Any] = stereo_bands.get("low") or {}
    low_corr = low.get("correlation")
    if isinstance(low_corr, (int, float)) and low_corr < 0.5:
        out.append(
            f"Low end has phase/stereo problems (correlation {low_corr:.2f} below 150 Hz): "
            "make bass and kick mono below ~120 Hz (Utility Bass Mono)."
        )
    return out


def analyze(
    path: str,
    *,
    rich: bool = True,
    max_seconds: float | None = None,
    offset_seconds: float = 0.0,
    bpm: float | None = None,
    beat_offset_seconds: float = 0.0,
) -> dict[str, Any]:
    """Full analysis: always the basic tier, plus the rich tier when available.

    ``max_seconds`` trims both tiers to the first N seconds so a capture's
    realtime-recording overshoot doesn't skew the measurements. ``bpm`` and
    ``beat_offset_seconds`` enable the tempo-grid features (see
    :func:`analyze_rich`). The result always carries a ``warnings`` list.
    """
    _validate_bpm(bpm, beat_offset_seconds)
    result = analyze_basic(path, max_seconds=max_seconds, offset_seconds=offset_seconds)
    frames: tuple[Any, int] | None = None
    if "error" in result:
        # The stdlib reader only does PCM WAV. With soundfile installed, decode
        # anything libsndfile reads (AIFF from Live's library, FLAC, float WAV).
        if not SOUNDFILE_AVAILABLE:
            return result
        from .loading import bit_depth, load_audio

        try:
            frames = load_audio(path, *_window(offset_seconds, max_seconds))
        except ValueError as e:
            return {"error": str(e), "path": path}
        result = _basic_from_frames(
            frames[0],
            frames[1],
            path,
            offset_seconds=offset_seconds,
            bit_depth=bit_depth(path),
        )
    if rich:
        result.update(
            analyze_rich(
                path,
                max_seconds=max_seconds,
                offset_seconds=offset_seconds,
                bpm=bpm,
                beat_offset_seconds=beat_offset_seconds,
                frames=frames,
            )
        )
    result["warnings"] = build_warnings(result)
    return result


# A delta smaller than this is not worth reporting: ~1 dB is around the just-
# noticeable difference for broadband level, and per-band estimates off a short
# capture jitter by a few tenths on their own.
_NOTABLE_DB = 1.0

# Minimum Krumhansl-Schmuckler correlation before a key estimate is allowed to
# drive a claim in the summary. Field measurement: percussive loops score
# 0.57-0.61 and the estimate flips between neighbouring keys between otherwise
# identical captures, which made the summary announce a key change for a pure
# +3 dB fader move. Clearly tonal material scores well above this.
_KEY_CONFIDENCE_FLOOR = 0.7

# A spectral centroid shift smaller than this fraction is noise. Field
# measurement: a pure gain change moved the centroid 0.08%, while a filter
# sweep moved it ~6% — so 2% sits ~25x above the noise floor and still catches
# a real automation move.
_NOTABLE_CENTROID_RATIO = 0.02


# A spectral tilt change smaller than this is not reported in the summary (the
# upstream ears package uses the same threshold).
_NOTABLE_TILT_DB_PER_OCT = 0.5


def _both_confident(conf_a: Any, conf_b: Any) -> bool:
    """True only when both key estimates clear :data:`_KEY_CONFIDENCE_FLOOR`."""
    if not isinstance(conf_a, (int, float)) or not isinstance(conf_b, (int, float)):
        return False
    return conf_a >= _KEY_CONFIDENCE_FLOOR and conf_b >= _KEY_CONFIDENCE_FLOOR


# Human-readable names for the mix bands, used in the summary lines.
_BAND_LABELS = {
    "sub": "sub (<60 Hz)",
    "bass": "bass (60-250 Hz)",
    "low_mid": "low-mid (250-500 Hz)",
    "mid": "mid (500 Hz-2 kHz)",
    "high_mid": "high-mid (2-6 kHz)",
    "high": "high (>6 kHz)",
}


def _cmp(
    a: dict[str, Any], b: dict[str, Any], key: str, *, ndigits: int = 2
) -> dict[str, Any] | None:
    """Paired a/b values plus ``b - a``, or None if either side is missing."""
    av, bv = a.get(key), b.get(key)
    if not isinstance(av, (int, float)) or not isinstance(bv, (int, float)):
        return None
    if isinstance(av, bool) or isinstance(bv, bool):
        return None
    return {
        "a": round(float(av), ndigits),
        "b": round(float(bv), ndigits),
        "delta": round(float(bv) - float(av), ndigits),
    }


def compare_analyses(
    a: dict[str, Any],
    b: dict[str, Any],
    *,
    label_a: str = "A",
    label_b: str = "B",
) -> dict[str, Any]:
    """Diff two :func:`analyze` results. All deltas are **b minus a**.

    The point of this over eyeballing two analyses: mix decisions are made from
    *differences*, not absolutes. "Spectral centroid 2400 Hz" is not a decision;
    "your high-mid is 4 dB hotter than the reference" is.

    The key subtlety is gain matching. If ``b`` is simply 3 dB louder overall,
    every band reads +3 dB and a naive reader concludes the whole tonal balance
    changed. Engineers always level-match before A/B-ing, so each band carries
    both ``delta_db`` (raw) and ``relative_delta_db`` (raw minus the overall RMS
    delta) — the latter answers "is the *balance* different" independent of
    level, and is what the summary is built from.

    Use it two ways:
    - **Before/after**: a = capture before a change, b = capture after.
    - **Reference matching**: a = the reference track, b = your mix.
    """
    for side, res in (("a", a), ("b", b)):
        if "error" in res:
            return {"error": f"analysis of {side} failed: {res['error']}"}

    out: dict[str, Any] = {
        "labels": {"a": label_a, "b": label_b},
        "note": f"All deltas are {label_b} minus {label_a}; positive = more in {label_b}.",
    }

    # ── Level ────────────────────────────────────────────────────────────────
    # gain_match_db is the practical takeaway: turn B by this much to match A.
    rms_delta = float(b.get("rms_dbfs", 0.0)) - float(a.get("rms_dbfs", 0.0))
    level: dict[str, Any] = {"gain_match_db": round(-rms_delta, 2)}
    for key in (
        "peak_dbfs",
        "rms_dbfs",
        "crest_factor_db",
        "lufs_integrated",
        "lufs_short_term_max",
        "loudness_range_lu",
        "true_peak_dbtp",
    ):
        cmped = _cmp(a, b, key)
        if cmped is not None:
            level[key] = cmped
    out["level"] = level

    # ── Spectral balance (the headline for mix work) ─────────────────────────
    bands_a, bands_b = a.get("bands"), b.get("bands")
    if isinstance(bands_a, dict) and isinstance(bands_b, dict):
        bands_a = cast(dict[str, Any], bands_a)
        bands_b = cast(dict[str, Any], bands_b)
        bands: dict[str, Any] = {}
        for name in _BAND_LABELS:
            ba, bb = bands_a.get(name), bands_b.get(name)
            if not isinstance(ba, dict) or not isinstance(bb, dict):
                continue
            ba = cast(dict[str, Any], ba)
            bb = cast(dict[str, Any], bb)
            delta = float(bb.get("dbfs", -120.0)) - float(ba.get("dbfs", -120.0))
            bands[name] = {
                "a_dbfs": ba.get("dbfs"),
                "b_dbfs": bb.get("dbfs"),
                "delta_db": round(delta, 2),
                "relative_delta_db": round(delta - rms_delta, 2),
            }
        if bands:
            out["bands"] = bands

    spectral: dict[str, Any] = {}
    for key, nd in (
        ("spectral_centroid_hz", 1),
        ("spectral_rolloff_hz", 1),
        ("spectral_bandwidth_hz", 1),
        ("spectral_flatness", 4),
        ("tilt_db_per_oct", 2),
    ):
        cmped = _cmp(a, b, key, ndigits=nd)
        if cmped is not None:
            spectral[key] = cmped
    if spectral:
        out["spectral"] = spectral

    # ── Stereo, rhythm, tonality ─────────────────────────────────────────────
    stereo: dict[str, Any] = {}
    for key in ("stereo_width", "stereo_correlation", "stereo_width_db"):
        cmped = _cmp(a, b, key, ndigits=3)
        if cmped is not None:
            stereo[key] = cmped
    # Per-band width (side-vs-mid energy, dB) from the ported stereo analysis.
    sb_a, sb_b = a.get("stereo_bands"), b.get("stereo_bands")
    if isinstance(sb_a, dict) and isinstance(sb_b, dict):
        sb_a = cast(dict[str, Any], sb_a)
        sb_b = cast(dict[str, Any], sb_b)
        for band in ("low", "mid", "high"):
            cmped = _cmp(sb_a.get(band) or {}, sb_b.get(band) or {}, "width_db")
            if cmped is not None:
                stereo[f"{band}_width_db"] = cmped
    if stereo:
        out["stereo"] = stereo

    rhythm: dict[str, Any] = {}
    for key in ("estimated_tempo_bpm", "onset_rate_per_s"):
        cmped = _cmp(a, b, key)
        if cmped is not None:
            rhythm[key] = cmped
    if rhythm:
        out["rhythm"] = rhythm

    if a.get("key_name") and b.get("key_name"):
        # Carry the confidences through. Krumhansl-Schmuckler always returns
        # *a* key, however weak the evidence, so on percussive material the
        # estimate flips between neighbouring keys run to run. Without these
        # numbers the summary reported "key changed" for a pure gain change.
        conf_a = a.get("key_confidence")
        conf_b = b.get("key_confidence")
        out["tonal"] = {
            "a_key": a.get("key_name"),
            "b_key": b.get("key_name"),
            "a_key_confidence": conf_a,
            "b_key_confidence": conf_b,
            "key_match": a.get("key_name") == b.get("key_name"),
            "key_reliable": _both_confident(conf_a, conf_b),
        }

    # ── Flags: state changes that matter regardless of magnitude ─────────────
    flags: list[str] = []
    if b.get("clipped") and not a.get("clipped"):
        flags.append(f"{label_b} CLIPS and {label_a} does not")
    elif a.get("clipped") and not b.get("clipped"):
        flags.append(f"{label_a} clips but {label_b} no longer does")
    elif a.get("clipped") and b.get("clipped"):
        flags.append(
            f"Both {label_a} and {label_b} CLIP: the differences below are measured "
            "on distorted audio; fix the clipping first"
        )
    if b.get("silent") and not a.get("silent"):
        flags.append(f"{label_b} is SILENT — the change may have muted something")
    if b.get("effectively_mono") and not a.get("effectively_mono"):
        flags.append(f"{label_b} collapsed to mono")
    corr_b = b.get("stereo_correlation")
    if isinstance(corr_b, (int, float)) and corr_b < 0:
        flags.append(f"{label_b} has negative L/R correlation — possible phase problem")
    if a.get("low_end_mono_compatible") is True and b.get("low_end_mono_compatible") is False:
        flags.append(f"{label_b} low end (<150 Hz) is no longer mono-compatible")
    if flags:
        out["flags"] = flags

    out["summary"] = _summarize(out, label_a, label_b)
    return out


def _summarize(cmp_result: dict[str, Any], label_a: str, label_b: str) -> list[str]:
    """Rank the differences that a producer would actually act on, loudest first.

    Band moves are reported gain-matched, because that is the question being
    asked ("did the tone change?"), with overall level called out separately.
    """
    lines: list[str] = []
    lines.extend(cmp_result.get("flags", []))

    level = cmp_result.get("level", {})
    rms = level.get("rms_dbfs")
    if rms and abs(rms["delta"]) >= _NOTABLE_DB:
        direction = "louder" if rms["delta"] > 0 else "quieter"
        lines.append(
            f"{label_b} is {abs(rms['delta']):.1f} dB {direction} overall "
            f"(gain-match: {level['gain_match_db']:+.1f} dB)"
        )

    scored: list[tuple[float, str]] = []
    for name, band in cmp_result.get("bands", {}).items():
        rel = band["relative_delta_db"]
        if abs(rel) < _NOTABLE_DB:
            continue
        word = "hotter" if rel > 0 else "thinner"
        scored.append(
            (abs(rel), f"{_BAND_LABELS[name]}: {rel:+.1f} dB {word} in {label_b} (gain-matched)")
        )
    lines.extend(text for _, text in sorted(scored, key=lambda s: -s[0]))

    # Brightness. The six bands can all sit under _NOTABLE_DB while the balance
    # inside them still tilts — a filter sweep is exactly that, and it used to
    # produce "No notable differences" despite a 200 Hz centroid move.
    centroid = cmp_result.get("spectral", {}).get("spectral_centroid_hz")
    if centroid and centroid["a"] > 0:
        ratio = centroid["delta"] / centroid["a"]
        if abs(ratio) >= _NOTABLE_CENTROID_RATIO:
            word = "brighter" if ratio > 0 else "darker"
            lines.append(
                f"{label_b} is {word}: spectral centroid "
                f"{centroid['a']:.0f} -> {centroid['b']:.0f} Hz ({ratio:+.0%})"
            )

    # Tilt catches a broad darker/brighter shift as a slope, independent of
    # where the centroid lands.
    tilt = cmp_result.get("spectral", {}).get("tilt_db_per_oct")
    if tilt and abs(tilt["delta"]) >= _NOTABLE_TILT_DB_PER_OCT:
        word = "brighter" if tilt["delta"] > 0 else "darker"
        lines.append(
            f"{label_b} tilts {abs(tilt['delta']):.1f} dB/oct {word} "
            f"({tilt['a']:.1f} -> {tilt['b']:.1f} dB/oct)"
        )

    crest = level.get("crest_factor_db")
    if crest and abs(crest["delta"]) >= _NOTABLE_DB:
        if crest["delta"] < 0:
            lines.append(
                f"{label_b} has {abs(crest['delta']):.1f} dB less crest factor — "
                "more compressed/denser, transients flatter"
            )
        else:
            lines.append(
                f"{label_b} has {crest['delta']:.1f} dB more crest factor — "
                "more dynamic, transients more exposed"
            )

    width = cmp_result.get("stereo", {}).get("stereo_width")
    if width and abs(width["delta"]) >= 0.05:
        word = "wider" if width["delta"] > 0 else "narrower"
        lines.append(f"{label_b} is {word} (stereo width {width['a']} -> {width['b']})")

    # Only claim a key change when both estimates are actually trustworthy.
    # An unreliable pair is silently dropped rather than reported as a change:
    # the estimates are still in `tonal` with their confidences for anyone who
    # wants to judge for themselves.
    tonal = cmp_result.get("tonal")
    if tonal and not tonal["key_match"] and tonal.get("key_reliable"):
        lines.append(
            f"Key differs: {label_a} {tonal['a_key']} "
            f"(confidence {tonal['a_key_confidence']:.2f}) vs "
            f"{label_b} {tonal['b_key']} (confidence {tonal['b_key_confidence']:.2f})"
        )

    if not lines:
        lines.append("No notable differences (all deltas below ~1 dB).")
    return lines


def compare(
    path_a: str,
    path_b: str,
    *,
    rich: bool = True,
    max_seconds: float | None = None,
    label_a: str = "A",
    label_b: str = "B",
    offset_a: float = 0.0,
    offset_b: float = 0.0,
) -> dict[str, Any]:
    """Analyze two WAVs and diff them. See :func:`compare_analyses` for the shape.

    ``offset_a`` / ``offset_b`` let you line up two passages that sit at
    different positions in their files — comparing your bar 20 against the
    reference's bar 20 without slicing either file first.
    """
    a = analyze(path_a, rich=rich, max_seconds=max_seconds, offset_seconds=offset_a)
    b = analyze(path_b, rich=rich, max_seconds=max_seconds, offset_seconds=offset_b)
    result = compare_analyses(a, b, label_a=label_a, label_b=label_b)
    result.setdefault("labels", {})
    result["paths"] = {"a": path_a, "b": path_b}
    return result


class _SpectrogramLibrosa(Protocol):
    """The librosa calls :func:`spectrogram_png` makes, typed.

    librosa's own annotations leave parts of these signatures Unknown
    (lazy-loaded aliases, an untyped ``ref`` callable), which strict pyright
    rejects at every use.
    """

    def load(
        self, path: str, *, sr: float | None, mono: bool, duration: float | None
    ) -> tuple[FloatArray, float]: ...

    def power_to_db(self, S: FloatArray, *, ref: Callable[..., Any]) -> FloatArray: ...

    def amplitude_to_db(self, S: FloatArray, *, ref: Callable[..., Any]) -> FloatArray: ...


class _PngFigure(Protocol):
    """The matplotlib ``Figure`` methods :func:`spectrogram_png` uses, typed.

    matplotlib types their ``**kwargs`` and path parameters as partly Unknown.
    """

    def colorbar(self, mappable: object, *, ax: object, format: str) -> object: ...

    def savefig(self, fname: IO[bytes], *, format: str, dpi: int) -> None: ...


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

    lr = cast(_SpectrogramLibrosa, librosa)
    y, sr = lr.load(path, sr=None, mono=True, duration=max_seconds)
    fig, ax = plt.subplots(figsize=(10, 4))
    png_fig = cast(_PngFigure, fig)
    if mel:
        s = librosa.feature.melspectrogram(y=y, sr=sr, n_mels=128)
        s_db = lr.power_to_db(s, ref=np.max)
        librosa.display.specshow(s_db, sr=sr, x_axis="time", y_axis="mel", ax=ax)
        ax.set(title="Mel spectrogram (dB)")
    else:
        s_db = lr.amplitude_to_db(np.abs(librosa.stft(y)), ref=np.max)
        librosa.display.specshow(s_db, sr=sr, x_axis="time", y_axis="log", ax=ax)
        ax.set(title="Spectrogram (dB)")
    png_fig.colorbar(ax.collections[0], ax=ax, format="%+2.0f dB")
    fig.tight_layout()

    buf = io.BytesIO()
    png_fig.savefig(buf, format="png", dpi=90)
    plt.close(fig)
    return buf.getvalue()
