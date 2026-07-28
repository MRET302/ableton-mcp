"""Closing the loop: capture Live's output and measure it."""

import json
import os

from mcp.server.fastmcp import Context, Image

from .. import audio
from ..app import mcp
from ..commands import CommandName
from ..connection import logger, send


@mcp.tool()
def analyze_audio(
    ctx: Context,
    path: str,
    rich: bool = True,
    offset_seconds: float = 0.0,
    max_seconds: float | None = None,
) -> str:
    """
    Measure a WAV file on disk. Runs in the MCP server (no Ableton needed);
    useful for checking a sample before loading it or a bounce after recording.

    Always returns the basic tier: peak/RMS (linear + dBFS), DC offset, duration,
    and leading/trailing silence. When rich=True and the optional 'audio' extra
    is installed (numpy/librosa), also returns spectral balance (centroid,
    rolloff, bandwidth, flatness), low/mid/high band energy, an estimated tempo,
    and onset density.

    Parameters:
    - path: Absolute path to a WAV file (8/16/24/32-bit PCM)
    - rich: Include spectral/rhythmic features when the audio extra is available
    - offset_seconds: Start measuring this far into the file. Use with
      max_seconds to measure one section (e.g. offset 56.6, max 7.2 for a
      breakdown) instead of the whole track.
    - max_seconds: Measure only this many seconds from the offset
    """
    try:
        if not os.path.isabs(path):
            return f"Error: path must be absolute (got: {path})"
        if not os.path.exists(path):
            return f"Error: file not found: {path}"
        return json.dumps(
            audio.analyze(path, rich=rich, max_seconds=max_seconds, offset_seconds=offset_seconds),
            indent=2,
        )
    except Exception as e:
        logger.error(f"Error analyzing audio: {e!s}")
        return f"Error analyzing audio: {e!s}"


@mcp.tool()
def compare_audio(
    ctx: Context,
    path_a: str,
    path_b: str,
    rich: bool = True,
    label_a: str = "A",
    label_b: str = "B",
    offset_a: float = 0.0,
    offset_b: float = 0.0,
    max_seconds: float | None = None,
) -> str:
    """
    A/B two WAV files and report what actually changed. Runs in the MCP server.

    This is the "correct" step of the production loop: measure, change something,
    measure again, and see the difference. All deltas are B minus A.

    Two standard uses:
    - Before/after: capture, make a mix move, capture again, compare. A = before.
    - Reference matching: A = a reference track you like, B = your own mix.

    Returns per-band level deltas, overall level/LUFS/crest deltas, stereo width,
    tempo/key differences, warning flags (new clipping, silence, mono collapse,
    phase problems), and a ranked plain-language `summary` of what to act on.

    Band deltas are reported BOTH raw (`delta_db`) and gain-matched
    (`relative_delta_db`). Use the gain-matched number to judge tonal balance:
    if B is simply 3 dB louder, every raw band delta reads +3 dB and tells you
    nothing about tone. `level.gain_match_db` is how much to move B to match A.

    Parameters:
    - path_a: Absolute path to the first/reference WAV
    - path_b: Absolute path to the second/current WAV
    - rich: Include spectral/stereo/tonal comparison (needs the 'audio' extra)
    - label_a: Name for A in the summary text (e.g. "before", "reference")
    - label_b: Name for B in the summary text (e.g. "after", "my mix")
    - offset_a / offset_b: Start each file this far in, so you can line up the
      same musical section in two files that don't start at the same place
    - max_seconds: Compare only this long from each offset
    """
    try:
        for name, path in (("path_a", path_a), ("path_b", path_b)):
            if not os.path.isabs(path):
                return f"Error: {name} must be absolute (got: {path})"
            if not os.path.exists(path):
                return f"Error: file not found: {path}"
        result = audio.compare(path_a, path_b, rich=rich, label_a=label_a, label_b=label_b)
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error comparing audio: {e!s}")
        return f"Error comparing audio: {e!s}"


@mcp.tool()
def capture_and_analyze(
    ctx: Context,
    track_index: int,
    clip_index: int,
    duration_beats: float = 8.0,
    start_playback: bool = True,
    rich: bool = True,
    quantize_start: bool = True,
    start_quantum_bars: int = 1,
) -> str:
    """
    Close the loop: record Live's own output and analyze what it sounds like.

    Records the master bus via Resampling into an EMPTY session clip slot on the
    given audio track for exactly duration_beats, then reads the recorded WAV off
    disk and analyzes it — so the agent can "listen" to the current set and
    react. Make sure something is playing on the master and the slot is empty.

    The capture is phase-locked: Live quantizes the start and records the exact
    length itself, so repeated captures of the same loop are directly comparable
    — reliable for A/B-ing mix moves.

    IMPORTANT for A/B accuracy: the start quantum must be a multiple of your
    LOOP length, or a short capture can begin on different bars of the loop and
    give inconsistent (bimodal) results. Two safe options:
    - Capture several loop passes: duration_beats >= 32 (averages the phase out).
    - Or set start_quantum_bars to your loop length (e.g. 2 for a 2-bar loop).

    Requirements: an audio track that supports the "Resampling" input routing,
    and (for rich analysis) the 'audio' extra installed.

    Parameters:
    - track_index: Index of the audio track to record into
    - clip_index: Index of an EMPTY clip slot on that track to record into
    - duration_beats: Exact number of beats to record (Live-timed, not wall-clock)
    - start_playback: Start the transport before recording if not already playing
    - rich: Include spectral/rhythmic features when the audio extra is available
    - quantize_start: Align the recording start to the grid (recommended); set
      False to start as soon as possible
    - start_quantum_bars: Grid quantum for the start, in bars (snapped to the
      nearest of 1, 2, 4, 8). Set to your loop length for accurate short A/Bs.
    """
    try:
        source = audio.ResamplingSource(send)
        path = source.capture(
            duration_beats=duration_beats,
            track_index=track_index,
            clip_index=clip_index,
            start_playback=start_playback,
            quantize_start=quantize_start,
            start_quantum_bars=start_quantum_bars,
        )
        # Trim analysis to exactly the requested window — a realtime capture runs
        # slightly long, and that variable tail otherwise adds noise between
        # otherwise-identical captures (a 6 dB fader move can hide under it).
        result = audio.analyze(str(path), rich=rich, max_seconds=source.last_duration_s)
        # Surface track-state restoration so a silent routing failure (e.g. an
        # "Ext. In" input that Live won't let us re-select) is visible to the
        # agent, which can then warn the user to fix the routing by hand.
        stop = source.last_stop or {}
        if stop.get("routing_restored") is False:
            intended = stop.get("input_routing_intended") or "its original value"
            result["warning"] = (
                f"Track {track_index} input routing was left on 'Resampling'; could "
                f"not restore it to '{intended}' (Live does not offer it as a "
                "selectable input). Restore it manually in Live if needed."
            )
            result["routing_restored"] = False
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error in capture_and_analyze: {e!s}")
        return f"Error in capture_and_analyze: {e!s}"


