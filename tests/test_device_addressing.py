"""Devices on return and master tracks, devices nested in racks, and renaming
Arrangement clips.

Before this, a device was only reachable as (regular track, top-level index):
return-track effects, the master chain and anything inside a rack chain could
be listed but not touched.
"""

import pkgutil

import pytest

import AbletonMCP_Remote_Script as remote
from MCP_Server import tools
from MCP_Server.addressing import device_address
from MCP_Server.tools import arrangement, devices, simpler
from tests.test_remote_dispatch import FakeSong, _App, _Chain, _Device, _Param, _Rack, _Simpler


@pytest.fixture
def surface():
    inst = remote.AbletonMCP.__new__(remote.AbletonMCP)
    inst.log_message = lambda *a, **k: None
    inst._song = FakeSong()
    inst._app = _App()
    inst.application = lambda: inst._app
    inst.schedule_message = lambda _delay, task: task()
    return inst


class _ArrangementClip:
    def __init__(self, name, start):
        self.name = name
        self.start_time = start
        self.end_time = start + 4.0
        self.length = 4.0
        self.color = 0
        self.is_midi_clip = True
        self.is_audio_clip = False
        self.is_playing = False


def _cmd(surface, command, **params):
    return surface._process_command({"type": command, "params": params})


# ── Remote Script: resolving an address ─────────────────────────────────────


def test_return_track_device_is_addressable(surface):
    surface._song.return_tracks[1].devices = [_Device("Echo", parameters=[_Param("Feedback")])]

    resp = _cmd(
        surface, "get_device_parameters", track_index=1, device_index=0, track_type="return"
    )

    assert resp["status"] == "success", resp
    assert resp["result"]["device_name"] == "Echo"
    assert resp["result"]["track_type"] == "return"


def test_master_device_is_addressable_and_listed(surface):
    limiter = _Device("Limiter", parameters=[_Param("Ceiling", -0.3, -24.0, 0.0)])
    surface._song.master_track.devices = [limiter]

    info = _cmd(surface, "get_session_info")["result"]
    resp = _cmd(
        surface,
        "set_device_parameter",
        track_index=99,  # ignored for the master
        device_index=0,
        parameter_index=0,
        value=-1.0,
        track_type="master",
    )

    assert info["master_track"]["devices"][0]["name"] == "Limiter"
    assert resp["status"] == "success", resp
    assert limiter.parameters[0].value == -1.0


def _nested_set(surface):
    """Track 0: [Rack(chain 0: [EQ, inner Rack(chain 0: [Simpler])]), Reverb]."""
    inner = _Rack("Inner", chain_count=1)
    inner_simpler = _Simpler()
    inner.chains[0].devices = [inner_simpler]
    outer = _Rack("Outer", chain_count=2)
    eq = _Device("EQ", parameters=[_Param("Gain")])
    outer.chains[0].devices = [eq, inner]
    surface._song.tracks[0].devices = [outer, _Device("Reverb")]
    return outer, eq, inner, inner_simpler


def test_device_path_reaches_into_a_rack_chain(surface):
    _, eq, _, _ = _nested_set(surface)

    resp = _cmd(
        surface,
        "set_device_parameter_by_name",
        track_index=0,
        device_index=1,  # overridden by the path
        parameter_name="Gain",
        value=0.75,
        device_path=[0, 0, 0],
    )

    assert resp["status"] == "success", resp
    assert eq.parameters[0].value == 0.75


def test_device_path_goes_two_racks_deep(surface):
    _, _, _, inner_simpler = _nested_set(surface)

    resp = _cmd(surface, "get_device_parameters", track_index=0, device_path=[0, 0, 1, 0, 0])

    assert resp["status"] == "success", resp
    assert resp["result"]["device_name"] == "Simpler"
    surface._process_command(
        {
            "type": "set_simpler_sample_range",
            "params": {"track_index": 0, "device_path": [0, 0, 1, 0, 0], "start": 10, "end": 500},
        }
    )
    assert inner_simpler.sample.start_marker == 10


def test_rack_chains_list_their_devices_for_discovery(surface):
    _nested_set(surface)

    chains = _cmd(surface, "get_rack_chains", track_index=0, device_index=0)["result"]["chains"]

    assert [d["name"] for d in chains[0]["devices"]] == ["EQ", "Inner"]
    assert chains[0]["devices"][1]["can_have_chains"] is True
    nested = _cmd(surface, "get_rack_chains", track_index=0, device_path=[0, 0, 1])["result"]
    assert nested["rack_name"] == "Inner"


def test_chain_controls_work_on_a_nested_rack(surface):
    _, _, inner, _ = _nested_set(surface)

    resp = _cmd(
        surface, "set_chain_mute", track_index=0, device_path=[0, 0, 1], chain_index=0, mute=True
    )

    assert resp["status"] == "success", resp
    assert inner.chains[0].mute is True


