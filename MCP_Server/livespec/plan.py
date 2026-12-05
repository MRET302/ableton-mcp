"""Diff a :class:`~.model.Song` against the open set into typed changes.

:func:`plan` never talks to Live: it compares a spec with a
:class:`~.read.LiveSong` already read, so it is pure and testable. The result
is a :class:`Plan` of :data:`Change` values in the order they can be
applied (tracks before their devices, devices before parameters, Session
clips before the Arrangement copies made from them), plus the
:class:`Problem` s that would make applying fail, such as a parameter name
the device doesn't have.

Only what a spec manages is changed: parameters it doesn't name keep their
values, and tracks it doesn't name are left alone unless an earlier apply
created them (the set's stored state lists those).
"""

from __future__ import annotations

import hashlib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import assert_never

from .model import (
    Beats,
    Clip,
    Device,
    Display,
    Envelope,
    Locator,
    MidiClip,
    Note,
    Placement,
    Raw,
    Return,
    Song,
    Track,
    TrackRef,
)
from .read import LiveClip, LiveDevice, LiveEnvelope, LiveMidiClip, LiveSong, LiveTrack

TIME_TOLERANCE = 1e-4  # beats
LEVEL_TOLERANCE = 1e-3  # mixer values, 0-1
VALUE_TOLERANCE = 1e-4  # parameters, as a fraction of their range


# ── Changes ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class SetTempo:
    old: float
    new: float


@dataclass(frozen=True, slots=True)
class SetSignature:
    old: tuple[int, int]
    new: tuple[int, int]


@dataclass(frozen=True, slots=True)
class CreateTrack:
    track: Track


@dataclass(frozen=True, slots=True)
class DeleteTrack:
    name: str
    reason: str


@dataclass(frozen=True, slots=True)
class CreateReturn:
    track: Return


@dataclass(frozen=True, slots=True)
class SetMixer:
    track: TrackRef
    control: str  # "volume", "pan", "mute" or "send N"
    old: float | bool
    new: float | bool


@dataclass(frozen=True, slots=True)
class InsertDevice:
    track: TrackRef
    index: int
    device: Device


@dataclass(frozen=True, slots=True)
class DeleteDevice:
    track: TrackRef
    index: int
    name: str


@dataclass(frozen=True, slots=True)
class SetParameter:
    track: TrackRef
    device_index: int
    device: str
    parameter: str
    old: str  # as displayed
    new: Raw | Display


@dataclass(frozen=True, slots=True)
class CreateScenes:
    count: int


@dataclass(frozen=True, slots=True)
class PutClip:
    """Create the clip in an empty slot, or replace the one there."""

    track: TrackRef
    slot: int
    clip: Clip
    reason: str  # empty when the slot was empty


@dataclass(frozen=True, slots=True)
class DeleteClip:
    track: TrackRef
    slot: int
    name: str


@dataclass(frozen=True, slots=True)
class Place:
    track: TrackRef
    placement: Placement
    clip_name: str
    fingerprint: str


@dataclass(frozen=True, slots=True)
class Unplace:
    track: TrackRef
    start: Beats
    end: Beats
    name: str


@dataclass(frozen=True, slots=True)
class AddLocator:
    locator: Locator


@dataclass(frozen=True, slots=True)
class RemoveLocator:
    locator: Locator


type Change = (
    SetTempo
    | SetSignature
    | CreateReturn
    | CreateTrack
    | DeleteTrack
    | CreateScenes
    | SetMixer
    | DeleteDevice
    | InsertDevice
    | SetParameter
    | DeleteClip
    | PutClip
    | Unplace
    | Place
    | RemoveLocator
    | AddLocator
)


@dataclass(frozen=True, slots=True)
class Problem:
    """Something that would make applying fail, found before touching Live."""

    where: str
    message: str


@dataclass(frozen=True, slots=True)
class Plan:
    changes: tuple[Change, ...]
    problems: tuple[Problem, ...]

    @property
    def empty(self) -> bool:
        return not self.changes and not self.problems

    def render(self) -> str:
        lines = [describe(c) for c in self.changes]
        lines += [f"! {p.where}: {p.message}" for p in self.problems]
        if not lines:
            return "No changes: the set matches the spec."
        counts = f"{len(self.changes)} changes, {len(self.problems)} problems"
        return "\n".join([*lines, counts])


