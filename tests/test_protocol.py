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
    # Long-running budgets only ever widen the standard ones.
    assert all(t > MODIFYING_TIMEOUT for t in LONG_RUNNING_COMMAND_TIMEOUTS.values())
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


# ── Server provenance (field test 2026-07-26: a stale server was invisible) ───


def test_provenance_flags_source_newer_than_the_process(monkeypatch):
    """The exact trap that cost a field-test run: edit, forget to restart."""
    from MCP_Server import provenance

    monkeypatch.setattr(provenance, "_STARTED_AT", 1000.0)
    monkeypatch.setattr(provenance, "_newest_source_mtime", lambda: 1600.0)

    info = provenance.server_provenance()

    assert info["stale"] is True
    assert "600s out of date" in info["warning"]
    assert "Restart the MCP server" in info["warning"]


def test_provenance_is_quiet_when_the_process_is_current(monkeypatch):
    from MCP_Server import provenance

    monkeypatch.setattr(provenance, "_STARTED_AT", 2000.0)
    monkeypatch.setattr(provenance, "_newest_source_mtime", lambda: 1600.0)

    info = provenance.server_provenance()

    assert info["stale"] is False
    assert "warning" not in info
    assert info["version"]


def test_live_rejection_keeps_the_socket_and_is_not_called_a_comms_error():
    """F11: validation errors were wrapped as "Communication error with Ableton"
    and reset the connection, forcing a reconnect after every bad parameter."""
    from MCP_Server.connection import AbletonError

    payload = json.dumps(
        {"status": "error", "message": "Parameter 'Filter Cutoff' not found on device 'Drift'"}
    ).encode("utf-8")
    sock = FakeSocket([payload])
    conn = AbletonConnection(host="h", port=1, sock=sock)

    with pytest.raises(AbletonError) as excinfo:
        conn.send_command(CommandName.SET_DEVICE_PARAMETER_BY_NAME, {"x": 1})

    assert "Communication error" not in str(excinfo.value)
    assert "Filter Cutoff" in str(excinfo.value)
    assert conn.sock is sock, "a healthy socket was discarded over a validation error"


def test_receive_parses_only_chunks_that_can_complete_the_response(monkeypatch):
    # Parsing everything received so far after every chunk was quadratic in
    # response size; only a chunk ending in "}" can complete a JSON object.
    from MCP_Server import connection

    calls = []
    real = connection._parse_response
    monkeypatch.setattr(connection, "_parse_response", lambda d: calls.append(1) or real(d))
    body = json.dumps({"status": "success", "result": {"notes": list(range(5000))}}).encode()
    chunks = [body[i : i + 64] for i in range(0, len(body), 64)]
    sock = FakeSocket(chunks)

    data = AbletonConnection(host="h", port=1).receive_full_response(sock)

    assert json.loads(data) == json.loads(body)
    assert len(chunks) > 300
    assert len(calls) <= 2


def test_receive_is_not_fooled_by_a_chunk_ending_in_an_inner_brace():
    sock = FakeSocket([b'{"status":"success","result":{"a":1}', b"}"])

    data = AbletonConnection(host="h", port=1).receive_full_response(sock)

    assert json.loads(data) == {"status": "success", "result": {"a": 1}}
