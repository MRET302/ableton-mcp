"""Read the open Live Set into the types of :mod:`.model`.

This is the one place untyped JSON from the Remote Script becomes typed
data: every field goes through :class:`Json`, which checks its type and
names the path of anything unexpected, so a protocol change fails here,
loudly, rather than as a wrong diff.

What it reads back differs from a spec in three ways:

- devices carry *all* their parameters (a spec names only those it manages);
- an Arrangement clip is only its start, end and name: Live gives no way
  to tell which Session clip it was copied from, or read its envelopes, so
  :mod:`.plan` tells them apart by the fingerprint recorded in the set
  when it was applied (:data:`STATE_KEY`);
- a clip's warp mode arrives as Live's number and becomes a
  :class:`~MCP_Server.live_enums.WarpMode`.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol, cast

from ..commands import CommandName as C
from ..live_enums import WarpMode
from .model import Beats, Lane, Locator, Note, Point

STATE_KEY = "livespec"
"""The set's stored-data key for what was applied (saved with the .als)."""


class Sender(Protocol):
    def __call__(self, command: C, params: dict[str, Any] | None = None, /) -> dict[str, Any]: ...


class ReadError(RuntimeError):
    """Live's reply didn't have the expected shape."""


class Json:
    """A JSON object from Live with typed, path-aware accessors."""

    __slots__ = ("_data", "_path")

    def __init__(self, data: object, path: str) -> None:
        if not isinstance(data, dict):
            raise ReadError(f"{path}: expected an object, got {type(data).__name__}")
        checked = cast(dict[object, object], data)  # isinstance can't name the item types
        self._data: dict[str, object] = {str(k): v for k, v in checked.items()}
        self._path = path

    def _get(self, key: str) -> object:
        if key not in self._data:
            raise ReadError(f"{self._path}.{key}: missing")
        return self._data[key]

    def has(self, key: str) -> bool:
        return self._data.get(key) is not None

    def float(self, key: str) -> float:
        v = self._get(key)
        if isinstance(v, bool) or not isinstance(v, int | float):
            raise ReadError(f"{self._path}.{key}: expected a number, got {v!r}")
        return float(v)

    def int(self, key: str) -> int:
        v = self._get(key)
        if isinstance(v, bool) or not isinstance(v, int):
            raise ReadError(f"{self._path}.{key}: expected an integer, got {v!r}")
        return v

    def str(self, key: str) -> str:
        v = self._get(key)
        if not isinstance(v, str):
            raise ReadError(f"{self._path}.{key}: expected a string, got {v!r}")
        return v

    def bool(self, key: str) -> bool:
        v = self._get(key)
        if not isinstance(v, bool):
            raise ReadError(f"{self._path}.{key}: expected a boolean, got {v!r}")
        return v

    def obj(self, key: str) -> Json:
        return Json(self._get(key), f"{self._path}.{key}")

    def list(self, key: str) -> list[Json]:
        v = self._get(key)
        if not isinstance(v, list):
            raise ReadError(f"{self._path}.{key}: expected a list, got {v!r}")
        items = cast(list[object], v)
        return [Json(x, f"{self._path}.{key}[{i}]") for i, x in enumerate(items)]

    def raw(self, key: str) -> object:
        return self._data.get(key)


# ── What Live holds ──────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class LiveParam:
    name: str
    value: float
    min: float
    max: float
    display: str


@dataclass(frozen=True, slots=True, kw_only=True)
class LiveDevice:
    name: str
    class_name: str
    params: Mapping[str, LiveParam]


