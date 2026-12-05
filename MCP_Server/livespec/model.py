"""The desired state of a Live Set, as typed, immutable data.

A :class:`Song` describes what a set should contain: tempo, tracks, device
chains with the parameters the song cares about, Session clips, the
Arrangement built from them, and locators. :mod:`.read` reads the open set
into the same types, and :mod:`.plan` diffs the two into typed changes.

Design rules, each learnt from a way Live bit us:

- **One time unit.** Every time is :data:`Beats`.
- **Raw versus display values are different types.** Some parameters' raw
  scale is not what Live shows (Drift's "Osc 2 Detune": raw 0.5 shows
  "0.00"), so a value is either :class:`Raw` or :class:`Display`, never a
  bare float whose meaning depends on the parameter.
- **Invariants fail at construction.** Duplicate names, overlapping
  Arrangement clips, notes out of range and more Session slots than the
  edition allows raise :class:`SpecError` when the spec is built, not halfway
  through applying it.
- **Identity is by name.** Live has no stable ids: tracks are matched by
  name, devices by position and name, Session clips by slot, Arrangement
  clips by start.
"""

from __future__ import annotations

from collections.abc import Hashable, Iterable, Mapping
from dataclasses import dataclass, field
from itertools import pairwise
from pathlib import Path
from typing import Literal, NewType

from ..live_enums import WarpMode

Beats = NewType("Beats", float)
"""A time or length in beats (quarter notes at 4/4)."""


class SpecError(ValueError):
    """The spec is not something Live can hold."""


# ── Values ───────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class Raw:
    """A parameter value on Live's raw scale (between its min and max)."""

    value: float


@dataclass(frozen=True, slots=True)
class Display:
    """A parameter value as Live displays it ("5.0 %", "-20.0 dB")."""

    text: str

    def __post_init__(self) -> None:
        if not self.text.strip():
            raise SpecError("A display value can't be empty")


type ParamValue = Raw | Display


type EnvelopeShape = Literal["step", "ramp"]


# ── Clips ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class Note:
    pitch: int
    start: Beats
    duration: Beats
    velocity: int = 100
    mute: bool = False

    def __post_init__(self) -> None:
        if not 0 <= self.pitch <= 127:
            raise SpecError(f"Pitch {self.pitch} is outside 0-127")
        if not 1 <= self.velocity <= 127:
            raise SpecError(f"Velocity {self.velocity} is outside 1-127")
        if self.start < 0:
            raise SpecError(f"Note at {self.start} starts before the clip")
        if self.duration <= 0:
            raise SpecError(f"Note at {self.start} has duration {self.duration}")


@dataclass(frozen=True, slots=True)
class Point:
    at: Beats
    value: float  # raw: envelopes are written on the parameter's raw scale


@dataclass(frozen=True, slots=True, kw_only=True)
class Envelope:
    """A clip's automation of one parameter of a device on the same track.

    ``device`` is the device's position in the track's chain, checked
    against the chain when the track is built.
    """

    device: int
    parameter: str
    points: tuple[Point, ...]
    shape: EnvelopeShape = "step"

    def __post_init__(self) -> None:
        if not self.points:
            raise SpecError(f"Envelope for {self.parameter!r} has no points")
        times = [p.at for p in self.points]
        if times != sorted(times):
            raise SpecError(f"Envelope for {self.parameter!r}: points out of order")
        if times[0] < 0:
            raise SpecError(f"Envelope for {self.parameter!r} starts before the clip")


@dataclass(frozen=True, slots=True, kw_only=True)
class MidiClip:
    name: str
    length: Beats
    notes: tuple[Note, ...] = ()
    envelopes: tuple[Envelope, ...] = ()

    def __post_init__(self) -> None:
        if self.length <= 0:
            raise SpecError(f"Clip {self.name!r} has length {self.length}")
        _unique((e.device, e.parameter) for e in self.envelopes)