def describe(change: Change) -> str:
    """One line per change, Terraform style: + create, - delete, ~ update."""
    match change:
        case SetTempo(old, new):
            return f"~ tempo {old:g} → {new:g}"
        case SetSignature(old, new):
            return f"~ signature {old[0]}/{old[1]} → {new[0]}/{new[1]}"
        case CreateReturn(track):
            return f"+ return {track.name!r}"
        case CreateTrack(track):
            return (
                f"+ track {track.name!r} ({track.kind}, {len(track.devices)} devices, "
                f"{len(track.slots)} clips, {len(track.arrangement)} placements)"
            )
        case DeleteTrack(name, reason):
            return f"- track {name!r} ({reason})"
        case CreateScenes(count):
            return f"+ {count} scenes"
        case SetMixer(track, control, old, new):
            return f"~ {track} {control} {old:g} → {new:g}"
        case DeleteDevice(track, index, name):
            return f"- {track} device {index} {name!r}"
        case InsertDevice(track, index, device):
            return f"+ {track} device {index} {device.name!r}"
        case SetParameter(track, _, device, parameter, old, new):
            shown = new.text if isinstance(new, Display) else f"{new.value:g}"
            return f"~ {track} / {device} / {parameter} {old} → {shown}"
        case DeleteClip(track, slot, name):
            return f"- {track} slot {slot} {name!r}"
        case PutClip(track, slot, clip, reason):
            sign = "~" if reason else "+"
            return f"{sign} {track} slot {slot} {clip.name!r}" + (f" ({reason})" if reason else "")
        case Unplace(track, start, end, name):
            return f"- {track} @ {start:g}-{end:g} {name!r}"
        case Place(track, placement, clip_name, _):
            extra = f", {len(placement.envelopes)} envelopes" if placement.envelopes else ""
            return f"+ {track} @ {placement.start:g} {clip_name!r} (slot {placement.slot}{extra})"
        case RemoveLocator(locator):
            return f"- locator {locator.name!r} @ {locator.at:g}"
        case AddLocator(locator):
            return f"+ locator {locator.name!r} @ {locator.at:g}"
        case _:
            assert_never(change)


# ── Fingerprints ─────────────────────────────────────────────────────────────


def fingerprint(clip: Clip, placement: Placement) -> str:
    """Identifies what an Arrangement clip was made from. Live can't tell us
    (no envelopes or source on Arrangement clips), so applying records it in
    the set and the next plan compares."""
    return hashlib.sha256(repr((clip, placement)).encode()).hexdigest()[:12]


def placement_key(track: str, start: float) -> str:
    return f"{track}@{start:g}"


# ── Diffing ──────────────────────────────────────────────────────────────────


