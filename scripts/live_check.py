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

    send(C.STOP_PLAYBACK, {})
    read_changes()  # start watching
    try:
        run_checks(n, wav)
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
        send(C.SET_SCALE, {"root_note": scale["root_note"], "scale_name": scale["scale_name"]})
        send(C.SET_CURRENT_SONG_TIME, {"time": 0.0})
        shutil.rmtree(tmp, ignore_errors=True)
        after = send(C.GET_SESSION_INFO)["track_count"]
        print(f"track count after cleanup: {after} (was {n})")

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


if __name__ == "__main__":
    sys.exit(main())
