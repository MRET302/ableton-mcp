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
        self.sends = [_Value(0.0), _Value(0.0)]


class _Param:
    """Mirrors Live.DeviceParameter.DeviceParameter."""

    def __init__(self, name, value=0.0, minimum=0.0, maximum=1.0):
        self.name = name
        self.value = value
        self.min = minimum
        self.max = maximum
        self.default_value = minimum
        self.is_quantized = False
        self.is_enabled = True

    def str_for_value(self, value):
        return f"{value:.2f}"


class _QuantizedParam(_Param):
    """A quantized param whose ``default_value`` raises, as Live does for on/off
    switches and list enums."""

    def __init__(self, name, value=1.0):
        super().__init__(name, value=value)
        self.is_quantized = True

    @property
    def default_value(self):
        raise RuntimeError("There is no default value available for this type of parameter")

    @default_value.setter
    def default_value(self, _value):
        # _Param.__init__ assigns default_value; swallow it so the property wins.
        pass


class _Device:
    """Mirrors Live.Device.Device."""

    def __init__(self, name="Device", class_name="AudioEffectGroupDevice", parameters=None):
        self.name = name
        self.class_name = class_name
        self.parameters = parameters or [_Param("Device On", 1.0), _Param("Dry/Wet", 0.5)]
        self.can_have_chains = False
        self.can_have_drum_pads = False


class _Chain:
    """Mirrors Live.Chain.Chain."""

    def __init__(self, name="Chain"):
        self.name = name
        self.mute = False
        self.solo = False
        self.color = 0
        self.mixer_device = _Mixer()
        self.devices = []

    def delete_device(self, index):
        del self.devices[index]


class _DrumPad:
    """Mirrors Live.DrumPad.DrumPad."""

    def __init__(self, note, name="Pad"):
        self.note = note
        self.name = name
        self.mute = False
        self.solo = False
        self.chains = []


class _Rack(_Device):
    """Mirrors Live.RackDevice.RackDevice (instrument or drum rack)."""

    def __init__(self, name="Rack", drum=False, chain_count=2):
        super().__init__(
            name=name, class_name="DrumGroupDevice" if drum else "InstrumentGroupDevice"
        )
        self.can_have_chains = True
        self.can_have_drum_pads = drum
        self.chains = [_Chain(f"Chain {i}") for i in range(chain_count)]
        self.drum_pads = [_DrumPad(n, f"Pad {n}") for n in range(128)]
        self.visible_drum_pads = [self.drum_pads[36], self.drum_pads[38]] if drum else []
        self.variation_count = 0
        self.selected_variation_index = 0
        self.randomized = False

    def randomize_macros(self):
        self.randomized = True

    def store_variation(self):
        self.variation_count += 1

    def recall_selected_variation(self):
        pass

    def delete_selected_variation(self):
        self.variation_count = max(0, self.variation_count - 1)


class _Envelope:
    """Mirrors Live.Clip automation Envelope (only insert_step is used)."""

    def __init__(self):
        self.steps = []

    def insert_step(self, start, length, value):
        self.steps.append((start, length, value))


class _Clip:
    """Mirrors the Live.Clip.Clip surface the Remote Script touches."""

    def __init__(self, name="", length=4.0):
        self.name = name
        self.length = length
        self.is_playing = False
        self.is_recording = False
        self.is_midi_clip = True
        self.is_audio_clip = False
        self.notes = None
        self.pitch_coarse = 0
        self.pitch_fine = 0.0
        self.color = 0
        self.legato = False
        self.warping = False
        self.cropped = False
        self.duplicated_loop = False
        self.cleared_envelopes = []
        self.last_envelope = None
        self.removed_range = None
        # Notes as Live 12's extended API sees them (MidiNote-like objects).
        self.extended_notes = []
        self.applied_modifications = None
        self.groove = None

    def set_notes(self, notes):
        self.notes = notes

    def get_notes_extended(self, from_pitch, pitch_span, from_time, time_span):
        return [
            n
            for n in self.extended_notes
            if from_pitch <= n.pitch < from_pitch + pitch_span
            and from_time <= n.start_time < from_time + time_span
        ]

    def get_all_notes_extended(self):
        return list(self.extended_notes)

    def apply_note_modifications(self, notes):
        self.applied_modifications = notes

    def remove_notes_extended(self, from_pitch, pitch_span, from_time, time_span):
        self.removed_range = (from_pitch, pitch_span, from_time, time_span)

    def crop(self):
        self.cropped = True

    def duplicate_loop(self):
        self.duplicated_loop = True
        self.length *= 2

    def clear_envelope(self, param):
        self.cleared_envelopes.append(param)

    def create_automation_envelope(self, param):
        self.last_envelope = _Envelope()
        return self.last_envelope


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


class _RoutingType:
    def __init__(self, name):
        self.display_name = name


class _Track:
    def __init__(self, name, clip_slot_count=4):
        self.name = name
        self.mixer_device = _Mixer()
        self.clip_slots = [_ClipSlot() for _ in range(clip_slot_count)]
        self.devices = []
        self.mute = False
        self.solo = False
        self.arm = False
        self.color = 0
        self.can_be_armed = True
        # Routing / grouping
        self.input_routing_type = _RoutingType("Ext. In")
        self.output_routing_type = _RoutingType("Master")
        self.available_input_routing_types = [_RoutingType("Ext. In"), _RoutingType("Resampling")]
        self.available_output_routing_types = [_RoutingType("Master"), _RoutingType("Send Only")]
        self.current_monitoring_state = 1
        self.is_foldable = False
        self.fold_state = False

    def delete_device(self, index):
        del self.devices[index]

    def create_midi_clip(self, start_time, length):
        return _Clip(name="Arrangement MIDI", length=length)


class _Scene:
    def __init__(self, name="", tempo=120.0):
        self.name = name
        self.tempo = tempo
        self.tempo_enabled = False
        self.is_empty = True
        self.time_signature_enabled = False
        self.time_signature_numerator = 4
        self.time_signature_denominator = 4

    def fire(self):
        self.fired = True


class _MasterTrack:
    def __init__(self):
        self.name = "Main"
        self.mixer_device = _Mixer()
        self.devices = []


class _SongView:
    def __init__(self):
        self.selected_track = None
        self.selected_scene = None
        self.highlighted_clip_slot = None
        self.detail_clip = None
        self.follow_song = False
        self.selected_device = None
        self.selected_parameter = None

    def select_device(self, device):
        self.selected_device = device


class _AppView:
    def __init__(self):
        self.shown = []
        self.hidden = []

    def show_view(self, name):
        self.shown.append(name)

    def hide_view(self, name):
        self.hidden.append(name)


class _Sample:
    def __init__(self):
        self.start_marker = 0
        self.end_marker = 1000
        self.warping = False


class _Simpler(_Device):
    """Mirrors a Simpler device (class_name 'OriginalSimpler')."""

    def __init__(self):
        super().__init__(name="Simpler", class_name="OriginalSimpler")
        self.sample = _Sample()


class _BrowserItem:
    def __init__(self, name, uri=None, loadable=False, children=None, is_device=False):
        self.name = name
        self.uri = uri
        self.is_loadable = loadable
        self.is_device = is_device
        self.children = children or []


