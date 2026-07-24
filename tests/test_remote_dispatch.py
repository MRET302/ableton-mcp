"""Tests for the Remote Script's command dispatch and bounds helpers.

The AbletonMCP control surface is constructed with ``__new__`` to skip
``ControlSurface.__init__`` (which would bind a real socket), then wired up with
a fake Live ``song`` object so the pure routing/validation logic can be tested.
"""

import pytest

import AbletonMCP_Remote_Script as remote


class _Value:
    def __init__(self, value):
        self.value = value


class _Mixer:
    def __init__(self):
        self.volume = _Value(0.85)
        self.panning = _Value(0.0)


class _Clip:
    """Mirrors the Live.Clip.Clip surface the Remote Script touches."""

    def __init__(self, name="", length=4.0):
        self.name = name
        self.length = length
        self.is_playing = False
        self.is_recording = False
        self.is_audio_clip = False
        self.notes = None

    def set_notes(self, notes):
        self.notes = notes


class _ClipSlot:
    """Mirrors Live.ClipSlot.ClipSlot."""

    def __init__(self):
        self.has_clip = False
        self.clip = None
        self.fired = False
        self.stopped = False

    def create_clip(self, length):
        self.clip = _Clip(name="", length=length)
        self.has_clip = True

    def fire(self):
        self.fired = True

    def stop(self):
        self.stopped = True


class _Track:
    def __init__(self, name, clip_slot_count=4):
        self.name = name
        self.mixer_device = _Mixer()
        self.clip_slots = [_ClipSlot() for _ in range(clip_slot_count)]
        self.devices = []


class _MasterTrack:
    def __init__(self):
        self.mixer_device = _Mixer()


class FakeSong:
    def __init__(self, track_count=2):
        self.tempo = 120.0
        self.signature_numerator = 4
        self.signature_denominator = 4
        self.tracks = [_Track(f"Track {i}") for i in range(track_count)]
        self.return_tracks = []
        self.master_track = _MasterTrack()
        self.is_playing = False
        self.current_song_time = 0.0
        self.song_length = 16.0
        self.loop = False
        self.loop_start = 0.0
        self.loop_length = 4.0


@pytest.fixture
def surface():
    inst = remote.AbletonMCP.__new__(remote.AbletonMCP)
    inst.log_message = lambda *a, **k: None
    inst._song = FakeSong()
    # Main-thread scheduling: run the task inline for deterministic tests.
    inst.schedule_message = lambda _delay, task: task()
    return inst


def test_dispatch_table_shapes(surface):
    handlers = surface._get_command_handlers()
    # Every handler is a _Command with a callable and sane flags.
    for name, handler in handlers.items():
        assert callable(handler.func), name
        assert isinstance(handler.main_thread, bool)
        assert handler.timeout > 0
    # A representative read-only and modifying command are classified correctly.
    assert handlers["get_session_info"].main_thread is False
    assert handlers["set_tempo"].main_thread is True
    # create_audio_clip gets the extended timeout.
    assert handlers["create_audio_clip"].timeout == 60.0


def test_dispatch_table_is_cached(surface):
    assert surface._get_command_handlers() is surface._get_command_handlers()


def test_unknown_command_returns_error(surface):
    resp = surface._process_command({"type": "does_not_exist", "params": {}})
    assert resp["status"] == "error"
    assert "Unknown command" in resp["message"]


def test_get_session_info_roundtrip(surface):
    resp = surface._process_command({"type": "get_session_info", "params": {}})
    assert resp["status"] == "success"
    result = resp["result"]
    assert result["tempo"] == 120.0
    assert result["track_count"] == 2
    assert result["master_track"]["volume"] == 0.85
    assert result["is_playing"] is False


def test_set_tempo_runs_on_main_thread(surface):
    resp = surface._process_command({"type": "set_tempo", "params": {"tempo": 140.0}})
    assert resp["status"] == "success"
    assert resp["result"]["tempo"] == 140.0
    assert surface._song.tempo == 140.0


def test_track_bounds_checking(surface):
    assert surface._get_track(0).name == "Track 0"
    with pytest.raises(IndexError):
        surface._get_track(99)
    with pytest.raises(IndexError):
        surface._get_track(-1)


def test_clip_slot_bounds_checking(surface):
    surface._song.tracks[0].clip_slots = [object(), object()]
    assert surface._get_clip_slot(0, 1) is surface._song.tracks[0].clip_slots[1]
    with pytest.raises(IndexError):
        surface._get_clip_slot(0, 5)


def test_get_track_info_error_surfaces_as_error_response(surface):
    resp = surface._process_command({"type": "get_track_info", "params": {"track_index": 99}})
    assert resp["status"] == "error"
    assert "out of range" in resp["message"]


# ── Live-touching command implementations (via dispatch) ──────────────────────


def test_create_clip_creates_clip_in_empty_slot(surface):
    resp = surface._process_command(
        {"type": "create_clip", "params": {"track_index": 0, "clip_index": 1, "length": 8.0}}
    )
    assert resp["status"] == "success"
    assert resp["result"]["length"] == 8.0
    assert surface._song.tracks[0].clip_slots[1].has_clip is True


def test_create_clip_rejects_occupied_slot(surface):
    surface._song.tracks[0].clip_slots[0].create_clip(4.0)
    resp = surface._process_command(
        {"type": "create_clip", "params": {"track_index": 0, "clip_index": 0}}
    )
    assert resp["status"] == "error"
    assert "already has a clip" in resp["message"]


def test_add_notes_to_clip_converts_to_live_tuples(surface):
    slot = surface._song.tracks[0].clip_slots[0]
    slot.create_clip(4.0)
    notes = [
        {"pitch": 60, "start_time": 0.0, "duration": 0.5, "velocity": 100, "mute": False},
        {"pitch": 64, "start_time": 0.5, "duration": 0.5, "velocity": 80, "mute": False},
    ]
    resp = surface._process_command(
        {"type": "add_notes_to_clip", "params": {"track_index": 0, "clip_index": 0, "notes": notes}}
    )
    assert resp["status"] == "success"
    assert resp["result"]["note_count"] == 2
    # Live expects a tuple of (pitch, start, duration, velocity, mute) tuples.
    assert slot.clip.notes == (
        (60, 0.0, 0.5, 100, False),
        (64, 0.5, 0.5, 80, False),
    )


def test_add_notes_to_clip_requires_a_clip(surface):
    resp = surface._process_command(
        {"type": "add_notes_to_clip", "params": {"track_index": 0, "clip_index": 0, "notes": []}}
    )
    assert resp["status"] == "error"
    assert "No clip in slot" in resp["message"]


def test_set_clip_name(surface):
    slot = surface._song.tracks[0].clip_slots[0]
    slot.create_clip(4.0)
    resp = surface._process_command(
        {"type": "set_clip_name", "params": {"track_index": 0, "clip_index": 0, "name": "bass"}}
    )
    assert resp["status"] == "success"
    assert slot.clip.name == "bass"


def test_fire_and_stop_clip(surface):
    slot = surface._song.tracks[0].clip_slots[0]
    slot.create_clip(4.0)

    fired = surface._process_command(
        {"type": "fire_clip", "params": {"track_index": 0, "clip_index": 0}}
    )
    assert fired["result"]["fired"] is True
    assert slot.fired is True

    stopped = surface._process_command(
        {"type": "stop_clip", "params": {"track_index": 0, "clip_index": 0}}
    )
    assert stopped["result"]["stopped"] is True
    assert slot.stopped is True
