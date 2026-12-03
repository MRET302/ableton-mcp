"""Render the sung vocals for "Satellite Disco" with CHIMERA, a physically
modelled singing voice (~/Desktop/music/chimera-vocal-synth).

  uv run python scripts/satellite_vocals.py      # writes the WAVs, prints paths

The voice sings the robot lead's hook, one syllable per note, as a talk-box
style robot (CHIMERA's "robot" source: buzz through the mouth, hard-tuned),
plus a plain human take of the same line to layer underneath. Lyrics are
original. Each WAV starts LEAD_IN seconds before the first beat, so the
consonants land ahead of it; place clips that much before the bar line.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

from scripts.song_satellite import ANSWER, BPM, HOOK

CHIMERA = Path.home() / "Desktop/music/chimera-vocal-synth/target/release/chimera"
OUT_DIR = Path.home() / "Music/Ableton/MCP/satellite-disco"
LEAD_IN = 0.3  # seconds, CHIMERA's default t0

# One line per bar of the 4-bar hook; syllables are separated by spaces.
VERSE_A = [
    "danc ing in the moon light",
    "chrome hearts beat in the night",
    "we're on a sig nal from the stars",
    "can you feel it in the dark",
]
VERSE_B = [
    "sat el lite, sat el lite",
    "tune my heart to the sky",
    "ev ry bod y on the floor now",
    "we will dance un til the dawn",
]
ANSWER_LINES = ["turn it up", "light it up", "lift me up", "in to the sky"]

ROBOT = {"robot": 1, "tension": 0.8, "brightness": 0.85, "breathiness": 0, "roughness": 0}
HUMAN = {"robot": 0, "tension": 0.6, "brightness": 0.7, "breathiness": 0.15, "roughness": 0}


def melody(cells: list[tuple[int, float, int, float]], bars: int) -> list[list[float]]:
    """[midi, beats] pairs, rests as midi 0. Notes are sung legato up to the
    next one unless the gap is long, so the words connect like a singer's."""
    onsets = sorted((bar * 4 + beat, pitch, dur) for bar, beat, pitch, dur in cells if bar < bars)
    out: list[list[float]] = []
    t = 0.0
    for i, (start, pitch, dur) in enumerate(onsets):
        if start > t + 1e-6:
            out.append([0, round(start - t, 4)])
        nxt = onsets[i + 1][0] if i + 1 < len(onsets) else bars * 4.0
        sung = nxt - start if nxt - start <= dur + 0.5 else dur + 0.25
        out.append([pitch, round(sung, 4)])
        t = start + sung
    if t < bars * 4:
        out.append([0, round(bars * 4 - t, 4)])
    return out


def syllable_count(lyrics: str) -> int:
    result = subprocess.run(
        [str(CHIMERA), "syllables", lyrics, "en"], capture_output=True, text=True, check=True
    )
    return len(json.loads(result.stdout))


def render(name: str, lyrics: list[str], notes: list[list[float]], source: dict[str, Any]) -> Path:
    text = ", ".join(lyrics)
    sung = sum(1 for n in notes if n[0] > 0)
    count = syllable_count(text)
    if count != sung:
        raise SystemExit(f"{name}: {count} syllables for {sung} notes in {text!r}")
    spec = {
        "bpm": BPM,
        "lyrics": text,
        "vibrato": 0,
        "t0": LEAD_IN,
        "notes": notes,
        "source": source,
    }
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    spec_path = OUT_DIR / f"{name}.json"
    spec_path.write_text(json.dumps(spec))
    stem = OUT_DIR / name
    subprocess.run([str(CHIMERA), "render", "notes", str(spec_path), str(stem), "male"], check=True)
    return stem.with_suffix(".wav")


def main() -> None:
    hook = melody(HOOK, 4)
    two_verses = hook + hook  # 8 bars: verse A then verse B on the same tune
    answer = melody(ANSWER, 4)
    for path in (
        render("vox_robot", VERSE_A + VERSE_B, two_verses, ROBOT),
        render("vox_human", VERSE_A + VERSE_B, two_verses, HUMAN),
        render("vox_answer", ANSWER_LINES, answer, ROBOT),
    ):
        print(path)


if __name__ == "__main__":
    main()
