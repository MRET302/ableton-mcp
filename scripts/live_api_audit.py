"""Audit this project's coverage of the Live API that Live actually exposes.

Rerun this after every Live update. The published references lag the app (the
Cycling '74 LOM docs, the ``ableton-live-stubs`` package), so the source of
truth is the running Live itself:

``snapshot``
    Ask the Remote Script's ``introspect_api`` command to reflect over the
    ``Live`` module and save the result as ``docs/live-api/live-<version>.json``.
    Live must be running with this checkout's Remote Script loaded.
``bundled``
    Count how many of Ableton's own MIDI Remote Scripts (inside the app bundle)
    reference each name. Ableton ships them as Python 3.11 bytecode, so this
    reads them under a 3.11 interpreter fetched by ``uv``. A member Ableton's
    scripts use is known to work from a control surface; one only the docs
    mention may not.
``report``
    Compare a snapshot against the names our Remote Script references, the
    installed stubs, the bundled-script usage, an optional earlier snapshot and
    optional external references, and write ``docs/live-api/coverage-<version>.md``.
``probe``
    Run ``docs/live-api/probes.json`` against the running Live: each probe reads,
    sets or calls API paths on scratch tracks (deleted afterwards) and records
    what worked, as ``probes-<version>.json``. Changes the open set while it
    runs, so use a throwaway set.
``diff``
    What changed between two snapshots (two Live versions).

Typical use after a Live update::

    uv run python scripts/live_api_audit.py snapshot
    uv run python scripts/live_api_audit.py bundled
    uv run python scripts/live_api_audit.py report --previous docs/live-api/live-12.4.7.json

or ``just api-audit``.
"""

from __future__ import annotations

import argparse
import ast
import json
import pathlib
import shutil
import subprocess
import sys
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from typing import Any, cast

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT_DIR = ROOT / "docs" / "live-api"
# The Remote Script package; every module in it is scanned.
REMOTE_SCRIPT = ROOT / "AbletonMCP_Remote_Script"
DEFAULT_APP = pathlib.Path("/Applications")

# A member name defined on this many classes or more (``name``, ``color``) is
# matched to our code by name only, so "referenced" means "some class's member
# of that name is referenced". The report flags these as low confidence.
SHARED_NAME_CLASSES = 4

# Modules left out of the report. Licensing is Live's authorization dialog,
# of no use to a production tool (and Live 12.4 names one of its classes with
# its docstring glued on, which would otherwise show up as noise).
IGNORED_MODULES = ("Licensing",)

# Remote Script functions that exist for this audit; see referenced_names.
AUDIT_PLUMBING = (
    "_introspect",
    "introspect_",
    "_lom_",
    "lom_",
    "resolve_lom_path",
    "clean_doc",
    "_member_kind",
    "_enum_values",
)

type Json = dict[str, Any]


# ── snapshot ────────────────────────────────────────────────────────────────


def take_snapshot(out_dir: pathlib.Path) -> pathlib.Path:
    from MCP_Server.commands import CommandName
    from MCP_Server.connection import ABLETON_HOST, ABLETON_PORT, AbletonConnection

    conn = AbletonConnection(host=ABLETON_HOST, port=ABLETON_PORT)
    if not conn.connect():
        sys.exit(f"Could not reach the Remote Script on {ABLETON_HOST}:{ABLETON_PORT}")
    try:
        dump = conn.send_command(CommandName.INTROSPECT_API)
        # The edition (Intro, Standard, Suite) changes which devices load, not
        # the API, but a snapshot should say which Live it describes.
        edition = conn.send_command(CommandName.GET_CAPABILITIES).get("edition")
    finally:
        conn.disconnect()
    version = dump["live_version"]
    if edition:
        dump["edition"] = edition
    out_dir.mkdir(parents=True, exist_ok=True)
    # live-<version>-<edition>.json; snapshots taken before the edition was
    # recorded are plain live-<version>.json (live-12.4.16.json is Intro).
    suffix = f"-{str(edition).lower()}" if edition else ""
    path = out_dir / f"live-{version}{suffix}.json"
    write_json(path, dump)
    classes = cast("Json", dump["classes"])
    members = sum(len(c.get("members", {})) for c in classes.values())
    print(f"Live {version}: {len(classes)} classes, {members} members -> {rel(path)}")
    return path


