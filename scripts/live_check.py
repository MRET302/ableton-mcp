"""End-to-end check of the Remote Script against the running Live.

    just live-check

Live must be running this checkout's Remote Script (``just install-remote``,
then restart Live). Open an empty set first: the check adds scratch tracks at
the end of the set, a locator and a master device, and removes them again. It
leaves the playhead at 0 and restores the scale.

Each check prints OK or FAIL with the start of its result; a check marked
``expect_error`` passes when Live refuses with that text. The exit status is
the number of failed checks (0 when all pass).

Unit tests cover the logic against fakes; this covers what only Live can say:
that the API calls exist, take these arguments and do what the tools claim.
"""

from __future__ import annotations

import json
import math
import re
import shutil
import struct
import sys
import tempfile
import time
import wave
from collections.abc import Callable
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from MCP_Server.commands import CommandName as C
from MCP_Server.connection import send
from MCP_Server.events import read_changes
from MCP_Server.live_enums import SlicingStyle

Result = tuple[str, bool, Any]
results: list[Result] = []


def check(name: str, fn: Callable[[], Any], expect_error: str | None = None) -> Any:
    """Run one check, record it and print a line."""
    try:
        value = fn()
    except Exception as e:
        ok = expect_error is not None and expect_error in str(e)
        results.append((name, ok, str(e)))
        print(f"{'OK  ' if ok else 'FAIL'} {name}: {'refused as expected: ' if ok else ''}{e}")
        return None
    ok = expect_error is None
    results.append((name, ok, value))
    note = "" if ok else f"expected an error containing {expect_error!r}, got "
    print(f"{'OK  ' if ok else 'FAIL'} {name}: {note}{json.dumps(value, default=str)[:300]}")
    return value


def expect(name: str, condition: bool, detail: Any) -> None:
    """Record a check on a value already read."""
    results.append((name, condition, detail))
    print(f"{'OK  ' if condition else 'FAIL'} {name}: {json.dumps(detail, default=str)[:300]}")


def tone(path: Path, seconds: float = 2.0, rate: int = 44100) -> None:
    """Write a mono 220 Hz sine WAV."""
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        frames = b"".join(
            struct.pack("<h", int(12000 * math.sin(2 * math.pi * 220 * i / rate)))
            for i in range(int(seconds * rate))
        )
        w.writeframes(frames)


def checkout_version() -> str:
    source = (ROOT / "AbletonMCP_Remote_Script" / "__init__.py").read_text()
    match = re.search(r'^REMOTE_SCRIPT_VERSION = "(.+)"', source, re.MULTILINE)
    return match.group(1) if match else "unknown"


def main() -> int:
    caps = send(C.GET_CAPABILITIES)
    want = checkout_version()
    print(f"Remote Script {caps['version']}, Live {caps.get('live_version')} {caps.get('edition')}")
    if caps["version"] != want:
        print(f"Live runs Remote Script {caps['version']}, this checkout is {want}.")
        print("Run `just install-remote` and restart Live.")
        return 1

    session = send(C.GET_SESSION_INFO)
    n = session["track_count"]
    scale = send(C.GET_SCALE)
    tmp = Path(tempfile.mkdtemp(prefix="live-check-"))
    wav = tmp / "live-check-tone.wav"
    tone(wav)
    master_before = len(send(C.GET_SESSION_INFO)["master_track"].get("devices", []))

    scenes_before = send(C.GET_SCENES)["scene_count"]
    send(C.STOP_PLAYBACK, {})
    read_changes()  # start watching
    try:
        run_checks(n, wav)
        run_production_checks(n)
        run_coverage_checks(n)
    finally:
        send(C.STOP_PLAYBACK, {})
        for i in range(send(C.GET_SESSION_INFO)["track_count"] - 1, n - 1, -1):
            try:
                send(C.DELETE_TRACK, {"track_index": i})
            except Exception as e:
                print("cleanup: could not delete track", i, e)
        master = send(C.GET_SESSION_INFO)["master_track"].get("devices", [])
        for index in range(len(master) - 1, master_before - 1, -1):
            send(C.DELETE_DEVICE, {"track_index": 0, "device_index": index, "track_type": "master"})
        for index in range(send(C.GET_SCENES)["scene_count"] - 1, scenes_before - 1, -1):
            send(C.DELETE_SCENE, {"scene_index": index})
        send(C.SET_SCALE, {"root_note": scale["root_note"], "scale_name": scale["scale_name"]})
        send(C.SET_CURRENT_SONG_TIME, {"time": 0.0})
        shutil.rmtree(tmp, ignore_errors=True)
        after = send(C.GET_SESSION_INFO)["track_count"]
        print(f"track count after cleanup: {after} (was {n})")
    run_set_checks()

    failed = [r for r in results if not r[1]]
    print()
    print(f"{len(results) - len(failed)} ok, {len(failed)} failed")
    for name, _, detail in failed:
        print(f"  FAIL {name}: {str(detail)[:200]}")
    return len(failed)