class _Browser:
    def __init__(self):
        self.instruments = _BrowserItem(
            "Instruments",
            children=[
                _BrowserItem(
                    "Bass",
                    children=[
                        _BrowserItem("Deep Bass", uri="q:Bass:Deep", loadable=True, is_device=True),
                        _BrowserItem("Sub Bass", uri="q:Bass:Sub", loadable=True, is_device=True),
                    ],
                ),
            ],
        )
        self.samples = _BrowserItem(
            "Samples", children=[_BrowserItem("kick.wav", uri="s:kick", loadable=True)]
        )


class _App:
    def __init__(self):
        self.view = _AppView()
        self.browser = _Browser()


class FakeSong:
    def __init__(self, track_count=2, scene_count=2):
        self.tempo = 120.0
        self.signature_numerator = 4
        self.signature_denominator = 4
        self.tracks = [_Track(f"Track {i}") for i in range(track_count)]
        self.return_tracks = [_Track("A Return"), _Track("B Return")]
        self.scenes = [_Scene(f"Scene {i}") for i in range(scene_count)]
        self.master_track = _MasterTrack()
        self.is_playing = False
        self.current_song_time = 0.0
        self.song_length = 16.0
        self.loop = False
        self.loop_start = 0.0
        self.loop_length = 4.0
        self.metronome = False
        self.undo_count = 0
        self.redo_count = 0
        self.can_undo = True
        self.can_redo = True
        self.back_to_arranger = False
        self.start_time = 0.0
        self.appointed_device = None
        self.started_from = None
        self.moved_devices = []
        self.data = {}
        self.stopped_all = False
        self.captured = False
        self.view = _SongView()
        # Recording / performance
        self.session_record = False
        self.arrangement_overdub = False
        self.overdub = False
        self.punch_in = False
        self.punch_out = False
        self.record_mode = False
        self.session_automation_record = False
        self.clip_trigger_quantization = 0
        self.midi_recording_quantization = 0
        self.session_triggered = False
        self.automation_reenabled = False
        # Cue points / groove / scale
        self.cue_points = []
        self.groove_amount = 0.0
        self.swing_amount = 0.0
        self.scale_name = "Major"
        self.root_note = 0
        self.scale_mode = False
        self.jumped = None
        # Undo-step bookkeeping: every mutating command must open and close one.
        self.undo_steps_open = 0
        self.undo_steps_closed = 0

    def begin_undo_step(self):
        self.undo_steps_open += 1

    def end_undo_step(self):
        self.undo_steps_closed += 1

    def trigger_session_record(self, length=None):
        self.session_triggered = True

    def re_enable_automation(self):
        self.automation_reenabled = True

    def jump_to_next_cue(self):
        self.jumped = "next"

    def jump_to_prev_cue(self):
        self.jumped = "prev"

    def set_or_delete_cue(self):
        self.cue_points.append(object())

    # Track management
    def create_audio_track(self, index):
        self.tracks.append(_Track(f"Audio {len(self.tracks)}"))

    def delete_track(self, index):
        del self.tracks[index]

    def duplicate_track(self, index):
        self.tracks.insert(index + 1, _Track(self.tracks[index].name + " (copy)"))

    # Scenes
    def create_scene(self, index):
        self.scenes.append(_Scene(f"Scene {len(self.scenes)}"))

    def delete_scene(self, index):
        del self.scenes[index]

    # Transport
    def undo(self):
        self.undo_count += 1
        return "Rename"

    def redo(self):
        self.redo_count += 1
        return "Rename"

    def start_playing(self):
        self.is_playing = True
        self.started_from = ("start_marker", self.start_time)

    def continue_playing(self):
        self.is_playing = True
        self.started_from = ("playhead", self.current_song_time)

    def move_device(self, device, target, position):
        self.moved_devices.append((device, target, position))
        for track in self.tracks:
            if device in track.devices:
                track.devices.remove(device)
        target.devices.insert(position, device)
        return position

    def set_data(self, key, value):
        self.data[key] = value

    def get_data(self, key, default):
        return self.data.get(key, default)

    def stop_all_clips(self):
        self.stopped_all = True

    def capture_midi(self):
        self.captured = True


@pytest.fixture
def surface():
    inst = remote.AbletonMCP.__new__(remote.AbletonMCP)
    inst.log_message = lambda *a, **k: None
    inst._song = FakeSong()
    inst._app = _App()
    inst.application = lambda: inst._app
    # Main-thread scheduling: run the task inline for deterministic tests.
    inst.schedule_message = lambda _delay, task: task()
    return inst


def test_dispatch_table_shapes(surface):
    handlers = surface._get_command_handlers()
    # Every handler is a _Command with a callable and sane flags.
    for name, handler in handlers.items():
        assert callable(handler.func), name
        assert isinstance(handler.mutates, bool)
        assert handler.timeout > 0
    # A representative read-only and modifying command are classified correctly.
    assert handlers["get_session_info"].mutates is False
    assert handlers["set_tempo"].mutates is True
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


# ── Mixer ─────────────────────────────────────────────────────────────────────


def test_set_track_volume_and_pan(surface):
    surface._process_command(
        {"type": "set_track_volume", "params": {"track_index": 0, "value": 0.5}}
    )
    assert surface._song.tracks[0].mixer_device.volume.value == 0.5
    surface._process_command({"type": "set_track_pan", "params": {"track_index": 0, "pan": -0.3}})
    assert surface._song.tracks[0].mixer_device.panning.value == -0.3


def test_set_track_send_bounds(surface):
    ok = surface._process_command(
        {"type": "set_track_send", "params": {"track_index": 0, "send_index": 1, "value": 0.7}}
    )
    assert ok["status"] == "success"
    assert surface._song.tracks[0].mixer_device.sends[1].value == 0.7
    bad = surface._process_command(
        {"type": "set_track_send", "params": {"track_index": 0, "send_index": 9, "value": 0.7}}
    )
    assert bad["status"] == "error"


def test_set_track_mute_solo_arm(surface):
    surface._process_command({"type": "set_track_mute", "params": {"track_index": 0, "mute": True}})
    surface._process_command({"type": "set_track_solo", "params": {"track_index": 0, "solo": True}})
    surface._process_command({"type": "set_track_arm", "params": {"track_index": 0, "arm": True}})
    t = surface._song.tracks[0]
    assert (t.mute, t.solo, t.arm) == (True, True, True)


# ── Device parameters ─────────────────────────────────────────────────────────


def test_get_and_set_device_parameters(surface):
    surface._song.tracks[0].devices = [_Device(name="Reverb")]
    info = surface._process_command(
        {"type": "get_device_parameters", "params": {"track_index": 0, "device_index": 0}}
    )
    assert info["status"] == "success"
    names = [p["name"] for p in info["result"]["parameters"]]
    assert "Dry/Wet" in names

    by_index = surface._process_command(
        {
            "type": "set_device_parameter",
            "params": {"track_index": 0, "device_index": 0, "parameter_index": 1, "value": 0.9},
        }
    )
    assert by_index["status"] == "success"
    assert surface._song.tracks[0].devices[0].parameters[1].value == 0.9

    by_name = surface._process_command(
        {
            "type": "set_device_parameter_by_name",
            "params": {
                "track_index": 0,
                "device_index": 0,
                "parameter_name": "Dry/Wet",
                "value": 0.25,
            },
        }
    )
    assert by_name["status"] == "success"
    assert surface._song.tracks[0].devices[0].parameters[1].value == 0.25


