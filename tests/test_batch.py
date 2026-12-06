"""The batch command: one pass, one undo step, all-or-nothing.

The fake song models Live's undo the way the rollback must survive it: a
step is a snapshot taken at begin_undo_step, and a step in which nothing
changed is not recorded, so a careless ``undo`` would revert the user's own
previous edit. The batch's marker scene is what makes that case safe.
"""

import copy

import pytest

import AbletonMCP_Remote_Script as remote
from AbletonMCP_Remote_Script._batch import NOT_UNDOABLE, ROLLBACK_MARK
from AbletonMCP_Remote_Script._support import Command, Deferred
from tests.test_remote_dispatch import FakeSong, _App


class UndoSong(FakeSong):
    """FakeSong with a snapshot undo history over tempo and names."""

    def __init__(self, scene_count=2):
        super().__init__(scene_count=scene_count)
        self.history = []
        self._open = None

    def _state(self):
        return {
            "tempo": self.tempo,
            "scenes": [(s, s.name) for s in self.scenes],
            "tracks": [(t, t.name) for t in self.tracks],
        }

    @staticmethod
    def _key(state):
        return (
            state["tempo"],
            [n for _, n in state["scenes"]],
            [n for _, n in state["tracks"]],
        )

    def begin_undo_step(self):
        self._open = copy.copy(self._state())

    def end_undo_step(self):
        before, self._open = self._open, None
        if self._key(before) != self._key(self._state()):
            self.history.append(before)  # an empty step is not recorded

    def user_edit(self, **changes):
        self.begin_undo_step()
        for name, value in changes.items():
            setattr(self, name, value)
        self.end_undo_step()

    def undo(self):
        state = self.history.pop()
        self.tempo = state["tempo"]
        for scene, name in state["scenes"]:
            scene.name = name
        for track, name in state["tracks"]:
            track.name = name
        return ""


@pytest.fixture
def surface():
    inst = remote.AbletonMCP.__new__(remote.AbletonMCP)
    inst.log_message = lambda *a, **k: None
    inst._song = UndoSong()
    inst._app = _App()
    inst.application = lambda: inst._app
    inst.schedule_message = lambda _delay, task: task()
    inst._lom_vars = {}
    return inst


class LiveTempoSong(UndoSong):
    """Tempo the way Live 12.4.16 records it (measured): every change is its
    own undo entry, merged with an adjacent tempo entry, outside whatever
    step is open."""

    def __init__(self, scene_count=2):
        self._tempo = 120.0
        super().__init__(scene_count=scene_count)

    @property
    def tempo(self):
        return self._tempo

    @tempo.setter
    def tempo(self, value):
        history = getattr(self, "history", None)
        merges = bool(history) and history[-1].get("tempo_only")
        if history is not None and value != self._tempo and not merges:
            history.append({"tempo_only": True, "tempo": self._tempo})
        self._tempo = value

    def _key(self, state):
        return ([n for _, n in state["scenes"]], [n for _, n in state["tracks"]])

    def undo(self):
        state = self.history.pop()
        if state.get("tempo_only"):
            self._tempo = state["tempo"]
            return ""
        for scene, name in state["scenes"]:
            scene.name = name
        for track, name in state["tracks"]:
            track.name = name
        return ""


def run(surface, ops, **extra):
    params = {"ops": ops, **extra}
    return surface._process_command({"type": "batch", "params": params})


def test_success_runs_every_op_as_one_undo_step(surface):
    song = surface._song
    resp = run(
        surface,
        [
            {"type": "set_tempo", "params": {"tempo": 90.0}},
            {"type": "set_track_name", "params": {"track_index": 1, "name": "Bass"}},
            {"type": "get_session_info", "params": {}},
        ],
    )
    assert resp["status"] == "success", resp
    result = resp["result"]
    assert result["ok"] is True and result["count"] == 3
    assert len(result["results"]) == 3
    assert result["results"][2]["tempo"] == 90.0  # a read sees the earlier writes
    assert song.tempo == 90.0 and song.tracks[1].name == "Bass"
    assert song.scenes[0].name == "Scene 0"  # the marker is gone
    assert len(song.history) == 1  # one undo step for the whole batch
    song.undo()
    assert song.tempo == 120.0 and song.tracks[1].name == "Track 1"


def test_failure_rolls_back_the_applied_ops(surface):
    song = surface._song
    song.user_edit(tempo=100.0)  # the user's own last edit
    resp = run(
        surface,
        [
            {"type": "set_tempo", "params": {"tempo": 90.0}},
            {"type": "set_track_name", "params": {"track_index": 0, "name": "Kick"}},
            {"type": "set_tempo", "params": {"tempo": 5000.0}},  # out of range
            {"type": "set_track_name", "params": {"track_index": 1, "name": "never"}},
        ],
    )
    assert resp["status"] == "error"
    detail = resp["detail"]
    assert detail["failed"]["index"] == 2
    assert detail["failed"]["type"] == "set_tempo"
    assert "between" in detail["failed"]["error"]
    assert detail["applied"] == 2 and detail["rolled_back"] is True
    assert len(detail["results"]) == 2
    assert "op 2 (set_tempo) failed" in resp["message"]
    # The batch is gone, the user's edit is not.
    assert song.tempo == 100.0
    assert song.tracks[0].name == "Track 0" and song.tracks[1].name == "Track 1"
    assert song.scenes[0].name == "Scene 0"
    assert len(song.history) == 1


