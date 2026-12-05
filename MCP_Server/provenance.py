"""Who this server process is, and whether it is running stale code.

The two halves of AbletonMCP version independently, and ``get_capabilities``
only ever proved the *Remote Script* half. A field test lost its first run to
the other half: the MCP server process had been started eight minutes before a
commit landed, so it went on serving the pre-fix tool signatures from memory
while the working tree on disk was already correct. Nothing in the tool surface
could reveal that.

A package version number would not have caught it either — both builds were
1.2.0. What actually distinguishes them is *time*: an editable install imports
from the working tree at process start, so source modified **after** the process
started is source this process is not running.
"""

from __future__ import annotations

import hashlib
import pathlib
import re
import subprocess
import time
from typing import Any

from . import __version__

# Captured at import — i.e. when this server process loaded its code.
_STARTED_AT = time.time()

_PACKAGE_ROOT = pathlib.Path(__file__).parent
_REPO_REMOTE_SCRIPT = _PACKAGE_ROOT.parent / "AbletonMCP_Remote_Script" / "__init__.py"


def _git_revision() -> str | None:
    """Short HEAD revision of the checkout this process loaded, plus ``-dirty``."""
    cwd = _PACKAGE_ROOT.parent
    try:
        rev = subprocess.run(
            ["git", "rev-parse", "--short", "HEAD"],
            cwd=cwd,
            capture_output=True,
            text=True,
            timeout=2,
            check=True,
        ).stdout.strip()
        dirty = subprocess.run(
            ["git", "diff", "--quiet", "HEAD"],
            cwd=cwd,
            capture_output=True,
            timeout=2,
            check=False,
        ).returncode
    except (OSError, subprocess.SubprocessError):
        return None
    return rev + ("-dirty" if dirty else "") if rev else None


# Also captured at import, for the same reason as _STARTED_AT.
_GIT_REVISION = _git_revision()


def expected_remote_script_version() -> str | None:
    """REMOTE_SCRIPT_VERSION of the Remote Script in this checkout, read from disk.

    This is the version ``just install-remote`` would install. When Live reports
    a different one, the copy Live loaded is not this checkout's.
    """
    try:
        source = _REPO_REMOTE_SCRIPT.read_text(encoding="utf-8")
    except OSError:
        return None
    match = re.search(r'^REMOTE_SCRIPT_VERSION = "([^"]+)"', source, re.MULTILINE)
    return match.group(1) if match else None


def checkout_source_hash() -> str | None:
    """The source hash of this checkout's Remote Script, computed the way the
    Remote Script computes its own (AbletonMCP_Remote_Script/_source.py)."""
    directory = _REPO_REMOTE_SCRIPT.parent
    try:
        names = sorted(p.name for p in directory.glob("*.py"))
        digest = hashlib.sha256()
        for name in names:
            digest.update(name.encode() + b"\0")
            digest.update((directory / name).read_bytes() + b"\0")
    except OSError:
        return None
    return digest.hexdigest()[:16]


def remote_script_drift(installed: str | None, installed_hash: str | None = None) -> dict[str, Any]:
    """Compare the Remote Script Live is running with the one in this checkout.

    The version only changes when someone bumps it, so a script edited after
    installing still reported the right version and passed this check; the
    source hash catches that too.
    """
    expected = expected_remote_script_version()
    expected_hash = checkout_source_hash()
    version_differs = bool(expected and installed and installed != expected)
    source_differs = bool(expected_hash and installed_hash and installed_hash != expected_hash)
    drift: dict[str, Any] = {
        "installed_version": installed,
        "expected_version": expected,
        "installed_source_hash": installed_hash,
        "expected_source_hash": expected_hash,
        "stale": version_differs or source_differs,
    }
    if drift["stale"]:
        what = (
            f"v{installed}, but this checkout has v{expected}"
            if version_differs
            else ("code that differs from this checkout's (same version, edited since)")
        )
        drift["warning"] = (
            f"Live is running Remote Script {what}. Run `just install-remote`, then "
            "the reload_remote_script tool (or restart Live, if the running script "
            "predates that tool)."
        )
    return drift


def _newest_source_mtime() -> float:
    """Most recent mtime across the package's own .py files."""
    newest = 0.0
    for path in _PACKAGE_ROOT.rglob("*.py"):
        try:
            newest = max(newest, path.stat().st_mtime)
        except OSError:  # pragma: no cover - file vanished mid-scan
            continue
    return newest


def _iso(ts: float) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(ts))


def server_provenance() -> dict[str, Any]:
    """Describe this process, and flag it if the source on disk has moved on.

    ``stale`` true means: edit-then-restart was skipped, and every signature,
    default and docstring you are seeing may be out of date. Treat results from
    a stale server as unreliable rather than as evidence about the code.
    """
    newest = _newest_source_mtime()
    stale = newest > _STARTED_AT
    provenance: dict[str, Any] = {
        "version": __version__,
        "git_revision": _GIT_REVISION,
        "process_started_at": _iso(_STARTED_AT),
        "source_modified_at": _iso(newest) if newest else None,
        "stale": stale,
    }
    if stale:
        provenance["warning"] = (
            f"This MCP server process started at {_iso(_STARTED_AT)} but its source was "
            f"modified at {_iso(newest)} — it is running code that is "
            f"{int(newest - _STARTED_AT)}s out of date. Restart the MCP server "
            "before trusting any result."
        )
    return provenance
