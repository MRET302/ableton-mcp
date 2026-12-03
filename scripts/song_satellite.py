"""Satellite Disco: a French-house track built in the running Live.

  just song             # build into the open set (clears this script's earlier build)

124 BPM, G dorian. A chopped disco-chord loop that pumps against the kick
(a sidechained Compressor) and opens through a resonant filter, an octave
disco bass, a robot-voiced lead with a sung-like hook, brass stabs, a vocal
pad in the break, and a swung disco groove from Live's groove pool. Teardown
sits on the master to measure the result.

Chords, one bar each: Gm9 | C9 | Ebmaj9 | D7#9 (i, IV, bVI, V: the dorian IV
is major, which gives the hook its E natural).
"""

from __future__ import annotations

import logging
import sys
import time
from typing import Any, cast

sys.path.insert(0, ".")
logging.disable(logging.CRITICAL)

from MCP_Server.commands import CommandName as C
from MCP_Server.connection import AbletonError, send
from MCP_Server.tools.devices import set_device_parameter_display
from scripts.demo_song import Note, drum_map, find_uri, human, note, param_index

BPM = 124.0
BAR = 4.0
TEARDOWN_URI = "query:Plugins#VST3:David:Teardown"
TEARDOWN_TAG = 1

SOUNDS = {
    "Drums": "909 Core Kit",
    "Bass": "Seventy Two Bass",
    "Chops": "Funkadelik Stabz",
    "Robot": "Robot Lead",
    "Brass": "Vanguard Brass",
    "Vox": "Synth Vox Ai",
}
COLORS = {
    "Drums": 0xE8E8E8,
    "Bass": 0xFF2D55,
    "Chops": 0xFFD60A,
    "Robot": 0x64D2FF,
    "Brass": 0xFF9F0A,
    "Vox": 0xBF5AF2,
}
VOLUMES = {"Drums": 0.85, "Bass": 0.80, "Chops": 0.74, "Robot": 0.66, "Brass": 0.60, "Vox": 0.50}
SENDS = {  # (reverb, delay)
    "Drums": (0.04, 0.0),
    "Bass": (0.0, 0.0),
    "Chops": (0.12, 0.08),
    "Robot": (0.22, 0.30),
    "Brass": (0.18, 0.06),
    "Vox": (0.40, 0.12),
}
PUMPED = ("Bass", "Chops", "Brass", "Vox")

# Sung vocals rendered by CHIMERA (scripts/satellite_vocals.py): audio tracks
VOCALS = {"Vox Robot": 0x30D158, "Vox Human": 0x8E8E93}
VOCAL_VOLUMES = {"Vox Robot": 0.62, "Vox Human": 0.42}
VOCAL_SENDS = {"Vox Robot": (0.18, 0.22), "Vox Human": (0.25, 0.10)}

# (bass root, chord voicing) per bar
PROGRESSION: list[tuple[int, list[int]]] = [
    (43, [58, 62, 65, 69]),  # Gm9    Bb D F A
    (36, [58, 62, 64, 67]),  # C9     Bb D E G
    (39, [58, 62, 65, 67]),  # Ebmaj9 Bb D F G
    (38, [54, 60, 65, 69]),  # D7#9   F# C F A
]

# The hook: (bar, beat, pitch, length). G4=67 A4=69 Bb4=70 C5=72 D5=74
# Eb5=75 E5=76 F5=77 F#5=78 G5=79
HOOK: list[tuple[int, float, int, float]] = [
    (0, 0.0, 74, 0.4), (0, 0.5, 74, 0.2), (0, 0.75, 72, 0.2), (0, 1.0, 70, 0.45),
    (0, 1.5, 69, 0.2), (0, 1.75, 67, 1.1),
    (1, 1.0, 67, 0.2), (1, 1.25, 70, 0.2), (1, 1.5, 72, 0.25), (1, 2.0, 76, 0.45),
    (1, 2.5, 74, 0.2), (1, 2.75, 72, 0.9),
    (2, 0.0, 70, 0.4), (2, 0.5, 74, 0.2), (2, 0.75, 75, 0.2), (2, 1.0, 77, 0.45),
    (2, 1.5, 79, 0.45), (2, 2.0, 77, 0.2), (2, 2.25, 74, 0.2), (2, 2.5, 70, 1.2),
    (3, 0.0, 69, 0.2), (3, 0.25, 72, 0.2), (3, 0.5, 78, 0.45), (3, 1.0, 77, 0.2),
    (3, 1.25, 74, 0.2), (3, 1.5, 72, 0.45), (3, 2.0, 69, 1.6),
]  # fmt: skip

