"""Audio capture sources — the "where does the audio come from" seam.

An :class:`AudioSource` records a stretch of audio and returns a path to a WAV
on disk. Everything downstream (:mod:`.analysis`) only ever sees that path, so
sources are interchangeable.

Route A — :class:`ResamplingSource` — is the working implementation: it drives
Live over the socket to record its own master output ("Resampling") into a
session clip, then reads back the recorded file's path. No audio bytes ever
cross the socket; only a filesystem path does, and the server reads the WAV
directly off disk (both processes are on the same machine).

Route C — :class:`LoopbackSource` — is stubbed for a future OS virtual-audio
device (BlackHole / VB-Cable) for continuous realtime capture.
"""

from __future__ import annotations

import time
from pathlib import Path
from typing import Any, Protocol

# The server's socket call: command name + params -> parsed JSON result dict.
SendFn = Any  # Callable[[str, dict | None], dict]; kept loose to avoid import cycle.


def _wait_for_readable_wav(path: Path, timeout_s: float, poll_s: float = 0.25) -> bool:
    """Block until ``path`` is a fully-written WAV, or ``timeout_s`` elapses.

    Live reports a recorded clip's ``file_path`` before it finishes flushing the
    bytes, so a freshly-recorded file can be 0 bytes (or mid-write) at the moment
    the path appears. We consider the file ready once its size is non-trivial,
    unchanged across two polls, and it starts with a RIFF header.
    """
    deadline = time.time() + timeout_s
    last_size = -1
    while time.time() < deadline:
        try:
            size = path.stat().st_size
        except OSError:
            size = -1
        # 44 bytes is the minimum canonical WAV header; require more + stable.
        if size > 44 and size == last_size:
            try:
                with open(path, "rb") as f:
                    if f.read(4) == b"RIFF":
                        return True
            except OSError:
                pass
        last_size = size
        time.sleep(poll_s)
    return False


class AudioSource(Protocol):
    """Something that can capture audio and hand back a WAV path on disk."""

    def capture(self, *, duration_beats: float, **kwargs: Any) -> Path:
        """Record ``duration_beats`` of audio and return the WAV path."""
        ...


class ResamplingSource:
    """Capture Live's output by recording a Resampling-routed audio track.

    The flow, driven entirely over the existing command socket:

    1. ``record_resample`` — snapshot the track/transport state, route the input
       to "Resampling", disable monitoring (avoids a feedback loop) and trigger
       quantization (avoids bar-snapping the length), arm it, optionally start
       the transport, and fire the (empty) clip slot to begin recording.
    2. Wait ``duration_beats`` of wall-clock time (recording is realtime).
    3. ``stop_resample`` — finalize the recording AND restore the snapshotted
       state (routing, monitoring, arm, quantization). Returns the file path.
    4. Wait until the WAV is actually *readable* — Live populates the clip's
       ``file_path`` promptly but flushes the bytes a beat later, so the path
       existing is not enough; we poll until the file has a stable size and a
       RIFF header before handing it to the analyzer.

    The caller is responsible for choosing an *empty* clip slot and for making
    sure something is actually producing sound on the master bus.
    """

    def __init__(self, send: SendFn):
        self._send = send
        # Populated by the most recent capture(): the raw stop_resample result,
        # so callers can inspect whether track state (notably input routing) was
        # actually restored. None until the first capture.
        self.last_stop: dict[str, Any] | None = None
        # The intended recording length in seconds (duration_beats at the live
        # tempo), so callers can trim analysis to exactly the requested window
        # and ignore the realtime-recording overshoot. None until first capture.
        self.last_duration_s: float | None = None

    def capture(
        self,
        *,
        duration_beats: float = 8.0,
        track_index: int,
        clip_index: int,
        start_playback: bool = True,
        settle_s: float = 0.4,
        path_timeout_s: float = 5.0,
        file_ready_timeout_s: float = 10.0,
    ) -> Path:
        started = self._send(
            "record_resample",
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "start_playback": start_playback,
            },
        )
        # Prefer the live tempo the Remote Script reports; fall back to 120.
        tempo = float(started.get("tempo") or 120.0)
        record_seconds = duration_beats / tempo * 60.0
        self.last_duration_s = record_seconds

        time.sleep(record_seconds + settle_s)
        stopped = self._send(
            "stop_resample", {"track_index": track_index, "clip_index": clip_index}
        )
        self.last_stop = stopped

        file_path = stopped.get("file_path") or ""
        # If the path wasn't ready at stop time, poll the clip for it.
        if not file_path:
            deadline = time.time() + path_timeout_s
            while time.time() < deadline:
                info = self._send(
                    "get_clip_file_path",
                    {"track_index": track_index, "clip_index": clip_index},
                )
                file_path = info.get("file_path") or ""
                if file_path:
                    break
                time.sleep(0.2)

        if not file_path:
            raise RuntimeError(
                "Resampling recording produced no file path — is the slot empty and "
                "is audio playing on the master bus?"
            )

        path = Path(file_path)
        if not _wait_for_readable_wav(path, file_ready_timeout_s):
            raise RuntimeError(
                f"Recorded file never became a readable WAV within {file_ready_timeout_s}s: {path}"
            )
        return path


class LoopbackSource:
    """Route C placeholder: capture from an OS virtual audio device.

    Intended to record from a loopback device (BlackHole on macOS, VB-Cable on
    Windows) for continuous, install-once realtime capture that doesn't need to
    run the transport in realtime. Not implemented yet; wired into the same
    :class:`AudioSource` protocol so it drops in without touching the tool layer.
    """

    def capture(self, *, duration_beats: float = 8.0, **kwargs: Any) -> Path:
        raise NotImplementedError(
            "LoopbackSource (virtual-audio-device capture) is not implemented yet. "
            "Use ResamplingSource, or install a loopback device and implement this "
            "with sounddevice/soundfile."
        )