# ── probes ──────────────────────────────────────────────────────────────────


def write_test_tone(path: pathlib.Path, seconds: float = 1.0, rate: int = 44100) -> None:
    """A quiet 440 Hz mono WAV for probes that load audio."""
    import math
    import struct
    import wave

    frames = b"".join(
        struct.pack("<h", int(3000 * math.sin(2 * math.pi * 440 * i / rate)))
        for i in range(int(seconds * rate))
    )
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(frames)


def substitute(value: Any, names: dict[str, Any]) -> Any:
    """Fill ``{n}``-style placeholders; a string that is only a placeholder
    becomes the placeholder's value itself (so ``"{n2}"`` can be an int arg)."""
    if isinstance(value, str):
        for key, sub in names.items():
            if value == "{" + key + "}":
                return sub
        return value.format(**names) if "{" in value else value
    if isinstance(value, list):
        return [substitute(v, names) for v in cast("list[Any]", value)]
    if isinstance(value, dict):
        return {k: substitute(v, names) for k, v in cast("Json", value).items()}
    return value


def run_step(conn: Any, step: Json, names: dict[str, Any]) -> Json:
    """Run one probe step and record what happened (never raises).

    A ``get`` step with ``"store": "x"`` saves the value it read into ``names``
    so later steps can use ``{x}``.
    """
    import time

    from MCP_Server.commands import CommandName

    step = cast("Json", substitute(step, names))
    record: Json = {"step": step}
    try:
        if "wait" in step:
            time.sleep(float(step["wait"]))
            return record
        if "undo" in step:
            record["result"] = conn.send_command(CommandName.UNDO)
        elif "get" in step:
            record["result"] = conn.send_command(CommandName.LOM_GET, {"path": step["get"]})
            if "store" in step:
                # Later steps can use the value as {<store>}.
                names[str(step["store"])] = record["result"]["value"]
        elif "set" in step:
            params: Json = {"path": step["set"], "value": step["value"]}
            record["result"] = conn.send_command(CommandName.LOM_INVOKE, params)
        elif "call" in step:
            params = {"path": step["call"], "args": step.get("args", [])}
            if "store_as" in step:
                params["store_as"] = step["store_as"]
            record["result"] = conn.send_command(CommandName.LOM_INVOKE, params)
        record["ok"] = True
    except Exception as e:
        record["ok"] = False
        record["error"] = f"{type(e).__name__}: {e}"
    return record


def run_probes(
    plan_path: pathlib.Path, out_dir: pathlib.Path, only: list[str] | None
) -> pathlib.Path:
    from MCP_Server.commands import CommandName
    from MCP_Server.connection import ABLETON_HOST, ABLETON_PORT, AbletonConnection

    plan = load_json(plan_path)
    conn = AbletonConnection(host=ABLETON_HOST, port=ABLETON_PORT)
    if not conn.connect():
        sys.exit(f"Could not reach the Remote Script on {ABLETON_HOST}:{ABLETON_PORT}")
    version = conn.send_command(CommandName.INTROSPECT_API)["live_version"]
    tracks = conn.send_command(CommandName.GET_SESSION_INFO)["track_count"]
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="live-api-probe-"))
    wav = tmp / "probe-tone.wav"
    write_test_tone(wav)
    names: dict[str, Any] = {"n": tracks, "n1": tracks + 1, "n2": tracks + 2, "wav": str(wav)}
    log: Json = {"live_version": version, "plan": rel(plan_path), "original_track_count": tracks}
    try:
        log["setup"] = [run_step(conn, s, names) for s in plan.get("setup", [])]
        probes: list[Json] = []
        for probe in cast("list[Json]", plan["probes"]):
            if only and probe["id"] not in only:
                continue
            steps = [run_step(conn, s, names) for s in cast("list[Json]", probe["steps"])]
            probes.append({"id": probe["id"], "why": probe.get("why", ""), "steps": steps})
            failed = sum(not r.get("ok", True) for r in steps)
            print(f"{probe['id']}: {len(steps) - failed}/{len(steps)} steps ok")
        log["probes"] = probes
    finally:
        log["teardown"] = [run_step(conn, s, names) for s in plan.get("teardown", [])]
        after = conn.send_command(CommandName.GET_SESSION_INFO)["track_count"]
        log["track_count_after_teardown"] = after
        conn.disconnect()
        # Live writes a .asd analysis file next to any audio it loads.
        shutil.rmtree(tmp, ignore_errors=True)
    if after != tracks:
        print(f"WARNING: the set had {tracks} tracks and now has {after}; check it")
    # A partial run gets its own file so it never replaces the full log.
    suffix = "-" + "-".join(sorted(only)) if only else ""
    path = out_dir / f"probes-{version}{suffix}.json"
    write_json(path, log)
    print(f"-> {rel(path)}")
    return path


