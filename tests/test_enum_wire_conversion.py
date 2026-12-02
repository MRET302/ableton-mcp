"""Every enum parameter must reach the Remote Script as Live's integer.

The tool layer speaks musical names ('1/16'), the Remote Script speaks Live's
integers (8). The conversion happens at each `send` call via `.live_value`, and
forgetting it is a silent failure: a bare string would go over the wire and Live
would reject it (or worse, coerce it) far from the code that caused it. These
tests capture what `send` was actually handed.
"""

import pkgutil

import pytest
from mcp.server.mcpserver.exceptions import ToolError

from MCP_Server import live_enums, tools
from MCP_Server.tools import browser, clips, recording, simpler, tracks, view


@pytest.fixture
def sent(monkeypatch):
    """Capture (command, params) instead of talking to Ableton.

    Each tool module does ``from ..connection import send``, so the name is
    bound per module and patching ``connection.send`` would miss them all.
    Patching every tool module keeps this working wherever a tool lives.
    """
    calls = []

    def fake_send(command_type, params=None):
        calls.append((command_type, params or {}))
        return {}

    for info in pkgutil.iter_modules(tools.__path__):
        module = getattr(tools, info.name)
        if hasattr(module, "send"):
            monkeypatch.setattr(module, "send", fake_send)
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
    with pytest.raises(ToolError, match="cannot be hidden"):
        view.hide_view(None, live_enums.ViewName.SESSION)

    assert not sent, "no command should have been sent"


# ── F3 (field test 2026-07-26): boolean setters must report Live's readback ──


def _toggle_cases(devices, tracks):
    """(callable, remote-result, expected-substring) for every boolean setter."""
    return [
        ("track mute", lambda: tracks.set_track_mute(None, 0, True), {"mute": True}, "Muted"),
        ("track solo", lambda: tracks.set_track_solo(None, 0, True), {"solo": True}, "Soloed"),
        (
            "chain mute",
            lambda: devices.set_chain_mute(None, 0, 0, 0, True),
            {"mute": True},
            "Muted",
        ),
        (
            "chain solo",
            lambda: devices.set_chain_solo(None, 0, 0, 0, True),
            {"solo": True},
            "Soloed",
        ),
        (
            "pad mute",
            lambda: devices.set_drum_pad_mute(None, 0, 0, 36, True),
            {"mute": True, "name": "Kick"},
            "Muted",
        ),
        (
            "pad solo",
            lambda: devices.set_drum_pad_solo(None, 0, 0, 36, True),
            {"solo": True, "name": "Kick"},
            "Soloed",
        ),
    ]


def test_boolean_setters_confirm_from_readback(monkeypatch):
    """Agreeing readback reads as success, as before."""
    from MCP_Server.tools import devices, tracks

    for label, call, remote, expected in _toggle_cases(devices, tracks):
        for module in (devices, tracks):
            monkeypatch.setattr(module, "send", lambda *a, _r=remote, **k: _r)
        assert expected in call(), label


def test_boolean_setters_warn_when_live_refuses_the_change(monkeypatch):
    """F3: the wrappers formatted from the request, so a refusal read as success.

    Live's handlers re-read the property after writing it; if that readback
    disagrees, the tool must say so instead of claiming it worked.
    """
    from MCP_Server.tools import devices, tracks

    for label, call, remote, _ in _toggle_cases(devices, tracks):
        field = "mute" if "mute" in label else "solo"
        refused = dict(remote, **{field: False})  # asked True, Live says False
        for module in (devices, tracks):
            monkeypatch.setattr(module, "send", lambda *a, _r=refused, **k: _r)

        with pytest.raises(ToolError, match="did not take"):
            call()


def test_boolean_setters_degrade_when_readback_is_absent(monkeypatch):
    """An older Remote Script omitting the field falls back, never crashes."""
    from MCP_Server.tools import devices, tracks

    for label, call, _, expected in _toggle_cases(devices, tracks):
        for module in (devices, tracks):
            monkeypatch.setattr(module, "send", lambda *a, **k: {})
        assert expected in call(), label