@dataclass(frozen=True, slots=True, kw_only=True)
class LiveEnvelope:
    device: int
    parameter: str
    points: tuple[Point, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class LiveMidiClip:
    name: str
    length: Beats
    notes: tuple[Note, ...]
    envelopes: tuple[LiveEnvelope, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class LiveAudioClip:
    name: str
    length: Beats
    file: Path | None
    warp: WarpMode | None
    envelopes: tuple[LiveEnvelope, ...]


type LiveClip = LiveMidiClip | LiveAudioClip


@dataclass(frozen=True, slots=True, kw_only=True)
class LivePlacement:
    start: Beats
    end: Beats
    name: str


@dataclass(frozen=True, slots=True, kw_only=True)
class LiveTrack:
    index: int
    lane: Lane
    name: str
    kind: str  # "midi", "audio", or "" for returns and master
    volume: float
    pan: float
    mute: bool
    sends: tuple[float, ...]
    devices: tuple[LiveDevice, ...]
    slots: Mapping[int, LiveClip]
    arrangement: tuple[LivePlacement, ...]


@dataclass(frozen=True, slots=True, kw_only=True)
class LiveSong:
    tempo: float
    signature: tuple[int, int]
    scenes: int
    tracks: tuple[LiveTrack, ...]
    returns: tuple[LiveTrack, ...]
    master: LiveTrack
    locators: tuple[Locator, ...]
    managed_tracks: frozenset[str] = frozenset()
    """Tracks an apply created, so a later plan may delete them."""
    applied: Mapping[str, str] = field(default_factory=dict[str, str])
    """Fingerprints recorded by the last apply: "<track>@<start>" to hash."""


# ── Reading ──────────────────────────────────────────────────────────────────


def read_song(send: Sender, *, with_clips: bool = True) -> LiveSong:
    """Read the whole set. ``with_clips`` False skips notes and envelopes
    (the slow part: a few commands per clip)."""
    info = Json(send(C.GET_SESSION_INFO), "session")
    tempo = info.float("tempo")
    tracks = tuple(
        _track(send, i, "track", with_clips=with_clips) for i in range(info.int("track_count"))
    )
    returns_info = Json(send(C.GET_RETURN_TRACKS), "returns").list("return_tracks")
    returns = tuple(_track(send, i, "return", with_clips=False) for i in range(len(returns_info)))
    master = _track(send, 0, "master", with_clips=False)
    cues = Json(send(C.GET_CUE_POINTS), "cues").list("cue_points")
    stored = Json(send(C.GET_STORED_DATA, {"key": STATE_KEY}), "stored")
    managed, applied = _applied_state(stored)
    return LiveSong(
        tempo=tempo,
        signature=(info.int("signature_numerator"), info.int("signature_denominator")),
        scenes=Json(send(C.GET_SCENES), "scenes").int("scene_count"),
        tracks=tracks,
        returns=returns,
        master=master,
        locators=tuple(Locator(Beats(c.float("time")), c.str("name")) for c in cues),
        managed_tracks=managed,
        applied=applied,
    )


def _applied_state(stored: Json) -> tuple[frozenset[str], dict[str, str]]:
    """The state an apply records: {"tracks": [...], "placements": {...}}.
    A set nobody applied to has none."""
    if not stored.has("value"):
        return frozenset(), {}
    value = stored.obj("value")
    tracks = value.raw("tracks")
    names = cast(list[object], tracks) if isinstance(tracks, list) else []
    placements = value.raw("placements")
    recorded = cast(dict[object, object], placements) if isinstance(placements, dict) else {}
    return (
        frozenset(str(n) for n in names),
        {str(k): str(v) for k, v in recorded.items()},
    )


def _track(send: Sender, index: int, lane: Lane, *, with_clips: bool) -> LiveTrack:
    where = {"track_index": index, "track_type": lane}
    if lane == "track":
        t = Json(send(C.GET_TRACK_INFO, {"track_index": index}), f"track[{index}]")
        kind = "midi" if t.bool("is_midi_track") else "audio"
        sends = tuple(s.float("value") for s in t.list("sends"))
        names = [d.str("name") for d in t.list("devices")]
        classes = [d.str("class_name") for d in t.list("devices")]
        name, volume, pan, mute = (
            t.str("name"),
            t.float("volume"),
            t.float("panning"),
            t.bool("mute"),
        )
    else:
        if lane == "return":
            t = Json(send(C.GET_RETURN_TRACKS), "returns").list("return_tracks")[index]
        else:
            t = Json(send(C.GET_SESSION_INFO), "session").obj("master_track")
        kind, sends, mute = "", (), False
        devices = t.list("devices") if t.has("devices") else []
        names = [d.str("name") for d in devices]
        classes = [d.str("class_name") if d.has("class_name") else "" for d in devices]
        name, volume, pan = t.str("name"), t.float("volume"), t.float("panning")
    devices = tuple(
        LiveDevice(
            name=n,
            class_name=c,
            params=_params(send(C.GET_DEVICE_PARAMETERS, {"device_index": i, **where})),
        )
        for i, (n, c) in enumerate(zip(names, classes, strict=True))
    )
    slots: dict[int, LiveClip] = {}
    arrangement: tuple[LivePlacement, ...] = ()
    if lane == "track":
        for s in t.list("clip_slots"):
            if s.bool("has_clip"):
                slots[s.int("index")] = _clip(send, index, s.int("index"), with_clips)
        arr = Json(send(C.GET_ARRANGEMENT_CLIPS, {"track_index": index}), f"arrangement[{index}]")
        arrangement = tuple(
            sorted(
                (
                    LivePlacement(
                        start=Beats(c.float("start_time")),
                        end=Beats(c.float("end_time")),
                        name=c.str("name"),
                    )
                    for c in arr.list("clips")
                ),
                key=lambda p: p.start,
            )
        )
    return LiveTrack(
        index=index,
        lane=lane,
        name=name,
        kind=kind,
        volume=volume,
        pan=pan,
        mute=mute,
        sends=sends,
        devices=devices,
        slots=slots,
        arrangement=arrangement,
    )


def _params(reply: dict[str, Any]) -> dict[str, LiveParam]:
    params: dict[str, LiveParam] = {}
    for p in Json(reply, "device").list("parameters"):
        name = p.str("name")
        params.setdefault(  # a few devices repeat a name; the first one is the visible knob
            name,
            LiveParam(
                name=name,
                value=p.float("value"),
                min=p.float("min"),
                max=p.float("max"),
                display=p.str("display_value").strip() if p.has("display_value") else "",
            ),
        )
    return params


def _clip(send: Sender, track: int, slot: int, with_clips: bool) -> LiveClip:
    where = {"track_index": track, "clip_index": slot}
    c = Json(send(C.GET_CLIP_INFO, where), f"clip[{track},{slot}]")
    name, length = c.str("name"), Beats(c.float("length"))
    is_audio = c.bool("is_audio_clip")
    warping = is_audio and c.bool("warping")
    envelopes = _envelopes(send, track, slot) if with_clips else ()
    if is_audio:
        path = c.raw("file_path")
        return LiveAudioClip(
            name=name,
            length=length,
            file=Path(path) if isinstance(path, str) and path else None,
            warp=_warp_mode(c.int("warp_mode")) if warping else None,
            envelopes=envelopes,
        )
    notes: tuple[Note, ...] = ()
    if with_clips:
        reply = Json(send(C.GET_CLIP_NOTES, where), f"notes[{track},{slot}]")
        notes = tuple(
            sorted(
                (
                    Note(
                        pitch=n.int("pitch"),
                        start=Beats(n.float("start_time")),
                        duration=Beats(n.float("duration")),
                        velocity=max(1, round(n.float("velocity"))),
                        mute=n.bool("mute"),
                    )
                    for n in reply.list("notes")
                ),
                key=_note_key,
            )
        )
    return LiveMidiClip(name=name, length=length, notes=notes, envelopes=envelopes)


def _note_key(n: Note) -> tuple[float, int, float, int, bool]:
    return (n.start, n.pitch, n.duration, n.velocity, n.mute)


def _warp_mode(number: int) -> WarpMode:
    for mode in WarpMode:
        if mode.live_value == number:
            return mode
    raise ReadError(f"Unknown warp mode {number}")


def _envelopes(send: Sender, track: int, slot: int) -> tuple[LiveEnvelope, ...]:
    where = {"track_index": track, "clip_index": slot}
    listing = Json(send(C.GET_CLIP_ENVELOPES, where), f"envelopes[{track},{slot}]")
    found: list[LiveEnvelope] = []
    for e in listing.list("envelopes"):
        if not e.has("device_index"):
            continue  # mixer envelopes aren't part of the model yet
        device, parameter = e.int("device_index"), e.int("parameter_index")
        reply = Json(
            send(
                C.GET_CLIP_ENVELOPE, {**where, "device_index": device, "parameter_index": parameter}
            ),
            f"envelope[{track},{slot},{device},{parameter}]",
        )
        found.append(
            LiveEnvelope(
                device=device,
                parameter=e.str("parameter"),
                points=tuple(
                    Point(Beats(p.float("time")), p.float("value")) for p in reply.list("events")
                ),
            )
        )
    return tuple(found)
