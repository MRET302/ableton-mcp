"""Commands added from the Live API audit (docs/live-api/findings-12.4.16.md),
and the listener journal behind get_events, against the fakes in
test_remote_dispatch."""

import threading
import time

import pytest

import AbletonMCP_Remote_Script as remote
from MCP_Server import events
from MCP_Server.commands import CommandName
from tests.test_remote_dispatch import _Device, _Rack, surface  # noqa: F401


def _cmd(surface, command, **params):  # noqa: F811
    return surface._process_command({"type": command, "params": params})


def _ok(surface, command, **params):  # noqa: F811
    resp = _cmd(surface, command, **params)
    assert resp["status"] == "success", resp
    return resp["result"]


class _Container:
    """insert_device / duplicate_device as Live's Track and Chain have them."""

    def __init__(self, target):
        self.target = target

    def insert(self, name, index):
        if name == "EQ Eight":
            raise RuntimeError("Device EQ Eight not available.")
        device = _Device(name=name)
        if index == -1:
            self.target.devices.append(device)
        else:
            self.target.devices.insert(index, device)
        return device

    def duplicate(self, index):
        original = self.target.devices[index]
        self.target.devices.insert(index + 1, _Device(name=original.name))


def _give_device_methods(obj):
    c = _Container(obj)
    obj.insert_device = c.insert
    obj.duplicate_device = c.duplicate


# ── Transport ────────────────────────────────────────────────────────────────


class _StickyTransportSong:
    """Live 12.4: a playhead moved while stopped doesn't stick; playback
    starts at wherever the transport last was."""

    def __init__(self, song, resume_at):
        self.song = song
        self.resume_at = resume_at

    def continue_playing(self):
        self.song.is_playing = True
        self.song.current_song_time = self.resume_at


def test_start_playback_starts_at_the_playhead(surface):  # noqa: F811
    song = surface._song
    song.current_song_time = 16.0  # moved while stopped
    song.continue_playing = _StickyTransportSong(song, resume_at=8.0).continue_playing

    result = _ok(surface, "start_playback")

    assert song.current_song_time == 16.0
    assert result["current_song_time"] == 16.0
    assert result["from"] == "playhead"


def test_start_playback_at_a_position(surface):  # noqa: F811
    song = surface._song
    song.continue_playing = _StickyTransportSong(song, resume_at=8.0).continue_playing

    assert _ok(surface, "start_playback", position=32.0)["current_song_time"] == 32.0


def test_start_playback_from_the_start_marker_does_not_move(surface):  # noqa: F811
    song = surface._song
    song.start_time = 8.0
    song.current_song_time = 40.0

    _ok(surface, "start_playback", from_start_marker=True)

    assert song.started_from == ("start_marker", 8.0)
    assert song.current_song_time == 40.0  # the fake doesn't move it; we didn't either


def test_start_playback_reports_the_session_latch(surface):  # noqa: F811
    surface._song.back_to_arranger = True

    assert _ok(surface, "start_playback")["back_to_arranger"] is True


def test_back_to_arrangement_clears_the_latch(surface):  # noqa: F811
    song = surface._song
    song.back_to_arranger = True

    result = _ok(surface, "back_to_arrangement")

    assert song.back_to_arranger is False
    assert result["was_latched"] is True
    assert result["tracks_still_latched"] == []


def test_undo_says_when_there_is_nothing_to_undo(surface):  # noqa: F811
    song = surface._song
    song.can_undo = False

    result = _ok(surface, "undo")

    assert result["undone"] is False
    assert song.undo_count == 0


def test_undo_names_the_action(surface):  # noqa: F811
    result = _ok(surface, "undo")

    assert result == {"undone": True, "action": "Rename", "can_undo": True, "can_redo": True}


def test_transport_state_has_the_latch_and_undo_state(surface):  # noqa: F811
    surface._song.back_to_arranger = True

    state = _ok(surface, "get_transport_state")

    assert state["back_to_arranger"] is True
    assert state["can_undo"] is True
    assert state["start_marker"] == 0.0


# ── Devices ──────────────────────────────────────────────────────────────────


def test_insert_device_by_name(surface):  # noqa: F811
    track = surface._song.tracks[0]
    _give_device_methods(track)
    track.devices = [_Device("Drift")]

    result = _ok(surface, "insert_device", track_index=0, device_name="Reverb")

    assert [d.name for d in track.devices] == ["Drift", "Reverb"]
    assert result["device_index"] == 1
    assert result["inserted"] == "Reverb"


