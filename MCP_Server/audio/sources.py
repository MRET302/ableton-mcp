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


class AudioSource(Protocol):
    """Something that can capture audio and hand back a WAV path on disk."""

    def capture(self, *, duration_beats: float, **kwargs: Any) -> Path:
        """Record ``duration_beats`` of audio and return the WAV path."""
        ...


class ResamplingSource:
    """Capture Live's output by recording a Resampling-routed audio track.

    The flow, driven entirely over the existing command socket:

    1. ``record_resample`` — route the target track's input to "Resampling",
       disable monitoring (avoids a feedback loop), arm it, optionally start
       the transport, and fire the (empty) clip slot to begin recording.
    2. Wait ``duration_beats`` of wall-clock time (recording is realtime).
    3. ``stop_clip`` — finalize the recording so Live flushes the WAV.
    4. ``get_clip_file_path`` — read back the recorded file's absolute path,
       polling briefly until Live has written it.

    The caller is responsible for choosing an *empty* clip slot and for making
    sure something is actually producing sound on the master bus.
    """

    def __init__(self, send: SendFn):
        self._send = send

    def capture(
        self,
        *,
        duration_beats: float = 8.0,
        track_index: int,
        clip_index: int,
        start_playback: bool = True,
        settle_s: float = 0.4,
        path_timeout_s: float = 5.0,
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

        time.sleep(record_seconds + settle_s)
        self._send("stop_clip", {"track_index": track_index, "clip_index": clip_index})

        # Live writes/flushes the sample slightly after the clip stops; poll.
        deadline = time.time() + path_timeout_s
        file_path = ""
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
        return Path(file_path)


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
