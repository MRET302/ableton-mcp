"""The ``introspect_api`` walker and the audit script, without Live.

The walker runs inside Live against Boost.Python classes; a fake ``Live``
module with the same shapes (properties with and without setters, methods,
nested ``View`` classes, int-based enums carrying ``names``, module
functions) pins down what a snapshot records.
"""

import pathlib
import types

import pytest

import AbletonMCP_Remote_Script as remote
from scripts import live_api_audit as audit


class _Quantization(int):
    pass


_Quantization.names = {"q_bar": _Quantization(4), "q_beat": _Quantization(7)}


class _Song:
    """The Live Song.

    C++ signature :
        void* __init__(Song)

    """

    class View:
        @property
        def selected_track(self):
            """The selected track."""
            return None

    @property
    def tempo(self):
        """Current tempo."""
        return 120.0

    @tempo.setter
    def tempo(self, value):
        pass

    @property
    def is_playing(self):
        return False

    def add_tempo_listener(self, fn):
        pass

    def start_playing(self):
        """start_playing( (Song)arg1) -> None :
        Start playing.

        C++ signature :
            void start_playing(TPyHandle<ASong>)
        """


def _fake_live():
    live = types.ModuleType("Live")
    song_module = types.ModuleType("Live.Song")
    _Song.__name__ = "Song"
    song_module.Song = _Song
    song_module.Quantization = _Quantization
    live.Song = song_module
    app_module = types.ModuleType("Live.Application")
    app_module.get_application = lambda: None
    live.Application = app_module
    return live


def test_walker_records_classes_members_enums_and_functions():
    dump = remote._introspect_live_api(_fake_live())
    classes = dump["classes"]

    song = classes["Song"]["members"]
    assert song["tempo"] == {
        "kind": "property",
        "own": True,
        "settable": True,
        "doc": "Current tempo.",
    }
    assert song["is_playing"]["settable"] is False
    assert song["start_playing"]["kind"] == "method"
    assert "C++ signature" not in song["start_playing"]["doc"]
    assert "Start playing." in song["start_playing"]["doc"]
    assert "add_tempo_listener" in song
    assert classes["Song.View"]["members"]["selected_track"]["kind"] == "property"
    assert classes["Song.Quantization"]["enum"] == {"q_bar": 4, "q_beat": 7}
    assert "Application.get_application" in dump["functions"]


def test_cpp_signature_blocks_are_dropped_from_docs():
    assert remote._clean_doc(_Song) == "The Live Song."


def _snapshot(members, version="12.0.0"):
    return {"live_version": version, "classes": {"Song": {"members": members}}}


def test_audit_marks_referenced_observable_and_bundled_members():
    snap = _snapshot(
        {
            "tempo": {"kind": "property", "settable": True},
            "add_tempo_listener": {"kind": "method"},
            "back_to_arranger": {"kind": "property", "settable": True},
        }
    )
    bundled = {"packages": ["Push2"], "usage": {"back_to_arranger": ["Push2"]}}

    result = audit.build_audit(snap, {"tempo"}, bundled)
    by_name = {m.name: m for m in result.members}

    assert set(by_name) == {"tempo", "back_to_arranger"}  # listener plumbing folded in
    assert by_name["tempo"].referenced and by_name["tempo"].observable
    assert not by_name["back_to_arranger"].referenced
    assert by_name["back_to_arranger"].bundled == 1


def test_diff_reports_added_removed_and_setter_changes():
    old = _snapshot({"a": {"kind": "property", "settable": False}, "gone": {"kind": "method"}})
    new = _snapshot(
        {"a": {"kind": "property", "settable": True}, "fresh": {"kind": "method"}}, "12.1.0"
    )

    lines = audit.diff_snapshots(old, new)

    assert "- `Song.fresh` added (method)" in lines
    assert "- `Song.gone` **removed**" in lines
    assert "- `Song.a` settable: False -> True" in lines


def test_reference_comparison_matches_nested_names_by_tail():
    snap = {
        "classes": {
            "Sample": {"members": {"file_path": {}, "warp_mode": {}}},
        }
    }
    ref = {
        "classes": {
            "SimplerDevice.Sample": {
                "properties": [{"name": "file_path"}],
                "functions": [{"name": "ghost"}],
            }
        }
    }

    missing, extra = audit.compare_reference(snap, ref)

    assert missing == ["`Sample.ghost`"]
    assert extra == ["`Sample.warp_mode`"]


def test_our_remote_script_names_include_string_reached_members():
    names = audit.referenced_names(pathlib.Path(remote.__file__).parent)

    assert "is_foldable" in names  # reached through getattr(..., "is_foldable")
    assert "tempo" in names


# ── lom_get / lom_invoke path resolution ────────────────────────────────────


class _Obj:
    def __init__(self, **kw):
        self.__dict__.update(kw)


def _roots():
    track = _Obj(name="Bass", canonical_parent=None)
    return {"song": _Obj(tracks=[_Obj(name="Drums"), track], tempo=120.0)}


def test_paths_follow_attributes_and_indexes():
    parent, name, value = remote._resolve_lom_path(_roots(), "song.tracks[-1].name")

    assert (name, value) == ("name", "Bass")
    assert parent.name == "Bass"


def test_a_stored_root_can_be_indexed():
    notes = [_Obj(pitch=34), _Obj(pitch=46)]
    roots = {**_roots(), "$n": notes}

    parent, name, value = remote._resolve_lom_path(roots, "$n[1].pitch")
    assert (name, value) == ("pitch", 46)
    assert parent is notes[1]
    assert remote._resolve_lom_path(roots, "$n[-1]")[2] is notes[1]


@pytest.mark.parametrize(
    "path",
    [
        "os.system",
        "$n[x].pitch",
        "song[0].tempo",
        "song.__class__",
        "song.tracks[0].__dict__",
        "song._private",
        "song.a b",
    ],
)
def test_paths_cannot_leave_the_live_object_model(path):
    with pytest.raises((ValueError, TypeError)):
        remote._resolve_lom_path({**_roots(), "$n": []}, path)


def test_values_render_live_objects_by_name_and_value_types_by_field():
    marker = _Obj(beat_time=1.0, sample_time=44100.0)
    track = _Obj(name="Bass", canonical_parent=None, devices=[1, 2])

    assert remote._lom_value(marker) == {"type": "_Obj", "beat_time": 1.0, "sample_time": 44100.0}
    assert remote._lom_value(track) == {"type": "_Obj", "name": "Bass"}
    assert remote._lom_value([[1, 2], 3]) == [{"type": "list", "length": 2}, 3]


def test_audit_plumbing_does_not_count_as_coverage(tmp_path):
    """Names only the walker and probe helpers use are not coverage."""
    source = tmp_path / "script.py"
    source.write_text(
        "class S:\n"
        "    def _introspect_api(self):\n"
        "        return Live.Application.get_application().get_major_version()\n"
        "    def _lom_get(self, obj):\n"
        "        return obj.canonical_parent\n"
        "    def _get_tempo(self):\n"
        "        return self._song.tempo\n"
    )
    names = audit.referenced_names(source)

    assert "tempo" in names
    assert "canonical_parent" not in names
    assert "get_major_version" not in names


def test_ignored_modules_stay_out_of_the_audit():
    snap = {
        "live_version": "12.0.0",
        "classes": {
            "Song": {"members": {"tempo": {"kind": "property"}}},
            "Licensing.StartupDialogServes as an entry point.": {
                "members": {"run_in_modal_loop": {"kind": "method"}}
            },
        },
    }

    result = audit.build_audit(snap, set(), None)

    assert [m.cls for m in result.members] == ["Song"]
