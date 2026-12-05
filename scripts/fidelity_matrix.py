"""Fidelity matrix: does each Live property do what a write reports?

For every property of the classes below (taken from the API dump,
``docs/live-api/live-<version>-<edition>.json``), against objects this script
creates in a SCRATCH set, it records:

- ``readable``: ``lom_get`` returns a value.
- ``writable``: a write of a generated value is accepted (``lom_invoke``).
- ``roundtrip``: what reads back, compared with what was written: ``exact``,
  ``close`` (floats within 1e-6 relative), ``clamped`` / ``quantized`` /
  ``differs`` (accepted, but something else reads back), ``refused``.
  ``settles_later`` marks a property whose read-back changed between the
  write's own reply and a read ~150 ms later.
- ``undoable``: after the write, Live's ``undo`` restores the old value
  (``yes``), or undo reverted the step before it instead (``no``), or
  neither could be told (``unclear``). The step before is a rename of a
  scratch scene, so which of the two undo reverted is observable.

Values come from a small model per property (``propose``): booleans flip,
names get a random string, floats a random value inside the parameter's
range or a perturbation, ints a neighbour or a value from a known enum range.
``--trials`` values per property, seeded (``--seed``), so a run reproduces.

It also exercises the dedicated setter commands (``set_tempo``,
``set_track_volume``, ...) and flags every one whose reply claims success
while the read-back disagrees (``success_but_wrong``), and checks the known
limits (``known_limits``).

Safety: it adds tracks, clips, devices and a scene, and changes song-level
settings while it runs (each is put back afterwards), so it refuses any set
that has been saved, unless ``--allow-set <name>`` names it. Open a new,
empty set first. ``--read-only`` instead only reads (no writes, no undo
steps) whatever the open set has, which is safe on any set.

Output (stable; see docs/fidelity.md): ``data/fidelity/fidelity-<version>-
<edition>[-readonly].json`` and a ``.csv`` with one row per property.
"""

from __future__ import annotations

import argparse
import csv
import json
import logging
import math
import pathlib
import random
import sys
import tempfile
import time
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any, cast

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "data" / "fidelity"
API_DIR = ROOT / "docs" / "live-api"
FORMAT_VERSION = 1

type Json = dict[str, Any]

# Classes in the matrix, by their name in the API dump.
CLASSES = (
    "Song",
    "Track",
    "MixerDevice",
    "Clip",
    "ClipSlot",
    "Device",
    "DeviceParameter",
    "Scene",
    "Clip.WarpMarker",
)

# Writes this script does not make, and why. Everything else settable is fuzzed.
SKIP_WRITE: dict[tuple[str, str], str] = {
    ("Song", "is_playing"): "starts the transport",
    ("Song", "record_mode"): "starts Arrangement recording",
    ("Song", "session_record"): "starts Session recording",
    ("Song", "nudge_up"): "momentary tempo nudge, not a setting",
    ("Song", "nudge_down"): "momentary tempo nudge, not a setting",
    ("Song", "is_ableton_link_enabled"): "joins a Link session on the network",
    ("Song", "is_ableton_link_start_stop_sync_enabled"): "Link setting",
    ("Song", "tempo_follower_enabled"): "follows tempo from an audio input",
    ("Song", "appointed_device"): "object-valued",
    ("Track", "arm"): "arming with monitoring feeds the live input to the output",
    ("Track", "implicit_arm"): "arming with monitoring feeds the live input to the output",
    ("Track", "current_monitoring_state"): "'In' feeds the live input to the output",
    ("Clip", "is_playing"): "fires the clip",
    ("Clip", "groove"): "object-valued",
}
OBJECT_VALUED = (
    "routing",
    "routing_type",
    "routing_channel",
)

