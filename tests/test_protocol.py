"""Tests for the server-side socket protocol (no Ableton required)."""

import json

import pytest

from MCP_Server.commands import MODIFYING_COMMANDS, CommandName
from MCP_Server.server import (
    DEFAULT_TIMEOUT,
    LONG_RUNNING_COMMAND_TIMEOUTS,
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

    result = conn.send_command(CommandName.GET_SESSION_INFO)

    assert result == {"x": 42}
    assert json.loads(sock.sent.decode("utf-8")) == {
        "type": "get_session_info",
        "params": {},
    }


def test_send_command_passes_params():
    payload = json.dumps({"status": "success", "result": {}}).encode("utf-8")
    sock = FakeSocket([payload])
    conn = AbletonConnection(host="h", port=1, sock=sock)

    conn.send_command(CommandName.SET_TEMPO, {"tempo": 128})

    assert json.loads(sock.sent.decode("utf-8"))["params"] == {"tempo": 128}


def test_send_command_raises_on_error_status():
    payload = json.dumps({"status": "error", "message": "boom"}).encode("utf-8")
    sock = FakeSocket([payload])
    conn = AbletonConnection(host="h", port=1, sock=sock)

    with pytest.raises(Exception, match="boom"):
        conn.send_command(CommandName.GET_SESSION_INFO)


def test_timeout_tables_are_consistent():
    # Long-running commands must also be considered state-modifying.
    assert set(LONG_RUNNING_COMMAND_TIMEOUTS) <= MODIFYING_COMMANDS
    assert MODIFYING_TIMEOUT > DEFAULT_TIMEOUT
    assert CommandName.CREATE_CLIP in MODIFYING_COMMANDS
    assert CommandName.GET_SESSION_INFO not in MODIFYING_COMMANDS


# ── Per-command read budgets ─────────────────────────────────────────────────


def _timeout_used_for(command):
    """The socket timeout in force while the response is being read."""
    payload = json.dumps({"status": "success", "result": {}}).encode("utf-8")
    sock = FakeSocket([payload])
    AbletonConnection(host="h", port=1, sock=sock).send_command(command)
    return sock.timeouts[-1]


def test_read_only_commands_use_the_default_budget():
    assert _timeout_used_for(CommandName.GET_SESSION_INFO) == DEFAULT_TIMEOUT


def test_modifying_commands_use_the_wider_budget():
    assert _timeout_used_for(CommandName.SET_TEMPO) == MODIFYING_TIMEOUT


def test_long_running_commands_actually_get_their_long_budget():
    """Regression: receive_full_response used to hardcode 15s, overwriting the
    budget send_command had just set — so this 65s allowance never applied and a
    slow audio import could be abandoned while Live was still decoding."""
    expected = LONG_RUNNING_COMMAND_TIMEOUTS[CommandName.CREATE_AUDIO_CLIP]

    assert expected > MODIFYING_TIMEOUT  # otherwise the test proves nothing
    assert _timeout_used_for(CommandName.CREATE_AUDIO_CLIP) == expected


def test_command_name_serializes_as_a_plain_string():
    """The Remote Script parses JSON; an enum repr on the wire would break it."""
    payload = json.dumps({"status": "success", "result": {}}).encode("utf-8")
    sock = FakeSocket([payload])
    conn = AbletonConnection(host="h", port=1, sock=sock)

    conn.send_command(CommandName.GET_SESSION_INFO)

    assert json.loads(sock.sent.decode("utf-8"))["type"] == "get_session_info"
