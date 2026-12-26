"""Arrangement edits and curved envelopes, against a small model of what Live
does: a clip placed over others cuts them, and a copied Session clip writes its
envelopes into the track's lanes."""

import sys
import types

import pytest

import AbletonMCP_Remote_Script as remote


class _Coefficients:
    def __init__(self, x1, y1, x2, y2):
        self.x1, self.y1, self.x2, self.y2 = x1, y1, x2, y2


class _Event:
    def __init__(self, time, value, control_coefficients):
        self.time, self.value, self.control_coefficients = time, value, control_coefficients


@pytest.fixture(autouse=True)
def live_envelope_module(monkeypatch):
    module = types.ModuleType("Live.Envelope")
    module.EnvelopeEvent = _Event
    module.EnvelopeEventControlCoefficients = _Coefficients
    monkeypatch.setitem(sys.modules, "Live", types.ModuleType("Live"))
    monkeypatch.setitem(sys.modules, "Live.Envelope", module)


class _Envelope:
    def __init__(self):
        self.created = []  # in the order Live was asked

    def create_event(self, event):
        self.created.append(event)

    @property
    def events(self):
        return sorted(self.created, key=lambda e: e.time)  # stable: as Live orders a jump


class _Param:
    def __init__(self, name="Track Volume"):
        self.name, self.min, self.max, self.value = name, 0.0, 1.0, 0.85
        self.is_enabled, self.automation_state, self.re_enabled = True, 0, 0

    def re_enable_automation(self):
        self.re_enabled += 1


class _Clip:
    is_midi_clip, is_audio_clip = True, False
    color = 0

    def __init__(self, name, start, end, offset=0.0, envelopes=None):
        self.name, self.start_time, self.end_time = name, start, end
        self.offset = offset  # content at the clip's start
        self.envelopes = envelopes if envelopes is not None else {}

    @property
    def length(self):
        return self.end_time - self.start_time

    def clear_envelope(self, param):
        self.envelopes.pop(param, None)

    def create_automation_envelope(self, param):
        return self.envelopes.setdefault(param, _Envelope())


class _Slot:
    def __init__(self):
        self.clip = None

    @property
    def has_clip(self):
        return self.clip is not None

    def create_clip(self, length):
        self.clip = _Clip("", 0.0, length)

    def delete_clip(self):
        self.clip = None


class _Track:
    name = "Bass"
    has_midi_input = has_audio_output = True
    is_foldable = is_frozen = back_to_arranger = False
    take_lanes = ()
    devices = ()

    def __init__(self, *clips):
        self.arrangement_clips = list(clips)
        self.clip_slots = [_Slot()]
        self.volume = _Param()
        self.mixer_device = types.SimpleNamespace(
            volume=self.volume, panning=_Param("Track Panning"), sends=[]
        )
        self.lanes = {}
        self.locked = False

    def _place(self, new):
        kept = []
        for c in self.arrangement_clips:
            if c.end_time <= new.start_time or c.start_time >= new.end_time:
                kept.append(c)
                continue
            if c.start_time < new.start_time:
                kept.append(_Clip(c.name, c.start_time, new.start_time, c.offset))
            if c.end_time > new.end_time:
                shift = new.end_time - c.start_time
                kept.append(_Clip(c.name, new.end_time, c.end_time, c.offset + shift))
        self.arrangement_clips = sorted([*kept, new], key=lambda c: c.start_time)
        return new

    def create_midi_clip(self, start, length):
        return self._place(_Clip("", start, start + length))

    def duplicate_clip_to_arrangement(self, clip, time):
        session = any(s.clip is clip for s in self.clip_slots)
        if not session and clip not in self.arrangement_clips:
            raise RuntimeError("the clip is gone")  # cut or covered since
        if session and not self.locked:
            for param, envelope in clip.envelopes.items():
                param.automation_state = 1
                self.lanes[param.name] = [
                    (time + e.time, round(e.value, 4)) for e in envelope.events
                ]
        return self._place(_Clip(clip.name, time, time + clip.length, clip.offset))

    def delete_clip(self, clip):
        self.arrangement_clips.remove(clip)

    @property
    def layout(self):
        return [(c.name, c.start_time, c.end_time, c.offset) for c in self.arrangement_clips]


