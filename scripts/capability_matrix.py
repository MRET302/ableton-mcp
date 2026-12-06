"""What Live 12 can do, set against what this MCP server can do, measured.

Writes ``docs/live-api/capability-matrix-<version>.md`` from:

- ``docs/live-api/capability-map.toml``: the curated rows. One row is one
  operation a person does in Live ("set a send level"), with the Reference
  Manual section that documents it, the Live API members it needs, and the MCP
  tools that do it.
- the tool registry (every ``@tool`` in ``MCP_Server/tools/``) and the commands
  each tool sends;
- the API snapshot (``docs/live-api/live-<version>-suite.json``, from
  ``scripts/live_api_audit.py snapshot``);
- the fidelity matrix (``data/fidelity/fidelity-<version>-suite.json``): did a
  property's write round-trip, and can it be undone;
- ``scripts/live_check.py``: which commands the end-to-end check exercises;
- ``docs/live-api/presets-<version>.json`` (``scan-presets``): per device, the
  automatable parameters and the settings that are not parameters, read from
  Live's Core Library presets.

A row's status is computed, never claimed:

``api-limit``
    Live's Python API has no member for it (the row lists none). The row says
    what to do instead (a preset, an .als edit, Max for Live, by hand).
``lom-only``
    The API has it but no dedicated tool does it; ``lom_get``/``lom_invoke``
    reach it generically (send them through the `batch` tool).
``mcp-missing``
    The API has it but nothing in the server can do it yet: a module function
    (``Live.Conversions.*``; computed), or a method ``lom_invoke`` can't call
    (set explicitly in the map).
``untested``
    A tool does it, but neither the fidelity matrix nor ``live_check``
    verifies it against Live.
``covered``
    A tool does it, and Live verified it: a claimed property round-trips in the
    fidelity matrix, or ``live_check`` runs one of the tool's commands.

``check`` (and ``tests/test_capability_matrix.py``) fails when a registered
tool has no row, a row names a tool that doesn't exist, or an API member is
neither claimed by a row nor ignored with a reason.

Typical use::

    uv run python scripts/capability_matrix.py scan-presets   # needs Live Suite installed
    uv run python scripts/capability_matrix.py render
    uv run python scripts/capability_matrix.py check
"""

from __future__ import annotations

import argparse
import ast
import fnmatch
import gzip
import json
import os
import pathlib
import sys
import tomllib
import xml.etree.ElementTree as ET
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import Any, cast

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from scripts.live_api_audit import IGNORED_MODULES, api_classes, api_members

LIVE_API = ROOT / "docs" / "live-api"
MAP_FILE = LIVE_API / "capability-map.toml"
TOOLS_DIR = ROOT / "MCP_Server" / "tools"
LIVE_CHECK = ROOT / "scripts" / "live_check.py"
FIDELITY_DIR = ROOT / "data" / "fidelity"
DEFAULT_APP = pathlib.Path("/Applications/Ableton Live 12 Suite.app")

STATUSES = ("covered", "untested", "lom-only", "mcp-missing", "api-limit")
# The matrix's order of areas: a session's workflow, from the song to the render.
AREAS = (
    "Song & transport", "Session & scenes", "Clips", "MIDI notes & MIDI Tools",
    "Warping & audio clips", "Arrangement", "Automation & envelopes",
    "Recording & comping", "Tracks & mixing", "Routing & sidechain",
    "Racks & drum racks", "Devices (generic)", "Instruments", "Audio effects",
    "MIDI effects", "Tempo, key & tuning", "Grooves", "Browser & files",
    "Rendering & export", "Views & app", "Listening & analysis", "Events",
)  # fmt: skip
# Fidelity outcomes that mean "the value Live keeps is the value written, or a
# documented transformation of it".
ROUNDTRIP_OK = ("exact", "close", "clamped", "quantized")

type Json = dict[str, Any]


# ── inputs ──────────────────────────────────────────────────────────────────


@dataclass
class Tool:
    name: str
    module: str
    commands: set[str] = field(default_factory=lambda: set[str]())


def _decorated_as_tool(fn: ast.FunctionDef | ast.AsyncFunctionDef) -> bool:
    for dec in fn.decorator_list:
        target = dec.func if isinstance(dec, ast.Call) else dec
        if isinstance(target, ast.Name) and target.id == "tool":
            return True
        if isinstance(target, ast.Attribute) and target.attr == "tool":
            return True
    return False


