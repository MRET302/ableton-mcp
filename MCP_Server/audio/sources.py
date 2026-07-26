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

from ..commands import CommandName


class SendFn(Protocol):
    """The server's socket call: command name + params -> parsed result dict.

    A Protocol rather than a concrete import so this module stays independent of
    ``server`` (which imports it); ``commands`` is a leaf, so naming the command
    type here costs nothing.
    """

    def __call__(
        self, command_type: CommandName, params: dict[str, Any] | None = None
    ) -> dict[str, Any]: ...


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
       to "Resampling", disable monitoring (avoids a feedback loop), arm the
       track, and start a **phase-locked** recording: ``record_length_beats`` is
       passed to Live, which quantizes the start to the bar grid and records that
       *exact* length via ``trigger_session_record`` before auto-stopping. The
       recorded region is defined by Live's timeline, not wall-clock, so repeated
       captures of the same loop are directly comparable.
    2. Poll ``session_record_status`` until the recording has started and then
       finished (rather than sleeping a precise wall-clock time).
    3. ``stop_resample`` — finalize and restore the snapshotted state (routing,
       monitoring, arm, quantization, other tracks' arm, selection). Returns the
       file path.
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
        # The exact recording length in seconds (duration_beats at the live
        # tempo), so callers can trim analysis to exactly the requested window.
        # None until first capture.
        self.last_duration_s: float | None = None

    def _wait_for_completion(
        self,
        *,
        track_index: int,
        clip_index: int,
        record_seconds: float,
        quantum_seconds: float,
        poll_s: float,
    ) -> None:
        """Poll until a phase-locked recording has started and then finished.

        session_record_status goes 0 -> (2 transition) -> 1 on -> 0 off. We wait
        to observe it leave 0 (recording began, after a quantized-start delay of
        up to one quantum) and then return to 0 (Live auto-stopped after the
        exact record_length). The deadline is only a safety cap so a missed
        transition can't hang the call.
        """
        started_recording = False
        # Upper bound: quantized-start wait (<= one quantum) + record + slack.
        deadline = time.time() + quantum_seconds + record_seconds + 3.0
        while time.time() < deadline:
            info = self._send(
                CommandName.GET_CLIP_FILE_PATH,
                {"track_index": track_index, "clip_index": clip_index},
            )
            srs = info.get("session_record_status", 0)
            if srs and srs != 0:
                started_recording = True
            elif started_recording:
                # Was recording, now back to off -> finished.
                return
            if started_recording and not info.get("is_recording", False) and info.get("file_path"):
                return
            time.sleep(poll_s)

    def capture(
        self,
        *,
        duration_beats: float = 8.0,
        track_index: int,
        clip_index: int,
        start_playback: bool = True,
        quantize_start: bool = True,
        start_quantum_bars: int | None = None,
        settle_s: float = 0.4,
        poll_s: float = 0.2,
        path_timeout_s: float = 5.0,
        file_ready_timeout_s: float = 10.0,
    ) -> Path:
        started = self._send(
            CommandName.RECORD_RESAMPLE,
            {
                "track_index": track_index,
                "clip_index": clip_index,
                "start_playback": start_playback,
                "record_length_beats": duration_beats,
                "quantize_start": quantize_start,
                "start_quantum_bars": start_quantum_bars,
            },
        )
        # Prefer the live tempo the Remote Script reports; fall back to 120.
        tempo = float(started.get("tempo") or 120.0)
        record_seconds = duration_beats / tempo * 60.0
        self.last_duration_s = record_seconds

        if started.get("phase_locked"):
            # The start waits up to one quantum for the grid boundary; size the
            # completion deadline off the quantum the Remote Script actually used
            # (fall back to one 4/4 bar) so a large quantum can't time out early.
            # It's only a safety cap — the poll returns when Live finishes.
            quantum_beats = float(started.get("start_quantum_beats") or 4.0)
            quantum_seconds = quantum_beats / tempo * 60.0
            self._wait_for_completion(
                track_index=track_index,
                clip_index=clip_index,
                record_seconds=record_seconds,
                quantum_seconds=quantum_seconds,
                poll_s=poll_s,
            )
        else:
            # Free-run fallback: wall-clock wait, then stop.
            time.sleep(record_seconds + settle_s)

        stopped = self._send(
            CommandName.STOP_RESAMPLE, {"track_index": track_index, "clip_index": clip_index}
        )
        self.last_stop = stopped

        file_path = stopped.get("file_path") or ""
        # If the path wasn't ready at stop time, poll the clip for it.
        if not file_path:
            deadline = time.time() + path_timeout_s
            while time.time() < deadline:
                info = self._send(
                    CommandName.GET_CLIP_FILE_PATH,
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