def test_insert_device_reports_where_live_put_it(surface):  # noqa: F811
    """Live puts an instrument before the effects, whatever index was asked."""
    track = surface._song.tracks[0]
    track.devices = [_Device("Reverb")]

    def insert(name, index):
        device = _Device(name)
        track.devices.insert(0, device)
        return device

    track.insert_device = insert

    result = _ok(surface, "insert_device", track_index=0, device_name="Instrument Rack")

    assert result["inserted"] == "Instrument Rack"
    assert result["device_index"] == 0


def test_insert_device_passes_other_errors_through(surface):  # noqa: F811
    track = surface._song.tracks[0]

    def insert(name, index):
        raise RuntimeError("Device chains cannot have more than one instrument each.")

    track.insert_device = insert

    resp = _cmd(surface, "insert_device", track_index=0, device_name="Simpler")

    assert resp["message"] == "Device chains cannot have more than one instrument each."


def test_insert_device_into_a_rack_chain(surface):  # noqa: F811
    rack = _Rack(chain_count=2)
    surface._song.tracks[0].devices = [rack]
    _give_device_methods(rack.chains[1])

    _ok(surface, "insert_device", track_index=0, device_name="Saturator", chain_path=[0, 1])

    assert [d.name for d in rack.chains[1].devices] == ["Saturator"]


def test_insert_device_rejects_a_path_ending_on_a_device(surface):  # noqa: F811
    surface._song.tracks[0].devices = [_Rack()]

    resp = _cmd(surface, "insert_device", track_index=0, device_name="Reverb", chain_path=[0])

    assert resp["status"] == "error"
    assert "end on a chain" in resp["message"]


def test_insert_device_explains_a_missing_device(surface):  # noqa: F811
    _give_device_methods(surface._song.tracks[0])
    surface._app.get_variant = lambda: "Intro"

    resp = _cmd(surface, "insert_device", track_index=0, device_name="EQ Eight")

    assert resp["status"] == "error"
    assert "not available" in resp["message"]
    assert "Intro" in resp["message"]


def test_duplicate_device(surface):  # noqa: F811
    track = surface._song.tracks[0]
    _give_device_methods(track)
    track.devices = [_Device("Reverb"), _Device("Delay")]

    result = _ok(surface, "duplicate_device", track_index=0, device_index=0)

    assert [d.name for d in track.devices] == ["Reverb", "Reverb", "Delay"]
    assert result["new_device_index"] == 1


def test_move_device_to_another_track(surface):  # noqa: F811
    source, target = surface._song.tracks[0], surface._song.tracks[1]
    reverb = _Device("Reverb")
    source.devices = [reverb]
    target.devices = [_Device("Drift")]

    result = _ok(
        surface,
        "move_device",
        track_index=0,
        device_index=0,
        target_track_index=1,
        target_position=0,
    )

    assert source.devices == []
    assert [d.name for d in target.devices] == ["Reverb", "Drift"]
    assert result["device_index"] == 0


def test_move_device_checks_the_target_position(surface):  # noqa: F811
    surface._song.tracks[0].devices = [_Device("Reverb")]

    resp = _cmd(
        surface,
        "move_device",
        track_index=0,
        device_index=0,
        target_track_index=1,
        target_position=5,
    )

    assert resp["status"] == "error"
    assert "target_position" in resp["message"]


# ── Stored data ──────────────────────────────────────────────────────────────


class _Event:
    def __init__(self, time, value):
        self.time = time
        self.value = value


class _StepEnvelope:
    """Live's envelope after set_clip_envelope 0.2 at 0, 0.8 at 2: events_in_range
    has a step at each point and value_at_time at a jump returns the earlier value."""

    steps = ((0.0, 0.26), (0.0, 0.2), (2.0, 0.2), (2.0, 0.8), (4.0, 0.8), (4.0, 0.26))

    def events_in_range(self, start, end):
        return [_Event(t, v * 0.4) for t, v in self.steps]  # another unit

    def value_at_time(self, t):
        if t <= 0.0 or t > 4.0:
            return 0.26
        return 0.2 if t <= 2.0 else 0.8