# Known ranges and enum sizes for values the API dump doesn't describe.
RANGES: dict[tuple[str, str], tuple[float, float]] = {
    ("Song", "tempo"): (60.0, 200.0),
    ("Song", "swing_amount"): (0.0, 1.0),
    ("Song", "groove_amount"): (0.0, 1.3),
    ("Song", "loop_start"): (0.0, 32.0),
    ("Song", "loop_length"): (1.0, 32.0),
    ("Song", "current_song_time"): (0.0, 32.0),
    ("Song", "start_time"): (0.0, 32.0),
    ("Scene", "tempo"): (60.0, 200.0),
    ("Clip", "gain"): (0.0, 1.0),
    ("Clip", "velocity_amount"): (0.0, 1.0),
    ("Clip", "pitch_fine"): (-49.0, 49.0),
    ("Clip", "loop_start"): (0.0, 2.0),
    ("Clip", "loop_end"): (2.5, 4.0),
    ("Clip", "start_marker"): (0.0, 2.0),
    ("Clip", "end_marker"): (2.5, 4.0),
    ("Clip", "position"): (0.0, 2.0),
}
INT_CHOICES: dict[tuple[str, str], list[int]] = {
    ("Song", "signature_numerator"): [3, 5, 6, 7],
    ("Song", "signature_denominator"): [2, 8, 16],
    ("Song", "clip_trigger_quantization"): list(range(14)),
    ("Song", "midi_recording_quantization"): list(range(9)),
    ("Song", "root_note"): list(range(12)),
    ("Song", "scale_mode"): [0, 1],
    ("Scene", "time_signature_numerator"): [3, 5, 7],
    ("Scene", "time_signature_denominator"): [2, 8],
    ("Clip", "signature_numerator"): [3, 5, 7],
    ("Clip", "signature_denominator"): [2, 8],
    ("Clip", "pitch_coarse"): list(range(-12, 13)),
    ("Clip", "launch_mode"): [0, 1, 2, 3],
    ("Clip", "launch_quantization"): list(range(15)),
    ("Clip", "warp_mode"): [0, 1, 2, 3, 4, 6],
    ("Clip", "root_note"): list(range(12)),
    ("Clip", "color_index"): list(range(70)),
    ("Track", "color_index"): list(range(70)),
    ("Scene", "color_index"): list(range(70)),
    ("Track", "fold_state"): [0, 1],
    ("MixerDevice", "crossfade_assign"): [0, 1, 2],
    ("MixerDevice", "panning_mode"): [0, 1],
}
COLORS = [0xFF3636, 0x00BFAF, 0x3C3C3C, 0xF7F47C, 0x1AFF2F, 0x5480E4, 0x123456]


# ── The model: values to try, and what a read-back means ──────────────────────


def propose(
    cls: str, prop: str, current: Any, info: Json, rng: random.Random, trials: int
) -> list[Any]:
    """Values to write to ``cls.prop`` (currently ``current``), or [] to skip.

    ``info`` describes a DeviceParameter (min, max, is_quantized,
    value_items) when ``cls`` is one.
    """
    key = (cls, prop)
    out: list[Any] = []
    for _ in range(trials):
        if isinstance(current, bool):
            out.append(not current)
        elif prop == "name" or (isinstance(current, str) and prop != "display_value"):
            out.append(f"fz-{rng.randrange(16**6):06x}")
        elif prop == "display_value":
            items = cast("list[str]", info.get("value_items") or [])
            out.append(rng.choice(items) if items else str(current))
        elif cls == "DeviceParameter" and prop == "value":
            lo, hi = float(info.get("min", 0.0)), float(info.get("max", 1.0))
            if info.get("is_quantized"):
                out.append(float(rng.randint(int(lo), int(hi))))
            else:
                out.append(rng.uniform(lo, hi))
        elif key in INT_CHOICES:
            choices = [c for c in INT_CHOICES[key] if c != current] or INT_CHOICES[key]
            out.append(rng.choice(choices))
        elif prop == "color":
            out.append(rng.choice([c for c in COLORS if c != current]))
        elif key in RANGES:
            lo, hi = RANGES[key]
            value = rng.uniform(lo, hi)
            out.append(float(round(value)) if isinstance(current, int) else value)
        elif isinstance(current, float):
            out.append(current + rng.uniform(0.01, 1.0))
        elif isinstance(current, int):
            out.append(current + rng.choice([-1, 1]))
        else:
            return []  # object-valued or unknown: not fuzzed
    return out