def _run(track, kind, **params):
    surface = remote.AbletonMCP.__new__(remote.AbletonMCP)
    surface._song = types.SimpleNamespace(
        tracks=[track],
        scenes=[],
        return_tracks=[],
        begin_undo_step=lambda: None,
        end_undo_step=lambda: None,
    )
    surface.log_message = lambda *a, **k: None
    surface.schedule_message = lambda _delay, task: task()
    surface.song = lambda: surface._song
    return surface._process_command({"type": kind, "params": {"track_index": 0, **params}})


def _ok(track, kind, **params):
    resp = _run(track, kind, **params)
    assert resp["status"] == "success", resp
    return resp["result"]


def _refused(track, kind, **params):
    before = track.layout
    resp = _run(track, kind, **params)
    assert resp["status"] == "error", resp
    assert track.layout == before
    return resp["message"]


def test_clearing_a_range_cuts_the_clips_across_its_edges():
    track = _Track(_Clip("A", 0.0, 8.0), _Clip("B", 8.0, 12.0), _Clip("C", 12.0, 20.0))
    _ok(track, "clear_arrangement_range", start_time=6.0, end_time=14.0)
    assert track.layout == [("A", 0.0, 6.0, 0.0), ("C", 14.0, 20.0, 2.0)]


def test_a_split_keeps_every_piece_playing_what_it_did():
    track = _Track(_Clip("A", 4.0, 20.0, 1.0), _Clip("B", 20.0, 24.0))
    result = _ok(track, "split_arrangement_clip", clip_start=4.0, at=[12.0, 8.5])
    assert [c["start_time"] for c in result["clips"]] == [4.0, 8.5, 12.0]
    assert track.layout == [
        ("A", 4.0, 8.5, 1.0),
        ("A", 8.5, 12.0, 5.5),
        ("A", 12.0, 20.0, 9.0),
        ("B", 20.0, 24.0, 0.0),
    ]


def test_a_split_outside_the_clip_is_refused():
    track = _Track(_Clip("A", 4.0, 8.0))
    assert "spans beats 4 to 8" in _refused(track, "split_arrangement_clip", clip_start=4.0, at=[8])
    assert "clips start at: 4" in _refused(track, "split_arrangement_clip", clip_start=5.0, at=[6])


def test_a_trim_shortens_and_never_extends():
    track = _Track(_Clip("A", 0.0, 8.0))
    _ok(track, "trim_arrangement_clip", clip_start=0.0, start_time=2.0, end_time=6.0)
    assert track.layout == [("A", 2.0, 6.0, 2.0)]
    assert "only shorten" in _refused(track, "trim_arrangement_clip", clip_start=2.0, end_time=9.0)


def test_a_move_over_its_own_place_keeps_the_whole_clip():
    track = _Track(_Clip("A", 4.0, 12.0))
    _ok(track, "move_arrangement_clip", clip_start=4.0, to=2.0)
    assert track.layout == [("A", 2.0, 10.0, 0.0)]


def test_a_move_onto_other_clips_needs_overwrite():
    track = _Track(_Clip("A", 0.0, 4.0), _Clip("B", 8.0, 16.0))
    assert "'B' at 8" in _refused(track, "move_arrangement_clip", clip_start=0.0, to=10.0)
    _ok(track, "move_arrangement_clip", clip_start=0.0, to=10.0, overwrite=True)
    assert track.layout == [
        ("B", 8.0, 10.0, 0.0),
        ("A", 10.0, 14.0, 0.0),
        ("B", 14.0, 16.0, 6.0),
    ]


def test_a_frozen_track_is_refused():
    track = _Track(_Clip("A", 0.0, 4.0))
    track.is_frozen = True
    assert "frozen" in _refused(track, "trim_arrangement_clip", clip_start=0.0, end_time=2.0)


LANE = {"mixer": "volume", "points": [{"time": 4, "value": 0.2}, {"time": 12, "value": 0.8}]}


def test_a_lane_is_written_and_the_clips_come_back():
    track = _Track(_Clip("A", 0.0, 8.0, 3.0), _Clip("B", 8.0, 16.0))
    before = track.layout
    result = _ok(
        track, "write_arrangement_automation", start_time=4.0, end_time=12.0, lanes=[dict(LANE)]
    )
    assert result["lanes"] == [{"parameter": "Track Volume", "point_count": 2, "written": True}]
    assert track.lanes == {"Track Volume": [(4.0, 0.2), (12.0, 0.8)]}
    assert track.layout == before
    assert not track.clip_slots[0].has_clip