# ── bundled scripts ─────────────────────────────────────────────────────────

# Runs under Python 3.11 (the bytecode's version): loads every .pyc and counts,
# per top-level script package, which identifiers its code objects use.
_BUNDLED_SCANNER = r"""
import json, marshal, pathlib, sys
root = pathlib.Path(sys.argv[1])
usage = {}
failed = 0
def walk(code, names):
    names.update(code.co_names)
    for const in code.co_consts:
        if isinstance(const, str) and const.isidentifier():
            names.add(const)
        elif hasattr(const, "co_names"):
            walk(const, names)
per_package = {}
for pyc in root.rglob("*.pyc"):
    package = pyc.relative_to(root).parts[0]
    try:
        code = marshal.loads(pyc.read_bytes()[16:])
    except Exception:
        failed += 1
        continue
    walk(code, per_package.setdefault(package, set()))
for package, names in per_package.items():
    for name in names:
        usage.setdefault(name, []).append(package)
json.dump({"packages": sorted(per_package), "failed": failed,
           "usage": {k: sorted(v) for k, v in usage.items()}}, sys.stdout)
"""


def find_live_app(base: pathlib.Path) -> pathlib.Path:
    apps = sorted(base.glob("Ableton Live 1*.app"))
    if not apps:
        sys.exit(f"No Ableton Live app under {base}; pass --app")
    return apps[-1]


def scan_bundled(
    app: pathlib.Path, out_dir: pathlib.Path, version: str, api_names: set[str]
) -> pathlib.Path:
    """Count bundled packages per identifier, keeping only names in ``api_names``.

    The scripts use about 40,000 identifiers; nearly all are their own. Keeping
    the API's names cuts the file from 1.4 MB to what the report reads.
    """
    scripts = app / "Contents" / "App-Resources" / "MIDI Remote Scripts"
    if not scripts.is_dir():
        sys.exit(f"No MIDI Remote Scripts folder in {app}")
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
        f.write(_BUNDLED_SCANNER)
    try:
        proc = subprocess.run(
            ["uv", "run", "--no-project", "--python", "3.11", "python", "-I", f.name, scripts],
            check=True,
            capture_output=True,
            text=True,
        )
    finally:
        pathlib.Path(f.name).unlink()
    result = cast("Json", json.loads(proc.stdout))
    usage = cast("dict[str, list[str]]", result["usage"])
    result["usage"] = {k: v for k, v in usage.items() if k in api_names}
    result["app"] = app.name
    path = out_dir / f"bundled-usage-{version}.json"
    out_dir.mkdir(parents=True, exist_ok=True)
    write_json(path, result)
    print(
        f"{len(result['packages'])} bundled script packages "
        f"({result['failed']} unreadable .pyc) -> {rel(path)}"
    )
    return path


# ── what our Remote Script references ───────────────────────────────────────