def same(a: Any, b: Any) -> bool:
    if isinstance(a, bool) or isinstance(b, bool):
        return a is b or a == b
    if isinstance(a, (int, float)) and isinstance(b, (int, float)):
        return math.isclose(float(a), float(b), rel_tol=1e-6, abs_tol=1e-9)
    return a == b


def classify(requested: Any, readback: Any, info: Json | None = None) -> str:
    """What a read-back after a successful write means."""
    if isinstance(requested, bool) or isinstance(readback, bool):
        return "exact" if requested == readback else "differs"
    if isinstance(requested, (int, float)) and isinstance(readback, (int, float)):
        if requested == readback:
            return "exact"
        if same(requested, readback):
            return "close"
        if (
            info
            and "min" in info
            and any(same(readback, float(info[k])) for k in ("min", "max") if k in info)
        ):
            return "clamped"
        if isinstance(readback, float) and readback.is_integer():
            return "quantized"
        return "differs"
    return "exact" if requested == readback else "differs"


GOOD = ("exact", "close")


@dataclass
class Trial:
    value: Any
    accepted: bool
    error: str | None = None
    reply_value: Any = None
    readback: Any = None
    readback_later: Any = None
    outcome: str = ""
    undo: str | None = None


@dataclass
class Row:
    cls: str
    prop: str
    path: str
    readable: bool
    value: Any = None
    read_error: str | None = None
    settable: bool = False
    writable: str = "n/a"  # yes | no | n/a | skipped
    roundtrip: str = "n/a"
    settles_later: bool = False
    undoable: str = "n/a"  # yes | no | unclear | n/a
    note: str | None = None
    trials: list[Trial] = field(default_factory=list[Trial])


def summarize(row: Row) -> None:
    """Fill the row's verdict columns from its trials."""
    if not row.trials:
        return
    accepted = [t for t in row.trials if t.accepted]
    row.writable = "yes" if accepted else "no"
    if not accepted:
        row.roundtrip = "refused"
        return
    outcomes = Counter(t.outcome for t in accepted)
    bad = [o for o in outcomes if o not in GOOD]
    row.roundtrip = bad[0] if bad else ("exact" if outcomes.get("exact") else "close")
    row.settles_later = any(
        t.reply_value is not None and not same(t.reply_value, t.readback_later) for t in accepted
    )
    undos = {t.undo for t in accepted if t.undo}
    row.undoable = undos.pop() if len(undos) == 1 else ("unclear" if undos else "n/a")


# ── Talking to Live ───────────────────────────────────────────────────────────


class Live:
    def __init__(self) -> None:
        from MCP_Server.connection import AbletonError, send

        self._send = send
        self.AbletonError = AbletonError

    def cmd(self, name: str, params: Json | None = None) -> Any:
        from MCP_Server.commands import CommandName

        return self._send(CommandName(name), params or {})

    def get(self, path: str) -> Any:
        return self.cmd("lom_get", {"path": path})["value"]

    def try_get(self, path: str) -> tuple[bool, Any, str | None]:
        try:
            return True, self.get(path), None
        except Exception as e:
            return False, None, str(e)

    def reads(self, paths: list[str]) -> list[tuple[bool, Any, str | None]]:
        """Many reads in one batch (not atomic, so one bad path costs one row)."""
        out: list[tuple[bool, Any, str | None]] = []
        for start in range(0, len(paths), 1000):
            chunk = paths[start : start + 1000]
            result = self.cmd(
                "batch",
                {
                    "ops": [{"type": "lom_get", "params": {"path": p}} for p in chunk],
                    "atomic": False,
                },
            )
            errors = {e["index"]: e["error"] for e in result["errors"]}
            for i, r in enumerate(result["results"]):
                out.append((i not in errors, r["value"] if r else None, errors.get(i)))
        return out

    def set(self, path: str, value: Any) -> Any:
        return self.cmd("lom_invoke", {"path": path, "value": value})["value"]


def api_properties(snapshot: Json, cls: str) -> dict[str, bool]:
    members = cast("dict[str, Json]", snapshot["classes"][cls]["members"])
    return {
        name: bool(m.get("settable"))
        for name, m in members.items()
        if m.get("kind") == "property" and not name.startswith("_")
    }


