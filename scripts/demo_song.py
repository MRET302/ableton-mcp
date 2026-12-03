"""Build a full deep-house track in Live from an empty set, through the MCP's
commands, in under a minute.

  just demo            # build into the open set (adds five tracks)
  just demo --new      # start a new set first (the open one must be saved)

Empty tracks already in the set (the template's) are removed; nothing else in
the set is touched, though the new clips land from bar 1 of the Arrangement.

122 BPM, F minor. Five instruments from Live's own library (909 kit, FM house
bass, Rhodes-style electric piano, analog pad, pluck), parts written as Session
clips, then laid out as a 96-bar arrangement with locators: intro, groove,
breakdown with a snare build, drop, outro. Filter sweeps are clip automation;
reverb and delay are sends to the two return tracks.
"""

from __future__ import annotations

import logging
import random
import sys
import time
from typing import Any

Note = dict[str, Any]

sys.path.insert(0, ".")
logging.disable(logging.CRITICAL)

from MCP_Server.commands import CommandName as C
from MCP_Server.connection import send

BPM = 122.0
BAR = 4.0
rng = random.Random(7)

# ── Sounds (Live 12 Core Library; all available in Intro) ─────────────────

SOUNDS: dict[str, str] = {
    "Drums": "909 Core Kit",
    "Bass": "Basic FM House Bass",
    "Keys": "E-Piano Rhodish",
    "Pad": "Warm Analog Pad",
    "Pluck": "Kyoto Pluck",
}
COLORS = {"Drums": 0xFF3B30, "Bass": 0xFF9500, "Keys": 0xFFCC00, "Pad": 0x5AC8FA, "Pluck": 0xAF52DE}
VOLUMES = {"Drums": 0.85, "Bass": 0.80, "Keys": 0.70, "Pad": 0.58, "Pluck": 0.60}
SENDS = {  # (reverb, delay)
    "Drums": (0.06, 0.0),
    "Bass": (0.0, 0.0),
    "Keys": (0.28, 0.18),
    "Pad": (0.45, 0.10),
    "Pluck": (0.32, 0.40),
}

# ── Harmony: Fm9 | Dbmaj9 | Bbm9 | C7sus4 C7b9, two bars each ─────────────

# (bass root, upper voicing) per bar; the voicings move by step.
PROGRESSION: list[tuple[int, list[int]]] = [
    (41, [56, 60, 63, 67]),  # Fm9      Ab C Eb G
    (41, [56, 60, 63, 67]),
    (37, [53, 56, 60, 63]),  # Dbmaj9   F Ab C Eb
    (37, [53, 56, 60, 63]),
    (34, [53, 56, 60, 61]),  # Bbm9     F Ab C Db
    (34, [53, 56, 60, 61]),
    (36, [55, 58, 60, 65]),  # C7sus4   G Bb C F
    (36, [52, 55, 58, 61]),  # C7b9     E G Bb Db
]


def note(pitch: int, start: float, dur: float, vel: float, **extra: Any) -> dict[str, Any]:
    return {
        "pitch": pitch,
        "start_time": round(start, 4),
        "duration": dur,
        "velocity": max(1, min(127, int(vel))),
        **extra,
    }


def human(vel: float, spread: float = 8) -> float:
    return vel + rng.uniform(-spread, spread)


# ── Parts ─────────────────────────────────────────────────────────────────


def bass_part(bars: int = 8) -> list[dict[str, Any]]:
    notes: list[Note] = []
    for bar in range(bars):
        root, _ = PROGRESSION[bar % 8]
        t = bar * BAR
        second = bar % 2 == 1
        # offbeat house bass, octave pop on the "and" of 3, a pickup into the next chord
        hits = [(0.5, 0), (1.5, 0), (2.5, 12), (3.5, 0)]
        if second:
            hits = [(0.5, 0), (1.25, 0), (1.5, 12), (2.5, 0), (3.0, 7), (3.5, 10)]
        for pos, interval in hits:
            notes.append(note(root + interval, t + pos, 0.38, human(108 if pos == 0.5 else 96)))
    return notes


