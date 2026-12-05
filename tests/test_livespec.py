"""The declarative song spec: model invariants and plan diffs, without Live."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from MCP_Server.live_enums import WarpMode
from MCP_Server.livespec.model import (
    AudioClip,
    Beats,
    Device,
    Display,
    Envelope,
    Locator,
    MidiClip,
    Note,
    Placement,
    Point,
    Raw,
    Slot,
    Song,
    SpecError,
    Track,
)
from MCP_Server.livespec.plan import (
    AddLocator,
    CreateScenes,
    CreateTrack,
    DeleteClip,
    DeleteDevice,
    DeleteTrack,
    InsertDevice,
    Place,
    PutClip,
    SetMixer,
    SetParameter,
    SetTempo,
    Unplace,
    describe,
    fingerprint,
    placement_key,
    plan,
)
from MCP_Server.livespec.read import (
    LiveAudioClip,
    LiveDevice,
    LiveEnvelope,
    LiveMidiClip,
    LiveParam,
    LivePlacement,
    LiveSong,
    LiveTrack,
)

B = Beats
KICK = Note(pitch=36, start=B(0), duration=B(0.25))
GROOVE = MidiClip(name="groove", length=B(4), notes=(KICK,))
COMP = Device(name="Compressor", load="Compressor", params={"Threshold": Display("-20.0 dB")})


def param(name: str, value: float, display: str, lo: float = 0.0, hi: float = 1.0) -> LiveParam:
    return LiveParam(name=name, value=value, min=lo, max=hi, display=display)


LIVE_COMP = LiveDevice(
    name="Compressor",
    class_name="Compressor2",
    params={
        "Threshold": param("Threshold", 0.5, "-20.0 dB"),
        "Ratio": param("Ratio", 0.75, "4.00 : 1"),
    },
)


def live_track(name: str = "Drums", **kw: object) -> LiveTrack:
    base = LiveTrack(
        index=0,
        lane="track",
        name=name,
        kind="midi",
        volume=0.85,
        pan=0.0,
        mute=False,
        sends=(),
        devices=(LIVE_COMP,),
        slots={0: LiveMidiClip(name="groove", length=B(4), notes=(KICK,), envelopes=())},
        arrangement=(),
    )
    return replace(base, **kw)  # pyright: ignore[reportArgumentType]


def live_song(*tracks: LiveTrack, **kw: object) -> LiveSong:
    master = replace(live_track("Master"), lane="master", kind="", devices=(), slots={})
    base = LiveSong(
        tempo=124.0,
        signature=(4, 4),
        scenes=8,
        tracks=tracks,
        returns=(),
        master=master,
        locators=(),
    )
    return replace(base, **kw)  # pyright: ignore[reportArgumentType]


def spec_track(**kw: object) -> Track:
    base = Track(name="Drums", kind="midi", devices=(COMP,), slots=(Slot(index=0, clip=GROOVE),))
    return replace(base, **kw)  # pyright: ignore[reportArgumentType]


def song(*tracks: Track, **kw: object) -> Song:
    return Song(
        tempo=124.0, master=replace(Song(tempo=124).master, volume=0.85), tracks=tracks, **kw
    )  # pyright: ignore[reportArgumentType]


# ── Model invariants ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "build",
    [
        lambda: Note(pitch=128, start=B(0), duration=B(1)),
        lambda: Note(pitch=60, start=B(0), duration=B(0)),
        lambda: Note(pitch=60, start=B(0), duration=B(1), velocity=0),
        lambda: Display("  "),
        lambda: Envelope(device=0, parameter="X", points=(Point(B(2), 0), Point(B(1), 0))),
        lambda: AudioClip(name="a", file=Path("relative.wav")),
        lambda: AudioClip(
            name="a",
            file=Path("/a.wav"),
            warp=None,
            envelopes=(Envelope(device=0, parameter="X", points=(Point(B(0), 0),)),),
        ),
        lambda: spec_track(volume=1.5),
        lambda: spec_track(slots=(Slot(index=0, clip=GROOVE), Slot(index=0, clip=GROOVE))),
        lambda: spec_track(arrangement=(Placement(start=B(0), slot=3),)),
        lambda: spec_track(
            slots=(
                Slot(
                    index=0,
                    clip=replace(
                        GROOVE,
                        envelopes=(Envelope(device=4, parameter="X", points=(Point(B(0), 0),)),),
                    ),
                ),
            )
        ),
        lambda: spec_track(kind="audio"),
        lambda: song(spec_track(), spec_track()),
        lambda: song(spec_track(sends=(0.5,))),
        lambda: song(spec_track(slots=(Slot(index=16, clip=GROOVE),))),
        lambda: song(
            spec_track(arrangement=(Placement(start=B(0), slot=0), Placement(start=B(2), slot=0)))
        ),
    ],
    ids=[
        "pitch",
        "duration",
        "velocity",
        "empty display",
        "envelope order",
        "relative path",
        "envelopes on an unwarped clip",
        "volume",
        "duplicate slot",
        "empty slot placed",
        "envelope on a missing device",
        "MIDI clip on an audio track",
        "duplicate track",
        "send without a return",
        "17th scene on Intro",
        "overlapping placements",
    ],
)
def test_spec_rejects_what_live_cant_hold(build: object) -> None:
    assert callable(build)
    with pytest.raises(SpecError):
        build()


def test_a_placement_envelope_borrows_one_spare_slot() -> None:
    env = Envelope(device=0, parameter="Threshold", points=(Point(B(0), 0.5),))
    slots = tuple(Slot(index=i, clip=GROOVE) for i in range(16))
    song(spec_track(slots=slots))  # 16 slots fit
    with pytest.raises(SpecError, match="17 Session slots"):
        song(
            spec_track(slots=slots, arrangement=(Placement(start=B(0), slot=0, envelopes=(env,)),))
        )


def test_bars_count_from_one() -> None:
    assert Song(tempo=124).bar(1) == 0
    assert Song(tempo=124).bar(17) == 64
    assert Song(tempo=124, signature=(6, 8)).bar(2) == 3


# ── Plans ────────────────────────────────────────────────────────────────────


def test_a_matching_set_has_no_changes() -> None:
    result = plan(song(spec_track()), live_song(live_track()))
    assert result.empty, result.render()


def test_tempo_and_mixer_changes() -> None:
    result = plan(song(spec_track(volume=0.6)), live_song(live_track(), tempo=120.0))
    assert result.changes == (
        SetTempo(120.0, 124.0),
        SetMixer(result.changes[1].track, "volume", 0.85, 0.6),  # pyright: ignore[reportAttributeAccessIssue]
    )


def test_parameters_compare_by_display_or_raw() -> None:
    comp = replace(COMP, params={"Threshold": Display("-20.0 dB"), "Ratio": Raw(0.8)})
    result = plan(song(spec_track(devices=(comp,))), live_song(live_track()))
    [change] = result.changes
    assert isinstance(change, SetParameter)
    assert (change.parameter, change.old, change.new) == ("Ratio", "4.00 : 1", Raw(0.8))


def test_a_misspelt_parameter_is_a_problem_with_suggestions() -> None:
    comp = replace(COMP, params={"Output Gain": Display("3.0 dB")})
    live = replace(LIVE_COMP, params={**LIVE_COMP.params, "Output": param("Output", 0, "0.0 dB")})
    result = plan(song(spec_track(devices=(comp,))), live_song(live_track(devices=(live,))))
    [problem] = result.problems
    assert "Output Gain" in problem.where
    assert "Output" in problem.message


def test_a_raw_value_out_of_range_is_a_problem() -> None:
    comp = replace(COMP, params={"Ratio": Raw(5.0)})
    result = plan(song(spec_track(devices=(comp,))), live_song(live_track()))
    assert result.changes == ()
    assert "outside 0..1" in result.problems[0].message


def test_the_chain_is_rebuilt_from_the_first_mismatch() -> None:
    sat = Device(name="Saturator", load="Saturator")
    live = live_track(devices=(LIVE_COMP, LIVE_COMP))
    result = plan(song(spec_track(devices=(COMP, sat))), live_song(live))
    assert [type(c) for c in result.changes] == [DeleteDevice, InsertDevice]
    assert result.changes[0].index == 1  # pyright: ignore[reportAttributeAccessIssue]


def test_changed_notes_replace_the_clip() -> None:
    clip = replace(GROOVE, notes=(KICK, replace(KICK, start=B(1))))
    result = plan(song(spec_track(slots=(Slot(index=0, clip=clip),))), live_song(live_track()))
    [change] = result.changes
    assert isinstance(change, PutClip)
    assert "notes differ" in change.reason


def test_float_noise_in_note_times_is_not_a_change() -> None:
    noisy = LiveMidiClip(
        name="groove", length=B(4), notes=(replace(KICK, start=B(1e-9)),), envelopes=()
    )
    result = plan(song(spec_track()), live_song(live_track(slots={0: noisy})))
    assert result.empty, result.render()


def test_extra_slots_on_a_managed_track_are_deleted() -> None:
    extra = LiveMidiClip(name="old", length=B(4), notes=(), envelopes=())
    live = live_track(slots={0: live_track().slots[0], 5: extra})
    [change] = plan(song(spec_track()), live_song(live)).changes
    assert change == DeleteClip(change.track, 5, "old")  # pyright: ignore[reportAttributeAccessIssue]


def test_unwarped_audio_with_a_different_file_is_replaced() -> None:
    clip = AudioClip(name="chops", file=Path("/new.wav"), warp=None)
    track = Track(name="Chops", kind="audio", slots=(Slot(index=0, clip=clip),))
    have = LiveAudioClip(
        name="chops", length=B(64), file=Path("/old.wav"), warp=WarpMode.BEATS, envelopes=()
    )
    live = live_track("Chops", kind="audio", devices=(), slots={0: have})
    [change] = plan(song(track), live_song(live)).changes
    assert isinstance(change, PutClip)
    assert change.reason == "file old.wav"


def test_envelopes_compare_at_the_spec_breakpoints() -> None:
    ramp = Envelope(
        device=0, parameter="Threshold", shape="ramp", points=(Point(B(0), 0.0), Point(B(1), 1.0))
    )
    clip = replace(GROOVE, envelopes=(ramp,))
    # Live hands a ramp back as the steps it was written as
    steps = tuple(Point(B(i / 4), i / 4) for i in range(5))
    have = replace(
        live_track().slots[0],
        envelopes=(LiveEnvelope(device=0, parameter="Threshold", points=steps),),
    )
    spec = song(spec_track(slots=(Slot(index=0, clip=clip),)))
    assert plan(spec, live_song(live_track(slots={0: have}))).empty
    off = replace(
        have, envelopes=(LiveEnvelope(device=0, parameter="Threshold", points=steps[:3]),)
    )
    [change] = plan(spec, live_song(live_track(slots={0: off}))).changes
    assert isinstance(change, PutClip)
    assert change.reason == "envelope Compressor / Threshold"


def test_placements_are_kept_only_with_a_matching_fingerprint() -> None:
    placement = Placement(start=B(16), slot=0)
    spec = song(spec_track(arrangement=(placement,)))
    there = LivePlacement(start=B(16), end=B(20), name="groove")
    recorded = {placement_key("Drums", 16): fingerprint(GROOVE, placement)}
    live = live_song(live_track(arrangement=(there,)), applied=recorded)
    assert plan(spec, live).empty

    # the same clip, placed by hand (nothing recorded): replaced, because
    # nothing says it carries the spec's envelopes
    changes = plan(spec, replace(live, applied={})).changes
    assert [type(c) for c in changes] == [Unplace, Place]


def test_unmanaged_tracks_are_left_alone_and_managed_ones_deleted() -> None:
    other = live_track("1-MIDI")
    gone = live_track("Old Chops")
    live = live_song(live_track(), other, gone, managed_tracks=frozenset({"Drums", "Old Chops"}))
    assert plan(song(spec_track()), live).changes == (
        DeleteTrack("Old Chops", "no longer in the spec"),
    )


def test_new_tracks_and_scenes() -> None:
    track = spec_track(name="Bass", slots=(Slot(index=9, clip=GROOVE),))
    changes = plan(song(spec_track(), track), live_song(live_track())).changes
    assert changes[0] == CreateScenes(2)
    assert isinstance(changes[1], CreateTrack)


def test_a_track_of_the_wrong_kind_is_recreated() -> None:
    changes = plan(song(spec_track()), live_song(live_track(kind="audio"))).changes
    assert [type(c) for c in changes] == [DeleteTrack, CreateTrack]


def test_locators() -> None:
    changes = plan(
        song(spec_track(), locators=(Locator(B(64), "Drop"),)), live_song(live_track())
    ).changes
    assert changes == (AddLocator(Locator(B(64), "Drop")),)


def test_every_change_renders() -> None:
    spec = song(
        spec_track(volume=0.5, arrangement=(Placement(start=B(0), slot=0),)),
        locators=(Locator(B(0), "Intro"),),
    )
    result = plan(spec, live_song(live_track(), tempo=100.0))
    text = result.render()
    assert "~ tempo 100 → 124" in text
    assert "+ Drums @ 0 'groove'" in text
    assert all(describe(c) for c in result.changes)