@dataclass(frozen=True, slots=True, kw_only=True)
class AudioClip:
    """An audio file. ``warp`` None plays it unwarped, at its own speed,
    which also silences its envelopes (Live 12.4.16 doesn't play an
    unwarped clip's automation), so a clip with envelopes must be warped:
    :data:`WarpMode.REPITCH` plays a file already at the song's tempo
    sample for sample."""

    name: str
    file: Path
    warp: WarpMode | None = WarpMode.BEATS
    envelopes: tuple[Envelope, ...] = ()

    def __post_init__(self) -> None:
        if not self.file.is_absolute():
            raise SpecError(f"Clip {self.name!r}: {self.file} is not an absolute path")
        _unique((e.device, e.parameter) for e in self.envelopes)
        if self.warp is None and self.envelopes:
            raise SpecError(f"Clip {self.name!r}: Live doesn't play an unwarped clip's envelopes")


type Clip = MidiClip | AudioClip


@dataclass(frozen=True, slots=True, kw_only=True)
class Slot:
    """A Session clip in a slot (a scene row)."""

    index: int
    clip: Clip

    def __post_init__(self) -> None:
        if self.index < 0:
            raise SpecError(f"Slot {self.index} is negative")


@dataclass(frozen=True, slots=True, kw_only=True)
class Placement:
    """A copy of a Session clip in the Arrangement, at ``start``.

    ``envelopes`` replace the source clip's for this copy only. Live refuses
    automation on Arrangement clips, so applying one copies the Session clip
    to a spare slot, automates it there, copies that in and frees the slot.
    """

    start: Beats
    slot: int
    envelopes: tuple[Envelope, ...] = ()

    def __post_init__(self) -> None:
        if self.start < 0:
            raise SpecError(f"Placement at {self.start} is before the song")
        _unique((e.device, e.parameter) for e in self.envelopes)


# ── Devices and tracks ───────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True, kw_only=True)
class Device:
    """A device in a chain. ``name`` is what Live shows (a preset's name, or
    the device's own); ``load`` is how to create it: a built-in effect by
    name, or a browser query for an instrument or preset.

    Only the parameters named in ``params`` are managed; the rest keep the
    preset's values.
    """

    name: str
    load: str
    params: Mapping[str, ParamValue] = field(default_factory=dict[str, ParamValue])


type Lane = Literal["track", "return", "master"]


@dataclass(frozen=True, slots=True)
class TrackRef:
    lane: Lane
    name: str

    def __str__(self) -> str:
        return self.name if self.lane == "track" else f"{self.lane} {self.name!r}"


type TrackKind = Literal["midi", "audio"]


@dataclass(frozen=True, slots=True, kw_only=True)
class Track:
    name: str
    kind: TrackKind
    color: int | None = None
    volume: float = 0.85
    pan: float = 0.0
    mute: bool = False
    sends: tuple[float, ...] = ()
    devices: tuple[Device, ...] = ()
    slots: tuple[Slot, ...] = ()
    arrangement: tuple[Placement, ...] = ()

    def __post_init__(self) -> None:
        if not self.name:
            raise SpecError("A track needs a name")
        if not 0.0 <= self.volume <= 1.0:
            raise SpecError(f"{self.name}: volume {self.volume} is outside 0-1")
        if not -1.0 <= self.pan <= 1.0:
            raise SpecError(f"{self.name}: pan {self.pan} is outside -1..1")
        for s in self.sends:
            if not 0.0 <= s <= 1.0:
                raise SpecError(f"{self.name}: send {s} is outside 0-1")
        _unique((s.index for s in self.slots), what=f"{self.name}: slot")
        by_slot = {s.index: s.clip for s in self.slots}
        for s in self.slots:
            if isinstance(s.clip, MidiClip) != (self.kind == "midi"):
                raise SpecError(f"{self.name}: slot {s.index} holds the wrong kind of clip")
            self._check_envelopes(s.clip.envelopes, f"slot {s.index}")
        for p in self.arrangement:
            if p.slot not in by_slot:
                raise SpecError(f"{self.name}: placement at {p.start} copies empty slot {p.slot}")
            self._check_envelopes(p.envelopes, f"placement at {p.start}")
        _unique((p.start for p in self.arrangement), what=f"{self.name}: placement at")

    def _check_envelopes(self, envelopes: tuple[Envelope, ...], where: str) -> None:
        for e in envelopes:
            if not 0 <= e.device < len(self.devices):
                raise SpecError(f"{self.name}, {where}: no device {e.device} in the chain")