def referenced_names(source: pathlib.Path) -> set[str]:
    """Attribute names and identifier-like strings the Remote Script uses.

    ``source`` is one file, or a directory (the Remote Script package) whose
    ``.py`` files are all scanned.

    Over-inclusive on purpose: ``getattr(track, "is_foldable")`` and
    ``_safe_song_property_of(track, "output_meter_left")`` reach the API through
    strings, so every identifier-shaped string constant counts too.
    """
    if source.is_dir():
        names: set[str] = set()
        for path in sorted(source.glob("*.py")):
            names |= referenced_names(path)
        return names
    tree = ast.parse(source.read_text(encoding="utf-8"))
    # The audit's own plumbing (the introspection walker, the lom_get/lom_invoke
    # probes) names API members generically; that is not coverage.
    for node in ast.walk(tree):
        if isinstance(node, ast.ClassDef | ast.Module):
            node.body = [
                n
                for n in node.body
                if not (isinstance(n, ast.FunctionDef) and n.name.startswith(AUDIT_PLUMBING))
            ]
    found: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            found.add(node.attr)
        elif (
            isinstance(node, ast.Constant)
            and isinstance(node.value, str)
            and node.value.isidentifier()
        ):
            found.add(node.value)
    return found


# ── installed stubs ─────────────────────────────────────────────────────────


def stub_dir() -> pathlib.Path | None:
    for candidate in ROOT.glob(".venv/lib/python*/site-packages/Live-stubs"):
        return candidate
    return None


def stub_members() -> dict[str, set[str]]:
    """``{qualname: member names}`` from the ``ableton-live-stubs`` .pyi files.

    Qualified the same way as the snapshot: ``Song`` for Live.Song.Song,
    ``Song.Quantization`` for another class in that module, ``Song.View`` for a
    nested class.
    """
    root = stub_dir()
    if root is None:
        return {}
    out: dict[str, set[str]] = {}

    def visit(cls: ast.ClassDef, qualname: str) -> None:
        names = out.setdefault(qualname, set())
        for node in cls.body:
            if isinstance(node, ast.FunctionDef | ast.AsyncFunctionDef):
                names.add(node.name)
            elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
                names.add(node.target.id)
            elif isinstance(node, ast.Assign):
                names.update(t.id for t in node.targets if isinstance(t, ast.Name))
            elif isinstance(node, ast.ClassDef):
                visit(node, f"{qualname}.{node.name}")
        names.difference_update({n for n in names if n.startswith("_")})

    for pyi in sorted(root.glob("*.pyi")):
        module = pyi.stem
        for node in ast.parse(pyi.read_text(encoding="utf-8")).body:
            if isinstance(node, ast.ClassDef):
                visit(node, node.name if node.name == module else f"{module}.{node.name}")
    return out


# ── report ──────────────────────────────────────────────────────────────────


@dataclass
class Member:
    cls: str
    name: str
    kind: str
    settable: bool
    doc: str
    referenced: bool
    shared: bool
    observable: bool
    bundled: int


@dataclass
class Audit:
    version: str
    members: list[Member] = field(default_factory=list[Member])
    enums: dict[str, dict[str, int]] = field(default_factory=dict[str, dict[str, int]])


def load_json(path: pathlib.Path) -> Json:
    return cast("Json", json.loads(path.read_text(encoding="utf-8")))


def write_json(path: pathlib.Path, data: object) -> None:
    path.write_text(json.dumps(data, indent=1, sort_keys=True) + "\n", encoding="utf-8")


def rel(path: pathlib.Path) -> str:
    try:
        return str(path.resolve().relative_to(ROOT))
    except ValueError:
        return str(path)


def api_classes(snapshot: Json) -> dict[str, Json]:
    """The snapshot's classes, without the modules in ``IGNORED_MODULES``."""
    classes = cast("dict[str, Json]", snapshot["classes"])
    return {
        q: c
        for q, c in classes.items()
        if not q.startswith(tuple(m + "." for m in IGNORED_MODULES))
    }


def build_audit(snapshot: Json, ours: set[str], bundled: Json | None) -> Audit:
    classes = api_classes(snapshot)
    audit = Audit(version=snapshot["live_version"])
    per_name = Counter(
        name for c in classes.values() for name in cast("Json", c.get("members", {}))
    )
    usage = cast("dict[str, list[str]]", bundled["usage"]) if bundled else {}
    for qualname, entry in sorted(classes.items()):
        if "enum" in entry:
            audit.enums[qualname] = cast("dict[str, int]", entry["enum"])
            continue
        members = cast("dict[str, Json]", entry.get("members", {}))
        for name, m in api_members(entry).items():
            audit.members.append(
                Member(
                    cls=qualname,
                    name=name,
                    kind=str(m.get("kind", "")),
                    settable=bool(m.get("settable", False)),
                    doc=str(m.get("doc", "")),
                    referenced=name in ours,
                    shared=per_name[name] >= SHARED_NAME_CLASSES,
                    observable=f"add_{name}_listener" in members,
                    bundled=len(usage.get(name, [])),
                )
            )
    return audit