def test_set_device_parameter_unknown_name_errors(surface):
    surface._song.tracks[0].devices = [_Device()]
    resp = surface._process_command(
        {
            "type": "set_device_parameter_by_name",
            "params": {"track_index": 0, "device_index": 0, "parameter_name": "Nope", "value": 1},
        }
    )
    assert resp["status"] == "error"
    assert "not found" in resp["message"]


def test_get_device_parameters_tolerates_quantized_default_value(surface):
    # A quantized param raises on ``default_value`` (as Live does); serialization
    # must not blow up the whole call — it falls back to None.
    surface._song.tracks[0].devices = [
        _Device(
            name="Auto Filter", parameters=[_QuantizedParam("Device On"), _Param("Frequency", 0.5)]
        )
    ]
    info = surface._process_command(
        {"type": "get_device_parameters", "params": {"track_index": 0, "device_index": 0}}
    )
    assert info["status"] == "success"
    params = info["result"]["parameters"]
    on = next(p for p in params if p["name"] == "Device On")
    assert on["default_value"] is None
    assert on["is_quantized"] is True
    # Non-quantized params still report their real default.
    freq = next(p for p in params if p["name"] == "Frequency")
    assert freq["default_value"] == 0.0


# ── Track management ──────────────────────────────────────────────────────────


def test_create_and_delete_audio_track(surface):
    before = len(surface._song.tracks)
    created = surface._process_command({"type": "create_audio_track", "params": {"index": -1}})
    assert created["status"] == "success"
    assert len(surface._song.tracks) == before + 1
    surface._process_command({"type": "delete_track", "params": {"track_index": 0}})
    assert len(surface._song.tracks) == before


# ── Scenes ────────────────────────────────────────────────────────────────────


def test_scene_crud_and_fire(surface):
    scenes = surface._process_command({"type": "get_scenes", "params": {}})
    assert scenes["result"]["scene_count"] == 2
    surface._process_command({"type": "create_scene", "params": {"index": -1}})
    assert len(surface._song.scenes) == 3
    surface._process_command(
        {"type": "set_scene_name", "params": {"scene_index": 0, "name": "Intro"}}
    )
    assert surface._song.scenes[0].name == "Intro"
    fired = surface._process_command({"type": "fire_scene", "params": {"scene_index": 0}})
    assert fired["result"]["fired"] is True


# ── Transport / global ────────────────────────────────────────────────────────


def test_transport_toggles(surface):
    surface._process_command({"type": "undo", "params": {}})
    surface._process_command({"type": "redo", "params": {}})
    surface._process_command({"type": "set_metronome", "params": {"on": True}})
    surface._process_command(
        {"type": "set_loop", "params": {"loop_start": 4.0, "loop_length": 8.0, "enabled": True}}
    )
    surface._process_command(
        {"type": "set_time_signature", "params": {"numerator": 3, "denominator": 4}}
    )
    song = surface._song
    assert song.undo_count == 1
    assert song.redo_count == 1
    assert song.metronome is True
    assert (song.loop_start, song.loop_length, song.loop) == (4.0, 8.0, True)
    assert (song.signature_numerator, song.signature_denominator) == (3, 4)


# ── Racks / drum racks ────────────────────────────────────────────────────────


def test_get_rack_chains_and_set_chain(surface):
    surface._song.tracks[0].devices = [_Rack(name="Instrument Rack", chain_count=3)]
    chains = surface._process_command(
        {"type": "get_rack_chains", "params": {"track_index": 0, "device_index": 0}}
    )
    assert chains["status"] == "success"
    assert len(chains["result"]["chains"]) == 3

    surface._process_command(
        {
            "type": "set_chain_mute",
            "params": {"track_index": 0, "device_index": 0, "chain_index": 1, "mute": True},
        }
    )
    assert surface._song.tracks[0].devices[0].chains[1].mute is True

    surface._process_command(
        {
            "type": "set_chain_volume",
            "params": {"track_index": 0, "device_index": 0, "chain_index": 0, "value": 0.6},
        }
    )
    assert surface._song.tracks[0].devices[0].chains[0].mixer_device.volume.value == 0.6


def test_rack_required_for_chain_tools(surface):
    surface._song.tracks[0].devices = [_Device(name="Reverb")]
    resp = surface._process_command(
        {"type": "get_rack_chains", "params": {"track_index": 0, "device_index": 0}}
    )
    assert resp["status"] == "error"
    assert "not a rack" in resp["message"]


def test_drum_pads(surface):
    surface._song.tracks[0].devices = [_Rack(name="Drum Rack", drum=True)]
    pads = surface._process_command(
        {"type": "get_drum_pads", "params": {"track_index": 0, "device_index": 0}}
    )
    assert pads["status"] == "success"
    notes = [p["note"] for p in pads["result"]["drum_pads"]]
    assert 36 in notes

    surface._process_command(
        {
            "type": "set_drum_pad_solo",
            "params": {"track_index": 0, "device_index": 0, "pad_note": 36, "solo": True},
        }
    )
    assert surface._song.tracks[0].devices[0].drum_pads[36].solo is True


def test_randomize_and_store_variation(surface):
    rack = _Rack(name="Rack")
    surface._song.tracks[0].devices = [rack]
    surface._process_command(
        {"type": "randomize_macros", "params": {"track_index": 0, "device_index": 0}}
    )
    assert rack.randomized is True
    surface._process_command(
        {"type": "store_variation", "params": {"track_index": 0, "device_index": 0}}
    )
    assert rack.variation_count == 1


# ── Selection / navigation ────────────────────────────────────────────────────


def test_select_track_and_scene(surface):
    surface._process_command({"type": "select_track", "params": {"track_index": 1}})
    assert surface._song.view.selected_track is surface._song.tracks[1]
    surface._process_command({"type": "select_scene", "params": {"scene_index": 0}})
    assert surface._song.view.selected_scene is surface._song.scenes[0]


def test_show_and_hide_view(surface):
    surface._process_command({"type": "show_view", "params": {"view_name": "Arranger"}})
    surface._process_command({"type": "hide_view", "params": {"view_name": "Browser"}})
    assert "Arranger" in surface._app.view.shown
    assert "Browser" in surface._app.view.hidden


def test_select_device(surface):
    surface._song.tracks[0].devices = [_Device(name="Operator")]
    surface._process_command(
        {"type": "select_device", "params": {"track_index": 0, "device_index": 0}}
    )
    assert surface._song.view.selected_device is surface._song.tracks[0].devices[0]


# ── Recording / performance ───────────────────────────────────────────────────


def test_recording_toggles(surface):
    surface._process_command({"type": "set_session_record", "params": {"on": True}})
    surface._process_command({"type": "set_overdub", "params": {"on": True}})
    surface._process_command(
        {"type": "set_punch", "params": {"punch_in": True, "punch_out": False}}
    )
    surface._process_command({"type": "set_record_mode", "params": {"on": True}})
    surface._process_command({"type": "trigger_session_record", "params": {"record_length": 4.0}})
    surface._process_command({"type": "re_enable_automation", "params": {}})
    surface._process_command({"type": "set_clip_trigger_quantization", "params": {"value": 4}})
    song = surface._song
    assert song.session_record is True
    assert song.overdub is True
    assert (song.punch_in, song.punch_out) == (True, False)
    assert song.record_mode is True
    assert song.session_triggered is True
    assert song.automation_reenabled is True
    assert song.clip_trigger_quantization == 4