def keys_stabs(bars: int = 8) -> list[dict[str, Any]]:
    notes: list[Note] = []
    rhythm_a = [(0.0, 0.5), (0.75, 0.25), (1.5, 0.5), (2.75, 0.25), (3.5, 0.4)]
    rhythm_b = [(0.5, 0.25), (1.25, 0.5), (2.0, 0.25), (2.75, 0.5), (3.5, 0.25)]
    for bar in range(bars):
        _, chord = PROGRESSION[bar % 8]
        t = bar * BAR
        for pos, dur in rhythm_a if bar % 2 == 0 else rhythm_b:
            accent = 100 if pos in (0.0, 0.75, 2.75) else 84
            for i, pitch in enumerate(chord):
                # roll the chord a hair, like a player would
                notes.append(note(pitch, t + pos + i * 0.008, dur, human(accent - i * 3, 6)))
    return notes


def sustained(bars: int, octave: int = 0, vel: float = 80) -> list[dict[str, Any]]:
    notes: list[Note] = []
    for bar in range(0, bars, 2):
        _, chord = PROGRESSION[bar % 8]
        t = bar * BAR
        if bar % 8 == 6:  # sus then b9: one bar each
            for b in (6, 7):
                _, ch = PROGRESSION[b]
                for p in ch:
                    notes.append(note(p + octave, (bar + b - 6) * BAR, BAR, human(vel, 4)))
            continue
        for p in chord:
            notes.append(note(p + octave, t, 2 * BAR, human(vel, 4)))
    return notes


def pluck_hook(bars: int = 8) -> list[dict[str, Any]]:
    """A call-and-response hook on chord tones, an octave up."""
    call = [(0.0, 3), (0.75, 2), (1.5, 3), (2.0, 1), (2.75, 2), (3.5, 0)]
    answer = [(0.5, 1), (1.0, 2), (1.75, 0), (2.5, 1), (3.0, 3)]
    notes: list[Note] = []
    for bar in range(bars):
        _, chord = PROGRESSION[bar % 8]
        t = bar * BAR
        for pos, idx in call if bar % 2 == 0 else answer:
            notes.append(
                note(
                    chord[idx] + 12,
                    t + pos,
                    0.3,
                    human(92 if pos % 1 == 0 else 78),
                    probability=1.0,
                )
            )
    return notes


def drum_parts(pads: dict[str, int]) -> dict[str, list[dict[str, Any]]]:
    kick, clap, snare = pads["kick"], pads["clap"], pads["snare"]
    ch, oh, rim, crash = pads["closed"], pads["open"], pads["rim"], pads["crash"]
    swing = 0.035  # late 16ths: the shuffle

    def hats(t: float, loud: float) -> list[dict[str, Any]]:
        out: list[Note] = []
        for beat in range(4):
            out.append(note(oh, t + beat + 0.5, 0.25, human(84 * loud, 6)))
            out.append(note(ch, t + beat + 0.25 + swing, 0.1, human(58 * loud, 10)))
            out.append(note(ch, t + beat + 0.75 + swing, 0.1, human(66 * loud, 10)))
        return out

    full: list[Note] = []
    intro: list[Note] = []
    build: list[Note] = []
    for bar in range(8):
        t = bar * BAR
        for beat in range(4):
            full.append(note(kick, t + beat, 0.25, 120))
            intro.append(note(kick, t + beat, 0.25, 116))
        for beat in (1, 3):
            full.append(note(clap, t + beat, 0.25, human(104, 5)))
        full += hats(t, 1.0)
        intro += hats(t, 0.8) if bar >= 4 else []
        if bar % 2 == 1:
            full.append(note(rim, t + 2.75, 0.1, human(76)))
            full.append(note(rim, t + 3.25, 0.1, human(64)))
        if bar == 7:  # fill into the next phrase
            for s in (3.0, 3.25, 3.5, 3.75):
                full.append(note(snare, t + s, 0.1, 70 + (s - 3) * 60))
    full.append(note(crash, 0.0, 1.0, 100))

    # Build: four bars of kick, then a snare roll that doubles in speed and swells
    for bar in range(8):
        t = bar * BAR
        if bar < 4:
            for beat in range(4):
                build.append(note(kick, t + beat, 0.25, 112))
            build += hats(t, 0.7)
            continue
        step = 1.0 if bar == 4 else 0.5 if bar == 5 else 0.25
        pos = 0.0
        while pos < BAR - (0.5 if bar == 7 else 0):  # half a beat of silence before the drop
            progress = (bar - 4 + pos / BAR) / 4
            build.append(note(snare, t + pos, 0.1, 50 + 75 * progress))
            if bar == 4 or (bar == 5 and pos % 1 == 0):
                build.append(note(kick, t + pos, 0.25, 110))
            pos += step
    return {"full": full, "intro": intro, "build": build}