def snapshot_names(snapshot: Json) -> set[str]:
    """Every member name in the snapshot, inherited ones included."""
    classes = cast("dict[str, Json]", snapshot["classes"])
    return {name for c in classes.values() for name in cast("Json", c.get("members", {}))}


def is_listener_plumbing(name: str) -> bool:
    """``add_x_listener``/``remove_x_listener``/``x_has_listener``: part of ``x``."""
    return (name.startswith(("add_", "remove_")) and name.endswith("_listener")) or name.endswith(
        "_has_listener"
    )


def api_members(entry: Json) -> dict[str, Json]:
    """The members a class defines itself, without listener plumbing.

    Boost.Python's ``dir()`` repeats every inherited member on each subclass
    (``can_compare_ab`` on all 20 device types) and each observable property
    brings three listener methods; the stubs and docs list neither, so
    comparing them would bury the real differences.
    """
    members = cast("dict[str, Json]", entry.get("members", {}))
    return {
        name: m
        for name, m in members.items()
        if m.get("own") is not False and not is_listener_plumbing(name)
    }


def first_line(doc: str) -> str:
    for line in doc.splitlines():
        line = line.strip()
        # Boost.Python docs open with the signature; the prose comes after.
        if line and not line.startswith(("(", "Live.")) and "->" not in line:
            return line.replace("|", "\\|")[:140]
    return ""


def diff_snapshots(old: Json, new: Json) -> list[str]:
    """Markdown lines describing what changed from ``old`` to ``new``."""
    a = cast("dict[str, Json]", old["classes"])
    b = cast("dict[str, Json]", new["classes"])
    lines: list[str] = []
    added_classes = sorted(set(b) - set(a))
    removed_classes = sorted(set(a) - set(b))
    if added_classes:
        lines.append("**New classes:** " + ", ".join(f"`{c}`" for c in added_classes))
    if removed_classes:
        lines.append("**Removed classes:** " + ", ".join(f"`{c}`" for c in removed_classes))
    for qualname in sorted(set(a) & set(b)):
        if "enum" in a[qualname] or "enum" in b[qualname]:
            ea = cast("dict[str, int]", a[qualname].get("enum", {}))
            eb = cast("dict[str, int]", b[qualname].get("enum", {}))
            if ea != eb:
                lines.append(f"- `{qualname}` enum: {ea} -> {eb}")
            continue
        ma = cast("dict[str, Json]", a[qualname].get("members", {}))
        mb = cast("dict[str, Json]", b[qualname].get("members", {}))
        for name in sorted(set(mb) - set(ma)):
            lines.append(f"- `{qualname}.{name}` added ({mb[name].get('kind')})")
        for name in sorted(set(ma) - set(mb)):
            lines.append(f"- `{qualname}.{name}` **removed**")
        for name in sorted(set(ma) & set(mb)):
            if ma[name].get("settable") != mb[name].get("settable"):
                lines.append(
                    f"- `{qualname}.{name}` settable: "
                    f"{ma[name].get('settable')} -> {mb[name].get('settable')}"
                )
    fa = cast("Json", old.get("functions", {}))
    fb = cast("Json", new.get("functions", {}))
    lines += [f"- function `{n}` added" for n in sorted(set(fb) - set(fa))]
    lines += [f"- function `{n}` **removed**" for n in sorted(set(fa) - set(fb))]
    return lines or ["No API changes."]


