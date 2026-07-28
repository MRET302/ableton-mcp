"""Every enum parameter must reach the Remote Script as Live's integer.

The tool layer speaks musical names ('1/16'), the Remote Script speaks Live's
integers (8). The conversion happens at each `send` call via `.live_value`, and
forgetting it is a silent failure: a bare string would go over the wire and Live
would reject it (or worse, coerce it) far from the code that caused it. These
tests capture what `send` was actually handed.
"""

import pkgutil

import pytest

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
    result = view.hide_view(None, live_enums.ViewName.SESSION)

    assert "cannot be hidden" in result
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

        message = call()
        assert "WARNING" in message, f"{label} hid a refused change: {message}"
        assert "did not take" in message, label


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
    assert _display_number("-inf dB") is None  # non-numeric endpoints stay unusable