# ── The scratch set ───────────────────────────────────────────────────────────


@dataclass
class Scratch:
    """Indices of what this run created (or found, in read-only mode)."""

    midi_track: int
    audio_track: int | None
    midi_clip: str | None
    audio_clip: str | None
    device: str | None
    scene: int
    sentinel_scene: int | None
    created_tracks: list[int] = field(default_factory=list[int])
    created_scenes: list[int] = field(default_factory=list[int])


def require_scratch(live: Live, allow_set: str | None) -> Json:
    info = cast("Json", live.cmd("get_set_info"))
    if info.get("saved_before") and info.get("name") != allow_set:
        sys.exit(
            f"The open set is {info.get('name')!r} ({info.get('file_path')}), a saved set. "
            "This run adds tracks and changes settings; open a new, empty set first, "
            "or pass --read-only. (--allow-set <name> overrides, for a scratch set "
            "you saved yourself.)"
        )
    return info


def build_scratch(live: Live, tone: pathlib.Path) -> Scratch:
    session = cast("Json", live.cmd("get_session_info"))
    base = int(session["track_count"])
    live.cmd("create_midi_track", {"index": -1})
    live.cmd("create_audio_track", {"index": -1})
    midi, audio = base, base + 1
    live.cmd("set_track_name", {"track_index": midi, "name": "fidelity-midi"})
    live.cmd("set_track_name", {"track_index": audio, "name": "fidelity-audio"})
    live.cmd("create_clip", {"track_index": midi, "clip_index": 0, "length": 4.0})
    live.cmd(
        "add_notes_to_clip",
        {
            "track_index": midi,
            "clip_index": 0,
            "notes": [
                {"pitch": 60 + i, "start_time": i * 0.5, "duration": 0.5, "velocity": 100}
                for i in range(8)
            ],
        },
    )
    live.cmd("create_audio_clip", {"track_index": audio, "clip_index": 0, "path": str(tone)})
    live.cmd("insert_device", {"track_index": audio, "device_name": "EQ Eight", "index": -1})
    scenes = len(cast("list[Any]", live.cmd("get_scenes")["scenes"]))
    live.cmd("create_scene", {"index": -1})
    live.cmd("create_scene", {"index": -1})
    return Scratch(
        midi_track=midi,
        audio_track=audio,
        midi_clip=f"song.tracks[{midi}].clip_slots[0].clip",
        audio_clip=f"song.tracks[{audio}].clip_slots[0].clip",
        device=f"song.tracks[{audio}].devices[0]",
        scene=scenes,
        sentinel_scene=scenes + 1,
        created_tracks=[audio, midi],
        created_scenes=[scenes + 1, scenes],
    )


def find_existing(live: Live) -> Scratch:
    """Read-only mode: the first objects of each kind the open set has."""
    session = cast("Json", live.cmd("get_session_info"))
    tracks = int(session["track_count"])
    midi_clip = audio_clip = device = None
    midi_track, audio_track = 0, None
    for t in range(tracks):
        info = cast("Json", live.cmd("get_track_info", {"track_index": t}))
        for slot in cast("list[Json]", info.get("clip_slots", [])):
            if slot.get("has_clip"):
                path = f"song.tracks[{t}].clip_slots[{slot['index']}].clip"
                if info.get("is_audio_track") and audio_clip is None:
                    audio_clip, audio_track = path, t
                elif not info.get("is_audio_track") and midi_clip is None:
                    midi_clip, midi_track = path, t
        if device is None and info.get("devices"):
            device = f"song.tracks[{t}].devices[0]"
    return Scratch(midi_track, audio_track, midi_clip, audio_clip, device, 0, None)