def test_failure_after_only_reads_leaves_the_users_edit(surface):
    """Nothing undoable applied: without the marker the step would be empty
    and undo would revert the user's edit instead."""
    song = surface._song
    song.user_edit(tempo=100.0)
    resp = run(
        surface,
        [
            {"type": "get_session_info", "params": {}},
            {"type": "get_track_info", "params": {"track_index": 99}},
        ],
    )
    assert resp["status"] == "error"
    assert resp["detail"]["rolled_back"] is True
    assert song.tempo == 100.0
    assert len(song.history) == 1


def test_unknown_or_unbatchable_ops_apply_nothing(surface):
    song = surface._song
    for bad in ({"type": "no_such_command"}, {"type": "undo"}, {"type": "batch"}):
        resp = run(surface, [{"type": "set_tempo", "params": {"tempo": 90.0}}, bad])
        assert resp["status"] == "error", bad
        assert "op 1" in resp["message"]
    assert song.tempo == 120.0 and song.history == []


@pytest.mark.parametrize(
    "ops", [None, [], "x", [1], [{"type": "set_tempo", "params": [1]}]], ids=repr
)
def test_malformed_ops_are_refused(surface, ops):
    resp = run(surface, ops)
    assert resp["status"] == "error"
    assert surface._song.history == []


def test_not_atomic_runs_everything_and_lists_errors(surface):
    song = surface._song
    resp = run(
        surface,
        [
            {"type": "set_tempo", "params": {"tempo": 5000.0}},
            {"type": "set_track_name", "params": {"track_index": 0, "name": "Kick"}},
        ],
        atomic=False,
    )
    assert resp["status"] == "success"
    result = resp["result"]
    assert result["ok"] is False
    assert result["results"][0] is None
    assert result["errors"] == [
        {"index": 0, "type": "set_tempo", "error": result["errors"][0]["error"]}
    ]
    assert song.tracks[0].name == "Kick"


def test_an_op_that_needs_more_ticks_fails_the_batch(surface):
    cleaned = []
    handlers = surface._get_command_handlers()
    handlers["slow"] = Command(
        lambda p: Deferred(lambda: 1, cleanup=cleaned.append), True, 10.0, True
    )
    resp = run(
        surface,
        [{"type": "set_tempo", "params": {"tempo": 90.0}}, {"type": "slow", "params": {}}],
    )
    assert resp["status"] == "error"
    assert "more than one Live tick" in resp["detail"]["failed"]["error"]
    assert cleaned == [True]
    assert surface._song.tempo == 120.0


def test_irreversible_ops_are_reported(surface):
    surface._song.view.selected_track = None
    resp = run(
        surface,
        [
            {"type": "select_track", "params": {"track_index": 0}},
            {"type": "set_tempo", "params": {"tempo": 5000.0}},
        ],
    )
    assert resp["detail"]["irreversible"] == [0]
    assert "select_track" in NOT_UNDOABLE


def test_without_a_scene_nothing_is_undone(surface):
    song = UndoSong(scene_count=0)
    surface._song = song
    song.user_edit(tempo=100.0)
    resp = run(
        surface,
        [
            {"type": "set_tempo", "params": {"tempo": 90.0}},
            {"type": "set_tempo", "params": {"tempo": 5000.0}},
        ],
    )
    assert resp["detail"]["rolled_back"] is False
    assert "no scene" in resp["detail"]["rollback"]
    assert song.tempo == 90.0  # applied, and reported as not rolled back


def test_an_op_renaming_the_marker_scene_is_not_rolled_back_blindly(surface):
    song = surface._song
    resp = run(
        surface,
        [
            {"type": "set_scene_name", "params": {"scene_index": 0, "name": "Intro"}},
            {"type": "set_tempo", "params": {"tempo": 5000.0}},
        ],
    )
    assert resp["detail"]["rolled_back"] is False
    assert song.scenes[0].name == "Intro"
    assert ROLLBACK_MARK not in song.scenes[0].name


def test_a_read_only_batch_opens_no_undo_step_and_renames_nothing(surface):
    song = surface._song
    renames = []
    scene = song.scenes[0]
    original_setattr = type(scene).__setattr__

    class Watched(type(scene)):
        def __setattr__(self, name, value):
            if name == "name":
                renames.append(value)
            original_setattr(self, name, value)

    scene.__class__ = Watched
    song.begin_undo_step = lambda: renames.append("begin_undo_step")
    surface._lom_vars = {}
    resp = run(
        surface,
        [
            {"type": "get_session_info", "params": {}},
            {"type": "lom_get", "params": {"path": "song.tempo"}},
        ],
    )
    assert resp["status"] == "success"
    assert resp["result"]["results"][1]["value"] == 120.0
    failed = run(surface, [{"type": "get_track_info", "params": {"track_index": 99}}])
    assert failed["detail"]["rollback"] == "none needed: read-only batch"
    assert renames == []