# An answer phrase for the break: higher, sparser
ANSWER: list[tuple[int, float, int, float]] = [
    (0, 0.5, 79, 0.45), (0, 1.0, 77, 0.2), (0, 1.25, 74, 1.5),
    (1, 0.5, 76, 0.45), (1, 1.0, 74, 0.2), (1, 1.25, 72, 1.5),
    (2, 0.5, 75, 0.45), (2, 1.0, 74, 0.2), (2, 1.25, 70, 1.5),
    (3, 0.0, 72, 0.3), (3, 0.5, 74, 0.3), (3, 1.0, 78, 0.3), (3, 1.5, 81, 1.8),
]  # fmt: skip


# ── Parts ─────────────────────────────────────────────────────────────────


def chord_of(bar: int) -> tuple[int, list[int]]:
    return PROGRESSION[bar % 4]


def chops(bars: int) -> list[Note]:
    """The chopped disco loop: syncopated 16th stabs, accents on the offbeats."""
    a = [(0.0, 0.3, 104), (0.75, 0.2, 88), (1.5, 0.3, 100), (2.25, 0.2, 84), (2.5, 0.3, 98),
         (3.25, 0.2, 86), (3.5, 0.4, 102)]  # fmt: skip
    b = [(0.0, 0.3, 104), (0.5, 0.2, 86), (1.0, 0.2, 84), (1.5, 0.3, 100), (2.5, 0.3, 98),
         (2.75, 0.2, 84), (3.5, 0.4, 102)]  # fmt: skip
    notes: list[Note] = []
    for bar in range(bars):
        _, chord = chord_of(bar)
        for pos, dur, vel in a if bar % 2 == 0 else b:
            for p in chord:
                notes.append(note(p, bar * BAR + pos, dur, human(vel, 5)))
    return notes


def bass(bars: int) -> list[Note]:
    """Disco octaves with funk passing notes."""
    line = [(0.0, 0, 0.3), (0.5, 12, 0.2), (1.0, 0, 0.2), (1.5, 12, 0.2), (1.75, 10, 0.15),
            (2.0, 0, 0.3), (2.5, 12, 0.2), (3.0, 7, 0.2), (3.25, 0, 0.15), (3.5, 12, 0.2)]  # fmt: skip
    notes: list[Note] = []
    for bar in range(bars):
        root, _ = chord_of(bar)
        for pos, interval, dur in line:
            vel = 112 if pos % 1 == 0 else 92
            notes.append(note(root + interval, bar * BAR + pos, dur, human(vel, 6)))
        if bar % 4 == 3:  # walk up into the next phrase
            next_root, _ = chord_of(bar + 1)
            notes.append(note(next_root - 1, bar * BAR + 3.75, 0.2, 100))
    return notes


def phrase(bars: int, cells: list[tuple[int, float, int, float]]) -> list[Note]:
    notes: list[Note] = []
    for rep in range(0, bars, 4):
        for bar, beat, pitch, dur in cells:
            if rep + bar < bars:
                notes.append(note(pitch, (rep + bar) * BAR + beat, dur, human(100, 6)))
    return notes


def brass(bars: int) -> list[Note]:
    """Disco horn hits: a push into each bar and a fall-off on the last."""
    notes: list[Note] = []
    for bar in range(bars):
        _, chord = chord_of(bar)
        hits = [(0.0, 0.35, 108), (1.75, 0.2, 96)] if bar % 2 == 0 else [(2.75, 0.5, 104)]
        for pos, dur, vel in hits:
            for p in chord:
                notes.append(note(p + 12, bar * BAR + pos, dur, human(vel, 4)))
    return notes


def pad(bars: int) -> list[Note]:
    notes: list[Note] = []
    for bar in range(bars):
        _, chord = chord_of(bar)
        for p in chord:
            notes.append(note(p, bar * BAR, BAR, human(78, 3)))
    return notes