def _command_names(node: ast.AST, aliases: tuple[str, ...] = ("CommandName", "C")) -> set[str]:
    found: set[str] = set()
    for sub in ast.walk(node):
        if (
            isinstance(sub, ast.Attribute)
            and isinstance(sub.value, ast.Name)
            and sub.value.id in aliases
        ):
            found.add(sub.attr)
    return found


def registry_tools(tools_dir: pathlib.Path = TOOLS_DIR) -> dict[str, Tool]:
    """Every ``@tool`` function in the server, with the commands it names.

    Commands sent through a module-level helper are attributed to the tools
    that call the helper.
    """
    tools: dict[str, Tool] = {}
    for path in sorted(tools_dir.glob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        helpers: dict[str, set[str]] = {}
        funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)]
        for fn in funcs:
            if not _decorated_as_tool(fn):
                helpers[fn.name] = _command_names(fn)
        for fn in funcs:
            if not _decorated_as_tool(fn):
                continue
            cmds = _command_names(fn)
            for sub in ast.walk(fn):
                if isinstance(sub, ast.Call) and isinstance(sub.func, ast.Name):
                    cmds |= helpers.get(sub.func.id, set())
            tools[fn.name] = Tool(fn.name, path.stem, cmds)
    return tools


def live_check_commands(path: pathlib.Path = LIVE_CHECK) -> set[str]:
    return _command_names(ast.parse(path.read_text(encoding="utf-8")))


@dataclass(frozen=True)
class ApiMember:
    cls: str
    name: str
    kind: str
    settable: bool

    @property
    def key(self) -> str:
        return f"{self.cls}:{self.name}"


def snapshot_members(snapshot: Json) -> list[ApiMember]:
    out: list[ApiMember] = []
    for qualname, entry in sorted(api_classes(snapshot).items()):
        if "enum" in entry:
            continue
        for name, m in api_members(entry).items():
            out.append(
                ApiMember(qualname, name, str(m.get("kind", "")), bool(m.get("settable", False)))
            )
    # Module-level functions (``Live.Conversions.sliced_simpler_to_drum_rack``):
    # ``lom_invoke`` paths start at ``song``/``application``, so it can't call them.
    for qualname in sorted(cast("Json", snapshot.get("functions", {}))):
        module, _, name = qualname.rpartition(".")
        if module and not module.startswith(IGNORED_MODULES):
            out.append(ApiMember(module, name, "function", False))
    return out


@dataclass
class Fidelity:
    roundtrip: str
    undoable: str
    paths: int


# Worst first, so the aggregate over several examined objects is the worst one.
_ROUNDTRIP_ORDER = ("refused", "differs", "quantized", "clamped", "close", "exact", "n/a")
_UNDO_ORDER = ("no", "unclear", "yes", "n/a")


def fidelity_by_property(data: Json) -> dict[str, Fidelity]:
    """``Class:prop`` → the worst round-trip and undo outcome over its rows."""
    out: dict[str, Fidelity] = {}
    for row in cast("list[Json]", data.get("rows", [])):
        key = f"{row['cls']}:{row['prop']}"
        rt, undo = str(row.get("roundtrip", "n/a")), str(row.get("undoable", "n/a"))
        prev = out.get(key)
        if prev is None:
            out[key] = Fidelity(rt, undo, 1)
            continue
        if _ROUNDTRIP_ORDER.index(rt) < _ROUNDTRIP_ORDER.index(prev.roundtrip):
            prev.roundtrip = rt
        if _UNDO_ORDER.index(undo) < _UNDO_ORDER.index(prev.undoable):
            prev.undoable = undo
        prev.paths += 1
    return out


def _latest(pattern: str, directory: pathlib.Path) -> pathlib.Path | None:
    found = sorted(directory.glob(pattern))
    return found[-1] if found else None


# ── the map ─────────────────────────────────────────────────────────────────


@dataclass
class Row:
    area: str
    feature: str
    operation: str
    manual: str
    api: list[str]
    tools: list[str]
    status: str | None
    workaround: str
    note: str


