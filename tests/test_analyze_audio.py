"""Tests for the server-side WAV analysis helper (no Ableton needed)."""

import struct
import wave

from MCP_Server.server import _analyze_wav


def _write_wav(path, framerate, frames_int16, channels=1):
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(framerate)
        wf.writeframes(b"".join(struct.pack("<h", v) for v in frames_int16))


def test_analyze_silence_then_tone(tmp_path):
    path = tmp_path / "clip.wav"
    fr = 8000
    # 0.25 s of silence, then 0.25 s at ~0.9 full scale.
    frames = [0] * (fr // 4) + [29000] * (fr // 4)
    _write_wav(path, fr, frames)

    result = _analyze_wav(str(path))

    assert result["channels"] == 1
    assert result["sample_rate"] == fr
    assert result["bit_depth"] == 16
    assert abs(result["duration_s"] - 0.5) < 0.01
    assert result["peak"] > 0.85
    assert result["silent"] is False
    # Roughly a quarter second of leading silence.
    assert result["leading_silence_s"] > 0.2


def test_analyze_full_silence(tmp_path):
    path = tmp_path / "silent.wav"
    fr = 8000
    _write_wav(path, fr, [0] * fr)

    result = _analyze_wav(str(path))

    assert result["silent"] is True
    assert result["peak"] == 0.0
    assert result["peak_dbfs"] <= -120.0
