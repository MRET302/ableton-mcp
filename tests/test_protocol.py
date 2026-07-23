"""Tests for the server-side socket protocol (no Ableton required)."""

import json

import pytest

from MCP_Server.server import (
    DEFAULT_TIMEOUT,
    LONG_RUNNING_COMMAND_TIMEOUTS,
    MODIFYING_COMMANDS,
    MODIFYING_TIMEOUT,
    AbletonConnection,
)


class FakeSocket:
    """Minimal socket stand-in that replays canned recv chunks."""

    def __init__(self, chunks):
        self._chunks = list(chunks)
        self.sent = b""
        self.timeouts = []

    def settimeout(self, value):
        self.timeouts.append(value)

    def sendall(self, data):
        self.sent += data

    def recv(self, _bufsize):
        if self._chunks:
            return self._chunks.pop(0)
        return b""  # remote closed


def test_receive_full_response_reassembles_chunked_json():
    conn = AbletonConnection(host="h", port=1)
    sock = FakeSocket([b'{"status":"success",', b'"result":{"a":', b"1}}"])
    data = conn.receive_full_response(sock)
    assert json.loads(data.decode("utf-8")) == {"status": "success", "result": {"a": 1}}


def test_send_command_returns_result_and_sends_command():
    payload = json.dumps({"status": "success", "result": {"x": 42}}).encode("utf-8")
    sock = FakeSocket([payload])
    conn = AbletonConnection(host="h", port=1, sock=sock)

    result = conn.send_command("get_session_info")

    assert result == {"x": 42}
    assert json.loads(sock.sent.decode("utf-8")) == {
        "type": "get_session_info",
        "params": {},
    }


def test_send_command_passes_params():
    payload = json.dumps({"status": "success", "result": {}}).encode("utf-8")
    sock = FakeSocket([payload])
    conn = AbletonConnection(host="h", port=1, sock=sock)

    conn.send_command("set_tempo", {"tempo": 128})

    assert json.loads(sock.sent.decode("utf-8"))["params"] == {"tempo": 128}


def test_send_command_raises_on_error_status():
    payload = json.dumps({"status": "error", "message": "boom"}).encode("utf-8")
    sock = FakeSocket([payload])
    conn = AbletonConnection(host="h", port=1, sock=sock)

    with pytest.raises(Exception, match="boom"):
        conn.send_command("get_session_info")


def test_timeout_tables_are_consistent():
    # Long-running commands must also be considered state-modifying.
    assert set(LONG_RUNNING_COMMAND_TIMEOUTS) <= MODIFYING_COMMANDS
    assert MODIFYING_TIMEOUT > DEFAULT_TIMEOUT
    assert "create_clip" in MODIFYING_COMMANDS
    assert "get_session_info" not in MODIFYING_COMMANDS
