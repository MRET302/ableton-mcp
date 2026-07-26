"""Every enum parameter must reach the Remote Script as Live's integer.

The tool layer speaks musical names ('1/16'), the Remote Script speaks Live's
integers (8). The conversion happens at each `_send` call via `.live_value`, and
forgetting it is a silent failure: a bare string would go over the wire and Live
would reject it (or worse, coerce it) far from the code that caused it. These
tests capture what `_send` was actually handed.
"""

import pkgutil

import pytest

from MCP_Server import live_enums, tools
from MCP_Server.tools import browser, clips, recording, simpler, tracks, view


@pytest.fixture
def sent(monkeypatch):
    """Capture (command, params) instead of talking to Ableton.

    Each tool module does ``from ..connection import _send``, so the name is
    bound per module and patching ``connection._send`` would miss them all.
    Patching every tool module keeps this working wherever a tool lives.
    """
    calls = []

    def fake_send(command_type, params=None):
        calls.append((command_type, params or {}))
        return {}

    for info in pkgutil.iter_modules(tools.__path__):
        module = getattr(tools, info.name)
        if hasattr(module, "_send"):
            monkeypatch.setattr(module, "_send", fake_send)
    return calls


def test_quantize_clip_sends_live_integer_not_the_label(sent):
    clips.quantize_clip(None, 0, 0, live_enums.GridQuantization.SIXTEENTH)

    command, params = sent[0]
    assert command == "quantize_clip"
    assert params["quantization"] == 8
    assert isinstance(params["quantization"], int)


def test_quantize_clip_default_is_a_real_sixteenth(sent):
    """Regression: the old default was 5, which Live reads as a HALF note."""
    clips.quantize_clip(None, 0, 0)

    assert sent[0][1]["quantization"] == 8


def test_the_two_quantization_scales_stay_distinct_on_the_wire(sent):
    """'1 bar' is 4 globally but 5 per-clip; the tools must not conflate them."""
    recording.set_clip_trigger_quantization(None, live_enums.Quantization.BAR)
    clips.set_clip_launch_quantization(None, 0, 0, live_enums.ClipLaunchQuantization.BAR)

    assert sent[0][1]["value"] == 4
    assert sent[1][1]["value"] == 5


@pytest.mark.parametrize(
    ("call", "key", "expected"),
    [
        (
            lambda: recording.set_midi_recording_quantization(
                None, live_enums.RecordingQuantization.SIXTEENTH
            ),
            "value",
            5,
        ),
        (
            lambda: clips.set_clip_launch_mode(None, 0, 0, live_enums.LaunchMode.TOGGLE),
            "value",
            2,
        ),
        (
            lambda: simpler.set_simpler_playback_mode(
                None, 0, 0, live_enums.SimplerPlaybackMode.SLICING
            ),
            "mode",
            2,
        ),
        (
            lambda: simpler.slice_sample(None, 0, 0, live_enums.SlicingStyle.REGION),
            "style",
            2,
        ),
        (
            lambda: tracks.set_track_monitoring(None, 0, live_enums.MonitoringState.OFF),
            "state",
            2,
        ),
        (
            lambda: simpler.set_simpler_warp(None, 0, 0, True, live_enums.WarpMode.COMPLEX_PRO),
            "warp_mode",
            6,
        ),
    ],
)
def test_enum_parameters_are_converted_to_integers(sent, call, key, expected):
    call()

    value = sent[0][1][key]
    assert value == expected
    assert isinstance(value, int), f"{key} went over the wire as {type(value).__name__}"


def test_optional_warp_mode_stays_none_when_omitted(sent):
    """None must survive as None, not become an integer."""
    simpler.set_simpler_warp(None, 0, 0, warping=False)

    assert sent[0][1]["warp_mode"] is None


def test_string_enums_send_their_exact_live_name(sent):
    """Browser/view names are matched by string on the Live side, not by int."""
    browser.search_browser(None, "kick", live_enums.BrowserCategory.DRUMS)
    view.show_view(None, live_enums.ViewName.DETAIL_DEVICE_CHAIN)

    assert sent[0][1]["category"] == "drums"
    assert sent[1][1]["view_name"] == "Detail/DeviceChain"


def test_unhideable_view_is_rejected_before_reaching_ableton(sent):
    result = view.hide_view(None, live_enums.ViewName.SESSION)

    assert "cannot be hidden" in result
    assert not sent, "no command should have been sent"
