"""Typed schemas for the AbletonMCP socket protocol.

The MCP server (this package) and the Ableton Remote Script talk over a TCP
socket using newline-free JSON. This module is the single source of truth for
the *shape* of those messages and of the ``result`` payloads the Remote Script
returns.

The Remote Script itself cannot import this module (it is a separate package
dropped into Ableton's interpreter), so these types document and validate the
server-side half of the contract. Keep them in sync with the ``_*`` command
implementations in ``AbletonMCP_Remote_Script/__init__.py``.
"""

from __future__ import annotations

from typing import Any, Literal, TypedDict

from .commands import CommandName

# ── Wire protocol ─────────────────────────────────────────────────────────────

Status = Literal["success", "error"]


class Command(TypedDict):
    """A request sent from the MCP server to the Remote Script.

    ``type`` is a :class:`~MCP_Server.commands.CommandName`; because that is a
    ``str`` enum it serializes to its plain name over the wire, so the Remote
    Script sees exactly the string it always did.
    """

    type: CommandName
    params: dict[str, Any]


class Response(TypedDict, total=False):
    """A reply from the Remote Script.

    ``status`` is always present. ``result`` is present on success and
    ``message`` on error.
    """

    status: Status
    result: dict[str, Any]
    message: str


# ── MIDI notes ────────────────────────────────────────────────────────────────


class NoteDict(TypedDict, total=False):
    """A single MIDI note as accepted by ``add_notes_to_clip``.

    Only ``pitch`` is conceptually required; the Remote Script fills defaults
    for the rest (start_time=0.0, duration=0.25, velocity=100, mute=False).
    """

    pitch: int
    start_time: float
    duration: float
    velocity: int
    mute: bool


class ExtendedNoteDict(TypedDict, total=False):
    """A MIDI note with the extra per-note fields ``add_notes_extended`` supports.

    Adds probability, velocity_deviation, and release_velocity on top of the
    basic note fields — enables humanized / probabilistic sequencing.
    """

    pitch: int
    start_time: float
    duration: float
    velocity: float
    mute: bool
    probability: float
    velocity_deviation: float
    release_velocity: float


class NoteChange(TypedDict, total=False):
    """A change to one existing note, found by ``note_id`` (from get_clip_notes).

    Only the fields given change; the note keeps its id, so its other
    settings (probability, velocity deviation, release velocity) survive.
    """

    note_id: int
    pitch: int
    start_time: float
    duration: float
    velocity: float
    mute: bool
    probability: float
    velocity_deviation: float
    release_velocity: float


class EnvelopeTarget(TypedDict, total=False):
    """What an envelope moves: ``mixer`` ("volume", "pan" or "send:N"), or a
    device's parameter by index or name (``device_path`` reaches into racks)."""

    mixer: str
    device_index: int
    device_path: list[int]
    parameter_index: int
    parameter_name: str


class EnvelopePoint(TypedDict, total=False):
    """One breakpoint of automation. ``curve`` ([x1, y1, x2, y2], 0 to 1) bends
    the segment that starts here: a cubic Bezier, x the share of its time and y
    the share of the way to the next value. Without it the segment is straight."""

    time: float
    value: float
    curve: list[float]


class AutomationLane(EnvelopeTarget, total=False):
    """One parameter's automation over a span."""

    points: list[EnvelopePoint]
    shape: Literal["ramp", "step"]


# ── Result payloads (the ``result`` field of a success Response) ──────────────


class MasterTrackInfo(TypedDict):
    name: str
    volume: float
    panning: float


class SessionInfo(TypedDict):
    tempo: float
    signature_numerator: int
    signature_denominator: int
    track_count: int
    return_track_count: int
    master_track: MasterTrackInfo
    is_playing: bool
    current_song_time: float
    song_length: float
    loop: bool
    loop_start: float
    loop_length: float


class ClipInfo(TypedDict):
    name: str
    length: float
    is_playing: bool
    is_recording: bool


class ClipSlotInfo(TypedDict):
    index: int
    has_clip: bool
    clip: ClipInfo | None


class DeviceInfo(TypedDict):
    index: int
    name: str
    class_name: str
    type: str


class TrackInfo(TypedDict):
    index: int
    name: str
    is_audio_track: bool
    is_midi_track: bool
    mute: bool
    solo: bool
    arm: bool
    volume: float
    panning: float
    clip_slots: list[ClipSlotInfo]
    devices: list[DeviceInfo]


class ArrangementClip(TypedDict):
    name: str
    start_time: float
    end_time: float
    length: float
    color: int
    is_midi_clip: bool
    is_audio_clip: bool
    is_playing: bool


class ArrangementClips(TypedDict):
    track_index: int
    track_name: str
    clip_count: int
    clips: list[ArrangementClip]


class BrowserItem(TypedDict):
    name: str
    is_folder: bool
    is_device: bool
    is_loadable: bool
    uri: str | None


class DeviceParameterInfo(TypedDict):
    """One automatable device parameter ("knob")."""

    index: int
    name: str
    value: float
    min: float
    max: float
    is_quantized: bool
    display_value: str


class SceneInfo(TypedDict):
    index: int
    name: str
    tempo: float
    tempo_enabled: bool
    is_empty: bool


# ── Batch ─────────────────────────────────────────────────────────────────────


class BatchOp(TypedDict):
    """One command inside a ``batch``: the same ``type`` and ``params`` it
    would have sent on its own."""

    type: CommandName
    params: dict[str, Any]


class BatchFailure(TypedDict):
    index: int
    type: str
    error: str


class BatchResult(TypedDict, total=False):
    """A ``batch`` reply's result (see docs/batch.md).

    Atomic batches only succeed with ``ok`` true; ``errors`` is present for
    ``atomic: false`` batches, which run every op and keep what succeeded.
    """

    ok: bool
    count: int
    results: list[Any]
    errors: list[BatchFailure]
