"""What the client sees: failures flagged as errors with Live's message,
reads as structured content."""

import asyncio
from typing import Any

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from MCP_Server import tools  # noqa: F401  (registers the tools)
from MCP_Server.app import mcp
from MCP_Server.connection import AbletonError
from MCP_Server.tools import tracks


def _call(name: str, arguments: dict[str, Any]) -> Any:
    return asyncio.run(mcp.call_tool(name, arguments))


def test_a_refusal_from_live_reaches_the_model_with_its_message(monkeypatch):
    def refuse(*args, **kwargs):
        raise AbletonError("Track index out of range")

    monkeypatch.setattr(tracks, "send", refuse)
    with pytest.raises(ToolError, match="Track index out of range"):
        _call("get_track_info", {"track_index": 99})


def test_a_read_returns_structured_content(monkeypatch):
    monkeypatch.setattr(tracks, "send", lambda *a, **k: {"index": 0, "name": "Bass"})
    result = _call("get_track_info", {"track_index": 0})
    assert result.structured_content == {"index": 0, "name": "Bass"}
    assert '"Bass"' in result.content[0].text


def test_every_tool_is_registered_through_the_wrapper():
    """A tool registered with @mcp.tool() directly would show the model only
    "Error executing tool X" on failure; all of them go through tool()."""
    tool_list = asyncio.run(mcp.list_tools())
    for t in tool_list:
        fn = mcp._tool_manager.get_tool(t.name).fn
        assert hasattr(fn, "__wrapped__"), t.name


def test_reads_report_enum_settings_by_label(monkeypatch):
    from MCP_Server.tools import clips

    monkeypatch.setattr(
        clips,
        "send",
        lambda *a, **k: {
            "launch_mode": 1,
            "launch_quantization": 0,
            "warp_mode": 6,
            "looping": True,
            "warp_markers": [{"beat_time": 0.0}],
        },
    )
    result = _call("get_clip_info", {"track_index": 0, "clip_index": 0})
    assert result.structured_content["launch_mode"] == "gate"
    assert result.structured_content["launch_quantization"] == "global"
    assert result.structured_content["warp_mode"] == "complex pro"
    assert result.structured_content["looping"] is True


def test_an_unknown_enum_value_stays_an_integer():
    from MCP_Server.live_enums import name_enums

    assert name_enums({"tracks": [{"monitoring_state": 7}]}) == {
        "tracks": [{"monitoring_state": 7}]
    }
    assert name_enums({"tracks": [{"monitoring_state": 2}]}) == {
        "tracks": [{"monitoring_state": "off"}]
    }


def test_tools_carry_hints_from_their_names():
    hints = {t.name: t.annotations for t in asyncio.run(mcp.list_tools())}
    assert hints["get_track_info"].read_only_hint is True
    assert hints["get_track_info"].destructive_hint is False
    assert hints["delete_track"].destructive_hint is True
    assert hints["delete_track"].read_only_hint is False
    assert hints["set_tempo"].idempotent_hint is True
    assert hints["create_midi_track"].destructive_hint is False
    assert hints["create_midi_track"].idempotent_hint is False
    assert all(h.open_world_hint is False for h in hints.values())
