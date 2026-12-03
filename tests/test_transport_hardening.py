"""Socket framing, main-thread dispatch, undo grouping and capture-setup safety.

These cover fixes ported after reviewing the upstream project (b13266a): the
Remote Script bound to every interface, decoded each recv() chunk on its own,
ran reads off Live's main thread, never grouped a command's edits into one undo
step, let a timed-out command run later anyway, and read ``track.arm`` on group
tracks (which raises in Live) during resample setup.
"""

import json
import sys
import types

import pytest

import AbletonMCP_Remote_Script as remote
from AbletonMCP_Remote_Script import _browser, _protocol, _server
from MCP_Server import provenance
from MCP_Server.commands import MODIFYING_COMMANDS, CommandName
from MCP_Server.connection import (
    DEFAULT_TIMEOUT,
    LONG_RUNNING_COMMAND_TIMEOUTS,
    MODIFYING_TIMEOUT,
    AbletonConnection,
    AbletonTransportError,
)
from tests.test_remote_dispatch import FakeSong, _App, _Track

# ── Remote Script: request framing ──────────────────────────────────────────


def test_remote_script_listens_on_loopback_by_default():
    # The module reads ABLETON_MCP_HOST at import; the test env doesn't set it.
    assert remote.HOST == "127.0.0.1"


def test_parse_request_waits_for_a_utf8_character_split_across_reads():
    raw = json.dumps({"type": "set_track_name", "params": {"name": "Café"}}, ensure_ascii=False)
    data = raw.encode("utf-8")
    cut = data.index("é".encode()) + 1  # inside the two-byte sequence

    assert remote._parse_request(data[:cut]) is None
    assert remote._parse_request(data)["params"]["name"] == "Café"


@pytest.mark.parametrize(
    "prefix",
    [b"", b"{", b'{"type": "get_session_info"', b'{"type": "get_ses', b'{"a": 1, '],
)
def test_parse_request_treats_prefixes_as_incomplete(prefix):
    assert remote._parse_request(prefix) is None


@pytest.mark.parametrize(
    "data",
    [b"not json at all", b'{"a": 1} {"b": 2}', b"\xff\xfe{}", b"[1, 2]"],
)
def test_parse_request_rejects_bytes_that_can_never_parse(data):
    with pytest.raises((ValueError, TypeError)):
        remote._parse_request(data)


def test_parse_request_rejects_oversized_requests(monkeypatch):
    # The limit is read where the parser is defined.
    monkeypatch.setattr(_protocol, "MAX_REQUEST_BYTES", 10)
    with pytest.raises(ValueError, match="exceeds"):
        remote._parse_request(b'{"type": "x", "params": {}}')


class _ClientSocket:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.sent = []
        self.closed = False

    def settimeout(self, _value):
        pass

    def recv(self, _size):
        return self._chunks.pop(0) if self._chunks else b""

    def sendall(self, data):
        self.sent.append(json.loads(data.decode("utf-8")))

    def close(self):
        self.closed = True


@pytest.fixture
def surface():
    inst = remote.AbletonMCP.__new__(remote.AbletonMCP)
    inst.log_message = lambda *a, **k: None
    inst._song = FakeSong()
    inst._app = _App()
    inst.application = lambda: inst._app
    inst.schedule_message = lambda _delay, task: task()
    inst.running = True
    return inst


def test_handle_client_reassembles_a_request_split_mid_character(surface):
    data = json.dumps(
        {"type": "set_track_name", "params": {"track_index": 0, "name": "Bajo ñ"}},
        ensure_ascii=False,
    ).encode("utf-8")
    cut = data.index("ñ".encode()) + 1
    client = _ClientSocket([data[:cut], data[cut:]])

    surface._handle_client(client)

    assert [r["status"] for r in client.sent] == ["success"]
    assert surface._song.tracks[0].name == "Bajo ñ"
    assert client.closed