@dataclass
class CapabilityMap:
    live_version: str
    rows: list[Row]
    ignore: list[tuple[list[str], str]]
    infrastructure: dict[str, str]
    # browser name → (category, class in .als/presets, device-specific API class or "")
    devices: dict[str, tuple[str, str, str]]


def load_map(path: pathlib.Path = MAP_FILE) -> CapabilityMap:
    raw = tomllib.loads(path.read_text(encoding="utf-8"))
    rows = [
        Row(
            area=str(r["area"]),
            feature=str(r["feature"]),
            operation=str(r.get("operation", "")),
            manual=str(r.get("manual", "")),
            api=[str(a) for a in cast("list[Any]", r.get("api", []))],
            tools=[str(t) for t in cast("list[Any]", r.get("tools", []))],
            status=cast("str | None", r.get("status")),
            workaround=str(r.get("workaround", "")),
            note=str(r.get("note", "")),
        )
        for r in cast("list[Json]", raw.get("row", []))
    ]
    ignore = [
        ([str(a) for a in cast("list[Any]", i["api"])], str(i["reason"]))
        for i in cast("list[Json]", raw.get("ignore", []))
    ]
    return CapabilityMap(
        live_version=str(raw["live_version"]),
        rows=rows,
        ignore=ignore,
        infrastructure={
            str(k): str(v) for k, v in cast("Json", raw.get("infrastructure", {})).items()
        },
        devices={
            str(name): (str(cat), str(d["cls"]), str(d.get("api", "")))
            for cat, entries in cast("Json", raw.get("devices", {})).items()
            for name, d in cast("dict[str, Json]", entries).items()
        },
    )


def matches(pattern: str, member: ApiMember) -> bool:
    """``Class:member`` patterns, shell-style; ``Class`` alone means every member."""
    if ":" not in pattern:
        pattern += ":*"
    cls_pat, mem_pat = pattern.split(":", 1)
    return fnmatch.fnmatchcase(member.cls, cls_pat) and fnmatch.fnmatchcase(member.name, mem_pat)


# ── evaluation ──────────────────────────────────────────────────────────────


@dataclass
class Evaluated:
    row: Row
    status: str
    verified: str
    members: list[ApiMember]


@dataclass
class Context:
    cmap: CapabilityMap
    tools: dict[str, Tool]
    members: list[ApiMember]
    fidelity: dict[str, Fidelity]
    checked_commands: set[str]
    presets: Json


def build_context(map_file: pathlib.Path = MAP_FILE) -> Context:
    cmap = load_map(map_file)
    version = cmap.live_version
    snap_path = LIVE_API / f"live-{version}-suite.json"
    if not snap_path.exists():
        snap_path = LIVE_API / f"live-{version}.json"
    snapshot = cast("Json", json.loads(snap_path.read_text(encoding="utf-8")))
    fid_path = FIDELITY_DIR / f"fidelity-{version}-suite.json"
    if not fid_path.exists():
        fid_path = _latest("fidelity-*.json", FIDELITY_DIR)
    fidelity = (
        fidelity_by_property(cast("Json", json.loads(fid_path.read_text(encoding="utf-8"))))
        if fid_path
        else {}
    )
    presets_path = LIVE_API / f"presets-{version}.json"
    presets = (
        cast("Json", json.loads(presets_path.read_text(encoding="utf-8")))
        if presets_path.exists()
        else {}
    )
    return Context(
        cmap,
        registry_tools(),
        snapshot_members(snapshot),
        fidelity,
        live_check_commands(),
        presets,
    )


def evaluate(row: Row, ctx: Context) -> Evaluated:
    members = [m for m in ctx.members if any(matches(p, m) for p in row.api)]
    verified_by: list[str] = []
    for m in members:
        fid = ctx.fidelity.get(m.key)
        if fid and fid.roundtrip in ROUNDTRIP_OK:
            undo = "" if fid.undoable in ("n/a", "unclear") else f", undo {fid.undoable}"
            verified_by.append(f"fidelity {fid.roundtrip}{undo}")
            break
    for name in row.tools:
        tool = ctx.tools.get(name)
        if tool and tool.commands & ctx.checked_commands:
            verified_by.append("live_check")
            break
    verified = "; ".join(verified_by)
    if row.status:
        status = row.status
    elif not row.api:
        status = "api-limit"
    elif not row.tools and members and all(m.kind == "function" for m in members):
        status = "mcp-missing"  # module functions are out of lom_invoke's reach
    elif not row.tools:
        status = "lom-only"
    elif verified:
        status = "covered"
    else:
        status = "untested"
    return Evaluated(row, status, verified, members)


