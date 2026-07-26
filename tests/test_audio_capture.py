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
    assert result["clipped"] is False
    # rich=False must not add rich-only keys.
    assert "spectral_centroid_hz" not in result


def test_analyze_flags_clipping(tmp_path):
    path = tmp_path / "hot.wav"
    # Full-scale samples (int16 max) -> peak == 1.0 -> clipped.
    _write_wav(path, 8000, [32767, -32768] * 4000)

    result = audio.analyze_basic(str(path))

    assert result["clipped"] is True
    assert result["peak_dbfs"] >= -0.1


def test_analyze_basic_reports_crest_factor(tmp_path):
    path = tmp_path / "tone.wav"
    _write_wav(path, 8000, [12000, -12000] * 4000)  # square-ish -> low crest

    result = audio.analyze_basic(str(path))

    assert "crest_factor_db" in result
    # A full-amplitude alternating signal has peak ~= rms, so crest ~ 0 dB.
    assert result["crest_factor_db"] == pytest.approx(result["peak_dbfs"] - result["rms_dbfs"])


def test_analyze_basic_trims_to_max_seconds(tmp_path):
    path = tmp_path / "twosec.wav"
    _write_wav(path, 8000, [1000] * 16000)  # 2.0 s at 8 kHz

    full = audio.analyze_basic(str(path))
    trimmed = audio.analyze_basic(str(path), max_seconds=1.0)

    assert full["duration_s"] == pytest.approx(2.0)
    assert trimmed["duration_s"] == pytest.approx(1.0)


class _FakeSend:
    """Records commands and replays canned responses for ResamplingSource.

    Simulates a phase-locked capture: get_clip_file_path reports the recording
    as in-progress on the first poll (session_record_status 1) and finished on
    the next (status 0, file_path populated), so _wait_for_completion returns
    promptly in tests.
    """

    def __init__(self, file_path=""):
        self.calls = []
        self._file_path = file_path
        self._poll_count = 0

    def __call__(self, command, params=None):
        self.calls.append((command, params or {}))
        if command == "record_resample":
            # fast tempo -> short computed windows
            return {"recording": True, "phase_locked": True, "tempo": 240.0}
        if command == "stop_resample":
            return {"stopped": True, "file_path": self._file_path, "routing_restored": True}
        if command == "get_clip_file_path":
            self._poll_count += 1
            if self._poll_count == 1:
                return {"session_record_status": 1, "is_recording": True, "file_path": ""}
            return {
                "session_record_status": 0,
                "is_recording": False,
                "file_path": self._file_path,
            }
        return {}


def test_resampling_source_orchestration(monkeypatch, tmp_path):
    # Don't actually sleep through the "recording".
    monkeypatch.setattr("MCP_Server.audio.sources.time.sleep", lambda *_: None)
    wav = tmp_path / "recorded.wav"
    _write_wav(wav, 8000, [1000] * 8000)  # a real, readable RIFF file
    send = _FakeSend(file_path=str(wav))
    src = audio.ResamplingSource(send)

    path = src.capture(duration_beats=4.0, track_index=1, clip_index=0)

    assert path == wav
    commands = [c for c, _ in send.calls]
    # Full loop: start recording, poll for completion, then stop_resample.
    assert commands[0] == "record_resample"
    assert "stop_resample" in commands
    # Phase-locked capture polls session_record_status via get_clip_file_path.
    assert "get_clip_file_path" in commands
    # record_resample carries the exact length so Live times the recording.
    assert send.calls[0][1]["record_length_beats"] == 4.0


def test_phase_locked_capture_waits_for_completion(monkeypatch, tmp_path):
    """Phase-locked capture polls until session_record_status returns to 0
    (recording started, then Live auto-stopped) before finalizing."""
    monkeypatch.setattr("MCP_Server.audio.sources.time.sleep", lambda *_: None)
    wav = tmp_path / "recorded.wav"
    _write_wav(wav, 8000, [1000] * 8000)
    send = _FakeSend(file_path=str(wav))
    src = audio.ResamplingSource(send)

    src.capture(duration_beats=8.0, track_index=1, clip_index=0, quantize_start=True)

    # quantize_start is forwarded to the Remote Script.
    assert send.calls[0][1]["quantize_start"] is True
    # It polled at least twice: saw "recording" (status 1) then "done" (status 0).
    polls = [c for c, _ in send.calls if c == "get_clip_file_path"]
    assert len(polls) >= 2


def test_start_quantum_bars_is_forwarded(monkeypatch, tmp_path):
    """The loop-length start quantum reaches the Remote Script so short A/B
    captures can be made deterministic on multi-bar loops."""
    monkeypatch.setattr("MCP_Server.audio.sources.time.sleep", lambda *_: None)
    wav = tmp_path / "recorded.wav"
    _write_wav(wav, 8000, [1000] * 8000)
    send = _FakeSend(file_path=str(wav))
    src = audio.ResamplingSource(send)

    src.capture(duration_beats=8.0, track_index=1, clip_index=0, start_quantum_bars=2)

    assert send.calls[0][1]["start_quantum_bars"] == 2


def test_resampling_source_exposes_stop_result(monkeypatch, tmp_path):
    """capture() stashes the stop_resample result so callers can see if state
    (notably input routing) was restored."""
    monkeypatch.setattr("MCP_Server.audio.sources.time.sleep", lambda *_: None)
    wav = tmp_path / "recorded.wav"
    _write_wav(wav, 8000, [1000] * 8000)
    send = _FakeSend(file_path=str(wav))
    src = audio.ResamplingSource(send)
    assert src.last_stop is None

    src.capture(duration_beats=4.0, track_index=1, clip_index=0)

    assert src.last_stop is not None
    assert src.last_stop["routing_restored"] is True
    # Intended window is exposed so the server can trim analysis to it.
    # 4 beats at the fake 240 BPM tempo = 1.0 s.
    assert src.last_duration_s == pytest.approx(1.0)


def test_resampling_source_raises_without_file(monkeypatch):
    monkeypatch.setattr("MCP_Server.audio.sources.time.sleep", lambda *_: None)
    # file_path never becomes available -> should raise after the poll timeout.
    send = _FakeSend(file_path="")
    src = audio.ResamplingSource(send)

    with pytest.raises(RuntimeError, match="no file path"):
        src.capture(
            duration_beats=1.0,
            track_index=0,
            clip_index=0,
            path_timeout_s=0.0,
        )


def test_resampling_source_raises_if_file_never_readable(monkeypatch, tmp_path):
    monkeypatch.setattr("MCP_Server.audio.sources.time.sleep", lambda *_: None)
    # Path is reported but the file never appears on disk -> readability fails.
    send = _FakeSend(file_path=str(tmp_path / "never_written.wav"))
    src = audio.ResamplingSource(send)

    with pytest.raises(RuntimeError, match="readable WAV"):
        src.capture(
            duration_beats=1.0,
            track_index=0,
            clip_index=0,
            file_ready_timeout_s=0.0,
        )


def test_loopback_source_not_implemented():
    with pytest.raises(NotImplementedError):
        audio.LoopbackSource().capture(duration_beats=4.0)
