"""The capability matrix accounts for every tool and API member, and is current.

``docs/live-api/capability-map.toml`` must give every registered tool a row
(or an infrastructure entry), and every member of the Live API snapshot a row
or an ignore with a reason. The rendered matrix must match the map, so a tool
added without a row, or a map edit without a re-render, fails here.
"""

from __future__ import annotations

import pathlib

import pytest

from scripts import capability_matrix as cm


@pytest.fixture(scope="module")
def ctx() -> cm.Context:
    return cm.build_context()


def test_map_accounts_for_every_tool_and_api_member(ctx: cm.Context) -> None:
    assert cm.problems(ctx) == []


def test_registry_scan_matches_registered_tools() -> None:
    import asyncio

    from MCP_Server import server  # noqa: F401  (registers the tools)
    from MCP_Server.app import mcp

    registered = {t.name for t in asyncio.run(mcp.list_tools())}
    assert set(cm.registry_tools()) == registered


def test_rendered_matrix_is_current(ctx: cm.Context) -> None:
    path = cm.LIVE_API / f"capability-matrix-{ctx.cmap.live_version}.md"
    assert path.read_text(encoding="utf-8") == cm.render(ctx), (
        "re-render: uv run python scripts/capability_matrix.py render"
    )


def test_status_rules() -> None:
    def ev(api: list[str], tools: list[str], status: str | None = None) -> str:
        row = cm.Row("A", "F", "op", "", api, tools, status, "w", "")
        member = cm.ApiMember("Song", "tempo", "property", True)
        ctx = cm.Context(
            cm.CapabilityMap("12", [row], [], {}, {}),
            {"set_tempo": cm.Tool("set_tempo", "song", {"SET_TEMPO"})},
            [member],
            {},
            set(),
            {},
        )
        return cm.evaluate(row, ctx).status

    assert ev([], []) == "api-limit"
    assert ev(["Song:tempo"], []) == "lom-only"
    assert ev(["Song:tempo"], ["set_tempo"]) == "untested"
    assert ev(["Song:tempo"], [], "mcp-missing") == "mcp-missing"


def test_pattern_matching() -> None:
    m = cm.ApiMember("Song.CuePoint", "time", "property", True)
    assert cm.matches("Song.CuePoint:time", m)
    assert cm.matches("Song.CuePoint", m)
    assert cm.matches("Song.*:t*", m)
    assert not cm.matches("Song:time", m)


def test_preset_fields_split_parameters_from_settings(tmp_path: pathlib.Path) -> None:
    import xml.etree.ElementTree as ET

    dev = ET.fromstring(
        """<Drift><ParametersListWrapper/><LomId Value="0"/>
        <Filter_Frequency><Manual Value="1000"/><AutomationTarget Id="1"/></Filter_Frequency>
        <Filter_ModSource1 Value="3"/>
        <CurrentTab Value="1"/>
        <Sample><Value><SampleRef><FileRef><RelativePath Value="a.wav"/></FileRef></SampleRef></Value></Sample>
        </Drift>"""
    )
    params, settings = cm._device_fields(dev)  # pyright: ignore[reportPrivateUsage]
    assert params == {"Filter_Frequency": "1000"}
    assert settings == {"Filter_ModSource1": "3", "Sample/Value/SampleRef": "a.wav"}


def test_module_functions_are_members_and_mcp_missing_without_a_tool() -> None:
    snapshot = {"classes": {}, "functions": {"Conversions.sliced_simpler_to_drum_rack": ""}}
    members = cm.snapshot_members(snapshot)
    assert members == [
        cm.ApiMember("Conversions", "sliced_simpler_to_drum_rack", "function", False)
    ]
    row = cm.Row("A", "F", "op", "", ["Conversions:sliced_simpler_to_drum_rack"], [], None, "", "")
    ctx = cm.Context(cm.CapabilityMap("12", [row], [], {}, {}), {}, members, {}, set(), {})
    assert cm.evaluate(row, ctx).status == "mcp-missing"
