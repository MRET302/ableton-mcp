"""Can an agent do a job with these tools? A few jobs in the running Live.

Each job makes scratch tracks, gives an agent one plain request, and then
grades what is in the set, never what the agent says about it. This covers
what the other checks can't: whether tool names, descriptions and errors lead
a model to the right call.

It needs Live with an empty, unsaved set and Claude Code (``claude``). It uses
model quota: each job is one session capped at ``--budget`` dollars. The agent
gets this checkout's MCP server and nothing else (no shell, no files).

    just agent-check                 # every job
    just agent-check --list
    just agent-check split fade --model sonnet
"""

from __future__ import annotations

import argparse
import json
import logging
import pathlib
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from MCP_Server.commands import CommandName as C
from MCP_Server.connection import send

TRACK = "Agent Check"


@dataclass(frozen=True)
class Job:
    request: str
    prepare: Callable[[int], None]
    # What is wrong with the result: nothing, if the job was done
    grade: Callable[[int], list[str]]


def get(path: str) -> Any:
    return send(C.LOM_GET, {"path": path})["value"]


def clips(track: int) -> list[tuple[float, float]]:
    found = send(C.GET_ARRANGEMENT_CLIPS, {"track_index": track})["clips"]
    return [(round(c["start_time"], 3), round(c["end_time"], 3)) for c in found]


def at_beat(beat: float, path: str) -> float:
    send(C.SET_CURRENT_SONG_TIME, {"time": beat})
    time.sleep(0.4)
    return float(get(path))


def wrong(what: str, got: object, wanted: object) -> list[str]:
    return [] if got == wanted else [f"{what}: {got}, wanted {wanted}"]


def near(what: str, got: float, wanted: float, within: float) -> list[str]:
    return [] if abs(got - wanted) <= within else [f"{what}: {got:.3f}, wanted {wanted:.3f}"]


# ── Jobs ─────────────────────────────────────────────────────────────────────


def lay(*spans: tuple[float, float]) -> Callable[[int], None]:
    def prepare(track: int) -> None:
        for start, end in spans:
            send(
                C.CREATE_ARRANGEMENT_MIDI_CLIP,
                {"track_index": track, "start_time": start, "length": end - start},
            )

    return prepare


def lay_playing(track: int) -> None:
    send(C.INSERT_DEVICE, {"track_index": track, "device_name": "Drift"})
    lay((0.0, 32.0))(track)


def grade_chord(track: int) -> list[str]:
    if not get(f"song.tracks[{track}].clip_slots[0].has_clip"):
        return ["no clip in the first slot"]
    notes = send(C.GET_CLIP_NOTES, {"track_index": track, "clip_index": 0})["notes"]
    length = float(get(f"song.tracks[{track}].clip_slots[0].clip.length"))
    pitches = sorted(n["pitch"] % 12 for n in notes)
    return [*wrong("pitch classes", pitches, [0, 4, 9]), *near("length", length, 8.0, 0.01)]


def grade_fade(track: int) -> list[str]:
    volume = f"song.tracks[{track}].mixer_device.volume.value"
    start, middle, end = (at_beat(b, volume) for b in (16.05, 24.0, 31.95))
    return [
        *near("fader at the start", start, 0.0, 0.03),
        *near("fader halfway", middle, 0.425, 0.12),
        *near("fader at the end", end, 0.85, 0.03),
        *wrong("clips", clips(track), [(0.0, 32.0)]),
    ]


def grade_filter(track: int) -> list[str]:
    devices = [d["name"] for d in send(C.GET_TRACK_INFO, {"track_index": track})["devices"]]
    if "Auto Filter" not in devices:
        return [f"no Auto Filter: {devices}"]
    index = devices.index("Auto Filter")
    found = send(C.GET_DEVICE_PARAMETERS, {"track_index": track, "device_index": index})
    shown = {p["name"]: p.get("display_value") for p in found["parameters"]}
    hz = str(shown.get("Frequency", "")).replace(" ", "")
    return [] if hz in ("500Hz", "500.0Hz") else [f"Frequency shows {hz}, wanted 500 Hz"]


JOBS: dict[str, Job] = {
    "chord": Job(
        "In the first clip slot, make a two-bar MIDI clip (4/4) holding one A minor triad.",
        lambda track: None,
        grade_chord,
    ),
    "filter": Job(
        "Put an Auto Filter on the track, with its cutoff frequency at 500 Hz.",
        lambda track: None,
        grade_filter,
    ),
    "split": Job(
        "In the Arrangement, split the clip at bar 3 (4/4) and delete the part after the split.",
        lay((0.0, 16.0)),
        lambda track: wrong("clips", clips(track), [(0.0, 8.0)]),
    ),
    "move": Job(
        "In the Arrangement there are two clips. Move the second so it starts right where the "
        "first ends.",
        lay((0.0, 8.0), (20.0, 28.0)),
        lambda track: wrong("clips", clips(track), [(0.0, 8.0), (8.0, 16.0)]),
    ),
    "fade": Job(
        "Fade the track in with its volume automation in the Arrangement: silent at bar 5, "
        "rising evenly to 0 dB at bar 9 (4/4). Leave its clip as it is.",
        lay_playing,
        grade_fade,
    ),
}