def test_handle_client_reports_malformed_input_once_and_closes(surface):
    good = json.dumps({"type": "get_session_info", "params": {}}).encode()
    client = _ClientSocket([b"garbage!", good])

    surface._handle_client(client)

    assert len(client.sent) == 1
    assert client.sent[0]["status"] == "error"
    assert "Malformed" in client.sent[0]["message"]
    assert client.closed


# ── Remote Script: dispatch, undo steps, timeouts ───────────────────────────


def test_reads_also_run_on_the_main_thread(surface):
    scheduled = []

    def schedule(_delay, task):
        scheduled.append(task)
        task()

    surface.schedule_message = schedule
    resp = surface._process_command({"type": "get_session_info", "params": {}})

    assert resp["status"] == "success"
    assert len(scheduled) == 1


def test_mutating_command_gets_exactly_one_undo_step(surface):
    surface._process_command({"type": "set_tempo", "params": {"tempo": 99.0}})

    assert surface._song.undo_steps_open == 1
    assert surface._song.undo_steps_closed == 1


def test_read_and_undo_commands_get_no_undo_step(surface):
    surface._process_command({"type": "get_session_info", "params": {}})
    surface._process_command({"type": "undo", "params": {}})
    surface._process_command({"type": "redo", "params": {}})

    assert surface._song.undo_steps_open == 0


def test_undo_step_is_closed_when_the_command_fails(surface):
    resp = surface._process_command(
        {"type": "set_track_name", "params": {"track_index": 99, "name": "x"}}
    )

    assert resp["status"] == "error"
    assert surface._song.undo_steps_open == surface._song.undo_steps_closed == 1


def test_command_that_times_out_before_starting_is_cancelled(surface):
    pending = []
    surface.schedule_message = lambda _delay, task: pending.append(task)

    resp = surface._run_on_main_thread(lambda p: setattr(surface._song, "tempo", 77.0), {}, 0.01)

    assert resp["status"] == "error"
    assert "cancelled" in resp["message"]
    assert "safe to retry" in resp["message"]
    # Live gets round to the task later: it must not apply.
    pending[0]()
    assert surface._song.tempo == 120.0


def test_command_that_times_out_while_running_reports_unknown_outcome(surface):
    import threading

    started = threading.Event()
    release = threading.Event()

    def slow(_params):
        started.set()
        release.wait(2)
        return {}

    def schedule(_delay, task):
        threading.Thread(target=task, daemon=True).start()
        started.wait(2)

    surface.schedule_message = schedule
    resp = surface._run_on_main_thread(slow, {}, 0.05)
    release.set()

    assert resp["status"] == "error"
    assert "outcome is unknown" in resp["message"]


def test_search_browser_stops_at_its_node_budget(surface, monkeypatch):
    class _Item:
        def __init__(self, name, children=()):
            self.name = name
            self.children = list(children)
            self.is_loadable = True
            self.uri = name
            self.is_device = False

    root = _Item("root", [_Item(f"pad {i}") for i in range(50)])
    surface._browser_category_roots = lambda _browser, _category: [root]
    monkeypatch.setattr(_browser, "BROWSER_SEARCH_NODE_BUDGET", 10)

    result = surface._search_browser("pad", "all", 1000)

    assert result["count"] == 10
    assert result["search_budget_exhausted"] is True
    assert result["truncated"] is True


# ── Remote Script: group tracks and capture setup ───────────────────────────


class _GroupTrack(_Track):
    """Live raises on reading ``arm`` from a group track."""

    def __init__(self, name):
        super().__init__(name)
        self.can_be_armed = False
        self.is_foldable = True
        self.has_audio_input = True
        self.has_midi_input = False
        self.has_audio_output = True
        self.has_midi_output = False

    @property
    def arm(self):
        raise RuntimeError("Track cannot be armed")

    @arm.setter
    def arm(self, _value):
        pass  # _Track.__init__ assigns it