def targets(s: Scratch) -> list[tuple[str, str]]:
    """(class, path) pairs to examine."""
    out = [("Song", "song"), ("Scene", f"song.scenes[{s.scene}]")]
    for t in (s.midi_track, s.audio_track):
        if t is None:
            continue
        out += [
            ("Track", f"song.tracks[{t}]"),
            ("MixerDevice", f"song.tracks[{t}].mixer_device"),
            ("DeviceParameter", f"song.tracks[{t}].mixer_device.volume"),
            ("DeviceParameter", f"song.tracks[{t}].mixer_device.panning"),
            ("ClipSlot", f"song.tracks[{t}].clip_slots[0]"),
        ]
    for clip in (s.midi_clip, s.audio_clip):
        if clip:
            out.append(("Clip", clip))
    if s.audio_clip:
        out.append(("Clip.WarpMarker", s.audio_clip + ".warp_markers[0]"))
    if s.device:
        out.append(("Device", s.device))
    return out


def device_parameter_targets(live: Live, device: str, limit: int) -> list[tuple[str, str]]:
    params = cast("list[Any]", live.get(device + ".parameters"))
    return [
        ("DeviceParameter", f"{device}.parameters[{i}]") for i in range(min(len(params), limit))
    ]


def parameter_info(live: Live, path: str) -> Json:
    info: Json = {}
    for name in ("min", "max", "is_quantized", "value_items"):
        ok, value, _ = live.try_get(f"{path}.{name}")
        if ok:
            info[name] = value
    return info


# ── One property ──────────────────────────────────────────────────────────────


def fuzz_property(
    live: Live, row: Row, info: Json, rng: random.Random, trials: int, sentinel: str | None
) -> None:
    values = propose(row.cls, row.prop, row.value, info, rng, trials)
    if not values:
        row.writable = "skipped"
        row.note = row.note or "object-valued or no value model"
        return
    target = f"{row.path}.{row.prop}"
    original = row.value
    for k, value in enumerate(values):
        trial = Trial(value=value, accepted=False)
        row.trials.append(trial)
        sentinel_name: Any = None
        if sentinel:
            live.set(sentinel + ".name", f"fz-sentinel-{k}-{rng.randrange(1 << 20)}")
            sentinel_name = live.get(sentinel + ".name")
        try:
            trial.reply_value = live.set(target, value)
            trial.accepted = True
        except Exception as e:
            trial.error = str(e)
            continue
        trial.readback = live.get(target)
        time.sleep(0.15)
        trial.readback_later = live.get(target)
        trial.outcome = classify(value, trial.readback_later, info)
        if sentinel:
            live.cmd("undo")
            after = live.get(target)
            sentinel_after = live.get(sentinel + ".name")
            if same(after, original) and sentinel_after == sentinel_name:
                trial.undo = "yes"
            elif same(after, trial.readback_later) and sentinel_after != sentinel_name:
                trial.undo = "no"
            else:
                trial.undo = "unclear"
        # Put it back whatever undo did.
        try:
            if not same(live.get(target), original):
                live.set(target, original)
        except Exception as e:
            row.note = f"could not restore: {e}"
    summarize(row)


# ── Dedicated commands ────────────────────────────────────────────────────────