def drums(pads: dict[str, int]) -> dict[str, list[Note]]:
    kick, clap, snare = pads["kick"], pads["clap"], pads["snare"]
    ch, oh, crash = pads["closed"], pads["open"], pads["crash"]
    full: list[Note] = []
    kick_only: list[Note] = []
    build: list[Note] = []
    for bar in range(8):
        t = bar * BAR
        for beat in range(4):
            full.append(note(kick, t + beat, 0.25, 122))
            kick_only.append(note(kick, t + beat, 0.25, 118))
            full.append(note(oh, t + beat + 0.5, 0.3, human(90, 5)))
            for sixteenth in (0.25, 0.75):
                full.append(note(ch, t + beat + sixteenth, 0.1, human(62, 10)))
        for beat in (1, 3):
            full.append(note(clap, t + beat, 0.25, human(106, 4)))
            full.append(note(snare, t + beat, 0.2, human(72, 4)))  # layered under the clap
        if bar == 7:
            for s, v in ((3.0, 80), (3.25, 92), (3.5, 104), (3.75, 116)):
                full.append(note(snare, t + s, 0.1, v))
    full.append(note(crash, 0.0, 1.0, 104))
    for bar in range(8):  # the build: kick, then a snare roll that tightens
        t = bar * BAR
        step = 1.0 if bar < 2 else 0.5 if bar < 4 else 0.25 if bar < 6 else 0.125
        pos = 0.0
        while pos < BAR - (1.0 if bar == 7 else 0):
            progress = (bar + pos / BAR) / 8
            build.append(note(snare, t + pos, 0.08, 40 + 85 * progress))
            pos += step
        if bar < 7:
            for beat in range(4):
                build.append(note(kick, t + beat, 0.25, 112))
    return {"full": full, "kick": kick_only, "build": build}


# ── Plumbing ──────────────────────────────────────────────────────────────


def clip(track: int, slot: int, name: str, bars: int, notes: list[Note]) -> None:
    send(C.CREATE_CLIP, {"track_index": track, "clip_index": slot, "length": bars * BAR})
    send(C.SET_CLIP_NAME, {"track_index": track, "clip_index": slot, "name": name})
    send(C.ADD_NOTES_EXTENDED, {"track_index": track, "clip_index": slot, "notes": notes})


def automate(
    track: int, slot: int, device: int, names: tuple[str, ...], points: list[tuple[float, float]]
) -> None:
    """Clip automation on a device parameter, values given 0-1 of its range."""
    idx, lo, hi = param_index(track, device, *names)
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


def set_params(
    track: int, device: int, values: dict[str, float], track_type: str = "track"
) -> None:
    for name, value in values.items():
        try:
            send(
                C.SET_DEVICE_PARAMETER_BY_NAME,
                {
                    "track_index": track,
                    "device_index": device,
                    "parameter_name": name,
                    "value": value,
                    "track_type": track_type,
                },
            )
        except AbletonError as e:
            print(f"    ({name}: {e})")


def set_display(track: int, device: int, values: dict[str, str], track_type: str = "track") -> None:
    """Set parameters by the value Live displays ("-30 dB", "120 ms")."""
    for name, target in values.items():
        try:
            set_device_parameter_display(
                cast(Any, None), track, device, name, target, track_type=cast(Any, track_type)
            )
        except Exception as e:
            print(f"    ({name} -> {target}: {e})")


def tag_teardown(tag: int) -> None:
    """Set the Tag of the master's Teardown, so its JSON file can be told apart."""
    for index in range(8):
        try:
            dev = send(
                C.GET_DEVICE_PARAMETERS,
                {"track_index": 0, "device_index": index, "track_type": "master"},
            )
        except AbletonError:
            return
        if not str(dev["device_name"]).startswith("Teardown"):
            continue
        for p in dev["parameters"]:
            if p["name"] == "Tag":
                # Exposed either 0-1 (for 0-32) or 0-32 directly
                value = tag / 32 if p["max"] <= 1.0 else float(tag)
                send(
                    C.SET_DEVICE_PARAMETER,
                    {
                        "track_index": 0,
                        "device_index": index,
                        "parameter_index": p["index"],
                        "value": value,
                        "track_type": "master",
                    },
                )
        return


def device_names(track: int) -> list[str]:
    return [d["name"] for d in send(C.GET_TRACK_INFO, {"track_index": track})["devices"]]


def master_devices() -> list[str]:
    names: list[str] = []
    while True:
        try:
            dev = send(
                C.GET_DEVICE_PARAMETERS,
                {"track_index": 0, "device_index": len(names), "track_type": "master"},
            )
        except AbletonError:
            return names
        names.append(str(dev["device_name"]))