def problems(ctx: Context) -> list[str]:
    """Everything that makes the map incomplete or wrong; empty when it is sound."""
    out: list[str] = []
    named = {t for r in ctx.cmap.rows for t in r.tools}
    for name in sorted(set(ctx.tools) - named - set(ctx.cmap.infrastructure)):
        out.append(f"tool {name} ({ctx.tools[name].module}) has no row")
    for name in sorted((named | set(ctx.cmap.infrastructure)) - set(ctx.tools)):
        out.append(f"tool {name} is named in the map but not registered")
    patterns = [p for r in ctx.cmap.rows for p in r.api] + [
        p for pats, _ in ctx.cmap.ignore for p in pats
    ]
    for m in ctx.members:
        if not any(matches(p, m) for p in patterns):
            out.append(f"API member {m.key} ({m.kind}) has no row and is not ignored")
    for r in ctx.cmap.rows:
        if r.area not in AREAS:
            out.append(f"row {r.feature} / {r.operation}: unknown area {r.area!r}")
        if r.status and r.status not in STATUSES:
            out.append(f"row {r.feature} / {r.operation}: unknown status {r.status!r}")
        if not r.api and not (r.workaround or r.note):
            out.append(f"row {r.feature} / {r.operation}: api-limit needs a workaround or note")
        for p in r.api:
            if not any(matches(p, m) for m in ctx.members):
                out.append(f"row {r.feature} / {r.operation}: {p} matches no API member")
    return out


# ── presets (Core Library) ──────────────────────────────────────────────────

# Device-element children that are UI or file plumbing, not settings.
_PLUMBING = {
    "LomId", "LomIdView", "IsExpanded", "BreakoutIsExpanded", "ModulationSourceCount",
    "Pointee", "LastSelectedTimeableIndex", "LastSelectedClipEnvelopeIndex",
    "LockedScripts", "IsFolded", "ShouldShowPresetName", "UserName", "Annotation",
    "SourceContext", "OverwriteProtectionNumber", "LastPresetRef", "ViewData",
    "ParametersListWrapper", "MpePitchBendUsesTuning", "ViewStateSesstionClip",
    "IsFoldedOut", "FileRef", "Id", "AutomationTarget", "ModulationTarget",
    "MidiControllerRange", "MidiCCOnOffThresholds", "ArrangerAutomation", "Events",
    # view state, not sound
    "CurrentTab", "ViewMode", "IsOutputCurveVisible", "Global_SerialNumber",
    "SelectedPage", "IsSelected", "ExpandedState", "ShowsZoneEditor",
}  # fmt: skip


def _is_device(el: ET.Element) -> bool:
    return el.find("ParametersListWrapper") is not None


def _device_fields(dev: ET.Element) -> tuple[dict[str, str], dict[str, str]]:
    """(automatable parameters, other settings) of one device element, by path."""
    params: dict[str, str] = {}
    settings: dict[str, str] = {}

    def walk(el: ET.Element, path: list[str], depth: int) -> None:
        for ch in el:
            if _is_device(ch) or ch.tag in _PLUMBING:
                continue
            here = "/".join([*path, ch.tag])
            if ch.tag == "SampleRef":  # which sample is loaded: one setting
                ref = ch.find("FileRef/RelativePath")
                settings[here] = ref.get("Value", "") if ref is not None else ""
                continue
            man = ch.find("Manual")
            if man is not None and ch.find("AutomationTarget") is not None:
                params[here] = man.get("Value", "")
            elif "Value" in ch.attrib and len(ch) == 0:
                settings[here] = ch.get("Value", "")
            elif len(ch) and depth < 4:
                walk(ch, [*path, ch.tag], depth + 1)

    walk(dev, [], 0)
    return params, settings


