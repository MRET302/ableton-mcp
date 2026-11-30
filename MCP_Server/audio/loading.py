"""Read audio files (WAV, AIFF, FLAC, ...) through libsndfile.

Ported from the upstream ``MCP_Server/ears/audio.py``. Needs numpy and
soundfile. This is what lets the rich tier open Live's ``.aif`` Core Library
samples, which the stdlib ``wave`` reader in the basic tier cannot.

Samples come back as float64 shaped ``(n_samples, channels)``; mono stays
``(n, 1)``.

The caps are looser than upstream's (120 s, 6 M samples, 128 MiB): this server
measures whole songs and sections of them (``offset_seconds`` 56.6 into a
track), which upstream's limits would refuse. Only the requested window is
decoded, so the sample cap is what bounds memory; the file-size cap just
refuses obviously unreasonable inputs.
"""

from __future__ import annotations

import math
import os
from typing import Any

import numpy as np
import soundfile as sf

from .dsp import FloatArray

MAX_SECONDS = 600
# Ten minutes of 48 kHz stereo: ~460 MB as float64.
MAX_SAMPLES = MAX_SECONDS * 48000 * 2
MAX_FILE_BYTES = 1024 * 1024 * 1024


def check_bounds(frames: int, channels: int, rate: int) -> None:
    """Refuse sample rates, channel counts or lengths the analyzers do not handle."""
    if not 8000 <= rate <= 192000 or not 1 <= channels <= 8:
        raise ValueError(f"Unsupported sample rate ({rate} Hz) or channel count ({channels})")
    if frames * channels > MAX_SAMPLES or frames > MAX_SECONDS * rate:
        raise ValueError(
            f"Audio window of {frames / rate:.1f} s exceeds the analysis limit "
            f"({MAX_SECONDS} s, {MAX_SAMPLES} samples); measure a section with "
            "offset_seconds / max_seconds instead"
        )


def _check_time(value: Any, label: str) -> None:
    if value is None:
        return
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(label + " must be finite and nonnegative")


def load_audio(
    path: str | os.PathLike[str],
    start_s: float | None = None,
    end_s: float | None = None,
) -> tuple[FloatArray, int]:
    """Read an audio file (anything libsndfile reads: WAV, AIFF, FLAC, ...).

    Integer and float encodings are both returned as float64 in [-1, 1]
    (float files may exceed that range; values are passed through).

    Returns ``(samples, sample_rate)`` with ``samples`` shaped ``(n, channels)``.
    Raises ``ValueError`` for a missing, empty or unreadable file, an empty
    time range, or a window over the size caps.
    """
    p = os.fspath(path)
    if not os.path.isfile(p):
        raise ValueError(f"Audio file not found: {p}")
    size = os.path.getsize(p)
    if size > MAX_FILE_BYTES:
        raise ValueError(f"Audio file exceeds {MAX_FILE_BYTES // (1024 * 1024)} MiB")
    if size == 0:
        raise ValueError(f"Audio file is empty (0 bytes): {p}")
    _check_time(start_s, "start_s")
    _check_time(end_s, "end_s")
    if start_s is not None and end_s is not None and end_s <= start_s:
        raise ValueError("end_s must be greater than start_s")
    try:
        info = sf.info(p)
    except Exception as exc:  # libsndfile raises its own error types
        raise ValueError(f"Could not read audio file {p}: {exc}") from exc

    sr = int(info.samplerate)
    start = 0 if start_s is None else round(start_s * sr)
    stop = info.frames if end_s is None else min(info.frames, round(end_s * sr))
    check_bounds(max(0, stop - start), int(info.channels), sr)

    try:
        data, sr = sf.read(p, dtype="float64", always_2d=True, start=start, stop=stop)
    except Exception as exc:
        raise ValueError(f"Could not decode audio file {p}: {exc}") from exc
    if data.shape[0] == 0:
        raise ValueError(
            f"No audio samples in {p} (empty file, or start/end range outside the file; "
            f"file length is {info.frames / max(sr, 1):.2f} s)"
        )
    if not np.all(np.isfinite(data)):
        raise ValueError("Audio contains nonfinite samples")
    return np.ascontiguousarray(data), int(sr)


def bit_depth(path: str | os.PathLike[str]) -> int | None:
    """Bits per sample from the file's subtype (PCM_24 -> 24, FLOAT -> 32), if known."""
    try:
        subtype = str(sf.info(os.fspath(path)).subtype)
    except Exception:
        return None
    named = {"FLOAT": 32, "DOUBLE": 64, "PCM_S8": 8, "PCM_U8": 8}
    if subtype in named:
        return named[subtype]
    if subtype.startswith("PCM_") and subtype[4:].isdigit():
        return int(subtype[4:])
    return None