def clear_previous_build() -> None:
    """Remove tracks and locators left by an earlier run of this script, or the
    house demo, so a rerun starts clean. Tracks with other names are kept."""
    ours = set(SOUNDS) | set(VOCALS) | {"Keys", "Pad", "Pluck"}
    # Live keeps at least one track; an empty one at the end lets all of ours
    # go (it is removed later with the other empty tracks)
    send(C.CREATE_MIDI_TRACK, {"index": -1})
    info = send(C.GET_SESSION_INFO)
    for i in reversed(range(info["track_count"])):
        if send(C.GET_TRACK_INFO, {"track_index": i})["name"] in ours:
            send(C.DELETE_TRACK, {"track_index": i})
    master = master_devices()
    for index in reversed(range(len(master))):
        if master[index] == "Limiter" or master[index].startswith("Teardown"):
            send(C.DELETE_DEVICE, {"track_index": 0, "device_index": index, "track_type": "master"})
    for cue in send(C.GET_CUE_POINTS).get("cue_points", []):
        try:
            send(C.DELETE_LOCATOR, {"time": cue["time"]})
        except AbletonError:
            break  # an older Remote Script without delete_locator: leave them


# ── Build ─────────────────────────────────────────────────────────────────


def main() -> None:
    started = time.time()
    send(C.STOP_PLAYBACK)
    clear_previous_build()
    send(C.SET_TEMPO, {"tempo": BPM})
    send(C.SET_SCALE, {"root_note": 7, "scale_name": "Dorian"})
    print(f"Tempo {BPM:g}, G dorian")

    print("Instruments")
    leftovers = [
        i
        for i in range(send(C.GET_SESSION_INFO)["track_count"])
        if not (info := send(C.GET_TRACK_INFO, {"track_index": i}))["devices"]
        and not any(s["has_clip"] for s in info["clip_slots"])
    ]
    tracks: dict[str, int] = {}
    for name, preset in SOUNDS.items():
        index = send(C.CREATE_MIDI_TRACK, {"index": -1})["index"]
        tracks[name] = index
        send(C.SET_TRACK_NAME, {"track_index": index, "name": name})
        send(C.SET_TRACK_COLOR, {"track_index": index, "color": COLORS[name]})
        send(C.LOAD_BROWSER_ITEM, {"track_index": index, "item_uri": find_uri(preset)})
        print(f"  {name}: {preset}")
    for name, color in VOCALS.items():
        index = send(C.CREATE_AUDIO_TRACK, {"index": -1})["index"]
        tracks[name] = index
        send(C.SET_TRACK_NAME, {"track_index": index, "name": name})
        send(C.SET_TRACK_COLOR, {"track_index": index, "color": color})
    print(f"  {', '.join(VOCALS)}: CHIMERA vocals (audio)")
    for i in reversed(leftovers):
        send(C.DELETE_TRACK, {"track_index": i})
    tracks = {n: i - len(leftovers) for n, i in tracks.items()}
    d, b, ch, rb, br, vx = (tracks[n] for n in SOUNDS)
    vr, vh = tracks["Vox Robot"], tracks["Vox Human"]

    print("Effects")
    # The chops: resonant low-pass for the sweeps, then a phaser
    send(C.INSERT_DEVICE, {"track_index": ch, "device_name": "Auto Filter"})
    send(C.INSERT_DEVICE, {"track_index": ch, "device_name": "Phaser-Flanger"})
    filt = device_names(ch).index("Auto Filter")
    set_params(ch, filt, {"Resonance": 0.45})
    # A fully wet phaser left the chops out of phase (Teardown: correlation -0.15)
    set_display(ch, device_names(ch).index("Phaser-Flanger"), {"Dry/Wet": "30 %"})
    # The robot: chorus and a little bit-crush
    send(C.INSERT_DEVICE, {"track_index": rb, "device_name": "Chorus-Ensemble"})
    send(C.INSERT_DEVICE, {"track_index": rb, "device_name": "Redux"})
    # Bass grit
    send(C.INSERT_DEVICE, {"track_index": b, "device_name": "Saturator"})
    print("  chops: Auto Filter, Phaser-Flanger; robot: Chorus-Ensemble, Redux; bass: Saturator")

    # Pumping: a Compressor on each pumped track, keyed by the drums
    pumping = 0
    for name in PUMPED:
        t = tracks[name]
        send(C.INSERT_DEVICE, {"track_index": t, "device_name": "Compressor"})
        comp = len(device_names(t)) - 1
        try:
            sc = send(
                C.SET_DEVICE_SIDECHAIN,
                {"track_index": t, "device_index": comp, "source": "Drums"},
            )
            kick_channel = next(
                (
                    c
                    for c in sc["available_channels"]
                    if "bass drum" in c.lower() or "kick" in c.lower()
                ),
                None,
            )
            if kick_channel:
                send(
                    C.SET_DEVICE_SIDECHAIN,
                    {
                        "track_index": t,
                        "device_index": comp,
                        "source": "Drums",
                        "channel": kick_channel,
                    },
                )
            set_params(t, comp, {"S/C On": 1.0})
            set_display(
                t,
                comp,
                {
                    "Threshold": "-32 dB",
                    "Ratio": "8.00 : 1",
                    "Attack": "0.10 ms",
                    "Release": "140 ms",
                },
            )
            pumping += 1
        except AbletonError as e:
            print(f"  sidechain unavailable ({e}); {name} keeps a plain compressor")
            break
    if pumping:
        print(f"  {pumping} tracks pump against the kick")

    # Teardown on the master, after a limiter, measuring the final mix
    send(C.INSERT_DEVICE, {"track_index": 0, "device_name": "Limiter", "track_type": "master"})
    # Drive the limiter: the mix sat near -17 LUFS (Teardown), quiet for a club track
    set_display(0, master_devices().index("Limiter"), {"Input Gain": "6.0 dB"}, track_type="master")
    try:
        send(
            C.LOAD_BROWSER_ITEM,
            {"track_index": 0, "item_uri": TEARDOWN_URI, "track_type": "master"},
        )
        tag_teardown(TEARDOWN_TAG)
        print(f"  master: Limiter, Teardown (tag {TEARDOWN_TAG})")
    except AbletonError as e:
        print(f"  Teardown didn't load: {e}")

    # The robot voice: chorus, a little phaser, presence, warmth
    for dev in ("Chorus-Ensemble", "Phaser-Flanger", "EQ Three", "Saturator"):
        send(C.INSERT_DEVICE, {"track_index": vr, "device_name": dev})
    names = device_names(vr)
    set_display(vr, names.index("Phaser-Flanger"), {"Dry/Wet": "28 %"})
    set_display(vr, names.index("EQ Three"), {"GainHi": "3.0 dB", "GainLo": "-6.0 dB"})
    set_display(vr, names.index("Saturator"), {"Drive": "4.0 dB"})
    send(C.INSERT_DEVICE, {"track_index": vh, "device_name": "Chorus-Ensemble"})
    print("  vox robot: Chorus-Ensemble, Phaser-Flanger 28%, EQ Three, Saturator")

    returns = send(C.GET_RETURN_TRACKS)["return_tracks"]
    volumes = {**VOLUMES, **VOCAL_VOLUMES}
    sends = {**SENDS, **VOCAL_SENDS}
    for name, i in tracks.items():
        send(C.SET_TRACK_VOLUME, {"track_index": i, "value": volumes[name]})
        for s, amount in enumerate(sends[name][: len(returns)]):
            send(C.SET_TRACK_SEND, {"track_index": i, "send_index": s, "value": amount})

    print("Parts")
    dr = drums(drum_map(d))
    clip(d, 0, "Disco beat", 8, dr["full"])
    clip(d, 1, "Four on the floor", 8, dr["kick"])
    clip(d, 2, "Build", 8, dr["build"])
    clip(b, 0, "Octaves", 8, bass(8))
    clip(ch, 0, "Chops", 8, chops(8))
    clip(ch, 1, "Chops: filter opens", 16, chops(16))
    clip(ch, 2, "Chops: underwater", 16, chops(16))
    clip(ch, 3, "Chops: filter closes", 16, chops(16))
    clip(rb, 0, "Hook", 8, phrase(8, HOOK))
    clip(rb, 1, "Answer", 8, phrase(8, ANSWER))
    clip(br, 0, "Stabs", 8, brass(8))
    clip(vx, 0, "Choir", 16, pad(16))

    # The French-house filter moves, as clip automation on the Auto Filter
    freq = ("Frequency", "Filter Freq", "Freq")
    automate(ch, 1, filt, freq, [(0, 0.42), (32, 0.6), (60, 0.88), (64, 1.0)])
    automate(ch, 2, filt, freq, [(0, 0.7), (8, 0.5), (40, 0.5), (56, 0.8), (64, 1.0)])
    automate(ch, 3, filt, freq, [(0, 1.0), (32, 0.7), (64, 0.4)])
    print("  12 clips; filter sweeps on the chops")

    # A disco swing from Live's groove pool on drums, bass and chops
    try:
        groove = find_uri("Disco Light Swing 16ths")
        send(C.LOAD_BROWSER_ITEM, {"track_index": d, "item_uri": groove})
        grooves = send(C.GET_GROOVES)["grooves"]
        gi = next(g["index"] for g in grooves if g["name"].startswith("Disco Light Swing"))
        for t, slots in ((d, (0, 2)), (b, (0,)), (ch, (0, 1, 2, 3))):
            for slot in slots:
                send(C.SET_CLIP_GROOVE, {"track_index": t, "clip_index": slot, "groove_index": gi})
        send(C.SET_GROOVE_AMOUNT, {"amount": 0.7})
        print("  groove: Disco Light Swing 16ths at 70%")
    except (AbletonError, StopIteration, SystemExit) as e:
        print(f"  no groove ({e})")

    # The vocals: render if needed, load unwarped (they're rendered at 124 BPM)
    from scripts.satellite_vocals import LEAD_IN, OUT_DIR
    from scripts.satellite_vocals import main as render_vocals

    takes = {n: OUT_DIR / f"{n}.wav" for n in ("vox_robot", "vox_human", "vox_answer")}
    if not all(p.exists() for p in takes.values()):
        render_vocals()
    for track, slot, take in ((vr, 0, "vox_robot"), (vr, 1, "vox_answer"), (vh, 0, "vox_human")):
        send(
            C.CREATE_AUDIO_CLIP,
            {"track_index": track, "clip_index": slot, "path": str(takes[take])},
        )
        send(C.SET_CLIP_WARPING, {"track_index": track, "clip_index": slot, "warping": False})
    print("  vocals: verse A+B (robot, human double), break answer")

    print("Arrangement")
    long_clips = {(ch, 1), (ch, 2), (ch, 3), (vx, 0)}
    layout = [
        ("Intro", 0, [(ch, 1, 1), (d, 1, 1, 8)]),
        ("Groove", 16, [(d, 0, 2), (b, 0, 2), (ch, 0, 2)]),
        ("Robot", 32, [(d, 0, 2), (b, 0, 2), (ch, 0, 2)]),
        ("Break", 48, [(ch, 2, 1), (vx, 0, 1)]),
        ("Build", 56, [(d, 2, 1)]),
        ("Drop", 64, [(d, 0, 4), (b, 0, 4), (ch, 0, 4), (rb, 0, 2, 16), (br, 0, 4)]),
        ("Outro", 96, [(ch, 3, 1), (d, 1, 1), (b, 0, 1)]),
    ]
    placed = 0
    for section, bar, parts in layout:
        send(C.CREATE_LOCATOR, {"time": bar * BAR, "name": section})
        for part in parts:
            track, slot, repeats = part[0], part[1], part[2]
            offset = part[3] if len(part) > 3 else 0
            length = 16 if (track, slot) in long_clips else 8
            for r in range(repeats):
                send(
                    C.DUPLICATE_SESSION_CLIP_TO_ARRANGEMENT,
                    {
                        "track_index": track,
                        "clip_index": slot,
                        "destination_time": (bar + offset + r * length) * BAR,
                    },
                )
                placed += 1
        print(f"  bar {bar + 1:>3}  {section}")
    # Vocals start LEAD_IN early so the consonants land before the beat
    early = LEAD_IN * BPM / 60
    for track, slot, bar in (
        (vr, 0, 32),  # the robot sings both verses where the lead used to
        (vr, 0, 40),
        (vr, 1, 56),  # the answer over the build
        (vr, 0, 64),  # the drop: robot with the human double underneath
        (vr, 0, 72),
        (vh, 0, 64),
        (vh, 0, 72),
    ):
        send(
            C.DUPLICATE_SESSION_CLIP_TO_ARRANGEMENT,
            {"track_index": track, "clip_index": slot, "destination_time": bar * BAR - early},
        )
        placed += 1
    total = 112
    print(f"  {placed} clips, {total} bars ({total * BAR / BPM:.1f} min)")

    send(C.SWITCH_TO_ARRANGEMENT_VIEW)
    send(C.BACK_TO_ARRANGEMENT)
    send(C.START_PLAYBACK, {"position": 0.0})
    print(f"\nBuilt in {time.time() - started:.0f} s. Playing from bar 1.")


if __name__ == "__main__":
    main()