class _Planner:
    def __init__(self, spec: Song, live: LiveSong) -> None:
        self.spec = spec
        self.live = live
        self.changes: list[Change] = []
        self.problems: list[Problem] = []

    def run(self) -> Plan:
        spec, live = self.spec, self.live
        if abs(spec.tempo - live.tempo) > 1e-3:
            self.changes.append(SetTempo(live.tempo, spec.tempo))
        if spec.signature != live.signature:
            self.changes.append(SetSignature(live.signature, spec.signature))
        self._returns()
        self._tracks()
        self._chain(TrackRef("master", "Master"), spec.master.devices, live.master.devices)
        if abs(spec.master.volume - live.master.volume) > LEVEL_TOLERANCE:
            self.changes.append(
                SetMixer(
                    TrackRef("master", "Master"), "volume", live.master.volume, spec.master.volume
                )
            )
        self._locators()
        return Plan(tuple(self.changes), tuple(self.problems))

    def _returns(self) -> None:
        live = {r.name: r for r in self.live.returns}
        for i, r in enumerate(self.spec.returns):
            have = live.get(r.name)
            if have is None:
                if i < len(self.live.returns):
                    self.problems.append(
                        Problem(
                            f"return {r.name!r}",
                            f"return {i} is {self.live.returns[i].name!r}; sends address returns "
                            "by position, so rename it in Live or reorder the spec",
                        )
                    )
                else:
                    self.changes.append(CreateReturn(r))
                continue
            ref = TrackRef("return", r.name)
            self._level(ref, "volume", have.volume, r.volume)
            self._chain(ref, r.devices, have.devices)

    def _tracks(self) -> None:
        live = {t.name: t for t in self.live.tracks}
        managed = {t.name for t in self.spec.tracks}
        for t in self.live.tracks:
            if t.name not in managed and t.name in self.live.managed_tracks:
                self.changes.append(DeleteTrack(t.name, "no longer in the spec"))
        needed = max(
            (s.index + 1 for t in self.spec.tracks for s in t.slots),
            default=0,
        )
        if needed > self.live.scenes:
            self.changes.append(CreateScenes(needed - self.live.scenes))
        for t in self.spec.tracks:
            have = live.get(t.name)
            if have is not None and have.kind != t.kind:
                self.changes.append(DeleteTrack(t.name, f"was {have.kind}, the spec says {t.kind}"))
                have = None
            if have is None:
                self.changes.append(CreateTrack(t))
                continue
            self._track(t, have)

    def _track(self, t: Track, have: LiveTrack) -> None:
        ref = TrackRef("track", t.name)
        self._level(ref, "volume", have.volume, t.volume)
        self._level(ref, "pan", have.pan, t.pan)
        if have.mute != t.mute:
            self.changes.append(SetMixer(ref, "mute", have.mute, t.mute))
        for i, level in enumerate(t.sends):
            if i < len(have.sends):
                self._level(ref, f"send {i}", have.sends[i], level)
        rebuilt = self._chain(ref, t.devices, have.devices)
        spec_slots = {s.index: s.clip for s in t.slots}
        for index, clip in sorted(spec_slots.items()):
            current = have.slots.get(index)
            reason = "" if current is None else _clip_difference(clip, current, t, rebuilt)
            if current is None or reason:
                self.changes.append(PutClip(ref, index, clip, reason))
        for index, current in sorted(have.slots.items()):
            if index not in spec_slots:
                self.changes.append(DeleteClip(ref, index, current.name))
        self._arrangement(ref, t, have, spec_slots)

    def _arrangement(
        self, ref: TrackRef, t: Track, have: LiveTrack, clips: Mapping[int, Clip]
    ) -> None:
        wanted = {round(p.start, 6): p for p in t.arrangement}
        keep: set[float] = set()
        for p in have.arrangement:
            spec = wanted.get(round(p.start, 6))
            if spec is not None:
                clip = clips[spec.slot]
                recorded = self.live.applied.get(placement_key(t.name, p.start))
                if p.name == clip.name and recorded == fingerprint(clip, spec):
                    keep.add(round(p.start, 6))
                    continue
            self.changes.append(Unplace(ref, p.start, p.end, p.name))
        for start, p in sorted(wanted.items()):
            if start not in keep:
                clip = clips[p.slot]
                self.changes.append(Place(ref, p, clip.name, fingerprint(clip, p)))

    def _level(self, ref: TrackRef, control: str, old: float, new: float) -> None:
        if abs(old - new) > LEVEL_TOLERANCE:
            self.changes.append(SetMixer(ref, control, old, new))

    def _chain(self, ref: TrackRef, spec: Sequence[Device], have: Sequence[LiveDevice]) -> bool:
        """Devices match by position and name. From the first mismatch on,
        the rest of the chain is rebuilt (Live inserts by position, and a
        device's parameters can't move to another). True if anything was."""
        first = next(
            (i for i, (d, h) in enumerate(zip(spec, have, strict=False)) if d.name != h.name),
            min(len(spec), len(have)),
        )
        for i in reversed(range(first, len(have))):
            self.changes.append(DeleteDevice(ref, i, have[i].name))
        for i in range(first, len(spec)):
            self.changes.append(InsertDevice(ref, i, spec[i]))
        # a device inserted now has no parameters to check yet: applying
        # checks those once the device exists
        for i in range(first):
            self._params(ref, i, spec[i], have[i])
        return first < len(spec) or first < len(have)

    def _params(self, ref: TrackRef, index: int, device: Device, have: LiveDevice) -> None:
        for name, value in device.params.items():
            param = have.params.get(name)
            where = f"{ref} / {device.name} / {name}"
            if param is None:
                close = sorted(have.params, key=lambda n: _distance(n.lower(), name.lower()))[:3]
                self.problems.append(Problem(where, f"no such parameter; did you mean {close}?"))
                continue
            match value:
                case Raw(v):
                    if not param.min - 1e-9 <= v <= param.max + 1e-9:
                        self.problems.append(
                            Problem(where, f"{v:g} is outside {param.min:g}..{param.max:g}")
                        )
                        continue
                    span = max(param.max - param.min, 1e-9)
                    if abs(param.value - v) / span > VALUE_TOLERANCE:
                        self.changes.append(
                            SetParameter(ref, index, device.name, name, param.display, value)
                        )
                case Display(text):
                    if _norm(param.display) != _norm(text):
                        self.changes.append(
                            SetParameter(ref, index, device.name, name, param.display, value)
                        )

    def _locators(self) -> None:
        live = {round(c.at, 6): c for c in self.live.locators}
        spec = {round(c.at, 6): c for c in self.spec.locators}
        for at, c in sorted(live.items()):
            if spec.get(at) != c and at in spec:
                self.changes.append(RemoveLocator(c))
        for at, c in sorted(spec.items()):
            if live.get(at) != c:
                self.changes.append(AddLocator(c))


