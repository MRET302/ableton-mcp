# pyright: strict
"""Reflection over Live's Python API, and the LOM path helpers behind the
``lom_get`` / ``lom_invoke`` probes."""

from __future__ import annotations

import re
from collections.abc import Iterable, Mapping
from typing import Any, cast


def clean_doc(obj: object) -> str:
    """An API docstring without Boost.Python's ``C++ signature`` blocks.

    Those blocks repeat the Python signature in C++ terms and roughly double
    the size of the dump without adding anything a caller can use.
    """
    doc = getattr(obj, "__doc__", None)
    if not isinstance(doc, str):
        return ""
    kept: list[str] = []
    skip = False
    for line in doc.splitlines():
        stripped = line.strip()
        if stripped.startswith("C++ signature"):
            skip = True
            continue
        if skip:
            # The signature block is indented and ends at the first blank line.
            if stripped:
                continue
            skip = False
        kept.append(line.rstrip())
    return "\n".join(kept).strip()


def _member_kind(value: object) -> str:
    """Classify a class attribute of Live's Boost.Python API."""
    if isinstance(value, type):
        return "class"
    if isinstance(value, property) or hasattr(value, "fget"):
        return "property"
    if callable(value):
        return "method"
    return "constant"


def _enum_values(cls: type) -> dict[str, int] | None:
    """``{name: int}`` for a Boost.Python enum class, else None."""
    names: object = getattr(cls, "names", None)
    if not isinstance(names, dict) or not issubclass(cls, int):
        return None
    members = cast("dict[object, int]", names)
    return {str(name): int(member) for name, member in members.items()}


def _introspect_class(
    cls: type, qualname: str, out: dict[str, dict[str, Any]], seen: set[int]
) -> None:
    """Record ``cls`` and the classes nested in it (``Song.View``) into ``out``."""
    if id(cls) in seen:
        return
    seen.add(id(cls))
    entry: dict[str, Any] = {
        "module": getattr(cls, "__module__", ""),
        "bases": [b.__name__ for b in cls.__bases__ if b.__name__ not in ("object", "instance")],
        "doc": clean_doc(cls),
    }
    values = _enum_values(cls)
    if values is not None:
        entry["enum"] = values
        out[qualname] = entry
        return
    members: dict[str, dict[str, Any]] = {}
    nested: list[tuple[str, type]] = []
    own: Mapping[str, object] = getattr(cls, "__dict__", {})
    for name in sorted(dir(cls)):
        if name.startswith("_"):
            continue
        try:
            value: object = getattr(cls, name)
        except Exception as e:
            members[name] = {"kind": "error", "error": str(e)}
            continue
        kind = _member_kind(value)
        if kind == "class":
            nested.append((name, cast(type, value)))
            continue
        member: dict[str, Any] = {"kind": kind, "own": name in own, "doc": clean_doc(value)}
        if kind == "property":
            member["settable"] = getattr(value, "fset", None) is not None
        members[name] = member
    entry["members"] = members
    out[qualname] = entry
    for name, value in nested:
        _introspect_class(value, qualname + "." + name, out, seen)


def introspect_live_api(live_module: object) -> dict[str, dict[str, Any]]:
    """Every class, member, enum and module function ``live_module`` exposes.

    Walks the module by reflection only: it reads class attributes and their
    docstrings and never touches the Song or any instance, so it cannot change
    the set. The result is what this Live build really provides, which the
    published docs and stubs only approximate.
    """
    classes: dict[str, dict[str, Any]] = {}
    functions: dict[str, str] = {}
    errors: dict[str, str] = {}
    seen: set[int] = set()
    for mod_name in sorted(dir(live_module)):
        if mod_name.startswith("_"):
            continue
        module: object = getattr(live_module, mod_name)
        if isinstance(module, type):
            _introspect_class(module, mod_name, classes, seen)
            continue
        if not hasattr(module, "__dict__") or callable(module):
            continue
        for name in sorted(dir(module)):
            if name.startswith("_"):
                continue
            try:
                value: object = getattr(module, name)
            except Exception as e:
                errors[mod_name + "." + name] = str(e)
                continue
            if isinstance(value, type):
                # Live.Song.Song is "Song"; Live.Song.Quantization is
                # "Song.Quantization". A class re-exported from another module
                # is recorded once, under the first module walked.
                qualname = name if name == mod_name else mod_name + "." + name
                _introspect_class(value, qualname, classes, seen)
            elif callable(value):
                functions[mod_name + "." + name] = clean_doc(value)
    return {"classes": classes, "functions": functions, "errors": errors}


