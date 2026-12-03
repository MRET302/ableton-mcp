"""Print what Teardown instances in Live are measuring right now.

  just teardown           # every live instance
  just teardown 1         # only the instance with Tag 1

Teardown (a VST3 analysis plugin) writes one JSON file per instance to
~/Library/Application Support/Teardown/live/, about once a second. A file
older than 3 s belongs to an instance that is gone.
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path
from typing import Any, cast

LIVE_DIR = Path.home() / "Library/Application Support/Teardown/live"


def instances(tag: int | None = None) -> list[dict[str, Any]]:
    now_ms = time.time() * 1000
    found: list[dict[str, Any]] = []
    for path in sorted(LIVE_DIR.glob("*.json")):
        try:
            data: dict[str, Any] = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError):
            continue  # being replaced, or gone
        if now_ms - float(data.get("updated_unix_ms", 0)) > 3000:
            continue
        # Live pauses plugin processing while it loads clips or devices; such
        # a file holds stale loudness (builds that report it)
        if part(data, "level").get("audio_running") is False:
            continue
        if tag is None or data.get("tag") == tag:
            found.append(data)
    return found


def part(d: Any, key: str) -> dict[str, Any]:
    value: Any = cast(dict[str, Any], d).get(key) if isinstance(d, dict) else None
    return cast(dict[str, Any], value) if isinstance(value, dict) else {}


def items(d: dict[str, Any], key: str) -> list[Any]:
    value = d.get(key)
    return cast(list[Any], value) if isinstance(value, list) else []


def summary(d: dict[str, Any]) -> str:
    lines = [f"Teardown tag {d.get('tag')} ({d.get('driver')}, {d.get('sample_rate')} Hz)"]
    t = part(d, "transport")
    if t.get("available"):
        lines.append(
            f"  transport  bar {t.get('bar')} beat {t.get('beat_in_bar', 0):.2f}, "
            f"{t.get('tempo_bpm')} BPM, {'playing' if t.get('playing') else 'stopped'}"
        )
    lv = part(d, "level")
    lines.append(
        f"  level      {lv.get('lufs_short_term')} LUFS short-term, "
        f"{lv.get('lufs_momentary')} momentary, peak {lv.get('peak_dbfs')} dBFS, "
        f"crest {lv.get('crest_db')} dB{' CLIPPED' if lv.get('clipped') else ''}"
    )
    sp = part(d, "spectrum")
    if items(sp, "bands_db"):
        bands = ", ".join(
            f"{n} {float(v):.0f}"
            for n, v in zip(items(sp, "band_names"), items(sp, "bands_db"), strict=False)
        )
        lines.append(f"  bands dB   {bands}")
        lines.append(
            f"  spectrum   centroid {sp.get('centroid_hz', 0):.0f} Hz, "
            f"flatness {sp.get('flatness', 0):.2f}"
        )
    st = part(d, "stereo")
    lines.append(f"  stereo     correlation {st.get('correlation')}")
    tn = part(d, "tonality")
    lines.append(
        f"  key        {tn.get('key')} (score {tn.get('score')}, margin {tn.get('margin')})"
    )
    ch = part(d, "chords")
    cur = part(ch, "current")
    if cur:
        lines.append(
            f"  chord      {cur.get('name')} ({cur.get('numeral')}, score {cur.get('score')})"
        )
    bars = items(ch, "bars")
    if bars:
        lines.append("  last bars  " + " | ".join(str(b.get("chord")) for b in bars))
    tp = part(d, "tempo")
    if tp:
        lines.append(f"  tempo      {tp.get('bpm')} BPM (confidence {tp.get('confidence')})")
    gr = part(d, "groove")
    if gr:
        lines.append(
            f"  groove     swing {gr.get('swing_percent')}% ({gr.get('swing_feel')}), "
            f"tightness {gr.get('tightness_ms')} ms"
        )
    sec = items(part(d, "structure"), "sections")
    if sec:
        lines.append(
            "  sections   "
            + ", ".join(f"{s['label']} {s['start_bar']}-{s['end_bar']}" for s in sec)
        )
    return "\n".join(lines)


def main() -> None:
    tag = int(sys.argv[1]) if len(sys.argv) > 1 else None
    found = instances(tag)
    if not found:
        raise SystemExit(f"No live Teardown instance{'' if tag is None else f' with tag {tag}'}")
    for d in found:
        print(summary(d))


if __name__ == "__main__":
    main()