def run_checks(n: int, wav: Path) -> None:
    send(C.CREATE_MIDI_TRACK, {"index": -1})  # n
    send(C.CREATE_MIDI_TRACK, {"index": -1})  # n+1
    send(C.CREATE_AUDIO_TRACK, {"index": -1})  # n+2

    events = check("events see the new tracks", lambda: read_changes(kinds=["song.tracks"]))
    expect("events: song.tracks reported", bool(events and events["events"]), events)

    # ── Devices ──────────────────────────────────────────────────────────────
    check(
        "insert_device Reverb",
        lambda: send(C.INSERT_DEVICE, {"track_index": n, "device_name": "Reverb"}),
    )
    drift = check(
        "insert_device Drift at 0",
        lambda: send(C.INSERT_DEVICE, {"track_index": n, "device_name": "Drift", "index": 0}),
    )
    expect("Drift reported at 0", bool(drift) and drift["device_index"] == 0, drift)
    check(
        "insert_device EQ Eight (missing on Intro)",
        lambda: send(C.INSERT_DEVICE, {"track_index": n, "device_name": "EQ Eight"}),
        expect_error="not available",
    )
    check(
        "duplicate_device Reverb",
        lambda: send(C.DUPLICATE_DEVICE, {"track_index": n, "device_index": 1}),
    )
    check(
        "move_device to the next track",
        lambda: send(
            C.MOVE_DEVICE, {"track_index": n, "device_index": 2, "target_track_index": n + 1}
        ),
    )
    check("events see device changes", lambda: read_changes(kinds=["track.devices"]))
    check(
        "insert_device Audio Effect Rack",
        lambda: send(C.INSERT_DEVICE, {"track_index": n + 1, "device_name": "Audio Effect Rack"}),
    )
    simpler = check(
        "insert_device Simpler goes before the effects",
        lambda: send(C.INSERT_DEVICE, {"track_index": n + 1, "device_name": "Simpler"}),
    )
    expect("Simpler reported at 0", bool(simpler) and simpler["device_index"] == 0, simpler)
    check(
        "load_sample_file",
        lambda: send(
            C.LOAD_SAMPLE_FILE, {"track_index": n + 1, "device_index": 0, "file_path": str(wav)}
        ),
    )

    # Master and return devices (addressed by track_type)
    utility = check(
        "insert_device Utility on the master",
        lambda: send(
            C.INSERT_DEVICE, {"track_index": 0, "device_name": "Utility", "track_type": "master"}
        ),
    )
    if utility:
        check(
            "get_device_parameters on the master",
            lambda: send(
                C.GET_DEVICE_PARAMETERS,
                {"track_index": 0, "device_index": utility["device_index"], "track_type": "master"},
            ),
        )
    returns = send(C.GET_RETURN_TRACKS).get("return_tracks", [])
    if returns and returns[0].get("devices"):
        check(
            "get_device_parameters on return A",
            lambda: send(
                C.GET_DEVICE_PARAMETERS,
                {"track_index": 0, "device_index": 0, "track_type": "return"},
            ),
        )

    # ── Stored data ──────────────────────────────────────────────────────────
    check(
        "store_data on a track",
        lambda: send(
            C.SET_STORED_DATA,
            {
                "key": "live-check",
                "value": {"a": [1, 2], "b": "ñ"},
                "scope": "track",
                "track_index": n,
            },
        ),
    )
    stored = check(
        "get_stored_data on a track",
        lambda: send(C.GET_STORED_DATA, {"key": "live-check", "scope": "track", "track_index": n}),
    )
    expect(
        "stored value round-trips",
        bool(stored) and stored["value"] == {"a": [1, 2], "b": "ñ"},
        stored,
    )

    # ── Clips and envelopes ──────────────────────────────────────────────────
    send(C.CREATE_CLIP, {"track_index": n, "clip_index": 0, "length": 4.0})
    check(
        "set_clip_envelope",
        lambda: send(
            C.SET_CLIP_ENVELOPE,
            {
                "track_index": n,
                "clip_index": 0,
                "device_index": 1,
                "parameter_index": 1,
                "points": [{"time": 0.0, "value": 0.2}, {"time": 2.0, "value": 0.8}],
            },
        ),
    )
    envelope = check(
        "get_clip_envelope",
        lambda: send(
            C.GET_CLIP_ENVELOPE,
            {"track_index": n, "clip_index": 0, "device_index": 1, "parameter_index": 1},
        ),
    )
    if envelope:
        points = [(e["time"], round(e["value"], 3)) for e in envelope["events"]]
        expect(
            "envelope reads 0.2 from 0 and 0.8 from 2",
            points[:3] == [(0.0, 0.2), (2.0, 0.2), (2.0, 0.8)],
            points,
        )
    check("get_clip_info MIDI", lambda: send(C.GET_CLIP_INFO, {"track_index": n, "clip_index": 0}))

    send(C.CREATE_AUDIO_CLIP, {"track_index": n + 2, "clip_index": 0, "path": str(wav)})
    check(
        "get_clip_info audio",
        lambda: send(C.GET_CLIP_INFO, {"track_index": n + 2, "clip_index": 0}),
    )
    added = check(
        "add_warp_marker at beat 1",
        lambda: send(C.ADD_WARP_MARKER, {"track_index": n + 2, "clip_index": 0, "beat_time": 1.0}),
    )
    expect(
        "warp marker at beat 1 maps to 0.5 s at 120 BPM",
        bool(added) and {"beat_time": 1.0, "sample_time": 0.5} in added["warp_markers"],
        added,
    )
    check(
        "remove_warp_marker at beat 1",
        lambda: send(
            C.REMOVE_WARP_MARKER, {"track_index": n + 2, "clip_index": 0, "beat_time": 1.0}
        ),
    )

    # ── Song state ───────────────────────────────────────────────────────────
    check("get_performance", lambda: send(C.GET_PERFORMANCE))
    check("get_selection", lambda: send(C.GET_SELECTION))
    check(
        "search_browser in every category",
        lambda: send(C.SEARCH_BROWSER, {"query": "Reverb", "category": "all", "limit": 5}),
    )

    # Locators: create_locator places the cue exactly, even if asked twice
    check(
        "create_locator at beat 8",
        lambda: send(C.CREATE_LOCATOR, {"time": 8.0, "name": "live-check"}),
    )
    cues = send(C.GET_CUE_POINTS).get("cue_points", [])
    expect("cue at beat 8", any(c["time"] == 8.0 for c in cues), cues)
    send(C.SET_CURRENT_SONG_TIME, {"time": 8.0})
    time.sleep(0.2)
    send(C.SET_OR_DELETE_CUE, {})
    cues = send(C.GET_CUE_POINTS).get("cue_points", [])
    expect("cue removed", not any(c["time"] == 8.0 for c in cues), cues)

    # ── Transport ────────────────────────────────────────────────────────────
    send(C.FIRE_CLIP, {"track_index": n, "clip_index": 0})
    check(
        "events: playback starts",
        lambda: read_changes(wait_seconds=5, kinds=["song.is_playing", "song.back_to_arranger"]),
    )
    time.sleep(0.5)
    state = send(C.GET_TRANSPORT_STATE)
    expect(
        "firing a clip latches back_to_arranger",
        state["back_to_arranger"] is True,
        state["back_to_arranger"],
    )
    check("back_to_arrangement", lambda: send(C.BACK_TO_ARRANGEMENT))
    check(
        "events see the latch clear",
        lambda: read_changes(wait_seconds=2, kinds=["song.back_to_arranger"]),
    )
    send(C.STOP_PLAYBACK, {})

    send(C.SET_CURRENT_SONG_TIME, {"time": 16.0})
    time.sleep(0.2)
    played = check("start_playback from the playhead", lambda: send(C.START_PLAYBACK, {}))
    expect("started near 16", bool(played) and 16.0 <= played["current_song_time"] < 17.0, played)
    time.sleep(0.3)
    send(C.STOP_PLAYBACK, {})
    played = check("start_playback at 8", lambda: send(C.START_PLAYBACK, {"position": 8.0}))
    expect("started near 8", bool(played) and 8.0 <= played["current_song_time"] < 9.0, played)
    time.sleep(0.3)
    send(C.STOP_PLAYBACK, {})
    check(
        "events: playback stopped", lambda: read_changes(wait_seconds=2, kinds=["song.is_playing"])
    )

    # ── Undo ─────────────────────────────────────────────────────────────────
    send(C.SET_TRACK_NAME, {"track_index": n, "name": "live-check-rename"})
    undone = check("undo names the action", lambda: send(C.UNDO, {}))
    expect("undo did something", bool(undone) and undone["undone"], undone)
    check("redo", lambda: send(C.REDO, {}))