def dedicated_checks(
    s: Scratch, rng: random.Random
) -> list[tuple[str, Json, list[tuple[str, Any]]]]:
    """(command, params, [(path, expected value)]) for the dedicated setters."""
    m, a = s.midi_track, s.audio_track
    tempo = round(rng.uniform(70, 180), 2)
    vol = round(rng.uniform(0.1, 0.9), 4)
    pan = round(rng.uniform(-0.9, 0.9), 4)
    checks: list[tuple[str, Json, list[tuple[str, Any]]]] = [
        ("set_tempo", {"tempo": tempo}, [("song.tempo", tempo)]),
        (
            "set_time_signature",
            {"numerator": 7, "denominator": 8},
            [("song.signature_numerator", 7), ("song.signature_denominator", 8)],
        ),
        ("set_metronome", {"on": True}, [("song.metronome", True)]),
        (
            "set_loop",
            {"loop_start": 4.0, "loop_length": 8.0, "enabled": True},
            [("song.loop_start", 4.0), ("song.loop_length", 8.0), ("song.loop", True)],
        ),
        ("set_swing_amount", {"amount": 0.3}, [("song.swing_amount", 0.3)]),
        ("set_groove_amount", {"amount": 0.5}, [("song.groove_amount", 0.5)]),
        (
            "set_track_name",
            {"track_index": m, "name": "fz-name"},
            [(f"song.tracks[{m}].name", "fz-name")],
        ),
        (
            "set_track_volume",
            {"track_index": m, "value": vol},
            [(f"song.tracks[{m}].mixer_device.volume.value", vol)],
        ),
        (
            "set_track_pan",
            {"track_index": m, "pan": pan},
            [(f"song.tracks[{m}].mixer_device.panning.value", pan)],
        ),
        ("set_track_mute", {"track_index": m, "mute": True}, [(f"song.tracks[{m}].mute", True)]),
        ("set_track_solo", {"track_index": m, "solo": True}, [(f"song.tracks[{m}].solo", True)]),
        ("set_track_solo", {"track_index": m, "solo": False}, [(f"song.tracks[{m}].solo", False)]),
        (
            "set_track_color",
            {"track_index": m, "color": 0x123456},
            [(f"song.tracks[{m}].color", 0x123456)],
        ),
        (
            "set_scene_name",
            {"scene_index": s.scene, "name": "fz-scene"},
            [(f"song.scenes[{s.scene}].name", "fz-scene")],
        ),
        (
            "set_scene_tempo",
            {"scene_index": s.scene, "tempo": 133.0},
            [(f"song.scenes[{s.scene}].tempo", 133.0)],
        ),
        (
            "set_master_volume",
            {"value": vol},
            [("song.master_track.mixer_device.volume.value", vol)],
        ),
        ("set_clip_trigger_quantization", {"value": 7}, [("song.clip_trigger_quantization", 7)]),
    ]
    if s.midi_clip:
        c = s.midi_clip
        checks += [
            (
                "set_clip_name",
                {"track_index": m, "clip_index": 0, "name": "fz-clip"},
                [(c + ".name", "fz-clip")],
            ),
            (
                "set_clip_loop",
                {
                    "track_index": m,
                    "clip_index": 0,
                    "loop_start": 1.0,
                    "loop_end": 3.0,
                    "looping": True,
                },
                [(c + ".loop_start", 1.0), (c + ".loop_end", 3.0), (c + ".looping", True)],
            ),
            (
                "set_clip_color",
                {"track_index": m, "clip_index": 0, "color": 0x123456},
                [(c + ".color", 0x123456)],
            ),
            (
                "set_clip_legato",
                {"track_index": m, "clip_index": 0, "on": True},
                [(c + ".legato", True)],
            ),
            (
                "set_clip_launch_mode",
                {"track_index": m, "clip_index": 0, "value": 2},
                [(c + ".launch_mode", 2)],
            ),
            (
                "set_clip_launch_quantization",
                {"track_index": m, "clip_index": 0, "value": 5},
                [(c + ".launch_quantization", 5)],
            ),
        ]
    if s.audio_clip and a is not None:
        c = s.audio_clip
        checks += [
            (
                "set_clip_gain",
                {"track_index": a, "clip_index": 0, "gain": 0.4},
                [(c + ".gain", 0.4)],
            ),
            (
                "set_clip_pitch",
                {"track_index": a, "clip_index": 0, "coarse": 5, "fine": -20.0},
                [(c + ".pitch_coarse", 5), (c + ".pitch_fine", -20.0)],
            ),
            (
                "set_clip_warping",
                {"track_index": a, "clip_index": 0, "warping": True, "warp_mode": "re-pitch"},
                [(c + ".warping", True), (c + ".warp_mode", 6)],
            ),
            (
                "set_clip_ram_mode",
                {"track_index": a, "clip_index": 0, "on": True},
                [(c + ".ram_mode", True)],
            ),
        ]
    if s.device and a is not None:
        checks.append(
            (
                "set_device_parameter",
                {"track_index": a, "device_index": 0, "parameter_index": 1, "value": 0.0},
                [(s.device + ".parameters[1].value", 0.0)],
            )
        )
    return checks