def test_delete_device_removes_it_from_its_chain(surface):
    outer, _, _, _ = _nested_set(surface)

    resp = _cmd(surface, "delete_device", track_index=0, device_path=[0, 0, 0])

    assert resp["result"]["deleted_device"] == "EQ"
    assert [d.name for d in outer.chains[0].devices] == ["Inner"]
    assert len(surface._song.tracks[0].devices) == 2  # top level untouched


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"device_path": [0, 0]}, "alternate"),
        ({"device_path": []}, "alternate"),
        ({"device_path": [1, 0, 0]}, "not a rack"),
        ({"device_path": [0, 5, 0]}, "Chain index 5"),
        ({"device_path": [0, 0, 9]}, "Device index 9"),
        ({"device_path": [0, "a", 0]}, "integers"),
        ({"device_index": 0, "track_type": "aux"}, "track_type"),
        ({"device_index": 7, "track_type": "return"}, "out of range"),
    ],
)
def test_bad_addresses_fail_with_a_clear_message(surface, params, message):
    _nested_set(surface)

    resp = _cmd(surface, "get_device_parameters", track_index=0, **params)

    assert resp["status"] == "error"
    assert message in resp["message"]


def test_load_onto_the_master_selects_the_master(surface):
    loaded = []

    class _LoadingBrowser:
        def load_item(self, item):
            loaded.append(surface._song.view.selected_track)

    app = _App()
    app.browser = _LoadingBrowser()
    surface.application = lambda: app
    surface._find_browser_item_by_uri = lambda _browser, uri: type("I", (), {"name": "Limiter"})()

    resp = _cmd(surface, "load_browser_item", track_index=0, item_uri="q:x", track_type="master")

    assert resp["status"] == "success", resp
    assert loaded == [surface._song.master_track]


# ── Remote Script: Arrangement clip names ───────────────────────────────────


def test_arrangement_clips_are_indexed_and_renamable(surface):
    track = surface._song.tracks[0]
    track.arrangement_clips = [_ArrangementClip("A", 0.0), _ArrangementClip("B", 16.0)]

    listing = _cmd(surface, "get_arrangement_clips", track_index=0)["result"]["clips"]
    resp = _cmd(surface, "set_arrangement_clip_name", track_index=0, clip_index=1, name="Drop")

    assert [c["index"] for c in listing] == [0, 1]
    assert resp["result"] == {"track_index": 0, "clip_index": 1, "name": "Drop", "start_time": 16.0}
    assert track.arrangement_clips[1].name == "Drop"
    assert _cmd(surface, "undo")["status"] == "success"  # it was a normal mutating command


def test_renaming_a_missing_arrangement_clip_fails(surface):
    surface._song.tracks[0].arrangement_clips = []

    resp = _cmd(surface, "set_arrangement_clip_name", track_index=0, clip_index=0, name="x")

    assert resp["status"] == "error"
    assert "out of range" in resp["message"]


# ── Server: tools send the address ──────────────────────────────────────────


@pytest.fixture
def sent(monkeypatch):
    calls = []

    def fake_send(command_type, params=None):
        calls.append((command_type, params or {}))
        return {"loaded": True, "parameters": [{"name": "Gain", "min": 0.0, "max": 1.0}]}

    for info in pkgutil.iter_modules(tools.__path__):
        module = getattr(tools, info.name)
        if hasattr(module, "send"):
            monkeypatch.setattr(module, "send", fake_send)
    return calls


def test_default_address_adds_no_fields():
    assert device_address() == {}
    assert device_address("master") == {"track_type": "master"}
    assert device_address("track", [0, 1, 2]) == {"device_path": [0, 1, 2]}


def test_device_tools_forward_track_type_and_path(sent):
    devices.set_device_parameter(None, 0, 0, 3, 0.5, track_type="return", device_path=[1, 0, 0])
    simpler.get_simpler_info(None, 0, 0, device_path=[0, 1, 0])
    devices.load_instrument_or_effect(None, 0, "q:lim", track_type="master")

    assert sent[0][1]["track_type"] == "return"
    assert sent[0][1]["device_path"] == [1, 0, 0]
    assert sent[1][1]["device_path"] == [0, 1, 0]
    assert sent[2][1]["track_type"] == "master"


def test_load_message_names_the_master(monkeypatch):
    monkeypatch.setattr(
        devices, "send", lambda *_a, **_k: {"loaded": True, "new_devices": ["Limiter"]}
    )

    msg = devices.load_instrument_or_effect(None, 0, "q:lim", track_type="master")

    assert "on the master track" in msg
    assert "track 0" not in msg


def test_by_name_lookup_reads_parameters_from_the_same_address(sent):
    devices.set_device_parameter_by_name(None, 0, 0, "gain", 0.2, track_type="master")

    assert all(params.get("track_type") == "master" for _, params in sent)
    assert sent[-1][1]["parameter_name"] == "Gain"


def test_default_calls_are_unchanged_on_the_wire(sent):
    devices.get_device_parameters(None, 2, 1)

    assert sent[0][1] == {"track_index": 2, "device_index": 1}


def test_arrangement_clip_rename_tool(sent):
    arrangement.set_arrangement_clip_name(None, 1, 2, "Outro")

    assert sent[0] == (
        "set_arrangement_clip_name",
        {"track_index": 1, "clip_index": 2, "name": "Outro"},
    )


def test_chain_fake_has_devices():
    # Guard for the fakes this file relies on.
    assert _Chain().devices == []
