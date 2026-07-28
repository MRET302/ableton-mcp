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

:func:`compare` diffs two measurements, which is how mix decisions actually get
made — before/after a change, or your mix against a reference.
"""

from __future__ import annotations

import array
import math
import wave
from typing import Any


def _rich_available() -> bool:
    """Probe for the optional analysis deps by importing them.

    The imports are the test — nothing uses the bound names — so both linters
    are told so explicitly rather than left to guess.
    """
    try:
        import librosa  # noqa: F401  # pyright: ignore[reportUnusedImport]
        import numpy  # noqa: F401  # pyright: ignore[reportUnusedImport]
    except Exception:
        return False
    return True


# Probed once at import so callers/tools can advertise the capability cheaply.
RICH_AVAILABLE: bool = _rich_available()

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
                    f"Only WAV is supported, got .{suffix}. Convert it first "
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


def analyze_rich(
    path: str, *, max_seconds: float | None = None, offset_seconds: float = 0.0
) -> dict[str, Any]:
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
    y_stereo, sr = librosa.load(
        path, sr=None, mono=False, duration=load_duration, offset=offset_seconds
    )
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
        "onset_count": len(onset_times),
        "onset_rate_per_s": onset_rate,
        # Actual onset positions (seconds), so an agent can place slices/chops
        # directly instead of re-guessing with Live's transient sensitivity.
        "onset_times_s": [round(float(t), 4) for t in onset_times],
    }
    result.update(_estimate_key(chroma_mean, np))
    result.update(_stereo_metrics(y_stereo, np))
    result.update(_loudness_lufs(data_for_lufs, int(sr), np))
    return result


def analyze(
    path: str,
    *,
    rich: bool = True,
    max_seconds: float | None = None,
    offset_seconds: float = 0.0,
) -> dict[str, Any]:
    """Full analysis: always the basic tier, plus the rich tier when available.

    ``max_seconds`` trims both tiers to the first N seconds so a capture's
    realtime-recording overshoot doesn't skew the measurements.
    """
    result = analyze_basic(path, max_seconds=max_seconds, offset_seconds=offset_seconds)
    if "error" in result:
        return result
    if rich:
        result.update(analyze_rich(path, max_seconds=max_seconds, offset_seconds=offset_seconds))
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
    for key in ("peak_dbfs", "rms_dbfs", "crest_factor_db", "lufs_integrated"):
        cmped = _cmp(a, b, key)
        if cmped is not None:
            level[key] = cmped
    out["level"] = level

    # ── Spectral balance (the headline for mix work) ─────────────────────────
    bands_a, bands_b = a.get("bands"), b.get("bands")
    if isinstance(bands_a, dict) and isinstance(bands_b, dict):
        bands: dict[str, Any] = {}
        for name in _BAND_LABELS:
            ba, bb = bands_a.get(name), bands_b.get(name)
            if not isinstance(ba, dict) or not isinstance(bb, dict):
                continue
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
    ):
        cmped = _cmp(a, b, key, ndigits=nd)
        if cmped is not None:
            spectral[key] = cmped
    if spectral:
        out["spectral"] = spectral

    # ── Stereo, rhythm, tonality ─────────────────────────────────────────────
    stereo: dict[str, Any] = {}
    for key in ("stereo_width", "stereo_correlation"):
        cmped = _cmp(a, b, key, ndigits=3)
        if cmped is not None:
            stereo[key] = cmped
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
    if b.get("silent") and not a.get("silent"):
        flags.append(f"{label_b} is SILENT — the change may have muted something")
    if b.get("effectively_mono") and not a.get("effectively_mono"):
        flags.append(f"{label_b} collapsed to mono")
    corr_b = b.get("stereo_correlation")
    if isinstance(corr_b, (int, float)) and corr_b < 0:
        flags.append(f"{label_b} has negative L/R correlation — possible phase problem")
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
