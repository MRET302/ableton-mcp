"""Tests for the audio capture/analysis package (no Ableton, no heavy deps).

The ResamplingSource is exercised with a fake ``send`` that mimics the Remote
Script's command socket, so the whole capture orchestration — routing, wait,
stop, file-path polling — is verified off-Ableton.
"""

import struct
import wave

import pytest

from MCP_Server import audio


def _write_wav(path, framerate=8000, frames_int16=None, channels=1):
    frames_int16 = frames_int16 if frames_int16 is not None else [0] * framerate
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(channels)
        wf.setsampwidth(2)
        wf.setframerate(framerate)
        wf.writeframes(b"".join(struct.pack("<h", v) for v in frames_int16))


def test_analyze_merges_basic_and_rich(tmp_path):
    path = tmp_path / "tone.wav"
    _write_wav(path, 8000, [12000, -12000] * 4000)

    result = audio.analyze(str(path), rich=False)
    # Basic tier is always present.
    assert result["sample_rate"] == 8000
    assert result["peak"] > 0.3
    # rich=False must not add rich-only keys.
    assert "spectral_centroid_hz" not in result


class _FakeSend:
    """Records commands and replays canned responses for ResamplingSource."""

    def __init__(self, file_path_after=1):
        self.calls = []
        self._path_calls = 0
        self._file_path_after = file_path_after

    def __call__(self, command, params=None):
        self.calls.append((command, params or {}))
        if command == "record_resample":
            return {"recording": True, "tempo": 240.0}  # fast tempo -> short sleep
        if command == "get_clip_file_path":
            self._path_calls += 1
            # Simulate Live flushing the file only after a poll or two.
            ready = self._path_calls >= self._file_path_after
            return {"file_path": "/tmp/recorded.wav" if ready else ""}
        return {}


def test_resampling_source_orchestration(monkeypatch):
    # Don't actually sleep through the "recording".
    monkeypatch.setattr("MCP_Server.audio.sources.time.sleep", lambda *_: None)
    send = _FakeSend(file_path_after=2)
    src = audio.ResamplingSource(send)

    path = src.capture(duration_beats=4.0, track_index=1, clip_index=0)

    assert str(path) == "/tmp/recorded.wav"
    commands = [c for c, _ in send.calls]
    # Full loop: start recording -> stop clip -> read back path (polled twice).
    assert commands[0] == "record_resample"
    assert "stop_clip" in commands
    assert commands.count("get_clip_file_path") == 2


def test_resampling_source_raises_without_file(monkeypatch):
    monkeypatch.setattr("MCP_Server.audio.sources.time.sleep", lambda *_: None)
    # file_path never becomes available -> should raise after the poll timeout.
    send = _FakeSend(file_path_after=10_000)
    src = audio.ResamplingSource(send)

    with pytest.raises(RuntimeError, match="no file path"):
        src.capture(
            duration_beats=1.0,
            track_index=0,
            clip_index=0,
            path_timeout_s=0.0,
        )


def test_loopback_source_not_implemented():
    with pytest.raises(NotImplementedError):
        audio.LoopbackSource().capture(duration_beats=4.0)