def compare_reference(snapshot: Json, ref: Json) -> tuple[list[str], list[str]]:
    """Members an external reference lists that the runtime lacks, and vice versa.

    ``ref`` is ``{"classes": {Name: {"properties": [{"name"}], "functions":
    [{"name"}]}}}``. A reference class is matched to a runtime class by full
    name, then by its last component (``Sample`` for ``SimplerDevice.Sample``).
    """
    classes = api_classes(snapshot)
    by_tail: dict[str, str] = {}
    for qualname in classes:
        by_tail.setdefault(qualname.rsplit(".", 1)[-1], qualname)
    missing_at_runtime: list[str] = []
    not_in_reference: list[str] = []
    for ref_name, ref_cls in sorted(cast("dict[str, Json]", ref.get("classes", {})).items()):
        qualname = ref_name if ref_name in classes else by_tail.get(ref_name.rsplit(".", 1)[-1])
        if qualname is None:
            missing_at_runtime.append(f"`{ref_name}` (whole class)")
            continue
        runtime = set(api_members(classes[qualname]))
        listed: set[str] = set()
        for key in ("properties", "functions", "children"):
            for item in cast("list[Any]", ref_cls.get(key, [])):
                name = cast("Json", item).get("name") if isinstance(item, dict) else item
                if isinstance(name, str) and name.isidentifier():
                    listed.add(name)
        missing_at_runtime += [f"`{qualname}.{n}`" for n in sorted(listed - runtime)]
        not_in_reference += [f"`{qualname}.{n}`" for n in sorted(runtime - listed)]
    return missing_at_runtime, not_in_reference