class _DeferredSong(FakeSong):
    """Simulates Live deferring writes: reads always return the pre-change value,
    so a handler that reads a property back in the same call sees stale state."""

    @property
    def record_mode(self):
        return False

    @record_mode.setter
    def record_mode(self, value):
        self._record_mode_written = value

    @property
    def session_record(self):
        return False

    @session_record.setter
    def session_record(self, value):
        self._session_record_written = value

    @property
    def current_song_time(self):
        return 999.0

    @current_song_time.setter
    def current_song_time(self, value):
        self._current_song_time_written = value


def test_setters_echo_intent_not_deferred_readback(surface):
    surface._song = _DeferredSong()

    rec = surface._process_command({"type": "set_record_mode", "params": {"on": True}})
    assert rec["result"]["record_mode"] is True  # echoes intent, not stale False
    assert surface._song._record_mode_written is True  # the write still happened

    sess = surface._process_command({"type": "set_session_record", "params": {"on": True}})
    assert sess["result"]["session_record"] is True
    assert surface._song._session_record_written is True

    seek = surface._process_command({"type": "set_current_song_time", "params": {"time": 16.0}})
    assert seek["result"]["current_song_time"] == 16.0  # not the stale 999.0
    assert surface._song._current_song_time_written == 16.0


# ── Deep clip editing ─────────────────────────────────────────────────────────


def test_set_clip_pitch_color_legato(surface):
    slot = surface._song.tracks[0].clip_slots[0]
    slot.create_clip(4.0)
    surface._process_command(
        {
            "type": "set_clip_pitch",
            "params": {"track_index": 0, "clip_index": 0, "coarse": 7, "fine": 10.0},
        }
    )
    surface._process_command(
        {"type": "set_clip_color", "params": {"track_index": 0, "clip_index": 0, "color": 0xFF0000}}
    )
    surface._process_command(
        {"type": "set_clip_legato", "params": {"track_index": 0, "clip_index": 0, "on": True}}
    )
    clip = slot.clip
    assert (clip.pitch_coarse, clip.pitch_fine) == (7, 10.0)
    assert clip.color == 0xFF0000
    assert clip.legato is True


def test_crop_and_duplicate_loop(surface):
    slot = surface._song.tracks[0].clip_slots[0]
    slot.create_clip(4.0)
    surface._process_command({"type": "crop_clip", "params": {"track_index": 0, "clip_index": 0}})
    assert slot.clip.cropped is True
    surface._process_command(
        {"type": "duplicate_clip_loop", "params": {"track_index": 0, "clip_index": 0}}
    )
    assert slot.clip.duplicated_loop is True
    assert slot.clip.length == 8.0


def test_set_clip_envelope_writes_steps(surface):
    surface._song.tracks[0].devices = [_Device(name="Auto Filter")]
    slot = surface._song.tracks[0].clip_slots[0]
    slot.create_clip(4.0)
    resp = surface._process_command(
        {
            "type": "set_clip_envelope",
            "params": {
                "track_index": 0,
                "clip_index": 0,
                "device_index": 0,
                "parameter_index": 1,
                "points": [{"time": 0.0, "value": 0.2}, {"time": 2.0, "value": 0.9}],
            },
        }
    )
    assert resp["status"] == "success"
    assert resp["result"]["point_count"] == 2
    assert len(slot.clip.last_envelope.steps) == 2
    # First step spans 0.0 -> 2.0 at value 0.2.
    assert slot.clip.last_envelope.steps[0] == (0.0, 2.0, 0.2)


def test_create_arrangement_midi_clip(surface):
    resp = surface._process_command(
        {
            "type": "create_arrangement_midi_clip",
            "params": {"track_index": 0, "start_time": 8.0, "length": 4.0},
        }
    )
    assert resp["status"] == "success"
    assert resp["result"]["length"] == 4.0


# ── Cue / groove / scale / master & returns ───────────────────────────────────


def test_cue_points(surface):
    surface._process_command({"type": "set_or_delete_cue", "params": {}})
    assert len(surface._song.cue_points) == 1
    surface._process_command({"type": "jump_to_next_cue", "params": {}})
    assert surface._song.jumped == "next"


def test_scale_and_groove(surface):
    surface._process_command(
        {
            "type": "set_scale",
            "params": {"scale_name": "Dorian", "root_note": 2, "scale_mode": True},
        }
    )
    surface._process_command({"type": "set_groove_amount", "params": {"amount": 0.5}})
    song = surface._song
    assert (song.scale_name, song.root_note, song.scale_mode) == ("Dorian", 2, True)
    assert song.groove_amount == 0.5


def test_master_and_return_mixer(surface):
    surface._process_command({"type": "set_master_volume", "params": {"value": 0.7}})
    assert surface._song.master_track.mixer_device.volume.value == 0.7
    surface._process_command(
        {"type": "set_return_volume", "params": {"return_index": 1, "value": 0.4}}
    )
    assert surface._song.return_tracks[1].mixer_device.volume.value == 0.4
    bad = surface._process_command(
        {"type": "set_return_volume", "params": {"return_index": 9, "value": 0.4}}
    )
    assert bad["status"] == "error"


# ── Routing / grouping ────────────────────────────────────────────────────────


class _GroupTrack(_Track):
    """Live raises on a group track's monitoring state, with a misleading message."""

    @property
    def current_monitoring_state(self):
        raise RuntimeError("Main and Return Tracks have no monitoring state!")

    @current_monitoring_state.setter
    def current_monitoring_state(self, value):
        if hasattr(self, "fold_state"):  # constructed; _Track.__init__ sets it first
            raise RuntimeError("Main and Return Tracks have no monitoring state!")


def test_routing_of_a_group_track(surface):
    group = _GroupTrack("Group")
    group.is_foldable = True
    surface._song.tracks[0] = group

    info = surface._process_command({"type": "get_track_routing", "params": {"track_index": 0}})
    bad = surface._process_command(
        {"type": "set_track_monitoring", "params": {"track_index": 0, "state": 0}}
    )

    assert info["status"] == "success", info
    assert info["result"]["monitoring_state"] is None
    assert info["result"]["is_group"] is True
    assert bad["status"] == "error"
    assert "group track" in bad["message"]


def test_track_routing(surface):
    info = surface._process_command({"type": "get_track_routing", "params": {"track_index": 0}})
    assert info["status"] == "success"
    assert "Resampling" in info["result"]["available_inputs"]

    surface._process_command(
        {
            "type": "set_track_input_routing",
            "params": {"track_index": 0, "routing_name": "Resampling"},
        }
    )
    assert surface._song.tracks[0].input_routing_type.display_name == "Resampling"

    surface._process_command(
        {"type": "set_track_monitoring", "params": {"track_index": 0, "state": 0}}
    )
    assert surface._song.tracks[0].current_monitoring_state == 0

    bad = surface._process_command(
        {
            "type": "set_track_input_routing",
            "params": {"track_index": 0, "routing_name": "Nonexistent"},
        }
    )
    assert bad["status"] == "error"


def test_group_fold_requires_group(surface):
    resp = surface._process_command(
        {"type": "set_group_fold", "params": {"track_index": 0, "folded": True}}
    )
    assert resp["status"] == "error"
    surface._song.tracks[0].is_foldable = True
    ok = surface._process_command(
        {"type": "set_group_fold", "params": {"track_index": 0, "folded": True}}
    )
    assert ok["status"] == "success"
    assert surface._song.tracks[0].fold_state is True