def test_display_number_scales_units():
    """Live changes unit across a range — a filter reads '83.2 Hz' low and
    '20.0 kHz' high. Comparing bare numbers made that range look like 20..20,
    so every target was rejected as out of range."""
    from MCP_Server.tools.devices import _display_number

    assert _display_number("83.2 Hz") == 83.2
    assert _display_number("20.0 kHz") == 20000.0
    assert _display_number("-7.60 dB") == -7.6
    assert _display_number("600 ms") == 0.6
    assert _display_number("1.00 s") == 1.0
    assert _display_number("0.41 ") == 0.41
    assert _display_number("-inf dB") == float("-inf")  # a fader at its bottom
    assert _display_number("C3") is None  # non-numeric displays stay unusable


class _FakeKnob:
    """One parameter whose display is a function of its raw 0..1 value."""

    def __init__(self, name, display):
        self.name = name
        self.display = display
        self.raw = 0.5

    def send(self, command, params=None):
        if command == "set_device_parameter_by_name":
            self.raw = params["value"]
            return {}
        return {
            "parameters": [
                {
                    "name": self.name,
                    "value": self.raw,
                    "min": 0.0,
                    "max": 1.0,
                    "display_value": self.display(self.raw),
                }
            ]
        }


def _hz(raw):
    hz = 10.0 * (22000.0 / 10.0) ** raw  # log sweep, 10 Hz .. 22 kHz
    return f"{hz / 1000:.2f} kHz" if hz >= 1000 else f"{hz:.1f} Hz"


def test_display_search_crosses_a_unit_switch(monkeypatch):
    """Drift's HP Freq reads Hz low and kHz high; a target in either unit lands."""
    from MCP_Server.tools import devices

    knob = _FakeKnob("HP Freq", _hz)
    monkeypatch.setattr(devices, "send", knob.send)

    message = devices.set_device_parameter_display(None, 0, 0, "HP Freq", "75 Hz", tolerance=1.0)
    assert "75" in message and "closest" not in message
    message = devices.set_device_parameter_display(
        None, 0, 0, "HP Freq", "3.08 kHz", tolerance=20.0
    )
    assert "3.0" in message and "kHz" in message and "closest" not in message
    with pytest.raises(ToolError, match="outside"):
        devices.set_device_parameter_display(None, 0, 0, "HP Freq", "30 kHz")


def test_display_search_accepts_a_minus_infinity_endpoint(monkeypatch):
    """A threshold or gain that bottoms out at -inf dB is still searchable."""
    from MCP_Server.tools import devices

    def threshold(raw):
        return "-inf dB" if raw <= 0.0 else f"{-60.0 * (1.0 - raw):.2f} dB"

    knob = _FakeKnob("Threshold", threshold)
    monkeypatch.setattr(devices, "send", knob.send)
    message = devices.set_device_parameter_display(None, 0, 0, "Threshold", -12.0, tolerance=0.5)
    assert "closest" not in message
    assert abs(-60.0 * (1.0 - knob.raw) + 12.0) <= 0.5


def test_parameter_names_resolve_despite_padding_and_case(monkeypatch):
    # The 909 kit names a macro "Low Gain  "; the padding is invisible in a listing.
    from MCP_Server.tools import devices

    listing = {"parameters": [{"name": "Low Gain  "}, {"name": "Tune"}]}
    monkeypatch.setattr(devices, "send", lambda command_type, params=None: listing)
    assert devices._resolve_parameter_name(0, 0, "Low Gain") == "Low Gain  "
    assert devices._resolve_parameter_name(0, 0, "low gain") == "Low Gain  "
    assert devices._resolve_parameter_name(0, 0, "Tune") == "Tune"