@dataclass(frozen=True, slots=True, kw_only=True)
class Return:
    name: str
    volume: float = 0.85
    devices: tuple[Device, ...] = ()


@dataclass(frozen=True, slots=True, kw_only=True)
class Master:
    volume: float = 0.85
    devices: tuple[Device, ...] = ()


@dataclass(frozen=True, slots=True)
class Locator:
    at: Beats
    name: str


@dataclass(frozen=True, slots=True, kw_only=True)
class Limits:
    """What the Live edition allows. Intro: 16 scenes (Live shows a modal
    dialog and stops answering routing queries past it)."""

    scenes: int = 16


@dataclass(frozen=True, slots=True, kw_only=True)
class Song:
    tempo: float
    signature: tuple[int, int] = (4, 4)
    tracks: tuple[Track, ...] = ()
    returns: tuple[Return, ...] = ()
    master: Master = field(default_factory=Master)
    locators: tuple[Locator, ...] = ()
    limits: Limits = field(default_factory=Limits)

    def __post_init__(self) -> None:
        if not 20.0 <= self.tempo <= 999.0:
            raise SpecError(f"Tempo {self.tempo} is outside Live's 20-999 BPM")
        _unique((t.name for t in self.tracks), what="track")
        _unique((r.name for r in self.returns), what="return")
        _unique((loc.at for loc in self.locators), what="locator at")
        for t in self.tracks:
            if len(t.sends) > len(self.returns):
                raise SpecError(f"{t.name}: {len(t.sends)} sends but {len(self.returns)} returns")
            # an envelope on a placement borrows one spare slot while applying
            spare = 1 if any(p.envelopes for p in t.arrangement) else 0
            used = max((s.index + 1 for s in t.slots), default=0) + spare
            if used > self.limits.scenes:
                raise SpecError(
                    f"{t.name} needs {used} Session slots; this edition allows "
                    f"{self.limits.scenes} scenes"
                )
            _no_overlaps(t)

    @property
    def beats_per_bar(self) -> Beats:
        numerator, denominator = self.signature
        return Beats(numerator * 4 / denominator)

    def bar(self, n: float) -> Beats:
        """The start of bar ``n``, counting from 1 as Live does."""
        return Beats((n - 1) * self.beats_per_bar)

    def seconds_per_beat(self) -> float:
        return 60.0 / self.tempo


def clip_length(clip: Clip, song: Song, file_seconds: float | None) -> Beats:
    """A clip's length in beats. An audio clip needs its file's duration."""
    if isinstance(clip, MidiClip):
        return clip.length
    if file_seconds is None:
        raise SpecError(f"Clip {clip.name!r}: the file's duration is unknown")
    return Beats(file_seconds / song.seconds_per_beat())


def _no_overlaps(track: Track) -> None:
    """Placements on one track may not overlap (Live would cut the earlier
    one short). Only MIDI lengths are known without reading files; audio
    placements are checked when applying."""
    by_slot = {s.index: s.clip for s in track.slots}
    spans = sorted(
        (p.start, Beats(p.start + c.length))
        for p in track.arrangement
        if isinstance(c := by_slot[p.slot], MidiClip)
    )
    for (_, end), (start, _) in pairwise(spans):
        if start < end - 1e-9:
            raise SpecError(f"{track.name}: placements overlap at beat {start}")


def _unique[T: Hashable](items: Iterable[T], what: str = "envelope") -> None:
    seen: set[T] = set()
    for item in items:
        if item in seen:
            raise SpecError(f"Duplicate {what} {item!r}")
        seen.add(item)