# ── Capability discovery / observability ──────────────────────────────────────


def test_get_capabilities(surface):
    resp = surface._process_command({"type": "get_capabilities", "params": {}})
    assert resp["status"] == "success"
    assert resp["result"]["version"]
    assert "get_capabilities" in resp["result"]["commands"]
    assert "set_device_parameter" in resp["result"]["commands"]


def test_get_transport_state(surface):
    resp = surface._process_command({"type": "get_transport_state", "params": {}})
    assert resp["status"] == "success"
    assert resp["result"]["tempo"] == 120.0
    assert len(resp["result"]["tracks"]) == 2


def test_get_scale(surface):
    surface._song.scale_name = "Dorian"
    surface._song.root_note = 2
    resp = surface._process_command({"type": "get_scale", "params": {}})
    assert resp["result"]["scale_name"] == "Dorian"
    assert resp["result"]["root_note"] == 2


def test_get_selection(surface):
    surface._process_command({"type": "select_track", "params": {"track_index": 1}})
    resp = surface._process_command({"type": "get_selection", "params": {}})
    assert resp["result"]["selected_track_index"] == 1


def test_get_meters_defaults(surface):
    # Fake tracks have no meter attrs; the safe getter falls back to 0.0.
    resp = surface._process_command({"type": "get_meters", "params": {}})
    assert resp["status"] == "success"
    assert resp["result"]["tracks"][0]["output_level"] == 0.0
    assert "master" in resp["result"]


def test_get_meters_reports_the_level_now_beside_the_peak_hold(surface):
    track = surface._song.tracks[0]
    track.output_meter_left = 0.4
    track.output_meter_right = 0.6
    track.output_meter_level = 0.9  # Live's ~1 s peak hold
    resp = surface._process_command({"type": "get_meters", "params": {}})
    meter = resp["result"]["tracks"][0]
    assert meter["output_now"] == 0.6
    assert meter["output_level"] == 0.9


def test_search_browser(surface):
    resp = surface._process_command(
        {"type": "search_browser", "params": {"query": "bass", "category": "instruments"}}
    )
    assert resp["status"] == "success"
    names = [r["name"] for r in resp["result"]["results"]]
    assert "Deep Bass" in names and "Sub Bass" in names
    # The non-loadable "Bass" folder is not returned.
    assert "Bass" not in names


# ── Simpler sample range / selective note editing ─────────────────────────────


def test_set_simpler_sample_range(surface):
    surface._song.tracks[0].devices = [_Simpler()]
    surface._process_command(
        {
            "type": "set_simpler_sample_range",
            "params": {"track_index": 0, "device_index": 0, "start": 100, "end": 500},
        }
    )
    sample = surface._song.tracks[0].devices[0].sample
    assert (sample.start_marker, sample.end_marker) == (100, 500)


def test_remove_notes_range(surface):
    slot = surface._song.tracks[0].clip_slots[0]
    slot.create_clip(4.0)
    surface._process_command(
        {
            "type": "remove_notes_range",
            "params": {
                "track_index": 0,
                "clip_index": 0,
                "from_pitch": 60,
                "pitch_span": 1,
                "from_time": 0.0,
                "time_span": 2.0,
            },
        }
    )
    assert slot.clip.removed_range == (60, 1, 0.0, 2.0)


class _MidiNote:
    def __init__(self, note_id, pitch, start_time, velocity=100.0):
        self.note_id = note_id
        self.pitch = pitch
        self.start_time = start_time
        self.duration = 0.25
        self.velocity = velocity
        self.mute = False
        self.probability = 1.0
        self.velocity_deviation = 0.0
        self.release_velocity = 64.0


def _clip_with_notes(surface):
    slot = surface._song.tracks[0].clip_slots[0]
    slot.create_clip(4.0)
    slot.clip.extended_notes = [
        _MidiNote(1, 60, 0.0),
        _MidiNote(2, 60, 1.0),
        _MidiNote(3, 64, 1.0),
    ]
    return slot.clip


def test_remove_notes_range_reports_how_many(surface):
    _clip_with_notes(surface)
    resp = surface._process_command(
        {
            "type": "remove_notes_range",
            "params": {
                "track_index": 0,
                "clip_index": 0,
                "from_pitch": 60,
                "pitch_span": 1,
                "from_time": 0.0,
                "time_span": 4.0,
            },
        }
    )
    assert resp["result"]["removed"] == 2


def test_clip_notes_carry_ids_and_per_note_settings(surface):
    _clip_with_notes(surface)
    resp = surface._process_command(
        {"type": "get_clip_notes", "params": {"track_index": 0, "clip_index": 0}}
    )
    first = resp["result"]["notes"][0]
    assert first["note_id"] == 1
    assert first["probability"] == 1.0
    assert first["release_velocity"] == 64.0


def test_modify_notes_changes_only_the_given_fields(surface):
    clip = _clip_with_notes(surface)
    resp = surface._process_command(
        {
            "type": "modify_notes",
            "params": {
                "track_index": 0,
                "clip_index": 0,
                "changes": [
                    {"note_id": 2, "velocity": 90, "probability": 0.5},
                    {"note_id": 99, "velocity": 10},
                ],
            },
        }
    )
    result = resp["result"]
    assert result["changed"] == 1
    assert result["missing_note_ids"] == [99]
    note = next(n for n in clip.applied_modifications if n.note_id == 2)
    assert (note.velocity, note.probability, note.pitch) == (90.0, 0.5, 60)


def test_modify_notes_rejects_an_unknown_field(surface):
    _clip_with_notes(surface)
    resp = surface._process_command(
        {
            "type": "modify_notes",
            "params": {"track_index": 0, "clip_index": 0, "changes": [{"note_id": 1, "colour": 3}]},
        }
    )
    assert resp["status"] == "error"
    assert "Unknown note field" in resp["message"]


def test_disarming_a_track_that_cannot_be_armed_succeeds(surface):
    track = surface._song.tracks[0]
    track.can_be_armed = False
    resp = surface._process_command(
        {"type": "set_track_arm", "params": {"track_index": 0, "arm": False}}
    )
    assert resp["status"] == "success"
    assert resp["result"]["arm"] is False
    resp = surface._process_command(
        {"type": "set_track_arm", "params": {"track_index": 0, "arm": True}}
    )
    assert resp["status"] == "error"


def test_scene_time_signature_set_and_removed(surface):
    surface._song.scenes = [_Scene("Intro")]
    resp = surface._process_command(
        {
            "type": "set_scene_time_signature",
            "params": {"scene_index": 0, "numerator": 7, "denominator": 8},
        }
    )
    assert resp["result"]["time_signature"] == "7/8"
    resp = surface._process_command(
        {"type": "set_scene_time_signature", "params": {"scene_index": 0, "numerator": None}}
    )
    assert resp["result"]["time_signature"] is None
    resp = surface._process_command(
        {
            "type": "set_scene_time_signature",
            "params": {"scene_index": 0, "numerator": 7, "denominator": 3},
        }
    )
    assert resp["status"] == "error"


# ── The Live Set as a file ────────────────────────────────────────────────────