@mcp.tool()
def capture_track_and_analyze(
    ctx: Context,
    track_index: int,
    capture_track_index: int,
    clip_index: int,
    duration_beats: float = 8.0,
    rich: bool = True,
    start_quantum_bars: int = 1,
) -> str:
    """
    Capture and measure ONE track in isolation, by soloing it around the capture.

    Resampling always records the master, so every measurement was a whole-mix
    measurement — and diagnosing which element made a mix too dark or too
    narrow meant muting things by hand and re-capturing repeatedly. This solos
    the target, captures, and restores the previous solo state.

    Use it to answer "is it the bass or the organ?" in one call instead of a
    bisect.

    Parameters:
    - track_index: The track to measure
    - capture_track_index: An audio track that supports 'Resampling' input
    - clip_index: An EMPTY clip slot on the capture track
    - duration_beats: Exact beats to record
    - rich: Include spectral/rhythmic features
    - start_quantum_bars: Set to your loop length for comparable short captures
    """
    previously_soloed: list[int] = []
    try:
        # Snapshot what is soloed so the session is left as we found it.
        info = send(CommandName.GET_SESSION_INFO)
        for index in range(int(info.get("track_count", 0))):
            track = send(CommandName.GET_TRACK_INFO, {"track_index": index})
            if track.get("solo"):
                previously_soloed.append(index)

        for index in previously_soloed:
            send(CommandName.SET_TRACK_SOLO, {"track_index": index, "solo": False})
        send(CommandName.SET_TRACK_SOLO, {"track_index": track_index, "solo": True})

        result = capture_and_analyze(
            ctx,
            track_index=capture_track_index,
            clip_index=clip_index,
            duration_beats=duration_beats,
            rich=rich,
            start_quantum_bars=start_quantum_bars,
        )
        return result
    except Exception as e:
        logger.error(f"Error capturing track {track_index}: {e!s}")
        return f"Error capturing track {track_index}: {e!s}"
    finally:
        # Restore solo state even if the capture blew up, so a failed
        # measurement can't leave the session soloed.
        try:
            send(CommandName.SET_TRACK_SOLO, {"track_index": track_index, "solo": False})
            for index in previously_soloed:
                send(CommandName.SET_TRACK_SOLO, {"track_index": index, "solo": True})
        except Exception as restore_error:
            logger.warning(f"Could not restore solo state: {restore_error}")


@mcp.tool()
def get_clip_file_path(ctx: Context, track_index: int, clip_index: int) -> str:
    """
    Get the on-disk sample path of an audio clip (e.g. a recorded/resampled clip).

    Returns the absolute WAV path plus is_audio_clip / is_recording / length.
    file_path is empty for MIDI clips, empty slots, or clips still recording.
    Useful for locating a recording to analyze, or inspecting any audio clip's
    source file.

    Parameters:
    - track_index: The index of the track containing the clip
    - clip_index: The index of the clip slot containing the clip
    """
    try:
        result = send(
            CommandName.GET_CLIP_FILE_PATH, {"track_index": track_index, "clip_index": clip_index}
        )
        return json.dumps(result, indent=2)
    except Exception as e:
        logger.error(f"Error getting clip file path: {e!s}")
        return f"Error getting clip file path: {e!s}"


@mcp.tool()
def get_spectrogram(ctx: Context, path: str, mel: bool = True) -> Image:
    """
    Render a spectrogram of a WAV file as an image the model can view.

    Since Claude can't hear audio but can see images, this turns a recording
    into a picture of its frequency content over time (energy piling up in the
    low end, a sparse high end, rhythmic transients, etc.). Pair with a
    capture_and_analyze recording to visually inspect a mix.

    Requires the 'audio' extra (numpy/librosa/matplotlib).

    Parameters:
    - path: Absolute path to a WAV file
    - mel: Use a mel-frequency scale (True) or a log-frequency STFT (False)
    """
    png = audio.spectrogram_png(path, mel=mel)
    return Image(data=png, format="png")