def test_get_track_info_works_on_a_group_track(surface):
    surface._song.tracks[1] = _GroupTrack("Drums")

    resp = surface._process_command({"type": "get_track_info", "params": {"track_index": 1}})

    assert resp["status"] == "success", resp
    assert resp["result"]["arm"] is False


@pytest.fixture
def live_song_module(monkeypatch):
    quantization = types.SimpleNamespace(q_no_q=0, q_bar=4, q_2_bars=3, q_4_bars=2, q_8_bars=1)
    live = types.ModuleType("Live")
    song = types.ModuleType("Live.Song")
    song.Quantization = quantization  # type: ignore[attr-defined]
    live.Song = song  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "Live", live)
    monkeypatch.setitem(sys.modules, "Live.Song", song)


def test_phase_locked_capture_skips_group_tracks_when_disarming(surface, live_song_module):
    surface._song.tracks.append(_GroupTrack("Drums"))
    surface._song.session_record_status = 0

    resp = surface._process_command(
        {
            "type": "record_resample",
            "params": {
                "track_index": 0,
                "clip_index": 0,
                "record_length_beats": 4,
                "start_playback": False,
            },
        }
    )

    assert resp["status"] == "success", resp
    assert surface._song.session_triggered


def test_failed_capture_setup_restores_the_track(surface, live_song_module):
    track = surface._song.tracks[0]
    surface._song.clip_trigger_quantization = 4

    def broken_record(_length=None):
        raise RuntimeError("session record unavailable")

    surface._song.trigger_session_record = broken_record

    resp = surface._process_command(
        {
            "type": "record_resample",
            "params": {"track_index": 0, "clip_index": 0, "record_length_beats": 4},
        }
    )

    assert resp["status"] == "error"
    assert track.input_routing_type.display_name == "Ext. In"
    assert track.current_monitoring_state == 1
    assert track.arm is False
    assert surface._song.clip_trigger_quantization == 4
    assert surface._resample_state is None


# ── Client: framing and socket hygiene ──────────────────────────────────────


class _ServerSocket:
    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.closed = False

    def settimeout(self, _value):
        pass

    def sendall(self, _data):
        pass

    def recv(self, _size):
        if not self._chunks:
            return b""
        chunk = self._chunks.pop(0)
        if isinstance(chunk, BaseException):
            raise chunk
        return chunk

    def close(self):
        self.closed = True


def test_client_reassembles_a_response_split_mid_character():
    data = json.dumps(
        {"status": "success", "result": {"name": "Señal"}}, ensure_ascii=False
    ).encode("utf-8")
    cut = data.index("ñ".encode()) + 1
    conn = AbletonConnection(host="h", port=1, sock=_ServerSocket([data[:cut], data[cut:]]))  # type: ignore[arg-type]

    assert conn.send_command(CommandName.GET_SESSION_INFO) == {"name": "Señal"}


def test_client_closes_the_socket_on_a_malformed_response():
    sock = _ServerSocket([b"<html>nope</html>"])
    conn = AbletonConnection(host="h", port=1, sock=sock)  # type: ignore[arg-type]

    with pytest.raises(AbletonTransportError):
        conn.send_command(CommandName.GET_SESSION_INFO)

    assert sock.closed
    assert conn.sock is None


def test_client_closes_the_socket_on_timeout():
    sock = _ServerSocket([TimeoutError()])
    conn = AbletonConnection(host="h", port=1, sock=sock)  # type: ignore[arg-type]

    with pytest.raises(AbletonTransportError):
        conn.send_command(CommandName.GET_SESSION_INFO)

    assert sock.closed
    assert conn.sock is None