def scan_presets(app: pathlib.Path, version: str) -> pathlib.Path:
    """Read every Core Library preset; write ``presets-<version>.json``.

    Per device class: the browser name, how many presets use it, the preset
    names, its automatable parameters, and its non-parameter settings whose
    value differs between presets (a setting Ableton's sound designers change,
    so one an agent may need to set).
    """
    library = app / "Contents" / "App-Resources" / "Core Library"
    ui_name: dict[str, Counter[str]] = defaultdict(Counter)
    names: dict[str, list[str]] = defaultdict(list)
    instances: Counter[str] = Counter()
    params: dict[str, set[str]] = defaultdict(set)
    settings: dict[str, dict[str, set[str]]] = defaultdict(lambda: defaultdict(set))
    for dirpath, _, files in os.walk(library):
        for fname in files:
            if not fname.endswith((".adv", ".adg")):
                continue
            path = pathlib.Path(dirpath) / fname
            rel = path.relative_to(library).parts
            with gzip.open(path) as fh:
                root = ET.fromstring(fh.read())
            devices = [el for el in root.iter() if _is_device(el)]
            if rel[0] == "Devices" and fname.endswith(".adv") and len(rel) >= 4 and devices:
                ui_name[devices[0].tag][rel[2]] += 1
                names[devices[0].tag].append(fname[:-4])
            for dev in devices:
                instances[dev.tag] += 1
                p, s = _device_fields(dev)
                params[dev.tag] |= set(p)
                for k, v in s.items():
                    settings[dev.tag][k].add(v)
    out: Json = {
        "live_version": version,
        "source": f"{library.name} of {app.name}",
        "classes": {
            cls: {
                "browser_name": ui_name[cls].most_common(1)[0][0] if ui_name[cls] else None,
                "instances": instances[cls],
                "preset_names": sorted(names[cls]),
                "parameters": len(params[cls]),
                "settings_varied": sorted(k for k, vs in settings[cls].items() if len(vs) > 1),
            }
            for cls in sorted(instances)
        },
    }
    dest = LIVE_API / f"presets-{version}.json"
    dest.write_text(json.dumps(out, indent=1) + "\n", encoding="utf-8")
    return dest


# ── rendering ───────────────────────────────────────────────────────────────


def _cell(text: str) -> str:
    return text.replace("|", "\\|").replace("\n", " ")


def _api_cell(e: Evaluated) -> str:
    if not e.row.api:
        return "—"
    shown = ", ".join(f"`{p}`" for p in e.row.api[:3])
    return shown + (" …" if len(e.row.api) > 3 else "")


def render(ctx: Context) -> str:
    evaluated = [evaluate(r, ctx) for r in ctx.cmap.rows]
    version = ctx.cmap.live_version
    lines: list[str] = [
        f"# Capability matrix: Live {version} Suite × ableton-mcp",
        "",
        "Generated by `scripts/capability_matrix.py render` from",
        "[`capability-map.toml`](capability-map.toml); edit the map, not this file.",
        "Statuses are computed (see the script's docstring):",
        "",
        "- `covered`: a tool does it and Live verified it (fidelity round-trip or `live_check`).",
        "- `untested`: a tool does it; nothing has verified it against Live.",
        "- `lom-only`: the API has it, no dedicated tool; `lom_get`/`lom_invoke` through `batch` reach it.",
        "- `mcp-missing`: the API has it, the server can't do it yet.",
        "- `api-limit`: Live's Python API can't; the row says what to do instead.",
        "",
        f"Measured on {version} Suite. Manual sections are the Live 12 Reference Manual's.",
        "",
        "## Summary",
        "",
        "| Area | " + " | ".join(STATUSES) + " | rows |",
        "|---|" + "---:|" * (len(STATUSES) + 1),
    ]
    by_area: dict[str, list[Evaluated]] = {a: [] for a in AREAS}
    for e in evaluated:
        by_area.setdefault(e.row.area, []).append(e)
    by_area = {a: es for a, es in by_area.items() if es}
    totals: Counter[str] = Counter()
    for area, es in by_area.items():
        c = Counter(e.status for e in es)
        totals.update(c)
        lines.append(
            f"| {area} | " + " | ".join(str(c[s] or "") for s in STATUSES) + f" | {len(es)} |"
        )
    lines.append(
        "| **All** | "
        + " | ".join(f"**{totals[s]}**" for s in STATUSES)
        + f" | **{len(evaluated)}** |"
    )
    lines += [
        "",
        (
            f"Tools: {len(ctx.tools)} registered, all mapped. API members: "
            f"{len(ctx.members)} (listener plumbing excluded), all claimed or ignored "
            "with a reason (`check` enforces both)."
        ),
        "",
    ]
    for area, es in by_area.items():
        lines += [
            f"## {area}",
            "",
            "| Feature | Operation | Manual | Live API | MCP tools | Verified | Status | Workaround / note |",
            "|---|---|---|---|---|---|---|---|",
        ]
        for e in es:
            r = e.row
            tools = ", ".join(f"`{t}`" for t in r.tools) or "—"
            extra = "; ".join(x for x in (r.workaround, r.note) if x)
            lines.append(
                f"| {_cell(r.feature)} | {_cell(r.operation)} | {r.manual and '§' + r.manual} "
                f"| {_api_cell(e)} | {tools} | {e.verified or '—'} | `{e.status}` | {_cell(extra)} |"
            )
        lines.append("")
    lines += _render_devices(ctx)
    lines += [
        "## Infrastructure tools",
        "",
        "Tools that serve the agent rather than a Live feature:",
        "",
    ]
    lines += [f"- `{t}`: {why}" for t, why in sorted(ctx.cmap.infrastructure.items())]
    lines += ["", "## Ignored API members", ""]
    for pats, reason in ctx.cmap.ignore:
        lines.append(f"- {', '.join(f'`{p}`' for p in pats)}: {reason}")
    return "\n".join(lines) + "\n"