def run_dedicated(live: Live, s: Scratch, rng: random.Random) -> list[Json]:
    out: list[Json] = []
    for command, params, expect in dedicated_checks(s, rng):
        entry: Json = {"command": command, "params": params}
        try:
            entry["reply"] = live.cmd(command, params)
            entry["accepted"] = True
        except Exception as e:
            entry.update(accepted=False, error=str(e))
            out.append(entry)
            continue
        time.sleep(0.15)
        checks: list[Json] = []
        for path, value in expect:
            got = live.get(path)
            checks.append(
                {"path": path, "expected": value, "readback": got, "outcome": classify(value, got)}
            )
        entry["checks"] = checks
        entry["success_but_wrong"] = any(c["outcome"] not in GOOD for c in checks)
        out.append(entry)
    return out


def run_known_limits(live: Live, s: Scratch) -> list[Json]:
    """The limits already documented; each is confirmed or not, not assumed."""
    out: list[Json] = []

    def check(name: str, expect: str, fn: Any) -> None:
        try:
            observed = fn()
            out.append({"limit": name, "expected": expect, "observed": observed, "error": None})
        except Exception as e:
            out.append({"limit": name, "expected": expect, "observed": None, "error": str(e)})

    m = s.midi_track
    check(
        "arrangement clips refuse envelopes",
        "set_arrangement_clip_envelope fails",
        lambda: (
            live.cmd(
                "create_arrangement_midi_clip",
                {"track_index": m, "start_time": 64.0, "length": 4.0},
            ),
            live.cmd(
                "set_arrangement_clip_envelope",
                {
                    "track_index": m,
                    "clip_start": 64.0,
                    "mixer": "volume",
                    "points": [{"time": 0, "value": 0.5}, {"time": 2, "value": 0.8}],
                },
            ),
        )[1],
    )
    if s.device:
        dev = s.device
        params = cast("list[Json]", live.get(dev + ".parameters"))
        quantized = next(
            (i for i in range(len(params)) if live.get(f"{dev}.parameters[{i}].is_quantized")), None
        )
        if quantized is not None:
            items = live.get(f"{dev}.parameters[{quantized}].value_items")
            check(
                "value_items parameters need raw values, not display strings",
                "writing a display string to .value fails",
                lambda: live.set(
                    f"{dev}.parameters[{quantized}].value", items[-1] if items else "x"
                ),
            )
    if s.audio_track is not None:
        a = s.audio_track
        check(
            "the Vocoder's carrier source is not a parameter",
            "no parameter named like 'Carrier' source",
            lambda: (
                live.cmd(
                    "insert_device", {"track_index": a, "device_name": "Vocoder", "index": -1}
                ),
                [
                    p.get("name")
                    for p in cast(
                        "list[Json]",
                        live.cmd(
                            "get_device_parameters",
                            {
                                "track_index": a,
                                "device_index": len(
                                    cast("list[Any]", live.get(f"song.tracks[{a}].devices"))
                                )
                                - 1,
                            },
                        )["parameters"],
                    )
                ],
            )[1],
        )
    out.append(
        {
            "limit": "unwarped audio clips don't play envelopes",
            "expected": "envelopes stored but not played",
            "observed": "not re-tested: needs playback and listening (verified 2026-12-03 on Intro)",
            "error": None,
        }
    )
    return out


# ── Run ───────────────────────────────────────────────────────────────────────