def run_production_checks(n: int) -> None:
    """Live 12 features added in Remote Script 2.14, and the meter question.

    Uses the scratch tracks run_checks made: n (MIDI, Drift + Reverb, a clip
    in slot 0), n+1 (MIDI, Simpler + Reverb + Audio Effect Rack), n+2 (audio).
    """
    # ── Notes in place ───────────────────────────────────────────────────────
    send(
        C.ADD_NOTES_TO_CLIP,
        {
            "track_index": n,
            "clip_index": 0,
            "notes": [
                {"pitch": 60, "start_time": 0.0, "duration": 0.5, "velocity": 100},
                {"pitch": 64, "start_time": 1.0, "duration": 0.5, "velocity": 100},
            ],
        },
    )
    notes = send(C.GET_CLIP_NOTES, {"track_index": n, "clip_index": 0})["notes"]
    expect("notes carry ids", all("note_id" in note for note in notes), notes)
    first = notes[0]
    changed = check(
        "modify_notes",
        lambda: send(
            C.MODIFY_NOTES,
            {
                "track_index": n,
                "clip_index": 0,
                "changes": [{"note_id": first["note_id"], "velocity": 77, "probability": 0.5}],
            },
        ),
    )
    after = send(C.GET_CLIP_NOTES, {"track_index": n, "clip_index": 0})["notes"]
    same = next((note for note in after if note["note_id"] == first["note_id"]), None)
    expect(
        "modified note keeps its id and pitch",
        bool(changed)
        and same is not None
        and same["velocity"] == 77
        and same["probability"] == 0.5
        and same["pitch"] == first["pitch"],
        same,
    )
    removed = check(
        "remove_notes_range counts",
        lambda: send(
            C.REMOVE_NOTES_RANGE,
            {
                "track_index": n,
                "clip_index": 0,
                "from_pitch": 64,
                "pitch_span": 1,
                "from_time": 0.0,
            },
        ),
    )
    expect("one note removed", bool(removed) and removed.get("removed") == 1, removed)

    # ── Take lanes ───────────────────────────────────────────────────────────
    lane = check(
        "create_take_lane", lambda: send(C.CREATE_TAKE_LANE, {"track_index": n, "name": "Take A"})
    )
    if lane:
        check(
            "create_take_lane_clip",
            lambda: send(
                C.CREATE_TAKE_LANE_CLIP,
                {
                    "track_index": n,
                    "lane_index": lane["lane_index"],
                    "start_time": 4.0,
                    "length": 4.0,
                },
            ),
        )
        lanes = check("get_take_lanes", lambda: send(C.GET_TAKE_LANES, {"track_index": n}))
        expect(
            "take lane has its clip",
            bool(lanes) and any(lane_["clips"] for lane_ in lanes["take_lanes"]),
            lanes,
        )

    # ── Racks ────────────────────────────────────────────────────────────────
    rack_index = next(
        d["index"]
        for d in send(C.GET_TRACK_INFO, {"track_index": n + 1})["devices"]
        if d["name"] == "Audio Effect Rack"
    )
    chain = check(
        "insert_rack_chain",
        lambda: send(C.INSERT_RACK_CHAIN, {"track_index": n + 1, "device_index": rack_index}),
    )
    if chain:
        check(
            "insert_device into the new chain",
            lambda: send(
                C.INSERT_DEVICE,
                {
                    "track_index": n + 1,
                    "device_name": "Reverb",
                    "chain_path": [rack_index, chain["chain_index"]],
                },
            ),
        )
    send(C.CREATE_MIDI_TRACK, {"index": -1})  # n+3: Drum Rack
    check(
        "insert_device Drum Rack",
        lambda: send(C.INSERT_DEVICE, {"track_index": n + 3, "device_name": "Drum Rack"}),
    )
    drum_chain = check(
        "insert_rack_chain into the Drum Rack",
        lambda: send(C.INSERT_RACK_CHAIN, {"track_index": n + 3, "device_index": 0}),
    )
    if drum_chain:
        set_chain = check(
            "set_drum_chain note and choke group",
            lambda: send(
                C.SET_DRUM_CHAIN,
                {
                    "track_index": n + 3,
                    "device_index": 0,
                    "chain_index": drum_chain["chain_index"],
                    "in_note": 42,
                    "choke_group": 1,
                },
            ),
        )
        expect(
            "drum chain reads back",
            bool(set_chain)
            and set_chain.get("in_note") == 42
            and set_chain.get("choke_group") == 1,
            set_chain,
        )

    # ── Scenes ───────────────────────────────────────────────────────────────
    signature = check(
        "set_scene_time_signature 7/8",
        lambda: send(
            C.SET_SCENE_TIME_SIGNATURE, {"scene_index": 0, "numerator": 7, "denominator": 8}
        ),
    )
    expect("scene reads 7/8", bool(signature) and signature["time_signature"] == "7/8", signature)
    check(
        "remove the scene's signature",
        lambda: send(C.SET_SCENE_TIME_SIGNATURE, {"scene_index": 0, "numerator": None}),
    )
    # Eighth notes, so the meter has something to show at every read.
    send(
        C.ADD_NOTES_TO_CLIP,
        {
            "track_index": n,
            "clip_index": 0,
            "notes": [
                {"pitch": 48, "start_time": b / 2, "duration": 0.4, "velocity": 110}
                for b in range(8)
            ],
        },
    )
    send(C.FIRE_CLIP, {"track_index": n, "clip_index": 0})
    time.sleep(1.0)
    check("capture_scene", lambda: send(C.CAPTURE_SCENE))

    # ── Meters: output_now moves; output_level is Live's ~1 s peak hold ─────
    time.sleep(2.0)  # past the clip's quantized launch
    samples: list[Any] = []
    for _ in range(16):
        meters = send(C.GET_METERS)
        samples.append(meters["tracks"][n]["output_now"])
        time.sleep(0.07)
    expect("output_now changes between reads while playing", len(set(samples)) > 1, samples)
    send(C.STOP_ALL_CLIPS, {})
    send(C.STOP_PLAYBACK, {})
    send(C.BACK_TO_ARRANGEMENT)

    # ── Groove pool (usually empty in a new set) ─────────────────────────────
    grooves = check("get_grooves", lambda: send(C.GET_GROOVES))
    if grooves and grooves["grooves"]:
        g = grooves["grooves"][0]
        check(
            "set_groove (same timing, reports units)",
            lambda: send(C.SET_GROOVE, {"groove_index": 0, "timing_amount": g["timing_amount"]}),
        )

    # ── Plug-ins: an effect most Macs have, Apple's or a free one ────────────
    uri = None
    for query in ("AUDelay", "Supermassive", "TAL-Chorus", "Surge XT Effects"):
        found = send(C.SEARCH_BROWSER, {"query": query, "category": "plugins", "limit": 5})
        # Live marks plug-ins loadable but not is_device.
        uri = next((r["uri"] for r in found["results"]), None)
        if uri:
            break
    if uri is None:
        print("     (no known plug-in effect installed; plug-in presets not checked)")
    else:
        check(
            "load an Audio Unit",
            lambda: send(C.LOAD_BROWSER_ITEM, {"track_index": n + 2, "item_uri": uri}),
        )
        devices = send(C.GET_TRACK_INFO, {"track_index": n + 2})["devices"]
        plugin_index = devices[-1]["index"]
        presets = check(
            "get_plugin_presets",
            lambda: send(
                C.GET_PLUGIN_PRESETS, {"track_index": n + 2, "device_index": plugin_index}
            ),
        )
        if presets and presets["presets"]:
            last = len(presets["presets"]) - 1
            chosen = check(
                "set_plugin_preset",
                lambda: send(
                    C.SET_PLUGIN_PRESET,
                    {"track_index": n + 2, "device_index": plugin_index, "preset_index": last},
                ),
            )
            expect(
                "plug-in preset reads back",
                bool(chosen) and chosen["selected_preset_index"] == last,
                chosen,
            )
        opened = check(
            "open the plug-in window",
            lambda: send(
                C.SET_PLUGIN_PRESET,
                {"track_index": n + 2, "device_index": plugin_index, "editor_open": True},
            ),
        )
        expect(
            "plug-in window reads open", bool(opened) and opened.get("editor_open") is True, opened
        )
        check(
            "close the plug-in window",
            lambda: send(
                C.SET_PLUGIN_PRESET,
                {"track_index": n + 2, "device_index": plugin_index, "editor_open": False},
            ),
        )
        check(
            "a built-in device is not a plug-in",
            lambda: send(C.GET_PLUGIN_PRESETS, {"track_index": n, "device_index": 0}),
            expect_error="not a VST or AU plug-in",
        )

    # ── Arm ──────────────────────────────────────────────────────────────────
    check(
        "disarm a track",
        lambda: send(C.SET_TRACK_ARM, {"track_index": n + 2, "arm": False}),
    )


