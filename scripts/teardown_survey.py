"""Play each Arrangement section and record what Teardown measures there.

  just survey            # every locator section, 10 s each, master Teardown (tag 1)
  just survey 2 6        # Teardown tag 2, 6 s per section

Prints loudness, crest (punch), spectral balance and stereo correlation per
section, then the song's loudness range: how far apart the quietest and the
loudest sections are. A range of 2-3 LU means the song is flat.
"""

from __future__ import annotations

import logging
import sys
import time
from typing import Any

sys.path.insert(0, ".")
logging.disable(logging.CRITICAL)

from MCP_Server.commands import CommandName as C
from MCP_Server.connection import send
from scripts.teardown_read import instances, items, part


def sample(tag: int, seconds: float) -> dict[str, Any]:
    """Average Teardown's readings over the last part of a window."""
    time.sleep(min(4.0, seconds / 2))  # let the 3 s loudness window fill
    reads: list[dict[str, Any]] = []
    end = time.time() + max(seconds - 4.0, 2.0)
    while time.time() < end:
        found = instances(tag)
        if found:
            reads.append(found[0])
        time.sleep(1.0)
    if not reads:
        raise SystemExit(f"No readings from Teardown tag {tag}")

    def avg(key: str, sub: str) -> float:
        vals = [float(part(r, key).get(sub) or 0.0) for r in reads]
        return sum(vals) / len(vals)

    bands = [items(part(r, "spectrum"), "bands_db") for r in reads]
    names = items(part(reads[-1], "spectrum"), "band_names")
    mean_bands = [sum(float(b[i]) for b in bands) / len(bands) for i in range(len(names))]
    return {
        "lufs": avg("level", "lufs_short_term"),
        "peak": max(float(part(r, "level").get("peak_dbfs") or -200) for r in reads),
        "crest": avg("level", "crest_db"),
        "corr": avg("stereo", "correlation"),
        "centroid": avg("spectrum", "centroid_hz"),
        "bands": dict(zip(names, mean_bands, strict=False)),
    }


def main() -> None:
    tag = int(sys.argv[1]) if len(sys.argv) > 1 else 1
    seconds = float(sys.argv[2]) if len(sys.argv) > 2 else 10.0
    cues = sorted(send(C.GET_CUE_POINTS)["cue_points"], key=lambda c: c["time"])
    rows: list[tuple[str, dict[str, Any]]] = []
    for cue in cues:
        send(C.START_PLAYBACK, {"position": float(cue["time"]) + 4.0})  # a bar in
        rows.append((str(cue["name"]), sample(tag, seconds)))
    send(C.STOP_PLAYBACK)

    names = list(rows[0][1]["bands"])
    print(
        f"{'section':10} {'LUFS':>6} {'peak':>6} {'crest':>6} {'corr':>5} {'centroid':>8}  bands dB"
    )
    for name, r in rows:
        bands = " ".join(f"{n}:{r['bands'][n]:.0f}" for n in names)
        print(
            f"{name:10} {r['lufs']:6.1f} {r['peak']:6.1f} {r['crest']:6.1f} "
            f"{r['corr']:5.2f} {r['centroid']:8.0f}  {bands}"
        )
    louds = [r["lufs"] for _, r in rows]
    print(f"\nloudness range across sections: {max(louds) - min(louds):.1f} LU")


if __name__ == "__main__":
    main()