def run(args: argparse.Namespace) -> pathlib.Path:
    live = Live()
    caps = cast("Json", live.cmd("get_capabilities"))
    version, edition = caps.get("live_version", "?"), str(caps.get("edition", "?")).lower()
    snap = API_DIR / f"live-{version}-{edition}.json"
    snapshot = json.loads((snap if snap.exists() else API_DIR / f"live-{version}.json").read_text())
    rng = random.Random(args.seed)
    set_info = (
        require_scratch(live, args.allow_set) if not args.read_only else live.cmd("get_set_info")
    )

    tmp = pathlib.Path(tempfile.mkdtemp(prefix="fidelity-"))
    if args.read_only:
        scratch = find_existing(live)
    else:
        from scripts.live_api_audit import write_test_tone

        tone = tmp / "tone.wav"
        write_test_tone(tone, seconds=4.0)
        scratch = build_scratch(live, tone)
    tlist = targets(scratch)
    if scratch.device:
        tlist += device_parameter_targets(live, scratch.device, args.max_parameters)

    rows: list[Row] = []
    for cls, path in tlist:
        props = api_properties(snapshot, cls)
        names = sorted(props)
        reads = live.reads([f"{path}.{p}" for p in names])
        info = parameter_info(live, path) if cls == "DeviceParameter" else {}
        for prop, (ok, value, error) in zip(names, reads, strict=True):
            if args.read_only and not isinstance(value, (bool, int, float, type(None))):
                # Names, paths and the like belong to whoever's set this is.
                value = f"<{type(value).__name__}>"
            row = Row(cls, prop, path, ok, value, error, settable=props[prop])
            rows.append(row)
            if not props[prop]:
                continue
            if (cls, prop) in SKIP_WRITE:
                row.writable, row.note = "skipped", SKIP_WRITE[(cls, prop)]
            elif any(prop.endswith(s) or s in prop for s in OBJECT_VALUED):
                row.writable, row.note = "skipped", "object-valued"
            elif args.read_only:
                row.writable = "not tested (read-only run)"
            elif ok:
                sentinel = f"song.scenes[{scratch.sentinel_scene}]"
                fuzz_property(live, row, info, rng, args.trials, sentinel)

    dedicated: list[Json] = []
    limits: list[Json] = []
    if not args.read_only:
        dedicated = run_dedicated(live, scratch, rng)
        limits = run_known_limits(live, scratch)
        for t in scratch.created_tracks:
            live.cmd("delete_track", {"track_index": t})
        for sc in scratch.created_scenes:
            live.cmd("delete_scene", {"scene_index": sc})

    counts = {
        "properties": len(rows),
        "readable": sum(r.readable for r in rows),
        "settable": sum(r.settable for r in rows),
        "writable": Counter(r.writable for r in rows if r.settable),
        "roundtrip": Counter(r.roundtrip for r in rows if r.settable),
        "undoable": Counter(r.undoable for r in rows if r.settable),
        "settles_later": sum(r.settles_later for r in rows),
        "dedicated_success_but_wrong": sum(bool(d.get("success_but_wrong")) for d in dedicated),
    }
    result: Json = {
        "format_version": FORMAT_VERSION,
        "live_version": version,
        "edition": edition,
        "remote_script_version": caps.get("version"),
        "source_hash": caps.get("source_hash"),
        # Not the set's name: a read-only run may examine someone's song.
        "set": {"saved_before": set_info.get("saved_before")},
        "read_only": bool(args.read_only),
        "seed": args.seed,
        "trials": args.trials,
        "taken": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "counts": counts,
        "rows": [asdict(r) for r in rows],
        "dedicated": dedicated,
        "known_limits": limits,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"fidelity-{version}-{edition}" + ("-readonly" if args.read_only else "")
    path = OUT_DIR / f"{stem}.json"
    path.write_text(json.dumps(result, indent=1, default=str) + "\n", encoding="utf-8")
    with (OUT_DIR / f"{stem}.csv").open("w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(
            [
                "class",
                "property",
                "path",
                "readable",
                "settable",
                "writable",
                "roundtrip",
                "settles_later",
                "undoable",
                "note",
            ]
        )
        for r in rows:
            w.writerow(
                [
                    r.cls,
                    r.prop,
                    r.path,
                    r.readable,
                    r.settable,
                    r.writable,
                    r.roundtrip,
                    r.settles_later,
                    r.undoable,
                    r.note or r.read_error or "",
                ]
            )
    print(json.dumps(counts, indent=1, default=str))
    print(f"-> {path.relative_to(ROOT)}")
    return path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else "")
    parser.add_argument("--read-only", action="store_true", help="only read; safe on any set")
    parser.add_argument("--allow-set", help="run on this saved set (a scratch set you saved)")
    parser.add_argument("--trials", type=int, default=3, help="values per property")
    parser.add_argument("--seed", type=int, default=12416)
    parser.add_argument("--max-parameters", type=int, default=40, help="device parameters examined")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    logging.disable(logging.CRITICAL)
    run(args)


if __name__ == "__main__":
    main()
