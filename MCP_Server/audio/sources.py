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

import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any, Protocol

from ..commands import CommandName

# How long the pre-flight check listens for sound on the master before it
# calls the bus silent.
_SILENCE_POLLS = 8
_SILENCE_POLL_SECONDS = 0.25

# Same logger name as the server, without importing it (keeps this module a leaf).
logger = logging.getLogger("AbletonMCPServer")


class SendFn(Protocol):
    """The server's socket call: command name + params -> parsed result dict.

    A Protocol rather than a concrete import so this module stays independent of
    ``server`` (which imports it); ``commands`` is a leaf, so naming the command
    type here costs nothing.
    """

    def __call__(
        self, command_type: CommandName, params: dict[str, Any] | None = None
    ) -> dict[str, Any]: ...


# progress(done, total, message): how far a capture has got, for the client.
ProgressFn = Callable[[float, float | None, str], None]


def _no_progress(done: float, total: float | None, message: str) -> None:
    del done, total, message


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
        self.send = send
        # Populated by the most recent capture(): the raw stop_resample result,
        # so callers can inspect whether track state (notably input routing) was
        # actually restored. None until the first capture.
        self.last_stop: dict[str, Any] | None = None
        # The exact recording length in seconds (duration_beats at the live
        # tempo), so callers can trim analysis to exactly the requested window.
        # None until first capture.
        self.last_duration_s: float | None = None
        # The tempo of the most recent capture when the recording is known to
        # start on a bar line (phase-locked AND quantized start), else None.
        # Callers pass it to the analyzer as `bpm` with a beat offset of 0, which
        # turns on the groove and chords-per-bar measurements. A free-running or
        # unquantized capture starts at an arbitrary beat phase, and a tempo
        # the Remote Script did not report is only a 120 BPM guess, so neither
        # yields a grid.
        self.last_grid_bpm: float | None = None

    def _wait_for_completion(
        self,
        *,
        track_index: int,
        clip_index: int,
        record_seconds: float,
        quantum_seconds: float,
        poll_s: float,
        progress: ProgressFn = _no_progress,
    ) -> None:
        """Poll until a phase-locked recording has started and then finished.

        session_record_status goes 0 -> (2 transition) -> 1 on -> 0 off. We wait
        to observe it leave 0 (recording began, after a quantized-start delay of
        up to one quantum) and then return to 0 (Live auto-stopped after the
        exact record_length). The deadline is only a safety cap so a missed
        transition can't hang the call.
        """
        started_recording = False
        started_at = 0.0
        # Upper bound: quantized-start wait (<= one quantum) + record + slack.
        deadline = time.time() + quantum_seconds + record_seconds + 3.0
        progress(0.0, record_seconds, "Waiting for the bar line")
        while time.time() < deadline:
            info = self.send(
                CommandName.GET_CLIP_FILE_PATH,
                {"track_index": track_index, "clip_index": clip_index},
            )
            srs = info.get("session_record_status", 0)
            if srs and srs != 0:
                if not started_recording:
                    started_at = time.time()
                started_recording = True
                done = min(time.time() - started_at, record_seconds)
                progress(done, record_seconds, f"Recording {done:.0f} of {record_seconds:.0f} s")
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
        progress: ProgressFn = _no_progress,
    ) -> Path:
        self._check_preconditions(track_index, clip_index)
        started = self.send(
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
        beat_locked = bool(started.get("phase_locked")) and quantize_start
        self.last_grid_bpm = tempo if (beat_locked and started.get("tempo")) else None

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
                progress=progress,
            )
        else:
            # Free-run fallback: wall-clock wait, then stop.
            progress(0.0, record_seconds, f"Recording {record_seconds:.0f} s")
            time.sleep(record_seconds + settle_s)
        progress(record_seconds, record_seconds, "Recorded; reading the file")

        stopped = self.send(
            CommandName.STOP_RESAMPLE, {"track_index": track_index, "clip_index": clip_index}
        )
        self.last_stop = stopped

        file_path = stopped.get("file_path") or ""
        # If the path wasn't ready at stop time, poll the clip for it.
        if not file_path:
            deadline = time.time() + path_timeout_s
            while time.time() < deadline:
                info = self.send(
                    CommandName.GET_CLIP_FILE_PATH,
                    {"track_index": track_index, "clip_index": clip_index},
                )
                file_path = info.get("file_path") or ""
                if file_path:
                    break
                time.sleep(0.2)

        if not file_path:
            # Preconditions were checked before recording, so by elimination the
            # likely cause is silence on the master. Say that, rather than the
            # old catch-all that asked whether the slot was empty — it sent
            # people to check the one thing already known to be fine.
            raise RuntimeError(
                "Resampling recorded nothing. The clip slot was empty before recording, "
                "so the most likely cause is silence on the master bus: check that clips "
                "are actually playing (a fired clip whose playing_slot_index stays -2 has "
                "not launched) and that the master meter is above zero."
            )

        path = Path(file_path)
        if not _wait_for_readable_wav(path, file_ready_timeout_s):
            # Live wrote a partial file and left a clip in the slot. Leaving both
            # behind makes the *next* capture fail with a misleading "slot not
            # empty", so clean up before surfacing the real error.
            self._discard_partial(track_index, clip_index)
            raise RuntimeError(
                f"Recorded file never became a readable WAV within {file_ready_timeout_s}s: "
                f"{path}. The partial recording has been removed from slot {clip_index}; "
                "retry, or raise file_ready_timeout_s if the disk is slow."
            )
        return path

    def _check_preconditions(self, track_index: int, clip_index: int) -> None:
        """Fail early and specifically, instead of after a silent recording.

        Distinguishing "slot occupied" from "nothing is playing" up front is the
        whole point: both used to surface as one ambiguous message *after* the
        recording attempt, which cost a session real time when the slot was in
        fact empty and the master was silent.
        """
        try:
            info = self.send(CommandName.GET_TRACK_INFO, {"track_index": track_index})
        except Exception:
            return  # Don't block a capture on a failed pre-flight check.
        for slot in info.get("clip_slots", []):
            if slot.get("index") == clip_index and slot.get("has_clip"):
                clip: dict[str, Any] = slot.get("clip") or {}
                name = clip.get("name", "?")
                raise RuntimeError(
                    f"Clip slot {clip_index} on track {track_index} already holds "
                    f"'{name}'. Resampling records into an EMPTY slot — pick another, "
                    "or delete that clip first."
                )

        # A song can start quiet (a fade-in, a pickup): the meter right after
        # starting playback reads zero. Look a few times before calling it
        # silent.
        for attempt in range(_SILENCE_POLLS):
            try:
                meters = self.send(CommandName.GET_METERS)
            except Exception:
                return
            master: dict[str, Any] = meters.get("master") or {}
            level = master.get("output_level")
            if not isinstance(level, (int, float)) or level > 0.0:
                return
            if attempt + 1 < _SILENCE_POLLS:
                time.sleep(_SILENCE_POLL_SECONDS)
        raise RuntimeError(
            f"The master bus stayed silent for "
            f"{_SILENCE_POLLS * _SILENCE_POLL_SECONDS:.1f} s — a capture would "
            "record nothing. Start playback and confirm clips have actually "
            "launched (a fired clip whose playing_slot_index stays -2 never "
            "started; Arrangement playback can also stop Session clips)."
        )

    def _discard_partial(self, track_index: int, clip_index: int) -> None:
        """Best-effort removal of a half-written recording.

        Failure here is not worth masking the timeout it is cleaning up after,
        so it is logged rather than raised.
        """
        try:
            self.send(
                CommandName.DELETE_CLIP, {"track_index": track_index, "clip_index": clip_index}
            )
        except Exception as e:
            logger.warning(f"Could not remove partial recording from slot {clip_index}: {e}")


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