# ── Running them ─────────────────────────────────────────────────────────────


def ask(request: str, model: str | None, budget: float) -> dict[str, Any]:
    """One agent session with this checkout's server; its closing report."""
    server = {"command": "uv", "args": ["run", "--directory", str(ROOT), "ableton-mcp"]}
    command = [
        "claude",
        "--print",
        "--output-format=json",
        "--no-session-persistence",
        "--strict-mcp-config",
        f"--mcp-config={json.dumps({'mcpServers': {'ableton': server}})}",
        "--setting-sources=",
        "--tools=",
        "--allowedTools=mcp__ableton",
        f"--max-budget-usd={budget}",
    ]
    if model:
        command.append(f"--model={model}")
    prompt = (
        f"Ableton Live is open. Work only on the track named '{TRACK}'; don't touch other "
        f"tracks, the tempo or the set file, and don't ask questions.\n\n{request}"
    )
    with tempfile.TemporaryDirectory() as empty:
        done = subprocess.run(
            command,
            input=prompt,
            cwd=empty,
            capture_output=True,
            text=True,
            timeout=300,
            check=False,
        )
    try:
        reply: dict[str, Any] = json.loads(done.stdout)
    except json.JSONDecodeError:
        reply = {"is_error": True, "result": (done.stderr or done.stdout)[-500:]}
    return reply


def run(name: str, job: Job, model: str | None, budget: float) -> bool:
    track = int(send(C.CREATE_MIDI_TRACK, {"index": -1})["index"])
    others = [get(f"song.tracks[{i}].name") for i in range(track)]
    try:
        send(C.SET_TRACK_NAME, {"track_index": track, "name": TRACK})
        job.prepare(track)
        reply = ask(job.request, model, budget)
        now = [t["name"] for t in tracks()]
        if now != [*others, TRACK]:
            faults = [f"other tracks changed: {now}"]
        else:
            faults = job.grade(track)
        if reply.get("is_error"):
            faults.append(f"the agent stopped: {reply.get('result')}")
        cost, turns = float(reply.get("total_cost_usd") or 0), reply.get("num_turns")
        print(f"{'FAIL' if faults else 'ok  '} {name}: {turns} turns, ${cost:.2f}")
        for fault in faults:
            print(f"     {fault}")
        if faults:
            print(f"     it said: {str(reply.get('result'))[:300]}")
        return not faults
    finally:
        # Only the track this job made, found again by its name
        mine = [i for i, t in enumerate(tracks()) if t["name"] == TRACK]
        if mine == [track]:
            send(C.DELETE_TRACK, {"track_index": track})
        else:
            print(f"     left in the set: '{TRACK}' at {mine}, expected {track}")


def tracks() -> list[dict[str, Any]]:
    count = int(send(C.GET_SESSION_INFO)["track_count"])
    return [{"name": get(f"song.tracks[{i}].name")} for i in range(count)]


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("jobs", nargs="*", metavar="JOB", help="which jobs (default: all)")
    parser.add_argument("--list", action="store_true", help="list the jobs and stop")
    parser.add_argument("--model", help="the agent's model (default: Claude Code's own)")
    parser.add_argument("--budget", type=float, default=1.0, help="dollars per job (default 1)")
    args = parser.parse_args()
    if args.list:
        for name, job in JOBS.items():
            print(f"{name}: {job.request}")
        return 0
    unknown = [j for j in args.jobs if j not in JOBS]
    if unknown:
        parser.error(f"no job {', '.join(unknown)} (there are: {', '.join(JOBS)})")
    logging.disable(logging.INFO)
    if shutil.which("claude") is None:
        print("Claude Code (claude) isn't on PATH")
        return 2
    if send(C.GET_SET_INFO)["file_path"]:
        print("The open set is a saved one: open a new, empty set first")
        return 2
    if any(t["name"] == TRACK for t in tracks()):
        print(f"The set already has a track named '{TRACK}': delete it first")
        return 2
    results = [run(n, JOBS[n], args.model, args.budget) for n in (args.jobs or JOBS)]
    print(f"{sum(results)} of {len(results)} jobs done right")
    return 0 if all(results) else 1


if __name__ == "__main__":
    sys.exit(main())