def run_coverage_checks(n: int) -> None:
    """The 2.16 tools, on the scratch tracks: n (MIDI, Drift + Reverb, a clip),
    n+1 (Simpler with the test tone, Reverb, Audio Effect Rack), n+2 (audio,
    the tone as a clip), n+3 (Drum Rack with a chain on note 42)."""
    tc = {"track_index": n, "clip_index": 0}

    # ── Notes by id and by region ────────────────────────────────────────────
    notes = send(C.GET_CLIP_NOTES, tc)["notes"]
    copied = check(
        "duplicate_notes an octave up",
        lambda: send(C.DUPLICATE_NOTES, {**tc, "note_ids": [notes[0]["note_id"]], "transpose": 12}),
    )
    if copied:
        removed = check(
            "remove_notes_by_id the copies",
            lambda: send(C.REMOVE_NOTES_BY_ID, {**tc, "note_ids": copied["new_note_ids"]}),
        )
        expect(
            "every copy removed",
            bool(removed) and removed["removed"] == len(copied["new_note_ids"]) > 0,
            removed,
        )
    region = check(
        "duplicate_clip_region beat 0 onto beat 2",
        lambda: send(
            C.DUPLICATE_CLIP_REGION,
            {**tc, "region_start": 0.0, "region_length": 1.0, "destination_time": 2.0},
        ),
    )
    expect("region copy added a note", bool(region) and region["notes_added"] >= 1, region)
    check(
        "quantize_clip_pitch", lambda: send(C.QUANTIZE_CLIP_PITCH, {**tc, "pitch": 60, "grid": 5})
    )

    # ── Automation housekeeping ──────────────────────────────────────────────
    send(
        C.SET_CLIP_ENVELOPE,
        {
            **tc,
            "device_index": 1,
            "parameter_index": 1,
            "points": [{"time": 0.0, "value": 0.2}, {"time": 2.0, "value": 0.8}],
        },
    )
    listed = check("get_clip_envelopes", lambda: send(C.GET_CLIP_ENVELOPES, tc))
    expect(
        "the Reverb envelope is listed",
        bool(listed)
        and any(
            e.get("device_index") == 1 and e.get("parameter_index") == 1
            for e in listed["envelopes"]
        ),
        listed,
    )
    check(
        "clear_clip_envelope_range 1 to 3",
        lambda: send(
            C.CLEAR_CLIP_ENVELOPE_RANGE,
            {**tc, "device_index": 1, "parameter_index": 1, "start_time": 1.0, "end_time": 3.0},
        ),
    )
    check("clear_all_clip_envelopes", lambda: send(C.CLEAR_ALL_CLIP_ENVELOPES, tc))

    # ── Arrangement edits and lanes ──────────────────────────────────────────
    def arranged() -> list[tuple[float, float]]:
        clips = send(C.GET_ARRANGEMENT_CLIPS, {"track_index": n})["clips"]
        return [(c["start_time"], c["end_time"]) for c in clips]

    at = 400.0
    send(C.CREATE_ARRANGEMENT_MIDI_CLIP, {"track_index": n, "start_time": at, "length": 16.0})
    check(
        "split_arrangement_clip",
        lambda: send(
            C.SPLIT_ARRANGEMENT_CLIP,
            {"track_index": n, "clip_start": at, "at": [at + 4.0, at + 8.0]},
        ),
    )
    check(
        "trim_arrangement_clip",
        lambda: send(
            C.TRIM_ARRANGEMENT_CLIP,
            {"track_index": n, "clip_start": at + 8.0, "end_time": at + 12.0},
        ),
    )
    check(
        "move_arrangement_clip",
        lambda: send(
            C.MOVE_ARRANGEMENT_CLIP, {"track_index": n, "clip_start": at, "to": at + 12.0}
        ),
    )
    laid = [(at + 4.0, at + 8.0), (at + 8.0, at + 12.0), (at + 12.0, at + 16.0)]
    expect("split, trimmed and moved clips are in place", arranged() == laid, arranged())
    check(
        "write_arrangement_automation",
        lambda: send(
            C.WRITE_ARRANGEMENT_AUTOMATION,
            {
                "track_index": n,
                "start_time": at + 4.0,
                "end_time": at + 12.0,
                "lanes": [
                    {
                        "mixer": "volume",
                        "points": [
                            {"time": at + 4.0, "value": 0.2, "curve": [1, 0, 1, 0]},
                            {"time": at + 12.0, "value": 0.8},
                        ],
                    }
                ],
            },
        ),
    )
    volume = f"song.tracks[{n}].mixer_device.volume"
    send(C.SET_CURRENT_SONG_TIME, {"time": at + 8.0})
    time.sleep(0.4)
    halfway = send(C.LOM_GET, {"path": f"{volume}.value"})["value"]
    expect("the lane plays its curve (well under the line's 0.5)", 0.2 < halfway < 0.25, halfway)
    expect("the lane left the clips in place", arranged() == laid, arranged())
    check(
        "clear_arrangement_range",
        lambda: send(
            C.CLEAR_ARRANGEMENT_RANGE,
            {"track_index": n, "start_time": at + 6.0, "end_time": at + 16.0},
        ),
    )
    expect(
        "the range is empty, the clip across its edge cut",
        arranged() == [(at + 4.0, at + 6.0)],
        arranged(),
    )
    send(C.SET_CURRENT_SONG_TIME, {"time": 0.0})
    after = send(C.GET_CLIP_ENVELOPES, tc)
    expect("no envelopes left", not after["has_envelopes"] and not after["envelopes"], after)
    params = send(C.GET_DEVICE_PARAMETERS, {"track_index": n, "device_index": 1})
    expect(
        "parameters report automation state and active device",
        "automation_state" in params["parameters"][1] and params["is_active"] is True,
        params["parameters"][1],
    )

    # ── Audio clip ───────────────────────────────────────────────────────────
    audio = {"track_index": n + 2, "clip_index": 0}
    ram = check("set_clip_ram_mode", lambda: send(C.SET_CLIP_RAM_MODE, {**audio, "on": True}))
    expect("RAM mode on", bool(ram) and ram["ram_mode"] is True, ram)
    info = send(C.GET_CLIP_INFO, audio)
    expect(
        "clip info lists available warp modes",
        bool(info.get("available_warp_modes")),
        info.get("available_warp_modes"),
    )
    send(C.ADD_WARP_MARKER, {**audio, "beat_time": 1.0})
    moved = check(
        "move_warp_marker 1 -> 1.5",
        lambda: send(C.MOVE_WARP_MARKER, {**audio, "beat_time": 1.0, "distance": 0.5}),
    )
    expect(
        "warp marker now at 1.5",
        bool(moved) and any(abs(m["beat_time"] - 1.5) < 1e-6 for m in moved["warp_markers"]),
        moved,
    )

    # ── Scenes, returns, mixer ───────────────────────────────────────────────
    before = send(C.GET_SCENES)["scene_count"]
    dup = check("duplicate_scene", lambda: send(C.DUPLICATE_SCENE, {"scene_index": 0}))
    expect("one more scene", bool(dup) and dup["scene_count"] == before + 1, dup)
    returns = len(send(C.GET_RETURN_TRACKS)["return_tracks"])
    if send(C.GET_CAPABILITIES).get("edition") == "Intro" and returns >= 2:
        # Intro allows two return tracks and says so in a modal dialog.
        print("     (Intro already has its two return tracks; delete_return_track not checked)")
    else:
        send(C.CREATE_RETURN_TRACK)
        deleted = check(
            "delete_return_track",
            lambda: send(C.DELETE_RETURN_TRACK, {"return_index": returns}),
        )
        expect(
            "return count back", bool(deleted) and deleted["return_track_count"] == returns, deleted
        )
    split = check(
        "split-stereo panning",
        lambda: send(
            C.SET_TRACK_PANNING, {"track_index": n, "mode": "split", "left": -1.0, "right": 1.0}
        ),
    )
    expect(
        "split pans read back",
        bool(split) and split["panning_mode"] == "split" and split["left"] == -1.0,
        split,
    )
    send(C.SET_TRACK_PANNING, {"track_index": n, "mode": "stereo"})
    fade = check(
        "set_crossfade_assign A",
        lambda: send(C.SET_CROSSFADE_ASSIGN, {"track_index": n, "assign": "A"}),
    )
    expect("assigned to A", bool(fade) and fade["crossfade_assign"] == "A", fade)
    send(C.SET_CROSSFADE_ASSIGN, {"track_index": n, "assign": "none"})
    master = check(
        "set_master_mixer crossfader", lambda: send(C.SET_MASTER_MIXER, {"crossfader": 0.0})
    )
    expect("crossfader centred", bool(master) and master["crossfader"] == 0.0, master)
    session = send(C.GET_SESSION_INFO)
    expect(
        "session info has the set's options",
        "count_in_bars" in session.get("options", {}),
        session.get("options"),
    )

    # ── Racks and drum pads ──────────────────────────────────────────────────
    rack_index = next(
        d["index"]
        for d in send(C.GET_TRACK_INFO, {"track_index": n + 1})["devices"]
        if d["name"] == "Audio Effect Rack"
    )
    macros = check(
        "set_visible_macros 12",
        lambda: send(
            C.SET_VISIBLE_MACROS, {"track_index": n + 1, "device_index": rack_index, "count": 12}
        ),
    )
    expect("12 macros shown", bool(macros) and macros["visible_macro_count"] == 12, macros)
    pad = check(
        "copy_drum_pad 42 -> 43",
        lambda: send(
            C.COPY_DRUM_PAD,
            {"track_index": n + 3, "device_index": 0, "source_note": 42, "destination_note": 43},
        ),
    )
    expect("pad 43 has a chain", bool(pad) and pad["chain_count"] >= 1, pad)

    # ── Simpler ──────────────────────────────────────────────────────────────
    simpler = {"track_index": n + 1, "device_index": 0}
    options = check(
        "set_simpler_options mono",
        lambda: send(C.SET_SIMPLER_OPTIONS, {**simpler, "voices": 1, "retrigger": True}),
    )
    expect("one voice", bool(options) and options["voices"] == 1, options)
    check(
        "set_sample_warp_settings",
        lambda: send(C.SET_SAMPLE_WARP_SETTINGS, {**simpler, "settings": {"texture_flux": 40.0}}),
    )
    send(C.SLICE_SAMPLE, {**simpler, "style": SlicingStyle.MANUAL.live_value})
    send(C.ADD_SLICE, {**simpler, "slice_time": 22050})
    moved_slice = check(
        "move_slice 22050 -> 30000",
        lambda: send(C.MOVE_SLICE, {**simpler, "old_time": 22050, "new_time": 30000}),
    )
    expect("slice moved", bool(moved_slice) and 30000 in moved_slice["slices"], moved_slice)
    reversed_ = check(
        "simpler_sample_action reverse",
        lambda: send(C.SIMPLER_SAMPLE_ACTION, {**simpler, "action": "reverse"}),
    )
    expect("still has a sample", bool(reversed_) and reversed_["has_sample"], reversed_)

    # ── Live's dialogs ───────────────────────────────────────────────────────
    dialog = check("get_dialog", lambda: send(C.GET_DIALOG))
    expect("no dialog open", bool(dialog) and dialog["open_dialog_count"] == 0, dialog)


def run_set_checks() -> None:
    """The set as a file. Saving runs only on a set saved before (a throwaway)."""
    info = check("get_set_info", lambda: send(C.GET_SET_INFO))
    if not info:
        return
    if not info["saved_before"]:
        check(
            "save_live_set refuses an untitled set",
            lambda: send(C.SAVE_LIVE_SET),
            expect_error="never been saved",
        )
        print("     (save the open set once, as a throwaway, to test saving)")
        return
    saved = check("save_live_set", lambda: send(C.SAVE_LIVE_SET))
    expect(
        "the set file was written and nothing is unsaved",
        bool(saved) and saved["written"] and saved["has_unsaved_changes"] is False,
        saved,
    )


if __name__ == "__main__":
    sys.exit(main())
