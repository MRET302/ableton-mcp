"""The main-thread socket server, driven by calling its poll by hand.

Off Ableton there is no ``Live.Base.Timer``, so the server falls back to
polling from update_display; the tests call ``_main_loop_tick`` directly
in place of Live's ticks.
"""

import json
import socket
import time

import pytest

from AbletonMCP_Remote_Script._events import EventJournal
from AbletonMCP_Remote_Script._support import WAIT, Command, Deferred
from tests.test_remote_dispatch import surface as dispatch_surface  # noqa: F401


@pytest.fixture
def served(dispatch_surface):  # noqa: F811
    surface = dispatch_surface
    surface._events = EventJournal()
    deferred_calls = []
    surface.schedule_message = lambda _delay, task: deferred_calls.append(task)
    state = surface._start_main_loop("127.0.0.1", 0)
    port = state.listener.getsockname()[1]
    client = socket.create_connection(("127.0.0.1", port), timeout=2)
    yield surface, client, deferred_calls
    client.close()
    surface._stop_main_loop()


def tick(surface, times=3):
    for _ in range(times):
        surface._main_loop_tick()
        time.sleep(0.005)


def read_replies(client, count):
    decoder = json.JSONDecoder()
    buffer = ""
    replies = []
    deadline = time.time() + 2
    while len(replies) < count and time.time() < deadline:
        buffer += client.recv(65536).decode()
        while buffer:
            try:
                value, end = decoder.raw_decode(buffer)
            except ValueError:
                break
            replies.append(value)
            buffer = buffer[end:]
    return replies


def test_falls_back_to_tick_polling_without_live_timer(served):
    surface, _, _ = served
    info = surface._main_loop_info()
    assert info["timer"] is False and info["timer_error"]


def test_pipelined_requests_are_answered_in_order(served):
    surface, client, _ = served
    client.sendall(
        b'{"type": "set_tempo", "params": {"tempo": 91}}'
        b'{"type": "get_session_info", "params": {}, "timing": true}'
        b'{"type": "nope", "params": {}}'
    )
    tick(surface)
    first, second, third = read_replies(client, 3)
    assert first["status"] == "success"
    assert second["result"]["tempo"] == 91
    assert set(second["timing"]) == {"received", "started", "finished", "replied"}
    assert third == {"status": "error", "message": "Unknown command: nope"}
    assert surface._song.undo_steps_open == 1  # set_tempo got its undo step


def test_a_request_split_across_reads(served):
    surface, client, _ = served
    data = '{"type": "set_track_name", "params": {"track_index": 0, "name": "ñandú"}}'.encode()
    client.sendall(data[:40])
    tick(surface)
    client.sendall(data[40:])
    tick(surface)
    (reply,) = read_replies(client, 1)
    assert reply["status"] == "success"
    assert surface._song.tracks[0].name == "ñandú"


def test_a_deferred_command_holds_later_requests_until_it_finishes(served):
    surface, client, deferred_calls = served
    steps = iter([WAIT, "done"])
    surface._get_command_handlers()["slow"] = Command(
        lambda p: Deferred(lambda: next(steps)), False, 10.0, True
    )
    client.sendall(b'{"type": "slow", "params": {}}{"type": "get_scale", "params": {}}')
    tick(surface)
    client.settimeout(0.05)
    with pytest.raises(TimeoutError):
        client.recv(100)  # nothing yet: slow is waiting for Live
    client.settimeout(2)
    while deferred_calls:  # Live's later ticks
        deferred_calls.pop(0)()
    tick(surface)
    slow, scale = read_replies(client, 2)
    assert slow == {"status": "success", "result": "done"}
    assert scale["status"] == "success"


def test_get_events_waits_without_blocking_the_poll(served):
    surface, client, deferred_calls = served
    cursor = surface._events.since()["cursor"]
    client.sendall(
        json.dumps({"type": "get_events", "params": {"since": cursor, "timeout": 5}}).encode()
    )
    started = time.time()
    tick(surface)
    assert time.time() - started < 1  # the poll returned; Live is not held up
    surface._events.record("song.tempo", {"kind": "song.tempo", "value": 99})
    while deferred_calls:
        deferred_calls.pop(0)()
    (reply,) = read_replies(client, 1)
    assert [e["value"] for e in reply["result"]["events"]] == [99]


def test_malformed_bytes_get_one_error_and_a_close(served):
    surface, client, _ = served
    client.sendall(b"[1, 2]")
    tick(surface)
    (reply,) = read_replies(client, 1)
    assert reply["status"] == "error"
    tick(surface)
    assert client.recv(10) == b""  # closed


def test_a_large_reply_is_sent_across_polls(served):
    surface, client, _ = served
    big = "x" * 3_000_000
    surface._get_command_handlers()["big"] = Command(lambda p: big, False, 10.0, True)
    client.sendall(b'{"type": "big", "params": {}}')
    received = b""
    deadline = time.time() + 5
    client.setblocking(False)
    while time.time() < deadline:
        surface._main_loop_tick()
        try:
            received += client.recv(1 << 20)
        except BlockingIOError:
            pass
        if received.endswith(b"}"):
            break
    assert json.loads(received)["result"] == big


def test_batch_over_the_socket(served):
    surface, client, _ = served
    ops = [
        {"type": "set_track_name", "params": {"track_index": i % 2, "name": f"n{i}"}}
        for i in range(200)
    ]
    client.sendall(json.dumps({"type": "batch", "params": {"ops": ops}}).encode())
    tick(surface)
    (reply,) = read_replies(client, 1)
    assert reply["result"]["count"] == 200
    assert surface._song.undo_steps_open == 1  # the batch's own step, once