class _Bridge:
    def __init__(self, path=None):
        self.path = path
        self.set_has_unsaved_changes = True
        self.saves = 0
        self.new_sets = 0

    def save_current_set(self):
        self.saves += 1
        if self.path is not None:
            self.path.write_text("saved")
        self.set_has_unsaved_changes = False

    def create_new_live_set(self):
        self.new_sets += 1


@pytest.fixture
def bridge(monkeypatch):
    from AbletonMCP_Remote_Script import _song

    def install(instance):
        monkeypatch.setattr(_song, "_licensing_bridge", lambda: instance)
        return instance

    return install


def test_an_untitled_set_is_not_saved(surface, bridge):
    fake = bridge(_Bridge())
    surface._song.file_path = ""
    resp = surface._process_command({"type": "save_live_set", "params": {}})
    assert resp["status"] == "error"
    assert "never been saved" in resp["message"]
    assert fake.saves == 0
    info = surface._process_command({"type": "get_set_info", "params": {}})["result"]
    assert info["file_path"] is None
    assert info["can_save"] is False


def test_a_saved_set_saves_to_its_file(surface, bridge, tmp_path):
    path = tmp_path / "Song.als"
    path.write_text("old")
    fake = bridge(_Bridge(path))
    surface._song.file_path = str(path)
    info = surface._process_command({"type": "get_set_info", "params": {}})["result"]
    assert info["name"] == "Song"
    assert info["has_unsaved_changes"] is True
    assert info["can_save"] is True
    resp = surface._process_command({"type": "save_live_set", "params": {}})
    assert resp["status"] == "success", resp
    assert fake.saves == 1
    assert resp["result"]["has_unsaved_changes"] is False


def test_new_set_refused_while_changes_are_unsaved(surface, bridge):
    fake = bridge(_Bridge())
    resp = surface._process_command({"type": "new_live_set", "params": {}})
    assert resp["status"] == "error"
    assert fake.new_sets == 0
    assert "save" in resp["message"].lower()
    fake.set_has_unsaved_changes = False
    resp = surface._process_command({"type": "new_live_set", "params": {}})
    assert resp["status"] == "success", resp
    assert fake.new_sets == 1


def test_no_bridge_means_a_clear_error(surface, bridge, tmp_path):
    bridge(None)
    surface._song.file_path = str(tmp_path / "Song.als")
    resp = surface._process_command({"type": "save_live_set", "params": {}})
    assert resp["status"] == "error"
    assert "does not expose saving" in resp["message"]


def test_the_bridge_is_looked_up_afresh_every_time(monkeypatch):
    """Live replaces its licensing bridge when it loads a set; a kept reference
    to the old one crashed Live, so nothing may be cached."""
    import gc
    import importlib
    import types

    from AbletonMCP_Remote_Script import _song

    class PythonLicensingBridge:
        pass

    fake_module = types.SimpleNamespace(PythonLicensingBridge=PythonLicensingBridge)
    real_import = importlib.import_module
    monkeypatch.setattr(
        _song.importlib,
        "import_module",
        lambda name: fake_module if name == "Live.Licensing" else real_import(name),
    )
    first = PythonLicensingBridge()
    assert _song._licensing_bridge() is first
    del first
    gc.collect()
    assert _song._licensing_bridge() is None
    second = PythonLicensingBridge()
    assert _song._licensing_bridge() is second


def test_licensing_bridge_refuses_to_guess_between_two(monkeypatch):
    """An old set's bridge can linger next to the new one; calling the old one
    crashed Live, so with two tracked the lookup uses neither."""
    import importlib
    import types

    from AbletonMCP_Remote_Script import _song

    class PythonLicensingBridge:
        pass

    fake_module = types.SimpleNamespace(PythonLicensingBridge=PythonLicensingBridge)
    real_import = importlib.import_module
    monkeypatch.setattr(
        _song.importlib,
        "import_module",
        lambda name: fake_module if name == "Live.Licensing" else real_import(name),
    )
    one = PythonLicensingBridge()
    assert _song._licensing_bridge() is one
    two = PythonLicensingBridge()
    assert _song._licensing_bridge() is None
    assert _song._bridge_search["instances"] == 2
    del two


# ── Full API coverage (2.16) ──────────────────────────────────────────────────


def test_duplicate_notes_by_id_returns_new_ids(surface):
    clip = _clip_with_notes(surface)
    calls = []
    clip.duplicate_notes_by_id = lambda ids, dest, shift: calls.append((ids, dest, shift)) or [7, 8]
    resp = surface._process_command(
        {
            "type": "duplicate_notes",
            "params": {"track_index": 0, "clip_index": 0, "note_ids": [1, 3], "transpose": 12},
        }
    )
    assert resp["result"]["new_note_ids"] == [7, 8]
    assert calls == [([1, 3], None, 12)]


def test_duplicate_notes_refuses_unknown_ids(surface):
    _clip_with_notes(surface)
    resp = surface._process_command(
        {"type": "duplicate_notes", "params": {"track_index": 0, "clip_index": 0, "note_ids": [9]}}
    )
    assert resp["status"] == "error"
    assert "[9]" in resp["message"]


def test_remove_notes_by_id_reports_missing(surface):
    clip = _clip_with_notes(surface)
    removed = []
    clip.remove_notes_by_id = removed.extend
    resp = surface._process_command(
        {
            "type": "remove_notes_by_id",
            "params": {"track_index": 0, "clip_index": 0, "note_ids": [2, 99]},
        }
    )
    assert removed == [2]
    assert resp["result"]["removed"] == 1
    assert resp["result"]["missing_note_ids"] == [99]


def test_note_ids_must_be_integers(surface):
    _clip_with_notes(surface)
    resp = surface._process_command(
        {
            "type": "remove_notes_by_id",
            "params": {"track_index": 0, "clip_index": 0, "note_ids": ["1"]},
        }
    )
    assert resp["status"] == "error"


class _DialogApp(_App):
    def __init__(self, open_count=0):
        super().__init__()
        self.open_dialog_count = open_count
        self.current_dialog_message = "Missing files" if open_count else ""
        self.current_dialog_button_count = 2 if open_count else 0
        self.pressed = []

    def press_current_dialog_button(self, index):
        self.pressed.append(index)


def test_dialog_read_and_press(surface):
    surface._app = _DialogApp(open_count=1)
    info = surface._process_command({"type": "get_dialog", "params": {}})["result"]
    assert info == {"open_dialog_count": 1, "message": "Missing files", "button_count": 2}
    out_of_range = surface._process_command(
        {"type": "press_dialog_button", "params": {"button_index": 2}}
    )
    assert out_of_range["status"] == "error"
    resp = surface._process_command({"type": "press_dialog_button", "params": {"button_index": 0}})
    assert resp["status"] == "success"
    assert surface._app.pressed == [0]


def test_pressing_without_a_dialog_is_refused(surface):
    surface._app = _DialogApp(open_count=0)
    resp = surface._process_command({"type": "press_dialog_button", "params": {"button_index": 0}})
    assert resp["status"] == "error"
    assert "No dialog" in resp["message"]


def test_track_panning_rejects_an_unknown_mode(surface):
    resp = surface._process_command(
        {"type": "set_track_panning", "params": {"track_index": 0, "mode": "wide"}}
    )
    assert resp["status"] == "error"
    assert "mode must be one of" in resp["message"]


def test_crossfade_assign_rejects_an_unknown_side(surface):
    resp = surface._process_command(
        {"type": "set_crossfade_assign", "params": {"track_index": 0, "assign": "C"}}
    )
    assert resp["status"] == "error"