def test_client_waits_longer_than_the_remote_script_for_every_command():
    """Otherwise the client gives up first and never sees the Remote Script's
    timeout message, which says whether a retry is safe."""
    inst = remote.AbletonMCP.__new__(remote.AbletonMCP)
    too_short = {}
    for name, handler in inst._get_command_handlers().items():
        command = CommandName(name)
        if command in LONG_RUNNING_COMMAND_TIMEOUTS:
            budget = LONG_RUNNING_COMMAND_TIMEOUTS[command]
        elif command in MODIFYING_COMMANDS:
            budget = MODIFYING_TIMEOUT
        else:
            budget = DEFAULT_TIMEOUT
        if budget <= handler.timeout:
            too_short[name] = (budget, handler.timeout)

    assert not too_short, f"client budget <= Remote Script timeout: {too_short}"


# ── Version drift between the two halves ────────────────────────────────────


def test_drift_flags_an_installed_remote_script_older_than_the_checkout():
    expected = provenance.expected_remote_script_version()
    assert expected == remote.REMOTE_SCRIPT_VERSION

    drift = provenance.remote_script_drift("0.0.1")

    assert drift["stale"] is True
    assert "just install-remote" in drift["warning"]


def test_drift_is_quiet_when_versions_match():
    drift = provenance.remote_script_drift(remote.REMOTE_SCRIPT_VERSION)

    assert drift["stale"] is False
    assert "warning" not in drift


# ── create_locator: no playhead race ────────────────────────────────────────


class _Cue:
    def __init__(self, time):
        self.time = time
        self.name = "Locator"


class _LaggySong(FakeSong):
    """Like Live: a new playhead position is visible only from the next tick,
    and set_or_delete_cue acts at the position visible now."""

    def __init__(self):
        super().__init__()
        self._visible_time = 0.0
        self._pending_time = None

    @property
    def current_song_time(self):
        return self._visible_time

    @current_song_time.setter
    def current_song_time(self, value):
        self._pending_time = value

    def tick(self):
        if self._pending_time is not None:
            self._visible_time, self._pending_time = self._pending_time, None

    def set_or_delete_cue(self):
        here = [c for c in self.cue_points if abs(c.time - self._visible_time) < 1e-3]
        if here:
            self.cue_points.remove(here[0])
        else:
            self.cue_points.append(_Cue(self._visible_time))


@pytest.fixture
def laggy(surface):
    song = _LaggySong()
    surface._song = song

    def schedule(_delay, task):
        song.tick()
        task()

    surface.schedule_message = schedule
    return surface


def test_create_locator_marks_the_target_not_the_old_playhead(laggy):
    song = laggy._song
    song.cue_points.append(_Cue(0.0))  # a locator at the old playhead

    resp = laggy._process_command(
        {"type": "create_locator", "params": {"time": 16.0, "name": "Chorus"}}
    )

    assert resp["status"] == "success", resp
    assert resp["result"] == {"time": 16.0, "name": "Chorus", "created": True}
    assert sorted(c.time for c in song.cue_points) == [0.0, 16.0]  # old one kept
    song.tick()
    assert song.current_song_time == 0.0  # playhead put back


def test_create_locator_renames_an_existing_one_instead_of_deleting_it(laggy):
    laggy._song.cue_points.append(_Cue(8.0))

    resp = laggy._process_command(
        {"type": "create_locator", "params": {"time": 8.0, "name": "Verse"}}
    )

    assert resp["result"]["created"] is False
    assert [(c.time, c.name) for c in laggy._song.cue_points] == [(8.0, "Verse")]


def test_create_locator_refuses_while_playing(laggy):
    laggy._song.is_playing = True

    resp = laggy._process_command({"type": "create_locator", "params": {"time": 4.0}})

    assert resp["status"] == "error"
    assert "Stop playback" in resp["message"]
    assert laggy._song.cue_points == []


def test_delete_locator_removes_the_target_not_the_one_at_the_old_playhead(laggy):
    song = laggy._song
    song.cue_points.extend([_Cue(0.0), _Cue(32.0)])  # one at the old playhead

    resp = laggy._process_command({"type": "delete_locator", "params": {"time": 32.0}})

    assert resp["status"] == "success", resp
    assert resp["result"]["deleted"] is True
    assert [c.time for c in song.cue_points] == [0.0]
    song.tick()
    assert song.current_song_time == 0.0  # playhead put back