def render_report(
    snapshot: Json,
    audit: Audit,
    stubs: dict[str, set[str]],
    bundled: Json | None,
    previous: Json | None,
    refs: dict[str, Json],
    probes: Json | None = None,
    probes_path: pathlib.Path | None = None,
) -> str:
    out: list[str] = []
    total = len(audit.members)
    referenced = [m for m in audit.members if m.referenced]
    confident = [m for m in referenced if not m.shared]
    out.append(f"# Live API coverage: Live {audit.version}")
    out.append("")
    out.append(
        f"Generated by `scripts/live_api_audit.py` from the running Live "
        f"(Python {snapshot.get('python_version')}, Remote Script "
        f"{snapshot.get('remote_script_version')}). Regenerate after a Live update "
        f"with `just api-audit`."
    )
    out.append("")
    out.append("## Summary")
    out.append("")
    classes = api_classes(snapshot)
    out.append(f"- Classes: {len(classes) - len(audit.enums)}; enums: {len(audit.enums)}")
    out.append(f"- Members (properties and methods, listener plumbing excluded): {total}")
    out.append(
        f"- Referenced by name in our Remote Script: {len(referenced)} "
        f"({len(confident)} with a name unique enough to be confident)"
    )
    out.append(
        f"- Observable (has an `add_*_listener`): "
        f"{sum(m.observable for m in audit.members)}; "
        f"our Remote Script registers listeners: "
        f"{'yes' if any(n.startswith('add_') for n in referenced_names(REMOTE_SCRIPT) if n.endswith('_listener')) else 'no'}"
    )
    if bundled:
        out.append(
            f"- Bundled-script usage counts from {len(bundled['packages'])} script "
            f"packages in {bundled.get('app')}"
        )
    out.append("")
    out.append(
        "A member counts as referenced when its name appears in the Remote Script "
        "as an attribute or identifier string. Names defined on "
        f"{SHARED_NAME_CLASSES}+ classes (`name`, `color`, ...) are marked "
        "*shared*: the match may come from another class."
    )
    out.append("")

    out.append("## Coverage by class")
    out.append("")
    out.append("| Class | Members | Referenced | Unreferenced |")
    out.append("|---|---:|---:|---|")
    by_class: dict[str, list[Member]] = {}
    for m in audit.members:
        by_class.setdefault(m.cls, []).append(m)
    for qualname, ms in sorted(by_class.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        unref = [m.name for m in ms if not m.referenced]
        shown = ", ".join(f"`{n}`" for n in unref[:12]) + (" ..." if len(unref) > 12 else "")
        out.append(f"| `{qualname}` | {len(ms)} | {len(ms) - len(unref)} | {shown} |")
    out.append("")

    out.append("## Unreferenced members, most used by Ableton's own scripts first")
    out.append("")
    out.append(
        "Bundled = how many of Ableton's bundled control-surface packages use the "
        "name (any class). Set = settable property. Obs = has a listener."
    )
    out.append("")
    out.append("| Member | Kind | Set | Obs | Bundled | Doc |")
    out.append("|---|---|:-:|:-:|---:|---|")
    unreferenced = sorted(
        (m for m in audit.members if not m.referenced),
        key=lambda m: (-m.bundled, m.cls, m.name),
    )
    for m in unreferenced:
        out.append(
            f"| `{m.cls}.{m.name}` | {m.kind} | {'✓' if m.settable else ''} | "
            f"{'✓' if m.observable else ''} | {m.bundled} | {first_line(m.doc)} |"
        )
    out.append("")

    out.append("## Runtime versus the installed stubs")
    out.append("")
    if not stubs:
        out.append("No `ableton-live-stubs` found in `.venv`.")
    else:
        runtime_only: list[str] = []
        stub_only: list[str] = []
        for qualname, entry in sorted(classes.items()):
            if "enum" in entry:
                continue
            runtime = set(api_members(entry))
            if qualname not in stubs:
                runtime_only.append(f"`{qualname}` (whole class)")
                continue
            runtime_only += [f"`{qualname}.{n}`" for n in sorted(runtime - stubs[qualname])]
            # A stub lists inherited members only on the base class.
            everything = set(cast("Json", entry.get("members", {})))
            stub_only += [f"`{qualname}.{n}`" for n in sorted(stubs[qualname] - everything)]
        stub_only += [
            f"`{q}` (whole class)"
            for q in sorted(set(stubs) - set(classes))
            if not q.startswith(tuple(m + "." for m in IGNORED_MODULES))
        ]
        out.append(f"In Live but not in the stubs ({len(runtime_only)}):")
        out.append("")
        out.append(", ".join(runtime_only) or "none")
        out.append("")
        out.append(f"In the stubs but not in Live ({len(stub_only)}):")
        out.append("")
        out.append(", ".join(stub_only) or "none")
    out.append("")

    for ref_name, ref in sorted(refs.items()):
        missing, extra = compare_reference(snapshot, ref)
        out.append(f"## Runtime versus {ref_name}")
        out.append("")
        if ref.get("source"):
            out.append(f"Source: {ref['source']}")
            out.append("")
        out.append(f"Listed by the reference but absent from this Live ({len(missing)}):")
        out.append("")
        out.append(", ".join(missing) or "none")
        out.append("")
        out.append(f"In this Live but not in the reference ({len(extra)}):")
        out.append("")
        out.append(", ".join(extra) or "none")
        out.append("")

    if previous is not None:
        out.append(f"## Changes since Live {previous.get('live_version')}")
        out.append("")
        out += diff_snapshots(previous, snapshot)
        out.append("")

    if probes is not None and probes_path is not None:
        out.append("## Probes in the running Live")
        out.append("")
        out.append(
            f"From `{rel(probes_path)}` (plan `{probes.get('plan')}`); every step's "
            "full result is in that file."
        )
        out.append("")
        out.append("| Probe | Steps ok | Failures |")
        out.append("|---|---:|---|")
        for probe in cast("list[Json]", probes.get("probes", [])):
            steps = cast("list[Json]", probe["steps"])
            bad = [r for r in steps if not r.get("ok", True)]
            failures = "; ".join(
                f"`{r['step'].get('call') or r['step'].get('get') or r['step'].get('set')}"
                f"{tuple(r['step'].get('args', [])) or ''}`: {r.get('error', '')}"
                for r in bad
            ).replace("|", "\\|")
            out.append(f"| `{probe['id']}` | {len(steps) - len(bad)}/{len(steps)} | {failures} |")
        out.append("")

    out.append("## Enums")
    out.append("")
    for qualname, values in sorted(audit.enums.items()):
        body = ", ".join(f"{k}={v}" for k, v in sorted(values.items(), key=lambda kv: kv[1]))
        out.append(f"- `{qualname}`: {body}")
    out.append("")
    return "\n".join(out)


def latest_snapshot(out_dir: pathlib.Path) -> pathlib.Path:
    def key(p: pathlib.Path) -> tuple[tuple[int, ...], bool]:
        # live-12.4.16.json or live-12.4.16-suite.json; at one version, the
        # one that names its edition is the newer.
        version, _, edition = p.stem.removeprefix("live-").partition("-")
        return tuple(int(x) for x in version.split(".")), bool(edition)

    snaps = sorted(out_dir.glob("live-*.json"), key=key)
    if not snaps:
        sys.exit(f"No snapshot in {rel(out_dir)}; run `snapshot` first")
    return snaps[-1]


def write_report(args: argparse.Namespace) -> pathlib.Path:
    out_dir = cast("pathlib.Path", args.out)
    snap_path = cast("pathlib.Path | None", args.snapshot) or latest_snapshot(out_dir)
    snapshot = load_json(snap_path)
    version = cast("str", snapshot["live_version"])
    bundled_path = out_dir / f"bundled-usage-{version}.json"
    bundled = load_json(bundled_path) if bundled_path.exists() else None
    previous = load_json(args.previous) if args.previous else None
    refs: dict[str, Json] = {}
    # The stored references (docs/live-api/refs/) unless --ref names others.
    ref_paths = cast("list[pathlib.Path] | None", args.ref) or sorted(
        (out_dir / "refs").glob("*.json")
    )
    for ref_path in ref_paths:
        refs[ref_path.stem] = load_json(ref_path)
    audit = build_audit(snapshot, referenced_names(REMOTE_SCRIPT), bundled)
    probes_path = out_dir / f"probes-{version}.json"
    probes = load_json(probes_path) if probes_path.exists() else None
    report = render_report(
        snapshot, audit, stub_members(), bundled, previous, refs, probes, probes_path
    )
    path = out_dir / f"coverage-{version}.md"
    path.write_text(report, encoding="utf-8")
    unref = sum(not m.referenced for m in audit.members)
    print(f"{len(audit.members)} members, {unref} unreferenced -> {rel(path)}")
    return path


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0] if __doc__ else "")
    parser.add_argument("--out", type=pathlib.Path, default=OUT_DIR, help="output directory")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("snapshot", help="dump the running Live's API")
    p_bundled = sub.add_parser("bundled", help="scan Ableton's bundled scripts")
    p_bundled.add_argument("--app", type=pathlib.Path, help="the Ableton Live .app")
    p_bundled.add_argument("--version", help="label (default: latest snapshot's version)")
    p_report = sub.add_parser("report", help="write the coverage report")
    p_report.add_argument("--snapshot", type=pathlib.Path, help="default: newest in --out")
    p_report.add_argument("--previous", type=pathlib.Path, help="an older snapshot to diff")
    p_report.add_argument(
        "--ref",
        type=pathlib.Path,
        action="append",
        help="external reference JSON ({classes: {Name: {properties, functions}}}); "
        "repeatable; default: every file in <out>/refs/",
    )
    p_probe = sub.add_parser("probe", help="run the probe plan against the running Live")
    p_probe.add_argument("--plan", type=pathlib.Path, help="default: <out>/probes.json")
    p_probe.add_argument("--only", action="append", help="run only this probe id; repeatable")
    p_diff = sub.add_parser("diff", help="compare two snapshots")
    p_diff.add_argument("old", type=pathlib.Path)
    p_diff.add_argument("new", type=pathlib.Path)
    args = parser.parse_args(argv)
    out_dir = cast("pathlib.Path", args.out)

    if args.command == "snapshot":
        take_snapshot(out_dir)
    elif args.command == "bundled":
        snapshot = load_json(latest_snapshot(out_dir))
        version = args.version or snapshot["live_version"]
        app = args.app or find_live_app(DEFAULT_APP)
        scan_bundled(app, out_dir, version, snapshot_names(snapshot))
    elif args.command == "report":
        write_report(args)
    elif args.command == "probe":
        run_probes(args.plan or out_dir / "probes.json", out_dir, args.only)
    elif args.command == "diff":
        print("\n".join(diff_snapshots(load_json(args.old), load_json(args.new))))


if __name__ == "__main__":
    main()