# ── Sidechain input ───────────────────────────────────────────────────────────


class _Routing:
    def __init__(self, display_name):
        self.display_name = display_name


def _compressor():
    device = _Device(name="Compressor", class_name="Compressor2")
    device.available_input_routing_types = [
        _Routing("No Input"),
        _Routing("1-Kick"),
        _Routing("2-Bass"),
    ]
    device.available_input_routing_channels = [_Routing("Pre FX"), _Routing("Post FX")]
    device.input_routing_type = device.available_input_routing_types[0]
    device.input_routing_channel = device.available_input_routing_channels[1]
    return device


def test_sidechain_is_set_by_a_unique_part_of_the_source_name(surface):
    surface._song.tracks[0].devices = [_compressor()]
    resp = surface._process_command(
        {
            "type": "set_device_sidechain",
            "params": {"track_index": 0, "device_index": 0, "source": "kick", "channel": "pre"},
        }
    )
    assert resp["status"] == "success", resp
    assert resp["result"]["source"] == "1-Kick"
    assert resp["result"]["channel"] == "Pre FX"
    read = surface._process_command(
        {"type": "get_device_sidechain", "params": {"track_index": 0, "device_index": 0}}
    )
    assert read["result"]["source"] == "1-Kick"
    assert read["result"]["available_sources"] == ["No Input", "1-Kick", "2-Bass"]


def test_sidechain_refuses_ambiguous_or_unknown_sources(surface):
    surface._song.tracks[0].devices = [_compressor()]
    for source in ("-", "Snare"):
        resp = surface._process_command(
            {
                "type": "set_device_sidechain",
                "params": {"track_index": 0, "device_index": 0, "source": source},
            }
        )
        assert resp["status"] == "error"
        assert "Available: No Input, 1-Kick, 2-Bass" in resp["message"]


def test_sidechain_on_a_device_without_one_errors(surface):
    surface._song.tracks[0].devices = [_Device(name="Reverb")]
    resp = surface._process_command(
        {"type": "get_device_sidechain", "params": {"track_index": 0, "device_index": 0}}
    )
    assert resp["status"] == "error"
    assert "no sidechain input" in resp["message"]


# ── Ramped envelopes ──────────────────────────────────────────────────────────


def _ramp_values(steps):
    return [round(v, 4) for _, _, v in steps]


def test_set_clip_envelope_ramp_moves_in_a_straight_line(surface):
    surface._song.tracks[0].devices = [_Device(name="Auto Filter")]
    slot = surface._song.tracks[0].clip_slots[0]
    slot.create_clip(4.0)
    resp = surface._process_command(
        {
            "type": "set_clip_envelope",
            "params": {
                "track_index": 0,
                "clip_index": 0,
                "device_index": 0,
                "parameter_index": 1,
                "shape": "ramp",
                "points": [{"time": 0.0, "value": 0.0}, {"time": 1.0, "value": 1.0}],
            },
        }
    )
    assert resp["status"] == "success", resp
    steps = slot.clip.last_envelope.steps
    ramp = steps[:-1]
    assert len(ramp) == 16  # 1/16-beat steps over one beat
    values = _ramp_values(ramp)
    assert values == sorted(values) and 0.0 < values[0] < 0.1 and 0.9 < values[-1] < 1.0
    assert steps[-1] == (1.0, 3.0, 1.0)  # the last value holds to the clip's end


def test_envelope_values_are_clamped_to_the_parameter_range(surface):
    surface._song.tracks[0].devices = [_Device(name="Auto Filter")]
    slot = surface._song.tracks[0].clip_slots[0]
    slot.create_clip(4.0)
    surface._process_command(
        {
            "type": "set_clip_envelope",
            "params": {
                "track_index": 0,
                "clip_index": 0,
                "device_index": 0,
                "parameter_index": 1,
                "points": [{"time": 0.0, "value": 7.0}],
            },
        }
    )
    assert slot.clip.last_envelope.steps == [(0.0, 4.0, 1.0)]


class _ArrangementClip(_Clip):
    def __init__(self, name, start_time, length):
        super().__init__(name=name, length=length)
        self.start_time = start_time


class _RefusingClip(_ArrangementClip):
    def create_automation_envelope(self, parameter):
        raise RuntimeError("Not a session clip or parameter belongs to another track.")


def _arranged(surface, clip_type=_ArrangementClip):
    track = surface._song.tracks[0]
    for value in (track.mixer_device.volume, *track.mixer_device.sends):
        value.name, value.min, value.max = "Mixer", 0.0, 1.0
    track.arrangement_clips = [clip_type("Intro", 0.0, 16.0), clip_type("Drop", 16.0, 8.0)]
    return track


def test_arrangement_clip_envelope_rides_the_mixer(surface):
    track = _arranged(surface)
    resp = surface._process_command(
        {
            "type": "set_arrangement_clip_envelope",
            "params": {
                "track_index": 0,
                "clip_start": 16.0,
                "mixer": "send:1",
                "points": [{"time": 0.0, "value": 0.0}, {"time": 4.0, "value": 0.6}],
            },
        }
    )
    assert resp["status"] == "success", resp
    assert resp["result"]["clip_name"] == "Drop"
    assert resp["result"]["experimental"] is True
    drop = track.arrangement_clips[1]
    assert len(drop.last_envelope.steps) == 64 + 1  # a ramp by default, then the hold
    assert track.arrangement_clips[0].last_envelope is None


def test_arrangement_clip_envelope_explains_lives_refusal(surface):
    _arranged(surface, _RefusingClip)
    resp = surface._process_command(
        {
            "type": "set_arrangement_clip_envelope",
            "params": {"track_index": 0, "clip_start": 0.0, "mixer": "volume", "points": []},
        }
    )
    assert resp["status"] == "error"
    assert "Not a session clip" in resp["message"]
    assert "duplicate_to_arrangement" in resp["message"]


def test_arrangement_clip_envelope_needs_a_clip_at_that_beat(surface):
    _arranged(surface)
    resp = surface._process_command(
        {
            "type": "set_arrangement_clip_envelope",
            "params": {"track_index": 0, "clip_start": 4.0, "mixer": "volume", "points": []},
        }
    )
    assert resp["status"] == "error"
    assert "clips start at: 0, 16" in resp["message"]


def test_arrangement_clip_envelope_rejects_an_unknown_mixer_target(surface):
    _arranged(surface)
    resp = surface._process_command(
        {
            "type": "set_arrangement_clip_envelope",
            "params": {"track_index": 0, "clip_start": 0.0, "mixer": "reverb", "points": []},
        }
    )
    assert resp["status"] == "error"
    assert "send:N" in resp["message"]


def test_set_clip_warping_sets_the_warp_mode(surface):
    slot = surface._song.tracks[0].clip_slots[0]
    slot.create_clip(4.0)
    clip = slot.clip
    clip.is_audio_clip, clip.is_midi_clip, clip.warp_mode = True, False, 0
    params = {"track_index": 0, "clip_index": 0, "warping": True, "warp_mode": 3}
    resp = surface._process_command({"type": "set_clip_warping", "params": params})
    assert resp["status"] == "success", resp
    assert resp["result"] == {"warping": True, "warp_mode": 3}
    # without a mode, the mode is left as it was
    params = {"track_index": 0, "clip_index": 0, "warping": False}
    resp = surface._process_command({"type": "set_clip_warping", "params": params})
    assert resp["result"] == {"warping": False, "warp_mode": 3}