def test_a_span_past_the_last_clip_spares_the_clips_set_aside():
    track = _Track(_Clip("A", 0.0, 8.0), _Clip("B", 8.0, 16.0))
    before = track.layout
    lane = {"mixer": "volume", "points": [{"time": 0, "value": 0.2}]}
    _ok(track, "write_arrangement_automation", start_time=0.0, end_time=100.0, lanes=[lane])
    assert track.layout == before


def test_a_move_to_just_past_the_last_clip_keeps_the_whole_clip():
    track = _Track(_Clip("A", 0.0, 16.0), _Clip("B", 16.0, 20.0))
    _ok(track, "move_arrangement_clip", clip_start=0.0, to=30.0)
    assert track.layout == [("B", 16.0, 20.0, 0.0), ("A", 30.0, 46.0, 0.0)]


def test_locked_envelopes_are_reported_with_the_clips_back():
    track = _Track(_Clip("A", 0.0, 16.0))
    track.locked = True
    message = _refused(
        track, "write_arrangement_automation", start_time=4.0, end_time=12.0, lanes=[dict(LANE)]
    )
    assert "Lock Envelopes" in message


def test_a_lane_that_was_there_cannot_be_checked():
    track = _Track()
    track.volume.automation_state = 1
    result = _ok(
        track, "write_arrangement_automation", start_time=4.0, end_time=12.0, lanes=[dict(LANE)]
    )
    assert result["lanes"][0]["written"] is None


def test_a_track_without_an_instrument_keeps_no_mixer_lane():
    track = _Track(_Clip("A", 0.0, 16.0))
    track.has_audio_output = False
    message = _refused(
        track, "write_arrangement_automation", start_time=4.0, end_time=12.0, lanes=[dict(LANE)]
    )
    assert "instrument" in message


def test_bad_lanes_are_refused_before_anything_moves():
    track = _Track(_Clip("A", 0.0, 16.0))
    span = {"start_time": 4.0, "end_time": 12.0}
    kind = "write_arrangement_automation"
    late = {"mixer": "volume", "points": [{"time": 13, "value": 0.2}]}
    _refused(track, kind, **span, lanes=[late])
    assert "twice" in _refused(track, kind, **span, lanes=[LANE, LANE])
    assert "no points" in _refused(track, kind, **span, lanes=[{"mixer": "volume"}])
    track.volume.is_enabled = False
    assert "macro" in _refused(track, kind, **span, lanes=[LANE])


def _envelope(points, **params):
    track = _Track()
    track.clip_slots[0].create_clip(8.0)
    resp = _run(track, "set_clip_envelope", clip_index=0, mixer="volume", points=points, **params)
    return track, resp


def test_curves_are_written_latest_first_with_jumps_in_order():
    track, resp = _envelope(
        [
            {"time": 0, "value": 0.1, "curve": [0.4, 0, 0.6, 1]},
            {"time": 4, "value": 0.9},
            {"time": 4, "value": 0.3},
            {"time": 8, "value": 0.5},
        ],
        shape="ramp",
    )
    assert resp["status"] == "success", resp
    created = track.clip_slots[0].clip.envelopes[track.volume].created
    assert [(e.time, e.value) for e in created] == [(8, 0.5), (4, 0.9), (4, 0.3), (0, 0.1)]
    first, last = created[-1].control_coefficients, created[0].control_coefficients
    assert (first.x1, first.y1, first.x2, first.y2) == (0.4, 0, 0.6, 1)
    assert (last.x1, last.y1, last.x2, last.y2) == (0.5, 0.5, 0.5, 0.5)
    assert track.volume.re_enabled == 1


def test_steps_are_held_with_events():
    track, resp = _envelope([{"time": 0, "value": 0.2}, {"time": 2, "value": 0.9}])
    assert resp["status"] == "success", resp
    events = track.clip_slots[0].clip.envelopes[track.volume].events
    assert [(e.time, e.value) for e in events] == [(0, 0.2), (2, 0.2), (2, 0.9)]


@pytest.mark.parametrize(
    ("curve", "shape", "message"),
    [
        ([0.1, 0.2], "ramp", "curve must be"),
        ([0, 0, 1, 2], "ramp", "curve"),
        ([0.4, 0, 0.6, 1], "step", "needs shape"),
    ],
)
def test_bad_curves_leave_the_old_envelope(curve, shape, message):
    track, resp = _envelope(
        [{"time": 0, "value": 0.1, "curve": curve}, {"time": 1, "value": 1}], shape=shape
    )
    assert resp["status"] == "error"
    assert message in resp["message"]
    assert not track.clip_slots[0].clip.envelopes
