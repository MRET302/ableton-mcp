"""Contract check: our enums must match Live's real integer values.

:mod:`MCP_Server.live_enums` hand-transcribes integers out of the Live API. A
typo there is invisible at runtime — Live happily accepts a wrong-but-valid
integer and quantizes to the wrong grid — so this parses the `ableton-live-stubs`
`.pyi` files and asserts every value agrees. That is what makes the module's
"transcribed from the stubs, not from memory" claim enforceable, and it catches
drift if the stubs are ever updated.

The stubs ship as type-only `.pyi` files (no importable module), hence the AST
parse rather than an import.
"""

import ast
import pathlib

import pytest

from MCP_Server import live_enums

# Live's enums carry a trailing `count` sentinel that is a size, not a member.
_SENTINELS = {"count"}


def _stub_dir() -> pathlib.Path | None:
    for parent in pathlib.Path(live_enums.__file__).resolve().parents:
        for candidate in parent.glob(".venv/lib/python*/site-packages/Live-stubs"):
            return candidate
    return None


def _stub_enum(module: str, class_name: str) -> dict[str, int]:
    """Int members of a class in a Live stub, found at any nesting depth."""
    stubs = _stub_dir()
    if stubs is None:
        pytest.skip("ableton-live-stubs not installed")
    tree = ast.parse((stubs / f"{module}.pyi").read_text(encoding="utf-8"))
    for node in ast.walk(tree):
        if not (isinstance(node, ast.ClassDef) and node.name == class_name):
            continue
        members: dict[str, int] = {}
        for stmt in node.body:
            if (
                isinstance(stmt, ast.AnnAssign)
                and isinstance(stmt.target, ast.Name)
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, int)
                and stmt.target.id not in _SENTINELS
            ):
                members[stmt.target.id] = stmt.value.value
        return members
    pytest.fail(f"{class_name} not found in {module}.pyi")


# (our enum, stub module, stub class)
_CONTRACTS = [
    (live_enums.GridQuantization, "Clip", "GridQuantization"),
    (live_enums.Quantization, "Song", "Quantization"),
    (live_enums.ClipLaunchQuantization, "Clip", "ClipLaunchQuantization"),
    (live_enums.RecordingQuantization, "Song", "RecordingQuantization"),
    (live_enums.LaunchMode, "Clip", "LaunchMode"),
    (live_enums.WarpMode, "Clip", "WarpMode"),
    (live_enums.SimplerPlaybackMode, "SimplerDevice", "PlaybackMode"),
    (live_enums.SlicingStyle, "Sample", "SlicingStyle"),
    (live_enums.MonitoringState, "Track", "monitoring_states"),
    (live_enums.SessionRecordStatus, "Song", "SessionRecordStatus"),
]


@pytest.mark.parametrize(
    ("our_enum", "module", "class_name"),
    _CONTRACTS,
    ids=[c[0].__name__ for c in _CONTRACTS],
)
def test_live_values_match_the_stubs(our_enum, module, class_name):
    expected = set(_stub_enum(module, class_name).values())
    ours = {member.live_value for member in our_enum}

    assert ours == expected, (
        f"{our_enum.__name__} live_values {sorted(ours)} != Live's {sorted(expected)}"
    )
    # Every Live member is covered exactly once (no duplicate live_value).
    assert len(list(our_enum)) == len(expected)


# ── The specific hazards these enums exist to prevent ────────────────────────


def test_grid_quantization_sixteenth_is_not_five():
    """The bug that motivated this module: the old docstring claimed 5 = 1/16."""
    assert live_enums.GridQuantization.SIXTEENTH.live_value == 8
    assert live_enums.GridQuantization.HALF.live_value == 5


def test_same_musical_value_differs_between_quantization_enums():
    """One bar is 4 globally but 5 per-clip — why these are separate types."""
    assert live_enums.Quantization.BAR.live_value == 4
    assert live_enums.ClipLaunchQuantization.BAR.live_value == 5
    assert live_enums.Quantization.BAR.value == live_enums.ClipLaunchQuantization.BAR.value


# ── Behaviour relied on by the tool layer ────────────────────────────────────


def test_members_are_strings_carrying_their_label():
    """Tools annotate with these; MCP tool schemas and equality use the label."""
    assert live_enums.WarpMode.BEATS == "beats"
    assert str(live_enums.GridQuantization.SIXTEENTH) == "1/16"
    assert live_enums.MonitoringState("auto") is live_enums.MonitoringState.AUTO


def test_labels_are_unique_within_each_enum():
    for our_enum, _, _ in _CONTRACTS:
        labels = [m.value for m in our_enum]
        assert len(labels) == len(set(labels)), f"{our_enum.__name__} has duplicate labels"


def test_hideable_views_excludes_session_and_arranger():
    assert live_enums.ViewName.SESSION not in live_enums.HIDEABLE_VIEWS
    assert live_enums.ViewName.ARRANGER not in live_enums.HIDEABLE_VIEWS
    assert live_enums.ViewName.BROWSER in live_enums.HIDEABLE_VIEWS