def test_source_hash_matches_the_servers():
    """The Remote Script and the MCP server hash the same files the same way,
    or the stale-install check would always fire (or never)."""
    import os

    from AbletonMCP_Remote_Script._source import source_hash
    from MCP_Server.provenance import checkout_source_hash

    directory = os.path.dirname(os.path.abspath(remote.__file__))
    assert source_hash(directory) == checkout_source_hash()
    assert remote.SOURCE_HASH == checkout_source_hash()


def test_reload_swaps_in_the_reloaded_class(surface):
    old_class = type(surface)
    resp = surface._process_command({"type": "reload_remote_script", "params": {}})
    assert resp["status"] == "success", resp
    result = resp["result"]
    assert result["reloaded"][-1] == "(package)"
    assert "_clips" in result["reloaded"]
    assert result["changed"] is False  # nothing on disk changed in between
    assert type(surface) is not old_class
    assert type(surface) is remote.AbletonMCP
    # the rebuilt table answers through the new code
    resp = surface._process_command({"type": "get_capabilities", "params": {}})
    assert resp["result"]["source_hash"] == result["source_hash"]


# ── convert_audio_to_midi (Live.Conversions) ──────────────────────────────────


class _FakeConversions:
    """Stands in for Live.Conversions: adds a MIDI track after track 0 with
    the converted clip in its first slot (where Live puts them is unverified;
    the handler finds them instead of assuming)."""

    class AudioToMidiType:
        harmony_to_midi = 0
        melody_to_midi = 1
        drums_to_midi = 2

    def __init__(self, song, convertible=True, lag_ticks=0):
        self.song = song
        self.convertible = convertible
        self.calls = []
        self.lag_ticks = lag_ticks
        self.pending = None

    def is_convertible_to_midi(self, song, clip):
        assert song is self.song
        if clip.is_midi_clip:
            raise RuntimeError("is_convertible_to_midi called with a MIDI clip")
        return self.convertible

    def audio_to_midi_clip(self, song, clip, kind):
        self.calls.append((clip, kind))
        track = _Track("1-MIDI")
        track.arrangement_clips = []
        track.devices = [_Rack("Grand Piano")]
        slot = track.clip_slots[0]
        slot.create_clip(clip.length)
        slot.clip.name = clip.name
        slot.clip.extended_notes = [_MidiNote(1, 60, 0.0), _MidiNote(2, 62, 1.0)]
        self.pending = track
        if self.lag_ticks == 0:
            self.land()

    def land(self):
        # The tests convert clips on track 0.
        self.song.tracks.insert(1, self.pending)
        self.pending = None


def _audio_clip(name="Vox", length=8.0):
    clip = _Clip(name=name, length=length)
    clip.is_midi_clip = False
    clip.is_audio_clip = True
    return clip


@pytest.fixture
def conversions(surface, monkeypatch):
    import sys
    import types

    fake = _FakeConversions(surface._song)
    live = types.ModuleType("Live")
    live.Conversions = fake  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "Live", live)
    slot = surface._song.tracks[0].clip_slots[1]
    slot.clip = _audio_clip()
    slot.has_clip = True
    return fake


def test_convert_audio_to_midi_reports_the_new_track_and_its_notes(surface, conversions):
    resp = surface._process_command(
        {
            "type": "convert_audio_to_midi",
            "params": {"track_index": 0, "clip_index": 1, "conversion": "Melody"},
        }
    )

    assert resp["status"] == "success", resp
    result = resp["result"]
    assert conversions.calls[0][1] == _FakeConversions.AudioToMidiType.melody_to_midi
    assert result["conversion"] == "melody"
    assert result["track_index"] == 1
    assert result["track_name"] == "1-MIDI"
    assert result["clip"]["view"] == "session"
    assert result["clip"]["clip_index"] == 0
    assert result["notes_count"] == 2
    assert result["devices"][0]["name"] == "Grand Piano"
    assert result["source"] == {
        "track_index": 0,
        "clip_index": 1,
        "arrangement": False,
        "name": "Vox",
    }
    # Mutating: it runs inside the dispatcher's undo step.
    assert surface._song.undo_steps_open == surface._song.undo_steps_closed == 1


@pytest.mark.parametrize(("conversion", "live_type"), [("harmony", 0), ("melody", 1), ("drums", 2)])
def test_convert_audio_to_midi_maps_each_conversion(surface, conversions, conversion, live_type):
    surface._convert_audio_to_midi(0, 1, conversion)
    assert conversions.calls[0][1] == live_type


def test_convert_audio_to_midi_from_an_arrangement_clip(surface, conversions):
    clip = _audio_clip("Take 3")
    surface._song.tracks[0].arrangement_clips = [_audio_clip("Take 1"), clip]

    result = surface._convert_audio_to_midi(0, 1, "drums", arrangement=True)

    assert conversions.calls[0][0] is clip
    assert result["source"]["arrangement"] is True
    assert result["source"]["name"] == "Take 3"


def test_convert_audio_to_midi_waits_for_the_track_on_a_later_tick(surface, conversions):
    conversions.lag_ticks = 1

    deferred = surface._convert_audio_to_midi(0, 1, "harmony")

    assert isinstance(deferred, remote._Deferred)
    assert deferred.step() is remote._WAIT
    conversions.land()
    assert deferred.step()["track_index"] == 1


@pytest.mark.parametrize(
    ("params", "message"),
    [
        ({"conversion": "vocals"}, "conversion must be one of harmony, melody, drums"),
        ({"clip_index": 0}, "No clip in slot"),
        ({"clip_index": 9}, "Clip index out of range"),
        ({"arrangement": True, "clip_index": 0}, "Arrangement clip index 0 out of range"),
    ],
)
def test_convert_audio_to_midi_refuses_bad_input(surface, conversions, params, message):
    surface._song.tracks[0].arrangement_clips = []
    resp = surface._process_command(
        {
            "type": "convert_audio_to_midi",
            "params": {"track_index": 0, "clip_index": 1, "conversion": "melody", **params},
        }
    )
    assert resp["status"] == "error"
    assert message in resp["message"]
    assert conversions.calls == []


def test_convert_audio_to_midi_refuses_a_midi_clip(surface, conversions):
    surface._song.tracks[0].clip_slots[0].create_clip(4.0)
    with pytest.raises(ValueError, match="not an audio clip"):
        surface._convert_audio_to_midi(0, 0, "melody")
    assert conversions.calls == []


def test_convert_audio_to_midi_refuses_what_live_cannot_convert(surface, conversions):
    conversions.convertible = False
    with pytest.raises(ValueError, match="can't convert clip 'Vox' to MIDI"):
        surface._convert_audio_to_midi(0, 1, "melody")
    assert conversions.calls == []


def test_convert_audio_to_midi_is_refused_in_a_batch(surface, conversions):
    resp = surface._process_command(
        {
            "type": "batch",
            "params": {
                "ops": [
                    {
                        "type": "convert_audio_to_midi",
                        "params": {"track_index": 0, "clip_index": 1, "conversion": "melody"},
                    }
                ]
            },
        }
    )
    assert resp["status"] == "error"
    assert "cannot run inside a batch" in resp["message"]
    assert conversions.calls == []