def _render_devices(ctx: Context) -> list[str]:
    classes = cast("Json", ctx.presets.get("classes", {}))
    if not ctx.cmap.devices:
        return []
    api_classes_present = {m.cls for m in ctx.members}
    lines = [
        "## Devices",
        "",
        "Every device in Live's browser loads by name (`insert_device`, `load_browser_item`) and",
        "exposes its automatable parameters as `DeviceParameter`s (`get_device_parameters`,",
        "`set_device_parameter_by_name`). *Settings outside parameters* differ between Ableton's",
        "Core Library presets but are not automatable parameters (`scan-presets`; view state",
        "and sample metadata removed): only a device-specific API class reaches them, so a",
        "device with settings and no such class is set through a preset. Max for Live devices",
        "share one class per kind, so their counts are for all of them together.",
        "",
        "| Category | Device | Class | Presets | Parameters | Settings outside parameters | Device API |",
        "|---|---|---|---:|---:|---|---|",
    ]
    for name, (cat, cls, api) in ctx.cmap.devices.items():
        info = cast("Json", classes.get(cls, {}))
        varied = cast("list[str]", info.get("settings_varied", []))
        shown = ", ".join(f"`{v}`" for v in varied[:5]) + (
            f" … (+{len(varied) - 5})" if len(varied) > 5 else ""
        )
        if api and api not in api_classes_present:
            api_cell = f"`{api}` (not in snapshot)"
        else:
            api_cell = f"`{api}`" if api else "—"
        lines.append(
            f"| {cat} | {name} | `{cls}` | {info.get('instances', '—')} "
            f"| {info.get('parameters', '—')} | {shown or '—'} | {api_cell} |"
        )
    lines.append("")
    return lines


# ── CLI ─────────────────────────────────────────────────────────────────────


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_scan = sub.add_parser("scan-presets", help="read Live's Core Library presets")
    p_scan.add_argument("--app", type=pathlib.Path, default=DEFAULT_APP)
    for name, text in (
        ("render", "write the matrix (fails if check fails)"),
        ("check", "report what the map is missing"),
    ):
        p = sub.add_parser(name, help=text)
        p.add_argument("--map", type=pathlib.Path, default=MAP_FILE, help="the map to read")
    args = parser.parse_args(argv)
    if args.command == "scan-presets":
        print(scan_presets(cast("pathlib.Path", args.app), load_map().live_version))
        return 0
    ctx = build_context(cast("pathlib.Path", args.map))
    found = problems(ctx)
    for p in found:
        print(p)
    if args.command == "check" or found:
        print(f"{len(found)} problem(s)")
        return 1 if found else 0
    dest = LIVE_API / f"capability-matrix-{ctx.cmap.live_version}.md"
    dest.write_text(render(ctx), encoding="utf-8")
    print(dest)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