# ── Plumbing ──────────────────────────────────────────────────────────────


def step(label: str, command: C, params: dict[str, Any] | None = None) -> Any:
    result = send(command, params or {})
    print(f"  {label}")
    return result


def wait_for_live(timeout: float = 30.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            send(C.GET_CAPABILITIES)
            return
        except Exception:
            time.sleep(0.5)
    raise SystemExit("Live did not come back after starting a new set")


def find_uri(name: str) -> str:
    result = send(C.SEARCH_BROWSER, {"query": name, "limit": 20})
    items: list[dict[str, Any]] = result.get("results") or []
    for item in items:
        if str(item.get("name", "")).rsplit(".", 1)[0] == name:
            return str(item["uri"])
    raise SystemExit(f"'{name}' isn't in this Live's library")


def drum_map(track: int) -> dict[str, int]:
    pads = send(C.GET_DRUM_PADS, {"track_index": track, "device_index": 0})["drum_pads"]
    named = {p["note"]: p["name"].lower() for p in pads if p.get("has_chains")}

    def pick(*words: str, fallback: int) -> int:
        for w in words:
            for n, name in sorted(named.items()):
                if w in name:
                    return n
        return fallback

    return {
        "kick": pick("kick", "bd", fallback=36),
        "snare": pick("snare", "sd", fallback=38),
        "clap": pick("clap", fallback=39),
        "closed": pick("closed", "hihat", "hh", "hat", fallback=42),
        "open": pick("open", "oh", fallback=46),
        "rim": pick("rim", "perc", "cowbell", fallback=37),
        "crash": pick("crash", "cymbal", "ride", fallback=49),
    }


def param_index(track: int, device: int, *names: str) -> tuple[int, float, float]:
    params = send(C.GET_DEVICE_PARAMETERS, {"track_index": track, "device_index": device})
    for want in names:
        for p in params["parameters"]:
            if p["name"].lower() == want.lower():
                return p["index"], p["min"], p["max"]
    raise SystemExit(f"no parameter {names} on device {device} of track {track}")


def clip(track: int, slot: int, name: str, bars: int, notes: list[dict[str, Any]]) -> None:
    send(C.CREATE_CLIP, {"track_index": track, "clip_index": slot, "length": bars * BAR})
    send(C.SET_CLIP_NAME, {"track_index": track, "clip_index": slot, "name": name})
    send(C.ADD_NOTES_EXTENDED, {"track_index": track, "clip_index": slot, "notes": notes})


# ── Build ─────────────────────────────────────────────────────────────────


def main() -> None:
    started = time.time()
    if "--new" in sys.argv:
        print("New set")
        send(C.NEW_LIVE_SET)  # refused if the open set has unsaved changes
        time.sleep(2.0)
        wait_for_live()

    session = send(C.GET_SESSION_INFO)
    empty = [
        i
        for i in range(session["track_count"])
        if not (info := send(C.GET_TRACK_INFO, {"track_index": i}))["devices"]
        and not any(slot["has_clip"] for slot in info["clip_slots"])
    ]
    send(C.SET_TEMPO, {"tempo": BPM})
    send(C.SET_SCALE, {"root_note": 5, "scale_name": "Minor"})
    print(f"Tempo {BPM:g}, F minor")

    print("Instruments")
    tracks: dict[str, int] = {}
    for name, preset in SOUNDS.items():
        index = send(C.CREATE_MIDI_TRACK, {"index": -1})["index"]
        tracks[name] = index
        send(C.SET_TRACK_NAME, {"track_index": index, "name": name})
        send(C.SET_TRACK_COLOR, {"track_index": index, "color": COLORS[name]})
        send(C.LOAD_BROWSER_ITEM, {"track_index": index, "item_uri": find_uri(preset)})
        print(f"  {name}: {preset}")

    # Remove empty tracks (the template's), last first so indices hold
    for i in reversed(empty):
        send(C.DELETE_TRACK, {"track_index": i})
    tracks = {name: i - len(empty) for name, i in tracks.items()}

    # A filter on the pad and keys, for sweeps
    for name in ("Pad", "Keys"):
        send(C.INSERT_DEVICE, {"track_index": tracks[name], "device_name": "Auto Filter"})

    returns = send(C.GET_RETURN_TRACKS)["return_tracks"]
    print("Mix: " + ", ".join(r["name"] for r in returns) + " returns")
    for name, i in tracks.items():
        send(C.SET_TRACK_VOLUME, {"track_index": i, "value": VOLUMES[name]})
        for s, amount in enumerate(SENDS[name][: len(returns)]):
            send(C.SET_TRACK_SEND, {"track_index": i, "send_index": s, "value": amount})

    print("Parts")
    d, b, k, p, pl = (tracks[n] for n in ("Drums", "Bass", "Keys", "Pad", "Pluck"))
    drums = drum_parts(drum_map(d))
    clip(d, 0, "Groove", 8, drums["full"])
    clip(d, 1, "Intro beat", 8, drums["intro"])
    clip(d, 2, "Build", 8, drums["build"])
    clip(b, 0, "Bassline", 8, bass_part())
    clip(k, 0, "Stabs", 8, keys_stabs())
    clip(k, 1, "Breakdown chords", 16, sustained(16, vel=72))
    clip(p, 0, "Pad", 8, sustained(8, octave=-12, vel=70))
    clip(p, 1, "Pad rise", 16, sustained(16, octave=-12, vel=70))
    clip(pl, 0, "Hook", 8, pluck_hook())
    print("  9 clips, " + f"{sum(len(v) for v in drums.values())} drum hits")

    # Filter sweeps as clip automation: the intro pad opens over 16 bars;
    # the breakdown keys close, then open into the drop.
    for track, slot, points in (
        (p, 1, [(0, 0.25), (48, 0.55), (64, 1.0)]),
        (k, 1, [(0, 0.8), (24, 0.35), (40, 0.35), (64, 1.0)]),
    ):
        device = 1  # instrument, then Auto Filter
        idx, lo, hi = param_index(track, device, "Frequency", "Filter Freq", "Freq")
        send(
            C.SET_CLIP_ENVELOPE,
            {
                "track_index": track,
                "clip_index": slot,
                "device_index": device,
                "parameter_index": idx,
                "points": [{"time": t, "value": lo + v * (hi - lo)} for t, v in points],
            },
        )
    print("  filter sweeps automated")

    print("Arrangement")
    # (section, start bar, [(track, slot, repeats)])
    layout = [
        ("Intro", 0, [(d, 1, 2), (p, 1, 1)]),
        ("Groove", 16, [(d, 0, 2), (b, 0, 2), (k, 0, 2), (p, 0, 2)]),
        ("Breakdown", 32, [(k, 1, 1), (pl, 0, 2), (p, 0, 2)]),
        ("Build", 40, [(d, 2, 1)]),
        ("Drop", 48, [(d, 0, 4), (b, 0, 4), (k, 0, 4), (pl, 0, 4), (p, 0, 4)]),
        ("Outro", 80, [(d, 1, 2), (b, 0, 1), (pl, 0, 1), (p, 0, 2)]),
    ]
    placed = 0
    existing = {(c["name"], c["time"]) for c in send(C.GET_CUE_POINTS).get("cue_points", [])}
    for section, bar, parts in layout:
        if (section, bar * BAR) not in existing:  # rerunning doesn't double them
            send(C.CREATE_LOCATOR, {"time": bar * BAR, "name": section})
        for track, slot, repeats in parts:
            length = 16 if (track, slot) in ((p, 1), (k, 1)) else 8
            for r in range(repeats):
                send(
                    C.DUPLICATE_SESSION_CLIP_TO_ARRANGEMENT,
                    {
                        "track_index": track,
                        "clip_index": slot,
                        "destination_time": (bar + r * length) * BAR,
                    },
                )
                placed += 1
        print(f"  bar {bar + 1:>3}  {section}")
    end = 96 * BAR
    print(f"  {placed} clips, 96 bars ({end / BPM:.1f} min)")

    send(C.SWITCH_TO_ARRANGEMENT_VIEW)
    send(C.BACK_TO_ARRANGEMENT)
    send(C.START_PLAYBACK, {"position": 0.0})
    print(f"\nBuilt in {time.time() - started:.0f} s. Playing from bar 1.")


if __name__ == "__main__":
    main()
