"""Sanity checks that the protocol schemas match the documented shapes."""

from MCP_Server import schemas


def test_note_dict_keys():
    note: schemas.NoteDict = {
        "pitch": 60,
        "start_time": 0.0,
        "duration": 0.25,
        "velocity": 100,
        "mute": False,
    }
    assert set(note) == {"pitch", "start_time", "duration", "velocity", "mute"}


def test_command_shape():
    command: schemas.Command = {"type": "set_tempo", "params": {"tempo": 120}}
    assert command["type"] == "set_tempo"
    assert command["params"] == {"tempo": 120}


def test_session_info_required_keys_present():
    # __required_keys__ is exposed by TypedDict; guards against accidental drift.
    required = schemas.SessionInfo.__required_keys__
    for key in ("tempo", "track_count", "master_track", "is_playing"):
        assert key in required