class _EnvelopeClip:
    length = 4.0
    loop_end = 4.0

    def automation_envelope(self, param):
        return _StepEnvelope()


class _Param:
    name = "Predelay"
    min = 0.0
    max = 1.0

    def str_for_value(self, value):
        return f"{value:.2f}"


def test_clip_envelope_reads_both_sides_of_a_jump(surface, monkeypatch):  # noqa: F811
    device = _Device("Reverb")
    device.parameters = [_Param()]
    monkeypatch.setattr(surface, "_get_clip", lambda t, c: _EnvelopeClip())
    monkeypatch.setattr(surface, "_get_device", lambda t, d: device)

    result = _ok(
        surface,
        "get_clip_envelope",
        track_index=0,
        clip_index=0,
        device_index=0,
        parameter_index=0,
    )

    # The jump at 0 has no "before" inside the clip, so only its new value
    # shows; the jump Live adds at the clip end is left out.
    assert [(e["time"], e["value"]) for e in result["events"]] == [
        (0.0, 0.2),
        (2.0, 0.2),
        (2.0, 0.8),
        (4.0, 0.8),
    ]


def test_stored_data_round_trips_as_json(surface):  # noqa: F811
    value = {"sections": [{"name": "Drop", "bar": 33}], "bpm": 83.25}

    _ok(surface, "set_stored_data", key="analysis", value=value)
    found = _ok(surface, "get_stored_data", key="analysis")
    missing = _ok(surface, "get_stored_data", key="nothing")

    assert found == {"key": "analysis", "scope": "song", "found": True, "value": value}
    assert missing["found"] is False
    # Namespaced so another script's keys can't collide with ours.
    assert list(surface._song.data) == ["ableton_mcp:analysis"]


# ── Capabilities ─────────────────────────────────────────────────────────────


def test_capabilities_report_the_live_edition(surface):  # noqa: F811
    app = surface._app
    app.get_major_version = lambda: 12
    app.get_minor_version = lambda: 4
    app.get_bugfix_version = lambda: 16
    app.get_variant = lambda: "Intro"

    result = _ok(surface, "get_capabilities")

    assert result["live_version"] == "12.4.16"
    assert result["edition"] == "Intro"


# ── Event journal ────────────────────────────────────────────────────────────


def test_journal_merges_repeated_changes_to_one_property():
    journal = remote._EventJournal()
    journal.record("track[0].volume", {"kind": "track.volume", "value": 0.5})
    journal.record("song.tempo", {"kind": "song.tempo", "value": 120.0})
    journal.record("track[0].volume", {"kind": "track.volume", "value": 0.7})

    result = journal.since(0)

    assert [(e["key"], e["value"]) for e in result["events"]] == [
        ("song.tempo", 120.0),
        ("track[0].volume", 0.7),
    ]
    assert result["cursor"] == 3


def test_journal_returns_only_what_is_newer_than_the_cursor():
    journal = remote._EventJournal()
    journal.record("song.tempo", {"kind": "song.tempo", "value": 120.0})
    cursor = journal.since(0)["cursor"]
    journal.record("song.is_playing", {"kind": "song.is_playing", "value": True})

    events = journal.since(cursor)["events"]

    assert [e["key"] for e in events] == ["song.is_playing"]


def test_journal_without_a_cursor_only_starts_watching():
    journal = remote._EventJournal()
    journal.record("song.tempo", {"kind": "song.tempo", "value": 120.0})

    result = journal.since(None)

    assert result["events"] == []
    assert result["cursor"] == 1


def test_journal_filters_by_kind_prefix():
    journal = remote._EventJournal()
    journal.record("song.tempo", {"kind": "song.tempo", "value": 120.0})
    journal.record("track[1].mute", {"kind": "track.mute", "value": True})

    events = journal.since(0, kinds=["track."])["events"]

    assert [e["key"] for e in events] == ["track[1].mute"]


def test_journal_wait_wakes_on_a_change():
    journal = remote._EventJournal()
    threading.Timer(
        0.05, journal.record, ("song.is_playing", {"kind": "song.is_playing", "value": False})
    ).start()

    started = time.monotonic()
    result = journal.since(0, timeout=5.0)

    assert [e["value"] for e in result["events"]] == [False]
    assert time.monotonic() - started < 2.0