def test_a_property_live_keeps_out_of_the_step_is_set_back(surface):
    """Live records a tempo change as its own undo entry, so undoing the
    batch's step leaves it. The rollback reads it back and sets it back."""
    song = LiveTempoSong()
    surface._song = song
    song.begin_undo_step()
    song.tracks[1].name = "PRIOR"  # the user's own last edit
    song.end_undo_step()
    resp = run(
        surface,
        [
            {"type": "set_track_name", "params": {"track_index": 0, "name": "Kick"}},
            {"type": "lom_invoke", "params": {"path": "song.tempo", "value": 77.0}},
            {"type": "set_track_name", "params": {"track_index": 99, "name": "never"}},
        ],
    )
    assert resp["status"] == "error"
    detail = resp["detail"]
    assert detail["rolled_back"] is True, detail["rollback"]
    assert "song.tempo" in detail["rollback"]
    assert song.tempo == 120.0
    assert song.tracks[0].name == "Track 0"
    assert song.tracks[1].name == "PRIOR"
    assert song.scenes[0].name == "Scene 0"


def test_a_property_that_cannot_be_set_back_is_reported(surface, monkeypatch):
    song = LiveTempoSong()
    surface._song = song
    original = LiveTempoSong.tempo.fset

    def stuck(self, value):
        if value == 120.0 and self._tempo == 77.0:
            return  # Live refuses to set it back
        original(self, value)

    monkeypatch.setattr(LiveTempoSong, "tempo", LiveTempoSong.tempo.setter(stuck))
    resp = run(
        surface,
        [
            {"type": "lom_invoke", "params": {"path": "song.tempo", "value": 77.0}},
            {"type": "set_track_name", "params": {"track_index": 99, "name": "never"}},
        ],
    )
    assert resp["status"] == "error"
    assert resp["detail"]["rolled_back"] is False
    assert "song.tempo" in resp["detail"]["rollback"]


def test_properties_of_objects_the_undo_removed_are_skipped(surface):
    """A batch that made an object and set its properties: the undo removes
    the object, and Live raises on any access to it. That is a complete
    rollback, not a failed one."""
    song = LiveTempoSong()
    surface._song = song
    made = song.tracks[1]

    class Gone:
        def __getattr__(self, name):
            raise RuntimeError("Python argument types in None.None(Track)")

        def __setattr__(self, name, value):
            raise RuntimeError("Python argument types in None.None(Track)")

    real_undo = song.undo

    def undo():
        result = real_undo()
        made.__class__ = type("DeadTrack", (Gone, type(made)), {})
        return result

    song.undo = undo
    resp = run(
        surface,
        [
            {"type": "lom_invoke", "params": {"path": "song.tracks[1].name", "value": "New"}},
            {"type": "lom_invoke", "params": {"path": "song.tempo", "value": 77.0}},
            {"type": "set_track_name", "params": {"track_index": 99, "name": "never"}},
        ],
    )
    assert resp["status"] == "error"
    assert resp["detail"]["rolled_back"] is True, resp["detail"]["rollback"]
    assert song.tempo == 120.0


def test_ops_that_split_the_undo_step_are_all_undone(surface, monkeypatch):
    """Loading from Live's browser closes the open undo step and records
    the load as its own entry (measured on 12.4.16: one undo reverted only
    the last load). The rollback undoes until the marker is gone, and no
    further: the user's own edit survives."""
    song = surface._song
    song.user_edit(tempo=100.0)
    run_op = surface._run_op

    def splitting(kind, params):
        if kind == "set_track_name":  # stands in for load_browser_item
            song.end_undo_step()  # closes the batch's step
            song.begin_undo_step()  # the load's own entry
            result = run_op(kind, params)
            song.end_undo_step()
            song.begin_undo_step()  # later ops land in a new entry
            return result
        return run_op(kind, params)

    monkeypatch.setattr(surface, "_run_op", splitting)
    resp = run(
        surface,
        [
            {"type": "set_track_name", "params": {"track_index": 0, "name": "Phantom"}},
            {"type": "set_track_name", "params": {"track_index": 1, "name": "Odd Look"}},
            {"type": "set_tempo", "params": {"tempo": 5000.0}},  # out of range
        ],
    )
    assert resp["status"] == "error", resp
    detail = resp.get("detail")
    assert detail, resp
    assert detail["rolled_back"] is True, detail
    assert "undos" in detail["rollback"]
    assert song.tracks[0].name == "Track 0" and song.tracks[1].name == "Track 1"
    assert song.scenes[0].name == "Scene 0"
    assert song.tempo == 100.0
    assert len(song.history) == 1


def test_a_value_is_not_assigned_over_a_method(surface):
    """``lom_invoke`` with ``value`` on a method used to shadow it and report
    success (str_for_value = [0.5]); it must refuse."""
    surface._song = LiveTempoSong()
    resp = run(
        surface,
        [{"type": "lom_invoke", "params": {"path": "song.begin_undo_step", "value": [0.5]}}],
    )
    assert resp["status"] == "error"
    assert "is a method" in resp["message"]
