"""The fidelity matrix's value model and verdicts (scripts/fidelity_matrix.py)."""

import random

from scripts.fidelity_matrix import Row, Trial, classify, propose, same, summarize


def values(cls, prop, current, info=None, trials=20):
    return propose(cls, prop, current, info or {}, random.Random(1), trials)


def test_booleans_flip_and_names_are_fresh():
    assert set(values("Track", "mute", False)) == {True}
    names = values("Track", "name", "Bass")
    assert all(n.startswith("fz-") for n in names) and len(set(names)) > 1


def test_device_parameter_values_stay_in_range_and_on_steps():
    cont = values("DeviceParameter", "value", 0.5, {"min": -1.0, "max": 1.0})
    assert all(-1.0 <= v <= 1.0 for v in cont)
    steps = values("DeviceParameter", "value", 0.0, {"min": 0.0, "max": 3.0, "is_quantized": True})
    assert all(v in (0.0, 1.0, 2.0, 3.0) for v in steps)


def test_enums_draw_from_their_choices_and_avoid_the_current_value():
    got = values("Clip", "launch_mode", 0)
    assert set(got) <= {1, 2, 3}


def test_known_ranges_and_unknown_objects():
    assert all(60.0 <= v <= 200.0 for v in values("Song", "tempo", 120.0))
    assert values("Track", "output_routing_type", {"type": "RoutingType"}) == []


def test_reproducible_with_a_seed():
    a = propose("Song", "tempo", 120.0, {}, random.Random(7), 5)
    b = propose("Song", "tempo", 120.0, {}, random.Random(7), 5)
    assert a == b


def test_classify():
    assert classify(0.5, 0.5) == "exact"
    assert classify(0.5, 0.5 + 1e-9) == "close"
    assert classify(2.0, 1.0, {"min": 0.0, "max": 1.0}) == "clamped"
    assert classify(0.4, 0.0) == "quantized"
    assert classify(0.4, 0.37) == "differs"
    assert classify("a", "b") == "differs"
    assert classify(True, True) == "exact"
    assert same(True, True) and not same(True, False)


def test_summarize_reports_the_worst_outcome_and_undo():
    row = Row("Song", "tempo", "song", True, 120.0, settable=True)
    row.trials = [
        Trial(
            100.0,
            True,
            reply_value=100.0,
            readback=100.0,
            readback_later=100.0,
            outcome="exact",
            undo="yes",
        ),
        Trial(
            90.0,
            True,
            reply_value=90.0,
            readback=90.0,
            readback_later=91.0,
            outcome="differs",
            undo="yes",
        ),
    ]
    summarize(row)
    assert row.writable == "yes"
    assert row.roundtrip == "differs"
    assert row.settles_later is True
    assert row.undoable == "yes"


def test_summarize_refused_and_mixed_undo():
    row = Row("Clip", "gain", "x", True, 0.5, settable=True)
    row.trials = [Trial(0.1, False, error="no")]
    summarize(row)
    assert (row.writable, row.roundtrip) == ("no", "refused")
    row.trials = [
        Trial(1, True, outcome="exact", undo="yes"),
        Trial(2, True, outcome="exact", undo="no"),
    ]
    summarize(row)
    assert row.undoable == "unclear"