def test_delete_locator_refuses_where_there_is_none(laggy):
    resp = laggy._process_command({"type": "delete_locator", "params": {"time": 4.0}})

    assert resp["status"] == "error"
    assert "No locator" in resp["message"]
    assert laggy._song.cue_points == []  # nothing created either


def test_deferred_command_gives_up_after_max_ticks(surface):
    calls = []
    deferred = remote._Deferred(lambda: remote._WAIT, lambda failed: calls.append(failed), 3)

    resp = surface._run_on_main_thread(lambda p: deferred, {}, 1.0)

    assert resp["status"] == "error"
    assert "outcome unknown" in resp["message"]
    assert calls == [True]


# ── Transport validation ────────────────────────────────────────────────────


@pytest.mark.parametrize("tempo", [0, 19.9, 1000, float("nan"), float("inf"), "fast", True])
def test_set_tempo_rejects_values_live_cannot_take(surface, tempo):
    resp = surface._process_command({"type": "set_tempo", "params": {"tempo": tempo}})

    assert resp["status"] == "error"
    assert "tempo" in resp["message"]
    assert surface._song.tempo == 120.0


@pytest.mark.parametrize(("num", "den"), [(0, 4), (4, 3), (4.5, 4), (4, 4.5), (100, 4)])
def test_set_time_signature_rejects_invalid_signatures(surface, num, den):
    resp = surface._process_command(
        {"type": "set_time_signature", "params": {"numerator": num, "denominator": den}}
    )

    assert resp["status"] == "error"
    assert (surface._song.signature_numerator, surface._song.signature_denominator) == (4, 4)


def test_set_time_signature_accepts_seven_eight(surface):
    resp = surface._process_command(
        {"type": "set_time_signature", "params": {"numerator": 7, "denominator": 8}}
    )

    assert resp["result"] == {"numerator": 7, "denominator": 8}


def test_handle_client_skips_parsing_chunks_that_cannot_complete_a_request(surface, monkeypatch):
    calls = []
    real = remote._parse_request
    # _handle_client calls the parser by the name the server module imported.
    monkeypatch.setattr(_server, "parse_request", lambda b: calls.append(1) or real(b))
    data = json.dumps(
        {"type": "set_track_name", "params": {"track_index": 0, "name": "x" * 20000}}
    ).encode()
    client = _ClientSocket([data[i : i + 100] for i in range(0, len(data), 100)])

    surface._handle_client(client)

    assert [r["status"] for r in client.sent] == ["success"]
    assert len(calls) == 1


@pytest.mark.parametrize("cut", range(1, 6))
def test_parse_request_waits_for_a_unicode_escape_split_across_reads(cut):
    # Live run, 2026-11-29: an 8 KB recv boundary fell inside "ñ" and the
    # partial escape was reported as malformed JSON instead of incomplete.
    data = json.dumps({"type": "set_track_name", "params": {"name": "ñ" * 10}}).encode()
    at = data.index(b"\\u") + cut
    assert remote._parse_request(data[:at]) is None
    assert remote._parse_request(data)["params"]["name"] == "ñ" * 10


@pytest.mark.parametrize("cut", range(1, 6))
def test_parse_response_waits_for_a_unicode_escape_split_across_reads(cut):
    from MCP_Server.connection import _parse_response

    data = json.dumps({"status": "success", "result": {"name": "ñ" * 10}}).encode()
    at = data.index(b"\\u") + cut
    assert _parse_response(data[:at]) is None
    assert _parse_response(data) == json.loads(data)


def test_a_bad_unicode_escape_mid_buffer_is_still_malformed():
    with pytest.raises(ValueError):
        remote._parse_request(b'{"name": "\\u00zz rest of the request"}')