def test_journal_wait_ignores_changes_of_other_kinds():
    journal = remote._EventJournal()
    journal.record("song.tempo", {"kind": "song.tempo", "value": 120.0})

    started = time.monotonic()
    result = journal.since(0, kinds=["song.is_playing"], timeout=0.1)

    assert result["events"] == []
    assert time.monotonic() - started >= 0.1


def test_journal_says_when_it_dropped_events():
    journal = remote._EventJournal(limit=2)
    for i in range(4):
        journal.record(f"k{i}", {"kind": "song.x", "value": i})

    assert journal.since(0)["missed_some"] is True
    assert journal.since(2)["missed_some"] is False


def test_journal_from_another_epoch_starts_over():
    journal = remote._EventJournal()
    journal.record("song.tempo", {"kind": "song.tempo", "value": 120.0})

    result = journal.since(99, epoch="old")

    assert result["reset"] is True
    assert [e["key"] for e in result["events"]] == ["song.tempo"]


def test_get_events_does_not_use_the_main_thread(surface):  # noqa: F811
    surface._events = remote._EventJournal()
    surface._events.record("song.tempo", {"kind": "song.tempo", "value": 99.0})

    def no_main_thread(_delay, _task):
        raise AssertionError("get_events must not be scheduled on Live's main thread")

    surface.schedule_message = no_main_thread

    result = _ok(surface, "get_events", since=0)

    assert [e["value"] for e in result["events"]] == [99.0]


class _Observable:
    """A Live object with one observable property."""

    def __init__(self, value):
        self.value = value
        self.listeners = []

    def add_value_listener(self, fn):
        self.listeners.append(fn)

    def remove_value_listener(self, fn):
        self.listeners.remove(fn)

    def value_has_listener(self, fn):
        return fn in self.listeners

    def set(self, value):
        self.value = value
        for fn in list(self.listeners):
            fn()


def test_listeners_record_into_the_journal_and_come_off(surface):  # noqa: F811
    surface._events = remote._EventJournal()
    bucket = []
    subject = _Observable(0.85)

    surface._listen(bucket, subject, "value", "track.volume", key="track[0].volume")
    subject.set(0.5)
    surface._remove_listeners(bucket)
    subject.set(0.2)

    events = surface._events.since(0)["events"]
    assert [(e["kind"], e["value"]) for e in events] == [("track.volume", 0.5)]
    assert subject.listeners == []


def test_event_values_are_json():
    class Named:
        name = "Reverb"

    assert remote._event_value(True) is True
    assert remote._event_value(Named()) == "Reverb"
    assert remote._event_value([1, 2, 3]) == 3
    assert type(remote._event_value(type("Enum", (int,), {})(4))) is int


# ── Server: the events reader ────────────────────────────────────────────────


class _FakeConnection:
    def __init__(self, responses):
        self.responses = list(responses)
        self.sent = []

    def send_command(self, command_type, params=None, timeout=None):
        self.sent.append((command_type, params, timeout))
        return self.responses.pop(0)

    def disconnect(self):
        pass


@pytest.fixture
def fake_events(monkeypatch):
    events.reset_events()
    conn = _FakeConnection([])
    monkeypatch.setattr(events, "_connection", conn)
    yield conn
    monkeypatch.setattr(events, "_connection", None)
    events.reset_events()


def test_read_changes_remembers_the_cursor(fake_events):
    fake_events.responses = [
        {"epoch": "e1", "cursor": 5, "events": [{"kind": "song.tempo", "time": time.time()}]},
        {"epoch": "e1", "cursor": 7, "events": []},
    ]

    first = events.read_changes()
    events.read_changes(wait_seconds=2.0)

    (cmd1, params1, _), (_, params2, timeout2) = fake_events.sent
    assert cmd1 is CommandName.GET_EVENTS and params1["since"] == 0
    assert "seconds_ago" in first["events"][0] and "time" not in first["events"][0]
    assert params2 == {"since": 5, "timeout": 2.0, "epoch": "e1"}
    assert timeout2 == 7.0  # the wait plus a margin


def test_read_changes_caps_the_wait(fake_events):
    fake_events.responses = [{"epoch": "e1", "cursor": 0, "events": []}]

    events.read_changes(wait_seconds=600)

    assert fake_events.sent[0][1]["timeout"] == events.MAX_WAIT_SECONDS