_LOM_PATH_STEP = re.compile(r"^([A-Za-z][A-Za-z0-9_]*)(?:\[(-?\d+)\])?$")


def resolve_lom_path(roots: Mapping[str, object], path: str) -> tuple[object, str, object]:
    """Follow a dotted path such as ``song.tracks[0].view.selected_device``.

    ``roots`` maps the allowed first steps (``song``, ``application``) to
    objects. A step is a public attribute name, optionally indexed; names
    starting with an underscore are refused, so a path can reach Live objects
    and their values but not Python internals (``__class__``, ``__globals__``).
    Returns ``(parent, last_name, value)``.
    """
    steps = path.split(".")
    # the root may be indexed too: "$notes[3].pitch" reaches into a stored list
    root, root_index = steps[0], None
    if "[" in root and root.endswith("]"):
        root, _, rest = root.partition("[")
        root_index = rest[:-1]
    if root not in roots:
        raise ValueError("A path starts with one of: {}".format(", ".join(sorted(roots))))
    parent: object = None
    name: str = root
    obj: object = roots[root]
    if root_index is not None:
        if not root_index.lstrip("-").isdigit():
            raise ValueError(f"Bad index in {steps[0]!r}")
        parent, obj = obj, list(cast("Iterable[object]", obj))[int(root_index)]
    for step in steps[1:]:
        match = _LOM_PATH_STEP.match(step)
        if match is None:
            raise ValueError(f"Bad path step {step!r} (public names only, e.g. tracks[0])")
        name, index = match.group(1), match.group(2)
        parent, obj = obj, getattr(obj, name)
        if index is not None:
            parent, obj = obj, list(cast("Iterable[object]", obj))[int(index)]
    return parent, name, obj


def lom_value(value: object, depth: int = 0) -> Any:
    """A JSON-safe rendering of what a Live API call returned."""
    if value is None or isinstance(value, (bool, int, float, str)):
        return value
    if isinstance(value, (list, tuple)) or type(value).__name__.endswith("Vector"):
        items = list(cast("Iterable[object]", value))
        if depth >= 1:
            return {"type": "list", "length": len(items)}
        rendered: list[Any] = [lom_value(v, depth + 1) for v in items[:64]]
        if len(items) > 64:
            rendered.append({"truncated": len(items) - 64})
        return rendered
    if isinstance(value, dict):
        entries = cast("dict[object, object]", value)
        return {str(k): lom_value(v, depth + 1) for k, v in list(entries.items())[:64]}
    out: dict[str, Any] = {}
    out["type"] = type(value).__name__
    # A Live object (it has a parent in the object model) is summarised by
    # name; a small value type (WarpMarker, EnvelopeEvent, MidiNote) by all of
    # its simple fields, which is what a probe wants to see.
    is_lom_object = hasattr(value, "canonical_parent")
    names = ("name", "class_name", "value") if is_lom_object else dir(value)
    for attr in names:
        if attr.startswith("_"):
            continue
        try:
            got: object = getattr(value, attr)
        except Exception:
            got = None  # some fields only read in some states; leave them out
        if isinstance(got, (bool, int, float, str)):
            out[attr] = got
    if len(out) == 1:
        out["repr"] = str(value)[:200]
    return out