def plan(spec: Song, live: LiveSong) -> Plan:
    return _Planner(spec, live).run()


# ── Comparisons ──────────────────────────────────────────────────────────────


def _clip_difference(clip: Clip, have: LiveClip, track: Track, chain_rebuilt: bool) -> str:
    """Why the clip in Live isn't the spec's, or "" if it is."""
    if clip.name != have.name:
        return f"name {have.name!r}"
    if isinstance(clip, MidiClip):
        if not isinstance(have, LiveMidiClip):
            return "audio clip in a MIDI slot"
        if abs(clip.length - have.length) > TIME_TOLERANCE:
            return f"length {have.length:g}"
        if _notes(clip.notes) != _notes(have.notes):
            return f"notes differ ({len(have.notes)} → {len(clip.notes)})"
    else:
        if isinstance(have, LiveMidiClip):
            return "MIDI clip in an audio slot"
        if have.file is None or _resolved(have.file) != _resolved(clip.file):
            return f"file {have.file.name if have.file else '?'}"
        if have.warp != clip.warp:
            return f"warp {have.warp.name if have.warp else 'off'}"
    if chain_rebuilt and clip.envelopes:
        return "its envelopes' devices are being replaced"
    return _envelope_difference(clip.envelopes, have.envelopes, track)


def _envelope_difference(
    spec: Sequence[Envelope], have: Sequence[LiveEnvelope], track: Track
) -> str:
    by_key = {(e.device, e.parameter): e for e in have}
    if {(e.device, e.parameter) for e in spec} != set(by_key):
        return "automated parameters differ"
    for e in spec:
        live = by_key[(e.device, e.parameter)]
        if not _same_curve(e, live):
            return f"envelope {track.devices[e.device].name} / {e.parameter}"
    return ""


def _same_curve(spec: Envelope, have: LiveEnvelope) -> bool:
    """Compare at the spec's breakpoints: Live returns a ramp as the steps
    it was written as, so point lists differ even when the sound doesn't."""
    if not have.points:
        return False
    for point in spec.points:
        at_or_before = [p for p in have.points if p.at <= point.at + TIME_TOLERANCE]
        value = at_or_before[-1].value if at_or_before else have.points[0].value
        if abs(value - point.value) > 1e-3 * max(1.0, abs(point.value)):
            return False
    return True


def _notes(notes: Sequence[Note]) -> list[tuple[int, int, int, int, bool]]:
    """Notes as comparable keys, times quantised to 1/10000 beat: Live
    stores them as floats."""
    return sorted(
        (round(n.start * 10_000), n.pitch, round(n.duration * 10_000), n.velocity, n.mute)
        for n in notes
    )


def _resolved(path: Path) -> Path:
    try:
        return path.resolve()
    except OSError:
        return path


def _norm(text: str) -> str:
    return " ".join(text.split()).lower()


def _distance(a: str, b: str) -> int:
    """Edit distance, for suggesting the parameter a typo meant."""
    row = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        prev, row[0] = row[0], i
        for j, cb in enumerate(b, 1):
            prev, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, prev + (ca != cb))
    return row[-1]


__all__ = ["Change", "Plan", "Problem", "describe", "fingerprint", "plan"]
