"""Watch the Remote Script and hot-reload it into the running Live on every change.

``just dev`` runs this. On each change to ``AbletonMCP_Remote_Script/*.py`` it:

1. byte-compiles the package (a syntax error stops here, before Live sees it:
   a reload that fails halfway leaves Live with a mix of old and new modules);
2. installs it (``just install-remote``);
3. sends ``reload_remote_script`` and prints the source hash Live now runs,
   whether it matches the checkout, how long the reload took, and the error
   if the reload failed.

Polls file modification times (no watcher dependency: watchexec, fswatch and
entr are not installed here). ``--once`` installs and reloads once and exits,
non-zero if Live does not end up running the checkout's code.

What a reload does NOT pick up (needs a Live restart): changes to the
surface's ``__init__`` (``AbletonMCP.__init__`` in ``__init__.py``) and to
``create_instance``; listener callbacks registered before the reload keep
their old code until they are re-registered (track listeners rebind when
tracks are added or removed). Live started with a script older than 2.19
also keeps its socket-thread server on port 9877 until it restarts; the
reload starts the main-loop server on 9878 beside it.
"""

from __future__ import annotations

import argparse
import logging
import pathlib
import py_compile
import subprocess
import sys
import tempfile
import time
from typing import Any

ROOT = pathlib.Path(__file__).resolve().parent.parent
PACKAGE = ROOT / "AbletonMCP_Remote_Script"


def snapshot() -> dict[str, float]:
    return {str(p): p.stat().st_mtime for p in sorted(PACKAGE.glob("*.py"))}


def compile_all() -> str | None:
    """The first syntax error in the package, or None."""
    with tempfile.TemporaryDirectory() as tmp:
        for path in sorted(PACKAGE.glob("*.py")):
            try:
                py_compile.compile(str(path), cfile=str(pathlib.Path(tmp) / "x.pyc"), doraise=True)
            except py_compile.PyCompileError as e:
                return e.msg
    return None


def install() -> str | None:
    """Run ``just install-remote``; its error output, or None."""
    proc = subprocess.run(
        ["just", "install-remote"], cwd=ROOT, capture_output=True, text=True, check=False
    )
    return None if proc.returncode == 0 else (proc.stderr or proc.stdout).strip()


def reload() -> dict[str, Any]:
    from MCP_Server.commands import CommandName
    from MCP_Server.connection import send

    return send(CommandName.RELOAD_REMOTE_SCRIPT)


def cycle() -> bool:
    """Compile, install, reload, report. True when Live runs the checkout."""
    from MCP_Server.provenance import checkout_source_hash

    stamp = time.strftime("%H:%M:%S")
    error = compile_all()
    if error:
        print(f"[{stamp}] not installed, syntax error:\n{error}", flush=True)
        return False
    error = install()
    if error:
        print(f"[{stamp}] install failed:\n{error}", flush=True)
        return False
    started = time.perf_counter()
    try:
        result = reload()
    except Exception as e:
        print(f"[{stamp}] installed; reload failed: {e}", flush=True)
        return False
    ms = (time.perf_counter() - started) * 1000
    live_hash = result.get("source_hash")
    expected = checkout_source_hash()
    match = "matches the checkout" if live_hash == expected else f"checkout is {expected}"
    main_loop: dict[str, Any] = result.get("main_loop") or {}
    print(
        f"[{stamp}] reloaded in {ms:.0f} ms: source_hash {live_hash} ({match}), "
        f"{result.get('commands')} commands, main loop on port {main_loop.get('port')}",
        flush=True,
    )
    return live_hash == expected


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else "")
    parser.add_argument("--once", action="store_true", help="install and reload once, then exit")
    parser.add_argument("--interval", type=float, default=0.3, help="poll interval, seconds")
    args = parser.parse_args(argv)
    sys.path.insert(0, str(ROOT))
    logging.disable(logging.CRITICAL)  # the connection logs every command at INFO

    if args.once:
        return 0 if cycle() else 1
    print(f"Watching {PACKAGE.relative_to(ROOT)}/ (Ctrl-C to stop)", flush=True)
    seen = snapshot()
    cycle()
    try:
        while True:
            time.sleep(args.interval)
            now = snapshot()
            if now != seen:
                # Let an editor finish writing several files.
                time.sleep(0.15)
                seen = snapshot()
                cycle()
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
